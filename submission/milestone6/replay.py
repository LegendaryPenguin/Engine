"""Offline Milestone 6 replay using the same cleaner, portfolio, and broker as Engine."""
from __future__ import annotations

import argparse
from contextlib import chdir
from hashlib import file_digest
import json
from pathlib import Path
import platform
from shutil import copyfile
from tempfile import mkdtemp

import numpy as np
import pandas as pd
import yaml

from marketengine import plots, store
from marketengine.backtest import (
    BENCHMARK_EW,
    cost_sweep,
    metrics_row,
    prepare_books,
    simulate_prepared,
)
from marketengine.config import Config, load_config
from marketengine.paper_report import PaperOutput, run_paper
from marketengine.pipeline import stage_clean

REPO = Path(__file__).resolve().parents[2]
START = "2015-01-01"
END = "2026-11-18"
TEST_START = pd.Timestamp("2024-06-20")
FIXTURE_START = "2021-01-04"
FIXTURE_SYMBOLS = [f"DEMO{i:02d}" for i in range(1, 9)]
FIXTURE_INDEX = "DEMOIDX"
SEED = 692


def replay_config(path: Path, historical: bool) -> Config:
    """Inherit the existing investment rules and force a fresh local account."""
    settings = yaml.safe_load((REPO / "config" / "paper.yml").read_text(encoding="utf-8"))
    settings["run_id"] = "milestone6"
    settings["window"] = {"start": START, "end": END}
    settings["paper"].update(
        broker="local", submit_orders=False, state_dir="data/paper",
        require_closed_session=True,
    )
    if not historical:
        settings["universe"] = {"tickers": FIXTURE_SYMBOLS, "benchmark": FIXTURE_INDEX}
        settings["window"] = {"start": FIXTURE_START, "end": "2022-12-31"}
        settings["strategies"]["portfolio"].update(n_long=4, max_weight=0.22)
    path.write_text(yaml.safe_dump(settings, sort_keys=False), encoding="utf-8")
    return load_config(path)


def seed_fixture(cfg: Config) -> None:
    """Build 480 weekday OHLCV bars per symbol with two deliberate data defects."""
    dates = pd.bdate_range(FIXTURE_START, periods=480).as_unit("ns")
    random = np.random.default_rng(SEED)
    market = random.normal(0.0004, 0.008, len(dates))
    for i, symbol in enumerate(cfg.universe.all_symbols):
        daily = market + random.normal(0.0001 * i, 0.003 + 0.0007 * i, len(dates))
        close = (55.0 + 8 * i) * np.exp(np.cumsum(daily))
        opening = np.r_[close[0], close[:-1]] * np.exp(random.normal(0, 0.002, len(dates)))
        frame = pd.DataFrame({
            "date": dates,
            "symbol": symbol,
            "open": opening,
            "high": np.maximum(opening, close) * 1.004,
            "low": np.minimum(opening, close) * 0.996,
            "close": close,
            "adj_close": close,
            "volume": 1_000_000 + i * 180_000,
        })
        if symbol == FIXTURE_SYMBOLS[0]:
            frame.loc[80, "low"] = frame.loc[80, "high"] * 1.1
        if symbol == FIXTURE_SYMBOLS[1]:
            frame = frame.drop(index=120)
        store.write_raw(cfg.raw_dir, symbol, frame)


def copy_snapshot(cfg: Config, source: Path) -> None:
    """Copy the selected cache to the isolated run without network access."""
    files = [store.raw_path(source, symbol) for symbol in cfg.universe.all_symbols]
    missing = [path.name for path in files if not path.is_file()]
    if missing:
        raise ValueError(f"{source} is missing required Parquet files: {', '.join(missing)}")
    cfg.raw_dir.mkdir(parents=True, exist_ok=True)
    for path in files:
        copyfile(path, cfg.raw_dir / path.name)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def reconcile(cfg: Config, paper: PaperOutput) -> None:
    """Verify the fresh local account against today's orders and fills."""
    if paper.errors or paper.fills.empty or not paper.fills["status"].eq("filled").all():
        raise ValueError(f"local paper execution did not fully fill: {paper.errors}")
    ledger = paper.orders.merge(
        paper.fills, on=["symbol", "side"], validate="one_to_one", suffixes=("_order", "_fill")
    )
    if len(ledger) != len(paper.orders) or len(ledger) != len(paper.fills):
        raise ValueError("proposals and fills do not reconcile")
    if not ledger["shares_order"].eq(ledger["shares_fill"]).all():
        raise ValueError("filled shares differ from proposed shares")
    for frame in (paper.recommendations, paper.orders, paper.fills):
        if not pd.to_datetime(frame["decision_date"]).eq(paper.decision_date).all():
            raise ValueError("recommendations, orders, and fills must share a decision date")
    np.testing.assert_allclose(ledger["price_order"], ledger["price_fill"])
    changes = paper.recommendations.set_index("symbol")["action"]
    if not paper.orders["symbol"].map(changes).eq(paper.orders["action"]).all():
        raise ValueError("every proposed order must trace to its recommendation")
    if not paper.fills["side"].eq("BUY").all():
        raise ValueError("a fresh long-only account should only generate BUY fills")
    assert cfg.strategies is not None and cfg.paper is not None
    policy = cfg.strategies.portfolio
    targets = paper.recommendations["target_weight"]
    if (targets.max() > policy.max_weight + 1e-9
            or targets.sum() > policy.max_gross_exposure + 1e-9):
        raise ValueError("recommendation exceeds a configured risk cap")
    pd.testing.assert_series_equal(
        paper.fills.set_index("symbol")["shares"].sort_index(),
        paper.positions.set_index("symbol")["shares"].sort_index(),
        check_dtype=False,
    )
    np.testing.assert_allclose(
        paper.fills["notional_usd"], paper.fills["shares"] * paper.fills["price"],
    )
    np.testing.assert_allclose(
        paper.fills["cost_usd"], paper.fills["notional_usd"] * policy.cost_bps / 10_000,
    )
    directory = cfg.paper.state_dir
    account = json.loads((directory / "account.json").read_text(encoding="utf-8"))
    positions = json.loads((directory / "positions.json").read_text(encoding="utf-8"))
    trades = pd.read_json(directory / "trades.jsonl", lines=True, convert_dates=False)
    if account["decision_date"] != str(paper.decision_date.date()):
        raise ValueError("persisted account has the wrong decision date")
    if positions != paper.positions.set_index("symbol")["shares"].to_dict():
        raise ValueError("persisted holdings differ from the reported positions")
    pd.testing.assert_frame_equal(trades, paper.fills.reset_index(drop=True), check_dtype=False)
    expected_cash = cfg.paper.nav_usd - paper.fills[["notional_usd", "cost_usd"]].sum().sum()
    np.testing.assert_allclose(
        [paper.cash, paper.equity, account["cash"], account["equity"]],
        [expected_cash, expected_cash + paper.positions["market_value"].sum()] * 2,
        atol=0.01, rtol=0,
    )


def paired_interval(active: pd.Series, block: int, periods: int) -> tuple[float, float]:
    """Percentile interval for the arithmetic annualized mean paired difference."""
    values = active.to_numpy()
    n = len(values)
    random = np.random.default_rng(SEED)
    starts = random.integers(n, size=(3000, (n + block - 1) // block))
    indices = (starts[:, :, None] + np.arange(block)) % n
    means = values[indices.reshape(len(starts), -1)[:, :n]].mean(axis=1) * periods
    low, high = np.quantile(means, [0.025, 0.975])
    return float(low), float(high)


def evaluate(cfg: Config, panel: pd.DataFrame) -> dict:
    """Use the Milestone 3 split date with the unchanged Milestone 5 rules."""
    prepared = prepare_books(cfg, panel)
    calendar = prepared.adj_open.index
    dates = prepared.weights["momentum"].index
    # A decision uses the next open for entry and the following open for its mark.
    # Exclude training decisions whose evaluation consumes a test-period opening.
    before_boundary = calendar[calendar < TEST_START]
    if len(before_boundary) < 3:
        raise ValueError("historical data must contain open-to-open training observations")
    training = dates[dates < before_boundary[-2]]
    test = dates[dates >= TEST_START]
    if training.empty or test.empty:
        raise ValueError("the frozen snapshot must cover both evaluation windows")
    benchmark = cfg.universe.benchmark
    periods = cfg.analytics.trading_days_per_year
    records = []
    windows = {}
    for label, decisions in (("train", training), ("test", test)):
        books = simulate_prepared(prepared, cfg, decision_index=decisions)
        baseline = books[benchmark].returns
        windows[label] = {
            "first_decision": str(books[benchmark].ledger["decision_date"].iloc[0].date()),
            "last_decision": str(books[benchmark].ledger["decision_date"].iloc[-1].date()),
            "first_mark": str(baseline.index[0].date()),
            "last_mark": str(baseline.index[-1].date()),
            "n_marks": len(baseline),
        }
        for name, book in books.items():
            kind = "benchmark" if name in (benchmark, BENCHMARK_EW) else "strategy"
            records.append(metrics_row(
                name, kind, book, baseline, cfg.analytics.risk_free_daily, periods, split=label,
            ))
        if label == "test":
            returns = pd.DataFrame({name: book.returns for name, book in books.items()})
    if returns.isna().any().any():
        raise ValueError("all test books must share a complete mark calendar")
    pd.DataFrame(records).to_csv("benchmark_metrics.csv", index=False, float_format="%.10g")
    returns.to_csv("test_returns.csv", float_format="%.10g")
    assert cfg.strategies is not None
    plots.plot_strategy_equity(
        returns, Path("test_equity.png"), benchmark=benchmark,
        cost_bps=cfg.strategies.portfolio.cost_bps, log_scale=False,
    )
    grid, _ = cost_sweep(prepared, cfg, decision_index=test)
    grid.to_csv("test_costs.csv", index=False, float_format="%.10g")
    intervals = []
    for name in (benchmark, BENCHMARK_EW):
        active = returns["momentum"] - returns[name]
        for block in (5, 20, 60):
            low, high = paired_interval(active, block, periods)
            intervals.append({
                "strategy": "momentum", "benchmark": name, "paired_sessions": len(active),
                "block_sessions": block, "resamples": 3000, "seed": SEED,
                "annualized_mean_difference": float(active.mean() * periods),
                "lower_95": low, "upper_95": high,
            })
    pd.DataFrame(intervals).to_csv("uncertainty.csv", index=False, float_format="%.10g")
    return windows


def replay(source: Path | None) -> None:
    cfg = replay_config(Path("replay.yml"), historical=source is not None)
    if source is None:
        seed_fixture(cfg)
    else:
        copy_snapshot(cfg, source)
    raw_files = {
        symbol: digest(store.raw_path(cfg.raw_dir, symbol))
        for symbol in cfg.universe.all_symbols
    }
    panel, quality, events = stage_clean(cfg)
    benchmark_dates = panel.loc[panel["symbol"] == cfg.universe.benchmark, "date"]
    if source is not None and (benchmark_dates.min() != pd.Timestamp("2015-01-02")
                               or benchmark_dates.max() != pd.Timestamp(END)):
        raise ValueError("historical replay requires SPY coverage from 2015-01-02 through " + END)
    quality.to_csv("data_quality.csv", index=False)
    events.to_csv("quality_events.csv", index=False)
    paper = run_paper(cfg, panel)
    if paper.decision_date != benchmark_dates.max():
        raise ValueError("paper decision is not on the final benchmark session")
    reconcile(cfg, paper)
    summary = {
        "data": "cached yfinance market data" if source else "seeded synthetic OHLCV",
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "config_sha256": cfg.source_sha256,
        "raw_parquet_sha256": raw_files,
        "first_bar": str(panel["date"].min().date()),
        "last_bar": str(panel["date"].max().date()),
        "symbols": int(panel["symbol"].nunique()),
        "curated_rows": len(panel),
        "quarantined_rows": int(quality["rows_quarantined"].sum()),
        "missing_sessions_dropped": int(quality["rows_dropped_missing"].sum()),
        "paper": {
            "broker": "local",
            "decision_date": str(paper.decision_date.date()),
            "strategy": paper.strategy,
            "recommendation_actions": paper.recommendations["action"].value_counts().to_dict(),
            "orders": len(paper.orders),
            "fills": len(paper.fills),
            "fees_usd": round(float(paper.fills["cost_usd"].sum()), 2),
            "cash_usd": round(paper.cash, 2),
            "equity_usd": round(paper.equity, 2),
            "target_gross": paper.exposure["gross_exposure"],
            "reconciliation": "passed",
        },
    }
    if source is None:
        if summary["quarantined_rows"] != 1 or summary["missing_sessions_dropped"] != 2:
            raise ValueError("the synthetic data defects were not handled as expected")
    else:
        summary["evaluation_windows"] = evaluate(cfg, panel)
    Path("replay_summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    print("      order, fill, share, target, and cash reconciliation passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, help="existing yfinance Parquet cache")
    parser.add_argument("--output-dir", type=Path, default=REPO / "data" / "milestone6",
                        help="parent directory for unique, isolated run folders")
    args = parser.parse_args()
    source = args.raw_dir.resolve() if args.raw_dir else None
    parent = args.output_dir.resolve()
    parent.mkdir(parents=True, exist_ok=True)
    run_dir = Path(mkdtemp(prefix="historical-" if source else "demo-", dir=parent))
    print(f"Replay output: {run_dir}", flush=True)
    with chdir(run_dir):
        replay(source)


if __name__ == "__main__":
    main()

