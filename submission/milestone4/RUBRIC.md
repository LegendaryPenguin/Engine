# Rubric evidence index — Milestone 4 (100 pts)

One row per rubric line. `README.md` in this folder is the same evidence
as prose. Paths are relative to the repository root.

## Signal-to-portfolio construction — 25

| The requirement | Where to look |
|---|---|
| Strategy scores become target weights / positions | `marketengine/portfolio.py` `construct_portfolio` / `inverse_vol_weights`. Wired in `marketengine/backtest.py` `prepare_books`. |
| Explicit allocation rules | Top-`n_long` by score; `sizing: inverse_vol` (or `equal`). Config: `config/portfolio.yml`. Documented in `04_portfolio.md` §1. |
| Coherent long-only book | Weights sum ≤ 1; residual is cash. Tests in `tests/test_portfolio.py`. |

## Risk constraints & position sizing — 25

| The requirement | Where to look |
|---|---|
| Max position size | `max_weight: 0.12` — clip, no redistribute. `apply_risk_overlay` → `strategies.apply_portfolio_caps`. |
| Concentration / exposure | `max_gross_exposure: 0.90` → ≥10% cash. `apply_gross_exposure`. |
| Liquidity / participation | `max_participation: 0.02` of 20-day median ADV at $1M NAV; can zero a name. |
| Risk modifies or rejects a strategy position | Audit actions `clip` / `reject` / `scale`. Worked example: COST 2015-02-09 raw 0.1346 → final 0.1104 (`09_risk_example.csv`, `04_portfolio.md` §4). |
| Tests | `tests/test_portfolio.py`: clip, participation reject, gross scale, audit actions. |

## Rebalancing & portfolio metrics — 22

| The requirement | Where to look |
|---|---|
| Rebalancing schedule | `rebalance_every: 5` — hold prior targets between dates. `apply_rebalance_schedule`; test `test_rebalance_every_holds_targets_between_dates`. |
| Portfolio-level risk / performance | CAGR, vol, Sharpe, Sortino, max DD, VaR, turnover, beta/alpha via `portfolio_metrics` / `metrics_row`. Plus cash, gross, HHI, n_names. |
| Artefacts | `05_summary.csv`, `07_exposure.csv`, `figures/portfolio_exposure.png`, `figures/portfolio_turnover.png`. |
| Turnover drops under schedule | `08_with_vs_without_risk.csv`: momentum turnover 0.083 on vs 0.184 off. |

## Integration with prior modules — 19

| The requirement | Where to look |
|---|---|
| Same curated panel / features / scores | `prepare_books` still scores via `strategies.score_all` on `adj_close`. |
| Same next-open simulator | `simulate` / `simulate_prepared` unchanged; only the weight panel changes. |
| Search stays aligned | `marketengine/search.py` `_capped_weights` calls `construct_portfolio`. |
| CLI | `python -m marketengine --config config/portfolio.yml portfolio`. Capture: `03_portfolio.txt`. |
| Defaults preserve M2/M3 | Omitting M4 keys → equal weight, daily rebalance, no gross cap (`test_defaults_preserve_equal_weight_daily`). |

## Documentation / interpretation — 9

| The requirement | Where to look |
|---|---|
| Rules and risk assumptions explained | `04_portfolio.md` §1; `README.md`; `config/portfolio.yml` comments. |
| Example where risk changes a decision | `04_portfolio.md` §4; `09_risk_example.csv`. |
| Honest limits | `04_portfolio.md` §7; `README.md` “What this does not claim”. |
| Reproducible capture | `submission/milestone4/capture.py`; numbered `0x_*.txt` with exit codes. |
