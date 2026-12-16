import unittest

from timebox.durations import parse_duration


class TestHiddenParse(unittest.TestCase):
    def test_other_values(self) -> None:
        for text, minutes in {"0m": 0, "10h5m": 605, "1h90m": 150, "\t3h\n": 180}.items():
            with self.subTest(text=text):
                self.assertEqual(parse_duration(text), minutes)

    def test_rejects(self) -> None:
        for text in ("", "  ", "h", "1h30", "1m2m", "1h 30m", "1.5h", "+5m", "m5"):
            with self.subTest(text=text), self.assertRaises(ValueError) as caught:
                parse_duration(text)
            self.assertIn(text.strip(), str(caught.exception))
