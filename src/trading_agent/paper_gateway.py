"""Isolated paper execution gateway (mocked upstream, exactly two operations).

The gateway runs inside a network-disabled container. It never imports a real
HTTP client: the sim-trade transport is a deterministic mock. It exposes only
``submit_competition_paper_order`` and ``get_order_status``.

It reuses the existing account-bound adapter, broker, risk engine, execution
ledger, freshness guard, kill switch, and reconciliation state machine. Account
state, quotes, order statuses, and transport responses all come from a mounted
mock scenario; nothing reaches Moomoo.

This is the executor inside the boundary. Qoder's direct Moomoo MCP tools are a
separate surface and are not constrained by this container.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .aegis_risk import AegisLimits
from .competition import (
    US_MARKET_ID,
    CompetitionAccountError,
    resolve_competition_account,
)
from .config import DEFAULT_CONFIG_PATH, AgentConfig
from .execution_guard import (
    KillSwitch,
    ReconciliationAction,
    StaleDataGuard,
    reconcile_outcome,
)
from .models import Position, Side
from .paper_execution import (
    LIMIT_ORDER,
    PAPER_CONFIRMATION,
    PaperExecutionAdapter,
    PaperExecutionRequest,
    PaperExecutionUncertainError,
    PaperSubmissionRejectedError,
)
from .risk import RiskContext, RiskEngine
from .sim_trade_broker import (
    SimTradeBroker,
    SimTradeHttpResponse,
)

SUBMIT_OPERATION = "submit_competition_paper_order"
STATUS_OPERATION = "get_order_status"
_OPERATIONS = frozenset({SUBMIT_OPERATION, STATUS_OPERATION})
_SUBMIT_KEYS = frozenset(
    {"op", "client_order_id", "symbol", "side", "quantity", "limit_price", "reason", "account_id"}
)
_STATUS_KEYS = frozenset({"op", "order_id"})
_SUBMIT_MODES = frozenset({"success", "timeout", "server_error", "redirect"})


class GatewayConfigError(ValueError):
    """The scenario, account binding, or gateway state is invalid."""


class GatewayRequestError(ValueError):
    """A request is malformed or outside the two-operation surface."""


@dataclass(frozen=True)
class MockQuote:
    price: float
    as_of: datetime


@dataclass(frozen=True)
class MockScenario:
    now: datetime
    account_retrieved_at: datetime
    accounts: tuple[Mapping[str, object], ...]
    cash: Mapping[str, object]
    positions: tuple[Mapping[str, object], ...]
    quotes: Mapping[str, MockQuote]
    order_status: Mapping[str, str]
    daily_pnl: float
    trades_today: int
    submit_mode: str
    order_id: str

    @classmethod
    def from_mapping(cls, raw: Mapping[str, object]) -> MockScenario:
        if not isinstance(raw, Mapping):
            raise GatewayConfigError("scenario must be a JSON object")
        now = _aware_datetime(raw.get("now"), "now")
        account_retrieved_at = _aware_datetime(
            raw.get("account_retrieved_at"), "account_retrieved_at"
        )
        accounts = raw.get("accounts")
        if not isinstance(accounts, list) or not accounts:
            raise GatewayConfigError("scenario accounts must be a non-empty list")
        if any(not isinstance(item, Mapping) for item in accounts):
            raise GatewayConfigError("scenario accounts must be objects")
        cash = raw.get("cash")
        if not isinstance(cash, Mapping):
            raise GatewayConfigError("scenario cash must be an object")
        positions = raw.get("positions", [])
        if not isinstance(positions, list):
            raise GatewayConfigError("scenario positions must be a list")
        if any(not isinstance(item, Mapping) for item in positions):
            raise GatewayConfigError("scenario positions must be objects")
        quotes_raw = raw.get("quotes")
        if not isinstance(quotes_raw, Mapping) or not quotes_raw:
            raise GatewayConfigError("scenario quotes must be a non-empty object")
        quotes: dict[str, MockQuote] = {}
        for raw_symbol, raw_quote in quotes_raw.items():
            if not isinstance(raw_quote, Mapping):
                raise GatewayConfigError(f"quote for {raw_symbol!r} must be an object")
            price = _finite_float(raw_quote.get("price"), f"quote {raw_symbol} price")
            if price <= 0:
                raise GatewayConfigError(f"quote for {raw_symbol!r} must be positive")
            quotes[str(raw_symbol).upper()] = MockQuote(
                price=price,
                as_of=_aware_datetime(raw_quote.get("as_of"), f"quote {raw_symbol} as_of"),
            )
        statuses_raw = raw.get("order_status", {})
        if not isinstance(statuses_raw, Mapping):
            raise GatewayConfigError("scenario order_status must be an object")
        order_status = {str(key): str(value) for key, value in statuses_raw.items()}
        daily_pnl = _finite_float(raw.get("daily_pnl", 0.0), "daily_pnl")
        trades_today = _non_negative_int(raw.get("trades_today", 0), "trades_today")
        submit_mode = str(raw.get("submit_mode", "success")).strip().lower()
        if submit_mode not in _SUBMIT_MODES:
            raise GatewayConfigError(f"unsupported submit_mode {submit_mode!r}")
        order_id = str(raw.get("order_id", "mock-order-1")).strip()
        if not order_id:
            raise GatewayConfigError("scenario order_id must not be empty")
        return cls(
            now=now,
            account_retrieved_at=account_retrieved_at,
            accounts=tuple(accounts),
            cash=dict(cash),
            positions=tuple(positions),
            quotes=quotes,
            order_status=order_status,
            daily_pnl=daily_pnl,
            trades_today=trades_today,
            submit_mode=submit_mode,
            order_id=order_id,
        )


class MockSimTradeTransport:
    """Deterministic sim-trade transport. No socket, DNS, TLS, or token."""

    def __init__(self, account_id: str, *, mode: str, order_id: str) -> None:
        self._account_id = account_id
        self._mode = mode
        self._order_id = order_id
        self.calls = 0

    def send(self, request):
        self.calls += 1
        if self._mode == "timeout":
            raise TimeoutError("mock upstream timed out after sending")
        if self._mode == "server_error":
            return SimTradeHttpResponse(500, {}, "{}")
        if self._mode == "redirect":
            return SimTradeHttpResponse(
                302, {"Location": "https://mcp.moomoo.com/"}, ""
            )
        payload = {
            "ret_code": 0,
            "ret_msg": "success",
            "data": {"order_id": self._order_id, "acc_id": self._account_id},
        }
        return SimTradeHttpResponse(200, {}, json.dumps(payload))


@dataclass(frozen=True)
class _AccountState:
    equity: float
    cash: float
    positions: Mapping[str, Position]
    prices: Mapping[str, float]


class PaperExecutionGateway:
    def __init__(
        self,
        *,
        expected_account_id: str,
        scenario: Mapping[str, object],
        state_dir: str | Path,
        config_path: str | Path = DEFAULT_CONFIG_PATH,
    ) -> None:
        self._scenario = MockScenario.from_mapping(scenario)
        expected = str(expected_account_id or "").strip()
        if not expected:
            raise GatewayConfigError("an expected competition account id is required")
        try:
            account = resolve_competition_account(self._scenario.accounts)
        except CompetitionAccountError as exc:
            raise GatewayConfigError(f"competition account resolution failed: {exc}") from exc
        if account.account_id != expected:
            raise GatewayConfigError(
                "the scenario competition account does not match the bound account"
            )
        self._account = account
        self._config = AgentConfig.load(config_path)
        self._limits = AegisLimits.load(config_path)
        self._risk = RiskEngine(self._config)
        state = Path(state_dir)
        state.mkdir(parents=True, exist_ok=True)
        self._kill_switch = KillSwitch(state / "HALT")
        self._account_freshness = StaleDataGuard(max_age=timedelta(minutes=15))
        self._quote_freshness = StaleDataGuard(max_age=timedelta(minutes=5))
        self._transport = MockSimTradeTransport(
            account.account_id,
            mode=self._scenario.submit_mode,
            order_id=self._scenario.order_id,
        )
        broker = SimTradeBroker(
            self._transport,
            account,
            max_notional_usd=self._config.starting_cash * self._config.max_order_pct,
            submission_log_path=state / "submissions.json",
            timeout_seconds=5.0,
            clock=lambda: self._scenario.now.isoformat(),
        )
        self._adapter = PaperExecutionAdapter(
            broker,
            self._risk,
            ledger_path=state / "ledger.json",
            duplicate_window_seconds=300.0,
            max_price_deviation_pct=0.02,
            confirmation=PAPER_CONFIRMATION,
            clock=lambda: self._scenario.now.timestamp(),
        )

    @property
    def account_ref(self) -> str:
        return _mask_account(self._account.account_id)

    def handle(self, request: Mapping[str, object]) -> dict[str, object]:
        try:
            if not isinstance(request, Mapping):
                raise GatewayRequestError("request must be a JSON object")
            operation = request.get("op")
            if operation == SUBMIT_OPERATION:
                return self.submit_competition_paper_order(request)
            if operation == STATUS_OPERATION:
                return self.get_order_status(request)
            raise GatewayRequestError(
                f"unknown operation {operation!r}; only {SUBMIT_OPERATION!r} and "
                f"{STATUS_OPERATION!r} are exposed"
            )
        except GatewayRequestError as exc:
            return _error("INVALID_REQUEST", str(exc))
        except Exception as exc:
            return _error(
                "GATEWAY_ERROR",
                f"{type(exc).__name__}: {exc}; do not retry, reconcile first",
                reconcile_required=True,
            )

    def submit_competition_paper_order(
        self, request: Mapping[str, object]
    ) -> dict[str, object]:
        self._require_keys(request, _SUBMIT_KEYS)
        client_order_id = _required_text(request.get("client_order_id"), "client_order_id")
        symbol = _required_text(request.get("symbol"), "symbol").upper()
        if symbol.startswith("US."):
            symbol = symbol[3:]
        side = _side(request.get("side"))
        quantity = _positive_int(request.get("quantity"), "quantity")
        limit_price = _request_float(request.get("limit_price"), "limit_price")
        if limit_price <= 0:
            raise GatewayRequestError("limit_price must be positive")
        reason = str(request.get("reason") or "").strip()
        if request.get("account_id") not in (None, self._account.account_id):
            return _rejected(
                "ACCOUNT_MISMATCH",
                "the request names an account other than the bound competition account",
            )

        kill = self._kill_switch.check()
        if not kill.passed:
            return _rejected(kill.code, kill.detail, check=kill.name)

        account_fresh = self._account_freshness.check(
            {"account_snapshot": self._scenario.account_retrieved_at}, self._scenario.now
        )
        if not account_fresh.passed:
            return _rejected("STALE_DATA", account_fresh.detail, check=account_fresh.name)

        quote = self._scenario.quotes.get(symbol)
        if quote is None:
            return _rejected("NO_QUOTE", f"no mocked quote exists for {symbol}")
        quote_fresh = self._quote_freshness.check({"quote": quote.as_of}, self._scenario.now)
        if not quote_fresh.passed:
            return _rejected("STALE_DATA", quote_fresh.detail, check=quote_fresh.name)

        try:
            state = self._account_state()
        except GatewayConfigError as exc:
            return _rejected("STATE_INVALID", str(exc))

        for held_symbol in state.positions:
            held_quote = self._scenario.quotes[held_symbol]
            held_fresh = self._quote_freshness.check(
                {"quote": held_quote.as_of}, self._scenario.now
            )
            if not held_fresh.passed:
                return _rejected(
                    "STALE_DATA",
                    f"mark for held {held_symbol}: {held_fresh.detail}",
                    check=held_fresh.name,
                )

        order_request_reasons = self._book_reasons(
            symbol=symbol,
            side=side,
            quantity=quantity,
            limit_price=limit_price,
            quote_price=quote.price,
            state=state,
        )
        if order_request_reasons:
            return _rejected("RISK_REJECTED", "; ".join(order_request_reasons))

        reference_price = quote.price
        execution_request = PaperExecutionRequest(
            client_order_id=client_order_id,
            account_id=self._account.account_id,
            market_id=US_MARKET_ID,
            symbol=symbol,
            side=side,
            quantity=quantity,
            limit_price=limit_price,
            reference_price=reference_price,
            reference_as_of=quote.as_of.isoformat(),
            reason=reason,
            order_type=LIMIT_ORDER,
        )
        risk_context = RiskContext(
            equity=state.equity,
            positions=state.positions,
            daily_pnl=self._scenario.daily_pnl,
            trades_today=self._scenario.trades_today,
        )
        try:
            result = self._adapter.execute(
                execution_request,
                self._scenario.accounts,
                risk_context,
                confirm=PAPER_CONFIRMATION,
            )
        except PaperSubmissionRejectedError as exc:
            return _rejected("REJECTED", str(exc))
        except PaperExecutionUncertainError as exc:
            return _uncertain(str(exc))
        except Exception as exc:
            return _uncertain(f"{type(exc).__name__}: {exc}")

        if not result.accepted:
            reason_text = "; ".join(result.reasons) or "the execution adapter rejected the order"
            lowered = reason_text.lower()
            code = (
                "DUPLICATE_OR_UNCERTAIN"
                if any(
                    marker in lowered
                    for marker in (
                        "uncertain",
                        "duplicate",
                        "identical order",
                        "already recorded",
                    )
                )
                else "REJECTED"
            )
            return _rejected(code, reason_text)
        return {
            "ok": True,
            "operation": SUBMIT_OPERATION,
            "account_ref": self.account_ref,
            "client_order_id": result.client_order_id,
            "order_id": result.order_id,
            "submitted": True,
            "risk": {
                "approved": True,
                "reasons": [],
            },
        }

    def get_order_status(self, request: Mapping[str, object]) -> dict[str, object]:
        self._require_keys(request, _STATUS_KEYS)
        order_id = _required_text(request.get("order_id"), "order_id")
        status = self._scenario.order_status.get(order_id)
        if status is None:
            reconciliation = reconcile_outcome("UNKNOWN")
            return {
                "ok": False,
                "operation": STATUS_OPERATION,
                "order_id": order_id,
                "status": "UNKNOWN",
                "action": reconciliation.action.value,
                "reconcile_required": True,
                "resubmit_allowed": False,
                "detail": reconciliation.detail,
            }
        reconciliation = reconcile_outcome(status)
        return {
            "ok": True,
            "operation": STATUS_OPERATION,
            "order_id": order_id,
            "status": status.strip().upper(),
            "action": reconciliation.action.value,
            "reconcile_required": reconciliation.action is not ReconciliationAction.TERMINAL,
            "resubmit_allowed": reconciliation.resubmit_allowed,
            "detail": reconciliation.detail,
        }

    def _account_state(self) -> _AccountState:
        cash = _finite_float(self._scenario.cash.get("total_asset"), "cash.total_asset")
        balance = _finite_float(
            self._scenario.cash.get("balance", cash), "cash.balance"
        )
        if cash <= 0 or balance < 0:
            raise GatewayConfigError("mock cash values are invalid")
        positions: dict[str, Position] = {}
        for item in self._scenario.positions:
            symbol = _scenario_text(item.get("symbol"), "position symbol").upper()
            quantity = _scenario_positive_int(
                item.get("quantity"), f"position {symbol} quantity"
            )
            avg_cost = _finite_float(
                item.get("avg_cost"), f"position {symbol} avg_cost"
            )
            if symbol in positions:
                raise GatewayConfigError(f"duplicate mock position for {symbol}")
            positions[symbol] = Position(symbol=symbol, quantity=quantity, avg_cost=avg_cost)
        prices: dict[str, float] = {}
        for symbol in positions:
            quote = self._scenario.quotes.get(symbol)
            if quote is None:
                raise GatewayConfigError(
                    f"cannot mark position {symbol}: no mocked quote; refusing to size"
                )
            prices[symbol] = quote.price
        return _AccountState(
            equity=cash, cash=balance, positions=positions, prices=prices
        )

    def _book_reasons(
        self,
        *,
        symbol: str,
        side: Side,
        quantity: int,
        limit_price: float,
        quote_price: float,
        state: _AccountState,
    ) -> list[str]:
        """Independent AEGIS book caps computed only from mocked account data."""
        risk_price = max(quote_price, limit_price) if side is Side.BUY else quote_price
        notional = risk_price * quantity
        if side is Side.SELL:
            return []
        reasons: list[str] = []
        if state.equity <= 0:
            reasons.append("account equity must be positive")
            return reasons
        if (
            self._limits.max_trades_per_day > 0
            and self._scenario.trades_today >= self._limits.max_trades_per_day
        ):
            reasons.append(
                f"trade cap reached ({self._scenario.trades_today}/"
                f"{self._limits.max_trades_per_day})"
            )
        if self._scenario.daily_pnl <= -self._limits.daily_loss_pct * state.equity:
            reasons.append(
                f"daily loss {self._scenario.daily_pnl:.2f} reached the "
                f"{self._limits.daily_loss_pct:.1%} new-buy block"
            )
        held = state.positions.get(symbol)
        if held is None and len(state.positions) >= self._limits.max_positions:
            reasons.append(
                f"maximum {self._limits.max_positions} open positions reached"
            )
        gross = sum(
            position.quantity * state.prices[name]
            for name, position in state.positions.items()
        )
        if gross + notional > self._limits.max_gross_exposure_pct * state.equity + 1e-9:
            reasons.append(
                f"projected gross exposure exceeds the "
                f"{self._limits.max_gross_exposure_pct:.1%} cap"
            )
        projected = (held.quantity if held else 0) + quantity
        if projected * risk_price > self._limits.max_position_pct * state.equity + 1e-9:
            reasons.append(
                f"projected position exceeds the {self._limits.max_position_pct:.1%} cap"
            )
        if notional > state.cash + 1e-9:
            reasons.append("insufficient mock cash for the order")
        return reasons

    @staticmethod
    def _require_keys(request: Mapping[str, object], allowed: frozenset[str]) -> None:
        extra = set(request) - allowed
        if extra:
            raise GatewayRequestError(
                "unexpected request fields: " + ", ".join(sorted(str(key) for key in extra))
            )


def _mask_account(account_id: str) -> str:
    tail = account_id[-4:] if len(account_id) >= 4 else account_id
    return f"sim-account ...{tail}"


def _error(
    code: str, detail: str, *, reconcile_required: bool = False
) -> dict[str, object]:
    return {
        "ok": False,
        "code": code,
        "detail": detail,
        "submitted": False,
        "reconcile_required": reconcile_required,
        "resubmit_allowed": False,
    }


def _rejected(
    code: str, detail: str, *, check: str | None = None
) -> dict[str, object]:
    payload: dict[str, object] = {
        "ok": False,
        "operation": SUBMIT_OPERATION,
        "code": code,
        "detail": detail,
        "submitted": False,
        "reconcile_required": False,
    }
    if check is not None:
        payload["check"] = check
    return payload


def _uncertain(detail: str) -> dict[str, object]:
    return {
        "ok": False,
        "operation": SUBMIT_OPERATION,
        "code": "OUTCOME_UNCERTAIN",
        "detail": detail,
        "submitted": False,
        "reconcile_required": True,
        "resubmit_allowed": False,
    }


def _aware_datetime(value: object, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise GatewayConfigError(f"{name} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise GatewayConfigError(f"{name} is not valid ISO-8601: {exc}") from exc
    if parsed.tzinfo is None:
        raise GatewayConfigError(f"{name} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _required_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GatewayRequestError(f"{name} is required")
    return value.strip()


def _scenario_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GatewayConfigError(f"{name} is required")
    return value.strip()


def _request_float(value: object, name: str) -> float:
    try:
        return _finite_float(value, name)
    except GatewayConfigError as exc:
        raise GatewayRequestError(str(exc)) from exc


def _scenario_positive_int(value: object, name: str) -> int:
    try:
        return _positive_int(value, name)
    except GatewayRequestError as exc:
        raise GatewayConfigError(str(exc)) from exc


def _side(value: object) -> Side:
    try:
        return Side(str(value).strip().upper())
    except ValueError as exc:
        raise GatewayRequestError("side must be BUY or SELL") from exc


def _positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise GatewayRequestError(f"{name} must be a positive integer")
    return value


def _non_negative_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GatewayConfigError(f"{name} must be a non-negative integer")
    return value


def _finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GatewayConfigError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise GatewayConfigError(f"{name} must be finite")
    return result
