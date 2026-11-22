import json
import tempfile
import unittest
from pathlib import Path

from trading_agent.research import (
    ResearchError,
    assess_research_brief,
    load_research_brief,
    write_research_log,
)


def claim(**overrides):
    values = {
        "claim_type": "catalyst",
        "statement": "Synthetic catalyst for tests",
        "source": "mcp__moomoo-mcp__news_search",
        "as_of": "2026-11-21T20:00:00Z",
    }
    values.update(overrides)
    return values


def candidate(symbol="AAPL", claims=None, thesis="Synthetic momentum thesis"):
    return {
        "symbol": symbol,
        "thesis": thesis,
        "claims": claims if claims is not None else [claim()],
    }


def brief(candidates=None, **overrides):
    values = {
        "schema_version": 1,
        "source_agent": "synthetic-research-agent",
        "generated_at": "2026-11-22T09:00:00Z",
        "market_date": "2026-11-21",
        "advisory_only": True,
        "candidates": candidates if candidates is not None else [candidate()],
    }
    values.update(overrides)
    return values


class ResearchAssessmentTests(unittest.TestCase):
    def test_eligible_candidate_requires_a_fresh_sourced_catalyst(self):
        assessment = assess_research_brief(brief(), frozenset({"AAPL"}))
        payload = assessment.to_dict()

        self.assertEqual(assessment.eligible_symbols, ("AAPL",))
        self.assertEqual(payload["orders_sent"], 0)
        self.assertTrue(payload["advisory_only"])
        review = payload["reviews"][0]
        self.assertEqual(review["status"], "ELIGIBLE")
        self.assertTrue(all(rule["passed"] for rule in review["rules"]))
        self.assertEqual(review["claims"][0]["source"], "mcp__moomoo-mcp__news_search")

    def test_disallowed_symbol_is_rejected_with_its_reason(self):
        assessment = assess_research_brief(
            brief([candidate("TSLA")]), frozenset({"AAPL"})
        )
        review = assessment.reviews[0]

        self.assertEqual(review.status, "REJECTED")
        self.assertTrue(any("allowlist" in reason for reason in review.reasons))
        self.assertEqual(assessment.eligible_symbols, ())

    def test_missing_catalyst_is_rejected(self):
        assessment = assess_research_brief(
            brief([candidate(claims=[claim(claim_type="news")])]),
            frozenset({"AAPL"}),
        )
        review = assessment.reviews[0]

        self.assertEqual(review.status, "REJECTED")
        self.assertTrue(any("catalyst_present" in reason for reason in review.reasons))
        self.assertTrue(any("catalyst_freshness" in reason for reason in review.reasons))

    def test_stale_catalyst_is_rejected(self):
        stale = claim(as_of="2026-11-18T09:00:00Z")
        assessment = assess_research_brief(
            brief([candidate(claims=[stale])]), frozenset({"AAPL"})
        )
        review = assessment.reviews[0]

        self.assertEqual(review.status, "REJECTED")
        self.assertTrue(
            any("within 72.0h" in reason for reason in review.reasons)
        )

    def test_future_claim_is_rejected(self):
        future = claim(as_of="2026-11-22T10:00:00Z")
        assessment = assess_research_brief(
            brief([candidate(claims=[future])]), frozenset({"AAPL"})
        )
        review = assessment.reviews[0]

        self.assertEqual(review.status, "REJECTED")
        self.assertTrue(
            any("timestamped after generated_at" in reason for reason in review.reasons)
        )

    def test_claim_without_a_real_source_is_rejected(self):
        for source in ("", "unknown", "memory", "N/A"):
            with self.subTest(source=source):
                with self.assertRaises(ResearchError):
                    assess_research_brief(
                        brief([candidate(claims=[claim(source=source)])]),
                        frozenset({"AAPL"}),
                    )

    def test_claim_timestamp_must_include_a_timezone(self):
        with self.assertRaises(ResearchError):
            assess_research_brief(
                brief([candidate(claims=[claim(as_of="2026-11-21T20:00:00")])]),
                frozenset({"AAPL"}),
            )

    def test_order_instruction_fields_are_rejected(self):
        top_level = brief()
        top_level["order_intent"] = {"symbol": "AAPL"}
        with self.assertRaises(ResearchError):
            assess_research_brief(top_level, frozenset({"AAPL"}))

        nested = brief([candidate()])
        nested["candidates"][0]["quantity"] = 10
        with self.assertRaises(ResearchError):
            assess_research_brief(nested, frozenset({"AAPL"}))

    def test_advisory_only_must_be_true_and_explicit(self):
        for value in (None, False):
            with self.subTest(value=value):
                raw = brief()
                if value is None:
                    del raw["advisory_only"]
                else:
                    raw["advisory_only"] = value
                with self.assertRaises(ResearchError):
                    assess_research_brief(raw, frozenset({"AAPL"}))

    def test_schema_version_is_enforced(self):
        raw = brief()
        raw["schema_version"] = 99
        with self.assertRaises(ResearchError):
            assess_research_brief(raw, frozenset({"AAPL"}))

    def test_duplicate_candidates_are_rejected(self):
        with self.assertRaises(ResearchError):
            assess_research_brief(
                brief([candidate("AAPL"), candidate("AAPL")]),
                frozenset({"AAPL"}),
            )

    def test_declared_rejections_are_preserved(self):
        raw = brief(
            rejections=[
                {
                    "symbol": "TSLA",
                    "reason": "outside the configured allowlist",
                    "source": "config/agent.toml",
                }
            ]
        )
        assessment = assess_research_brief(raw, frozenset({"AAPL"}))
        payload = assessment.to_dict()

        self.assertEqual(payload["declared_rejections"][0]["symbol"], "TSLA")
        self.assertIn("allowlist", payload["declared_rejections"][0]["reason"])


class ResearchLogTests(unittest.TestCase):
    def test_log_entry_records_eligible_and_rejected_candidates(self):
        raw = brief(
            candidates=[candidate("AAPL"), candidate("TSLA")],
            rejections=[{"symbol": "NVDA", "reason": "no catalyst found"}],
        )
        assessment = assess_research_brief(raw, frozenset({"AAPL"}))
        entry = assessment.to_log_entry("brief.json")

        self.assertEqual(entry["type"], "research_assessment")
        self.assertEqual(entry["orders_sent"], 0)
        self.assertEqual(entry["eligible_symbols"], ["AAPL"])
        self.assertEqual(entry["rejected_symbols"], ["TSLA"])
        self.assertEqual(entry["declared_rejections"][0]["symbol"], "NVDA")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "logs" / "research.jsonl"
            write_research_log(path, [entry])
            records = [
                json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["brief_path"], "brief.json")
        self.assertTrue(records[0]["advisory_only"])

    def test_malformed_brief_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "brief.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ResearchError):
                load_research_brief(path)


if __name__ == "__main__":
    unittest.main()
