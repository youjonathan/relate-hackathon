"""What the desktop app (desktop/, docs/desktop.md) asks Python.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.desktop homes

prints one JSON list, ordered by home name, of each home under the folder `start` keeps its homes in
(`start.default_home`'s parent), as {kind, project, person, copy_dir, home, port}:
  "start": the home has a `start.json` (the owner's machine, which `start` made); it has a person and a port.
  "join": no `start.json` but a `join.json` whose role is "joiner" (a machine that ran `join CODE`); it has
          no person (the page server starts without --person) and no port.
A home whose file cannot be read is left out.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.desktop people COPY_DIR

prints one JSON list, ordered by name, of the people the copy's slips name now (each person's newest
valid slip), as {person, form, github, github_id, github_key, fingerprint}: `form` is "passkey" or
"github"; the three github fields are null for a passkey person; `fingerprint` is the key's own
(`githubkeys.key_fingerprint` for a GitHub key, the passkey's for a passkey). The app starts its page
server as the person whose `github_key` is the app's own key. Nothing is written.
"""

import json
import sys
from pathlib import Path

from .copy import Copy, CopyError, load_slipbook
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
            joined = None if state else read_json(home.root / "join.json")
        except (StartError, OSError):
            continue
        if state:
            person = state.get("person")
            found.append({"kind": "start", "project": state.get("project"),
                          "person": person if isinstance(person, str) and person else None,
                          "copy_dir": str(home.copy), "home": str(home.root), "port": state.get("port")})
        elif joined and joined.get("role") == "joiner":
            found.append({"kind": "join", "project": joined.get("project"), "person": None,
                          "copy_dir": str(home.copy), "home": str(home.root), "port": None})
    return found


def people(copy_dir: str) -> list[dict]:
    """The copy's current person slips, by name (a helper's slip is not a person)."""
    copy = Copy.open(copy_dir)
    book, _errors = load_slipbook(copy)
    found = []
    for name in book.helpers():
        slip = book.current(name)
        if slip is None or not slip.is_person:
            continue
        github = slip.form == "github"
        found.append({"person": name, "form": slip.form,
                      "github": slip.github if github else None,
                      "github_id": slip.github_id if github else None,
                      "github_key": slip.github_key if github else None,
                      "fingerprint": slip.github_fingerprint if github else slip.passkey_fingerprint})
    return found


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["homes"]:
        print(json.dumps(homes()))
        return 0
    if len(argv) == 2 and argv[0] == "people":
        try:
            print(json.dumps(people(argv[1])))
        except CopyError as e:
            print(str(e), file=sys.stderr)
            return 1
        return 0
    print("usage: python -m gatekeeper.desktop homes | people COPY_DIR", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
