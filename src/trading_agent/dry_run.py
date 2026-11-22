from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .competition import CompetitionAccount
from .config import AgentConfig
from .market_data import MarketSnapshot, SymbolSnapshot
from .models import OrderRequest, Side
from .paper_broker import PaperBroker
from .risk import RiskContext, RiskEngine
from .strategy import MomentumDecision, MomentumParams, SignalAction, evaluate_momentum

MARKET_ID_US = 100
ORDER_TOOL = "sim_trade_input_order"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def size_buy_quantity(equity: float, price: float, config: AgentConfig) -> int:
    """Largest integer share count inside max_order_pct of equity, or 0."""
    if equity <= 0 or price <= 0:
        return 0
    budget = equity * config.max_order_pct
    quantity = int(budget // price)
    while quantity > 0 and quantity * price > budget:
        quantity -= 1
    return quantity


def _order_intent(
    account: CompetitionAccount | None,
    symbol: str,
    side: Side,
    quantity: int,
    price: float,
) -> dict:
    return {
        "sent": False,
        "tool_namespace": "sim_trade_*",
        "tool": ORDER_TOOL,
        "acc_id": account.account_id if account else None,
        "market": MARKET_ID_US,
        "symbol": f"US.{symbol}",
        "order_side": 1 if side is Side.BUY else 2,
        "order_type_codes": {"limit": 1, "market": 3},
        "quantity": str(quantity),
        "reference_price": price,
        "note": (
            "Intent only. Nothing is sent. Re-resolve the account and require explicit "
            "user approval before any future order call."
        ),
    }


def _risk_context_payload(context: RiskContext) -> dict:
    return {
        "equity": round(context.equity, 2),
        "daily_pnl": round(context.daily_pnl, 2),
        "trades_today": context.trades_today,
        "open_positions": sorted(context.positions),
    }


def _proposal(
    decision: MomentumDecision,
    snapshot: SymbolSnapshot,
    side: Side,
    quantity: int,
    account: CompetitionAccount | None,
    *,
    approved: bool,
    reasons: Sequence[str],
    risk_context: RiskContext,
    risk_evaluated: bool,
) -> dict:
    return {
        "type": "proposal",
        "symbol": decision.symbol,
        "side": side.value,
        "quantity": quantity,
        "reference_price": snapshot.last_price,
        "reference_date": snapshot.data_date,
        "signal": decision.action.value,
        "approved_by_risk_engine": approved,
        "risk_evaluated": risk_evaluated,
        "reasons": list(reasons),
        "risk_context": _risk_context_payload(risk_context),
        "order_intent": _order_intent(
            account, decision.symbol, side, quantity, snapshot.last_price
        ),
    }


@dataclass(frozen=True)
class DryRunResult:
    report: dict
    log_entries: tuple[dict, ...]


def run_dry_run(
    config: AgentConfig,
    broker: PaperBroker,
    snapshot: MarketSnapshot,
    *,
    params: MomentumParams | None = None,
    daily_pnl: float = 0.0,
    account: CompetitionAccount | None = None,
    log_path: str | Path | None = None,
) -> DryRunResult:
    """Evaluate the allowlist and emit proposals. No order path is invoked."""
    params = params or MomentumParams(
        fast=config.momentum_fast,
        slow=config.momentum_slow,
        lookback=config.momentum_lookback,
        min_return_pct=config.momentum_min_pct,
        max_extension_pct=config.momentum_max_extension_pct,
        single_day_crash_pct=config.momentum_crash_guard_pct,
        market_kill_switch_pct=config.market_kill_switch_pct,
    )
    params.validate()

    run_id = uuid.uuid4().hex[:12]
    generated_at = _utc_now()
    prices = {symbol: item.last_price for symbol, item in snapshot.symbols.items()}
    equity = broker.mark_to_market(prices)
    context = RiskContext(
        equity=equity,
        positions=broker.positions,
        daily_pnl=daily_pnl,
        trades_today=broker.trades_today(),
    )
    risk = RiskEngine(config)

    daily_loss_kill_switch = equity > 0 and daily_pnl <= -(equity * config.max_daily_loss_pct)
    index_symbol = next((symbol for symbol in ("SPY", "QQQ") if symbol in snapshot.symbols), None)
    index_change = (
        snapshot.symbols[index_symbol].daily_change_pct if index_symbol else None
    )
    market_kill_switch = (
        index_change is not None and index_change <= -config.market_kill_switch_pct
    )

    target_account = (
        {"verified": True, **account.to_dict()}
        if account
        else {
            "verified": False,
            "note": "No account snapshot supplied; no account was selected or assumed.",
        }
    )
    snapshot_meta = {
        "source": snapshot.source,
        "data_date": snapshot.data_date,
        "retrieved_at": snapshot.retrieved_at,
    }
    log_base = {
        "run_id": run_id,
        "logged_at": generated_at,
        "mode": "dry-run",
        "snapshot": snapshot_meta,
    }

    portfolio = {
        "equity": round(equity, 2),
        "cash": round(broker.cash, 2),
        "daily_pnl": round(daily_pnl, 2),
        "daily_pnl_source": "user-supplied; not derived from Moomoo",
        "daily_loss_limit_pct": config.max_daily_loss_pct,
        "daily_loss_kill_switch": daily_loss_kill_switch,
        "market_guard_symbol": index_symbol,
        "market_guard_change_pct": (
            round(index_change, 6) if index_change is not None else None
        ),
        "market_kill_switch_pct": config.market_kill_switch_pct,
        "market_kill_switch": market_kill_switch,
        "equity_source": "cash + positions marked at snapshot last_price",
    }

    evaluations: list[dict] = []
    proposals: list[dict] = []
    log_entries: list[dict] = [
        {**log_base, "type": "run", "target_account": target_account, "portfolio": portfolio}
    ]

    for symbol in sorted(config.allowlist):
        item = snapshot.symbols.get(symbol)
        held = symbol in broker.positions

        if item is None:
            evaluation = {
                "symbol": symbol,
                "held": held,
                "action": SignalAction.HOLD.value,
                "rules": [
                    {
                        "rule": "data_available",
                        "passed": False,
                        "detail": "symbol is missing from the market snapshot",
                    }
                ],
                "metrics": {},
            }
            evaluations.append(evaluation)
            log_entries.append({**log_base, "type": "evaluation", **evaluation})
            continue

        if item.sec_status != "NORMAL":
            evaluation = {
                "symbol": symbol,
                "held": held,
                "action": SignalAction.HOLD.value,
                "rules": [
                    {
                        "rule": "security_status",
                        "passed": False,
                        "detail": f"security status is {item.sec_status}",
                    }
                ],
                "metrics": {"close": item.last_price},
            }
            evaluations.append(evaluation)
            log_entries.append({**log_base, "type": "evaluation", **evaluation})
            continue

        decision = evaluate_momentum(item, held=held, params=params)
        evaluations.append(decision.to_dict())
        log_entries.append({**log_base, "type": "evaluation", **decision.to_dict()})

        if decision.action is SignalAction.HOLD:
            continue

        if decision.action is SignalAction.BUY:
            if market_kill_switch:
                proposal = _proposal(
                    decision,
                    item,
                    Side.BUY,
                    0,
                    account,
                    approved=False,
                    reasons=[
                        f"market kill switch: {index_symbol} {index_change:+.2%} "
                        f"<= -{config.market_kill_switch_pct:.2%}; new buys are blocked"
                    ],
                    risk_context=context,
                    risk_evaluated=False,
                )
            else:
                quantity = size_buy_quantity(equity, item.last_price, config)
                if quantity < 1:
                    proposal = _proposal(
                        decision,
                        item,
                        Side.BUY,
                        0,
                        account,
                        approved=False,
                        reasons=[
                            f"position size rounds to zero at {item.last_price:.2f} "
                            f"within the {config.max_order_pct:.1%} order budget"
                        ],
                        risk_context=context,
                        risk_evaluated=False,
                    )
                else:
                    order = OrderRequest(
                        symbol=symbol,
                        side=Side.BUY,
                        quantity=quantity,
                        reason="momentum entry rules passed",
                    )
                    risk_decision = risk.evaluate(order, context, item.last_price)
                    proposal = _proposal(
                        decision,
                        item,
                        Side.BUY,
                        quantity,
                        account,
                        approved=risk_decision.approved,
                        reasons=risk_decision.reasons,
                        risk_context=context,
                        risk_evaluated=True,
                    )
        else:
            position = broker.positions[symbol]
            order = OrderRequest(
                symbol=symbol,
                side=Side.SELL,
                quantity=position.quantity,
                reason="momentum exit rules triggered",
            )
            risk_decision = risk.evaluate(order, context, item.last_price)
            proposal = _proposal(
                decision,
                item,
                Side.SELL,
                position.quantity,
                account,
                approved=risk_decision.approved,
                reasons=risk_decision.reasons,
                risk_context=context,
                risk_evaluated=True,
            )

        proposals.append(proposal)
        log_entries.append({**log_base, "type": "proposal", **proposal})

    summary = {
        "symbols_evaluated": len(evaluations),
        "buy_signals": sum(1 for item in evaluations if item["action"] == "BUY"),
        "sell_signals": sum(1 for item in evaluations if item["action"] == "SELL"),
        "holds": sum(1 for item in evaluations if item["action"] == "HOLD"),
        "proposals": len(proposals),
        "approved": sum(1 for item in proposals if item["approved_by_risk_engine"]),
        "rejected": sum(1 for item in proposals if not item["approved_by_risk_engine"]),
    }

    report = {
        "mode": "dry-run",
        "dry_run": True,
        "executed": False,
        "orders_sent": 0,
        "run_id": run_id,
        "generated_at": generated_at,
        "snapshot": snapshot_meta,
        "target_account": target_account,
        "portfolio": portfolio,
        "summary": summary,
        "evaluations": evaluations,
        "proposals": proposals,
        "sizing": (
            "Each buy proposal is sized and risk-checked independently at "
            f"max_order_pct={config.max_order_pct:.1%}; this is not a portfolio allocation."
        ),
    }

    if log_path is not None:
        write_decision_log(log_path, log_entries)

    return DryRunResult(report=report, log_entries=tuple(log_entries))


def write_decision_log(path: str | Path, entries: Sequence[Mapping[str, object]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
