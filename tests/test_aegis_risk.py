import tempfile
import unittest
from pathlib import Path

from trading_agent.aegis_risk import AegisLimits, AegisRiskEngine, AegisRiskError
from trading_agent.models import Position


def engine():
    return AegisRiskEngine(AegisLimits())


def evaluate(**overrides):
    values = {
        "symbol": "NVDA",
        "price": 100.0,
        "atr": 5.0,
        "equity": 100_000.0,
        "cash": 100_000.0,
        "positions": {},
        "prices": {},
        "daily_pnl": 0.0,
        "peak_equity": 100_000.0,
        "trades_today": 0,
    }
    values.update(overrides)
    return engine().evaluate_entry(**values)


class AegisSizingTests(unittest.TestCase):
    def test_risk_budget_sizes_the_entry_and_sets_atr_stop(self):
        decision = evaluate()

        self.assertTrue(decision.approved, decision.reasons)
        self.assertEqual(decision.quantity, 50)
        self.assertEqual(decision.stop_price, 90.0)
        self.assertEqual(decision.risk_per_share, 10.0)
        self.assertAlmostEqual(decision.planned_risk, 500.0)
        self.assertAlmostEqual(decision.planned_risk_pct, 0.005)
        self.assertAlmostEqual(decision.position_value, 5_000.0)
        self.assertLessEqual(decision.planned_risk, 500.0)

    def test_position_cap_binds_before_risk_budget(self):
        decision = evaluate(atr=0.5)

        self.assertTrue(decision.approved, decision.reasons)
        self.assertEqual(decision.quantity, 100)
        self.assertAlmostEqual(decision.position_value, 10_000.0)
        self.assertLessEqual(decision.position_value, 0.10 * 100_000.0)

    def test_three_positions_use_exactly_thirty_percent_gross(self):
        positions = {
            "AAPL": Position("AAPL", 100, 100.0),
            "MSFT": Position("MSFT", 100, 100.0),
        }
        decision = evaluate(
            positions=positions,
            prices={"AAPL": 100.0, "MSFT": 100.0},
            atr=0.1,
        )

        self.assertTrue(decision.approved, decision.reasons)
        self.assertEqual(decision.quantity, 100)
        self.assertAlmostEqual(decision.projected_gross_exposure_pct, 0.30)

    def test_existing_gross_above_cap_blocks_entry(self):
        positions = {
            "AAPL": Position("AAPL", 160, 100.0),
            "MSFT": Position("MSFT", 160, 100.0),
        }
        decision = evaluate(
            positions=positions,
            prices={"AAPL": 100.0, "MSFT": 100.0},
        )

        self.assertFalse(decision.approved)
        self.assertEqual(decision.quantity, 0)
        self.assertTrue(any("gross exposure" in reason for reason in decision.reasons))

    def test_high_atr_keeps_planned_risk_inside_budget(self):
        decision = evaluate(atr=20.0)

        self.assertTrue(decision.approved, decision.reasons)
        self.assertEqual(decision.quantity, 12)
        self.assertAlmostEqual(decision.planned_risk, 480.0)
        self.assertLessEqual(decision.planned_risk, 0.005 * 100_000.0)


class AegisVetoTests(unittest.TestCase):
    def test_fourth_position_is_blocked(self):
        positions = {
            "AAPL": Position("AAPL", 1, 100.0),
            "MSFT": Position("MSFT", 1, 100.0),
            "AMZN": Position("AMZN", 1, 100.0),
        }
        decision = evaluate(
            positions=positions,
            prices={"AAPL": 100.0, "MSFT": 100.0, "AMZN": 100.0},
        )

        self.assertFalse(decision.approved)
        self.assertTrue(any("maximum 3 open positions" in reason for reason in decision.reasons))

    def test_duplicate_symbol_is_blocked(self):
        positions = {"NVDA": Position("NVDA", 10, 90.0)}
        decision = evaluate(
            positions=positions, prices={"NVDA": 100.0}, cash=99_000.0
        )

        self.assertFalse(decision.approved)
        self.assertTrue(any("already held" in reason for reason in decision.reasons))

    def test_one_percent_daily_loss_blocks_new_buys(self):
        decision = evaluate(daily_pnl=-1_000.0)

        self.assertFalse(decision.approved)
        self.assertTrue(decision.reduce_only)
        self.assertTrue(any("daily loss" in reason for reason in decision.reasons))

    def test_three_percent_drawdown_triggers_reduce_only(self):
        decision = evaluate(equity=97_000.0, peak_equity=100_000.0, cash=97_000.0)

        self.assertFalse(decision.approved)
        self.assertTrue(decision.risk_off)
        self.assertTrue(decision.reduce_only)
        self.assertTrue(any("drawdown" in reason for reason in decision.reasons))

    def test_missing_mark_blocks_new_buys(self):
        positions = {"AAPL": Position("AAPL", 10, 100.0)}
        decision = evaluate(positions=positions, prices={})

        self.assertFalse(decision.approved)
        self.assertTrue(any("missing marks" in reason for reason in decision.reasons))

    def test_trade_cap_blocks_new_buys(self):
        decision = evaluate(trades_today=5)

        self.assertFalse(decision.approved)
        self.assertTrue(any("trade cap" in reason for reason in decision.reasons))

    def test_invalid_atr_raises(self):
        with self.assertRaises(AegisRiskError):
            evaluate(atr=0.0)
        with self.assertRaises(AegisRiskError):
            evaluate(equity=0.0)


class AegisExitRiskTests(unittest.TestCase):
    def test_exit_is_allowed_during_drawdown_and_daily_loss(self):
        positions = {"AAPL": Position("AAPL", 10, 150.0)}
        decision = engine().evaluate_exit("AAPL", 5, positions=positions)

        self.assertTrue(decision.approved, decision.reasons)
        self.assertEqual(decision.quantity, 5)

    def test_exit_cannot_exceed_the_held_quantity(self):
        positions = {"AAPL": Position("AAPL", 10, 150.0)}
        decision = engine().evaluate_exit("AAPL", 11, positions=positions)

        self.assertFalse(decision.approved)
        self.assertTrue(any("only 10 held" in reason for reason in decision.reasons))

    def test_exit_requires_a_position(self):
        decision = engine().evaluate_exit("AAPL", 1, positions={})

        self.assertFalse(decision.approved)
        self.assertTrue(any("not held" in reason for reason in decision.reasons))


class AegisLimitsTests(unittest.TestCase):
    def test_limits_are_validated(self):
        with self.assertRaises(AegisRiskError):
            AegisLimits(max_positions=0)
        with self.assertRaises(AegisRiskError):
            AegisLimits(max_position_pct=0.40, max_gross_exposure_pct=0.30)
        with self.assertRaises(AegisRiskError):
            AegisLimits(atr_stop_multiple=0)

    def test_limits_load_from_the_aegis_toml_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent.toml"
            path.write_text(
                "[aegis]\n"
                "max_positions = 2\n"
                "max_position_pct = 0.08\n"
                "max_gross_exposure_pct = 0.20\n"
                "risk_budget_pct = 0.004\n"
                "atr_stop_multiple = 2.5\n"
                "daily_loss_pct = 0.01\n"
                "drawdown_pct = 0.03\n",
                encoding="utf-8",
            )
            limits = AegisLimits.load(path)

        self.assertEqual(limits.max_positions, 2)
        self.assertEqual(limits.max_position_pct, 0.08)
        self.assertEqual(limits.max_gross_exposure_pct, 0.20)
        self.assertEqual(limits.risk_budget_pct, 0.004)
        self.assertEqual(limits.atr_stop_multiple, 2.5)


if __name__ == "__main__":
    unittest.main()
