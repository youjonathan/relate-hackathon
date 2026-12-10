"""The contract for "Invite a teammate" (the switch `invite`): what the page server, Talk and the side bar read and do.
It reuses the code `join` makes its invites with (`invitecodes.py`), so an invite made here is the one `join invite` makes before it waits and
`join invite --name NAME` finishes. Nothing here holds or opens a key; the key-id check, the GitHub fingerprint
check and the passphrase stay in Terminal (docs/join.md)."""

import os
import secrets
from pathlib import Path

from . import invitecodes, keys, sshkeys, switches
from .copy import Copy, CopyError
from .invitecodes import StartError


class InviteError(Exception):
    """A refusal, in one plain line a person can read as it is."""


class InviteTaken(InviteError):
    """A refusal because of what is already there (a name in use, a laptop that is not the owner's): the page
    answers 409; any other InviteError is a 422."""


# ---- the words ----------------------------------------------------------------------------------------

NOT_OWNER = "Only the team owner’s laptop can make invites."
COPY_UNREADABLE = "This laptop’s copy can’t be read, so it can’t make invites."
NAME_NEEDED = "Type their name."
NEEDS_GITHUB = "A person’s name needs a GitHub login too."
NOT_LOGIN = "{github!r} isn’t a GitHub login. A login is 1 to 39 letters, numbers or single hyphens."
KEY_MISSING = "This laptop’s owner key is missing, so it can’t make invites."
BAD_PERSON = "{person!r} can’t be a name here. Use letters, numbers and hyphens, starting with a letter, up to {max} characters."
PERSON_TAKEN = "The name {person} is already taken by a person or laptop on this team."
BAD_NAME = "A name uses letters, numbers and hyphens, starts with a letter, and is up to {max} characters."
NAME_TAKEN = "The name {name} is already taken by a laptop on this team."
PROBLEM_WRONG_LOGIN = "This invite is for GitHub login {expected}, but the request names {got}, so it can’t be admitted. Delete the request and ask them to run the line again."
PROBLEM_NO_LOGIN = "This invite is for GitHub login {expected}, but the request names no GitHub login, so it can’t be admitted. Delete the request and ask them to run the line again."
# stand-in words (picks page)
PROBLEM_WRONG_PERSON = "This invite is for the person {expected}, but the request names {got}, so it can’t be admitted. Delete the request and ask them to run the line again."
# stand-in words (picks page)
BRIDGE_DOWN = "The bridge to the team’s repo isn’t running on this laptop, so an invite made now couldn’t be answered. Run start again in the project’s folder, then make the invite."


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
    git_url = _git_url(saved)
    if saved.get("share") == "git" and (not git_url or invitecodes.bridge_pid(home) is None):
        raise InviteError(BRIDGE_DOWN)   # the same rule as `join invite`: nothing is made while the bridge is down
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
    code = invitecodes.make_code(copy.owner_public_key, entry["kinds_sha256"], name, entry["invite"], git_url, saved.get("branch_prefix"),
                                  **invitecodes.team_release_fields(copy))
    answer = {"name": name, "code": code, "line": invitecodes.invite_line(code, name, entry), "made_at": entry["created_at"]}
    if switches.is_on("join_paths", copy.root):
        answer["install_line"] = invitecodes.install_line(code, name, entry)
        answer["published"] = False
        if github is not None:
            try:   # an error writing the invite file never fails the invite
                invitecodes.publish_invite(home.shared, code, entry, saved.get("person"))
                answer["published"] = True
            except (StartError, OSError):
                pass
    return answer


def _git_url(saved: dict) -> str | None:
    """The repo address the code carries (an `rj2` code) when this owner started with `start --share git`; None in folder mode."""
    return saved.get("git_url") if saved.get("share") == "git" else None


def _one_line(e) -> str:
    return " ".join(str(e).split()).split(". Nothing was")[0].rstrip(".") + "."


def _login_problem(data: dict, expected) -> str:
    """The check `join invite` makes after a request arrives (`invitecodes.login_problem`), as one sentence: "" when
    the request is from the GitHub login the invite was made for, or the invite has none."""
    if not isinstance(expected, str) or not expected:
        return ""
    got = data.get("github")
    if isinstance(got, str) and got.lower() == expected.lower():
        return ""
    return PROBLEM_WRONG_LOGIN.format(expected=expected, got=got) if isinstance(got, str) else PROBLEM_NO_LOGIN.format(expected=expected)


def _person_problem(data: dict, expected) -> str:
    """The check `join invite` makes on the person (`invitecodes.person_problem`), as one sentence: "" when the request
    names the person the invite was made for, or the invite names none."""
    if not isinstance(expected, str) or not expected or data.get("person") == expected:
        return ""
    got = data.get("person")
    return PROBLEM_WRONG_PERSON.format(expected=expected, got=got if isinstance(got, str) else "no person")


def state(home) -> list[dict]:
    """One dict for each invite in `<home>/join.json`, newest first:
    `{"name", "github", "person", "status": "waiting" | "asked" | "admitted", "key_id": str | None,
    "asked_at": str | None, "problem": str, "line": str, "admit": str}`. `status` is "asked" once the teammate's request has
    arrived (`key_id` is then its key id, `asked_at` the UTC time), "admitted" once its helper slip is in;
    `problem` is "" or, for an "asked" invite that `join invite` will refuse (a request from another GitHub login than
    the invite's), one plain sentence; `line` is the line to send; `admit` is the Terminal command that finishes it
    (`~/All-Nighter/join invite --name NAME`). With the switch `join_paths` on, each also has `install_line` (the one line that
    installs and joins) and `published` (true when its invite file is in `<home>/shared/invites/`), and `problem` also
    covers a request from another person than the invite's."""
    home, saved, copy = _owner(home)
    git_url = _git_url(saved)
    paths_on = switches.is_on("join_paths", copy.root)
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
                    data, _key = invitecodes.request_problem(raw, name, entry["invite"], entry.get("kinds_sha256") or copy.kinds.sha256,
                                                           keys.public_key_b64(copy.owner_public_key))
                    status, key_id, asked_at = "asked", data["key_id"], data["made_at"]
                    problem = _login_problem(data, entry.get("github"))
                    if not problem and paths_on:
                        problem = _person_problem(data, entry.get("person"))
            except invitecodes.JoinError:
                pass   # a request that is not this invite's is only a request: still waiting
        code = invitecodes.make_code(copy.owner_public_key, entry.get("kinds_sha256") or copy.kinds.sha256, name, entry["invite"], git_url, saved.get("branch_prefix"),
                                  **invitecodes.team_release_fields(copy))
        item = {"name": name, "github": entry.get("github"), "person": entry.get("person"), "status": status,
                "key_id": key_id, "asked_at": asked_at, "problem": problem, "line": invitecodes.invite_line(code, name, entry),
                "admit": f"{invitecodes.script_line()} invite --name {name}", "_made": str(entry.get("created_at") or "")}
        if paths_on:
            github = entry.get("github")
            item["install_line"] = invitecodes.install_line(code, name, entry)
            item["published"] = bool(sshkeys.is_login(github) and (
                home.shared / invitecodes.INVITES_DIR / invitecodes.invite_file_name(github, entry["invite"])).is_file())
        out.append(item)
    out.sort(key=lambda d: (d["_made"], d["name"]), reverse=True)
    for d in out:
        del d["_made"]
    return out
