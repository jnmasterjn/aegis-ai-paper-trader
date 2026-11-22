import ast
import json
import math
import tempfile
import unittest
from pathlib import Path

from trading_agent.competition import COMPETITION_ACCOUNT_NAME, CompetitionAccount
from trading_agent.config import AgentConfig
from trading_agent.models import Position, Side
from trading_agent.paper_execution import (
    LIMIT_ORDER,
    PAPER_CONFIRMATION,
    PaperExecutionAdapter,
    PaperExecutionUncertainError,
    PaperExecutionRequest,
    PaperOrder,
    PaperSubmissionRejectedError,
)
from trading_agent.risk import RiskContext, RiskEngine
from trading_agent.sim_trade_broker import (
    SIM_TRADE_HOST,
    SimTradeAuthorizationError,
    SimTradeBroker,
    SimTradeConfigError,
    SimTradeError,
    SimTradeHttpResponse,
    SimTradeLivePathError,
    SimTradeProtocolError,
    SimTradeRedirectError,
    SimTradeRejectedError,
    SimTradeUncertainError,
    validate_sim_trade_url,
)

COMPETITION_ID = "9123456"
ACCOUNT = CompetitionAccount(COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 2, 100)
ROOT = Path(__file__).resolve().parents[1]


def order(**overrides):
    values = {
        "client_order_id": "sim-1",
        "account_id": COMPETITION_ID,
        "market_id": 100,
        "symbol": "AAPL",
        "side": Side.BUY,
        "quantity": 10,
        "order_type": LIMIT_ORDER,
        "limit_price": 200.0,
        "reason": "test",
    }
    values.update(overrides)
    return PaperOrder(**values)


def http_response(payload, *, status=200, headers=None):
    return SimTradeHttpResponse(status, headers or {}, json.dumps(payload))


def success(order_id="1294505"):
    return http_response(
        {"ret_code": 0, "ret_msg": "success", "data": {"order_id": order_id}}
    )


class FakeTransport:
    def __init__(self, result=None, error=None):
        self.result = success() if result is None else result
        self.error = error
        self.calls = []

    def send(self, request):
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        if isinstance(self.result, list):
            return self.result.pop(0)
        return self.result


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


def accounts():
    return [
        {
            "account_id": "9000002",
            "account_title": "US Margin Account [Paper Trading]",
            "account_type": 1,
            "market_id": 100,
        },
        {
            "account_id": COMPETITION_ID,
            "account_title": COMPETITION_ACCOUNT_NAME,
            "account_type": 2,
            "market_id": 100,
        },
    ]


def execution_request(**overrides):
    values = {
        "client_order_id": "paper-sim-1",
        "account_id": COMPETITION_ID,
        "market_id": 100,
        "symbol": "AAPL",
        "side": Side.BUY,
        "quantity": 10,
        "limit_price": 200.0,
        "reference_price": 200.0,
        "reference_as_of": "2026-11-22T10:00:00Z",
        "reason": "unit-test",
        "order_type": LIMIT_ORDER,
    }
    values.update(overrides)
    return PaperExecutionRequest(**values)


def risk_context(**overrides):
    values = {
        "equity": 100_000.0,
        "positions": {},
        "daily_pnl": 0.0,
        "trades_today": 0,
    }
    values.update(overrides)
    return RiskContext(**values)


class BrokerTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.directory = Path(self._temp.name)
        self.log_path = self.directory / "submissions.json"

    def tearDown(self):
        self._temp.cleanup()

    def broker(self, transport, **overrides):
        values = {
            "max_notional_usd": 5_000.0,
            "submission_log_path": self.log_path,
            "clock": lambda: "2026-11-22T10:00:00Z",
        }
        values.update(overrides)
        return SimTradeBroker(transport, ACCOUNT, **values)

    def statuses(self, path=None):
        target = path or self.log_path
        if not target.exists():
            return {}
        raw = json.loads(target.read_text(encoding="utf-8"))
        return {
            key: value["status"] for key, value in raw["entries"].items()
        }

    def submit(self, transport, **overrides):
        return self.broker(transport).submit(order(**overrides), ACCOUNT)


class BrokerConfigurationTests(BrokerTestCase):
    def test_rejects_a_non_competition_account(self):
        cases = (
            CompetitionAccount(COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 1, 100),
            CompetitionAccount(COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 2, 1),
            CompetitionAccount(COMPETITION_ID, "Ordinary Paper", 2, 100),
            CompetitionAccount("not-numeric", COMPETITION_ACCOUNT_NAME, 2, 100),
            {"account_id": COMPETITION_ID},
        )
        for account in cases:
            with self.subTest(account=account):
                with self.assertRaises(SimTradeConfigError):
                    SimTradeBroker(
                        FakeTransport(),
                        account,
                        max_notional_usd=1_000.0,
                        submission_log_path=self.log_path,
                    )

    def test_rejects_invalid_caps_and_transports(self):
        cases = (
            {"transport": object()},
            {"max_notional_usd": 0.0},
            {"max_notional_usd": math.inf},
            {"max_notional_usd": True},
            {"timeout_seconds": 0.0},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                values = {
                    "transport": FakeTransport(),
                    "max_notional_usd": 1_000.0,
                    "submission_log_path": self.log_path,
                }
                values.update(overrides)
                with self.assertRaises(SimTradeConfigError):
                    SimTradeBroker(values.pop("transport"), ACCOUNT, **values)


class UrlAllowlistTests(unittest.TestCase):
    def test_accepts_only_the_exact_sim_trade_order_url(self):
        validate_sim_trade_url(
            f"https://{SIM_TRADE_HOST}/api/v1.0/sim-trade/{COMPETITION_ID}/orders",
            COMPETITION_ID,
        )

    def test_rejects_everything_else(self):
        base = f"https://{SIM_TRADE_HOST}/api/v1.0/sim-trade/{COMPETITION_ID}/orders"
        cases = (
            base.replace("https://", "http://"),
            base.replace(SIM_TRADE_HOST, "evil.example"),
            base.replace(SIM_TRADE_HOST, f"{SIM_TRADE_HOST}:443"),
            base.replace(SIM_TRADE_HOST, f"user:pass@{SIM_TRADE_HOST}"),
            base + "?x=1",
            base + "#fragment",
            f"https://{SIM_TRADE_HOST}/api/v1.0/accounts/{COMPETITION_ID}/orders",
            f"https://{SIM_TRADE_HOST}/api/v1.0/sim-trade/{COMPETITION_ID}/orders/../x",
            "",
        )
        for url in cases:
            with self.subTest(url=url):
                with self.assertRaises(SimTradeConfigError):
                    validate_sim_trade_url(url, COMPETITION_ID)

    def test_rejects_a_non_numeric_account_id(self):
        for account_id in ("", "../accounts/1", "9123456\n", "58 30114"):
            with self.subTest(account_id=account_id):
                with self.assertRaises(SimTradeConfigError):
                    validate_sim_trade_url(
                        f"https://{SIM_TRADE_HOST}/api/v1.0/sim-trade/{account_id}/orders",
                        account_id,
                    )


class RequestShapeTests(BrokerTestCase):
    def test_builds_the_exact_allowlisted_request_without_a_token(self):
        transport = FakeTransport()
        order_id = self.submit(transport)
        self.assertEqual(order_id, "1294505")
        self.assertEqual(len(transport.calls), 1)
        request = transport.calls[0]
        self.assertEqual(
            request.url,
            f"https://{SIM_TRADE_HOST}/api/v1.0/sim-trade/{COMPETITION_ID}/orders",
        )
        self.assertEqual(request.method, "POST")
        self.assertFalse(request.follow_redirects)
        self.assertEqual(request.timeout_seconds, 15.0)
        self.assertEqual(
            request.headers,
            (("Accept", "application/json"), ("Content-Type", "application/json")),
        )
        self.assertNotIn("Authorization", dict(request.headers))
        self.assertEqual(
            json.loads(request.body),
            {
                "acc_id": COMPETITION_ID,
                "market": 100,
                "symbol": "US.AAPL",
                "order_type": 1,
                "order_side": 1,
                "qty": "10",
                "price": "200",
                "order_trade_time_type": 1,
                "text": "sim-1 test",
            },
        )
        self.assertEqual(self.statuses(), {"sim-1": "SUBMITTED"})

    def test_marks_the_order_submitted_only_after_a_valid_response(self):
        transport = FakeTransport(success("ORDER-42"))
        self.submit(transport)
        raw = json.loads(self.log_path.read_text(encoding="utf-8"))
        entry = raw["entries"]["sim-1"]
        self.assertEqual(entry["status"], "SUBMITTED")
        self.assertEqual(entry["order_id"], "ORDER-42")
        self.assertEqual(entry["recorded_at"], "2026-11-22T10:00:00Z")


class PolicyTests(BrokerTestCase):
    def assert_rejected_before_send(self, **overrides):
        transport = FakeTransport()
        with self.assertRaises(SimTradeRejectedError):
            self.submit(transport, **overrides)
        self.assertEqual(transport.calls, [])
        self.assertEqual(self.statuses(), {})

    def test_rejects_structurally_invalid_orders(self):
        cases = (
            {"account_id": "9000002"},
            {"market_id": 1},
            {"order_type": "MARKET"},
            {"quantity": 0},
            {"quantity": -1},
            {"quantity": 10.0},
            {"quantity": True},
            {"limit_price": 0.0},
            {"limit_price": -1.0},
            {"limit_price": math.nan},
            {"limit_price": math.inf},
            {"limit_price": 200.00005},
            {"symbol": ""},
            {"symbol": "AAPL;DROP"},
            {"client_order_id": ""},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.assert_rejected_before_send(**overrides)

    def test_rejects_notional_above_the_hard_cap(self):
        self.assert_rejected_before_send(quantity=30)

    def test_accepts_the_cap_edge_and_lowercase_symbols(self):
        transport = FakeTransport()
        broker = self.broker(transport, max_notional_usd=2_000.0)
        self.assertEqual(
            broker.submit(order(quantity=10, symbol="aapl"), ACCOUNT), "1294505"
        )
        self.assertEqual(json.loads(transport.calls[0].body)["symbol"], "US.AAPL")

    def test_a_policy_rejection_does_not_burn_the_client_order_id(self):
        broker = self.broker(FakeTransport(), max_notional_usd=1_000.0)
        with self.assertRaises(SimTradeRejectedError):
            broker.submit(order(), ACCOUNT)
        transport = FakeTransport()
        broker = self.broker(transport, max_notional_usd=1_000.0)
        self.assertEqual(broker.submit(order(quantity=5), ACCOUNT), "1294505")
        self.assertEqual(len(transport.calls), 1)


class ResponseTripwireTests(BrokerTestCase):
    def assert_response_raises(self, response, expected):
        self.log_path.unlink(missing_ok=True)
        transport = FakeTransport(response)
        with self.assertRaises(expected):
            self.broker(transport).submit(order(), ACCOUNT)
        return transport

    def test_redirects_are_never_followed(self):
        cases = (
            SimTradeHttpResponse(
                302,
                {"Location": f"https://{SIM_TRADE_HOST}/api/v1.0/accounts/1/orders"},
                "{}",
            ),
            SimTradeHttpResponse(307, {}, "{}"),
            http_response(
                {"ret_code": 0, "data": {"order_id": "1"}},
                headers={"location": "https://example.test/"},
            ),
        )
        for response in cases:
            with self.subTest(response=response):
                transport = self.assert_response_raises(
                    response, SimTradeRedirectError
                )
                self.assertEqual(len(transport.calls), 1)
                self.assertEqual(self.statuses(), {"sim-1": "UNCERTAIN"})

    def test_live_order_markers_halt_on_the_sim_path(self):
        cases = (
            http_response(
                {
                    "ret_code": 0,
                    "ret_msg": "see jump_url",
                    "data": {"order_id": "1"},
                }
            ),
            http_response(
                {
                    "ret_code": 0,
                    "data": {"order_id": "1", "need_order_confirm": True},
                }
            ),
            http_response(
                {"ret_code": 0, "data": {"order_id": "1", "confirm_url": "x"}}
            ),
        )
        for response in cases:
            with self.subTest(response=response):
                self.assert_response_raises(response, SimTradeLivePathError)
                self.assertEqual(self.statuses(), {"sim-1": "UNCERTAIN"})

    def test_authorization_failures_are_definitive_rejections(self):
        for status in (401, 403):
            with self.subTest(status=status):
                self.log_path.unlink(missing_ok=True)
                transport = FakeTransport(SimTradeHttpResponse(status, {}, "{}"))
                with self.assertRaises(SimTradeAuthorizationError) as caught:
                    self.broker(transport).submit(order(), ACCOUNT)
                self.assertIsInstance(caught.exception, PaperSubmissionRejectedError)
                self.assertEqual(self.statuses(), {"sim-1": "REJECTED"})

    def test_transient_failures_are_uncertain(self):
        for status in (408, 429, 500, 503):
            with self.subTest(status=status):
                self.assert_response_raises(
                    SimTradeHttpResponse(status, {}, "{}"), SimTradeUncertainError
                )
                self.assertEqual(self.statuses(), {"sim-1": "UNCERTAIN"})

    def test_non_200_success_status_and_other_4xx(self):
        self.assert_response_raises(
            SimTradeHttpResponse(204, {}, ""), SimTradeUncertainError
        )
        self.assert_response_raises(
            SimTradeHttpResponse(404, {}, "{}"), SimTradeRejectedError
        )

    def test_malformed_bodies_fail_closed(self):
        cases = (
            SimTradeHttpResponse(200, {}, "not-json"),
            http_response({"ret_msg": "success", "data": {"order_id": "1"}}),
            http_response({"ret_code": "0", "data": {"order_id": "1"}}),
            http_response({"ret_code": True, "data": {"order_id": "1"}}),
            http_response({"ret_code": 0}),
            http_response({"ret_code": 0, "data": "nope"}),
        )
        for response in cases:
            with self.subTest(response=response):
                self.assert_response_raises(response, SimTradeProtocolError)
                self.assertEqual(self.statuses(), {"sim-1": "UNCERTAIN"})

    def test_missing_or_non_string_order_id_is_uncertain(self):
        for data in ({}, {"order_id": ""}, {"order_id": "   "}, {"order_id": 123}):
            with self.subTest(data=data):
                response = http_response({"ret_code": 0, "data": data})
                self.assert_response_raises(response, SimTradeUncertainError)
                self.assertEqual(self.statuses(), {"sim-1": "UNCERTAIN"})

    def test_business_errors_map_to_rejected_or_uncertain(self):
        invalid = http_response(
            {
                "ret_code": -3,
                "ret_msg": "invalid request",
                "error": {"code": "invalid_parameter", "message": "invalid request"},
            }
        )
        self.assert_response_raises(invalid, SimTradeRejectedError)
        self.assertEqual(self.statuses(), {"sim-1": "REJECTED"})

        uncertain = http_response(
            {
                "ret_code": -5,
                "ret_msg": "backend business error",
                "error": {"code": "backend_biz_error", "message": "backend error"},
            }
        )
        self.assert_response_raises(uncertain, SimTradeUncertainError)
        self.assertEqual(self.statuses(), {"sim-1": "UNCERTAIN"})

    def test_an_account_echo_mismatch_is_a_live_path_tripwire(self):
        response = http_response(
            {"ret_code": 0, "data": {"order_id": "1", "acc_id": "9999999"}}
        )
        self.assert_response_raises(response, SimTradeLivePathError)


class PersistenceAndRetryTests(BrokerTestCase):
    def test_a_client_order_id_is_never_reused_after_success(self):
        first = FakeTransport()
        self.broker(first).submit(order(), ACCOUNT)
        second = FakeTransport()
        with self.assertRaises(SimTradeRejectedError) as caught:
            self.broker(second).submit(order(), ACCOUNT)
        self.assertIn("already recorded", str(caught.exception))
        self.assertEqual(second.calls, [])

    def test_deduplication_survives_a_restart(self):
        self.broker(FakeTransport()).submit(order(), ACCOUNT)
        self.assertEqual(self.statuses(), {"sim-1": "SUBMITTED"})
        restarted = FakeTransport()
        with self.assertRaises(SimTradeRejectedError):
            self.broker(restarted).submit(order(), ACCOUNT)
        self.assertEqual(restarted.calls, [])

    def test_an_uncertain_outcome_blocks_the_id_across_restarts(self):
        transport = FakeTransport(error=TimeoutError("timeout"))
        with self.assertRaises(TimeoutError):
            self.submit(transport)
        self.assertEqual(self.statuses(), {"sim-1": "UNCERTAIN"})
        restarted = FakeTransport()
        with self.assertRaises(SimTradeRejectedError):
            self.broker(restarted).submit(order(), ACCOUNT)
        self.assertEqual(restarted.calls, [])

    def test_a_definitive_rejection_can_be_retried_with_identical_arguments(self):
        transport = FakeTransport([SimTradeHttpResponse(401, {}, "{}"), success()])
        broker = self.broker(transport)
        with self.assertRaises(SimTradeAuthorizationError):
            broker.submit(order(), ACCOUNT)
        self.assertEqual(broker.submit(order(), ACCOUNT), "1294505")
        self.assertEqual(len(transport.calls), 2)

    def test_a_rejected_id_cannot_be_reused_for_different_arguments(self):
        transport = FakeTransport([SimTradeHttpResponse(401, {}, "{}"), success()])
        broker = self.broker(transport)
        with self.assertRaises(SimTradeAuthorizationError):
            broker.submit(order(), ACCOUNT)
        with self.assertRaises(SimTradeRejectedError):
            broker.submit(order(quantity=5), ACCOUNT)
        self.assertEqual(len(transport.calls), 1)

    def test_corrupt_or_foreign_logs_fail_closed(self):
        self.log_path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(SimTradeError):
            self.broker(FakeTransport())
        self.log_path.write_text('{"schema_version": 99, "entries": {}}', encoding="utf-8")
        with self.assertRaises(SimTradeError):
            self.broker(FakeTransport())

    def test_an_unwritable_log_blocks_the_send(self):
        blocker = self.directory / "blocker"
        blocker.write_text("x", encoding="utf-8")
        transport = FakeTransport()
        broker = self.broker(
            transport, submission_log_path=blocker / "nested" / "log.json"
        )
        with self.assertRaises(SimTradeRejectedError):
            broker.submit(order(), ACCOUNT)
        self.assertEqual(transport.calls, [])


class IsolationAndDeterminismTests(BrokerTestCase):
    def test_identical_orders_build_byte_identical_requests(self):
        first, second = FakeTransport(), FakeTransport()
        self.broker(first).submit(order(), ACCOUNT)
        self.broker(
            second, submission_log_path=self.directory / "other.json"
        ).submit(order(), ACCOUNT)
        self.assertEqual(first.calls, second.calls)

    def test_the_module_imports_no_network_or_tls_library(self):
        source = (ROOT / "src/trading_agent/sim_trade_broker.py").read_text(
            encoding="utf-8"
        )
        imported = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        forbidden = ("socket", "ssl", "http", "urllib.request", "requests", "httpx", "aiohttp")
        for module in forbidden:
            with self.subTest(module=module):
                self.assertFalse(
                    any(
                        name == module or name.startswith(module + ".")
                        for name in imported
                    )
                )

    def test_the_broker_is_not_wired_into_the_application(self):
        for relative in (
            "src/trading_agent/cli.py",
            "src/trading_agent/aegis_run.py",
        ):
            with self.subTest(path=relative):
                source = (ROOT / relative).read_text(encoding="utf-8")
                self.assertNotIn("SimTradeBroker", source)


class AdapterIntegrationTests(BrokerTestCase):
    def adapter(self, broker, ledger_name="execution.json"):
        return PaperExecutionAdapter(
            broker,
            RiskEngine(config()),
            ledger_path=self.directory / ledger_name,
            clock=lambda: 1000.0,
        )

    def test_an_accepted_order_reaches_the_transport_exactly_once(self):
        transport = FakeTransport()
        result = self.adapter(self.broker(transport)).execute(
            execution_request(), accounts(), risk_context(), confirm=PAPER_CONFIRMATION
        )
        self.assertTrue(result.accepted)
        self.assertEqual(result.order_id, "1294505")
        self.assertEqual(len(transport.calls), 1)

    def test_a_tripwire_becomes_an_uncertain_execution(self):
        transport = FakeTransport(
            http_response(
                {"ret_code": 0, "data": {"order_id": "1", "jump_url": "https://x"}}
            )
        )
        with self.assertRaises(PaperExecutionUncertainError) as caught:
            self.adapter(self.broker(transport)).execute(
                execution_request(),
                accounts(),
                risk_context(),
                confirm=PAPER_CONFIRMATION,
            )
        self.assertIn("SimTradeLivePathError", str(caught.exception))
        self.assertEqual(len(transport.calls), 1)

    def test_a_broker_policy_rejection_releases_the_adapter_key(self):
        transport = FakeTransport()
        adapter = self.adapter(self.broker(transport, max_notional_usd=1_000.0))
        with self.assertRaises(SimTradeRejectedError):
            adapter.execute(
                execution_request(),
                accounts(),
                risk_context(),
                confirm=PAPER_CONFIRMATION,
            )
        self.assertEqual(transport.calls, [])
        result = adapter.execute(
            execution_request(quantity=5),
            accounts(),
            risk_context(),
            confirm=PAPER_CONFIRMATION,
        )
        self.assertTrue(result.accepted)
        self.assertEqual(len(transport.calls), 1)

    def test_an_auth_rejection_can_be_retried_with_the_same_id(self):
        transport = FakeTransport([SimTradeHttpResponse(401, {}, "{}"), success()])
        adapter = self.adapter(self.broker(transport))
        with self.assertRaises(SimTradeAuthorizationError):
            adapter.execute(
                execution_request(),
                accounts(),
                risk_context(),
                confirm=PAPER_CONFIRMATION,
            )
        result = adapter.execute(
            execution_request(), accounts(), risk_context(), confirm=PAPER_CONFIRMATION
        )
        self.assertTrue(result.accepted)
        self.assertEqual(len(transport.calls), 2)

    def test_risk_vetoes_still_run_before_the_broker(self):
        transport = FakeTransport()
        positions = {
            "MSFT": Position("MSFT", 1, 100.0),
            "GOOGL": Position("GOOGL", 1, 100.0),
            "META": Position("META", 1, 100.0),
        }
        result = self.adapter(self.broker(transport)).execute(
            execution_request(),
            accounts(),
            risk_context(positions=positions),
            confirm=PAPER_CONFIRMATION,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(transport.calls, [])


if __name__ == "__main__":
    unittest.main()
