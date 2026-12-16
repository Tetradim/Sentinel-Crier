import { personalWebullRelay } from "../functions/_shared/personal_webull_relay.ts";

Deno.test("the production relay accepts only the production owner, worker and order scope", async () => {
  const project = "https://abcdefghijklmnopqrst.supabase.co";
  const sandboxOwner = "11111111-1111-4111-8111-111111111111";
  const liveOwner = "22222222-2222-4222-8222-222222222222";
  const sandboxToken = "s".repeat(43);
  const liveToken = "p".repeat(43);
  const env = {
    SUPABASE_URL: project,
    SUPABASE_SERVICE_ROLE_KEY: "fixture-role",
    CRIER_AUTH_PUBLISHABLE_KEY: "sb_publishable_fixture",
    CRIER_WEBULL_OWNER_ID: sandboxOwner,
    CRIER_WEBULL_WORKER_TOKEN: sandboxToken,
    CRIER_WEBULL_LIVE_WORKER_TOKEN: liveToken,
    CRIER_WEBULL_LIVE_OWNER_ID: liveOwner,
  };
  const previous = Object.keys(env).map((key) =>
    [key, Deno.env.get(key)] as const
  );
  const originalFetch = globalThis.fetch;
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  globalThis.fetch = (input, init) => {
    const url = new URL(String(input));
    if (url.pathname === "/auth/v1/user") {
      const credential = new Headers(init?.headers).get("authorization");
      return Promise.resolve(Response.json({
        id: credential === "Bearer client-session" ? liveOwner : sandboxOwner,
        is_anonymous: false,
      }));
    }
    calls.push({ path: url.pathname, body: JSON.parse(String(init?.body)) });
    if (url.pathname.endsWith("_enqueue")) {
      return Promise.resolve(Response.json(1));
    }
    if (url.pathname.endsWith("_result")) {
      return Promise.resolve(
        Response.json({ status: 200, body: { status: "mocked" } }),
      );
    }
    if (url.pathname.endsWith("_claim")) {
      return Promise.resolve(Response.json(null));
    }
    throw new Error("Unexpected RPC");
  };

  async function expectStatus(received: Promise<Response>, expected: number) {
    const result = await received;
    if (result.status !== expected) {
      throw new Error(
        `Wanted ${expected}, got ${result.status}: ${await result.text()}`,
      );
    }
  }
  function request(
    route: string,
    credential: string,
    json?: Record<string, unknown>,
  ) {
    return new Request(project + "/functions/v1/crier-webull-live" + route, {
      method: json || route.startsWith("/worker/") ? "POST" : "GET",
      headers: {
        authorization: "Bearer " + credential,
        "content-type": "application/json",
      },
      body: json ? JSON.stringify(json) : undefined,
    });
  }

  try {
    for (const [key, value] of Object.entries(env)) Deno.env.set(key, value);
    Deno.env.set("CRIER_WEBULL_LIVE_OWNER_ID", sandboxOwner);
    await expectStatus(
      personalWebullRelay("production")(
        request("/v1/capabilities", "client-session"),
      ),
      503,
    );
    Deno.env.set("CRIER_WEBULL_LIVE_OWNER_ID", liveOwner);
    const relay = personalWebullRelay("production");
    await expectStatus(
      relay(request("/v1/capabilities", "sandbox-session")),
      401,
    );
    await expectStatus(relay(request("/worker/claim", sandboxToken)), 401);
    await expectStatus(
      relay(request("/v1/connection?environment=sandbox", "client-session")),
      400,
    );
    const order = { client_order_id: "a".repeat(32), environment: "sandbox" };
    await expectStatus(
      relay(request("/v1/orders", "client-session", order)),
      400,
    );
    if (calls.length) {
      throw new Error("Rejected paths touched the private queue");
    }
    await expectStatus(relay(request("/worker/claim", liveToken)), 200);
    await expectStatus(
      relay(
        request("/v1/orders", "client-session", {
          ...order,
          environment: "production",
        }),
      ),
      200,
    );
    if (
      calls.map((call) => call.path).join(",") !==
        ["claim", "enqueue", "result"].map((name) =>
          "/rest/v1/rpc/crier_webull_" + name
        ).join(",") ||
      calls.some((call) => call.body.p_owner !== liveOwner) ||
      calls[1].body.p_key !== "submit-" + order.client_order_id
    ) {
      throw new Error(
        "Production request escaped its owner or identity binding",
      );
    }
  } finally {
    globalThis.fetch = originalFetch;
    for (const [key, value] of previous) {
      if (value === undefined) Deno.env.delete(key);
      else Deno.env.set(key, value);
    }
  }
});
