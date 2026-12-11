"""What the desktop app (desktop/, docs/desktop.md) asks Python.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.desktop homes

prints one JSON list, ordered by home name, of each home under the folder `start` keeps its homes in
(`start.default_home`'s parent), as {kind, project, person, copy_dir, home, port}:
  "start": the home has a `start.json` (the owner's machine, which `start` made); it has a person and a port.
  "judge": a `start.json` that says `"judge": true` (made by the judge's path, `gatekeeper.judgepath`): a played copy
          of the saved example with no person and no port; the app opens it on Product and asks for no sign-in.
  "join": no `start.json` but a `join.json` whose role is "joiner" (a machine that ran `join CODE`); it has
          no person (the page server starts without --person) and no port.
  A judge home also has `owned` (true when the judge owns the copy, `judgepath.is_owned_copy`) and, when owned, `person` is the
  judge's person name only if they hold a GitHub person slip (`judgepath.owned_person`), else null: the app starts the page
  server with `--person <person>` and runs the usual person check for an owned copy.
A home whose file cannot be read is left out.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.desktop people COPY_DIR

prints one JSON list, ordered by name, of the people the copy's slips name now (each person's newest
valid slip), as {person, form, github, github_id, github_key, fingerprint}: `form` is "passkey" or
"github"; the three github fields are null for a passkey person; `fingerprint` is the key's own
(`githubkeys.key_fingerprint` for a GitHub key, the passkey's for a passkey). The app starts its page
server as the person whose `github_key` is the app's own key. Nothing is written.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.desktop release HOME

prints one JSON object, {"team", "have", "owner", "behind", "quiet", "words"}, for a home folder (`teamrelease.status`): `team`
is the owner laptop's release marker (null when there is none that checks), `have` this kit's release, `owner` is true
for the owner's own home (never behind), `behind` is team set, not the same release as `have`, and `owner` false, `quiet`
is true when no AI helper is mid-step on this laptop, `words` is "Your team is on ...: Update" when behind, else "".
Nothing is written but the home's `release-seen.json` (the newest marker time taken from each laptop). Always on.

The join paths (switch `join_paths`) add four more, each printing one JSON value:
  `switches`: `switches.all_on()` (no copy folder).
  `parse-line` (the pasted text on stdin, at most 4096 bytes): {"ok": true, code, github, person, copy, owner} or
          {"ok": false, "reason"}; exit 0 either way (`invitecodes.parse_join_line`).
  `invites LOGIN [--project DIR | --repo URL]`: {"on", "shared", "invites"[, "reason"]}: with `--project` (read through
          its `origin`) or `--repo`, the invites on that repo's records branches for that GitHub login, read with this
          laptop's own git (`shared` is null; a `reason` in plain words when the repo cannot be read); without, the invites
          published in the no-project home's shared folder; with the switch off nothing is made and nothing is listed.
  `set-aside HOME`: for a join the person refused in the app: moves a joiner home's `copy/` and `join.json` aside
          (never deletes), only when its own helper slip is not installed and its `up` is not running.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import invitecodes, judgepath, share, sshkeys, switches, teamrelease
from .copy import Copy, CopyError, load_slipbook
from .start import TEAM_KINDS, StartError, default_home, read_json, Home, up_pid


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
            judge = state.get("judge") is True
            owned = judge and judgepath.is_owned_copy(home.copy)
            if owned:   # the judge owns it: the page server runs as their person when they hold a GitHub person slip, else with none
                person = judgepath.owned_person(home.copy)
            entry = {"kind": "judge" if judge else "start", "project": state.get("project"),
                     "person": person if isinstance(person, str) and person else None,
                     "copy_dir": str(home.copy), "home": str(home.root), "port": state.get("port")}
            if judge:
                entry["owned"] = owned
            found.append(entry)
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


def parse_line(raw: bytes) -> dict:
    """The pasted text (as bytes, at most `LINE_MAX` + 1 read) as `parse_join_line` reads it, never raising."""
    try:
        if len(raw) > invitecodes.LINE_MAX:
            raise invitecodes.JoinError(invitecodes.LINE_WORDS["long"])
        found = invitecodes.parse_join_line(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return {"ok": False, "reason": invitecodes.LINE_WORDS["chars"]}
    except invitecodes.JoinError as e:
        return {"ok": False, "reason": str(e)}
    return {"ok": True, **found}


def invites(login: str, project: str | None = None, repo: str | None = None) -> dict:
    """The invites for `login`: with `project` (a folder, read through its `origin`) or `repo` (an address), the ones on
    the records branches of that repo, read with this laptop's own git (`share.find_invites`); without, the ones in the
    no-project home's shared folder. Nothing is made with the switch off."""
    if not switches.is_on("join_paths"):
        return {"on": False, "shared": None, "invites": []}
    if project or repo:
        if not sshkeys.is_login(login):
            return {"on": True, "shared": None, "invites": [], "reason": invitecodes.LINE_WORDS["login"].format(login=login)}
        try:
            return {"on": True, "shared": None, "invites": share.find_invites(login, project=project, repo_url=repo)}
        except share.ShareError as e:
            return {"on": True, "shared": None, "invites": [], "reason": str(e)}
    home = invitecodes.projectless_home()
    shared = home / "shared"
    if not shared.is_dir():
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        shared.mkdir(exist_ok=True)
    if not sshkeys.is_login(login):
        return {"on": True, "shared": str(shared), "invites": [], "reason": invitecodes.LINE_WORDS["login"].format(login=login)}
    kinds_sha = hashlib.sha256(TEAM_KINDS.read_bytes()).hexdigest()
    return {"on": True, "shared": str(shared), "invites": invitecodes.find_invites(shared, login, kinds_sha)}


# stand-in words (picks page): every "reason" line `set_aside` answers below
def set_aside(folder: str) -> dict:
    """Move a refused join out of the way: `copy/` to `copy.set-aside-<UTC>/` and `join.json` to
    `join.set-aside-<same>.json`. Only a joiner home that is a direct child of the homes folder, whose own
    helper slip is not installed and whose `up` is not running; nothing is deleted, `shared/` is not touched."""
    try:
        root = Path(folder).resolve()
        if root.parent != homes_root().resolve() or not root.is_dir():
            return {"ok": False, "reason": "That is not one of this app's homes."}
        home = Home(root)
        try:
            joined = read_json(root / "join.json")
        except StartError:
            return {"ok": False, "reason": "That home's join.json cannot be read; nothing was moved."}
        if not joined or joined.get("role") != "joiner":
            return {"ok": False, "reason": "That home is not a machine that joined; nothing was moved."}
        if home.state.exists():
            return {"ok": False, "reason": "That home is an owner's; nothing was moved."}
        if up_pid(home.copy) is not None:
            return {"ok": False, "reason": "That home's up is still running; nothing was moved."}
        helper = joined.get("helper")
        if home.copy.is_dir():
            try:
                book, _errors = load_slipbook(Copy.open(home.copy))
            except CopyError:
                book = None   # a copy that does not open holds no slip
            if book is not None and isinstance(helper, str) and book.current(helper) is not None:
                return {"ok": False, "reason": "The owner's slip is already installed there; nothing was moved."}
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        moved = []
        for old, new in ((home.copy, root / f"copy.set-aside-{stamp}"), (root / "join.json", root / f"join.set-aside-{stamp}.json")):
            if os.path.lexists(old):
                if os.path.lexists(new):
                    return {"ok": False, "reason": "A set-aside of that name is already there; try again.", "moved": moved}
                os.rename(old, new)
                moved.append(str(new))
        return {"ok": True, "moved": moved}
    except OSError as e:
        return {"ok": False, "reason": f"Could not move it ({e.strerror})."}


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
    if argv == ["switches"]:
        print(json.dumps(switches.all_on()))
        return 0
    if argv == ["parse-line"]:
        print(json.dumps(parse_line(sys.stdin.buffer.read(invitecodes.LINE_MAX + 1))))
        return 0
    if len(argv) >= 2 and argv[0] == "invites":
        rest = argv[2:]
        if rest and not (len(rest) == 2 and rest[0] in ("--project", "--repo")):
            print("usage: python -m gatekeeper.desktop invites LOGIN [--project DIR | --repo URL]", file=sys.stderr)
            return 2
        extra = {rest[0][2:]: rest[1]} if rest else {}
        print(json.dumps(invites(argv[1], **extra), default=str))   # an invite's "file" is a Path (or text, from a repo)
        return 0
    if len(argv) == 2 and argv[0] == "release":
        print(json.dumps(teamrelease.status(argv[1])))
        return 0
    if len(argv) == 2 and argv[0] == "set-aside":
        print(json.dumps(set_aside(argv[1])))
        return 0
    print("usage: python -m gatekeeper.desktop homes | people COPY_DIR | switches | parse-line | invites LOGIN [--project DIR | --repo URL] | release HOME | set-aside HOME",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
