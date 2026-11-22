# AEGIS — PRE-MARKET RESEARCH REPORT

**Moomoo x Qoder AI Trading Agent Challenge — Research Division**

| Field | Value |
|---|---|
| Report ID | AEGIS-PMR-2026-11-22-01 |
| Session designation | Pre-market research for the **Monday 2026-11-23** U.S. cash session |
| Execution timestamp (UTC) | **2026-11-22T09:50:01Z** (research began) — report compiled **2026-11-22T09:54Z** |
| Execution timestamp (New York) | **2026-11-22 04:50–04:54 EST** |
| Market status at execution | **CLOSED** — Sunday. U.S. cash equities reopen Monday 2026-11-23 at 09:30 ET. |
| Last completed session | **Friday 2026-11-20** (regular session 09:30–16:00 ET; post-market prints to ~20:00 ET) |
| Execution environment | **CLOUD SANDBOX** — see §0 |
| Classification | Advisory research only. **No executable order instructions.** |

---

## 0. EXECUTION ENVIRONMENT & SCOPE DISCLOSURE

**Did this task run in the cloud?** Yes. This workflow executed in an isolated cloud sandbox (Linux container, working directory `/data`), with outbound HTTPS access to public market-data and news endpoints. It ran without any brokerage connectivity.

**What this task did**
- Read public HTTP endpoints (Yahoo Finance, Nasdaq, CNBC quote/news services, federalreserve.gov, nvidia.com/investor, cnbc.com, nbcnews.com, reuters.com, anthropic.com, apple.com) and public web search.
- Computed technical statistics locally from retrieved daily OHLCV series (methodology in §10).
- Wrote exactly one new output file (this report). **No existing file was modified.**

**What this task did not do — and cannot do**
- No brokerage account, balance, position, order-book or portfolio data was accessed or requested.
- No Moomoo trading tool, API key, OAuth scope or `trade:write` authorization was requested or used.
- No order was placed, modified, or cancelled; no order instruction of any kind is contained in this document.
- No password, OTP, token or secret was requested, supplied or stored.
- Both Reuters article URLs that returned HTTP 401 (paywall) were **not** circumvented; secondary reporting is cited instead. The Stooq endpoint was found to be gated behind a JavaScript proof-of-work challenge and was **abandoned rather than bypassed**.

**Advisory-only notice.** This document is informational research. It is not investment advice, not a recommendation, not a solicitation, and contains no entry, exit, sizing, hedge or stop instructions. Any decision remains the reader's alone.

---

## 1. EXECUTIVE SUMMARY

Three findings dominate:

1. **The AI-leadership complex broke down on Friday 2026-11-20, driven by company-specific governance and legal risk rather than macro data.** NVIDIA fell **−14.01%** on a Reuters report that the SEC is examining its accounting; AMD fell **−13.25%** the day after a short-seller report alleged China exposure; the Nasdaq-100 closed **19.8% below its record** and the Nasdaq Composite erased its 2026 gains. The S&P 500 and Dow entered correction.

2. **Every one of SPY, QQQ, NVDA and AMD made its 52-week closing high on the same date, 2026-10-06, and all now sit below their 20-, 50- and 200-day averages.** That is a synchronised de-rating of a single factor, not idiosyncratic noise. **AAPL is the exception**: its closing high was 2026-11-13, it is 3.8% from that high, and it remains **13% above its 200-day average** — consistent with the "anti-AI / low-capex" rotation narrative.

3. **Risk transmission is now two-way.** Equities fell hard and long-duration yields rallied sharply (10Y −14 bp on Friday to 4.912%), which is classic risk-off, yet the Fed held at 3.75–4.00% on 2026-10-28 with **two dissents preferring a hike** and next meets **2026-12-09**. Wednesday 2026-11-25 delivers a five-release data cluster including October PCE, two sessions after Monday's open, into a Thanksgiving-shortened week.

**Overall market-risk assessment: HIGH (4 of 5). Direction: risk-off, with elevated gap risk. See §8.**

---

## 2. MARKET SNAPSHOT — as of the 2026-11-20 close

### 2.1 Benchmarks, rates and cross-asset

| Instrument | Last | Change | Source / as-of |
|---|---|---|---|
| S&P 500 (^GSPC) | 6,910.39 | −3.70% | Yahoo/Nasdaq, 2026-11-20 21:35Z |
| Nasdaq Composite | — | −5.30% | NBC News, 2026-11-20 16:37 ET update |
| Nasdaq-100 | — | −5.6% intraday / −19.8% vs record | CNBC 2026-11-19; JorgAI 2026-11-21 |
| Dow Jones Industrial Average | — | −1.90% | NBC News, 2026-11-20 |
| SPY | **689.81** | **−3.64%** | Yahoo + CNBC (2 sources) |
| QQQ | **608.45** | **−5.67%** | Yahoo + CNBC (2 sources) |
| CBOE VIX | **35.89** | +26.2% d/d (28.44 → 35.89); +56.7% on the week | Yahoo ^VIX, 2026-11-20 21:15Z |
| U.S. 10Y yield | **4.912%** | −14.0 bp d/d; −20.9 bp on the week | Yahoo ^TNX, 2026-11-20 19:59Z |
| U.S. 30Y yield | 5.303% | −9.8 bp d/d | Yahoo ^TYX |
| U.S. 13-week bill | 4.122% | −0.3 bp d/d | Yahoo ^IRX |
| Dec E-mini S&P futures (ES) | 6,935.00 | +0.36% vs cash close | Yahoo ES=F, last tick 2026-11-20 16:59 ET |
| Dec E-mini Nasdaq-100 futures (NQ) | 25,126.50 | — | Yahoo NQ=F, 2026-11-20 16:59 ET |
| WTI crude (front) | $83.41 | +0.24% d/d | Yahoo CL=F |
| U.S. Dollar Index | 103.81 | −0.09% d/d (near 52w high 103.97) | Yahoo DX-Y.NYB |
| Fed funds target range | **3.75%–4.00%** | held 2026-10-28, 10–2 vote | federalreserve.gov (primary) |

Notes: the S&P 500 fell on all five sessions of the week and closed **8.6% lower on the week** (JorgAI, 2026-11-21), **11.6% below its 2026-10-06 record close**. SPY's seventh consecutive down day was Friday — its worst streak since the COVID period per NBC.

### 2.2 Friday post-market prints (thin, single-venue — informational only)

| Symbol | Friday close | Post-market last | Move vs close |
|---|---|---|---|
| SPY | 689.81 | 697.49 | +1.11% (25.4M sh) |
| QQQ | 608.45 | 617.74 | +1.53% (11.5M sh) |
| NVDA | 125.53 | 130.01 | +3.57% (41.7M sh) |
| AMD | 424.39 | 439.39 | +3.53% (1.6M sh) |
| AAPL | 342.56 | 344.87 | +0.67% (8.6M sh) |

Source: CNBC quote service, `ExtendedMktQuote` field, retrieved 2026-11-22T09:5xZ. **These are not Monday pre-market marks.** CME futures were closed at execution time and reopen Sunday 2026-11-22 18:00 ET (23:00 UTC) — after this report.

---

## 3. SPY — SPDR S&P 500 ETF Trust

### 3.1 Price & technical context (computed from retrieved daily closes)

| Metric | Value |
|---|---|
| Close 2026-11-20 | **689.81** (−3.64%; −18.38 d/d from 715.87) |
| Session range | 686.75 – 718.29 |
| Volume | 151.05M vs 20-day avg 52.41M (**2.88×**) |
| 52-week high / low | 781.62 / 629.28 |
| Distance from 52-week high | **−11.75%** (from 2026-10-06 closing high 779.09: −11.5%) |
| SMA20 / SMA50 / SMA200 | 747.81 / 760.18 / 732.76 — price **below all three** |
| RSI(14) | **29.4** (oversold) |
| ATR(14) | 16.07 (**2.33%** of price) |
| 5-day / 1-month / 3-month return | −8.56% / −9.71% / −9.65% |
| 1-year / YTD return | +4.7% / +1.2% |

### 3.2 Latest verifiable developments

| Date (published) | Item | Source |
|---|---|---|
| 2026-11-20, 09:20 ET (upd. 16:37 ET) | S&P 500 −3.7% to 6,910.39; seventh straight decline, worst streak since the pandemic; S&P and Dow enter correction; Nasdaq −5.3%, erasing 2026 gains. Sell-off described as the culmination of a slide since early October driven by elevated oil, rising rates, corporate leverage, sticky inflation, supply-chain friction and a weakening consumer. Charles Schwab's Kevin Gordon cited an increasingly "hawkish" Fed signalling aggressive hikes. | [NBC News](https://www.nbcnews.com/business/markets/anthropic-shares-markets-selloff-nasdaq-rcna610394) |
| 2026-11-20 | "Major Stock Indexes Sink, Wipe Out 2026 Gains as AI Trade Melts Down; Nvidia Leads Tech Rout, Anthropic Slides After IPO." | [Investopedia](https://www.investopedia.com/stock-market-today-dow-jones-s-and-p-500-nasdaq-11202026-12266027) |
| 2026-11-20 | "Tech Rout Deepens as Nvidia…" live coverage. | [WSJ](https://www.wsj.com/livecoverage/stock-market-today-dow-sp-500-nasdaq-11-20-2026) |
| 2026-11-19 | Nasdaq-100 −5.6%, entering bear-market territory intraday (−20% from high). | [CNBC](https://www.cnbc.com/2026/11/19/stock-market-today-live-updates.html) |
| 2026-10-28, 14:00 ET | FOMC holds 3.75%–4.00%; "Inflation remains elevated"; **Cook and Hammack dissent, preferring a 25 bp hike**. | [Federal Reserve](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm) |
| 2026-09-16 | FOMC raised the target range 25 bp to 3.75%–4.00%. | [Federal Reserve](https://www.federalreserve.gov/newsevents/pressreleases/monetary20260916a.htm) |

### 3.3 Bullish factors
- **Oversold condition on a dated basis:** RSI(14) 29.4 with price 7.8% below its 20-day average — a stretched short-term deviation.
- **Friday post-market stabilisation:** SPY recovered 1.11% after the close; ES futures settled 0.36% above cash.
- **Rate relief:** 10Y −14 bp and 30Y −9.8 bp on Friday is supportive for equity duration if it persists.
- **Fundamental backdrop is not deteriorating:** NVDA grew revenue 103% YoY and guided Q4 to $130B; AAPL guided December-quarter revenue +7–10% vs +6.1% consensus.
- **Index still positive on the year** (+1.2% YTD). Correction, not yet a bear market, for the S&P.

### 3.4 Bearish factors
- **Trend structure broken:** price below SMA20, SMA50 and SMA200 simultaneously; SMA200 (732.76) now acts as overhead.
- **Distribution volume:** 2.88× the 20-day average on a −3.6% day.
- **Momentum:** seven consecutive down days; −11.5% from the 2026-10-06 peak in 31 sessions.
- **Policy risk:** two FOMC voters wanted to hike in October; Chair Warsh is described as willing to tighten further; next decision 2026-12-09.
- **Event density:** Oct PCE + Q3 GDP second estimate + durable goods + claims all at 2026-11-25 08:30 ET, plus the Beige Book at 14:00 ET.
- **Liquidity risk:** Thanksgiving closure 2026-11-26 and a 13:00 ET half-day on 2026-11-27.

### 3.5 Reference levels (observational, not instructions)
Prior close 715.87 · Friday low 686.75 · 52-week low 629.28 · SMA200 732.76 · SMA50 760.18. The 686.75 low and the 629.28 52-week low are the two dated downside reference points in the retrieved series.

---

## 4. QQQ — Invesco QQQ Trust (Nasdaq-100)

### 4.1 Price & technical context

| Metric | Value |
|---|---|
| Close 2026-11-20 | **608.45** (−5.67%; from 645.04) |
| Session range | 606.23 – 643.28 |
| Volume | 134.36M vs 20-day avg 51.91M (**2.59×**) |
| 52-week high / low | 762.86 / 555.60 |
| Distance from 52-week high | **−20.24%** (from 2026-10-06 closing high 759.66: −19.9%) |
| SMA20 / SMA50 / SMA200 | 678.53 / 710.96 / 683.06 — price **below all three** |
| RSI(14) | **31.4** |
| ATR(14) | 21.13 (**3.47%** of price) |
| 5-day / 1-month / 3-month | −10.51% / −13.63% / −13.86% |
| 1-year / YTD return | +3.1% / **−1.0%** |

### 4.2 Latest verifiable developments
- **2026-11-20** — Nasdaq-100 closed **19.8% below its record**, 49 points above the conventional bear-market line (JorgAI, [source](https://jorgai.com/blog/stock-market-week-november-23-27-2026), 2026-11-21). Nasdaq Composite erased all 2026 gains (NBC, 2026-11-20).
- **2026-11-19** — Anthropic, the largest new AI listing, priced at $83.00 (2026-11-18, [Anthropic](https://www.anthropic.com/news/anthropic-prices-initial-public-offering)) and fell ~9% on 2026-11-20, "just a few dollars above the IPO price" (NBC). The record-setting debut failed to restore confidence ([Reuters](https://www.reuters.com/business/finance/anthropics-historic-debut-put-ais-promise-peril-wall-st-test-2026-11-19/)).
- **2026-11-19** — Nasdaq-100 −5.6% intraday, entering bear territory ([CNBC live updates](https://www.cnbc.com/2026/11/19/stock-market-today-live-updates.html)).
- Constituent-specific shocks: NVDA accounting probe (2026-11-20) and AMD short-seller report (2026-11-19) — see §5 and §6.

### 4.3 Bullish factors
- **Largest weight reported a strong quarter:** NVDA's $115.8B revenue and $130B Q4 guide are accretive to index-level earnings if the governance overhang is contained.
- **Rate sensitivity cuts both ways:** Friday's 14 bp decline in the 10Y is the single most supportive variable for long-duration growth equities.
- **Post-market rebound** of 1.53%, stronger than SPY's 1.11%, suggesting no additional late-session liquidation.
- **Concentration has already been de-risked by price:** a 19.9% drawdown has removed a large share of the froth from the October peak.

### 4.4 Bearish factors
- **Deepest drawdown of the three broad vehicles:** −19.9% from the record; −1.0% YTD.
- **SMA200 at 683.06 sits 12.3% above the close** — a substantial overhead supply band.
- **Structural concentration:** a two-name (NVDA/AMD) governance shock produced a −5.7% index day. This is a feature of the vehicle, not a temporary condition.
- **New-issue supply:** a ~$1.3tn-scale AI listing trading only marginally above its IPO price is a potential source of continued supply and sentiment drag.
- **Volatility regime:** ATR 3.47% per day — a one-standard-deviation week is roughly ±7%.

### 4.5 Reference levels (observational)
Friday low 606.23 · 52-week low 555.60 · SMA200 683.06 · prior close 645.04.

---

## 5. NVDA — NVIDIA Corporation

### 5.1 Price & technical context

| Metric | Value |
|---|---|
| Close 2026-11-20 | **125.53** (−14.01%; from 145.98) |
| Session range | 124.50 – 143.73 |
| Volume | 626.37M (Yahoo) / 633.42M (Nasdaq) vs 20-day avg 259.98M (**≈2.4×**) |
| 52-week high / low | **243.37 / 124.50** — the 52-week low was set **on Friday** |
| Distance from 52-week high | **−48.42%** (from 2026-10-06 closing high 239.24: −47.5%) |
| Close vs 52-week low | **+0.83%** |
| SMA20 / SMA50 / SMA200 | 181.46 / 207.00 / 203.35 — price **far below all three** |
| RSI(14) | **13.7** (deeply oversold) |
| ATR(14) | 12.84 (**10.23%** of price) |
| 5-day / 1-month / 3-month | −22.92% / −40.85% / −39.79% |
| 1-year / YTD return | **−29.8% / −32.7%** |
| Market capitalisation | **$3.133tn** (CNBC, post-market ~$3.24tn) |

### 5.2 Latest verifiable developments

| Date (published) | Item | Source |
|---|---|---|
| **2026-11-20** | Reuters reported the **SEC is examining potential accounting issues at Nvidia**; "Reuters could not immediately determine when the SEC opened its inquiry or exactly what potential accounting issues" are under review. The report also noted the DOJ has been reviewing Nvidia's **$12.9bn acquisition of Hugging Face**. Nvidia fell ~14%. | [Reuters](https://www.reuters.com/world/us-secs-nvidia-probe-is-examining-potential-accounting-issues-sources-say-2026-11-20/) *(HTTP 401 to this workflow; content corroborated via NBC and Bloomberg)* · [Bloomberg](https://www.bloomberg.com/news/articles/2026-11-20/wall-street-regulator-probing-nvidia-s-accounting-reuters-says) |
| **2026-11-17** | "Nvidia facing SEC probe after Huang's resignation, WSJ reports." | [Reuters](https://www.reuters.com/technology/nvidia-facing-sec-probe-after-huangs-resignation-wsj-reports-2026-11-17/) |
| **2026-11-17** | **Q3 FY2027 results.** Revenue **$115.8bn** (+103% YoY, +20% QoQ); Data Center **$107.6bn** (+110% YoY); GAAP gross margin **74.8%**; GAAP EPS **$2.70**. **Q4 guide: revenue $130.0bn ±3%**, gross margin **71–72%**, and *"NVIDIA is not assuming any Data Center compute revenue from China in its outlook."* Vera Rubin NVL72 shipped. Board added **$150bn** to the buyback authorisation; **$227.3bn** remained. Dividend $0.25 payable 2026-12-23 (record 2026-12-02). Quoted executive: **"Colette Kress, interim CEO and executive vice president and chief financial officer."** | [NVIDIA IR](https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2027/) · [CNBC](https://www.cnbc.com/2026/11/17/nvidia-nvda-earnings-report-q3-2027.html) |
| **2026-11-12** | Nvidia announced co-founder **Jensen Huang resigned as CEO and as a director, effective immediately**; CFO Colette Kress became interim CEO. Reporting cites alleged personal-conduct matters and security concerns as the trigger. | [CNBC live updates](https://www.cnbc.com/2026/11/12/nvidia-jensen-huang-ceo-live-updates.html) · [Al Jazeera live blog](https://www.aljazeera.com/news/liveblog/2026/11/12/live-jensen-huang-resigns-as-nvidia-ceo-as-affairs-raise-security-concerns) |
| **2026-11-11** | Reuters background on how the former CEO became entangled in a China chip/security matter. | [Reuters](https://www.reuters.com/world/china/how-nvidia-ceo-jensen-huang-got-entangled-china-chip-spy-scandal-2026-11-11/) *(HTTP 401)* |
| **2026-11-13** | "Nvidia's market cap dropped below $4 trillion Friday after the company suffered the largest weekly market cap loss on record." | [WSJ](https://www.wsj.com/livecoverage/stock-market-today-dow-sp-500-nasdaq-11-13-2026) |

**Direct evidence from the company's own filing-language (2026-11-17):** the forward-looking-statements section references *"the expectations with respect to NVIDIA's leadership transition and the search for a new chief executive officer"* and *"the ongoing investigation by an independent committee of NVIDIA's board of directors."* These are company-authored references, not third-party inference.

**Balance-sheet read-through from the same release** (factual, from the condensed statements): accounts receivable **$81.03bn** vs **$38.47bn** at 2026-01-25; inventories **$39.72bn** vs **$21.40bn**. Receivables growth is broadly in line with the +103% YoY revenue growth over the comparable period but the absolute level and the inventory build are the two items most likely to be probed in any accounting review. Operating cash flow was $48.25bn in the quarter; free cash flow $43.78bn.

### 5.3 Bullish factors
- **Fundamental beat is not in dispute:** +103% revenue growth, 74.8% gross margin, $2.70 GAAP EPS, $43.8bn quarterly FCF.
- **Q4 guide of $130bn excludes all China Data Center compute.** Any China contribution is upside to the stated range.
- **Capital return:** $150bn authorisation increase, $227.3bn still available, plus a dividend.
- **Product cycle:** Vera Rubin NVL72 shipped — described by the company as its fastest ramp.
- **Extreme oversold reading:** RSI(14) 13.7; close only 0.83% above the 52-week low; ATR 10.2% means large mean-reversion swings are normal in this regime.
- **Post-market +3.57%** to $130.01.

### 5.4 Bearish factors
- **Unresolved binary legal overhang:** an SEC accounting inquiry (2026-11-20) plus a DOJ review of the Hugging Face deal. No timeline, no stated scope, no company response to the probe identified in retrieved sources.
- **Leadership vacuum:** interim CEO, an open CEO search, and a board investigation — the most consequential decisions (China policy, customer concentration, capital allocation) are being made by a caretaker executive team.
- **The China export-diversion matter is not closed**; press reporting links the former CEO's departure to it.
- **Receivables and inventory build** will be the focus of any accounting scrutiny; investors may demand a discount until resolved.
- **Gross margin guide steps down 300 bp** (74.9% → 71–72%) while revenue steps up — a mix/cost signal.
- **Supply concentration and customer concentration** are pre-existing, disclosed risks.
- **Momentum and positioning:** −47.5% from the October closing high, below all major averages, lowest close in the 52-week window.

### 5.5 Reference levels (observational)
Friday low / 52-week low 124.50 · prior close 145.98 · SMA200 203.35 · October closing high 239.24.

---

## 6. AMD — Advanced Micro Devices, Inc.

### 6.1 Price & technical context

| Metric | Value |
|---|---|
| Close 2026-11-20 | **424.39** (−13.25%; from 489.19) |
| Session range | 418.76 – 474.79 |
| Volume | 69.99M (Yahoo) / 65.73M (CNBC) vs 20-day avg 39.58M (**1.77×**) |
| 52-week high / low | 658.52 / 188.22 |
| Distance from 52-week high | **−35.55%** (from 2026-10-06 closing high 649.42: −34.7%) |
| SMA20 / SMA50 / SMA200 | 509.08 / 553.10 / **429.79** — price **1.3% below SMA200** |
| RSI(14) | **45.8** (not oversold — the run-up was large) |
| ATR(14) | 52.59 (**12.39%** of price) |
| 5-day / 1-month / 3-month | −20.54% / −16.45% / −7.08% |
| 1-year / YTD return | **+108.3% / +98.2%** |
| Market capitalisation | $696bn (pre-post-market) |

### 6.2 Latest verifiable developments

| Date (published) | Item | Source |
|---|---|---|
| **2026-11-19, 11:24 ET (upd. 19:08 ET)** | **Hunterbrook Media short report.** Allegations: *"after the U.S. blacklisted Chinese server maker IEIT Systems, the company kept getting newer AMD firmware, which enables AMD chips to run in servers"*; that new export rules could tighten restrictions on AMD's foreign business; that AMD *"bills over 20% of its revenue to customers in China and Hong Kong"*; and that AMD *"depends on a Chinese partner to finish most of its chips."* Hunterbrook disclosed a short position. **AMD response: "The claims misrepresent AMD's business practices and relationships… AMD complies with applicable US export control laws and regulations."** CNBC states it **did not independently verify** the allegations. Stock closed **−7.72% at $489.19**. | [CNBC](https://www.cnbc.com/2026/11/19/amd-falls-on-short-seller-report-of-alleged-china-exposure.html) · [FT](https://www.ft.com/content/69fd7870-a2cf-4e75-88bc-a1c4036efded) |
| **2026-11-20** | AMD fell a further **−13.25% to $424.39** on 1.77× average volume. **No single confirmed catalyst for this second leg was identified in the sources retrieved during this run** — see §9.3. | Price: Yahoo + CNBC (2 sources) |
| **Background (2025-10)** | AMD/OpenAI multi-year agreement to deploy up to **6 GW of AMD Instinct GPUs, beginning with 1 GW of MI450 in H2 2026**, with warrants. Structurally supports the data-center narrative. | [OpenAI](https://openai.com/index/openai-amd-strategic-partnership/) · [AMD newsroom](https://newsroom.amd.com/news/amd-and-openai-announce-strategic-partnership-to-d/) |

Also relevant, from the 2026-11-19 CNBC piece: *"The allegations come amid investigations of rival chipmaker Nvidia over its sales to companies in Asia with ties to China. AMD has been viewed as a beneficiary of the uncertainty surrounding Nvidia."* — i.e. AMD's relative-strength premium was partly built on Nvidia's distress, and that premium is now being tested.

### 6.3 Bullish factors
- **Best 12-month performance of the group** (+108.3% 1y, +98.2% YTD) — a large embedded gain base and a still-intact longer-term uptrend relative to peers.
- **Only name of the group sitting near its 200-day average** (1.3% below), rather than 20–50% below it like NVDA and the Nasdaq-100 proxy — the least technically damaged.
- **RSI 45.8** — the drawdown has not yet produced a capitulation reading; trend integrity is ambiguous rather than broken.
- **Allegations are unverified** and formally denied; CNBC explicitly did not confirm them.
- **OpenAI 6 GW commitment** provides multi-year visibility if execution holds.
- **Post-market +3.53%**, the second-strongest bounce of the group.

### 6.4 Bearish factors
- **Two consecutive double-digit declines** (−7.72%, then −13.25%) on a short-seller thesis that has not yet been rebutted with data — only with a statement.
- **China revenue exposure (~>20% per the short report) is a policy beta, not a stock-specific issue.** If export rules tighten, the revenue line is directly affected.
- **Supply-chain dependency on a Chinese assembly partner** (per the same report) is a single-point-of-failure risk in a Taiwan-strait-sensitive sector.
- **The near-200-DMA position is a two-sided risk**: it is support in an uptrend and a confirmation level in a downtrend.
- **Realised volatility is the highest of the five names** (ATR 12.39%/day).
- **Earnings quality vs. price:** the stock trades on a P/E of ~91 according to CNBC's field (trailing), leaving no valuation cushion for a governance/export shock.

### 6.5 Reference levels (observational)
Friday low 418.76 · SMA200 429.79 · prior close 489.19 · October closing high 649.42.

---

## 7. AAPL — Apple Inc.

### 7.1 Price & technical context

| Metric | Value |
|---|---|
| Close 2026-11-20 | **342.56** (−1.90%; from 349.21) |
| Session range | 340.56 – 354.34 |
| Volume | 80.46M (Yahoo) / 69.42M (CNBC) vs 20-day avg 47.70M (**1.69×**) |
| 52-week high / low | **360.83** (intraday 2026-11-13) / 243.42 |
| Closing high | **356.27 on 2026-11-13** — price is only **−3.8%** from that |
| Distance from intraday 52-week high | −5.06% |
| SMA20 / SMA50 / SMA200 | 347.48 / **341.81** / **303.24** — price just **below SMA20**, just **above SMA50**, **+13.0% above SMA200** |
| RSI(14) | **53.2** (neutral) |
| ATR(14) | 9.37 (**2.73%** of price) |
| 5-day / 1-month / 3-month | −3.85% / −1.63% / **+10.38%** |
| 1-year / YTD return | **+26.2% / +26.0%** |
| Market capitalisation | **$4.978tn** (CNBC; post-market $5.012tn) |
| P/E (CNBC field) | 38.17 |

### 7.2 Latest verifiable developments

| Date (published) | Item | Source |
|---|---|---|
| **2026-11-02** (updated 20:50 ET) | **Q4 FY2026 results — first report under CEO John Ternus** (took over 2026-09-01). EPS **$2.10** vs $1.99 est.; revenue **$114.48bn** (+12% YoY) vs $113.39bn est. iPhone **$57.58bn** (+17%) vs $56.54bn; Mac **$10.79bn** (+24%) vs $9.61bn; iPad **$6.23bn** (−10%) vs $6.70bn; Wearables/Home **$8.30bn** (−8%) vs $9.06bn; **Greater China $17.53bn, +21% YoY**. Gross margin **47.9%** (incl. ~1 pt from tariff refunds) vs 47.5% est. | [CNBC](https://www.cnbc.com/2026/11/02/apple-aapl-q4-2026-earnings-live-updates.html) · [Apple Newsroom](https://www.apple.com/newsroom/2026/11/apple-reports-fourth-quarter-results/) |
| **2026-11-02** | **December-quarter guidance:** revenue **+7% to +10%** vs +6.1% consensus; **gross margin 45%–46%** vs 46.3% consensus; services growth 8%–9%. Stock fell ~3% in extended trading on the margin guidance. | CNBC (above) |
| **2026-11-02** | Capex was **$2.24bn** in the quarter vs $3.33bn estimated — a fraction of hyperscaler AI spend. | CNBC (above) |
| **2026-10-26** | "Apple stock has become an anti-AI trade. Here's why." | [CNBC](https://www.cnbc.com/2026/10/26/apple-stock-has-become-an-anti-ai-trade-heres-why.html) |
| **2026-10-26** | Apple acknowledged reports that iPhone Duo screens crack under normal use, affecting a "small number" of devices. | [CNBC](https://www.cnbc.com/2026/10/26/apple-responds-to-user-reports-of-broken-iphone-duo-screens.html) |
| Context | IDC projects 2026 smartphone shipments **−16.7%** and PCs **−11%** on the memory shortage; Apple raised iPhone prices by $100 in June 2026 and said memory costs rose again in the September quarter. | CNBC (above) |

### 7.3 Bullish factors
- **Beat on the top and bottom line** with iPhone, Mac and Greater China all growing double digits.
- **December-quarter revenue guide above consensus** (+7–10% vs +6.1%), on a $2,000 folding iPhone (Duo) that shipped 2026-10-23 and is therefore absent from reported Q4.
- **Defensive positioning is working:** the only name of the five whose 52-week closing high occurred *during* the AI sell-off (2026-11-13); +10.4% over three months while SPY fell 9.7%.
- **Low AI capex** ($2.24bn/quarter) removes Apple from the "AI capex payback" debate — the core of the current de-rating.
- **Balance of technicals:** above SMA50 and 13% above SMA200; RSI neutral at 53.2.
- **Largest U.S. company at ~$4.98tn** and post-market +0.67%.

### 7.4 Bearish factors
- **Gross margin is the problem:** 47.9% in Q4 → guided 45–46% for December, below the 46.3% consensus, because of memory/component inflation. Q4's margin also benefited from a one-point tariff refund.
- **Services growth below 10%**, the slowest since 2022, guiding 8–9% — the highest-multiple segment is decelerating.
- **iPad −10% and Wearables/Home −8%** (both misses) show hardware breadth is narrow.
- **Sector volume risk:** IDC's −16.7% smartphone shipment forecast is an industry-wide headwind that price increases can only partly offset.
- **Product-quality overhang:** iPhone Duo display failures are a reputational test for the new CEO.
- **Valuation:** P/E ~38 leaves little room if the "defensive" bid reverses when the AI trade stabilises.
- **Relative-strength risk cuts both ways:** now below its 20-day average (347.48) — the first crack in the relative-strength trend.

### 7.5 Reference levels (observational)
Friday low 340.56 · SMA50 341.81 · SMA200 303.24 · intraday 52-week high 360.83.

---

## 8. OVERALL MARKET-RISK ASSESSMENT

### 8.1 Rating: **HIGH — 4 / 5**

| Dimension | Reading | Basis |
|---|---|---|
| Trend | **Negative** | SPY, QQQ, NVDA, AMD all below SMA20/50/200; S&P in correction |
| Volatility | **Severe** | VIX 35.89 (+57% on week, 52w high 40.03); SPY ATR 2.33%, NVDA 10.23%, AMD 12.39% |
| Breadth / concentration | **Poor** | A two-name governance shock produced a −5.7% QQQ day; all four AI names peaked on 2026-10-06 |
| Policy | **Tightening bias** | 3.75–4.00%, two hike dissents in October, next decision 2026-12-09 |
| Rates | **Supportive, for now** | 10Y 4.912% (−14 bp Friday), 30Y 5.303% — flight-to-quality bid |
| Legal/regulatory | **Elevated** | SEC accounting inquiry (NVDA), DOJ review of the Hugging Face deal, short-seller China allegations (AMD) |
| Event density | **High** | 2026-11-25: GDP 2nd est., Oct PCE, durable goods, claims (all 08:30 ET), new home sales 10:00, Beige Book 14:00 |
| Liquidity | **Impaired** | Thanksgiving closure 2026-11-26; half-day 2026-11-27 (13:00 ET close) |

**Why not 5/5:** the declines are large but orderly — no confirmed credit event, no funding-market dislocation, Treasury yields *fell* on Friday (a functioning safe-haven bid), the AI complex's largest constituent beat and guided above consensus, and Friday's post-market prints were uniformly positive. **Why not 3/5:** a −14% single-day move on a legal report, an unresolved accounting investigation at the largest company in the complex, a live short-seller thesis, and an 11.6% index drawdown in 31 sessions are not consistent with a "normal" risk environment.

### 8.2 The three risks that would change the assessment
1. **Escalation of the Nvidia accounting inquiry** into a formal restatement, subpoena or delayed filing. This would invalidate the earnings base of the entire AI complex.
2. **New U.S. export restrictions on China-bound AI accelerators**, which would validate the AMD short thesis and re-price the group's addressable market.
3. **A hot October PCE print on 2026-11-25** into a Fed already carrying two hike dissents, with the December 9 decision live.

### 8.3 What would de-escalate it
- A public, specific response from Nvidia's board committee on the SEC inquiry's scope and status.
- A measured, documented rebuttal from AMD on the China firmware claims.
- Volatility compression: VIX back below ~28 and SPY reclaiming its 200-day average (732.76).
- A benign PCE print arresting the rise in the 30Y yield.

### 8.4 Calendar for the week of 2026-11-23 (ET)

| Date | Time | Event |
|---|---|---|
| Mon 2026-11-23 | 13:00 | 2-year Treasury auction, $69bn |
| Tue 2026-11-24 | 10:00 | Conference Board Consumer Confidence (Nov) |
| Tue 2026-11-24 | 13:00 | 5-year Treasury auction, $70bn |
| Tue 2026-11-24 | after close | Dell earnings (call 16:30) |
| Wed 2026-11-25 | 08:30 | **Q3 GDP 2nd estimate; Oct PCE; Oct durable goods; weekly claims** |
| Wed 2026-11-25 | 10:00 | Oct new home sales |
| Wed 2026-11-25 | 11:30 | 7-year Treasury auction, $44bn |
| Wed 2026-11-25 | 14:00 | **Fed Beige Book** |
| Thu 2026-11-26 | — | **Thanksgiving — stock and bond markets closed** |
| Fri 2026-11-27 | 08:30 | Oct advance economic indicators |
| Fri 2026-11-27 | 13:00 | **Early close (bond market 14:00)** |
| Sat 2026-11-28 | — | Fed blackout begins (through 2026-12-10) |

Source: [JorgAI week-ahead calendar](https://jorgai.com/blog/stock-market-week-november-23-27-2026), published 2026-11-21, based on BEA/BLS/Census/Federal Reserve schedules.

---

## 9. DATA-INTEGRITY FLAGS

### 9.1 Verified and corroborated
- All five closing prices, prior closes and percentage changes were confirmed on **two independent feeds** (Yahoo Finance chart API and CNBC/Nasdaq quote services). Example: NVDA 125.53 / −14.01% / low 124.50 on both; AMD 424.39 / −13.25% on both; SPY 689.81 / −3.64% on both.
- **Index-level coherence check:** SPY 689.81 vs S&P 500 cash 6,910.39 implies a ratio of 10.02, consistent with the ETF's normal tracking. This independently corroborates the SPY level.
- The Fed policy range is taken from **federalreserve.gov**, the primary source, not from press summaries.

### 9.2 Contradictions identified and how they were resolved
| # | Contradiction | Resolution adopted |
|---|---|---|
| 1 | **Fed funds rate.** One market commentary states "3.50%–3.75%". The Fed's own 2026-10-28 statement holds at **3.75%–4.00%** after a 2026-09-16 hike. | Fed statement treated as authoritative; the 3.50–3.75% figure is flagged as **stale/incorrect**. |
| 2 | **Huang resignation date:** 2026-11-12 (CNBC and Al Jazeera live blogs, "announced Thursday") vs 2026-11-13 (one aggregator). | 2026-11-12 adopted; **11-13 variant flagged**. The 2026-11-17 press release calling Kress "interim CEO" is consistent with either. |
| 3 | **Anthropic valuation at debut:** Reuters "about $2 trillion" vs The Guardian "closed at just over $97… nearly $1.3tn". | **Unresolved.** Both figures are reported; do not rely on either. |
| 4 | **Apple China:** CNBC reports Greater China revenue **+21% to $17.53bn**; a Yahoo Finance headline characterises the quarter as a *"miss on China revenue"*. | Both can be true (growth but below consensus). The consensus figure was **not retrieved** — flagged as partially unverified. |
| 5 | **Volume across feeds:** NVDA 626.4M (Yahoo) / 633.4M (Nasdaq) / 572.0M (CNBC); AMD 70.0M (Yahoo) / 65.7M (CNBC). | Differences are consistent with consolidated-tape vs primary-venue reporting. **Use volume ratios, not absolute shares.** |
| 6 | **`chartPreviousClose` ≠ prior-session close** in the Yahoo payload (e.g. NVDA 180.64 vs actual prior close 145.98). This field is the close before the *range start*, not yesterday. | All day-over-day figures in this report were **recomputed from the daily series**, not taken from that field. |

### 9.3 Missing / undisclosed
- **AMD's 2026-11-20 −13.25% second leg has no confirmed catalyst** in the sources retrieved. Sector beta, continued short-report fallout and Nvidia contagion are plausible but **not evidenced** here. Treated as an information gap, not explained away.
- **No Nvidia response to the 2026-11-20 SEC-report story** was located. The company's 2026-11-17 press release references a board committee investigation but does not characterise the SEC matter.
- **No estimate data** for Apple's Greater China consensus, for AMD's China revenue share (only the short-seller's ">20%" claim), or for the size/scope of the SEC inquiry.
- **No Monday pre-market prints exist at execution time.** Futures reopen 2026-11-22 18:00 ET. Friday's post-market quotes are the freshest marks available and are **thin and single-venue**.
- **Reuters article bodies were not accessible** (HTTP 401) for three URLs; the SEC-probe content is sourced to NBC's and Bloomberg's contemporaneous summaries of that report.
- **Stooq** was unusable (JavaScript challenge). No alternative intraday tick history was obtained; all technicals are **daily-close based**.

### 9.4 Not independently adjudicated
Allegations in the Hunterbrook report and the personal-conduct reporting on Nvidia's former CEO are reproduced **as published and attributed**, with the companies' responses where available. This workflow made no attempt to verify the underlying claims and expresses no view on their truth. CNBC explicitly states it did not independently verify the AMD allegations.

---

## 10. METHODOLOGY FOR COMPUTED TECHNICALS

All technical statistics are **computed by this workflow** from daily closing data retrieved during execution (251 sessions, 2025-11-21 → 2026-11-20):
- **SMA(n):** arithmetic mean of the last *n* closes.
- **RSI(14):** Cutler's variant — simple average of gains and losses over the last 14 changes, *not* Wilder's smoothed version. Values may differ by a few points from platforms using Wilder smoothing.
- **ATR(14):** simple average of true range over the last 14 sessions.
- **Returns:** close-to-close; "YTD" measured from the 2025-12-31 close.
- **Source:** `https://query2.finance.yahoo.com/v8/finance/chart/{SYMBOL}?range=1y&interval=1d` (retrieved 2026-11-22T09:5xZ), cross-checked against `api.nasdaq.com` and `quote.cnbc.com`.

No price, volume, RSI, SMA or ATR value in this report was estimated, interpolated or inferred.

---

## 11. SOURCE REGISTER

| # | Outlet | Title / item | Published | URL |
|---|---|---|---|---|
| 1 | NVIDIA IR | Q3 FY2027 financial results | 2026-11-17 | investor.nvidia.com/news/press-release-details/2026/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2027/ |
| 2 | CNBC | Nvidia (NVDA) Q3 2027 earnings report | 2026-11-17 | cnbc.com/2026/11/17/nvidia-nvda-earnings-report-q3-2027.html |
| 3 | CNBC | Nvidia CEO Jensen Huang resigns: live updates | 2026-11-12 | cnbc.com/2026/11/12/nvidia-jensen-huang-ceo-live-updates.html |
| 4 | Al Jazeera | Updates: Huang resigns amid affairs, security concerns | 2026-11-12 | aljazeera.com/news/liveblog/2026/11/12/… |
| 5 | Reuters | How former Nvidia CEO got entangled in China chip spy scandal | 2026-11-11 | reuters.com/world/china/how-nvidia-ceo-jensen-huang-got-entangled-china-chip-spy-scandal-2026-11-11/ *(401)* |
| 6 | Reuters | Nvidia facing SEC probe after Huang's resignation (WSJ) | 2026-11-17 | reuters.com/technology/nvidia-facing-sec-probe-after-huangs-resignation-wsj-reports-2026-11-17/ |
| 7 | Reuters | Nvidia's accounting is a focus of US SEC investigation | 2026-11-20 | reuters.com/world/us-secs-nvidia-probe-is-examining-potential-accounting-issues-sources-say-2026-11-20/ *(401)* |
| 8 | Bloomberg | Wall Street Regulator Probing Nvidia's Accounting, Report Says | 2026-11-20 | bloomberg.com/news/articles/2026-11-20/… |
| 9 | WSJ | Stock Market News, Nov. 13, 2026 | 2026-11-13 | wsj.com/livecoverage/stock-market-today-dow-sp-500-nasdaq-11-13-2026 |
| 10 | WSJ | Stock Market News, Nov. 20, 2026 | 2026-11-20 | wsj.com/livecoverage/stock-market-today-dow-sp-500-nasdaq-11-20-2026 |
| 11 | CNBC | AMD dives on short seller report of alleged China exposure | 2026-11-19 (11:24 ET; upd. 19:08 ET) | cnbc.com/2026/11/19/amd-falls-on-short-seller-report-of-alleged-china-exposure.html |
| 12 | FT | AMD shares fall after short seller report on China links | 2026-11-19 | ft.com/content/69fd7870-… |
| 13 | CNBC | Apple's stock drops on weak margin forecast in Ternus' first earnings report | 2026-11-02 (upd. 20:50 ET) | cnbc.com/2026/11/02/apple-aapl-q4-2026-earnings-live-updates.html |
| 14 | Apple | Apple reports fourth quarter results | 2026-11-02 | apple.com/newsroom/2026/11/apple-reports-fourth-quarter-results/ |
| 15 | CNBC | Apple stock has become an anti-AI trade | 2026-10-26 | cnbc.com/2026/10/26/apple-stock-has-become-an-anti-ai-trade-heres-why.html |
| 16 | NBC News | Markets plunge: Nasdaq erases 2026 gains, S&P and Dow enter corrections | 2026-11-20 (09:20 ET; upd. 16:37 ET) | nbcnews.com/business/markets/anthropic-shares-markets-selloff-nasdaq-rcna610394 |
| 17 | Investopedia | Major Stock Indexes Sink, Wipe Out 2026 Gains as AI Trade Melts Down | 2026-11-20 | investopedia.com/stock-market-today-dow-jones-s-and-p-500-nasdaq-11202026-12266027 |
| 18 | CNBC | S&P 500 and Dow close in correction; Nasdaq erases 2026 gain | 2026-11-19/20 | cnbc.com/2026/11/19/stock-market-today-live-updates.html |
| 19 | Federal Reserve | FOMC statement (hold at 3.75–4.00%) | 2026-10-28, 14:00 EDT | federalreserve.gov/newsevents/pressreleases/monetary20261028a.htm |
| 20 | Federal Reserve | FOMC statement (25 bp hike) | 2026-09-16 | federalreserve.gov/newsevents/pressreleases/monetary20260916a.htm |
| 21 | JorgAI | Stock market this week (Nov 23–27, 2026) | 2026-11-21 | jorgai.com/blog/stock-market-week-november-23-27-2026 |
| 22 | Anthropic | Anthropic prices initial public offering ($83.00) | 2026-11-18 | anthropic.com/news/anthropic-prices-initial-public-offering |
| 23 | Reuters | Anthropic's blockbuster debut tests Wall Street's faith in AI boom | 2026-11-19 | reuters.com/business/finance/anthropics-historic-debut-put-ais-promise-peril-wall-st-test-2026-11-19/ |
| 24 | The Guardian | Anthropic closes first day at $1.3tn valuation | 2026-11-19 | theguardian.com/technology/2026/nov/19/anthropic-public-trading-ipo |
| 25 | OpenAI | AMD/OpenAI strategic partnership (6 GW) | 2025-10 | openai.com/index/openai-amd-strategic-partnership/ |
| 26 | Yahoo Finance | Chart API (daily OHLCV, 1y) | retrieved 2026-11-22T09:5xZ | query2.finance.yahoo.com/v8/finance/chart/{SYMBOL} |
| 27 | Nasdaq | Historical quotes API (NVDA) | retrieved 2026-11-22T10:0xZ | api.nasdaq.com/api/quote/NVDA/historical |
| 28 | CNBC | Quote web service (incl. post-market) | retrieved 2026-11-22T10:0xZ | quote.cnbc.com/quote-html-webservice/restQuote/… |

---

## 12. LIMITATIONS & COMPLIANCE STATEMENT

1. **Research-only.** This workflow is an information-gathering and analysis exercise. It holds no account, no position and no authority to act.
2. **Point-in-time.** All prices are as of the 2026-11-20 close; all news is as of the publication timestamps listed. Nothing here reflects information that appeared after the execution timestamp in §0.
3. **No look-through to Monday.** The report explicitly cannot state Monday's pre-market tone, gap, or opening range, because no such market exists at Sunday 04:54 ET.
4. **Concentration of evidence.** Governance and legal risk in this report rests substantially on press reporting of unnamed sources. Where a company or regulator has spoken on the record, that has been cited instead.
5. **Technical indicators are descriptive.** Past price patterns carry no predictive guarantee. RSI 13.7 does not imply a bounce; it states that the last 14 sessions were almost entirely negative.
6. **Not investment advice.** No recommendation, target price, rating, position size, stop level or order instruction is made or implied. Terms such as "reference levels" denote observed prices in the retrieved series, not actionable instructions.
7. **No regulatory filing review.** The 10-Q for the quarter ended 2026-10-25 was not retrieved; balance-sheet observations are taken from the 2026-11-17 earnings release only.

---

**END OF REPORT — AEGIS-PMR-2026-11-22-01**

*Advisory and informational only. Contains no executable order instructions. No brokerage system was accessed. Compiled 2026-11-22T09:54Z in a cloud sandbox.*
