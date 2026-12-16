#!/usr/bin/env python3
"""Hill-climb the factory: try one change to a prompt, role or tool, measure it, keep it only if it really helped.

  hillclimb.py split    --config C                                   draw the train and test cases, once
  hillclimb.py run      --config C --variant NAME                    run every case, `reps` times (resumes if cut)
  hillclimb.py noise    --config C --baseline A --control B          what gain could this setup even show?
  hillclimb.py failures --config C --variant NAME                    the train failures to read before the next change
  hillclimb.py decide   --config C --baseline A --control B --candidate V --change "one sentence"
  hillclimb.py ledger   --config C                                   every decision so far, as TSV

The control is a second run of the unchanged baseline. A change is accepted only if, on pass@1:
  - its gain on the train cases is larger than the run-to-run noise, and
  - the test cases, which nobody reads while looking for changes, don't get worse.
See docs/hill-climbing.md. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

Results = dict[str, list[int]]  # case -> one 0 or 1 per repetition: did the first attempt pass?


class Problem(Exception):
    """The comparison can't be made, or a run can't go on."""


# ---------------------------------------------------------------- the arithmetic

def rate(results: Results, cases: list[str]) -> float:
    """pass@1: the mean over cases of each case's share of passed repetitions."""
    return sum(sum(results[c]) / len(results[c]) for c in cases) / len(cases)


def rate_variance(results: Results, cases: list[str]) -> float:
    """Variance of `rate` if the same cases were run again. Each case's pass chance is estimated with half a pass and
    half a fail added, so a case that always did the same still counts as uncertain: three passes in a row don't
    prove it always passes, and the noise is never zero."""
    total = 0.0
    for c in cases:
        n = len(results[c])
        p = (sum(results[c]) + 0.5) / (n + 1)
        total += p * (1 - p) / n
    return total / len(cases) ** 2


def noise_floor(a: Results, b: Results, control_gain: float, cases: list[str], z: float) -> float:
    """The gain two identical variants could show by luck: z standard errors of the difference, or what the unchanged
    control really showed, whichever is larger."""
    return max(z * math.sqrt(rate_variance(a, cases) + rate_variance(b, cases)), abs(control_gain))


@dataclass
class Decision:
    verdict: str  # ACCEPT or REJECT
    reason: str
    train_baseline: float
    train_candidate: float
    train_gain: float
    noise: float
    control_gain: float
    test_baseline: float
    test_candidate: float
    test_gain: float


def decide(baseline: Results, control: Results, candidate: Results, train: list[str], test: list[str],
           z: float = 1.96) -> Decision:
    control_gain = rate(control, train) - rate(baseline, train)
    gain = rate(candidate, train) - rate(baseline, train)
    test_gain = rate(candidate, test) - rate(baseline, test)
    noise = noise_floor(baseline, candidate, control_gain, train, z)
    if gain <= noise:
        verdict, reason = "REJECT", "the train gain is inside the run-to-run noise"
    elif test_gain < -1e-9:
        verdict, reason = "REJECT", "the held-out cases got worse"
    else:
        verdict, reason = "ACCEPT", "the train gain beats the noise and the held-out cases didn't get worse"
    return Decision(verdict, reason, rate(baseline, train), rate(candidate, train), gain, noise, control_gain,
                    rate(baseline, test), rate(candidate, test), test_gain)


def check_comparable(variants: dict[str, Results], train: list[str], test: list[str], reps: int, min_cases: int) -> None:
    """Refuse a comparison whose numbers would not mean anything."""
    if set(train) & set(test):
        raise Problem("a case is in both splits")
    for name, cases in (("train", train), ("test", test)):
        if len(cases) < min_cases:
            raise Problem(f"{len(cases)} {name} case(s), at least {min_cases} needed (min_cases)")
    for variant, results in variants.items():
        short = [c for c in train + test if len(results.get(c, [])) != reps]
        if short:
            raise Problem(f"{variant}: {len(short)} case(s) without exactly {reps} repetitions ({', '.join(short[:5])}); "
                          "finish the run")


def draw_split(cases: list[dict], test_fraction: float, seed: int) -> dict[str, list[str]]:
    """A random split, drawn inside each group so both sides have the same mix."""
    groups: dict[str, list[str]] = {}
    for c in cases:
        groups.setdefault(c.get("group", ""), []).append(c["id"])
    if len({c["id"] for c in cases}) != len(cases):
        raise Problem("two cases have the same id")
    rng, train, test = random.Random(seed), [], []
    for group in sorted(groups):
        ids = sorted(groups[group])
        rng.shuffle(ids)
        k = round(len(ids) * test_fraction)
        test += ids[:k]
        train += ids[k:]
    return {"train": sorted(train), "test": sorted(test)}


# ---------------------------------------------------------------- files

@dataclass
class Setup:
    folder: Path
    cases: Path
    split: Path
    runs: Path
    ledger: Path
    reps: int
    test_fraction: float
    seed: int
    z: float
    min_cases: int
    runner: list[str]
    levers: list[Path]
    harness: list[Path]


def load_setup(path: Path) -> Setup:
    path = path.resolve()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))

        def where(v: str) -> Path:
            return (path.parent / v).resolve()

        s = Setup(path.parent, where(raw["cases"]), where(raw["split"]), where(raw["runs"]), where(raw["ledger"]),
                  int(raw.get("reps", 3)), float(raw.get("test_fraction", 0.5)), int(raw.get("seed", 1)),
                  float(raw.get("z", 1.96)), int(raw.get("min_cases", 8)), list(raw["runner"]),
                  [where(v) for v in raw["levers"]], [where(v) for v in raw["harness"]] + [path, Path(__file__).resolve()])
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Problem(f"{path}: {e}") from e
    except KeyError as e:
        raise Problem(f"{path}: missing {e}") from e
    if s.reps < 2:
        raise Problem("reps must be at least 2: one run per case says nothing about the noise")
    return s


def fingerprint(entries: list[Path], root: Path) -> dict[str, str]:
    """Hash of every file in these files and folders."""
    out = {}
    for entry in entries:
        if not entry.exists():
            raise Problem(f"{entry} doesn't exist")
        files = [entry] if entry.is_file() else sorted(f for f in entry.rglob("*") if f.is_file())
        for f in files:
            if "__pycache__" not in f.parts:
                out[os.path.relpath(f, root)] = hashlib.sha256(f.read_bytes()).hexdigest()[:16]
    return out


def read_json(path: Path) -> dict | list:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise Problem(f"{path}: {e}") from e


def read_rows(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln] if path.exists() else []


def append_row(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_split(s: Setup) -> tuple[list[str], list[str]]:
    if not s.split.exists():
        raise Problem("no split yet: run the split command first")
    split = read_json(s.split)
    return split["train"], split["test"]


def load_results(s: Setup, variant: str) -> Results:
    out: Results = {}
    for r in read_rows(s.runs / variant / "results.jsonl"):
        out.setdefault(r["case"], []).append(int(r["pass_at_1"]))
    if not out:
        raise Problem(f"{variant}: no results in {s.runs / variant}")
    return out


# ---------------------------------------------------------------- commands

def cmd_split(s: Setup, _: argparse.Namespace) -> None:
    if s.split.exists():
        raise Problem(f"{s.split} exists. The split is drawn once: changing it makes every earlier result incomparable")
    split = draw_split(read_json(s.cases), s.test_fraction, s.seed)
    s.split.write_text(json.dumps({"seed": s.seed, **split}, indent=1) + "\n", encoding="utf-8")
    print(f"{len(split['train'])} train and {len(split['test'])} test cases in {s.split}")


def cmd_run(s: Setup, a: argparse.Namespace) -> None:
    if not a.variant.replace("-", "").replace("_", "").isalnum():
        raise Problem("a variant name has only letters, digits, hyphens and underscores")
    folder = s.runs / a.variant
    state = {"levers": fingerprint(s.levers, s.folder), "harness": fingerprint(s.harness, s.folder)}
    meta = folder / "meta.json"
    if meta.exists():
        before = read_json(meta)
        if {k: before[k] for k in state} != state:
            raise Problem(f"{a.variant} was started with other files: give the new version another name")
    else:
        folder.mkdir(parents=True, exist_ok=True)
        meta.write_text(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), **state}, indent=1) + "\n",
                        encoding="utf-8")
        for lever in s.levers:  # a copy of what was measured, to go back to it
            target = folder / "levers" / lever.name
            if lever.is_dir():
                shutil.copytree(lever, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(lever, target)
    load_split(s)  # refuse to measure before the split is fixed
    cases = read_json(s.cases)
    results = folder / "results.jsonl"
    done = {(r["case"], r["rep"]) for r in read_rows(results)}
    todo = [(rep, c) for rep in range(1, s.reps + 1) for c in cases if (c["id"], rep) not in done]
    print(f"{a.variant}: {len(cases)} cases x {s.reps} repetitions, {len(todo)} runs to go", flush=True)
    for i, (rep, case) in enumerate(todo, 1):
        logs = folder / "logs" / f"{case['id']}-rep{rep}"
        out = logs / "result.json"
        out.unlink(missing_ok=True)
        logs.mkdir(parents=True, exist_ok=True)
        values = {"{case}": case["id"], "{base}": case.get("base", "HEAD"), "{out}": str(out), "{logs}": str(logs)}
        argv = [values.get(part, part) for part in s.runner]
        with open(logs / "runner.txt", "w", encoding="utf-8") as log:
            rc = subprocess.run(argv, cwd=s.folder, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT).returncode
        if rc not in (0, 1) or not out.exists():
            # Not a result: a configuration error or a model that is down must not be scored as a failed case.
            raise Problem(f"case {case['id']} repetition {rep} gave no result (exit {rc}); see {logs / 'runner.txt'}. "
                          "Run the same command again to resume")
        result = read_json(out)
        append_row(results, {"case": case["id"], "rep": rep, "pass_at_1": bool(result["pass_at_1"]),
                             "model": result.get("model"), "secs": round(sum(x["secs"] for x in result["attempts"]), 1)})
        print(f"  {i}/{len(todo)} {case['id']} rep {rep}: {'pass' if result['pass_at_1'] else 'fail'}", flush=True)


def cmd_noise(s: Setup, a: argparse.Namespace) -> None:
    train, test = load_split(s)
    base, control = load_results(s, a.baseline), load_results(s, a.control)
    check_comparable({a.baseline: base, a.control: control}, train, test, s.reps, s.min_cases)
    control_gain = rate(control, train) - rate(base, train)
    noise = noise_floor(base, control, control_gain, train, s.z)
    headroom = 1 - rate(base, train)
    print(f"train pass@1 {rate(base, train):.1%}; the unchanged control moved it by {control_gain:+.1%}")
    print(f"a change must gain more than about {noise:.1%} to be accepted; there is {headroom:.1%} left to gain")
    if headroom <= noise:
        print("This setup can't show an improvement in pass@1: use harder cases, more cases or more repetitions.")


def cmd_failures(s: Setup, a: argparse.Namespace) -> None:
    train, _ = load_split(s)
    results = load_results(s, a.variant)
    for c in sorted((c for c in train if c in results and not all(results[c])), key=lambda c: rate(results, [c])):
        print(f"{c}\t{sum(results[c])}/{len(results[c])} passed\t{s.runs / a.variant / 'logs' / c}-rep*")


def cmd_decide(s: Setup, a: argparse.Namespace) -> int:
    names = {"baseline": a.baseline, "control": a.control, "candidate": a.candidate}
    if len(set(names.values())) != 3:
        raise Problem("baseline, control and candidate must be three different runs")
    train, test = load_split(s)
    results = {n: load_results(s, n) for n in names.values()}
    check_comparable(results, train, test, s.reps, s.min_cases)
    meta = {role: read_json(s.runs / n / "meta.json") for role, n in names.items()}
    if not meta["baseline"]["harness"] == meta["control"]["harness"] == meta["candidate"]["harness"]:
        raise Problem("the cases, gates, model profile or this tool changed between the runs: measure the baseline again")
    if meta["control"]["levers"] != meta["baseline"]["levers"]:
        raise Problem("the control must be an unchanged copy of the baseline")
    old, new = meta["baseline"]["levers"], meta["candidate"]["levers"]
    changed = sorted(f for f in old.keys() | new.keys() if old.get(f) != new.get(f))
    if not changed:
        raise Problem("the candidate changes nothing")
    d = decide(results[a.baseline], results[a.control], results[a.candidate], train, test, s.z)
    looks = sum(r["split"] == fingerprint([s.split], s.folder) for r in read_rows(s.ledger)) + 1
    append_row(s.ledger, {"at": datetime.now().isoformat(timespec="seconds"), "change": a.change, **names,
                          "changed_files": changed, "train_cases": len(train), "test_cases": len(test), "reps": s.reps,
                          "split": fingerprint([s.split], s.folder), "test_looks": looks,
                          **{k: round(v, 4) if isinstance(v, float) else v for k, v in asdict(d).items()}})
    print(f"{d.verdict}: {d.reason}")
    print(f"  train pass@1 {d.train_baseline:.1%} -> {d.train_candidate:.1%} ({d.train_gain:+.1%}, noise {d.noise:.1%})")
    print(f"  test  pass@1 {d.test_baseline:.1%} -> {d.test_candidate:.1%} ({d.test_gain:+.1%})")
    print(f"  changed: {', '.join(changed)}")
    print(f"  decisions taken on these test cases so far: {looks}")
    return 0 if d.verdict == "ACCEPT" else 1


COLUMNS = ["at", "verdict", "change", "candidate", "baseline", "train_baseline", "train_candidate", "train_gain", "noise",
           "test_gain", "reps", "test_looks", "reason"]


def cmd_ledger(s: Setup, _: argparse.Namespace) -> None:
    print("\t".join(COLUMNS))
    for r in read_rows(s.ledger):
        print("\t".join(" ".join(str(r.get(c, "")).split()) for c in COLUMNS))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Accept a change to the factory only when it measurably helps.")
    sub = ap.add_subparsers(dest="command", required=True)
    commands = {"split": (cmd_split, []), "run": (cmd_run, ["variant"]), "noise": (cmd_noise, ["baseline", "control"]),
                "failures": (cmd_failures, ["variant"]),
                "decide": (cmd_decide, ["baseline", "control", "candidate", "change"]), "ledger": (cmd_ledger, [])}
    for name, (_, options) in commands.items():
        p = sub.add_parser(name)
        for option in ["config", *options]:
            p.add_argument(f"--{option}", required=True, type=Path if option == "config" else str)
    a = ap.parse_args(argv)
    try:
        return commands[a.command][0](load_setup(a.config), a) or 0
    except Problem as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
