#!/usr/bin/env python3
"""Run several tasks in order and commit each one that passes every gate. Nothing is ever pushed.

  run_batch.py 01 02 03 --config factory.toml               stops at the first task that fails (its files are kept)
  run_batch.py 01 02 03 --config factory.toml --unattended

Unattended, a task that fails gets one more round, from a clean tree and with the last failures as a hint. If it still
fails, its changes are saved as a patch in <state>/failed/ and undone, and the batch goes on: one stuck task can't eat
the night. Tasks this script already committed are skipped, so the same command resumes a batch.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import run_task as rt

TRAILER = "Factory-Task"  # marks the commits this script made


def committed(repo: Path, task_id: str) -> bool:
    return task_id in rt.git(repo, "log", f"--format=%(trailers:key={TRAILER},valueonly)").split()


def commit(repo: Path, task: rt.Task, author: str) -> str:
    rt.git(repo, "add", "-A")
    rt.git(repo, "commit", "-q", "-m", f"{task.title}\n\nWritten by {author}; every gate passed. Not reviewed yet.\n\n"
           f"{TRAILER}: {task.id}")
    return rt.git(repo, "rev-parse", "--short", "HEAD").strip()


def discard(cfg: rt.Config, task: rt.Task) -> Path:
    """Save the failed work as a patch and go back to the last commit. The tree was clean before the task, so
    everything undone here was written by the task."""
    rt.git(cfg.repo, "add", "-A")
    patch = cfg.state / "failed" / f"{task.id}.patch"
    patch.parent.mkdir(parents=True, exist_ok=True)
    patch.write_text(rt.git(cfg.repo, "diff", "--cached", "--binary"), encoding="utf-8")
    rt.git(cfg.repo, "reset", "-q", "--hard", "HEAD")
    return patch


def coder_view(cfg: rt.Config, row: dict) -> str:
    """The last failures without the hidden tests' full output, which the same log file keeps."""
    log = cfg.state / "logs" / f"{row['task']}-{row['run']}-a{row['attempt']}.gates.txt"
    return log.read_text(encoding="utf-8").split(rt.HIDDEN_LOG)[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run tasks in order; commit the ones that pass.")
    ap.add_argument("tasks", nargs="+")
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--model", type=Path)
    ap.add_argument("--agent")
    ap.add_argument("--unattended", action="store_true")
    a = ap.parse_args(argv)
    skipped = []
    try:
        cfg = rt.load_config(a.config, a.model)
        agent = rt.pick_agent(cfg, a.agent)
        tasks = [rt.load_task(cfg, t) for t in a.tasks]  # every file is checked before the first one runs
        rt.require_clean(cfg.repo)
        for task in tasks:
            if committed(cfg.repo, task.id):
                print(f"{task.id}: already committed")
                continue
            hint, rows = "", []
            for _ in range(2 if a.unattended else 1):
                if rows:
                    hint = f"Earlier attempts failed with:\n{coder_view(cfg, rows[-1])[:3000]}"
                    discard(cfg, task)
                rows = rt.attempt_task(cfg, cfg.repo, task, cfg.profile.attempts, agent, hint, cfg.state / "logs",
                                       cfg.state / "attempts.jsonl")
                if rows[-1]["ok"]:
                    break
            if rows[-1]["ok"]:
                print(f"{task.id}: committed {commit(cfg.repo, task, rows[-1]['model'] or agent)}")
            elif a.unattended:
                skipped.append(task.id)
                print(f"{task.id}: skipped, its changes are in {discard(cfg, task)}")
            else:
                print(f"{task.id}: failed, the batch stops here (its files are left for you to look at)")
                return 1
    except rt.ConfigError as e:
        print(f"configuration error: {e}", file=sys.stderr)
        return 2
    except rt.ModelDown as e:
        print(f"model down: {e}. Run the same command to resume.", file=sys.stderr)
        return 3
    print(f"batch done: {len(tasks) - len(skipped)} of {len(tasks)} passed"
          + (f", skipped: {', '.join(skipped)}" if skipped else ""))
    return 1 if skipped else 0


if __name__ == "__main__":
    sys.exit(main())
