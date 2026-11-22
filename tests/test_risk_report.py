import json
import tempfile
import unittest
from pathlib import Path

from trading_agent.config import AgentConfig
from trading_agent.market_data import Bar, MarketSnapshot, SymbolSnapshot
from trading_agent.models import Fill, Position, Side
from trading_agent.paper_broker import PaperBroker
from trading_agent.risk_report import (
    RiskReportError,
    build_risk_report,
    render_markdown,
)

AS_OF = "2026-11-22T12:00:00Z"


def make_config(**overrides):
    fields = {
        "mode": "paper",
        "base_currency": "USD",
        "starting_cash": 100_000.0,
        "allowlist": frozenset({"AAPL", "MSFT", "NVDA", "SPY", "QQQ"}),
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


def broker_with_position(config, symbol="AAPL", quantity=100, avg_cost=100.0):
    broker = PaperBroker(config)
    broker.cash = 90_000.0
    broker.positions[symbol] = Position(symbol, quantity, avg_cost)
    return broker


def symbol_snapshot(symbol, last_price, prev_close):
    bars = (
        Bar(
            date="2026-11-19",
            open=prev_close,
            high=prev_close * 1.01,
            low=prev_close * 0.99,
            close=prev_close,
            volume=1_000,
        ),
        Bar(
            date="2026-11-20",
            open=last_price,
            high=last_price * 1.01,
            low=last_price * 0.99,
            close=last_price,
            volume=1_000,
        ),
    )
    return SymbolSnapshot(
        symbol=symbol,
        name=symbol,
        last_price=last_price,
        prev_close=prev_close,
        data_date="2026-11-20",
        sec_status="NORMAL",
        bars=bars,
    )


def market_snapshot(*symbols):
    return MarketSnapshot(
        source="synthetic test data",
        source_type="moomoo_remote_mcp_read_only",
        data_date="2026-11-20",
        retrieved_at="2026-11-22T00:00:00Z",
        symbols={item.symbol: item for item in symbols},
    )


def check(report, name):
    return next(item for item in report["checks"] if item["check"] == name)


class RiskReportTests(unittest.TestCase):
    def test_empty_paper_account_is_reported_without_orders(self):
        config = make_config()
        report = build_risk_report(config, PaperBroker(config), as_of=AS_OF)

        self.assertTrue(report["paper_only"])
        self.assertEqual(report["orders_sent"], 0)
        self.assertEqual(report["account"]["equity"], 100_000.0)
        self.assertEqual(report["positions"], [])
        self.assertFalse(report["blocks"]["new_buys_blocked"])
        self.assertEqual(check(report, "market_guard")["status"], "UNAVAILABLE")
        self.assertEqual(report["overall_status"], "WARNING")

    def test_positions_are_marked_and_concentration_breach_is_visible(self):
        config = make_config()
        broker = broker_with_position(config)
        snapshot = market_snapshot(symbol_snapshot("AAPL", 200.0, 198.0))
        report = build_risk_report(
            config, broker, snapshot=snapshot, as_of=AS_OF
        )

        self.assertEqual(report["account"]["equity"], 110_000.0)
        self.assertEqual(report["account"]["gross_exposure"], 20_000.0)
        self.assertAlmostEqual(
            report["account"]["gross_exposure_pct"], 20_000.0 / 110_000.0, places=6
        )
        position = report["positions"][0]
        self.assertTrue(position["priced"])
        self.assertEqual(position["market_value"], 20_000.0)
        self.assertEqual(position["unrealized_pnl"], 10_000.0)
        self.assertEqual(check(report, "position_concentration")["status"], "BREACH")
        self.assertEqual(report["overall_status"], "BREACH")

    def test_unpriced_positions_fall_back_to_average_cost_and_warn(self):
        config = make_config()
        broker = broker_with_position(config)
        report = build_risk_report(config, broker, as_of=AS_OF)

        self.assertFalse(report["positions"][0]["priced"])
        self.assertEqual(report["positions"][0]["mark"], 100.0)
        self.assertEqual(report["provenance"]["unpriced_symbols"], ["AAPL"])
        self.assertEqual(check(report, "priced_positions")["status"], "WARNING")

    def test_daily_loss_limit_blocks_new_buys(self):
        config = make_config()
        report = build_risk_report(
            config,
            PaperBroker(config),
            daily_pnl=-2_000.0,
            as_of=AS_OF,
        )

        self.assertEqual(check(report, "daily_loss")["status"], "BREACH")
        self.assertTrue(report["blocks"]["new_buys_blocked"])
        self.assertTrue(
            any("daily loss" in reason for reason in report["blocks"]["reasons"])
        )
        self.assertEqual(report["overall_status"], "BREACH")

    def test_market_kill_switch_is_reported(self):
        config = make_config()
        snapshot = market_snapshot(symbol_snapshot("SPY", 95.0, 100.0))
        report = build_risk_report(
            config, PaperBroker(config), snapshot=snapshot, as_of=AS_OF
        )

        self.assertTrue(report["market_guard"]["triggered"])
        self.assertEqual(report["market_guard"]["symbol"], "SPY")
        self.assertEqual(check(report, "market_guard")["status"], "BREACH")
        self.assertTrue(
            any(
                "market kill switch" in reason
                for reason in report["blocks"]["reasons"]
            )
        )

    def test_partial_day_trading_uses_the_report_date(self):
        config = make_config(max_trades_per_day=1)
        broker = PaperBroker(config)
        broker.fills = [
            Fill(
                "AAPL",
                Side.BUY,
                1,
                100.0,
                0.0,
                0.0,
                "2026-11-22T10:00:00+00:00",
            ),
            Fill(
                "AAPL",
                Side.SELL,
                1,
                101.0,
                0.0,
                5.0,
                "2026-11-22T11:00:00+00:00",
            ),
            Fill(
                "AAPL",
                Side.BUY,
                1,
                100.0,
                0.0,
                0.0,
                "2026-11-21T10:00:00+00:00",
            ),
        ]
        report = build_risk_report(config, broker, as_of=AS_OF)

        self.assertEqual(report["account"]["trades_today"], 2)
        self.assertEqual(report["account"]["daily_pnl"], 5.0)
        self.assertIn("realized paper P&L", report["account"]["daily_pnl_source"])
        self.assertEqual(check(report, "trades_today")["status"], "AT_LIMIT")
        self.assertTrue(report["blocks"]["new_buys_blocked"])

    def test_drawdown_uses_supplied_peak(self):
        config = make_config()
        broker = PaperBroker(config)
        broker.cash = 90_000.0
        report = build_risk_report(
            config, broker, peak_equity=100_000.0, as_of=AS_OF
        )

        self.assertEqual(report["account"]["drawdown_pct"], -0.1)
        self.assertEqual(report["account"]["peak_equity_source"], "user-supplied")

    def test_decision_log_vetoes_and_missing_reasons_are_visible(self):
        entries = [
            {"type": "run", "run_id": "r1", "logged_at": "2026-11-22T00:00:00Z"},
            {
                "type": "proposal",
                "run_id": "r1",
                "symbol": "AAPL",
                "side": "BUY",
                "quantity": 10,
                "reference_date": "2026-11-20",
                "approved_by_risk_engine": False,
                "reasons": ["daily loss limit reached"],
            },
            {
                "type": "proposal",
                "run_id": "r1",
                "symbol": "MSFT",
                "side": "BUY",
                "quantity": 1,
                "approved_by_risk_engine": False,
                "reasons": [],
            },
            {
                "type": "proposal",
                "run_id": "r1",
                "symbol": "NVDA",
                "side": "BUY",
                "quantity": 1,
                "approved_by_risk_engine": True,
                "reasons": [],
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "decision_log.jsonl"
            log_path.write_text(
                "\n".join(json.dumps(entry) for entry in entries) + "\n",
                encoding="utf-8",
            )
            report = build_risk_report(
                make_config(),
                PaperBroker(make_config()),
                decision_log_path=log_path,
                as_of=AS_OF,
            )

        audit = report["decision_log"]
        self.assertTrue(audit["available"])
        self.assertEqual(audit["entries"], 4)
        self.assertEqual(audit["rejected_count"], 2)
        self.assertEqual(len(audit["integrity_violations"]), 1)
        self.assertEqual(check(report, "decision_log_integrity")["status"], "BREACH")
        self.assertEqual(report["overall_status"], "BREACH")

        markdown = render_markdown(report)
        self.assertIn("daily loss limit reached", markdown)
        self.assertIn("Integrity violations", markdown)

    def test_malformed_decision_log_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "decision_log.jsonl"
            log_path.write_text("{not json\n", encoding="utf-8")
            with self.assertRaises(RiskReportError):
                build_risk_report(
                    make_config(),
                    PaperBroker(make_config()),
                    decision_log_path=log_path,
                    as_of=AS_OF,
                )

    def test_as_of_requires_a_timezone(self):
        with self.assertRaises(RiskReportError):
            build_risk_report(
                make_config(),
                PaperBroker(make_config()),
                as_of="2026-11-22T12:00:00",
            )


class RiskReportMarkdownTests(unittest.TestCase):
    def test_markdown_contains_audit_sections_and_disclaimer(self):
        config = make_config()
        broker = broker_with_position(config)
        snapshot = market_snapshot(symbol_snapshot("AAPL", 200.0, 198.0))
        report = build_risk_report(config, broker, snapshot=snapshot, as_of=AS_OF)
        markdown = render_markdown(report)

        self.assertIn("# Paper Risk Report", markdown)
        self.assertIn("## Limit checks", markdown)
        self.assertIn("## Open positions", markdown)
        self.assertIn("## Decision log audit", markdown)
        self.assertIn("| AAPL | 100", markdown)
        self.assertIn("orders sent: 0", markdown)
        self.assertIn("Simulated paper account only", markdown)


if __name__ == "__main__":
    unittest.main()
