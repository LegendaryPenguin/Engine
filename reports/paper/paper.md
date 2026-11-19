# Automated recommendations and paper trading

**Decision date:** 2026-11-18  
**Strategy:** `momentum`  
**Broker:** `local` (orders submitted)  
**Paper NAV / equity:** $99,955.81 (cash $11,567.24)  
**Config:** `config/paper.yml` (sha256 `285ab4cdf68b6c1b…`)

## 1. Workflow

One repeatable path produced this page:

1. Curated daily panel (ingest → clean).
2. Features and strategy scores (`prepare_books`).
3. Portfolio construction + risk overlay (`sizing=inverse_vol`, max_weight=0.12, max_gross=0.9, rebalance_every=5).
4. Actions ADD / HOLD / REDUCE / EXIT vs the current paper book.
5. Proposed share orders from weight deltas.
6. Execution via the `local` paper broker.

## 2. Risk snapshot (target book)

| statistic | value |
|---|---:|
| gross exposure | 90.0% |
| cash weight | 10.0% |
| HHI | 0.085 |
| names held | 10 |
| approx portfolio vol | 0.6% (zero-corr proxy) |

## 3. Recommendations

Actions compare the **current paper weights** to **today's risk-constrained targets**. HOLD means the absolute weight gap is inside `hold_band=1.00%`.

| symbol   | action   |   score |   score_rank | current_weight   | target_weight   | delta_weight   | risk_action   | reason                                                                                                       |
|:---------|:---------|--------:|-------------:|:-----------------|:----------------|:---------------|:--------------|:-------------------------------------------------------------------------------------------------------------|
| COST     | ADD      |   0.984 |            2 | 0.00%            | 11.01%          | 11.01%         | clip          | score=0.984; rank=2/62; current=0.00% → target=11.01% (Δ=+11.01%); risk=clip; vol=1.49%; new long from cash  |
| WMT      | ADD      |   0.903 |            7 | 0.00%            | 11.01%          | 11.01%         | clip          | score=0.903; rank=7/62; current=0.00% → target=11.01% (Δ=+11.01%); risk=clip; vol=1.62%; new long from cash  |
| JNJ      | ADD      |   0.871 |            9 | 0.00%            | 10.98%          | 10.98%         | scale         | score=0.871; rank=9/62; current=0.00% → target=10.98% (Δ=+10.98%); risk=scale; vol=1.73%; new long from cash |
| PEP      | ADD      |   0.839 |           11 | 0.00%            | 10.68%          | 10.68%         | keep          | score=0.839; rank=11/62; current=0.00% → target=10.68% (Δ=+10.68%); vol=1.86%; new long from cash            |
| SBUX     | ADD      |   0.935 |            5 | 0.00%            | 9.03%           | 9.03%          | scale         | score=0.935; rank=5/62; current=0.00% → target=9.03% (Δ=+9.03%); risk=scale; vol=2.02%; new long from cash   |
| MCD      | ADD      |   1     |            1 | 0.00%            | 8.93%           | 8.93%          | scale         | score=1.000; rank=1/62; current=0.00% → target=8.93% (Δ=+8.93%); risk=scale; vol=2.02%; new long from cash   |
| BLK      | ADD      |   0.79  |           14 | 0.00%            | 8.48%           | 8.48%          | keep          | score=0.790; rank=14/62; current=0.00% → target=8.48% (Δ=+8.48%); vol=2.14%; new long from cash              |
| HD       | ADD      |   0.887 |            8 | 0.00%            | 7.51%           | 7.51%          | scale         | score=0.887; rank=8/62; current=0.00% → target=7.51% (Δ=+7.51%); risk=scale; vol=2.48%; new long from cash   |
| LLY      | ADD      |   0.968 |            3 | 0.00%            | 7.51%           | 7.51%          | scale         | score=0.968; rank=3/62; current=0.00% → target=7.51% (Δ=+7.51%); risk=scale; vol=2.41%; new long from cash   |
| TXN      | ADD      |   0.855 |           10 | 0.00%            | 4.88%           | 4.88%          | scale         | score=0.855; rank=10/62; current=0.00% → target=4.88% (Δ=+4.88%); risk=scale; vol=3.68%; new long from cash  |
| AAPL     | HOLD     |   0.726 |           18 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.726; rank=18/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=1.73%; within hold_band=1.00%          |
| ABBV     | HOLD     |   0.565 |           28 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.565; rank=28/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=1.30%; within hold_band=1.00%          |
| ADBE     | HOLD     |   0.194 |           51 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.194; rank=51/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=2.43%; within hold_band=1.00%          |
| AMD      | HOLD     |   0.258 |           47 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.258; rank=47/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=7.72%; within hold_band=1.00%          |
| AMGN     | HOLD     |   0.774 |           15 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.774; rank=15/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=1.73%; within hold_band=1.00%          |
| AMZN     | HOLD     |   0.452 |           35 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.452; rank=35/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=2.67%; within hold_band=1.00%          |
| AVGO     | HOLD     |   0.597 |           26 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.597; rank=26/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=4.59%; within hold_band=1.00%          |
| BA       | HOLD     |   0.097 |           57 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.097; rank=57/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=2.87%; within hold_band=1.00%          |
| BAC      | HOLD     |   0.419 |           37 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.419; rank=37/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=1.60%; within hold_band=1.00%          |
| CAT      | HOLD     |   0.048 |           60 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.048; rank=60/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=3.81%; within hold_band=1.00%          |
| COP      | HOLD     |   0.371 |           40 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.371; rank=40/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=2.30%; within hold_band=1.00%          |
| CRM      | HOLD     |   0.065 |           59 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.065; rank=59/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=2.78%; within hold_band=1.00%          |
| CSCO     | HOLD     |   0.145 |           54 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.145; rank=54/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=3.13%; within hold_band=1.00%          |
| CVX      | HOLD     |   0.339 |           42 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.339; rank=42/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=1.85%; within hold_band=1.00%          |
| DE       | HOLD     |   0.645 |           23 | 0.00%            | 0.00%           | 0.00%          | none          | score=0.645; rank=23/62; current=0.00% → target=0.00% (Δ=+0.00%); vol=1.60%; within hold_band=1.00%          |

## 4. Proposed orders

| symbol   | side   | action   |   shares | price     | notional_usd   | delta_weight   |
|:---------|:-------|:---------|---------:|:----------|:---------------|:---------------|
| BLK      | BUY    | ADD      |        7 | $1,169.21 | $8,479.51      | +8.48%         |
| COST     | BUY    | ADD      |       10 | $1,096.62 | $11,007.06     | +11.01%        |
| HD       | BUY    | ADD      |       22 | $337.64   | $7,505.79      | +7.51%         |
| JNJ      | BUY    | ADD      |       40 | $272.70   | $10,981.31     | +10.98%        |
| LLY      | BUY    | ADD      |        5 | $1,382.75 | $7,505.19      | +7.51%         |
| MCD      | BUY    | ADD      |       32 | $274.03   | $8,930.44      | +8.93%         |
| PEP      | BUY    | ADD      |       75 | $141.87   | $10,677.72     | +10.68%        |
| SBUX     | BUY    | ADD      |       82 | $109.11   | $9,026.82      | +9.03%         |
| TXN      | BUY    | ADD      |       16 | $292.43   | $4,879.10      | +4.88%         |
| WMT      | BUY    | ADD      |       86 | $127.36   | $11,007.06     | +11.01%        |

## 5. Paper execution

**Local simulation.** Fills at the decision-date close mark, charging 5 bp one-way on notional. Positions, cash, trades, and a JSONL run log live under `data/paper/`. This is the default graded path; it needs no brokerage credentials.

Notes:

- seeded cash=100,000.00 from nav_usd=100,000.00

| symbol   | side   |   shares |   price | notional_usd   | cost_usd   | status   |
|:---------|:-------|---------:|--------:|:---------------|:-----------|:---------|
| BLK      | BUY    |        7 | 1169.21 | $8,184.47      | $4.0922    | filled   |
| COST     | BUY    |       10 | 1096.62 | $10,966.20     | $5.4831    | filled   |
| HD       | BUY    |       22 |  337.64 | $7,428.08      | $3.7140    | filled   |
| JNJ      | BUY    |       40 |  272.7  | $10,908.00     | $5.4540    | filled   |
| LLY      | BUY    |        5 | 1382.75 | $6,913.75      | $3.4569    | filled   |
| MCD      | BUY    |       32 |  274.03 | $8,768.96      | $4.3845    | filled   |
| PEP      | BUY    |       75 |  141.87 | $10,640.25     | $5.3201    | filled   |
| SBUX     | BUY    |       82 |  109.11 | $8,947.02      | $4.4735    | filled   |
| TXN      | BUY    |       16 |  292.43 | $4,678.88      | $2.3394    | filled   |
| WMT      | BUY    |       86 |  127.36 | $10,952.96     | $5.4765    | filled   |

## 6. Resulting paper positions

| symbol   | weight   | market_value   |   price |   shares |
|:---------|:---------|:---------------|--------:|---------:|
| BLK      | 8.19%    | $8,184.47      | 1169.21 |        7 |
| COST     | 10.97%   | $10,966.20     | 1096.62 |       10 |
| HD       | 7.43%    | $7,428.08      |  337.64 |       22 |
| JNJ      | 10.91%   | $10,908.00     |  272.7  |       40 |
| LLY      | 6.92%    | $6,913.75      | 1382.75 |        5 |
| MCD      | 8.77%    | $8,768.96      |  274.03 |       32 |
| PEP      | 10.64%   | $10,640.25     |  141.87 |       75 |
| SBUX     | 8.95%    | $8,947.02      |  109.11 |       82 |
| TXN      | 4.68%    | $4,678.88      |  292.43 |       16 |
| WMT      | 10.96%   | $10,952.96     |  127.36 |       86 |

## 7. Risk overlay on today's targets

Rows where construction or caps changed a raw weight (`clip` / `reject` / `scale`), or the name is in the final book.

| date                | symbol   | raw_w   | after_caps_w   | after_gross_w   | final_w   | action   |
|:--------------------|:---------|:--------|:---------------|:----------------|:----------|:---------|
| 2026-11-18 00:00:00 | COST     | 13.74%  | 12.00%         | 11.06%          | 11.01%    | clip     |
| 2026-11-18 00:00:00 | WMT      | 12.59%  | 12.00%         | 11.06%          | 11.01%    | clip     |
| 2026-11-18 00:00:00 | PEP      | 0.00%   | 0.00%          | 0.00%           | 10.68%    | keep     |
| 2026-11-18 00:00:00 | BLK      | 0.00%   | 0.00%          | 0.00%           | 8.48%     | keep     |
| 2026-11-18 00:00:00 | JNJ      | 11.82%  | 11.82%         | 10.90%          | 10.98%    | scale    |
| 2026-11-18 00:00:00 | SBUX     | 10.10%  | 10.10%         | 9.31%           | 9.03%     | scale    |
| 2026-11-18 00:00:00 | MCD      | 10.12%  | 10.12%         | 9.33%           | 8.93%     | scale    |
| 2026-11-18 00:00:00 | HD       | 8.24%   | 8.24%          | 7.59%           | 7.51%     | scale    |
| 2026-11-18 00:00:00 | LLY      | 8.49%   | 8.49%          | 7.82%           | 7.51%     | scale    |
| 2026-11-18 00:00:00 | TXN      | 5.56%   | 5.56%          | 5.12%           | 4.88%     | scale    |
| 2026-11-18 00:00:00 | GE       | 7.67%   | 7.67%          | 7.06%           | 0.00%     | scale    |
| 2026-11-18 00:00:00 | PG       | 11.66%  | 11.66%         | 10.74%          | 0.00%     | scale    |

## 8. Assumptions

- Signal at session close; the economic fill is the **next open**. The local broker marks at today's close for a reproducible same-day artefact — that is a reporting mark, not a claim that the close was tradeable.
- One-way cost assumption: 5 bp (1 commission + 4 slippage).
- Paper book sized at $100,000 configured NAV (equity after fills may differ).
- Approx portfolio vol assumes zero correlation across names.
- Survivorship of the curated universe is unchanged from prior milestones.

## 9. What this does not claim

- No live (real-money) trading.
- No intraday stops or partial-session signals.
- Local fills are a simulation; Alpaca paper fills are the broker's.
- Reconciliation against a multi-day backtest path is out of scope for this page.
