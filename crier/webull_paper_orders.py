"""Durable, account-bound Webull Personal Trading API order lifecycle."""

from contextlib import closing
from datetime import datetime
from decimal import Decimal
import json
import re
import sqlite3
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


TERMINAL = {"filled", "canceled", "rejected"}
STATUS = {
    "PENDING": "accepted", "SUBMITTED": "accepted", "PARTIAL_FILLED": "partially_filled",
    "FILLED": "filled", "CANCELLED": "canceled", "FAILED": "rejected",
    "REJECTED": "rejected",
}


WebullEnvironment = Literal["sandbox", "production"]


class PaperOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    client_order_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    account_id: str = Field(min_length=1, max_length=128)
    environment: WebullEnvironment
    asset: Literal["stock", "option"]
    symbol: str = Field(pattern=r"^[A-Z][A-Z0-9.\-]{0,20}$")
    quantity: int = Field(ge=1, le=1000)
    limit_price: str = Field(pattern=r"^[0-9]{1,6}(\.[0-9]{1,4})?$")
    side: Literal["buy", "sell"]


class OrderRefused(ValueError):
    pass


class OrderMissing(ValueError):
    pass


class DefiniteRejection(ValueError):
    pass


def whole(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
        raise ValueError("Invalid whole-unit quantity")
    return int(amount)


def option_parts(symbol):
    match = re.fullmatch(r"([A-Z]{1,6})([0-9]{6})([CP])([0-9]{8})", symbol)
    if not match:
        raise OrderRefused("Use an exact standard OCC option symbol")
    root, expiry, right, strike = match.groups()
    if int(strike) == 0:
        raise OrderRefused("Option strike must be positive")
    try:
        date = datetime.strptime("20" + expiry, "%Y%m%d").date().isoformat()
    except ValueError as exc:
        raise OrderRefused("Invalid option expiration") from exc
    return root, date, "CALL" if right == "C" else "PUT", Decimal(strike) / 1000


def receipt_for(order, status="unknown", broker_id=None, filled=0, average=None):
    return dict(client_order_id=order.client_order_id, broker_order_id=broker_id,
                status=status, filled_quantity=filled, average_fill_price=average)


class PaperOrders:
    def __init__(self, path, account_id, broker, stocks=("SPY", "AAPL"), *, environment="sandbox"):
        self.path, self.account_id, self.broker, self.stocks = path, account_id, broker, tuple(stocks)
        self.environment = environment
        self.lock = Lock()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS webull_journal_scope (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                environment TEXT NOT NULL, account TEXT NOT NULL)""")
            scope = db.execute("SELECT environment, account FROM webull_journal_scope").fetchone()
            if scope is None:
                legacy = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_orders'"
                ).fetchone()
                if legacy and (environment != "sandbox" or db.execute(
                    "SELECT 1 FROM paper_orders WHERE account <> ? LIMIT 1", (account_id,)
                ).fetchone()):
                    raise ValueError("Use a separate order journal for this Webull environment and account")
                db.execute("INSERT INTO webull_journal_scope VALUES (1, ?, ?)", (environment, account_id))
            elif scope != (environment, account_id):
                raise ValueError("Webull order journal is pinned to a different environment or account")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_orders (
                id TEXT PRIMARY KEY, account TEXT NOT NULL, symbol TEXT NOT NULL,
                side TEXT NOT NULL, order_json TEXT NOT NULL, receipt_json TEXT NOT NULL,
                cancel_requested INTEGER NOT NULL DEFAULT 0)""")

    def _load(self, db, identifier):
        row = db.execute("SELECT order_json,receipt_json,cancel_requested FROM paper_orders WHERE id=? AND account=?",
                         (identifier, self.account_id)).fetchone()
        if not row:
            raise OrderMissing("Order has no local journal entry")
        return PaperOrder.model_validate_json(row[0]), json.loads(row[1]), bool(row[2])

    def _save(self, db, identifier, receipt):
        with db:
            db.execute("UPDATE paper_orders SET receipt_json=? WHERE id=? AND account=?",
                       (json.dumps(receipt), identifier, self.account_id))
        return receipt

    def _lookup(self, db, order, previous):
        if previous["status"] in TERMINAL:
            return previous
        try:
            receipt = self.broker.lookup(order)
            if receipt["client_order_id"] != order.client_order_id:
                raise ValueError("Different client order ID")
            if previous["broker_order_id"] and receipt["broker_order_id"] != previous["broker_order_id"]:
                raise ValueError("Different broker order ID")
            filled = whole(receipt["filled_quantity"])
            if not previous["filled_quantity"] <= filled <= order.quantity:
                raise ValueError("Contradictory fill quantity")
            status = receipt["status"]
            if (status not in (*TERMINAL, "accepted", "partially_filled")
                    or (status == "filled" and filled != order.quantity)
                    or (status == "rejected" and filled)):
                raise ValueError("Contradictory order status")
        except Exception:
            return {**previous, "status": "unknown"}
        return self._save(db, order.client_order_id, receipt)

    def submit(self, order):
        if (order.environment != self.environment or order.account_id != self.account_id
                or not 0 < Decimal(order.limit_price) <= 100000):
            raise OrderRefused("Order is outside the configured Webull account or price range")
        if order.asset == "option":
            option_parts(order.symbol)
        elif order.symbol not in self.stocks:
            raise OrderRefused("Stock is outside the configured symbols")
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            try:
                saved, previous, _ = self._load(db, order.client_order_id)
            except OrderMissing:
                pass
            else:
                if saved != order:
                    raise OrderRefused("Client order ID is already bound to a different order")
                return self._lookup(db, saved, previous)
            if order.side == "sell":
                rows = db.execute("SELECT side, order_json,receipt_json FROM paper_orders WHERE account=? AND symbol=?",
                                  (self.account_id, order.symbol))
                tracked = 0
                for side, body, state in rows:
                    receipt = json.loads(state)
                    quantity = receipt["filled_quantity"]
                    if side == "sell":
                        quantity = quantity if receipt["status"] in TERMINAL else json.loads(body)["quantity"]
                        tracked -= quantity
                    else:
                        tracked += quantity
                if tracked < order.quantity or self.broker.position(order.symbol) < order.quantity:
                    raise OrderRefused("Insufficient verified long position")
            initial = receipt_for(order)
            with db:
                db.execute("INSERT INTO paper_orders(id,account,symbol,side,order_json,receipt_json) VALUES (?,?,?,?,?,?)",
                           (order.client_order_id, order.account_id, order.symbol, order.side,
                            order.model_dump_json(), json.dumps(initial)))
            if hasattr(self.broker, "validate_contract"):
                try:
                    self.broker.validate_contract(order)
                except Exception:
                    # This process has not called the submit endpoint.
                    return self._save(db, order.client_order_id, receipt_for(order, "rejected"))
            try:
                broker_id = self.broker.submit(order)
            except DefiniteRejection:
                return self._save(db, order.client_order_id, receipt_for(order, "rejected"))
            except Exception:
                return initial
            if not broker_id:
                return initial
            return self._save(db, order.client_order_id, receipt_for(order, "accepted", broker_id))

    def lookup(self, identifier):
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            order, receipt, _ = self._load(db, identifier)
            return self._lookup(db, order, receipt)

    def cancel(self, identifier):
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            order, receipt, attempted = self._load(db, identifier)
            receipt = self._lookup(db, order, receipt)
            if attempted or receipt["status"] not in ("accepted", "partially_filled"):
                return receipt
            with db:
                db.execute("UPDATE paper_orders SET cancel_requested=1 WHERE id=? AND account=?",
                           (identifier, self.account_id))
            try:
                self.broker.cancel(order)
            except Exception:
                return {**receipt, "status": "unknown"}
            return self._lookup(db, order, receipt)


class WebullPaperBroker:
    def __init__(self, account, trade, instruments):
        self.account, self.trade, self.instruments = account, trade, instruments

    @staticmethod
    def payload(response):
        response.raise_for_status()
        return response.json()

    def validate_contract(self, order):
        if order.asset != "option":
            return
        result = self.payload(self.instruments.list_option_contracts(option_symbols=order.symbol))
        matches = [row for row in result["data"] if row["symbol"] == order.symbol]
        root, expiry, right, strike = option_parts(order.symbol)
        if len(matches) != 1:
            raise OrderRefused("Webull could not verify the exact option contract")
        row = matches[0]
        if (row.get("root_symbol") != root or row.get("underlying_symbol") != root
                or row.get("expiration_date") != expiry or row.get("option_type") != right
                or Decimal(row["strike_price"]) != strike or Decimal(row["multiplier"]) != 100
                or row.get("status") != "LISTING"):
            raise OrderRefused("Webull contract is adjusted, unavailable, or mismatched")

    def _ticket(self, order):
        side = order.side.upper()
        ticket = dict(client_order_id=order.client_order_id, combo_type="NORMAL", order_type="LIMIT",
                      limit_price=order.limit_price, quantity=str(order.quantity), side=side,
                      time_in_force="DAY", entrust_type="QTY", market="US", support_trading_session="CORE",
                      symbol=order.symbol, instrument_type="EQUITY")
        if order.asset == "option":
            root, expiry, right, strike = option_parts(order.symbol)
            ticket.update(symbol=root, instrument_type="OPTION", option_strategy="SINGLE",
                          position_intent="SELL_TO_CLOSE" if order.side == "sell" else "BUY_TO_OPEN",
                          legs=[dict(symbol=root, market="US", instrument_type="OPTION", side=side,
                                     quantity=str(order.quantity), option_type=right,
                                     option_expire_date=expiry, strike_price=format(strike, "f"))])
        return ticket

    def submit(self, order):
        try:
            payload = self.payload(self.trade().order_v3.place_order(self.account, [self._ticket(order)]))
        except Exception as exc:
            if getattr(exc, "error_code", None) == "OPENAPI_ETF_OPTION_CAN_NOT_TRADING_FOR_FIXGW_NOT_READY":
                raise DefiniteRejection() from exc
            raise
        rows = payload.get("orders", []) if isinstance(payload, dict) else payload
        if isinstance(payload, dict) and payload.get("client_order_id") == order.client_order_id:
            rows = [payload]
        matches = [row for row in rows if row.get("client_order_id") == order.client_order_id]
        if len(matches) == 1 and isinstance(matches[0].get("order_id"), str):
            return matches[0]["order_id"]
        return None

    def lookup(self, order):
        payload = self.payload(self.trade().order_v3.get_order_detail(self.account, order.client_order_id))
        rows = payload["orders"]
        if len(rows) != 1 or payload.get("account_id", self.account) != self.account:
            raise ValueError("Expected one account-bound broker order")
        row = rows[0]
        if (row["client_order_id"] != order.client_order_id or row["side"] != order.side.upper()
                or whole(row["total_quantity"]) != order.quantity
                or Decimal(row["limit_price"]) != Decimal(order.limit_price)
                or not isinstance(row["order_id"], str) or not row["order_id"]):
            raise ValueError("Broker order identity mismatch")
        if order.asset == "option":
            root, expiry, right, strike = option_parts(order.symbol)
            leg, = row["legs"]
            if (leg["symbol"] not in (root, order.symbol) or leg["option_expire_date"] != expiry
                    or leg["option_type"] != right or Decimal(leg["strike_price"]) != strike):
                raise ValueError("Broker option leg mismatch")
        elif row["symbol"] != order.symbol:
            raise ValueError("Broker symbol mismatch")
        filled = whole(row.get("filled_quantity") or "0")
        average = format(Decimal(row["filled_price"]), "f") if filled and row.get("filled_price") else None
        return receipt_for(order, STATUS[row["status"]], row["order_id"], filled, average)

    def position(self, symbol):
        positions = self.payload(self.trade().account_v2.get_account_position(self.account))
        if not isinstance(positions, list):
            raise ValueError("Unexpected Webull positions response")
        if not re.fullmatch(r"[A-Z]{1,6}[0-9]{6}[CP][0-9]{8}", symbol):
            return sum(whole(row["quantity"]) for row in positions if row.get("symbol") == symbol and not row.get("legs"))
        root, expiry, right, strike = option_parts(symbol)
        quantity = 0
        for row in positions:
            legs = row.get("legs", [])
            if row.get("option_strategy") != "SINGLE" or len(legs) != 1:
                continue
            leg, = legs
            if (leg.get("symbol") in (root, symbol) and leg.get("option_expire_date") == expiry
                    and leg.get("option_type") == right and Decimal(leg["option_exercise_price"]) == strike
                    and Decimal(leg["option_contract_multiplier"]) == 100):
                # Webull can report contract quantity on the parent of a single-leg position.
                quantity += whole(leg["quantity"] if "quantity" in leg else row["quantity"])
        return quantity

    def cancel(self, order):
        self.payload(self.trade().order_v3.cancel_order(self.account, order.client_order_id))
