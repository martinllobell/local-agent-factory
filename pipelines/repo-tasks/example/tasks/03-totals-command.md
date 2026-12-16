# Add the totals command

Gates: python

## Goal
`python3 -m timebox` reads a time log from its input and prints the total per label.

## Files (you may create or edit only these)
- `timebox/__main__.py`
- `timebox/totals.py`
- `tests/test_totals.py`

## Interface
```python
# timebox/totals.py
def totals(lines: Iterable[str]) -> list[tuple[str, int]]: ...   # (label, minutes)
```

## Acceptance
- Each line is a label and a duration separated by spaces: `review 1h30m`. A label may contain spaces: in
  `code review 20m` the label is `code review`.
- Blank lines and lines starting with `#` are ignored.
- Labels are ordered by total, largest first; labels with the same total are in alphabetical order.
- With the input lines `review 1h`, `write 45m`, `review 15m`, the command prints `1h15m  review` and `45m  write`,
  one per line, with two spaces between the total and the label.
- A line with no label or a bad duration makes the command print `line N: ` and the reason on stderr (N counts from 1,
  ignored lines included) and exit with code 1.

## Notes
- Use `parse_duration` and `format_duration` from `timebox/durations.py`. `totals` raises `ValueError("line N: ...")`.
