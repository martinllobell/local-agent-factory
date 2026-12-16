"""Totals per label of a time log."""
from collections import Counter
from collections.abc import Iterable

from timebox.durations import parse_duration


def totals(lines: Iterable[str]) -> list[tuple[str, int]]:
    """(label, minutes) per label, largest total first."""
    found: Counter[str] = Counter()
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        label, _, duration = text.rpartition(" ")
        if not label.strip():
            raise ValueError(f"line {number}: expected a label and a duration, got {text}")
        try:
            found[label.strip()] += parse_duration(duration)
        except ValueError as e:
            raise ValueError(f"line {number}: {e}") from e
    return sorted(found.items(), key=lambda item: (-item[1], item[0]))
