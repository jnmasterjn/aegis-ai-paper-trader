from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "agent.toml"


@dataclass(frozen=True)
class AgentConfig:
    mode: str
    base_currency: str
    starting_cash: float
    allowlist: frozenset[str]
    max_open_positions: int
    max_position_pct: float
    max_order_pct: float
    max_daily_loss_pct: float
    max_trades_per_day: int
    commission_per_order: float
    slippage_bps: float
    momentum_fast: int = 20
    momentum_slow: int = 50
    momentum_lookback: int = 20
    momentum_min_pct: float = 0.02
    momentum_max_extension_pct: float = 0.05
    momentum_crash_guard_pct: float = 0.06
    market_kill_switch_pct: float = 0.04

    def __post_init__(self) -> None:
        self.validate()

    @classmethod
    def load(cls, path: str | Path = DEFAULT_CONFIG_PATH) -> AgentConfig:
        with Path(path).open("rb") as handle:
            raw = tomllib.load(handle)
        section = raw["agent"]
        momentum = raw.get("momentum", {})
        return cls(
            mode=str(section["mode"]),
            base_currency=str(section.get("base_currency", "USD")),
            starting_cash=float(section["starting_cash"]),
            allowlist=frozenset(str(symbol).upper() for symbol in section["allowlist"]),
            max_open_positions=int(section["max_open_positions"]),
            max_position_pct=float(section["max_position_pct"]),
            max_order_pct=float(section["max_order_pct"]),
            max_daily_loss_pct=float(section["max_daily_loss_pct"]),
            max_trades_per_day=int(section["max_trades_per_day"]),
            commission_per_order=float(section.get("commission_per_order", 0.0)),
            slippage_bps=float(section.get("slippage_bps", 0.0)),
            momentum_fast=int(momentum.get("fast_window", 20)),
            momentum_slow=int(momentum.get("slow_window", 50)),
            momentum_lookback=int(momentum.get("lookback", 20)),
            momentum_min_pct=float(momentum.get("min_return_pct", 0.02)),
            momentum_max_extension_pct=float(momentum.get("max_extension_pct", 0.05)),
            momentum_crash_guard_pct=float(momentum.get("single_day_crash_pct", 0.06)),
            market_kill_switch_pct=float(momentum.get("market_kill_switch_pct", 0.04)),
        )

    def validate(self) -> None:
        if self.mode != "paper":
            raise ValueError("Only paper mode is supported; live trading is intentionally disabled")
        if self.starting_cash <= 0:
            raise ValueError("starting_cash must be positive")
        if not self.allowlist:
            raise ValueError("allowlist must not be empty")
        if self.max_open_positions <= 0:
            raise ValueError("max_open_positions must be positive")
        if not 0 < self.max_position_pct <= 1:
            raise ValueError("max_position_pct must be between 0 and 1")
        if not 0 < self.max_order_pct <= self.max_position_pct:
            raise ValueError("max_order_pct must be positive and no larger than max_position_pct")
        if not 0 < self.max_daily_loss_pct <= 1:
            raise ValueError("max_daily_loss_pct must be between 0 and 1")
        if self.max_trades_per_day < 0:
            raise ValueError("max_trades_per_day must be zero or positive")
        if self.commission_per_order < 0:
            raise ValueError("commission_per_order must be zero or positive")
        if self.slippage_bps < 0:
            raise ValueError("slippage_bps must be zero or positive")
        if not 0 < self.momentum_fast < self.momentum_slow:
            raise ValueError("momentum_fast must be positive and shorter than momentum_slow")
        if self.momentum_lookback < 1:
            raise ValueError("momentum_lookback must be positive")
        if not 0 <= self.momentum_min_pct <= 1:
            raise ValueError("momentum_min_pct must be between 0 and 1")
        if not 0 <= self.momentum_max_extension_pct <= 1:
            raise ValueError("momentum_max_extension_pct must be between 0 and 1")
        if not 0 < self.momentum_crash_guard_pct <= 1:
            raise ValueError("momentum_crash_guard_pct must be between 0 and 1")
        if not 0 < self.market_kill_switch_pct <= 1:
            raise ValueError("market_kill_switch_pct must be between 0 and 1")
