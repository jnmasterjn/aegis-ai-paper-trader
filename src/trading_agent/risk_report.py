from __future__ import annotations

import json
import math
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from .config import AgentConfig
from .market_data import MarketSnapshot
from .paper_broker import PaperBroker


class RiskReportError(ValueError):
    """Raised when a risk report cannot be built from trustworthy inputs."""


def _parse_as_of(value: str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    text = value.strip()
    if not text:
        raise RiskReportError("as_of must not be empty")
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise RiskReportError(f"as_of must be an ISO-8601 timestamp, got {text!r}") from exc
    if parsed.tzinfo is None:
        raise RiskReportError("as_of must include a timezone")
    return parsed.astimezone(timezone.utc)


def _audit_decision_log(
    path: str | Path | None, *, max_rejected: int
) -> dict[str, object]:
    if max_rejected < 0:
        raise RiskReportError("max_rejected must be zero or positive")
    if path is None:
        return {
            "available": False,
            "path": None,
            "note": "no decision log was supplied",
        }
    target = Path(path)
    if not target.exists():
        return {
            "available": False,
            "path": str(target),
            "note": "decision log does not exist",
        }

    type_counts: dict[str, int] = {}
    rejected: list[dict[str, object]] = []
    integrity_violations: list[dict[str, object]] = []
    logged_at: list[str] = []
    total = 0

    with target.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            total += 1
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RiskReportError(
                    f"decision log line {line_number} is not valid JSON: {exc}"
                ) from exc
            if not isinstance(entry, Mapping):
                raise RiskReportError(
                    f"decision log line {line_number} must contain a JSON object"
                )
            entry_type = str(entry.get("type", "unknown"))
            type_counts[entry_type] = type_counts.get(entry_type, 0) + 1
            if isinstance(entry.get("logged_at"), str):
                logged_at.append(entry["logged_at"])

            if entry_type != "proposal":
                continue
            approved = entry.get("approved_by_risk_engine")
            if not isinstance(approved, bool):
                integrity_violations.append(
                    {
                        "line": line_number,
                        "issue": "proposal lacks a boolean approved_by_risk_engine",
                    }
                )
                continue
            if approved:
                continue

            raw_reasons = entry.get("reasons")
            reasons = (
                [str(reason) for reason in raw_reasons]
                if isinstance(raw_reasons, list)
                else []
            )
            if not reasons:
                integrity_violations.append(
                    {
                        "line": line_number,
                        "issue": "rejected proposal has no recorded reasons",
                    }
                )
            rejected.append(
                {
                    "line": line_number,
                    "run_id": entry.get("run_id"),
                    "logged_at": entry.get("logged_at"),
                    "symbol": entry.get("symbol"),
                    "side": entry.get("side"),
                    "quantity": entry.get("quantity"),
                    "reference_date": entry.get("reference_date"),
                    "reasons": reasons,
                }
            )

    return {
        "available": True,
        "path": str(target),
        "entries": total,
        "type_counts": type_counts,
        "rejected_count": len(rejected),
        "rejected_recent": rejected[-max_rejected:] if max_rejected else [],
        "integrity_violations": integrity_violations,
        "last_logged_at": max(logged_at) if logged_at else None,
    }


def build_risk_report(
    config: AgentConfig,
    broker: PaperBroker,
    *,
    snapshot: MarketSnapshot | None = None,
    daily_pnl: float | None = None,
    peak_equity: float | None = None,
    decision_log_path: str | Path | None = None,
    as_of: str | None = None,
    max_rejected: int = 20,
) -> dict[str, object]:
    """Build a deterministic, read-only audit of the local paper account.

    This function never calls a broker, MCP tool, or order endpoint. Missing
    prices fall back to average cost and are reported explicitly.
    """
    now = _parse_as_of(as_of)
    as_of_text = now.isoformat(timespec="seconds")
    report_date = now.date().isoformat()

    prices: dict[str, float] = {}
    unpriced: list[str] = []
    for symbol in broker.positions:
        item = snapshot.get(symbol) if snapshot else None
        if item is None:
            unpriced.append(symbol)
        else:
            prices[symbol] = item.last_price

    equity = broker.mark_to_market(prices)
    gross_exposure = 0.0
    position_rows: list[dict[str, object]] = []
    for symbol, position in sorted(broker.positions.items()):
        mark = prices.get(symbol, position.avg_cost)
        market_value = position.quantity * mark
        gross_exposure += market_value
        position_rows.append(
            {
                "symbol": symbol,
                "quantity": position.quantity,
                "avg_cost": round(position.avg_cost, 4),
                "mark": round(mark, 4),
                "market_value": round(market_value, 2),
                "weight": round(market_value / equity, 6) if equity > 0 else 0.0,
                "unrealized_pnl": round(
                    (mark - position.avg_cost) * position.quantity, 2
                ),
                "priced": symbol in prices,
            }
        )

    fills_today = [
        fill for fill in broker.fills if fill.executed_at[:10] == report_date
    ]
    realized_today = sum(fill.realized_pnl for fill in fills_today)
    if daily_pnl is None:
        daily_pnl_value = realized_today
        daily_pnl_source = (
            f"sum of realized paper P&L on {report_date}; excludes unrealized"
        )
    else:
        if not math.isfinite(daily_pnl):
            raise RiskReportError("daily_pnl must be finite")
        daily_pnl_value = float(daily_pnl)
        daily_pnl_source = "user-supplied"

    daily_loss_limit = equity * config.max_daily_loss_pct
    daily_loss_triggered = equity > 0 and daily_pnl_value <= -daily_loss_limit
    trades_today = len(fills_today)

    if peak_equity is None:
        peak = max(config.starting_cash, equity)
        peak_source = (
            "max(starting cash, current equity); no historical equity series is stored"
        )
    else:
        if not math.isfinite(peak_equity) or peak_equity <= 0:
            raise RiskReportError("peak_equity must be finite and positive")
        peak = float(peak_equity)
        peak_source = "user-supplied"
    drawdown = equity / peak - 1.0 if peak > 0 else 0.0

    guard_symbol = None
    guard_change = None
    market_triggered = False
    if snapshot is not None:
        guard_symbol = next(
            (symbol for symbol in ("SPY", "QQQ") if symbol in snapshot.symbols),
            None,
        )
        if guard_symbol is not None:
            guard_change = snapshot.symbols[guard_symbol].daily_change_pct
            market_triggered = guard_change <= -config.market_kill_switch_pct

    audit = _audit_decision_log(decision_log_path, max_rejected=max_rejected)
    integrity_violations = audit.get("integrity_violations", [])

    open_positions = len(broker.positions)
    if open_positions > config.max_open_positions:
        open_status = "BREACH"
    elif open_positions == config.max_open_positions:
        open_status = "AT_LIMIT"
    else:
        open_status = "OK"

    worst_position = max(position_rows, key=lambda row: row["weight"], default=None)
    worst_weight = float(worst_position["weight"]) if worst_position else 0.0
    position_status = (
        "BREACH" if worst_weight > config.max_position_pct + 1e-12 else "OK"
    )

    trade_status = (
        "AT_LIMIT" if trades_today >= config.max_trades_per_day else "OK"
    )
    loss_status = "BREACH" if daily_loss_triggered else "OK"
    guard_status = (
        "UNAVAILABLE"
        if guard_symbol is None
        else "BREACH" if market_triggered else "OK"
    )
    cash_status = "BREACH" if broker.cash < -1e-9 else "OK"
    pricing_status = "WARNING" if unpriced else "OK"
    log_status = (
        "BREACH"
        if integrity_violations
        else "OK" if audit.get("available") else "UNAVAILABLE"
    )

    checks = [
        {
            "check": "cash_non_negative",
            "status": cash_status,
            "observed": round(broker.cash, 2),
            "limit": ">= 0",
            "detail": "paper cash must not be negative",
        },
        {
            "check": "open_positions",
            "status": open_status,
            "observed": open_positions,
            "limit": config.max_open_positions,
            "detail": "new positions are blocked when the cap is reached",
        },
        {
            "check": "position_concentration",
            "status": position_status,
            "observed": round(worst_weight, 6),
            "limit": config.max_position_pct,
            "detail": (
                f"largest position is {worst_position['symbol']}"
                if worst_position
                else "no open positions"
            ),
        },
        {
            "check": "trades_today",
            "status": trade_status,
            "observed": trades_today,
            "limit": config.max_trades_per_day,
            "detail": "new buys are blocked when the daily trade cap is reached",
        },
        {
            "check": "daily_loss",
            "status": loss_status,
            "observed": round(daily_pnl_value, 2),
            "limit": round(-daily_loss_limit, 2),
            "detail": "new buys are blocked at or below the daily loss limit",
        },
        {
            "check": "market_guard",
            "status": guard_status,
            "observed": round(guard_change, 6) if guard_change is not None else None,
            "limit": -config.market_kill_switch_pct,
            "detail": (
                f"{guard_symbol} daily change vs market kill switch"
                if guard_symbol
                else "no SPY/QQQ snapshot row available"
            ),
        },
        {
            "check": "priced_positions",
            "status": pricing_status,
            "observed": len(unpriced),
            "limit": 0,
            "detail": (
                "marked at average cost: " + ", ".join(sorted(unpriced))
                if unpriced
                else "all open positions are marked from the snapshot"
            ),
        },
        {
            "check": "decision_log_integrity",
            "status": log_status,
            "observed": len(integrity_violations),
            "limit": 0,
            "detail": (
                "rejected proposals and their reasons are recorded"
                if log_status == "OK"
                else "decision log is unavailable or has integrity violations"
            ),
        },
    ]

    statuses = {str(check["status"]) for check in checks}
    if "BREACH" in statuses:
        overall_status = "BREACH"
    elif statuses & {"AT_LIMIT", "WARNING", "UNAVAILABLE"}:
        overall_status = "WARNING"
    else:
        overall_status = "OK"

    blocking_reasons: list[str] = []
    if daily_loss_triggered:
        blocking_reasons.append("daily loss limit reached; new buys are blocked")
    if market_triggered:
        blocking_reasons.append(
            f"market kill switch: {guard_symbol} {guard_change:+.2%} "
            f"<= -{config.market_kill_switch_pct:.2%}"
        )
    if trades_today >= config.max_trades_per_day:
        blocking_reasons.append("daily trade cap reached")

    snapshot_meta = (
        {
            "source": snapshot.source,
            "source_type": snapshot.source_type,
            "data_date": snapshot.data_date,
            "retrieved_at": snapshot.retrieved_at,
        }
        if snapshot is not None
        else None
    )

    return {
        "mode": "risk-report",
        "paper_only": True,
        "orders_sent": 0,
        "generated_at": as_of_text,
        "report_date": report_date,
        "overall_status": overall_status,
        "account": {
            "starting_cash": round(config.starting_cash, 2),
            "cash": round(broker.cash, 2),
            "equity": round(equity, 2),
            "realized_pnl": round(broker.realized_pnl, 2),
            "daily_pnl": round(daily_pnl_value, 2),
            "daily_pnl_source": daily_pnl_source,
            "gross_exposure": round(gross_exposure, 2),
            "gross_exposure_pct": (
                round(gross_exposure / equity, 6) if equity > 0 else 0.0
            ),
            "net_exposure": round(gross_exposure, 2),
            "net_exposure_pct": (
                round(gross_exposure / equity, 6) if equity > 0 else 0.0
            ),
            "drawdown_pct": round(drawdown, 6),
            "peak_equity": round(peak, 2),
            "peak_equity_source": peak_source,
            "trades_today": trades_today,
            "fills_total": len(broker.fills),
        },
        "limits": {
            "max_open_positions": config.max_open_positions,
            "max_position_pct": config.max_position_pct,
            "max_order_pct": config.max_order_pct,
            "max_daily_loss_pct": config.max_daily_loss_pct,
            "max_trades_per_day": config.max_trades_per_day,
            "market_kill_switch_pct": config.market_kill_switch_pct,
        },
        "checks": checks,
        "positions": position_rows,
        "blocks": {
            "new_buys_blocked": bool(blocking_reasons),
            "new_positions_blocked": open_positions >= config.max_open_positions,
            "reasons": blocking_reasons,
        },
        "market_guard": {
            "symbol": guard_symbol,
            "change_pct": round(guard_change, 6) if guard_change is not None else None,
            "threshold_pct": -config.market_kill_switch_pct,
            "triggered": market_triggered,
        },
        "decision_log": audit,
        "provenance": {
            "equity_source": (
                "cash + positions marked at snapshot last_price; "
                "average cost is used for unpriced positions"
            ),
            "snapshot": snapshot_meta,
            "unpriced_symbols": sorted(unpriced),
        },
        "limitations": [
            "Local paper ledger only; no Moomoo order or account data was queried.",
            "Daily P&L is realized-only unless explicitly supplied; unrealized P&L "
            "depends on the supplied snapshot.",
            "Drawdown uses a supplied peak or max(starting cash, current equity); "
            "no historical equity curve is stored.",
            "A missing snapshot leaves positions marked at average cost and the "
            "market kill switch unavailable.",
            "This report is an audit aid, not financial advice.",
        ],
    }


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _money(value: object) -> str:
    return f"${float(value):,.2f}"


def _percent(value: object, signed: bool = False) -> str:
    return f"{float(value):+.2%}" if signed else f"{float(value):.2%}"


def render_markdown(report: Mapping[str, object]) -> str:
    account = report["account"]
    checks = report["checks"]
    positions = report["positions"]
    audit = report["decision_log"]
    provenance = report["provenance"]
    blocks = report["blocks"]

    lines = [
        "# Paper Risk Report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Mode: paper only; orders sent: {report['orders_sent']}",
        f"- Overall status: **{report['overall_status']}**",
        f"- New buys blocked: {'yes' if blocks['new_buys_blocked'] else 'no'}",
        "",
        "## Account",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Equity | {_money(account['equity'])} |",
        f"| Cash | {_money(account['cash'])} |",
        f"| Realized P&L | {_money(account['realized_pnl'])} |",
        f"| Daily P&L | {_money(account['daily_pnl'])} |",
        f"| Gross exposure | {_money(account['gross_exposure'])} "
        f"({_percent(account['gross_exposure_pct'])}) |",
        f"| Drawdown from peak | {_percent(account['drawdown_pct'], signed=True)} |",
        f"| Peak equity | {_money(account['peak_equity'])} |",
        f"| Trades today | {account['trades_today']} |",
        f"| Fills recorded | {account['fills_total']} |",
        "",
        f"Daily P&L source: {account['daily_pnl_source']}",
        f"Peak equity source: {account['peak_equity_source']}",
        "",
        "## Limit checks",
        "",
        "| Check | Status | Observed | Limit | Detail |",
        "| --- | --- | --- | --- | --- |",
    ]
    for check in checks:
        observed = check["observed"]
        limit = check["limit"]
        lines.append(
            f"| {_cell(check['check'])} | {_cell(check['status'])} "
            f"| {_cell(observed)} | {_cell(limit)} | {_cell(check['detail'])} |"
        )

    lines.extend(["", "## Open positions", ""])
    if positions:
        lines.extend(
            [
                "| Symbol | Qty | Avg cost | Mark | Market value | Weight "
                "| Unrealized P&L | Priced |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in positions:
            lines.append(
                f"| {_cell(row['symbol'])} | {row['quantity']} "
                f"| {_money(row['avg_cost'])} | {_money(row['mark'])} "
                f"| {_money(row['market_value'])} | {_percent(row['weight'])} "
                f"| {_money(row['unrealized_pnl'])} "
                f"| {'yes' if row['priced'] else 'no (avg cost)'} |"
            )
    else:
        lines.append("No open paper positions.")

    lines.extend(["", "## Decision log audit", ""])
    if audit["available"]:
        counts = audit["type_counts"]
        lines.append(
            f"Entries: {audit['entries']}; runs: {counts.get('run', 0)}; "
            f"evaluations: {counts.get('evaluation', 0)}; "
            f"proposals: {counts.get('proposal', 0)}; "
            f"rejected proposals: {audit['rejected_count']}."
        )
        recent = audit["rejected_recent"]
        if recent:
            lines.extend(
                [
                    "",
                    "| Symbol | Side | Qty | Reasons |",
                    "| --- | --- | --- | --- |",
                ]
            )
            for item in recent:
                reasons = "; ".join(str(reason) for reason in item["reasons"])
                lines.append(
                    f"| {_cell(item['symbol'])} | {_cell(item['side'])} "
                    f"| {_cell(item['quantity'])} | {_cell(reasons)} |"
                )
        else:
            lines.append("")
            lines.append("No rejected proposals recorded.")
        violations = audit["integrity_violations"]
        if violations:
            lines.extend(["", "Integrity violations:", ""])
            for violation in violations:
                lines.append(
                    f"- line {violation['line']}: {_cell(violation['issue'])}"
                )
    else:
        lines.append(f"Decision log unavailable: {audit['note']}.")

    lines.extend(["", "## Market data and provenance", ""])
    snapshot = provenance["snapshot"]
    if snapshot:
        lines.append(
            f"Snapshot source: {snapshot['source']} "
            f"({snapshot['source_type']}); data date {snapshot['data_date']}; "
            f"retrieved {snapshot['retrieved_at']}."
        )
    else:
        lines.append("No market snapshot supplied; prices fall back to average cost.")
    unpriced = provenance["unpriced_symbols"]
    if unpriced:
        lines.append("Unpriced symbols: " + ", ".join(unpriced) + ".")
    if blocks["reasons"]:
        lines.append("")
        lines.append("Blocking reasons:")
        for reason in blocks["reasons"]:
            lines.append(f"- {_cell(reason)}")

    lines.extend(["", "## Limitations", ""])
    for limitation in report["limitations"]:
        lines.append(f"- {_cell(limitation)}")

    lines.extend(
        [
            "",
            "---",
            "Simulated paper account only. No order was placed, modified, or cancelled. "
            "This report is not financial advice.",
            "",
        ]
    )
    return "\n".join(lines)
