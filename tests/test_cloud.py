"""Behavioral checks for unattended shadow state and chronological ML evaluation."""
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from marketengine.cloud_data import load_policy, session_calendar, validate_panel
from marketengine.cloud_research import candidates, feature_cube, ridge_scores, simulate, Candidate
from marketengine.shadow import advance, initialize, run_daily, write_status


def inputs():
    policy, digest = load_policy(Path(__file__).parents[1] / "config/cloud.json")
    dates = pd.bdate_range("2023-01-01", periods=400)
    rng = np.random.default_rng(692)
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(.0002, .009, (400, 8)), axis=0)),
                         index=dates, columns=policy["universe"])
    opening = close * 0.999
    return policy, digest, close, opening


def run(path, policy, digest, close, opening):
    return run_daily(path, policy, digest, close, opening,
                     {"expected_session": str(close.index[-1].date()), "input_sha256": "fixture"})


def test_marks_drift_and_costs_reconcile():
    values, cash, fee, turnover = advance(np.array([50., 0.]), 50., np.array([1.1, 1.]),
                                         np.array([1.2, 1.]), np.array([.4, .4]), 10)
    # Opening NAV 105, desired positions 42/42, 55 of notional traded.
    assert values == pytest.approx([50.4, 42])
    assert cash == pytest.approx(20.945)
    assert fee == pytest.approx(.055)
    assert turnover == pytest.approx(55/105)
    drift, same_cash, fee, _ = advance(values, cash, np.ones(2), np.array([2., 1.]), None, 10)
    assert drift == pytest.approx([100.8, 42])
    assert same_cash == cash and fee == 0


def test_transaction_retry_and_next_session_execution(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "state.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    first = run(path, policy, digest, close.iloc[:-1], opening.iloc[:-1])
    assert first["latest"]["books"]["frozen_momentum"]["nav"] == 100000
    assert first["latest"]["books"]["frozen_momentum"]["executed_signal"] is None
    before = path.read_bytes()
    assert run(path, policy, digest, close.iloc[:-1], opening.iloc[:-1])["status"] == "already_processed"
    assert path.read_bytes() == before
    second = run(path, policy, digest, close, opening)
    book = second["latest"]["books"]["frozen_momentum"]
    assert book["executed_signal"]["signal_session"] == str(close.index[-2].date())
    assert book["cost"] == pytest.approx(90.)
    assert book["nav"] == pytest.approx(sum(book["values"]) + book["cash"])
    assert run(path, policy, digest, close, opening)["status"] == "already_processed"
    write_status(path, tmp_path / "STATUS.md", policy)
    assert "frozen_momentum" in (tmp_path / "STATUS.md").read_text(encoding="utf-8")


def test_failed_update_rolls_back_all_books(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "state.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close.iloc[:-1], opening.iloc[:-1])
    original = path.read_bytes()
    broken = opening.copy()
    broken.iloc[-1, 4] = np.nan
    with pytest.raises(ValueError, match="marks"):
        run(path, policy, digest, close, broken)
    assert path.read_bytes() == original
    with pytest.raises(ValueError, match="Policy/state"):
        run(path, policy, "different", close, opening)
    assert path.read_bytes() == original


def test_missing_state_never_resets(tmp_path):
    policy, digest, close, opening = inputs()
    with pytest.raises(ValueError, match="Missing persistent"):
        run(tmp_path / "missing.sqlite3", policy, digest, close, opening)


def test_delayed_jobs_do_not_invent_missed_signals(tmp_path):
    policy, digest, close, opening = inputs()
    policy["strategy"]["rebalance_sessions"] = 1
    path = tmp_path / "state.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close.iloc[:-4], opening.iloc[:-4])
    run(path, policy, digest, close, opening)
    with sqlite3.connect(path) as db:
        rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM sessions ORDER BY session")]
    assert len(rows) == 5
    assert rows[1]["books"]["frozen_momentum"]["executed_signal"] is not None
    for row in rows[1:-1]:
        assert row["status"] == "delayed_observation"
        assert row["books"]["frozen_momentum"]["next_target"] is None
    assert rows[2]["books"]["frozen_momentum"]["executed_signal"] is None


def test_pause_persists_without_forced_liquidation(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "state.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close.iloc[:-2], opening.iloc[:-2])
    run(path, policy, digest, close.iloc[:-1], opening.iloc[:-1])
    close.iloc[-1] = close.iloc[-2] * .6
    opening.iloc[-1] = close.iloc[-1]
    result = run(path, policy, digest, close, opening)
    book = result["latest"]["books"]["frozen_momentum"]
    assert book["paused"] and book["next_target"] is None
    assert sum(book["values"]) > 0


def test_ridge_fit_cannot_see_test_labels():
    _, _, close, _ = inputs()
    cube = feature_cube(close)
    scores = ridge_scores(close, cube, 255, 350, 21, 10)
    changed = close.copy()
    changed.iloc[350:] *= 4
    altered = ridge_scores(changed, feature_cube(changed), 255, 350, 21, 10)
    np.testing.assert_allclose(scores[:350], altered[:350], equal_nan=True)


def test_simulation_does_not_trade_on_same_session_score():
    policy, _, close, opening = inputs()
    scores = np.ones(close.shape)
    a, _ = simulate(close, opening, scores, 300, 301, Candidate("test"), policy)
    scores[300, :] = np.arange(8) * 100
    b, _ = simulate(close, opening, scores, 300, 301, Candidate("test"), policy)
    np.testing.assert_array_equal(a, b)
    assert len(candidates([1., 10., 100.])) == 103


def test_exchange_holiday_early_close_and_publication_delay():
    pytest.importorskip("exchange_calendars")
    # Thanksgiving is closed; Friday's early close is 18:00 UTC.
    _, date = session_calendar("2025-11-01", pd.Timestamp("2025-11-28 19:00Z"), 90)
    assert date == pd.Timestamp("2025-11-26")
    _, date = session_calendar("2025-11-01", pd.Timestamp("2025-11-28 20:00Z"), 90)
    assert date == pd.Timestamp("2025-11-28")


def test_missing_or_duplicate_market_data_is_rejected():
    dates = pd.bdate_range("2025-01-06", periods=2)
    panel = pd.DataFrame({"date": dates, "symbol": "SPY", "open": 100., "high": 101.,
                          "low": 99., "close": 100., "adj_close": 100., "volume": 1000.})
    validate_panel(panel, ["SPY"], dates, dates[-1])
    with pytest.raises(ValueError, match="Missing expected"):
        validate_panel(panel.iloc[:1], ["SPY"], dates, dates[-1])
    with pytest.raises(ValueError, match="Duplicate"):
        validate_panel(pd.concat([panel, panel.iloc[:1]]), ["SPY"], dates, dates[-1])
