#!/usr/bin/env python3
"""Makes and stops the check's throwaway world, for `check.py` (which runs under a Python that has Playwright but not
Relate, so the world is made here, under the repo's `.venv`).

    .venv/bin/python tools/agents-check/world_cli.py make ROOT      prints the world as one JSON line
    .venv/bin/python tools/agents-check/world_cli.py stop JSON      stops `up` by its stop rule, prints one line

`make` is `tools/overnight-check/world.py`'s `make_world`, unchanged: two parts, notes that make the stand-in Claude
write a small function and its unittest."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO / "tools" / "overnight-check"), str(REPO / "src"), str(REPO / "tools" / "real-session")]

import world as world_mod  # noqa: E402
from gatekeeper.overnight.power import LID_LINE  # noqa: E402

PARTS = ["Add a greeting function", "Add a farewell function"]
NOTES = {PARTS[0]: "Add a function greet(name) that returns 'Hello, <name>!' in `pantry/greeting.py`, with a "
                   "unittest in `tests/test_greeting.py`.",
         PARTS[1]: "Add a function farewell(name) that returns 'Goodbye, <name>!' in `pantry/farewell.py`, with a "
                   "unittest in `tests/test_farewell.py`."}


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "make":
        made = world_mod.make_world(Path(argv[2]), PARTS, notes=NOTES)
        data = {k: (str(v) if isinstance(v, Path) else v) for k, v in made.items() if k != "remote"}
        data["lid_line"] = LID_LINE
        print(json.dumps(data))
        return 0
    if len(argv) == 3 and argv[1] == "stop":
        print(world_mod.stop_world(json.loads(Path(argv[2]).read_text(encoding="utf-8"))))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
