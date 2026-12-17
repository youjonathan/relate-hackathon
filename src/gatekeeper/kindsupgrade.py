"""A kinds upgrade: a newer kinds file that only adds to the kinds a copy has in force.

A copy keeps the kinds file it was made with (`kinds.toml`, never edited). The owner can sign an
`upgrade_kinds` record that carries a newer file's whole text; the kinds in force are the born
kinds plus each such record in the change log, in log order (`docs/kinds.md`, "Taking a newer kinds
file"). This module holds the one rule for what counts as only adding, the plain description of what
a newer file adds, the action's shape, and the one step every place that reads the log uses to move
from the kinds in force to the next. Nothing here talks to Relate or to a copy folder.
"""

import hashlib
import re

from .kinds import Kinds, KindsError, loads

ACTION = "upgrade_kinds"
MAX_TEXT_BYTES = 200_000  # the text of one kinds file in a record (a record line holds 1 MB)
_SHA = re.compile(r"\A[0-9a-f]{64}\Z")
_KEYS = {"action", "kinds_text", "kinds_sha256", "from_sha256"}


class UpgradeError(Exception):
    """A newer kinds file that cannot be taken; the message says which kind, link or field and
    why, in plain words."""


def make_action(kinds_text: str, from_sha256: str) -> dict:
    """The action of an upgrade record: the whole newer file, its sha256 (of the text's UTF-8
    bytes, the sha256 a copy made with that file records) and the sha256 of the kinds in force
    it upgrades from."""
    return {"action": ACTION, "kinds_text": kinds_text,
            "kinds_sha256": hashlib.sha256(kinds_text.encode("utf-8")).hexdigest(),
            "from_sha256": from_sha256}


def shape_problem(act) -> str | None:
    """Why the action is not exactly an upgrade's shape, or None. Shape only: the file is read
    and compared with the kinds in force by `step`. The `from_sha256` field is carried by the signed
    record and checked here only for its shape; `step` does not use it to decide the step."""
    if not isinstance(act, dict) or act.keys() != _KEYS:
        return "an upgrade_kinds needs exactly: " + ", ".join(sorted(_KEYS))
    text = act["kinds_text"]
    if not isinstance(text, str) or not text:
        return "kinds_text in upgrade_kinds must be the kinds file's text"
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        return "kinds_text in upgrade_kinds must be valid text"
    if size > MAX_TEXT_BYTES:
        return f"kinds_text in upgrade_kinds is longer than {MAX_TEXT_BYTES:,} bytes"
    for key in ("kinds_sha256", "from_sha256"):
        if not isinstance(act[key], str) or not _SHA.fullmatch(act[key]):
            return f"{key} in upgrade_kinds must be a sha256 in lowercase hex"
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != act["kinds_sha256"]:
        return "kinds_sha256 in upgrade_kinds is not the sha256 of its kinds_text"
    return None


def _list(items) -> str:
    return ", ".join(items)


def _few(items: list[str], most: int = 2) -> str:
    return "; ".join(items[:most]) + (f"; and {len(items) - most} more" if len(items) > most else "")


def problems(old: Kinds, new: Kinds) -> list[str]:
    """Every way `new` does more than add to `old`, each as one plain sentence naming the kind,
    link or field; empty when the file only adds. Only adding means: new kinds (with any fields),
    new links and new pairs under a link, new `[signed]` entries for new kinds and new links;
    nothing removed or renamed, no field added to or taken from an existing kind, `named_by`,
    `name` and `add_only` unchanged, nothing out of `[signed]`, and a `[drafts]` entry may be added
    but never removed or changed."""
    out: list[str] = []
    if new.name != old.name:
        out.append(f"the file's name changes from {old.name!r} to {new.name!r}")
    if new.add_only != old.add_only:
        out.append(f"add_only changes from {str(old.add_only).lower()} to "
                   f"{str(new.add_only).lower()}")
    for kind in sorted(old.fields):
        if kind not in new.fields:
            out.append(f"kind {kind} is removed or renamed")
            continue
        added = sorted(new.fields[kind] - old.fields[kind])
        taken = sorted(old.fields[kind] - new.fields[kind])
        if added:
            out.append(f"field {_list(added)} is added to the existing kind {kind} "
                       "(a new field needs a new kind)")
        if taken:
            out.append(f"field {_list(taken)} is taken from the kind {kind}")
        if old.named_by.get(kind) != new.named_by.get(kind):
            out.append(f"named_by of {kind} changes from {old.named_by.get(kind)!r} to "
                       f"{new.named_by.get(kind)!r}")
    for link in sorted(old.links):
        if link not in new.links:
            out.append(f"link {link} is removed or renamed")
            continue
        for a, b in sorted(old.links[link] - new.links[link]):
            out.append(f"the pair {a} to {b} is taken from link {link}")
    for kind in sorted(old.signed_kinds - new.signed_kinds):
        out.append(f"kind {kind} is taken out of [signed]")
    for link, a, b in sorted(old.signed_links - new.signed_links):
        out.append(f"{link} from {a} to {b} is taken out of [signed]")
    for draft, accepts in sorted(old.drafts.items()):
        if draft not in new.drafts:
            out.append(f"the draft kind {draft} is taken out of [drafts]")
        elif new.drafts[draft] != accepts:
            out.append(f"the draft kind {draft} is accepted by {accepts} and the newer file says "
                       f"{new.drafts[draft]}")
    for kind in sorted(new.signed_kinds - old.signed_kinds):
        if kind in old.fields:
            out.append(f"the existing kind {kind} is newly put in [signed], which would change "
                       "what a slip grants")
    for link, a, b in sorted(new.signed_links - old.signed_links):
        if (a, b) in old.links.get(link, frozenset()):
            out.append(f"{link} from {a} to {b} is newly put in [signed], which would change "
                       "what a slip grants")
    return out


def held(current: Kinds, new: Kinds) -> bool:
    """True when `new` does more than add to `current` only because `current` already holds
    everything `new` has (a bigger file taken from a teammate): there is nothing to upgrade."""
    return bool(problems(current, new)) and not problems(new, current)


def additions(old: Kinds, new: Kinds) -> list[str]:
    """What a file that only adds adds, as plain lines: the new kinds with their fields, the
    new links, the new pairs under old links, and the new signed entries."""
    out: list[str] = []
    for kind in sorted(set(new.fields) - set(old.fields)):
        out.append(f"new kind {kind}: fields {_list(sorted(new.fields[kind]))}"
                   + (f"; one item per {new.named_by[kind]}" if kind in new.named_by else ""))
    for link in sorted(new.links):
        before = old.links.get(link, frozenset())
        pairs = sorted(new.links[link] - before)
        if not pairs:
            continue
        shown = _list(f"{a} to {b}" for a, b in pairs)
        out.append(f"new link {link}: {shown}" if link not in old.links
                   else f"link {link} also joins {shown}")
    new_signed_kinds = sorted(new.signed_kinds - old.signed_kinds)
    if new_signed_kinds:
        out.append(f"only a person's signed change may add: {_list(new_signed_kinds)}")
    new_signed_links = sorted(new.signed_links - old.signed_links)
    if new_signed_links:
        out.append("only a person's signed change may write: "
                   + _list(f"{l} from {a} to {b}" for l, a, b in new_signed_links))
    for draft in sorted(set(new.drafts) - set(old.drafts)):
        out.append(f"{draft} is a draft kind: it counts only when a person's {new.drafts[draft]} "
                   "accepts it")
    return out


def read(kinds_bytes: bytes, filename: str = "the newer kinds file") -> Kinds:
    """Parse the newer file; a problem is an `UpgradeError` naming it."""
    try:
        return loads(kinds_bytes, filename)
    except KindsError as e:
        raise UpgradeError(str(e)) from None


def step(history: list[str] | tuple[str, ...], current: Kinds, act: dict) -> Kinds | None:
    """The kinds in force after the upgrade `act` (an `upgrade_kinds` action that passed
    `shape_problem`), given the sha256 of every kinds in force so far (`history`, born first) and
    the ones in force now. The rule, whatever the action's "from" hash:
      - the newer file only adds to the kinds in force here: those kinds are returned;
      - the kinds in force already hold everything the file has (or it is one already in force or
        once in force, its sha256 in `history`): None, nothing changes;
      - each has something the other lacks: an `UpgradeError` with the plain reason.
    An `UpgradeError` too when the text is not a readable kinds file or does not match its sha256."""
    if act["kinds_sha256"] in history:
        return None
    new = read(act["kinds_text"].encode("utf-8"), "the upgrade's kinds file")
    if new.sha256 != act["kinds_sha256"]:
        raise UpgradeError("the upgrade's kinds text does not match its sha256")
    wrong = problems(current, new)
    if not wrong:
        return new
    if not problems(new, current):
        return None  # the kinds in force here already hold everything in this file
    raise UpgradeError(
        "this upgrade is from other kinds than this copy has, and each side has something the "
        "other lacks, so it is not taken: the newer file does more than add to the kinds in force "
        f"here ({_few(wrong)}), and the kinds in force here hold more than it does "
        f"({_few(problems(new, current))})")
