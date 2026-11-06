"""
Portfolio construction and risk overlay tests for Milestone 4.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from marketengine import portfolio
from marketengine.config import PortfolioConfig, load_config


def days(n: int) -> pd.DatetimeIndex:
    return pd.bdate_range("2020-01-02", periods=n)


def _port(**kwargs) -> PortfolioConfig:
    base = dict(
        n_long=2,
        cost_bps=5.0,
        cost_grid_bps=(0.0, 5.0),
        sizing="equal",
        vol_window=5,
        max_weight=None,
        max_participation=None,
        max_gross_exposure=None,
        rebalance_every=1,
        adv_window=5,
        assumed_nav_usd=1_000_000.0,
    )
    base.update(kwargs)
    return PortfolioConfig(**base)


def test_inverse_vol_gives_smaller_weight_to_higher_vol():
    idx = days(1)
    scores = pd.DataFrame({"AAA": [1.0], "BBB": [0.9], "CCC": [0.1]}, index=idx)
    vol = pd.DataFrame({"AAA": [0.01], "BBB": [0.04], "CCC": [0.02]}, index=idx)
    w = portfolio.inverse_vol_weights(scores, vol, n_long=2)
    # AAA and BBB selected; AAA has 4x lower vol → 4x higher weight.
    assert w.loc[idx[0], "AAA"] == pytest.approx(0.8)
    assert w.loc[idx[0], "BBB"] == pytest.approx(0.2)
    assert w.loc[idx[0], "CCC"] == pytest.approx(0.0)
    assert w.sum(axis=1).iloc[0] == pytest.approx(1.0)


def test_max_weight_clips_and_does_not_redistribute():
    idx = days(1)
    scores = pd.DataFrame({"AAA": [1.0], "BBB": [0.9], "CCC": [0.1]}, index=idx)
    vol = pd.DataFrame({"AAA": [0.02], "BBB": [0.02], "CCC": [0.02]}, index=idx)
    dollar = pd.DataFrame({"AAA": [1e9], "BBB": [1e9], "CCC": [1e9]}, index=idx)
    cfg = _port(sizing="equal", n_long=2, max_weight=0.3)
    w, audit = portfolio.construct_portfolio(scores, vol, dollar, cfg)
    assert w.loc[idx[0], "AAA"] == pytest.approx(0.3)
    assert w.loc[idx[0], "BBB"] == pytest.approx(0.3)
    assert w.sum(axis=1).iloc[0] == pytest.approx(0.6)
    assert set(audit["action"]) >= {"clip"}


def test_tiny_adv_participation_rejects_to_zero():
    idx = days(6)
    scores = pd.DataFrame({"AAA": [1.0] * 6, "BBB": [0.5] * 6}, index=idx)
    vol = pd.DataFrame({"AAA": [0.02] * 6, "BBB": [0.02] * 6}, index=idx)
    # Tiny ADV → participation cap zeros after window; early rows also zero.
    dollar = pd.DataFrame({"AAA": [1_000.0] * 6, "BBB": [1e9] * 6}, index=idx)
    cfg = _port(sizing="equal", n_long=2, max_participation=0.02, adv_window=5)
    w, audit = portfolio.construct_portfolio(scores, vol, dollar, cfg)
    # Last day: AAA max = 0.02 * 1000 / 1e6 = 2e-5; effectively clipped tiny.
    assert w.iloc[-1]["AAA"] == pytest.approx(0.02 * 1000 / 1e6)
    # First day: no ADV window → reject to zero.
    assert w.iloc[0]["AAA"] == pytest.approx(0.0)
    assert (audit["action"] == "reject").any() or (audit["action"] == "clip").any()


def test_max_gross_exposure_scales_and_leaves_cash():
    idx = days(1)
    scores = pd.DataFrame({"AAA": [1.0], "BBB": [0.9], "CCC": [0.1]}, index=idx)
    vol = pd.DataFrame({"AAA": [0.02], "BBB": [0.02], "CCC": [0.02]}, index=idx)
    dollar = pd.DataFrame({"AAA": [1e9], "BBB": [1e9], "CCC": [1e9]}, index=idx)
    cfg = _port(sizing="equal", n_long=2, max_gross_exposure=0.80)
    w, audit = portfolio.construct_portfolio(scores, vol, dollar, cfg)
    gross = float(w.sum(axis=1).iloc[0])
    assert gross == pytest.approx(0.80)
    cash = 1.0 - gross
    assert cash == pytest.approx(0.20)
    assert (audit["action"] == "scale").any()


def test_rebalance_every_holds_targets_between_dates():
    idx = days(6)
    # Alternating top name so daily would churn; schedule should freeze.
    scores = pd.DataFrame({
        "AAA": [1.0, 0.1, 1.0, 0.1, 1.0, 0.1],
        "BBB": [0.1, 1.0, 0.1, 1.0, 0.1, 1.0],
    }, index=idx)
    vol = pd.DataFrame({"AAA": [0.02] * 6, "BBB": [0.02] * 6}, index=idx)
    dollar = pd.DataFrame({"AAA": [1e9] * 6, "BBB": [1e9] * 6}, index=idx)
    cfg = _port(sizing="equal", n_long=1, rebalance_every=3)
    w, _ = portfolio.construct_portfolio(scores, vol, dollar, cfg)
    # Days 0,3 are rebalance; 1-2 hold day0; 4-5 hold day3.
    assert w.loc[idx[0], "AAA"] == pytest.approx(1.0)
    assert w.loc[idx[1], "AAA"] == pytest.approx(1.0)
    assert w.loc[idx[2], "AAA"] == pytest.approx(1.0)
    assert w.loc[idx[3], "BBB"] == pytest.approx(1.0)
    assert w.loc[idx[4], "BBB"] == pytest.approx(1.0)
    turnover = w.diff().abs().sum(axis=1).fillna(0.0) / 2.0
    # Turnover only on rebalance dates after the first (day 3).
    assert turnover.iloc[1] == pytest.approx(0.0)
    assert turnover.iloc[2] == pytest.approx(0.0)
    assert turnover.iloc[3] == pytest.approx(1.0)


def test_audit_marks_clip_and_reject():
    idx = days(3)
    scores = pd.DataFrame({"AAA": [1.0, 1.0, 1.0], "BBB": [0.9, 0.9, 0.9]}, index=idx)
    vol = pd.DataFrame({"AAA": [0.02] * 3, "BBB": [0.02] * 3}, index=idx)
    dollar = pd.DataFrame({"AAA": [1e9, 1e9, 1e9], "BBB": [100.0, 100.0, 100.0]}, index=idx)
    cfg = _port(sizing="equal", n_long=2, max_weight=0.3, max_participation=0.02, adv_window=2)
    w, audit = portfolio.construct_portfolio(scores, vol, dollar, cfg)
    assert not audit.empty
    assert set(audit["action"]).intersection({"clip", "reject", "keep", "scale"})
    # AAA clipped from 0.5 to 0.3
    aaa = audit[(audit["symbol"] == "AAA") & (audit["action"] == "clip")]
    assert len(aaa) >= 1
    assert float(aaa.iloc[0]["raw_w"]) > float(aaa.iloc[0]["final_w"])


def test_portfolio_config_parses_milestone4_keys(tmp_path):
    text = """
run_id: t
provider: yfinance
universe:
  tickers: [AAPL]
  benchmark: SPY
window:
  start: "2020-01-01"
  end: null
calendar:
  align: benchmark
  max_ffill_days: 0
analytics:
  rolling_vol_windows: [21]
  corr_window: 63
  risk_free_annual: 0.02
  trading_days_per_year: 252
  min_history_days: 10
  extreme_return_threshold: 0.5
  extreme_return_vol_units: 8.0
  quality_vol_window: 20
  stale_price_sessions: 3
storage:
  root: data
  duckdb_file: x.duckdb
outputs:
  figures: false
  dpi: 100
strategies:
  momentum: {window: 20, skip: 1}
  reversal: {return_window: 5, vol_window: 20}
  breakout: {window: 20}
  portfolio:
    n_long: 5
    cost_bps: 5
    cost_grid_bps: [0, 5]
    sizing: inverse_vol
    vol_window: 21
    max_weight: 0.12
    max_gross_exposure: 0.9
    rebalance_every: 5
"""
    path = tmp_path / "p.yml"
    path.write_text(text)
    cfg = load_config(path)
    assert cfg.strategies is not None
    p = cfg.strategies.portfolio
    assert p.sizing == "inverse_vol"
    assert p.vol_window == 21
    assert p.max_gross_exposure == pytest.approx(0.9)
    assert p.rebalance_every == 5


def test_defaults_preserve_equal_weight_daily(tmp_path):
    """Omitting M4 keys keeps equal sizing and daily rebalance."""
    text = """
run_id: t
provider: yfinance
universe:
  tickers: [AAPL]
  benchmark: SPY
window:
  start: "2020-01-01"
  end: null
calendar:
  align: benchmark
  max_ffill_days: 0
analytics:
  rolling_vol_windows: [21]
  corr_window: 63
  risk_free_annual: 0.02
  trading_days_per_year: 252
  min_history_days: 10
  extreme_return_threshold: 0.5
  extreme_return_vol_units: 8.0
  quality_vol_window: 20
  stale_price_sessions: 3
storage:
  root: data
  duckdb_file: x.duckdb
outputs:
  figures: false
  dpi: 100
strategies:
  momentum: {window: 20, skip: 1}
  reversal: {return_window: 5, vol_window: 20}
  breakout: {window: 20}
  portfolio:
    n_long: 10
    cost_bps: 5
    cost_grid_bps: [0, 5]
"""
    path = tmp_path / "old.yml"
    path.write_text(text)
    cfg = load_config(path)
    p = cfg.strategies.portfolio  # type: ignore[union-attr]
    assert p.sizing == "equal"
    assert p.rebalance_every == 1
    assert p.max_gross_exposure is None


def test_prepare_books_integration_synthetic(tmp_path):
    """prepare_books + simulate_prepared still work with portfolio knobs."""
    from marketengine.backtest import prepare_books, simulate_prepared

    rng = np.random.default_rng(0)
    n_days = 80
    idx = pd.bdate_range("2019-01-02", periods=n_days)
    symbols = ["AAA", "BBB", "CCC", "SPY"]
    rows = []
    for i, dt in enumerate(idx):
        for j, sym in enumerate(symbols):
            px = 100 * (1.01 ** (i / 10)) * (1 + 0.01 * j)
            rows.append({
                "date": dt, "symbol": sym,
                "open": px, "high": px * 1.01, "low": px * 0.99,
                "close": px, "adj_close": px, "volume": 1_000_000.0,
            })
    panel = pd.DataFrame(rows)

    text = f"""
run_id: synth
provider: yfinance
universe:
  tickers: [AAA, BBB, CCC]
  benchmark: SPY
window:
  start: "2019-01-02"
  end: null
calendar:
  align: benchmark
  max_ffill_days: 0
analytics:
  rolling_vol_windows: [5]
  corr_window: 10
  risk_free_annual: 0.0
  trading_days_per_year: 252
  min_history_days: 5
  extreme_return_threshold: 0.5
  extreme_return_vol_units: 8.0
  quality_vol_window: 5
  stale_price_sessions: 3
storage:
  root: {tmp_path.as_posix()}
  duckdb_file: x.duckdb
outputs:
  figures: false
  dpi: 100
strategies:
  momentum: {{window: 5, skip: 1}}
  reversal: {{return_window: 3, vol_window: 5}}
  breakout: {{window: 5}}
  portfolio:
    n_long: 2
    cost_bps: 0
    cost_grid_bps: [0]
    sizing: inverse_vol
    vol_window: 5
    max_weight: 0.4
    max_gross_exposure: 0.9
    rebalance_every: 2
"""
    path = tmp_path / "c.yml"
    path.write_text(text)
    cfg = load_config(path)
    prepared = prepare_books(cfg, panel)
    assert prepared.audits
    books = simulate_prepared(prepared, cfg)
    assert "momentum" in books
    assert len(books["momentum"].ledger) > 0
    # Gross never exceeds the cap on target weights (pre-fill).
    gross = prepared.weights["momentum"].sum(axis=1)
    assert float(gross.max()) <= 0.9 + 1e-9
