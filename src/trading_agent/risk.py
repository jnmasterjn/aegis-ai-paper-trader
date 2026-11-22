from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from .config import AgentConfig
from .models import OrderRequest, Position, RiskDecision, Side


@dataclass(frozen=True)
class RiskContext:
    equity: float
    positions: Mapping[str, Position]
    daily_pnl: float = 0.0
    trades_today: int = 0


class RiskEngine:
    """Deterministic pre-trade vetoes. The agent cannot bypass these checks."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config

    def evaluate(
        self,
        order: OrderRequest,
        context: RiskContext,
        reference_price: float,
    ) -> RiskDecision:
        reasons: list[str] = []

        if order.quantity <= 0:
            reasons.append("quantity must be positive")
        if not math.isfinite(reference_price) or reference_price <= 0:
            reasons.append("reference price must be finite and positive")
        if reasons:
            return RiskDecision(False, tuple(reasons))

        position = context.positions.get(order.symbol)
        held = position.quantity if position else 0

        if order.side is Side.SELL:
            if held < order.quantity:
                reasons.append("sell quantity exceeds the paper position (no shorting)")
            return RiskDecision(not reasons, tuple(reasons))

        if order.symbol not in self.config.allowlist:
            reasons.append(f"{order.symbol} is not in the allowlist")

        if context.equity <= 0:
            reasons.append("account equity must be positive")
        else:
            if context.trades_today >= self.config.max_trades_per_day:
                reasons.append("daily trade cap reached")
            if context.daily_pnl <= -(context.equity * self.config.max_daily_loss_pct):
                reasons.append("daily loss limit reached; new buys are blocked")

            notional = reference_price * order.quantity
            if notional > context.equity * self.config.max_order_pct:
                reasons.append(
                    f"order notional exceeds {self.config.max_order_pct:.0%} of equity"
                )

            projected = (held + order.quantity) * reference_price
            if projected > context.equity * self.config.max_position_pct:
                reasons.append(
                    f"projected position exceeds {self.config.max_position_pct:.0%} of equity"
                )

            if held == 0 and len(context.positions) >= self.config.max_open_positions:
                reasons.append("maximum number of open positions reached")

        return RiskDecision(not reasons, tuple(reasons))
