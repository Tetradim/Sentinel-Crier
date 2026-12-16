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


def test_production_worker_isolates_environment_and_loopback_port():
    requests = []
    def transport(request):
        requests.append(request)
        return httpx.Response(200, json={"state": "connected"})

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        worker = RelayWorker(
            client, "https://project.example", "remote-token", "local-token", environment="production"
        )
        connection = {"method": "GET", "path": "/v1/connection?environment=production", "body": None}
        order = {"method": "POST", "path": "/v1/orders", "body": {"environment": "sandbox"}}
        assert worker.dispatch({**connection, "path": "/v1/connection?environment=sandbox"})[0] == 400
        assert worker.dispatch(order)[0] == 400
        assert worker.dispatch({**connection, "expires_at": "2001-12-16T00:00:00+00:00"})[0] == 408
        assert not requests
        assert worker.dispatch(connection)[0] == 200
        assert str(requests[0].url) == "http://127.0.0.1:8767/v1/connection?environment=production"
