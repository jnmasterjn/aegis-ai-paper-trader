# Demo video storyboard and script

Target length: 3 min 45 s. Format: screen recording with voice-over and captions.
Record on a machine where the local `data/` artifacts exist; the dashboard is local and
read-only. Do not show the full account number, tokens, or the browser address bar during
OAuth.

## Storyboard

| Time | Shot | On-screen action | Caption |
| --- | --- | --- | --- |
| 0:00 | Title card | Static title over the architecture diagram | "AEGIS AI — 0 official fills. No return claimed." |
| 0:12 | Terminal | Run the test suite; show the final "Ran 384 tests ... OK" | "384 tests, synthetic data only" |
| 0:30 | Editor | Scroll the package tree: `src/trading_agent/`, `dashboard/`, `tests/` | "Research → verification → strategy → risk → audit" |
| 0:45 | Terminal | Run the dashboard loader one-liner; show masked account | "Provenance is computed, not asserted" |
| 1:00 | Dashboard | Launch Streamlit; Overview tab | "Equity 100,000; positions 0; orders sent 0" |
| 1:20 | Dashboard | Decisions tab; expand one symbol's failed rules | "8 HOLD decisions; every failed rule shown" |
| 1:45 | Dashboard | Rejections tab | "Research and risk vetoes are logged" |
| 2:05 | Dashboard | Research tab; status counts and contradictions | "Cloud claims treated as untrusted" |
| 2:30 | Dashboard | Risk & Freshness tab; limits, kill switches, freshness | "Limits vs observed state; stale data is flagged" |
| 2:55 | Dashboard | Provenance tab; five categories | "Official fills 0; dry-run decisions separate" |
| 3:10 | Editor | Open `sim_trade_broker.py`; highlight "not wired" and injected transport | "Broker exists, disabled, mock-tested" |
| 3:25 | Editor | Open `docs/autonomy_isolation_plan.md` | "Activation needs OS-level isolation" |
| 3:40 | Title card | Contact/links; disclaimer | "Educational. Not financial advice." |

## Voice-over script

**[0:00]**
"This is AEGIS AI, my entry for the Moomoo x Qoder paper-trading challenge. I want to
start with the most important number: official fills are zero. No order was sent, so no
return is claimed. This demo shows what the agent does, what it refused to do, and why."

**[0:12]**
"The core package is Python standard library only. The full suite is three hundred eighty-four
tests. They use synthetic fixtures; no test touches a trading or simulated-trading
endpoint."

**[0:30]**
"The pipeline is research, verification, strategy, risk, and audit. The Moomoo MCP
connection is read-only, used only to fetch quotes and candles into a timestamped
snapshot."

**[0:45]**
"The dashboard loader masks the account and computes provenance and freshness itself. It
makes no network calls and writes nothing."

**[1:00]**
"The Overview tab shows equity, cash, positions, official fills, orders sent, and daily
P&L. Positions are zero and the fill count is zero. The daily P&L source is labelled as
user-supplied; it is not derived from Moomoo."

**[1:20]**
"Every symbol gets a BUY, HOLD, or EXIT evaluation with the measured indicators and every
failed rule. On the last run, all eight allowlist symbols were HOLD. Here you can see
exactly which rule failed and by how much."

**[1:45]**
"Rejections are not hidden. Research vetoes and risk-engine vetoes appear with their
reasons and timestamps. The rules say rejected proposals must be recorded, and they are."

**[2:05]**
"Cloud research is treated as untrusted input. Each claim is joined to an independent
verification status. Only a verified, bullish, material claim can act as a catalyst.
Contradictions are surfaced, not discarded."

**[2:30]**
"The risk tab compares configured limits against observed state: position count, gross
exposure, daily-loss block, trade cap, and both kill switches. Freshness is explicit:
fresh, aging, stale, clock skew, or unknown."

**[2:55]**
"The provenance ledger keeps five categories separate: official competition fills, local
simulated fills, dry-run decisions, research claims, and synthetic test rows. With zero
fills, the dashboard shows decisions and context only."

**[3:10]**
"Why no paper trades? Moomoo couples simulated order submission to the `trade:write`
scope, and that scope also exposes live order tools. I built an offline broker with an
injected transport, URL allowlisting, redirect refusal, response tripwires, and
deduplication, but it is deliberately not wired in. It has thirty-five mock-only tests."

**[3:25]**
"Activating it would require OS-level egress isolation, a kill-switch drill, reconciliation,
and an explicit decision. A URL check inside one process is not isolation, and I do not
claim it is."

**[3:40]**
"AEGIS AI is a working research-to-risk pipeline that refuses to trade without evidence.
Zero official fills is a design outcome, not a hidden result. This is educational and not
financial advice."

## Recording checklist

- Terminal font large enough for 1080p; hide personal paths where possible.
- Dashboard: light theme, browser zoom 100%, no full account number.
- Cut the test run if it exceeds 20 s; keep the final summary line.
- Add captions for all numbers; keep the zero-fill statement visible at start and end.
- Do not overlay an equity curve or hypothetical return.
