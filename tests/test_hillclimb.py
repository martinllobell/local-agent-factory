"""The accept/reject arithmetic with made-up results, and the bookkeeping with a made-up runner. No model."""
import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "hillclimb"), str(ROOT / "tests")]
import hillclimb as hc  # noqa: E402
import test_repo_tasks  # noqa: E402

TRAIN = [f"a{i}" for i in range(12)]
TEST = [f"b{i}" for i in range(12)]


def made(train_passes: int, test_passes: int, reps: int = 3) -> hc.Results:
    """The first N cases of each split always pass, the others always fail."""
    out = {c: [int(i < train_passes)] * reps for i, c in enumerate(TRAIN)}
    return out | {c: [int(i < test_passes)] * reps for i, c in enumerate(TEST)}


class TestArithmetic(unittest.TestCase):
    def test_rate_is_the_mean_over_cases(self) -> None:
        self.assertAlmostEqual(hc.rate({"x": [1, 1, 0], "y": [0, 0, 0]}, ["x", "y"]), 1 / 3)

    def test_variance_by_hand(self) -> None:
        # x: p = (2 + 0.5) / 4 = 0.625; y: p = 0.5 / 4 = 0.125; each p(1 - p) / 3; the sum over 2 squared
        expected = (0.625 * 0.375 / 3 + 0.125 * 0.875 / 3) / 4
        self.assertAlmostEqual(hc.rate_variance({"x": [1, 1, 0], "y": [0, 0, 0]}, ["x", "y"]), expected)

    def test_noise_is_never_zero_and_shrinks_with_repetitions(self) -> None:
        few, many = made(6, 6, reps=3), made(6, 6, reps=12)
        a, b = hc.noise_floor(few, few, 0, TRAIN, 1.96), hc.noise_floor(many, many, 0, TRAIN, 1.96)
        self.assertGreater(a, 0)
        self.assertLess(b, a)

    def test_a_clear_gain_is_accepted(self) -> None:
        d = hc.decide(made(4, 4), made(4, 4), made(10, 8), TRAIN, TEST)
        self.assertEqual(d.verdict, "ACCEPT")
        self.assertAlmostEqual(d.train_gain, 0.5)
        self.assertAlmostEqual(d.test_gain, 4 / 12)

    def test_the_same_result_is_rejected(self) -> None:
        self.assertEqual(hc.decide(made(4, 4), made(4, 4), made(4, 4), TRAIN, TEST).verdict, "REJECT")

    def test_a_gain_inside_the_noise_is_rejected(self) -> None:
        d = hc.decide(made(4, 4), made(4, 4), made(5, 5), TRAIN, TEST)
        self.assertEqual(d.verdict, "REJECT")
        self.assertIn("noise", d.reason)
        self.assertLess(d.train_gain, d.noise)

    def test_a_gain_that_the_unchanged_control_also_showed_is_rejected(self) -> None:
        calm = hc.decide(made(4, 4), made(4, 4), made(8, 8), TRAIN, TEST)
        jumpy = hc.decide(made(4, 4), made(8, 4), made(8, 8), TRAIN, TEST)
        self.assertEqual((calm.verdict, jumpy.verdict), ("ACCEPT", "REJECT"))
        self.assertAlmostEqual(jumpy.noise, 4 / 12)

    def test_a_control_that_dropped_counts_as_noise_too(self) -> None:
        self.assertEqual(hc.decide(made(4, 4), made(0, 4), made(8, 8), TRAIN, TEST).verdict, "REJECT")

    def test_a_worse_held_out_split_is_rejected(self) -> None:
        d = hc.decide(made(4, 6), made(4, 6), made(12, 5), TRAIN, TEST)
        self.assertEqual(d.verdict, "REJECT")
        self.assertIn("held-out", d.reason)

    def test_an_unchanged_held_out_split_is_enough(self) -> None:
        self.assertEqual(hc.decide(made(4, 6), made(4, 6), made(12, 6), TRAIN, TEST).verdict, "ACCEPT")

    def test_incomplete_or_tiny_comparisons_are_refused(self) -> None:
        good = made(4, 4)
        hc.check_comparable({"v": good}, TRAIN, TEST, 3, 8)
        short = {**good, "a0": [1, 1]}
        for args in (({"v": short}, TRAIN, TEST, 3, 8), ({"v": good}, TRAIN[:3], TEST, 3, 8),
                     ({"v": good}, TRAIN, TRAIN, 3, 8), ({"v": {}}, TRAIN, TEST, 3, 8)):
            with self.assertRaises(hc.Problem):
                hc.check_comparable(*args)


class TestSplit(unittest.TestCase):
    CASES = [{"id": f"{g}{i}", "group": g} for g in "xy" for i in range(10)]

    def test_split_is_repeatable_complete_and_balanced_by_group(self) -> None:
        one, two = hc.draw_split(self.CASES, 0.5, 7), hc.draw_split(list(reversed(self.CASES)), 0.5, 7)
        self.assertEqual(one, two)
        self.assertEqual(sorted(one["train"] + one["test"]), sorted(c["id"] for c in self.CASES))
        self.assertEqual(sum(i.startswith("x") for i in one["test"]), 5)
        self.assertNotEqual(one, hc.draw_split(self.CASES, 0.5, 8))

    def test_repeated_ids_are_refused(self) -> None:
        with self.assertRaises(hc.Problem):
            hc.draw_split([{"id": "a"}, {"id": "a"}], 0.5, 1)


# Passes the cases whose number is below the one in the lever file; exit 3 when the file says "down".
RUNNER = """
import json, pathlib, sys
case, out = sys.argv[1], pathlib.Path(sys.argv[2])
lever = pathlib.Path("prompt.txt").read_text().strip()
if lever == "down":
    sys.exit(3)
ok = int(case[1:]) < int(lever)
out.write_text(json.dumps({"pass_at_1": ok, "attempts": [{"secs": 1}]}))
sys.exit(0 if ok else 1)
"""


class TestCommands(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        cases = [{"id": f"c{i}", "group": "odd" if i % 2 else "even"} for i in range(20)]
        (self.dir / "cases.json").write_text(json.dumps(cases))
        (self.dir / "runner.py").write_text(RUNNER)
        (self.dir / "prompt.txt").write_text("6")
        (self.dir / "setup.toml").write_text(
            'cases = "cases.json"\nsplit = "split.json"\nruns = "runs"\nledger = "ledger.jsonl"\nreps = 2\n'
            f'runner = ["{sys.executable}", "runner.py", "{{case}}", "{{out}}"]\n'
            'levers = ["prompt.txt"]\nharness = ["cases.json", "runner.py"]\n')

    def call(self, command: str, **options: str) -> tuple[int, str]:
        out = io.StringIO()
        argv = [command, "--config", str(self.dir / "setup.toml")] + [x for k, v in options.items() for x in (f"--{k}", v)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = hc.main(argv)
        return rc, out.getvalue()

    def measure(self, variant: str, lever: str) -> tuple[int, str]:
        (self.dir / "prompt.txt").write_text(lever)
        return self.call("run", variant=variant)

    def decide(self, candidate: str) -> tuple[int, str]:
        return self.call("decide", baseline="base", control="control", candidate=candidate, change="a test")

    def ready(self) -> None:
        self.assertEqual(self.call("split")[0], 0)
        self.assertEqual(self.measure("base", "6")[0], 0)
        self.assertEqual(self.measure("control", "6")[0], 0)

    def test_every_decision_goes_to_the_ledger(self) -> None:
        self.ready()
        self.measure("good", "20")
        self.measure("flat", "7")
        self.assertEqual(self.decide("good")[0], 0)
        self.assertEqual(self.decide("flat")[0], 1)
        rows = [json.loads(ln) for ln in (self.dir / "ledger.jsonl").read_text().splitlines()]
        self.assertEqual([(r["candidate"], r["verdict"], r["test_looks"]) for r in rows],
                         [("good", "ACCEPT", 1), ("flat", "REJECT", 2)])
        self.assertEqual(rows[0]["changed_files"], ["prompt.txt"])
        self.assertEqual(len(self.call("ledger")[1].splitlines()), 3)
        self.assertEqual((self.dir / "runs/good/levers/prompt.txt").read_text(), "20")

    def test_the_split_is_drawn_once_and_before_any_run(self) -> None:
        self.assertEqual(self.measure("early", "6")[0], 2)
        self.assertEqual(self.call("split")[0], 0)
        self.assertEqual(self.call("split")[0], 2)

    def test_a_model_that_is_down_is_not_a_failed_case(self) -> None:
        self.call("split")
        rc, out = self.measure("down", "down")
        self.assertEqual(rc, 2)
        self.assertIn("no result", out)
        self.assertFalse((self.dir / "runs/down/results.jsonl").exists())

    def test_a_cut_run_resumes_and_a_changed_one_is_refused(self) -> None:
        self.ready()
        results = self.dir / "runs/base/results.jsonl"
        full = results.read_text().splitlines()
        results.write_text("\n".join(full[:15]) + "\n")
        self.assertIn("25 runs to go", self.measure("base", "6")[1])
        self.assertEqual(len(results.read_text().splitlines()), len(full))
        self.assertEqual(self.measure("base", "7")[0], 2)

    def test_a_changed_harness_or_an_unchanged_candidate_is_refused(self) -> None:
        self.ready()
        self.measure("same", "6")
        self.assertIn("changes nothing", self.decide("same")[1])
        (self.dir / "runner.py").write_text(RUNNER + "# edited\n")
        self.measure("new", "20")
        self.assertIn("measure the baseline again", self.decide("new")[1])
        self.assertFalse((self.dir / "ledger.jsonl").exists())

    def test_noise_says_when_there_is_no_room_left(self) -> None:
        self.call("split")
        self.measure("base", "20")
        self.measure("control", "20")
        self.assertIn("can't show an improvement", self.call("noise", baseline="base", control="control")[1])

    def test_failures_lists_train_cases_only(self) -> None:
        self.ready()
        split = json.loads((self.dir / "split.json").read_text())
        listed = {ln.split("\t")[0] for ln in self.call("failures", variant="base")[1].splitlines()}
        self.assertEqual(listed, {c for c in split["train"] if int(c[1:]) >= 6})


class TestExample(test_repo_tasks.Case):
    def test_the_example_setup_runs_with_the_scripted_agent(self) -> None:
        s = hc.load_setup(ROOT / "tools" / "hillclimb" / "example.toml")
        self.assertIn("run_task.py", " ".join(hc.fingerprint(s.harness, s.folder)))
        runner = [str(self.config) if part.endswith("factory.toml") else part for part in s.runner]
        s = replace(s, split=self.dir / "split.json", runs=self.dir / "runs", ledger=self.dir / "ledger.jsonl",
                    runner=[*runner, "--agent", "scripted"])
        args = argparse.Namespace(variant="base")
        with contextlib.redirect_stdout(io.StringIO()):
            hc.cmd_split(s, args)
            hc.cmd_run(s, args)
        self.assertEqual(hc.load_results(s, "base"), {"01": [1, 1, 1], "02": [1, 1, 1], "03": [1, 1, 1]})


if __name__ == "__main__":
    unittest.main()
