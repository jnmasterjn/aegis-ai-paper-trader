import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from dashboard.data import (  # noqa: E402
    _freshness,
    _mask_account,
    load_dashboard,
    parse_timestamp,
)

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
BASE = "2026-08-01"
ACCOUNT_ID = "9123456"

CONFIG = """
[agent]
max_open_positions = 5
max_position_pct = 0.10
max_order_pct = 0.05
max_daily_loss_pct = 0.02
max_trades_per_day = 5

[aegis]
max_positions = 3
max_position_pct = 0.10
max_gross_exposure_pct = 0.30
risk_budget_pct = 0.005
daily_loss_pct = 0.01
max_trades_per_day = 5
"""


def _bars(base: float, count: int) -> list[dict]:
    start = datetime.fromisoformat(BASE).replace(tzinfo=timezone.utc)
    return [
        {"date": (start + timedelta(days=index)).date().isoformat(), "close": base + index}
        for index in range(count)
    ]


def _symbol(base: float, count: int) -> dict:
    bars = _bars(base, count)
    return {
        "symbol": "X",
        "sec_status": "NORMAL",
        "last_price": bars[-1]["close"],
        "prev_close": bars[-2]["close"],
        "bars": bars,
    }


def _account(account_id: str = ACCOUNT_ID, **overrides) -> dict:
    row = {
        "account_id": account_id,
        "account_type": 2,
        "market_id": 100,
        "account_title": "Moomoo x Qoder Paper Trading Competition",
    }
    row.update(overrides)
    return row


def _aegis_rows(
    stamp: str,
    *,
    orders_sent: int = 0,
    proposal_sent: bool = False,
    include_proposal: bool = True,
) -> list[dict]:
    rows = [
        {"type": "run", "run_id": "r1", "logged_at": stamp, "mode": "dry-run"},
        {
            "type": "evaluation",
            "run_id": "r1",
            "logged_at": stamp,
            "symbol": "AAPL",
            "action": "HOLD",
            "held": False,
            "indicators": {
                "close": 229.0,
                "sma": 220.0,
                "rsi": 55.0,
                "relative_volume": 0.8,
                "day_change_pct": -0.5,
            },
            "research": {
                "posture": "RESEARCH_REJECTED",
                "research_status": "VERIFIED",
                "tradable_for_long": False,
                "reasons": ["material claims remain unresolved: AAPL-GUIDANCE"],
            },
            "rules": [
                {"rule": "momentum", "passed": True, "detail": "trend intact"},
                {"rule": "volume", "passed": False, "detail": "relative volume 0.80 < 1.20"},
            ],
        },
        {
            "type": "evaluation",
            "run_id": "r1",
            "logged_at": stamp,
            "symbol": "AAPL",
            "action": "SELL",
            "held": False,
            "indicators": {"close": 229.0},
        },
        {
            "type": "signal_rejection",
            "run_id": "r1",
            "logged_at": stamp,
            "gate": "research",
            "symbol": "NVDA",
            "action": "BUY",
            "reasons": ["research posture AVOID"],
        },
        {
            "type": "summary",
            "run_id": "r1",
            "logged_at": stamp,
            "orders_sent": orders_sent,
        },
    ]
    if include_proposal:
        rows.append(
            {
                "type": "proposal",
                "run_id": "r1",
                "logged_at": stamp,
                "symbol": "MSFT",
                "side": "BUY",
                "quantity": 0,
                "reference_price": 410.0,
                "approved_by_risk_engine": False,
                "risk_evaluated": False,
                "reasons": ["position size rounds to zero"],
                "order_intent": {"sent": proposal_sent},
            }
        )
    return rows


def _decision_rows(tripped: bool = False) -> list[dict]:
    return [
        {
            "type": "run",
            "run_id": "d1",
            "logged_at": "2026-11-22T11:30:00Z",
            "mode": "dry-run",
            "portfolio": {
                "daily_pnl": -250.0 if tripped else 0.0,
                "daily_pnl_source": "user-supplied; not derived from Moomoo",
                "daily_loss_kill_switch": tripped,
                "daily_loss_limit_pct": 0.02,
                "market_guard_symbol": "SPY",
                "market_guard_change_pct": -0.0364,
                "market_kill_switch_pct": 0.04,
                "market_kill_switch": False,
            },
        }
    ]


def _research(
    brief_stamp: str = "2026-11-22T10:00:00Z",
    registry_stamp: str = "2026-11-22T10:30:00Z",
) -> tuple[dict, dict]:
    brief = {
        "generated_at": brief_stamp,
        "candidates": [
            {
                "symbol": "AAPL",
                "claims": [
                    {
                        "claim_id": "c1",
                        "direction": "BULLISH",
                        "material": True,
                        "claim_type": "product",
                        "statement": "Synthetic claim one",
                        "source": "wire, 2026-11-21",
                        "as_of": "2026-11-21",
                    },
                    {
                        "claim_id": "c2",
                        "direction": "BULLISH",
                        "material": False,
                        "claim_type": "analyst",
                        "statement": "Synthetic claim two",
                        "source": "note, 2026-11-21",
                        "as_of": "2026-11-21",
                    },
                ],
            }
        ],
        "rejections": [
            {"symbol": "QQQ", "reason": "index, not a single-name catalyst", "source": "policy"}
        ],
    }
    registry = {
        "verified_at": registry_stamp,
        "claims": [
            {
                "claim_id": "c1",
                "status": "VERIFIED",
                "usable_as_catalyst": True,
                "evidence": ["primary release"],
                "notes": "",
            },
            {
                "claim_id": "c2",
                "status": "SINGLE_SOURCE",
                "usable_as_catalyst": False,
                "evidence": [],
                "notes": "one wire only",
            },
        ],
        "contradictions": [
            {
                "topic": "Synthetic topic",
                "status": "RESOLVED",
                "resolution": "primary source adopted",
                "sources": ["A", "B"],
            }
        ],
    }
    return brief, registry


def build_root(
    root: Path,
    *,
    orders_sent: int = 0,
    proposal_sent: bool = False,
    accounts: list[dict] | None = None,
    skip: tuple[str, ...] = (),
    paper_state: dict | None = None,
    bars: int = 30,
    aegis_stamp: str = "2026-11-22T10:15:00Z",
    quote_stamp: str = "2026-11-22T11:00:00Z",
    retrieved: str = "2026-11-22T10:20:00Z",
    tripped: bool = False,
    extra_aegis_lines: tuple[str, ...] = (),
) -> Path:
    data = root / "data"
    market = data / "market"
    research = data / "research"
    config = root / "config"
    for directory in (data, market, research, config):
        directory.mkdir(parents=True, exist_ok=True)
    if "config/agent.toml" not in skip:
        config.joinpath("agent.toml").write_text(CONFIG, encoding="utf-8")

    if "data/sim_accounts.json" not in skip:
        snapshot = {
            "retrieved_at": retrieved,
            "accounts": [_account()] if accounts is None else accounts,
            "verification": {
                "retrieved_at": retrieved,
                "cash_info": {"balance": 100000.0, "total_asset": 100000.0, "long_mv": 0.0},
                "positions": {"positions": []},
            },
        }
        (data / "sim_accounts.json").write_text(json.dumps(snapshot), encoding="utf-8")

    if "data/market/snapshot-2026-11-22.json" not in skip:
        snapshot = {
            "source": "synthetic fixture",
            "data_date": "2026-11-22",
            "market_state": "AFTER_HOURS",
            "quote_retrieved_at": quote_stamp,
            "kline_retrieved_at": quote_stamp,
            "symbols": {
                "SPY": _symbol(700.0, bars),
                "QQQ": _symbol(600.0, bars),
                "AAPL": _symbol(200.0, bars),
                "NVDA": _symbol(500.0, bars),
            },
        }
        (market / "snapshot-2026-11-22.json").write_text(json.dumps(snapshot), encoding="utf-8")

    if "data/aegis_signal_log.jsonl" not in skip:
        lines = [
            json.dumps(row)
            for row in _aegis_rows(
                aegis_stamp, orders_sent=orders_sent, proposal_sent=proposal_sent
            )
        ]
        lines.extend(extra_aegis_lines)
        (data / "aegis_signal_log.jsonl").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )

    if "data/decision_log.jsonl" not in skip:
        lines = [json.dumps(row) for row in _decision_rows(tripped)]
        (data / "decision_log.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    if "data/research" not in skip:
        brief, registry = _research()
        (research / "AegisBrief-2026-11-22.json").write_text(json.dumps(brief), encoding="utf-8")
        (research / "AegisVerification-2026-11-22.json").write_text(
            json.dumps(registry), encoding="utf-8"
        )

    if paper_state is not None:
        (data / "paper_state.json").write_text(json.dumps(paper_state), encoding="utf-8")
    return root


class DashboardTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def load(self, **options):
        build_root(self.root, **options)
        return load_dashboard(self.root, now=NOW)


class ZeroFillHonestyTests(DashboardTestCase):
    def test_official_fills_are_always_zero(self) -> None:
        dashboard = self.load()
        self.assertEqual(dashboard.official_fills, 0)
        self.assertEqual(dashboard.orders_sent, 0)
        self.assertIn("0 OFFICIAL ORDERS SENT", dashboard.mode)

    def test_no_fills_produces_an_explicit_warning(self) -> None:
        dashboard = self.load()
        self.assertEqual(dashboard.fills, ())
        self.assertTrue(
            any("no simulated fills" in warning for warning in dashboard.warnings)
        )

    def test_proposals_are_labelled_as_not_sent(self) -> None:
        dashboard = self.load()
        self.assertEqual(len(dashboard.proposals), 1)
        proposal = dashboard.proposals[0]
        self.assertFalse(proposal["order_sent"])
        self.assertEqual(proposal["provenance"], "DRY-RUN PROPOSAL (NOT SENT)")

    def test_orders_sent_is_flagged(self) -> None:
        dashboard = self.load(orders_sent=1)
        self.assertTrue(
            any("orders_sent=1" in warning for warning in dashboard.warnings)
        )

    def test_sent_intent_is_flagged(self) -> None:
        dashboard = self.load(proposal_sent=True)
        self.assertTrue(
            any("order_intent.sent = true" in warning for warning in dashboard.warnings)
        )

    def test_provenance_keeps_categories_separate(self) -> None:
        dashboard = self.load()
        counts = {row["category"]: row["count"] for row in dashboard.provenance}
        self.assertEqual(counts["OFFICIAL COMPETITION FILLS"], 0)
        self.assertEqual(counts["LOCAL SIMULATED FILLS"], 0)
        self.assertEqual(counts["DRY-RUN DECISIONS"], 2)


class AccountTests(DashboardTestCase):
    def test_account_is_masked(self) -> None:
        dashboard = self.load()
        self.assertTrue(dashboard.account_verified)
        self.assertEqual(dashboard.account_ref, "sim-account ...3456")
        self.assertNotIn(ACCOUNT_ID, json.dumps(dashboard.to_dict()))

    def test_missing_account_is_unresolved(self) -> None:
        dashboard = self.load(skip=("data/sim_accounts.json",))
        self.assertFalse(dashboard.account_verified)
        self.assertEqual(dashboard.account_ref, "unresolved")
        self.assertIsNone(dashboard.equity)
        self.assertTrue(
            any("could not be uniquely resolved" in warning for warning in dashboard.warnings)
        )

    def test_ambiguous_accounts_are_refused(self) -> None:
        dashboard = self.load(
            accounts=[
                _account("1111111"),
                _account("2222222"),
            ]
        )
        self.assertFalse(dashboard.account_verified)
        self.assertEqual(dashboard.account_ref, "unresolved")

    def test_non_competition_account_is_refused(self) -> None:
        dashboard = self.load(
            accounts=[_account("1111111", account_title="Individual margin account")]
        )
        self.assertEqual(dashboard.account_ref, "unresolved")

    def test_mask_helper_never_returns_full_id(self) -> None:
        self.assertEqual(_mask_account("9123456"), "sim-account ...3456")
        self.assertEqual(_mask_account("1234"), "sim-account ...")
        self.assertEqual(_mask_account(None), "unresolved")


class DecisionTests(DashboardTestCase):
    def test_evaluations_are_deduplicated_and_sorted(self) -> None:
        dashboard = self.load()
        self.assertEqual(len(dashboard.evaluations), 1)
        evaluation = dashboard.evaluations[0]
        self.assertEqual(evaluation["symbol"], "AAPL")
        self.assertEqual(evaluation["action"], "HOLD")
        self.assertEqual(len(evaluation["failed_rules"]), 1)
        self.assertIn("volume", evaluation["reasons"][0])

    def test_signal_rejections_are_recorded(self) -> None:
        dashboard = self.load()
        stages = {row["stage"] for row in dashboard.rejections}
        self.assertIn("research", stages)
        self.assertIn("risk", stages)

    def test_research_vetoes_carry_their_reasons(self) -> None:
        dashboard = self.load()
        rows = [row for row in dashboard.rejections if row["stage"] == "research"]
        self.assertTrue(
            any(row["symbol"] == "AAPL" and "unresolved" in row["reason"] for row in rows)
        )
        self.assertTrue(dashboard.evaluations[0]["research_reasons"])

    def test_runs_are_ordered_by_timestamp(self) -> None:
        dashboard = self.load()
        self.assertEqual(dashboard.latest_run_source, "aegis_signal_log")
        self.assertEqual(dashboard.latest_run_id, "r1")

    def test_malformed_log_lines_are_reported_not_fatal(self) -> None:
        dashboard = self.load(extra_aegis_lines=("not json", "[1, 2, 3]"))
        self.assertEqual(dashboard.latest_run_id, "r1")
        self.assertTrue(
            any("aegis_signal_log.jsonl:7" in warning for warning in dashboard.warnings)
        )


class ResearchTests(DashboardTestCase):
    def test_claim_statuses_and_catalyst_rule(self) -> None:
        dashboard = self.load()
        claims = {row["claim_id"]: row for row in dashboard.research_claims}
        self.assertTrue(claims["c1"]["accepted_catalyst"])
        self.assertFalse(claims["c2"]["accepted_catalyst"])
        self.assertEqual(dashboard.verification_counts["VERIFIED"], 1)
        self.assertEqual(dashboard.verification_counts["SINGLE_SOURCE"], 1)

    def test_declared_rejections_and_contradictions_surface(self) -> None:
        dashboard = self.load()
        self.assertEqual(len(dashboard.research_declared_rejections), 1)
        self.assertEqual(
            dashboard.research_declared_rejections[0]["provenance"],
            "RESEARCH DECLARED REJECTION",
        )
        self.assertEqual(len(dashboard.contradictions), 1)
        self.assertEqual(dashboard.contradictions[0]["topic"], "Synthetic topic")

    def test_missing_research_warns(self) -> None:
        dashboard = self.load(skip=("data/research",))
        self.assertTrue(
            any("missing research brief" in warning for warning in dashboard.warnings)
        )


class RiskTests(DashboardTestCase):
    def test_limits_come_from_config(self) -> None:
        dashboard = self.load()
        limits = {row["limit"]: row for row in dashboard.limits}
        self.assertEqual(limits["max open positions"]["configured"], 3)
        self.assertEqual(limits["max open positions"]["scope"], "[aegis]")
        self.assertEqual(limits["daily loss block"]["configured"], 0.01)
        self.assertEqual(limits["max one-order notional"]["scope"], "[agent]")

    def test_kill_switches_clear_and_tripped(self) -> None:
        clear = self.load()
        switches = {row["switch"]: row for row in clear.kill_switches}
        self.assertEqual(switches["daily loss kill switch"]["state"], "clear")
        self.assertEqual(switches["market kill switch"]["state"], "clear")

        build_root(self.root, tripped=True)
        tripped = load_dashboard(self.root, now=NOW)
        switches = {row["switch"]: row for row in tripped.kill_switches}
        self.assertEqual(switches["daily loss kill switch"]["state"], "TRIPPED")

    def test_daily_pnl_comes_from_the_decision_log(self) -> None:
        dashboard = self.load()
        self.assertEqual(dashboard.daily_pnl, 0.0)
        self.assertIn("user-supplied", dashboard.daily_pnl_source)

    def test_missing_config_warns(self) -> None:
        dashboard = self.load(skip=("config/agent.toml",))
        self.assertEqual(dashboard.limits, ())
        self.assertTrue(
            any("missing: config/agent.toml" in warning for warning in dashboard.warnings)
        )


class PaperStateTests(DashboardTestCase):
    def test_fills_are_tagged_local_and_counted_for_today(self) -> None:
        paper_state = {
            "cash": 90000.0,
            "realized_pnl": 12.5,
            "positions": {"AAPL": {"symbol": "AAPL", "quantity": 10, "avg_cost": 190.0}},
            "fills": [
                {
                    "symbol": "AAPL",
                    "side": "buy",
                    "quantity": 10,
                    "price": 190.0,
                    "commission": 0.0,
                    "realized_pnl": 0.0,
                    "executed_at": "2026-11-22T11:00:00Z",
                }
            ],
        }
        dashboard = self.load(paper_state=paper_state)
        self.assertEqual(len(dashboard.fills), 1)
        self.assertEqual(dashboard.fills[0]["provenance"], "LOCAL SIMULATED FILL")
        self.assertEqual(dashboard.trades_today, 1)
        self.assertEqual(dashboard.equity, 90000.0 + 10 * 229.0)
        self.assertEqual(dashboard.positions[0]["source"], "local paper ledger")
        self.assertEqual(dashboard.official_fills, 0)


class MarketDataTests(DashboardTestCase):
    def test_benchmarks_use_stored_closes(self) -> None:
        dashboard = self.load()
        benchmarks = {row["symbol"]: row for row in dashboard.benchmarks}
        self.assertEqual(benchmarks["SPY"]["close"], 729.0)
        self.assertEqual(benchmarks["SPY"]["one_day_pct"], 0.14)
        self.assertEqual(benchmarks["SPY"]["five_day_pct"], 0.69)

    def test_series_is_capped_at_ninety_bars(self) -> None:
        dashboard = self.load(bars=95)
        series = dashboard.snapshot_series["AAPL"]
        self.assertEqual(len(series), 90)
        self.assertEqual(series[0]["close"], 205.0)

    def test_missing_snapshot_warns_and_degrades(self) -> None:
        dashboard = self.load(skip=("data/market/snapshot-2026-11-22.json",))
        self.assertEqual(dashboard.snapshot_series, {})
        self.assertEqual(dashboard.benchmarks, ())
        self.assertTrue(
            any("no validated market snapshot" in warning for warning in dashboard.warnings)
        )


class FreshnessTests(unittest.TestCase):
    def test_thresholds(self) -> None:
        self.assertEqual(_freshness("2026-11-21T12:00:00Z", NOW)[1], "FRESH")
        self.assertEqual(_freshness("2026-11-21T11:00:00Z", NOW)[1], "AGING")
        self.assertEqual(_freshness("2026-11-19T12:00:00Z", NOW)[1], "AGING")
        self.assertEqual(_freshness("2026-11-19T11:00:00Z", NOW)[1], "STALE")
        self.assertEqual(_freshness("2026-11-22T13:00:00Z", NOW)[1], "CLOCK_SKEW")
        self.assertEqual(_freshness(None, NOW)[1], "UNKNOWN")

    def test_stale_dataset_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            build_root(Path(tmp), retrieved="2026-11-15T10:00:00Z")
            dashboard = load_dashboard(Path(tmp), now=NOW)
        datasets = {item.name: item for item in dashboard.datasets}
        self.assertEqual(datasets["competition account snapshot"].status, "STALE")
        self.assertTrue(
            any("competition account snapshot" in warning for warning in dashboard.warnings)
        )

    def test_clock_skew_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            build_root(Path(tmp), quote_stamp="2026-11-22T13:00:00Z")
            dashboard = load_dashboard(Path(tmp), now=NOW)
        datasets = {item.name: item for item in dashboard.datasets}
        self.assertEqual(datasets["market snapshot (quotes)"].status, "CLOCK_SKEW")
        self.assertTrue(
            any("clock_skew" in warning.lower() for warning in dashboard.warnings)
        )

    def test_empty_paper_ledger_is_not_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            build_root(Path(tmp))
            dashboard = load_dashboard(Path(tmp), now=NOW)
        datasets = {item.name: item for item in dashboard.datasets}
        self.assertEqual(datasets["local paper fills"].status, "UNKNOWN")
        self.assertFalse(
            any("local paper fills" in warning for warning in dashboard.warnings)
        )

    def test_parse_timestamp_handles_z_and_naive_values(self) -> None:
        parsed = parse_timestamp("2026-11-22T10:20:00Z")
        self.assertEqual(parsed, datetime(2026, 11, 22, 10, 20, tzinfo=timezone.utc))
        naive = parse_timestamp("2026-11-22T10:20:00")
        self.assertEqual(naive.tzinfo, timezone.utc)
        self.assertIsNone(parse_timestamp("not a timestamp"))
        self.assertIsNone(parse_timestamp(None))


class MissingFilesTests(DashboardTestCase):
    def test_empty_directory_does_not_crash(self) -> None:
        dashboard = load_dashboard(self.root, now=NOW)
        self.assertEqual(dashboard.official_fills, 0)
        self.assertIsNone(dashboard.equity)
        self.assertEqual(dashboard.evaluations, ())
        self.assertEqual(dashboard.account_ref, "unresolved")
        self.assertTrue(dashboard.warnings)


if __name__ == "__main__":
    unittest.main()
