#!/usr/bin/env python3
"""Run one task file against a repository: a model edits the listed files, code runs the gates.

  run_task.py 01 --config factory.toml [--attempts 3] [--hint TEXT] [--agent NAME] [--model PROFILE]
  run_task.py 01 --config factory.toml --eval --base REF --out row.json     (measure; never touches the repository)

Before anything, the model is called once with the profile's thinking level. Then, per attempt:
  1. The agent gets the prompt template, the repository's context files, the task, and the failures of the attempt
     before it.
  2. Every change outside the task's "Files" list is reverted.
  3. The gates of the task's scope run, then its hidden tests, copied into the repository only for that moment.
An attempt that changed nothing fails, whatever the gates say. The result is left uncommitted (run_batch.py commits).

Exit codes: 0 passed, 1 failed, 2 wrong usage or configuration, 3 the model server is down (that attempt isn't counted).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from model_profile import PROVIDER, ConfigError, ModelDown, Profile, load_profile, probe, write_pi_config

PIPELINE = Path(__file__).resolve().parent
TAIL = 40  # lines of a failing gate that the log and the coder get
HIDDEN_LOG = "\n--- hidden tests, full output (never shown to the coder) ---\n"
FILE_TOOLS = "read,write,edit,grep,find,ls"  # no shell on purpose

# Pi with file tools only, plus the `check` tool. A configuration can replace it or add others under [agents].
PI_AGENT = ["pi", "-p", "--provider", PROVIDER, "--model", "{model}", "--thinking", "{thinking}", "--tools", "{tools}",
            "--no-session", "--no-context-files", "--no-extensions", "-e", "{pipeline}/pi/path-guard.ts",
            "-e", "{pipeline}/pi/check-tool.ts", "--offline", "{skills}", "{prompt}"]


def inside(path: str, entry: str) -> bool:
    """`entry` is a file, or a folder when it ends in "/"."""
    return path == entry or (entry.endswith("/") and path.startswith(entry))


@dataclass
class Agent:
    command: list[str]
    uses_model: bool


@dataclass
class Config:
    path: Path
    repo: Path
    tasks: Path
    hidden: Path
    state: Path
    prompt: Path
    profile: Profile
    context: list[str]
    allow: list[str]
    deny: list[str]
    agent: str
    agents: dict[str, Agent]
    gate_timeout: int
    setup: str
    gates: dict[str, dict[str, str]]
    check: dict[str, list[str]]
    hidden_dest: str
    hidden_command: str
    hidden_show: str
    skills: dict[str, Path]


def load_config(path: Path, model: Path | None = None) -> Config:
    path = path.resolve()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"{path}: {e}") from e

    def where(value: str) -> Path:
        return (path.parent / Path(value).expanduser()).resolve()

    try:
        paths, run, hidden = raw["paths"], raw.get("run", {}), raw.get("hidden_tests", {})
        agents = {"pi": Agent(PI_AGENT, True)}
        for name, a in raw.get("agents", {}).items():
            agents[name] = Agent(list(a["command"]), bool(a.get("uses_model", True)))
        gates = {scope: dict(g) for scope, g in raw["gates"].items()}
        cfg = Config(
            path=path, repo=where(paths["repo"]), tasks=where(paths["tasks"]), hidden=where(paths.get("hidden", "hidden")),
            state=where(paths.get("state", "state")),
            prompt=where(paths["prompt"]) if "prompt" in paths else PIPELINE / "prompts" / "coder.md",
            profile=load_profile(model.resolve() if model else where(paths["model"])),
            context=list(raw.get("prompt", {}).get("context", [])),
            allow=list(raw["files"]["allow"]), deny=list(raw["files"].get("deny", [])),
            agent=run.get("agent", "pi"), agents=agents,
            gate_timeout=int(run.get("gate_timeout_s", 600)), setup=run.get("setup", ""), gates=gates,
            # The coder can run every gate of its scope unless the configuration says otherwise ([] turns it off).
            check={scope: list(raw.get("check", {}).get(scope, g)) for scope, g in gates.items()},
            hidden_dest=hidden.get("copy_to", ""), hidden_command=hidden.get("command", ""),
            hidden_show=hidden.get("show", ""), skills={k: where(v) for k, v in raw.get("skills", {}).items()},
        )
    except KeyError as e:
        raise ConfigError(f"{path}: missing {e}") from e
    for name, folder in (("tasks", cfg.tasks), ("hidden", cfg.hidden), ("state", cfg.state)):
        if folder.is_relative_to(cfg.repo):
            raise ConfigError(f"paths.{name} must be outside the repository: the model can read everything inside it")
    if cfg.hidden_dest and (not cfg.hidden_command or Path(cfg.hidden_dest).is_absolute()
                            or ".." in Path(cfg.hidden_dest).parts or Path(cfg.hidden_dest) == Path(".")):
        raise ConfigError("hidden_tests needs a command, and copy_to must be a folder inside the repository")
    unknown_scopes = sorted(set(raw.get("check", {})) - set(gates))
    if unknown_scopes:
        raise ConfigError(f"[check] names unknown scopes: {', '.join(unknown_scopes)}")
    for scope, names in cfg.check.items():
        unknown = [n for n in names if n not in gates[scope]]
        if unknown:
            raise ConfigError(f"check.{scope} names unknown gates: {', '.join(unknown)}")
    return cfg


def pick_agent(cfg: Config, name: str | None) -> str:
    name = name or cfg.agent
    if name not in cfg.agents:
        raise ConfigError(f"unknown agent {name!r}; there are: {', '.join(cfg.agents)}")
    return name


@dataclass
class Task:
    id: str
    path: Path
    title: str
    text: str
    scope: str
    files: list[str]
    skills: list[Path]


def load_task(cfg: Config, task_id: str) -> Task:
    found = sorted(cfg.tasks.glob(f"{task_id}-*.md"))
    if len(found) != 1:
        raise ConfigError(f"expected one task file {cfg.tasks}/{task_id}-*.md, found {len(found)}")
    name, text = found[0].name, found[0].read_text(encoding="utf-8")
    title = re.search(r"^# (.+)$", text, re.M)
    scope = re.search(r"^Gates:\s*(\S+)", text, re.M)
    section = re.search(r"^## Files\b.*?\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    files = re.findall(r"`([^`\n]+)`", section.group(1)) if section else []
    if not scope or scope.group(1) not in cfg.gates:
        raise ConfigError(f"{name}: needs a line 'Gates: <scope>' with one of: {', '.join(cfg.gates)}")
    if not files:
        raise ConfigError(f"{name}: '## Files' must list at least one path in backticks")
    for f in files:
        if f.startswith("/") or ".." in Path(f).parts:
            raise ConfigError(f"{name}: {f} is not a path inside the repository")
        if not any(inside(f, a) for a in cfg.allow) or any(inside(f, d) for d in cfg.deny):
            raise ConfigError(f"{name}: {f} is not allowed by [files] in {cfg.path.name}")
    skills = re.search(r"^Skills:\s*(.+)$", text, re.M)
    names = [s.strip() for s in skills.group(1).split(",")] if skills else []
    unknown = [s for s in names if s not in cfg.skills]
    if unknown:
        raise ConfigError(f"{name}: skills missing from [skills]: {', '.join(unknown)}")
    return Task(task_id, found[0], title.group(1).strip() if title else found[0].stem, text, scope.group(1), files,
                [cfg.skills[s] for s in names])


# ---------------------------------------------------------------- processes and git

def execute(cmd: list[str] | str, cwd: Path, timeout: int, env: dict[str, str] | None = None) -> tuple[int, str]:
    """Run a command (a string goes through bash) and kill whatever it left running. 124 means it timed out."""
    argv = ["bash", "-c", cmd] if isinstance(cmd, str) else cmd
    with tempfile.TemporaryFile() as log:  # a file, not a pipe: a process left behind can't keep us waiting
        try:
            p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            return 127, f"could not run {argv[0]}: {e}"
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            rc = 124
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
        log.seek(0)
        out = log.read().decode(errors="replace")
    return rc, out + (f"\n[timeout after {timeout} s]" if rc == 124 else "")


def git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=repo, text=True, capture_output=True)
    if p.returncode:
        raise ConfigError(f"git {' '.join(args)} failed in {repo}: {p.stderr.strip()}")
    return p.stdout


def changed_files(repo: Path) -> list[str]:
    out = git(repo, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
    return [entry[3:] for entry in out.split("\0") if len(entry) > 3]


def revert_outside(repo: Path, base: str, allowed: list[str]) -> list[str]:
    """Undo every change outside the task's files. If the agent committed, the commits are undone first (the files
    stay): committing a change doesn't get it past this check."""
    if git(repo, "rev-parse", "HEAD").strip() != base:
        git(repo, "reset", "-q", "--mixed", base)
    reverted = []
    for f in changed_files(repo):
        if any(inside(f, a) for a in allowed):
            continue
        tracked = subprocess.run(["git", "cat-file", "-e", f"{base}:{f}"], cwd=repo, capture_output=True)
        if tracked.returncode == 0:
            git(repo, "checkout", "-q", base, "--", f)
        else:
            git(repo, "reset", "-q", "--", f)
            p = repo / f
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink(missing_ok=True)
        reverted.append(f)
    return reverted


def require_clean(repo: Path) -> None:
    if not (repo / ".git").exists():
        raise ConfigError(f"{repo} is not the root of a git repository")
    if changed_files(repo):
        raise ConfigError(f"{repo} has uncommitted changes. This pipeline reverts and deletes files: commit or stash "
                          "them, or use a clone that nobody else edits")


# ---------------------------------------------------------------- gates

def gate_tail(out: str) -> str:
    return "\n".join([ln for ln in out.splitlines() if ln.strip()][-TAIL:])


def run_gates(cfg: Config, repo: Path, scope: str, only: list[str] | None = None) -> tuple[list[str], str]:
    """(names of the gates that failed, a PASS/FAIL report)."""
    failed, report = [], []
    for name, command in cfg.gates[scope].items():
        if only is not None and name not in only:
            continue
        rc, out = execute(command, repo, cfg.gate_timeout)
        report.append(f"PASS {name}" if rc == 0 else f"FAIL {name}\n{gate_tail(out)}")
        if rc:
            failed.append(name)
    return failed, "\n".join(report) + "\n"


def run_hidden(cfg: Config, repo: Path, task: Task) -> tuple[bool, str, str]:
    """(passed, what the coder sees, full output for the log). The tests are in the repository only while they run."""
    source = cfg.hidden / task.id
    if not cfg.hidden_dest or not source.is_dir():
        return True, "", ""
    dest = repo / cfg.hidden_dest
    if dest.exists():
        raise ConfigError(f"{dest} already exists: hidden_tests.copy_to must be a folder the repository doesn't have")
    try:
        shutil.copytree(source, dest, ignore=shutil.ignore_patterns("__pycache__"))
        rc, out = execute(cfg.hidden_command, repo, cfg.gate_timeout)
    finally:
        shutil.rmtree(dest, ignore_errors=True)
    if rc == 0:
        return True, "PASS hidden-tests\n", out
    shown = [ln for ln in out.splitlines() if re.search(cfg.hidden_show, ln)][:TAIL] if cfg.hidden_show else []
    text = ("FAIL hidden-tests\nThe visible gates are not the whole task: read its acceptance section again and make the "
            "behavior right for every valid input. Don't special-case the visible tests.\n")
    return False, text + "".join(f"{ln}\n" for ln in shown), out


# ---------------------------------------------------------------- the agent

def build_prompt(cfg: Config, repo: Path, task: Task, feedback: str) -> str:
    context = "".join(f"--- {name} ---\n{(repo / name).read_text(encoding='utf-8')}\n\n"
                      for name in cfg.context if (repo / name).is_file())
    values = {
        "minutes": str(max(cfg.profile.time_limit_s // 60, 1)), "context": context, "task_name": task.path.name,
        "task": task.text,
        "feedback": ("\n--- FAILURES OF THE PREVIOUS ATTEMPT (fix these; that attempt's code is still in the files) ---\n"
                     + feedback) if feedback else "",
    }
    template = cfg.prompt.read_text(encoding="utf-8")
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m.group(1), m.group(0)), template)


def agent_argv(cfg: Config, agent: str, repo: Path, task: Task, prompt: str) -> list[str]:
    tools = FILE_TOOLS + (",check" if cfg.check[task.scope] else "")
    values = {"{task_id}": task.id, "{repo}": str(repo), "{config_dir}": str(cfg.path.parent), "{pipeline}": str(PIPELINE),
              "{model}": cfg.profile.model, "{thinking}": cfg.profile.thinking, "{tools}": tools}
    argv: list[str] = []
    for part in cfg.agents[agent].command:
        if part == "{skills}":
            argv += [x for s in task.skills for x in ("--skill", str(s))]
        elif part == "{prompt}":
            argv.append(prompt)
        else:
            for key, value in values.items():
                part = part.replace(key, value)
            argv.append(part)
    return argv


def agent_env(cfg: Config, agent: str, repo: Path, task: Task, run_id: str) -> dict[str, str]:
    env = dict(os.environ, FACTORY_WRITE_ALLOW=json.dumps(task.files), FACTORY_RUN_ID=run_id,
               FACTORY_READ_ROOTS=json.dumps([str(s) for s in task.skills]), PI_SKIP_VERSION_CHECK="1")
    if cfg.agents[agent].uses_model:
        env["PI_CODING_AGENT_DIR"] = str(write_pi_config(cfg.profile, cfg.state / "pi-config"))
    # An inherited value would give the coder another task's check.
    env.pop("FACTORY_CHECK_ARGV", None)
    if cfg.check[task.scope]:
        env["FACTORY_CHECK_ARGV"] = json.dumps([
            sys.executable, str(Path(__file__).resolve()), task.id, "--config", str(cfg.path),
            "--model", str(cfg.profile.path), "--repo", str(repo), "--check"])
    return env


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def attempt_task(cfg: Config, repo: Path, task: Task, attempts: int, agent: str, hint: str, logs: Path,
                 ledger: Path | None) -> list[dict]:
    """Run up to `attempts` attempts and return one row per attempt; the last one passed or the budget ran out."""
    require_clean(repo)
    uses_model = cfg.agents[agent].uses_model
    if uses_model:
        probe(cfg.profile)
    base, run_id, rows, feedback = git(repo, "rev-parse", "HEAD").strip(), uuid.uuid4().hex[:12], [], hint
    logs.mkdir(parents=True, exist_ok=True)
    for k in range(1, attempts + 1):
        t0 = time.monotonic()
        rc, out = execute(agent_argv(cfg, agent, repo, task, build_prompt(cfg, repo, task, feedback)), repo,
                          cfg.profile.time_limit_s, agent_env(cfg, agent, repo, task, run_id))
        (logs / f"{task.id}-{run_id}-a{k}.agent.txt").write_text(out, encoding="utf-8")
        if rc == 127 and out.startswith("could not run"):
            raise ConfigError(f"agent {agent!r}: {out}")
        reverted = revert_outside(repo, base, task.files)
        changed = changed_files(repo)
        if not changed and uses_model:
            probe(cfg.profile)  # nothing written: an outage must not count as the model failing the task
        failed, report = run_gates(cfg, repo, task.scope)
        hidden_ok, hidden_report, hidden_out = run_hidden(cfg, repo, task)
        report += hidden_report
        if not hidden_ok:
            failed.append("hidden-tests")
        if not changed:
            # Gates that pass on an untouched tree prove nothing.
            failed.insert(0, "no-changes")
            report = "FAIL no-changes: none of the task's files were written\n" + report
        if reverted:
            report = f"REVERTED (outside the task's files): {', '.join(reverted)}\n" + report
        (logs / f"{task.id}-{run_id}-a{k}.gates.txt").write_text(
            report + ("" if hidden_ok else HIDDEN_LOG + hidden_out), encoding="utf-8")
        row = {"at": now(), "run": run_id, "task": task.id, "agent": agent,
               "model": cfg.profile.model if uses_model else None, "attempt": k, "ok": not failed,
               "secs": round(time.monotonic() - t0, 1), "failed_gates": failed, "timed_out": rc == 124,
               "agent_exit": rc, "changed": changed, "reverted": reverted}
        rows.append(row)
        if ledger:
            append_jsonl(ledger, row)
        print(f"[{task.id}] attempt {k}: {'FAIL' if failed else 'PASS'} in {row['secs']:.0f}s\n{report}", flush=True)
        if not failed:
            break
        feedback = report
        if rc == 124:
            feedback = (f"The previous attempt hit the {cfg.profile.time_limit_s // 60}-minute limit before finishing. "
                        "Write the files right away from the task's interface.\n" + feedback)
    return rows


def evaluate(cfg: Config, task: Task, ref: str, attempts: int, agent: str, logs: Path) -> dict:
    """Measure one run on a throwaway copy of `ref`. The copy has that tree as its only commit: the repository's later
    history, where the finished task may be, is not there to be found."""
    with tempfile.TemporaryDirectory(prefix="repo-tasks-") as tmp:
        repo = Path(tmp).resolve() / "repo"
        repo.mkdir()
        archive = subprocess.run(["git", "archive", "--format=tar", ref], cwd=cfg.repo, capture_output=True)
        if archive.returncode:
            raise ConfigError(f"git archive {ref} failed: {archive.stderr.decode(errors='replace').strip()}")
        subprocess.run(["tar", "-x", "-C", str(repo)], input=archive.stdout, check=True)
        git(repo, "init", "-q")
        git(repo, "add", "-A", "-f")
        git(repo, "-c", "user.name=eval", "-c", "user.email=eval@localhost", "-c", "commit.gpgsign=false",
            "commit", "-q", "--allow-empty", "-m", "base")
        if cfg.setup:
            rc, out = execute(cfg.setup, repo, cfg.gate_timeout)
            if rc:
                raise ConfigError(f"run.setup failed:\n{gate_tail(out)}")
        rows = attempt_task(cfg, repo, task, attempts, agent, "", logs, None)
    return {"task": task.id, "base": ref, "agent": agent, "model": rows[0]["model"], "pass_at_1": rows[0]["ok"],
            "passed": rows[-1]["ok"], "attempts": rows}


def run_check(cfg: Config, repo: Path, task: Task) -> str:
    """What the coder's `check` tool runs: the fast gates of the task's scope, never the hidden tests."""
    failed, report = run_gates(cfg, repo, task.scope, cfg.check[task.scope])
    append_jsonl(cfg.state / "checks.jsonl", {"at": now(), "run": os.environ.get("FACTORY_RUN_ID", ""), "task": task.id,
                                              "ok": not failed})
    return report if failed else "ALL CHECKS PASS"


def positive(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run one task file against a repository.")
    ap.add_argument("task", help="task id: the part of the file name before the first hyphen")
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--model", type=Path, help="model profile to use instead of paths.model")
    ap.add_argument("--attempts", type=positive, help="default: the model profile's")
    ap.add_argument("--agent", help="name of an agent in the configuration (default: run.agent, or pi)")
    ap.add_argument("--hint", default="", help="text the coder gets as if it were feedback")
    ap.add_argument("--eval", action="store_true", help="measure on a throwaway copy of --base")
    ap.add_argument("--base", default="HEAD", help="with --eval: the commit the task starts from")
    ap.add_argument("--out", type=Path, help="with --eval: write the result here as JSON")
    ap.add_argument("--logs", type=Path, help="with --eval: folder for the logs")
    ap.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--repo", type=Path, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        cfg = load_config(a.config, a.model)
        task = load_task(cfg, a.task)
        if a.check:
            print(run_check(cfg, a.repo or cfg.repo, task))
            return 0
        agent, attempts = pick_agent(cfg, a.agent), a.attempts or cfg.profile.attempts
        if a.eval:
            result = evaluate(cfg, task, a.base, attempts, agent, a.logs or cfg.state / "eval-logs")
            if a.out:
                a.out.parent.mkdir(parents=True, exist_ok=True)
                a.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
            return 0 if result["passed"] else 1
        rows = attempt_task(cfg, cfg.repo, task, attempts, agent, a.hint, cfg.state / "logs", cfg.state / "attempts.jsonl")
        return 0 if rows[-1]["ok"] else 1
    except ConfigError as e:
        print(f"configuration error: {e}", file=sys.stderr)
        return 2
    except ModelDown as e:
        print(f"model down: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
