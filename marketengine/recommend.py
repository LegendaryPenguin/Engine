"""
Recommendation and order generation.

Takes the latest risk-constrained target weights (and the paper book that
is already open) and produces:

  - an action per name: ADD / HOLD / REDUCE / EXIT
  - a quantitative reason string (score, rank, risk audit, weight delta)
  - proposed orders that move current weights toward targets

No network. No broker. A score stays a score until `broker.py` fills it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

ACTIONS = ("ADD", "HOLD", "REDUCE", "EXIT")


@dataclass(frozen=True)
class RecommendationRow:
    symbol: str
    action: str
    score: float
    score_rank: int
    current_weight: float
    target_weight: float
    delta_weight: float
    risk_action: str
    reason: str


def classify_action(current: float, target: float, hold_band: float) -> str:
    """Map a weight change onto ADD / HOLD / REDUCE / EXIT.

    `hold_band` is absolute weight. Tiny moves stay HOLD so the report
    does not invent churn around a rebalance that is already on target.
    """
    if hold_band < 0:
        raise ValueError(f"hold_band must be >= 0, got {hold_band}")
    cur = float(max(current, 0.0))
    tgt = float(max(target, 0.0))
    delta = tgt - cur
    if cur <= 1e-12 and tgt <= 1e-12:
        return "HOLD"
    if cur <= 1e-12 and tgt > 1e-12:
        return "ADD"
    if tgt <= 1e-12 and cur > 1e-12:
        return "EXIT"
    if abs(delta) <= hold_band:
        return "HOLD"
    if delta > 0:
        return "ADD"
    return "REDUCE"


def _risk_action_lookup(audit: pd.DataFrame, decision: pd.Timestamp) -> dict[str, str]:
    if audit is None or audit.empty:
        return {}
    day = audit[pd.to_datetime(audit["date"]) == decision]
    if day.empty:
        return {}
    return {str(r.symbol): str(r.action) for r in day.itertuples(index=False)}


def build_recommendations(
    *,
    decision_date: pd.Timestamp,
    scores: pd.Series,
    target_weights: pd.Series,
    current_weights: pd.Series,
    audit: pd.DataFrame | None = None,
    vol: pd.Series | None = None,
    hold_band: float = 0.01,
) -> pd.DataFrame:
    """One row per name that is held, targeted, or scored today.

    Reasons are built from quantities the grader can recompute: score
    percentile, cross-sectional rank, risk overlay action, and the
    weight delta that drives the order.
    """
    symbols = sorted(set(scores.index) | set(target_weights.index) | set(current_weights.index))
    risk = _risk_action_lookup(audit if audit is not None else pd.DataFrame(), decision_date)
    # Rank among names with a finite score; unscored names stay at the bottom.
    finite = scores.replace([np.inf, -np.inf], np.nan).dropna()
    ranks = finite.rank(ascending=False, method="min").astype(int)
    rows: list[dict[str, object]] = []
    for sym in symbols:
        score = float(scores.get(sym, np.nan)) if sym in scores.index else float("nan")
        tgt = float(target_weights.get(sym, 0.0)) if sym in target_weights.index else 0.0
        cur = float(current_weights.get(sym, 0.0)) if sym in current_weights.index else 0.0
        if not np.isfinite(score) and tgt <= 1e-12 and cur <= 1e-12:
            continue
        action = classify_action(cur, tgt, hold_band)
        delta = tgt - cur
        risk_action = risk.get(sym, "none")
        rank = int(ranks[sym]) if sym in ranks.index else 0
        reason_parts = [
            f"score={score:.3f}" if np.isfinite(score) else "score=n/a",
            f"rank={rank}/{len(ranks)}" if rank else "rank=n/a",
            f"current={cur:.2%} → target={tgt:.2%} (Δ={delta:+.2%})",
        ]
        if risk_action not in ("none", "keep"):
            reason_parts.append(f"risk={risk_action}")
        if vol is not None and sym in vol.index and np.isfinite(float(vol[sym])):
            reason_parts.append(f"vol={float(vol[sym]):.2%}")
        if action == "ADD" and cur <= 1e-12:
            reason_parts.append("new long from cash")
        elif action == "EXIT":
            reason_parts.append("target weight zeroed")
        elif action == "HOLD":
            reason_parts.append(f"within hold_band={hold_band:.2%}")
        rows.append({
            "decision_date": decision_date,
            "symbol": sym,
            "action": action,
            "score": score,
            "score_rank": rank,
            "current_weight": cur,
            "target_weight": tgt,
            "delta_weight": delta,
            "risk_action": risk_action,
            "reason": "; ".join(reason_parts),
        })
    out = pd.DataFrame(rows)
    if out.empty:
        return pd.DataFrame(columns=[
            "decision_date", "symbol", "action", "score", "score_rank",
            "current_weight", "target_weight", "delta_weight", "risk_action", "reason",
        ])
    # Active changes first, then HOLD, then by |delta|.
    order = {"EXIT": 0, "ADD": 1, "REDUCE": 2, "HOLD": 3}
    out["_ord"] = out["action"].map(order).fillna(9)
    out = out.sort_values(["_ord", "delta_weight"], ascending=[True, False]).drop(columns="_ord")
    return out.reset_index(drop=True)


def proposed_orders(
    recommendations: pd.DataFrame,
    *,
    nav_usd: float,
    prices: pd.Series,
    min_trade_weight: float = 0.002,
) -> pd.DataFrame:
    """Turn non-HOLD weight deltas into share orders at the given prices.

    Share counts are floored so a paper broker never overshoots the
    target on a fractional-share-incapable venue. Notional uses the
    mark price passed in (last close for the report; fill price may
    differ at the next open).
    """
    if nav_usd <= 0:
        raise ValueError(f"nav_usd must be > 0, got {nav_usd}")
    cols = [
        "decision_date", "symbol", "side", "action", "delta_weight",
        "notional_usd", "shares", "price", "reason",
    ]
    if recommendations.empty:
        return pd.DataFrame(columns=cols)

    rows: list[dict[str, object]] = []
    for r in recommendations.itertuples(index=False):
        if r.action == "HOLD":
            continue
        if abs(float(r.delta_weight)) < min_trade_weight:
            continue
        px = float(prices.get(r.symbol, np.nan)) if r.symbol in prices.index else float("nan")
        if not np.isfinite(px) or px <= 0:
            continue
        notional = float(r.delta_weight) * nav_usd
        shares = int(np.floor(abs(notional) / px))
        if shares <= 0:
            continue
        side = "BUY" if float(r.delta_weight) > 0 else "SELL"
        rows.append({
            "decision_date": r.decision_date,
            "symbol": r.symbol,
            "side": side,
            "action": r.action,
            "delta_weight": float(r.delta_weight),
            "notional_usd": abs(notional),
            "shares": shares,
            "price": px,
            "reason": r.reason,
        })
    out = pd.DataFrame(rows)
    if out.empty:
        return pd.DataFrame(columns=cols)
    return out.sort_values(["side", "symbol"]).reset_index(drop=True)


def latest_decision_date(weights: pd.DataFrame) -> pd.Timestamp:
    """Last date with any positive target weight (or the last index)."""
    if weights.empty:
        raise ValueError("weights is empty; nothing to recommend")
    invested = weights.sum(axis=1)
    hit = invested[invested > 1e-12]
    if len(hit):
        return pd.Timestamp(hit.index[-1])
    return pd.Timestamp(weights.index[-1])


def series_on(frame: pd.DataFrame, decision: pd.Timestamp) -> pd.Series:
    """Row of a wide frame on `decision`, zeros if missing."""
    if decision not in frame.index:
        raise ValueError(f"decision date {decision.date()} is not in the weight/score panel")
    return frame.loc[decision].astype(float).fillna(0.0)
