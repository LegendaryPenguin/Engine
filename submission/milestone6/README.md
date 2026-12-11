# EECS 692 Technical Milestone 6

[Final integrated technical report](REPORT.md) · [System demonstration](DEMO.md) · [Replay program](replay.py)

| Rubric criterion | Points | Evidence |
| --- | ---: | --- |
| System demonstration | 35 | [Offline walkthrough](DEMO.md) and reconciled fills from the [synthetic run](evidence/demo/replay_summary.json) and the [historical run](evidence/historical/replay_summary.json). |
| Technical report | 30 | [Data, architecture, strategies, implementation decisions, and results](REPORT.md). |
| Evaluation and limitations | 20 | [Benchmark metrics](evidence/historical/benchmark_metrics.csv), [cost sensitivity](evidence/historical/test_costs.csv), [paired uncertainty intervals](evidence/historical/uncertainty.csv), and [failure modes](REPORT.md#5-limitations-and-failure-modes). |
| Organization and maintainability | 15 | [Reproduction steps](#reproduce), [pinned dependencies](../../requirements.txt), the [offline runner](replay.py), and [tests](evidence/tests.txt). |

## Reproduce

Use Python 3.14 and install the [pinned requirements](../../requirements.txt) in an isolated environment. The commands assume that environment is active and the current directory is the repository root.

```text
python -m pip install -r requirements.txt
python -m submission.milestone6.replay
python -m pytest -q -rs
```

The replay itself requires no network, credentials, or pre-existing data. Each invocation prints a new output directory under `data/milestone6/`. For the historical results, run the same command with `--raw-dir` as described in the [walkthrough](DEMO.md#repeat-with-the-historical-snapshot). Raw vendor files stay in the cache. The submitted evidence includes their hashes, the effective configuration, the aggregate benchmark results, and the simulated execution outputs. An exact historical rerun requires matching the recorded snapshot.

