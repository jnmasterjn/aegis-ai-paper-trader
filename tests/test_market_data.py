import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from trading_agent.market_data import MarketDataError, SNAPSHOT_SOURCE_TYPE, load_snapshot


def series(count=60, start=100.0, step=0.3):
    bars = []
    for index in range(count):
        price = start + index * step
        day = date(2026, 8, 1) + timedelta(days=index)
        bars.append(
            {
                "date": day.isoformat(),
                "open": price,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000,
            }
        )
    return bars


def payload(symbol="AAA", bars=None):
    bars = bars or series()
    return {
        "schema_version": 1,
        "source": "mcp__moomoo-mcp__quote_stock_quote",
        "source_type": SNAPSHOT_SOURCE_TYPE,
        "data_date": "2026-11-20",
        "quote_retrieved_at": "2026-11-22T07:54:33Z",
        "symbols": {
            symbol: {
                "name": "Synthetic",
                "last_price": bars[-1]["close"],
                "prev_close": bars[-2]["close"],
                "data_date": "2026-11-20",
                "sec_status": "NORMAL",
                "bars": bars,
            }
        },
    }


class SnapshotLoaderTests(unittest.TestCase):
    def _load(self, raw):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        )
        with handle as stream:
            json.dump(raw, stream)
        self.addCleanup(Path(handle.name).unlink)
        return load_snapshot(handle.name)

    def test_loads_valid_snapshot(self):
        snapshot = self._load(payload())
        self.assertEqual(snapshot.source_type, SNAPSHOT_SOURCE_TYPE)
        symbol = snapshot.get("aaa")
        self.assertIsNotNone(symbol)
        self.assertEqual(len(symbol.bars), 60)
        self.assertAlmostEqual(symbol.last_price, 100.0 + 59 * 0.3)
        self.assertGreater(symbol.daily_change_pct, 0)

    def test_rejects_untrusted_source_type(self):
        raw = payload()
        raw["source_type"] = "local_simulator"
        with self.assertRaises(MarketDataError):
            self._load(raw)

    def test_rejects_missing_timestamp(self):
        raw = payload()
        del raw["quote_retrieved_at"]
        with self.assertRaises(MarketDataError):
            self._load(raw)

    def test_rejects_unsorted_bars(self):
        raw = payload()
        bars = raw["symbols"]["AAA"]["bars"]
        bars[0], bars[1] = bars[1], bars[0]
        with self.assertRaises(MarketDataError):
            self._load(raw)

    def test_rejects_quote_bar_mismatch(self):
        raw = payload()
        raw["symbols"]["AAA"]["last_price"] *= 1.10
        with self.assertRaises(MarketDataError):
            self._load(raw)

    def test_rejects_invalid_ohlc(self):
        raw = payload()
        raw["symbols"]["AAA"]["bars"][-1]["high"] = 1.0
        with self.assertRaises(MarketDataError):
            self._load(raw)

    def test_rejects_missing_required_field(self):
        raw = payload()
        del raw["symbols"]["AAA"]["sec_status"]
        with self.assertRaises(MarketDataError):
            self._load(raw)

    def test_history_requirement_is_enforced(self):
        snapshot = self._load(payload())
        with self.assertRaises(MarketDataError):
            snapshot.get("AAA").require_history(120)


if __name__ == "__main__":
    unittest.main()
