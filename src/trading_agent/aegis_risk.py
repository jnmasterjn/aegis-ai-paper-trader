from __future__ import annotations

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .models import Position


class AegisRiskError(ValueError):
    """Raised when AEGIS risk inputs or limits are malformed."""


@dataclass(frozen=True)
class AegisLimits:
    max_positions: int = 3
    max_position_pct: float = 0.10
    max_gross_exposure_pct: float = 0.30
    risk_budget_pct: float = 0.005
    atr_stop_multiple: float = 2.0
    daily_loss_pct: float = 0.01
    drawdown_pct: float = 0.03
    max_trades_per_day: int = 5

    def __post_init__(self) -> None:
        if self.max_positions <= 0:
            raise AegisRiskError("max_positions must be positive")
        if not 0 < self.max_position_pct <= 1:
            raise AegisRiskError("max_position_pct must be between 0 and 1")
        if not 0 < self.max_gross_exposure_pct <= 1:
            raise AegisRiskError("max_gross_exposure_pct must be between 0 and 1")
        if self.max_position_pct > self.max_gross_exposure_pct:
            raise AegisRiskError(
                "max_position_pct cannot exceed max_gross_exposure_pct"
            )
        if not 0 < self.risk_budget_pct <= 1:
            raise AegisRiskError("risk_budget_pct must be between 0 and 1")
        if self.atr_stop_multiple <= 0:
            raise AegisRiskError("atr_stop_multiple must be positive")
        if not 0 < self.daily_loss_pct <= 1:
            raise AegisRiskError("daily_loss_pct must be between 0 and 1")
        if not 0 < self.drawdown_pct <= 1:
            raise AegisRiskError("drawdown_pct must be between 0 and 1")
        if self.max_trades_per_day < 0:
            raise AegisRiskError("max_trades_per_day must be zero or positive")

    @classmethod
    def load(cls, path: str | Path) -> AegisLimits:
        target = Path(path)
        if not target.exists():
            return cls()
        with target.open("rb") as handle:
            raw = tomllib.load(handle)
        section = raw.get("aegis", {})
        if not isinstance(section, Mapping):
            raise AegisRiskError("config [aegis] section must be a table")
        return cls(
            max_positions=int(section.get("max_positions", 3)),
            max_position_pct=float(section.get("max_position_pct", 0.10)),
            max_gross_exposure_pct=float(
                section.get("max_gross_exposure_pct", 0.30)
            ),
            risk_budget_pct=float(section.get("risk_budget_pct", 0.005)),
            atr_stop_multiple=float(section.get("atr_stop_multiple", 2.0)),
            daily_loss_pct=float(section.get("daily_loss_pct", 0.01)),
            drawdown_pct=float(section.get("drawdown_pct", 0.03)),
            max_trades_per_day=int(section.get("max_trades_per_day", 5)),
        )


@dataclass(frozen=True)
class AegisRiskDecision:
    approved: bool
    quantity: int
    reasons: tuple[str, ...]
    stop_price: float | None
    risk_per_share: float | None
    planned_risk: float
    planned_risk_pct: float
    position_value: float
    projected_gross_exposure_pct: float
    risk_off: bool
    reduce_only: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "approved": self.approved,
            "quantity": self.quantity,
            "reasons": list(self.reasons),
            "stop_price": (
                None if self.stop_price is None else round(self.stop_price, 4)
            ),
            "risk_per_share": (
                None if self.risk_per_share is None else round(self.risk_per_share, 4)
            ),
            "planned_risk": round(self.planned_risk, 2),
            "planned_risk_pct": round(self.planned_risk_pct, 6),
            "position_value": round(self.position_value, 2),
            "projected_gross_exposure_pct": round(
                self.projected_gross_exposure_pct, 6
            ),
            "risk_off": self.risk_off,
            "reduce_only": self.reduce_only,
        }


class AegisRiskEngine:
    """Deterministic pre-trade limits for the long-only AEGIS book."""

    def __init__(self, limits: AegisLimits | None = None) -> None:
        self.limits = limits or AegisLimits()

    def _marked_positions(
        self, positions: Mapping[str, Position], prices: Mapping[str, float]
    ) -> tuple[float, list[str]]:
        gross = 0.0
        missing: list[str] = []
        for symbol, position in positions.items():
            price = prices.get(symbol)
            if price is None or price <= 0:
                missing.append(symbol)
                continue
            gross += position.quantity * price
        return gross, missing

    def evaluate_entry(
        self,
        symbol: str,
        price: float,
        atr: float,
        *,
        equity: float,
        cash: float,
        positions: Mapping[str, Position],
        prices: Mapping[str, float],
        daily_pnl: float,
        peak_equity: float,
        trades_today: int = 0,
    ) -> AegisRiskDecision:
        reasons: list[str] = []
        symbol = symbol.upper()
        if equity <= 0:
            raise AegisRiskError("equity must be positive")
        if price <= 0:
            raise AegisRiskError("price must be positive")
        if atr <= 0:
            raise AegisRiskError("ATR must be positive")
        if cash < 0:
            raise AegisRiskError("cash cannot be negative")
        if peak_equity <= 0:
            raise AegisRiskError("peak_equity must be positive")
        if trades_today < 0:
            raise AegisRiskError("trades_today cannot be negative")

        max_position_value = self.limits.max_position_pct * equity
        max_gross = self.limits.max_gross_exposure_pct * equity
        risk_amount = self.limits.risk_budget_pct * equity
        risk_per_share = atr * self.limits.atr_stop_multiple
        stop_price = price - risk_per_share
        gross, missing_marks = self._marked_positions(positions, prices)

        daily_loss_breached = daily_pnl <= -self.limits.daily_loss_pct * equity
        drawdown_breached = equity <= peak_equity * (1.0 - self.limits.drawdown_pct)
        risk_off = drawdown_breached
        reduce_only = daily_loss_breached or drawdown_breached
        if daily_loss_breached:
            reasons.append(
                f"daily loss {daily_pnl:.2f} reached the "
                f"{self.limits.daily_loss_pct:.1%} new-buy block"
            )
        if drawdown_breached:
            reasons.append(
                f"drawdown from peak {peak_equity:.2f} reached the "
                f"{self.limits.drawdown_pct:.1%} reduce-only response"
            )
        if missing_marks:
            reasons.append(
                "cannot verify gross exposure; missing marks for "
                + ", ".join(sorted(missing_marks))
            )
        if gross > max_gross + 1e-9:
            reasons.append(
                f"current gross exposure {gross:.2f} exceeds the "
                f"{self.limits.max_gross_exposure_pct:.1%} cap"
            )
        if symbol in positions:
            reasons.append(f"{symbol} is already held; one long position per symbol")
        if len(positions) >= self.limits.max_positions:
            reasons.append(
                f"maximum {self.limits.max_positions} open positions reached"
            )
        if (
            self.limits.max_trades_per_day > 0
            and trades_today >= self.limits.max_trades_per_day
        ):
            reasons.append(
                f"trade cap reached ({trades_today}/{self.limits.max_trades_per_day})"
            )
        if stop_price <= 0:
            reasons.append("ATR stop would be zero or negative")

        qty_by_risk = max(0, math.floor(risk_amount / risk_per_share))
        qty_by_position = max(0, math.floor(max_position_value / price))
        remaining_gross = max(0.0, max_gross - gross)
        qty_by_gross = max(0, math.floor(remaining_gross / price))
        qty_by_cash = max(0, math.floor(cash / price))
        quantity = min(qty_by_risk, qty_by_position, qty_by_gross, qty_by_cash)
        if quantity < 1 and not reasons:
            reasons.append(
                "size rounds to zero under the risk, position, gross or cash cap"
            )

        planned_risk = quantity * risk_per_share
        position_value = quantity * price
        projected_gross = (gross + position_value) / equity
        if quantity > 0:
            if planned_risk > risk_amount + 1e-9:
                reasons.append("planned risk exceeds the per-trade risk budget")
            if position_value > max_position_value + 1e-9:
                reasons.append("position value exceeds the per-symbol cap")
            if projected_gross > self.limits.max_gross_exposure_pct + 1e-9:
                reasons.append("projected gross exposure exceeds the gross cap")
            if position_value > cash + 1e-9:
                reasons.append("insufficient cash")
        approved = not reasons
        return AegisRiskDecision(
            approved=approved,
            quantity=quantity,
            reasons=tuple(reasons),
            stop_price=stop_price if stop_price > 0 else None,
            risk_per_share=risk_per_share,
            planned_risk=planned_risk,
            planned_risk_pct=planned_risk / equity,
            position_value=position_value,
            projected_gross_exposure_pct=projected_gross,
            risk_off=risk_off,
            reduce_only=reduce_only,
        )

    def evaluate_exit(
        self, symbol: str, quantity: int, *, positions: Mapping[str, Position]
    ) -> AegisRiskDecision:
        symbol = symbol.upper()
        held = positions.get(symbol)
        reasons: list[str] = []
        if quantity <= 0:
            reasons.append("exit quantity must be positive")
        if held is None:
            reasons.append(f"{symbol} is not held")
        elif quantity > held.quantity:
            reasons.append(
                f"cannot exit {quantity} shares; only {held.quantity} held"
            )
        return AegisRiskDecision(
            approved=not reasons,
            quantity=quantity,
            reasons=tuple(reasons),
            stop_price=None,
            risk_per_share=None,
            planned_risk=0.0,
            planned_risk_pct=0.0,
            position_value=0.0,
            projected_gross_exposure_pct=0.0,
            risk_off=False,
            reduce_only=False,
        )
