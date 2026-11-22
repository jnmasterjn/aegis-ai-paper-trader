# Organizer requirements check

Source: <https://luma.com/oezyv35j> (retrieved 2026-11-22). Organizer: Alibaba Cloud SG
events. The page marks judging criteria as "subjected to change"; recheck before the
deadline.

## Verbatim requirements

- Deadline: "30 November 2026, 23:59 SGT".
- Development and trading window: "17- 28 Nov".
- Finalists: "The top 10 entries will be shortlisted for final judging", "8 Dec -
  Top 10 finalists presentation".
- Paper account: "$100,000 USD initial paper account balance."
- Tools: "Use Qoder to build your agents and skills and connect to the Moomoo MCP to test
  your approach with simulated funds. No live capital is required."
- Submission: "Submit a Qoder-generated presentation deck together with a runnable
  trading-agent package. Your submission should include your strategy explanation, risk
  limits, a log of trading decisions, trade fills and results, and a demo showing what
  worked, what failed, and why."

## Judging criteria and where this repo answers them

| Criterion | Weight | Evidence in this repository |
| --- | --- | --- |
| Risk-adjusted return | 25% | Not scoreable: 0 official fills, 0 return. Disclosed on the dashboard and in the deck. Risk process is shown instead of fabricated performance. |
| Qoder and Qoder Cloud Agent usage | 30% | Qoder built and tested the package and dashboard; a Qoder Cloud Agent produced the pre-market research report; reusable CLI, reports, JSONL logs, and dashboard loader. No Cloud Agent scheduling or Vault automation is claimed. |
| Strategy and risk design | 30% | AEGIS v1.1 rules with explicit invalidation, verification gate, 7 configured limits, 2 kill switches, ATR stops, and logged vetoes. See `README.md` and `config/agent.toml`. |
| Reusability and documentation | 15% | 384 tests, README, dashboard docs, submission deck outline, demo script, isolation plan, mock-only broker suite. |

## Deliverable checklist

- [x] Runnable trading-agent package (`src/trading_agent`, tests, config)
- [x] Strategy explanation with entry, exit, and invalidation conditions
- [x] Risk limits and kill switches documented and enforced
- [x] Log of trading decisions (`docs/submission/evidence/aegis_signal_log.jsonl`, `docs/submission/evidence/decision_log_redacted.jsonl`)
- [ ] Trade fills and results — **none exist; disclosed as 0 official fills**
- [x] Demo plan showing what worked, what failed, and why
- [ ] Qoder-generated deck — outline ready, generation is a user action
- [ ] Demo video — script ready, recording is a user action
- [ ] Submission form — submission is a user action

## Compliance notes

- No live capital, no live order tool, and no `trade:write` scope were used.
- Paper-trading performance does not predict live returns (organizer statement).
- The organizer offers a free Qoder Pro month and 1500 credits tied to the Luma email;
  activation is outside this repository.
