"""Read-only Streamlit dashboard for AEGIS AI.

Launch (from the repository root):

    PYTHONPATH=src python3 -m streamlit run dashboard/app.py

This app only reads local files. It performs no network calls and writes
nothing. Every number is labelled with its provenance: official competition
fills are always shown as 0 because no execution path is wired.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from data import Dashboard, load_dashboard

ROOT = Path(__file__).resolve().parent.parent

st.set_page_config(
    page_title="AEGIS AI - Paper Trading Dashboard",
    page_icon=None,
    layout="wide",
)

DISCLAIMER = (
    "Educational paper-trading project. Not financial advice. "
    "No live brokerage adapter exists; nothing on this page was sent to Moomoo."
)


@st.cache_data(ttl=30, show_spinner=False)
def _load(root: str) -> Dashboard:
    return load_dashboard(root)


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:,.2f}"


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.2f}%"


def _frame(rows: list[dict], columns: list[str]) -> None:
    if not rows:
        st.caption("No rows.")
        return
    frame = pd.DataFrame(rows)
    present = [column for column in columns if column in frame.columns]
    st.dataframe(frame[present], width="stretch", hide_index=True)


def _status_badge(status: str) -> str:
    return {
        "FRESH": "FRESH",
        "AGING": "AGING",
        "STALE": "STALE",
        "CLOCK_SKEW": "CLOCK_SKEW",
        "UNKNOWN": "UNKNOWN",
    }.get(status, status)


def main() -> None:
    dashboard = _load(str(ROOT))

    st.title("AEGIS AI - Paper Trading Dashboard")
    st.caption(f"Generated {dashboard.generated_at} | read-only view of local files")
    st.info(
        f"**Mode: {dashboard.mode}.** Official competition fills: "
        f"**{dashboard.official_fills}**. Dry-run proposals: {len(dashboard.proposals)} "
        f"(all `order_intent.sent = false`)."
    )

    if dashboard.warnings:
        with st.expander(f"Integrity warnings ({len(dashboard.warnings)})", expanded=True):
            for warning in dashboard.warnings:
                st.warning(warning)

    kpis = st.columns(6)
    kpis[0].metric("Equity", _money(dashboard.equity))
    kpis[1].metric("Cash", _money(dashboard.cash))
    kpis[2].metric("Open positions", len(dashboard.positions))
    kpis[3].metric("Official fills", dashboard.official_fills)
    kpis[4].metric("Orders sent", dashboard.orders_sent)
    kpis[5].metric("Daily P&L", _money(dashboard.daily_pnl))

    detail = st.columns(4)
    detail[0].metric("Local simulated fills", len(dashboard.fills))
    detail[1].metric("Trades today", dashboard.trades_today)
    detail[2].metric(
        "Gross exposure",
        "n/a" if dashboard.gross_exposure_pct is None else f"{dashboard.gross_exposure_pct:.2f}%",
    )
    detail[3].metric("Realized P&L (local ledger)", _money(dashboard.realized_pnl))

    tabs = st.tabs(
        [
            "Overview",
            "Positions & Fills",
            "Decisions",
            "Rejections",
            "Research Evidence",
            "Risk & Freshness",
            "Price Data",
            "Provenance",
        ]
    )

    with tabs[0]:
        st.subheader("Account")
        account_rows = [
            {"field": "account reference", "value": dashboard.account_ref},
            {
                "field": "verified against competition account",
                "value": "yes" if dashboard.account_verified else "no",
            },
            {"field": "account type", "value": dashboard.account_type},
            {"field": "snapshot retrieved at", "value": dashboard.account_retrieved_at or "n/a"},
            {
                "field": "daily P&L source",
                "value": dashboard.daily_pnl_source,
            },
        ]
        _frame(account_rows, ["field", "value"])

        st.subheader("Latest dry run")
        run_rows = [
            {"field": "run id", "value": dashboard.latest_run_id or "none"},
            {"field": "logged at", "value": dashboard.latest_run_at or "n/a"},
            {"field": "source log", "value": dashboard.latest_run_source},
            {"field": "symbols evaluated", "value": str(len(dashboard.evaluations))},
            {"field": "buy signals", "value": str(sum(1 for e in dashboard.evaluations if e["action"] == "BUY"))},
            {"field": "exit signals", "value": str(sum(1 for e in dashboard.evaluations if e["action"] == "SELL"))},
            {"field": "hold decisions", "value": str(sum(1 for e in dashboard.evaluations if e["action"] == "HOLD"))},
            {"field": "rejections recorded", "value": str(len(dashboard.rejections))},
        ]
        _frame(run_rows, ["field", "value"])

        st.subheader("Benchmark context (stored snapshot, price return only)")
        _frame(
            list(dashboard.benchmarks),
            ["symbol", "close", "one_day_pct", "five_day_pct", "data_date", "kind"],
        )
        if dashboard.fills:
            st.caption(
                "Benchmark returns are market context from the stored snapshot, not AEGIS performance."
            )
        else:
            st.caption(
                "No AEGIS returns exist yet: there are no fills, so no comparison line is shown."
            )

    with tabs[1]:
        st.subheader("Positions")
        st.caption(
            "Source column distinguishes the local paper ledger from the initial "
            "competition snapshot. Zero rows means no position is held."
        )
        _frame(
            [dict(row) for row in dashboard.positions],
            ["symbol", "quantity", "avg_cost", "mark", "market_value", "unrealized_pnl", "source"],
        )

        st.subheader("Executed simulated trades")
        if dashboard.fills:
            _frame(
                [dict(row) for row in dashboard.fills],
                [
                    "symbol",
                    "side",
                    "quantity",
                    "price",
                    "commission",
                    "realized_pnl",
                    "executed_at",
                    "provenance",
                ],
            )
        else:
            st.info(
                "No simulated fills recorded. `data/paper_state.json` does not exist yet, "
                "so there is no trade history to display and no return to report."
            )

    with tabs[2]:
        st.subheader("BUY / HOLD / EXIT decisions")
        st.caption(
            "These are dry-run decisions, not orders. Failed rules explain why a symbol "
            "was held or blocked."
        )
        decision_rows = [
            {
                "symbol": item["symbol"],
                "action": item["action"],
                "held": item["held"],
                "close": item["close"],
                "sma": item["sma"],
                "rsi": item["rsi"],
                "rel_volume": item["relative_volume"],
                "day_change_pct": item["day_change_pct"],
                "research_posture": item["research_posture"],
                "research_status": item["research_status"],
                "tradable_for_long": item["tradable_for_long"],
                "failed_rules": len(item["failed_rules"]),
                "reasons": " | ".join(item["reasons"]),
            }
            for item in dashboard.evaluations
        ]
        _frame(
            decision_rows,
            [
                "symbol",
                "action",
                "held",
                "close",
                "sma",
                "rsi",
                "rel_volume",
                "day_change_pct",
                "research_posture",
                "research_status",
                "tradable_for_long",
                "failed_rules",
                "reasons",
            ],
        )

        if dashboard.evaluations:
            symbols = [item["symbol"] for item in dashboard.evaluations]
            selected = st.selectbox("Rule detail", symbols)
            chosen = next(item for item in dashboard.evaluations if item["symbol"] == selected)
            if chosen["failed_rules"]:
                _frame(
                    [dict(rule) for rule in chosen["failed_rules"]],
                    ["rule", "detail"],
                )
            else:
                st.caption("All recorded rules passed for this symbol.")
            if chosen["reasons"]:
                for reason in chosen["reasons"]:
                    st.write(f"- {reason}")
            if chosen.get("research_reasons"):
                st.caption("Research gate")
                for reason in chosen["research_reasons"]:
                    st.write(f"- {reason}")

        st.subheader("Proposals (dry run, not sent)")
        if dashboard.proposals:
            _frame(
                [dict(row) for row in dashboard.proposals],
                [
                    "symbol",
                    "side",
                    "quantity",
                    "reference_price",
                    "approved",
                    "risk_evaluated",
                    "order_sent",
                    "reasons",
                    "provenance",
                ],
            )
        else:
            st.info(
                "No proposals were generated in the latest dry run. A HOLD is a decision, "
                "not a suppressed trade."
            )

    with tabs[3]:
        st.subheader("Rejections and risk vetoes")
        st.caption(
            "Every rejection is recorded with its reason: research-gate vetoes, recorded "
            "signal rejections, and risk vetoes. They are shown, not hidden."
        )
        _frame(
            [dict(row) for row in dashboard.rejections],
            ["stage", "symbol", "action", "reason", "source", "logged_at"],
        )
        if not dashboard.rejections:
            st.info("No rejections were recorded in the latest run.")

    with tabs[4]:
        st.subheader("Research claims and verification")
        counts = dashboard.verification_counts
        if counts:
            count_rows = [{"status": status, "claims": value} for status, value in sorted(counts.items())]
            _frame(count_rows, ["status", "claims"])
        else:
            st.caption("No verification registry entries found.")

        _frame(
            [dict(row) for row in dashboard.research_claims],
            [
                "symbol",
                "claim_id",
                "direction",
                "material",
                "claim_type",
                "status",
                "accepted_catalyst",
                "usable_as_catalyst",
                "statement",
                "source",
                "as_of",
            ],
        )
        st.caption(
            "A claim counts as an accepted catalyst only when it is VERIFIED or CORROBORATED, "
            "BULLISH, and material. Everything else is context."
        )

        st.subheader("Research declared rejections")
        _frame(
            [dict(row) for row in dashboard.research_declared_rejections],
            ["symbol", "reason", "source", "provenance"],
        )

        st.subheader("Contradictions")
        st.caption("Claims contradicted by other evidence are surfaced, not discarded.")
        _frame(
            [
                {
                    "topic": row.get("topic"),
                    "status": row.get("status"),
                    "resolution": row.get("resolution"),
                    "sources": "; ".join(str(source) for source in row.get("sources", []))
                    if isinstance(row.get("sources"), list)
                    else "",
                }
                for row in dashboard.contradictions
            ],
            ["topic", "status", "resolution", "sources"],
        )

    with tabs[5]:
        st.subheader("Risk limits vs observed state")
        _frame(
            [dict(row) for row in dashboard.limits],
            ["limit", "configured", "observed", "unit", "scope"],
        )
        st.caption(
            "Configured values come from config/agent.toml. A change to these values is a "
            "strategy decision, not a way to force a trade through."
        )

        st.subheader("Kill switches")
        _frame(
            [dict(row) for row in dashboard.kill_switches],
            ["switch", "state", "detail"],
        )

        st.subheader("Data freshness")
        freshness_rows = [
            {
                "dataset": item.name,
                "status": _status_badge(item.status),
                "age_hours": item.age_hours,
                "timestamp": item.timestamp or "n/a",
                "path": item.path,
                "note": item.note,
            }
            for item in dashboard.datasets
        ]
        _frame(freshness_rows, ["dataset", "status", "age_hours", "timestamp", "path", "note"])
        st.caption(
            "FRESH is up to 24h, AGING up to 72h, STALE beyond that. UNKNOWN means no "
            "timestamp exists; an empty local fill ledger is expected at this stage."
        )

    with tabs[6]:
        st.subheader("Stored daily closes")
        st.caption(
            "Prices are read from the local market snapshot. No live quote is fetched by "
            "this dashboard."
        )
        if dashboard.snapshot_series:
            symbols = sorted(dashboard.snapshot_series)
            selected = st.selectbox("Symbol", symbols, key="series-symbol")
            points = dashboard.snapshot_series[selected]
            frame = pd.DataFrame(
                [{"date": point["date"], "close": point["close"]} for point in points]
            )
            st.line_chart(frame, x="date", y="close")
            st.caption(f"{len(points)} daily bars for {selected} from the latest stored snapshot.")
        else:
            st.info("No price series found in data/market/.")

    with tabs[7]:
        st.subheader("Provenance ledger")
        st.caption(
            "Each category is counted separately. Nothing here is blended into a "
            "performance number."
        )
        _frame(
            [dict(row) for row in dashboard.provenance],
            ["category", "count", "source", "meaning"],
        )

    st.divider()
    st.caption(DISCLAIMER)


main()
