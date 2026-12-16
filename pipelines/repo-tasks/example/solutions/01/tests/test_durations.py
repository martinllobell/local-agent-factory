import unittest

from timebox.durations import parse_duration


class TestParseDuration(unittest.TestCase):
    def test_hours_and_minutes(self) -> None:
        for text, minutes in {"45m": 45, "2h": 120, "1h30m": 90, "90m": 90}.items():
            with self.subTest(text=text):
                self.assertEqual(parse_duration(text), minutes)

    def test_spaces_around_are_ignored(self) -> None:
        self.assertEqual(parse_duration(" 10m "), 10)

    def test_anything_else_is_rejected(self) -> None:
        for text in ("", "90", "30m1h", "-5m", "10s"):
            with self.subTest(text=text), self.assertRaises(ValueError) as caught:
                parse_duration(text)
            self.assertIn(text, str(caught.exception))
