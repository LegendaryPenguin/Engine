"""
Milestone 4 portfolio report and CLI orchestration.

Builds risk-on books via `prepare_books`, compares them to an unconstrained
equal-weight daily baseline (risk off), and writes markdown + CSVs + figures.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd

from . import plots, portfolio, strategies
from .backtest import (
    BENCHMARK_EW,
    BookResult,
    prepare_books,
    simulate,
    simulate_prepared,
)
from .config import Config, PortfolioConfig


@dataclass
class PortfolioOutput:
    summary: pd.DataFrame
    comparison: pd.DataFrame
    exposure: pd.DataFrame
    audit: pd.DataFrame
    example: pd.DataFrame
    books: dict[str, BookResult]
    weights: dict[str, pd.DataFrame]
    report_path: Path
    figures: dict[str, Path]


def _unconstrained_cfg(port: PortfolioConfig) -> PortfolioConfig:
    """Equal-weight, daily, no caps/gross — the risk-off baseline."""
    return replace(
        port,
        sizing="equal",
        max_weight=None,
        max_participation=None,
        max_gross_exposure=None,
        rebalance_every=1,
    )


def _pick_example(audit: pd.DataFrame) -> pd.DataFrame:
    """One concrete row where risk clipped or rejected a strategy weight."""
    if audit.empty:
        return audit
    changed = audit[audit["action"].isin(["clip", "reject", "scale"])]
    if changed.empty:
        return audit.head(1)
    # Prefer reject, then clip, then scale — clearest demo of risk changing a decision.
    for action in ("reject", "clip", "scale"):
        hit = changed[changed["action"] == action]
        if len(hit):
            return hit.sort_values(["date", "symbol"]).head(1).reset_index(drop=True)
    return changed.head(1).reset_index(drop=True)


def _write_figures(cfg: Config, books: dict[str, BookResult],
                   exposure: pd.DataFrame,
                   weights_by_name: dict[str, pd.DataFrame]) -> dict[str, Path]:
    figs: dict[str, Path] = {}
    dpi = cfg.outputs.dpi
    fig_dir = cfg.figure_dir

    # Equity: risk-on strategies + EW + SPY
    fig, ax = plt.subplots(figsize=(10, 5))
    for i, (name, book) in enumerate(books.items()):
        if book.ledger.empty:
            continue
        nav = book.ledger["nav"]
        style = {"linewidth": 1.4}
        if name == cfg.universe.benchmark:
            style = {**plots.BENCH_STYLE}
        elif name == BENCHMARK_EW:
            style = {"color": "#666666", "linewidth": 1.6, "linestyle": ":"}
        else:
            style = {"color": plots.PALETTE[i % len(plots.PALETTE)], "linewidth": 1.4}
        ax.plot(nav.index, nav.values, label=name, **style)
    plots._style_axes(ax, "Growth of $1 — portfolio risk on", "NAV")
    ax.set_yscale("log")
    ax.legend(fontsize=8, frameon=False, ncol=2)
    figs["portfolio_equity"] = plots._save(fig, fig_dir / "portfolio_equity.png", dpi)

    # Gross / cash for momentum (headline strategy)
    mom_exp = exposure[exposure["strategy"] == "momentum"] if "strategy" in exposure.columns else exposure
    if len(mom_exp):
        fig, ax = plt.subplots(figsize=(10, 4))
        ax.fill_between(mom_exp.index, 0, mom_exp["gross_exposure"],
                         color="#4C72B0", alpha=0.5, label="gross")
        ax.plot(mom_exp.index, mom_exp["cash_weight"], color="#C44E52",
                linewidth=1.2, label="cash")
        if cfg.strategies and cfg.strategies.portfolio.max_gross_exposure is not None:
            ax.axhline(cfg.strategies.portfolio.max_gross_exposure, color="#111",
                       linestyle="--", linewidth=1, label="max gross")
        plots._style_axes(ax, "Momentum book — gross exposure and cash", "weight")
        ax.legend(fontsize=8, frameon=False)
        ax.set_ylim(0, 1.05)
        figs["portfolio_exposure"] = plots._save(
            fig, fig_dir / "portfolio_exposure.png", dpi)

    # Target turnover: with risk (rebalance schedule) vs would-be daily
    if "momentum" in weights_by_name:
        w = weights_by_name["momentum"]
        turn = w.diff().abs().sum(axis=1).fillna(0.0) / 2.0
        fig, ax = plt.subplots(figsize=(10, 4))
        ax.plot(turn.index, turn.values, color="#55A868", linewidth=1.0)
        plots._style_axes(ax, "Momentum one-way target turnover (risk on)", "turnover")
        figs["portfolio_turnover"] = plots._save(
            fig, fig_dir / "portfolio_turnover.png", dpi)

    return figs


def render_portfolio_report(cfg: Config, summary: pd.DataFrame,
                            comparison: pd.DataFrame, example: pd.DataFrame,
                            exposure: pd.DataFrame, audit: pd.DataFrame,
                            figures: dict[str, Path]) -> str:
    port = cfg.strategies.portfolio  # type: ignore[union-attr]
    lines: list[str] = []
    w = lines.append
    w("# Portfolio construction and risk engine")
    w("")
    w("## 1. Rules")
    w("")
    w(f"- **Sizing.** `{port.sizing}` on the top {port.n_long} scores"
      + (f" using {port.vol_window}-day trailing volatility." if port.sizing == "inverse_vol"
         else "."))
    w(f"- **Position cap.** max_weight="
      + (f"{port.max_weight:.0%}" if port.max_weight is not None else "none")
      + "; clipped mass stays cash.")
    w(f"- **Liquidity.** max_participation="
      + (f"{port.max_participation:.0%} of {port.adv_window}-day median dollar volume "
         f"at ${port.assumed_nav_usd:,.0f} NAV"
         if port.max_participation is not None else "none")
      + ".")
    w(f"- **Gross / cash.** max_gross_exposure="
      + (f"{port.max_gross_exposure:.0%} (target cash ≥ {1 - port.max_gross_exposure:.0%})"
         if port.max_gross_exposure is not None else "none")
      + ".")
    w(f"- **Rebalance.** every {port.rebalance_every} session(s); "
      "prior targets are held between rebalance dates.")
    w(f"- **Costs.** {port.cost_bps:g} bp one-way.")
    w("")
    w("## 2. Headline results (risk on)")
    w("")
    show = summary.copy()
    for col in ("cagr", "ann_volatility", "sharpe", "max_drawdown",
                "mean_gross_exposure", "mean_cash_weight"):
        if col in show.columns:
            if col in ("cagr", "ann_volatility", "max_drawdown",
                       "mean_gross_exposure", "mean_cash_weight"):
                show[col] = show[col].map(lambda x: f"{x:.1%}" if pd.notna(x) else "")
            elif col == "sharpe":
                show[col] = show[col].map(lambda x: f"{x:.2f}" if pd.notna(x) else "")
    cols = [c for c in ("name", "cagr", "ann_volatility", "sharpe", "max_drawdown",
                        "mean_gross_exposure", "mean_cash_weight", "mean_n_names",
                        "one_way_turnover") if c in show.columns]
    w(show.loc[:, cols].to_markdown(index=False))
    w("")
    w("## 3. Risk on vs risk off")
    w("")
    w("Risk off = equal-weight top-N, daily rebalance, no caps/gross. "
      "Same scores and next-open simulator.")
    w("")
    if len(comparison):
        w(comparison.to_markdown(index=False))
    w("")
    w("## 4. Example: risk modified a strategy decision")
    w("")
    if example.empty:
        w("No clip/reject/scale events in the audit (unexpected for this config).")
    else:
        row = example.iloc[0]
        w(f"On **{pd.Timestamp(row['date']).date()}**, strategy `{row.get('strategy', '')}` "
          f"wanted **{row['symbol']}** at weight `{float(row['raw_w']):.4f}`. "
          f"After risk rules the weight was `{float(row['final_w']):.4f}` "
          f"(action = **{row['action']}**).")
        w("")
        w(example.to_markdown(index=False))
    w("")
    w("## 5. Exposure")
    w("")
    if len(exposure):
        by = exposure.groupby("strategy")[["gross_exposure", "cash_weight", "hhi", "n_names"]].mean()
        w(by.reset_index().to_markdown(index=False))
    w("")
    w("## 6. Figures")
    w("")
    for key, path in figures.items():
        w(f"- `{key}`: `{path.as_posix()}`")
    w("")
    w("## 7. What this does not claim")
    w("")
    w("- No covariance optimiser, sector caps, shorts, or cash yield.")
    w("- Inverse-vol uses trailing close-to-close vol; it is not a risk model.")
    w("- Rebalance schedule is calendar sessions, not a turnover budget.")
    w("- Results reuse the curated panel from prior milestones; survivorship remains.")
    w("")
    return "\n".join(lines)


def run_portfolio(cfg: Config, panel: pd.DataFrame) -> PortfolioOutput:
    """Construct risk-on books, compare to risk-off, write artefacts."""
    if cfg.strategies is None:
        raise ValueError("config has no strategies: section")
    cfg.ensure_dirs()
    port = cfg.strategies.portfolio
    an = cfg.analytics
    bench = cfg.universe.benchmark

    print("[portfolio] constructing risk-constrained books")
    print(f"      sizing={port.sizing}, n_long={port.n_long}, "
          f"max_weight={port.max_weight}, max_gross={port.max_gross_exposure}, "
          f"rebalance_every={port.rebalance_every}")

    prepared = prepare_books(cfg, panel)
    books = simulate_prepared(prepared, cfg)
    bench_book = books[bench]

    # Risk-off baseline per strategy: equal top-N, no overlay.
    print("[portfolio] risk-off baseline (equal weight, daily, uncapped)")
    off_port = _unconstrained_cfg(port)
    vol = prepared.vol
    assert vol is not None
    comparison_rows: list[dict[str, object]] = []
    summary_rows: list[dict[str, object]] = []

    for name in strategies.NAMES:
        scores = prepared.scores[name]
        w_off, _ = portfolio.construct_portfolio(
            scores,
            vol.reindex(index=scores.index, columns=scores.columns),
            prepared.dollar_volume.reindex(index=scores.index, columns=scores.columns),
            off_port,
        )
        book_off = simulate(
            w_off, prepared.raw_open, prepared.adj_open, port.cost_bps,
            name=f"{name}_risk_off",
        )
        book_on = books[name]
        w_on = prepared.weights[name]
        on_m = portfolio.portfolio_metrics(
            w_on, book_on, bench_book.returns, an.risk_free_daily,
            an.trading_days_per_year, name=name,
        )
        off_m = portfolio.portfolio_metrics(
            w_off, book_off, bench_book.returns, an.risk_free_daily,
            an.trading_days_per_year, name=f"{name}_off",
        )
        summary_rows.append(on_m)
        comparison_rows.append({
            "name": name,
            "cagr_on": on_m["cagr"],
            "cagr_off": off_m["cagr"],
            "sharpe_on": on_m["sharpe"],
            "sharpe_off": off_m["sharpe"],
            "max_dd_on": on_m["max_drawdown"],
            "max_dd_off": off_m["max_drawdown"],
            "turnover_on": on_m["one_way_turnover"],
            "turnover_off": off_m["one_way_turnover"],
            "mean_cash_on": on_m["mean_cash_weight"],
            "mean_cash_off": off_m["mean_cash_weight"],
            "mean_gross_on": on_m["mean_gross_exposure"],
            "mean_gross_off": off_m["mean_gross_exposure"],
        })

    for name in (BENCHMARK_EW, bench):
        # Benchmarks have no strategy weight panel; exposure stats stay NaN.
        empty_w = pd.DataFrame(0.0, index=books[name].ledger.index, columns=prepared.tradable)
        summary_rows.append(portfolio.portfolio_metrics(
            empty_w, books[name], bench_book.returns, an.risk_free_daily,
            an.trading_days_per_year, name=name, kind="benchmark",
        ))

    summary = pd.DataFrame(summary_rows)
    comparison = pd.DataFrame(comparison_rows)

    exp_parts = []
    for name in strategies.NAMES:
        exp = portfolio.exposure_frame(prepared.weights[name]).copy()
        exp["strategy"] = name
        exp_parts.append(exp)
    exposure = pd.concat(exp_parts)
    exposure = exposure.reset_index(names="date")

    audit_parts = []
    for name, a in prepared.audits.items():
        if a is None or a.empty:
            continue
        part = a.copy()
        part.insert(0, "strategy", name)
        audit_parts.append(part)
    audit = pd.concat(audit_parts, ignore_index=True) if audit_parts else pd.DataFrame()
    example = _pick_example(audit)

    figures: dict[str, Path] = {}
    if cfg.outputs.figures:
        mom = portfolio.exposure_frame(prepared.weights["momentum"])
        mom["strategy"] = "momentum"
        figures = _write_figures(cfg, books, mom, prepared.weights)

    report = render_portfolio_report(
        cfg, summary, comparison, example, exposure, audit, figures)
    report_path = cfg.report_dir / "portfolio.md"
    report_path.write_text(report, encoding="utf-8")
    print(f"      report -> {report_path}")

    # CSVs
    out = cfg.output_dir
    summary.to_csv(out / "portfolio_summary.csv", index=False)
    comparison.to_csv(out / "portfolio_with_vs_without_risk.csv", index=False)
    exposure.to_csv(out / "portfolio_exposure.csv", index=False)
    if len(audit):
        # Cap audit size for the pack; full trail can be huge.
        audit.head(50_000).to_csv(out / "portfolio_risk_audit.csv", index=False)
    if len(example):
        example.to_csv(out / "portfolio_risk_example.csv", index=False)

    for name, book in books.items():
        book.ledger.to_csv(out / f"portfolio_ledger_{name}.csv")
        if name in prepared.weights:
            prepared.weights[name].to_csv(out / f"portfolio_weights_{name}.csv")

    print("[portfolio] summary")
    for _, row in summary.iterrows():
        if row["kind"] != "strategy":
            continue
        print(f"      {row['name']:<12} CAGR={row['cagr']:.1%}  "
              f"Sharpe={row['sharpe']:.2f}  cash={row['mean_cash_weight']:.1%}  "
              f"gross={row['mean_gross_exposure']:.1%}")
    if len(example):
        r = example.iloc[0]
        print(f"      example    {r['symbol']} on {pd.Timestamp(r['date']).date()} "
              f"raw={float(r['raw_w']):.4f} -> final={float(r['final_w']):.4f} "
              f"({r['action']})")

    return PortfolioOutput(
        summary=summary,
        comparison=comparison,
        exposure=exposure,
        audit=audit,
        example=example,
        books=books,
        weights=prepared.weights,
        report_path=report_path,
        figures=figures,
    )
