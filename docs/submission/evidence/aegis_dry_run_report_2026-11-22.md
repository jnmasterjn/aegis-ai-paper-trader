# AEGIS v1.1 Read-Only Dry Run

- Run ID: `aegis-2026-11-20-22b304debe39`
- As of: `2026-11-22T10:15:00Z`
- Market data date: `2026-11-20`
- Orders sent: **0**
- Executed: **false**

## Research and verification

- Research eligible: NVDA
- Research rejected: AAPL
- Long-eligible after verification: none
- Verification verdicts: 8
- Contradictions recorded: 6

## Market regime

- Status: **RISK_OFF**
- Risk-on: false
- close 689.81 is below SMA50 760.03
- 5-session return -8.56% is below -3.0%
- daily change -3.64% is below -2.0%
- close 608.45 is below SMA50 710.88
- 5-session return -10.51% is below -3.0%
- daily change -5.67% is below -2.0%

## Evaluations

| Symbol | Action | Close | SMA20 | RSI14 | RelVol | Research | Blocked at |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AAPL | HOLD | 342.56 | 347.3066 | 46.5893 | 1.6916 | RESEARCH_REJECTED |  |
| AMZN | HOLD | 246.82 | 257.4215 | 42.3035 | 1.4714 | NOT_ASSESSED |  |
| GOOGL | HOLD | 265.29 | 289.4495 | 27.7824 | 1.3488 | NOT_ASSESSED |  |
| META | HOLD | 560.84 | 618.5645 | 30.2697 | 1.216 | NOT_ASSESSED |  |
| MSFT | HOLD | 484.52 | 522.0427 | 35.0163 | 1.666 | NOT_ASSESSED |  |
| NVDA | HOLD | 125.53 | 181.457 | 15.0467 | 2.4364 | AVOID |  |
| QQQ | HOLD | 608.45 | 678.5305 | 26.6441 | 2.5961 | DECLARED_REJECTION |  |
| SPY | HOLD | 689.81 | 747.8075 | 24.9356 | 2.8888 | DECLARED_REJECTION |  |

## Proposals (not sent)

No proposals were generated.

## Rejected signals

No signals were rejected.

## Benchmark-ready metrics

- Equity: 100000.00 USD
- Gross exposure: 0.00%
- Cash: 100.00%
- Daily P&L: 0.00 (0.00%)
- Drawdown from peak: 0.00%
- Risk budget per trade: 500.00
- Signals: 0 BUY, 8 HOLD, 0 EXIT
- Rejections: 0 research, 0 risk, 0 data

## Limitations

- Research claims are advisory and untrusted until independently verified.
- Only VERIFIED or CORROBORATED bullish claims without unresolved material bearish claims can unlock a long entry.
- ATR stops are computed for proposals; no paper fill or stop order is sent.
- Report RSI uses Cutler averaging; AEGIS computes Wilder RSI and values may differ.
- The snapshot supports SMA20/SMA50 checks; no 200-day regime is evaluated.
- No brokerage order, simulated-trade tool, or cloud permission change is made by this run.

Simulated paper research only. No order was sent. Not financial advice.

