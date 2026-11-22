import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from trading_agent.competition import (
    COMPETITION_ACCOUNT_NAME,
    CompetitionAccount,
)
from trading_agent.config import AgentConfig
from trading_agent.models import Position, Side
from trading_agent.paper_execution import (
    LIMIT_ORDER,
    PAPER_CONFIRMATION,
    DisabledPaperOrderBroker,
    PaperBrokerUnavailableError,
    PaperExecutionAdapter,
    PaperExecutionError,
    PaperExecutionRequest,
    PaperExecutionUncertainError,
    PaperOrder,
    build_sim_trade_order_args,
    order_fingerprint,
)
from trading_agent.risk import RiskContext, RiskEngine

COMPETITION_ID = "9000001"
ORDINARY_ID = "9000002"
LIVE_STYLE_ID = "9000003"
OTHER_COMPETITION_ID = "9000004"


def account(account_id, title, account_type, market_id):
    return {
        "account_id": account_id,
        "account_title": title,
        "account_type": account_type,
        "market_id": market_id,
    }


def competition_account(account_id=COMPETITION_ID):
    return account(account_id, COMPETITION_ACCOUNT_NAME, 2, 100)


def accounts_with_competition(*extra):
    return [
        account(ORDINARY_ID, "US Margin Account [Paper Trading]", 1, 100),
        account("9000010", "HK Stock Paper Trading", 1, 1),
        competition_account(),
        *extra,
    ]


def config():
    return AgentConfig(
        mode="paper",
        base_currency="USD",
        starting_cash=100_000.0,
        allowlist=frozenset({"AAPL", "MSFT"}),
        max_open_positions=3,
        max_position_pct=0.30,
        max_order_pct=0.10,
        max_daily_loss_pct=0.02,
        max_trades_per_day=5,
        commission_per_order=0.0,
        slippage_bps=0.0,
        momentum_fast=2,
        momentum_slow=3,
        momentum_lookback=2,
    )


def request(**overrides):
    values = {
        "client_order_id": "paper-test-1",
        "account_id": COMPETITION_ID,
        "market_id": 100,
        "symbol": "AAPL",
        "side": Side.BUY,
        "quantity": 10,
        "limit_price": 200.0,
        "reference_price": 200.0,
        "reference_as_of": "2026-11-20T20:00:00Z",
        "reason": "unit-test",
        "order_type": LIMIT_ORDER,
    }
    values.update(overrides)
    return PaperExecutionRequest(**values)


def context(**overrides):
    values = {
        "equity": 100_000.0,
        "positions": {},
        "daily_pnl": 0.0,
        "trades_today": 0,
    }
    values.update(overrides)
    return RiskContext(**values)


class FakeClock:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value


class FakeBroker:
    def __init__(self, order_id="PAPER-ORDER-1", error=None):
        self.order_id = order_id
        self.error = error
        self.calls = []

    def submit(self, order, account):
        self.calls.append((order, account))
        if self.error is not None:
            raise self.error
        return self.order_id


def adapter(broker, *, ledger_path=None, clock=None, window_seconds=300.0):
    return PaperExecutionAdapter(
        broker,
        RiskEngine(config()),
        ledger_path=ledger_path,
        duplicate_window_seconds=window_seconds,
        clock=clock or FakeClock(),
    )


class AcceptedOrderTests(unittest.TestCase):
    def test_accepts_a_verified_limit_buy(self):
        broker = FakeBroker()
        result = adapter(broker).execute(
            request(), accounts_with_competition(), context(), confirm=PAPER_CONFIRMATION
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.order_id, "PAPER-ORDER-1")
        self.assertEqual(result.account.account_id, COMPETITION_ID)
        self.assertTrue(result.to_dict()["risk"]["approved"])
        self.assertEqual(len(broker.calls), 1)
        order, resolved = broker.calls[0]
        self.assertEqual(order.symbol, "AAPL")
        self.assertEqual(order.side, Side.BUY)
        self.assertEqual(order.limit_price, 200.0)
        self.assertEqual(resolved.account_id, COMPETITION_ID)

    def test_accepts_the_exact_price_band_edge(self):
        broker = FakeBroker()
        result = adapter(broker).execute(
            request(limit_price=196.0),
            accounts_with_competition(),
            context(),
            confirm=PAPER_CONFIRMATION,
        )
        self.assertTrue(result.accepted)
        self.assertEqual(len(broker.calls), 1)


class RequestGateTests(unittest.TestCase):
    def _rejected(self, req, ctx=None, accounts=None):
        broker = FakeBroker()
        result = adapter(broker).execute(
            req,
            accounts if accounts is not None else accounts_with_competition(),
            ctx or context(),
            confirm=PAPER_CONFIRMATION,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(broker.calls, [])
        return result

    def test_rejects_missing_or_wrong_confirmation(self):
        for confirm in ("", "confirm-paper-order", "CONFIRM_PAPER_ORDER "):
            with self.subTest(confirm=confirm):
                broker = FakeBroker()
                result = adapter(broker).execute(
                    request(),
                    accounts_with_competition(),
                    context(),
                    confirm=confirm,
                )
                self.assertFalse(result.accepted)
                self.assertIn("manual confirmation", result.reasons[0])
                self.assertEqual(broker.calls, [])

    def test_rejects_missing_client_order_id(self):
        result = self._rejected(request(client_order_id="   "))
        self.assertIn("client_order_id", result.reasons[0])

    def test_rejects_missing_account_id(self):
        result = self._rejected(request(account_id="   "))
        self.assertIn("account_id", result.reasons[0])

    def test_rejects_non_us_market(self):
        result = self._rejected(request(market_id=1))
        self.assertIn("market_id must be 100", result.reasons[0])

    def test_rejects_market_orders(self):
        result = self._rejected(request(order_type="MARKET"))
        self.assertIn("only LIMIT orders", result.reasons[0])

    def test_rejects_non_positive_quantity(self):
        for quantity in (0, -1):
            with self.subTest(quantity=quantity):
                result = self._rejected(request(quantity=quantity))
                self.assertIn("quantity must be", result.reasons[0])

    def test_rejects_bad_prices(self):
        cases = (
            {"reference_price": 0.0},
            {"reference_price": -1.0},
            {"reference_price": math.inf},
            {"reference_price": math.nan},
            {"limit_price": 0.0},
            {"limit_price": -1.0},
            {"limit_price": math.inf},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                result = self._rejected(request(**overrides))
                self.assertIn("finite and positive", result.reasons[0])

    def test_rejects_naive_or_missing_reference_timestamp(self):
        for value in ("", "2026-11-20", "2026-11-20T20:00:00", "not-a-date"):
            with self.subTest(value=value):
                result = self._rejected(request(reference_as_of=value))
                self.assertIn("reference_as_of", result.reasons[0])

    def test_rejects_limit_price_outside_the_band(self):
        result = self._rejected(request(limit_price=204.01))
        self.assertIn("deviates", result.reasons[0])


class AccountGateTests(unittest.TestCase):
    def _rejected(self, req, accounts):
        broker = FakeBroker()
        result = adapter(broker).execute(
            req, accounts, context(), confirm=PAPER_CONFIRMATION
        )
        self.assertFalse(result.accepted)
        self.assertEqual(broker.calls, [])
        return result

    def test_rejects_lists_without_the_competition_account(self):
        cases = {
            "empty": [],
            "ordinary_paper_only": [
                account(ORDINARY_ID, "US Margin Account [Paper Trading]", 1, 100)
            ],
            "live_style_only": [
                account(LIVE_STYLE_ID, "US Margin Account", 1, 100)
            ],
        }
        for label, accounts in cases.items():
            with self.subTest(label=label):
                result = self._rejected(request(), accounts)
                self.assertIn("competition account verification failed", result.reasons[0])

    def test_rejects_wrong_account_type(self):
        wrong = account(COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 1, 100)
        result = self._rejected(request(), [wrong])
        self.assertIn("refusing to fall back", result.reasons[0])

    def test_rejects_wrong_market(self):
        wrong = account(COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 2, 1)
        result = self._rejected(request(), [wrong])
        self.assertIn("refusing to fall back", result.reasons[0])

    def test_rejects_near_name_match(self):
        wrong = account(COMPETITION_ID, COMPETITION_ACCOUNT_NAME + " 2", 2, 100)
        result = self._rejected(request(), [wrong])
        self.assertIn("refusing to fall back", result.reasons[0])

    def test_rejects_ambiguous_competition_accounts(self):
        duplicate = competition_account(OTHER_COMPETITION_ID)
        result = self._rejected(
            request(), accounts_with_competition(duplicate)
        )
        self.assertIn("ambiguous", result.reasons[0])

    def test_rejects_explicit_account_id_mismatch(self):
        result = self._rejected(
            request(account_id=LIVE_STYLE_ID), accounts_with_competition()
        )
        self.assertIn("does not match the verified competition account", result.reasons[0])
        self.assertEqual(result.account.account_id, COMPETITION_ID)


class RiskGateTests(unittest.TestCase):
    def _rejected(self, req, ctx):
        broker = FakeBroker()
        result = adapter(broker).execute(
            req, accounts_with_competition(), ctx, confirm=PAPER_CONFIRMATION
        )
        self.assertFalse(result.accepted)
        self.assertEqual(broker.calls, [])
        self.assertIsNotNone(result.risk)
        self.assertFalse(result.risk.approved)
        return result

    def test_rejects_order_above_the_notional_cap(self):
        result = self._rejected(request(quantity=100), context())
        self.assertIn("risk engine rejected", result.reasons[0])
        self.assertIn("order notional", result.reasons[0])

    def test_rejects_buy_after_daily_loss_limit(self):
        result = self._rejected(request(), context(daily_pnl=-2_000.0))
        self.assertIn("daily loss limit", result.reasons[0])

    def test_rejects_buy_after_trade_cap(self):
        result = self._rejected(request(), context(trades_today=5))
        self.assertIn("daily trade cap", result.reasons[0])

    def test_rejects_sell_without_a_position(self):
        result = self._rejected(request(side=Side.SELL, quantity=1), context())
        self.assertIn("sell quantity exceeds", result.reasons[0])

    def test_rejects_symbol_outside_the_allowlist(self):
        result = self._rejected(request(symbol="TSLA"), context())
        self.assertIn("not in the allowlist", result.reasons[0])

    def test_rejects_when_the_open_position_cap_is_full(self):
        positions = {
            "MSFT": Position("MSFT", 1, 100.0),
            "GOOGL": Position("GOOGL", 1, 100.0),
            "META": Position("META", 1, 100.0),
        }
        result = self._rejected(request(), context(positions=positions))
        self.assertIn("maximum number of open positions", result.reasons[0])


class DuplicateGateTests(unittest.TestCase):
    def test_rejects_a_reused_client_order_id(self):
        broker = FakeBroker()
        exec_adapter = adapter(broker)
        first = exec_adapter.execute(
            request(), accounts_with_competition(), context(), confirm=PAPER_CONFIRMATION
        )
        self.assertTrue(first.accepted)
        second = exec_adapter.execute(
            request(), accounts_with_competition(), context(), confirm=PAPER_CONFIRMATION
        )
        self.assertFalse(second.accepted)
        self.assertIn("duplicate client_order_id", second.reasons[0])
        self.assertEqual(len(broker.calls), 1)

    def test_rejects_identical_order_with_a_new_key_within_the_window(self):
        broker = FakeBroker()
        exec_adapter = adapter(broker)
        exec_adapter.execute(
            request(), accounts_with_competition(), context(), confirm=PAPER_CONFIRMATION
        )
        second = exec_adapter.execute(
            replace(request(), client_order_id="paper-test-2"),
            accounts_with_competition(),
            context(),
            confirm=PAPER_CONFIRMATION,
        )
        self.assertFalse(second.accepted)
        self.assertIn("identical order was submitted", second.reasons[0])
        self.assertEqual(len(broker.calls), 1)

    def test_allows_an_identical_order_after_the_window(self):
        broker = FakeBroker()
        clock = FakeClock(1000.0)
        exec_adapter = adapter(broker, clock=clock)
        exec_adapter.execute(
            request(), accounts_with_competition(), context(), confirm=PAPER_CONFIRMATION
        )
        clock.value = 1301.0
        second = exec_adapter.execute(
            replace(request(), client_order_id="paper-test-2"),
            accounts_with_competition(),
            context(),
            confirm=PAPER_CONFIRMATION,
        )
        self.assertTrue(second.accepted)
        self.assertEqual(len(broker.calls), 2)

    def test_uncertain_outcome_blocks_same_key_and_identical_order(self):
        broker = FakeBroker(error=TimeoutError("timeout"))
        exec_adapter = adapter(broker)
        with self.assertRaises(PaperExecutionUncertainError) as caught:
            exec_adapter.execute(
                request(),
                accounts_with_competition(),
                context(),
                confirm=PAPER_CONFIRMATION,
            )
        self.assertIn("do not retry", str(caught.exception))
        self.assertEqual(len(broker.calls), 1)

        same_key = exec_adapter.execute(
            request(), accounts_with_competition(), context(), confirm=PAPER_CONFIRMATION
        )
        self.assertFalse(same_key.accepted)
        self.assertIn("status UNCERTAIN", same_key.reasons[0])

        new_key = exec_adapter.execute(
            replace(request(), client_order_id="paper-test-2"),
            accounts_with_competition(),
            context(),
            confirm=PAPER_CONFIRMATION,
        )
        self.assertFalse(new_key.accepted)
        self.assertIn("uncertain outcome", new_key.reasons[0])
        self.assertEqual(len(broker.calls), 1)

    def test_empty_broker_order_id_is_uncertain(self):
        broker = FakeBroker(order_id="")
        exec_adapter = adapter(broker)
        with self.assertRaises(PaperExecutionUncertainError):
            exec_adapter.execute(
                request(),
                accounts_with_competition(),
                context(),
                confirm=PAPER_CONFIRMATION,
            )
        retry = exec_adapter.execute(
            request(), accounts_with_competition(), context(), confirm=PAPER_CONFIRMATION
        )
        self.assertFalse(retry.accepted)
        self.assertIn("status UNCERTAIN", retry.reasons[0])

    def test_persisted_ledger_blocks_a_duplicate_after_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger_path = Path(directory) / "execution-ledger.json"
            first_broker = FakeBroker()
            first_adapter = adapter(first_broker, ledger_path=ledger_path)
            first = first_adapter.execute(
                request(),
                accounts_with_competition(),
                context(),
                confirm=PAPER_CONFIRMATION,
            )
            self.assertTrue(first.accepted)

            second_broker = FakeBroker("PAPER-ORDER-2")
            second_adapter = adapter(second_broker, ledger_path=ledger_path)
            duplicate = second_adapter.execute(
                request(),
                accounts_with_competition(),
                context(),
                confirm=PAPER_CONFIRMATION,
            )
            self.assertFalse(duplicate.accepted)
            self.assertIn("duplicate client_order_id", duplicate.reasons[0])
            self.assertEqual(second_broker.calls, [])

    def test_malformed_ledger_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger_path = Path(directory) / "execution-ledger.json"
            ledger_path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(PaperExecutionError):
                adapter(FakeBroker(), ledger_path=ledger_path)

    def test_disabled_broker_reports_no_order_and_releases_the_key(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger_path = Path(directory) / "execution-ledger.json"
            disabled = adapter(DisabledPaperOrderBroker(), ledger_path=ledger_path)
            with self.assertRaises(PaperBrokerUnavailableError) as caught:
                disabled.execute(
                    request(),
                    accounts_with_competition(),
                    context(),
                    confirm=PAPER_CONFIRMATION,
                )
            self.assertIn("no Moomoo order tool was called", str(caught.exception))

            broker = FakeBroker()
            enabled = adapter(broker, ledger_path=ledger_path)
            result = enabled.execute(
                request(),
                accounts_with_competition(),
                context(),
                confirm=PAPER_CONFIRMATION,
            )
            self.assertTrue(result.accepted)
            self.assertEqual(len(broker.calls), 1)

    def test_fingerprint_changes_when_the_order_changes(self):
        baseline = order_fingerprint(request())
        self.assertNotEqual(
            baseline, order_fingerprint(request(limit_price=199.0))
        )
        self.assertNotEqual(baseline, order_fingerprint(request(quantity=11)))
        self.assertNotEqual(
            baseline, order_fingerprint(request(side=Side.SELL))
        )


class SimTradeArgumentTests(unittest.TestCase):
    def _account(self):
        return CompetitionAccount(
            COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 2, 100
        )

    def _order(self, **overrides):
        values = {
            "client_order_id": "paper-test-1",
            "account_id": COMPETITION_ID,
            "market_id": 100,
            "symbol": "AAPL",
            "side": Side.SELL,
            "quantity": 5,
            "order_type": LIMIT_ORDER,
            "limit_price": 200.0,
            "reason": "trim",
        }
        values.update(overrides)
        return PaperOrder(**values)

    def test_maps_the_verified_account_and_order_exactly(self):
        args = build_sim_trade_order_args(self._order(), self._account())
        self.assertEqual(
            args,
            {
                "acc_id": COMPETITION_ID,
                "market": 100,
                "symbol": "US.AAPL",
                "order_type": 1,
                "order_side": 2,
                "qty": "5",
                "price": "200",
                "order_trade_time_type": 1,
                "text": "paper-test-1 trim",
            },
        )

    def test_maps_buy_side_and_strips_the_market_prefix(self):
        args = build_sim_trade_order_args(
            self._order(side=Side.BUY, symbol="US.MSFT"), self._account()
        )
        self.assertEqual(args["order_side"], 1)
        self.assertEqual(args["symbol"], "US.MSFT")

    def test_refuses_non_competition_or_mismatched_inputs(self):
        ordinary = CompetitionAccount(
            ORDINARY_ID, "US Margin Account [Paper Trading]", 1, 100
        )
        wrong_market = CompetitionAccount(
            OTHER_COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 2, 1
        )
        cases = (
            (self._order(), ordinary),
            (self._order(), wrong_market),
            (self._order(account_id=LIVE_STYLE_ID), self._account()),
            (self._order(market_id=1), self._account()),
            (self._order(order_type="MARKET"), self._account()),
            (self._order(quantity=0), self._account()),
            (self._order(limit_price=math.nan), self._account()),
            (self._order(symbol="  "), self._account()),
        )
        for order, target in cases:
            with self.subTest(order=order, target=target):
                with self.assertRaises(PaperExecutionError):
                    build_sim_trade_order_args(order, target)

    def test_truncates_text_to_100_utf8_bytes(self):
        args = build_sim_trade_order_args(
            self._order(reason="\u00e9" * 80), self._account()
        )
        self.assertLessEqual(len(str(args["text"]).encode("utf-8")), 100)


if __name__ == "__main__":
    unittest.main()
