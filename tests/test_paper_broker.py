import tempfile
import unittest
from pathlib import Path

from trading_agent.config import AgentConfig
from trading_agent.models import OrderRequest, Quote, RiskDecision, Side
from trading_agent.paper_broker import PaperBroker


def make_config(**overrides):
    values = {
        "mode": "paper",
        "base_currency": "USD",
        "starting_cash": 100_000.0,
        "allowlist": frozenset({"AAPL", "MSFT"}),
        "max_open_positions": 3,
        "max_position_pct": 0.10,
        "max_order_pct": 0.05,
        "max_daily_loss_pct": 0.02,
        "max_trades_per_day": 5,
        "commission_per_order": 1.0,
        "slippage_bps": 5.0,
    }
    values.update(overrides)
    return AgentConfig(**values)


class PaperBrokerTests(unittest.TestCase):
    def setUp(self):
        self.config = make_config()
        self.broker = PaperBroker(self.config)
        self.quote = Quote("AAPL", 100.0, as_of="2026-01-02T15:30:00+00:00")
        self.sell_quote = Quote("AAPL", 110.0, as_of="2026-01-03T15:30:00+00:00")

    def buy(self, quantity=10):
        return self.broker.execute(
            OrderRequest("AAPL", Side.BUY, quantity),
            self.quote,
            RiskDecision(True),
        )

    def test_buy_updates_cash_and_position(self):
        fill = self.buy()
        self.assertAlmostEqual(fill.price, 100.05)
        self.assertAlmostEqual(self.broker.cash, 98_998.50)
        position = self.broker.positions["AAPL"]
        self.assertEqual(position.quantity, 10)
        self.assertAlmostEqual(position.avg_cost, 100.15)
        self.assertEqual(len(self.broker.fills), 1)

    def test_sell_realizes_profit_and_closes_position(self):
        self.buy()
        fill = self.broker.execute(
            OrderRequest("AAPL", Side.SELL, 10),
            self.sell_quote,
            RiskDecision(True),
        )
        self.assertAlmostEqual(fill.price, 109.945)
        self.assertAlmostEqual(fill.realized_pnl, 96.95)
        self.assertNotIn("AAPL", self.broker.positions)
        self.assertAlmostEqual(self.broker.cash, 100_096.95)
        self.assertAlmostEqual(self.broker.realized_pnl, 96.95)

    def test_rejects_unapproved_order(self):
        with self.assertRaises(PermissionError):
            self.broker.execute(
                OrderRequest("AAPL", Side.BUY, 1),
                self.quote,
                RiskDecision(False, ("blocked for test",)),
            )

    def test_rejects_sell_without_position(self):
        with self.assertRaises(PermissionError):
            self.broker.execute(
                OrderRequest("AAPL", Side.SELL, 1),
                self.quote,
                RiskDecision(True),
            )

    def test_rejects_buy_above_cash(self):
        with self.assertRaises(PermissionError):
            self.broker.execute(
                OrderRequest("AAPL", Side.BUY, 2_000),
                self.quote,
                RiskDecision(True),
            )

    def test_mark_to_market_uses_supplied_prices(self):
        self.buy()
        self.assertAlmostEqual(
            self.broker.mark_to_market({"AAPL": 110.0}),
            100_098.50,
        )

    def test_state_round_trips_through_json(self):
        self.buy()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper_state.json"
            self.broker.save(path)
            loaded = PaperBroker.load(self.config, path)
        self.assertAlmostEqual(loaded.cash, self.broker.cash)
        self.assertEqual(loaded.positions["AAPL"].quantity, 10)
        self.assertEqual(len(loaded.fills), 1)
        self.assertEqual(loaded.fills[0].side, Side.BUY)

    def test_missing_state_starts_with_configured_cash(self):
        with tempfile.TemporaryDirectory() as tmp:
            loaded = PaperBroker.load(self.config, Path(tmp) / "missing.json")
        self.assertAlmostEqual(loaded.cash, 100_000.0)
        self.assertEqual(loaded.positions, {})


if __name__ == "__main__":
    unittest.main()
