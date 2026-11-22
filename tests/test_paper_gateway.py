from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trading_agent.competition import (
    COMPETITION_ACCOUNT_NAME,
    COMPETITION_ACCOUNT_TYPE,
    US_MARKET_ID,
)
from trading_agent.paper_gateway import (
    STATUS_OPERATION,
    SUBMIT_OPERATION,
    GatewayConfigError,
    PaperExecutionGateway,
)

ACCOUNT_ID = "9123456"
NOW = datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
DECOY_ACCOUNT = {
    "account_id": "7654321",
    "account_title": "Personal Taxable Account",
    "account_type": 1,
    "market_id": US_MARKET_ID,
}
COMPETITION_ACCOUNT = {
    "account_id": ACCOUNT_ID,
    "account_title": COMPETITION_ACCOUNT_NAME,
    "account_type": COMPETITION_ACCOUNT_TYPE,
    "market_id": US_MARKET_ID,
}


def make_scenario(**overrides: object) -> dict[str, object]:
    now = overrides.pop("now", NOW)
    assert isinstance(now, datetime)
    scenario: dict[str, object] = {
        "now": now.isoformat(),
        "account_retrieved_at": (now - timedelta(minutes=2)).isoformat(),
        "accounts": [DECOY_ACCOUNT, COMPETITION_ACCOUNT],
        "cash": {"total_asset": 100_000.0, "balance": 100_000.0},
        "positions": [],
        "quotes": {
            "AAPL": {"price": 200.0, "as_of": (now - timedelta(minutes=1)).isoformat()},
            "SPY": {"price": 150.0, "as_of": (now - timedelta(minutes=1)).isoformat()},
        },
        "order_status": {"mock-order-1": "FILLED"},
        "daily_pnl": 0.0,
        "trades_today": 0,
        "submit_mode": "success",
        "order_id": "mock-order-1",
    }
    scenario.update(overrides)
    return scenario


def submit_request(**overrides: object) -> dict[str, object]:
    request: dict[str, object] = {
        "op": SUBMIT_OPERATION,
        "client_order_id": "client-1",
        "symbol": "AAPL",
        "side": "BUY",
        "quantity": 1,
        "limit_price": 200.0,
        "reason": "test order",
        "account_id": ACCOUNT_ID,
    }
    request.update(overrides)
    return request


class GatewayHarness(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state_dir = Path(self._tmp.name) / "state"

    def build(self, **overrides: object) -> PaperExecutionGateway:
        return PaperExecutionGateway(
            expected_account_id=str(overrides.pop("expected_account_id", ACCOUNT_ID)),
            scenario=make_scenario(**overrides),
            state_dir=self.state_dir,
        )

    def assert_rejected(self, response: dict[str, object], code: str) -> None:
        self.assertIs(response["ok"], False, response)
        self.assertEqual(response.get("code"), code, response)
        self.assertIs(response["submitted"], False, response)

    def assert_uncertain(self, response: dict[str, object]) -> None:
        self.assert_rejected(response, "OUTCOME_UNCERTAIN")
        self.assertIs(response["reconcile_required"], True, response)
        self.assertIs(response["resubmit_allowed"], False, response)


class OperationSurfaceTests(GatewayHarness):
    def test_only_two_operations_are_exposed(self) -> None:
        gateway = self.build()
        for operation in (
            "sim_trade_input_order",
            "trading_order_place",
            "crypto_account_create_order",
            "cancel_order",
            "",
            None,
        ):
            with self.subTest(operation=operation):
                response = gateway.handle({"op": operation})
                self.assert_rejected(response, "INVALID_REQUEST")
        known = gateway.handle({"op": "get_order_status", "order_id": "mock-order-1"})
        self.assertIs(known["ok"], True)

    def test_non_object_request_is_refused(self) -> None:
        gateway = self.build()
        response = gateway.handle(["submit_competition_paper_order"])  # type: ignore[arg-type]
        self.assert_rejected(response, "INVALID_REQUEST")
        self.assertEqual(gateway._transport.calls, 0)

    def test_extra_submit_field_is_refused(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request(confirm=True))
        self.assert_rejected(response, "INVALID_REQUEST")
        self.assertEqual(gateway._transport.calls, 0)

    def test_extra_status_field_is_refused(self) -> None:
        gateway = self.build()
        response = gateway.handle(
            {"op": STATUS_OPERATION, "order_id": "mock-order-1", "account_id": ACCOUNT_ID}
        )
        self.assert_rejected(response, "INVALID_REQUEST")

    def test_malformed_submit_fields_are_refused(self) -> None:
        gateway = self.build()
        cases = (
            {"client_order_id": "  "},
            {"symbol": ""},
            {"side": "SHORT"},
            {"quantity": 0},
            {"quantity": 1.5},
            {"quantity": True},
            {"limit_price": "200"},
            {"limit_price": float("nan")},
            {"limit_price": 0},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                response = gateway.handle(submit_request(**overrides))
                self.assert_rejected(response, "INVALID_REQUEST")
        self.assertEqual(gateway._transport.calls, 0)

    def test_malformed_status_field_is_refused(self) -> None:
        gateway = self.build()
        response = gateway.handle({"op": STATUS_OPERATION, "order_id": " "})
        self.assert_rejected(response, "INVALID_REQUEST")

    def test_unexpected_error_requires_reconciliation(self) -> None:
        gateway = self.build()

        def boom(**_: object) -> list[str]:
            raise RuntimeError("injected bug")

        gateway._book_reasons = boom  # type: ignore[method-assign]
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "GATEWAY_ERROR")
        self.assertIs(response["reconcile_required"], True)
        self.assertIs(response["resubmit_allowed"], False)
        self.assertIn("do not retry", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)


class AccountBindingTests(GatewayHarness):
    def test_request_account_mismatch_is_refused(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request(account_id="7654321"))
        self.assert_rejected(response, "ACCOUNT_MISMATCH")
        self.assertEqual(gateway._transport.calls, 0)

    def test_bound_account_mismatch_fails_construction(self) -> None:
        with self.assertRaises(GatewayConfigError):
            self.build(expected_account_id="7654321")

    def test_missing_competition_account_fails_construction(self) -> None:
        with self.assertRaises(GatewayConfigError):
            self.build(accounts=[DECOY_ACCOUNT])

    def test_ambiguous_competition_account_fails_construction(self) -> None:
        duplicate = dict(COMPETITION_ACCOUNT)
        duplicate["account_id"] = "9123457"
        with self.assertRaises(GatewayConfigError):
            self.build(accounts=[COMPETITION_ACCOUNT, duplicate])

    def test_account_ref_is_masked(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request())
        self.assertEqual(response["account_ref"], "sim-account ...3456")
        self.assertNotIn(ACCOUNT_ID, str(response))


class KillSwitchAndFreshnessTests(GatewayHarness):
    def test_kill_switch_blocks_before_transport(self) -> None:
        gateway = self.build()
        (self.state_dir / "HALT").write_text("operator halt\n", encoding="utf-8")
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "KILL_SWITCH_ENGAGED")
        self.assertEqual(gateway._transport.calls, 0)

    def test_stale_account_snapshot_is_refused(self) -> None:
        gateway = self.build(account_retrieved_at=(NOW - timedelta(minutes=16)).isoformat())
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "STALE_DATA")
        self.assertEqual(gateway._transport.calls, 0)

    def test_stale_quote_is_refused(self) -> None:
        gateway = self.build(
            quotes={
                "AAPL": {
                    "price": 200.0,
                    "as_of": (NOW - timedelta(minutes=6)).isoformat(),
                }
            }
        )
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "STALE_DATA")
        self.assertEqual(gateway._transport.calls, 0)

    def test_stale_mark_on_held_position_is_refused(self) -> None:
        gateway = self.build(
            positions=[{"symbol": "SPY", "quantity": 1, "avg_cost": 150.0}],
            quotes={
                "AAPL": {
                    "price": 200.0,
                    "as_of": (NOW - timedelta(minutes=1)).isoformat(),
                },
                "SPY": {
                    "price": 150.0,
                    "as_of": (NOW - timedelta(minutes=30)).isoformat(),
                },
            },
        )
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "STALE_DATA")
        self.assertIn("SPY", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_future_quote_is_refused(self) -> None:
        gateway = self.build(
            quotes={
                "AAPL": {
                    "price": 200.0,
                    "as_of": (NOW + timedelta(minutes=5)).isoformat(),
                }
            }
        )
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "STALE_DATA")

    def test_missing_quote_is_refused(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request(symbol="MSFT"))
        self.assert_rejected(response, "NO_QUOTE")
        self.assertEqual(gateway._transport.calls, 0)

    def test_naive_scenario_timestamp_fails_construction(self) -> None:
        with self.assertRaises(GatewayConfigError):
            self.build(now=datetime(2026, 11, 22, 10, 0))

    def test_invalid_scenario_shapes_fail_construction(self) -> None:
        cases = (
            {"quotes": {}},
            {"accounts": []},
            {"cash": "100000"},
            {"submit_mode": "live"},
            {"order_id": " "},
            {"trades_today": -1},
            {"daily_pnl": "lots"},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(GatewayConfigError):
                    self.build(**overrides)

    def test_invalid_cash_state_is_refused_at_submit(self) -> None:
        gateway = self.build(cash={"balance": 100_000.0})
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "STATE_INVALID")

    def test_malformed_position_fails_closed_at_submit(self) -> None:
        gateway = self.build(
            positions=[{"symbol": "SPY", "quantity": 0, "avg_cost": 150.0}]
        )
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "STATE_INVALID")


class RiskRejectionTests(GatewayHarness):
    def test_trade_cap_is_enforced(self) -> None:
        gateway = self.build(trades_today=5)
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "RISK_REJECTED")
        self.assertIn("trade cap", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_daily_loss_block_is_enforced(self) -> None:
        gateway = self.build(daily_pnl=-1_000.0)
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "RISK_REJECTED")
        self.assertIn("daily loss", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_max_open_positions_is_enforced(self) -> None:
        quoted = (NOW - timedelta(minutes=1)).isoformat()
        gateway = self.build(
            positions=[
                {"symbol": "SPY", "quantity": 1, "avg_cost": 150.0},
                {"symbol": "MSFT", "quantity": 1, "avg_cost": 100.0},
                {"symbol": "NVDA", "quantity": 1, "avg_cost": 100.0},
            ],
            quotes={
                "AAPL": {"price": 200.0, "as_of": quoted},
                "SPY": {"price": 150.0, "as_of": quoted},
                "MSFT": {"price": 100.0, "as_of": quoted},
                "NVDA": {"price": 100.0, "as_of": quoted},
            },
        )
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "RISK_REJECTED")
        self.assertIn("maximum 3 open positions", str(response["detail"]))

    def test_gross_exposure_cap_is_enforced(self) -> None:
        gateway = self.build(positions=[{"symbol": "SPY", "quantity": 200, "avg_cost": 150.0}])
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "RISK_REJECTED")
        self.assertIn("gross exposure", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_per_position_cap_is_enforced(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request(quantity=51, limit_price=200.0))
        self.assert_rejected(response, "RISK_REJECTED")
        self.assertIn("position", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_insufficient_mock_cash_is_enforced(self) -> None:
        gateway = self.build(cash={"total_asset": 100_000.0, "balance": 100.0})
        response = gateway.handle(submit_request())
        self.assert_rejected(response, "RISK_REJECTED")
        self.assertIn("cash", str(response["detail"]))

    def test_non_allowlisted_symbol_is_rejected_by_legacy_risk(self) -> None:
        gateway = self.build(
            quotes={"TSLA": {"price": 200.0, "as_of": (NOW - timedelta(minutes=1)).isoformat()}}
        )
        response = gateway.handle(submit_request(symbol="TSLA"))
        self.assert_rejected(response, "REJECTED")
        self.assertIn("allowlist", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_oversized_limit_deviation_is_rejected(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request(limit_price=210.0))
        self.assert_rejected(response, "REJECTED")
        self.assertIn("deviates", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_sell_without_position_is_rejected(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request(side="SELL"))
        self.assert_rejected(response, "REJECTED")
        self.assertIn("no shorting", str(response["detail"]))
        self.assertEqual(gateway._transport.calls, 0)

    def test_sell_above_held_quantity_is_rejected(self) -> None:
        gateway = self.build(
            positions=[{"symbol": "AAPL", "quantity": 1, "avg_cost": 190.0}]
        )
        response = gateway.handle(submit_request(side="SELL", quantity=2))
        self.assert_rejected(response, "REJECTED")
        self.assertEqual(gateway._transport.calls, 0)


class SubmissionTests(GatewayHarness):
    def test_successful_mock_submission(self) -> None:
        gateway = self.build()
        response = gateway.handle(submit_request())
        self.assertIs(response["ok"], True, response)
        self.assertEqual(response["operation"], SUBMIT_OPERATION)
        self.assertEqual(response["order_id"], "mock-order-1")
        self.assertIs(response["submitted"], True)
        self.assertEqual(gateway._transport.calls, 1)
        self.assertTrue((self.state_dir / "ledger.json").exists())
        self.assertTrue((self.state_dir / "submissions.json").exists())

    def test_duplicate_client_order_id_is_not_resent(self) -> None:
        gateway = self.build()
        first = gateway.handle(submit_request())
        self.assertIs(first["ok"], True)
        second = gateway.handle(submit_request())
        self.assert_rejected(second, "DUPLICATE_OR_UNCERTAIN")
        self.assertEqual(gateway._transport.calls, 1)

    def test_duplicate_fingerprint_under_new_id_is_not_resent(self) -> None:
        gateway = self.build()
        self.assertIs(gateway.handle(submit_request())["ok"], True)
        second = gateway.handle(submit_request(client_order_id="client-2"))
        self.assert_rejected(second, "DUPLICATE_OR_UNCERTAIN")
        self.assertEqual(gateway._transport.calls, 1)

    def test_sell_of_held_mock_position_is_submitted(self) -> None:
        gateway = self.build(
            positions=[{"symbol": "AAPL", "quantity": 1, "avg_cost": 190.0}]
        )
        response = gateway.handle(submit_request(side="SELL", quantity=1))
        self.assertIs(response["ok"], True, response)
        self.assertEqual(gateway._transport.calls, 1)

    def test_timeout_is_uncertain_and_never_resent(self) -> None:
        gateway = self.build(submit_mode="timeout")
        first = gateway.handle(submit_request())
        self.assert_uncertain(first)
        self.assertEqual(gateway._transport.calls, 1)
        retry = gateway.handle(submit_request(client_order_id="client-2"))
        self.assert_rejected(retry, "DUPLICATE_OR_UNCERTAIN")
        self.assertEqual(gateway._transport.calls, 1)

    def test_server_error_is_uncertain(self) -> None:
        gateway = self.build(submit_mode="server_error")
        response = gateway.handle(submit_request())
        self.assert_uncertain(response)
        self.assertEqual(gateway._transport.calls, 1)

    def test_redirect_is_uncertain(self) -> None:
        gateway = self.build(submit_mode="redirect")
        response = gateway.handle(submit_request())
        self.assert_uncertain(response)
        self.assertEqual(gateway._transport.calls, 1)

    def test_state_is_durable_across_gateway_instances(self) -> None:
        first = self.build()
        self.assertIs(first.handle(submit_request())["ok"], True)
        second = self.build()
        response = second.handle(submit_request())
        self.assert_rejected(response, "DUPLICATE_OR_UNCERTAIN")
        self.assertEqual(second._transport.calls, 0)


class StatusTests(GatewayHarness):
    def test_filled_status_is_terminal(self) -> None:
        gateway = self.build()
        response = gateway.handle({"op": STATUS_OPERATION, "order_id": "mock-order-1"})
        self.assertIs(response["ok"], True, response)
        self.assertEqual(response["status"], "FILLED")
        self.assertEqual(response["action"], "TERMINAL")
        self.assertIs(response["reconcile_required"], False)
        self.assertIs(response["resubmit_allowed"], False)

    def test_pending_status_requires_polling(self) -> None:
        gateway = self.build(order_status={"order-9": "PARTIALLY_FILLED"})
        response = gateway.handle({"op": STATUS_OPERATION, "order_id": "order-9"})
        self.assertIs(response["ok"], True, response)
        self.assertEqual(response["action"], "POLL")
        self.assertIs(response["reconcile_required"], True)
        self.assertIs(response["resubmit_allowed"], False)

    def test_unknown_status_halts_without_resubmit(self) -> None:
        gateway = self.build()
        response = gateway.handle({"op": STATUS_OPERATION, "order_id": "not-found"})
        self.assertIs(response["ok"], False, response)
        self.assertEqual(response["status"], "UNKNOWN")
        self.assertEqual(response["action"], "HALT")
        self.assertIs(response["reconcile_required"], True)
        self.assertIs(response["resubmit_allowed"], False)


class StdioEntrypointTests(GatewayHarness):
    def _run(
        self,
        stdin: str,
        *,
        account_id: str = ACCOUNT_ID,
        scenario: dict[str, object] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(root / "src")
        env["AEGIS_GATEWAY_ACCOUNT_ID"] = account_id
        env["AEGIS_MOCK_SCENARIO"] = json.dumps(scenario or make_scenario())
        env["AEGIS_STATE_DIR"] = str(self.state_dir)
        return subprocess.run(
            [sys.executable, "-m", "trading_agent.gateway_stdio"],
            input=stdin,
            text=True,
            capture_output=True,
            env=env,
            timeout=30,
            check=False,
        )

    def test_stdio_serves_only_the_two_operations(self) -> None:
        requests = [
            "{not json",
            json.dumps({"op": "trading_order_place"}),
            json.dumps(submit_request()),
            json.dumps({"op": STATUS_OPERATION, "order_id": "mock-order-1"}),
            "x" * (64 * 1024 + 1),
        ]
        result = self._run("\n".join(requests) + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"event": "ready"', result.stderr)
        lines = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(lines), 5, lines)
        self.assertEqual(lines[0]["code"], "INVALID_REQUEST")
        self.assertEqual(lines[1]["code"], "INVALID_REQUEST")
        self.assertIs(lines[2]["ok"], True)
        self.assertEqual(lines[2]["order_id"], "mock-order-1")
        self.assertEqual(lines[3]["status"], "FILLED")
        self.assertEqual(lines[4]["code"], "INVALID_REQUEST")
        self.assertIn("64 KiB", lines[4]["detail"])

    def test_stdio_fails_startup_on_account_mismatch(self) -> None:
        result = self._run("", account_id="7654321")
        self.assertEqual(result.returncode, 2)
        self.assertIn("STARTUP_FAILED", result.stderr)
        self.assertEqual(result.stdout, "")


class SourceBoundaryTests(unittest.TestCase):
    def test_gateway_imports_no_network_client(self) -> None:
        root = Path(__file__).resolve().parents[1] / "src/trading_agent"
        banned = {
            "socket",
            "ssl",
            "http",
            "urllib",
            "requests",
            "aiohttp",
            "httpx",
            "websocket",
            "ftplib",
        }
        for name in ("paper_gateway.py", "gateway_stdio.py"):
            with self.subTest(module=name):
                tree = ast.parse((root / name).read_text(encoding="utf-8"))
                imported: set[str] = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imported.update(alias.name.split(".")[0] for alias in node.names)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        imported.add(node.module.split(".")[0])
                self.assertFalse(imported & banned, imported & banned)


if __name__ == "__main__":
    unittest.main()
