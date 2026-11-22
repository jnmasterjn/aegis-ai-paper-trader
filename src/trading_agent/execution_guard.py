"""Pre-submission guard for a future execution runner (offline, fail-closed).

Nothing here imports a broker, MCP client, or HTTP library. It composes the
checks that must pass before any order intent may reach a transport:

* execution is explicitly enabled (default: disabled),
* the operator kill switch is clear,
* account, quote, and snapshot timestamps are fresh and timezone-aware,
* the bound account is the verified type-2 competition account,
* a previous submission for the same intent has a terminal outcome.

An unknown order outcome is never retryable: it halts until reconciliation.
See ``docs/autonomy_isolation_plan.md`` for the layers still enforced outside
this process.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path

from .competition import (
    COMPETITION_ACCOUNT_NAME,
    COMPETITION_ACCOUNT_TYPE,
    US_MARKET_ID,
    CompetitionAccount,
)


@dataclass(frozen=True)
class GuardCheck:
    name: str
    passed: bool
    code: str
    detail: str


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    checks: tuple[GuardCheck, ...]

    @property
    def failed(self) -> tuple[GuardCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(f"{check.code}: {check.detail}" for check in self.failed)

    def to_dict(self) -> dict[str, object]:
        return {
            "allowed": self.allowed,
            "checks": [
                {
                    "name": check.name,
                    "passed": check.passed,
                    "code": check.code,
                    "detail": check.detail,
                }
                for check in self.checks
            ],
        }


class KillSwitch:
    """Soft halt: the file's existence blocks new submissions.

    This is an advisory in-process check. A real halt also needs the proxy to
    stop accepting calls and the operator to revoke OAuth; see P3 in the plan.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def engaged(self) -> bool:
        try:
            return self._path.exists()
        except OSError:
            return True

    def check(self) -> GuardCheck:
        if self.engaged():
            return GuardCheck(
                "kill_switch",
                False,
                "KILL_SWITCH_ENGAGED",
                f"operator halt file exists at {self._path}",
            )
        return GuardCheck("kill_switch", True, "KILL_SWITCH_CLEAR", "no halt file present")


class StaleDataGuard:
    """Rejects missing, naive, future-dated, or old timestamps."""

    def __init__(
        self,
        *,
        max_age: timedelta = timedelta(minutes=15),
        max_future_skew: timedelta = timedelta(minutes=1),
    ) -> None:
        if not isinstance(max_age, timedelta) or max_age <= timedelta(0):
            raise ValueError("max_age must be a positive timedelta")
        if not isinstance(max_future_skew, timedelta) or max_future_skew < timedelta(0):
            raise ValueError("max_future_skew must be a non-negative timedelta")
        self._max_age = max_age
        self._max_future_skew = max_future_skew

    def check(self, datasets: Mapping[str, datetime], now: datetime) -> GuardCheck:
        if not isinstance(now, datetime) or now.tzinfo is None:
            return GuardCheck(
                "data_freshness",
                False,
                "CLOCK_INVALID",
                "the current time must be timezone-aware",
            )
        if not datasets:
            return GuardCheck(
                "data_freshness",
                False,
                "DATA_MISSING",
                "no timestamped datasets were supplied",
            )
        invalid: list[str] = []
        future: list[str] = []
        stale: list[str] = []
        for name, timestamp in sorted(datasets.items()):
            if not isinstance(timestamp, datetime) or timestamp.tzinfo is None:
                invalid.append(str(name))
                continue
            age = now - timestamp
            if age < -self._max_future_skew:
                future.append(f"{name} ({age})")
            elif age > self._max_age:
                stale.append(f"{name} ({age})")
        problems: list[str] = []
        if invalid:
            problems.append("missing or naive timestamps: " + ", ".join(invalid))
        if future:
            problems.append("future timestamps: " + ", ".join(future))
        if stale:
            problems.append("older than " + str(self._max_age) + ": " + ", ".join(stale))
        if problems:
            return GuardCheck("data_freshness", False, "STALE_DATA", "; ".join(problems))
        return GuardCheck(
            "data_freshness",
            True,
            "DATA_FRESH",
            f"{len(datasets)} datasets within {self._max_age}",
        )


class OrderOutcome(str, Enum):
    PENDING = "PENDING"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"


class ReconciliationAction(str, Enum):
    POLL = "POLL"
    TERMINAL = "TERMINAL"
    HALT = "HALT"


@dataclass(frozen=True)
class Reconciliation:
    action: ReconciliationAction
    detail: str

    @property
    def terminal(self) -> bool:
        return self.action is ReconciliationAction.TERMINAL

    @property
    def resubmit_allowed(self) -> bool:
        return False


_PENDING_ALIASES = frozenset({"PENDING", "SUBMITTED", "OPEN", "NEW", "WORKING"})
_TERMINAL_ALIASES = frozenset({"FILLED", "CANCELLED", "CANCELED"})


def reconcile_outcome(outcome: str | OrderOutcome) -> Reconciliation:
    """Map a broker order status to a safe local action.

    Unknown or unrecognised statuses halt. Resubmission is never allowed from
    this function, even for a rejection; a retry is a new reviewed intent.
    """
    if isinstance(outcome, OrderOutcome):
        normalised = outcome.value
    elif isinstance(outcome, str):
        normalised = outcome.strip().upper()
    else:
        normalised = ""
    if normalised in _TERMINAL_ALIASES:
        return Reconciliation(ReconciliationAction.TERMINAL, f"terminal outcome {normalised}")
    if normalised == "PARTIALLY_FILLED":
        return Reconciliation(
            ReconciliationAction.POLL,
            "partial fill; poll order detail until terminal and do not resubmit",
        )
    if normalised in _PENDING_ALIASES:
        return Reconciliation(
            ReconciliationAction.POLL,
            f"order is {normalised}; poll order detail until terminal",
        )
    if normalised == "REJECTED":
        return Reconciliation(
            ReconciliationAction.TERMINAL,
            "broker rejected the order; record it and require a new reviewed intent",
        )
    return Reconciliation(
        ReconciliationAction.HALT,
        f"outcome {normalised or '<empty>'!r} is unknown; do not resubmit and reconcile "
        "today's orders against the broker",
    )


class SubmissionGuard:
    """Composes pre-submission checks. Execution stays disabled by default."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        kill_switch: KillSwitch | None = None,
        stale_data: StaleDataGuard | None = None,
    ) -> None:
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if kill_switch is not None and not isinstance(kill_switch, KillSwitch):
            raise TypeError("kill_switch must be a KillSwitch")
        if stale_data is not None and not isinstance(stale_data, StaleDataGuard):
            raise TypeError("stale_data must be a StaleDataGuard")
        self._enabled = enabled
        self._kill_switch = kill_switch
        self._stale_data = stale_data

    def authorize(
        self,
        *,
        datasets: Mapping[str, datetime],
        now: datetime,
        account: CompetitionAccount | None,
        previous_outcome: str | OrderOutcome | None = None,
        client_order_id: str = "",
    ) -> GuardDecision:
        checks: list[GuardCheck] = []
        if self._enabled:
            checks.append(
                GuardCheck("execution_enabled", True, "EXECUTION_ENABLED", "enabled by operator")
            )
        else:
            checks.append(
                GuardCheck(
                    "execution_enabled",
                    False,
                    "EXECUTION_DISABLED",
                    "execution is disabled; no submission path is active",
                )
            )

        if self._kill_switch is None:
            checks.append(
                GuardCheck(
                    "kill_switch",
                    False,
                    "KILL_SWITCH_MISSING",
                    "no operator kill switch is configured",
                )
            )
        else:
            checks.append(self._kill_switch.check())

        if self._stale_data is None:
            checks.append(
                GuardCheck(
                    "data_freshness",
                    False,
                    "STALE_DATA_GUARD_MISSING",
                    "no stale-data guard is configured",
                )
            )
        else:
            checks.append(self._stale_data.check(datasets, now))

        checks.append(_account_check(account))

        if previous_outcome is None:
            checks.append(
                GuardCheck(
                    "previous_outcome",
                    True,
                    "NO_PRIOR_INTENT",
                    "no previous submission for this intent",
                )
            )
        else:
            reconciliation = reconcile_outcome(previous_outcome)
            checks.append(
                GuardCheck(
                    "previous_outcome",
                    reconciliation.terminal,
                    "PREVIOUS_OUTCOME_UNRESOLVED",
                    (
                        f"client_order_id {client_order_id!r}: {reconciliation.detail}"
                        if client_order_id
                        else reconciliation.detail
                    ),
                )
            )

        return GuardDecision(all(check.passed for check in checks), tuple(checks))


def _account_check(account: CompetitionAccount | None) -> GuardCheck:
    if not isinstance(account, CompetitionAccount):
        return GuardCheck(
            "competition_account",
            False,
            "ACCOUNT_UNVERIFIED",
            "a verified competition account is required",
        )
    if (
        account.account_type != COMPETITION_ACCOUNT_TYPE
        or account.market_id != US_MARKET_ID
        or account.name != COMPETITION_ACCOUNT_NAME
        or not account.account_id.strip()
    ):
        return GuardCheck(
            "competition_account",
            False,
            "ACCOUNT_NOT_COMPETITION",
            f"account must be type {COMPETITION_ACCOUNT_TYPE}, market {US_MARKET_ID}, "
            "with the competition title",
        )
    return GuardCheck(
        "competition_account",
        True,
        "ACCOUNT_VERIFIED",
        "type 2 US paper competition account",
    )
