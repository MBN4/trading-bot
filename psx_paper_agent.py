"""Unattended, single-symbol PSX paper trader using the pyPSX paper API.

Live trading is intentionally impossible in this module: the API host is
fixed to pyPSX's paper host, and credentials must be a PK_ paper key.
"""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from agent import signal


PAPER_API = "https://paper-api.pypsx.com"
# Pakistan uses UTC+05:00 year-round; fixed offset works on the system Python
# commonly shipped by supported Ubuntu LTS releases (including Python 3.8).
PKT = timezone(timedelta(hours=5), "PKT")
STATE_VERSION = 1
MAX_CAPITAL = 500.0
DEFAULT_CAPITAL = MAX_CAPITAL
FAST_WINDOW = 5
SLOW_WINDOW = 20
# Blocks a new buy after a larger close-to-close equity drop; not a stop-loss.
MAX_DAILY_LOSS = 0.03
OPEN_ORDER_STATUSES = {"QUEUED", "NEW", "PENDING", "OPEN", "PARTIALLY_FILLED",
                       "PARTIAL", "PENDING_CANCEL"}
ALERT_WEBHOOK_ENV = "PSX_AGENT_ALERT_WEBHOOK_URL"
MIN_CDC_PER_ORDER = 5.0
DEFAULT_COMMISSION_RATE = 0.0015
EXTRA_FEE_RESERVE_RATE = 0.02
UNKNOWN_ORDER_GRACE_SECONDS = 120
# Tolerate brief network blips, then alert and keep reminding while failing.
FAILURE_ALERT_THRESHOLD = 3
FAILURE_ALERT_REPEAT_SECONDS = 6 * 60 * 60


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def checksum(value):
    body = dict(value)
    body.pop("checksum", None)
    return hashlib.sha256(canonical(body).encode("ascii")).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False,
                                     encoding="utf-8") as temporary:
        json.dump(value, temporary, indent=2, sort_keys=True)
        temporary.write("\n")
        temporary.flush()
        os.fsync(temporary.fileno())
        temporary_path = Path(temporary.name)
    temporary_path.replace(path)
    directory_fd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


@contextmanager
def state_lock(path):
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(f"Agent state is already locked: {lock_path}") from exc
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def read_state(path, *, allow_halted=False):
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read agent state: {exc}") from exc
    if not isinstance(state, dict) or state.get("version") != STATE_VERSION:
        raise RuntimeError("Unsupported or malformed agent state")
    if state.get("checksum") != checksum(state):
        raise RuntimeError("Agent state checksum mismatch; stop and restore a known-good copy")
    if state.get("mode") != "psx_paper_only":
        raise RuntimeError("Unsupported agent mode; only psx_paper_only is allowed")
    if state.get("fast") != FAST_WINDOW or state.get("slow") != SLOW_WINDOW:
        raise RuntimeError("Unsupported SMA windows; the PSX paper agent is fixed to 5/20")
    capital_limit = state.get("capital_limit")
    if (isinstance(capital_limit, bool) or not isinstance(capital_limit, (int, float))
            or not math.isfinite(capital_limit)
            or not (0 < capital_limit <= MAX_CAPITAL)):
        raise RuntimeError("Agent state capital limit is outside the PKR 500 paper cap")
    # Absent in state files created before the daily-loss block existed.
    last_equity = state.get("last_equity")
    if last_equity is not None and (
            isinstance(last_equity, bool) or not isinstance(last_equity, (int, float))
            or not math.isfinite(last_equity) or last_equity < 0):
        raise RuntimeError("Agent state has an invalid last equity value")
    if state.get("halted") and not allow_halted:
        raise RuntimeError("Agent is halted: " + state.get("halt_reason", "unknown reason"))
    return state


def save_state(path, state):
    state["updated_at"] = datetime.now(PKT).isoformat()
    state["checksum"] = checksum(state)
    atomic_json(path, state)


def record(state, kind, **fields):
    item = {"at": datetime.now(PKT).isoformat(), "type": kind, **fields}
    state.setdefault("events", []).append(item)
    # Keep state bounded while retaining a useful recent audit trail.
    state["events"] = state["events"][-2000:]
    return item


def send_alert(event, message, **fields):
    """Best-effort optional webhook alert; never changes trading state."""
    url = os.environ.get(ALERT_WEBHOOK_ENV, "").strip()
    if not url:
        return False
    if not (url.startswith("https://") or url.startswith("http://")):
        print("WARNING: alert webhook must be an http(s) URL; skipping",
              file=sys.stderr, flush=True)
        return False
    payload = {
        "source": "trading-bot-psx-paper-agent",
        "event": event,
        "message": message,
        "at": datetime.now(PKT).isoformat(),
    }
    payload.update(fields)
    payload["text"] = f"[PSX paper] {event}: {message}"
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "User-Agent": "trading-bot-psx-paper-agent/1.0"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=5) as response:
            response.read(1024)
        return True
    except Exception as exc:
        print(f"WARNING: alert delivery failed ({type(exc).__name__}); "
              "trading state is unchanged", file=sys.stderr, flush=True)
        return False


class CycleFailureMonitor:
    """Alert when unattended cycles keep failing; never touches trading state."""

    def __init__(self, symbol=None):
        self.symbol = symbol
        self.failures = 0
        self.last_alert = None

    def failure(self, error):
        self.failures += 1
        if self.failures < FAILURE_ALERT_THRESHOLD:
            return
        now = time.monotonic()
        if (self.last_alert is not None
                and now - self.last_alert < FAILURE_ALERT_REPEAT_SECONDS):
            return
        # An undelivered alert is retried on the next failed cycle: the outage
        # that stops the agent may also be blocking the webhook.
        if send_alert("AGENT_CYCLE_FAILING",
                      f"{self.failures} consecutive cycles failed; latest error: {error}",
                      symbol=self.symbol, consecutive_failures=self.failures):
            self.last_alert = now

    def success(self):
        if self.failures >= FAILURE_ALERT_THRESHOLD:
            send_alert("AGENT_RECOVERED",
                       f"Cycle succeeded after {self.failures} consecutive failures",
                       symbol=self.symbol, consecutive_failures=self.failures)
        self.failures = 0
        self.last_alert = None


def finite_number(value, name):
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Provider returned invalid {name}") from exc
    if not math.isfinite(result):
        raise RuntimeError(f"Provider returned non-finite {name}")
    return result


class ProviderError(RuntimeError):
    def __init__(self, message, *, ambiguous=False):
        super().__init__(message)
        self.ambiguous = ambiguous


class PyPSXPaperClient:
    """Small REST client constrained to the paper host and PK_ keys."""

    def __init__(self, key_id=None, secret=None):
        self.key_id = key_id or os.environ.get("PYPSX_API_KEY_ID", "")
        self.secret = secret or os.environ.get("PYPSX_API_SECRET_KEY", "")
        if not self.key_id.startswith("PK_"):
            raise ProviderError("Set a pyPSX paper key in PYPSX_API_KEY_ID (it must start with PK_)")
        if not self.secret:
            raise ProviderError("Set PYPSX_API_SECRET_KEY in the local service environment")
        self._last_request = 0.0

    def request(self, method, path, *, query=None, body=None):
        url = PAPER_API + path
        if query:
            url += "?" + urlencode(query)
        payload = None if body is None else json.dumps(body).encode("utf-8")
        headers = {
            "PYPSX-API-KEY-ID": self.key_id,
            "PYPSX-API-SECRET-KEY": self.secret,
            "User-Agent": "trading-bot-psx-paper-agent/1.0",
        }
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if method == "POST" and path == "/orders":
            headers["X-Trading-Mode"] = "paper"

        # The provider documents an account/order rate limit of one request
        # per second after its initial burst. Keep all authenticated calls
        # under that ceiling.
        wait = 1.05 - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

        request = Request(url, data=payload, headers=headers, method=method)
        try:
            with urlopen(request, timeout=20) as response:
                raw = response.read()
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            ambiguous = method == "POST" and exc.code >= 500
            raise ProviderError(f"pyPSX HTTP {exc.code}: {detail}", ambiguous=ambiguous) from exc
        except (URLError, TimeoutError, OSError) as exc:
            # GETs are safe to retry on the next poll. A timed-out POST may
            # have been accepted, so the persisted intent must be reconciled.
            raise ProviderError(f"pyPSX request failed: {exc}", ambiguous=method == "POST") from exc
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError as exc:
            raise ProviderError("pyPSX returned invalid JSON", ambiguous=method == "POST") from exc

    @staticmethod
    def rows(payload, *keys):
        rows = None
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, dict):
            for key in keys:
                value = payload.get(key)
                if isinstance(value, list):
                    rows = value
                    break
            if rows is None and isinstance(payload.get("data"), list):
                rows = payload["data"]
        if not isinstance(rows, list) or not all(isinstance(item, dict) for item in rows):
            raise ProviderError("pyPSX returned an unexpected or malformed list response")
        return rows

    def accounts(self):
        return self.rows(self.request("GET", "/accounts"), "accounts")

    def market_status(self):
        payload = self.request("GET", "/market/status")
        if not isinstance(payload, dict):
            raise ProviderError("pyPSX returned an unexpected market status")
        return payload

    def daily_history(self, symbol, start_day, end_day):
        payload = self.request(
            "GET", f"/historical/{symbol}",
            query={"start": str(start_day), "end": str(end_day),
                   "interval": "1d", "adjust_splits": "true"})
        rows = self.rows(payload, "data", "candles")
        result = []
        for row in rows:
            if not isinstance(row, dict):
                raise ProviderError("pyPSX historical rows must be objects")
            try:
                day = date.fromisoformat(str(row["date"])[:10])
                close = finite_number(row["close"], "daily close")
                open_price = finite_number(row.get("open", close), "daily open")
                volume = finite_number(row.get("volume", 0), "daily volume")
            except (KeyError, ValueError, RuntimeError) as exc:
                raise ProviderError(f"Malformed pyPSX daily row: {exc}") from exc
            if min(open_price, close) <= 0 or volume < 0:
                raise ProviderError("pyPSX history contains invalid prices or volume")
            try:
                high_price = (finite_number(row["high"], "daily high")
                              if row.get("high") is not None else None)
                low_price = (finite_number(row["low"], "daily low")
                             if row.get("low") is not None else None)
            except RuntimeError as exc:
                raise ProviderError(f"Malformed pyPSX daily row: {exc}") from exc
            if high_price is not None and high_price < max(open_price, close):
                raise ProviderError("pyPSX history contains a high below open/close")
            if low_price is not None and (low_price <= 0
                                          or low_price > min(open_price, close)):
                raise ProviderError("pyPSX history contains a low above open/close")
            result.append({"date": str(day), "open": open_price,
                           "close": close, "volume": volume})
        result.sort(key=lambda item: item["date"])
        if any(a["date"] >= b["date"] for a, b in zip(result, result[1:])):
            raise ProviderError("pyPSX history contains duplicate or unsorted dates")
        return result

    def snapshot(self, symbol):
        payload = self.request("GET", f"/market/snapshot/{symbol}")
        if not isinstance(payload, dict):
            raise ProviderError("pyPSX returned an unexpected quote snapshot")
        return payload

    def positions(self):
        return self.rows(self.request("GET", "/positions"), "positions")

    def orders(self):
        return self.rows(self.request("GET", "/orders"), "orders")

    def place_limit_order(self, account_id, symbol, side, quantity, limit_price):
        return self.request("POST", "/orders", body={
            "account_id": account_id,
            "symbol": symbol,
            "quantity": quantity,
            "side": side,
            "order_type": "LIMIT",
            "limit_price": limit_price,
        })


def get_symbol_position(positions, symbol):
    matches = [item for item in positions if str(item.get("symbol", "")).upper() == symbol]
    if len(matches) > 1:
        raise ProviderError(f"Multiple provider positions returned for {symbol}")
    if not matches:
        return 0.0
    item = matches[0]
    value = finite_number(item.get("quantity", item.get("qty", 0)), "position quantity")
    if value < 0:
        raise ProviderError("Provider returned a negative position quantity")
    rounded = round(value)
    if abs(value - rounded) > 1e-6:
        raise ProviderError("Provider returned a fractional PSX share quantity")
    return float(rounded)


def get_order_id(order):
    if not isinstance(order, dict):
        raise ProviderError("Provider returned a malformed order object")
    value = order.get("order_id", order.get("id"))
    return "" if value is None else str(value)


def order_matches_intent(order, intent):
    if not isinstance(order, dict):
        return False
    created = str(order.get("created_at", ""))
    try:
        created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
        intent_at = datetime.fromisoformat(intent["created_at"])
        quantity = finite_number(order.get("quantity"), "order quantity")
    except (ValueError, TypeError, KeyError, RuntimeError):
        return False
    rounded_quantity = round(quantity)
    if abs(quantity - rounded_quantity) > 1e-6 or rounded_quantity != intent["quantity"]:
        return False
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=PKT)
    if intent_at.tzinfo is None:
        intent_at = intent_at.replace(tzinfo=PKT)
    age = (created_at - intent_at).total_seconds()
    if not (0 <= age <= UNKNOWN_ORDER_GRACE_SECONDS):
        return False
    if str(order.get("symbol", "")).upper() != intent["symbol"]:
        return False
    if str(order.get("side", "")).upper() != intent["side"]:
        return False
    if str(order.get("order_type", "")).upper() != "LIMIT":
        return False
    order_account = order.get("account_id")
    intent_account = intent.get("account_id")
    if (order_account not in (None, "") and intent_account not in (None, "")
            and str(order_account) != str(intent_account)):
        return False
    if order.get("limit_price") is not None and intent.get("limit_price") is not None:
        try:
            limit_price = finite_number(order["limit_price"], "limit price")
            intent_limit = finite_number(intent["limit_price"], "limit price")
        except RuntimeError:
            return False
        if abs(limit_price - intent_limit) > 0.005:
            return False
    return True


def estimated_order_fees(notional):
    cdc = max(MIN_CDC_PER_ORDER, notional * 0.000036)
    commission = notional * DEFAULT_COMMISSION_RATE
    # The extra reserve covers provider-specific small charges and rounding.
    return cdc + commission + notional * EXTRA_FEE_RESERVE_RATE


def safe_buy_quantity(cash, capital_limit, units, ask):
    if ask <= 0:
        return 0
    exposure_room = max(0.0, capital_limit - units * ask)
    budget = min(cash, exposure_room)
    quantity = int(budget // ask)
    while quantity > 0:
        notional = quantity * ask
        if notional + estimated_order_fees(notional) * 2 <= budget + 1e-9:
            return quantity
        quantity -= 1
    return 0


def completed_history(client, symbol, today):
    start = today - timedelta(days=180)
    rows = client.daily_history(symbol, start, today)
    return [row for row in rows if date.fromisoformat(row["date"]) < today]


def validate_history_prefix(state, history):
    stored = state["processed_bars"]
    incoming_by_date = {item["date"]: item for item in history}
    last_day = state["last_evaluated_date"]
    if last_day not in incoming_by_date:
        raise ProviderError("Provider history no longer includes the last processed candle")
    for item in stored:
        incoming = incoming_by_date.get(item["date"])
        if incoming is not None and incoming != item:
            raise ProviderError("Provider revised/backdated an already processed candle; refusing to trade")


def initialize(client, state_path, *, symbol, account_id, capital_limit=DEFAULT_CAPITAL,
               fast=FAST_WINDOW, slow=SLOW_WINDOW):
    if Path(state_path).exists():
        raise RuntimeError(f"State already exists: {state_path}")
    if not (0 < capital_limit <= MAX_CAPITAL):
        raise ValueError("The initial paper agent is hard-capped at PKR 500")
    if fast != FAST_WINDOW or slow != SLOW_WINDOW:
        raise ValueError("The PSX paper agent is fixed to the SMA 5/20 rule")
    accounts = client.accounts()
    if not any(str(item.get("account_id", item.get("id", ""))) == account_id
               for item in accounts):
        raise ValueError("--account-id is not present in the pyPSX paper accounts")
    if any(finite_number(item.get("quantity", item.get("qty", 0)), "position quantity") != 0
           for item in client.positions()):
        raise ValueError("Paper account already has positions; use a clean dedicated account")
    open_orders = [item for item in client.orders()
                   if str(item.get("status", "")).upper() in OPEN_ORDER_STATUSES]
    if open_orders:
        raise ValueError("Paper account has open orders; use a clean dedicated account")
    today = datetime.now(PKT).date()
    history = completed_history(client, symbol, today)
    if len(history) < SLOW_WINDOW:
        raise ValueError(f"Need at least {SLOW_WINDOW} completed daily candles; provider returned {len(history)}")
    state = {
        "version": STATE_VERSION,
        "mode": "psx_paper_only",
        "provider": "pyPSX paper API",
        "symbol": symbol,
        "account_id": account_id,
        "capital_limit": float(capital_limit),
        "initial_cash": float(capital_limit),
        "cash": float(capital_limit),
        "units": 0.0,
        "cost_basis": 0.0,
        "last_equity": float(capital_limit),
        "fast": FAST_WINDOW,
        "slow": SLOW_WINDOW,
        "last_evaluated_date": history[-1]["date"],
        "processed_bars": history[-180:],
        "pending": None,
        "halted": False,
        "halt_reason": None,
        "events": [],
    }
    save_state(state_path, state)
    return state


def halt(state, reason):
    state["halted"] = True
    state["halt_reason"] = reason
    record(state, "AGENT_HALTED", reason=reason)
    send_alert("AGENT_HALTED", reason, symbol=state.get("symbol"))


def reconcile_pending(client, state):
    pending = state.get("pending")
    if not pending or pending.get("kind") not in {"intent", "order"}:
        return False
    orders = client.orders()
    if pending["kind"] == "intent":
        matches = [item for item in orders if order_matches_intent(item, pending)]
        if len(matches) == 0:
            created = datetime.fromisoformat(pending["created_at"])
            if (datetime.now(PKT) - created.astimezone(PKT)).total_seconds() < UNKNOWN_ORDER_GRACE_SECONDS:
                return True
            halt(state, "Submitted order outcome is unknown; provider returned no matching order. No retry was sent.")
            return True
        if len(matches) != 1:
            halt(state, "Multiple provider orders match the unresolved intent; manual reconciliation is required.")
            return True
        pending["order_id"] = get_order_id(matches[0])
        pending["kind"] = "order"
        record(state, "ORDER_INTENT_RECONCILED", order_id=pending["order_id"])
        order = matches[0]
    else:
        order_id = pending["order_id"]
        matches = [item for item in orders if get_order_id(item) == order_id]
        if len(matches) != 1:
            halt(state, f"Provider order {order_id} is missing or ambiguous; manual reconciliation is required.")
            return True
        order = matches[0]

    cumulative_qty = finite_number(order.get("filled_qty", order.get("filled_quantity", 0)), "filled quantity")
    if cumulative_qty < 0:
        halt(state, "Provider returned a negative filled quantity")
        return True
    average = order.get("filled_avg_price", order.get("avg_fill_price"))
    if average is None and cumulative_qty > 0:
        halt(state, "Provider reports a fill without an average fill price")
        return True
    average = finite_number(average, "average fill price") if average is not None else 0.0
    if cumulative_qty > 0 and average <= 0:
        halt(state, "Provider reports a fill with a non-positive average fill price")
        return True
    previous_qty = float(pending.get("applied_qty", 0.0))
    previous_notional = float(pending.get("applied_notional", 0.0))
    cumulative_notional = cumulative_qty * average
    delta_qty = cumulative_qty - previous_qty
    delta_notional = cumulative_notional - previous_notional
    status = str(order.get("status", "")).upper()

    if delta_qty < -1e-9 or delta_notional < -1e-6:
        halt(state, "Provider fill totals moved backwards; manual reconciliation is required.")
        return True
    if delta_qty > 0:
        fees_total = order.get("total_fees", order.get("fees"))
        if fees_total is None:
            # Conservative fallback when an order response omits fee totals.
            fee_delta = estimated_order_fees(cumulative_notional) - float(pending.get("applied_fees", 0.0))
        else:
            fees_total = finite_number(fees_total, "order fees")
            if fees_total < 0:
                halt(state, "Provider returned negative order fees")
                return True
            fee_delta = max(0.0, fees_total - float(pending.get("applied_fees", 0.0)))
        if pending["side"] == "BUY":
            total_debit = delta_notional + fee_delta
            if total_debit > state["cash"] + 1e-6:
                halt(state, "Paper fill and fees exceed the local PKR 500 ledger cap")
                return True
            state["cash"] -= total_debit
            state["units"] += delta_qty
            state["cost_basis"] += total_debit
        else:
            if delta_qty > state["units"] + 1e-6:
                halt(state, "Provider sold more shares than the local ledger holds")
                return True
            average_cost = state["cost_basis"] / state["units"] if state["units"] else 0.0
            state["cash"] += delta_notional - fee_delta
            state["units"] -= delta_qty
            state["cost_basis"] = max(0.0, state["cost_basis"] - average_cost * delta_qty)
            if state["units"] < 1e-6:
                state["units"] = 0.0
                state["cost_basis"] = 0.0
        pending["applied_qty"] = cumulative_qty
        pending["applied_notional"] = cumulative_notional
        pending["applied_fees"] = (fees_total if fees_total is not None
                                    else estimated_order_fees(cumulative_notional))
        record(state, "FILL_RECONCILED", order_id=pending["order_id"],
               side=pending["side"], quantity=delta_qty,
               average_price=delta_notional / delta_qty,
               fees=fee_delta, status=status)

    if status in {"FILLED", "CANCELED", "CANCELLED", "REJECTED", "EXPIRED"}:
        if status == "FILLED" and cumulative_qty <= 0:
            halt(state, "Provider marked order FILLED but reported no filled quantity")
            return True
        if status != "FILLED" and cumulative_qty == 0:
            record(state, "ORDER_TERMINAL_NO_FILL", order_id=pending["order_id"], status=status)
            send_alert("ORDER_TERMINAL_NO_FILL",
                       f"Paper {pending['side']} order {pending['order_id']} ended {status} with no fill",
                       symbol=state.get("symbol"), order_id=pending["order_id"], status=status)
        state["pending"] = None
    return True


def submit_pending(client, state, market_status):
    pending = state.get("pending")
    if not pending or pending.get("kind") != "decision":
        return False
    if not market_status.get("is_open"):
        return False
    quote = client.snapshot(state["symbol"])
    timestamp_ms = quote.get("timestamp_ms")
    if timestamp_ms is None:
        record(state, "ORDER_DEFERRED", reason="quote_timestamp_missing")
        return False
    quote_age = time.time() - finite_number(timestamp_ms, "quote timestamp") / 1000
    if quote_age < -5 or quote_age > 90:
        record(state, "ORDER_DEFERRED", reason="quote_stale",
               quote_age_seconds=round(quote_age, 2))
        return False
    side = pending["side"]
    if side == "BUY":
        ask = quote.get("ask_price")
        if ask is None:
            ask = quote.get("price")
        if ask is None:
            record(state, "ORDER_DEFERRED", reason="no_live_ask")
            return False
        price = finite_number(ask, "ask price")
        if price <= 0:
            halt(state, "Invalid ask price for paper buy")
            return True
        units = safe_buy_quantity(state["cash"], state["capital_limit"], state["units"], price)
        if units < 1:
            record(state, "BUY_BLOCKED", reason="capital_below_one_share_plus_cost_reserve",
                   cash=state["cash"], capital_limit=state["capital_limit"], ask=price)
            state["pending"] = None
            return True
        gross = units * price
        if gross + estimated_order_fees(gross) * 2 > min(state["cash"], state["capital_limit"]) + 1e-6:
            record(state, "BUY_BLOCKED", reason="estimated_round_trip_cost_exceeds_cap", gross=gross)
            state["pending"] = None
            return True
        quantity = units
        limit_price = price
    else:
        if state["units"] < 1:
            halt(state, "Sell decision exists but local ledger has no shares")
            return True
        quantity = int(round(state["units"]))
        if abs(state["units"] - quantity) > 1e-6:
            halt(state, "Local ledger holds a fractional PSX share quantity")
            return True
        bid = quote.get("bid_price")
        if bid is None:
            bid = quote.get("price")
        if bid is None:
            record(state, "ORDER_DEFERRED", reason="no_live_bid")
            return False
        limit_price = finite_number(bid, "bid price")
        if limit_price <= 0 or quantity <= 0:
            halt(state, "Invalid share quantity or bid for paper sell")
            return True

    intent = {
        "kind": "intent",
        "symbol": state["symbol"],
        "account_id": state["account_id"],
        "side": side,
        "quantity": quantity,
        "order_type": "LIMIT",
        "limit_price": limit_price,
        "signal_date": pending["signal_date"],
        "created_at": datetime.now(PKT).isoformat(),
        "applied_qty": 0.0,
        "applied_notional": 0.0,
        "applied_fees": 0.0,
    }
    state["pending"] = intent
    record(state, "ORDER_INTENT_SAVED", symbol=state["symbol"], side=side,
           quantity=quantity, limit_price=limit_price,
           signal_date=pending["signal_date"])
    return intent


def run_cycle(client, state_path):
    with state_lock(state_path):
        state = read_state(state_path)
        today = datetime.now(PKT).date()
        market_status = client.market_status()

        if state.get("pending") and state["pending"].get("kind") in {"intent", "order"}:
            reconcile_pending(client, state)
            if state.get("halted"):
                save_state(state_path, state)
                raise RuntimeError(state["halt_reason"])
            save_state(state_path, state)
            if state.get("pending"):
                return {"action": "waiting_for_order", "pending": state["pending"]}

        history = completed_history(client, state["symbol"], today)
        validate_history_prefix(state, history)
        new_rows = [row for row in history if row["date"] > state["last_evaluated_date"]]
        pending_kind = (state.get("pending") or {}).get("kind")
        if pending_kind == "decision" and new_rows:
            reason = (f"Pending {state['pending']['side']} decision from "
                      f"{state['pending']['signal_date']} became stale because a later "
                      "completed candle arrived")
            halt(state, reason)
            save_state(state_path, state)
            raise RuntimeError(reason)
        if state.get("pending") is None and len(new_rows) > 1:
            reason = (f"{len(new_rows)} completed candles arrived since last evaluation on "
                      f"{state['last_evaluated_date']}; refusing to skip missed sessions")
            halt(state, reason)
            save_state(state_path, state)
            raise RuntimeError(reason)
        if state.get("pending") is None and len(new_rows) == 1:
            newest_day = new_rows[-1]["date"]
            closes = [row["close"] for row in history]
            target = signal(closes, state["fast"], state["slow"])
            equity = state["cash"] + state["units"] * closes[-1]
            previous_equity = state.get("last_equity")
            daily_loss = (previous_equity is not None
                          and equity < previous_equity * (1 - MAX_DAILY_LOSS))
            if state["units"] > 0 and not target:
                state["pending"] = {"kind": "decision", "side": "SELL", "signal_date": newest_day}
                record(state, "SIGNAL_ACCEPTED", side="SELL", signal_date=newest_day,
                       reason="sma_crossover_exit")
            elif state["units"] == 0 and target and daily_loss:
                record(state, "BUY_BLOCKED", side="BUY", signal_date=newest_day,
                       reason="daily_loss_circuit_breaker", equity=equity,
                       previous_equity=previous_equity, max_daily_loss=MAX_DAILY_LOSS)
            elif state["units"] == 0 and target:
                state["pending"] = {"kind": "decision", "side": "BUY", "signal_date": newest_day}
                record(state, "SIGNAL_ACCEPTED", side="BUY", signal_date=newest_day,
                       reason="sma_crossover_entry")
            else:
                record(state, "CANDLE_PROCESSED", date=newest_day,
                       action="HOLD", close=closes[-1])
            state["last_equity"] = equity
            state["last_evaluated_date"] = newest_day
            state["processed_bars"] = history[-180:]
            save_state(state_path, state)

        if (state.get("pending") or {}).get("kind") == "decision":
            intent = submit_pending(client, state, market_status)
            if isinstance(intent, dict):
                # A durable intent is on disk before the non-idempotent POST.
                save_state(state_path, state)
                try:
                    response = client.place_limit_order(
                        state["account_id"], state["symbol"], intent["side"],
                        intent["quantity"], intent["limit_price"])
                except ProviderError as exc:
                    if not exc.ambiguous:
                        state["pending"] = None
                        record(state, "ORDER_REJECTED", error=str(exc))
                        send_alert("ORDER_REJECTED", str(exc), symbol=state.get("symbol"),
                                   side=intent["side"])
                        save_state(state_path, state)
                        raise
                    record(state, "ORDER_SUBMISSION_AMBIGUOUS", error=str(exc))
                    send_alert("ORDER_SUBMISSION_AMBIGUOUS", str(exc),
                               symbol=state.get("symbol"), side=intent["side"])
                    save_state(state_path, state)
                    return {"action": "reconcile_next_poll", "error": str(exc)}
                try:
                    order_id = get_order_id(response)
                except ProviderError as exc:
                    record(state, "ORDER_SUBMISSION_AMBIGUOUS", error=str(exc))
                    send_alert("ORDER_SUBMISSION_AMBIGUOUS", str(exc),
                               symbol=state.get("symbol"), side=intent["side"])
                    save_state(state_path, state)
                    return {"action": "reconcile_next_poll", "error": str(exc)}
                if not order_id:
                    record(state, "ORDER_SUBMISSION_AMBIGUOUS",
                           error="Provider response omitted order_id")
                    send_alert("ORDER_SUBMISSION_AMBIGUOUS",
                               "Provider response omitted order_id",
                               symbol=state.get("symbol"), side=intent["side"])
                    save_state(state_path, state)
                    return {"action": "reconcile_next_poll", "response": response}
                state["pending"]["kind"] = "order"
                state["pending"]["order_id"] = order_id
                record(state, "PAPER_ORDER_SUBMITTED", order_id=order_id,
                       symbol=state["symbol"], side=intent["side"],
                       quantity=intent["quantity"], limit_price=intent["limit_price"])
            save_state(state_path, state)
        if state.get("halted"):
            save_state(state_path, state)
            raise RuntimeError(state["halt_reason"])
        remote_units = get_symbol_position(client.positions(), state["symbol"])
        if state.get("pending") is None and abs(remote_units - state["units"]) > 1e-6:
            halt(state, f"Provider position {remote_units} differs from local ledger {state['units']}")
            save_state(state_path, state)
            raise RuntimeError(state["halt_reason"])
        return {"action": "processed", "symbol": state["symbol"],
                "last_evaluated_date": state["last_evaluated_date"],
                "cash": round(state["cash"], 4), "units": state["units"],
                "pending": state.get("pending"), "market_session": market_status.get("session")}


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Create a clean, PKR 500-capped paper portfolio")
    init.add_argument("--symbol", required=True, help="One PSX listed share symbol")
    init.add_argument("--account-id", required=True, help="Dedicated pyPSX paper account ID")
    init.add_argument("--state", type=Path, required=True)
    init.add_argument("--capital-limit", type=float, default=DEFAULT_CAPITAL)
    init.add_argument("--fast", type=int, default=FAST_WINDOW)
    init.add_argument("--slow", type=int, default=SLOW_WINDOW)
    sub.add_parser("accounts", help="List paper account IDs for the configured PK_ key")
    run = sub.add_parser("run", help="Run one cycle or keep the agent running unattended")
    run.add_argument("--state", type=Path, required=True)
    run.add_argument("--poll-seconds", type=int, default=60)
    run.add_argument("--once", action="store_true")
    status = sub.add_parser("status", help="Show the local paper-agent state")
    status.add_argument("--state", type=Path, required=True)
    status.add_argument("--events", type=int, default=10,
                        help="Number of most recent audit events to print (default 10)")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "status":
            if args.events < 0:
                raise ValueError("--events must be non-negative")
            state = read_state(args.state, allow_halted=True)
            summary = {key: value for key, value in state.items()
                       if key not in {"processed_bars", "checksum", "events"}}
            summary["event_count"] = len(state.get("events", []))
            summary["events"] = (state.get("events", [])[-args.events:]
                                 if args.events else [])
            print(json.dumps(summary, indent=2))
            return 0
        client = PyPSXPaperClient()
        if args.command == "accounts":
            accounts = client.accounts()
            print(json.dumps([{
                "account_id": str(item.get("account_id", item.get("id", ""))),
                "name": item.get("name"),
                "type": item.get("type", item.get("account_type")),
            } for item in accounts], indent=2))
            return 0
        if args.command == "init":
            symbol = args.symbol.strip().upper()
            if not symbol.replace("-", "").replace("_", "").isalnum():
                raise ValueError("Invalid PSX symbol")
            with state_lock(args.state):
                state = initialize(client, args.state, symbol=symbol,
                                   account_id=args.account_id,
                                   capital_limit=args.capital_limit,
                                   fast=args.fast, slow=args.slow)
            print(json.dumps({"initialized": True, "mode": state["mode"],
                              "symbol": symbol, "capital_limit": state["capital_limit"],
                              "last_evaluated_date": state["last_evaluated_date"],
                              "paper_api": PAPER_API}, indent=2))
            return 0
        if args.poll_seconds < 10:
            raise ValueError("--poll-seconds must be at least 10")
        if args.once:
            try:
                print(json.dumps(run_cycle(client, args.state), sort_keys=True), flush=True)
            except (RuntimeError, ProviderError, OSError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr, flush=True)
                return 1
            return 0
        monitor = CycleFailureMonitor()
        while True:
            try:
                result = run_cycle(client, args.state)
            except Exception as exc:
                # Includes unexpected errors: crashing here would only make the
                # service restart in a loop that never raises an alert. Every
                # cycle reloads the last durable state, exactly as a restart does.
                error = f"{type(exc).__name__}: {exc}"
                print(f"ERROR: {error}", file=sys.stderr, flush=True)
                monitor.failure(error)
            else:
                print(json.dumps(result, sort_keys=True), flush=True)
                monitor.symbol = result.get("symbol", monitor.symbol)
                monitor.success()
            time.sleep(args.poll_seconds)
    except (OSError, ValueError, RuntimeError, ProviderError) as exc:
        parser.error(str(exc))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
