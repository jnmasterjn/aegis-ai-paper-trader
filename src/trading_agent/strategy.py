from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from .market_data import SymbolSnapshot


class Trend(str, Enum):
    LONG = "LONG"
    FLAT = "FLAT"


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


def sma(values: Sequence[float], window: int) -> float:
    if window <= 0:
        raise ValueError("window must be positive")
    if len(values) < window:
        raise ValueError("not enough values for the requested window")
    return sum(values[-window:]) / window


def trend_signal(closes: Sequence[float], fast: int = 20, slow: int = 50) -> Trend:
    if fast >= slow:
        raise ValueError("fast window must be shorter than slow window")
    fast_sma = sma(closes, fast)
    slow_sma = sma(closes, slow)
    if fast_sma > slow_sma and closes[-1] > fast_sma:
        return Trend.LONG
    return Trend.FLAT


@dataclass(frozen=True)
class MomentumParams:
    fast: int = 20
    slow: int = 50
    lookback: int = 20
    min_return_pct: float = 0.02
    max_extension_pct: float = 0.05
    single_day_crash_pct: float = 0.06
    market_kill_switch_pct: float = 0.04

    def validate(self) -> None:
        if not 0 < self.fast < self.slow:
            raise ValueError("fast must be positive and shorter than slow")
        if self.lookback < 1:
            raise ValueError("lookback must be positive")
        if not 0 <= self.min_return_pct <= 1:
            raise ValueError("min_return_pct must be between 0 and 1")
        if not 0 <= self.max_extension_pct <= 1:
            raise ValueError("max_extension_pct must be between 0 and 1")
        if not 0 < self.single_day_crash_pct <= 1:
            raise ValueError("single_day_crash_pct must be between 0 and 1")
        if not 0 < self.market_kill_switch_pct <= 1:
            raise ValueError("market_kill_switch_pct must be between 0 and 1")


@dataclass(frozen=True)
class RuleResult:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {"rule": self.name, "passed": self.passed, "detail": self.detail}


@dataclass(frozen=True)
class MomentumDecision:
    symbol: str
    action: SignalAction
    held: bool
    rules: tuple[RuleResult, ...]
    metrics: Mapping[str, float]

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(
            f"{rule.name}: {'pass' if rule.passed else 'fail'} - {rule.detail}"
            for rule in self.rules
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "held": self.held,
            "action": self.action.value,
            "rules": [rule.to_dict() for rule in self.rules],
            "metrics": {key: round(value, 6) for key, value in self.metrics.items()},
        }


def evaluate_momentum(
    snapshot: SymbolSnapshot,
    *,
    held: bool,
    params: MomentumParams | None = None,
) -> MomentumDecision:
    """Apply the deterministic momentum rules to one symbol.

    Entry (only when flat). All four rules must pass:
      1. trend: close > SMA(fast) > SMA(slow)
      2. momentum: lookback return >= min_return_pct
      3. extension: close <= SMA(fast) * (1 + max_extension_pct), i.e. no chasing
      4. crash guard: latest daily change > -single_day_crash_pct

    Exit (only when held). Any failing rule proposes a full exit:
      1. trend exit: close >= SMA(slow)
      2. momentum exit: lookback return > 0
      3. crash exit: latest daily change > -single_day_crash_pct
    """
    params = params or MomentumParams()
    params.validate()
    required = max(params.slow, params.lookback + 1, 2)
    snapshot.require_history(required)

    closes = snapshot.closes
    fast_sma = sma(closes, params.fast)
    slow_sma = sma(closes, params.slow)
    momentum = closes[-1] / closes[-1 - params.lookback] - 1.0
    day_change = closes[-1] / closes[-2] - 1.0
    rolling_high = max(closes[-params.slow:])

    metrics = {
        "close": closes[-1],
        "sma_fast": fast_sma,
        "sma_slow": slow_sma,
        "momentum_pct": momentum,
        "day_change_pct": day_change,
        "rolling_high": rolling_high,
        "distance_from_high_pct": closes[-1] / rolling_high - 1.0,
        "bars": float(len(closes)),
    }

    if held:
        rules = (
            RuleResult(
                "trend_exit",
                closes[-1] >= slow_sma,
                f"close {closes[-1]:.2f} vs SMA{params.slow} {slow_sma:.2f}",
            ),
            RuleResult(
                "momentum_exit",
                momentum > 0,
                f"{params.lookback}-bar return {momentum:+.2%}",
            ),
            RuleResult(
                "crash_exit",
                day_change > -params.single_day_crash_pct,
                f"latest daily change {day_change:+.2%} vs guard "
                f"-{params.single_day_crash_pct:.2%}",
            ),
        )
        action = SignalAction.SELL if any(not rule.passed for rule in rules) else SignalAction.HOLD
        return MomentumDecision(snapshot.symbol, action, True, rules, metrics)

    rules = (
        RuleResult(
            "trend_entry",
            closes[-1] > fast_sma > slow_sma,
            f"close {closes[-1]:.2f}, SMA{params.fast} {fast_sma:.2f}, "
            f"SMA{params.slow} {slow_sma:.2f}",
        ),
        RuleResult(
            "momentum_entry",
            momentum >= params.min_return_pct,
            f"{params.lookback}-bar return {momentum:+.2%} vs minimum "
            f"{params.min_return_pct:.2%}",
        ),
        RuleResult(
            "extension_entry",
            closes[-1] <= fast_sma * (1.0 + params.max_extension_pct),
            f"close {closes[-1]:.2f} vs max "
            f"{fast_sma * (1.0 + params.max_extension_pct):.2f}",
        ),
        RuleResult(
            "crash_guard",
            day_change > -params.single_day_crash_pct,
            f"latest daily change {day_change:+.2%} vs guard "
            f"-{params.single_day_crash_pct:.2%}",
        ),
    )
    action = SignalAction.BUY if all(rule.passed for rule in rules) else SignalAction.HOLD
    return MomentumDecision(snapshot.symbol, action, False, rules, metrics)
