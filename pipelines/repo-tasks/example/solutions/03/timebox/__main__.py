"""`python3 -m timebox`: read a time log from the input and print the total per label."""
import sys

from timebox.durations import format_duration
from timebox.totals import totals


def main() -> int:
    """Print one line per label; 1 when a line can't be read."""
    try:
        rows = totals(sys.stdin)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    for label, minutes in rows:
        print(f"{format_duration(minutes)}  {label}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
