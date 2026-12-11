# Cloud shadow portfolio and research

This setup is an operational research prototype for the eventual goal of managing a long-term, taxable portfolio across stocks/ETFs and crypto. It does not connect to a real account, Gemini, or Alpaca. No credentials, deposits, real orders, or personal holdings are needed. The repo is public: the synthetic account and research summaries are public too. Never add actual account balances, tax lots, API keys, or personal information to the state branch.

## What runs without the laptop

GitHub Actions runs the **daily observation at 23:17 UTC Monday–Friday**, after the US equity close, and **bounded research at 13:37 UTC Saturday**. In America/Chicago these are 5:17 p.m./7:37 a.m. in standard time, and 6:17 p.m./8:37 a.m. in daylight time. This is a scheduled batch system, not a continuously running trading server. It requires no laptop process and no paid infrastructure configuration. GitHub-hosted runner availability, account policies, and service limits still apply.

- [Run history and manual controls](https://github.com/LegendaryPenguin/Engine/actions/workflows/cloud-paper.yml)
- [Latest durable account status](https://github.com/LegendaryPenguin/Engine/blob/codex/paper-state/STATUS.md)
- [Latest research](https://github.com/LegendaryPenguin/Engine/blob/codex/paper-state/RESEARCH.md)
- Full inputs, all training trials, selected out-of-training returns, code revision, policy hash and data fingerprint are attached to each run for 30 days. Durable account history is retained in SQLite and git history on `codex/paper-state`.

GitHub schedules can be delayed/dropped and public-repo schedules can be disabled after 60 days without repository activity. This runner is unsuitable for time-critical live trading. Normal state/report commits provide repository activity, but this is not a guarantee of perpetual service. Check run history and GitHub notification settings for failures; no external alert delivery is configured. See [GitHub schedule documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

## Frozen simulated policy

`config/cloud.json` defines an intentionally small eight-ETF research universe, a $100,000 fictional account, 90% maximum target exposure, 30% per-instrument target cap, a 126-session momentum signal skipping 21 sessions, four selected instruments, and rebalancing every 21 observed exchange sessions. This is a research choice, not a personalized asset allocation. Benchmarks are the same universe equal-weight rebalanced every 21 sessions, and SPY bought once at 90% initial exposure. All start in cash and pay 10 basis points per side. Exposure drifts between trades; benchmarks are not risk matched to the strategy.

After a completed session the runner records a target, then models that target at the next available session's opening mark. Dollar holdings drift between decisions. `shadow.sqlite3` commits the account, observations, costs, and pending target together. A repeated date is a no-op. A missing state file, mismatched policy hash, missing price, corrupt book, or incomplete market snapshot fails the job instead of resetting the portfolio. A missing state branch likewise stops checkout.

The equity calendar recognizes holidays and early closes. Newest prices must match the latest completed exchange session after a 90-minute publication buffer. All expected bars must exist for all eight ETFs. Data is downloaded fresh; there is no fallback to stale cached data. This deliberately favors a visible failed job over silently fabricated returns.

If runs are missed, the account marks the intervening observations and executes only a previously recorded pending target. It never invents new signals for missed days. Such observations are labeled `delayed_observation`. Prices remain retrospective vendor observations, not an exchange fill feed.

A 15% observed peak-to-trough strategy loss latches a pause on new strategy targets. This does not liquidate holdings, prevent overnight gaps, or cap further losses. Benchmarks keep being marked. Recovery requires review; no automatic reset is provided. Use GitHub's **Disable workflow** to pause the entire scheduled service. The same UI can re-enable it.

## What the simulation does not establish

The account uses **synthetic total-return dollar exposures**, not actual shares. Adjusted prices incorporate vendor dividend/split adjustments; adjusted opens are reconstructed using each day's adjustment factor. There are no actual fills, tax lots, cash dividend postings, spread/market-impact model, cash interest, or taxes. Vendor revisions can affect later return ratios; snapshots and retrieval timestamps document them but are not a complete point-in-time market database. Historical data is not permanently archived by this setup beyond the 30-day artifacts.

The current ETF universe was chosen retrospectively. Its historical results cannot establish performance across all assets, delistings, or future regimes. Changes in risk exposure can explain differences from benchmarks. The legacy coursework backtester retains its documented limitations; this new runner does not retroactively repair those results.

## Weekly research

The fixed search has 100 momentum configurations and three ridge-regression baselines. Each chronological fold trains on 756 sessions, selects on training Sharpe, and evaluates the selected candidate on the next 252 sessions (last fold requires at least 63). All trials share a 274-session warmup, pay entry costs, and use yesterday's features for today's modeled opening trade. Ridge uses lagged returns and volatility, with training-only scaling and a 21-session purge of forward-return labels at the boundary. ML training metrics are in-sample and can be optimistic; the subsequent fold evaluates the entire selection procedure.

The report compares the selected candidate with both benchmarks and a 25bp cost stress. It logs every training trial, including losing candidates. Re-running old folds is retrospective monitoring, not fresh independent evidence. There is no formal multiple-testing-adjusted significance claim. The running account includes a drawdown pause; the research candidates do not. **Research never edits the frozen policy, updates code, or promotes a model.**

## Local operation and recovery

```bash
python -m pip install -r requirements-cloud.txt
# Explicit initialization is only for a NEW fictional account:
python -m marketengine.cloud init --state-dir cloud-state
python -m marketengine.cloud daily --state-dir cloud-state --output cloud-output
python -m marketengine.cloud research --state-dir cloud-state --output cloud-output
python -m pytest -q
```

For the existing account, check out `codex/paper-state` into `cloud-state`; do not run `init`. If a job fails before the state push, a rerun restores the prior committed state and recomputes the transaction. A failed/conflicting push fails the workflow and must be investigated; never force-push it. One workflow concurrency group serializes daily/research state updates. Git history is the recovery record. Keep an independent backup before this becomes a valuable long-running dataset.

Changing the policy hash stops daily operation. A reviewed migration must explicitly preserve/reconcile existing positions or establish a separately named experiment. Editing the stored hash just to bypass this guard invalidates the experiment.

## Gates before real portfolio management

1. Agree on horizon, acceptable losses, contributions/withdrawals, stock/crypto allocation, and taxable-account constraints. Only the preference for taxable and eventual coverage of both asset classes has been established.
2. Add a real holdings/cash/tax-lot ledger and corporate-action reconciliation; compare after-cost and after-tax outcomes with a suitable diversified baseline. Tax treatment depends on jurisdiction and account details, still unspecified.
3. Repair and audit legacy historical fillability and survivor-selection assumptions, use point-in-time data, and add formal selection uncertainty analysis plus an independently frozen prospective evaluation. ML complexity is conditional on incremental evidence.
4. Add broker-paper order IDs, partial-fill reconciliation, exchange state recovery, buying-power checks, hard limits and outage tests. The old Alpaca adapter is not ready for unattended deployment merely because it can submit paper orders.
5. Add a separate 24/7 crypto calendar, crypto data and liquidity checks, Gemini fee/minimum/order filters, balances and tax lots, and a crypto-specific simulation. Do not reuse the equity calendar or its fixed fee assumption. Gemini account capability and jurisdiction must be confirmed before integration. No Gemini credentials have been requested or stored.
6. Move to monitored durable hosting with independent alerts/backups before time-sensitive execution. Paper evidence must include operation across sessions, recovery from faults, and costs. Months of paper operation alone do not prove a long-term investment edge.
7. Review a small, capped, supervised live pilot explicitly. Real money, withdrawals, leverage, and autonomous strategy promotion remain disabled. Research may propose improvements; adoption requires a separately reviewed change and recorded decision.
