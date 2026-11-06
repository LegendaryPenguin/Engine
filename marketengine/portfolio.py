"""
Portfolio construction and risk overlay.

Scores stay pure. This module is the only place a score matrix becomes
a target-weight book with sizing, concentration, liquidity, gross /
cash, and a rebalance schedule. The simulator then consumes those
weights unchanged.

Risk rules modify or reject strategy intent: clipped mass stays cash
and is never redistributed into other names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from . import strategies
from .config import PortfolioConfig

if TYPE_CHECKING:
    from .backtest import BookResult

VALID_SIZING = ("equal", "inverse_vol")


def inverse_vol_weights(scores: pd.DataFrame, vol: pd.DataFrame,
                        n_long: int) -> pd.DataFrame:
    """Top-`n_long` by score, sized ∝ 1/vol among the selected set.

    Names with missing or non-positive volatility are dropped from the
    book for that day (cash), not filled with an equal-weight guess.
    Selected weights are renormalised to sum to 1 when at least one
    eligible name has a usable vol; otherwise the row is all zeros.
    """
    if n_long < 1:
        raise ValueError(f"n_long must be >= 1, got {n_long}")
    scores = scores.reindex(sorted(scores.columns), axis=1)
    vol = vol.reindex(index=scores.index, columns=scores.columns)
    ranks = scores.rank(axis=1, method="first", ascending=False, na_option="keep")
    selected = ranks.le(n_long) & scores.notna()
    inv = (1.0 / vol.where(vol > 0)).where(selected)
    row_sum = inv.sum(axis=1)
    out = inv.div(row_sum.replace(0.0, np.nan), axis=0)
    return out.fillna(0.0)


def apply_gross_exposure(weights: pd.DataFrame, max_gross: float) -> pd.DataFrame:
    """Scale the book down so daily gross exposure ≤ `max_gross`.

    Never scales up. Residual stays cash.
    """
    if not (0 < max_gross <= 1):
        raise ValueError(f"max_gross_exposure must be in (0, 1], got {max_gross}")
    gross = weights.sum(axis=1)
    scale = (max_gross / gross.replace(0.0, np.nan)).clip(upper=1.0)
    return weights.mul(scale.fillna(1.0), axis=0).fillna(0.0)


def apply_rebalance_schedule(weights: pd.DataFrame, every_n: int) -> pd.DataFrame:
    """Hold the last rebalance target for `every_n - 1` intervening sessions.

    `every_n=1` is daily (identity). Rebalance dates are every N-th row
    of the decision calendar starting at the first invested row index 0.
    """
    if every_n < 1:
        raise ValueError(f"rebalance_every must be >= 1, got {every_n}")
    if every_n == 1 or weights.empty:
        return weights.astype(float).copy()
    values = weights.to_numpy(dtype=float).copy()
    n = len(values)
    active = np.zeros(values.shape[1], dtype=float)
    for i in range(n):
        if i % every_n == 0:
            active = values[i].copy()
        else:
            values[i] = active
    return pd.DataFrame(values, index=weights.index, columns=weights.columns)


def _stage_actions(raw: pd.DataFrame, after_caps: pd.DataFrame,
                   after_gross: pd.DataFrame) -> pd.DataFrame:
    """Per-cell action from construction through caps and gross scale."""
    eps = 1e-12
    raw_v = raw.to_numpy(dtype=float)
    caps_v = after_caps.to_numpy(dtype=float)
    gross_v = after_gross.to_numpy(dtype=float)
    action = np.full(raw_v.shape, "keep", dtype=object)

    clipped = (caps_v + eps < raw_v) & (raw_v > eps)
    rejected = (raw_v > eps) & (caps_v <= eps)
    action = np.where(rejected, "reject", action)
    action = np.where(clipped & ~rejected, "clip", action)

    scaled = (gross_v + eps < caps_v) & (caps_v > eps)
    # Gross scale is book-wide; mark cells that were still positive after caps.
    action = np.where(scaled & (action == "keep"), "scale", action)
    action = np.where(scaled & (action == "clip"), "clip", action)
    return pd.DataFrame(action, index=raw.index, columns=raw.columns)


def build_risk_audit(raw: pd.DataFrame, after_caps: pd.DataFrame,
                     after_gross: pd.DataFrame, final: pd.DataFrame) -> pd.DataFrame:
    """Long audit of names the strategy wanted or the book ended holding."""
    actions = _stage_actions(raw, after_caps, after_gross)
    # Rebalance can zero a day that was invested on a non-rebalance path
    # only by holding prior — final is what the simulator sees.
    mask = (raw > 0) | (final > 0) | (after_caps > 0)
    if not bool(mask.any().any()):
        return pd.DataFrame(columns=[
            "date", "symbol", "raw_w", "after_caps_w", "after_gross_w",
            "final_w", "action",
        ])
    parts = []
    for col in raw.columns:
        m = mask[col]
        if not bool(m.any()):
            continue
        parts.append(pd.DataFrame({
            "date": raw.index[m],
            "symbol": col,
            "raw_w": raw.loc[m, col].to_numpy(),
            "after_caps_w": after_caps.loc[m, col].to_numpy(),
            "after_gross_w": after_gross.loc[m, col].to_numpy(),
            "final_w": final.loc[m, col].to_numpy(),
            "action": actions.loc[m, col].to_numpy(),
        }))
    out = pd.concat(parts, ignore_index=True)
    return out.sort_values(["date", "symbol"]).reset_index(drop=True)


def apply_risk_overlay(weights: pd.DataFrame, dollar_volume: pd.DataFrame,
                       cfg: PortfolioConfig) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Caps → gross/cash → rebalance schedule. Returns (final_weights, audit)."""
    raw = weights.astype(float).fillna(0.0)
    after_caps = strategies.apply_portfolio_caps(
        raw,
        dollar_volume,
        max_weight=cfg.max_weight,
        max_participation=cfg.max_participation,
        adv_window=cfg.adv_window,
        assumed_nav_usd=cfg.assumed_nav_usd,
    )
    if cfg.max_gross_exposure is not None:
        after_gross = apply_gross_exposure(after_caps, cfg.max_gross_exposure)
    else:
        after_gross = after_caps
    final = apply_rebalance_schedule(after_gross, cfg.rebalance_every)
    audit = build_risk_audit(raw, after_caps, after_gross, final)
    return final.fillna(0.0), audit


def construct_portfolio(scores: pd.DataFrame, vol: pd.DataFrame,
                        dollar_volume: pd.DataFrame, cfg: PortfolioConfig,
                        *, n_long: int | None = None,
                        ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Scores → sized targets → risk overlay. Single entry for backtest/search."""
    n = cfg.n_long if n_long is None else n_long
    if cfg.sizing == "inverse_vol":
        raw = inverse_vol_weights(scores, vol, n)
    elif cfg.sizing == "equal":
        raw = strategies.target_weights(scores, n)
    else:
        raise ValueError(f"unknown sizing {cfg.sizing!r}; expected one of {VALID_SIZING}")
    return apply_risk_overlay(raw, dollar_volume, cfg)


def exposure_frame(weights: pd.DataFrame) -> pd.DataFrame:
    """Daily gross exposure, cash, HHI, and count of names held."""
    gross = weights.clip(lower=0).sum(axis=1)
    # HHI on positive weights; empty book → 0.
    pos = weights.clip(lower=0)
    hhi = (pos ** 2).sum(axis=1)
    n_held = (pos > 1e-12).sum(axis=1)
    return pd.DataFrame({
        "gross_exposure": gross,
        "cash_weight": (1.0 - gross).clip(lower=0.0),
        "hhi": hhi,
        "n_names": n_held.astype(float),
    }, index=weights.index)


def portfolio_metrics(weights: pd.DataFrame, book: BookResult,
                      bench_returns: pd.Series, rf_daily: float, periods: int,
                      *, name: str, kind: str = "strategy") -> dict[str, Any]:
    """Book metrics plus portfolio-construction statistics."""
    from .backtest import metrics_row

    row = metrics_row(name, kind, book, bench_returns, rf_daily, periods)
    has_targets = (
        not weights.empty
        and float(np.nan_to_num(weights.to_numpy(dtype=float)).sum()) > 0
    )
    if has_targets:
        exp = exposure_frame(weights)
        turnover = weights.diff().abs().sum(axis=1).fillna(0.0) / 2.0
        row["mean_cash_weight"] = float(exp["cash_weight"].mean())
        row["mean_gross_exposure"] = float(exp["gross_exposure"].mean())
        row["mean_hhi"] = float(exp["hhi"].mean())
        row["mean_n_names"] = float(exp["n_names"].mean())
        row["mean_target_turnover"] = float(turnover.mean())
    else:
        # Benchmarks: keep metrics_row gross from filled positions.
        gross = row.get("mean_gross_exposure", float("nan"))
        row["mean_cash_weight"] = (
            float(1.0 - gross) if isinstance(gross, (int, float)) and np.isfinite(gross)
            else float("nan")
        )
        row["mean_hhi"] = float("nan")
        row["mean_n_names"] = float("nan")
        row["mean_target_turnover"] = float("nan")
    return row

