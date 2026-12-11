"""Transactional, forward-only total-return shadow portfolio, with no broker API.

Positions are dollar exposures in synthetic total-return units, NOT tradeable
shares. Dividends/splits enter vendor adjusted returns, cash earns zero, fills
use the next session's adjusted open and fixed proportional costs. This is an
operational research account, never evidence of real execution quality.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd


def targets(scores: np.ndarray, top_n: int, gross: float, cap: float) -> np.ndarray:
    scores = np.asarray(scores, dtype=float)
    out = np.zeros(len(scores))
    chosen = np.argsort(-scores, kind="stable")[:top_n]
    chosen = chosen[np.isfinite(scores[chosen])]
    if len(chosen):
        out[chosen] = min(gross / len(chosen), cap)
    return out


def advance(values: np.ndarray, cash: float, overnight: np.ndarray,
            intraday: np.ndarray, target: np.ndarray | None,
            cost_bps: float) -> tuple[np.ndarray, float, float, float]:
    """Mark overnight -> execute yesterday's target -> mark intraday.

    Holdings drift on non-trade sessions. Everything is computed before any
    persisted state is changed. Missing marks abort the entire transaction.
    """
    values = np.asarray(values, dtype=float)
    overnight, intraday = np.asarray(overnight), np.asarray(intraday)
    if (not np.isfinite(values).all() or (values < 0).any() or not np.isfinite(cash)
            or cash < -1e-7 or not 0 <= cost_bps <= 100):
        raise ValueError("Invalid book or cost")
    for ratio in (overnight, intraday):
        if ratio.shape != values.shape or not np.isfinite(ratio).all() or (ratio <= 0).any():
            raise ValueError("Missing or invalid marks")
    opening_values = values * overnight
    nav = float(opening_values.sum() + cash)
    cost, turnover = 0.0, 0.0
    if target is not None:
        target = np.asarray(target, dtype=float)
        if (target.shape != values.shape or not np.isfinite(target).all() or
                (target < 0).any() or target.sum() > 0.90000001):
            raise ValueError("Invalid long-only target")
        desired = nav * target
        traded = float(np.abs(desired - opening_values).sum())
        cost = traded * cost_bps / 10000
        cash = nav - float(desired.sum()) - cost
        if cash < -1e-7:
            raise ValueError("Insufficient cash for modeled costs")
        opening_values = desired
        turnover = traded / nav if nav > 0 else 0.0
    values = opening_values * intraday
    if not np.isfinite(values).all() or not np.isfinite(cash):
        raise ValueError("Nonfinite portfolio result")
    return values, float(cash), cost, turnover


def initialize(path: Path, policy_hash: str, initial_nav: float) -> None:
    if path.exists():
        raise ValueError("State already exists; refusing reset")
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript("""
          CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE books (name TEXT PRIMARY KEY, state TEXT NOT NULL);
          CREATE TABLE sessions (session TEXT PRIMARY KEY, payload TEXT NOT NULL);
        """)
        db.executemany("INSERT INTO meta VALUES (?, ?)", [
            ("schema_version", "1"), ("policy_hash", policy_hash),
            ("initial_nav", str(initial_nav)), ("last_session", ""),
        ])


def run_daily(path: Path, policy: dict, policy_hash: str, close: pd.DataFrame,
              opening: pd.DataFrame, manifest: dict) -> dict:
    if not path.exists():
        raise ValueError("Missing persistent state; explicit initialization required")
    date = str(close.index[-1].date())
    if date != manifest["expected_session"]:
        raise ValueError("Input does not end on expected completed session")
    lookback = policy["strategy"]["lookback"]
    skip = policy["strategy"]["skip"]
    if len(close) <= lookback + skip:
        raise ValueError("Insufficient signal history")
    if list(close.columns) != policy["universe"] or not opening.index.equals(close.index):
        raise ValueError("Input calendar/universe mismatch")
    with sqlite3.connect(path, timeout=30) as db:
        db.execute("BEGIN IMMEDIATE")
        meta = dict(db.execute("SELECT key,value FROM meta"))
        if meta["schema_version"] != "1" or meta["policy_hash"] != policy_hash:
            raise ValueError("Policy/state mismatch; reviewed migration required")
        last = meta["last_session"]
        if last == date:
            # Do not rewrite/recompute an already accepted decision after vendor revisions.
            return {"status": "already_processed", "session": date}
        if last and last > date:
            raise ValueError("Input predates persistent account")
        if last and pd.Timestamp(last) not in close.index:
            raise ValueError("State checkpoint missing from input")
        names = ["frozen_momentum", "equal_weight", "spy_hold"]
        books = {name: json.loads(state) for name, state in db.execute("SELECT name,state FROM books")}
        if not books:
            if last:
                raise ValueError("Corrupt state: checkpoint without books")
            for name in names:
                books[name] = {"values": [0.0] * len(close.columns), "cash": policy["initial_nav"],
                               "peak": policy["initial_nav"], "pending": None,
                               "last_signal": None, "paused": False, "total_cost": 0.0}
        if set(books) != set(names):
            raise ValueError("Incomplete persistent books")
        steps = close.index[close.index > pd.Timestamp(last)] if last else close.index[-1:]
        delayed = len(steps) > 1
        events = []
        for session in steps:
            i = close.index.get_loc(session)
            current_events = {}
            for name in names:
                b = books[name]
                previous_nav = float(sum(b["values"]) + b["cash"])
                pending = b["pending"]
                b["pending"] = None
                if last or session != steps[0]:
                    overnight = (opening.iloc[i] / close.iloc[i-1]).to_numpy()
                    intraday = (close.iloc[i] / opening.iloc[i]).to_numpy()
                    values, cash, fee, turnover = advance(
                        np.array(b["values"]), b["cash"], overnight, intraday,
                        None if pending is None else np.array(pending["target"]), policy["cost_bps"])
                    b["values"], b["cash"] = values.tolist(), cash
                else:
                    fee, turnover = 0.0, 0.0
                b["total_cost"] += fee
                nav = sum(b["values"]) + b["cash"]
                b["peak"] = max(b["peak"], nav)
                drawdown = nav / b["peak"] - 1
                if name == "frozen_momentum" and drawdown <= -policy["pause_drawdown"]:
                    b["paused"] = True
                # Never invent signals for missed scheduler days. Only today's actual
                # observation may create the next session's target.
                if session == close.index[-1] and not b["paused"]:
                    last_signal = b["last_signal"]
                    elapsed = (i - close.index.get_loc(pd.Timestamp(last_signal))) if last_signal else 10**9
                    due = last_signal is None or (name != "spy_hold" and
                                                  elapsed >= policy["strategy"]["rebalance_sessions"])
                    if due:
                        if name == "frozen_momentum":
                            scores = (close.iloc[i-skip] / close.iloc[i-skip-lookback] - 1).to_numpy()
                            target = targets(scores, policy["strategy"]["top_n"],
                                             policy["gross_exposure"], policy["max_weight"])
                        elif name == "equal_weight":
                            target = np.full(len(close.columns), policy["gross_exposure"] / len(close.columns))
                        else:
                            target = np.zeros(len(close.columns))
                            target[list(close.columns).index(policy["benchmark"])] = policy["gross_exposure"]
                        b["pending"] = {"signal_session": str(session.date()), "target": target.tolist()}
                        b["last_signal"] = str(session.date())
                current_events[name] = {
                    "nav": nav, "cash": b["cash"], "daily_return": nav / previous_nav - 1,
                    "drawdown": drawdown, "cost": fee, "turnover": turnover,
                    "paused": b["paused"], "executed_signal": pending,
                    "next_target": b["pending"], "values": b["values"],
                }
            event = {"session": str(session.date()), "status": "delayed_observation" if delayed else "observed",
                     "books": current_events, "manifest": manifest, "policy_hash": policy_hash}
            db.execute("INSERT INTO sessions VALUES (?, ?)",
                       (str(session.date()), json.dumps(event, allow_nan=False)))
            events.append(event)
        for name, state in books.items():
            db.execute("INSERT OR REPLACE INTO books VALUES (?, ?)",
                       (name, json.dumps(state, allow_nan=False)))
        db.execute("UPDATE meta SET value=? WHERE key='last_session'", (date,))
        # Account, decisions, observations and fills commit together, or not at all.
        return {"status": "processed", "session": date, "observations": len(events), "latest": events[-1]}


def write_status(path: Path, destination: Path, policy: dict) -> None:
    with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as db:
        meta = dict(db.execute("SELECT key,value FROM meta"))
        row = db.execute("SELECT payload FROM sessions ORDER BY session DESC LIMIT 1").fetchone()
        count = db.execute("SELECT count(*) FROM sessions").fetchone()[0]
    text = "# MarketEngine shadow account\n\nSynthetic research only. No broker orders or real money.\n\n"
    text += f"Policy: `{policy['policy_version']}`. Last observed session: **{meta['last_session'] or 'not started'}**. Observations: {count}.\n\n"
    if row:
        latest = json.loads(row[0])
        text += "| Book | Simulated NAV | Cash | Drawdown | State |\n|---|---:|---:|---:|---|\n"
        for name, b in latest["books"].items():
            text += f"| {name} | ${b['nav']:,.2f} | ${b['cash']:,.2f} | {b['drawdown']:.2%} | {'PAUSED — review required' if b['paused'] else 'observing'} |\n"
        text += f"\nLatest observation: `{latest['status']}`. Policy hash: `{meta['policy_hash']}`.\n"
    text += "\nDollar exposures use adjusted total-return bars. Next-open fills are idealized and charge fixed costs; cash earns no interest. Taxes, real fills, order queues and actual share/dividend accounting are not simulated. Research never changes this policy. A drawdown pause stops new strategy trades; it does not liquidate holdings or limit further losses.\n"
    destination.write_text(text, encoding="utf-8")
