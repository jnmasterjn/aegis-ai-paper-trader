import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from trading_agent.competition import CompetitionAccount
from trading_agent.config import AgentConfig
from trading_agent.dry_run import run_dry_run, size_buy_quantity
from trading_agent.market_data import Bar, MarketSnapshot, SymbolSnapshot
from trading_agent.paper_broker import PaperBroker


def make_config(**overrides):
    fields = {
        "mode": "paper",
        "base_currency": "USD",
        "starting_cash": 100_000.0,
        "allowlist": frozenset({"AAA"}),
        "max_open_positions": 5,
        "max_position_pct": 0.10,
        "max_order_pct": 0.05,
        "max_daily_loss_pct": 0.02,
        "max_trades_per_day": 5,
        "commission_per_order": 0.0,
        "slippage_bps": 5.0,
    }
    fields.update(overrides)
    return AgentConfig(**fields)


def symbol_snapshot(symbol, closes, sec_status="NORMAL"):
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
        sec_status=sec_status,
        bars=bars,
    )


def uptrend(count=60):
    return [100.0 + 0.3 * index for index in range(count)]


def market_snapshot(*symbols):
    return MarketSnapshot(
        source="synthetic test data",
        source_type="moomoo_remote_mcp_read_only",
        data_date="2026-11-20",
        retrieved_at="2026-11-22T00:00:00Z",
        symbols={item.symbol: item for item in symbols},
    )


class NoOrderBroker(PaperBroker):
    def execute(self, *args, **kwargs):
        raise AssertionError("dry run must never execute an order")

    def save(self, *args, **kwargs):
        raise AssertionError("dry run must never persist a fill")


class DryRunTests(unittest.TestCase):
    def test_uptrend_proposes_buy_without_executing(self):
        broker = NoOrderBroker(make_config())
        result = run_dry_run(
            make_config(), broker, market_snapshot(symbol_snapshot("AAA", uptrend()))
        )

        self.assertTrue(result.report["dry_run"])
        self.assertFalse(result.report["executed"])
        self.assertEqual(result.report["orders_sent"], 0)
        self.assertEqual(len(result.report["proposals"]), 1)
        proposal = result.report["proposals"][0]
        self.assertEqual(proposal["side"], "BUY")
        self.assertTrue(proposal["approved_by_risk_engine"])
        self.assertGreater(proposal["quantity"], 0)
        self.assertFalse(proposal["order_intent"]["sent"])
        self.assertIsNone(proposal["order_intent"]["acc_id"])
        self.assertEqual(broker.fills, [])
        self.assertEqual(broker.positions, {})

    def test_market_kill_switch_blocks_new_buys(self):
        spy = uptrend()
        spy[-1] = spy[-2] * 0.95
        config = make_config(allowlist=frozenset({"AAA", "SPY"}))
        broker = NoOrderBroker(config)
        result = run_dry_run(
            config,
            broker,
            market_snapshot(
                symbol_snapshot("AAA", uptrend()), symbol_snapshot("SPY", spy)
            ),
        )

        self.assertTrue(result.report["portfolio"]["market_kill_switch"])
        self.assertGreaterEqual(len(result.report["proposals"]), 1)
        for proposal in result.report["proposals"]:
            self.assertFalse(proposal["approved_by_risk_engine"])
            self.assertFalse(proposal["risk_evaluated"])
        self.assertEqual(broker.fills, [])

    def test_daily_loss_kill_switch_blocks_buys_and_hides_nothing(self):
        config = make_config()
        broker = NoOrderBroker(config)
        result = run_dry_run(
            config,
            broker,
            market_snapshot(symbol_snapshot("AAA", uptrend())),
            daily_pnl=-2_500.0,
        )

        self.assertTrue(result.report["portfolio"]["daily_loss_kill_switch"])
        self.assertEqual(result.report["summary"]["rejected"], 1)
        proposal = result.report["proposals"][0]
        self.assertFalse(proposal["approved_by_risk_engine"])
        self.assertTrue(proposal["risk_evaluated"])
        self.assertTrue(
            any("daily loss limit" in reason for reason in proposal["reasons"])
        )

    def test_missing_symbol_is_a_hold_evaluation(self):
        config = make_config(allowlist=frozenset({"AAA", "ZZZ"}))
        broker = NoOrderBroker(config)
        result = run_dry_run(
            config, broker, market_snapshot(symbol_snapshot("AAA", uptrend()))
        )

        evaluations = {item["symbol"]: item for item in result.report["evaluations"]}
        self.assertEqual(evaluations["ZZZ"]["action"], "HOLD")
        self.assertEqual(evaluations["ZZZ"]["rules"][0]["rule"], "data_available")
        self.assertFalse(evaluations["ZZZ"]["rules"][0]["passed"])
        self.assertNotIn("ZZZ", [item["symbol"] for item in result.report["proposals"]])

    def test_verified_account_is_the_only_order_target(self):
        account = CompetitionAccount(
            account_id="9123456",
            name="Moomoo x Qoder AI Paper Trading Agent Challenge",
            account_type=2,
            market_id=100,
        )
        config = make_config()
        result = run_dry_run(
            config,
            NoOrderBroker(config),
            market_snapshot(symbol_snapshot("AAA", uptrend())),
            account=account,
        )

        self.assertTrue(result.report["target_account"]["verified"])
        intent = result.report["proposals"][0]["order_intent"]
        self.assertEqual(intent["acc_id"], "9123456")
        self.assertEqual(intent["market"], 100)
        self.assertEqual(intent["tool_namespace"], "sim_trade_*")
        self.assertFalse(intent["sent"])

    def test_unverified_account_is_never_assumed(self):
        result = run_dry_run(
            make_config(),
            NoOrderBroker(make_config()),
            market_snapshot(symbol_snapshot("AAA", uptrend())),
        )
        self.assertFalse(result.report["target_account"]["verified"])
        self.assertIn("no account was selected", result.report["target_account"]["note"])

    def test_decision_log_records_runs_evaluations_and_rejections(self):
        config = make_config(allowlist=frozenset({"AAA"}))
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "logs" / "decision_log.jsonl"
            result = run_dry_run(
                config,
                NoOrderBroker(config),
                market_snapshot(symbol_snapshot("AAA", uptrend())),
                daily_pnl=-2_500.0,
                log_path=log_path,
            )
            entries = [
                json.loads(line)
                for line in log_path.read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(len(entries), len(result.log_entries))
        types = [entry["type"] for entry in entries]
        self.assertEqual(types[0], "run")
        self.assertIn("evaluation", types)
        self.assertIn("proposal", types)
        self.assertTrue(all(entry["run_id"] == result.report["run_id"] for entry in entries))
        rejected = next(entry for entry in entries if entry["type"] == "proposal")
        self.assertFalse(rejected["approved_by_risk_engine"])
        self.assertTrue(rejected["reasons"])


class SizingTests(unittest.TestCase):
    def test_buy_size_stays_inside_order_budget(self):
        config = make_config(max_order_pct=0.05)
        quantity = size_buy_quantity(100_000.0, 117.7, config)
        self.assertEqual(quantity, 42)
        self.assertLessEqual(quantity * 117.7, 5_000.0)

    def test_expensive_symbol_rounds_to_zero(self):
        config = make_config(max_order_pct=0.05)
        self.assertEqual(size_buy_quantity(100_000.0, 6_000.0, config), 0)


if __name__ == "__main__":
    unittest.main()
