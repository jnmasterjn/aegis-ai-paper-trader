from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import utc_now

RESEARCH_SCHEMA_VERSION = 1
DEFAULT_MAX_CATALYST_AGE_HOURS = 72.0
_CLOCK_SKEW = timedelta(minutes=5)
_CLAIM_TYPES = frozenset(
    {"catalyst", "news", "sentiment", "technical", "fundamental", "risk"}
)
_PLACEHOLDER_SOURCES = frozenset(
    {"", "unknown", "n/a", "na", "none", "-", "memory", "model", "llm", "no source"}
)
_FORBIDDEN_KEYS = frozenset(
    {
        "acc_id",
        "account_id",
        "action",
        "broker",
        "broker_order",
        "execute",
        "execution",
        "order",
        "order_intent",
        "order_price",
        "order_requests",
        "orders",
        "qty",
        "quantity",
        "side",
    }
)
_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


class ResearchError(ValueError):
    """Raised when a research brief is malformed or contains order instructions."""


@dataclass(frozen=True)
class ResearchClaim:
    claim_type: str
    statement: str
    source: str
    as_of: str

    def to_dict(self) -> dict[str, str]:
        return {
            "claim_type": self.claim_type,
            "statement": self.statement,
            "source": self.source,
            "as_of": self.as_of,
        }


@dataclass(frozen=True)
class ResearchCandidate:
    symbol: str
    thesis: str
    claims: tuple[ResearchClaim, ...]


@dataclass(frozen=True)
class ResearchRule:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {"rule": self.name, "passed": self.passed, "detail": self.detail}


@dataclass(frozen=True)
class CandidateReview:
    symbol: str
    status: str
    thesis: str
    rules: tuple[ResearchRule, ...]
    claims: tuple[ResearchClaim, ...]

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(
            f"{rule.name}: {rule.detail}" for rule in self.rules if not rule.passed
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "status": self.status,
            "thesis": self.thesis,
            "rules": [rule.to_dict() for rule in self.rules],
            "reasons": list(self.reasons),
            "claims": [claim.to_dict() for claim in self.claims],
        }


@dataclass(frozen=True)
class ResearchAssessment:
    generated_at: str
    source_agent: str
    market_date: str | None
    reviews: tuple[CandidateReview, ...]
    declared_rejections: tuple[dict[str, str], ...]

    @property
    def eligible_symbols(self) -> tuple[str, ...]:
        return tuple(review.symbol for review in self.reviews if review.status == "ELIGIBLE")

    @property
    def rejected_reviews(self) -> tuple[CandidateReview, ...]:
        return tuple(review for review in self.reviews if review.status == "REJECTED")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": RESEARCH_SCHEMA_VERSION,
            "advisory_only": True,
            "orders_sent": 0,
            "generated_at": self.generated_at,
            "source_agent": self.source_agent,
            "market_date": self.market_date,
            "eligible_symbols": list(self.eligible_symbols),
            "rejected_symbols": [review.symbol for review in self.rejected_reviews],
            "reviews": [review.to_dict() for review in self.reviews],
            "declared_rejections": [dict(item) for item in self.declared_rejections],
        }

    def to_log_entry(self, brief_path: str | Path | None = None) -> dict[str, object]:
        entry = self.to_dict()
        entry["type"] = "research_assessment"
        entry["logged_at"] = utc_now()
        if brief_path is not None:
            entry["brief_path"] = str(brief_path)
        return entry


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResearchError(f"{field} must be a non-empty string")
    return value.strip()


def _timestamp(value: object, field: str) -> datetime:
    text = _text(value, field)
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ResearchError(f"{field} must be an ISO-8601 timestamp, got {text!r}") from exc
    if parsed.tzinfo is None:
        raise ResearchError(f"{field} must include a timezone, got {text!r}")
    return parsed.astimezone(timezone.utc)


def _check_no_order_fields(value: object, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            name = str(key).strip().lower()
            if name in _FORBIDDEN_KEYS:
                raise ResearchError(
                    f"{path}.{name} looks like an order instruction; research briefs are "
                    "advisory-only and cannot contain execution fields"
                )
            _check_no_order_fields(item, f"{path}.{name}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            _check_no_order_fields(item, f"{path}[{index}]")


def _parse_claim(raw: object, path: str) -> ResearchClaim:
    if not isinstance(raw, Mapping):
        raise ResearchError(f"{path} must be an object")
    claim_type = _text(raw.get("claim_type"), f"{path}.claim_type").lower()
    if claim_type not in _CLAIM_TYPES:
        allowed = ", ".join(sorted(_CLAIM_TYPES))
        raise ResearchError(f"{path}.claim_type must be one of: {allowed}")
    statement = _text(raw.get("statement"), f"{path}.statement")
    source = _text(raw.get("source"), f"{path}.source")
    if source.lower() in _PLACEHOLDER_SOURCES:
        raise ResearchError(
            f"{path}.source must name a real source, not {source!r}"
        )
    as_of = _text(raw.get("as_of"), f"{path}.as_of")
    _timestamp(as_of, f"{path}.as_of")
    return ResearchClaim(
        claim_type=claim_type,
        statement=statement,
        source=source,
        as_of=as_of,
    )


def _parse_candidate(raw: object, path: str) -> ResearchCandidate:
    if not isinstance(raw, Mapping):
        raise ResearchError(f"{path} must be an object")
    symbol = _text(raw.get("symbol"), f"{path}.symbol").upper()
    if not _SYMBOL_RE.match(symbol):
        raise ResearchError(f"{path}.symbol is not a valid US ticker: {symbol!r}")
    thesis = _text(raw.get("thesis"), f"{path}.thesis")
    claims_raw = raw.get("claims")
    if not isinstance(claims_raw, list) or not claims_raw:
        raise ResearchError(f"{path}.claims must be a non-empty list")
    claims = tuple(
        _parse_claim(item, f"{path}.claims[{index}]")
        for index, item in enumerate(claims_raw)
    )
    return ResearchCandidate(symbol=symbol, thesis=thesis, claims=claims)


def _parse_rejections(raw: object) -> tuple[dict[str, str], ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ResearchError("$.rejections must be a list when provided")
    rejections: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        path = f"$.rejections[{index}]"
        if not isinstance(item, Mapping):
            raise ResearchError(f"{path} must be an object")
        symbol = _text(item.get("symbol"), f"{path}.symbol").upper()
        if not _SYMBOL_RE.match(symbol):
            raise ResearchError(f"{path}.symbol is not a valid US ticker: {symbol!r}")
        if symbol in seen:
            raise ResearchError(f"{path}.symbol duplicates another rejection: {symbol}")
        seen.add(symbol)
        reason = _text(item.get("reason"), f"{path}.reason")
        rejection = {"symbol": symbol, "reason": reason}
        if "source" in item:
            source = _text(item["source"], f"{path}.source")
            if source.lower() in _PLACEHOLDER_SOURCES:
                raise ResearchError(f"{path}.source must name a real source")
            rejection["source"] = source
        rejections.append(rejection)
    return tuple(rejections)


def _review_candidate(
    candidate: ResearchCandidate,
    allowlist: frozenset[str],
    generated_at: datetime,
    max_catalyst_age_hours: float,
) -> CandidateReview:
    catalysts = [
        claim for claim in candidate.claims if claim.claim_type == "catalyst"
    ]
    allowlisted = candidate.symbol in allowlist

    if catalysts:
        ages = [
            generated_at - _timestamp(claim.as_of, "claim.as_of")
            for claim in catalysts
        ]
        fresh_count = sum(
            1
            for age in ages
            if age <= timedelta(hours=max_catalyst_age_hours)
        )
        newest_hours = min(ages).total_seconds() / 3600.0
        freshness = ResearchRule(
            "catalyst_freshness",
            fresh_count > 0,
            f"{fresh_count}/{len(catalysts)} catalyst claim(s) within "
            f"{max_catalyst_age_hours:.1f}h; newest is {newest_hours:.1f}h old",
        )
    else:
        freshness = ResearchRule(
            "catalyst_freshness",
            False,
            "no catalyst claim to assess",
        )

    future_claims = [
        claim
        for claim in candidate.claims
        if _timestamp(claim.as_of, "claim.as_of") > generated_at + _CLOCK_SKEW
    ]
    claim_time = ResearchRule(
        "claim_time",
        not future_claims,
        "all claim timestamps are at or before generated_at"
        if not future_claims
        else f"{len(future_claims)} claim(s) are timestamped after generated_at",
    )

    rules = (
        ResearchRule(
            "allowlist",
            allowlisted,
            f"{candidate.symbol} is in the configured allowlist"
            if allowlisted
            else f"{candidate.symbol} is not in the configured allowlist",
        ),
        ResearchRule(
            "catalyst_present",
            bool(catalysts),
            f"{len(catalysts)} catalyst claim(s)"
            if catalysts
            else "no catalyst claim; research candidates need a sourced catalyst",
        ),
        freshness,
        claim_time,
    )
    status = "ELIGIBLE" if all(rule.passed for rule in rules) else "REJECTED"
    return CandidateReview(
        symbol=candidate.symbol,
        status=status,
        thesis=candidate.thesis,
        rules=rules,
        claims=candidate.claims,
    )


def assess_research_brief(
    raw: object,
    allowlist: Sequence[str] | frozenset[str],
    *,
    max_catalyst_age_hours: float = DEFAULT_MAX_CATALYST_AGE_HOURS,
) -> ResearchAssessment:
    """Validate a research brief and classify candidates without trading.

    The brief is research input, never an execution artifact. Any structural order
    field, missing source, missing timestamp, or non-advisory flag is rejected.
    """
    if max_catalyst_age_hours <= 0:
        raise ResearchError("max_catalyst_age_hours must be positive")
    if not isinstance(raw, Mapping):
        raise ResearchError("research brief must be a JSON object")
    _check_no_order_fields(raw)

    version = raw.get("schema_version")
    if version != RESEARCH_SCHEMA_VERSION:
        raise ResearchError(
            f"$.schema_version must be {RESEARCH_SCHEMA_VERSION}, got {version!r}"
        )
    if raw.get("advisory_only") is not True:
        raise ResearchError("$.advisory_only must be true; research is advisory only")
    source_agent = _text(raw.get("source_agent"), "$.source_agent")
    generated_at_text = _text(raw.get("generated_at"), "$.generated_at")
    generated_at = _timestamp(generated_at_text, "$.generated_at")

    market_date = raw.get("market_date")
    if market_date is not None:
        market_date = _text(market_date, "$.market_date")
        try:
            datetime.strptime(market_date, "%Y-%m-%d")
        except ValueError as exc:
            raise ResearchError("$.market_date must use YYYY-MM-DD") from exc

    candidates_raw = raw.get("candidates")
    if not isinstance(candidates_raw, list):
        raise ResearchError("$.candidates must be a list")
    candidates = tuple(
        _parse_candidate(item, f"$.candidates[{index}]")
        for index, item in enumerate(candidates_raw)
    )
    symbols = [candidate.symbol for candidate in candidates]
    if len(set(symbols)) != len(symbols):
        raise ResearchError("$.candidates contains duplicate symbols")

    declared_rejections = _parse_rejections(raw.get("rejections"))
    declared_symbols = {item["symbol"] for item in declared_rejections}
    overlap = sorted(set(symbols) & declared_symbols)
    if overlap:
        raise ResearchError(
            "symbols cannot be both candidates and declared rejections: "
            + ", ".join(overlap)
        )

    allowed = frozenset(str(symbol).strip().upper() for symbol in allowlist)
    reviews = tuple(
        _review_candidate(candidate, allowed, generated_at, max_catalyst_age_hours)
        for candidate in candidates
    )
    return ResearchAssessment(
        generated_at=generated_at_text,
        source_agent=source_agent,
        market_date=market_date,
        reviews=reviews,
        declared_rejections=declared_rejections,
    )


def load_research_brief(path: str | Path) -> Mapping[str, object]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ResearchError(f"cannot read research brief: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ResearchError(f"research brief is not valid JSON: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise ResearchError("research brief must be a JSON object")
    return raw


def write_research_log(
    path: str | Path, entries: Sequence[Mapping[str, object]]
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
