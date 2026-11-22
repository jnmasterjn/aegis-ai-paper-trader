import contextlib
import io
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from trading_agent.aegis_risk import AegisLimits
from trading_agent.aegis_run import (
    AegisRunError,
    ReportMetadata,
    load_report_metadata,
    parse_report_metadata,
    render_aegis_markdown,
    run_aegis_dry_run,
)
from trading_agent.cli import main
from trading_agent.config import AgentConfig
from trading_agent.market_data import Bar, MarketSnapshot, SymbolSnapshot
from trading_agent.models import Position
from trading_agent.paper_broker import PaperBroker

GENERATED_AT = "2026-11-22T09:54:00Z"
MARKET_DATE = "2026-11-20"
AS_OF = "2026-11-22T12:00:00Z"
REPORT_ID = "AEGIS-PMR-2026-11-22-01"

REPORT_TEXT = f"""# AEGIS Pre-Market Research Report
| Report ID | {REPORT_ID} |
| Last completed session | **Friday {MARKET_DATE}** |
This report compiled **2026-11-22T09:54Z**.
Overall market-risk assessment: HIGH
"""


def make_config(allowlist=("NVDA", "SPY", "QQQ"), **overrides):
    fields = {
        "mode": "paper",
        "base_currency": "USD",
        "starting_cash": 100_000.0,
        "allowlist": frozenset(allowlist),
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


def snapshot(closes, *, symbol, volumes=None):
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
        data_date=MARKET_DATE,
        sec_status="NORMAL",
        bars=bars,
    )


def up_closes(count=60):
    return [100.0 + 0.3 * index for index in range(count)]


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
        data_date=MARKET_DATE,
        retrieved_at="2026-11-22T00:00:00Z",
        symbols={item.symbol: item for item in symbols},
    )


def risk_on_market(nvda=None):
    return market_snapshot(
        nvda or snapshot(entry_closes(), symbol="NVDA", volumes=entry_volumes()),
        snapshot(up_closes(), symbol="SPY"),
        snapshot(up_closes(), symbol="QQQ"),
    )


def research_brief(candidates=None, rejections=None):
    return {
        "schema_version": 1,
        "advisory_only": True,
        "source_agent": f"AEGIS Cloud Pre-Market Research Agent ({REPORT_ID})",
        "generated_at": GENERATED_AT,
        "market_date": MARKET_DATE,
        "candidates": (
            candidates
            if candidates is not None
            else [
                {
                    "symbol": "NVDA",
                    "thesis": "Fresh sourced catalyst",
                    "claims": [
                        {
                            "claim_type": "catalyst",
                            "statement": "NVDA announced a verified catalyst",
                            "source": "NVIDIA newsroom",
                            "as_of": "2026-11-21T00:00:00Z",
                        }
                    ],
                }
            ]
        ),
        "rejections": rejections or [],
    }


def verified_claim(
    claim_id="NVDA-CAT",
    symbol="NVDA",
    *,
    status="VERIFIED",
    direction="BULLISH",
    material=True,
    usable=None,
):
    if usable is None:
        usable = status in {"VERIFIED", "CORROBORATED"} and direction == "BULLISH"
    return {
        "claim_id": claim_id,
        "symbol": symbol,
        "status": status,
        "direction": direction,
        "material": material,
        "usable_as_catalyst": usable,
        "statement": f"{claim_id} statement",
        "evidence": ["https://example.test/source"],
        "verifier_as_of": "2026-11-22T10:00:00Z",
    }


def verification_registry(claims=None):
    return {
        "schema_version": 1,
        "report_id": REPORT_ID,
        "verified_at": "2026-11-22T10:05:00Z",
        "claims": claims if claims is not None else [verified_claim()],
        "contradictions": [],
    }


def run(config, broker, market, brief=None, registry=None, **overrides):
    return run_aegis_dry_run(
        config,
        AegisLimits(),
        broker,
        market,
        brief or research_brief(),
        registry or verification_registry(),
        as_of=AS_OF,
        **overrides,
    )


def json_column(report, column):
    return [item[column] for item in report["evaluations"]]


class AegisRunEntryTests(unittest.TestCase):
    def test_verified_research_and_risk_rules_produce_a_sized_buy_proposal(self):
        config = make_config()
        broker = PaperBroker(config)
        result = run(config, broker, risk_on_market())

        report = result.report
        self.assertTrue(report["dry_run"])
        self.assertFalse(report["executed"])
        self.assertTrue(report["paper_only"])
        self.assertEqual(report["orders_sent"], 0)
        self.assertEqual(report["market_regime"]["status"], "RISK_ON")
        self.assertEqual(report["verification"]["long_eligible_symbols"], ["NVDA"])

        self.assertEqual(len(report["proposals"]), 1)
        proposal = report["proposals"][0]
        self.assertEqual(proposal["symbol"], "NVDA")
        self.assertEqual(proposal["side"], "BUY")
        self.assertTrue(proposal["approved_by_risk_engine"])
        self.assertGreater(proposal["quantity"], 0)
        self.assertLess(proposal["risk"]["stop_price"], proposal["reference_price"])
        self.assertLessEqual(proposal["risk"]["planned_risk"], 500.0)
        self.assertLessEqual(proposal["risk"]["position_value"], 10_000.0)
        self.assertEqual(proposal["research"]["posture"], "LONG_ELIGIBLE")
        self.assertEqual(
            proposal["order_intent"]["sent"],
            False,
        )
        self.assertIsNone(proposal["order_intent"]["tool_namespace"])

        metrics = report["metrics"]
        self.assertEqual(metrics["equity"], 100_000.0)
        self.assertEqual(metrics["risk_budget_per_trade"], 500.0)
        self.assertEqual(metrics["counts"]["buy_proposals"], 1)
        self.assertEqual(metrics["counts"]["research_rejections"], 0)
        self.assertEqual(metrics["counts"]["risk_rejections"], 0)
        self.assertAlmostEqual(
            metrics["planned_buy_notional"], proposal["risk"]["position_value"]
        )

    def test_verified_bearish_catalyst_blocks_the_long_at_the_research_stage(self):
        config = make_config()
        registry = verification_registry(
            [
                verified_claim(),
                verified_claim(
                    "NVDA-BEAR", status="VERIFIED", direction="BEARISH", usable=False
                ),
            ]
        )
        result = run(config, PaperBroker(config), risk_on_market(), registry=registry)

        report = result.report
        self.assertEqual(report["proposals"], [])
        self.assertEqual(len(report["rejected_signals"]), 1)
        rejection = report["rejected_signals"][0]
        self.assertEqual(rejection["symbol"], "NVDA")
        self.assertEqual(rejection["stage"], "research")
        self.assertEqual(rejection["action"], "BUY")
        self.assertTrue(
            any("verified bearish" in reason for reason in rejection["reasons"])
        )
        evaluation = next(
            item for item in report["evaluations"] if item["symbol"] == "NVDA"
        )
        self.assertEqual(evaluation["blocked_at"], "research")
        self.assertEqual(report["metrics"]["counts"]["research_rejections"], 1)

    def test_missing_verification_claim_blocks_the_long(self):
        config = make_config()
        registry = verification_registry([])
        result = run(config, PaperBroker(config), risk_on_market(), registry=registry)

        self.assertEqual(result.report["proposals"], [])
        rejection = result.report["rejected_signals"][0]
        self.assertEqual(rejection["stage"], "research")
        self.assertTrue(
            any(
                "no accepted bullish catalyst" in reason
                for reason in rejection["reasons"]
            )
        )

    def test_daily_loss_veto_is_reported_at_the_risk_stage(self):
        config = make_config()
        result = run(config, PaperBroker(config), risk_on_market(), daily_pnl=-1_500.0)

        report = result.report
        self.assertEqual(report["proposals"], [])
        rejection = report["rejected_signals"][0]
        self.assertEqual(rejection["stage"], "risk")
        self.assertTrue(any("daily loss" in reason for reason in rejection["reasons"]))
        self.assertEqual(report["metrics"]["counts"]["risk_rejections"], 1)

    def test_missing_snapshot_symbol_is_a_data_rejection(self):
        config = make_config(allowlist=("MSFT", "NVDA", "SPY", "QQQ"))
        result = run(config, PaperBroker(config), risk_on_market())

        report = result.report
        rejection = next(
            item for item in report["rejected_signals"] if item["symbol"] == "MSFT"
        )
        self.assertEqual(rejection["stage"], "data")
        evaluation = next(
            item for item in report["evaluations"] if item["symbol"] == "MSFT"
        )
        self.assertFalse(evaluation["data_available"])
        self.assertIsNone(evaluation["indicators"])
        self.assertGreaterEqual(report["metrics"]["counts"]["data_rejections"], 1)

    def test_missing_regime_proxies_fail_closed(self):
        config = make_config()
        market = market_snapshot(
            snapshot(entry_closes(), symbol="NVDA", volumes=entry_volumes())
        )
        result = run(config, PaperBroker(config), market)

        report = result.report
        self.assertEqual(report["market_regime"]["status"], "UNAVAILABLE")
        self.assertEqual(report["proposals"], [])
        nvda = next(
            item for item in report["evaluations"] if item["symbol"] == "NVDA"
        )
        self.assertEqual(nvda["action"], "HOLD")
        self.assertNotIn("blocked_at", nvda)
        self.assertIn(
            "market_regime",
            {rule["rule"] for rule in nvda["rules"] if not rule["passed"]},
        )

    def test_exit_is_proposed_even_during_drawdown(self):
        config = make_config()
        broker = PaperBroker(config)
        broker.cash = 90_000.0
        broker.positions["NVDA"] = Position("NVDA", 10, 200.0)
        nvda = snapshot([200.0 - index for index in range(60)], symbol="NVDA")
        market = market_snapshot(
            nvda,
            snapshot(up_closes(), symbol="SPY"),
            snapshot(up_closes(), symbol="QQQ"),
        )
        result = run(config, broker, market)

        report = result.report
        self.assertEqual(len(report["proposals"]), 1)
        proposal = report["proposals"][0]
        self.assertEqual(proposal["side"], "SELL")
        self.assertEqual(proposal["quantity"], 10)
        self.assertTrue(proposal["approved_by_risk_engine"])
        self.assertAlmostEqual(
            report["metrics"]["drawdown_pct"],
            (90_000.0 + 10 * 141.0) / 100_000.0 - 1.0,
            places=6,
        )
        self.assertEqual(report["orders_sent"], 0)


class AegisRunAuditTests(unittest.TestCase):
    def test_log_entries_share_a_run_id_and_end_with_a_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "nested" / "aegis_log.jsonl"
            result = run(
                make_config(),
                PaperBroker(make_config()),
                risk_on_market(),
                log_path=log_path,
            )

            lines = log_path.read_text(encoding="utf-8").splitlines()
            entries = [json.loads(line) for line in lines]

        self.assertEqual(len(entries), len(result.log_entries))
        self.assertEqual({entry["run_id"] for entry in entries}, {result.report["run_id"]})
        self.assertEqual(entries[0]["type"], "run")
        self.assertEqual(entries[0]["orders_sent"], 0)
        types = [entry["type"] for entry in entries]
        self.assertIn("research_assessment", types)
        self.assertIn("verification_assessment", types)
        self.assertIn("proposal", types)
        self.assertEqual(entries[-1]["type"], "summary")
        self.assertEqual(entries[-1]["orders_sent"], 0)
        self.assertNotIn(True, [entry.get("order_intent", {}).get("sent") for entry in entries])

    def test_metrics_and_limitations_are_benchmark_ready(self):
        result = run(make_config(), PaperBroker(make_config()), risk_on_market())

        metrics = result.report["metrics"]
        for key in (
            "as_of",
            "market_data_date",
            "symbols_evaluated",
            "equity",
            "cash",
            "gross_exposure",
            "gross_exposure_pct",
            "cash_pct",
            "daily_pnl",
            "daily_pnl_pct",
            "drawdown_pct",
            "risk_budget_per_trade",
            "planned_buy_notional",
            "planned_buy_risk",
            "counts",
            "limits",
        ):
            self.assertIn(key, metrics)
        self.assertEqual(metrics["as_of"], AS_OF)
        self.assertEqual(metrics["limits"]["max_positions"], 3)
        self.assertEqual(metrics["limits"]["max_gross_exposure_pct"], 0.30)
        self.assertEqual(metrics["limits"]["daily_loss_pct"], 0.01)
        self.assertEqual(metrics["limits"]["drawdown_pct"], 0.03)
        self.assertEqual(len(result.report["limitations"]), 6)

    def test_markdown_renders_sections_and_disclaimer(self):
        result = run(make_config(), PaperBroker(make_config()), risk_on_market())
        markdown = render_aegis_markdown(result.report)

        self.assertIn("# AEGIS v1.1 Read-Only Dry Run", markdown)
        self.assertIn("## Research and verification", markdown)
        self.assertIn("## Market regime", markdown)
        self.assertIn("## Evaluations", markdown)
        self.assertIn("## Proposals (not sent)", markdown)
        self.assertIn("## Benchmark-ready metrics", markdown)
        self.assertIn("Orders sent: **0**", markdown)
        self.assertIn("Simulated paper research only. No order was sent.", markdown)
        self.assertIn("| NVDA | BUY |", markdown)


class ReportMetadataTests(unittest.TestCase):
    def test_metadata_is_parsed_from_the_cloud_report(self):
        metadata = parse_report_metadata(REPORT_TEXT)

        self.assertEqual(metadata.report_id, REPORT_ID)
        self.assertEqual(metadata.generated_at, GENERATED_AT)
        self.assertEqual(metadata.market_date, MARKET_DATE)
        self.assertEqual(metadata.overall_risk, "HIGH")

    def test_missing_report_fields_are_rejected(self):
        with self.assertRaises(AegisRunError):
            parse_report_metadata("# nothing useful here")

    def test_load_report_metadata_reads_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.md"
            path.write_text(REPORT_TEXT, encoding="utf-8")
            metadata = load_report_metadata(path)
        self.assertEqual(metadata.report_id, REPORT_ID)

    def test_matching_provenance_is_accepted(self):
        metadata = ReportMetadata(REPORT_ID, GENERATED_AT, MARKET_DATE, "HIGH")
        result = run(
            make_config(),
            PaperBroker(make_config()),
            risk_on_market(),
            report_metadata=metadata,
        )

        self.assertEqual(result.report["report"]["report_id"], REPORT_ID)
        self.assertEqual(
            result.log_entries[0]["report_id"],
            REPORT_ID,
        )

    def test_brief_generated_at_must_match_the_report(self):
        metadata = ReportMetadata(REPORT_ID, "2026-11-22T08:00:00Z", MARKET_DATE, "HIGH")
        with self.assertRaises(AegisRunError):
            run(
                make_config(),
                PaperBroker(make_config()),
                risk_on_market(),
                report_metadata=metadata,
            )

    def test_brief_market_date_must_match_the_report(self):
        metadata = ReportMetadata(REPORT_ID, GENERATED_AT, "2026-11-19", "HIGH")
        with self.assertRaises(AegisRunError):
            run(
                make_config(),
                PaperBroker(make_config()),
                risk_on_market(),
                report_metadata=metadata,
            )

    def test_source_agent_must_identify_the_report(self):
        brief = research_brief()
        brief["source_agent"] = "some other agent"
        metadata = ReportMetadata(REPORT_ID, GENERATED_AT, MARKET_DATE, "HIGH")
        with self.assertRaises(AegisRunError):
            run(
                make_config(),
                PaperBroker(make_config()),
                risk_on_market(),
                brief=brief,
                report_metadata=metadata,
            )


def _config_toml():
    return (
        "[agent]\n"
        'mode = "paper"\n'
        'base_currency = "USD"\n'
        "starting_cash = 100000.0\n"
        'allowlist = ["NVDA", "SPY", "QQQ"]\n'
        "max_open_positions = 5\n"
        "max_position_pct = 0.10\n"
        "max_order_pct = 0.05\n"
        "max_daily_loss_pct = 0.02\n"
        "max_trades_per_day = 5\n"
        "commission_per_order = 0.0\n"
        "slippage_bps = 5.0\n"
        "\n[aegis]\n"
        "max_positions = 3\n"
        "max_position_pct = 0.10\n"
        "max_gross_exposure_pct = 0.30\n"
        "risk_budget_pct = 0.005\n"
        "atr_stop_multiple = 2.0\n"
        "daily_loss_pct = 0.01\n"
        "drawdown_pct = 0.03\n"
        "max_trades_per_day = 5\n"
    )


def _snapshot_payload(*symbols):
    return {
        "source": "synthetic test data",
        "source_type": "moomoo_remote_mcp_read_only",
        "data_date": MARKET_DATE,
        "quote_retrieved_at": "2026-11-22T00:00:00Z",
        "symbols": {
            item.symbol: {
                "name": item.name,
                "last_price": item.last_price,
                "prev_close": item.prev_close,
                "data_date": item.data_date,
                "sec_status": item.sec_status,
                "bars": [
                    {
                        "date": bar.date,
                        "open": bar.open,
                        "high": bar.high,
                        "low": bar.low,
                        "close": bar.close,
                        "volume": bar.volume,
                    }
                    for bar in item.bars
                ],
            }
            for item in symbols
        },
    }


class AegisCliTests(unittest.TestCase):
    def test_cli_runs_read_only_and_reports_zero_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "agent.toml"
            config.write_text(_config_toml(), encoding="utf-8")
            brief = root / "brief.json"
            brief.write_text(json.dumps(research_brief()), encoding="utf-8")
            registry = root / "verification.json"
            registry.write_text(json.dumps(verification_registry()), encoding="utf-8")
            snapshot_path = root / "snapshot.json"
            payload = _snapshot_payload(
                snapshot(entry_closes(), symbol="NVDA", volumes=entry_volumes()),
                snapshot(up_closes(), symbol="SPY"),
                snapshot(up_closes(), symbol="QQQ"),
            )
            snapshot_path.write_text(json.dumps(payload), encoding="utf-8")
            report_path = root / "report.md"
            report_path.write_text(REPORT_TEXT, encoding="utf-8")
            log_path = root / "aegis.jsonl"
            state_path = root / "state.json"

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = main(
                    [
                        "--config",
                        str(config),
                        "--state",
                        str(state_path),
                        "aegis-dry-run",
                        "--snapshot",
                        str(snapshot_path),
                        "--brief",
                        str(brief),
                        "--verification",
                        str(registry),
                        "--report",
                        str(report_path),
                        "--format",
                        "json",
                        "--log",
                        str(log_path),
                    ]
                )

            payload = json.loads(output.getvalue())

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["orders_sent"], 0)
        self.assertFalse(payload["executed"])
        self.assertEqual(payload["report"]["report_id"], REPORT_ID)
        self.assertEqual(len(payload["proposals"]), 1)
        self.assertEqual(payload["proposals"][0]["side"], "BUY")

    def test_cli_markdown_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "agent.toml"
            config.write_text(_config_toml(), encoding="utf-8")
            brief = root / "brief.json"
            brief.write_text(json.dumps(research_brief()), encoding="utf-8")
            registry = root / "verification.json"
            registry.write_text(json.dumps(verification_registry()), encoding="utf-8")
            snapshot_path = root / "snapshot.json"
            payload = _snapshot_payload(
                snapshot(entry_closes(), symbol="NVDA", volumes=entry_volumes()),
                snapshot(up_closes(), symbol="SPY"),
                snapshot(up_closes(), symbol="QQQ"),
            )
            snapshot_path.write_text(json.dumps(payload), encoding="utf-8")
            output_file = root / "aegis.md"

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                exit_code = main(
                    [
                        "--config",
                        str(config),
                        "--state",
                        str(root / "state.json"),
                        "aegis-dry-run",
                        "--snapshot",
                        str(snapshot_path),
                        "--brief",
                        str(brief),
                        "--verification",
                        str(registry),
                        "--format",
                        "markdown",
                        "--output",
                        str(output_file),
                        "--log",
                        str(root / "aegis.jsonl"),
                    ]
                )

            written = output_file.read_text(encoding="utf-8")

        self.assertEqual(exit_code, 0)
        self.assertIn("# AEGIS v1.1 Read-Only Dry Run", output.getvalue())
        self.assertIn("Orders sent: **0**", written)


if __name__ == "__main__":
    unittest.main()
