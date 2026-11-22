import json
import tempfile
import unittest
from pathlib import Path

from trading_agent.competition import (
    COMPETITION_ACCOUNT_NAME,
    CompetitionAccountError,
    load_account_snapshot,
    resolve_competition_account,
    verify_initial_account_state,
)

COMPETITION_ID = "9123456"


def account(account_id, title, account_type, market_id):
    return {
        "account_id": account_id,
        "account_title": title,
        "account_type": account_type,
        "market_id": market_id,
    }


def competition_account(account_id=COMPETITION_ID):
    return account(account_id, COMPETITION_ACCOUNT_NAME, 2, 100)


ORDINARY_ACCOUNTS = [
    account("9000001", "US Margin Account [Paper Trading]", 1, 100),
    account("9000002", "HK Stock Paper Trading", 1, 1),
    account("9000003", "KR Margin Account [Paper Trading]", 1, 102),
]


def cash_info(total="100000", balance="100000", long_mv="0"):
    return {
        "ret_code": 0,
        "ret_msg": "success",
        "data": {
            "total_asset": total,
            "balance": balance,
            "long_mv": long_mv,
        },
    }


def positions_payload(*codes):
    return {
        "ret_code": 0,
        "ret_msg": "success",
        "data": {"positions": [{"code": code} for code in codes]},
    }


class CompetitionResolverTests(unittest.TestCase):
    def test_resolves_the_single_exact_match(self):
        resolved = resolve_competition_account([*ORDINARY_ACCOUNTS, competition_account()])
        self.assertEqual(resolved.account_id, COMPETITION_ID)
        self.assertEqual(resolved.account_type, 2)
        self.assertEqual(resolved.market_id, 100)
        self.assertEqual(resolved.target_fields(), {"acc_id": COMPETITION_ID, "market": 100})

    def test_rejects_missing_competition_account(self):
        with self.assertRaises(CompetitionAccountError) as caught:
            resolve_competition_account(ORDINARY_ACCOUNTS)
        self.assertIn("refusing to fall back", str(caught.exception))

    def test_rejects_empty_account_list(self):
        with self.assertRaises(CompetitionAccountError):
            resolve_competition_account([])

    def test_rejects_wrong_account_type(self):
        wrong = account(COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 1, 100)
        with self.assertRaises(CompetitionAccountError):
            resolve_competition_account([wrong])

    def test_rejects_wrong_market(self):
        wrong = account(COMPETITION_ID, COMPETITION_ACCOUNT_NAME, 2, 1)
        with self.assertRaises(CompetitionAccountError):
            resolve_competition_account([wrong])

    def test_rejects_near_name_match(self):
        wrong = account(COMPETITION_ID, COMPETITION_ACCOUNT_NAME + " 2", 2, 100)
        with self.assertRaises(CompetitionAccountError):
            resolve_competition_account([wrong])

    def test_rejects_ambiguous_duplicate_matches(self):
        with self.assertRaises(CompetitionAccountError) as caught:
            resolve_competition_account(
                [competition_account("9123456"), competition_account("9123457")]
            )
        self.assertIn("ambiguous", str(caught.exception))

    def test_string_numeric_fields_are_accepted(self):
        raw = {
            "account_id": 9123456,
            "account_title": COMPETITION_ACCOUNT_NAME,
            "account_type": "2",
            "market_id": "100",
        }
        resolved = resolve_competition_account([raw])
        self.assertEqual(resolved.account_id, "9123456")


class InitialStateVerificationTests(unittest.TestCase):
    def setUp(self):
        self.account = resolve_competition_account([competition_account()])

    def test_accepts_the_documented_initial_state(self):
        report = verify_initial_account_state(
            self.account, cash_info(), positions_payload()
        )
        self.assertTrue(report.ok)
        self.assertEqual(report.total_asset, 100_000.0)
        self.assertEqual(report.position_count, 0)
        self.assertTrue(report.to_dict()["initial_only"])

    def test_rejects_a_different_balance(self):
        report = verify_initial_account_state(
            self.account, cash_info(total="90000", balance="90000"), positions_payload()
        )
        self.assertFalse(report.ok)
        failed = {check.name for check in report.checks if not check.passed}
        self.assertIn("total_asset", failed)

    def test_rejects_a_non_empty_position_list(self):
        report = verify_initial_account_state(
            self.account, cash_info(), positions_payload("US.AAPL")
        )
        self.assertFalse(report.ok)
        self.assertEqual(report.position_count, 1)

    def test_rejects_long_market_value(self):
        report = verify_initial_account_state(
            self.account, cash_info(long_mv="5000"), positions_payload()
        )
        self.assertFalse(report.ok)
        failed = {check.name for check in report.checks if not check.passed}
        self.assertIn("no_long_market_value", failed)


class AccountSnapshotFileTests(unittest.TestCase):
    def _write(self, payload):
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        )
        with handle as stream:
            json.dump(payload, stream)
        self.addCleanup(Path(handle.name).unlink)
        return handle.name

    def test_loads_accounts_and_verification(self):
        path = self._write(
            {
                "source": "mcp__moomoo-mcp__sim_trade_account_list",
                "retrieved_at": "2026-11-22T07:50:00Z",
                "accounts": [competition_account()],
                "verification": {
                    "cash_info": cash_info(),
                    "positions": positions_payload(),
                },
            }
        )
        snapshot = load_account_snapshot(path)
        self.assertEqual(len(snapshot.accounts), 1)
        self.assertIsNotNone(snapshot.cash_info)

    def test_rejects_missing_audit_metadata(self):
        path = self._write({"accounts": [competition_account()]})
        with self.assertRaises(CompetitionAccountError):
            load_account_snapshot(path)

    def test_rejects_missing_accounts_list(self):
        path = self._write(
            {"source": "test", "retrieved_at": "2026-11-22T07:50:00Z", "accounts": {}}
        )
        with self.assertRaises(CompetitionAccountError):
            load_account_snapshot(path)


if __name__ == "__main__":
    unittest.main()
