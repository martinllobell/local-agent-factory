# Format a duration

Gates: python

## Goal
The opposite of `parse_duration`: show minutes the way a person writes them.

## Files (you may create or edit only these)
- `timebox/durations.py`
- `tests/test_durations.py`

## Interface
```python
def format_duration(minutes: int) -> str: ...
```

## Acceptance
- `format_duration(90)` returns `"1h30m"`; `format_duration(120)` returns `"2h"`; `format_duration(45)` returns `"45m"`.
- `format_duration(0)` returns `"0m"`.
- A negative number raises `ValueError`.
- For every `n` from 0 up, `parse_duration(format_duration(n))` returns `n`.

## Notes
- Keep `parse_duration` as it is.
