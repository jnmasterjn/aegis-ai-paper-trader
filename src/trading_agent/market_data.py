from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

SNAPSHOT_SOURCE_TYPE = "moomoo_remote_mcp_read_only"
_REQUIRED_SYMBOL_FIELDS = ("last_price", "prev_close", "data_date", "sec_status", "bars")


class MarketDataError(ValueError):
    """Raised when a market snapshot is missing, malformed, or inconsistent."""


@dataclass(frozen=True)
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class SymbolSnapshot:
    symbol: str
    name: str
    last_price: float
    prev_close: float
    data_date: str
    sec_status: str
    bars: tuple[Bar, ...]

    @property
    def closes(self) -> tuple[float, ...]:
        return tuple(bar.close for bar in self.bars)

    @property
    def daily_change_pct(self) -> float:
        if len(self.bars) >= 2:
            return self.bars[-1].close / self.bars[-2].close - 1.0
        if self.prev_close > 0:
            return self.last_price / self.prev_close - 1.0
        return 0.0

    def require_history(self, minimum: int) -> None:
        if len(self.bars) < minimum:
            raise MarketDataError(
                f"{self.symbol} has {len(self.bars)} daily bars; at least {minimum} required"
            )


@dataclass(frozen=True)
class MarketSnapshot:
    source: str
    source_type: str
    data_date: str
    retrieved_at: str
    symbols: Mapping[str, SymbolSnapshot]

    def get(self, symbol: str) -> SymbolSnapshot | None:
        return self.symbols.get(symbol.upper())


def _number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MarketDataError(f"{field} must be numeric, got {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise MarketDataError(f"{field} must be finite, got {value!r}")
    return result


def _parse_bar(raw: object, symbol: str, index: int) -> Bar:
    if not isinstance(raw, Mapping):
        raise MarketDataError(f"{symbol} bar {index} must be an object")
    date = str(raw.get("date", "")).strip()
    if len(date) != 10 or date[4] != "-" or date[7] != "-":
        raise MarketDataError(f"{symbol} bar {index} has invalid date {date!r}")
    bar = Bar(
        date=date,
        open=_number(raw.get("open"), f"{symbol}.bars[{index}].open"),
        high=_number(raw.get("high"), f"{symbol}.bars[{index}].high"),
        low=_number(raw.get("low"), f"{symbol}.bars[{index}].low"),
        close=_number(raw.get("close"), f"{symbol}.bars[{index}].close"),
        volume=_number(raw.get("volume", 0), f"{symbol}.bars[{index}].volume"),
    )
    if min(bar.open, bar.high, bar.low, bar.close) <= 0:
        raise MarketDataError(f"{symbol} bar {date} has a non-positive price")
    if not bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high:
        raise MarketDataError(f"{symbol} bar {date} violates low <= open/close <= high")
    if bar.volume < 0:
        raise MarketDataError(f"{symbol} bar {date} has negative volume")
    return bar


def _parse_symbol(symbol: str, raw: object) -> SymbolSnapshot:
    if not isinstance(raw, Mapping):
        raise MarketDataError(f"symbol {symbol} must be an object")
    missing = [field for field in _REQUIRED_SYMBOL_FIELDS if field not in raw]
    if missing:
        raise MarketDataError(f"symbol {symbol} is missing fields: {', '.join(missing)}")

    bars_raw = raw["bars"]
    if not isinstance(bars_raw, list) or not bars_raw:
        raise MarketDataError(f"symbol {symbol} must have at least one daily bar")
    bars = tuple(_parse_bar(item, symbol, index) for index, item in enumerate(bars_raw))
    dates = [bar.date for bar in bars]
    if dates != sorted(dates):
        raise MarketDataError(f"symbol {symbol} bars are not in ascending date order")
    if len(set(dates)) != len(dates):
        raise MarketDataError(f"symbol {symbol} has duplicate bar dates")

    last_price = _number(raw["last_price"], f"{symbol}.last_price")
    prev_close = _number(raw["prev_close"], f"{symbol}.prev_close")
    if last_price <= 0 or prev_close <= 0:
        raise MarketDataError(f"symbol {symbol} has a non-positive quote price")
    last_close = bars[-1].close
    if abs(last_price / last_close - 1.0) > 0.02:
        raise MarketDataError(
            f"symbol {symbol} last_price {last_price} disagrees with last bar close "
            f"{last_close} by more than 2%"
        )

    return SymbolSnapshot(
        symbol=symbol,
        name=str(raw.get("name", symbol)),
        last_price=last_price,
        prev_close=prev_close,
        data_date=str(raw["data_date"]),
        sec_status=str(raw["sec_status"]).upper(),
        bars=bars,
    )


def parse_snapshot(raw: object) -> MarketSnapshot:
    if not isinstance(raw, Mapping):
        raise MarketDataError("snapshot must be a JSON object")
    source = str(raw.get("source", "")).strip()
    source_type = str(raw.get("source_type", "")).strip()
    data_date = str(raw.get("data_date", "")).strip()
    retrieved_at = str(raw.get("quote_retrieved_at", "")).strip()
    if not source or not data_date or not retrieved_at:
        raise MarketDataError("snapshot must record source, data_date, and quote_retrieved_at")
    if source_type != SNAPSHOT_SOURCE_TYPE:
        raise MarketDataError(
            f"unsupported snapshot source_type {source_type!r}; "
            f"expected {SNAPSHOT_SOURCE_TYPE!r}"
        )

    symbols_raw = raw.get("symbols")
    if not isinstance(symbols_raw, Mapping) or not symbols_raw:
        raise MarketDataError("snapshot must contain a non-empty symbols object")

    symbols: dict[str, SymbolSnapshot] = {}
    for key, value in symbols_raw.items():
        symbol = str(key).strip().upper()
        if not symbol:
            raise MarketDataError("snapshot contains an empty symbol key")
        symbols[symbol] = _parse_symbol(symbol, value)

    return MarketSnapshot(
        source=source,
        source_type=source_type,
        data_date=data_date,
        retrieved_at=retrieved_at,
        symbols=symbols,
    )


def load_snapshot(path: str | Path) -> MarketSnapshot:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise MarketDataError(f"cannot read market snapshot: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise MarketDataError(f"market snapshot is not valid JSON: {exc}") from exc
    return parse_snapshot(raw)
