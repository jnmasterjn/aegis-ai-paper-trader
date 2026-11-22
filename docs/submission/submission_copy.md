# Submission copy

Deadline: **30 November 2026, 23:59 SGT**. Submission: a Qoder-generated presentation
deck plus a runnable trading-agent package, including strategy explanation, risk limits,
a log of trading decisions, trade fills and results, and a demo showing what worked, what
failed, and why.

## Project title

AEGIS AI — Verification-Gated Paper Trading Agent

## One-sentence summary (limit: under 100 characters)

> Verification-gated AI paper trader: research, independent checks, deterministic risk.

Character count: 85. No order was sent; official fills are 0.

## Description (limit: under 1000 characters)

> AEGIS AI is a paper-only trading agent built with Qoder for the Moomoo x Qoder
> challenge. It converts a cloud research brief into machine-checkable claims, verifies
> each claim against an independent registry, evaluates a long-only momentum strategy on
> eight US symbols, and applies deterministic book-level risk limits before emitting a
> BUY, HOLD, or EXIT decision. A read-only Streamlit dashboard shows every evaluation,
> rejection, limit, data timestamp, and provenance label. The agent used read-only Moomoo
> scopes only and never sent an order: Moomoo couples simulated order submission to
> `trade:write`, which also exposes live order tools, so execution stays disabled and
> manual. Official fills: 0. No return is claimed. 384 synthetic-data tests cover the
> strategy, risk engine, research gate, offline broker, and dashboard. Educational, not
> financial advice.

Character count: 863 (including spaces). Recheck before pasting.

## Required disclosures

- **Official competition fills: 0.** No order, simulated or live, was ever sent to Moomoo.
- **No performance is claimed.** There is no return, drawdown, or Sharpe figure to report;
  the dashboard refuses to draw an AEGIS performance line without fills.
- **Dry-run decisions only.** The latest run (2026-11-22) evaluated 8 symbols, produced
  0 proposals, and logged 8 HOLD decisions, including research and risk vetoes.
- **Research evidence is advisory.** Cloud research was treated as untrusted input and
  passed through an independent verification registry before it could influence a
  decision.
- **Execution isolation is not claimed.** An offline simulated broker exists but is
  disabled. An in-process URL allowlist is not OS-level isolation; see
  `docs/autonomy_isolation_plan.md`.
- **Educational only.** This is not financial advice.

## Links to include in the form

- Repository / package: this project directory (publish only after your own review).
- Deck: generated from `docs/submission/presentation_outline.md`.
- Demo video: recorded from `docs/submission/demo_script.md`.

## Source for requirements

- Organizer listing: <https://luma.com/oezyv35j> (retrieved 2026-11-22).
- Judging weights quoted there: risk-adjusted return 25%, Qoder and Qoder Cloud Agent
  usage 30%, strategy and risk design 30%, reusability and documentation 15%.
- Moomoo paper trading: simulated funds only; paper performance does not predict live
  returns.

## Known gaps and how they are handled

| Gap | Handling |
| --- | --- |
| No competition trades | Stated up front; dashboard KPI is 0 official fills |
| Risk-adjusted return cannot be scored | Process metrics and refusal discipline shown instead of invented returns |
| No Cloud Agent deployment | Cloud research report exists; scheduling was not deployed |
| Dashboard not hosted | Runs locally; launch commands and screenshots in the deck |
| Automated execution off | Explained as a deliberate scope decision, with an isolation plan |
