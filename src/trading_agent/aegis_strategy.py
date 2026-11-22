from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .market_data import Bar, MarketSnapshot, SymbolSnapshot
from .strategy import sma


class AegisStrategyError(ValueError):
    """Raised when AEGIS v1.1 parameters or indicator inputs are invalid."""


class AegisAction(str, Enum):
    BUY = "BUY"
    HOLD = "HOLD"
    EXIT = "EXIT"


@dataclass(frozen=True)
class AegisParams:
    sma_window: int = 20
    rsi_window: int = 14
    rsi_min: float = 50.0
    rsi_max: float = 70.0
    breakout_lookback: int = 5
    volume_window: int = 20
    min_relative_volume: float = 1.2
    crash_pct: float = 0.06
    exit_rsi: float = 45.0
    atr_window: int = 14
    regime_sma_window: int = 50
    regime_lookback: int = 5
    regime_max_drawdown_pct: float = 0.03
    regime_daily_kill_pct: float = 0.02
    min_history: int = 30

    def __post_init__(self) -> None:
        if self.sma_window < 2:
            raise AegisStrategyError("sma_window must be at least 2")
        if self.rsi_window < 2:
            raise AegisStrategyError("rsi_window must be at least 2")
        if not 0 <= self.rsi_min < self.rsi_max <= 100:
            raise AegisStrategyError("rsi_min must be below rsi_max and both in 0..100")
        if self.breakout_lookback < 1:
            raise AegisStrategyError("breakout_lookback must be positive")
        if self.volume_window < 2:
            raise AegisStrategyError("volume_window must be at least 2")
        if self.min_relative_volume <= 0:
            raise AegisStrategyError("min_relative_volume must be positive")
        if not 0 < self.crash_pct <= 1:
            raise AegisStrategyError("crash_pct must be between 0 and 1")
        if not 0 <= self.exit_rsi <= 100:
            raise AegisStrategyError("exit_rsi must be between 0 and 100")
        if self.atr_window < 2:
            raise AegisStrategyError("atr_window must be at least 2")
        if self.regime_sma_window < 2:
            raise AegisStrategyError("regime_sma_window must be at least 2")
        if self.regime_lookback < 1:
            raise AegisStrategyError("regime_lookback must be positive")
        if not 0 < self.regime_max_drawdown_pct <= 1:
            raise AegisStrategyError("regime_max_drawdown_pct must be between 0 and 1")
        if not 0 < self.regime_daily_kill_pct <= 1:
            raise AegisStrategyError("regime_daily_kill_pct must be between 0 and 1")
        if self.min_history < 2:
            raise AegisStrategyError("min_history must be at least 2")

    @property
    def required_history(self) -> int:
        return max(
            self.min_history,
            self.sma_window + 1,
            self.rsi_window + 1,
            self.breakout_lookback + 1,
            self.volume_window + 1,
            self.atr_window + 1,
        )


@dataclass(frozen=True)
class AegisIndicators:
    close: float
    sma: float
    rsi: float
    atr: float
    prior_high: float
    relative_volume: float
    day_change_pct: float
    return_5d_pct: float

    def to_dict(self) -> dict[str, float]:
        return {
            "close": round(self.close, 4),
            "sma": round(self.sma, 4),
            "rsi": round(self.rsi, 4),
            "atr": round(self.atr, 4),
            "prior_five_session_high": round(self.prior_high, 4),
            "relative_volume": round(self.relative_volume, 4),
            "day_change_pct": round(self.day_change_pct, 6),
            "return_5d_pct": round(self.return_5d_pct, 6),
        }


@dataclass(frozen=True)
class AegisRule:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {"rule": self.name, "passed": self.passed, "detail": self.detail}


@dataclass(frozen=True)
class AegisSignal:
    symbol: str
    action: AegisAction
    held: bool
    data_available: bool
    indicators: AegisIndicators | None
    rules: tuple[AegisRule, ...]
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "action": self.action.value,
            "held": self.held,
            "data_available": self.data_available,
            "indicators": self.indicators.to_dict() if self.indicators else None,
            "rules": [rule.to_dict() for rule in self.rules],
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class RegimeProxy:
    symbol: str
    close: float | None
    sma: float | None
    return_5d_pct: float | None
    day_change_pct: float | None
    passed: bool
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "close": None if self.close is None else round(self.close, 4),
            "sma": None if self.sma is None else round(self.sma, 4),
            "return_5d_pct": (
                None if self.return_5d_pct is None else round(self.return_5d_pct, 6)
            ),
            "day_change_pct": (
                None if self.day_change_pct is None else round(self.day_change_pct, 6)
            ),
            "passed": self.passed,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class MarketRegime:
    status: str
    risk_on: bool
    proxies: tuple[RegimeProxy, ...]
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "risk_on": self.risk_on,
            "proxies": [proxy.to_dict() for proxy in self.proxies],
            "reasons": list(self.reasons),
        }


def rsi_wilder(closes: list[float] | tuple[float, ...], period: int = 14) -> float:
    if period < 2:
        raise AegisStrategyError("RSI period must be at least 2")
    if len(closes) < period + 1:
        raise AegisStrategyError(
            f"RSI({period}) needs at least {period + 1} closes, got {len(closes)}"
        )
    values = list(closes)
    if any(value <= 0 for value in values):
        raise AegisStrategyError("RSI requires strictly positive closes")
    changes = [values[index] - values[index - 1] for index in range(1, len(values))]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period
    for index in range(period, len(changes)):
        average_gain = (average_gain * (period - 1) + gains[index]) / period
        average_loss = (average_loss * (period - 1) + losses[index]) / period
    if average_gain == 0 and average_loss == 0:
        return 50.0
    if average_loss == 0:
        return 100.0
    if average_gain == 0:
        return 0.0
    relative_strength = average_gain / average_loss
    return 100.0 - (100.0 / (1.0 + relative_strength))


def atr(bars: list[Bar] | tuple[Bar, ...], period: int = 14) -> float:
    if period < 2:
        raise AegisStrategyError("ATR period must be at least 2")
    if len(bars) < period + 1:
        raise AegisStrategyError(
            f"ATR({period}) needs at least {period + 1} bars, got {len(bars)}"
        )
    window = list(bars[-(period + 1) :])
    true_ranges: list[float] = []
    for index in range(1, len(window)):
        bar = window[index]
        previous_close = window[index - 1].close
        true_ranges.append(
            max(
                bar.high - bar.low,
                abs(bar.high - previous_close),
                abs(bar.low - previous_close),
            )
        )
    return sum(true_ranges) / period


def relative_volume(
    bars: list[Bar] | tuple[Bar, ...], window: int = 20
) -> float:
    if window < 2:
        raise AegisStrategyError("volume window must be at least 2")
    if len(bars) < window + 1:
        raise AegisStrategyError(
            f"relative volume needs at least {window + 1} bars, got {len(bars)}"
        )
    prior = list(bars[-(window + 1) : -1])
    average = sum(bar.volume for bar in prior) / window
    if average <= 0:
        raise AegisStrategyError("prior volume average must be positive")
    return bars[-1].volume / average


def _data_issue(snapshot: SymbolSnapshot, params: AegisParams) -> str | None:
    if snapshot.sec_status.upper() != "NORMAL":
        return f"security status is {snapshot.sec_status}, not NORMAL"
    if len(snapshot.bars) < params.required_history:
        return (
            f"required {params.required_history} bars, got {len(snapshot.bars)}"
        )
    for bar in snapshot.bars:
        if min(bar.open, bar.high, bar.low, bar.close) <= 0:
            return f"non-positive OHLC value on {bar.date}"
        if bar.high < max(bar.open, bar.close, bar.low):
            return f"invalid high on {bar.date}"
        if bar.low > min(bar.open, bar.close, bar.high):
            return f"invalid low on {bar.date}"
        if bar.volume < 0:
            return f"negative volume on {bar.date}"
    if snapshot.bars[-1].volume <= 0:
        return "latest volume is zero"
    return None


def _unavailable(
    snapshot: SymbolSnapshot, held: bool, reason: str
) -> AegisSignal:
    rule = AegisRule("data_available", False, reason)
    return AegisSignal(
        symbol=snapshot.symbol,
        action=AegisAction.HOLD,
        held=held,
        data_available=False,
        indicators=None,
        rules=(rule,),
        reasons=(f"data_available: {reason}",),
    )


def evaluate_aegis_symbol(
    snapshot: SymbolSnapshot,
    *,
    held: bool,
    params: AegisParams | None = None,
    market_regime: MarketRegime | None = None,
    stop_price: float | None = None,
) -> AegisSignal:
    params = params or AegisParams()
    issue = _data_issue(snapshot, params)
    if issue is not None:
        return _unavailable(snapshot, held, issue)

    closes = list(snapshot.closes)
    bars = list(snapshot.bars)
    close = closes[-1]
    sma_value = sma(closes, params.sma_window)
    rsi_value = rsi_wilder(closes, params.rsi_window)
    atr_value = atr(bars, params.atr_window)
    prior_bars = bars[-(params.breakout_lookback + 1) : -1]
    prior_high = max(bar.high for bar in prior_bars)
    volume_ratio = relative_volume(bars, params.volume_window)
    day_change = close / closes[-2] - 1.0
    return_5d = close / closes[-6] - 1.0
    indicators = AegisIndicators(
        close=close,
        sma=sma_value,
        rsi=rsi_value,
        atr=atr_value,
        prior_high=prior_high,
        relative_volume=volume_ratio,
        day_change_pct=day_change,
        return_5d_pct=return_5d,
    )

    if held:
        rules = [
            AegisRule("data_available", True, "sufficient clean history"),
            AegisRule(
                "sma20_exit",
                close >= sma_value,
                f"close {close:.2f} vs SMA20 {sma_value:.2f}",
            ),
            AegisRule(
                "rsi_exit",
                rsi_value >= params.exit_rsi,
                f"RSI14 {rsi_value:.1f} vs exit floor {params.exit_rsi:.1f}",
            ),
            AegisRule(
                "crash_exit",
                day_change > -params.crash_pct,
                f"day change {day_change:.2%} vs crash guard -{params.crash_pct:.1%}",
            ),
        ]
        if stop_price is None:
            rules.append(
                AegisRule(
                    "atr_stop",
                    True,
                    "no persisted stop supplied; stop not evaluated",
                )
            )
        else:
            rules.append(
                AegisRule(
                    "atr_stop",
                    close > stop_price,
                    f"close {close:.2f} vs stop {stop_price:.2f}",
                )
            )
        failed = [rule for rule in rules if not rule.passed]
        action = AegisAction.EXIT if failed else AegisAction.HOLD
        return AegisSignal(
            symbol=snapshot.symbol,
            action=action,
            held=True,
            data_available=True,
            indicators=indicators,
            rules=tuple(rules),
            reasons=tuple(f"{rule.name}: {rule.detail}" for rule in failed),
        )

    regime_on = market_regime is not None and market_regime.risk_on
    rules = [
        AegisRule("data_available", True, "sufficient clean history"),
        AegisRule(
            "market_regime",
            regime_on,
            (
                f"regime is {market_regime.status}"
                if market_regime is not None
                else "no market-regime assessment supplied"
            ),
        ),
        AegisRule(
            "sma20_entry",
            close > sma_value,
            f"close {close:.2f} vs SMA20 {sma_value:.2f}",
        ),
        AegisRule(
            "rsi_entry",
            params.rsi_min <= rsi_value <= params.rsi_max,
            f"RSI14 {rsi_value:.1f} vs {params.rsi_min:.1f}-{params.rsi_max:.1f}",
        ),
        AegisRule(
            "breakout_5",
            close > prior_high,
            f"close {close:.2f} vs prior {params.breakout_lookback}-session high "
            f"{prior_high:.2f}",
        ),
        AegisRule(
            "relative_volume",
            volume_ratio > params.min_relative_volume,
            f"relative volume {volume_ratio:.2f}x vs >{params.min_relative_volume:.2f}x",
        ),
        AegisRule(
            "crash_guard",
            day_change > -params.crash_pct,
            f"day change {day_change:.2%} vs crash guard -{params.crash_pct:.1%}",
        ),
    ]
    failed = [rule for rule in rules if not rule.passed]
    action = AegisAction.BUY if not failed else AegisAction.HOLD
    return AegisSignal(
        symbol=snapshot.symbol,
        action=action,
        held=False,
        data_available=True,
        indicators=indicators,
        rules=tuple(rules),
        reasons=tuple(f"{rule.name}: {rule.detail}" for rule in failed),
    )


def _regime_proxy(snapshot: SymbolSnapshot, params: AegisParams) -> RegimeProxy:
    if len(snapshot.bars) < params.regime_sma_window + 1:
        reason = (
            f"{snapshot.symbol} has {len(snapshot.bars)} bars; "
            f"regime needs {params.regime_sma_window + 1}"
        )
        return RegimeProxy(
            symbol=snapshot.symbol,
            close=None,
            sma=None,
            return_5d_pct=None,
            day_change_pct=None,
            passed=False,
            reasons=(reason,),
        )
    closes = list(snapshot.closes)
    close = closes[-1]
    sma_value = sma(closes, params.regime_sma_window)
    return_5d = close / closes[-(params.regime_lookback + 1)] - 1.0
    day_change = close / closes[-2] - 1.0
    reasons: list[str] = []
    if close <= sma_value:
        reasons.append(
            f"close {close:.2f} is below SMA{params.regime_sma_window} {sma_value:.2f}"
        )
    if return_5d < -params.regime_max_drawdown_pct:
        reasons.append(
            f"{params.regime_lookback}-session return {return_5d:.2%} is below "
            f"-{params.regime_max_drawdown_pct:.1%}"
        )
    if day_change <= -params.regime_daily_kill_pct:
        reasons.append(
            f"daily change {day_change:.2%} is below "
            f"-{params.regime_daily_kill_pct:.1%}"
        )
    return RegimeProxy(
        symbol=snapshot.symbol,
        close=close,
        sma=sma_value,
        return_5d_pct=return_5d,
        day_change_pct=day_change,
        passed=not reasons,
        reasons=tuple(reasons),
    )


def assess_market_regime(
    snapshot: MarketSnapshot,
    params: AegisParams | None = None,
    proxies: tuple[str, ...] = ("SPY", "QQQ"),
) -> MarketRegime:
    params = params or AegisParams()
    evaluations: list[RegimeProxy] = []
    reasons: list[str] = []
    for symbol in proxies:
        item = snapshot.symbols.get(symbol)
        if item is None:
            reasons.append(f"{symbol} is missing; regime cannot be assessed")
            evaluations.append(
                RegimeProxy(
                    symbol=symbol,
                    close=None,
                    sma=None,
                    return_5d_pct=None,
                    day_change_pct=None,
                    passed=False,
                    reasons=("proxy missing from snapshot",),
                )
            )
            continue
        evaluation = _regime_proxy(item, params)
        evaluations.append(evaluation)
        reasons.extend(evaluation.reasons)
    if not evaluations or any(item.close is None for item in evaluations):
        return MarketRegime(
            status="UNAVAILABLE",
            risk_on=False,
            proxies=tuple(evaluations),
            reasons=tuple(reasons) or ("regime proxies are unavailable",),
        )
    if any(not item.passed for item in evaluations):
        return MarketRegime(
            status="RISK_OFF",
            risk_on=False,
            proxies=tuple(evaluations),
            reasons=tuple(reasons),
        )
    return MarketRegime(
        status="RISK_ON",
        risk_on=True,
        proxies=tuple(evaluations),
        reasons=("SPY and QQQ are above their regime SMA and inside drawdown limits",),
    )
