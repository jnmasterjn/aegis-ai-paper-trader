import json
import tempfile
import unittest
from pathlib import Path

from trading_agent.research import assess_research_brief
from trading_agent.verification import (
    VerificationError,
    assess_verification,
    load_verification,
)

GENERATED_AT = "2026-11-22T09:54:00Z"
ALLOWLIST = frozenset({"AAPL", "MSFT", "NVDA"})


def research_candidate(symbol="NVDA", as_of="2026-11-21T00:00:00Z"):
    return {
        "symbol": symbol,
        "thesis": f"{symbol} test thesis",
        "claims": [
            {
                "claim_type": "catalyst",
                "statement": f"{symbol} had a sourced catalyst",
                "source": "Reuters",
                "as_of": as_of,
            }
        ],
    }


def research_brief(candidates=None, rejections=None):
    return {
        "schema_version": 1,
        "advisory_only": True,
        "source_agent": "unit test research agent",
        "generated_at": GENERATED_AT,
        "market_date": "2026-11-20",
        "candidates": candidates if candidates is not None else [research_candidate()],
        "rejections": rejections or [],
    }


def research_assessment(candidates=None, rejections=None):
    return assess_research_brief(
        research_brief(candidates=candidates, rejections=rejections), ALLOWLIST
    )


def verified_claim(
    claim_id="NVDA-CAT",
    symbol="NVDA",
    *,
    status="VERIFIED",
    direction="BULLISH",
    material=True,
    usable=None,
    evidence=None,
    verifier_as_of="2026-11-22T10:00:00Z",
):
    if usable is None:
        usable = status in {"VERIFIED", "CORROBORATED"} and direction == "BULLISH"
    return {
        "claim_id": claim_id,
        "symbol": symbol,
        "status": status,
        "direction": direction,
        "material": material,
        "usable_as_catalyst": usable,
        "statement": f"{claim_id} statement",
        "evidence": evidence or ["https://example.test/source"],
        "verifier_as_of": verifier_as_of,
    }


def verification_registry(claims=None, contradictions=None):
    return {
        "schema_version": 1,
        "report_id": "AEGIS-PMR-2026-11-22-01",
        "verified_at": "2026-11-22T10:05:00Z",
        "claims": claims if claims is not None else [verified_claim()],
        "contradictions": contradictions or [],
    }


def assess(registry, research=None, symbols=ALLOWLIST):
    return assess_verification(
        registry,
        research=research or research_assessment(),
        symbols=symbols,
    )


def verdict(assessment, symbol="NVDA"):
    item = assessment.verdict_for(symbol)
    assert item is not None
    return item


class VerificationParsingTests(unittest.TestCase):
    def test_valid_registry_is_advisory_and_requires_no_orders(self):
        assessment = assess(verification_registry())

        payload = assessment.to_dict()
        self.assertEqual(payload["orders_sent"], 0)
        self.assertTrue(payload["advisory_only"])
        self.assertEqual(payload["report_id"], "AEGIS-PMR-2026-11-22-01")
        self.assertEqual(payload["accepted_statuses"], ["CORROBORATED", "VERIFIED"])
        self.assertEqual(assessment.claims[0].claim_id, "NVDA-CAT")

    def test_schema_version_must_match(self):
        registry = verification_registry()
        registry["schema_version"] = 2
        with self.assertRaises(VerificationError):
            assess(registry)

    def test_claims_must_be_a_list(self):
        registry = verification_registry()
        registry["claims"] = {}
        with self.assertRaises(VerificationError):
            assess(registry)

    def test_duplicate_claim_ids_are_rejected(self):
        claims = [verified_claim("DUP"), verified_claim("DUP", symbol="AAPL")]
        with self.assertRaises(VerificationError):
            assess(verification_registry(claims))

    def test_unknown_status_and_direction_are_rejected(self):
        bad_status = verified_claim(status="PROBABLY_TRUE", usable=False)
        with self.assertRaises(VerificationError):
            assess(verification_registry([bad_status]))

        bad_direction = verified_claim(direction="SIDEWAYS", usable=False)
        with self.assertRaises(VerificationError):
            assess(verification_registry([bad_direction]))

    def test_usable_as_catalyst_requires_an_accepted_bullish_claim(self):
        with self.assertRaises(VerificationError):
            assess(
                verification_registry(
                    [verified_claim(status="SINGLE_SOURCE", usable=True)]
                )
            )
        with self.assertRaises(VerificationError):
            assess(
                verification_registry(
                    [
                        verified_claim(
                            status="VERIFIED", direction="BEARISH", usable=True
                        )
                    ]
                )
            )

    def test_material_flag_must_be_a_boolean(self):
        claim = verified_claim()
        claim["material"] = "yes"
        with self.assertRaises(VerificationError):
            assess(verification_registry([claim]))

    def test_evidence_and_timestamps_are_required(self):
        no_evidence = verified_claim()
        no_evidence["evidence"] = []
        with self.assertRaises(VerificationError):
            assess(verification_registry([no_evidence]))

        naive_time = verified_claim(verifier_as_of="2026-11-22T10:00:00")
        with self.assertRaises(VerificationError):
            assess(verification_registry([naive_time]))

    def test_order_fields_are_rejected_recursively(self):
        registry = verification_registry()
        registry["claims"][0]["order"] = {"side": "BUY", "quantity": 10}
        with self.assertRaises(VerificationError):
            assess(registry)

    def test_contradiction_status_is_validated(self):
        contradictions = [
            {
                "topic": "Fed range",
                "status": "MAYBE",
                "resolution": "unclear",
                "sources": ["Reuters"],
            }
        ]
        with self.assertRaises(VerificationError):
            assess(verification_registry(contradictions=contradictions))

    def test_load_verification_reads_json_and_reports_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "registry.json"
            path.write_text(json.dumps(verification_registry()), encoding="utf-8")
            self.assertEqual(load_verification(path)["schema_version"], 1)

            missing = Path(tmp) / "missing.json"
            with self.assertRaises(VerificationError):
                load_verification(missing)

            broken = Path(tmp) / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            with self.assertRaises(VerificationError):
                load_verification(broken)


class VerificationVerdictTests(unittest.TestCase):
    def test_accepted_bullish_claim_unlocks_a_long(self):
        assessment = assess(verification_registry())

        item = verdict(assessment)
        self.assertEqual(item.research_status, "ELIGIBLE")
        self.assertEqual(item.posture, "LONG_ELIGIBLE")
        self.assertTrue(item.tradable_for_long)
        self.assertEqual(item.accepted_bullish, ("NVDA-CAT",))
        self.assertEqual(assessment.long_eligible_symbols, ("NVDA",))

    def test_corroborated_claim_also_unlocks_a_long(self):
        assessment = assess(
            verification_registry([verified_claim(status="CORROBORATED")])
        )

        self.assertTrue(verdict(assessment).tradable_for_long)

    def test_single_source_claim_is_not_usable_as_a_catalyst(self):
        assessment = assess(
            verification_registry([verified_claim(status="SINGLE_SOURCE")])
        )

        item = verdict(assessment)
        self.assertFalse(item.tradable_for_long)
        self.assertEqual(item.posture, "AVOID")
        self.assertEqual(item.unresolved, ("NVDA-CAT",))

    def test_eligible_symbol_with_no_verification_claims_is_insufficient(self):
        assessment = assess(verification_registry([]), symbols=("NVDA",))

        item = verdict(assessment)
        self.assertEqual(item.posture, "INSUFFICIENT_EVIDENCE")
        self.assertFalse(item.tradable_for_long)
        self.assertTrue(
            any("no accepted bullish catalyst" in reason for reason in item.reasons)
        )

    def test_non_material_claims_do_not_unlock_a_long(self):
        assessment = assess(
            verification_registry([verified_claim(material=False)])
        )

        item = verdict(assessment)
        self.assertEqual(item.accepted_bullish, ())
        self.assertEqual(item.posture, "INSUFFICIENT_EVIDENCE")

    def test_accepted_bearish_claim_forces_avoid(self):
        claims = [
            verified_claim(),
            verified_claim(
                "NVDA-BEAR",
                status="VERIFIED",
                direction="BEARISH",
                usable=False,
            ),
        ]
        assessment = assess(verification_registry(claims))

        item = verdict(assessment)
        self.assertEqual(item.posture, "AVOID")
        self.assertFalse(item.tradable_for_long)
        self.assertEqual(item.accepted_bearish, ("NVDA-BEAR",))
        self.assertTrue(any("verified bearish" in reason for reason in item.reasons))

    def test_unresolved_material_claim_forces_avoid(self):
        claims = [
            verified_claim(),
            verified_claim("NVDA-PROBE", status="REPORTED_UNCONFIRMED", usable=False),
        ]
        assessment = assess(verification_registry(claims))

        item = verdict(assessment)
        self.assertEqual(item.posture, "AVOID")
        self.assertEqual(item.unresolved, ("NVDA-PROBE",))

    def test_contradicted_material_claim_forces_avoid(self):
        claims = [
            verified_claim(),
            verified_claim("NVDA-CONTRA", status="CONTRADICTED", usable=False),
        ]
        assessment = assess(verification_registry(claims))

        item = verdict(assessment)
        self.assertEqual(item.posture, "AVOID")
        self.assertEqual(item.contradicted, ("NVDA-CONTRA",))

    def test_claims_for_other_symbols_do_not_affect_the_verdict(self):
        claims = [
            verified_claim("MSFT-CAT", symbol="MSFT"),
            verified_claim("MSFT-BEAR", symbol="MSFT", direction="BEARISH"),
        ]
        assessment = assess(verification_registry(claims), symbols=("NVDA",))

        item = verdict(assessment)
        self.assertEqual(item.accepted_bullish, ())
        self.assertEqual(item.posture, "INSUFFICIENT_EVIDENCE")

    def test_research_rejection_overrides_a_verified_claim(self):
        research = research_assessment(
            candidates=[research_candidate(as_of="2026-11-01T00:00:00Z")]
        )
        assessment = assess(verification_registry(), research=research)

        item = verdict(assessment)
        self.assertEqual(item.research_status, "REJECTED")
        self.assertEqual(item.posture, "RESEARCH_REJECTED")
        self.assertFalse(item.tradable_for_long)

    def test_declared_rejection_is_distinct_from_research_rejection(self):
        research = research_assessment(
            candidates=[research_candidate()],
            rejections=[{"symbol": "MSFT", "reason": "no catalyst"}],
        )
        assessment = assess(
            verification_registry([verified_claim("MSFT-CAT", symbol="MSFT")]),
            research=research,
            symbols=("MSFT",),
        )

        item = verdict(assessment, "MSFT")
        self.assertEqual(item.research_status, "DECLARED_REJECTION")
        self.assertEqual(item.posture, "DECLARED_REJECTION")
        self.assertFalse(item.tradable_for_long)
        self.assertTrue(any("no catalyst" in reason for reason in item.reasons))

    def test_uncovered_symbol_is_not_assessed(self):
        assessment = assess(verification_registry(), symbols=("QQQ",))

        item = verdict(assessment, "QQQ")
        self.assertEqual(item.research_status, "NOT_ASSESSED")
        self.assertEqual(item.posture, "NOT_ASSESSED")
        self.assertFalse(item.tradable_for_long)

    def test_verdict_lookup_is_case_insensitive(self):
        assessment = assess(verification_registry())

        self.assertIsNotNone(assessment.verdict_for("nvda"))
        self.assertIsNone(assessment.verdict_for("TSLA"))


if __name__ == "__main__":
    unittest.main()
