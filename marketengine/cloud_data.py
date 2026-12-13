"""Strict daily-bar input for shadow research. Never a broker connection."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .features import adjusted_open
from .providers.yfinance_provider import YFinanceProvider


def load_policy(path: str | Path) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    p = json.loads(raw)
    if p["mode"] != "shadow_only" or p["auto_promote"] is not False:
        raise ValueError("Cloud runner only supports shadow_only with auto_promote=false")
    if not (0 < p["gross_exposure"] <= 0.9 and 0 < p["max_weight"] <= 0.3):
        raise ValueError("Invalid shadow exposure limits")
    if not (0 <= p["cost_bps"] <= 100 and 0 < p["pause_drawdown"] < 1):
        raise ValueError("Invalid cost or drawdown limits")
    if p["initial_nav"] <= 0 or p["publication_lag_minutes"] < 0:
        raise ValueError("Invalid capital or publication lag")
    if len(set(p["universe"])) != len(p["universe"]) or p["benchmark"] not in p["universe"]:
        raise ValueError("Unique universe including benchmark required")
    s = p["strategy"]
    if min(s["lookback"], s["top_n"], s["rebalance_sessions"]) < 1 or s["skip"] < 0:
        raise ValueError("Invalid strategy settings")
    return p, hashlib.sha256(raw).hexdigest()


def session_calendar(start: str, now: pd.Timestamp | None = None,
                     lag_minutes: int = 90) -> tuple[pd.DatetimeIndex, pd.Timestamp]:
    import exchange_calendars as xcals

    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if now.tzinfo is None:
        raise ValueError("now must be timezone aware")
    cal = xcals.get_calendar("XNYS", start=start,
                             end=(now + pd.Timedelta(days=10)).date().isoformat())
    schedule = cal.schedule
    eligible = schedule.index[
        pd.to_datetime(schedule["close"], utc=True) + pd.Timedelta(minutes=lag_minutes) <= now
    ]
    if len(eligible) == 0:
        raise ValueError("No completed exchange session available")
    sessions = pd.DatetimeIndex(eligible).tz_localize(None).normalize()
    return sessions, sessions[-1]


def validate_panel(panel: pd.DataFrame, symbols: list[str], sessions: pd.DatetimeIndex,
                   expected: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reject missing data, rather than deciding fillability with future prices."""
    panel = panel.copy()
    panel["date"] = pd.to_datetime(panel["date"]).dt.tz_localize(None).dt.normalize()
    panel = panel[panel["symbol"].isin(symbols) & panel["date"].le(expected)]
    if panel.duplicated(["date", "symbol"]).any():
        raise ValueError("Duplicate session/symbol rows")
    fields = ["open", "high", "low", "close", "adj_close"]
    values = panel[fields].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Nonfinite or nonpositive price")
    if ((panel["high"] * 1.000001 < panel[["open", "close", "low"]].max(axis=1)) |
            (panel["low"] > panel[["open", "close", "high"]].min(axis=1) * 1.000001)).any():
        raise ValueError("Impossible OHLC bar")
    if not np.isfinite(panel["volume"]).all() or panel["volume"].le(0).any():
        raise ValueError("Missing or zero volume")
    wide = {name: panel.pivot(index="date", columns="symbol", values=name)
            .reindex(index=sessions, columns=symbols) for name in fields}
    if any(frame.isna().any().any() for frame in wide.values()):
        raise ValueError("Missing expected exchange bars; refusing stale or incomplete input")
    close = wide["adj_close"]
    opening = adjusted_open(wide["open"], wide["close"], close)
    # Unexplained huge moves in this diversified ETF research universe need review.
    if close.pct_change(fill_method=None).abs().gt(0.5).any().any():
        raise ValueError("ETF move exceeds 50%; inspect source/corporate actions")
    return close, opening


def fetch_input(policy: dict, output: Path) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    output.mkdir(parents=True, exist_ok=True)
    now = pd.Timestamp.now(tz="UTC")
    sessions, expected = session_calendar(policy["history_start"], now,
                                         policy["publication_lag_minutes"])
    provider = YFinanceProvider(require_adjusted=True)
    panel = provider.fetch(policy["universe"], sessions[0].date(), expected.date())
    close, opening = validate_panel(panel, policy["universe"], sessions, expected)
    # Data snapshot is an expiring run artifact, never copied to the public state branch.
    snapshot = output / "input.parquet"
    panel.to_parquet(snapshot, index=False)
    manifest = {
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "expected_session": str(expected.date()), "rows": len(panel),
        "input_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "source": provider.describe(),
        "price_basis": "synthetic total-return dollars; adjusted open reconstructed from daily factor",
    }
    (output / "input_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return close, opening, manifest
