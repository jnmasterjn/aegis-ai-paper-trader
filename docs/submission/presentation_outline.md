# Presentation deck outline

Format: Qoder-generated deck (slides), 10-12 slides, 8-10 minutes, plus live or recorded
demo. Every claim below is backed by a file in this repository; no performance figure
exists because official fills are 0.

Judging weights to address explicitly: risk-adjusted return 25%, Qoder and Qoder Cloud
Agent usage 30%, strategy and risk design 30%, reusability and documentation 15%.

## Slide 1 — Title and the one honest number

- AEGIS AI — Verification-Gated Paper Trading Agent
- One-line thesis and the badge: **Official fills: 0. No return claimed.**
- Speaker note: state the zero-fill status before anything else; it frames the whole talk.

## Slide 2 — Problem and thesis (45 s)

- LLM trading agents fail in two ways: invented facts and unbounded risk.
- Thesis: an agent should be judged by what it refuses as much as by what it proposes.
- Edge claim: verification-gated momentum with deterministic, pre-trade risk vetoes.
- Invalidation: if verified catalysts stop predicting follow-through, or if the risk gate
  blocks more good trades than bad ones over a measured sample, the strategy is wrong.

## Slide 3 — Architecture (60 s) [Qoder usage]

- Moomoo MCP (read-only) → timestamped snapshot → research brief → independent
  verification registry → AEGIS strategy → risk engine → decision log → dashboard.
- No order tool exists in the call graph. `order_intent.sent` is false by construction.
- Visual: the diagram from `README.md`.

## Slide 4 — Research gate (60 s) [strategy and risk]

- Cloud research is untrusted input. Each claim needs a source and timestamp.
- Verification statuses: VERIFIED and CORROBORATED can unlock a long only when BULLISH
  and material. SINGLE_SOURCE, ALLEGED_UNVERIFIED, UNVERIFIABLE, and CONTRADICTED cannot.
- 2026-11-22 example: NVDA set to AVOID on verified bearish catalysts plus an unresolved
  SEC-probe claim; AAPL failed the 72-hour catalyst freshness gate.
- Rejections are logged, not hidden.

## Slide 5 — Strategy and invalidation (60 s)

- Long-only US equities/ETFs from an 8-symbol allowlist; no shorting, options, or margin.
- Entry requires all of: close above SMA20, Wilder RSI14 50-70, 5-session breakout,
  relative volume above 1.2x, benign daily move, and a healthy SPY/QQQ regime.
- Exit on SMA20 loss, RSI below 45, or a 6% down day; ATR stop honoured.
- Invalidation is explicit: regime deterioration blocks entries; a failed rule is printed
  with its measured value.

## Slide 6 — Risk design and kill switches (60 s) [strategy and risk]

- Book limits: 3 positions, 10% per position, 30% gross, 0.5% planned risk per trade,
  2x ATR stops, 1% daily-loss block, 3% drawdown reduce-only, 5 trades per day.
- Kill switches: 2% daily loss and a 4% SPY/QQQ down day block new buys; exits still work.
- Sizing is the minimum of risk budget, position cap, gross cap, and cash; floored to
  shares. Limits are never loosened to force a trade.

## Slide 7 — Dashboard walkthrough (90 s) [Qoder usage, documentation]

- KPI row: equity, cash, positions, **official fills 0**, orders sent 0, daily P&L.
- Decisions tab: BUY/HOLD/EXIT with failed rules and reasons.
- Rejections tab: research and risk vetoes with sources.
- Research tab: claims, verification status, accepted catalysts, contradictions.
- Risk tab: configured vs observed limits, kill switches, data freshness.
- Every table carries a provenance label; synthetic test rows are excluded.

## Slide 8 — What happened on 2026-11-22 (60 s)

- Regime RISK_OFF; SPY -3.64% and QQQ -5.67% on the stored 2026-11-20 session.
- 8 symbols evaluated, 8 HOLD, 0 proposals, 0 orders.
- NVDA AVOID; AAPL research-rejected; SPY and QQQ declared rejections by policy.
- The system did nothing, and every reason is in the log.

## Slide 9 — What worked, what failed, why (60 s)

- Worked: fail-closed research gate; deterministic risk; full audit trail; 384 tests;
  dashboard that refuses to fabricate performance.
- Failed or blocked: no official paper trades. Moomoo couples simulated order submission
  to `trade:write`, which also exposes live order tools, so the broker is deliberately
  disabled.
- Also failed: cloud scheduling was not deployed; the two research artifacts are manual.
- Why: safety scope, not capability. The offline broker and tests exist; activation needs
  OS-level isolation and an explicit user decision.

## Slide 10 — Qoder usage map (45 s) [30% criterion]

- Qoder agent: implemented and tested the strategy, risk engine, research parser,
  verification gate, offline broker, and this dashboard.
- Qoder Cloud Agent: produced the pre-market research report used as untrusted input.
- Reusable outputs: CLI package, JSON/Markdown reports, JSONL audit logs, dashboard loader
  with tests, and a documented isolation plan.
- Be precise: no Cloud Agent scheduling or Vault automation was deployed.

## Slide 11 — Reusability and roadmap (45 s) [15% criterion]

- Dependency-free core (Python 3.11 stdlib); optional Streamlit dashboard.
- 384 tests, synthetic data only; reproduction steps in `README.md`.
- Roadmap: backtest on stored candles, egress isolation, approved paper execution, then
  only with a separate decision, live scope.

## Slide 12 — Close (15 s)

- AEGIS AI is a working research-to-risk pipeline that refuses to trade without evidence.
- Zero official fills is a design outcome, not a hidden result.
- Repository, deck, and demo are available for review.

## Production notes

- Generate the deck with Qoder from this outline and the repository.
- Keep the zero-fill badge on the title and results slides.
- Do not add hypothetical equity curves. A dashed "no fills" placeholder is acceptable.
- Include the test-suite terminal output as a screenshot on slide 11.
