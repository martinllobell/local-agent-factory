# Parse a duration

Gates: python

## Goal
Turn a short text such as `1h30m` into a number of minutes. Everything else in the project builds on it.

## Files (you may create or edit only these)
- `timebox/durations.py`
- `tests/test_durations.py`

## Interface
```python
def parse_duration(text: str) -> int: ...
```

## Acceptance
- `parse_duration("45m")` returns `45`; `parse_duration("2h")` returns `120`; `parse_duration("1h30m")` returns `90`.
- Spaces around the text are ignored: `parse_duration(" 10m ")` returns `10`.
- Hours come before minutes, each part at most once, and minutes may be 60 or more: `parse_duration("90m")` returns `90`.
- An empty text, a number with no unit (`"90"`), a wrong order (`"30m1h"`), a sign (`"-5m"`) or any other unit
  (`"10s"`) raises `ValueError`, and its message contains the text.

## Notes
- Write one test per acceptance line.
