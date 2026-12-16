import unittest

from timebox.durations import format_duration, parse_duration


class TestHiddenFormat(unittest.TestCase):
    def test_other_values(self) -> None:
        for minutes, text in {1: "1m", 59: "59m", 60: "1h", 61: "1h1m", 1500: "25h"}.items():
            with self.subTest(minutes=minutes):
                self.assertEqual(format_duration(minutes), text)

    def test_round_trip(self) -> None:
        for n in range(0, 2000, 7):
            self.assertEqual(parse_duration(format_duration(n)), n)

    def test_negative(self) -> None:
        with self.assertRaises(ValueError):
            format_duration(-1)
