"""What the desktop app (desktop/, docs/desktop.md) asks Python.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.desktop homes

prints one JSON list: each home under the folder `start` keeps its homes in (`start.default_home`'s
parent) that has a `start.json`, as {project, person, copy_dir, home, port}, ordered by home name.
A home whose `start.json` cannot be read is left out.
"""

import json
import sys
from pathlib import Path

from .start import StartError, default_home, read_json, Home


def homes_root() -> Path:
    """The folder `start` keeps its homes in, taken from `start.default_home` itself."""
    return default_home(Path("project")).parent


def homes() -> list[dict]:
    root = homes_root()
    found = []
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return found
    for folder in folders:
        home = Home(folder)
        try:
            state = read_json(home.state)
        except (StartError, OSError):
            continue
        if not state:
            continue
        person = state.get("person")
        found.append({"project": state.get("project"), "person": person if isinstance(person, str) and person else None,
                      "copy_dir": str(home.copy), "home": str(home.root), "port": state.get("port")})
    return found


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["homes"]:
        print("usage: python -m gatekeeper.desktop homes", file=sys.stderr)
        return 2
    print(json.dumps(homes()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
