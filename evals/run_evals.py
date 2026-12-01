"""Run every scenario with the keyword brain and with Claude, through the webhook app and the fake Chatwoot.

    python evals/run_evals.py                      # regex only
    python evals/run_evals.py --brains regex,claude-cli
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from cwbot.brain import get_brain
from sim.scenarios import SCENARIOS, run_scenario


async def run_all(brain_name: str):
    brain = get_brain(brain_name)
    return await asyncio.gather(*(run_scenario(sc, brain) for sc in SCENARIOS))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brains", default="regex")
    args = ap.parse_args()
    brains = args.brains.split(",")
    results = {b: asyncio.run(run_all(b)) for b in brains}

    lines = ["# Eval results", "", "| Scenario | " + " | ".join(brains) + " |", "| --- |" + " --- |" * len(brains)]
    for i, sc in enumerate(SCENARIOS):
        cells = []
        for b in brains:
            r = results[b][i]
            cells.append("pass" if r.passed else "FAIL: " + "; ".join(r.problems))
        lines.append(f"| {sc['id']} | " + " | ".join(cells) + " |")
    lines.append("| **total** | " + " | ".join(f"**{sum(r.passed for r in results[b])}/{len(SCENARIOS)}**"
                                              for b in brains) + " |")
    for b in brains:
        lines += ["", f"## Transcripts: {b}", ""]
        for r in results[b]:
            lines.append(f"**{r.id}**")
            lines.append("")
            lines += [f"- *{who}*: {text}" for who, text in r.transcript]
            lines.append("")
    report = "\n".join(lines) + "\n"
    print("\n".join(lines[: len(SCENARIOS) + 5]))
    (ROOT / "evals" / "results").mkdir(exist_ok=True)
    (ROOT / "evals" / "results" / "results.md").write_text(report)
    return 0 if all(r.passed for r in results[brains[0]]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
