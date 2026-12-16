import { CustomerAuth } from "../../provider-connect/auth.ts";
import { readBoundedJson } from "../../webull-host/bounded_json.ts";

const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const orderId = /^[a-f0-9]{32}$/;
const encoder = new TextEncoder();

function response(body: unknown, status = 200) {
  return Response.json(body, {
    status,
    headers: { "cache-control": "no-store", "referrer-policy": "no-referrer" },
  });
}

function equalToken(received: string, expected: string) {
  const a = encoder.encode(received);
  const b = encoder.encode(expected);
  let diff = a.length ^ b.length;
  for (let index = 0; index < b.length; index++) {
    diff |= (a[index] ?? 0) ^ b[index];
  }
  return diff === 0;
}

async function body(request: Request): Promise<Record<string, unknown>> {
  const data = await readBoundedJson(
    new Response(request.body, {
      headers: request.headers,
    }),
    6144,
    AbortSignal.timeout(3000),
  );
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new Error("Invalid request body");
  }
  return data as Record<string, unknown>;
}

export function personalWebullRelay(environment: "sandbox" | "production") {
  const production = environment === "production";
  const prefix = production ? "/crier-webull-live" : "/crier-webull-paper";
  const project = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  const sandboxOwner = Deno.env.get("CRIER_WEBULL_OWNER_ID") ?? "";
  const sandboxToken = Deno.env.get("CRIER_WEBULL_WORKER_TOKEN") ?? "";
  const owner = production
    ? Deno.env.get("CRIER_WEBULL_LIVE_OWNER_ID") ?? ""
    : sandboxOwner;
  const workerToken = production
    ? Deno.env.get("CRIER_WEBULL_LIVE_WORKER_TOKEN") ?? ""
    : sandboxToken;

  async function rpc(name: string, params: Record<string, unknown>) {
    const result = await fetch(project + "/rest/v1/rpc/crier_webull_" + name, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        apikey: serviceKey,
        authorization: "Bearer " + serviceKey,
      },
      body: JSON.stringify({ ...params, p_owner: owner }),
      redirect: "error",
      signal: AbortSignal.timeout(4000),
    });
    if (!result.ok) throw new Error("Queue unavailable");
    return await result.json();
  }

  return async (request: Request) => {
    try {
      if (
        !uuid.test(owner) || !/^[A-Za-z0-9_-]{32,128}$/.test(workerToken) ||
        (production &&
          (owner === sandboxOwner || workerToken === sandboxToken)) ||
        !serviceKey || !/^https:\/\/[a-z]{20}\.supabase\.co$/.test(project)
      ) {
        return response({
          detail: "Webull relay requires operator configuration",
        }, 503);
      }
      const url = new URL(request.url);
      const base = url.pathname.startsWith("/functions/v1" + prefix + "/")
        ? "/functions/v1" + prefix
        : prefix;
      if (!url.pathname.startsWith(base + "/")) {
        return response({ detail: "Unknown route" }, 404);
      }
      const path = url.pathname.slice(base.length);
      const authorization = request.headers.get("authorization") ?? "";
      if (path.startsWith("/worker/")) {
        if (!equalToken(authorization, "Bearer " + workerToken)) {
          return response({ detail: "Worker authorization required" }, 401);
        }
        if (request.method !== "POST" || url.search) {
          return response({ detail: "Invalid worker request" }, 400);
        }
        if (path === "/worker/claim") return response(await rpc("claim", {}));
        if (path === "/worker/finish") {
          const data = await body(request);
          const status = Number(data.status);
          if (
            !Number.isSafeInteger(data.id) || typeof data.claim !== "string" ||
            !uuid.test(data.claim) || !Number.isInteger(status) ||
            ![200, 400, 401, 403, 404, 408, 409, 422, 503].includes(status)
          ) {
            return response({ detail: "Invalid worker result" }, 400);
          }
          const ok = await rpc("finish", {
            p_id: data.id,
            p_claim: data.claim,
            p_result: { status, body: data.body },
          });
          return response({ settled: ok }, ok ? 200 : 409);
        }
        return response({ detail: "Unknown route" }, 404);
      }
      if (authorization.length > 8192) {
        return response({ detail: "Invalid session" }, 401);
      }
      const auth = new CustomerAuth({
        projectUrl: project,
        publishableKey: Deno.env.get("CRIER_AUTH_PUBLISHABLE_KEY") ?? "",
      });
      const principal = await auth.owner(authorization).catch(() => "");
      if (principal !== owner) {
        return response({ detail: "Crier owner authorization required" }, 401);
      }

      let payload: Record<string, unknown> | null = null;
      let key: string = crypto.randomUUID();
      if (request.method === "GET") {
        if (
          !/^\/v1\/(capabilities|connection|orders\/[0-9a-f]{32}|positions\/[A-Z][A-Z0-9.\-]{0,20})$/
            .test(path)
        ) {
          return response({ detail: "Unknown gateway operation" }, 404);
        }
        const keys = Array.from(url.searchParams.keys());
        const required = path === "/v1/capabilities"
          ? []
          : path === "/v1/connection"
          ? ["environment"]
          : ["environment", "account_id"];
        if (
          keys.length !== required.length || !required.every((field) =>
            keys.includes(field)
          ) ||
          (required.length &&
            url.searchParams.get("environment") !== environment) ||
          url.search.length > 300
        ) return response({ detail: "Invalid Webull account scope" }, 400);
      } else if (request.method === "POST" && !url.search) {
        const cancel = /^\/v1\/orders\/([0-9a-f]{32})\/cancel$/.exec(path);
        if (path !== "/v1/orders" && !cancel) {
          return response({ detail: "Unknown gateway operation" }, 404);
        }
        payload = await body(request);
        const id = cancel?.[1] ?? payload.client_order_id;
        if (
          typeof id !== "string" || !orderId.test(id) ||
          payload.environment !== environment
        ) {
          return response({ detail: "Invalid Webull order identity" }, 400);
        }
        key = (cancel ? "cancel-" : "submit-") + id;
      } else {
        return response({ detail: "Unknown gateway operation" }, 404);
      }

      const id = await rpc("enqueue", {
        p_key: key,
        p_method: request.method,
        p_path: path + url.search,
        p_body: payload,
      });
      if (id === null) {
        return response({ detail: "Request identity already used" }, 409);
      }
      if (id === -1) {
        return response(
          { detail: "Webull gateway request limit reached" },
          429,
        );
      }
      if (!Number.isSafeInteger(id) || id < 1) {
        throw new Error("Invalid queue response");
      }
      const deadline = Date.now() + 11000;
      do {
        await new Promise((resolve) => setTimeout(resolve, 350));
        const result = await rpc("result", { p_id: id });
        if (result !== null) return response(result.body, result.status);
      } while (Date.now() < deadline && !request.signal.aborted);
      return response({
        detail: "Windows status unavailable. Reconcile by the saved order ID.",
      }, 503);
    } catch {
      return response({ detail: "Webull relay unavailable" }, 503);
    }
  };
}
