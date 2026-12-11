# Scheduled research — no automatic promotion

100 rule variations + 3 ridge ML models per fold; 13 chronological folds.

Selection uses training Sharpe only. Each test fold starts from cash and pays entry costs. ML scaling and labels are trained only before the test; overlapping forward labels are purged at the boundary.

| Test start | Selected candidate | Annualized return | Equal weight | SPY + initial 10% cash | Selected at 25bp |
|---|---|---:|---:|---:|---:|
| 2014-02-06 | mom_63_skip0_top4_every21 | 17.16% | 13.04% | 17.63% | 15.98% |
| 2015-02-06 | mom_189_skip21_top3_every42 | -14.81% | -8.02% | -6.51% | -15.25% |
| 2016-02-08 | mom_252_skip0_top3_every10 | -0.13% | 13.74% | 23.20% | -1.63% |
| 2017-02-07 | mom_63_skip21_top4_every63 | 17.20% | 9.64% | 17.56% | 16.82% |
| 2018-02-07 | mom_126_skip21_top4_every63 | -2.40% | 1.08% | 2.18% | -2.81% |
| 2019-02-08 | mom_63_skip21_top4_every21 | 7.44% | 14.50% | 23.26% | 6.21% |
| 2020-02-10 | ridge_100 | -2.30% | 14.96% | 18.00% | -3.53% |
| 2021-02-09 | mom_189_skip0_top4_every10 | 4.42% | 0.49% | 14.60% | 3.75% |
| 2022-02-08 | mom_189_skip0_top4_every21 | -10.64% | -7.07% | -6.02% | -11.15% |
| 2023-02-09 | mom_63_skip0_top3_every63 | -2.62% | 3.17% | 20.41% | -3.38% |
| 2024-02-12 | mom_126_skip21_top4_every10 | 13.14% | 12.35% | 19.65% | 12.09% |
| 2025-02-13 | mom_252_skip0_top4_every42 | 23.41% | 21.92% | 12.61% | 22.82% |
| 2026-02-17 | mom_252_skip0_top3_every63 | -14.04% | -4.73% | 4.56% | -14.38% |

These are retrospective research results, not a fresh independent holdout or a live track record. Repeating this report is not new statistical evidence. Fixed current ETF universe, vendor revisions, synthetic adjusted-open fills, zero cash yield, no taxes, different risk exposures, and model-selection uncertainty remain. Ridge training metrics are in-sample, and overlapping labels make effective sample sizes smaller. No formal multiple-testing correction or promotion eligibility is claimed. Partial final folds are annualized and should be read with their session counts in the CSV.

The running shadow policy is frozen independently. Weekly jobs refresh evidence; they cannot edit it, deploy a model, or place a broker order. Research scores do not include the shadow account's drawdown pause.
