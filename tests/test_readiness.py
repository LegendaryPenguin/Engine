import json
import sqlite3

import pytest

from marketengine.readiness import checkpoint, inspect_account, render
from marketengine.shadow import initialize
from tests.test_cloud import inputs, run


def test_checkpoint_records_actual_evidence_not_elapsed_time(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "shadow.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close.iloc[:-1], opening.iloc[:-1])
    run(path, policy, digest, close, opening)
    result = checkpoint(path, policy, digest, str(close.index[-1].date()),
                        [{"status": "completed", "conclusion": "success"}], "success")
    assert result["ready_for_live"] is False
    assert result["account"]["observations"] == 2
    assert result["account"]["executions"]["frozen_momentum"] == 1
    assert "NOT ENABLED" in render(result)
    assert any(g["status"] == "required" for g in result["gates"])


def test_stale_or_failed_job_is_visible(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "shadow.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close.iloc[:-1], opening.iloc[:-1])
    result = checkpoint(path, policy, digest, str(close.index[-1].date()),
                        [{"status": "completed", "conclusion": "failure"}], "failure")
    statuses = {g["name"]: g["status"] for g in result["gates"]}
    assert statuses["Latest expected session"] == "fail"
    assert statuses["Recent hosted run outcomes"] == "review"
    assert statuses["Current simulation step"] == "fail"


def test_corrupted_economics_fail_reconciliation(tmp_path):
    policy, digest, close, opening = inputs()
    path = tmp_path / "shadow.sqlite3"
    initialize(path, digest, policy["initial_nav"])
    run(path, policy, digest, close, opening)
    with sqlite3.connect(path) as db:
        row = db.execute("SELECT session,payload FROM sessions").fetchone()
        payload = json.loads(row[1])
        payload["books"]["frozen_momentum"]["nav"] += 1
        db.execute("UPDATE sessions SET payload=? WHERE session=?", (json.dumps(payload), row[0]))
    with pytest.raises(ValueError, match="NAV"):
        inspect_account(path, policy, digest)
    result = checkpoint(path, policy, digest, str(close.index[-1].date()))
    assert result["account"] is None and not result["ready_for_live"]
    assert result["gates"][0]["status"] == "fail"


def test_missing_state_reports_blocker_instead_of_reset(tmp_path):
    policy, digest, _, _ = inputs()
    path = tmp_path / "missing.sqlite3"
    result = checkpoint(path, policy, digest, "2026-12-10")
    assert result["account"] is None
    assert not path.exists()
