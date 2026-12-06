"""Which switches are on: `src/gatekeeper/app/switches.json`, with the names in `RELATE_SWITCHES_ON` (comma-separated) switched on for a run, as the page server reads them (`pageserver.switches`)."""
import json
import os
from pathlib import Path

FILE = Path(__file__).resolve().parent / "app" / "switches.json"
ENV = "RELATE_SWITCHES_ON"


def is_on(name: str) -> bool:
    if name in {s.strip() for s in os.environ.get(ENV, "").split(",") if s.strip()}:
        return True
    try:
        return json.loads(FILE.read_text(encoding="utf-8")).get(name, False) is True
    except (OSError, ValueError, AttributeError):
        return False
