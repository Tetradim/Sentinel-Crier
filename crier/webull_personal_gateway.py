"""Owner-operated Webull Personal Trading API gateway for Crier mobile clients."""

import logging
import os
from pathlib import Path
import re
import secrets
from threading import Lock
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
import httpx
from pydantic import BaseModel, ConfigDict

from .lock import single_process
from .webull_paper_orders import OrderMissing, OrderRefused, PaperOrder, PaperOrders, WebullEnvironment, WebullPaperBroker


WEBULL_HOSTS = {"sandbox": "api.sandbox.webull.com", "production": "api.webull.com"}
GATEWAY_PORTS = {"sandbox": 8766, "production": 8767}


class PaperScope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    environment: WebullEnvironment
    account_id: str


def create_app(token, account_id, lookup_accounts, *, orders=None, verify_owner=None,
               environment="sandbox", live_orders_enabled=False):
    if environment not in WEBULL_HOSTS:
        raise ValueError("Unsupported Webull environment")
    if orders is not None and (orders.account_id != account_id or orders.environment != environment):
        raise ValueError("Gateway and order journal scopes differ")
    can_submit = orders is not None and (environment == "sandbox" or live_orders_enabled)
    if len(token) < 32 or not token.isascii() or not account_id.strip():
        raise ValueError("A strong gateway token and pinned Webull account ID are required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def respond(payload):
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    def owner(authorization):
        try:
            return verify_owner is not None and verify_owner(authorization)
        except Exception:
            return False

    def scope(authorization, requested_environment, account):
        if not owner(authorization):
            raise HTTPException(401, "Crier owner authorization required")
        if orders is None:
            raise HTTPException(503, "Webull order journal unavailable")
        if requested_environment != environment or account != account_id:
            raise HTTPException(403, "Webull account scope differs")

    def execute(action, *args):
        try:
            return respond(action(*args))
        except OrderMissing as exc:
            raise HTTPException(404, str(exc)) from None
        except OrderRefused as exc:
            raise HTTPException(409, str(exc)) from None
        except Exception:
            raise HTTPException(503, "Webull operation unavailable") from None

    @app.get("/v1/capabilities")
    def capabilities(authorization: str = Header(default="")):
        if not owner(authorization):
            raise HTTPException(401, "Crier owner authorization required")
        return respond(dict(available=can_submit, authorization_available=False,
                            environments=[environment], stocks=orders.stocks if orders else [],
                            options=orders is not None))

    @app.get("/v1/connection")
    def connection(environment_query: str = Query(default="", alias="environment"),
                   authorization: str = Header(default="")):
        device = authorization.isascii() and secrets.compare_digest(authorization, f"Bearer {token}")
        if not device and not owner(authorization):
            raise HTTPException(401, "Gateway authorization required")
        if environment_query != environment:
            raise HTTPException(400, "Select the configured Webull environment")
        try:
            accounts = lookup_accounts()
            matches = [account for account in accounts if account.get("account_id") == account_id]
            if len(matches) != 1:
                raise ValueError("Pinned account unavailable")
            account_class = matches[0].get("account_class")
            if account_class not in ("INDIVIDUAL_CASH", "INDIVIDUAL_MARGIN"):
                raise ValueError("Unsupported account class")
        except Exception:
            raise HTTPException(503, "Webull account unavailable") from None
        result = {"state": "connected", "environment": environment, "account_class": account_class}
        if not device:
            result["account_id"] = account_id
        return respond(result)

    @app.post("/v1/orders")
    def submit(order: PaperOrder, authorization: str = Header(default="")):
        scope(authorization, order.environment, order.account_id)
        if not can_submit:
            raise HTTPException(403, "Production order submission is disabled")
        return execute(orders.submit, order)

    @app.get("/v1/orders/{identifier}")
    def lookup(identifier: str, environment: str = "", account_id: str = "", authorization: str = Header(default="")):
        scope(authorization, environment, account_id)
        return execute(orders.lookup, identifier)

    @app.post("/v1/orders/{identifier}/cancel")
    def cancel(identifier: str, request: PaperScope, authorization: str = Header(default="")):
        scope(authorization, request.environment, request.account_id)
        return execute(orders.cancel, identifier)

    @app.get("/v1/positions/{symbol}")
    def position(symbol: str, environment: str = "", account_id: str = "", authorization: str = Header(default="")):
        scope(authorization, environment, account_id)
        if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,20}", symbol):
            raise HTTPException(400, "Invalid position symbol")
        return execute(lambda: {"symbol": symbol, "quantity": orders.broker.position(symbol)})

    return app


def supabase_owner(client, project, publishable_key, owner_id):
    if not re.fullmatch(r"[a-z]{20}", project) or str(UUID(owner_id)) != owner_id:
        raise ValueError("Configure the exact Supabase project and Crier owner UUID")
    endpoint = f"https://{project}.supabase.co/auth/v1/user"

    def verify(authorization):
        if not re.fullmatch(r"Bearer [A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", authorization):
            return False
        response = client.get(endpoint, headers={"apikey": publishable_key, "Authorization": authorization})
        if response.status_code != 200:
            return False
        user = response.json()
        return user.get("id") == owner_id and user.get("is_anonymous") is not True

    return verify


def main():
    import uvicorn
    from webull.core.client import ApiClient
    from webull.data.quotes.instrument import Instrument
    from webull.trade.trade_client import TradeClient

    environment = os.getenv("CRIER_WEBULL_ENVIRONMENT", "sandbox")
    if environment not in WEBULL_HOSTS:
        raise SystemExit("Select sandbox or production for the Webull gateway")
    production = environment == "production"
    broker_prefix = "WEBULL_LIVE" if production else "WEBULL"
    port = GATEWAY_PORTS[environment]
    settings = [os.getenv(name, "").strip() for name in (
        f"{broker_prefix}_APP_KEY", f"{broker_prefix}_APP_SECRET", f"{broker_prefix}_ACCOUNT_ID",
        "CRIER_WEBULL_GATEWAY_TOKEN",
    )]
    if not all(settings):
        raise SystemExit("Configure the selected Webull environment key, secret, account ID, and Crier gateway token")
    key, secret, account_id, token = settings
    api = ApiClient(key, secret, "us", connect_timeout=10, timeout=15)
    api.add_endpoint("us", WEBULL_HOSTS[environment])
    token_dir = os.getenv("CRIER_WEBULL_TOKEN_DIR", "").strip()
    if production and not token_dir:
        raise SystemExit("Use a dedicated SDK token directory in production")
    if token_dir:
        api.set_token_dir(token_dir)
    lock = Lock()
    trade = None

    with open(os.devnull, "w", encoding="utf-8") as log_sink, httpx.Client(
        timeout=5, follow_redirects=False, trust_env=False
    ) as auth:
        api.set_stream_logger(stream=log_sink, log_level=logging.CRITICAL + 1)

        def sdk():
            nonlocal trade
            with lock:
                if trade is None:
                    trade = TradeClient(api)
                return trade

        def lookup():
            return WebullPaperBroker.payload(sdk().account_v2.get_account_list())

        owner_settings = [os.getenv(name, "").strip() for name in (
            "CRIER_WEBULL_SUPABASE_PROJECT", "CRIER_WEBULL_SUPABASE_PUBLISHABLE_KEY",
            "CRIER_WEBULL_OWNER_ID", "CRIER_WEBULL_ORDER_DB"
        )]
        if not production and not any(owner_settings):
            uvicorn.run(create_app(token, account_id, lookup), host="127.0.0.1", port=port, access_log=False)
            return
        if not all(owner_settings):
            raise SystemExit("Configure the Crier owner, Supabase project and public key, and durable order DB together")
        project, public_key, owner_id, database = owner_settings
        check_owner = supabase_owner(auth, project, public_key, owner_id)
        local_worker = os.getenv("CRIER_WEBULL_LOCAL_WORKER_TOKEN", "").strip()
        if production and not local_worker:
            raise SystemExit("Configure a dedicated production loopback worker token")
        if local_worker and (not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", local_worker) or local_worker == token):
            raise SystemExit("Use a distinct private loopback worker token")

        def verifier(authorization):
            return (bool(local_worker) and authorization.isascii()
                    and secrets.compare_digest(authorization, "Bearer " + local_worker)) or check_owner(authorization)
        path = Path(database).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with single_process(path.with_suffix(path.suffix + ".lock")):
            broker = WebullPaperBroker(account_id, sdk, Instrument(api))
            orders = PaperOrders(path, account_id, broker, environment=environment)
            app = create_app(
                token, account_id, lookup, orders=orders, verify_owner=verifier, environment=environment,
                live_orders_enabled=os.getenv("CRIER_WEBULL_ENABLE_LIVE_ORDERS") == "true",
            )
            uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)


if __name__ == "__main__":
    main()
