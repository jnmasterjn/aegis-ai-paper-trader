import unittest

from trading_agent.config import AgentConfig
from trading_agent.models import OrderRequest, Position, Side
from trading_agent.risk import RiskContext, RiskEngine


def make_config(**overrides):
    values = {
        "mode": "paper",
        "base_currency": "USD",
        "starting_cash": 100_000.0,
        "allowlist": frozenset({"AAPL", "MSFT", "NVDA", "AMZN"}),
        "max_open_positions": 3,
        "max_position_pct": 0.10,
        "max_order_pct": 0.05,
        "max_daily_loss_pct": 0.02,
        "max_trades_per_day": 5,
        "commission_per_order": 0.0,
        "slippage_bps": 5.0,
    }
    values.update(overrides)
    return AgentConfig(**values)


def make_context(**overrides):
    values = {
        "equity": 100_000.0,
        "positions": {},
        "daily_pnl": 0.0,
        "trades_today": 0,
    }
    values.update(overrides)
    return RiskContext(**values)


class RiskEngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = RiskEngine(make_config())

    def test_approves_order_within_limits(self):
        decision = self.engine.evaluate(
            OrderRequest("AAPL", Side.BUY, 10), make_context(), 200.0
        )
        self.assertTrue(decision.approved, decision.reasons)

    def test_blocks_symbol_outside_allowlist(self):
        decision = self.engine.evaluate(
            OrderRequest("TSLA", Side.BUY, 1), make_context(), 200.0
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("allowlist" in reason for reason in decision.reasons))

    def test_blocks_oversized_order(self):
        decision = self.engine.evaluate(
            OrderRequest("AAPL", Side.BUY, 100), make_context(), 200.0
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("order notional" in reason for reason in decision.reasons))

    def test_blocks_projected_position_above_cap(self):
        positions = {"AAPL": Position("AAPL", 40, 200.0)}
        decision = self.engine.evaluate(
            OrderRequest("AAPL", Side.BUY, 20),
            make_context(positions=positions),
            200.0,
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("projected position" in reason for reason in decision.reasons))

    def test_blocks_new_buy_at_daily_loss_limit(self):
        decision = self.engine.evaluate(
            OrderRequest("AAPL", Side.BUY, 1),
            make_context(daily_pnl=-2_000.0),
            100.0,
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("daily loss" in reason for reason in decision.reasons))

    def test_allows_sell_to_reduce_position_during_drawdown(self):
        positions = {"AAPL": Position("AAPL", 10, 150.0)}
        decision = self.engine.evaluate(
            OrderRequest("AAPL", Side.SELL, 5),
            make_context(positions=positions, daily_pnl=-3_000.0),
            100.0,
        )
        self.assertTrue(decision.approved, decision.reasons)

    def test_blocks_short_sell(self):
        decision = self.engine.evaluate(
            OrderRequest("AAPL", Side.SELL, 1), make_context(), 100.0
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("no shorting" in reason for reason in decision.reasons))

    def test_blocks_new_position_at_open_limit(self):
        positions = {
            "AAPL": Position("AAPL", 1, 200.0),
            "MSFT": Position("MSFT", 1, 200.0),
            "NVDA": Position("NVDA", 1, 200.0),
        }
        decision = self.engine.evaluate(
            OrderRequest("AMZN", Side.BUY, 1),
            make_context(positions=positions),
            100.0,
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("open positions" in reason for reason in decision.reasons))

    def test_blocks_buy_after_trade_cap(self):
        decision = self.engine.evaluate(
            OrderRequest("AAPL", Side.BUY, 1),
            make_context(trades_today=5),
            100.0,
        )
        self.assertFalse(decision.approved)
        self.assertTrue(any("trade cap" in reason for reason in decision.reasons))

    def test_rejects_non_paper_mode(self):
        with self.assertRaises(ValueError):
            make_config(mode="live")


if __name__ == "__main__":
    unittest.main()
