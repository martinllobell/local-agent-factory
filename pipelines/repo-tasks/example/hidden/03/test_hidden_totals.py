import subprocess
import sys
import unittest


def run(text: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "timebox"], input=text, text=True, capture_output=True, timeout=20)


class TestHiddenTotals(unittest.TestCase):
    def test_order_labels_and_ignored_lines(self) -> None:
        done = run("# monday\nb 30m\n\na 30m\ncode review 20m\ncode review 25m\n")
        self.assertEqual(done.stdout, "45m  code review\n30m  a\n30m  b\n")
        self.assertEqual(done.returncode, 0)

    def test_bad_line_is_named(self) -> None:
        for text, line in {"a 10m\n\nb ten\n": "line 3: ", "10m\n": "line 1: "}.items():
            with self.subTest(text=text):
                done = run(text)
                self.assertEqual(done.returncode, 1)
                self.assertIn(line, done.stderr)
                self.assertNotIn("Traceback", done.stderr)

    def test_empty_input(self) -> None:
        done = run("")
        self.assertEqual((done.returncode, done.stdout), (0, ""))
