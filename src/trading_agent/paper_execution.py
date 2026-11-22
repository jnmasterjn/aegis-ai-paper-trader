"""Paper-only order execution gate.

This module does not import an MCP client and never calls a Moomoo order tool.
The broker is injected at construction time. A future Moomoo-backed paper broker
must be added only after explicit user approval; until then the safe default is
``DisabledPaperOrderBroker``.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .competition import (
    COMPETITION_ACCOUNT_TYPE,
    US_MARKET_ID,
    CompetitionAccount,
    CompetitionAccountError,
    resolve_competition_account,
)
from .models import OrderRequest, RiskDecision, Side, utc_now
from .risk import RiskContext, RiskEngine

PAPER_CONFIRMATION = "CONFIRM_PAPER_ORDER"
LIMIT_ORDER = "LIMIT"
LEDGER_SCHEMA_VERSION = 1
_LEDGER_STATUSES = frozenset({"IN_FLIGHT", "SUBMITTED", "UNCERTAIN"})


class PaperExecutionError(ValueError):
    """Raised when a paper execution request or ledger is malformed."""


class PaperBrokerUnavailableError(PaperExecutionError):
    """Raised when no paper broker has been configured."""


class PaperExecutionUncertainError(RuntimeError):
    """Raised when an order may exist at the broker but its outcome is unknown."""


class PaperSubmissionRejectedError(PaperExecutionError):
    """Raised when a broker definitively did not send or create the order."""


@dataclass(frozen=True)
class PaperExecutionRequest:
    client_order_id: str
    account_id: str
    market_id: int
    symbol: str
    side: Side
    quantity: int
    limit_price: float
    reference_price: float
    reference_as_of: str
    reason: str = ""
    order_type: str = LIMIT_ORDER

    def __post_init__(self) -> None:
        symbol = self.symbol.strip().upper()
        if symbol.startswith("US."):
            symbol = symbol[3:]
        object.__setattr__(self, "symbol", symbol)
        object.__setattr__(self, "side", Side(self.side))
        object.__setattr__(self, "order_type", self.order_type.strip().upper())
        object.__setattr__(
            self, "client_order_id", str(self.client_order_id or "").strip()
        )
        object.__setattr__(self, "account_id", str(self.account_id or "").strip())
        object.__setattr__(
            self, "reference_as_of", str(self.reference_as_of or "").strip()
        )


@dataclass(frozen=True)
class PaperOrder:
    client_order_id: str
    account_id: str
    market_id: int
    symbol: str
    side: Side
    quantity: int
    order_type: str
    limit_price: float
    reason: str


@dataclass(frozen=True)
class PaperExecutionResult:
    accepted: bool
    client_order_id: str
    order_id: str | None
    account: CompetitionAccount | None
    risk: RiskDecision | None
    reasons: tuple[str, ...]
    fingerprint: str

    def to_dict(self) -> dict[str, object]:
        return {
            "accepted": self.accepted,
            "client_order_id": self.client_order_id,
            "order_id": self.order_id,
            "account": None if self.account is None else self.account.to_dict(),
            "risk": (
                None
                if self.risk is None
                else {
                    "approved": self.risk.approved,
                    "reasons": list(self.risk.reasons),
                }
            ),
            "reasons": list(self.reasons),
            "fingerprint": self.fingerprint,
        }


class PaperOrderBroker(Protocol):
    def submit(self, order: PaperOrder, account: CompetitionAccount) -> str:
        """Submit a paper-only order and return the broker order id."""


class DisabledPaperOrderBroker:
    def submit(self, order: PaperOrder, account: CompetitionAccount) -> str:
        raise PaperBrokerUnavailableError(
            "no paper execution broker is configured; no Moomoo order tool was called"
        )


@dataclass
class _LedgerEntry:
    client_order_id: str
    fingerprint: str
    status: str
    recorded_epoch: float
    recorded_at: str
    order_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "client_order_id": self.client_order_id,
            "fingerprint": self.fingerprint,
            "status": self.status,
            "recorded_epoch": self.recorded_epoch,
            "recorded_at": self.recorded_at,
            "order_id": self.order_id,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, object]) -> _LedgerEntry:
        try:
            entry = cls(
                client_order_id=str(raw["client_order_id"]),
                fingerprint=str(raw["fingerprint"]),
                status=str(raw["status"]),
                recorded_epoch=float(raw["recorded_epoch"]),
                recorded_at=str(raw["recorded_at"]),
                order_id=(
                    None if raw.get("order_id") is None else str(raw["order_id"])
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise PaperExecutionError(f"malformed execution ledger entry: {exc}") from exc
        if entry.status not in _LEDGER_STATUSES:
            raise PaperExecutionError(f"unknown execution ledger status {entry.status!r}")
        return entry


class _ExecutionLedger:
    """Persistent duplicate/uncertain-outcome ledger, fail-closed on load errors."""

    def __init__(self, path: Path | None, window_seconds: float) -> None:
        self._path = path
        self._window_seconds = window_seconds
        self._lock = threading.Lock()
        self._entries: dict[str, _LedgerEntry] = {}
        if self._path is not None:
            self._load()

    def _load(self) -> None:
        assert self._path is not None
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise PaperExecutionError(f"cannot read execution ledger: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise PaperExecutionError(f"execution ledger is not valid JSON: {exc}") from exc
        if not isinstance(raw, Mapping):
            raise PaperExecutionError("execution ledger must be a JSON object")
        if raw.get("schema_version") != LEDGER_SCHEMA_VERSION:
            raise PaperExecutionError("unsupported execution ledger schema_version")
        entries = raw.get("entries")
        if not isinstance(entries, Mapping):
            raise PaperExecutionError("execution ledger is missing an entries object")
        for key, item in entries.items():
            if not isinstance(item, Mapping):
                raise PaperExecutionError("execution ledger entry must be an object")
            entry = _LedgerEntry.from_dict(item)
            if entry.client_order_id != str(key):
                raise PaperExecutionError("execution ledger key does not match entry id")
            self._entries[entry.client_order_id] = entry

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": LEDGER_SCHEMA_VERSION,
            "entries": {
                key: entry.to_dict() for key, entry in sorted(self._entries.items())
            },
        }
        temp = self._path.with_suffix(self._path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        temp.replace(self._path)

    def reserve(
        self,
        client_order_id: str,
        fingerprint: str,
        recorded_epoch: float,
        recorded_at: str,
    ) -> tuple[bool, str]:
        with self._lock:
            existing = self._entries.get(client_order_id)
            if existing is not None:
                return False, (
                    f"duplicate client_order_id {client_order_id!r} already recorded "
                    f"with status {existing.status}"
                )
            for entry in self._entries.values():
                if entry.fingerprint != fingerprint:
                    continue
                if entry.status == "UNCERTAIN":
                    return False, (
                        "an identical order has an uncertain outcome under "
                        f"client_order_id {entry.client_order_id!r}; reconcile today's "
                        "orders before resubmitting"
                    )
                age = recorded_epoch - entry.recorded_epoch
                if age <= self._window_seconds:
                    return False, (
                        f"an identical order was submitted {age:.0f}s ago under "
                        f"client_order_id {entry.client_order_id!r}"
                    )
            self._entries[client_order_id] = _LedgerEntry(
                client_order_id=client_order_id,
                fingerprint=fingerprint,
                status="IN_FLIGHT",
                recorded_epoch=recorded_epoch,
                recorded_at=recorded_at,
            )
            self._save()
            return True, ""

    def release(self, client_order_id: str) -> None:
        with self._lock:
            entry = self._entries.get(client_order_id)
            if entry is None or entry.status != "IN_FLIGHT":
                return
            del self._entries[client_order_id]
            self._save()

    def mark_submitted(self, client_order_id: str, order_id: str) -> None:
        with self._lock:
            entry = self._entries[client_order_id]
            entry.status = "SUBMITTED"
            entry.order_id = order_id
            try:
                self._save()
            except OSError as exc:
                raise PaperExecutionUncertainError(
                    "the broker returned an order id but the local execution ledger "
                    f"could not be updated: {exc}; do not resubmit"
                ) from exc

    def mark_uncertain(self, client_order_id: str) -> None:
        with self._lock:
            entry = self._entries[client_order_id]
            entry.status = "UNCERTAIN"
            entry.order_id = None
            try:
                self._save()
            except OSError:
                pass


def order_fingerprint(request: PaperExecutionRequest) -> str:
    payload = "|".join(
        (
            request.account_id,
            str(request.market_id),
            request.symbol,
            request.side.value,
            str(request.quantity),
            request.order_type,
            f"{request.limit_price:.4f}",
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _is_iso_timestamp(value: str) -> bool:
    if not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _truncate_utf8(text: str, limit: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text
    return encoded[:limit].decode("utf-8", errors="ignore")


def build_sim_trade_order_args(
    order: PaperOrder, account: CompetitionAccount
) -> dict[str, object]:
    """Pure argument builder for a future sim_trade_input_order call.

    It performs no I/O and is not wired to a broker. Tests assert the exact
    account, market, side and price mapping before any live wiring is approved.
    """
    if account.account_type != COMPETITION_ACCOUNT_TYPE or account.market_id != US_MARKET_ID:
        raise PaperExecutionError(
            "refusing to build order arguments for a non-competition account"
        )
    if order.account_id != account.account_id:
        raise PaperExecutionError("order account_id does not match the verified account")
    if order.market_id != account.market_id:
        raise PaperExecutionError("order market_id does not match the verified account")
    if order.order_type != LIMIT_ORDER:
        raise PaperExecutionError("only LIMIT paper orders are supported")
    if order.quantity <= 0:
        raise PaperExecutionError("order quantity must be a positive integer")
    if not math.isfinite(order.limit_price) or order.limit_price <= 0:
        raise PaperExecutionError("order limit_price must be finite and positive")
    symbol = order.symbol.strip().upper()
    if symbol.startswith("US."):
        symbol = symbol[3:]
    if not symbol:
        raise PaperExecutionError("order symbol is required")
    side = Side(order.side)
    text = _truncate_utf8(f"{order.client_order_id} {order.reason}".strip(), 100)
    return {
        "acc_id": account.account_id,
        "market": account.market_id,
        "symbol": f"US.{symbol}",
        "order_type": 1,
        "order_side": 1 if side is Side.BUY else 2,
        "qty": str(order.quantity),
        "price": f"{order.limit_price:.4f}".rstrip("0").rstrip("."),
        "order_trade_time_type": 1,
        "text": text,
    }


class PaperExecutionAdapter:
    """The only path from an approved AEGIS order to an injected paper broker."""

    def __init__(
        self,
        broker: PaperOrderBroker,
        risk_engine: RiskEngine,
        *,
        ledger_path: str | Path | None = None,
        duplicate_window_seconds: float = 300.0,
        max_price_deviation_pct: float = 0.02,
        confirmation: str = PAPER_CONFIRMATION,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if broker is None:
            raise PaperExecutionError("a paper broker must be injected")
        if risk_engine is None:
            raise PaperExecutionError("a deterministic risk engine must be injected")
        if duplicate_window_seconds < 0:
            raise PaperExecutionError("duplicate_window_seconds cannot be negative")
        if not 0 <= max_price_deviation_pct <= 1:
            raise PaperExecutionError(
                "max_price_deviation_pct must be between 0 and 1"
            )
        if not confirmation:
            raise PaperExecutionError("confirmation phrase cannot be empty")
        self._broker = broker
        self._risk = risk_engine
        self._confirmation = confirmation
        self._max_price_deviation_pct = max_price_deviation_pct
        self._clock = clock
        self._ledger = _ExecutionLedger(
            None if ledger_path is None else Path(ledger_path),
            duplicate_window_seconds,
        )

    def execute(
        self,
        request: PaperExecutionRequest,
        accounts: Sequence[Mapping[str, object]],
        risk_context: RiskContext,
        *,
        confirm: str,
    ) -> PaperExecutionResult:
        fingerprint = order_fingerprint(request)
        if confirm != self._confirmation:
            return self._reject(
                request,
                "manual confirmation is required; pass the exact paper confirmation "
                f"phrase {PAPER_CONFIRMATION!r}",
                fingerprint,
            )
        if not request.client_order_id:
            return self._reject(
                request, "an explicit unique client_order_id is required", fingerprint
            )
        if not request.account_id:
            return self._reject(
                request, "an explicit account_id is required", fingerprint
            )
        if request.market_id != US_MARKET_ID:
            return self._reject(
                request,
                f"market_id must be {US_MARKET_ID} for this US paper account",
                fingerprint,
            )
        if request.order_type != LIMIT_ORDER:
            return self._reject(
                request,
                "only LIMIT orders are allowed; market orders have no deterministic price",
                fingerprint,
            )
        if request.quantity <= 0:
            return self._reject(
                request, "quantity must be a positive integer", fingerprint
            )
        if not math.isfinite(request.reference_price) or request.reference_price <= 0:
            return self._reject(
                request, "reference_price must be finite and positive", fingerprint
            )
        if not math.isfinite(request.limit_price) or request.limit_price <= 0:
            return self._reject(
                request, "limit_price must be finite and positive", fingerprint
            )
        if not _is_iso_timestamp(request.reference_as_of):
            return self._reject(
                request,
                "reference_as_of must be a timezone-aware ISO-8601 quote timestamp",
                fingerprint,
            )
        deviation = abs(request.limit_price / request.reference_price - 1.0)
        if deviation > self._max_price_deviation_pct + 1e-12:
            return self._reject(
                request,
                f"limit price deviates {deviation:.2%} from the reference quote; "
                f"maximum is {self._max_price_deviation_pct:.2%}",
                fingerprint,
            )

        try:
            account = resolve_competition_account(accounts)
        except CompetitionAccountError as exc:
            return self._reject(
                request,
                f"competition account verification failed: {exc}",
                fingerprint,
            )
        if request.account_id != account.account_id:
            return self._reject(
                request,
                f"account_id {request.account_id!r} does not match the verified "
                f"competition account {account.account_id}",
                fingerprint,
                account,
            )

        risk_price = (
            max(request.reference_price, request.limit_price)
            if request.side is Side.BUY
            else request.reference_price
        )
        risk = self._risk.evaluate(
            OrderRequest(
                symbol=request.symbol,
                side=request.side,
                quantity=request.quantity,
                reason=request.reason,
            ),
            risk_context,
            risk_price,
        )
        if not risk.approved:
            return self._reject(
                request,
                "risk engine rejected the order: " + "; ".join(risk.reasons),
                fingerprint,
                account,
                risk,
            )

        reserved, duplicate_reason = self._ledger.reserve(
            request.client_order_id,
            fingerprint,
            self._clock(),
            utc_now(),
        )
        if not reserved:
            return self._reject(
                request, duplicate_reason, fingerprint, account, risk
            )

        order = PaperOrder(
            client_order_id=request.client_order_id,
            account_id=request.account_id,
            market_id=request.market_id,
            symbol=request.symbol,
            side=request.side,
            quantity=request.quantity,
            order_type=request.order_type,
            limit_price=request.limit_price,
            reason=request.reason,
        )
        try:
            order_id = self._broker.submit(order, account)
        except (PaperBrokerUnavailableError, PaperSubmissionRejectedError):
            try:
                self._ledger.release(request.client_order_id)
            except OSError:
                pass
            raise
        except Exception as exc:
            self._ledger.mark_uncertain(request.client_order_id)
            raise PaperExecutionUncertainError(
                f"broker outcome is unknown after {type(exc).__name__}: {exc}; "
                f"do not retry client_order_id {request.client_order_id!r}; "
                "check today's simulated orders first"
            ) from exc
        if not isinstance(order_id, str) or not order_id.strip():
            self._ledger.mark_uncertain(request.client_order_id)
            raise PaperExecutionUncertainError(
                f"broker returned no order id for client_order_id "
                f"{request.client_order_id!r}; treat the outcome as unknown and "
                "check today's simulated orders"
            )
        self._ledger.mark_submitted(request.client_order_id, order_id.strip())
        return PaperExecutionResult(
            accepted=True,
            client_order_id=request.client_order_id,
            order_id=order_id.strip(),
            account=account,
            risk=risk,
            reasons=(),
            fingerprint=fingerprint,
        )

    @staticmethod
    def _reject(
        request: PaperExecutionRequest,
        reason: str,
        fingerprint: str,
        account: CompetitionAccount | None = None,
        risk: RiskDecision | None = None,
    ) -> PaperExecutionResult:
        return PaperExecutionResult(
            accepted=False,
            client_order_id=request.client_order_id,
            order_id=None,
            account=account,
            risk=risk,
            reasons=(reason,),
            fingerprint=fingerprint,
        )
