from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from .config import AgentConfig
from .models import Fill, OrderRequest, Position, Quote, RiskDecision, Side


def fill_to_dict(fill: Fill) -> dict:
    return {
        "symbol": fill.symbol,
        "side": fill.side.value,
        "quantity": fill.quantity,
        "price": fill.price,
        "commission": fill.commission,
        "realized_pnl": fill.realized_pnl,
        "executed_at": fill.executed_at,
    }


class PaperBroker:
    """Local fill simulator. No brokerage connection exists in this class."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        self.cash = config.starting_cash
        self.positions: dict[str, Position] = {}
        self.fills: list[Fill] = []
        self.realized_pnl = 0.0

    def mark_to_market(self, prices: Mapping[str, float] | None = None) -> float:
        prices = prices or {}
        holdings = sum(
            position.quantity * prices.get(symbol, position.avg_cost)
            for symbol, position in self.positions.items()
        )
        return self.cash + holdings

    def trades_today(self) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        return sum(1 for fill in self.fills if fill.executed_at.startswith(today))

    def execute(self, order: OrderRequest, quote: Quote, decision: RiskDecision) -> Fill:
        if not decision.approved:
            raise PermissionError("risk engine rejected the order: " + "; ".join(decision.reasons))
        if order.symbol != quote.symbol:
            raise ValueError("quote symbol does not match order symbol")
        if order.quantity <= 0:
            raise ValueError("quantity must be positive")
        if not quote.price > 0:
            raise ValueError("quote price must be positive")

        slippage = self.config.slippage_bps / 10_000
        fill_price = (
            quote.price * (1 + slippage)
            if order.side is Side.BUY
            else quote.price * (1 - slippage)
        )
        gross = fill_price * order.quantity
        commission = self.config.commission_per_order
        realized = 0.0

        if order.side is Side.BUY:
            total_cost = gross + commission
            if total_cost > self.cash + 1e-9:
                raise PermissionError("insufficient paper cash for this order")
            self.cash -= total_cost
            position = self.positions.get(order.symbol)
            if position is None:
                self.positions[order.symbol] = Position(
                    symbol=order.symbol,
                    quantity=order.quantity,
                    avg_cost=total_cost / order.quantity,
                )
            else:
                total_quantity = position.quantity + order.quantity
                position.avg_cost = (
                    position.avg_cost * position.quantity + total_cost
                ) / total_quantity
                position.quantity = total_quantity
        else:
            position = self.positions.get(order.symbol)
            if position is None or position.quantity < order.quantity:
                raise PermissionError("cannot sell more than the paper position")
            self.cash += gross - commission
            realized = (fill_price - position.avg_cost) * order.quantity - commission
            self.realized_pnl += realized
            position.quantity -= order.quantity
            if position.quantity == 0:
                del self.positions[order.symbol]

        fill = Fill(
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            price=round(fill_price, 4),
            commission=commission,
            realized_pnl=round(realized, 4),
            executed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        self.fills.append(fill)
        return fill

    def to_dict(self) -> dict:
        return {
            "cash": round(self.cash, 4),
            "realized_pnl": round(self.realized_pnl, 4),
            "positions": {
                symbol: {
                    "symbol": position.symbol,
                    "quantity": position.quantity,
                    "avg_cost": round(position.avg_cost, 6),
                }
                for symbol, position in sorted(self.positions.items())
            },
            "fills": [fill_to_dict(fill) for fill in self.fills],
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, config: AgentConfig, path: Path) -> PaperBroker:
        broker = cls(config)
        if not path.exists():
            return broker

        raw = json.loads(path.read_text(encoding="utf-8"))
        broker.cash = float(raw["cash"])
        broker.realized_pnl = float(raw.get("realized_pnl", 0.0))
        broker.positions = {
            symbol: Position(
                symbol=item["symbol"],
                quantity=int(item["quantity"]),
                avg_cost=float(item["avg_cost"]),
            )
            for symbol, item in raw.get("positions", {}).items()
        }
        broker.fills = [
            Fill(
                symbol=item["symbol"],
                side=Side(item["side"]),
                quantity=int(item["quantity"]),
                price=float(item["price"]),
                commission=float(item["commission"]),
                realized_pnl=float(item["realized_pnl"]),
                executed_at=item["executed_at"],
            )
            for item in raw.get("fills", [])
        ]
        return broker
