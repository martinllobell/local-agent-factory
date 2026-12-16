"""The parts of core/bin/factory that don't need the container.

This is not the factory's self-test. The guardrails (users, network, hidden tests, memory caps) are checked by
`factory selftest`, which only runs inside the container.
"""
import importlib.machinery
import importlib.util
import json
import re
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_factory() -> types.ModuleType:
    """Import the orchestrator; it looks up the container's users when it loads, so those are faked here."""
    loader = importlib.machinery.SourceFileLoader("factory", str(ROOT / "core" / "bin" / "factory"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("factory", loader))
    user, group = types.SimpleNamespace(pw_uid=1000, pw_gid=1000), types.SimpleNamespace(gr_gid=1002)
    with mock.patch("pwd.getpwnam", return_value=user), mock.patch("grp.getgrnam", return_value=group):
        loader.exec_module(module)
    return module


fab = load_factory()


class TestOrchestrator(unittest.TestCase):
    def test_time_scale_never_shortens_or_removes_a_limit(self) -> None:
        values = {None: 1, "abc": 1, "nan": 1, "0.2": 1, "4": 4, "50": 20}
        self.assertEqual({v: fab.time_scale(v) for v in values}, values)

    def test_waits_are_clamped(self) -> None:
        values = {"15": 900, None: 600, "x": 600, "0": 60, "9999": 240 * 60}
        self.assertEqual({v: fab.env_minutes(v, 10) for v in values}, values)

    def test_loops_are_spotted(self) -> None:
        guard = fab.LoopGuard()
        self.assertEqual([guard.tool("bash", {"command": "ls"}) for _ in range(4)], [False, False, False, True])
        guard = fab.LoopGuard()
        self.assertFalse(any(guard.tool("bash", {"command": f"echo {i}"}) for i in range(10)))

    def test_a_regression_does_not_hide_tests_that_failed_twice(self) -> None:
        many = ["a", "b"] + [f"x{i}" for i in range(30)]
        self.assertTrue(fab.persistent_failures(many, ["a", "b"]))
        self.assertFalse(fab.persistent_failures(["c"], ["a", "b"]))
        self.assertFalse(fab.persistent_failures(["a"], []))

    def test_cached_tokens_count_as_context(self) -> None:
        self.assertEqual(fab.context_used({"input": 7, "cacheRead": 100, "cacheWrite": 3}), 110)
        self.assertEqual(fab.context_used(None), 0)

    def test_a_judge_that_did_not_answer_is_an_error_never_a_pass(self) -> None:
        good = fab.judge_result([json.dumps({"type": "result", "subtype": "success", "is_error": False,
                                             "result": "VERDICT: PASS"})])
        limit = fab.judge_result([json.dumps({"type": "result", "subtype": "success", "is_error": True,
                                              "result": "usage limit reached"})])
        nothing = fab.judge_result(["garbage", ""])
        self.assertEqual((good["text"], good["error"]), ("VERDICT: PASS", None))
        self.assertEqual((limit["text"], limit["error"]), ("", "usage limit reached"))
        self.assertTrue(nothing["error"])

    def test_the_judge_token_is_not_on_the_command_line_and_the_judge_only_reads(self) -> None:
        cmd, env = fab.judge_cmd("system"), fab.judge_env("SECRET", "tag")
        self.assertNotIn("SECRET", " ".join(cmd))
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "SECRET")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Grep,Glob")

    def test_auditor_claims_need_a_real_quote(self) -> None:
        kept, dropped = fab.verified_contradictions(
            "CONTRADICTION: test_a | wants 1 | QUOTE: `2` archer\nCONTRADICTION: test_b | 5 lives | QUOTE: five lives",
            ["the menu: `1` guardian, `2`\n  archer"])
        self.assertEqual((len(kept), dropped), (1, 1))

    def test_tests_that_run_the_suite_are_spotted(self) -> None:
        self.assertTrue(fab.RECURSE.search('subprocess.run([sys.executable, "-m", "pytest"])'))
        self.assertFalse(fab.RECURSE.search('subprocess.run([sys.executable, "-m", "mypkg"])'))

    def test_every_role_has_its_prompt_and_the_limits_text_matches_the_code(self) -> None:
        roles = ROOT / "core" / "roles"
        for role in [*fab.ROLE, "judge", "limits"]:
            self.assertTrue((roles / f"{role}.md").is_file(), role)
        stated = re.search(r"capped at ([\d,]+) tokens", (roles / "limits.md").read_text(encoding="utf-8"))
        self.assertEqual(int(stated.group(1).replace(",", "")), fab.CTX_LIMIT)

    def test_protected_paths(self) -> None:
        self.assertTrue(fab.inside("tests/test_a.py", "tests/"))
        self.assertFalse(fab.inside("tests_extra/a.py", "tests/"))
        self.assertEqual(fab.ROLE["coder"]["deny"], fab.PROTECTED)
        self.assertEqual(fab.ROLE["reviewer"]["deny"], ["*"])

    def test_report_from_state_alone(self) -> None:
        text = fab.render_report("demo", {"started": 1000, "ended": 4000, "night": True, "phase": "done", "model": "m",
                                          "tasks": {"01-a": {"status": "done", "secs": 900},
                                                    "02-b": {"status": "skipped", "last_gate": "checks.sh red"}},
                                          "events": [{"t": 1100, "kind": "night", "text": "02-b skipped"}]})
        for part in ("night run", "1 of 2 task(s) done, 1 skipped", "last failure: checks.sh red", "Decisions taken for you"):
            self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
