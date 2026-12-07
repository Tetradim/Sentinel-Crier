"""Outbound Windows worker for Crier's private Supabase PaperTrade queue."""

import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx


class RelayWorker:
    def __init__(self, client, remote, token, local_token):
        self.client = client
        self.remote = remote
        self.remote_auth = {"Authorization": f"Bearer {token}"}
        self.local_auth = {"Authorization": f"Bearer {local_token}"}

    def dispatch(self, job):
        method, raw, body = job["method"], job["path"], job["body"]
        path = urlsplit(raw)
        if (path.scheme or path.netloc or path.fragment or path.path != raw.split("?")[0]
                or len(raw) > 512):
            return 400, {"detail": "Invalid gateway path"}
        reads = r"/v1/(capabilities|connection|orders/[0-9a-f]{32}|positions/[A-Z][A-Z0-9.\-]{0,20})"
        writes = r"/v1/orders(/[0-9a-f]{32}/cancel)?"
        if method == "GET" and re.fullmatch(reads, path.path):
            query = parse_qs(path.query, keep_blank_values=True)
            if path.path != "/v1/capabilities" and query.get("environment") != ["sandbox"]:
                return 400, {"detail": "Expected PaperTrade environment"}
            if body is not None:
                return 400, {"detail": "Unexpected read payload"}
            options = {}
        elif method == "POST" and re.fullmatch(writes, path.path) and not path.query:
            if not isinstance(body, dict) or body.get("environment") != "sandbox":
                return 400, {"detail": "Expected PaperTrade order"}
            options = {"json": body}
        else:
            return 400, {"detail": "Unsupported gateway operation"}
        expires = job.get("expires_at")
        if expires and datetime.fromisoformat(expires) <= datetime.now(timezone.utc):
            return 408, {"detail": "Request expired before Windows dispatch"}
        try:
            response = self.client.request(method, "http://127.0.0.1:8766" + raw,
                                           headers=self.local_auth, **options)
            return response.status_code, response.json()
        except (httpx.HTTPError, ValueError):
            return 503, {"detail": "Windows gateway outcome unavailable"}

    def step(self):
        response = self.client.post(self.remote + "/worker/claim", headers=self.remote_auth)
        response.raise_for_status()
        job = response.json()
        if job is None:
            return False
        status, body = self.dispatch(job)
        response = self.client.post(self.remote + "/worker/finish", headers=self.remote_auth,
                                    json={"id": job["id"], "claim": job["claim"], "status": status, "body": body})
        response.raise_for_status()
        return True


def main():
    project = os.getenv("CRIER_WEBULL_SUPABASE_PROJECT", "")
    token = os.getenv("CRIER_WEBULL_WORKER_TOKEN", "")
    local_token = os.getenv("CRIER_WEBULL_LOCAL_WORKER_TOKEN", "")
    if not re.fullmatch(r"[a-z]{20}", project) or min(len(token), len(local_token)) < 32 or token == local_token:
        raise SystemExit("Configure the Supabase project and two distinct private worker tokens")
    remote = f"https://{project}.supabase.co/functions/v1/crier-webull-paper"
    with httpx.Client(timeout=60, follow_redirects=False, trust_env=False) as client:
        worker = RelayWorker(client, remote, token, local_token)
        delay = 1.0
        while True:
            try:
                worked = worker.step()
                delay = 1.0
                if not worked:
                    time.sleep(delay)
            except (httpx.HTTPError, ValueError, KeyError):
                time.sleep(delay)
                delay = min(delay * 2, 15)


if __name__ == "__main__":
    main()
