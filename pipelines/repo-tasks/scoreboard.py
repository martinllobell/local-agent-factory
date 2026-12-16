#!/usr/bin/env python3
"""How well does the model do our tasks? Reads <state>/attempts.jsonl and prints markdown.

  scoreboard.py --config factory.toml [--since YYYY-MM-DD] [--agent NAME] [--out FILE]

pass@k: share of tasks that passed every gate within their first k attempts. A pass means the gates passed, not that a
person liked the result. The interval is a 95 % Wilson interval: with few tasks it is wide. To compare two prompts or
two settings use tools/hillclimb, not two scoreboards: different tasks don't compare.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
from pathlib import Path

import run_task as rt


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    p, z2 = k / n, z * z
    mid, half = p + z2 / (2 * n), z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return max((mid - half) / (1 + z2 / n), 0.0), min((mid + half) / (1 + z2 / n), 1.0)


def render(rows: list[dict]) -> str:
    tasks: dict[str, list[dict]] = {}
    for r in rows:
        tasks.setdefault(r["task"], []).append(r)
    n = len(tasks)
    if not n:
        return "# Scoreboard\n\nNo attempts recorded yet.\n"
    gates: collections.Counter[str] = collections.Counter()
    lines, passed_on, to_pass = [], [], []
    for tid, attempts in tasks.items():
        # A task can be run again later and its attempts restart at 1 there, so they are numbered here in order.
        ok_at = next((i for i, r in enumerate(attempts, 1) if r["ok"]), None)
        used = attempts[: ok_at or len(attempts)]
        secs = sum(r["secs"] for r in used)
        failed = collections.Counter(g for r in used for g in r["failed_gates"])
        gates += failed
        passed_on.append(ok_at)
        if ok_at:
            to_pass.append(secs)
        lines.append(f"| {tid} | {len(used)} | {ok_at or 'no'} | {secs:.0f} | {', '.join(sorted(failed)) or '-'} |")
    first = sum(k == 1 for k in passed_on)
    third = sum(k is not None and k <= 3 for k in passed_on)
    low, high = wilson(first, n)
    mean = f"{sum(to_pass) / len(to_pass):.0f}s" if to_pass else "-"
    worst = ", ".join(f"{g} ({c})" for g, c in gates.most_common(4)) or "-"
    return "\n".join([
        "# Scoreboard", "",
        f"Tasks: {n} · pass@1 {first}/{n} = {first / n:.0%} (95 % interval {low:.0%} to {high:.0%}) · "
        f"pass@3 {third}/{n} = {third / n:.0%} · mean time to pass {mean}",
        f"Most common failing gates: {worst}", "",
        "| Task | Attempts | Passed on | Seconds | Failed gates |", "|---|---|---|---|---|", *lines]) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="Score the attempts recorded by run_task.py.")
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--since", default="")
    ap.add_argument("--agent")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    ledger = rt.load_config(a.config).state / "attempts.jsonl"
    rows = [json.loads(ln) for ln in ledger.read_text(encoding="utf-8").splitlines()] if ledger.exists() else []
    text = render([r for r in rows if r["at"] >= a.since and a.agent in (None, r["agent"])])
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
