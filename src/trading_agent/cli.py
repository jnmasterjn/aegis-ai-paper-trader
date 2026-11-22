from __future__ import annotations

import argparse
import json
from pathlib import Path

from .aegis_risk import AegisLimits
from .aegis_run import (
    load_report_metadata,
    render_aegis_markdown,
    run_aegis_dry_run,
)
from .competition import (
    CompetitionAccountError,
    load_account_snapshot,
    resolve_competition_account,
    verify_initial_account_state,
)
from .config import DEFAULT_CONFIG_PATH, PROJECT_ROOT, AgentConfig
from .dry_run import run_dry_run
from .market_data import load_snapshot
from .models import OrderRequest, Quote, Side
from .paper_broker import PaperBroker, fill_to_dict
from .research import (
    assess_research_brief,
    load_research_brief,
    write_research_log,
)
from .risk import RiskContext, RiskEngine
from .risk_report import build_risk_report, render_markdown
from .verification import load_verification

DEFAULT_STATE_PATH = PROJECT_ROOT / "data" / "paper_state.json"
DEFAULT_LOG_PATH = PROJECT_ROOT / "data" / "decision_log.jsonl"
DEFAULT_AEGIS_LOG_PATH = PROJECT_ROOT / "data" / "aegis_signal_log.jsonl"


def _print(payload: dict) -> None:
    print(json.dumps(payload, indent=2))


def _context(broker: PaperBroker, daily_pnl: float) -> RiskContext:
    return RiskContext(
        equity=broker.mark_to_market(),
        positions=broker.positions,
        daily_pnl=daily_pnl,
        trades_today=broker.trades_today(),
    )


def _proposal_payload(
    order: OrderRequest,
    price: float,
    context: RiskContext,
    approved: bool,
    reasons: tuple[str, ...],
) -> dict:
    return {
        "symbol": order.symbol,
        "side": order.side.value,
        "quantity": order.quantity,
        "reference_price": price,
        "approved": approved,
        "reasons": list(reasons),
        "context": {
            "equity": round(context.equity, 2),
            "daily_pnl": round(context.daily_pnl, 2),
            "trades_today": context.trades_today,
            "open_positions": sorted(context.positions),
        },
    }


def cmd_status(args: argparse.Namespace) -> int:
    config = AgentConfig.load(args.config)
    broker = PaperBroker.load(config, Path(args.state))
    _print(
        {
            "mode": config.mode,
            "state_path": str(Path(args.state)),
            "cash": round(broker.cash, 2),
            "equity_at_cost": round(broker.mark_to_market(), 2),
            "realized_pnl": round(broker.realized_pnl, 2),
            "trades_today": broker.trades_today(),
            "positions": {
                symbol: {
                    "quantity": position.quantity,
                    "avg_cost": round(position.avg_cost, 4),
                }
                for symbol, position in sorted(broker.positions.items())
            },
            "fills": len(broker.fills),
            "limits": {
                "max_open_positions": config.max_open_positions,
                "max_position_pct": config.max_position_pct,
                "max_order_pct": config.max_order_pct,
                "max_daily_loss_pct": config.max_daily_loss_pct,
                "max_trades_per_day": config.max_trades_per_day,
            },
        }
    )
    return 0


def cmd_risk_check(args: argparse.Namespace) -> int:
    config = AgentConfig.load(args.config)
    broker = PaperBroker.load(config, Path(args.state))
    order = OrderRequest(
        symbol=args.symbol,
        side=Side(args.side),
        quantity=args.quantity,
        reason=args.reason,
    )
    quote = Quote(symbol=order.symbol, price=args.price)
    context = _context(broker, args.daily_pnl)
    decision = RiskEngine(config).evaluate(order, context, quote.price)
    _print(_proposal_payload(order, quote.price, context, decision.approved, decision.reasons))
    return 0 if decision.approved else 2


def cmd_paper_order(args: argparse.Namespace) -> int:
    if not args.confirm_paper:
        _print(
            {
                "error": "paper order refused: explicit approval is required",
                "hint": "Review risk-check output, then re-run with --confirm-paper.",
            }
        )
        return 3

    config = AgentConfig.load(args.config)
    broker = PaperBroker.load(config, Path(args.state))
    order = OrderRequest(
        symbol=args.symbol,
        side=Side(args.side),
        quantity=args.quantity,
        reason=args.reason,
    )
    quote = Quote(symbol=order.symbol, price=args.price)
    context = _context(broker, args.daily_pnl)
    decision = RiskEngine(config).evaluate(order, context, quote.price)
    if not decision.approved:
        _print(
            _proposal_payload(
                order, quote.price, context, decision.approved, decision.reasons
            )
            | {"executed": False}
        )
        return 2

    fill = broker.execute(order, quote, decision)
    broker.save(Path(args.state))
    _print(
        {
            "executed": True,
            "fill": fill_to_dict(fill),
            "cash": round(broker.cash, 2),
            "state_path": str(Path(args.state)),
        }
    )
    return 0


def cmd_accounts(args: argparse.Namespace) -> int:
    try:
        snapshot = load_account_snapshot(args.accounts)
        account = resolve_competition_account(snapshot.accounts)
    except CompetitionAccountError as exc:
        _print({"resolved": False, "error": str(exc)})
        return 2

    payload: dict[str, object] = {
        "resolved": True,
        "source": snapshot.source,
        "retrieved_at": snapshot.retrieved_at,
        "competition_account": account.to_dict(),
        "future_order_target": account.target_fields(),
        "initial_state": None,
    }
    if snapshot.cash_info is not None and snapshot.positions is not None:
        payload["initial_state"] = verify_initial_account_state(
            account, snapshot.cash_info, snapshot.positions
        ).to_dict()
    _print(payload)
    return 0


def cmd_dry_run(args: argparse.Namespace) -> int:
    config = AgentConfig.load(args.config)
    broker = PaperBroker.load(config, Path(args.state))
    snapshot = load_snapshot(args.snapshot)

    account = None
    if args.accounts:
        try:
            account_snapshot = load_account_snapshot(args.accounts)
            account = resolve_competition_account(account_snapshot.accounts)
        except CompetitionAccountError as exc:
            _print({"mode": "dry-run", "executed": False, "error": str(exc)})
            return 2

    result = run_dry_run(
        config,
        broker,
        snapshot,
        daily_pnl=args.daily_pnl,
        account=account,
        log_path=args.log,
    )
    _print(result.report)
    return 0


def cmd_research_check(args: argparse.Namespace) -> int:
    config = AgentConfig.load(args.config)
    assessment = assess_research_brief(
        load_research_brief(args.brief), config.allowlist
    )
    if args.log:
        write_research_log(args.log, [assessment.to_log_entry(args.brief)])
    _print(assessment.to_dict())
    return 0


def cmd_aegis_dry_run(args: argparse.Namespace) -> int:
    config = AgentConfig.load(args.config)
    limits = AegisLimits.load(args.config)
    broker = PaperBroker.load(config, Path(args.state))
    snapshot = load_snapshot(args.snapshot)
    brief = load_research_brief(args.brief)
    verification = load_verification(args.verification)
    metadata = load_report_metadata(args.report) if args.report else None
    result = run_aegis_dry_run(
        config,
        limits,
        broker,
        snapshot,
        brief,
        verification,
        report_metadata=metadata,
        daily_pnl=args.daily_pnl,
        peak_equity=args.peak_equity,
        as_of=args.as_of,
        log_path=args.log,
    )
    text = (
        render_aegis_markdown(result.report)
        if args.format == "markdown"
        else json.dumps(result.report, indent=2)
    )
    if args.output:
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def cmd_risk_report(args: argparse.Namespace) -> int:
    config = AgentConfig.load(args.config)
    broker = PaperBroker.load(config, Path(args.state))
    snapshot = load_snapshot(args.snapshot) if args.snapshot else None
    report = build_risk_report(
        config,
        broker,
        snapshot=snapshot,
        daily_pnl=args.daily_pnl,
        peak_equity=args.peak_equity,
        decision_log_path=args.log,
        as_of=args.as_of,
        max_rejected=args.max_rejected,
    )
    text = (
        render_markdown(report)
        if args.format == "markdown"
        else json.dumps(report, indent=2)
    )
    if args.output:
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["overall_status"] != "BREACH" else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trading-agent",
        description="Paper-only US equity trading agent",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--state", default=str(DEFAULT_STATE_PATH))
    subparsers = parser.add_subparsers(dest="command", required=True)

    status = subparsers.add_parser("status", help="show the paper account and limits")
    status.set_defaults(func=cmd_status)

    accounts = subparsers.add_parser(
        "accounts", help="resolve the competition paper account from an MCP snapshot"
    )
    accounts.add_argument(
        "--accounts",
        required=True,
        help="JSON snapshot containing sim_trade_account_list output and metadata",
    )
    accounts.set_defaults(func=cmd_accounts)

    dry_run = subparsers.add_parser(
        "dry-run", help="generate momentum proposals without sending any order"
    )
    dry_run.add_argument(
        "--snapshot", required=True, help="timestamped market snapshot JSON"
    )
    dry_run.add_argument(
        "--accounts",
        default=None,
        help="optional account snapshot; when given, proposals target the verified account",
    )
    dry_run.add_argument("--daily-pnl", dest="daily_pnl", type=float, default=0.0)
    dry_run.add_argument("--log", default=str(DEFAULT_LOG_PATH))
    dry_run.set_defaults(func=cmd_dry_run)

    research_check = subparsers.add_parser(
        "research-check", help="validate a sourced, advisory-only research brief"
    )
    research_check.add_argument(
        "--brief", required=True, help="research brief JSON produced by the research agent"
    )
    research_check.add_argument(
        "--log", default=None, help="optional JSONL path for research assessments"
    )
    research_check.set_defaults(func=cmd_research_check)

    aegis = subparsers.add_parser(
        "aegis-dry-run",
        help="validate research, verify catalysts, and run the AEGIS v1.1 dry run",
    )
    aegis.add_argument(
        "--snapshot", required=True, help="timestamped market snapshot JSON"
    )
    aegis.add_argument(
        "--brief", required=True, help="schema-v1 research brief JSON"
    )
    aegis.add_argument(
        "--verification",
        required=True,
        help="independent verification registry JSON",
    )
    aegis.add_argument(
        "--report",
        default=None,
        help="optional cloud research report Markdown used to check brief provenance",
    )
    aegis.add_argument("--daily-pnl", dest="daily_pnl", type=float, default=None)
    aegis.add_argument(
        "--peak-equity", dest="peak_equity", type=float, default=None
    )
    aegis.add_argument("--as-of", default=None, help="ISO timestamp for reproducibility")
    aegis.add_argument("--log", default=str(DEFAULT_AEGIS_LOG_PATH))
    aegis.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="output format",
    )
    aegis.add_argument("--output", default=None, help="optional output file path")
    aegis.set_defaults(func=cmd_aegis_dry_run)

    report = subparsers.add_parser(
        "risk-report", help="write a read-only paper-account risk audit"
    )
    report.add_argument(
        "--snapshot", default=None, help="optional timestamped market snapshot JSON"
    )
    report.add_argument(
        "--daily-pnl",
        dest="daily_pnl",
        type=float,
        default=None,
        help="user-supplied daily P&L; defaults to realized paper P&L for the report date",
    )
    report.add_argument(
        "--peak-equity",
        dest="peak_equity",
        type=float,
        default=None,
        help="optional historical peak equity for drawdown",
    )
    report.add_argument(
        "--log", default=str(DEFAULT_LOG_PATH), help="decision log JSONL to audit"
    )
    report.add_argument("--as-of", default=None, help="ISO timestamp for a reproducible report")
    report.add_argument("--max-rejected", type=int, default=20)
    report.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="output format",
    )
    report.add_argument("--output", default=None, help="optional output file path")
    report.set_defaults(func=cmd_risk_report)

    risk_check = subparsers.add_parser("risk-check", help="evaluate a proposal without trading")
    _add_order_args(risk_check)
    risk_check.set_defaults(func=cmd_risk_check)

    paper_order = subparsers.add_parser(
        "paper-order", help="record a simulated fill after explicit approval"
    )
    _add_order_args(paper_order)
    paper_order.add_argument(
        "--confirm-paper",
        action="store_true",
        help="required user gate; confirms this is a simulated fill",
    )
    paper_order.set_defaults(func=cmd_paper_order)

    return parser


def _add_order_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--symbol", required=True, type=str.upper)
    parser.add_argument(
        "--side",
        required=True,
        choices=[side.value for side in Side],
        type=str.upper,
    )
    parser.add_argument("--quantity", "--qty", dest="quantity", required=True, type=int)
    parser.add_argument("--price", required=True, type=float)
    parser.add_argument("--daily-pnl", dest="daily_pnl", type=float, default=0.0)
    parser.add_argument("--reason", default="")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, KeyError) as exc:
        _print({"error": str(exc)})
        return 1
