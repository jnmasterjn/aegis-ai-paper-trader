from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .research import ResearchAssessment

VERIFICATION_SCHEMA_VERSION = 1
ACCEPTED_STATUSES = frozenset({"VERIFIED", "CORROBORATED"})
STATUSES = frozenset(
    {
        "VERIFIED",
        "CORROBORATED",
        "SINGLE_SOURCE",
        "REPORTED_UNCONFIRMED",
        "ALLEGED_UNVERIFIED",
        "CONTRADICTED",
        "UNVERIFIABLE",
    }
)
DIRECTIONS = frozenset({"BULLISH", "BEARISH", "NEUTRAL"})
CONTRADICTION_STATUSES = frozenset({"RESOLVED", "UNRESOLVED"})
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
_SYMBOL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")


class VerificationError(ValueError):
    """Raised when a verification registry is malformed or inconsistent."""


def _check_no_order_fields(value: object, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            name = str(key).strip().lower()
            if name in _FORBIDDEN_KEYS:
                raise VerificationError(
                    f"{path}.{name} looks like an order instruction; verification "
                    "registries are advisory-only"
                )
            _check_no_order_fields(item, f"{path}.{name}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            _check_no_order_fields(item, f"{path}[{index}]")


@dataclass(frozen=True)
class VerifiedClaim:
    claim_id: str
    symbol: str
    status: str
    direction: str
    material: bool
    usable_as_catalyst: bool
    statement: str
    evidence: tuple[str, ...]
    verifier_as_of: str

    def to_dict(self) -> dict[str, object]:
        return {
            "claim_id": self.claim_id,
            "symbol": self.symbol,
            "status": self.status,
            "direction": self.direction,
            "material": self.material,
            "usable_as_catalyst": self.usable_as_catalyst,
            "statement": self.statement,
            "evidence": list(self.evidence),
            "verifier_as_of": self.verifier_as_of,
        }


@dataclass(frozen=True)
class Contradiction:
    topic: str
    status: str
    resolution: str
    sources: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "topic": self.topic,
            "status": self.status,
            "resolution": self.resolution,
            "sources": list(self.sources),
        }


@dataclass(frozen=True)
class SymbolVerdict:
    symbol: str
    research_status: str
    posture: str
    tradable_for_long: bool
    reasons: tuple[str, ...]
    accepted_bullish: tuple[str, ...]
    accepted_bearish: tuple[str, ...]
    unresolved: tuple[str, ...]
    contradicted: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "research_status": self.research_status,
            "posture": self.posture,
            "tradable_for_long": self.tradable_for_long,
            "reasons": list(self.reasons),
            "accepted_bullish": list(self.accepted_bullish),
            "accepted_bearish": list(self.accepted_bearish),
            "unresolved": list(self.unresolved),
            "contradicted": list(self.contradicted),
        }


@dataclass(frozen=True)
class VerificationAssessment:
    report_id: str
    verified_at: str
    claims: tuple[VerifiedClaim, ...]
    contradictions: tuple[Contradiction, ...]
    verdicts: tuple[SymbolVerdict, ...]

    def verdict_for(self, symbol: str) -> SymbolVerdict | None:
        return next(
            (item for item in self.verdicts if item.symbol == symbol.upper()), None
        )

    @property
    def long_eligible_symbols(self) -> tuple[str, ...]:
        return tuple(item.symbol for item in self.verdicts if item.tradable_for_long)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": VERIFICATION_SCHEMA_VERSION,
            "report_id": self.report_id,
            "verified_at": self.verified_at,
            "accepted_statuses": sorted(ACCEPTED_STATUSES),
            "claims": [claim.to_dict() for claim in self.claims],
            "contradictions": [item.to_dict() for item in self.contradictions],
            "verdicts": [verdict.to_dict() for verdict in self.verdicts],
            "long_eligible_symbols": list(self.long_eligible_symbols),
            "orders_sent": 0,
            "advisory_only": True,
        }


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VerificationError(f"{field} must be a non-empty string")
    return value.strip()


def _timestamp(value: object, field: str) -> datetime:
    text = _text(value, field)
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise VerificationError(
            f"{field} must be an ISO-8601 timestamp, got {text!r}"
        ) from exc
    if parsed.tzinfo is None:
        raise VerificationError(f"{field} must include a timezone, got {text!r}")
    return parsed.astimezone(timezone.utc)


def _symbol(value: object, field: str) -> str:
    symbol = _text(value, field).upper()
    if not symbol or any(char not in _SYMBOL_CHARS for char in symbol):
        raise VerificationError(f"{field} is not a valid US ticker: {symbol!r}")
    return symbol


def _claim(raw: object, index: int) -> VerifiedClaim:
    path = f"$.claims[{index}]"
    if not isinstance(raw, Mapping):
        raise VerificationError(f"{path} must be an object")
    status = _text(raw.get("status"), f"{path}.status").upper()
    if status not in STATUSES:
        raise VerificationError(
            f"{path}.status must be one of: {', '.join(sorted(STATUSES))}"
        )
    direction = _text(raw.get("direction"), f"{path}.direction").upper()
    if direction not in DIRECTIONS:
        raise VerificationError(
            f"{path}.direction must be one of: {', '.join(sorted(DIRECTIONS))}"
        )
    material = raw.get("material")
    if not isinstance(material, bool):
        raise VerificationError(f"{path}.material must be true or false")
    usable = raw.get("usable_as_catalyst")
    if not isinstance(usable, bool):
        raise VerificationError(f"{path}.usable_as_catalyst must be true or false")
    if usable and (status not in ACCEPTED_STATUSES or direction != "BULLISH"):
        raise VerificationError(
            f"{path}.usable_as_catalyst requires an accepted status and BULLISH direction"
        )
    evidence_raw = raw.get("evidence")
    if not isinstance(evidence_raw, list) or not evidence_raw:
        raise VerificationError(f"{path}.evidence must be a non-empty list")
    evidence = tuple(
        _text(item, f"{path}.evidence[{position}]")
        for position, item in enumerate(evidence_raw)
    )
    verifier_as_of = _text(raw.get("verifier_as_of"), f"{path}.verifier_as_of")
    _timestamp(verifier_as_of, f"{path}.verifier_as_of")
    return VerifiedClaim(
        claim_id=_text(raw.get("claim_id"), f"{path}.claim_id"),
        symbol=_symbol(raw.get("symbol"), f"{path}.symbol"),
        status=status,
        direction=direction,
        material=material,
        usable_as_catalyst=usable,
        statement=_text(raw.get("statement"), f"{path}.statement"),
        evidence=evidence,
        verifier_as_of=verifier_as_of,
    )


def _contradiction(raw: object, index: int) -> Contradiction:
    path = f"$.contradictions[{index}]"
    if not isinstance(raw, Mapping):
        raise VerificationError(f"{path} must be an object")
    status = _text(raw.get("status"), f"{path}.status").upper()
    if status not in CONTRADICTION_STATUSES:
        raise VerificationError(
            f"{path}.status must be one of: {', '.join(sorted(CONTRADICTION_STATUSES))}"
        )
    sources_raw = raw.get("sources")
    if not isinstance(sources_raw, list) or not sources_raw:
        raise VerificationError(f"{path}.sources must be a non-empty list")
    sources = tuple(
        _text(item, f"{path}.sources[{position}]")
        for position, item in enumerate(sources_raw)
    )
    return Contradiction(
        topic=_text(raw.get("topic"), f"{path}.topic"),
        status=status,
        resolution=_text(raw.get("resolution"), f"{path}.resolution"),
        sources=sources,
    )


def _verdict(
    symbol: str,
    research: ResearchAssessment,
    claims: Sequence[VerifiedClaim],
) -> SymbolVerdict:
    review = next(
        (item for item in research.reviews if item.symbol == symbol), None
    )
    declared = next(
        (
            item
            for item in research.declared_rejections
            if item.get("symbol") == symbol
        ),
        None,
    )
    if review is not None:
        research_status = review.status
    elif declared is not None:
        research_status = "DECLARED_REJECTION"
    else:
        research_status = "NOT_ASSESSED"
    relevant = [claim for claim in claims if claim.symbol == symbol and claim.material]
    accepted_bullish = tuple(
        claim.claim_id
        for claim in relevant
        if claim.usable_as_catalyst
        and claim.status in ACCEPTED_STATUSES
        and claim.direction == "BULLISH"
    )
    accepted_bearish = tuple(
        claim.claim_id
        for claim in relevant
        if claim.status in ACCEPTED_STATUSES and claim.direction == "BEARISH"
    )
    unresolved = tuple(
        claim.claim_id
        for claim in relevant
        if claim.status not in ACCEPTED_STATUSES
        and claim.status != "CONTRADICTED"
    )
    contradicted = tuple(
        claim.claim_id for claim in relevant if claim.status == "CONTRADICTED"
    )
    reasons: list[str] = []
    if research_status == "REJECTED":
        reasons.append(
            "research gate rejected the candidate; only fresh, validated research is eligible"
        )
    elif research_status == "DECLARED_REJECTION":
        reasons.append(
            "research declared rejection: " + str(declared.get("reason", "no reason"))
        )
    elif research_status == "NOT_ASSESSED":
        reasons.append("symbol is not covered by the research brief")
    if accepted_bearish:
        reasons.append("verified bearish catalysts: " + ", ".join(accepted_bearish))
    if unresolved:
        reasons.append("material claims remain unresolved: " + ", ".join(unresolved))
    if contradicted:
        reasons.append("material claims are contradicted: " + ", ".join(contradicted))
    if research_status == "ELIGIBLE" and not accepted_bullish:
        reasons.append("no accepted bullish catalyst after independent verification")

    if (
        research_status == "ELIGIBLE"
        and accepted_bullish
        and not accepted_bearish
        and not unresolved
        and not contradicted
    ):
        posture = "LONG_ELIGIBLE"
        reasons = ["fresh research and an independently accepted bullish catalyst"]
    elif research_status == "REJECTED":
        posture = "RESEARCH_REJECTED"
    elif research_status == "DECLARED_REJECTION":
        posture = "DECLARED_REJECTION"
    elif research_status == "NOT_ASSESSED":
        posture = "NOT_ASSESSED"
    elif accepted_bearish or unresolved or contradicted:
        posture = "AVOID"
    else:
        posture = "INSUFFICIENT_EVIDENCE"
    return SymbolVerdict(
        symbol=symbol,
        research_status=research_status,
        posture=posture,
        tradable_for_long=posture == "LONG_ELIGIBLE",
        reasons=tuple(reasons),
        accepted_bullish=accepted_bullish,
        accepted_bearish=accepted_bearish,
        unresolved=unresolved,
        contradicted=contradicted,
    )


def assess_verification(
    raw: object,
    *,
    research: ResearchAssessment,
    symbols: Sequence[str] | frozenset[str],
) -> VerificationAssessment:
    if not isinstance(raw, Mapping):
        raise VerificationError("verification registry must be a JSON object")
    _check_no_order_fields(raw)
    version = raw.get("schema_version")
    if version != VERIFICATION_SCHEMA_VERSION:
        raise VerificationError(
            f"$.schema_version must be {VERIFICATION_SCHEMA_VERSION}, got {version!r}"
        )
    claims_raw = raw.get("claims")
    if not isinstance(claims_raw, list):
        raise VerificationError("$.claims must be a list")
    claims = tuple(_claim(item, index) for index, item in enumerate(claims_raw))
    claim_ids = [claim.claim_id for claim in claims]
    if len(set(claim_ids)) != len(claim_ids):
        raise VerificationError("$.claims contains duplicate claim_id values")

    contradictions_raw = raw.get("contradictions", [])
    if not isinstance(contradictions_raw, list):
        raise VerificationError("$.contradictions must be a list")
    contradictions = tuple(
        _contradiction(item, index)
        for index, item in enumerate(contradictions_raw)
    )

    verified_at = _text(raw.get("verified_at"), "$.verified_at")
    _timestamp(verified_at, "$.verified_at")
    report_id = _text(raw.get("report_id"), "$.report_id")
    ordered_symbols = tuple(
        dict.fromkeys(str(symbol).strip().upper() for symbol in symbols)
    )
    verdicts = tuple(
        _verdict(symbol, research, claims) for symbol in ordered_symbols
    )
    return VerificationAssessment(
        report_id=report_id,
        verified_at=verified_at,
        claims=claims,
        contradictions=contradictions,
        verdicts=verdicts,
    )


def load_verification(path: str | Path) -> Mapping[str, object]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise VerificationError(f"cannot read verification registry: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise VerificationError(
            f"verification registry is not valid JSON: {exc}"
        ) from exc
    if not isinstance(raw, Mapping):
        raise VerificationError("verification registry must be a JSON object")
    return raw
