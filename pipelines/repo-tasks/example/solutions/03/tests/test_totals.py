import subprocess
import sys
import unittest

from timebox.totals import totals


class TestTotals(unittest.TestCase):
    def test_adds_up_and_orders(self) -> None:
        self.assertEqual(totals(["review 1h", "write 45m", "review 15m"]), [("review", 75), ("write", 45)])

    def test_same_total_is_alphabetical(self) -> None:
        self.assertEqual(totals(["b 5m", "a 5m"]), [("a", 5), ("b", 5)])

    def test_label_with_spaces_and_ignored_lines(self) -> None:
        self.assertEqual(totals(["# today", "", "code review 20m"]), [("code review", 20)])

    def test_bad_line_says_where(self) -> None:
        with self.assertRaisesRegex(ValueError, "^line 2: "):
            totals(["# today", "review soon"])

    def test_command(self) -> None:
        done = subprocess.run([sys.executable, "-m", "timebox"], input="review 1h\nwrite 45m\nreview 15m\n",
                              text=True, capture_output=True, timeout=20)
        self.assertEqual(done.stdout, "1h15m  review\n45m  write\n")
