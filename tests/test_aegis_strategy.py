import unittest
from datetime import date, timedelta

from trading_agent.aegis_strategy import (
    AegisAction,
    AegisParams,
    AegisStrategyError,
    assess_market_regime,
    evaluate_aegis_symbol,
    rsi_wilder,
)
from trading_agent.market_data import Bar, MarketSnapshot, SymbolSnapshot


def snapshot(closes, *, symbol="AAA", volumes=None):
    start = date(2026, 1, 1)
    volumes = volumes or [1_000] * len(closes)
    bars = tuple(
        Bar(
            date=(start + timedelta(days=index)).isoformat(),
            open=close,
            high=close * 1.004,
            low=close * 0.996,
            close=close,
            volume=volumes[index],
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


def entry_closes(*, last_jump=1.2):
    closes = [100.0]
    for index in range(40):
        closes.append(closes[-1] + (0.8 if index % 2 == 0 else -0.4))
    closes.append(closes[-1] + last_jump)
    return closes


def entry_volumes(*, last_volume=1_500):
    return [1_000] * (len(entry_closes()) - 1) + [last_volume]


def market_snapshot(*symbols):
    return MarketSnapshot(
        source="synthetic test data",
        source_type="moomoo_remote_mcp_read_only",
        data_date="2026-11-20",
        retrieved_at="2026-11-22T00:00:00Z",
        symbols={item.symbol: item for item in symbols},
    )


def risk_on_regime():
    up = [100.0 + 0.3 * index for index in range(60)]
    return assess_market_regime(
        market_snapshot(snapshot(up, symbol="SPY"), snapshot(up, symbol="QQQ"))
    )


def failed_rules(signal):
    return {rule.name for rule in signal.rules if not rule.passed}


class AegisEntryTests(unittest.TestCase):
    def test_entry_series_passes_all_rules(self):
        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(), volumes=entry_volumes()),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.BUY)
        self.assertTrue(signal.data_available)
        self.assertEqual(
            {rule.name for rule in signal.rules},
            {
                "data_available",
                "market_regime",
                "sma20_entry",
                "rsi_entry",
                "breakout_5",
                "relative_volume",
                "crash_guard",
            },
        )
        self.assertTrue(all(rule.passed for rule in signal.rules))
        self.assertAlmostEqual(signal.indicators.rsi, 69.92, places=2)
        self.assertAlmostEqual(signal.indicators.relative_volume, 1.5, places=4)

    def test_rsi_above_70_blocks_entry(self):
        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(last_jump=2.0), volumes=entry_volumes()),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertIn("rsi_entry", failed_rules(signal))
        self.assertGreater(signal.indicators.rsi, 70)

    def test_relative_volume_must_exceed_1_2x(self):
        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(), volumes=entry_volumes(last_volume=1_200)),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertIn("relative_volume", failed_rules(signal))
        self.assertAlmostEqual(signal.indicators.relative_volume, 1.2, places=4)

    def test_breakout_requires_close_above_prior_five_session_high(self):
        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(last_jump=0.0), volumes=entry_volumes()),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertIn("breakout_5", failed_rules(signal))
        self.assertNotIn("rsi_entry", failed_rules(signal))

    def test_crash_day_blocks_entry(self):
        closes = entry_closes()
        closes[-1] = closes[-2] * 0.90
        signal = evaluate_aegis_symbol(
            snapshot(closes, volumes=entry_volumes()),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertIn("crash_guard", failed_rules(signal))

    def test_downtrend_does_not_buy(self):
        closes = [200.0 - index for index in range(60)]
        signal = evaluate_aegis_symbol(
            snapshot(closes),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertIn("sma20_entry", failed_rules(signal))

    def test_insufficient_history_is_a_data_hold(self):
        signal = evaluate_aegis_symbol(
            snapshot(entry_closes()[:20]),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertFalse(signal.data_available)
        self.assertIsNone(signal.indicators)
        self.assertEqual(failed_rules(signal), {"data_available"})

    def test_zero_volume_is_a_data_hold(self):
        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(), volumes=entry_volumes(last_volume=0)),
            held=False,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertFalse(signal.data_available)
        self.assertIn("volume", signal.reasons[0])


class AegisRegimeTests(unittest.TestCase):
    def test_missing_proxies_fail_closed(self):
        regime = assess_market_regime(
            market_snapshot(snapshot(entry_closes()))
        )
        self.assertEqual(regime.status, "UNAVAILABLE")
        self.assertFalse(regime.risk_on)

        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(), volumes=entry_volumes()),
            held=False,
            market_regime=regime,
        )
        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertIn("market_regime", failed_rules(signal))

    def test_risk_off_proxy_blocks_entry(self):
        down = [200.0 - index for index in range(60)]
        up = [100.0 + 0.3 * index for index in range(60)]
        regime = assess_market_regime(
            market_snapshot(snapshot(down, symbol="SPY"), snapshot(up, symbol="QQQ"))
        )
        self.assertEqual(regime.status, "RISK_OFF")
        self.assertFalse(regime.risk_on)

        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(), volumes=entry_volumes()),
            held=False,
            market_regime=regime,
        )
        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertIn("market_regime", failed_rules(signal))

    def test_risk_on_requires_both_proxies_above_regime_sma(self):
        up = [100.0 + 0.3 * index for index in range(60)]
        regime = assess_market_regime(
            market_snapshot(snapshot(up, symbol="SPY"), snapshot(up, symbol="QQQ"))
        )
        self.assertEqual(regime.status, "RISK_ON")
        self.assertTrue(regime.risk_on)


class AegisExitTests(unittest.TestCase):
    def test_held_uptrend_keeps_position(self):
        closes = [100.0 + 0.3 * index for index in range(60)]
        signal = evaluate_aegis_symbol(
            snapshot(closes),
            held=True,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.HOLD)
        self.assertTrue(all(rule.passed for rule in signal.rules))

    def test_trend_break_exits(self):
        closes = [200.0 - index for index in range(60)]
        signal = evaluate_aegis_symbol(
            snapshot(closes),
            held=True,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.EXIT)
        self.assertIn("sma20_exit", failed_rules(signal))

    def test_crash_day_exits(self):
        closes = entry_closes()
        closes[-1] = closes[-2] * 0.90
        signal = evaluate_aegis_symbol(
            snapshot(closes, volumes=entry_volumes()),
            held=True,
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.EXIT)
        self.assertIn("crash_exit", failed_rules(signal))

    def test_rsi_exit_floor_is_enforced(self):
        signal = evaluate_aegis_symbol(
            snapshot(entry_closes(), volumes=entry_volumes()),
            held=True,
            params=AegisParams(exit_rsi=99.0),
            market_regime=risk_on_regime(),
        )

        self.assertIs(signal.action, AegisAction.EXIT)
        self.assertEqual(failed_rules(signal), {"rsi_exit"})

    def test_atr_stop_exits(self):
        closes = entry_closes()
        signal = evaluate_aegis_symbol(
            snapshot(closes, volumes=entry_volumes()),
            held=True,
            market_regime=risk_on_regime(),
            stop_price=closes[-1] + 1.0,
        )

        self.assertIs(signal.action, AegisAction.EXIT)
        self.assertIn("atr_stop", failed_rules(signal))

    def test_parameters_are_validated(self):
        with self.assertRaises(AegisStrategyError):
            AegisParams(rsi_min=80, rsi_max=60)
        with self.assertRaises(AegisStrategyError):
            AegisParams(min_relative_volume=0)
        with self.assertRaises(AegisStrategyError):
            rsi_wilder([1.0] * 10)


if __name__ == "__main__":
    unittest.main()
