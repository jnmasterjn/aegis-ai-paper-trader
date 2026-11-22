# Submission evidence

These files are publishable copies of local audit artifacts from 2026-11-22. They contain
no tokens, orders, or full account identifiers. Official competition fills: **0**.

| File | Source | Redaction |
| --- | --- | --- |
| `aegis_signal_log.jsonl` | `data/aegis_signal_log.jsonl` | None; the file contains no account identifiers |
| `decision_log_redacted.jsonl` | `data/decision_log.jsonl` | Only `target_account.account_id` replaced with `"redacted"` |
| `aegis_dry_run_report_2026-11-22.md` | `reports/aegis-2026-11-22-refresh.md` | None |

## What the logs show

- `decision_log_redacted.jsonl` holds one legacy `dry-run` run and eight evaluations. Every
  action was `HOLD`; no proposal was generated, and `orders_sent` is not a field of this
  log because the run cannot send orders.
- `aegis_signal_log.jsonl` holds two read-only AEGIS runs (2026-11-20 and 2026-11-22):
  research assessments, verification verdicts, evaluations, a summary, and
  `orders_sent: 0` on every record.
- `aegis_dry_run_report_2026-11-22.md` is the rendered Markdown report: risk-off regime,
  eight HOLD decisions, zero proposals, zero rejections, zero orders.

The full runtime files remain local and gitignored. The signal log is included unchanged
after an inspection confirmed it contains no account identifiers.
