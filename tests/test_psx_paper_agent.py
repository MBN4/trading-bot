import io
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psx_paper_agent as psx


def quote(price=80.0, *, bid=None, ask=None, timestamp_ms=None, age_seconds=0):
    timestamp = int(time.time() * 1000) - int(age_seconds * 1000)
    return {
        "price": price,
        "bid_price": (price - 0.5) if bid is None else bid,
        "ask_price": price if ask is None else ask,
        "timestamp_ms": timestamp if timestamp_ms is None else timestamp_ms,
    }


def initial_history(count=25, *, end_offset=3, price=80.0):
    today = datetime.now(psx.PKT).date()
    end = today - timedelta(days=end_offset)
    return [
        {
            "date": (end - timedelta(days=count - 1 - index)).isoformat(),
            "open": float(price),
            "close": float(price),
            "volume": 1000.0,
        }
        for index in range(count)
    ]


def next_day(row, days, *, close, open_price=None, volume=1000.0):
    day = datetime.fromisoformat(row["date"]).date() + timedelta(days=days)
    return {
        "date": day.isoformat(),
        "open": float(row["close"] if open_price is None else open_price),
        "close": float(close),
        "volume": float(volume),
    }


class FakeClient:
    def __init__(self, history, *, accounts=None, positions=None, orders=None,
                 market=None, quote_data=None):
        self.history = [dict(row) for row in history]
        self.accounts_data = list(accounts if accounts is not None
                                  else [{"account_id": "ACC1"}])
        self.positions_data = [dict(item) for item in (positions or [])]
        self.orders_data = [dict(item) for item in (orders or [])]
        self.market = dict(market if market is not None
                           else {"is_open": True, "session": "OPEN"})
        self.quote_data = dict(quote_data if quote_data is not None else quote())
        self.posts = []
        self.post_error = None
        self.post_response = None
        self.create_order_before_error = False
        self._order_sequence = 0

    def accounts(self):
        return [dict(item) for item in self.accounts_data]

    def daily_history(self, symbol, start_day, end_day):
        return [dict(row) for row in self.history
                if str(start_day) <= row["date"] <= str(end_day)]

    def positions(self):
        return [dict(item) for item in self.positions_data]

    def orders(self):
        return [dict(item) for item in self.orders_data]

    def snapshot(self, symbol):
        return dict(self.quote_data)

    def market_status(self):
        return dict(self.market)

    def _make_order(self, account_id, symbol, side, quantity, limit_price):
        self._order_sequence += 1
        order = {
            "order_id": f"ORD-{self._order_sequence}",
            "account_id": account_id,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "order_type": "LIMIT",
            "limit_price": float(limit_price),
            "status": "QUEUED",
            "filled_qty": 0.0,
            "filled_avg_price": None,
            "total_fees": 0.0,
            "created_at": datetime.now(psx.PKT).isoformat(),
        }
        self.orders_data.append(order)
        return order

    def place_limit_order(self, account_id, symbol, side, quantity, limit_price):
        call = {
            "account_id": account_id,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "limit_price": float(limit_price),
            "order_type": "LIMIT",
        }
        self.posts.append(call)
        if self.post_error is not None and not self.create_order_before_error:
            raise self.post_error
        if self.post_response is not None and self.post_error is None:
            return dict(self.post_response)
        order = self._make_order(account_id, symbol, side, quantity, limit_price)
        if self.post_error is not None:
            raise self.post_error
        return dict(order)


class PSXPaperAgentTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.state_path = Path(self.tempdir.name) / "agent.json"
        self.alerts = []
        patcher = patch.object(psx, "send_alert", side_effect=self._capture_alert)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _capture_alert(self, event, message, **fields):
        self.alerts.append((event, message, fields))
        return True

    def init_agent(self, client, **overrides):
        options = {"symbol": "OGDC", "account_id": "ACC1", "capital_limit": 100.0}
        options.update(overrides)
        return psx.initialize(client, self.state_path, **options)

    def load_state(self):
        return psx.read_state(self.state_path)

    def add_buy_candle(self, client, base=80.0, close=95.0):
        row = next_day(client.history[-1], 1, close=close)
        client.history.append(row)
        return row

    def submit_buy(self, *, price=80.0, base=80.0, close=95.0, quantity=None):
        history = initial_history(price=base)
        client = FakeClient(history, quote_data=quote(price, bid=price - 0.5, ask=price))
        self.init_agent(client)
        self.add_buy_candle(client, base=base, close=close)
        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "processed")
        return client, result

    def test_initialize_writes_checksummed_paper_state_with_fixed_rule(self):
        client = FakeClient(initial_history())
        state = psx.initialize(client, self.state_path, symbol="OGDC", account_id="ACC1")

        self.assertTrue(self.state_path.exists())
        loaded = self.load_state()
        self.assertEqual(loaded["mode"], "psx_paper_only")
        self.assertEqual(loaded["provider"], "pyPSX paper API")
        self.assertEqual((loaded["fast"], loaded["slow"]), (5, 20))
        self.assertEqual(loaded["capital_limit"], 500.0)
        self.assertEqual(loaded["cash"], 500.0)
        self.assertEqual(loaded["units"], 0.0)
        self.assertIsNone(loaded["pending"])
        self.assertFalse(loaded["halted"])
        self.assertEqual(loaded["last_evaluated_date"], state["last_evaluated_date"])
        self.assertEqual(len(loaded["processed_bars"]), 25)
        self.assertEqual(loaded["checksum"], psx.checksum(loaded))

    def test_initialize_rejects_existing_state_before_provider_calls(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        second = FakeClient(initial_history())
        with self.assertRaises(RuntimeError):
            psx.initialize(second, self.state_path, symbol="OGDC", account_id="ACC1")
        self.assertEqual(second.accounts.__self__.posts, [])
        self.assertEqual(second.posts, [])

    def test_initialize_rejects_unsafe_or_incomplete_configuration(self):
        cases = [
            ("capital cap", {"capital_limit": 500.01}, {}),
            ("zero capital", {"capital_limit": 0.0}, {}),
            ("non-fixed fast", {"fast": 4, "slow": 20}, {}),
            ("non-fixed slow", {"fast": 5, "slow": 30}, {}),
            ("account missing", {"account_id": "OTHER"}, {}),
            ("open position", {}, {"positions": [{"symbol": "OGDC", "qty": 1}]}),
            ("open queued order", {}, {"orders": [{"order_id": "OLD", "status": "QUEUED"}]}),
            ("open pending order", {}, {"orders": [{"order_id": "OLD", "status": "PENDING"}]}),
            ("short history", {}, {"history": initial_history(count=19)}),
        ]
        for name, options, client_options in cases:
            with self.subTest(name=name):
                state_path = Path(self.tempdir.name) / f"{name.replace(' ', '_')}.json"
                history = client_options.pop("history", initial_history())
                client = FakeClient(history, **client_options)
                account_id = options.pop("account_id", "ACC1")
                with self.assertRaises(ValueError):
                    psx.initialize(client, state_path, symbol="OGDC",
                                   account_id=account_id, **options)

    def test_read_state_refuses_tampering_bad_mode_or_unsupported_strategy(self):
        self.init_agent(FakeClient(initial_history()))

        raw = json.loads(self.state_path.read_text())
        raw["cash"] = 1000.0
        self.state_path.write_text(json.dumps(raw))
        with self.assertRaises(RuntimeError):
            self.load_state()

        raw = json.loads(self.state_path.read_text())
        raw["cash"] = 100.0
        raw["fast"], raw["slow"] = 4, 10
        raw["checksum"] = psx.checksum(raw)
        self.state_path.write_text(json.dumps(raw))
        with self.assertRaises(RuntimeError):
            self.load_state()

        raw["fast"], raw["slow"] = 5, 20
        raw["mode"] = "live"
        raw["checksum"] = psx.checksum(raw)
        self.state_path.write_text(json.dumps(raw))
        with self.assertRaises(RuntimeError):
            self.load_state()

        raw["mode"] = "psx_paper_only"
        raw["capital_limit"] = 500.01
        raw["checksum"] = psx.checksum(raw)
        self.state_path.write_text(json.dumps(raw))
        with self.assertRaises(RuntimeError):
            self.load_state()

    def test_halted_state_is_refused_for_trading_but_visible_to_status(self):
        self.init_agent(FakeClient(initial_history()))
        state = self.load_state()
        state["halted"] = True
        state["halt_reason"] = "manual review"
        psx.save_state(self.state_path, state)
        with self.assertRaises(RuntimeError):
            self.load_state()
        loaded = psx.read_state(self.state_path, allow_halted=True)
        self.assertTrue(loaded["halted"])
        self.assertEqual(loaded["halt_reason"], "manual review")

    def test_state_lock_prevents_concurrent_process_work(self):
        self.init_agent(FakeClient(initial_history()))
        with psx.state_lock(self.state_path):
            with self.assertRaises(RuntimeError):
                with psx.state_lock(self.state_path):
                    pass

    def test_default_capital_500_can_buy_one_ogdc_priced_share(self):
        history = initial_history(price=282.56)
        client = FakeClient(history, quote_data=quote(282.56, bid=282.0, ask=282.56))
        state = psx.initialize(client, self.state_path, symbol="OGDC", account_id="ACC1")
        self.assertEqual(state["capital_limit"], 500.0)
        self.assertEqual(state["cash"], 500.0)
        self.add_buy_candle(client, base=282.56, close=300.0)

        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "processed")
        state = self.load_state()
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(client.posts[0]["side"], "BUY")
        self.assertEqual(client.posts[0]["quantity"], 1)
        self.assertEqual(client.posts[0]["limit_price"], 282.56)
        self.assertEqual(state["pending"]["kind"], "order")

    def test_buy_then_sell_flow_updates_paper_ledger_and_never_duplicates(self):
        client, result = self.submit_buy()
        state = self.load_state()
        self.assertEqual(result["pending"]["kind"], "order")
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(client.posts[0]["side"], "BUY")
        self.assertEqual(client.posts[0]["quantity"], 1)
        self.assertEqual(client.posts[0]["limit_price"], 80.0)
        self.assertEqual(state["pending"]["kind"], "order")
        self.assertEqual(state["cash"], 100.0)
        self.assertEqual(state["units"], 0.0)

        order = client.orders_data[0]
        order.update(status="FILLED", filled_qty=1.0,
                     filled_avg_price=80.0, total_fees=5.12)
        client.positions_data = [{"symbol": "OGDC", "qty": 1}]
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertIsNone(state["pending"])
        self.assertAlmostEqual(state["cash"], 14.88)
        self.assertAlmostEqual(state["units"], 1.0)
        self.assertAlmostEqual(state["cost_basis"], 85.12)
        self.assertIn("FILL_RECONCILED", [event["type"] for event in state["events"]])

        sell_row = next_day(client.history[-1], 1, close=50.0)
        client.history.append(sell_row)
        client.quote_data = quote(79.0, bid=79.0, ask=79.5)
        psx.run_cycle(client, self.state_path)
        self.assertEqual(len(client.posts), 2)
        self.assertEqual(client.posts[1]["side"], "SELL")
        self.assertEqual(client.posts[1]["quantity"], 1)
        self.assertEqual(client.posts[1]["limit_price"], 79.0)
        sell_order = client.orders_data[1]
        sell_order.update(status="FILLED", filled_qty=1.0,
                          filled_avg_price=79.0, total_fees=5.2)
        client.positions_data = []
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertIsNone(state["pending"])
        self.assertAlmostEqual(state["cash"], 88.68)
        self.assertEqual(state["units"], 0.0)
        self.assertEqual(state["cost_basis"], 0.0)
        self.assertNotIn("AGENT_HALTED", [event["type"] for event in state["events"]])

    def sell_then_signal_buy(self, sell_price):
        """Buy, exit at sell_price, then complete a candle that signals a buy."""
        client, _ = self.submit_buy()
        client.orders_data[0].update(status="FILLED", filled_qty=1.0,
                                     filled_avg_price=80.0, total_fees=5.12)
        client.positions_data = [{"symbol": "OGDC", "qty": 1}]
        psx.run_cycle(client, self.state_path)
        # Equity falls from 100 to 64.88 here, yet the exit must still go out.
        client.history.append(next_day(client.history[-1], 1, close=50.0))
        client.quote_data = quote(30.0)
        psx.run_cycle(client, self.state_path)
        self.assertEqual([post["side"] for post in client.posts], ["BUY", "SELL"])
        self.assertAlmostEqual(self.load_state()["last_equity"], 64.88)
        client.orders_data[1].update(status="FILLED", filled_qty=1.0,
                                     filled_avg_price=sell_price, total_fees=5.2)
        client.positions_data = []
        client.history.append(next_day(client.history[-1], 1, close=200.0))
        return client

    def run_on_later_day(self, client, days=1):
        real_datetime = datetime

        class LaterDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return real_datetime.now(tz) + timedelta(days=days)

        with patch.object(psx, "datetime", LaterDatetime):
            return psx.run_cycle(client, self.state_path)

    def test_daily_loss_blocks_one_new_buy_but_not_exits(self):
        client = self.sell_then_signal_buy(sell_price=40.0)
        self.run_on_later_day(client)
        state = self.load_state()
        self.assertEqual(len(client.posts), 2)
        self.assertIsNone(state["pending"])
        blocked = state["events"][-1]
        self.assertEqual((blocked["type"], blocked["reason"]),
                         ("BUY_BLOCKED", "daily_loss_circuit_breaker"))
        self.assertAlmostEqual(blocked["previous_equity"], 64.88)
        self.assertAlmostEqual(state["last_equity"], 49.68)

        # Polling the same candle again must not retry the blocked buy, but
        # the next candle, with no further loss, may buy.
        self.run_on_later_day(client)
        self.assertEqual(len(client.posts), 2)
        client.history.append(next_day(client.history[-1], 1, close=200.0))
        self.run_on_later_day(client, days=2)
        self.assertEqual([post["side"] for post in client.posts], ["BUY", "SELL", "BUY"])

    def test_loss_below_three_percent_does_not_block_a_buy(self):
        client = self.sell_then_signal_buy(sell_price=53.9)  # about -2%
        self.run_on_later_day(client)
        self.assertEqual(client.posts[-1]["side"], "BUY")
        self.assertEqual(len(client.posts), 3)

    def test_state_without_equity_baseline_still_runs_and_gains_one(self):
        client = FakeClient(initial_history(), quote_data=quote(80.0))
        self.init_agent(client)
        state = self.load_state()
        del state["last_equity"]
        psx.save_state(self.state_path, state)
        self.add_buy_candle(client)
        psx.run_cycle(client, self.state_path)
        self.assertEqual(len(client.posts), 1)
        state = self.load_state()
        self.assertEqual(state["last_equity"], 100.0)
        state["last_equity"] = -1.0
        psx.save_state(self.state_path, state)
        with self.assertRaisesRegex(RuntimeError, "last equity"):
            self.load_state()

    def test_partial_fills_are_applied_once_and_accumulate(self):
        client, _ = self.submit_buy(price=40.0, base=40.0, close=48.0)
        self.assertEqual(client.posts[0]["quantity"], 2)

        order = client.orders_data[0]
        order.update(status="PARTIALLY_FILLED", filled_qty=1.0,
                     filled_avg_price=40.0, total_fees=5.1)
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "order")
        self.assertAlmostEqual(state["units"], 1.0)
        self.assertAlmostEqual(state["cash"], 54.9)
        self.assertAlmostEqual(state["cost_basis"], 45.1)

        order.update(status="FILLED", filled_qty=2.0,
                     filled_avg_price=40.0, total_fees=10.2)
        client.positions_data = [{"symbol": "OGDC", "qty": 2}]
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertIsNone(state["pending"])
        self.assertAlmostEqual(state["units"], 2.0)
        self.assertAlmostEqual(state["cash"], 9.8)
        self.assertAlmostEqual(state["cost_basis"], 90.2)
        fills = [event for event in state["events"] if event["type"] == "FILL_RECONCILED"]
        self.assertEqual([item["quantity"] for item in fills], [1.0, 1.0])

    def test_ambiguous_timeout_keeps_durable_intent_and_halts_after_grace(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        self.add_buy_candle(client)
        client.post_error = psx.ProviderError("timed out", ambiguous=True)

        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "reconcile_next_poll")
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "intent")
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(self.alerts[-1][0], "ORDER_SUBMISSION_AMBIGUOUS")

        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "waiting_for_order")
        self.assertEqual(len(client.posts), 1)

        state = self.load_state()
        state["pending"]["created_at"] = (
            datetime.now(psx.PKT) - timedelta(seconds=psx.UNKNOWN_ORDER_GRACE_SECONDS + 10)
        ).isoformat()
        psx.save_state(self.state_path, state)
        with self.assertRaises(RuntimeError):
            psx.run_cycle(client, self.state_path)
        state = psx.read_state(self.state_path, allow_halted=True)
        self.assertTrue(state["halted"])
        self.assertEqual(len(client.posts), 1)
        self.assertIn("AGENT_HALTED", [item[0] for item in self.alerts])

    def test_ambiguous_response_without_order_id_is_reconciled_not_retried(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        self.add_buy_candle(client)
        client.post_response = {"status": "QUEUED"}

        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "reconcile_next_poll")
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "intent")
        self.assertEqual(len(client.posts), 1)
        self.assertEqual(self.alerts[-1][0], "ORDER_SUBMISSION_AMBIGUOUS")
        self.assertIn("omitted order_id", self.alerts[-1][1])

        # The provider accepted the order despite the malformed response.
        client.orders_data.append({
            "order_id": "ORD-1", "account_id": "ACC1", "symbol": "OGDC",
            "side": "BUY", "quantity": 1, "order_type": "LIMIT",
            "limit_price": 80.0, "status": "QUEUED", "filled_qty": 0.0,
            "filled_avg_price": None, "total_fees": 0.0,
            "created_at": datetime.now(psx.PKT).isoformat(),
        })
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "order")
        self.assertEqual(state["pending"]["order_id"], "ORD-1")
        self.assertEqual(len(client.posts), 1)

    def test_ambiguous_timeout_reconciles_provider_order_without_duplicate_post(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        self.add_buy_candle(client)
        client.post_error = psx.ProviderError("timed out after accept", ambiguous=True)
        client.create_order_before_error = True

        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "reconcile_next_poll")
        self.assertEqual(len(client.orders_data), 1)
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "intent")

        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "waiting_for_order")
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "order")
        self.assertEqual(state["pending"]["order_id"], "ORD-1")
        self.assertEqual(len(client.posts), 1)
        self.assertIn("ORDER_INTENT_RECONCILED",
                      [event["type"] for event in state["events"]])

    def test_multiple_matching_orders_or_missing_order_halts(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        self.add_buy_candle(client)
        client.post_error = psx.ProviderError("timed out", ambiguous=True)
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        intent = state["pending"]
        created_at = datetime.now(psx.PKT).isoformat()
        base_order = {
            "account_id": intent["account_id"], "symbol": "OGDC", "side": "BUY",
            "quantity": 1, "order_type": "LIMIT", "limit_price": 80.0,
            "status": "QUEUED", "filled_qty": 0.0, "created_at": created_at,
        }
        client.orders_data = [dict(base_order, order_id="A"), dict(base_order, order_id="B")]
        with self.assertRaises(RuntimeError):
            psx.run_cycle(client, self.state_path)
        state = psx.read_state(self.state_path, allow_halted=True)
        self.assertTrue(state["halted"])
        self.assertIn("Multiple provider orders", state["halt_reason"])

        # A fresh agent whose known order disappears also halts.
        second_path = Path(self.tempdir.name) / "second.json"
        other = FakeClient(initial_history())
        psx.initialize(other, second_path, symbol="OGDC", account_id="ACC1",
                       capital_limit=100.0)
        self.add_buy_candle(other)
        psx.run_cycle(other, second_path)
        other.orders_data = []
        with self.assertRaises(RuntimeError):
            psx.run_cycle(other, second_path)
        state = psx.read_state(second_path, allow_halted=True)
        self.assertTrue(state["halted"])
        self.assertIn("missing or ambiguous", state["halt_reason"])

    def test_position_mismatch_halts(self):
        client, _ = self.submit_buy()
        order = client.orders_data[0]
        order.update(status="FILLED", filled_qty=1.0,
                     filled_avg_price=80.0, total_fees=5.12)
        client.positions_data = []
        with self.assertRaises(RuntimeError):
            psx.run_cycle(client, self.state_path)
        state = psx.read_state(self.state_path, allow_halted=True)
        self.assertTrue(state["halted"])
        self.assertIn("differs from local ledger", state["halt_reason"])
        self.assertEqual(len(client.posts), 1)

    def test_stale_then_fresh_quote_defers_and_then_submits_once(self):
        client = FakeClient(initial_history(), quote_data=quote(age_seconds=300))
        self.init_agent(client)
        self.add_buy_candle(client)
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "decision")
        self.assertEqual(len(client.posts), 0)
        deferred = [event for event in state["events"] if event["type"] == "ORDER_DEFERRED"]
        self.assertEqual(deferred[-1]["reason"], "quote_stale")

        client.quote_data = quote(80.0, bid=79.5, ask=80.0)
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "order")
        self.assertEqual(len(client.posts), 1)

    def test_missing_live_price_defers_without_losing_decision(self):
        client = FakeClient(initial_history(), quote_data={
            "price": None, "bid_price": None, "ask_price": None,
            "timestamp_ms": int(time.time() * 1000),
        })
        self.init_agent(client)
        self.add_buy_candle(client)
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertEqual(state["pending"]["kind"], "decision")
        self.assertEqual(len(client.posts), 0)
        deferred = [event for event in state["events"] if event["type"] == "ORDER_DEFERRED"]
        self.assertEqual(deferred[-1]["reason"], "no_live_ask")

    def test_invalid_ask_price_halts_instead_of_trading(self):
        client = FakeClient(initial_history(), quote_data=quote(0.0, bid=0.0, ask=0.0))
        self.init_agent(client)
        self.add_buy_candle(client)
        with self.assertRaises(RuntimeError):
            psx.run_cycle(client, self.state_path)
        state = psx.read_state(self.state_path, allow_halted=True)
        self.assertTrue(state["halted"])
        self.assertEqual(len(client.posts), 0)

    def test_buy_is_blocked_when_one_share_plus_round_trip_costs_exceed_cap(self):
        client = FakeClient(initial_history(), quote_data=quote(99.0, bid=98.5, ask=99.0))
        self.init_agent(client)
        self.add_buy_candle(client)
        result = psx.run_cycle(client, self.state_path)
        self.assertEqual(result["action"], "processed")
        state = self.load_state()
        self.assertIsNone(state["pending"])
        self.assertFalse(state["halted"])
        self.assertEqual(len(client.posts), 0)
        blocked = [event for event in state["events"] if event["type"] == "BUY_BLOCKED"]
        self.assertEqual(blocked[-1]["reason"], "capital_below_one_share_plus_cost_reserve")

    def test_missed_sessions_and_stale_decisions_halt_instead_of_skipping(self):
        # Two completed candles arrive between polls.
        client = FakeClient(initial_history())
        self.init_agent(client)
        first = next_day(client.history[-1], 1, close=95.0)
        second = next_day(first, 1, close=50.0)
        client.history.extend([first, second])
        with self.assertRaises(RuntimeError):
            psx.run_cycle(client, self.state_path)
        state = psx.read_state(self.state_path, allow_halted=True)
        self.assertTrue(state["halted"])
        self.assertIn("refusing to skip missed sessions", state["halt_reason"])
        self.assertEqual(len(client.posts), 0)

        # A pending decision that was not submitted becomes stale once a later candle arrives.
        other_path = Path(self.tempdir.name) / "stale.json"
        other = FakeClient(initial_history(), market={"is_open": False, "session": "CLOSED"})
        psx.initialize(other, other_path, symbol="OGDC", account_id="ACC1",
                       capital_limit=100.0)
        self.add_buy_candle(other)
        psx.run_cycle(other, other_path)
        self.assertEqual(psx.read_state(other_path)["pending"]["kind"], "decision")
        other.history.append(next_day(other.history[-1], 1, close=50.0))
        with self.assertRaises(RuntimeError):
            psx.run_cycle(other, other_path)
        state = psx.read_state(other_path, allow_halted=True)
        self.assertTrue(state["halted"])
        self.assertIn("became stale", state["halt_reason"])

    def test_revised_missing_or_malformed_history_fails_closed(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        original = [dict(row) for row in client.history]

        client.history = [dict(row) for row in original]
        client.history[3]["close"] = 999.0
        with self.assertRaises(psx.ProviderError):
            psx.run_cycle(client, self.state_path)
        self.assertFalse(self.load_state()["halted"])

        client.history = [dict(row) for row in original[:-1]]
        with self.assertRaises(psx.ProviderError):
            psx.run_cycle(client, self.state_path)
        self.assertFalse(self.load_state()["halted"])

    def test_noop_cycle_creates_no_events_or_duplicate_orders(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        psx.run_cycle(client, self.state_path)
        first = self.load_state()
        psx.run_cycle(client, self.state_path)
        second = self.load_state()
        self.assertEqual(first["events"], [])
        self.assertEqual(second["events"], [])
        self.assertEqual(len(client.posts), 0)

    def test_terminal_unfilled_order_alerts_and_clears_pending(self):
        client, _ = self.submit_buy()
        order = client.orders_data[0]
        order.update(status="REJECTED", filled_qty=0.0)
        psx.run_cycle(client, self.state_path)
        state = self.load_state()
        self.assertIsNone(state["pending"])
        self.assertFalse(state["halted"])
        types = [event["type"] for event in state["events"]]
        self.assertIn("ORDER_TERMINAL_NO_FILL", types)
        self.assertEqual(self.alerts[-1][0], "ORDER_TERMINAL_NO_FILL")

    def test_status_prints_bounded_recent_events(self):
        client = FakeClient(initial_history())
        self.init_agent(client)
        self.add_buy_candle(client)
        client.post_error = psx.ProviderError("timed out", ambiguous=True)
        psx.run_cycle(client, self.state_path)
        output = io.StringIO()
        with patch.object(sys, "argv", [
                "psx_paper_agent.py", "status", "--state", str(self.state_path),
                "--events", "1"]):
            with patch("sys.stdout", output):
                code = psx.main()
        self.assertEqual(code, 0)
        payload = json.loads(output.getvalue())
        self.assertNotIn("processed_bars", payload)
        self.assertNotIn("checksum", payload)
        self.assertEqual(payload["event_count"], len(payload["events"]) + 2)
        self.assertEqual(len(payload["events"]), 1)


class ProviderHelperTests(unittest.TestCase):
    def test_safe_buy_quantity_reserves_round_trip_costs(self):
        self.assertEqual(psx.safe_buy_quantity(100.0, 100.0, 0.0, 40.0), 2)
        self.assertEqual(psx.safe_buy_quantity(100.0, 100.0, 0.0, 80.0), 1)
        self.assertEqual(psx.safe_buy_quantity(100.0, 100.0, 0.0, 95.0), 0)
        self.assertEqual(psx.safe_buy_quantity(100.0, 100.0, 2.0, 40.0), 0)

    def test_client_rejects_live_or_incomplete_credentials(self):
        with self.assertRaises(psx.ProviderError):
            psx.PyPSXPaperClient("AK_live_key", "secret")
        with self.assertRaises(psx.ProviderError):
            psx.PyPSXPaperClient("PK_paper_key", "")
        with self.assertRaises(psx.ProviderError):
            psx.PyPSXPaperClient("", "secret")

    def test_client_request_constrained_to_paper_host_and_paper_header(self):
        captured = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"order_id": "ORD-1", "status": "QUEUED"}'

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["method"] = request.get_method()
            captured["headers"] = {key.lower(): value for key, value in request.header_items()}
            captured["body"] = json.loads(request.data.decode())
            return Response()

        client = psx.PyPSXPaperClient("PK_paper_key", "secret")
        with patch.object(psx, "urlopen", fake_urlopen):
            result = client.place_limit_order("ACC1", "OGDC", "BUY", 1, 80.0)
        self.assertEqual(result["order_id"], "ORD-1")
        self.assertEqual(captured["url"], psx.PAPER_API + "/orders")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["headers"]["x-trading-mode"], "paper")
        self.assertEqual(captured["headers"]["pypsx-api-key-id"], "PK_paper_key")
        self.assertEqual(captured["headers"]["pypsx-api-secret-key"], "secret")
        self.assertEqual(captured["body"]["order_type"], "LIMIT")

    def test_client_classifies_http_and_network_errors_conservatively(self):
        def http_error(code):
            return HTTPError("https://paper-api.pypsx.com/orders", code, "error",
                             {}, io.BytesIO(b'{"detail": "provider error"}'))

        client = psx.PyPSXPaperClient("PK_paper_key", "secret")
        with patch.object(psx, "urlopen", side_effect=http_error(503)):
            with self.assertRaises(psx.ProviderError) as caught:
                client.place_limit_order("ACC1", "OGDC", "BUY", 1, 80.0)
        self.assertTrue(caught.exception.ambiguous)

        with patch.object(psx, "urlopen", side_effect=http_error(400)):
            with self.assertRaises(psx.ProviderError) as caught:
                client.place_limit_order("ACC1", "OGDC", "BUY", 1, 80.0)
        self.assertFalse(caught.exception.ambiguous)

        with patch.object(psx, "urlopen", side_effect=URLError("offline")):
            with self.assertRaises(psx.ProviderError) as caught:
                client.place_limit_order("ACC1", "OGDC", "BUY", 1, 80.0)
        self.assertTrue(caught.exception.ambiguous)

    def test_client_validates_historical_rows(self):
        valid = [
            {"date": "2026-01-02", "open": 80, "high": 82, "low": 79,
             "close": 81, "volume": 1000},
            {"date": "2026-01-03", "open": 81, "high": 83, "low": 80,
             "close": 82, "volume": 1100},
        ]
        client = psx.PyPSXPaperClient("PK_paper_key", "secret")
        with patch.object(client, "request", return_value={"data": list(reversed(valid))}):
            rows = client.daily_history("OGDC", "2026-01-01", "2026-01-05")
        self.assertEqual([row["date"] for row in rows], ["2026-01-02", "2026-01-03"])
        self.assertEqual(set(rows[0]), {"date", "open", "close", "volume"})

        bad_cases = {
            "duplicate dates": [valid[0], valid[0]],
            "malformed date": [dict(valid[0], date="not-a-date")],
            "non-finite close": [dict(valid[0], close="nan")],
            "negative volume": [dict(valid[0], volume=-1)],
            "high below close": [dict(valid[0], high=80)],
            "low above open": [dict(valid[0], low=82)],
            "non-object row": [["2026-01-02", 80, 82, 79, 81, 1000]],
        }
        for name, payload in bad_cases.items():
            with self.subTest(name=name):
                with patch.object(client, "request", return_value={"data": payload}):
                    with self.assertRaises(psx.ProviderError):
                        client.daily_history("OGDC", "2026-01-01", "2026-01-05")


class AlertTests(unittest.TestCase):
    def test_webhook_alert_is_optional_and_posts_json(self):
        captured = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size):
                return b""

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["timeout"] = timeout
            captured["body"] = json.loads(request.data.decode())
            return Response()

        with patch.dict(os.environ, {psx.ALERT_WEBHOOK_ENV: "https://alerts.example/hook"}):
            with patch.object(psx, "urlopen", fake_urlopen):
                sent = psx.send_alert("AGENT_HALTED", "test reason", symbol="OGDC")
        self.assertTrue(sent)
        self.assertEqual(captured["url"], "https://alerts.example/hook")
        self.assertEqual(captured["body"]["event"], "AGENT_HALTED")
        self.assertIn("text", captured["body"])
        self.assertEqual(captured["body"]["symbol"], "OGDC")
        with patch.dict(os.environ, {psx.ALERT_WEBHOOK_ENV: ""}):
            self.assertFalse(psx.send_alert("EVENT", "message"))
        with patch.dict(os.environ, {psx.ALERT_WEBHOOK_ENV: "file:///tmp/hook"}):
            self.assertFalse(psx.send_alert("EVENT", "message"))
        with patch.dict(os.environ, {psx.ALERT_WEBHOOK_ENV: "https://alerts.example/hook"}):
            with patch.object(psx, "urlopen", side_effect=URLError("offline")):
                self.assertFalse(psx.send_alert("EVENT", "message"))

    def run_loop(self, outcomes, *, delivered=None, clock=None):
        """Drive the real `run` loop through outcomes, then stop it."""
        alerts = []
        delivered = iter(delivered or [])

        def fake_alert(event, message, **fields):
            alerts.append((event, message))
            return next(delivered, True)

        class StopLoop(BaseException):
            pass

        with patch.object(psx, "PyPSXPaperClient"), \
                patch.object(psx, "run_cycle", side_effect=[*outcomes, StopLoop()]), \
                patch.object(psx, "send_alert", fake_alert), \
                patch.object(psx.time, "sleep"), \
                patch.object(psx.time, "monotonic", side_effect=clock or (lambda: 100.0)), \
                patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()), \
                patch.object(sys, "argv", ["psx_paper_agent.py", "run", "--state", "unused"]):
            with self.assertRaises(StopLoop):
                psx.main()
        return alerts

    def test_brief_failures_do_not_alert(self):
        error = psx.ProviderError("blip")
        self.assertEqual(self.run_loop([error, error, {}, error, error, {}]), [])

    def test_persistent_failure_alerts_once_then_reports_recovery(self):
        error = psx.ProviderError("pyPSX HTTP 401: bad key")
        alerts = self.run_loop([error] * 10 + [{}, {}])
        self.assertEqual([item[0] for item in alerts],
                         ["AGENT_CYCLE_FAILING", "AGENT_RECOVERED"])
        self.assertIn("HTTP 401", alerts[0][1])

    def test_unexpected_errors_are_alerted_instead_of_crashing_the_loop(self):
        alerts = self.run_loop([ValueError("bad date")] * 3)
        self.assertEqual([item[0] for item in alerts], ["AGENT_CYCLE_FAILING"])
        self.assertIn("ValueError: bad date", alerts[0][1])

    def test_undelivered_alert_is_retried_and_long_failures_send_reminders(self):
        error = psx.ProviderError("offline")
        alerts = self.run_loop([error] * 6, delivered=[False, True])
        self.assertEqual(len(alerts), 2)
        repeat = psx.FAILURE_ALERT_REPEAT_SECONDS
        # The clock is read once per failure from the third failure onward.
        alerts = self.run_loop([error] * 5, clock=[0.0, repeat - 1.0, repeat + 1.0])
        self.assertEqual(len(alerts), 2)


if __name__ == "__main__":
    unittest.main()
