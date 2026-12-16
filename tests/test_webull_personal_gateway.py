from fastapi.testclient import TestClient

from crier.webull_personal_gateway import create_app


def test_connection_is_authenticated_pinned_and_read_only():
    calls = []

    def lookup():
        calls.append(True)
        return [{"account_id": "private-id", "account_class": "INDIVIDUAL_CASH"}]

    with TestClient(create_app("gateway-token-" * 4, "private-id", lookup)) as client:
        url = "/v1/connection?environment=sandbox"
        assert client.get(url).status_code == 401
        headers = {"Authorization": "Bearer " + "gateway-token-" * 4}
        assert client.get("/v1/connection?environment=production", headers=headers).status_code == 400
        assert client.post(url, headers=headers).status_code == 405
        assert calls == []
        result = client.get(url, headers=headers)
        assert result.json() == {
            "state": "connected", "environment": "sandbox", "account_class": "INDIVIDUAL_CASH"
        }
        assert result.headers["Cache-Control"] == "no-store"
        assert calls == [True]


def test_connection_refuses_missing_or_unavailable_account():
    headers = {"Authorization": "Bearer " + "gateway-token-" * 4}
    with TestClient(create_app("gateway-token-" * 4, "wrong-id", lambda: [])) as client:
        assert client.get("/v1/connection?environment=sandbox", headers=headers).status_code == 503


def test_order_recovery_never_reposts_after_transport_failure(tmp_path):
    from crier.webull_paper_orders import PaperOrders

    class Broker:
        attempts = 0

        def submit(self, order):
            self.attempts += 1
            raise TimeoutError()

        def lookup(self, order):
            return dict(client_order_id=order.client_order_id, broker_order_id="broker-1",
                        status="filled", filled_quantity=1, average_fill_price="0.10")

    broker = Broker()
    path = tmp_path / "orders.db"
    def create():
        return create_app("gateway-token-" * 4, "private-id", lambda: [],
                          orders=PaperOrders(path, "private-id", broker),
                          verify_owner=lambda header: header == "Bearer owner-session")

    order = dict(client_order_id="1" * 32, account_id="private-id", environment="sandbox",
                 asset="option", symbol="SPY261218C00700000", quantity=1, limit_price="0.10", side="buy")
    headers = {"Authorization": "Bearer owner-session"}
    with TestClient(create()) as client:
        assert client.post("/v1/orders", json=order, headers={"Authorization": "Bearer " + "gateway-token-" * 4}).status_code == 401
        assert client.post("/v1/orders", json=order, headers=headers).json()["status"] == "unknown"
    with TestClient(create()) as client:
        receipt = client.post("/v1/orders", json=order, headers=headers)
        assert receipt.json()["status"] == "filled"
        assert broker.attempts == 1
        assert client.post("/v1/orders", json={**order, "quantity": 2}, headers=headers).status_code == 409


def test_cancel_and_close_reservation(tmp_path):
    from crier.webull_paper_orders import PaperOrder, PaperOrders, OrderRefused, receipt_for
    import pytest

    class Broker:
        cancellations = 0
        status = {}

        def submit(self, order):
            self.status[order.client_order_id] = "accepted"
            return order.client_order_id[-4:]

        def lookup(self, order):
            state = self.status[order.client_order_id]
            return receipt_for(order, state, order.client_order_id[-4:], order.quantity if state == "filled" else 0)

        def position(self, symbol):
            return 1

        def cancel(self, order):
            self.cancellations += 1
            self.status[order.client_order_id] = "canceled"

    broker = Broker()
    orders = PaperOrders(tmp_path / "orders.db", "account", broker)
    entry = PaperOrder(client_order_id="1"*32, account_id="account", environment="sandbox",
                       asset="option", symbol="SPY261218C00700000", quantity=1, limit_price="0.10", side="buy")
    close = entry.model_copy(update={"client_order_id":"2"*32, "side":"sell"})
    with pytest.raises(OrderRefused):
        orders.submit(close)
    assert orders.submit(entry)["status"] == "accepted"
    broker.status[entry.client_order_id] = "filled"
    assert orders.lookup(entry.client_order_id)["status"] == "filled"
    assert orders.submit(close)["status"] == "accepted"
    second_close = close.model_copy(update={"client_order_id":"3"*32})
    with pytest.raises(OrderRefused):
        orders.submit(second_close)
    assert orders.cancel(close.client_order_id)["status"] == "canceled"
    assert orders.cancel(close.client_order_id)["status"] == "canceled"
    assert broker.cancellations == 1
    assert orders.submit(second_close)["status"] == "accepted"

def test_option_position_reads_quantity_from_webull_single_position():
    from types import SimpleNamespace

    import httpx

    from crier.webull_paper_orders import WebullPaperBroker

    leg = {
        "symbol": "SPY", "option_expire_date": "2026-12-07", "option_type": "CALL",
        "option_exercise_price": "733", "option_contract_multiplier": "100",
    }
    positions = [
        {"symbol": "SPY", "option_strategy": "SINGLE", "quantity": "1", "legs": [leg]},
        {"symbol": "SPY", "option_strategy": "SINGLE", "quantity": "3",
         "legs": [{**leg, "option_exercise_price": "732"}]},
        {"symbol": "SPY", "option_strategy": "VERTICAL", "quantity": "2",
         "legs": [leg, {**leg, "option_exercise_price": "734"}]},
    ]
    account = SimpleNamespace(get_account_position=lambda _: httpx.Response(
        200, json=positions, request=httpx.Request("GET", "https://api.sandbox.webull.com")
    ))
    broker = WebullPaperBroker("account", lambda: SimpleNamespace(account_v2=account), None)

    assert broker.position("SPY261207C00733000") == 1
    assert broker.position("SPY261207C00732000") == 3
    assert broker.position("SPY261207C00734000") == 0


def test_live_gateway_requires_activation_and_journal_scope(tmp_path):
    import pytest

    from crier.webull_paper_orders import PaperOrders

    class Broker:
        attempts = 0

        def submit(self, order):
            self.attempts += 1
            return "mock-production-order"

    broker = Broker()
    db = tmp_path / "live.db"
    orders = PaperOrders(db, "live-account", broker, environment="production")
    headers = {"Authorization": "Bearer test-owner"}
    payload = dict(client_order_id="a" * 32, account_id="live-account", environment="production",
                   asset="stock", symbol="SPY", quantity=1, limit_price="1.00", side="buy")

    def gateway(enabled):
        return create_app(
            "gateway-token-" * 4, "live-account",
            lambda: [{"account_id": "live-account", "account_class": "INDIVIDUAL_CASH"}],
            orders=orders, verify_owner=lambda header: header == headers["Authorization"],
            environment="production", live_orders_enabled=enabled,
        )

    with TestClient(gateway(False)) as client:
        caps = client.get("/v1/capabilities", headers=headers).json()
        assert caps["environments"] == ["production"]
        assert caps["available"] is False
        assert client.get("/v1/connection?environment=production", headers=headers).json()["account_id"] == "live-account"
        assert client.post("/v1/orders", json=payload, headers=headers).status_code == 403
        assert broker.attempts == 0

    with TestClient(gateway(True)) as client:
        assert client.get("/v1/capabilities", headers=headers).json()["available"] is True
        assert client.get("/v1/connection?environment=sandbox", headers=headers).status_code == 400
        assert client.post("/v1/orders", json=payload).status_code == 401
        for wrong_scope in ({"environment": "sandbox"}, {"account_id": "other-account"}):
            assert client.post("/v1/orders", json={**payload, **wrong_scope}, headers=headers).status_code == 403
        assert broker.attempts == 0
        assert client.post("/v1/orders", json=payload, headers=headers).json()["status"] == "accepted"
        client.post("/v1/orders", json=payload, headers=headers)
        assert broker.attempts == 1

    with pytest.raises(ValueError, match="pinned"):
        PaperOrders(db, "live-account", broker)
    with pytest.raises(ValueError, match="pinned"):
        PaperOrders(db, "other-account", broker, environment="production")
    sandbox = tmp_path / "sandbox.db"
    PaperOrders(sandbox, "live-account", broker)
    with pytest.raises(ValueError, match="pinned"):
        PaperOrders(sandbox, "live-account", broker, environment="production")
