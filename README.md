# AEGIS AI — Paper-Only Trading Agent

A research and paper-trading agent for US equities, built for the Moomoo × Qoder AI
Paper Trading Agent Challenge.

## Demo Video

[Watch the AEGIS AI project demo on YouTube](https://www.youtube.com/watch?v=B-Fd5XHBtr0)

> **Safety boundary:** this project never connects to a live brokerage account, never
> requests the Moomoo `trade:write` OAuth scope, and never places real orders. All fills
> are simulated locally. This is not financial advice.

> **Competition status (2026-11-22):** no order has been sent to Moomoo. Official
> competition fills are **0**, and no return is claimed. The dashboard and the logs show
> dry-run decisions only.

## Status

| Area | State |
| --- | --- |
| Moomoo remote MCP | Connected read-only (`quote:read`, optionally `trade:read`) |
| Competition account | Resolved by title, type 2, market 100; initial state verified |
| Market data | Timestamped read-only snapshots ingested and validated |
| Strategy | AEGIS v1.1 long-only rules (SMA20, Wilder RSI14 50–70, 5-session breakout, relative volume >1.2×) plus legacy momentum |
| Risk engine | Legacy hard caps plus AEGIS book limits (3 positions, 10% each, 30% gross, 0.5% risk, ATR stops) |
| Execution | Local paper broker with JSON ledger; no MCP order tool is called |
| Dry run | Proposals, risk decisions, and JSONL decision log without orders |
| Research pipeline | Sourced brief, independent verification registry, long gate |
| Risk audit report | JSON/Markdown exposure, drawdown, limits, and veto audit |
| Dashboard | Read-only Streamlit view of decisions, rejections, research, risk, and freshness |
| Offline SimTradeBroker | Implemented, disabled, never invoked; mock-only tests |
| Execution guards and mocked gateway | In-process guards plus a two-operation gateway verified in a `--network none` container; mock upstream only |
| Moomoo paper-order write | **Not implemented and never invoked** |
| Live trading | Out of scope, intentionally unsupported |

The core package is dependency-free: Python 3.11+ standard library only. The optional
dashboard needs Streamlit (see [Dashboard](#dashboard)).

Current test suite: **384 tests**, all passing with synthetic data only.

## Competition results (2026-11-22)

This entry is honest about an empty official record. No order was sent, so there is no
return to report and no performance curve to draw.

| Measure | Value |
| --- | --- |
| Official competition fills | **0** |
| Orders sent (real or simulated) | **0** |
| Proposals generated | **0** |
| Latest AEGIS run | 8 symbols evaluated, 8 `HOLD` |
| Research verdicts | NVDA `AVOID`; AAPL rejected; SPY and QQQ declared rejections |
| Account state | US$100,000 initial paper balance, 0 positions |
| Official return / drawdown | Not applicable; no fills, no return claimed |
| Tests | 384, synthetic data only |

The risk-adjusted-return criterion (25%) therefore cannot be scored. The submission shows
process evidence instead: deterministic risk vetoes, a verification gate, complete decision
logs, and a dashboard that refuses to fabricate a performance line. The publishable copies
are in [`docs/submission/evidence/`](docs/submission/evidence/).

## Architecture

```
┌──────────────────────────────────┐
│ Qoder agent (research)           │
│ quotes / candles via MCP         │
└────────────────┬─────────────────┘
                 │ timestamped JSON snapshot (read-only)
┌────────────────▼─────────────────┐
│ market_data.py                   │
│ schema + provenance validation   │
└────────────────┬─────────────────┘
                 │ SymbolSnapshot / MarketSnapshot

Cloud research report ──► research.py (schema, sourced, advisory-only)
                                │
                 verification.py (independent claim registry)
                                │  verdicts: LONG_ELIGIBLE / AVOID / ...
┌────────────────────────────────▼─┐
│ AEGIS strategy + legacy momentum │
│ aegis_strategy.py / strategy.py  │
└────────────────┬─────────────────┘
                 │ BUY / HOLD / EXIT + rule details
┌────────────────▼─────────────────┐
│ aegis_risk.py + risk.py          │
│ 3 positions, 10%/30%, ATR stops  │
└────────────────┬─────────────────┘
                 │ proposal + order intent (never sent)
┌────────────────▼─────────────────┐
│ Paper broker (local)             │
│ only after explicit approval     │
└────────────────┬─────────────────┘
                 │
        JSON ledger + JSONL decision log
                 │
┌────────────────▼─────────────────┐
│ Dashboard (dashboard/, read-only)│
│ provenance labels + risk + dates │
└──────────────────────────────────┘
```

The Moomoo MCP connection is a **read-only data source**. Nothing in `dry-run` or
`aegis-dry-run` calls a Moomoo trading or simulated-trading tool; an `order_intent` is a
description, not a call. The system of record for positions and cash is
`data/paper_state.json`, which lives entirely on this machine. The dashboard reads the
same local artifacts and performs no network I/O or writes.

### Competition account targeting

`competition.py` resolves the account from a recorded `sim_trade_account_list` response.
It requires an exact title match, `account_type == 2`, and `market_id == 100`. Missing or
multiple matches raise an error instead of falling back to another paper account. The
USD 100,000 balance and empty positions are checked once as an **initial-state** audit;
they are not required to persist after trading starts.

Any future simulated order must target the resolver output only: `acc_id` from the
verified account, `market = 100`, and the `sim_trade_*` namespace. The real-account
`trading_order_*` and `account_*` tools are out of scope.

### Why read-only MCP

Official Moomoo MCP scopes:

| Scope | Grants | Used here |
| --- | --- | --- |
| `quote:read` | Quotes, candles, market data | Yes |
| `quote:write` | Watchlist changes | No |
| `trade:read` | Balance, positions, order history | Optional |
| `trade:write` | Submit / cancel orders | **Never** |

With no `trade:write`, the agent cannot reach the brokerage order path even if it
misbehaves. Paper fills are simulated locally, so no Moomoo trading or simulated-trading
account is touched either.

### Human-approved loop

1. Qoder fetches quotes and daily candles through Moomoo MCP with `quote:read`.
2. The data is saved as a timestamped snapshot with its source recorded.
3. `accounts` resolves the competition account from a read-only account snapshot.
4. `dry-run` evaluates the momentum rules and the risk engine, then writes proposals and
   a JSONL decision log. It sends nothing.
5. `aegis-dry-run` runs the Phase 2 pipeline: research brief → independent verification →
   market regime → AEGIS rules → AEGIS risk. It emits BUY/HOLD/EXIT reasoning, rejected
   signals, and benchmark-ready metrics. It sends nothing.
6. After you review a proposal, `risk-check` can re-evaluate it against current state.
7. Only after you explicitly approve, `paper-order --confirm-paper` records the
   simulated fill in the local ledger.
8. `status` shows cash, positions, realized P&L, fill count, and trades today.

No step in this loop places a brokerage order. The `paper-order` command records a fill
in `data/paper_state.json` only; it does not call Moomoo.

## Project layout

```
.
├── .gitignore                   # excludes venv, caches, runtime data, and account snapshots
├── AGENTS.md                    # non-negotiable rules for AI agents in this repo
├── README.md
├── pyproject.toml
├── config/
│   ├── agent.toml               # allowlist, sizing, loss caps, momentum rules
│   └── moomoo-mcp.example.json  # MCP client template (not active)
├── dashboard/
│   ├── app.py                   # Streamlit UI (read-only, no network, no writes)
│   ├── data.py                  # stdlib loader with provenance and freshness
│   └── README.md
├── data/
│   ├── market/                  # timestamped read-only quote/candle snapshots (gitignored)
│   ├── research/                # research brief, verification registry, report
│   ├── sim_accounts.json        # read-only account snapshot (local, gitignored)
│   ├── decision_log.jsonl       # dry-run audit trail (local, gitignored)
│   ├── aegis_signal_log.jsonl   # AEGIS evaluations, proposals, vetoes (local, gitignored)
│   └── paper_state.json         # local paper ledger (created on first fill)
├── docs/
│   ├── submission/              # summary, description, deck outline, demo script
│   │   └── evidence/            # sanitized decision log, signal log, dry-run report
│   └── autonomy_isolation_plan.md
├── src/trading_agent/
│   ├── __main__.py
│   ├── cli.py                   # status / accounts / dry-run / aegis-dry-run / ...
│   ├── aegis_risk.py            # AEGIS book limits, sizing, ATR stops, vetoes
│   ├── aegis_run.py             # read-only research→verification→strategy→risk run
│   ├── aegis_strategy.py        # AEGIS v1.1 indicators, regime, entry/exit rules
│   ├── competition.py           # exact competition-account resolver + initial audit
│   ├── config.py                # TOML loading + invariant checks
│   ├── dry_run.py               # proposals, kill switches, JSONL decision log
│   ├── market_data.py           # snapshot schema + provenance validation
│   ├── models.py                # Quote, OrderRequest, Fill, Position, ...
│   ├── paper_broker.py          # local fills, cash, positions, persistence
│   ├── paper_execution.py       # approved local execution adapter
│   ├── paper_gateway.py         # two-operation mocked gateway (account, risk, freshness, dedup)
│   ├── gateway_stdio.py         # JSON-lines entrypoint for the isolated container
│   ├── research.py              # sourced, advisory-only research brief validation
│   ├── risk.py                  # deterministic pre-trade vetoes
│   ├── risk_report.py           # exposure, limits, veto audit, JSON/Markdown report
│   ├── sim_trade_broker.py      # offline simulated broker with injected transport (disabled)
│   ├── strategy.py              # legacy momentum entry/exit rules
│   └── verification.py          # independent claim registry and long gate
├── ops/gateway/
│   └── verify_isolation.py      # container egress canary + gateway integration checks
└── tests/                       # unittest, synthetic data only (384 tests)
```

## Quick start (no installs)

Python 3.11+ is required (`tomllib`). Nothing needs to be installed.

The account and snapshot commands below read local, gitignored files under `data/`. Record
those through Moomoo MCP first; see [Reproducing the demo](#reproducing-the-demo). The test
suite and `status` run without them.

```bash
export PYTHONPATH=src

# Run the test suite
python3 -m unittest discover -s tests -v

# Show paper account state and active limits
python3 -m trading_agent status

# Resolve and audit the competition paper account from a read-only snapshot
python3 -m trading_agent accounts --accounts data/sim_accounts.json

# Evaluate the strategy and emit proposals; sends no orders
python3 -m trading_agent dry-run \
  --snapshot data/market/snapshot-2026-11-20.json \
  --accounts data/sim_accounts.json

# Validate a sourced research brief; order fields are rejected
python3 -m trading_agent research-check \
  --brief path/to/research-brief.json \
  --log data/research_log.jsonl

# Build a read-only risk audit of the paper ledger
python3 -m trading_agent risk-report \
  --snapshot data/market/snapshot-2026-11-20.json \
  --format markdown --output reports/risk-2026-11-22.md

# Phase 2: research → verification → AEGIS v1.1 → risk, read-only
python3 -m trading_agent aegis-dry-run \
  --snapshot data/market/snapshot-2026-11-20.json \
  --brief data/research/AEGIS_PreMarket_Research_Brief_2026-11-22.json \
  --verification data/research/AEGIS_Verification_Registry_2026-11-22.json \
  --report data/research/AEGIS_PreMarket_Research_Report_2026-11-22.md \
  --format markdown --output reports/aegis-2026-11-22.md

# Evaluate a proposal without changing state
python3 -m trading_agent risk-check \
  --symbol AAPL --side BUY --quantity 10 --price 200

# Record a simulated fill ONLY after you approve it
python3 -m trading_agent paper-order \
  --symbol AAPL --side BUY --quantity 10 --price 200 --confirm-paper
```

`risk-check` exits `0` when approved and `2` when rejected. `paper-order` exits `3` if
`--confirm-paper` is missing. `research-check` exits `1` for a malformed or unsafe brief.
`risk-report` exits `2` when any hard limit is breached and `0` otherwise. `aegis-dry-run`
exits `0` on a successful read-only run and `1` on malformed inputs; it never executes a
proposal. The price you pass must come from a timestamped Moomoo MCP quote (or another
cited source), not from memory.

## Dashboard

`dashboard/` contains a read-only Streamlit view of the local audit trail. It shows
equity, positions, recorded simulated fills (none yet), BUY/HOLD/EXIT decisions, rejection
reasons, research evidence with verification status, benchmark context, risk limits versus
observed state, kill switches, and data freshness.

Every table carries a provenance label:

- **OFFICIAL COMPETITION FILLS** — always 0; no execution path is wired.
- **LOCAL SIMULATED FILLS** — from `data/paper_state.json`; absent today.
- **DRY-RUN PROPOSALS (NOT SENT)** — decisions, never orders.
- **RESEARCH DECLARED REJECTION** — research vetoes, preserved.
- **SYNTHETIC TEST ROWS** — excluded from the dashboard entirely.

The account is displayed as `sim-account ...<last4>`; the full number never leaves the
loader.

Streamlit is optional and is not installed by this repo. Installing it is a user action:

```bash
# from the repository root
python3 -m venv .venv
.venv/bin/pip install "streamlit>=1.49"
PYTHONPATH=src .venv/bin/streamlit run dashboard/app.py
```

The loader alone runs without Streamlit:

```bash
python3 -c "import json; from dashboard.data import load_dashboard; print(json.dumps(load_dashboard('.').to_dict(), indent=2, default=str))"
```

The dashboard makes no network calls, places no orders, and writes nothing. See
[`dashboard/README.md`](dashboard/README.md) for freshness rules and test commands.

## Research and risk audit

`research-check` accepts a JSON research brief but never an order. It requires
`schema_version: 1`, `advisory_only: true`, a source agent, and an ISO-8601
`generated_at` with a timezone. Every claim must name a real source and a timezone-aware
`as_of`. Candidate symbols must be in the configured allowlist; each candidate needs at
least one `catalyst` claim no older than 72 hours. Any structural order field such as
`order_intent`, `quantity`, or `side` is rejected, even when nested. The assessment keeps
eligible and rejected candidates side by side and can append the full result to a JSONL
log, so research vetoes are not hidden.

`risk-report` reads only the local paper ledger and an optional validated snapshot. It
reports marked equity, gross/net exposure, position weights, realized-only daily P&L
(unless you supply it), drawdown versus a supplied or conservative peak, every configured
hard cap, the daily-loss and market kill switches, and the rejected proposals recorded in
`data/decision_log.jsonl`. Missing prices fall back to average cost and are labelled.
The report can be emitted as JSON or Markdown and exits `2` on a hard-limit breach.

Neither command calls Moomoo, a Cloud Agent, or any order endpoint. Creating a Qoder Cloud
Agent, Vault credential, uploaded skill, or scheduled task remains a separate user step.

## Qoder Cloud Agent workflow

The Qoder Cloud Agent was used as a research producer, not as an execution path. It has no
brokerage credentials, order tools, or scheduling in this repository.

1. **Cloud research (one-off).** A Qoder Cloud Agent produced
   [`AEGIS_PreMarket_Research_Report_2026-11-22.md`](data/research/AEGIS_PreMarket_Research_Report_2026-11-22.md)
   with cited sources and timestamps. The report is captured as an artifact; no Cloud Agent
   schedule or Vault secret was created.
2. **Local extraction.** `research.py` turns the report into a schema-v1 brief
   ([`AEGIS_PreMarket_Research_Brief_2026-11-22.json`](data/research/AEGIS_PreMarket_Research_Brief_2026-11-22.json))
   with `advisory_only: true`. Structural order fields are rejected.
3. **Independent verification.** `verification.py` joins every claim to
   [`AEGIS_Verification_Registry_2026-11-22.json`](data/research/AEGIS_Verification_Registry_2026-11-22.json).
   Only `VERIFIED` or `CORROBORATED` bullish claims can unlock a long; unresolved bearish
   claims force `AVOID`.
4. **Read-only decision run.** `aegis-dry-run` combines the brief, registry, and a timestamped
   Moomoo snapshot, then writes BUY/HOLD/EXIT reasoning and `orders_sent: 0` to
   `data/aegis_signal_log.jsonl`.
5. **Human review.** The dashboard renders decisions, vetoes, verification status, and
   freshness. A human remains the only approver; the Cloud Agent cannot place or cancel an
   order.

To repeat the research step, create a new Qoder Cloud Agent with the same research
instructions and save its report under `data/research/`. The exact original prompt is not
stored in the repository; the report and registry are the reproducible artifacts.

## AEGIS v1.1 (Phase 2)

Phase 2 connects cloud research, independent verification, the strategy, and the risk
auditor in one reproducible read-only run. Every claim in the cloud report is treated as
untrusted until the verification registry accepts it.

### Research verification gate

The 2026-11-22 cloud report is parsed into a schema-v1 brief, and optionally checked
against the report itself (`--report`): `generated_at`, `market_date`, and the report ID
inside `source_agent` must match.

| Verification status | Counts as a catalyst? |
| --- | --- |
| `VERIFIED`, `CORROBORATED` | Yes, when direction is `BULLISH` and `usable_as_catalyst` is true |
| `SINGLE_SOURCE`, `REPORTED_UNCONFIRMED`, `ALLEGED_UNVERIFIED`, `UNVERIFIABLE` | No; the symbol becomes `AVOID` while the claim is material |
| `CONTRADICTED` | No; the symbol becomes `AVOID` |

A symbol is `LONG_ELIGIBLE` only when it passed the research brief, has at least one
accepted bullish catalyst, and has no accepted bearish, unresolved, or contradicted
material claim. Declared research rejections are preserved as `DECLARED_REJECTION`, and
allowlist symbols outside the brief are `NOT_ASSESSED`. `orders_sent` is always 0.

### Strategy rules

Entry requires **all** of the following:

- Clean data: `sec_status == NORMAL`, at least 30 bars, valid OHLC, non-zero latest volume.
- Market regime: SPY and QQQ close above SMA50, 5-session return at least −3%, and daily
  change better than −2%. Missing proxies are `UNAVAILABLE` and fail closed.
- Close above SMA20.
- Wilder RSI14 between 50 and 70 inclusive.
- Close above the prior five-session high.
- Relative volume above 1.2× the prior 20-session average (strict).
- Daily change better than −6%.

A held position exits when close loses SMA20, Wilder RSI14 falls below 45, or the day
drops more than 6%. A persisted ATR stop is also honoured when supplied.

The snapshot has 60 daily bars, so the regime check uses SMA50, not a 200-day average.
The cloud report used Cutler RSI; AEGIS computes Wilder RSI, so values can differ slightly.

### AEGIS risk limits

`config/agent.toml` also has an `[aegis]` table; these overlay the legacy limits and never
loosen them:

| Key | Value | Meaning |
| --- | --- | --- |
| `max_positions` | 3 | Maximum concurrent long positions |
| `max_position_pct` | 10% | Maximum single-position value |
| `max_gross_exposure_pct` | 30% | Maximum long gross exposure |
| `risk_budget_pct` | 0.5% | Maximum planned loss per trade |
| `atr_stop_multiple` | 2.0 | Stop distance in ATR14 units |
| `daily_loss_pct` | 1% | Daily loss blocks new buys |
| `drawdown_pct` | 3% | Peak-to-trough drawdown becomes reduce-only |
| `max_trades_per_day` | 5 | Daily entry cap |

Sizing is `min(risk budget ÷ (2 × ATR14), 10% equity ÷ price, remaining gross ÷ price,
cash ÷ price)`, floored to whole shares. The stop is `price − 2 × ATR14`. Missing marks,
gross exposure above the cap, a duplicate symbol, a full book, and the trade cap all block
new buys. Exits are never blocked by the daily-loss or drawdown response.

### Dry-run output

`aegis-dry-run` emits JSON or Markdown with:

- Per-symbol BUY/HOLD/EXIT evaluations, indicators, every rule and its detail.
- Proposals (never sent) carrying side, quantity, ATR stop, planned risk, projected gross
  exposure, the research verdict, and `order_intent.sent: false`.
- Rejected signals tagged `research`, `risk`, or `data`, with the underlying reasons.
- Benchmark-ready metrics: equity, cash, gross exposure, daily P&L, drawdown, risk budget,
  planned notional/risk, configured limits, and signal/rejection counts.
- A JSONL audit log (`data/aegis_signal_log.jsonl` by default) with `run`, research and
  verification assessments, evaluations, proposals/vetoes, and a summary that all share a
  deterministic `run_id`.

**Phase 2 result for 2026-11-22:** the regime was `RISK_OFF`, NVDA was `AVOID` (verified
bearish CEO/board catalysts plus an unresolved SEC-probe claim), AAPL failed the 72-hour
catalyst freshness gate, all eight allowlist symbols were HOLD, and the run produced no
proposals and sent 0 orders. The SEC probe is press-reported and was not confirmed by the
SEC or NVIDIA, so it is not treated as an accepted catalyst.

### What changed in Phase 2

- Added `verification.py`, `aegis_strategy.py`, `aegis_risk.py`, and `aegis_run.py`.
- Added the read-only `aegis-dry-run` command with JSON/Markdown output and a JSONL audit
  log; the legacy `dry-run`, `risk-check`, `risk-report`, and `paper-order` paths are
  unchanged.
- Added the `[aegis]` config table. Existing `[agent]` and `[momentum]` values were not
  altered or loosened.
- Added `data/research/` inputs: the cloud report, the schema-v1 brief, and the
  independently sourced verification registry.
- Added tests for verification statuses and the long gate, every strategy rule and regime
  safeguard, every AEGIS limit and exit path, provenance checks, the integrated run, the
  CLI, and the audit log. The suite had 271 tests after that phase and has 384 today.
- No Moomoo write tool, `trade:write` scope, order endpoint, package, or cloud permission
  was added or changed.

## Offline simulated broker (Phase 3A)

`sim_trade_broker.py` is a prepared — **not wired-in** — path for recording a simulated
order in the future. It is disabled by default, is not imported by the CLI, and was never
invoked against Moomoo.

- The transport is injected. Production code contains no HTTP client.
- URLs are checked against a host/path allowlist; redirects are refused.
- The account must pass the same type-2 / market-100 / title validation.
- Responses are screened by tripwires, and submissions are deduplicated through a
  persistent, append-only request log.
- A policy rejection releases the deduplication key; an uncertain response does not.
- All 35 tests use a mock transport. No test calls a trading or simulated-trading endpoint.

A URL allowlist inside one process is **not** operating-system or network isolation.
Enabling this path would require the egress-isolation and approval gates described in
[`docs/autonomy_isolation_plan.md`](docs/autonomy_isolation_plan.md), plus an explicit,
separate user decision. It remains off.

## Execution guards and mocked gateway

The in-process guards and the separate gateway container prepare a future execution path
without opening a real order path. The CLI, dashboard, and existing broker are unchanged.

- `egress_policy.py`: exact scheme/host/port/path/method allowlist; denies other hosts and
  paths, userinfo, encoded separators, dot segments, queries, and redirects. An empty
  policy denies everything. In-process only.
- `execution_guard.py`: disabled-by-default submission gate with a kill-switch file, fresh
  timezone-aware timestamps, verified competition account, and terminal prior outcome.
  Unknown outcomes halt and are never resubmitted.
- `runner_surface.py`: exact tool allowlist for the decision maker; mutating prefixes
  cannot be added to a read-only surface.
- `paper_gateway.py`: exactly two operations, `submit_competition_paper_order` and
  `get_order_status`. It binds the competition account, applies AEGIS book caps and the
  legacy risk engine, requires fresh account and quote marks, deduplicates by client id
  and order fingerprint, halts on unknown outcomes, and uses a deterministic mocked
  sim-trade transport. It imports no network client.
- `gateway_stdio.py`: stdin/stdout JSON-lines entrypoint used inside the container.

`ops/gateway/verify_isolation.py` runs the official `python:3.13-slim` image with
`--network none`, a read-only root, no capabilities, a non-root UID, read-only source and
config mounts, and a disposable named volume for ledger state. It resolves
`mcp.moomoo.com` and `webapi.moomoo.com` on the host, then shows those IPs and DNS are
unreachable from inside; only `lo` exists. In that container the gateway still accepts and
reconciles mocked responses, refuses a duplicate after a container restart, rejects an
over-cap order, halts on an unknown order id, blocks the `trading_order_place` name, and
fails closed on a mismatched bound account. The HALT file blocks submissions before the
transport.

This verifies isolation of the **mocked executor** only. Qoder's Moomoo MCP connector is a
separate surface and still exposes order-capable tools; this container does not restrict
it. There is no real sim-trade transport, credential proxy, or `trade:write` scope. No
real or Moomoo simulated order was submitted; the gateway's upstream is a deterministic
mock.

## Moomoo MCP setup

Official endpoint: `https://mcp.moomoo.com/mcp`
Transport: Streamable HTTP. Authentication: OAuth 2.1 in a browser.

### Qoder Desktop

1. Open **Settings → MCP / Connectors → Add**.
2. Name it `moomoo-mcp`, choose HTTP transport, URL `https://mcp.moomoo.com/mcp`.
3. Save, then run a read-only check such as:
   *"Use moomoo-mcp to get the latest price of AAPL."*
4. Approve the OAuth consent in the browser. Grant **`quote:read` only** (optionally
   `trade:read` for read-only balance display). Never grant `trade:write`.
5. In a new chat, confirm the tools with `mcp_list` and note their exact names — the
   official tool table is loaded dynamically and may change.

`config/moomoo-mcp.example.json` is a template for project-level `.mcp.json`; it is not
active. Adding it triggers OAuth, so do that only after deciding to connect.

### Claude Code

```bash
claude mcp add moomoo-mcp \
  --transport http \
  https://mcp.moomoo.com/mcp
```

### Claude Desktop / Cursor

```json
{
  "mcpServers": {
    "moomoo-mcp": {
      "url": "https://mcp.moomoo.com/mcp"
    }
  }
}
```

### Prerequisites and notes

- The remote MCP endpoint does **not** require OpenD. OpenD belongs to Moomoo's local
  OpenAPI/SDK route, not this connector.
- A Moomoo account login is required for OAuth.
- US real-time data may depend on your market-data entitlements and region. Delayed data
  is acceptable for paper research, but record the delay in your thesis.
- The MCP client stores and refreshes the OAuth token. Revoke access from the Moomoo
  dashboard if needed.
- Never share tokens, never type a trading password into chat, and never let the agent
  auto-fill one. Authentication is done by you in the browser.

### Safe verification prompts

- "What is the current price of AAPL?"
- "Show AAPL daily candles for the last 60 days."
- "What is my account balance?" (only if `trade:read` was granted)

Do not ask the agent to place, modify, or cancel orders.

## Configuration

`config/agent.toml` holds every hard cap:

| Key | Meaning |
| --- | --- |
| `mode` | Must be `paper`; any other value refuses to load |
| `allowlist` | US-listed symbols the agent may buy |
| `max_open_positions` | Maximum distinct positions |
| `max_position_pct` | Max single position as % of equity |
| `max_order_pct` | Max one-order notional as % of equity |
| `max_daily_loss_pct` | Daily loss that blocks new buys |
| `max_trades_per_day` | Cap on fills per UTC day |
| `commission_per_order` | Flat simulated commission |
| `slippage_bps` | Simulated slippage in basis points |

`config/agent.toml` also has a `[momentum]` table:

| Key | Meaning |
| --- | --- |
| `fast_window` | Fast SMA window (default 20) |
| `slow_window` | Slow SMA window (default 50) |
| `lookback` | Bars used for the momentum return (default 20) |
| `min_return_pct` | Minimum lookback return to buy (default 2%) |
| `max_extension_pct` | Maximum distance above the fast SMA; prevents chasing |
| `single_day_crash_pct` | Blocks entries and triggers exits on a one-day crash |
| `market_kill_switch_pct` | Blocks new buys when SPY/QQQ falls this much in a day |

Entry requires all of: `close > SMA(fast) > SMA(slow)`, lookback return at least
`min_return_pct`, price not more than `max_extension_pct` above the fast SMA, and no
single-day crash. Exit proposes a full sell when price loses the slow SMA, the lookback
return turns non-positive, or a crash day occurs. The daily loss cap and market kill
switch veto new buys independently.

Changing these values is a risk decision, not a tuning knob. The agent must never loosen
them to make a trade pass. The Phase 2 `[aegis]` table is described in
[AEGIS v1.1](#aegis-v11-phase-2).

## Paper trading rules

- Long-only US equities/ETFs from the allowlist. No shorting, options, crypto, or margin.
- Fills use the supplied reference quote plus/minus `slippage_bps`, minus commission.
- One position per symbol; average cost includes buy commission.
- The daily loss cap blocks new buys, but sells remain allowed so risk can be reduced.
- The market kill switch blocks new buys when SPY (or QQQ) drops beyond the configured
  daily threshold; open positions can still be sold.
- Every fill is stored in `data/paper_state.json`, including realized P&L and timestamp.
- Every dry run appends decisions and rejected proposals to `data/decision_log.jsonl`.
- Tests use synthetic series and quotes only; they never call Moomoo endpoints.

## Reproducing the demo

A clean checkout reproduces the code and the honesty checks, not the market data, because
Moomoo data is fetched interactively through MCP and stored locally.

1. `PYTHONPATH=src python3 -m unittest discover -s tests -q` — 384 synthetic-data tests.
2. Record a read-only account snapshot and a timestamped market snapshot through Moomoo
   MCP (`quote:read`), following the safe prompts above.
3. Run `aegis-dry-run` with the stored brief and verification registry. It prints
   BUY/HOLD/EXIT reasoning, rejections, and metrics, and appends to
   `data/aegis_signal_log.jsonl`.
4. Launch the dashboard and walk through Decisions → Rejections → Research → Risk.
5. State plainly that official fills are 0 and no return exists yet. The dashboard
   encodes this in its KPI row and provenance table.

The research brief and verification registry under `data/research/` are included because
they are part of the evidence chain. Account snapshots, market snapshots, ledgers, and
reports under `data/*.json*`, `data/market/`, and `reports/` are gitignored local state.
Sanitized copies of the decision log, signal log, and latest dry-run report are included
under `docs/submission/evidence/`.

## Submission materials

| Deliverable | Location | Status |
| --- | --- | --- |
| Project summary and description | `docs/submission/submission_copy.md` | Ready to paste |
| Deck outline | `docs/submission/presentation_outline.md` | Outline only; `.pptx` not generated |
| Demo script and storyboard | `docs/submission/demo_script.md` | Script only; video not recorded |
| Organizer checklist | `docs/submission/requirements_check.md` | Gaps disclosed |
| Decision and signal logs | `docs/submission/evidence/` | Sanitized copies included |
| Runnable package | `src/trading_agent`, `config`, `tests` | Included |

The deck and video are deliberately not committed: generating the Qoder deck and recording
the demo are user actions. Keep the zero-fill statement on the title and results slides.

## Roadmap

- **Phase 0:** config, deterministic risk engine, local paper broker, CLI with an
  explicit confirmation gate, unit tests.
- **Phase 1 (done):** Moomoo MCP read-only snapshots, competition-account resolver,
  momentum rules, dry-run proposals, JSONL decision logging, sourced research-brief
  validation, and a read-only risk audit report.
- **Phase 2 (done):** cloud research parsed into a schema-v1 brief, independent
  verification registry with a long gate, AEGIS v1.1 strategy and book-level risk engine,
  one read-only dry run with explainable output, rejection log, and metrics; plus the
  read-only dashboard.
- **Phase 3A (done):** offline simulated broker with injected transport, account
  validation, URL allowlist, redirect refusal, response tripwires, persistent
  deduplication, and mock-only tests. Disabled and not wired into the CLI.
- **Phase 3B (blocked):** cloud scheduling, Vault OAuth, and any autonomous execution.
  The mocked two-operation executor is now verified inside a default-deny container, but
  there is no real sim-trade transport, credential proxy, or `trade:write` scope. These
  still need the egress-isolation plan, a kill-switch drill, and an explicit user decision.
- **Phase 4:** backtest the AEGIS and momentum rules on stored candles, including costs.
- **Phase 5:** optional Moomoo `sim_trade_*` paper orders, only after the isolation plan is
  satisfied and each order is explicitly approved. No `trade:write` is requested now.
- **Phase 6:** live trading — intentionally not implemented here; it would require a
  separate, explicitly approved project.

## Sources

- [Moomoo MCP Overview](https://open.moomoo.com/mcp-docs/overview)
- [Moomoo MCP Quick Start](https://open.moomoo.com/mcp-docs/quick-start)
- [Moomoo MCP Authentication](https://open.moomoo.com/mcp-docs/authentication)
- [Moomoo MCP Available Tools](https://open.moomoo.com/mcp-docs/available-tools)
- [Moomoo MCP FAQ](https://open.moomoo.com/mcp-docs/faq)
- [Moomoo Skill Hub](https://www.moomoo.com/skillhub/openapi)
