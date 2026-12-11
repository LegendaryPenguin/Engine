# MarketEngine final integrated report

EECS 692 · Technical Milestone 6

## Summary

MarketEngine converts daily market bars into ranked strategies, risk-constrained targets, trade recommendations, and orders executed by a local paper broker. The frozen historical replay processed **188,244 daily bars** across **62 tradable instruments and SPY**. On the final session, the engine produced 10 ADD and 52 HOLD recommendations. It filled all **10 proposed orders** in simulation and reconciled shares, fees, cash, and equity.

The configured paper strategy, momentum, earned **8.66% annualized** in the historical test window, compared with **14.42% for SPY** and **17.26% for the equal-weight comparison**. Its annualized test Sharpe fell from **0.84 in training to 0.47 in testing**. The paired uncertainty intervals include zero, so this run supports end-to-end functionality and provides no reliable evidence of an incremental momentum edge.

## 1. Data and architecture

The market evaluation uses the Milestone 5 Yahoo Finance cache through the **2026-11-18 close**, with a requested start of 2015-01-01 and a first SPY session of 2015-01-02. The fixed universe includes U.S. equities and liquid equity, rates, and gold ETFs. Each raw Parquet holds a symbol, a session date, as-traded OHLC and volume, and an adjusted close that reflects splits and distributions. Adjusted prices are used for return signals and historical returns. As-traded prices and dollar volume drive orders and liquidity estimates. The run aligns to SPY sessions with forward fill disabled and logged 196 quality events. The historical run quarantined zero rows and dropped zero within-span missing sessions.

| Stage | Implementation | Evidence |
| --- | --- | --- |
| Data preparation | Read per-symbol raw Parquet, limit the date window, validate bars and align to the benchmark calendar. Write curated Parquet and a DuckDB view. | [Cleaning](../../marketengine/clean.py) · [Historical data quality](evidence/historical/data_quality.csv) |
| Features and scores | Calculate trailing returns, volatility, and distance to a trailing high. Percentile-rank each signal within its session. | [Features](../../marketengine/features.py) · [Strategies](../../marketengine/strategies.py) |
| Portfolio and risk | Select long positions, size inversely to trailing volatility, clip concentration and liquidity, apply the gross limit, and keep the most recent scheduled rebalance targets between rebalances. | [Construction](../../marketengine/portfolio.py) · [Decision risk audit](evidence/historical/paper_risk_slice.csv) |
| Recommendation and orders | Compare broker holdings with targets. Emit ADD, HOLD, REDUCE, or EXIT with reasons, then round proposed trades down to whole shares. | [Recommendation logic](../../marketengine/recommend.py) · [Recommendations](evidence/historical/paper_recommendations.csv) · [Orders](evidence/historical/paper_orders.csv) |
| Simulated execution | Apply local fills at the decision close and persist holdings, cash, and fill events. Reconcile proposals with fills and final positions. | [Broker](../../marketengine/broker.py) · [Fills](evidence/historical/paper_fills.csv) · [Final positions](evidence/historical/paper_positions.csv) |

The [historical replay manifest](evidence/historical/replay_summary.json) records the runtime versions, frozen dates, generated config hash, and SHA-256 for every source Parquet. The [effective YAML](evidence/historical/replay.yml) records the actual settings. A credential-free replay independently exercises the cleaner and broker with nine synthetic symbols and two deliberate data defects. Its outputs verify behavior on controlled inputs. [Demonstration walkthrough](DEMO.md)

## 2. Strategies and implementation decisions

| Rule | Signal and rationale | Main exposure |
| --- | --- | --- |
| Momentum | Rank the 20-session total return, skipping the most recent session to reduce short-term reversal contamination. | Sustained trends can reverse quickly. |
| Reversal | Rank the negative five-session return divided by 20-session volatility. This makes similarly sized percentage moves comparable across instruments with different typical volatility. | A drop can continue, and a low-volatility estimate can make the score unstable. |
| Breakout | Rank adjusted closes by proximity to their 20-session trailing high. | A new or near high can fail to follow through. |

Percentile ranks limit the influence of extreme magnitudes and exclude missing scores. The historical portfolio holds up to ten names, uses 20-session inverse-volatility sizing, and rebalances every five sessions. The 12% per-name cap limits concentration. The liquidity cap limits target notional to 2% of trailing 20-session median dollar volume using a $1 million reference book. The 90% gross cap reserves at least 10% of target NAV in cash. The paper book starts at $100,000. It ignores differences inside a one-percentage-point HOLD band and proposed trades below 0.2% of configured NAV.

Decision evidence connects each order to the target it implements. On 2026-11-18, for example, COST showed a raw candidate weight of 13.74%, clipped to 12.00%, and the held rebalance target used for the order was 11.01%. It produced a 10-share BUY and a local fill at approximately $1,096.62 per share with a $5.48 fee. The whole paper book ended at **$99,955.81 equity** and **$11,567.24 cash**, after **$44.19** in modeled fees. The paper report uses the word “submitted” for orders applied to the local simulation. [Historical paper report](evidence/historical/paper.md)

## 3. Evaluation design

- **Chronological split.** The first test decision is 2024-06-20, the date used in Milestone 3. The training decision window runs from 2015-02-09 to 2024-06-14, with 2,354 marked returns through 2024-06-18. The test decisions run from 2024-06-20 to 2026-11-16, with 605 marked returns from 2024-06-24 through 2026-11-18. Training drops the two decisions immediately before the boundary because their marks would reach the test calendar. Features may use earlier history. Each simulation begins with an empty book, so its initial allocation incurs trading costs.
- **Executions and costs.** A decision at the close enters at the next session’s open and is marked at the following open. An entry needs valid entry and mark prices. The simulator charges one-way costs on absolute weight changes, with a base of 1 basis point commission plus 4 basis points slippage. The historical return calculation uses continuous target weights. The final-session paper demonstration independently uses whole shares at the decision close.
- **Comparators.** SPY is the primary investable U.S. equity comparator for the liquid U.S.-centered universe. The repository’s equal-weight book uses the same eligible names with concentration and liquidity caps, giving a simple comparator for ranking and sizing. Benchmark books do not share the strategies’ 90% gross cap or their five-session rebalance schedule. They therefore answer different comparison questions and are not exact risk matches.
- **Interpretation.** The evaluation freezes the Milestone 5 configuration and does not use the Milestone 3 parameter-search winners. Part of this test period was already examined in earlier milestones. It is a retrospective out-of-training-window comparison, and no claim is made that the full period is new or independently blinded.

## 4. Results and uncertainty

| Book | Train CAGR | Test CAGR | Test volatility | Test Sharpe | Test max drawdown | Test total return |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Momentum | 16.27% | 8.66% | 16.04% | 0.47 | −20.90% | 22.08% |
| Reversal | 13.75% | 19.87% | 17.30% | 1.02 | −17.25% | 54.50% |
| Breakout | 8.46% | 6.67% | 13.30% | 0.40 | −14.85% | 16.75% |
| Equal weight | 17.37% | 17.26% | 15.11% | 1.00 | −18.49% | 46.57% |
| **SPY** | **13.00%** | **14.42%** | **16.60%** | **0.78** | **−19.77%** | **38.17%** |

Annualization uses 252 sessions and the Sharpe ratios use a 2% annual risk-free rate. Drawdown is the largest observed loss from a prior peak. [Full metrics and mark dates](evidence/historical/benchmark_metrics.csv)

![Test-window growth of one dollar for the three strategies, equal weight, and SPY](evidence/historical/test_equity.png)

Momentum’s test CAGR trailed SPY by **5.75 percentage points**, with slightly lower volatility and a deeper maximum drawdown. It also trailed equal weight. Reversal led in this one test window and carried the most turnover of the three active books at approximately **38.49× annual one-way turnover**. Its edge over SPY shrank to **0.94 percentage points** at 10 basis points and reversed at 25 basis points. Momentum lagged SPY even at zero modeled costs and had **−0.06% CAGR** at 25 basis points. Switching the paper strategy based on this comparison would select on the observed test period. The replay keeps the pre-existing momentum setting. [Cost sensitivity](evidence/historical/test_costs.csv)

For momentum, the uncertainty estimate pairs each strategy mark with the same-day benchmark mark. A circular block bootstrap resamples contiguous 20-session blocks, using 3,000 draws with seed 692. It estimates the **annualized arithmetic mean** of daily active returns. This estimand differs from a difference in compound annual growth rates.

| Paired comparison | Annualized mean difference | 95% percentile interval |
| --- | ---: | ---: |
| Momentum minus SPY | −5.25 pp | −19.28 to +9.12 pp |
| Momentum minus equal weight | −7.47 pp | −20.37 to +6.19 pp |

Both intervals also include zero with 5- and 60-session blocks. Block resampling preserves some nearby dependence but assumes the observed period is representative of resampleable return patterns. It does not quantify the effects of a new regime, a different universe, or model selection across many hypotheses. [Paired returns](evidence/historical/test_returns.csv) · [Intervals at all three block lengths](evidence/historical/uncertainty.csv)

## 5. Limitations and failure modes

| Failure mode | Effect on the result | Evidence or mitigation |
| --- | --- | --- |
| Survivorship and retrospective universe choice | The fixed list reflects instruments available in the snapshot. It omits delisted names and can overstate historical performance or alter rank composition. | Evaluate next on point-in-time membership and delisting returns. Treat the reported comparison as conditional on this universe. |
| Trading and liquidity model | The next-open backtest uses a flat cost schedule and continuous weights. It does not model market impact, partial fills, spreads by regime, or ordinary drift inside a static target. Paper fills use the closing mark and whole shares, so they cannot validate next-open realized slippage. | The cost grid shows sensitivity. The local execution evidence demonstrates ledger behavior only. A multi-session test with quote-based fills would address the execution timing gap. |
| Missing, revised, or stale data | A missing open or mark suppresses the historical modeled position. Using availability of the later mark in that decision can bias fillability. Revised vendor data can also alter features and prior results. The paper guard rejects dates at or after the machine’s current local date, so it does not prove that an older snapshot is fresh. | The replay freezes the evaluation window and fingerprints every raw file. It verifies the SPY window’s endpoints and the paper decision date. Production use would require an exchange-calendar freshness check and timestamped source data. |
| Account state and restart | The isolated replay starts from cash and exercises ADD and HOLD. It does not establish multi-day REDUCE/EXIT behavior or crash-safe accounting across separate local ledger files. | Keep the existing integration tests for action behavior and reconcile against persisted state before any unattended, stateful use. |

## 6. Reproduction

The [submission index](README.md) lists the evidence and the clean-checkout commands. The [demonstration walkthrough](DEMO.md) follows one recommendation through its order, fill, and ledger. The automated suite completed with **168 passed and 2 skipped**. The skipped checks require Alpaca credentials. [Test output](evidence/tests.txt)

