"""What a page server needs to know about a judge's copy, read from the files beside it and nothing else.

Kept apart from `judgepath` because the gatekeeper reaches the page server's writes (`appwrites`), and `judgepath`
reaches the GitHub code (`githubkeys`), which the gatekeeper must never import (tests/test_githubkeys.py).
"""

from __future__ import annotations

import json
from pathlib import Path

JUDGE_FILE = "judge.json"           # in the home, beside `start.json`

# stand-in words (picks page)
NO_CONFIRM = ("To confirm changes, sign in with GitHub first (File menu). Then choose Start a project (File menu), "
              "press Try the example again and pick a new folder name.")


def read(copy_dir) -> dict | None:
    """The home's judge.json when the copy is a judge's copy (its start.json says so), else None."""
    home = Path(copy_dir).parent
    try:
        state = json.loads((home / "start.json").read_text(encoding="utf-8"))
        data = json.loads((home / JUDGE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or state.get("judge") is not True or not isinstance(data, dict):
        return None
    return data


def is_owned_copy(copy_dir) -> bool:
    """A judge's copy the judge owns (`make_owned`: judge.json says `owned`), not the played viewer copy."""
    data = read(copy_dir)
    return data is not None and data.get("owned") is True


def no_person_words(copy_dir, usual: str) -> str:
    """What a page server with no person says: NO_CONFIRM on a judge's own copy (a judge cannot start the server with
    `--person`), `usual` on any other copy."""
    return NO_CONFIRM if is_owned_copy(copy_dir) else usual
