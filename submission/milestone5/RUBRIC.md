# Rubric evidence index — Milestone 5 (100 pts)

One row per rubric line. `README.md` in this folder is the same evidence
as prose. Paths are relative to the repository root.

## End-to-end automated workflow — 26

| The requirement | Where to look |
|---|---|
| Data, features, strategy, portfolio, risk in one workflow | `python -m marketengine --config config/paper.yml run` → ingest/clean/analyze then `paper_report.run_paper` via `pipeline.run`. Standalone: `… paper`. Capture: `03_paper.txt`. |
| Repeatable command | Config-driven: `config/paper.yml`. SHA-256 in `01_config.txt` and `09_run.json`. |
| Reuses prior layers | `prepare_books` → scores + `construct_portfolio` risk overlay; same as M4. |

## Recommendation report / dashboard — 24

| The requirement | Where to look |
|---|---|
| Model scores | `05_recommendations.csv` `score` / `score_rank`; `04_paper.md` §3. |
| Actions ADD/HOLD/REDUCE/EXIT | `recommend.classify_action`; columns in `05_recommendations.csv`. |
| Target weights | `target_weight` / `current_weight` / `delta_weight`. |
| Risk information | `04_paper.md` §2 (gross, cash, HHI, approx vol) and §7 risk overlay slice. |
| Quantitative reasons | `reason` column: score, rank, weight path, risk action, vol. |

## Paper execution / order generation — 21

| The requirement | Where to look |
|---|---|
| Proposed orders toward targets | `recommend.proposed_orders` → `06_orders.csv`; `04_paper.md` §4. |
| Approved paper broker or documented local sim | Default: `LocalPaperBroker` in `marketengine/broker.py`, state under `data/paper/`, documented in `04_paper.md` §5. Optional: `AlpacaPaperBroker` (paper API). |
| Coherent fills / positions | `07_fills.csv`, `08_positions.csv`; local ledger `account.json` / `positions.json` / `trades.jsonl`. |

## Logging & error handling — 15

| The requirement | Where to look |
|---|---|
| Run / trade information recorded | `09_run.json`, `data/paper/run_log.jsonl`, `data/paper/trades.jsonl`. |
| Common failures without losing interpretability | Insufficient cash / bad price / sell>held recorded in `errors` (report §5 + JSON); run continues. Provisional-session refuse when `require_closed_session: true`. |
| Tests | `tests/test_paper.py` — actions, orders, local round-trip, config, synthetic `run_paper`. |

## Usability & documentation — 14

| The requirement | Where to look |
|---|---|
| Straightforward to run | README “Grading Milestone 5?”; `config/paper.yml` header; `python -m marketengine --config config/paper.yml paper`. |
| Concise instructions / assumptions | `04_paper.md` §1, §8, §9; `submission/milestone5/README.md`. |
| Reproducible capture | `submission/milestone5/capture.py`; numbered `0x_*.txt` with exit codes. |
