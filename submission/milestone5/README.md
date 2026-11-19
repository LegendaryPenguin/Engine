# Milestone 5 — submission evidence

Automated recommendations and paper-trading evidence from a real run.
Everything numbered here is produced by

```bash
python submission/milestone5/capture.py
```

after

```bash
python -m marketengine --config config/paper.yml run
```

has built the curated panel once (same 62-name universe as Milestones 3–4).
The capture script does not download, and it does not edit the files
afterwards.

---

## Headline numbers

**Universe:** 62 tradable names + SPY. Config: `config/paper.yml`.

**One command:** ingest → clean → analyze → backtest prepare path →
recommendations → proposed orders → local paper fills.

**Paper settings:**

| knob | value |
|---|---|
| strategy | momentum |
| broker | local (on-disk ledger under `data/paper/`) |
| NAV | $100,000 |
| hold_band | 1% absolute weight |
| min_trade_weight | 0.2% of NAV |
| submit_orders | false (local always writes its ledger) |
| construction | same as M4: inverse-vol top 10, 12% cap, 90% gross, 5-day rebalance |

**Actions:** ADD / HOLD / REDUCE / EXIT from current paper weights vs
today's risk-constrained targets, with score, rank, risk overlay action,
and weight delta in each reason string.

**Alpaca:** set `paper.broker: alpaca` and `paper.submit_orders: true`
with paper keys in `.env` to submit against Alpaca's paper API instead.
The graded default needs no credentials.

---

## Files

| file | what it is |
|---|---|
| `00_environment.txt` | platform, Python, frozen packages |
| `01_config.txt` | resolved paper config + SHA-256 |
| `02_tests.txt` | `pytest -q` (includes paper / recommend / broker tests) |
| `03_paper.txt` | stdout of `python -m marketengine --config config/paper.yml paper` |
| `04_paper.md` | recommendations, orders, fills, risk, assumptions |
| `05_recommendations.csv` | score, action, weights, reason per name |
| `06_orders.csv` | proposed BUY/SELL share orders |
| `07_fills.csv` | local paper fills this run |
| `08_positions.csv` | resulting paper positions |
| `09_run.json` | decision date, equity, errors, config hash |
| `RUBRIC.md` | grading map — one row per rubric criterion |

---

## What this does not claim

- No live (real-money) trading.
- Local fills mark at the decision close for a reproducible artefact; the
  economic rule remains next-open (stated in the report).
- No multi-day P&L reconciliation against the historical simulator.
- Survivorship of the curated panel is unchanged from prior milestones.
