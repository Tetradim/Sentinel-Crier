import httpx

from crier.webull_relay_worker import RelayWorker


def test_worker_dispatches_only_allowlisted_paper_paths_and_reports_result():
    calls = []

    def transport(request):
        calls.append((request.method, str(request.url), request.headers.get("authorization")))
        if request.url.path.endswith("/worker/claim"):
            return httpx.Response(200, json={"id": 1, "claim": "lease", "method": "GET",
                                            "path": "/v1/connection?environment=sandbox", "body": None})
        return httpx.Response(200, json={"state": "connected"})

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        worker = RelayWorker(client, "https://project.example", "remote-token", "local-token")
        assert worker.step()
        assert calls[1] == ("GET", "http://127.0.0.1:8766/v1/connection?environment=sandbox", "Bearer local-token")
        assert calls[2] == ("POST", "https://project.example/worker/finish", "Bearer remote-token")
        assert worker.dispatch({"method": "POST", "path": "/v1/connection", "body": {}})[0] == 400
        assert worker.dispatch({"method": "GET", "path": "//bad.example/v1/connection", "body": None})[0] == 400
