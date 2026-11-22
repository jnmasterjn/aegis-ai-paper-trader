from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

COMPETITION_ACCOUNT_NAME = "Moomoo x Qoder AI Paper Trading Agent Challenge"
COMPETITION_ACCOUNT_TYPE = 2
US_MARKET_ID = 100
INITIAL_CASH_USD = 100_000.00


class CompetitionAccountError(LookupError):
    """Raised when the competition paper account cannot be uniquely identified."""


@dataclass(frozen=True)
class CompetitionAccount:
    account_id: str
    name: str
    account_type: int
    market_id: int

    def to_dict(self) -> dict[str, object]:
        return {
            "account_id": self.account_id,
            "name": self.name,
            "account_type": self.account_type,
            "market_id": self.market_id,
        }

    def target_fields(self) -> dict[str, object]:
        """Fields a future sim_trade_* order would carry after re-resolution."""
        return {"acc_id": self.account_id, "market": self.market_id}


@dataclass(frozen=True)
class AccountSnapshot:
    source: str
    retrieved_at: str
    accounts: tuple[Mapping[str, object], ...]
    cash_info: Mapping[str, object] | None = None
    positions: Mapping[str, object] | None = None


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class InitialStateReport:
    ok: bool
    checks: tuple[Check, ...]
    total_asset: float | None
    long_market_value: float | None
    position_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "initial_only": True,
            "note": (
                "The 100,000 USD balance and empty positions are an initial-state "
                "check only; they are not permanent conditions after trading starts."
            ),
            "total_asset": self.total_asset,
            "long_market_value": self.long_market_value,
            "position_count": self.position_count,
            "checks": [
                {"check": check.name, "passed": check.passed, "detail": check.detail}
                for check in self.checks
            ],
        }


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return None


def _as_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _payload(raw: Mapping[str, object] | None) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        return {}
    data = raw.get("data")
    return data if isinstance(data, Mapping) else raw


def resolve_competition_account(
    accounts: Sequence[Mapping[str, object]],
    *,
    name: str = COMPETITION_ACCOUNT_NAME,
    account_type: int = COMPETITION_ACCOUNT_TYPE,
    market_id: int = US_MARKET_ID,
) -> CompetitionAccount:
    """Return the single account matching name + type + market, or raise.

    There is deliberately no fallback: a missing or ambiguous match is an error.
    """
    matches: list[CompetitionAccount] = []
    for raw in accounts:
        if not isinstance(raw, Mapping):
            continue
        account_id = str(raw.get("account_id", "")).strip()
        title = str(raw.get("account_title", "")).strip()
        resolved_type = _as_int(raw.get("account_type"))
        resolved_market = _as_int(raw.get("market_id"))
        if not account_id:
            continue
        if title != name or resolved_type != account_type or resolved_market != market_id:
            continue
        matches.append(
            CompetitionAccount(
                account_id=account_id,
                name=title,
                account_type=resolved_type,
                market_id=resolved_market,
            )
        )

    if not matches:
        raise CompetitionAccountError(
            f"no account matched name={name!r}, account_type={account_type}, "
            f"market_id={market_id}; refusing to fall back to another paper account"
        )
    if len(matches) != 1:
        ids = ", ".join(sorted(match.account_id for match in matches))
        raise CompetitionAccountError(
            f"ambiguous competition account match ({len(matches)}): {ids}"
        )
    return matches[0]


def load_account_snapshot(path: str | Path) -> AccountSnapshot:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise CompetitionAccountError(f"cannot read account snapshot: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise CompetitionAccountError(f"account snapshot is not valid JSON: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise CompetitionAccountError("account snapshot must be a JSON object")

    accounts = raw.get("accounts")
    if accounts is None:
        accounts = _payload(raw.get("data")).get("accounts")
    if not isinstance(accounts, list):
        raise CompetitionAccountError("account snapshot is missing an accounts list")

    source = str(raw.get("source", "")).strip()
    retrieved_at = str(raw.get("retrieved_at", "")).strip()
    if not source or not retrieved_at:
        raise CompetitionAccountError(
            "account snapshot must record source and retrieved_at for audit"
        )

    verification = raw.get("verification")
    verification = verification if isinstance(verification, Mapping) else {}
    cash_info = verification.get("cash_info")
    positions = verification.get("positions")
    return AccountSnapshot(
        source=source,
        retrieved_at=retrieved_at,
        accounts=tuple(item for item in accounts if isinstance(item, Mapping)),
        cash_info=cash_info if isinstance(cash_info, Mapping) else None,
        positions=positions if isinstance(positions, Mapping) else None,
    )


def verify_initial_account_state(
    account: CompetitionAccount,
    cash_info: Mapping[str, object] | None,
    position_list: Mapping[str, object] | None,
    *,
    expected_cash: float = INITIAL_CASH_USD,
    tolerance: float = 0.01,
) -> InitialStateReport:
    """Check the documented opening state. This is a point-in-time check only."""
    cash = _payload(cash_info)
    positions = _payload(position_list).get("positions")
    position_items = positions if isinstance(positions, list) else []

    total_asset = _as_float(cash.get("total_asset"))
    balance = _as_float(cash.get("balance"))
    long_mv = _as_float(cash.get("long_mv"))

    checks = [
        Check(
            "account_identity",
            account.account_type == COMPETITION_ACCOUNT_TYPE
            and account.market_id == US_MARKET_ID,
            f"{account.name} (id {account.account_id}, type {account.account_type}, "
            f"market {account.market_id})",
        ),
        Check(
            "total_asset",
            total_asset is not None and abs(total_asset - expected_cash) <= tolerance,
            f"total_asset={total_asset} expected={expected_cash} tolerance={tolerance}",
        ),
        Check(
            "cash_balance",
            balance is not None and abs(balance - expected_cash) <= tolerance,
            f"balance={balance} expected={expected_cash} tolerance={tolerance}",
        ),
        Check(
            "no_long_market_value",
            long_mv is not None and abs(long_mv) <= tolerance,
            f"long_mv={long_mv}",
        ),
        Check("no_positions", len(position_items) == 0, f"positions={len(position_items)}"),
    ]
    return InitialStateReport(
        ok=all(check.passed for check in checks),
        checks=tuple(checks),
        total_asset=total_asset,
        long_market_value=long_mv,
        position_count=len(position_items),
    )
