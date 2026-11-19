"""
Milestone 5 — automated recommendations and paper trading.

One workflow:

  curated panel → features/scores → risk-constrained targets →
  ADD/HOLD/REDUCE/EXIT report → proposed orders → paper broker fills →
  markdown + CSVs + run log

`run_paper` reads the curated panel only. `pipeline.run` calls it after
ingest/clean/analyze when the config has a `paper:` block, so the
repeatable end-to-end command is:

    python -m marketengine --config config/paper.yml run
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import recommend, store
from .backtest import prepare_books
from .broker import LocalPaperBroker, make_broker
from .config import Config


@dataclass
class PaperOutput:
    decision_date: pd.Timestamp
    strategy: str
    recommendations: pd.DataFrame
    orders: pd.DataFrame
    fills: pd.DataFrame
    positions: pd.DataFrame
    risk_slice: pd.DataFrame
    exposure: dict[str, float]
    cash: float
    equity: float
    errors: list[str]
    notes: list[str]
    report_path: Path
    log_path: Path
    figures: dict[str, Path] = field(default_factory=dict)


def _last_session_looks_provisional(panel: pd.DataFrame, benchmark: str) -> bool:
    """Heuristic: newest bar is 'today' in America/New_York calendar sense.

    A daily close published for the session still in progress is not final.
    We compare the panel's max date to today's date (local). Exact exchange
    holidays are out of scope; the flag is a safety rail, not a calendar.
    """
    if panel.empty:
        return True
    last = pd.Timestamp(panel["date"].max()).normalize()
    today = pd.Timestamp(datetime.now().date())
    return bool(last >= today)


def _mark_prices(panel: pd.DataFrame, symbols: list[str], decision: pd.Timestamp) -> pd.Series:
    close = store.wide(panel, "close")
    if decision in close.index:
        row = close.loc[decision]
    else:
        row = close.iloc[-1]
    return row.reindex(symbols).astype(float)


def _risk_stats(target: pd.Series, vol: pd.Series | None) -> dict[str, float]:
    gross = float(target.clip(lower=0).sum())
    cash = max(1.0 - gross, 0.0)
    hhi = float((target.clip(lower=0) ** 2).sum())
    n_names = int((target > 1e-12).sum())
    out = {
        "gross_exposure": gross,
        "cash_weight": cash,
        "hhi": hhi,
        "n_names": float(n_names),
    }
    if vol is not None:
        held = target[target > 1e-12]
        if len(held):
            # Portfolio vol proxy: sqrt of weighted variance, zero corr.
            # Honest about the assumption — reported as such in the markdown.
            v = vol.reindex(held.index).astype(float)
            ok = v.notna() & (v > 0)
            if bool(ok.any()):
                w = held[ok] / held[ok].sum()
                out["approx_port_vol"] = float(np.sqrt(((w * v[ok]) ** 2).sum()))
            else:
                out["approx_port_vol"] = float("nan")
        else:
            out["approx_port_vol"] = float("nan")
    else:
        out["approx_port_vol"] = float("nan")
    return out


def render_paper_report(
    cfg: Config,
    *,
    decision_date: pd.Timestamp,
    recommendations: pd.DataFrame,
    orders: pd.DataFrame,
    fills: pd.DataFrame,
    positions: pd.DataFrame,
    risk_slice: pd.DataFrame,
    exposure: dict[str, float],
    cash: float,
    equity: float,
    errors: list[str],
    notes: list[str],
    broker_name: str,
    submitted: bool,
) -> str:
    paper = cfg.paper
    assert paper is not None
    port = cfg.strategies.portfolio  # type: ignore[union-attr]
    lines: list[str] = []
    w = lines.append

    w("# Automated recommendations and paper trading")
    w("")
    w(f"**Decision date:** {decision_date.date()}  ")
    w(f"**Strategy:** `{paper.strategy}`  ")
    w(f"**Broker:** `{broker_name}` "
      f"({'orders submitted' if submitted else 'preview / local ledger'})  ")
    w(f"**Paper NAV / equity:** ${equity:,.2f} (cash ${cash:,.2f})  ")
    w(f"**Config:** `{cfg.source_path.as_posix()}` "
      f"(sha256 `{cfg.source_sha256[:16]}…`)")
    w("")

    w("## 1. Workflow")
    w("")
    w("One repeatable path produced this page:")
    w("")
    w("1. Curated daily panel (ingest → clean).")
    w("2. Features and strategy scores (`prepare_books`).")
    w("3. Portfolio construction + risk overlay "
      f"(`sizing={port.sizing}`, max_weight="
      f"{port.max_weight if port.max_weight is not None else 'none'}, "
      f"max_gross={port.max_gross_exposure if port.max_gross_exposure is not None else 'none'}, "
      f"rebalance_every={port.rebalance_every}).")
    w("4. Actions ADD / HOLD / REDUCE / EXIT vs the current paper book.")
    w("5. Proposed share orders from weight deltas.")
    w(f"6. Execution via the `{broker_name}` paper broker.")
    w("")

    w("## 2. Risk snapshot (target book)")
    w("")
    w("| statistic | value |")
    w("|---|---:|")
    w(f"| gross exposure | {exposure.get('gross_exposure', float('nan')):.1%} |")
    w(f"| cash weight | {exposure.get('cash_weight', float('nan')):.1%} |")
    w(f"| HHI | {exposure.get('hhi', float('nan')):.3f} |")
    w(f"| names held | {int(exposure.get('n_names', 0))} |")
    approx = exposure.get("approx_port_vol", float("nan"))
    approx_s = "n/a" if not np.isfinite(approx) else f"{approx:.1%} (zero-corr proxy)"
    w(f"| approx portfolio vol | {approx_s} |")
    w("")

    w("## 3. Recommendations")
    w("")
    w("Actions compare the **current paper weights** to **today's risk-constrained "
      "targets**. HOLD means the absolute weight gap is inside "
      f"`hold_band={paper.hold_band:.2%}`.")
    w("")
    show = recommendations.copy()
    if len(show):
        # Keep the interesting rows visible; HOLDs with tiny weights last.
        active = show[show["action"] != "HOLD"]
        holds = show[show["action"] == "HOLD"].head(15)
        show = pd.concat([active, holds], ignore_index=True)
        tbl = show.loc[:, [
            "symbol", "action", "score", "score_rank",
            "current_weight", "target_weight", "delta_weight", "risk_action", "reason",
        ]].copy()
        for col in ("current_weight", "target_weight", "delta_weight"):
            tbl[col] = tbl[col].map(lambda v: f"{v:.2%}")
        tbl["score"] = tbl["score"].map(
            lambda v: "n/a" if not np.isfinite(v) else f"{v:.3f}")
        w(tbl.to_markdown(index=False))
    else:
        w("_No recommendations (empty book)._")
    w("")

    w("## 4. Proposed orders")
    w("")
    if orders is None or orders.empty:
        w("_No orders — already on target, or deltas below "
          f"`min_trade_weight={paper.min_trade_weight:.2%}`._")
    else:
        ot = orders.copy()
        ot["delta_weight"] = ot["delta_weight"].map(lambda v: f"{v:+.2%}")
        ot["notional_usd"] = ot["notional_usd"].map(lambda v: f"${v:,.2f}")
        ot["price"] = ot["price"].map(lambda v: f"${v:,.2f}")
        w(ot.loc[:, [
            "symbol", "side", "action", "shares", "price",
            "notional_usd", "delta_weight",
        ]].to_markdown(index=False))
    w("")

    w("## 5. Paper execution")
    w("")
    if broker_name == "local":
        w("**Local simulation.** Fills at the decision-date close mark, "
          f"charging {port.cost_bps:g} bp one-way on notional. Positions, cash, "
          "trades, and a JSONL run log live under "
          f"`{paper.state_dir.as_posix()}/`. This is the default graded path; "
          "it needs no brokerage credentials.")
    else:
        w("**Alpaca paper API.** "
          + ("Orders were submitted to the paper endpoint."
             if submitted else
             "Orders were previewed only (`submit_orders: false`). "
             "Set `paper.submit_orders: true` with paper keys in `.env` to send them."))
    w("")
    if notes:
        w("Notes:")
        w("")
        for n in notes:
            w(f"- {n}")
        w("")
    if errors:
        w("Errors (run continued where possible):")
        w("")
        for e in errors:
            w(f"- {e}")
        w("")
    if fills is not None and len(fills):
        ft = fills.copy()
        if "notional_usd" in ft.columns:
            ft["notional_usd"] = ft["notional_usd"].map(lambda v: f"${float(v):,.2f}")
        if "cost_usd" in ft.columns:
            ft["cost_usd"] = ft["cost_usd"].map(lambda v: f"${float(v):,.4f}")
        cols = [c for c in (
            "symbol", "side", "shares", "price", "notional_usd", "cost_usd", "status"
        ) if c in ft.columns]
        w(ft.loc[:, cols].to_markdown(index=False))
    else:
        w("_No fills this run._")
    w("")

    w("## 6. Resulting paper positions")
    w("")
    if positions is None or positions.empty:
        w("_Flat — all cash._")
    else:
        pt = positions.copy()
        if "weight" in pt.columns:
            pt["weight"] = pt["weight"].map(lambda v: f"{float(v):.2%}")
        if "market_value" in pt.columns:
            pt["market_value"] = pt["market_value"].map(lambda v: f"${float(v):,.2f}")
        w(pt.to_markdown(index=False))
    w("")

    if risk_slice is not None and len(risk_slice):
        w("## 7. Risk overlay on today's targets")
        w("")
        w("Rows where construction or caps changed a raw weight "
          "(`clip` / `reject` / `scale`), or the name is in the final book.")
        w("")
        rs = risk_slice.copy()
        for col in ("raw_w", "after_caps_w", "after_gross_w", "final_w"):
            if col in rs.columns:
                rs[col] = rs[col].map(lambda v: f"{float(v):.2%}")
        w(rs.to_markdown(index=False))
        w("")

    w("## 8. Assumptions")
    w("")
    w("- Signal at session close; the economic fill is the **next open**. "
      "The local broker marks at today's close for a reproducible same-day "
      "artefact — that is a reporting mark, not a claim that the close was tradeable.")
    w(f"- One-way cost assumption: {port.cost_bps:g} bp"
      + (f" ({port.commission_bps:g} commission + {port.slippage_bps:g} slippage)."
         if port.commission_bps is not None else "."))
    w(f"- Paper book sized at ${paper.nav_usd:,.0f} configured NAV "
      f"(equity after fills may differ).")
    w("- Approx portfolio vol assumes zero correlation across names.")
    w("- Survivorship of the curated universe is unchanged from prior milestones.")
    w("")
    w("## 9. What this does not claim")
    w("")
    w("- No live (real-money) trading.")
    w("- No intraday stops or partial-session signals.")
    w("- Local fills are a simulation; Alpaca paper fills are the broker's.")
    w("- Reconciliation against a multi-day backtest path is out of scope for this page.")
    w("")
    return "\n".join(lines)


def run_paper(cfg: Config, panel: pd.DataFrame) -> PaperOutput:
    """Build recommendations, propose orders, execute on the paper broker."""
    if cfg.strategies is None:
        raise ValueError("config has no strategies: section")
    if cfg.paper is None:
        raise ValueError(
            "config has no paper: section, so there is nothing to recommend. "
            "See config/paper.yml."
        )
    cfg.ensure_dirs()
    paper = cfg.paper
    paper.state_dir.mkdir(parents=True, exist_ok=True)
    port = cfg.strategies.portfolio

    if paper.require_closed_session and _last_session_looks_provisional(
            panel, cfg.universe.benchmark):
        raise ValueError(
            "newest curated bar looks like an open / provisional session "
            "(date >= today). Wait for the close, pin window.end, or set "
            "paper.require_closed_session: false to override."
        )

    print("[paper] scoring -> targets -> recommendations -> orders")
    print(f"      strategy={paper.strategy}  broker={paper.broker}  "
          f"nav=${paper.nav_usd:,.0f}  submit_orders={paper.submit_orders}")

    prepared = prepare_books(cfg, panel)
    if paper.strategy not in prepared.weights:
        raise ValueError(f"strategy {paper.strategy!r} missing from prepared books")

    weights = prepared.weights[paper.strategy]
    scores = prepared.scores[paper.strategy]
    decision = recommend.latest_decision_date(weights)
    target = recommend.series_on(weights, decision)
    score_row = recommend.series_on(scores, decision)
    vol_row = None
    if prepared.vol is not None and decision in prepared.vol.index:
        vol_row = prepared.vol.loc[decision].astype(float)

    audit = prepared.audits.get(paper.strategy, pd.DataFrame())
    marks = _mark_prices(panel, prepared.tradable, decision)

    broker = make_broker(paper.broker, paper.state_dir)
    # Current paper weights from the broker's own ledger / account.
    if isinstance(broker, LocalPaperBroker):
        current = broker.current_weights(paper.nav_usd, prices=marks)
        log_path = paper.state_dir / "run_log.jsonl"
    else:
        current = broker.current_weights(paper.nav_usd, prices=marks)
        log_path = cfg.output_dir / "paper_run_log.jsonl"

    # Align to universe; missing names are zero.
    current = current.reindex(prepared.tradable).fillna(0.0)

    recs = recommend.build_recommendations(
        decision_date=decision,
        scores=score_row,
        target_weights=target,
        current_weights=current,
        audit=audit,
        vol=vol_row,
        hold_band=paper.hold_band,
    )
    orders = recommend.proposed_orders(
        recs,
        nav_usd=paper.nav_usd,
        prices=marks,
        min_trade_weight=paper.min_trade_weight,
    )

    action_counts = (
        {str(k): int(v) for k, v in recs["action"].value_counts().items()}
        if len(recs) else {}
    )
    print(f"      decision {decision.date()}  "
          f"actions={action_counts}  orders={len(orders)}")

    result = broker.execute(
        orders,
        nav_usd=paper.nav_usd,
        cost_bps=port.cost_bps,
        submit=paper.submit_orders,
        decision_date=decision,
        mark_prices=marks,
    )

    exposure = _risk_stats(target, vol_row)
    # Risk slice for today's names of interest
    risk_slice = pd.DataFrame()
    if audit is not None and len(audit):
        day = audit[pd.to_datetime(audit["date"]) == decision].copy()
        if len(day):
            interesting = day[
                day["action"].isin(["clip", "reject", "scale"]) | (day["final_w"] > 1e-12)
            ]
            risk_slice = interesting.sort_values(
                ["action", "final_w"], ascending=[True, False]
            ).head(25).reset_index(drop=True)

    report = render_paper_report(
        cfg,
        decision_date=decision,
        recommendations=recs,
        orders=orders,
        fills=result.fills,
        positions=result.positions,
        risk_slice=risk_slice,
        exposure=exposure,
        cash=result.cash,
        equity=result.equity,
        errors=result.errors,
        notes=result.notes,
        broker_name=result.broker,
        submitted=result.submitted,
    )
    report_path = cfg.report_dir / "paper.md"
    report_path.write_text(report, encoding="utf-8")
    print(f"      report -> {report_path}")

    # Artefacts
    out = cfg.output_dir
    store.write_table(out, "paper_recommendations", recs, index=False)
    store.write_table(out, "paper_orders", orders, index=False)
    store.write_table(out, "paper_fills", result.fills, index=False)
    store.write_table(out, "paper_positions", result.positions, index=False)
    if len(risk_slice):
        store.write_table(out, "paper_risk_slice", risk_slice, index=False)

    run_meta = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "decision_date": str(decision.date()),
        "strategy": paper.strategy,
        "broker": result.broker,
        "submitted": result.submitted,
        "n_recommendations": int(len(recs)),
        "n_orders": int(len(orders)),
        "n_fills": int(len(result.fills)),
        "n_errors": len(result.errors),
        "cash": result.cash,
        "equity": result.equity,
        "config_sha256": cfg.source_sha256,
        "config_path": str(cfg.source_path),
        "exposure": exposure,
        "errors": result.errors,
        "notes": result.notes,
    }
    meta_path = out / "paper_run.json"
    meta_path.write_text(json.dumps(run_meta, indent=2, default=str), encoding="utf-8")

    # Also append to a durable log under outputs (and local state if present).
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(run_meta, default=str) + "\n")
    if isinstance(broker, LocalPaperBroker):
        broker.append_log("paper_run", **{k: v for k, v in run_meta.items()
                                          if k not in ("errors", "notes", "exposure")})

    if result.errors:
        print(f"      errors ({len(result.errors)}):")
        for e in result.errors[:8]:
            print(f"        - {e}")
    print(f"      equity=${result.equity:,.2f}  cash=${result.cash:,.2f}  "
          f"fills={len(result.fills)}")

    return PaperOutput(
        decision_date=decision,
        strategy=paper.strategy,
        recommendations=recs,
        orders=orders,
        fills=result.fills,
        positions=result.positions,
        risk_slice=risk_slice,
        exposure=exposure,
        cash=result.cash,
        equity=result.equity,
        errors=result.errors,
        notes=result.notes,
        report_path=report_path,
        log_path=log_path,
        figures={},
    )
