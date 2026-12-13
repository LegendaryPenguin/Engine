"""Evidence checkpoint; deliberately cannot authorize or enable live trading."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3

from .cloud_data import load_policy, session_calendar


def inspect_account(path: Path, policy: dict, policy_hash: str) -> dict:
    if not path.is_file():
        raise ValueError("Missing account state")
    with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        meta = dict(db.execute("SELECT key,value FROM meta"))
        sessions = [(s, json.loads(p)) for s, p in db.execute("SELECT session,payload FROM sessions ORDER BY session")]
        books = {n: json.loads(s) for n, s in db.execute("SELECT name,state FROM books")}
    if meta.get("schema_version") != "1" or meta.get("policy_hash") != policy_hash:
        raise ValueError("Policy/schema mismatch")
    names = ("frozen_momentum", "equal_weight", "spy_hold")
    if sessions and set(books) != set(names):
        raise ValueError("Incomplete book state")
    if meta["last_session"] != (sessions[-1][0] if sessions else ""):
        raise ValueError("Checkpoint does not match last observation")
    previous = {n: policy["initial_nav"] for n in names}
    peaks = {n: policy["initial_nav"] for n in names}
    pauses = {n: False for n in names}
    last_signals = {n: None for n in names}
    costs = {n: 0.0 for n in names}
    executions = {n: 0 for n in names}
    pending = {n: None for n in names}
    worst = {n: 0.0 for n in names}
    delayed = 0
    for session, event in sessions:
        if (event["session"] != session or event["policy_hash"] != policy_hash or
                set(event["books"]) != set(names)):
            raise ValueError("Observation identity mismatch")
        delayed += event["status"] == "delayed_observation"
        for name, b in event["books"].items():
            scalars = [b[k] for k in ("nav", "cash", "daily_return", "drawdown", "cost", "turnover")]
            if (not all(math.isfinite(float(v)) for v in scalars + b["values"]) or
                    len(b["values"]) != len(policy["universe"]) or min(b["values"]) < 0 or
                    b["cash"] < -1e-7 or b["cost"] < 0 or b["turnover"] < 0 or b["nav"] <= 0):
                raise ValueError("Invalid account economics")
            if not math.isclose(b["nav"], sum(b["values"]) + b["cash"], abs_tol=1e-6):
                raise ValueError("NAV does not reconcile")
            if not math.isclose(b["daily_return"], b["nav"] / previous[name] - 1, abs_tol=1e-10):
                raise ValueError("Return does not reconcile")
            peaks[name] = max(peaks[name], b["nav"])
            actual_drawdown = b["nav"] / peaks[name] - 1
            if not math.isclose(b["drawdown"], actual_drawdown, abs_tol=1e-10):
                raise ValueError("Drawdown does not reconcile with NAV history")
            if name == "frozen_momentum" and actual_drawdown <= -policy["pause_drawdown"]:
                pauses[name] = True
            if b["paused"] is not pauses[name]:
                raise ValueError("Pause latch does not reconcile with drawdown history")
            if b["executed_signal"]:
                if b["executed_signal"]["signal_session"] >= session:
                    raise ValueError("Fill uses a same-session or future signal")
                executions[name] += 1
            if b["executed_signal"] != pending[name]:
                raise ValueError("Executed allocation differs from recorded pending decision")
            if b["next_target"]:
                if pauses[name]:
                    raise ValueError("Paused book has a pending allocation")
                target = b["next_target"]
                weights = target["target"]
                if (target["signal_session"] != session or len(weights) != len(policy["universe"]) or
                        not all(math.isfinite(v) and v >= 0 for v in weights) or sum(weights) > .90000001):
                    raise ValueError("Invalid pending allocation")
                last_signals[name] = target["signal_session"]
            pending[name] = b["next_target"]
            previous[name] = b["nav"]
            costs[name] += b["cost"]
            worst[name] = min(worst[name], b["drawdown"])
    if sessions:
        for name, book in books.items():
            latest = sessions[-1][1]["books"][name]
            if (not math.isclose(sum(book["values"]) + book["cash"], latest["nav"], abs_tol=1e-6) or
                    not math.isclose(book["total_cost"], costs[name], abs_tol=1e-6) or
                    book["values"] != latest["values"] or book["pending"] != latest["next_target"] or
                    not math.isclose(book["peak"], peaks[name], abs_tol=1e-6) or
                    book["paused"] is not pauses[name] or book["last_signal"] != last_signals[name]):
                raise ValueError("Persistent account and observation ledger differ")
    return {"first_session": sessions[0][0] if sessions else None,
            "last_session": meta["last_session"] or None, "observations": len(sessions),
            "timely_observations": len(sessions) - delayed, "delayed_observations": delayed,
            "executions": executions, "costs": costs, "worst_drawdown": worst,
            "nav": previous, "paused": bool(books.get("frozen_momentum", {}).get("paused", False)),
            "total_returns": {n: v / policy["initial_nav"] - 1 for n, v in previous.items()}}


def checkpoint(path: Path, policy: dict, policy_hash: str, expected: str,
               runs: list | None = None, current_outcome: str = "unknown") -> dict:
    failures = []
    try:
        account = inspect_account(path, policy, policy_hash)
    except (ValueError, sqlite3.Error, KeyError, TypeError, ZeroDivisionError) as exc:
        account = None
        failures.append(str(exc))
    completed = [r for r in (runs or []) if r.get("status") == "completed"]
    bad_runs = [r for r in completed if r.get("conclusion") not in ("success", "skipped")]
    scheduled_daily = [r for r in completed if r.get("event") == "schedule" and
                       "17 23 * * 1-5" in r.get("displayTitle", "")]
    scheduled_successes = sum(r.get("conclusion") == "success" for r in scheduled_daily)
    scheduled_total = sum(r.get("event") == "schedule" for r in completed)
    manual_runs = sum(r.get("event") == "workflow_dispatch" for r in completed)
    gates = [
        {"name": "Account reconciliation", "status": "pass" if account else "fail", "detail": "; ".join(failures) or "Cash, holdings, costs, returns and checkpoint agree"},
        {"name": "Latest expected session", "status": "pass" if account and account["last_session"] == expected else "fail", "detail": f"Expected {expected}"},
        {"name": "Ten timely observations for first review", "status": "pass" if account and account["timely_observations"] >= 10 else "collecting", "detail": "Operational checkpoint only; not evidence of profitability"},
        {"name": "Forward observation window", "status": "pass" if account and account["timely_observations"] >= 40 else "collecting", "detail": "Planning minimum of 40 timely exchange sessions; time alone cannot approve trading"},
        {"name": "Three executed strategy allocations", "status": "pass" if account and account["executions"]["frozen_momentum"] >= 3 else "collecting", "detail": "Includes initial entry; review subsequent rebalance behavior"},
        {"name": "Missed observations", "status": "pass" if account and not account["delayed_observations"] else "review", "detail": "Retrospective catch-up is not uninterrupted forward operation"},
        {"name": "Drawdown pause", "status": "review" if not account or account["paused"] else "pass", "detail": "A pause requires review; it is not a capital guarantee"},
        {"name": "Recent hosted run outcomes", "status": "unknown" if not completed else ("review" if bad_runs else "pass"), "detail": f"{len(bad_runs)} unsuccessful among {len(completed)} completed runs in the retrieved window"},
        {"name": "Scheduled daily operation", "status": "pass" if scheduled_successes >= 10 else "collecting", "detail": f"{scheduled_successes} successful identified daily jobs among {scheduled_total} completed scheduled jobs of all modes; {manual_runs} manual runs. Older unlabeled jobs and health checks do not count toward the daily threshold"},
        {"name": "Current simulation step", "status": "fail" if current_outcome == "failure" else ("pass" if current_outcome == "success" else "not_run"), "detail": current_outcome},
        {"name": "User-approved pilot and loss budget", "status": "required", "detail": "Dollar budget, tolerable loss, horizon and jurisdiction remain unset"},
        {"name": "Broker-paper execution evidence", "status": "required", "detail": "Synthetic marks and offline order rehearsals are not broker executions"},
        {"name": "Taxable-account and crypto integration", "status": "required", "detail": "FIFO foundation exists separately; actual tax lots, corporate actions and Gemini remain unconnected"},
        {"name": "Investment advantage after costs and risk", "status": "required", "detail": "No reliable advantage established; require independent review of fresh evidence"},
        {"name": "Live deployment and explicit approval", "status": "required", "detail": "No live order adapter, capital, keys or automatic promotion enabled"},
    ]
    return {"generated_at_utc": datetime.now(timezone.utc).isoformat(), "stage": "paper_research",
            "ready_for_live": False, "expected_session": expected, "account": account,
            "gates": gates, "scheduled_daily_successes": scheduled_successes, "scheduled_completed_runs": scheduled_total,
            "manual_completed_runs": manual_runs,
            "code_revision": os.environ.get("GITHUB_SHA", "local"),
            "workflow_run": os.environ.get("GITHUB_RUN_ID", "local"), "policy_hash": policy_hash}


def render(report: dict) -> str:
    text = "# Portfolio readiness checkpoint\n\n**Real money: NOT ENABLED. No date or score automatically changes this.**\n\n"
    text += f"Generated {report['generated_at_utc']}. Expected market session: {report['expected_session']}.\n\n"
    account = report["account"]
    if account:
        text += (f"Observed **{account['observations']} sessions**, including **{account['timely_observations']} timely** and "
                 f"**{account['delayed_observations']} delayed**. Last observation: {account['last_session']}. "
                 f"Executed strategy allocations: **{account['executions']['frozen_momentum']}**.\n\n")
        text += "| Simulated book | NAV | Total return | Worst drawdown | Modeled costs |\n|---|---:|---:|---:|---:|\n"
        for name in account["nav"]:
            text += (f"| {name} | ${account['nav'][name]:,.2f} | {account['total_returns'][name]:.2%} | "
                     f"{account['worst_drawdown'][name]:.2%} | ${account['costs'][name]:,.2f} |\n")
        text += "\nReturns cover only this fictional account's observed history. Exposure differs across books; these are not risk-matched or after-tax results.\n\n"
    text += "| Check | Status | Evidence or missing work |\n|---|---|---|\n"
    for gate in report["gates"]:
        text += f"| {gate['name']} | {gate['status']} | {gate['detail']} |\n"
    text += "\n## How to use the timeline\n\nTwo weeks is a first operational review. A planning window of 8–12 weeks of forward paper operation can support discussion of a small supervised pilot only when the other checks are satisfied. It cannot establish a long-term investing edge. This is a review plan, not a promised launch date. The existing equity policy rebalances every 21 sessions, so two weeks may contain only its initial allocation.\n\n"
    text += "A small pilot would test actual execution and operational behavior with an agreed loss budget. No trading strategy, stop rule, or ML system can guarantee preservation of the deposit. This project is not an unattended real-money service.\n"
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=Path("cloud-state"))
    parser.add_argument("--policy", default="config/cloud.json")
    parser.add_argument("--output", type=Path, default=Path("cloud-output"))
    parser.add_argument("--runs-json", type=Path)
    parser.add_argument("--current-outcome", default="unknown")
    args = parser.parse_args()
    policy, digest = load_policy(args.policy)
    _, expected = session_calendar(policy["history_start"], lag_minutes=policy["publication_lag_minutes"])
    runs = json.loads(args.runs_json.read_text()) if args.runs_json and args.runs_json.exists() else None
    result = checkpoint(args.state_dir / "shadow.sqlite3", policy, digest, str(expected.date()), runs, args.current_outcome)
    args.output.mkdir(parents=True, exist_ok=True)
    # Snapshot with SQLite's backup API, then validate it as a restoration rehearsal.
    if result["account"] is not None:
        backup = args.output / "shadow-backup.sqlite3"
        with sqlite3.connect(f"{(args.state_dir / 'shadow.sqlite3').resolve().as_uri()}?mode=ro", uri=True) as source:
            with sqlite3.connect(backup) as destination:
                source.backup(destination)
        if inspect_account(backup, policy, digest) != result["account"]:
            raise ValueError("Backup restore verification failed")
        (args.output / "backup_manifest.json").write_text(json.dumps({"sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
                   "restoration_verified": True, "policy_hash": digest, "last_session": result["account"]["last_session"]}, indent=2))
    report = render(result)
    for directory in (args.state_dir, args.output):
        (directory / "READINESS.md").write_text(report, encoding="utf-8")
        (directory / "readiness.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(report)
    print(json.dumps({"ready_for_live": False, "observations": result["account"]["observations"] if result["account"] else None}))


if __name__ == "__main__":
    main()
