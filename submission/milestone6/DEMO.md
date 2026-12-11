# System demonstration

The offline replay processes raw bars through the same cleaner, feature preparation, portfolio construction, recommendation engine, and local broker used by MarketEngine. It runs from a fresh account each time.

## Run from the repository root

Use the project's Python environment, then run:

```text
python -m submission.milestone6.replay
```

The first line prints a unique run directory under `data/milestone6/`. All material below that directory comes from this run.

| Step | What to show | Expected result |
| --- | --- | --- |
| 1. Raw data and cleaning | `data/raw/yfinance/`, `quality_events.csv`, `data/curated/milestone6/prices.parquet` | Nine synthetic symbols and 4,318 retained bars. The cleaner quarantines one structurally invalid OHLC bar and records two dropped sessions, one caused by that quarantine. |
| 2. Score and risk | `data/outputs/milestone6/paper_recommendations.csv` and `paper_risk_slice.csv` | DEMO06 ranks first with a score of 1.00. Its 29.07% raw candidate weight is capped at 22.00%. The portfolio target is 87.65% gross. |
| 3. Recommendation and order | `paper_recommendations.csv` and `paper_orders.csv` in the same output directory | DEMO06 is ADD. The $22,000 target from a flat $100,000 account produces 126 whole shares at about $173.45. There are four ADD and four HOLD recommendations. |
| 4. Fill and account | `paper_fills.csv`, `paper_positions.csv`, `data/paper/account.json`, and `data/paper/trades.jsonl` | The broker fills DEMO06’s 126 shares at the decision mark with a $10.93 fee. Four order rows become four fills. The account ends at $99,956.30 equity and $12,565.63 cash. |
| 5. Reconciliation | Terminal completion and `replay_summary.json` | The run checks symbol, side, action, decision date, quantity, risk limits, notional, fees, cash, and equity. The summary reports `"reconciliation": "passed"`. |

Captured [quality events](evidence/demo/quality_events.csv), [risk audit](evidence/demo/paper_risk_slice.csv), [recommendations](evidence/demo/paper_recommendations.csv), [orders](evidence/demo/paper_orders.csv), [fills](evidence/demo/paper_fills.csv), [positions](evidence/demo/paper_positions.csv), and [replay summary](evidence/demo/replay_summary.json) allow the same trace without running the command. The replay uses seed 692 and a synthetic weekday calendar.

## Repeat with the historical snapshot

```text
python -m submission.milestone6.replay --raw-dir path/to/data/raw/yfinance
```

Point `--raw-dir` at the existing Milestone 5 cache. This is an offline replay of an existing dataset. It freezes the window through 2026-11-18, replays the paper flow, and writes the benchmark metrics, aligned returns, cost comparison, uncertainty intervals, and equity chart. The [historical fingerprint](evidence/historical/replay_summary.json) identifies the exact inputs. The [historical paper report](evidence/historical/paper.md) contains the full decision trail. [Integrated technical report](REPORT.md)

