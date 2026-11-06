# Milestone 4 — submission evidence

Portfolio construction and risk engine evidence from a real run.
Everything numbered here is produced by

```bash
python submission/milestone4/capture.py
```

after

```bash
python -m marketengine --config config/portfolio.yml run
```

has built the curated panel once (same 62-name universe as Milestone 3).
The capture script does not download, and it does not edit the files
afterwards.

---

## Headline numbers

**Universe:** 62 tradable names + SPY. Config: `config/portfolio.yml`.

**Construction:** long-only top 10 by score, **inverse-vol** sized within
the selected set (20-day trailing volatility).

**Risk overlay:**

| rule | setting |
|---|---|
| max position | 12% of book (clip, not redistribute) |
| max participation | 2% of 20-day median dollar volume at $1M NAV |
| max gross exposure | 90% → target cash ≥ 10% |
| rebalance | every 5 sessions; hold prior targets in between |
| cost | 5 bp one-way (1 commission + 4 slippage) |

**Risk-on results (full sample, next-open simulator):**

| book | CAGR | Sharpe | mean cash | mean gross | one-way turnover |
|---|---|---|---|---|---|
| momentum | 14.9% | 0.79 | 10.8% | 89.2% | 0.083 |
| reversal | 15.6% | 0.80 | 10.7% | 89.3% | 0.150 |
| breakout | 8.1% | 0.50 | 10.6% | 89.4% | 0.122 |
| equal-weight | 17.9% | 0.94 | — | — | — |
| SPY | 13.7% | 0.73 | — | — | — |

**Risk changed a decision:** on 2015-02-09, momentum wanted COST at
weight 0.1346; after `max_weight` + gross scale the final weight was
0.1104 (`clip`). See `09_risk_example.csv` and §4 of `04_portfolio.md`.

**Risk on vs off:** weekly rebalance + caps cut turnover roughly in half
versus equal-weight daily uncapped (momentum 0.083 vs 0.184). Cash is
structurally ~10% under the gross cap; risk-off sits fully invested.

---

## Files

| file | what it is |
|---|---|
| `00_environment.txt` | platform, Python, frozen packages |
| `01_config.txt` | resolved portfolio config + SHA-256 |
| `02_tests.txt` | `pytest -q` (includes portfolio construction / risk tests) |
| `03_portfolio.txt` | stdout of `python -m marketengine --config config/portfolio.yml portfolio` |
| `04_portfolio.md` | rules, headlines, risk-on vs off, worked example |
| `05_summary.csv` | portfolio-level performance / risk / exposure metrics |
| `06_risk_audit.csv` | raw → final weight trail with keep/clip/reject/scale |
| `07_exposure.csv` | daily gross, cash, HHI, names held |
| `08_with_vs_without_risk.csv` | risk-on vs equal-weight daily uncapped |
| `09_risk_example.csv` | one concrete clip/reject example |
| `figures/portfolio_*.png` | equity, gross/cash, turnover |
| `RUBRIC.md` | grading map — one row per rubric criterion |

---

## What this does not claim

- No covariance optimiser, sector caps, leverage, shorts, or cash yield.
- Inverse-vol is not a full risk model.
- Rebalance is a fixed session schedule, not a turnover budget.
- Survivorship in the curated panel is unchanged from Milestone 3.
