"""The contract for "Invite a teammate" (the switch `invite`): what the page server, Talk and the side bar read and do.
A stub: every function raises NotImplementedError until builder A fills it. Nothing here holds a key; the key-id
check, the GitHub fingerprint check and the passphrase stay in Terminal (`join invite --name NAME`, docs/join.md)."""

from pathlib import Path


class InviteError(Exception):
    """A refusal, in one plain line a person can read as it is."""


def owner_home(copy_dir) -> Path | None:
    """The owner's home for this copy: the folder that holds `start.json` and `join.json`, which is the parent of
    the copy folder `copy_dir`. None when this laptop is not the owner's (no `start.json` there, or it does not name
    this copy)."""
    raise NotImplementedError


def make(home, name, github=None, person=None) -> dict:
    """Make an invite exactly as `join invite` does before it waits (written into `<home>/join.json`) and answer
    `{"name", "code", "line", "made_at"}`. `line` is `join.script_line()` + " " + `code`, plus
    ` --github LOGIN --person NAME` when `github` is given (`person` defaults to `name`). Raises InviteError with one
    plain line when it cannot be made (a name in use, a bad name, no owner key)."""
    raise NotImplementedError


def state(home) -> list[dict]:
    """One dict for each invite in `<home>/join.json`, newest first:
    `{"name", "github", "person", "status": "waiting" | "asked" | "admitted", "key_id": str | None,
    "asked_at": str | None, "line": str, "admit": str}`. `status` is "asked" once the teammate's request has
    arrived (`key_id` is then its key id, `asked_at` the UTC time), "admitted" once its helper slip is in; `line` is
    the line to send; `admit` is the Terminal command that finishes it (`~/Relate/join invite --name NAME`)."""
    raise NotImplementedError
