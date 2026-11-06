# Portfolio construction and risk engine

## 1. Rules

- **Sizing.** `inverse_vol` on the top 10 scores using 20-day trailing volatility.
- **Position cap.** max_weight=12%; clipped mass stays cash.
- **Liquidity.** max_participation=2% of 20-day median dollar volume at $1,000,000 NAV.
- **Gross / cash.** max_gross_exposure=90% (target cash ≥ 10%).
- **Rebalance.** every 5 session(s); prior targets are held between rebalance dates.
- **Costs.** 5 bp one-way.

## 2. Headline results (risk on)

| name         | cagr   | ann_volatility   |   sharpe | max_drawdown   | mean_gross_exposure   | mean_cash_weight   |   mean_n_names |   one_way_turnover |
|:-------------|:-------|:-----------------|---------:|:---------------|:----------------------|:-------------------|---------------:|-------------------:|
| momentum     | 14.9%  | 17.0%            |     0.79 | -24.7%         | 89.2%                 | 10.8%              |             10 |        0.0826148   |
| reversal     | 15.6%  | 17.6%            |     0.8  | -38.8%         | 89.3%                 | 10.7%              |             10 |        0.15044     |
| breakout     | 8.1%   | 13.4%            |     0.5  | -23.5%         | 89.4%                 | 10.6%              |             10 |        0.121529    |
| equal_weight | 17.9%  | 16.9%            |     0.94 | -32.3%         | 100.0%                | 0.0%               |            nan |        0.000169837 |
| SPY          | 13.7%  | 16.9%            |     0.73 | -32.0%         | 100.0%                | 0.0%               |            nan |        0.000169837 |

## 3. Risk on vs risk off

Risk off = equal-weight top-N, daily rebalance, no caps/gross. Same scores and next-open simulator.

| name     |   cagr_on |   cagr_off |   sharpe_on |   sharpe_off |   max_dd_on |   max_dd_off |   turnover_on |   turnover_off |   mean_cash_on |   mean_cash_off |   mean_gross_on |   mean_gross_off |
|:---------|----------:|-----------:|------------:|-------------:|------------:|-------------:|--------------:|---------------:|---------------:|----------------:|----------------:|-----------------:|
| momentum | 0.148837  |  0.168149  |    0.785411 |     0.76598  |   -0.247082 |    -0.305647 |     0.0826148 |       0.183967 |       0.107882 |     1.11022e-16 |        0.892118 |                1 |
| reversal | 0.155938  |  0.0951614 |    0.79906  |     0.443333 |   -0.387716 |    -0.440013 |     0.15044   |       0.381726 |       0.10682  |     1.11022e-16 |        0.89318  |                1 |
| breakout | 0.0810291 |  0.0425199 |    0.501508 |     0.216402 |   -0.235162 |    -0.23031  |     0.121529  |       0.423234 |       0.105808 |     1.11022e-16 |        0.894192 |                1 |

## 4. Example: risk modified a strategy decision

On **2015-02-09**, strategy `momentum` wanted **COST** at weight `0.1346`. After risk rules the weight was `0.1104` (action = **clip**).

| strategy   | date                | symbol   |    raw_w |   after_caps_w |   after_gross_w |   final_w | action   |
|:-----------|:--------------------|:---------|---------:|---------------:|----------------:|----------:|:---------|
| momentum   | 2015-02-09 00:00:00 | COST     | 0.134577 |           0.12 |        0.110447 |  0.110447 | clip     |

## 5. Exposure

| strategy   |   gross_exposure |   cash_weight |       hhi |   n_names |
|:-----------|-----------------:|--------------:|----------:|----------:|
| breakout   |         0.894192 |      0.105808 | 0.0851596 |        10 |
| momentum   |         0.892118 |      0.107882 | 0.085562  |        10 |
| reversal   |         0.89318  |      0.10682  | 0.0849902 |        10 |

## 6. Figures

- `portfolio_equity`: `reports/portfolio/figures/portfolio_equity.png`
- `portfolio_exposure`: `reports/portfolio/figures/portfolio_exposure.png`
- `portfolio_turnover`: `reports/portfolio/figures/portfolio_turnover.png`

## 7. What this does not claim

- No covariance optimiser, sector caps, shorts, or cash yield.
- Inverse-vol uses trailing close-to-close vol; it is not a risk model.
- Rebalance schedule is calendar sessions, not a turnover budget.
- Results reuse the curated panel from prior milestones; survivorship remains.
