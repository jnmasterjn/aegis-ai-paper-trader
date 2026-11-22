# AEGIS AI dashboard

Read-only Streamlit view of the local audit trail: the competition account
snapshot, the market snapshot, AEGIS dry-run decisions, risk rejections, research
claims with their verification status, configured limits, and data freshness.

It reads files only. It makes no network calls, places no orders, and writes
nothing.

## What the numbers mean

| Label | Source | Meaning |
| --- | --- | --- |
| OFFICIAL COMPETITION FILLS | none | Always 0 while no execution path is wired. Never performance. |
| LOCAL SIMULATED FILLS | `data/paper_state.json` | Offline paper-broker fills after manual approval. Absent today. |
| DRY-RUN DECISIONS | `data/aegis_signal_log.jsonl` | Evaluations and proposals; `order_intent.sent` is false. |
| RESEARCH CLAIMS | `data/research/` | Advisory claims joined to an independent verification status. |
| SYNTHETIC TEST ROWS | `tests/` | Excluded from the dashboard. |

Benchmark rows are price returns computed from the stored snapshot. They are
market context, not AEGIS returns. With zero fills there is no AEGIS line to
compare against, and the dashboard says so instead of drawing one.

The account is shown as `sim-account ...<last4>`; the full account number is
never rendered.

## Run locally

The dashboard needs Streamlit (and its bundled pandas). Installing packages
requires your approval; nothing here installs automatically.

```bash
# from the repository root
python3 -m venv .venv
.venv/bin/pip install "streamlit>=1.49"
PYTHONPATH=src .venv/bin/streamlit run dashboard/app.py
```

Streamlit prints a local URL (usually <http://localhost:8501>). Stop it with
Ctrl-C.

The data layer can be exercised without Streamlit:

```bash
python3 -c "import json,sys; sys.path.insert(0,'.'); from dashboard.data import load_dashboard; print(json.dumps(load_dashboard('.').to_dict(), indent=2, default=str))"
```

## Freshness rules

- FRESH: timestamp within 24 hours
- AGING: within 72 hours
- STALE: older than 72 hours
- CLOCK_SKEW: timestamp more than 15 minutes in the future
- UNKNOWN: no timestamp available

An empty local fill ledger is expected at this stage and is not flagged as an
error.

## Tests

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard -q
```

The tests cover parsing, account masking, freshness, provenance counts, and
malformed or missing files. They use synthetic fixtures, never brokerage data.
