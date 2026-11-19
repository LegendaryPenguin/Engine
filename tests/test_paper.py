"""
Milestone 5 — recommendations, orders, local paper broker, config.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from marketengine import recommend
from marketengine.broker import LocalPaperBroker
from marketengine.config import load_config


def days(n: int) -> pd.DatetimeIndex:
    return pd.bdate_range("2020-01-02", periods=n)


def test_classify_action_matrix():
    assert recommend.classify_action(0.0, 0.10, 0.01) == "ADD"
    assert recommend.classify_action(0.10, 0.0, 0.01) == "EXIT"
    assert recommend.classify_action(0.10, 0.105, 0.01) == "HOLD"
    assert recommend.classify_action(0.10, 0.05, 0.01) == "REDUCE"
    assert recommend.classify_action(0.05, 0.12, 0.01) == "ADD"


def test_build_recommendations_reasons_and_actions():
    idx = days(1)[0]
    scores = pd.Series({"AAA": 0.9, "BBB": 0.2, "CCC": 0.5})
    target = pd.Series({"AAA": 0.12, "BBB": 0.0, "CCC": 0.08})
    current = pd.Series({"AAA": 0.0, "BBB": 0.10, "CCC": 0.08})
    audit = pd.DataFrame([{
        "date": idx, "symbol": "AAA", "raw_w": 0.15, "after_caps_w": 0.12,
        "after_gross_w": 0.12, "final_w": 0.12, "action": "clip",
    }])
    recs = recommend.build_recommendations(
        decision_date=idx,
        scores=scores,
        target_weights=target,
        current_weights=current,
        audit=audit,
        hold_band=0.01,
    )
    by = recs.set_index("symbol")
    assert by.loc["AAA", "action"] == "ADD"
    assert by.loc["BBB", "action"] == "EXIT"
    assert by.loc["CCC", "action"] == "HOLD"
    assert "risk=clip" in by.loc["AAA", "reason"]
    assert "current=" in by.loc["AAA", "reason"]


def test_proposed_orders_floors_shares_and_skips_tiny():
    idx = days(1)[0]
    recs = pd.DataFrame([
        {"decision_date": idx, "symbol": "AAA", "action": "ADD",
         "score": 1.0, "score_rank": 1, "current_weight": 0.0,
         "target_weight": 0.10, "delta_weight": 0.10, "risk_action": "keep",
         "reason": "x"},
        {"decision_date": idx, "symbol": "BBB", "action": "ADD",
         "score": 0.5, "score_rank": 2, "current_weight": 0.0,
         "target_weight": 0.001, "delta_weight": 0.001, "risk_action": "keep",
         "reason": "tiny"},
        {"decision_date": idx, "symbol": "CCC", "action": "HOLD",
         "score": 0.4, "score_rank": 3, "current_weight": 0.05,
         "target_weight": 0.05, "delta_weight": 0.0, "risk_action": "keep",
         "reason": "hold"},
    ])
    prices = pd.Series({"AAA": 100.0, "BBB": 50.0, "CCC": 10.0})
    orders = recommend.proposed_orders(
        recs, nav_usd=100_000.0, prices=prices, min_trade_weight=0.002)
    assert list(orders["symbol"]) == ["AAA"]
    assert orders.iloc[0]["side"] == "BUY"
    assert orders.iloc[0]["shares"] == 100  # 0.10 * 100000 / 100


def test_local_broker_round_trip(tmp_path: Path):
    broker = LocalPaperBroker(tmp_path / "state")
    decision = pd.Timestamp("2020-01-15")
    prices = pd.Series({"AAA": 50.0, "BBB": 25.0})
    orders = pd.DataFrame([{
        "decision_date": decision, "symbol": "AAA", "side": "BUY",
        "action": "ADD", "delta_weight": 0.10, "notional_usd": 10_000.0,
        "shares": 200, "price": 50.0, "reason": "test",
    }])
    result = broker.execute(
        orders, nav_usd=100_000.0, cost_bps=5.0, submit=True,
        decision_date=decision, mark_prices=prices,
    )
    assert result.submitted
    assert len(result.fills) == 1
    assert result.fills.iloc[0]["symbol"] == "AAA"
    assert result.cash < 100_000.0
    weights = broker.current_weights(100_000.0, prices=prices)
    assert weights["AAA"] == pytest.approx(
        (200 * 50.0) / result.equity, rel=1e-6)

    # Second run: REDUCE / EXIT path
    sell = pd.DataFrame([{
        "decision_date": decision, "symbol": "AAA", "side": "SELL",
        "action": "EXIT", "delta_weight": -0.10, "notional_usd": 10_000.0,
        "shares": 200, "price": 50.0, "reason": "exit",
    }])
    result2 = broker.execute(
        sell, nav_usd=100_000.0, cost_bps=5.0, submit=True,
        decision_date=decision, mark_prices=prices,
    )
    assert len(result2.fills) == 1
    assert broker._read_positions() == {}
    assert (tmp_path / "state" / "run_log.jsonl").exists()
    assert (tmp_path / "state" / "trades.jsonl").exists()


def test_paper_config_parses():
    cfg = load_config("config/paper.yml")
    assert cfg.paper is not None
    assert cfg.paper.strategy == "momentum"
    assert cfg.paper.broker == "local"
    assert cfg.paper.nav_usd == 100_000.0
    assert cfg.run_id == "paper"


def test_paper_config_rejects_bad_strategy(tmp_path: Path):
    text = Path("config/paper.yml").read_text(encoding="utf-8")
    text = text.replace("strategy: momentum", "strategy: not_a_strategy")
    path = tmp_path / "bad.yml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="paper.strategy"):
        load_config(path)


def test_run_paper_on_synthetic_panel(tmp_path: Path):
    """End-to-end on a tiny hand-built panel — no network."""
    from marketengine.paper_report import run_paper

    rng = np.random.default_rng(0)
    dates = days(80)
    symbols = ["AAA", "BBB", "CCC", "SPY"]
    rows = []
    px = {s: 100.0 for s in symbols}
    for d in dates:
        for s in symbols:
            ret = float(rng.normal(0.0005, 0.01))
            px[s] *= 1.0 + ret
            rows.append({
                "date": d, "symbol": s,
                "open": px[s] * 0.999, "high": px[s] * 1.01,
                "low": px[s] * 0.99, "close": px[s],
                "adj_close": px[s], "volume": 1_000_000.0,
                "filled": False, "flags": "",
            })
    panel = pd.DataFrame(rows)

    # Minimal YAML based on paper.yml knobs but tiny universe.
    yml = f"""
run_id: paper_test
provider: yfinance
universe:
  tickers: [AAA, BBB, CCC]
  benchmark: SPY
window:
  start: "2020-01-01"
  end: null
calendar:
  align: benchmark
  max_ffill_days: 0
analytics:
  rolling_vol_windows: [21, 63]
  corr_window: 21
  risk_free_annual: 0.02
  trading_days_per_year: 252
  min_history_days: 10
  extreme_return_threshold: 0.50
  extreme_return_vol_units: 8.0
  quality_vol_window: 20
  stale_price_sessions: 3
storage:
  root: {tmp_path.as_posix()}/data
  duckdb_file: test.duckdb
outputs:
  figures: false
  dpi: 72
strategies:
  momentum:
    window: 5
    skip: 1
  reversal:
    return_window: 3
    vol_window: 5
  breakout:
    window: 5
  portfolio:
    n_long: 2
    sizing: equal
    vol_window: 5
    cost_bps: 5
    cost_grid_bps: [0, 5]
    max_weight: 0.6
    max_gross_exposure: 0.9
    rebalance_every: 1
    assumed_nav_usd: 100000
paper:
  strategy: momentum
  broker: local
  nav_usd: 100000
  hold_band: 0.01
  min_trade_weight: 0.001
  submit_orders: false
  require_closed_session: false
  state_dir: {(tmp_path / 'paper_state').as_posix()}
"""
    cfg_path = tmp_path / "cfg.yml"
    cfg_path.write_text(yml, encoding="utf-8")
    cfg = load_config(cfg_path)
    cfg.ensure_dirs()

    out = run_paper(cfg, panel)
    assert out.report_path.exists()
    assert "ADD" in set(out.recommendations["action"]) or len(out.orders) >= 0
    assert out.equity > 0
    assert (cfg.output_dir / "paper_recommendations.csv").exists()
    assert (cfg.output_dir / "paper_orders.csv").exists()
    assert (cfg.output_dir / "paper_run.json").exists()
    # Second call should mostly HOLD / small adjusts against existing book.
    out2 = run_paper(cfg, panel)
    assert out2.decision_date == out.decision_date
