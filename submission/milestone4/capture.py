"""Regenerate the Milestone 4 evidence pack from real runs.

Run from the repository root:

    .venv\\Scripts\\python.exe submission/milestone4/capture.py

Expects the portfolio panel to already exist:

    python -m marketengine --config config/portfolio.yml run
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
PY = Path(sys.executable)
CFG = ["--config", "config/portfolio.yml"]
REPORTS = ROOT / "reports" / "portfolio"
OUTPUTS = ROOT / "data" / "outputs" / "portfolio"


def capture(filename: str, args: list[str]) -> None:
    shown = " ".join(args)
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    text = "\n".join([
        f"$ {shown}",
        "",
        proc.stdout,
        proc.stderr,
        f"[exit code: {proc.returncode}]",
        "",
    ])
    (OUT / filename).write_text(text, encoding="utf-8")
    print(f"  wrote {OUT.name}/{filename}  (exit {proc.returncode})")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "figures").mkdir(exist_ok=True)
    print(f"capturing evidence into {OUT.relative_to(ROOT)} ...")

    env = "\n".join([
        "$ python -c platform, version; pip freeze",
        "",
        platform.platform(),
        f"python {sys.version}",
        "",
        "--- installed packages (frozen) ---",
        subprocess.run([str(PY), "-m", "pip", "freeze"], cwd=ROOT,
                       capture_output=True, text=True).stdout,
    ])
    (OUT / "00_environment.txt").write_text(env, encoding="utf-8")
    print("  wrote 00_environment.txt")

    capture("01_config.txt", [str(PY), "-m", "marketengine", *CFG, "config"])
    capture("02_tests.txt", [str(PY), "-m", "pytest", "-q", "--tb=line"])
    capture("03_portfolio.txt", [str(PY), "-m", "marketengine", *CFG, "portfolio"])

    src = REPORTS / "portfolio.md"
    if src.exists():
        shutil.copyfile(src, OUT / "04_portfolio.md")
        print("  wrote 04_portfolio.md")

    for name in (
        "portfolio_equity.png",
        "portfolio_exposure.png",
        "portfolio_turnover.png",
    ):
        fig = REPORTS / "figures" / name
        if fig.exists():
            shutil.copyfile(fig, OUT / "figures" / name)
            print(f"  wrote figures/{name}")

    for src_name, dest in (
        ("portfolio_summary.csv", "05_summary.csv"),
        ("portfolio_risk_audit.csv", "06_risk_audit.csv"),
        ("portfolio_exposure.csv", "07_exposure.csv"),
        ("portfolio_with_vs_without_risk.csv", "08_with_vs_without_risk.csv"),
        ("portfolio_risk_example.csv", "09_risk_example.csv"),
    ):
        src_path = OUTPUTS / src_name
        if src_path.exists():
            shutil.copyfile(src_path, OUT / dest)
            print(f"  wrote {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
