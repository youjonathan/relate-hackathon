"""The screens' switches: `app/switches.json` (a name to true or false), with the names in `RELATE_SWITCHES_ON`
(comma-separated) turned on for one run. A file that cannot be read or is not a name-to-true/false object switches
nothing on. Standard library only; `pageserver.switches()` answers `GET /api/switches` with `read()`."""

import json
import os
from pathlib import Path

FILE = Path(__file__).resolve().parent / "app" / "switches.json"   # the one place a screen is switched on
ENV = "RELATE_SWITCHES_ON"


def read() -> dict:
    """Each switch: the file's value (only `true` is on), with the names in the environment variable turned on."""
    try:
        found = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    out = {k: v is True for k, v in found.items()} if isinstance(found, dict) else {}
    for name in os.environ.get(ENV, "").split(","):
        if name.strip():
            out[name.strip()] = True
    return out


def on(name: str) -> bool:
    """True when the named switch is on."""
    return read().get(name, False) is True
