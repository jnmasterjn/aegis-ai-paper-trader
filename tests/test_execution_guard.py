import ast
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trading_agent.competition import COMPETITION_ACCOUNT_NAME, CompetitionAccount
from trading_agent.execution_guard import (
    GuardDecision,
    KillSwitch,
    OrderOutcome,
    ReconciliationAction,
    StaleDataGuard,
    SubmissionGuard,
    reconcile_outcome,
)

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
ACCOUNT = CompetitionAccount("9123456", COMPETITION_ACCOUNT_NAME, 2, 100)
MODULE_PATH = (
    Path(__file__).resolve().parents[1] / "src" / "trading_agent" / "execution_guard.py"
)


def datasets(**overrides):
    values = {
        "quote": NOW - timedelta(minutes=5),
        "account_snapshot": NOW - timedelta(minutes=10),
    }
    values.update(overrides)
    return values


def failed_codes(decision: GuardDecision):
    return {check.code for check in decision.failed}


class KillSwitchTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.path = Path(self._temp.name) / "HALT"

    def tearDown(self):
        self._temp.cleanup()

    def test_clear_when_file_absent(self):
        switch = KillSwitch(self.path)
        self.assertFalse(switch.engaged())
        self.assertTrue(switch.check().passed)

    def test_engaged_when_file_exists(self):
        self.path.write_text("operator halt\n", encoding="utf-8")
        switch = KillSwitch(self.path)
        self.assertTrue(switch.engaged())
        self.assertFalse(switch.check().passed)
        self.assertEqual(switch.check().code, "KILL_SWITCH_ENGAGED")


class StaleDataTests(unittest.TestCase):
    def test_fresh_data_passes(self):
        check = StaleDataGuard().check(datasets(), NOW)
        self.assertTrue(check.passed)
        self.assertEqual(check.code, "DATA_FRESH")

    def test_old_data_fails(self):
        check = StaleDataGuard(max_age=timedelta(minutes=15)).check(
            datasets(quote=NOW - timedelta(minutes=16)), NOW
        )
        self.assertFalse(check.passed)
        self.assertEqual(check.code, "STALE_DATA")
        self.assertIn("quote", check.detail)

    def test_future_data_fails(self):
        check = StaleDataGuard().check(
            datasets(quote=NOW + timedelta(minutes=5)), NOW
        )
        self.assertFalse(check.passed)
        self.assertIn("future", check.detail)

    def test_naive_timestamp_fails_closed(self):
        check = StaleDataGuard().check(
            datasets(quote=datetime(2026, 11, 22, 12, 0)), NOW
        )
        self.assertFalse(check.passed)
        self.assertIn("naive", check.detail)

    def test_missing_datasets_fail_closed(self):
        check = StaleDataGuard().check({}, NOW)
        self.assertFalse(check.passed)
        self.assertEqual(check.code, "DATA_MISSING")

    def test_naive_now_fails_closed(self):
        check = StaleDataGuard().check(datasets(), datetime(2026, 11, 22, 12, 0))
        self.assertFalse(check.passed)
        self.assertEqual(check.code, "CLOCK_INVALID")

    def test_constructor_rejects_bad_windows(self):
        with self.assertRaises(ValueError):
            StaleDataGuard(max_age=timedelta(0))
        with self.assertRaises(ValueError):
            StaleDataGuard(max_future_skew=timedelta(minutes=-1))


class ReconciliationTests(unittest.TestCase):
    def test_terminal_outcomes(self):
        for outcome in (
            OrderOutcome.FILLED,
            OrderOutcome.CANCELLED,
            OrderOutcome.REJECTED,
            "filled",
            "CANCELED",
        ):
            with self.subTest(outcome=outcome):
                result = reconcile_outcome(outcome)
                self.assertEqual(result.action, ReconciliationAction.TERMINAL)
                self.assertTrue(result.terminal)
                self.assertFalse(result.resubmit_allowed)

    def test_pending_and_partial_outcomes_poll(self):
        for outcome in (
            OrderOutcome.PENDING,
            OrderOutcome.PARTIALLY_FILLED,
            "OPEN",
            "submitted",
            "working",
        ):
            with self.subTest(outcome=outcome):
                result = reconcile_outcome(outcome)
                self.assertEqual(result.action, ReconciliationAction.POLL)
                self.assertFalse(result.resubmit_allowed)

    def test_unknown_or_unrecognised_outcomes_halt(self):
        for outcome in (OrderOutcome.UNKNOWN, "MYSTERY", "", None):
            with self.subTest(outcome=outcome):
                result = reconcile_outcome(outcome)
                self.assertEqual(result.action, ReconciliationAction.HALT)
                self.assertFalse(result.resubmit_allowed)
                self.assertIn("do not resubmit", result.detail)


class SubmissionGuardTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.halt = Path(self._temp.name) / "HALT"
        self.switch = KillSwitch(self.halt)
        self.freshness = StaleDataGuard()

    def tearDown(self):
        self._temp.cleanup()

    def guard(self, *, enabled=True, kill_switch="default", stale_data="default"):
        return SubmissionGuard(
            enabled=enabled,
            kill_switch=self.switch if kill_switch == "default" else kill_switch,
            stale_data=self.freshness if stale_data == "default" else stale_data,
        )

    def authorize(self, guard, **overrides):
        values = {
            "datasets": datasets(),
            "now": NOW,
            "account": ACCOUNT,
            "previous_outcome": None,
            "client_order_id": "sim-1",
        }
        values.update(overrides)
        return guard.authorize(**values)

    def test_execution_is_disabled_by_default(self):
        decision = SubmissionGuard().authorize(
            datasets=datasets(), now=NOW, account=ACCOUNT
        )
        self.assertFalse(decision.allowed)
        self.assertIn("EXECUTION_DISABLED", failed_codes(decision))

    def test_explicitly_disabled_guard_denies_a_perfect_request(self):
        decision = self.authorize(self.guard(enabled=False))
        self.assertFalse(decision.allowed)
        self.assertEqual(failed_codes(decision), {"EXECUTION_DISABLED"})

    def test_all_checks_pass_when_enabled_and_clean(self):
        decision = self.authorize(self.guard())
        self.assertTrue(decision.allowed, decision.reasons)
        self.assertEqual(
            {check.code for check in decision.checks},
            {
                "EXECUTION_ENABLED",
                "KILL_SWITCH_CLEAR",
                "DATA_FRESH",
                "ACCOUNT_VERIFIED",
                "NO_PRIOR_INTENT",
            },
        )

    def test_halt_file_denies(self):
        self.halt.write_text("halt\n", encoding="utf-8")
        decision = self.authorize(self.guard())
        self.assertFalse(decision.allowed)
        self.assertIn("KILL_SWITCH_ENGAGED", failed_codes(decision))

    def test_stale_data_denies(self):
        decision = self.authorize(
            self.guard(), datasets=datasets(quote=NOW - timedelta(hours=1))
        )
        self.assertFalse(decision.allowed)
        self.assertIn("STALE_DATA", failed_codes(decision))

    def test_missing_guard_components_fail_closed(self):
        decision = self.authorize(self.guard(kill_switch=None, stale_data=None))
        self.assertFalse(decision.allowed)
        self.assertEqual(
            failed_codes(decision),
            {"KILL_SWITCH_MISSING", "STALE_DATA_GUARD_MISSING"},
        )

    def test_unverified_account_denies(self):
        decision = self.authorize(self.guard(), account=None)
        self.assertFalse(decision.allowed)
        self.assertIn("ACCOUNT_UNVERIFIED", failed_codes(decision))

    def test_non_competition_account_denies(self):
        wrong = CompetitionAccount("9000002", "US Margin Account [Paper Trading]", 1, 100)
        decision = self.authorize(self.guard(), account=wrong)
        self.assertFalse(decision.allowed)
        self.assertIn("ACCOUNT_NOT_COMPETITION", failed_codes(decision))

    def test_unresolved_previous_outcome_denies(self):
        for outcome in (OrderOutcome.UNKNOWN, "mystery", OrderOutcome.PARTIALLY_FILLED):
            with self.subTest(outcome=outcome):
                decision = self.authorize(self.guard(), previous_outcome=outcome)
                self.assertFalse(decision.allowed)
                self.assertIn("PREVIOUS_OUTCOME_UNRESOLVED", failed_codes(decision))

    def test_terminal_previous_outcome_allows(self):
        for outcome in (OrderOutcome.FILLED, OrderOutcome.REJECTED, "cancelled"):
            with self.subTest(outcome=outcome):
                decision = self.authorize(self.guard(), previous_outcome=outcome)
                self.assertTrue(decision.allowed, decision.reasons)

    def test_all_failures_are_reported_together(self):
        self.halt.write_text("halt\n", encoding="utf-8")
        decision = self.authorize(
            self.guard(),
            datasets={"quote": NOW - timedelta(hours=2)},
            account=None,
            previous_outcome=OrderOutcome.UNKNOWN,
        )
        self.assertFalse(decision.allowed)
        self.assertEqual(
            failed_codes(decision),
            {
                "KILL_SWITCH_ENGAGED",
                "STALE_DATA",
                "ACCOUNT_UNVERIFIED",
                "PREVIOUS_OUTCOME_UNRESOLVED",
            },
        )

    def test_decision_is_serialisable_for_logs(self):
        payload = self.authorize(self.guard()).to_dict()
        self.assertTrue(payload["allowed"])
        self.assertIsInstance(payload["checks"], list)
        self.assertTrue(all("code" in check for check in payload["checks"]))

    def test_constructor_rejects_wrong_component_types(self):
        with self.assertRaises(TypeError):
            SubmissionGuard(enabled="yes")
        with self.assertRaises(TypeError):
            SubmissionGuard(kill_switch="/tmp/HALT")
        with self.assertRaises(TypeError):
            SubmissionGuard(stale_data=5)


class ModuleSourceTests(unittest.TestCase):
    def test_guard_module_cannot_open_network_connections(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        modules = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.append(node.module)
        banned = ("socket", "ssl", "http", "requests", "aiohttp", "urllib.request")
        offenders = [
            module
            for module in modules
            if any(module == name or module.startswith(name + ".") for name in banned)
        ]
        self.assertEqual(offenders, [])
