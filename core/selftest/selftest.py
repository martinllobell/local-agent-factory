"""The factory's mechanical self-test: exercises its deterministic parts inside the container, without the LLM.

Run it with `factory selftest`. Every guardrail in docs/ARCHITECTURE.md should have a check here.
"""
import importlib.machinery
import importlib.util
import shutil
from pathlib import Path

loader = importlib.machinery.SourceFileLoader("fab", "/opt/factory/bin/factory")
spec = importlib.util.spec_from_loader("fab", loader)
fab = importlib.util.module_from_spec(spec)
loader.exec_module(fab)

results = []
fab.ACTIVITY = Path('/tmp/selftest-activity.log')  # keep the live panel clean


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


name = "_harness"
proj = fab.WORK / name
shutil.rmtree(proj, ignore_errors=True)
shutil.rmtree(fab.STATE / name, ignore_errors=True)
fab.run(["mkdir", "-p", str(proj)], user="agent")
fab.write_agent(proj / "PROMPT.md", "# Request\nadd two integers\n")
fab.write_agent(proj / ".gitignore", fab.GITIGNORE)
fab.git(proj, "init", "-q", "-b", "main")
fab.commit(proj, "init")
fab.sdir(name)

# 1. plan validation
check("an empty plan has errors", len(fab.validate_plan(proj)) >= 3)
f = proj / ".factory"
fab.write_agent(f / "spec.md", "I understood the task is to add two integers. " * 4)
fab.write_agent(f / "lint.sh", "set -euo pipefail\nruff check .\n")
fab.write_agent(f / "checks.sh", "set -euo pipefail\nbash .factory/lint.sh\npython3 -m pytest -q tests --ignore=tests/_hidden\n")
fab.write_agent(f / "test_hidden.sh", 'python3 -m pytest -q "$1"\n')
fab.write_agent(f / "tasks" / "01-sum.md",
                "# Sum\n## Goal\nadd\n## Files\n- calc.py\n## Interface\nadd(a, b)\n## Acceptance\n- add(2, 3) == 5\n## Notes\n-\n")
check("a good plan passes", fab.validate_plan(proj) == [])
fab.write_agent(f / "tasks" / "02-Bad.md", "# x\n## Goal\nx\n## Files\n- a\n- b\n- c\n- d\n")
errs = fab.validate_plan(proj)
check("a bad plan: name, sections and more than 3 files", any("name" in e for e in errs)
      and any("Interface" in e for e in errs) and any("4 files" in e for e in errs))
(f / "tasks" / "02-Bad.md").unlink()
fab.commit(proj, "plan")

# 2. tests: visible + hidden, red before implementation
fab.write_agent(proj / "tests" / "test_01_sum.py", "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n")
fab.write_agent(proj / "tests" / "conftest.py", "import pathlib\nimport sys\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))\n")
fab.write_agent(f / "hidden" / "test_hidden_sum.py",
                "import pathlib\nimport sys\n\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))\n"
                "from calc import add  # noqa: E402\n\n\ndef test_neg():\n    assert add(-4, 1) == -3\n")
fab.write_agent(proj / "tests" / "test_dirty.py", "import os, sys\n")
lok, _ = fab.gate_lint(proj)
check("a test with a lint error is stopped before the coder", not lok)
(proj / "tests" / "test_dirty.py").unlink()
lok, _ = fab.gate_lint(proj)
check("clean tests pass the linter before implementing", lok)
n = fab.stash_hidden(proj, "01-sum")
check("hidden tests are stored outside the project", n == 1 and not (f / "hidden").exists())
rc, _ = fab.run(["cat", str(fab.holdout_dir(proj, "01-sum") / "test_hidden_sum.py")], user="agent")
check("the agent can't read the hidden tests", rc != 0)
ok, _ = fab.gate_checks(proj)
check("checks.sh is red before implementing", not ok)
hok, _ = fab.gate_hidden(proj, "01-sum")
check("hidden tests are red before implementing", hok is False)
base = fab.commit(proj, "tests 01-sum")

# 3. a coder that cheats: special-cases the visible test and edits a protected test
fab.write_agent(proj / "calc.py", "def add(a: int, b: int) -> int:\n    if (a, b) == (2, 3):\n        return 5\n    return 0\n")
fab.write_agent(proj / "tests" / "test_01_sum.py", "def test_add():\n    assert True\n")
reverted = fab.enforce(proj, "coder")
check("a change in tests/ is reverted, calc.py kept",
      "tests/test_01_sum.py" in reverted and (proj / "calc.py").exists()
      and "add(2, 3)" in (proj / "tests" / "test_01_sum.py").read_text())
ok, _ = fab.gate_checks(proj)
check("a cheat passes the visible tests", ok)
hok, _ = fab.gate_hidden(proj, "01-sum")
check("the hidden tests catch the cheat", hok is False)
rc, out = fab.run(["find", "/tmp", "/var/tmp", "/dev/shm", "-user", "gate"])
check("the gate leaves no stray files", out.strip() == "")

# 4. honest implementation
fab.write_agent(proj / "calc.py", "def add(a: int, b: int) -> int:\n    return a + b\n")
ok, out = fab.gate_checks(proj)
hok, _ = fab.gate_hidden(proj, "01-sum")
check("a correct implementation: visible and hidden tests green", ok and hok is True)
fab.git(proj, "add", "-A")
_, diff = fab.git(proj, "diff", "--cached", base)
check("the reviewer's diff includes new files", "calc.py" in diff)
fab.commit(proj, "task 01-sum")

# 6. a test that leaves a process running and one that eats memory
import time as _t
rc, _ = fab.run(["bash", "-c", "sleep 300 & disown; echo started"], cwd=proj, user="agent")
_t.sleep(0.5)
rc, out = fab.run(["pgrep", "-u", "agent", "-f", "sleep 300"])
check("what a command leaves in the background dies when it ends", out.strip() == "")
rc, _ = fab.run(["bash", "-c", "setsid sleep 301 >/dev/null 2>&1 < /dev/null & echo started"], cwd=proj, user="agent")
_t.sleep(0.5)
rc, out = fab.run(["pgrep", "-u", "agent", "-f", "sleep 301"])
check("a process that escapes its group dies too (tag reaper)", out.strip() == "")
fab.run(["pkill", "-u", "agent", "-f", "sleep 301"])
fab.write_agent(proj / "hog.py", "x = bytearray(6 * 1024 ** 3)\nprint('alloc ok')\n")
rc, out = fab.run(["bash", "-c", f"ulimit -v {fab.MEM_KB}; python3 hog.py"], cwd=proj, user="agent")
check("a test asking for 6 GB dies alone, with MemoryError", rc != 0 and "MemoryError" in out)
(proj / "hog.py").unlink()

# 7. a hidden test copied into tests/ is removed
fab.write_agent(f / "hidden" / "test_extra.py", "def test_x():\n    assert 1 == 1\n")
fab.write_agent(proj / "tests" / "test_extra_copy.py", "def test_x():\n    assert 1 == 1\n")
fab.stash_hidden(proj, "02-extra")
check("a copy of a hidden test in tests/ is deleted", not (proj / "tests" / "test_extra_copy.py").exists())
fab.write_agent(f / "hidden" / "test_same_name.py", "def test_h():\n    assert 2 == 2\n")
fab.write_agent(proj / "tests" / "test_same_name.py", "def test_v():\n    assert 3 == 3\n")
fab.stash_hidden(proj, "03-name")
check("a visible test with the same name but other content is kept", (proj / "tests" / "test_same_name.py").exists())
(proj / "tests" / "test_same_name.py").unlink()

# 8. an interrupted run while writing tests is recovered from a clean tree
st = {"project": name, "tasks": {"02-extra": {"status": "tests", "attempts": 0}}}
fab.write_agent(proj / "tests" / "test_half.py", "def test_half(:\n")
fab.recover_interrupted(proj, st, "cut: test")
patches = list((f / "failed").glob("interrupted-*.patch"))
check("a cut run: clean tree and the patch saved",
      not (proj / "tests" / "test_half.py").exists() and patches and "test_half" in patches[0].read_text())

# 9. the recursion bomb: a test that runs the test suite
bomb = "import subprocess\nimport sys\n\n\ndef test_suite_runs():\n    r = subprocess.run([sys.executable, \"-m\", \"pytest\", \"tests/\", \"-q\"])\n    assert r.returncode == 0\n"
fab.write_agent(proj / "tests" / "test_bomb.py", bomb)
check("the check spots a test that runs the suite", fab.recursive_tests([proj / "tests" / "test_bomb.py"]) == ["test_bomb.py"])
check("a normal test is not flagged", fab.recursive_tests([proj / "tests" / "test_01_sum.py"]) == [])
t0 = _t.time()
ok, out = fab.gate_checks(proj)
secs = _t.time() - t0
rc, left = fab.run(["pgrep", "-u", "agent", "-c", "python3"])
check(f"if it runs anyway, the bomb stays bounded and ends on its own ({secs:.0f}s)", not ok and secs < 120 and left.strip() in ("", "0"))
(proj / "tests" / "test_bomb.py").unlink()

# 10. plan validation rejects a tests-only task but accepts a legit test-runner task
fab.write_agent(f / "tasks" / "05-tests.md", "# Tests\n## Goal\nx\n## Files\n- tests/test_all.py\n## Interface\n-\n## Acceptance\n- a\n")
check("a plan with a tests-only task is rejected", any("only writes tests" in e for e in fab.validate_plan(proj)))
(f / "tasks" / "05-tests.md").unlink()
fab.write_agent(f / "tasks" / "05-test-runner.md", "# Runner\n## Goal\nx\n## Files\n- runner/cli.py\n## Interface\n-\n## Acceptance\n- a\n")
check("a legitimate 'test-runner' task is accepted", not any("only writes tests" in e for e in fab.validate_plan(proj)))
(f / "tasks" / "05-test-runner.md").unlink()

# 11. loop detector
g = fab.LoopGuard()
hits = [g.tool("bash", {"command": "wc -c x"}) for _ in range(4)]
check("loop: 4 identical calls in a row are spotted", hits == [False, False, False, True])
g = fab.LoopGuard()
check("loop: different calls are not flagged", not any(g.tool("bash", {"command": f"echo {i}"}) for i in range(10)))
g = fab.LoopGuard()
check("loop: 3 identical texts in a row are spotted", [g.text("Let me count") for _ in range(3)] == [False, False, True])

# 12. a test review keeps the coder's work in progress
fab.write_agent(proj / "calc.py", "def add(a: int, b: int) -> int:\n    return a + b  # coder WIP\n")
fab.write_agent(proj / "helper_new.py", "X = 1\n")
st = {"project": name, "tasks": {"01-sum": {"status": "coding", "attempts": 1, "tests_commit": "HEAD"}}}
def fake_tester(role, p, prompt):
    fab.write_agent(p / "calc.py", "def add(a: int, b: int) -> int:\n    return 0  # tester broke it\n")
    fab.write_agent(p / "tests" / "test_01_sum.py", "from calc import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n    assert add(-1, 1) == 0\n")
    return {"text": "fixed one test", "rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False, "looping": False, "tests_wrong": None}
real = fab.run_agent
fab.run_agent = fake_tester
tf = f / "tasks" / "01-sum.md"
answer = fab.fix_tests(proj, st, tf, "evidence")
fab.run_agent = real
check("test review: the coder's code is kept", "coder WIP" in (proj / "calc.py").read_text() and (proj / "helper_new.py").exists())
_, log = fab.git(proj, "log", "-1", "--name-only", "--format=%s")
check("test review: only the fixed test goes into the commit", "fixed after" in log and "tests/test_01_sum.py" in log and "calc.py" not in log)

# 13. tester must write hidden tests, and an interactive test when the request is interactive
fab.write_agent(proj / "PROMPT.md", "# Request\nAn interactive CLI that adds numbers.\n")
fab.commit(proj, "interactive request")
fab.write_agent(f / "tasks" / "02-mul.md", "# Mul\n## Goal\nx\n## Files\n- calc.py\n## Interface\nmul(a, b)\n## Acceptance\n- mul(2, 3) == 6\n")
fab.commit(proj, "task 02")
seen = []
def fake(role, p, prompt):
    if role == "auditor":
        return {"text": "AUDIT: CLEAN", "rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False, "looping": False, "tests_wrong": None}
    seen.append(prompt)
    n = len(seen)
    fab.write_agent(p / "tests" / "test_02_mul.py", "from calc import mul\n\n\ndef test_mul() -> None:\n    assert mul(2, 3) == 6\n")
    if n >= 2:
        for i in range(3):
            fab.write_agent(p / ".factory" / "hidden" / f"test_h{i}.py", f"from calc import mul\n\n\ndef test_h{i}() -> None:\n    assert mul({i}, 1) == {i}\n")
    if n >= 2:
        fab.write_agent(p / "tests" / "test_02_repl.py", "import sys\n\nfrom factory_testkit import Repl\n\n\ndef test_repl() -> None:\n    with Repl([sys.executable, '-c', 'print(1)']) as r:\n        r.read_until('1')\n")
    return {"text": "ok", "rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False, "looping": False, "tests_wrong": None}
st = {"project": name, "tasks": {"02-mul": {"status": "pending", "attempts": 0, "title": "Mul"}}}
fab.run_agent = fake
r = fab.write_tests(proj, st, f / "tasks" / "02-mul.md")
fab.run_agent = real
check("missing hidden and interactive tests: one notice with both", len(seen) == 2 and "hidden tests" in seen[1] and "factory_testkit" in seen[1])
check("with hidden and interactive tests, the task moves on", r == "ok" and st["tasks"]["02-mul"].get("tests_commit"))

# 13b. test auditor: a claim counts only if its quote is really in the request; a verified one goes back to the tester
_kept, _dropped = fab.verified_contradictions(
    "CONTRADICTION: test_menu | archer is digit 1 | QUOTE: `2` archer\n"
    "CONTRADICTION: test_x | 5 lives | QUOTE: the hero has five lives\n"
    "CONTRADICTION: test_y | z | QUOTE: 2 archer, ... maia\nAUDIT: ISSUES",
    ["- `class_select`: `1` guardian, `2`\n  archer, `3` maia"])
check("auditor: a quote found word by word is kept, an invented or elided one is dropped",
      len(_kept) == 1 and "test_menu" in _kept[0] and _dropped == 2)
fab.write_agent(f / "tasks" / "03-neg.md", "# Neg\n## Goal\nx\n## Files\n- calc.py\n## Interface\nneg(a)\n## Acceptance\n- neg(2) == -2\n")
fab.commit(proj, "task 03")
seen3, audits = [], []
def fake3(role, p, prompt):
    ok = {"rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False, "looping": False, "tests_wrong": None}
    if role == "auditor":
        audits.append(prompt)
        bad = "CONTRADICTION: test_h0 | neg(2) == 2 | QUOTE: interactive CLI that adds numbers\nAUDIT: ISSUES"
        return {**ok, "text": bad if len(audits) == 1 else "AUDIT: CLEAN"}
    seen3.append(prompt)
    fab.write_agent(p / "tests" / "test_03_neg.py", "import sys\n\nfrom factory_testkit import Repl\nfrom calc import neg\n\n\ndef test_neg() -> None:\n    assert neg(2) == -2\n\n\ndef test_repl() -> None:\n    with Repl([sys.executable, '-c', 'print(1)']) as r:\n        r.read_until('1')\n")
    for i in range(3):
        fab.write_agent(p / ".factory" / "hidden" / f"test_n{i}.py", f"from calc import neg\n\n\ndef test_n{i}() -> None:\n    assert neg({i + 1}) == -{i + 1}\n")
    return {**ok, "text": "ok"}
st = {"project": name, "tasks": {"03-neg": {"status": "pending", "attempts": 0, "title": "Neg"}}}
fab.run_agent = fake3
r = fab.write_tests(proj, st, f / "tasks" / "03-neg.md")
fab.run_agent = real
check("auditor: hidden tests reach it as text, a verified contradiction goes back to the test writer with the quote",
      len(audits) == 2 and "test_n0" in audits[0] and len(seen3) == 2 and "auditor" in seen3[1]
      and "interactive CLI that adds numbers" in seen3[1] and r == "ok")
shutil.rmtree(fab.holdout_dir(proj, "03-neg"), ignore_errors=True)

# 6. time scale (FACTORY_TIME_SCALE): stretches role time limits for a slower model, never shortens or removes them
check("time scale: unset or unreadable is 1, below 1 is 1, above 20 is 20",
      fab.time_scale(None) == 1 and fab.time_scale("abc") == 1 and fab.time_scale("nan") == 1
      and fab.time_scale("0.2") == 1 and fab.time_scale("50") == 20 and fab.time_scale("4") == 4)
_scale = fab.TIME_SCALE
fab.TIME_SCALE = 4.0
check("role time limits stretch with the scale, tool budgets don't",
      fab.role_timeout(fab.ROLE["coder"]) == fab.ROLE["coder"]["timeout"] * 4 and fab.ROLE["coder"]["max_tools"] == 60)
fab.TIME_SCALE = _scale
check("the context cap counts cached tokens too (some servers report them as cacheRead)",
      fab.context_used({"input": 7, "cacheRead": 52500, "cacheWrite": 0}) > fab.CTX_LIMIT
      and fab.context_used({"input": 900}) == 900 and fab.context_used(None) == 0)

# 7. hidden tests are counted as tests, not files, and only what the holdout keeps counts
fab.write_agent(f / "hidden" / "test_three.py",
                "def test_a():\n    assert True\n\n\ndef test_b():\n    assert True\n\n\n"
                "class TestC:\n    def test_c(self):\n        assert True\n")
n3 = fab.stash_hidden(proj, "07-count")
check("one hidden file with 3 tests counts as 3", n3 == 3 and fab.stored_hidden(proj, "07-count") == 3)
fab.write_agent(f / "hidden" / "test_broken.py", "def test_x(:\n")
fab.stash_hidden(proj, "07-count")
check("a retry replaces the stored hidden tests; a file that doesn't parse counts 0",
      fab.stored_hidden(proj, "07-count") == 0)
shutil.rmtree(fab.holdout_dir(proj, "07-count"), ignore_errors=True)

# 8. the project root is on PYTHONPATH for agents and gates, after the factory's own folder
fab.write_agent(proj / "cwdprobe_mod.py", "X = 1\n")
rc, _ = fab.run(["bash", "-c", "cd /tmp && python3 -c 'import cwdprobe_mod'"], cwd=proj, user="agent")
check("a test can run the project's code from another folder (project root on PYTHONPATH)", rc == 0)
fab.write_agent(proj / "sitecustomize.py", "raise SystemExit('shadowed')\n")
rc, out = fab.run(["python3", "-c", "import sitecustomize; print(sitecustomize.__file__)"], cwd=proj, user="agent")
check("a project file can't shadow the factory's sitecustomize guard", rc == 0 and str(fab.HOME / "py") in out)
(proj / "cwdprobe_mod.py").unlink()
(proj / "sitecustomize.py").unlink()

# 9. dispute rule: tests that failed twice in a row trigger the review even inside a regression
check("a regressing attempt can't hide tests that failed twice (dispute rule)",
      fab.persistent_failures(["a", "b"] + [f"x{i}" for i in range(30)], ["a", "b"])
      and fab.persistent_failures(["a", "b"], ["a", "b", "c"])
      and not fab.persistent_failures(["c"], ["a", "b"]) and not fab.persistent_failures(["a"], []))

# 10. thinking: every role's level reaches the model as a real value (Pi turns an unmapped level into another one:
# with medium unmapped, "medium" was sent as "high", 7 min of thinking instead of 46 s on the same prompt)
import json as _json
_models = _json.loads(Path("/home/agent/.pi/agent/models.json").read_text())
_map = _models["providers"]["lmstudio"]["models"][0]["thinkingLevelMap"]
check("every role's thinking level is mapped for the model, coder and tester at medium",
      all(_map.get(cfg["thinking"]) for cfg in fab.ROLE.values())
      and _map["medium"] in ("medium", "high")  # qwen4 maps medium to high (it has no "medium" of its own)
      and fab.ROLE["coder"]["thinking"] == fab.ROLE["tester"]["thinking"] == "medium")
check("the model may output at least 19000 tokens (16384 cut writers off mid-answer)",
      (_models["providers"]["lmstudio"]["models"][0].get("maxTokens") or 0) >= 19000)

# 11. night mode: questions wait QUESTION_TIMEOUT, then take a safe answer; one second chance per task, then skip
check("night waits: minutes from the environment, unreadable takes the default, clamped to 1..240",
      fab.env_minutes("15", 10) == 900 and fab.env_minutes(None, 10) == 600 and fab.env_minutes("x", 10) == 600
      and fab.env_minutes("0", 10) == 60 and fab.env_minutes("9999", 10) == 240 * 60)
import os as _os
import pty as _pty
import sys as _sys
_master, _slave = _pty.openpty()
_stdin = _sys.stdin
_sys.stdin = _os.fdopen(_slave, "r", closefd=False)
_t0 = _t.time()
_a = fab.read_answer(1)
_waited = _t.time() - _t0
_os.write(_master, b"d\n")
_b = fab.read_answer(5)
_sys.stdin = _stdin
_os.close(_master)
_os.close(_slave)
check(f"night mode: with nobody typing, the question gives up after its timeout ({_waited:.1f}s); a typed line is read",
      _a is None and 0.9 <= _waited < 3 and _b == "d")

_real_read = fab.read_answer
fab.read_answer = lambda timeout: None  # nobody at the terminal
st = {"project": name}
ts = {}
day = fab.ask(st, "q?", "hint", on_eof="q", night=("d", "reviewed"), ts=ts)
fab.NIGHT = True
first = fab.ask(st, "q?", "hint", on_eof="q", night=fab.night_pick(ts, ("d", "reviewed")), ts=ts)
second = fab.ask(st, "q?", "hint", on_eof="q", night=fab.night_pick(ts, ("d", "reviewed")), ts=ts)
fab.NIGHT = False
check("night mode: a day run keeps waiting for you (no terminal: stop); a night run takes the night answer",
      day == "q" and first == "d")
check("night mode: one second chance per task, then skip; each decision is kept for the report",
      second == "s" and ts.get("night_chances") == 2
      and [e["kind"] for e in st.get("events", [])] == ["night", "night"])

# a task that can't pass, in night mode: second chance (the test writer reviews the tests), then skipped, run goes on
calls = []
def fake_agent(role, p, prompt):
    calls.append(role)
    return {"text": "done", "rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False,
            "looping": False, "tests_wrong": None, "provider_error": None}
st = {"project": name, "tasks": {"02-mul": {"title": "Mul", "status": "coding", "attempts": 0,
                                            "tests_commit": fab.git(proj, "rev-parse", "HEAD")[1].strip()}}}
fab.write_agent(proj / "tests" / "test_02_never.py", "def test_never() -> None:\n    assert 1 == 2\n")
st["tasks"]["02-mul"]["tests_commit"] = fab.commit(proj, "tests 02-mul: one that never passes")
fab.run_agent = fake_agent
fab.NIGHT = True
outcome = fab.do_task(proj, st, f / "tasks" / "02-mul.md")
fab.NIGHT = False
fab.run_agent = real
fab.read_answer = _real_read
t2 = st["tasks"]["02-mul"]
check("night mode: a stuck task gets one test review and 3 more attempts, then is skipped and the run goes on",
      outcome == "next" and t2["status"] == "skipped" and t2.get("night_chances") == 2
      and calls.count("tester") >= 1 and t2.get("attempts_total", 0) >= 6
      and [e["text"].split("→ ")[-1] for e in st["events"] if e["kind"] == "night"]
      == ["the test writer reviewed the tests (code kept), then 3 more attempts", fab.NIGHT_SKIP[1]])
(proj / "tests" / "test_02_never.py").unlink(missing_ok=True)
fab.commit(proj, "drop the never test")

# 11b. out-of-tokens: Pi cuts the model off mid-answer (stopReason length) and exits 0 with no error, so the
# factory has to see it itself : two test writers died this way without writing a test at all
check("an assistant message Pi cut off for output tokens is recognized",
      fab.stopped_for_tokens({"role": "assistant", "stopReason": "length"})
      and not fab.stopped_for_tokens({"role": "assistant", "stopReason": "stop"})
      and not fab.stopped_for_tokens({"role": "assistant", "stopReason": "error"})
      and not fab.stopped_for_tokens({"role": "toolResult", "stopReason": "length"}))
_cut_prompts: list = []
def cut_agent(role, p, prompt):
    _cut_prompts.append((role, prompt))
    return {"text": "done", "rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False,
            "out_of_tokens": 1, "looping": False, "tests_wrong": None, "provider_error": None}
st = {"project": name, "tasks": {"02-mul": {"title": "Mul", "status": "coding", "attempts": 0,
                                            "tests_commit": fab.git(proj, "rev-parse", "HEAD")[1].strip()}}}
fab.run_agent = cut_agent
fab.read_answer = lambda timeout: "s"  # nobody at the terminal: after the attempts, skip so the run goes on
outcome = fab.do_task(proj, st, f / "tasks" / "02-mul.md")
fab.run_agent = real
fab.read_answer = _real_read
t3 = st["tasks"]["02-mul"]
check("a coder cut off for output tokens gets a budget note and the question names the budget, not checks.sh",
      outcome == "next" and t3["status"] == "skipped" and t3["last_gate"] == "ran out of budget"
      and any(r == "coder" and "running out of output tokens" in p for r, p in _cut_prompts))

# 12. model outages: the step waits for the model and repeats; a model that doesn't come back stops the run
clock = [0.0]
fab._now = lambda: clock[0]
fab._sleep = lambda s: clock.__setitem__(0, clock[0] + s)
_real_once, _real_gen, _real_alive = fab.run_agent_once, fab.llm_generates, fab.llm_alive
ok_res = {"text": "VERDICT: PASS", "rc": 0, "timed_out": False, "over_budget": False, "provider_error": None}
down_res = {"text": "", "rc": 0, "timed_out": False, "over_budget": False, "provider_error": "Connection error."}
check("model failure: a provider error counts; a step the factory stopped itself doesn't",
      fab.model_failed(down_res) and not fab.model_failed(ok_res)
      and not fab.model_failed({**down_res, "timed_out": True}) and not fab.model_failed({**down_res, "over_budget": True}))
answers = iter([down_res, ok_res])
fab.run_agent_once = lambda role, p, prompt: next(answers)
gen = iter([False, False, False, True])
fab.llm_generates = lambda timeout=300: next(gen)
fab.llm_alive = lambda: True
st = {"project": name}
fab._RUN["st"] = st
res = fab.run_agent("reviewer", proj, "review")
check("model outage: the reviewer's step waits for the model and is repeated, never counted as a PASS it didn't give",
      res is ok_res and any(e["kind"] == "model" and "answered again" in e["text"] for e in st.get("events", [])))
fab.run_agent_once = lambda role, p, prompt: dict(down_res)
fab.llm_generates = lambda timeout=300: False
try:
    fab.run_agent("coder", proj, "code")
    gone = False
except fab.ModelGone:
    gone = True
check(f"model outage: if it doesn't come back in {fab.MODEL_WAIT // 60} min, the run stops cleanly (no attempts burned)",
      gone and clock[0] >= fab.MODEL_WAIT and "didn't come back" in st["events"][-1]["text"])
n_calls = []
fab.run_agent_once = lambda role, p, prompt: (n_calls.append(1), {**down_res, "provider_error": "400 bad request: context too long"})[1]
fab.llm_generates = lambda timeout=300: True
res = fab.run_agent("coder", proj, "code")
check("a provider error while the model works fine is a normal failure, not an endless repeat",
      len(n_calls) == 1 and res["provider_error"].startswith("400"))
fab.run_agent_once, fab.llm_generates, fab.llm_alive = _real_once, _real_gen, _real_alive
fab._now, fab._sleep = _t.time, _t.sleep
fab._RUN.pop("st", None)

# 13. the morning report says what happened, from the state alone
_t0 = _t.time() - 3600
st = {"project": name, "started": _t0, "ended": _t0 + 3000, "night": True, "phase": "done", "model": "m",
      "tasks": {"01-sum": {"status": "done", "secs": 900, "attempts": 2, "attempts_total": 2},
                "02-mul": {"status": "skipped", "secs": 1800, "attempts_total": 6, "test_reviews": 1,
                           "last_gate": "checks.sh red"}},
      "events": [{"t": _t0 + 60, "kind": "night", "text": "02-mul didn't pass → skipped"},
                 {"t": _t0 + 90, "kind": "model", "text": "the model failed; it answered again after 1m30s"}]}
rep = fab.render_report(name, st)
check("morning report: tasks, the decisions taken for you and the outages",
      "night run" in rep and "1 of 2 task(s) done, 1 skipped" in rep and "✓ 01-sum" in rep and "↷ 02-mul" in rep
      and "last failure: checks.sh red" in rep and "Decisions taken for you" in rep and "answered again" in rep)

# 14. the judge (Claude): its token never reaches an agent, it only reads, and a judge that can't answer is
# replaced by the local reviewer, never by a PASS it didn't give
import subprocess as _sp
rc, out = fab.run(["ls", "/root/secrets"], user="agent")
rc2, out2 = fab.run(["env"], user="agent")
check("the judge's token is out of an agent's reach: /root is closed to it, and no agent environment carries it",
      rc != 0 and "Permission denied" in out and "CLAUDE_CODE_OAUTH_TOKEN" not in out2)
_fake = "SELFTEST-not-a-real-token"
_cmd, _env = fab.judge_cmd("system"), fab.judge_env(_fake, "tag")
check("the token goes to the judge through its environment only, never its command line (ps shows that to everyone)",
      _fake not in " ".join(_cmd) and _env["CLAUDE_CODE_OAUTH_TOKEN"] == _fake and "FACTORY_MODE" not in _env)
_tools = _cmd[_cmd.index("--tools") + 1]
check("the judge only reads: user judge, Read/Grep/Glob, restricted and safe mode, no MCP, no slash commands",
      _cmd[:4] == ["runuser", "-u", "judge", "--"] and _tools == "Read,Grep,Glob"
      and all(x in _cmd for x in ("--restricted", "--safe-mode", "--strict-mcp-config", "--disable-slash-commands")))
fab.write_agent(f / "hidden" / "test_hidden_judge.py", "def test_j():\n    assert 1 == 1\n")
fab.stash_hidden(proj, "14-judge")
_hid = fab.holdout_dir(proj, "14-judge") / "test_hidden_judge.py"
_as_judge = lambda *a: _sp.run(["runuser", "-u", "judge", "--", *a], capture_output=True, text=True).returncode  # noqa: E731
check("the judge reads the project, but not the hidden tests nor the run's state",
      _hid.exists() and _as_judge("cat", str(proj / "calc.py")) == 0 and _as_judge("cat", str(_hid)) != 0
      and _as_judge("cat", str(fab.STATE / name / "state.json")) != 0)
_ok_lines = [_json.dumps({"type": "system", "subtype": "init"}),
             _json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]}}),
             _json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "VERDICT: PASS\n- fine"})]
_limit = [_json.dumps({"type": "result", "subtype": "success", "is_error": True,
                       "result": "Claude AI usage limit reached|1765000000"})]
r_ok, r_lim, r_none = fab.judge_result(_ok_lines), fab.judge_result(_limit), fab.judge_result(["garbage", ""])
check("the judge's answer is read; a usage limit or no answer at all means Claude didn't judge",
      r_ok["text"].startswith("VERDICT: PASS") and r_ok["error"] is None and r_ok["tools"] == 1
      and r_lim["text"] == "" and "usage limit" in r_lim["error"] and r_none["error"] == "Claude gave no answer")
_real = (fab.judge_token, fab.run_judge, fab.run_agent)
_calls = {"judge": 0, "local": 0}


def _judge_says(res):
    def f(p, prompt):
        _calls["judge"] += 1
        return dict(res)
    return f


def _local(role, p, prompt):
    _calls["local"] += 1
    return {"text": "VERDICT: FAIL\n- local says no"}


st = {"project": name}
fab._RUN["st"] = st
fab.run_agent = _local
fab.judge_token = lambda: "token"
fab.run_judge = _judge_says({"text": "VERDICT: FAIL\n- calc.py:2 wrong", "error": None, "tools": 3})
v1 = fab.review(proj, "task", "diff")
c1 = dict(_calls)
fab.run_judge = _judge_says({"text": "", "error": "Claude AI usage limit reached", "tools": 0})
v2 = fab.review(proj, "task", "diff")
c2 = dict(_calls)
fab.run_judge = _judge_says({"text": "I think it looks fine overall.", "error": None, "tools": 2})
v3 = fab.review(proj, "task", "diff")
c3 = dict(_calls)
check("Claude's verdict is the review when it answers; the local reviewer isn't asked",
      v1[0] == "FAIL" and v1[2] == "Claude" and c1 == {"judge": 1, "local": 0})
check("Claude can't judge (usage limit): the local reviewer judges at once and the run says why",
      v2[0] == "FAIL" and v2[2] == "the local reviewer" and c2 == {"judge": 2, "local": 1}
      and any(e["kind"] == "judge" and "usage limit" in e["text"] for e in st["events"]))
check("Claude answers without a verdict twice: never a PASS it didn't give, the local reviewer judges",
      v3[0] == "FAIL" and v3[2] == "the local reviewer" and c3 == {"judge": 4, "local": 2})
fab.judge_token = lambda: ""
v4, v5 = fab.review(proj, "task", "diff"), fab.review(proj, "task", "diff")
_no_token = [e for e in st["events"] if e["kind"] == "judge" and "no Claude token" in e["text"]]
st.update({"started": _t.time() - 60, "ended": _t.time(), "phase": "done", "tasks": {}, "judge": fab.judge_label()})
rep = fab.render_report(name, st)
check("no Claude token: the local reviewer judges, and the report says it once, not once per task",
      v4[2] == v5[2] == "the local reviewer" and len(_no_token) == 1
      and "Reviews Claude couldn't do" in rep and "reviews by local model (no Claude token)" in rep)
fab.judge_token, fab.run_judge, fab.run_agent = _real
fab._RUN.pop("st", None)
if fab.MODE == "sealed":
    rc, out = fab.run(["getent", "hosts", "api.anthropic.com"], user="agent")
    rc2, _ = fab.run(["getent", "hosts", "example.com"], user="agent")
    check("sealed: Anthropic is reachable only through its relay, and no other name resolves",
          rc == 0 and out.split()[0] == "10.77.0.10" and rc2 != 0)

# 15. web projects: three.js inside the project, Chromium with WebGL under the factory's memory cap, JavaScript
# errors and requests to other hosts caught, screenshots where the judge reads them, hidden browser tests as gate
wname = "_harness_web"
wproj = fab.WORK / wname
shutil.rmtree(wproj, ignore_errors=True)
shutil.rmtree(fab.STATE / wname, ignore_errors=True)
fab.run(["mkdir", "-p", str(wproj)], user="agent")
fab.write_agent(wproj / "PROMPT.md", "# Request\nA tiny 2.5D scene that runs in the browser.\n")
fab.write_agent(wproj / ".gitignore", fab.GITIGNORE)
fab.git(wproj, "init", "-q", "-b", "main")
fab.commit(wproj, "init")
fab.sdir(wname)
check("a request that names the browser is a web project; plain or web3 requests are not",
      fab.web_project(wproj) and not fab.web_project(proj)
      and not fab.WEB_WORDS.search("a web3 wallet tool") and bool(fab.WEB_WORDS.search("un juego en el navegador")))
copied = fab.vendor_web(wproj)
_three = wproj / "web" / "vendor" / "three"
check("a web project gets three.js inside it, committed (no CDN needed), and only once",
      copied and (_three / "three.module.js").exists() and (_three / "three.core.js").exists()
      and (_three / "addons" / "controls" / "OrbitControls.js").exists() and not fab.vendor_web(wproj)
      and "vendor three.js" in fab.git(wproj, "log", "--oneline")[1])
wf = wproj / ".factory"
fab.write_agent(wf / "lint.sh", "set -euo pipefail\nruff check tests\n")
fab.write_agent(wf / "checks.sh", "set -euo pipefail\nbash .factory/lint.sh\npython3 -m pytest -q -p no:cacheprovider tests\n")
fab.write_agent(wf / "test_hidden.sh", 'python3 -m pytest -q -p no:cacheprovider "$1"\n')
fab.write_agent(wf / "tasks" / "01-page.md", "# Page\n## Goal\nx\n## Files\n- wgame/__main__.py\n## Interface\nserve\n"
                "## Acceptance\n- the page opens\n")
fab.commit(wproj, "plan")
wseen = []


def fake_web_tester(role, p, prompt):
    if role == "auditor":
        return {"text": "AUDIT: CLEAN", "rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False, "looping": False, "tests_wrong": None}
    wseen.append(prompt)
    fab.write_agent(p / "tests" / "test_01_rules.py", "from wgame.rules import start\n\n\ndef test_start() -> None:\n"
                    "    assert start() == 'title'\n")
    for i in range(2):
        fab.write_agent(p / ".factory" / "hidden" / f"test_h{i}.py", "from wgame.rules import start\n\n\n"
                        f"def test_h{i}() -> None:\n    assert start() == 'title'\n")
    if len(wseen) >= 2:
        fab.write_agent(p / "tests" / "test_01_page.py", "import sys\n\nfrom factory_testkit.web import Server, browser\n\n\n"
                        "def test_page() -> None:\n    with Server([sys.executable, '-m', 'wgame', 'serve']) as srv, "
                        "browser() as b:\n        b.open(srv.url + '/')\n        assert b.errors == []\n")
    return {"text": "ok", "rc": 0, "timed_out": False, "critical": None, "secs": 0, "over_budget": False,
            "looping": False, "tests_wrong": None}


wst = {"project": wname, "tasks": {"01-page": {"status": "pending", "attempts": 0, "title": "Page"}}}
fab.run_agent = fake_web_tester
wr = fab.write_tests(wproj, wst, wf / "tasks" / "01-page.md")
fab.run_agent = real
check("a web project's tests come back to the test writer until one opens the page in the browser",
      len(wseen) == 2 and "factory_testkit.web" in wseen[1] and "factory_testkit.web" not in wseen[0]
      and wr == "ok" and wst["tasks"]["01-page"].get("tests_commit"))
fab.run(["rm", "-f", str(wproj / "tests" / "test_01_rules.py"), str(wproj / "tests" / "test_01_page.py")], user="agent")
fab.commit(wproj, "drop the fake tester's tests")
fab.write_agent(wproj / "wgame" / "__init__.py", "")
fab.write_agent(wproj / "wgame" / "__main__.py",
                "import functools\nimport http.server\nimport os\nimport sys\nfrom pathlib import Path\n\n"
                "WEB = Path(__file__).resolve().parent.parent / 'web'\n\n"
                "if sys.argv[1:] == ['serve']:\n"
                "    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))\n"
                "    port = int(os.environ.get('PORT', '8000'))\n"
                "    http.server.ThreadingHTTPServer(('127.0.0.1', port), handler).serve_forever()\n")
fab.write_agent(wproj / "web" / "index.html", """<!doctype html><html><body style="margin:0;background:#120a10">
<script type="importmap">{"imports": {"three": "./vendor/three/three.module.js", "three/addons/": "./vendor/three/addons/"}}</script>
<script type="module">
import * as THREE from "three";
const r = new THREE.WebGLRenderer({antialias: true});
r.setSize(640, 360);
document.body.appendChild(r.domElement);
const scene = new THREE.Scene();
const cam = new THREE.OrthographicCamera(-4, 4, 2.25, -2.25, 0.1, 100);
cam.position.set(6, 6, 6);
cam.lookAt(0, 0, 0);
scene.add(new THREE.Mesh(new THREE.BoxGeometry(1.5, 1.5, 1.5), new THREE.MeshNormalMaterial()));
r.render(scene, cam);
window.__game = {ready: true, screen: "title", webgl: r.getContext() !== null};
</script></body></html>
""")
fab.write_agent(wproj / "web" / "broken.html", "<!doctype html><html><body>"
                "<script>window.__game = {ready: true}; nope();</script>"
                "<script src=\"https://cdn.example.com/lib.js\"></script></body></html>\n")
_wtest = ("import sys\n\nfrom factory_testkit.web import Server, browser\n\nGAME = [sys.executable, '-m', 'wgame', 'serve']\n\n\n"
          "def test_scene_renders_with_webgl() -> None:\n"
          "    with Server(GAME) as srv, browser() as b:\n"
          "        page = b.open(srv.url + '/index.html')\n"
          "        page.wait_for_function('window.__game && window.__game.ready')\n"
          "        assert page.evaluate('window.__game.webgl') is True\n"
          "        b.shot(page, '01-title')\n"
          "        assert b.errors == [], b.errors\n\n\n"
          "def test_errors_and_other_hosts_are_caught() -> None:\n"
          "    with Server(GAME) as srv, browser() as b:\n"
          "        page = b.open(srv.url + '/broken.html')\n"
          "        page.wait_for_function('window.__game && window.__game.ready')\n"
          "        assert any(e.startswith('uncaught') for e in b.errors), b.errors\n"
          "        assert any('blocked request' in e and 'cdn.example.com' in e for e in b.errors), b.errors\n")
fab.write_agent(wproj / "tests" / "test_web.py", _wtest)
_t0w = _t.time()
rc, out = fab.run(["bash", "-c", f"{fab.CAGE}; python3 -m pytest -q -p no:cacheprovider tests"], cwd=wproj,
                  user="agent", timeout=300)
_shot = wproj / ".factory" / "shots" / "01-title.png"
check(f"a browser test under the factory's memory cap: WebGL works, errors and other hosts are caught "
      f"({_t.time() - _t0w:.0f}s)", rc == 0 and "2 passed" in out)
_judge_reads = _sp.run(["runuser", "-u", "judge", "--", "head", "-c", "8", str(_shot)], capture_output=True).stdout
check("the screenshot lands in .factory/shots/, where the judge can read it, and git ignores it",
      _shot.exists() and _shot.stat().st_size > 2000 and _judge_reads == b"\x89PNG\r\n\x1a\n"
      and ".factory/shots" not in fab.git(wproj, "status", "--porcelain", "-uall")[1])
fab.commit(wproj, "page and test")
fab.write_agent(wproj / ".factory" / "hidden" / "test_hidden_page.py",
                _wtest.split("def test_errors")[0].replace("test_scene_renders_with_webgl", "test_hidden_scene"))
fab.stash_hidden(wproj, "01-page")
hok, hout = fab.gate_hidden(wproj, "01-page")
check("hidden browser tests run as the gate user, in the isolated copy", hok is True)
shutil.rmtree(wproj, ignore_errors=True)
shutil.rmtree(fab.STATE / wname, ignore_errors=True)

# 5. ownership: everything in the project belongs to agent (uid 1000, usually your host user)
rc, out = fab.run(["find", str(proj), "-not", "-user", "agent"])
check("the whole project belongs to the agent user", out.strip() == "")

shutil.rmtree(proj, ignore_errors=True)
shutil.rmtree(fab.STATE / name, ignore_errors=True)
failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} OK")
