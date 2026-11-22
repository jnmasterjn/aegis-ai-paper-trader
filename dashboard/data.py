"""Read-only data loading for the AEGIS dashboard.

Standard library only. Nothing here imports Streamlit, performs network I/O,
writes files, or contacts a brokerage.

Every number surfaced by this module is copied from a local artifact:

- ``data/sim_accounts.json``  read-only competition account snapshot
- ``data/market/snapshot-*.json``  timestamped Moomoo MCP quote/candle snapshot
- ``data/aegis_signal_log.jsonl``  AEGIS dry-run audit log
- ``data/decision_log.jsonl``  legacy momentum dry-run log
- ``data/research/*.json``  cloud brief and independent verification registry
- ``data/paper_state.json``  local simulated ledger (absent until a fill is recorded)

The account number is never returned in full; only a masked reference leaves
this module so it cannot leak into a screenshot or a slide.
"""

from __future__ import annotations

import json
import tomllib
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

FRESH_HOURS = 24.0
AGING_HOURS = 72.0
ACCEPTED_CATALYST_STATUSES = frozenset({"VERIFIED", "CORROBORATED"})
COMPETITION_ACCOUNT_TYPE = 2
US_MARKET_ID = 100


@dataclass(frozen=True)
class DatasetStatus:
    name: str
    path: str
    exists: bool
    timestamp: str | None
    age_hours: float | None
    status: str
    note: str


@dataclass(frozen=True)
class Dashboard:
    generated_at: str
    mode: str
    account_ref: str
    account_verified: bool
    account_type: str
    account_retrieved_at: str | None
    equity: float | None
    cash: float | None
    long_market_value: float | None
    realized_pnl: float | None
    positions: tuple[Mapping[str, Any], ...]
    fills: tuple[Mapping[str, Any], ...]
    official_fills: int
    orders_sent: int
    trades_today: int
    gross_exposure_pct: float | None
    latest_run_id: str | None
    latest_run_at: str | None
    latest_run_source: str
    daily_pnl: float | None
    daily_pnl_source: str
    evaluations: tuple[Mapping[str, Any], ...]
    proposals: tuple[Mapping[str, Any], ...]
    rejections: tuple[Mapping[str, Any], ...]
    research_claims: tuple[Mapping[str, Any], ...]
    research_declared_rejections: tuple[Mapping[str, Any], ...]
    verification_counts: Mapping[str, int]
    contradictions: tuple[Mapping[str, Any], ...]
    benchmarks: tuple[Mapping[str, Any], ...]
    limits: tuple[Mapping[str, Any], ...]
    kill_switches: tuple[Mapping[str, Any], ...]
    datasets: tuple[DatasetStatus, ...]
    provenance: tuple[Mapping[str, Any], ...]
    warnings: tuple[str, ...]
    snapshot_series: Mapping[str, tuple[Mapping[str, Any], ...]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_json(path: Path) -> tuple[Any | None, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"missing: {path.name}"
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"unreadable {path.name}: {exc}"


def _read_jsonl(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return rows, [f"missing: {path.name}"]
    except OSError as exc:
        return rows, [f"unreadable {path.name}: {exc}"]
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}:{number}: invalid JSON ({exc.msg})")
            continue
        if isinstance(value, dict):
            rows.append(value)
        else:
            errors.append(f"{path.name}:{number}: expected a JSON object")
    return rows, errors


def parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _age_hours(value: object, now: datetime) -> float | None:
    parsed = parse_timestamp(value)
    if parsed is None:
        return None
    return (now - parsed).total_seconds() / 3600.0


def _freshness(value: object, now: datetime) -> tuple[float | None, str]:
    age = _age_hours(value, now)
    if age is None:
        return None, "UNKNOWN"
    if age < -0.25:
        return age, "CLOCK_SKEW"
    if age <= FRESH_HOURS:
        return age, "FRESH"
    if age <= AGING_HOURS:
        return age, "AGING"
    return age, "STALE"


def _float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return None


def _payload(value: object) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    data = value.get("data")
    return data if isinstance(data, Mapping) else value


def _latest_timestamp(rows: Iterable[Mapping[str, Any]], now: datetime) -> str | None:
    best: tuple[datetime, str] | None = None
    for row in rows:
        stamp = row.get("logged_at") if isinstance(row, Mapping) else None
        parsed = parse_timestamp(stamp)
        if parsed is None or not isinstance(stamp, str):
            continue
        if best is None or parsed > best[0]:
            best = (parsed, stamp)
    return best[1] if best else None


def _number(value: object, digits: int = 4) -> float | None:
    number = _float(value)
    return None if number is None else round(number, digits)


def _mask_account(account_id: object) -> str:
    text = str(account_id or "").strip()
    if not text:
        return "unresolved"
    return f"sim-account ...{text[-4:]}" if len(text) > 4 else "sim-account ..."


def _competition_account(accounts: Iterable[object]) -> Mapping[str, Any] | None:
    matches = [
        account
        for account in accounts
        if isinstance(account, Mapping)
        and _int(account.get("account_type")) == COMPETITION_ACCOUNT_TYPE
        and _int(account.get("market_id")) == US_MARKET_ID
        and "moomoo x qoder" in str(account.get("account_title", "")).lower()
    ]
    return matches[0] if len(matches) == 1 else None


def _load_account(root: Path, now: datetime) -> tuple[Mapping[str, Any] | None, Any, dict[str, Any]]:
    raw, error = _read_json(root / "data/sim_accounts.json")
    result: dict[str, Any] = {
        "ref": _mask_account(None),
        "verified": False,
        "type": "unknown",
        "retrieved_at": None,
        "cash_info": {},
        "positions": (),
        "error": error,
        "timestamp": None,
    }
    if not isinstance(raw, Mapping):
        return None, None, result
    accounts = raw.get("accounts")
    if not isinstance(accounts, list):
        data = raw.get("data")
        accounts = data.get("accounts") if isinstance(data, Mapping) else None
    accounts = accounts if isinstance(accounts, list) else []
    account = _competition_account(accounts)
    verification = raw.get("verification")
    verification = verification if isinstance(verification, Mapping) else {}
    cash_raw = verification.get("cash_info")
    positions_raw = verification.get("positions")
    cash = _payload(cash_raw)
    cash_data = cash
    positions_payload = _payload(positions_raw)
    positions = positions_payload.get("positions")
    positions = tuple(item for item in positions if isinstance(item, Mapping)) if isinstance(
        positions, list
    ) else ()
    result.update(
        {
            "ref": _mask_account(account.get("account_id") if account else None),
            "verified": bool(account) and _float(cash_data.get("total_asset")) is not None,
            "type": "type 2 / US paper competition" if account else "unresolved",
            "retrieved_at": raw.get("retrieved_at"),
            "cash_info": cash_data,
            "positions": positions,
            "timestamp": verification.get("retrieved_at") or raw.get("retrieved_at"),
        }
    )
    return account, cash_data, result


def _load_snapshot(root: Path) -> tuple[Mapping[str, Any] | None, str | None, str | None]:
    directory = root / "data/market"
    candidates: list[tuple[str, str, Path, Mapping[str, Any]]] = []
    for path in sorted(directory.glob("snapshot-*.json")):
        raw, _ = _read_json(path)
        if not isinstance(raw, Mapping):
            continue
        symbols = raw.get("symbols")
        if not isinstance(symbols, Mapping) or not symbols:
            continue
        candidates.append(
            (
                str(raw.get("data_date", "")),
                str(raw.get("quote_retrieved_at", "")),
                path,
                raw,
            )
        )
    if not candidates:
        return None, None, None
    candidates.sort(key=lambda item: (item[0], item[1]))
    _, _, path, raw = candidates[-1]
    return raw, str(path.relative_to(root)), path.name


def _load_paper_state(root: Path) -> tuple[Mapping[str, Any] | None, str | None]:
    raw, error = _read_json(root / "data/paper_state.json")
    return (raw if isinstance(raw, Mapping) else None), error


def _snapshot_symbols(snapshot: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not isinstance(snapshot, Mapping):
        return {}
    symbols = snapshot.get("symbols")
    return symbols if isinstance(symbols, Mapping) else {}


def _marks(snapshot: Mapping[str, Any] | None) -> dict[str, float]:
    marks: dict[str, float] = {}
    for symbol, item in _snapshot_symbols(snapshot).items():
        if not isinstance(item, Mapping):
            continue
        price = _float(item.get("last_price"))
        if price is None or price <= 0:
            continue
        bars = item.get("bars")
        if isinstance(bars, list) and bars and isinstance(bars[-1], Mapping):
            price = _float(bars[-1].get("close")) or price
        marks[str(symbol)] = price
    return marks


def _position_rows(
    paper_state: Mapping[str, Any] | None,
    account_positions: Iterable[Mapping[str, Any]],
    marks: Mapping[str, float],
) -> tuple[list[dict[str, Any]], float]:
    rows: list[dict[str, Any]] = []
    total_market_value = 0.0
    if isinstance(paper_state, Mapping):
        positions = paper_state.get("positions")
        positions = positions if isinstance(positions, Mapping) else {}
        for symbol, item in positions.items():
            if not isinstance(item, Mapping):
                continue
            quantity = _int(item.get("quantity")) or 0
            average = _float(item.get("avg_cost"))
            mark = marks.get(str(symbol))
            value = quantity * mark if mark is not None else (
                quantity * average if average is not None else None
            )
            total_market_value += value or 0.0
            rows.append(
                {
                    "symbol": str(item.get("symbol") or symbol),
                    "quantity": quantity,
                    "avg_cost": average,
                    "mark": mark,
                    "market_value": None if value is None else round(value, 2),
                    "unrealized_pnl": (
                        None
                        if mark is None or average is None
                        else round((mark - average) * quantity, 2)
                    ),
                    "source": "local paper ledger",
                }
            )
        return rows, total_market_value
    for item in account_positions:
        symbol = str(item.get("symbol") or item.get("code") or "")
        quantity = _int(item.get("qty") or item.get("quantity")) or 0
        mark = marks.get(symbol)
        rows.append(
            {
                "symbol": symbol,
                "quantity": quantity,
                "avg_cost": _float(item.get("cost_price") or item.get("avg_cost")),
                "mark": mark,
                "market_value": None if mark is None else round(mark * quantity, 2),
                "unrealized_pnl": None,
                "source": "initial competition snapshot",
            }
        )
    return rows, total_market_value


def _fills(paper_state: Mapping[str, Any] | None, now: datetime) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(paper_state, Mapping):
        return [], 0
    raw = paper_state.get("fills")
    raw = raw if isinstance(raw, list) else []
    rows: list[dict[str, Any]] = []
    today = now.date().isoformat()
    trades_today = 0
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        executed_at = item.get("executed_at")
        parsed = parse_timestamp(executed_at)
        if parsed is not None and parsed.date().isoformat() == today:
            trades_today += 1
        rows.append(
            {
                "symbol": item.get("symbol"),
                "side": item.get("side"),
                "quantity": _int(item.get("quantity")),
                "price": _number(item.get("price")),
                "commission": _number(item.get("commission")),
                "realized_pnl": _number(item.get("realized_pnl")),
                "executed_at": executed_at,
                "provenance": "LOCAL SIMULATED FILL",
            }
        )
    return rows, trades_today


def _latest_run(
    rows: list[dict[str, Any]], source: str
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    runs = [row for row in rows if row.get("type") == "run"]
    if not runs:
        return None, []
    run = max(runs, key=lambda row: parse_timestamp(row.get("logged_at")) or datetime.min.replace(
        tzinfo=timezone.utc
    ))
    run_id = run.get("run_id")
    related = [row for row in rows if run_id is None or row.get("run_id") == run_id]
    stamps = [parse_timestamp(row.get("logged_at")) for row in related]
    stamps = [stamp for stamp in stamps if stamp is not None]
    if stamps:
        newest = max(stamps)
        related = [
            row for row in related if parse_timestamp(row.get("logged_at")) == newest
        ]
    run = dict(run)
    run.setdefault("source", source)
    return run, related


def _normalise_evaluations(related: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    evaluations: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in related:
        if row.get("type") != "evaluation":
            continue
        symbol = str(row.get("symbol", ""))
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        indicators = row.get("indicators")
        indicators = indicators if isinstance(indicators, Mapping) else {}
        metrics = row.get("metrics")
        metrics = metrics if isinstance(metrics, Mapping) else {}
        research = row.get("research")
        research = research if isinstance(research, Mapping) else {}
        research_reasons = research.get("reasons")
        research_reasons = [str(reason) for reason in research_reasons] if isinstance(
            research_reasons, list
        ) else []
        rules = row.get("rules")
        rules = [rule for rule in rules if isinstance(rule, Mapping)] if isinstance(
            rules, list
        ) else []
        failed = [rule for rule in rules if rule.get("passed") is False]
        reasons = row.get("reasons")
        reasons = [str(reason) for reason in reasons] if isinstance(reasons, list) else []
        if not reasons:
            reasons = [
                f"{rule.get('rule')}: {rule.get('detail')}" for rule in failed
            ]
        evaluations.append(
            {
                "symbol": symbol,
                "action": str(row.get("action", "HOLD")),
                "held": bool(row.get("held", False)),
                "close": _number(indicators.get("close") or metrics.get("close")),
                "sma": _number(indicators.get("sma") or metrics.get("sma_fast")),
                "rsi": _number(indicators.get("rsi")),
                "relative_volume": _number(indicators.get("relative_volume")),
                "day_change_pct": _number(
                    indicators.get("day_change_pct") or metrics.get("day_change_pct")
                ),
                "research_posture": research.get("posture"),
                "research_status": research.get("research_status"),
                "tradable_for_long": research.get("tradable_for_long"),
                "research_reasons": tuple(research_reasons[:5]),
                "blocked_at": row.get("blocked_at"),
                "failed_rules": tuple(
                    {
                        "rule": str(rule.get("rule", "")),
                        "detail": str(rule.get("detail", "")),
                    }
                    for rule in failed
                ),
                "reasons": tuple(reasons[:5]),
                "logged_at": row.get("logged_at"),
                "run_id": row.get("run_id"),
            }
        )
    return sorted(evaluations, key=lambda item: item["symbol"])


def _proposals(related: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in related:
        if row.get("type") != "proposal":
            continue
        intent = row.get("order_intent")
        intent = intent if isinstance(intent, Mapping) else {}
        reasons = row.get("reasons")
        rows.append(
            {
                "symbol": row.get("symbol"),
                "side": row.get("side") or row.get("signal"),
                "quantity": _int(row.get("quantity")),
                "reference_price": _number(row.get("reference_price")),
                "approved": bool(row.get("approved_by_risk_engine")),
                "risk_evaluated": bool(row.get("risk_evaluated")),
                "reasons": "; ".join(str(reason) for reason in reasons)
                if isinstance(reasons, list)
                else "",
                "order_sent": bool(intent.get("sent")),
                "logged_at": row.get("logged_at"),
                "provenance": "DRY-RUN PROPOSAL (NOT SENT)",
            }
        )
    return rows


def _rejections(
    related: Iterable[Mapping[str, Any]],
    proposals: Iterable[Mapping[str, Any]],
    evaluations: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for evaluation in evaluations:
        posture = str(evaluation.get("research_posture") or "")
        if posture not in ("RESEARCH_REJECTED", "AVOID"):
            continue
        reasons = evaluation.get("research_reasons") or ()
        rows.append(
            {
                "stage": "research",
                "symbol": evaluation.get("symbol"),
                "action": "no long",
                "reason": "; ".join(str(reason) for reason in reasons)
                if reasons
                else f"research posture {posture}",
                "source": "aegis_signal_log / research gate",
                "logged_at": evaluation.get("logged_at"),
            }
        )
    for row in related:
        if row.get("type") != "signal_rejection":
            continue
        reasons = row.get("reasons")
        rows.append(
            {
                "stage": row.get("gate") or "signal",
                "symbol": row.get("symbol"),
                "action": row.get("action"),
                "reason": "; ".join(str(reason) for reason in reasons)
                if isinstance(reasons, list)
                else str(reasons or ""),
                "source": "aegis_signal_log",
                "logged_at": row.get("logged_at"),
            }
        )
    for proposal in proposals:
        if proposal.get("approved"):
            continue
        rows.append(
            {
                "stage": "risk",
                "symbol": proposal.get("symbol"),
                "action": proposal.get("side"),
                "reason": proposal.get("reasons") or "rejected by the risk engine",
                "source": "aegis_signal_log / risk engine",
                "logged_at": proposal.get("logged_at"),
            }
        )
    return rows


def _research(
    root: Path,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    Mapping[str, int],
    list[dict[str, Any]],
    list[str],
    str | None,
    str | None,
]:
    warnings: list[str] = []
    directory = root / "data/research"
    briefs = sorted(directory.glob("*Brief*.json"))
    registries = sorted(directory.glob("*Verification*.json"))
    brief, brief_error = _read_json(briefs[-1]) if briefs else (None, "missing research brief")
    registry, registry_error = (
        _read_json(registries[-1]) if registries else (None, "missing verification registry")
    )
    brief = brief if isinstance(brief, Mapping) else {}
    registry = registry if isinstance(registry, Mapping) else {}
    if brief_error:
        warnings.append(brief_error)
    if registry_error:
        warnings.append(registry_error)

    verified_claims = registry.get("claims")
    verified_claims = [
        item for item in verified_claims if isinstance(item, Mapping)
    ] if isinstance(verified_claims, list) else []
    by_id = {str(item.get("claim_id")): item for item in verified_claims}

    claims: list[dict[str, Any]] = []
    candidates = brief.get("candidates")
    candidates = [item for item in candidates if isinstance(item, Mapping)] if isinstance(
        candidates, list
    ) else []
    for candidate in candidates:
        symbol = str(candidate.get("symbol", ""))
        raw_claims = candidate.get("claims")
        raw_claims = [item for item in raw_claims if isinstance(item, Mapping)] if isinstance(
            raw_claims, list
        ) else []
        for claim in raw_claims:
            claim_id = str(claim.get("claim_id", ""))
            verification = by_id.get(claim_id, {})
            status = str(verification.get("status", "NOT_VERIFIED"))
            evidence = verification.get("evidence")
            if isinstance(evidence, list):
                evidence_text = "; ".join(str(item) for item in evidence)
            else:
                evidence_text = ""
            claims.append(
                {
                    "symbol": symbol,
                    "claim_id": claim_id,
                    "direction": claim.get("direction"),
                    "material": bool(claim.get("material", False)),
                    "claim_type": claim.get("claim_type"),
                    "status": status,
                    "accepted_catalyst": status in ACCEPTED_CATALYST_STATUSES
                    and claim.get("direction") == "BULLISH"
                    and bool(claim.get("material")),
                    "usable_as_catalyst": bool(verification.get("usable_as_catalyst", False)),
                    "statement": claim.get("statement"),
                    "source": claim.get("source"),
                    "as_of": claim.get("as_of"),
                    "evidence": evidence_text,
                    "notes": verification.get("notes"),
                }
            )

    declared = brief.get("rejections")
    declared_rows = [
        {
            "symbol": item.get("symbol"),
            "reason": item.get("reason"),
            "source": item.get("source"),
            "provenance": "RESEARCH DECLARED REJECTION",
        }
        for item in declared
        if isinstance(item, Mapping)
    ] if isinstance(declared, list) else []

    counts = Counter(str(item.get("status", "UNKNOWN")) for item in verified_claims)
    contradictions = registry.get("contradictions")
    contradiction_rows = [
        dict(item) for item in contradictions if isinstance(item, Mapping)
    ] if isinstance(contradictions, list) else []
    generated_at = brief.get("generated_at") if isinstance(brief.get("generated_at"), str) else None
    verified_at = registry.get("verified_at") if isinstance(
        registry.get("verified_at"), str
    ) else None
    return (
        claims,
        declared_rows,
        dict(counts),
        contradiction_rows,
        warnings,
        generated_at,
        verified_at,
    )


def _benchmarks(snapshot: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    symbols = _snapshot_symbols(snapshot)
    for symbol in ("SPY", "QQQ"):
        item = symbols.get(symbol)
        if not isinstance(item, Mapping):
            continue
        bars = item.get("bars")
        bars = [bar for bar in bars if isinstance(bar, Mapping)] if isinstance(bars, list) else []
        closes = [_float(bar.get("close")) for bar in bars]
        closes = [close for close in closes if close is not None and close > 0]
        if len(closes) < 6:
            continue
        rows.append(
            {
                "symbol": symbol,
                "close": round(closes[-1], 2),
                "one_day_pct": round((closes[-1] / closes[-2] - 1) * 100, 2),
                "five_day_pct": round((closes[-1] / closes[-6] - 1) * 100, 2),
                "data_date": item.get("data_date") or snapshot.get("data_date"),
                "kind": "benchmark price return (stored snapshot)",
            }
        )
    return rows


def _limits(root: Path, observed: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    path = root / "config/agent.toml"
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], ["missing: config/agent.toml"]
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [], [f"unreadable config/agent.toml: {exc}"]
    agent = config.get("agent") if isinstance(config.get("agent"), Mapping) else {}
    aegis = config.get("aegis") if isinstance(config.get("aegis"), Mapping) else {}
    equity = observed.get("equity")
    gross = observed.get("gross_exposure_pct")
    position_weight = observed.get("largest_position_pct")
    rows = [
        {
            "limit": "max open positions",
            "configured": aegis.get("max_positions", agent.get("max_open_positions")),
            "observed": observed.get("position_count"),
            "unit": "positions",
            "scope": "[aegis]",
        },
        {
            "limit": "max single position",
            "configured": aegis.get("max_position_pct", agent.get("max_position_pct")),
            "observed": position_weight,
            "unit": "fraction of equity",
            "scope": "[aegis]",
        },
        {
            "limit": "max gross exposure",
            "configured": aegis.get("max_gross_exposure_pct"),
            "observed": None if gross is None else round(gross / 100, 6),
            "unit": "fraction of equity",
            "scope": "[aegis]",
        },
        {
            "limit": "max one-order notional",
            "configured": agent.get("max_order_pct"),
            "observed": None,
            "unit": "fraction of equity",
            "scope": "[agent]",
        },
        {
            "limit": "daily loss block",
            "configured": aegis.get("daily_loss_pct", agent.get("max_daily_loss_pct")),
            "observed": None,
            "unit": "fraction of equity",
            "scope": "[aegis]",
        },
        {
            "limit": "max trades per day",
            "configured": aegis.get("max_trades_per_day", agent.get("max_trades_per_day")),
            "observed": observed.get("trades_today"),
            "unit": "fills",
            "scope": "[aegis]",
        },
        {
            "limit": "risk budget per trade",
            "configured": aegis.get("risk_budget_pct"),
            "observed": None,
            "unit": "fraction of equity",
            "scope": "[aegis]",
        },
    ]
    if equity is None:
        warnings.append("equity unavailable; fraction-of-equity limits cannot be compared")
    return rows, warnings


def _kill_switches(decision_rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    latest: Mapping[str, Any] | None = None
    latest_stamp: datetime | None = None
    for row in decision_rows:
        if row.get("type") != "run":
            continue
        portfolio = row.get("portfolio")
        if not isinstance(portfolio, Mapping):
            continue
        stamp = parse_timestamp(row.get("logged_at"))
        if stamp is not None and (latest_stamp is None or stamp > latest_stamp):
            latest, latest_stamp = portfolio, stamp
    if latest is None:
        return []
    return [
        {
            "switch": "daily loss kill switch",
            "state": "TRIPPED" if latest.get("daily_loss_kill_switch") else "clear",
            "detail": (
                f"limit {latest.get('daily_loss_limit_pct')}; "
                f"daily P&L {latest.get('daily_pnl')} "
                f"({latest.get('daily_pnl_source')})"
            ),
        },
        {
            "switch": "market kill switch",
            "state": "TRIPPED" if latest.get("market_kill_switch") else "clear",
            "detail": (
                f"{latest.get('market_guard_symbol')} daily change "
                f"{latest.get('market_guard_change_pct')} vs "
                f"{latest.get('market_kill_switch_pct')}"
            ),
        },
    ]


def _series(snapshot: Mapping[str, Any] | None) -> dict[str, tuple[Mapping[str, Any], ...]]:
    result: dict[str, tuple[Mapping[str, Any], ...]] = {}
    for symbol, item in _snapshot_symbols(snapshot).items():
        if not isinstance(item, Mapping):
            continue
        bars = item.get("bars")
        bars = [bar for bar in bars if isinstance(bar, Mapping)] if isinstance(bars, list) else []
        if not bars:
            continue
        result[str(symbol)] = tuple(
            {
                "date": bar.get("date"),
                "close": _float(bar.get("close")),
            }
            for bar in bars[-90:]
            if bar.get("date") and _float(bar.get("close")) is not None
        )
    return result


def _provenance(
    fills: Iterable[Mapping[str, Any]],
    evaluations: Iterable[Mapping[str, Any]],
    proposals: Iterable[Mapping[str, Any]],
    claims: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    return [
        {
            "category": "OFFICIAL COMPETITION FILLS",
            "count": 0,
            "source": "none - no execution path is wired",
            "meaning": "No order has ever been sent to Moomoo. Do not read any number here as performance.",
        },
        {
            "category": "LOCAL SIMULATED FILLS",
            "count": len(list(fills)),
            "source": "data/paper_state.json",
            "meaning": "Local ledger fills only; recorded by the offline paper broker after manual approval.",
        },
        {
            "category": "DRY-RUN DECISIONS",
            "count": len(list(evaluations)) + len(list(proposals)),
            "source": "data/aegis_signal_log.jsonl",
            "meaning": "Evaluations and proposals. Proposals carry order_intent.sent = false.",
        },
        {
            "category": "RESEARCH CLAIMS",
            "count": len(list(claims)),
            "source": "data/research/",
            "meaning": "Advisory claims joined to an independent verification status. Not trades.",
        },
        {
            "category": "SYNTHETIC TEST ROWS",
            "count": 0,
            "source": "tests/ (excluded from this dashboard)",
            "meaning": "Unit tests use synthetic data only. Test fixtures are never displayed as results.",
        },
    ]


def load_dashboard(root: str | Path, *, now: datetime | None = None) -> Dashboard:
    root = Path(root).resolve()
    now = now or datetime.now(timezone.utc)
    warnings: list[str] = []

    _, cash_info, account = _load_account(root, now)
    cash_info = cash_info or {}
    snapshot, snapshot_path, snapshot_name = _load_snapshot(root)
    paper_state, paper_error = _load_paper_state(root)
    aegis_rows, aegis_errors = _read_jsonl(root / "data/aegis_signal_log.jsonl")
    decision_rows, decision_errors = _read_jsonl(root / "data/decision_log.jsonl")
    warnings.extend(aegis_errors)
    warnings.extend(decision_errors)
    if snapshot is None:
        warnings.append("no validated market snapshot found in data/market/")

    marks = _marks(snapshot)
    positions, position_value = _position_rows(
        paper_state, account["positions"], marks
    )
    fills, trades_today = _fills(paper_state, now)
    if paper_error and paper_state is None and "missing" not in str(paper_error):
        warnings.append(paper_error)
    if not fills:
        warnings.append(
            "no simulated fills recorded; this dashboard shows decisions, not returns"
        )

    if paper_state is not None:
        cash = _float(paper_state.get("cash"))
        equity = None if cash is None else round(cash + position_value, 2)
        realized = _float(paper_state.get("realized_pnl"))
        source_label = "local paper ledger (data/paper_state.json)"
    else:
        cash = _float(cash_info.get("balance"))
        equity = _float(cash_info.get("total_asset"))
        if equity is None and cash is not None:
            equity = round(cash + (_float(cash_info.get("long_mv")) or 0.0), 2)
        realized = None
        source_label = "initial competition snapshot (point-in-time; no fills yet)"

    long_value = _float(cash_info.get("long_mv"))
    if long_value is None and positions:
        long_value = round(position_value, 2)

    run, related = _latest_run(aegis_rows, "aegis_signal_log")
    if run is None:
        run, related = _latest_run(decision_rows, "decision_log")
    if run is None:
        warnings.append("no dry-run log found; decision tables will be empty")
    evaluations = _normalise_evaluations(related)
    proposals = _proposals(related)
    rejections = _rejections(related, proposals, evaluations)
    summary = next(
        (row for row in related if row.get("type") == "summary"),
        {},
    )
    orders_sent = _int(summary.get("orders_sent") if isinstance(summary, Mapping) else None)
    if orders_sent is None:
        orders_sent = _int(run.get("orders_sent") if run else None)
    orders_sent = orders_sent or 0
    if orders_sent:
        warnings.append(f"log reports orders_sent={orders_sent}; investigate before trusting this dashboard")
    if any(proposal.get("order_sent") for proposal in proposals):
        warnings.append("a dry-run proposal is marked order_intent.sent = true; investigate")

    research_claims, declared_rejections, verification_counts, contradictions, research_warnings, brief_at, registry_at = _research(root)
    warnings.extend(research_warnings)
    benchmarks = _benchmarks(snapshot)
    largest_position_pct = None
    if equity and positions:
        largest = max(
            (row.get("market_value") or 0.0) / equity for row in positions
        )
        largest_position_pct = round(largest, 6)
    gross_exposure_pct = None
    if equity and equity > 0:
        gross_exposure_pct = round(position_value / equity * 100, 4)
    daily_pnl = None
    daily_pnl_source = "not available"
    portfolio_run, _ = _latest_run(decision_rows, "decision_log")
    portfolio = (
        portfolio_run.get("portfolio") if isinstance(portfolio_run, Mapping) else None
    )
    if isinstance(portfolio, Mapping):
        daily_pnl = _float(portfolio.get("daily_pnl"))
        daily_pnl_source = str(
            portfolio.get("daily_pnl_source", "reported by the dry run")
        )
    limits, limit_warnings = _limits(
        root,
        {
            "equity": equity,
            "position_count": len(positions),
            "gross_exposure_pct": gross_exposure_pct,
            "largest_position_pct": largest_position_pct,
            "trades_today": trades_today,
        },
    )
    warnings.extend(limit_warnings)
    kill_switches = _kill_switches(decision_rows)
    series = _series(snapshot)

    fill_stamps = [
        parse_timestamp(fill.get("executed_at"))
        for fill in fills
        if parse_timestamp(fill.get("executed_at")) is not None
    ]
    ledger_at = max(fill_stamps).isoformat() if fill_stamps else None

    dataset_specs = [
        (
            "competition account snapshot",
            f"data/{'sim_accounts.json'}",
            account.get("timestamp"),
            account.get("error") or "read-only account list and initial cash check",
        ),
        (
            "market snapshot (quotes)",
            snapshot_path or "data/market/",
            snapshot.get("quote_retrieved_at") if isinstance(snapshot, Mapping) else None,
            (
                f"session {snapshot.get('data_date')}; {snapshot.get('market_state', 'state n/a')}"
                if isinstance(snapshot, Mapping)
                else "not found"
            ),
        ),
        (
            "market snapshot (candles)",
            snapshot_path or "data/market/",
            snapshot.get("kline_retrieved_at") if isinstance(snapshot, Mapping) else None,
            "daily bars used for indicators and benchmark context",
        ),
        (
            "AEGIS dry-run log",
            "data/aegis_signal_log.jsonl",
            _latest_timestamp(aegis_rows, now),
            f"{len(aegis_rows)} rows; read-only audit trail",
        ),
        (
            "legacy dry-run log",
            "data/decision_log.jsonl",
            _latest_timestamp(decision_rows, now),
            f"{len(decision_rows)} rows; momentum dry run",
        ),
        (
            "research brief",
            "data/research/",
            brief_at,
            "advisory cloud research; every claim needs a source",
        ),
        (
            "verification registry",
            "data/research/",
            registry_at,
            "independent claim statuses; gates long entries",
        ),
        (
            "local paper fills",
            "data/paper_state.json",
            ledger_at,
            "absent until a fill is recorded; not competition performance",
        ),
    ]
    datasets: list[DatasetStatus] = []
    for name, path, timestamp, note in dataset_specs:
        age, status = _freshness(timestamp, now)
        expected_empty = name == "local paper fills" and not fills
        if status in ("STALE", "CLOCK_SKEW") or (status == "UNKNOWN" and not expected_empty):
            warnings.append(f"{name}: data freshness is {status.lower()}")
        datasets.append(
            DatasetStatus(
                name=name,
                path=path,
                exists=(root / path).exists(),
                timestamp=str(timestamp) if timestamp else None,
                age_hours=None if age is None else round(age, 1),
                status=status,
                note=note,
            )
        )

    if account.get("error") and "missing" in str(account.get("error")):
        warnings.append("competition account snapshot missing; equity is not verified")
    if account["ref"] == "unresolved":
        warnings.append("competition account could not be uniquely resolved; refusing to guess")

    provisional = _provenance(fills, evaluations, proposals, research_claims)
    return Dashboard(
        generated_at=now.isoformat(timespec="seconds"),
        mode="DRY-RUN ONLY - 0 OFFICIAL ORDERS SENT",
        account_ref=account["ref"],
        account_verified=bool(account["verified"]),
        account_type=account["type"],
        account_retrieved_at=account.get("retrieved_at"),
        equity=equity,
        cash=cash,
        long_market_value=long_value,
        realized_pnl=realized,
        positions=tuple(positions),
        fills=tuple(fills),
        official_fills=0,
        orders_sent=orders_sent,
        trades_today=trades_today,
        gross_exposure_pct=gross_exposure_pct,
        latest_run_id=str(run.get("run_id")) if isinstance(run, Mapping) and run.get("run_id") else None,
        latest_run_at=str(run.get("logged_at")) if isinstance(run, Mapping) and run.get("logged_at") else None,
        latest_run_source=str(run.get("source")) if isinstance(run, Mapping) else "none",
        daily_pnl=daily_pnl,
        daily_pnl_source=daily_pnl_source,
        evaluations=tuple(evaluations),
        proposals=tuple(proposals),
        rejections=tuple(rejections),
        research_claims=tuple(research_claims),
        research_declared_rejections=tuple(declared_rejections),
        verification_counts=verification_counts,
        contradictions=tuple(contradictions),
        benchmarks=tuple(benchmarks),
        limits=tuple(limits),
        kill_switches=tuple(kill_switches),
        datasets=tuple(datasets),
        provenance=tuple(provisional),
        warnings=tuple(dict.fromkeys(warnings)),
        snapshot_series=series,
    )
