"""Durations as people write them: `1h30m`."""
import re

_DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?", re.ASCII)


def parse_duration(text: str) -> int:
    """Minutes in a text such as `1h30m`, `2h` or `45m`."""
    match = _DURATION.fullmatch(text.strip())
    if not match or not any(match.groups()):
        raise ValueError(f"not a duration: {text.strip()}")
    hours, minutes = (int(part or 0) for part in match.groups())
    return hours * 60 + minutes


def format_duration(minutes: int) -> str:
    """The text for a number of minutes: `90` is `1h30m`."""
    if minutes < 0:
        raise ValueError(f"negative duration: {minutes}")
    hours, rest = divmod(minutes, 60)
    return (f"{hours}h" if hours else "") + (f"{rest}m" if rest or not hours else "")
