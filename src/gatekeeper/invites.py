"""The contract for "Invite a teammate" (the switch `invite`): what the page server, Talk and the side bar read and do.
It reuses the code `join` makes its invites with (`invitecodes.py`), so an invite made here is the one `join invite` makes before it waits and
`join invite --name NAME` finishes. Nothing here holds or opens a key; the key-id check, the GitHub fingerprint
check and the passphrase stay in Terminal (docs/join.md)."""

import os
import secrets
from pathlib import Path

from . import invitecodes, sshkeys
from .copy import Copy, CopyError
from .invitecodes import StartError


class InviteError(Exception):
    """A refusal, in one plain line a person can read as it is."""


class InviteTaken(InviteError):
    """A refusal because of what is already there (a name in use, a laptop that is not the owner's): the page
    answers 409; any other InviteError is a 422."""


# ---- the words (the owner picks the wording later) ----------------------------------------------------

NOT_OWNER = "This laptop is not the owner's, so it cannot make an invite."                                   # stand-in
COPY_UNREADABLE = "This laptop's copy cannot be read, so it cannot make an invite."                         # stand-in
NAME_NEEDED = "Give the invite a name."                                                                     # stand-in
NEEDS_GITHUB = "A person name goes with a GitHub login; give both or neither."                              # stand-in
NOT_LOGIN = "{github!r} is not a GitHub login (1 to 39 letters, digits and single hyphens)."                # stand-in
KEY_MISSING = "This laptop's owner key is missing, so it cannot make an invite."                            # stand-in
BAD_PERSON = ("{person!r} is not a name a person can have here: lowercase letters, digits and hyphens, "
              "starting with a letter, at most {max} characters.")                                          # stand-in
PERSON_TAKEN = "The name {person} is already used by a person or laptop here."                              # stand-in
BAD_NAME = ("A name is lowercase letters, digits and hyphens, starting with a letter, "
            "at most {max} characters.")                                                                    # stand-in
NAME_TAKEN = "The name {name} is already used by a laptop here."                                            # stand-in
PROBLEM_WRONG_LOGIN = ("This invite is for the GitHub login {expected}, but the request names {got}, so it "
                       "cannot be admitted. Delete the request and ask them to run join again.")            # stand-in
PROBLEM_NO_LOGIN = ("This invite is for the GitHub login {expected}, but the request names no GitHub login, "
                    "so it cannot be admitted. Delete the request and ask them to run join again.")         # stand-in


def owner_home(copy_dir) -> Path | None:
    """The owner's home for this copy: the folder that holds `start.json` and `join.json`, which is the parent of
    the copy folder `copy_dir`. None when this laptop is not the owner's (no `start.json` there, or it does not name
    this copy)."""
    try:
        copy = Path(copy_dir).resolve()
        saved = invitecodes.read_json(copy.parent / "start.json")
        if saved is None or not isinstance(saved.get("copy_dir"), str):
            return None
        return copy.parent if Path(saved["copy_dir"]).resolve() == copy else None
    except (OSError, TypeError, ValueError, StartError):
        return None


def _owner(home) -> tuple[invitecodes.JoinHome, dict, Copy]:
    home = invitecodes.JoinHome(Path(home))
    try:
        saved = invitecodes.read_json(home.state)
        if saved is None:
            raise InviteTaken(NOT_OWNER)
        copy = Copy.open(home.copy)
    except StartError:
        raise InviteTaken(NOT_OWNER) from None
    except CopyError:
        raise InviteTaken(COPY_UNREADABLE) from None
    return home, saved, copy


def make(home, name, github=None, person=None) -> dict:
    """Make an invite exactly as `join invite` does before it waits (written into `<home>/join.json`) and answer
    `{"name", "code", "line", "made_at"}`. `line` is `invitecodes.script_line()` + " " + `code`, plus
    ` --github LOGIN --person NAME` when `github` is given (`person` defaults to `name`). Raises InviteError with one
    plain line when it cannot be made (a name in use, a bad name, no owner key).

    With `github` and no `person`, `name` is the person's name, and a person cannot share a name with the copy
    that carries her (`join` refuses it), so the copy is named as `start` names a new person's laptop, `<name>-laptop`: `name` in the answer is the
    copy's name, the one `join invite --name NAME` takes."""
    home, saved, copy = _owner(home)
    if not isinstance(name, str) or not name.strip():
        raise InviteError(NAME_NEEDED)
    name = name.strip().lower()
    github = (github or "").strip() or None
    person = (person or "").strip().lower() or None
    if person and not github:
        raise InviteError(NEEDS_GITHUB)
    if github is not None and not sshkeys.is_login(github):
        raise InviteError(NOT_LOGIN.format(github=github))
    if not os.path.exists(saved.get("key", "")):
        raise InviteTaken(KEY_MISSING)
    try:
        state = invitecodes.read_owner_state(home)
        taken = invitecodes.names_in_use(home, copy, state)
        if github is not None:
            person = person or name
            try:
                invitecodes.check_person(person)
            except StartError:   # its own sentence: `check_person`'s carries an example name
                raise InviteError(BAD_PERSON.format(person=person, max=invitecodes.PERSON_MAX)) from None
            book, _errors = invitecodes.copy_mod.load_slipbook(copy)
            if book.history(person) or person in taken:
                raise InviteTaken(PERSON_TAKEN.format(person=person))
            if name == person:
                name = person + invitecodes.COPY_SUFFIX
        if not invitecodes.COPY_NAME.fullmatch(name) or len(name) > invitecodes.NAME_MAX:
            raise InviteError(BAD_NAME.format(max=invitecodes.NAME_MAX))
        if name == copy.name or name in taken:
            raise InviteTaken(NAME_TAKEN.format(name=name))
        entry = {"invite": secrets.token_hex(8), "kinds_sha256": copy.kinds.sha256, "created_at": invitecodes.now_utc(),
                 "admitted": False}
        if github is not None:
            entry.update(github=github, person=person)
        invitecodes.save_entry(home, name, entry)
    except StartError as e:   # JoinError too: a file of ours that cannot be read, a person name that cannot be used
        raise InviteError(_one_line(e)) from None
    code = invitecodes.make_code(copy.owner_public_key, entry["kinds_sha256"], name, entry["invite"])
    return {"name": name, "code": code, "line": invitecodes.invite_line(code, name, entry), "made_at": entry["created_at"]}


def _one_line(e) -> str:
    return " ".join(str(e).split()).split(". Nothing was")[0].rstrip(".") + "."


def _login_problem(data: dict, expected) -> str:
    """The check `join invite` makes after a request arrives (`invitecodes.login_problem`), as one stand-in sentence: "" when
    the request is from the GitHub login the invite was made for, or the invite has none."""
    if not isinstance(expected, str) or not expected:
        return ""
    got = data.get("github")
    if isinstance(got, str) and got.lower() == expected.lower():
        return ""
    return PROBLEM_WRONG_LOGIN.format(expected=expected, got=got) if isinstance(got, str) else PROBLEM_NO_LOGIN.format(expected=expected)


def state(home) -> list[dict]:
    """One dict for each invite in `<home>/join.json`, newest first:
    `{"name", "github", "person", "status": "waiting" | "asked" | "admitted", "key_id": str | None,
    "asked_at": str | None, "problem": str, "line": str, "admit": str}`. `status` is "asked" once the teammate's request has
    arrived (`key_id` is then its key id, `asked_at` the UTC time), "admitted" once its helper slip is in;
    `problem` is "" or, for an "asked" invite that `join invite` will refuse (a request from another GitHub login than
    the invite's), one plain sentence; `line` is the line to send; `admit` is the Terminal command that finishes it
    (`~/Relate/join invite --name NAME`)."""
    home, _saved, copy = _owner(home)
    try:
        invites = invitecodes.read_owner_state(home)["invites"]
    except StartError as e:
        raise InviteError(_one_line(e)) from None
    out = []
    for name, entry in invites.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("invite"), str):
            continue
        key_id = asked_at = None
        problem = ""
        status = "waiting"
        if entry.get("admitted") or invitecodes.helper_slip_in(copy, name + invitecodes.HELPER_SUFFIX):
            status = "admitted"
        else:
            try:
                raw = invitecodes.read_small(home.requests / f"{name}.json")
                if raw is not None:
                    data, _key = invitecodes.request_problem(raw, name, entry["invite"], entry.get("kinds_sha256") or copy.kinds.sha256)
                    status, key_id, asked_at = "asked", data["key_id"], data["made_at"]
                    problem = _login_problem(data, entry.get("github"))
            except invitecodes.JoinError:
                pass   # a request that is not this invite's is only a request: still waiting
        code = invitecodes.make_code(copy.owner_public_key, entry.get("kinds_sha256") or copy.kinds.sha256, name, entry["invite"])
        out.append({"name": name, "github": entry.get("github"), "person": entry.get("person"), "status": status,
                    "key_id": key_id, "asked_at": asked_at, "problem": problem, "line": invitecodes.invite_line(code, name, entry),
                    "admit": f"{invitecodes.script_line()} invite --name {name}", "_made": str(entry.get("created_at") or "")})
    out.sort(key=lambda d: (d["_made"], d["name"]), reverse=True)
    for d in out:
        del d["_made"]
    return out
