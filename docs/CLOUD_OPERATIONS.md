# Cloud shadow portfolio and research

This setup is an operational research prototype for the eventual goal of managing a long-term, taxable portfolio across stocks/ETFs and crypto. It does not connect to a real account, Gemini, or Alpaca. No credentials, deposits, real orders, or personal holdings are needed. The repo is public: the synthetic account and research summaries are public too. Never add actual account balances, tax lots, API keys, or personal information to the state branch.

## What runs without the laptop

GitHub Actions runs the **daily observation at 23:17 UTC Monday–Friday**, after the US equity close, and **bounded research at 13:37 UTC Saturday**. In America/Chicago these are 5:17 p.m./7:37 a.m. in standard time, and 6:17 p.m./8:37 a.m. in daylight time. This is a scheduled batch system, not a continuously running trading server. It requires no laptop process and no paid infrastructure configuration. GitHub-hosted runner availability, account policies, and service limits still apply.

- [Run history and manual controls](https://github.com/LegendaryPenguin/Engine/actions/workflows/cloud-paper.yml)
- [Latest durable account status](https://github.com/LegendaryPenguin/Engine/blob/codex/paper-state/STATUS.md)
- [Latest research](https://github.com/LegendaryPenguin/Engine/blob/codex/paper-state/RESEARCH.md)
- [Readiness checkpoint](https://github.com/LegendaryPenguin/Engine/blob/codex/paper-state/READINESS.md) shows actual observation counts, reconciliation, delayed runs, completed allocations and outstanding requirements.
- Full inputs, all candidate-selection trials, selected outer-test returns, code revision, policy hash, data fingerprint and verified SQLite backups are attached to each new run for 90 days. Durable account history is retained in SQLite and git history on `codex/paper-state`.

A separate **12:47 UTC daily checkpoint** (6:47 a.m. Chicago standard time / 7:47 a.m. daylight time) examines state without downloading new market prices or trading. After successful setup/tests, each simulation also runs the checkpoint even if market observation fails. It checks the latest expected exchange session, cash/holding/fee/return reconciliation, retrieves the most recent 100 workflow outcomes, and verifies restoration of a SQLite backup. Reports are committed before a failed integrity/freshness check marks the job failed. A dependency or checkout failure can still prevent report publication; inspect GitHub run history too. These are same-platform checks, not an independent uptime monitor or external alert service.

GitHub schedules can be delayed/dropped and public-repo schedules can be disabled after 60 days without repository activity. This runner is unsuitable for time-critical live trading. Normal state/report commits provide repository activity, but this is not a guarantee of perpetual service. Check run history and GitHub notification settings for failures; no external alert delivery is configured. See [GitHub schedule documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

## Frozen simulated policy

`config/cloud.json` defines an intentionally small eight-ETF research universe, a $100,000 fictional account, 90% maximum target exposure, 30% per-instrument target cap, a 126-session momentum signal skipping 21 sessions, four selected instruments, and rebalancing every 21 observed exchange sessions. This is a research choice, not a personalized asset allocation. Benchmarks are the same universe equal-weight rebalanced every 21 sessions, and SPY bought once at 90% initial exposure. All start in cash and pay 10 basis points per side. Exposure drifts between trades; benchmarks are not risk matched to the strategy.

After a completed session the runner records a target, then models that target at the next available session's opening mark. Dollar holdings drift between decisions. `shadow.sqlite3` commits the account, observations, costs, and pending target together. A repeated date is a no-op. A missing state file, mismatched policy hash, missing price, corrupt book, or incomplete market snapshot fails the job instead of resetting the portfolio. A missing state branch likewise stops checkout.

The equity calendar recognizes holidays and early closes. Newest prices must match the latest completed exchange session after a 90-minute publication buffer. All expected bars must exist for all eight ETFs. The cloud provider requires genuine adjusted-close data for every observed price and rejects missing adjustments before the legacy adapter can substitute raw closes. Data is downloaded fresh; there is no fallback to stale cached data. This deliberately favors a visible failed job over silently fabricated returns.

If runs are missed, the account marks the intervening observations and executes only a previously recorded pending target. It never invents new signals for missed days. Such observations are labeled `delayed_observation`. Prices remain retrospective vendor observations, not an exchange fill feed.

A 15% observed peak-to-trough strategy loss latches a pause on new strategy targets. This does not liquidate holdings, prevent overnight gaps, or cap further losses. Benchmarks keep being marked. Recovery requires review; no automatic reset is provided. Use GitHub's **Disable workflow** to pause the entire scheduled service. The same UI can re-enable it.

## What the simulation does not establish

The account uses **synthetic total-return dollar exposures**, not actual shares. Adjusted prices incorporate vendor dividend/split adjustments; adjusted opens are reconstructed using each day's adjustment factor. There are no actual fills, tax lots, cash dividend postings, spread/market-impact model, cash interest, or taxes in this account. Vendor revisions can affect later return ratios; snapshots and retrieval timestamps document them but are not a complete point-in-time market database. Historical data is not permanently archived by this setup beyond the 90-day artifacts.

The current ETF universe was chosen retrospectively. Its historical results cannot establish performance across all assets, delistings, or future regimes. Changes in risk exposure can explain differences from benchmarks. The legacy coursework backtester retains its documented limitations; this new runner does not retroactively repair those results.

## Weekly research

The fixed search has 100 momentum configurations and three ridge-regression baselines. Method v2 uses a nested chronological selection process. Each fold has 756 pre-test sessions: ridge models fit on the first 504, every candidate is ranked on the following 252-session validation window, and the selected candidate is evaluated on the next 252-session outer test (last fold requires at least 63). Overlapping 21-session labels are purged before each fit boundary. Only the selected learned model is refitted on eligible history across the full pre-test window after candidate selection. All trials share a 274-session warmup, pay entry costs, and use yesterday's features for today's modeled opening trade. The report's `all_selection_trials.csv` records every inner-validation trial and its dates. This replaces v1's ranking of fitted in-sample ML returns; comparisons across methodology versions need to account for this change.

The report compares the selected candidate with the frozen rule, both benchmarks and a 25bp cost stress. It logs every selection trial, including losing candidates. Re-running old folds is retrospective monitoring, not fresh independent evidence. There is no formal multiple-testing-adjusted significance claim. Each test fold starts a separate cash account, and fold-end liquidation/cross-fold transition costs are not charged; do not concatenate its returns into a purported investable track record. The running account includes a drawdown pause; the research candidates and frozen-rule comparator do not. **Research never edits the frozen policy, updates code, or promotes a model.**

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
2. Integrate the new paper quantity/FIFO ledger with broker-reported state and corporate-action reconciliation; compare after-cost and after-tax outcomes with a suitable diversified baseline. Tax treatment depends on jurisdiction and account details, still unspecified.
3. Repair and audit legacy historical fillability and survivor-selection assumptions, use point-in-time data, and add formal selection uncertainty analysis plus an independently frozen prospective evaluation. ML complexity is conditional on incremental evidence.
4. Add broker-paper order IDs, partial-fill reconciliation, exchange state recovery, buying-power checks, hard limits and outage tests. The old Alpaca adapter is not ready for unattended deployment merely because it can submit paper orders.
5. Add a separate 24/7 crypto calendar, crypto data and liquidity checks, Gemini fee/minimum/order filters, balances and tax lots, and a crypto-specific simulation. Do not reuse the equity calendar or its fixed fee assumption. Gemini account capability and jurisdiction must be confirmed before integration. No Gemini credentials have been requested or stored.
6. Move to monitored durable hosting with independent alerts/backups before time-sensitive execution. Paper evidence must include operation across sessions, recovery from faults, and costs. Months of paper operation alone do not prove a long-term investment edge.
7. Review a small, capped, supervised live pilot explicitly. Real money, withdrawals, leverage, and autonomous strategy promotion remain disabled. Research may propose improvements; adoption requires a separately reviewed change and recorded decision.

## Order and accounting foundation

`marketengine/execution_ledger.py` is a separate **paper-only** quantity ledger. It provides transactional cash and inventory reservations, deterministic order IDs, duplicate-fill protection, partial fills, cancellation/rejection handling, decimal arithmetic, FIFO acquisition lots, fee-inclusive basis, realized gain accounting, and external-snapshot reconciliation. It accepts fractional quantities so both stock and crypto rehearsals can use it. It is not connected to either exchange and does not replace the running synthetic shadow account.

The cloud invariant tests exercise restarts between partial fills, conflicting IDs, overfills, insufficient buying power/inventory, invalid fees, out-of-order timestamps, and rollback after an inconsistent-inventory fault. Late fills after terminal orders fail for review; a real adapter will need authoritative event replay to resolve broker cancel/fill races. Symbol increments/minimums, broker rounding, corporate actions, cashflows, transfers, wash-sale or other jurisdiction-specific rules, and tax reporting remain unimplemented. The FIFO output must not be used as a tax filing. No user API keys or private account information enter the public repository.

## Review timeline

- **First two weeks:** inspect operating reliability, freshness, account reconciliation and execution rehearsals. The equity strategy trades roughly every 21 exchange sessions, so this period may include only its initial allocation. This is not a sufficient record for profitability claims.
- **Planning window of 8–12 weeks of forward paper operation:** review multiple allocations and actual operational history. A small supervised pilot may be discussed only if the missing broker, policy, monitoring and accounting work is complete and a dollar loss budget is explicitly approved. Forty timely sessions and three allocations are review thresholds, not trading authorization.
- **Long-term strategy assessment:** requires substantially broader independent evidence across market conditions. No amount of calendar waiting guarantees a profitable strategy or a live launch date. Existing historical experimentation does not substitute for the new forward record.

The readiness report always emits `ready_for_live: false`. It cannot unlock an exchange, create API keys, change the trading policy, or automatically promote an ML model. If the user requires preservation of the original deposit, a trading system cannot guarantee that requirement. Paper operations have no loss of real capital; real-money design remains blocked on a completed risk discussion and explicit authorization.

The readiness audit independently recalculates peaks, drawdowns and the latched pause from the NAV history, checks pending/executed decision continuity and last-signal state, and runs before cloud account processing. It distinguishes successful manually dispatched jobs from identified daily scheduled jobs. Health checks and manual tests do not count as evidence that the daily scheduler is reliable.

## Decision support comes before broker automation

For a long-term portfolio, manual UI execution is a valid initial workflow. The current output remains research evidence, not a personalized buy list. The next investment-policy decision needs an initial/monthly budget, cash needs and horizon, tax residency, emergency/debt context, and an explicit loss tolerance. No private financial profile should be committed to this public repository.

A useful recommendation must state the baseline allocation, proposed change, reason, expected costs and taxable consequences, supporting test period, contrary evidence, and a no-change alternative. The engine should recommend no change when incremental evidence is inadequate. The existing code does not yet generate an approved personalized allocation or calculate actual account taxes. Model complexity and additional trading are not success criteria; risk, costs and progress toward the user's goal are.

Checked December 12, 2026: [Gemini's stock developer page](https://developer.gemini.com/products/stocks) describes stocks as available through its UI, with API trading still coming soon. Its [ActiveTrader/API crypto fee schedule](https://www.gemini.com/fees/activetrader-fee-schedule) must be modeled separately from the equity costs; account tier and maker/taker execution matter. These facts do not block manual stock investing but do prevent assuming the existing equity simulation is a Gemini crypto execution model. [Investor.gov's allocation guidance](https://www.investor.gov/introduction-investing/getting-started/asset-allocation) explains why portfolio choices depend on horizon and risk tolerance.
