"""Offline sim-trade broker skeleton (Phase A).

This module contains no HTTP client: it imports no socket, ssl, http.client,
urllib.request or requests code, and the transport is injected. Building a real
transport requires separate written approval. The CLI still uses
``DisabledPaperOrderBroker``.

Endpoint contract from the official sim-trade docs:

* ``POST https://webapi.moomoo.com/api/v1.0/sim-trade/{acc_id}/orders``
* success: ``{"ret_code": 0, "ret_msg": "success", "data": {"order_id": "..."}}``
* failures keep HTTP 200 and set ``ret_code`` != 0
* orders are **not idempotent**, so an unknown outcome is never retried here
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .competition import (
    COMPETITION_ACCOUNT_NAME,
    COMPETITION_ACCOUNT_TYPE,
    US_MARKET_ID,
    CompetitionAccount,
)
from .models import utc_now
from .paper_execution import (
    LIMIT_ORDER,
    PaperExecutionError,
    PaperOrder,
    PaperSubmissionRejectedError,
    build_sim_trade_order_args,
)

SIM_TRADE_HOST = "webapi.moomoo.com"
SIM_TRADE_BASE_URL = f"https://{SIM_TRADE_HOST}"
SIM_TRADE_PATH_PREFIX = "/api/v1.0/sim-trade/"
SUBMISSION_LOG_SCHEMA_VERSION = 1
_SUBMISSION_STATUSES = frozenset({"SUBMITTING", "SUBMITTED", "UNCERTAIN", "REJECTED"})
_ACCOUNT_ID_PATTERN = re.compile(r"[0-9]{1,20}")
_SYMBOL_PATTERN = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,14}")
_MAX_PRICE_DECIMALS = 4
_LIVE_RESPONSE_MARKERS = (
    "need_order_confirm",
    "jump_url",
    "order_confirm",
    "confirm_url",
)


class SimTradeError(PaperExecutionError):
    """Base class for sim-trade broker configuration and protocol errors."""


class SimTradeRejectedError(SimTradeError, PaperSubmissionRejectedError):
    """The request was definitely not sent or definitely not created."""


class SimTradeConfigError(SimTradeError):
    """The broker or URL is misconfigured and must not be used."""


class SimTradeProtocolError(SimTradeError):
    """The transport or response violates the expected sim-trade contract."""


class SimTradeRedirectError(SimTradeProtocolError):
    """A redirect was observed; redirects are never followed."""


class SimTradeAuthorizationError(SimTradeRejectedError):
    """The endpoint rejected the credential; no order was created."""


class SimTradeLivePathError(SimTradeProtocolError):
    """A live-order response shape was observed on the sim-trade path."""


class SimTradeUncertainError(RuntimeError):
    """The order may exist at Moomoo; reconcile before any retry."""


@dataclass(frozen=True)
class SimTradeHttpRequest:
    method: str
    url: str
    headers: tuple[tuple[str, str], ...]
    body: str
    timeout_seconds: float
    follow_redirects: bool


@dataclass(frozen=True)
class SimTradeHttpResponse:
    status_code: int
    headers: Mapping[str, str]
    body: str


class SimTradeTransport(Protocol):
    """Injected transport. A future implementation owns OAuth and TLS."""

    def send(self, request: SimTradeHttpRequest) -> SimTradeHttpResponse:
        ...


def _order_path(account_id: str) -> str:
    return f"{SIM_TRADE_PATH_PREFIX}{account_id}/orders"


def validate_sim_trade_url(url: str, account_id: str) -> None:
    """Fail closed unless the URL is exactly the allowlisted sim-trade order URL."""
    if not isinstance(account_id, str) or not _ACCOUNT_ID_PATTERN.fullmatch(account_id):
        raise SimTradeConfigError(f"invalid competition account id {account_id!r}")
    if not isinstance(url, str) or not url:
        raise SimTradeConfigError("sim-trade URL is required")
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise SimTradeConfigError(f"sim-trade URL must use https, got {parts.scheme!r}")
    if parts.netloc != SIM_TRADE_HOST:
        raise SimTradeConfigError(
            f"sim-trade host must be {SIM_TRADE_HOST!r}, got {parts.netloc!r}"
        )
    if parts.username is not None or parts.password is not None:
        raise SimTradeConfigError("sim-trade URL must not contain user information")
    if parts.port is not None:
        raise SimTradeConfigError("sim-trade URL must not specify a port")
    if parts.query or parts.fragment:
        raise SimTradeConfigError("sim-trade URL must not contain a query or fragment")
    if parts.path != _order_path(account_id):
        raise SimTradeConfigError(
            f"sim-trade path must be {_order_path(account_id)!r}, got {parts.path!r}"
        )


def _has_supported_price_precision(value: float) -> bool:
    text = f"{value:.10f}".rstrip("0").rstrip(".")
    return len(text.partition(".")[2]) <= _MAX_PRICE_DECIMALS


def _fingerprint_args(args: Mapping[str, object]) -> str:
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class _SubmissionEntry:
    client_order_id: str
    fingerprint: str
    status: str
    recorded_at: str
    order_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "client_order_id": self.client_order_id,
            "fingerprint": self.fingerprint,
            "status": self.status,
            "recorded_at": self.recorded_at,
            "order_id": self.order_id,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, object]) -> _SubmissionEntry:
        try:
            entry = cls(
                client_order_id=str(raw["client_order_id"]),
                fingerprint=str(raw["fingerprint"]),
                status=str(raw["status"]),
                recorded_at=str(raw["recorded_at"]),
                order_id=(
                    None if raw.get("order_id") is None else str(raw["order_id"])
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise SimTradeError(f"malformed submission log entry: {exc}") from exc
        if entry.status not in _SUBMISSION_STATUSES:
            raise SimTradeError(f"unknown submission status {entry.status!r}")
        return entry


class _SubmissionLog:
    """Persistent, append-only client_order_id log; fail-closed on load errors."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._entries: dict[str, _SubmissionEntry] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise SimTradeError(f"cannot read submission log: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise SimTradeError(f"submission log is not valid JSON: {exc}") from exc
        if not isinstance(raw, Mapping):
            raise SimTradeError("submission log must be a JSON object")
        if raw.get("schema_version") != SUBMISSION_LOG_SCHEMA_VERSION:
            raise SimTradeError("unsupported submission log schema_version")
        entries = raw.get("entries")
        if not isinstance(entries, Mapping):
            raise SimTradeError("submission log is missing an entries object")
        for key, item in entries.items():
            if not isinstance(item, Mapping):
                raise SimTradeError("submission log entry must be an object")
            entry = _SubmissionEntry.from_dict(item)
            if entry.client_order_id != str(key):
                raise SimTradeError("submission log key does not match entry id")
            self._entries[entry.client_order_id] = entry

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SUBMISSION_LOG_SCHEMA_VERSION,
            "entries": {
                key: entry.to_dict() for key, entry in sorted(self._entries.items())
            },
        }
        temp = self._path.with_suffix(self._path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        temp.replace(self._path)

    def begin(self, client_order_id: str, fingerprint: str, recorded_at: str) -> None:
        if not client_order_id:
            raise SimTradeRejectedError("an explicit client_order_id is required")
        with self._lock:
            existing = self._entries.get(client_order_id)
            if existing is not None:
                if existing.status == "REJECTED" and existing.fingerprint == fingerprint:
                    self._entries[client_order_id] = _SubmissionEntry(
                        client_order_id=client_order_id,
                        fingerprint=fingerprint,
                        status="SUBMITTING",
                        recorded_at=recorded_at,
                    )
                else:
                    raise SimTradeRejectedError(
                        f"client_order_id {client_order_id!r} was already recorded as "
                        f"{existing.status}; use a new id"
                    )
            else:
                self._entries[client_order_id] = _SubmissionEntry(
                    client_order_id=client_order_id,
                    fingerprint=fingerprint,
                    status="SUBMITTING",
                    recorded_at=recorded_at,
                )
            try:
                self._save()
            except OSError as exc:
                del self._entries[client_order_id]
                raise SimTradeRejectedError(
                    f"cannot persist the submission log; refusing to send: {exc}"
                ) from exc

    def mark_submitted(self, client_order_id: str, order_id: str) -> None:
        with self._lock:
            entry = self._entries[client_order_id]
            entry.status = "SUBMITTED"
            entry.order_id = order_id
            try:
                self._save()
            except OSError as exc:
                raise SimTradeUncertainError(
                    "the broker returned an order id but the submission log could "
                    f"not be updated: {exc}; do not resubmit"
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

    def mark_rejected(self, client_order_id: str) -> None:
        with self._lock:
            entry = self._entries[client_order_id]
            entry.status = "REJECTED"
            entry.order_id = None
            try:
                self._save()
            except OSError:
                pass


class SimTradeBroker:
    """Sim-trade-only broker bound to one verified competition account.

    The broker never holds an OAuth token; the injected transport owns
    authentication. Every request is built from constants, re-validated against
    the allowlist, and never followed through a redirect.
    """

    def __init__(
        self,
        transport: SimTradeTransport,
        account: CompetitionAccount,
        *,
        max_notional_usd: float,
        submission_log_path: str | Path,
        timeout_seconds: float = 15.0,
        clock: Callable[[], str] = utc_now,
    ) -> None:
        if not callable(getattr(transport, "send", None)):
            raise SimTradeConfigError("an injected transport with send() is required")
        if not isinstance(account, CompetitionAccount):
            raise SimTradeConfigError("a verified CompetitionAccount is required")
        if (
            account.account_type != COMPETITION_ACCOUNT_TYPE
            or account.market_id != US_MARKET_ID
            or account.name != COMPETITION_ACCOUNT_NAME
        ):
            raise SimTradeConfigError(
                "the broker can only be bound to the competition account "
                f"(type {COMPETITION_ACCOUNT_TYPE}, market {US_MARKET_ID})"
            )
        if not _ACCOUNT_ID_PATTERN.fullmatch(account.account_id):
            raise SimTradeConfigError(f"invalid account id {account.account_id!r}")
        if (
            isinstance(max_notional_usd, bool)
            or not isinstance(max_notional_usd, (int, float))
            or not math.isfinite(max_notional_usd)
            or max_notional_usd <= 0
        ):
            raise SimTradeConfigError("max_notional_usd must be finite and positive")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise SimTradeConfigError("timeout_seconds must be finite and positive")
        if not callable(clock):
            raise SimTradeConfigError("clock must be callable")
        self._transport = transport
        self._account = account
        self._max_notional = float(max_notional_usd)
        self._timeout = float(timeout_seconds)
        self._clock = clock
        self._log = _SubmissionLog(Path(submission_log_path))

    def submit(self, order: PaperOrder, account: CompetitionAccount) -> str:
        if not isinstance(order, PaperOrder):
            raise SimTradeRejectedError("a PaperOrder is required")
        if not isinstance(account, CompetitionAccount) or account != self._account:
            raise SimTradeRejectedError(
                "the broker is bound to a different competition account"
            )
        if order.account_id != self._account.account_id:
            raise SimTradeRejectedError(
                "order account_id does not match the bound competition account"
            )
        if order.market_id != US_MARKET_ID:
            raise SimTradeRejectedError(
                f"order market_id must be {US_MARKET_ID}"
            )
        self._check_policy(order)

        args = build_sim_trade_order_args(order, self._account)
        url = f"{SIM_TRADE_BASE_URL}{_order_path(self._account.account_id)}"
        validate_sim_trade_url(url, self._account.account_id)
        request = SimTradeHttpRequest(
            method="POST",
            url=url,
            headers=(
                ("Accept", "application/json"),
                ("Content-Type", "application/json"),
            ),
            body=json.dumps(args, sort_keys=True, separators=(",", ":")),
            timeout_seconds=self._timeout,
            follow_redirects=False,
        )

        self._log.begin(
            order.client_order_id,
            _fingerprint_args(args),
            str(self._clock()),
        )
        try:
            response = self._transport.send(request)
        except Exception:
            self._log.mark_uncertain(order.client_order_id)
            raise
        try:
            order_id = self._parse_response(response, self._account.account_id)
        except SimTradeRejectedError:
            self._log.mark_rejected(order.client_order_id)
            raise
        except Exception:
            self._log.mark_uncertain(order.client_order_id)
            raise
        self._log.mark_submitted(order.client_order_id, order_id)
        return order_id

    def _check_policy(self, order: PaperOrder) -> None:
        if not order.client_order_id:
            raise SimTradeRejectedError("an explicit client_order_id is required")
        if order.order_type != LIMIT_ORDER:
            raise SimTradeRejectedError("only LIMIT paper orders are supported")
        if (
            isinstance(order.quantity, bool)
            or not isinstance(order.quantity, int)
            or order.quantity <= 0
        ):
            raise SimTradeRejectedError("quantity must be a positive integer")
        price = order.limit_price
        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not math.isfinite(price)
            or price <= 0
        ):
            raise SimTradeRejectedError("limit_price must be finite and positive")
        if not _has_supported_price_precision(float(price)):
            raise SimTradeRejectedError(
                f"limit_price must have at most {_MAX_PRICE_DECIMALS} decimals"
            )
        symbol = str(order.symbol).strip().upper()
        if symbol.startswith("US."):
            symbol = symbol[3:]
        if not _SYMBOL_PATTERN.fullmatch(symbol):
            raise SimTradeRejectedError(f"invalid US symbol {order.symbol!r}")
        notional = float(price) * order.quantity
        if notional > self._max_notional + 1e-9:
            raise SimTradeRejectedError(
                f"order notional {notional:.2f} exceeds the broker cap "
                f"{self._max_notional:.2f}"
            )

    def _parse_response(
        self, response: SimTradeHttpResponse, expected_account_id: str
    ) -> str:
        if not isinstance(response, SimTradeHttpResponse):
            raise SimTradeProtocolError(
                "transport must return SimTradeHttpResponse"
            )
        status = response.status_code
        if isinstance(status, bool) or not isinstance(status, int):
            raise SimTradeProtocolError("response status_code must be an integer")
        headers = response.headers
        if not isinstance(headers, Mapping):
            raise SimTradeProtocolError("response headers must be a mapping")
        lowered_headers = {str(key).lower(): str(value) for key, value in headers.items()}
        if 300 <= status < 400 or "location" in lowered_headers:
            raise SimTradeRedirectError(
                f"sim-trade returned a redirect (HTTP {status}); refusing to follow"
            )
        if status in (401, 403):
            raise SimTradeAuthorizationError(
                f"sim-trade rejected the credential (HTTP {status}); no order sent"
            )
        if status in (408, 429) or 500 <= status <= 599:
            raise SimTradeUncertainError(
                f"sim-trade returned HTTP {status}; the order may exist"
            )
        if 200 <= status < 300 and status != 200:
            raise SimTradeUncertainError(
                f"sim-trade returned unexpected HTTP {status}; the order may exist"
            )
        if status != 200:
            raise SimTradeRejectedError(f"sim-trade returned HTTP {status}")

        body = response.body
        if not isinstance(body, str):
            raise SimTradeProtocolError("response body must be a string")
        lowered_body = body.lower()
        for marker in _LIVE_RESPONSE_MARKERS:
            if marker in lowered_body:
                raise SimTradeLivePathError(
                    f"live-order response marker {marker!r} observed on sim-trade; "
                    "halt and inspect the credential"
                )
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise SimTradeProtocolError(
                f"sim-trade response is not valid JSON: {exc}"
            ) from exc
        if not isinstance(payload, Mapping):
            raise SimTradeProtocolError("sim-trade response must be a JSON object")

        ret_code = payload.get("ret_code")
        if isinstance(ret_code, bool) or not isinstance(ret_code, int):
            raise SimTradeProtocolError("sim-trade response is missing ret_code")
        if ret_code != 0:
            detail = str(payload.get("ret_msg") or "").strip()
            error = payload.get("error")
            if isinstance(error, Mapping):
                detail = detail or str(error.get("message") or "").strip()
            if ret_code == -3:
                raise SimTradeRejectedError(
                    f"sim-trade rejected the request (ret_code -3 {detail!r})"
                )
            raise SimTradeUncertainError(
                f"sim-trade returned ret_code {ret_code} ({detail!r}); the server "
                "may not have created the order, so do not resubmit"
            )

        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise SimTradeProtocolError("sim-trade response is missing a data object")
        for key in ("acc_id", "account_id"):
            if key in data and str(data[key]).strip() != expected_account_id:
                raise SimTradeLivePathError(
                    f"sim-trade response echoed {key}={data[key]!r}, expected "
                    f"{expected_account_id!r}"
                )
        order_id = data.get("order_id")
        if not isinstance(order_id, str) or not order_id.strip():
            raise SimTradeUncertainError(
                "sim-trade returned no order_id; treat the outcome as unknown and "
                "reconcile today's orders"
            )
        return order_id.strip()
