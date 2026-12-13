"""Cloud CLI. Explicit initialization; no silent reset; no broker credentials."""
from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

from .cloud_data import fetch_input, load_policy
from .shadow import initialize, run_daily, write_status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "daily", "research"])
    parser.add_argument("--policy", default="config/cloud.json")
    parser.add_argument("--state-dir", type=Path, default=Path("cloud-state"))
    parser.add_argument("--output", type=Path, default=Path("cloud-output"))
    args = parser.parse_args()
    policy, policy_hash = load_policy(args.policy)
    state = args.state_dir / "shadow.sqlite3"
    if args.command == "init":
        initialize(state, policy_hash, policy["initial_nav"])
        shutil.copyfile(args.policy, args.state_dir / "policy.json")
        write_status(state, args.state_dir / "STATUS.md", policy)
        print("Initialized explicit shadow state; no money or broker connection")
        return
    if not state.is_file():
        raise ValueError("State is missing; stop and recover it, never automatically reset")
    from .readiness import inspect_account
    inspect_account(state, policy, policy_hash)
    close, opening, manifest = fetch_input(policy, args.output)
    manifest["policy_sha256"] = policy_hash
    manifest["code_revision"] = os.environ.get("GITHUB_SHA", "local-uncommitted")
    manifest["workflow_run"] = os.environ.get("GITHUB_RUN_ID", "local")
    (args.output / "input_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if args.command == "daily":
        result = run_daily(state, policy, policy_hash, close, opening, manifest)
        write_status(state, args.state_dir / "STATUS.md", policy)
        shutil.copyfile(args.state_dir / "STATUS.md", args.output / "STATUS.md")
        (args.output / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k != "latest"}))
    else:
        from .cloud_research import run_research
        summary = run_research(close, opening, policy, args.output)
        # Research is published as a report only. The SQLite account is untouched.
        (args.state_dir / "RESEARCH.md").write_text(summary, encoding="utf-8")
        shutil.copyfile(args.output / "input_manifest.json", args.state_dir / "research_manifest.json")
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        report = args.output / ("STATUS.md" if args.command == "daily" else "RESEARCH.md")
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(report.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
