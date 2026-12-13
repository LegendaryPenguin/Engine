"""Bounded walk-forward research. Cannot write portfolio state or promote models."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

from .features import trailing_return, trailing_volatility
from .shadow import advance, targets


@dataclass(frozen=True)
class Candidate:
    name: str
    lookback: int = 126
    skip: int = 21
    top_n: int = 4
    rebalance: int = 21
    alpha: float | None = None


def candidates(alphas: list[float]) -> list[Candidate]:
    rules = [Candidate(f"mom_{lookback}_skip{skip}_top{n}_every{every}", lookback, skip, n, every)
             for lookback, skip, n, every in product([21, 63, 126, 189, 252], [0, 21],
                                                   [3, 4], [5, 10, 21, 42, 63])]
    return rules + [Candidate(f"ridge_{alpha:g}", alpha=alpha) for alpha in alphas]


def feature_cube(close: pd.DataFrame) -> np.ndarray:
    return np.stack([trailing_return(close, n).to_numpy() for n in (21, 63, 126, 252)] +
                    [trailing_volatility(close, 21).to_numpy()], axis=-1)


def ridge_scores(close: pd.DataFrame, cube: np.ndarray, train_start: int,
                 test_start: int, horizon: int, alpha: float) -> np.ndarray:
    """Fit scaling and ridge on labels completed strictly before test_start.

    The final `horizon` decision rows are purged from training. Test returns
    never enter fitting, even though prediction features cover the full panel.
    No symbol identity, fundamentals, news or future cross-sectional metadata.
    """
    end = test_start - horizon
    if end <= train_start or alpha <= 0:
        raise ValueError("Insufficient purged training data or invalid ridge alpha")
    future = close.shift(-horizon) / close - 1
    x = cube[train_start:end].reshape(-1, cube.shape[-1])
    y = future.iloc[train_start:end].to_numpy().reshape(-1)
    valid = np.isfinite(x).all(axis=1) & np.isfinite(y)
    x, y = x[valid], y[valid]
    if len(y) < 100:
        raise ValueError("Too few ML training examples")
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale = np.where(scale > 1e-12, scale, 1.0)
    z = (x - mean) / scale
    y_mean = y.mean()
    coef = np.linalg.solve(z.T @ z + alpha * np.eye(z.shape[1]), z.T @ (y - y_mean))
    return ((cube - mean) / scale) @ coef + y_mean


def simulate(close: pd.DataFrame, opening: pd.DataFrame, scores: np.ndarray,
             start: int, end: int, candidate: Candidate, policy: dict,
             cost_bps: float | None = None, benchmark: str | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Separate cash-start book for each train/test fold; include entry costs."""
    if start < 1:
        raise ValueError("Simulation needs a previous decision session")
    c, o = close.to_numpy(), opening.to_numpy()
    overnight, intraday = o[1:] / c[:-1], c / o
    values, cash = np.zeros(c.shape[1]), 1.0
    returns, turnovers = [], []
    for i in range(start, end):
        prior = float(values.sum() + cash)
        target = None
        due = i == start or ((i-start) % candidate.rebalance == 0 and benchmark != "spy_hold")
        if due:
            if benchmark == "equal_weight":
                target = np.full(c.shape[1], policy["gross_exposure"] / c.shape[1])
            elif benchmark == "spy_hold":
                target = np.zeros(c.shape[1])
                target[list(close.columns).index(policy["benchmark"])] = policy["gross_exposure"]
            else:
                target = targets(scores[i-1], candidate.top_n, policy["gross_exposure"], policy["max_weight"])
        values, cash, _, turnover = advance(values, cash, overnight[i-1], intraday[i],
                                            target, policy["cost_bps"] if cost_bps is None else cost_bps)
        returns.append((float(values.sum()) + cash) / prior - 1)
        turnovers.append(turnover)
    return np.asarray(returns), np.asarray(turnovers)


def metrics(returns: np.ndarray, turnover: np.ndarray) -> dict:
    equity = np.cumprod(1 + returns)
    peak = np.maximum.accumulate(np.r_[1.0, equity])[1:]
    std = returns.std(ddof=1) if len(returns) > 1 else 0.0
    return {"cagr": float(equity[-1] ** (252/len(returns)) - 1),
            "sharpe": float(returns.mean() / std * np.sqrt(252)) if std > 1e-12 else 0.0,
            "max_drawdown": float((equity / peak - 1).min()),
            "annual_oneway_turnover": float(turnover.mean() * 252)}


def select_on_validation(close: pd.DataFrame, opening: pd.DataFrame, policy: dict,
                         specs: list[Candidate], cube: np.ndarray, score_cache: dict,
                         train_start: int, test_start: int) -> tuple[Candidate, list[dict]]:
    """Rank every candidate on the same inner chronological holdout.

    Learned models are fitted only before this validation window. The selected
    model is refitted later, after selection, using all eligible pre-test data.
    The outer test remains unavailable to both fitting and candidate selection.
    """
    validation_length = min(252, (test_start - train_start) // 3)
    if validation_length < 63:
        raise ValueError("At least 63 inner validation sessions are required")
    validation_start = test_start - validation_length
    rows, ranked = [], []
    for spec in specs:
        scores = (score_cache[(spec.lookback, spec.skip)] if spec.alpha is None else
                  ridge_scores(close, cube, train_start, validation_start,
                               policy["research"]["label_sessions"], spec.alpha))
        ret, turnover = simulate(close, opening, scores, validation_start, test_start, spec, policy)
        result = metrics(ret, turnover)
        rows.append({"fold": str(close.index[test_start].date()), "candidate": spec.name,
                     **result, "selection_data": "inner_chronological_validation",
                     "family": "ridge" if spec.alpha is not None else "momentum",
                     "fit_start": str(close.index[train_start].date()),
                     "fit_decision_end_exclusive": str(close.index[validation_start-policy['research']['label_sessions']].date()),
                     "validation_start": str(close.index[validation_start].date()),
                     "validation_end": str(close.index[test_start-1].date()),
                     "validation_sessions": validation_length})
        ranked.append((result["sharpe"], spec.name, spec))
    if not ranked:
        raise ValueError("No research candidates")
    return sorted(ranked, key=lambda x: (-x[0], x[1]))[0][2], rows


def run_research(close: pd.DataFrame, opening: pd.DataFrame, policy: dict,
                 output: Path) -> str:
    cfg = policy["research"]
    specs = candidates(cfg["ridge_alphas"])
    cube = feature_cube(close)
    score_cache = {(s.lookback, s.skip): trailing_return(close, s.lookback, s.skip).to_numpy()
                   for s in specs if s.alpha is None}
    train_len, test_len = cfg["train_sessions"], cfg["test_sessions"]
    # A common warmup ensures every trial sees the same evaluation dates.
    first = 274 + train_len
    trial_rows, fold_rows, daily_rows = [], [], []
    for cut in range(first, len(close), test_len):
        stop = min(cut + test_len, len(close))
        if stop - cut < 63:
            continue
        train_start = cut - train_len
        fold_id = str(close.index[cut].date())
        winner, rows = select_on_validation(close, opening, policy, specs, cube, score_cache, train_start, cut)
        trial_rows.extend(rows)
        # Refit only the selected learned model on the full eligible pre-test
        # window. This cannot change the candidate that won inner validation.
        score = (score_cache[(winner.lookback, winner.skip)] if winner.alpha is None else
                 ridge_scores(close, cube, train_start, cut, cfg["label_sessions"], winner.alpha))
        winner_ret, winner_turn = simulate(close, opening, score, cut, stop, winner, policy)
        stress_ret, stress_turn = simulate(close, opening, score, cut, stop, winner, policy, cost_bps=25)
        benchmark_spec = Candidate("benchmark", rebalance=21)
        ew_ret, ew_turn = simulate(close, opening, score, cut, stop, benchmark_spec, policy, benchmark="equal_weight")
        spy_ret, spy_turn = simulate(close, opening, score, cut, stop, benchmark_spec, policy, benchmark="spy_hold")
        frozen = Candidate("frozen_rule", lookback=policy["strategy"]["lookback"],
                           skip=policy["strategy"]["skip"], top_n=policy["strategy"]["top_n"],
                           rebalance=policy["strategy"]["rebalance_sessions"])
        frozen_score = trailing_return(close, frozen.lookback, frozen.skip).to_numpy()
        frozen_ret, frozen_turn = simulate(close, opening, frozen_score, cut, stop, frozen, policy)
        fold_rows.append({"fold": fold_id, "end": str(close.index[stop-1].date()),
                          "sessions": stop-cut, "winner": winner.name,
                          **{f"winner_{k}": v for k, v in metrics(winner_ret, winner_turn).items()},
                          "stress25_cagr": metrics(stress_ret, stress_turn)["cagr"],
                          "equal_weight_cagr": metrics(ew_ret, ew_turn)["cagr"],
                          "frozen_rule_cagr": metrics(frozen_ret, frozen_turn)["cagr"],
                          "spy_hold_cagr": metrics(spy_ret, spy_turn)["cagr"]})
        for offset, i in enumerate(range(cut, stop)):
            daily_rows.append({"session": str(close.index[i].date()), "fold": fold_id,
                               "selected": winner_ret[offset], "stress25": stress_ret[offset],
                               "equal_weight": ew_ret[offset], "spy_hold": spy_ret[offset],
                               "frozen_rule": frozen_ret[offset],
                               "turnover": winner_turn[offset]})
        print(f"research fold {fold_id}: evaluated {len(specs)} candidates; selected {winner.name}", flush=True)
    if not fold_rows:
        raise ValueError("Insufficient history for walk-forward research")
    output.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(trial_rows).to_csv(output / "all_selection_trials.csv", index=False)
    pd.DataFrame(fold_rows).to_csv(output / "walk_forward_folds.csv", index=False)
    pd.DataFrame(daily_rows).to_csv(output / "walk_forward_returns.csv", index=False)
    summary = "# Scheduled research — no automatic promotion\n\n"
    summary += "Method: nested chronological selection v2. Candidate rankings use an inner validation period, never fitted in-sample ML returns.\n\n"
    summary += f"100 rule variations + {len(cfg['ridge_alphas'])} ridge ML models per fold; {len(fold_rows)} chronological folds.\n\n"
    summary += "Within each pre-test window, candidates are ranked by Sharpe on its final third (at most 252 sessions). ML scaling and labels are fitted only before that inner holdout, with overlapping forward labels purged. After selection, the winning ML model is refitted on eligible pre-test history. Each outer test fold starts from cash and pays entry costs.\n\n"
    summary += "| Test start | Sessions | Selected candidate | Annualized return | Frozen rule | Equal weight | SPY + initial 10% cash | Selected at 25bp |\n|---|---:|---|---:|---:|---:|---:|---:|\n"
    for row in fold_rows:
        summary += f"| {row['fold']} | {row['sessions']} | {row['winner']} | {row['winner_cagr']:.2%} | {row['frozen_rule_cagr']:.2%} | {row['equal_weight_cagr']:.2%} | {row['spy_hold_cagr']:.2%} | {row['stress25_cagr']:.2%} |\n"
    for label, key in [("frozen rule", "frozen_rule_cagr"), ("equal weight", "equal_weight_cagr"), ("SPY comparison", "spy_hold_cagr")]:
        wins = sum(row["winner_cagr"] > row[key] for row in fold_rows)
        summary += f"\nSelected strategy exceeded {label} in {wins}/{len(fold_rows)} independent folds.\n"
    summary += "\nThese are retrospective research results, not a fresh independent holdout or a live track record. Repeating this report is not new statistical evidence. Fixed current ETF universe, vendor revisions, synthetic adjusted-open fills, zero cash yield, no taxes, different risk exposures, and model-selection uncertainty remain. Overlapping labels reduce effective sample size. No formal multiple-testing correction or promotion eligibility is claimed. Partial final folds are annualized. Each fold starts a separate account; fold-end liquidation and cross-fold transition costs are not charged, so these returns must not be concatenated into an investable whole-period equity curve.\n"
    summary += "\nThe frozen-rule comparator uses the running strategy's settings, without its drawdown pause. Research candidates also omit the pause. The running shadow policy remains frozen independently. Weekly jobs refresh evidence; they cannot edit it, deploy a model, or place a broker order.\n"
    (output / "RESEARCH.md").write_text(summary, encoding="utf-8")
    return summary
