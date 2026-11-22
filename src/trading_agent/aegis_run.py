from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .aegis_risk import AegisLimits, AegisRiskDecision, AegisRiskEngine
from .aegis_strategy import (
    AegisAction,
    AegisParams,
    AegisSignal,
    MarketRegime,
    assess_market_regime,
    evaluate_aegis_symbol,
)
from .config import AgentConfig
from .market_data import MarketSnapshot
from .paper_broker import PaperBroker
from .research import ResearchAssessment, assess_research_brief
from .verification import VerificationAssessment, assess_verification


class AegisRunError(ValueError):
    """Raised when the AEGIS dry-run inputs are inconsistent."""


@dataclass(frozen=True)
class ReportMetadata:
    report_id: str
    generated_at: str
    market_date: str
    overall_risk: str

    def to_dict(self) -> dict[str, str]:
        return {
            "report_id": self.report_id,
            "generated_at": self.generated_at,
            "market_date": self.market_date,
            "overall_risk": self.overall_risk,
        }


@dataclass(frozen=True)
class AegisRunResult:
    report: dict[str, object]
    log_entries: tuple[dict[str, object], ...]


def _normalise_timestamp(value: str) -> str:
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise AegisRunError(f"invalid report timestamp {value!r}") from exc
    if parsed.tzinfo is None:
        raise AegisRunError(f"report timestamp must include a timezone: {value!r}")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_report_metadata(text: str) -> ReportMetadata:
    report_id_match = re.search(
        r"\|\s*Report ID\s*\|\s*([^|\n]+?)\s*\|", text
    )
    compiled_match = re.search(
        r"report compiled\s*\**\s*"
        r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?Z)",
        text,
        re.IGNORECASE,
    )
    session_match = re.search(
        r"Last completed session\s*\|\s*\**Friday\s+(\d{4}-\d{2}-\d{2})",
        text,
        re.IGNORECASE,
    )
    risk_match = re.search(
        r"Overall market-risk assessment:\s*\**([A-Z]+)", text, re.IGNORECASE
    )
    missing = [
        name
        for name, match in (
            ("report ID", report_id_match),
            ("compiled timestamp", compiled_match),
            ("last completed session", session_match),
            ("overall risk", risk_match),
        )
        if match is None
    ]
    if missing:
        raise AegisRunError(
            "research report is missing " + ", ".join(missing)
        )
    return ReportMetadata(
        report_id=report_id_match.group(1).strip(),
        generated_at=_normalise_timestamp(compiled_match.group(1)),
        market_date=session_match.group(1),
        overall_risk=risk_match.group(1).upper(),
    )


def load_report_metadata(path: str | Path) -> ReportMetadata:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AegisRunError(f"cannot read research report: {exc}") from exc
    return parse_report_metadata(text)


def validate_report_provenance(
    metadata: ReportMetadata, brief: Mapping[str, object]
) -> None:
    brief_generated = brief.get("generated_at")
    if not isinstance(brief_generated, str):
        raise AegisRunError("research brief is missing generated_at")
    if _normalise_timestamp(brief_generated) != metadata.generated_at:
        raise AegisRunError(
            "research brief generated_at does not match the cloud report: "
            f"{brief_generated!r} vs {metadata.generated_at!r}"
        )
    if str(brief.get("market_date")) != metadata.market_date:
        raise AegisRunError(
            "research brief market_date does not match the cloud report: "
            f"{brief.get('market_date')!r} vs {metadata.market_date!r}"
        )
    source_agent = str(brief.get("source_agent", ""))
    if metadata.report_id not in source_agent:
        raise AegisRunError(
            "research brief source_agent does not identify the cloud report "
            f"{metadata.report_id}"
        )


def _validate_as_of(as_of: str) -> str:
    normalized = as_of[:-1] + "+00:00" if as_of.endswith("Z") else as_of
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise AegisRunError(f"as_of must be ISO-8601, got {as_of!r}") from exc
    if parsed.tzinfo is None:
        raise AegisRunError("as_of must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _realized_daily_pnl(broker: PaperBroker, day: str) -> float:
    return sum(
        fill.realized_pnl for fill in broker.fills if fill.executed_at[:10] == day
    )


def _run_id(
    brief: Mapping[str, object],
    verification: Mapping[str, object],
    data_date: str,
) -> str:
    payload = json.dumps(
        {"brief": brief, "verification": verification, "data_date": data_date},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "aegis-" + data_date + "-" + hashlib.sha256(payload).hexdigest()[:12]


def _missing_evaluation(
    symbol: str, held: bool, reason: str, *, run_id: str, logged_at: str
) -> dict[str, object]:
    return {
        "type": "evaluation",
        "symbol": symbol,
        "action": AegisAction.HOLD.value,
        "held": held,
        "data_available": False,
        "indicators": None,
        "rules": [{"rule": "data_available", "passed": False, "detail": reason}],
        "reasons": [f"data_available: {reason}"],
        "run_id": run_id,
        "logged_at": logged_at,
    }


def _proposal(
    *,
    run_id: str,
    symbol: str,
    side: str,
    quantity: int,
    price: float,
    reference_date: str,
    signal: AegisSignal,
    research: dict[str, object] | None,
    risk: AegisRiskDecision,
    reasons: tuple[str, ...] = (),
) -> dict[str, object]:
    return {
        "type": "proposal",
        "run_id": run_id,
        "symbol": symbol,
        "side": side,
        "quantity": quantity,
        "reference_price": round(price, 4),
        "reference_date": reference_date,
        "approved_by_risk_engine": risk.approved,
        "risk_evaluated": True,
        "reasons": list(reasons),
        "research": research,
        "risk": risk.to_dict(),
        "signal": {
            "action": signal.action.value,
            "rules": [rule.to_dict() for rule in signal.rules],
            "indicators": signal.indicators.to_dict() if signal.indicators else None,
        },
        "order_intent": {
            "sent": False,
            "tool_namespace": None,
            "note": "read-only AEGIS dry run; no brokerage or simulated-trade tool was called",
        },
    }


def _evaluation_payload(
    signal: AegisSignal,
    *,
    research_verdict: Mapping[str, object] | None,
    gate: str | None = None,
    run_id: str | None = None,
    logged_at: str | None = None,
) -> dict[str, object]:
    payload = signal.to_dict()
    payload["type"] = "evaluation"
    payload["research"] = research_verdict
    if gate is not None:
        payload["blocked_at"] = gate
    if run_id is not None:
        payload["run_id"] = run_id
    if logged_at is not None:
        payload["logged_at"] = logged_at
    return payload


def run_aegis_dry_run(
    config: AgentConfig,
    limits: AegisLimits,
    broker: PaperBroker,
    snapshot: MarketSnapshot,
    brief: Mapping[str, object],
    verification_registry: Mapping[str, object],
    *,
    params: AegisParams | None = None,
    report_metadata: ReportMetadata | None = None,
    daily_pnl: float | None = None,
    peak_equity: float | None = None,
    as_of: str | None = None,
    log_path: str | Path | None = None,
) -> AegisRunResult:
    params = params or AegisParams()
    if report_metadata is not None:
        validate_report_provenance(report_metadata, brief)
    as_of_value = _validate_as_of(
        as_of or f"{snapshot.data_date}T23:59:59Z"
    )
    run_id = _run_id(brief, verification_registry, snapshot.data_date)
    research = assess_research_brief(brief, config.allowlist)
    verification = assess_verification(
        verification_registry, research=research, symbols=config.allowlist
    )
    regime = assess_market_regime(snapshot, params)
    prices = {
        symbol: item.last_price for symbol, item in snapshot.symbols.items()
    }
    equity = broker.mark_to_market(prices)
    if daily_pnl is None:
        daily_pnl_value = _realized_daily_pnl(broker, as_of_value[:10])
        daily_pnl_source = (
            "realized paper fills on " + as_of_value[:10] + "; unrealized excluded"
        )
    else:
        daily_pnl_value = daily_pnl
        daily_pnl_source = "user-supplied"
    peak = peak_equity if peak_equity is not None else max(
        config.starting_cash, equity
    )
    peak_source = "user-supplied" if peak_equity is not None else (
        "max(starting_cash, current equity)"
    )
    risk_engine = AegisRiskEngine(limits)
    trades_today = sum(
        1 for fill in broker.fills if fill.executed_at[:10] == as_of_value[:10]
    )

    evaluations: list[dict[str, object]] = []
    proposals: list[dict[str, object]] = []
    rejections: list[dict[str, object]] = []
    research_log = research.to_log_entry("aegis_brief")
    research_log["run_id"] = run_id
    research_log["logged_at"] = as_of_value
    log_entries: list[dict[str, object]] = [
        {
            "type": "run",
            "run_id": run_id,
            "logged_at": as_of_value,
            "dry_run": True,
            "orders_sent": 0,
            "report_id": report_metadata.report_id if report_metadata else None,
        },
        research_log,
        {
            "type": "verification_assessment",
            "run_id": run_id,
            "logged_at": as_of_value,
            **verification.to_dict(),
        },
    ]

    for symbol in sorted(config.allowlist):
        held = symbol in broker.positions
        item = snapshot.symbols.get(symbol)
        if item is None:
            evaluation = _missing_evaluation(
                symbol,
                held,
                "symbol is absent from the market snapshot",
                run_id=run_id,
                logged_at=as_of_value,
            )
            evaluations.append(evaluation)
            rejections.append(
                {
                    "type": "signal_rejection",
                    "run_id": run_id,
                    "logged_at": as_of_value,
                    "symbol": symbol,
                    "stage": "data",
                    "action": AegisAction.HOLD.value,
                    "reasons": evaluation["reasons"],
                }
            )
            log_entries.append(evaluations[-1])
            continue

        signal = evaluate_aegis_symbol(
            item,
            held=held,
            params=params,
            market_regime=regime,
        )
        verdict = verification.verdict_for(symbol)
        verdict_payload = verdict.to_dict() if verdict else None
        if signal.action is AegisAction.BUY:
            if verdict is None or not verdict.tradable_for_long:
                reasons = (
                    tuple(verdict.reasons)
                    if verdict is not None
                    else ("symbol is not covered by the verification registry",)
                )
                evaluation = _evaluation_payload(
                    signal,
                    research_verdict=verdict_payload,
                    gate="research",
                    run_id=run_id,
                    logged_at=as_of_value,
                )
                evaluations.append(evaluation)
                rejections.append(
                    {
                        "type": "signal_rejection",
                        "run_id": run_id,
                        "logged_at": as_of_value,
                        "symbol": symbol,
                        "stage": "research",
                        "action": "BUY",
                        "reasons": list(reasons),
                    }
                )
                log_entries.extend((evaluation, rejections[-1]))
                continue

            assert signal.indicators is not None
            risk = risk_engine.evaluate_entry(
                symbol,
                item.last_price,
                signal.indicators.atr,
                equity=equity,
                cash=broker.cash,
                positions=broker.positions,
                prices=prices,
                daily_pnl=daily_pnl_value,
                peak_equity=peak,
                trades_today=trades_today,
            )
            if not risk.approved:
                evaluation = _evaluation_payload(
                    signal,
                    research_verdict=verdict_payload,
                    gate="risk",
                    run_id=run_id,
                    logged_at=as_of_value,
                )
                evaluation["risk"] = risk.to_dict()
                evaluations.append(evaluation)
                rejections.append(
                    {
                        "type": "signal_rejection",
                        "run_id": run_id,
                        "logged_at": as_of_value,
                        "symbol": symbol,
                        "stage": "risk",
                        "action": "BUY",
                        "reasons": list(risk.reasons),
                    }
                )
                log_entries.extend((evaluation, rejections[-1]))
                continue

            evaluations.append(
                _evaluation_payload(
                    signal,
                    research_verdict=verdict_payload,
                    run_id=run_id,
                    logged_at=as_of_value,
                )
            )
            proposal = _proposal(
                run_id=run_id,
                symbol=symbol,
                side="BUY",
                quantity=risk.quantity,
                price=item.last_price,
                reference_date=snapshot.data_date,
                signal=signal,
                research=verdict_payload,
                risk=risk,
            )
            proposals.append(proposal)
            log_entries.extend((evaluations[-1], proposal))
            continue

        if signal.action is AegisAction.EXIT:
            position = broker.positions[symbol]
            risk = risk_engine.evaluate_exit(
                symbol, position.quantity, positions=broker.positions
            )
            evaluations.append(
                _evaluation_payload(
                    signal,
                    research_verdict=verdict_payload,
                    run_id=run_id,
                    logged_at=as_of_value,
                )
            )
            proposal = _proposal(
                run_id=run_id,
                symbol=symbol,
                side="SELL",
                quantity=position.quantity,
                price=item.last_price,
                reference_date=snapshot.data_date,
                signal=signal,
                research=verdict_payload,
                risk=risk,
                reasons=signal.reasons,
            )
            proposals.append(proposal)
            log_entries.extend((evaluations[-1], proposal))
            continue

        evaluations.append(
            _evaluation_payload(
                signal,
                research_verdict=verdict_payload,
                run_id=run_id,
                logged_at=as_of_value,
            )
        )
        log_entries.append(evaluations[-1])

    gross_exposure = sum(
        position.quantity * prices.get(symbol, position.avg_cost)
        for symbol, position in broker.positions.items()
    )
    buy_proposals = [item for item in proposals if item["side"] == "BUY"]
    exit_proposals = [item for item in proposals if item["side"] == "SELL"]
    counts = {
        "buy_signals": sum(
            1 for item in evaluations if item["action"] == AegisAction.BUY.value
        ),
        "hold_signals": sum(
            1 for item in evaluations if item["action"] == AegisAction.HOLD.value
        ),
        "exit_signals": sum(
            1 for item in evaluations if item["action"] == AegisAction.EXIT.value
        ),
        "proposals": len(proposals),
        "buy_proposals": len(buy_proposals),
        "exit_proposals": len(exit_proposals),
        "research_rejections": sum(
            1 for item in rejections if item["stage"] == "research"
        ),
        "risk_rejections": sum(
            1 for item in rejections if item["stage"] == "risk"
        ),
        "data_rejections": sum(
            1 for item in rejections if item["stage"] == "data"
        ),
    }
    metrics = {
        "as_of": as_of_value,
        "market_data_date": snapshot.data_date,
        "symbols_evaluated": len(evaluations),
        "equity": round(equity, 2),
        "cash": round(broker.cash, 2),
        "gross_exposure": round(gross_exposure, 2),
        "gross_exposure_pct": round(
            gross_exposure / equity if equity else 0.0, 6
        ),
        "cash_pct": round(broker.cash / equity if equity else 0.0, 6),
        "daily_pnl": round(daily_pnl_value, 2),
        "daily_pnl_pct": round(
            daily_pnl_value / equity if equity else 0.0, 6
        ),
        "daily_pnl_source": daily_pnl_source,
        "peak_equity": round(peak, 2),
        "peak_equity_source": peak_source,
        "drawdown_pct": round(
            equity / peak - 1.0 if peak else 0.0, 6
        ),
        "risk_budget_per_trade": round(
            limits.risk_budget_pct * equity, 2
        ),
        "planned_buy_notional": round(
            sum(item["risk"]["position_value"] for item in buy_proposals), 2
        ),
        "planned_buy_risk": round(
            sum(item["risk"]["planned_risk"] for item in buy_proposals), 2
        ),
        "counts": counts,
        "limits": {
            "max_positions": limits.max_positions,
            "max_position_pct": limits.max_position_pct,
            "max_gross_exposure_pct": limits.max_gross_exposure_pct,
            "risk_budget_pct": limits.risk_budget_pct,
            "atr_stop_multiple": limits.atr_stop_multiple,
            "daily_loss_pct": limits.daily_loss_pct,
            "drawdown_pct": limits.drawdown_pct,
        },
    }
    log_entries.append(
        {
            "type": "summary",
            "run_id": run_id,
            "logged_at": as_of_value,
            "counts": counts,
            "orders_sent": 0,
        }
    )
    report: dict[str, object] = {
        "schema_version": 1,
        "run_id": run_id,
        "dry_run": True,
        "executed": False,
        "paper_only": True,
        "advisory_only": True,
        "orders_sent": 0,
        "as_of": as_of_value,
        "base_currency": config.base_currency,
        "report": report_metadata.to_dict() if report_metadata else None,
        "market_data": {
            "source": snapshot.source,
            "source_type": snapshot.source_type,
            "data_date": snapshot.data_date,
            "retrieved_at": snapshot.retrieved_at,
        },
        "research": research.to_dict(),
        "verification": verification.to_dict(),
        "market_regime": regime.to_dict(),
        "evaluations": evaluations,
        "proposals": proposals,
        "rejected_signals": rejections,
        "metrics": metrics,
        "limitations": [
            "Research claims are advisory and untrusted until independently verified.",
            "Only VERIFIED or CORROBORATED bullish claims without unresolved material "
            "bearish claims can unlock a long entry.",
            "ATR stops are computed for proposals; no paper fill or stop order is sent.",
            "Report RSI uses Cutler averaging; AEGIS computes Wilder RSI and values "
            "may differ.",
            "The snapshot supports SMA20/SMA50 checks; no 200-day regime is evaluated.",
            "No brokerage order, simulated-trade tool, or cloud permission change "
            "is made by this run.",
        ],
    }
    if log_path is not None:
        write_aegis_log(log_path, log_entries)
    return AegisRunResult(report=report, log_entries=tuple(log_entries))


def write_aegis_log(
    path: str | Path, entries: Sequence[Mapping[str, object]]
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")


def render_aegis_markdown(report: Mapping[str, object]) -> str:
    metrics = report["metrics"]
    counts = metrics["counts"]
    regime = report["market_regime"]
    research = report["research"]
    verification = report["verification"]
    lines = [
        "# AEGIS v1.1 Read-Only Dry Run",
        "",
        f"- Run ID: `{report['run_id']}`",
        f"- As of: `{report['as_of']}`",
        f"- Market data date: `{metrics['market_data_date']}`",
        f"- Orders sent: **{report['orders_sent']}**",
        f"- Executed: **{str(report['executed']).lower()}**",
        "",
        "## Research and verification",
        "",
        f"- Research eligible: {', '.join(research['eligible_symbols']) or 'none'}",
        f"- Research rejected: {', '.join(research['rejected_symbols']) or 'none'}",
        f"- Long-eligible after verification: "
        f"{', '.join(verification['long_eligible_symbols']) or 'none'}",
        f"- Verification verdicts: {len(verification['verdicts'])}",
        f"- Contradictions recorded: {len(verification['contradictions'])}",
        "",
        "## Market regime",
        "",
        f"- Status: **{regime['status']}**",
        f"- Risk-on: {str(regime['risk_on']).lower()}",
    ]
    for reason in regime["reasons"]:
        lines.append(f"- {reason}")
    lines.extend(
        [
            "",
            "## Evaluations",
            "",
            "| Symbol | Action | Close | SMA20 | RSI14 | RelVol | Research | Blocked at |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for item in report["evaluations"]:
        indicators = item.get("indicators") or {}
        research_item = item.get("research") or {}
        lines.append(
            "| {symbol} | {action} | {close} | {sma} | {rsi} | {relvol} | "
            "{research} | {gate} |".format(
                symbol=item["symbol"],
                action=item["action"],
                close=indicators.get("close", "n/a"),
                sma=indicators.get("sma", "n/a"),
                rsi=indicators.get("rsi", "n/a"),
                relvol=indicators.get("relative_volume", "n/a"),
                research=research_item.get("posture", "n/a"),
                gate=item.get("blocked_at", ""),
            )
        )
    lines.extend(["", "## Proposals (not sent)", ""])
    if not report["proposals"]:
        lines.append("No proposals were generated.")
    else:
        lines.extend(
            [
                "| Symbol | Side | Qty | Price | Stop | Planned risk | Risk % |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in report["proposals"]:
            risk = item["risk"]
            lines.append(
                "| {symbol} | {side} | {qty} | {price} | {stop} | {risk} | {risk_pct:.3%} |".format(
                    symbol=item["symbol"],
                    side=item["side"],
                    qty=item["quantity"],
                    price=item["reference_price"],
                    stop=risk["stop_price"] if risk["stop_price"] is not None else "n/a",
                    risk=risk["planned_risk"],
                    risk_pct=risk["planned_risk_pct"],
                )
            )
    lines.extend(["", "## Rejected signals", ""])
    if not report["rejected_signals"]:
        lines.append("No signals were rejected.")
    else:
        for item in report["rejected_signals"]:
            lines.append(
                f"- **{item['symbol']}** at `{item['stage']}`: "
                + "; ".join(item["reasons"])
            )
    lines.extend(
        [
            "",
            "## Benchmark-ready metrics",
            "",
            f"- Equity: {metrics['equity']:.2f} {report.get('base_currency', 'USD')}",
            f"- Gross exposure: {metrics['gross_exposure_pct']:.2%}",
            f"- Cash: {metrics['cash_pct']:.2%}",
            f"- Daily P&L: {metrics['daily_pnl']:.2f} ({metrics['daily_pnl_pct']:.2%})",
            f"- Drawdown from peak: {metrics['drawdown_pct']:.2%}",
            f"- Risk budget per trade: {metrics['risk_budget_per_trade']:.2f}",
            f"- Signals: {counts['buy_signals']} BUY, {counts['hold_signals']} HOLD, "
            f"{counts['exit_signals']} EXIT",
            f"- Rejections: {counts['research_rejections']} research, "
            f"{counts['risk_rejections']} risk, {counts['data_rejections']} data",
            "",
            "## Limitations",
            "",
        ]
    )
    for item in report["limitations"]:
        lines.append(f"- {item}")
    lines.extend(
        [
            "",
            "Simulated paper research only. No order was sent. Not financial advice.",
        ]
    )
    return "\n".join(lines) + "\n"
