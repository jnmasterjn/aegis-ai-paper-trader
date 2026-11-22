import unittest
from datetime import date, timedelta

from trading_agent.market_data import Bar, MarketDataError, SymbolSnapshot
from trading_agent.strategy import (
    MomentumParams,
    SignalAction,
    evaluate_momentum,
)


def snapshot(closes, symbol="AAA"):
    start = date(2026, 1, 1)
    bars = tuple(
        Bar(
            date=(start + timedelta(days=index)).isoformat(),
            open=close,
            high=close * 1.005,
            low=close * 0.995,
            close=close,
            volume=1_000,
        )
        for index, close in enumerate(closes)
    )
    return SymbolSnapshot(
        symbol=symbol,
        name=symbol,
        last_price=closes[-1],
        prev_close=closes[-2],
        data_date="2026-11-20",
        sec_status="NORMAL",
        bars=bars,
    )


def uptrend(count=60):
    return [100.0 + 0.3 * index for index in range(count)]


class MomentumEntryTests(unittest.TestCase):
    def test_steady_uptrend_triggers_buy(self):
        decision = evaluate_momentum(snapshot(uptrend()), held=False)
        self.assertIs(decision.action, SignalAction.BUY)
        self.assertTrue(all(rule.passed for rule in decision.rules))
        names = {rule.name for rule in decision.rules}
        self.assertEqual(
            names, {"trend_entry", "momentum_entry", "extension_entry", "crash_guard"}
        )

    def test_downtrend_does_not_buy(self):
        closes = [200.0 - index for index in range(60)]
        decision = evaluate_momentum(snapshot(closes), held=False)
        self.assertIs(decision.action, SignalAction.HOLD)
        failed = {rule.name for rule in decision.rules if not rule.passed}
        self.assertIn("trend_entry", failed)

    def test_overextended_price_is_not_chased(self):
        closes = [100.0] * 59 + [125.0]
        decision = evaluate_momentum(snapshot(closes), held=False)
        self.assertIs(decision.action, SignalAction.HOLD)
        failed = {rule.name for rule in decision.rules if not rule.passed}
        self.assertIn("extension_entry", failed)

    def test_crash_day_blocks_entry(self):
        closes = uptrend()
        closes[-1] = closes[-2] * 0.90
        decision = evaluate_momentum(snapshot(closes), held=False)
        self.assertIs(decision.action, SignalAction.HOLD)
        failed = {rule.name for rule in decision.rules if not rule.passed}
        self.assertIn("crash_guard", failed)

    def test_insufficient_history_raises(self):
        with self.assertRaises(MarketDataError):
            evaluate_momentum(snapshot(uptrend(40)), held=False)

    def test_parameters_are_validated(self):
        with self.assertRaises(ValueError):
            evaluate_momentum(
                snapshot(uptrend()),
                held=False,
                params=MomentumParams(fast=50, slow=20),
            )


class MomentumExitTests(unittest.TestCase):
    def test_held_uptrend_keeps_position(self):
        decision = evaluate_momentum(snapshot(uptrend()), held=True)
        self.assertIs(decision.action, SignalAction.HOLD)
        self.assertTrue(all(rule.passed for rule in decision.rules))

    def test_trend_break_exits(self):
        closes = [200.0 - index for index in range(60)]
        decision = evaluate_momentum(snapshot(closes), held=True)
        self.assertIs(decision.action, SignalAction.SELL)
        failed = {rule.name for rule in decision.rules if not rule.passed}
        self.assertIn("trend_exit", failed)

    def test_crash_day_exits(self):
        closes = uptrend()
        closes[-1] = closes[-2] * 0.90
        decision = evaluate_momentum(snapshot(closes), held=True)
        self.assertIs(decision.action, SignalAction.SELL)
        failed = {rule.name for rule in decision.rules if not rule.passed}
        self.assertIn("crash_exit", failed)

    def test_negative_momentum_exits_even_above_slow_average(self):
        closes = [100.0] * 60
        closes[39] = 300.0
        for index in range(40, 60):
            closes[index] = 150.0
        decision = evaluate_momentum(snapshot(closes), held=True)
        self.assertIs(decision.action, SignalAction.SELL)
        failed = {rule.name for rule in decision.rules if not rule.passed}
        self.assertIn("momentum_exit", failed)


if __name__ == "__main__":
    unittest.main()
