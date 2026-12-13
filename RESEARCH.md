# Scheduled research — no automatic promotion

Method: nested chronological selection v2. Candidate rankings use an inner validation period, never fitted in-sample ML returns.

100 rule variations + 3 ridge ML models per fold; 13 chronological folds.

Within each pre-test window, candidates are ranked by Sharpe on its final third (at most 252 sessions). ML scaling and labels are fitted only before that inner holdout, with overlapping forward labels purged. After selection, the winning ML model is refitted on eligible pre-test history. Each outer test fold starts from cash and pays entry costs.

| Test start | Sessions | Selected candidate | Annualized return | Frozen rule | Equal weight | SPY + initial 10% cash | Selected at 25bp |
|---|---:|---|---:|---:|---:|---:|---:|
| 2014-02-06 | 252 | mom_189_skip21_top3_every42 | 18.13% | 18.80% | 13.04% | 17.63% | 17.76% |
| 2015-02-06 | 252 | mom_126_skip21_top3_every5 | -16.45% | -9.12% | -8.02% | -6.51% | -18.25% |
| 2016-02-08 | 252 | mom_21_skip0_top4_every10 | 4.32% | 14.66% | 13.74% | 23.20% | 1.80% |
| 2017-02-07 | 252 | ridge_1 | 1.25% | 17.31% | 9.64% | 17.56% | 0.41% |
| 2018-02-07 | 252 | mom_21_skip21_top4_every42 | 7.21% | -2.40% | 1.08% | 2.18% | 6.56% |
| 2019-02-08 | 252 | mom_21_skip21_top4_every42 | 11.31% | 7.55% | 14.50% | 23.26% | 10.20% |
| 2020-02-10 | 252 | mom_189_skip21_top4_every10 | 10.98% | 15.31% | 14.96% | 18.00% | 10.30% |
| 2021-02-09 | 252 | mom_63_skip0_top3_every63 | 0.02% | 2.62% | 0.49% | 14.60% | -0.57% |
| 2022-02-08 | 252 | mom_21_skip0_top4_every21 | -15.88% | -4.76% | -7.07% | -6.02% | -17.60% |
| 2023-02-09 | 252 | mom_63_skip21_top4_every42 | 2.91% | 3.17% | 3.17% | 20.41% | 2.14% |
| 2024-02-12 | 252 | mom_189_skip21_top3_every21 | 12.78% | 15.27% | 12.35% | 19.65% | 12.00% |
| 2025-02-13 | 252 | mom_252_skip0_top3_every63 | 32.70% | 24.60% | 21.92% | 12.61% | 32.18% |
| 2026-02-17 | 208 | mom_21_skip21_top3_every42 | -9.41% | -9.96% | -4.43% | 4.83% | -10.46% |

Selected strategy exceeded frozen rule in 4/13 independent folds.

Selected strategy exceeded equal weight in 4/13 independent folds.

Selected strategy exceeded SPY comparison in 3/13 independent folds.

These are retrospective research results, not a fresh independent holdout or a live track record. Repeating this report is not new statistical evidence. Fixed current ETF universe, vendor revisions, synthetic adjusted-open fills, zero cash yield, no taxes, different risk exposures, and model-selection uncertainty remain. Overlapping labels reduce effective sample size. No formal multiple-testing correction or promotion eligibility is claimed. Partial final folds are annualized. Each fold starts a separate account; fold-end liquidation and cross-fold transition costs are not charged, so these returns must not be concatenated into an investable whole-period equity curve.

The frozen-rule comparator uses the running strategy's settings, without its drawdown pause. Research candidates also omit the pause. The running shadow policy remains frozen independently. Weekly jobs refresh evidence; they cannot edit it, deploy a model, or place a broker order.
