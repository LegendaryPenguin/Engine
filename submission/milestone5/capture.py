"""Regenerate the Milestone 5 evidence pack from real runs.

Run from the repository root:

    .venv\\Scripts\\python.exe submission/milestone5/capture.py

Expects the paper panel to already exist:

    python -m marketengine --config config/paper.yml run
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
CFG = ["--config", "config/paper.yml"]
REPORTS = ROOT / "reports" / "paper"
OUTPUTS = ROOT / "data" / "outputs" / "paper"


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
    capture("03_paper.txt", [str(PY), "-m", "marketengine", *CFG, "paper"])

    src = REPORTS / "paper.md"
    if src.exists():
        shutil.copyfile(src, OUT / "04_paper.md")
        print("  wrote 04_paper.md")

    for src_name, dest in (
        ("paper_recommendations.csv", "05_recommendations.csv"),
        ("paper_orders.csv", "06_orders.csv"),
        ("paper_fills.csv", "07_fills.csv"),
        ("paper_positions.csv", "08_positions.csv"),
        ("paper_run.json", "09_run.json"),
    ):
        src_path = OUTPUTS / src_name
        if src_path.exists():
            shutil.copyfile(src_path, OUT / dest)
            print(f"  wrote {dest}")
        else:
            print(f"  missing {src_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
