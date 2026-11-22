import unittest

from trading_agent.strategy import Trend, sma, trend_signal


class TrendSignalTests(unittest.TestCase):
    def test_uptrend_is_long(self):
        closes = [100.0 + i for i in range(60)]
        self.assertIs(trend_signal(closes, fast=10, slow=30), Trend.LONG)

    def test_downtrend_is_flat(self):
        closes = [200.0 - i for i in range(60)]
        self.assertIs(trend_signal(closes, fast=10, slow=30), Trend.FLAT)

    def test_sma_uses_latest_window(self):
        self.assertAlmostEqual(sma([1.0, 2.0, 3.0, 4.0], 2), 3.5)

    def test_rejects_inverted_windows(self):
        with self.assertRaises(ValueError):
            trend_signal([1.0] * 60, fast=30, slow=10)

    def test_rejects_short_history(self):
        with self.assertRaises(ValueError):
            trend_signal([1.0] * 20, fast=10, slow=30)


if __name__ == "__main__":
    unittest.main()
