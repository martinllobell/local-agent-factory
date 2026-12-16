"""Factory guard: stop runaway chains of nested Python processes.

A test that runs the test suite calls itself forever and fills the sandbox's memory.
Every Python start increments a depth counter inherited by its children; past the
limit the process refuses to start, so a recursion stays at a few dozen processes.
"""
import os
import sys

_LIMIT = 6
_depth = int(os.environ.get("FACTORY_PYDEPTH", "0") or 0) + 1
if _depth > _LIMIT:
    sys.stderr.write(
        f"factory: refused to start Python nested {_depth} levels deep. "
        "A test is probably running the test suite or the checks, which calls itself forever.\n"
    )
    raise SystemExit(70)
os.environ["FACTORY_PYDEPTH"] = str(_depth)
