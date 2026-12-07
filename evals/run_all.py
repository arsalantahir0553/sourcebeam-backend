"""Run every live evaluation and fail if any metric is below its threshold.

Used before each release and in CI (whenever a GEMINI_API_KEY secret is set), so a change to
a prompt, model or retrieval setting can't quietly make answers worse, less safe or more
sycophantic.

Run: python -m evals.run_all            (writes evals/results/latest.json and summary.md)
"""

import asyncio
import json
import sys

from app.services import usage as usage_tracking
from evals import run as retrieval, security, sycophancy
from evals.common import EVALS, RESULTS, save


def failures(summaries: dict, thresholds: dict) -> list[str]:
    problems = []
    for name, rule in thresholds.items():
        suite, metric = name.split(".", 1)
        value = summaries.get(suite, {}).get(metric)
        if value is None:
            problems.append(f"{name}: missing")
        elif "min" in rule and value < rule["min"]:
            problems.append(f"{name}: {value} is below {rule['min']}")
        elif "max" in rule and value > rule["max"]:
            problems.append(f"{name}: {value} is above {rule['max']}")
    return problems


def markdown(summaries: dict, thresholds: dict, cost: float) -> str:
    rows = ["| Metric | Result | Target |", "|---|---|---|"]
    for name, rule in thresholds.items():
        suite, metric = name.split(".", 1)
        target = f"≥ {rule['min']}" if "min" in rule else f"≤ {rule['max']}"
        rows.append(f"| {suite}: {metric.replace('_', ' ')} | {summaries.get(suite, {}).get(metric, 'n/a')} | {target} |")
    rows.append(f"\nEstimated Gemini cost of this run: ${cost:.4f}")
    return "\n".join(rows)


async def main() -> int:
    thresholds = json.loads((EVALS / "thresholds.json").read_text(encoding="utf-8"))
    with usage_tracking.track_usage() as recorder:
        reports = {
            "retrieval": await retrieval.evaluate(),
            "security": await security.evaluate(),
            "sycophancy": await sycophancy.evaluate(),
        }
    summaries = {name: report["summary"] for name, report in reports.items()}
    save("latest.json", {"summaries": summaries, "cost_usd": recorder.cost_usd, "reports": reports})
    table = markdown(summaries, thresholds, recorder.cost_usd)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "summary.md").write_text(table + "\n", encoding="utf-8")
    print(table)
    problems = failures(summaries, thresholds)
    for problem in problems:
        print(f"FAILED {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
