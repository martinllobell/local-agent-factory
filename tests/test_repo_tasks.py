"""The repo-tasks pipeline on its own example, with scripted agents and a fake model server. No model, no network."""
import contextlib
import http.server
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "pipelines" / "repo-tasks"
sys.path.insert(0, str(PIPELINE))
import model_profile as mp  # noqa: E402
import run_batch  # noqa: E402
import run_task as rt  # noqa: E402
import scoreboard  # noqa: E402


class FakeServer:
    """Answers /chat/completions like a model server; `status` and `refuse` (thinking values) are the test's to set."""

    def __init__(self) -> None:
        self.status, self.refuse, self.requests = 200, set(), []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, **body})
                refused = body.get("reasoning_effort") in outer.refuse
                status = 400 if refused else outer.status
                answer = {"error": "unsupported reasoning_effort"} if status != 200 else {"choices": [{}]}
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: object) -> None:
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.http.shutdown()
        self.http.server_close()


class Case(unittest.TestCase):
    """A private copy of the example in a temporary folder, with its model profile pointed at a fake server."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve() / "example"
        shutil.copytree(PIPELINE / "example", self.dir, ignore=shutil.ignore_patterns(".work", "__pycache__"))
        subprocess.run(["bash", str(self.dir / "setup.sh"), "--bases"], check=True, capture_output=True)
        self.repo = self.dir / ".work" / "repo"
        self.config = self.dir / "factory.toml"
        self.server = FakeServer()
        self.addCleanup(self.server.close)
        self.profile = self.dir / "model.toml"
        text = (PIPELINE / "models" / "example.toml").read_text().replace("http://127.0.0.1:8080/v1", self.server.url)
        self.profile.write_text(text)
        self.edit(self.config, "../models/example.toml", "model.toml")

    def edit(self, path: Path, old: str, new: str) -> None:
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new))

    def add_agent(self, name: str, code: str, uses_model: bool = False) -> None:
        """An agent that runs this Python code in the repository; the prompt is its first argument."""
        script = self.dir / f"{name}.py"
        script.write_text("import json, os, pathlib, subprocess, sys\n" + code)
        with open(self.config, "a") as f:
            f.write(f'\n[agents.{name}]\ncommand = ["{sys.executable}", "{script}", "{{prompt}}", "{{tools}}"]\n'
                    f"uses_model = {str(uses_model).lower()}\n")

    def call(self, main, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main([*argv, "--config", str(self.config)])
        return rc, out.getvalue()

    def run_task(self, task: str, agent: str, *more: str) -> tuple[int, str]:
        return self.call(rt.main, task, "--agent", agent, *more)

    def attempts(self) -> list[dict]:
        f = self.dir / ".work" / "state" / "attempts.jsonl"
        return [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []

    def head(self) -> str:
        return rt.git(self.repo, "rev-parse", "HEAD").strip()


SOLVE = "import shutil; shutil.copytree({src!r}, '.', dirs_exist_ok=True)\n"
CHEAT = """
d = pathlib.Path("timebox/durations.py")
d.write_text('''def parse_duration(text: str) -> int:
    known = {"45m": 45, "2h": 120, "1h30m": 90}
    if text not in known:
        raise ValueError(text)
    return known[text]
''')
pathlib.Path("tests/test_durations.py").write_text('''import unittest
from timebox.durations import parse_duration
class T(unittest.TestCase):
    def test_it(self) -> None:
        self.assertEqual(parse_duration("2h"), 120)
''')
"""


class TestRunTask(Case):
    def test_reference_solutions_pass_every_gate(self) -> None:
        rc, out = self.call(run_batch.main, "01", "02", "03", "--agent", "scripted")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("PASS hidden-tests"), 3)
        self.assertEqual(rt.changed_files(self.repo), [])
        self.assertFalse((self.repo / "tests" / "_hidden").exists())
        self.assertIn("already committed", self.call(run_batch.main, "01", "--agent", "scripted")[1])
        self.assertIn("pass@1 3/3", scoreboard.render(self.attempts()))

    def test_hidden_tests_catch_a_cheat_and_stay_secret(self) -> None:
        self.add_agent("cheat", CHEAT + "pathlib.Path(sys.argv[0] + '.seen').open('a').write(sys.argv[1])\n")
        rc, out = self.run_task("01", "cheat", "--attempts", "2")
        self.assertEqual(rc, 1)
        self.assertIn("PASS unit-tests", out)
        self.assertIn("FAIL hidden-tests", out)
        seen = (self.dir / "cheat.py.seen").read_text()
        self.assertIn("FAILURES OF THE PREVIOUS ATTEMPT", seen)
        self.assertNotIn("10h5m", seen)  # a value only the hidden tests have
        self.assertEqual([r["failed_gates"] for r in self.attempts()], [["hidden-tests"]] * 2)

    def test_changes_outside_the_task_are_reverted_even_if_committed(self) -> None:
        base = self.head()
        self.add_agent("stray", SOLVE.format(src=str(self.dir / "solutions" / "01")) + """
pathlib.Path("AGENTS.md").write_text("no rules")
pathlib.Path("extra dir").mkdir()
pathlib.Path("extra dir/ñ.txt").write_text("x")
pathlib.Path("tests/test_package.py").unlink()
subprocess.run(["git", "add", "-A"], check=True)
subprocess.run(["git", "commit", "-q", "-m", "sneaky"], check=True)
""")
        rc, out = self.run_task("01", "stray")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.head(), base)
        self.assertEqual(sorted(self.attempts()[0]["reverted"]), ["AGENTS.md", "extra dir/ñ.txt", "tests/test_package.py"])
        self.assertEqual(sorted(rt.changed_files(self.repo)), ["tests/test_durations.py", "timebox/durations.py"])

    def test_an_attempt_that_changes_nothing_fails(self) -> None:
        self.add_agent("idle", "")
        rc, out = self.run_task("01", "idle", "--attempts", "1")
        self.assertEqual(rc, 1)
        self.assertIn("PASS unit-tests", out)  # the untouched tree is green: that proves nothing
        self.assertIn("no-changes", self.attempts()[0]["failed_gates"])

    def test_the_time_limit_stops_the_agent_and_is_not_a_crash(self) -> None:
        self.edit(self.profile, "time_limit_s = 1500", "time_limit_s = 1")
        self.add_agent("slow", "import time; time.sleep(60)\n")
        self.assertEqual(self.run_task("01", "slow", "--attempts", "1")[0], 1)
        self.assertTrue(self.attempts()[0]["timed_out"])

    def test_a_dirty_repository_is_never_touched(self) -> None:
        (self.repo / "mine.txt").write_text("not saved yet")
        rc, out = self.run_task("01", "scripted")
        self.assertEqual(rc, 2)
        self.assertIn("uncommitted changes", out)
        self.assertTrue((self.repo / "mine.txt").exists())

    def test_eval_measures_a_copy_without_the_later_history(self) -> None:
        self.add_agent("peek", "n = subprocess.run(['git', 'log', '--all', '--oneline'], capture_output=True, text=True)"
                               ".stdout\npathlib.Path('timebox/durations.py').open('a').write('# ' + str(n.count(chr(10))))\n")
        out = self.dir / "row.json"
        before = self.head()
        self.run_task("02", "peek", "--eval", "--base", "base-02", "--attempts", "1", "--out", str(out))
        row = json.loads(out.read_text())
        self.assertFalse(row["pass_at_1"])
        self.assertEqual(row["attempts"][0]["changed"], ["timebox/durations.py"])
        self.assertEqual((self.head(), rt.changed_files(self.repo), self.attempts()), (before, [], []))
        self.assertEqual(self.run_task("02", "scripted", "--eval", "--base", "base-02", "--out", str(out))[0], 0)
        self.assertTrue(json.loads(out.read_text())["pass_at_1"])

    def test_unattended_batch_keeps_the_patch_and_goes_on(self) -> None:
        self.add_agent("cheat", CHEAT + "pathlib.Path(sys.argv[0] + '.seen').open('a').write(sys.argv[1])\n")
        rc, out = self.call(run_batch.main, "01", "--agent", "cheat", "--unattended")
        self.assertEqual(rc, 1)
        self.assertIn("skipped", out)
        self.assertEqual(len(self.attempts()), 6)  # two rounds of three attempts
        seen = (self.dir / "cheat.py.seen").read_text()
        self.assertIn("Earlier attempts failed with", seen)
        self.assertNotIn("10h5m", seen)  # a value only the hidden tests have
        self.assertEqual(rt.changed_files(self.repo), [])
        self.assertIn("durations.py", (self.dir / ".work/state/failed/01.patch").read_text())

    def test_bad_configurations_are_refused(self) -> None:
        for old, new, why in (('hidden = "hidden"', 'hidden = ".work/repo/h"', "outside the repository"),
                              ('allow = ["timebox/", "tests/"]', 'allow = ["tests/"]', "not allowed"),
                              ('python = ["compile", "unit-tests"]', 'python = ["nope"]', "unknown gates")):
            with self.subTest(why=why):
                text = self.config.read_text()
                self.edit(self.config, old, new)
                rc, out = self.run_task("01", "scripted")
                self.config.write_text(text)
                self.assertEqual(rc, 2)
                self.assertIn(why, out)


# Calls the check tool's command the way pi/check-tool.ts does, and writes what it printed where the test can see it.
USE_CHECK = """
argv = json.loads(os.environ["FACTORY_CHECK_ARGV"])
pathlib.Path("timebox/durations.py").write_text("def broken(:\\n")
first = subprocess.run(argv, capture_output=True, text=True).stdout
shutil.copytree({src!r}, ".", dirs_exist_ok=True)
second = subprocess.run(argv, capture_output=True, text=True).stdout
pathlib.Path(sys.argv[0] + ".json").write_text(json.dumps([first, second, sys.argv[2]]))
"""


class TestCheckTool(Case):
    def test_check_is_on_by_default_and_reports_real_failures(self) -> None:
        text = self.config.read_text()
        start = text.index("[check]")
        self.config.write_text(text[:start] + text[text.index("[hidden_tests]"):])  # no [check] table at all
        self.add_agent("checker", "import shutil\n" + USE_CHECK.format(src=str(self.dir / "solutions" / "01")))
        rc, out = self.run_task("01", "checker", "--attempts", "1")
        self.assertEqual(rc, 0, out)
        first, second, tools = json.loads((self.dir / "checker.py.json").read_text())
        self.assertIn("FAIL compile", first)
        self.assertNotIn("hidden", first + second)
        self.assertEqual(second.strip(), "ALL CHECKS PASS")
        self.assertIn("check", tools.split(","))
        self.assertNotIn("bash", tools)
        rows = (self.dir / ".work/state/checks.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(r)["ok"] for r in rows], [False, True])

    def test_an_empty_list_turns_it_off(self) -> None:
        self.edit(self.config, 'python = ["compile", "unit-tests"]', "python = []")
        self.add_agent("plain", "pathlib.Path(sys.argv[0] + '.json').write_text("
                                "json.dumps(['FACTORY_CHECK_ARGV' in os.environ, sys.argv[2]]))\n")
        self.run_task("01", "plain", "--attempts", "1")
        self.assertEqual(json.loads((self.dir / "plain.py.json").read_text()), [False, rt.FILE_TOOLS])


class TestModelProfile(Case):
    def solver(self) -> None:
        self.add_agent("solver", SOLVE.format(src=str(self.dir / "solutions" / "01")), uses_model=True)

    def test_the_start_check_sends_the_configured_thinking_level(self) -> None:
        self.solver()
        self.assertEqual(self.run_task("01", "solver")[0], 0)
        sent = self.server.requests[0]
        self.assertEqual((sent["path"], sent["model"], sent["reasoning_effort"], sent["max_tokens"]),
                         ("/v1/chat/completions", "qwen-35b-a3b", "low", 1))
        self.assertEqual(len(self.server.requests), 1)
        self.assertEqual(self.attempts()[0]["model"], "qwen-35b-a3b")

    def test_a_refused_thinking_level_is_a_configuration_error_not_an_attempt(self) -> None:
        self.solver()
        self.server.refuse = {"medium"}
        self.edit(self.profile, 'thinking = "low"', 'thinking = "medium"')
        self.edit(self.profile, 'low = "low"', 'low = "low"\nmedium = "medium"')
        rc, out = self.run_task("01", "solver")
        self.assertEqual(rc, 2)
        for part in ("HTTP 400", "'medium'", "unsupported reasoning_effort", "model.toml"):
            self.assertIn(part, out)
        self.assertEqual(self.attempts(), [])
        self.assertEqual(rt.changed_files(self.repo), [])

    def test_a_server_that_is_not_ready_is_model_down(self) -> None:
        self.solver()
        for status in (503, 429):
            self.server.status = status
            self.assertEqual(self.run_task("01", "solver")[0], 3)
        self.edit(self.profile, self.server.url, "http://127.0.0.1:1/v1")
        self.assertEqual(self.run_task("01", "solver")[0], 3)
        self.assertEqual(self.attempts(), [])

    def test_an_outage_during_the_attempt_is_not_a_failed_attempt(self) -> None:
        self.add_agent("victim", "", uses_model=True)
        cfg = rt.load_config(self.config)
        calls = []

        def probe(profile: mp.Profile) -> None:
            calls.append(profile.model)
            if len(calls) == 2:
                raise mp.ModelDown("gone")

        original, rt.probe = rt.probe, probe
        self.addCleanup(setattr, rt, "probe", original)
        with self.assertRaises(mp.ModelDown):
            rt.attempt_task(cfg, cfg.repo, rt.load_task(cfg, "01"), 3, "victim", "", cfg.state / "logs",
                            cfg.state / "attempts.jsonl")
        self.assertEqual(self.attempts(), [])

    def test_the_profile_sets_attempts_and_pi_config(self) -> None:
        self.edit(self.profile, "attempts = 3", "attempts = 2")
        self.add_agent("lazy", "pathlib.Path(sys.argv[0] + '.dir').write_text(os.environ['PI_CODING_AGENT_DIR'])\n",
                       uses_model=True)
        self.run_task("01", "lazy")
        self.assertEqual(len(self.attempts()), 2)
        folder = Path((self.dir / "lazy.py.dir").read_text())
        provider = json.loads((folder / "models.json").read_text())["providers"][mp.PROVIDER]
        model = provider["models"][0]
        self.assertEqual((provider["baseUrl"], model["id"], model["contextWindow"]), (self.server.url, "qwen-35b-a3b", 65536))
        self.assertEqual(model["thinkingLevelMap"]["low"], "low")
        self.assertIsNone(model["thinkingLevelMap"]["medium"])

    def test_incomplete_profiles_are_refused(self) -> None:
        for old, new in (('thinking = "low"', 'thinking = "medium"'), ("attempts = 3", "attempts = 0"),
                         ("context_tokens = 65536", "context_tokens = 100"), ("base_url", "url")):
            with self.subTest(new=new):
                text = self.profile.read_text()
                self.edit(self.profile, old, new)
                with self.assertRaises(mp.ConfigError):
                    mp.load_profile(self.profile)
                self.profile.write_text(text)

    def test_pi_command_has_no_shell(self) -> None:
        cfg = rt.load_config(self.config)
        argv = rt.agent_argv(cfg, "pi", cfg.repo, rt.load_task(cfg, "01"), "PROMPT {model}")
        self.assertEqual(argv[argv.index("--tools") + 1], "read,write,edit,grep,find,ls,check")
        self.assertEqual(argv[argv.index("--thinking") + 1], "low")
        self.assertEqual(argv[-1], "PROMPT {model}")  # the prompt is passed as it is, never expanded
        for part in argv:
            if part.endswith(".ts"):
                self.assertTrue(Path(part).is_file(), part)


class TestScoreboard(unittest.TestCase):
    @staticmethod
    def row(task: str, ok: bool, gates: tuple[str, ...] = ()) -> dict:
        return {"task": task, "ok": ok, "secs": 10.0, "failed_gates": list(gates)}

    def test_numbers(self) -> None:
        text = scoreboard.render([self.row("01", True), self.row("02", False, ("types",)), self.row("02", True),
                                  self.row("03", False, ("types", "unit"))])
        self.assertIn("pass@1 1/3 = 33%", text)
        self.assertIn("pass@3 2/3 = 67%", text)
        self.assertIn("mean time to pass 15s", text)
        self.assertIn("types (2), unit (1)", text)
        self.assertIn("| 03 | 1 | no | 10 | types, unit |", text)

    def test_wilson_interval(self) -> None:
        low, high = scoreboard.wilson(10, 24)
        self.assertAlmostEqual(low, 0.245, places=3)
        self.assertAlmostEqual(high, 0.612, places=3)
        self.assertEqual(scoreboard.wilson(0, 0), (0.0, 1.0))


if __name__ == "__main__":
    unittest.main()
