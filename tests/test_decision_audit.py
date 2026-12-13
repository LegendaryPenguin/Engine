"""Regression checks for issues found in the independent decision-quality review."""
import json
import sqlite3

import numpy as np
import pandas as pd
import pytest

from marketengine.cloud_research import Candidate, feature_cube, select_on_validation
from marketengine.features import trailing_return
from marketengine.providers.base import ProviderError
from marketengine.providers.yfinance_provider import YFinanceProvider
from marketengine.readiness import checkpoint, inspect_account
from marketengine.shadow import initialize
from tests.test_cloud import inputs, run


@pytest.mark.parametrize("missing_column", [False, True])
def test_cloud_provider_rejects_missing_adjustment_before_fallback(monkeypatch, missing_column):
    dates = pd.bdate_range("2026-01-05", periods=2)
    raw = pd.DataFrame({"Open": 100., "High": 101., "Low": 99., "Close": 100.,
                        "Adj Close": [90., np.nan], "Volume": 1000.}, index=dates)
    if missing_column:
        raw = raw.drop(columns="Adj Close")
    monkeypatch.setattr("marketengine.providers.yfinance_provider.yf.download", lambda **kw: raw)
    with pytest.raises(ProviderError, match="mixed price basis"):
        YFinanceProvider(require_adjusted=True).fetch(["SPY"], dates[0].date(), dates[-1].date())
    # The coursework adapter retains its documented compatibility behavior.
    legacy = YFinanceProvider().fetch(["SPY"], dates[0].date(), dates[-1].date())
    assert legacy.iloc[-1]["adj_close"] == 100


def test_drawdown_and_pause_cannot_be_hidden_in_stored_fields(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "shadow.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close.iloc[:-2], opening.iloc[:-2])
    run(path, policy, digest, close.iloc[:-1], opening.iloc[:-1])
    close.iloc[-1] = close.iloc[-2] * .6
    opening.iloc[-1] = close.iloc[-1]
    run(path, policy, digest, close, opening)
    assert inspect_account(path, policy, digest)["paused"]
    with sqlite3.connect(path) as db:
        session, payload = db.execute("SELECT session,payload FROM sessions ORDER BY session DESC LIMIT 1").fetchone()
        event = json.loads(payload)
        event["books"]["frozen_momentum"]["drawdown"] = 0
        event["books"]["frozen_momentum"]["paused"] = False
        db.execute("UPDATE sessions SET payload=? WHERE session=?", (json.dumps(event), session))
        book = json.loads(db.execute("SELECT state FROM books WHERE name='frozen_momentum'").fetchone()[0])
        book["peak"] = sum(book["values"]) + book["cash"]
        book["paused"] = False
        db.execute("UPDATE books SET state=? WHERE name='frozen_momentum'", (json.dumps(book),))
    with pytest.raises(ValueError, match="Drawdown"):
        inspect_account(path, policy, digest)


@pytest.mark.parametrize("field,value", [("peak", 90000), ("paused", True), ("last_signal", None)])
def test_persistent_risk_and_signal_state_must_match_history(tmp_path, field, value):
    policy, digest, close, opening = inputs()
    path = tmp_path / "shadow.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close, opening)
    with sqlite3.connect(path) as db:
        book = json.loads(db.execute("SELECT state FROM books WHERE name='frozen_momentum'").fetchone()[0])
        book[field] = value
        db.execute("UPDATE books SET state=? WHERE name='frozen_momentum'", (json.dumps(book),))
    with pytest.raises(ValueError, match="Persistent account"):
        inspect_account(path, policy, digest)


def test_scheduled_daily_evidence_excludes_manual_and_health_jobs(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "shadow.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close, opening)
    manual = {"status": "completed", "conclusion": "success", "event": "workflow_dispatch"}
    health = {"status": "completed", "conclusion": "success", "event": "schedule", "displayTitle": "schedule — 47 12 * * *"}
    daily = {**health, "displayTitle": "schedule — 17 23 * * 1-5"}
    result = checkpoint(path, policy, digest, str(close.index[-1].date()), [manual] * 10 + [health] * 10 + [daily] * 2)
    assert result["scheduled_daily_successes"] == 2
    assert result["manual_completed_runs"] == 10
    assert next(g for g in result["gates"] if g["name"] == "Scheduled daily operation")["status"] == "collecting"


def research_input():
    policy, _, _, _ = inputs()
    rng = np.random.default_rng(202612)
    dates = pd.bdate_range("2020-01-01", periods=800)
    close = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(.0002, .01, (800, 8)), axis=0)),
                         index=dates, columns=policy["universe"])
    return policy, close, close * .999


def test_nested_selection_never_uses_outer_test_data(monkeypatch):
    policy, close, opening = research_input()
    specs = [Candidate("rule", lookback=21, skip=0), Candidate("ridge", alpha=10.)]
    from marketengine import cloud_research
    original = cloud_research.ridge_scores
    boundaries = []
    def spy(*args, **kwargs):
        boundaries.append(args[3])
        return original(*args, **kwargs)
    monkeypatch.setattr(cloud_research, "ridge_scores", spy)
    cache = {(21, 0): trailing_return(close, 21, 0).to_numpy()}
    winner, rows = select_on_validation(close, opening, policy, specs, feature_cube(close), cache, 274, 700)
    assert boundaries == [558]  # fit before the 142-session inner holdout
    assert all(r["selection_data"] == "inner_chronological_validation" for r in rows)
    altered = close.copy()
    altered.iloc[700:] *= np.linspace(1, 10, 100)[:, None]
    cache2 = {(21, 0): trailing_return(altered, 21, 0).to_numpy()}
    winner2, rows2 = select_on_validation(altered, altered * .999, policy, specs,
                                         feature_cube(altered), cache2, 274, 700)
    assert winner2 == winner and rows2 == rows


def test_too_short_selection_window_is_rejected():
    policy, close, opening = research_input()
    with pytest.raises(ValueError, match="63 inner"):
        select_on_validation(close, opening, policy, [], feature_cube(close), {}, 500, 600)
