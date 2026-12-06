"""The "done when" checklist of a part: what must be true before a helper's work on it counts as finished.

One file per part in the kit home, `<kit home>/overnight/done-when/<part id>.json`:
    {"part": {"id","title"}, "items": [str], "status": "accepted"|"draft", "by": "person"|"ai", "at",
     "accepted_at" (only on a draft that a person accepted)}
A person writes a list with `all-nighter done-when PART --add ITEM ...` (accepted at once). A helper may
propose one as `DONE-WHEN DRAFT: <item>` lines in its last message; a draft is never enforced until a person
accepts it. A helper whose part has an accepted list ends its work with one line per item,
`DONE-WHEN <k>: PASS - <proof>` or `DONE-WHEN <k>: FAIL - <what is missing>`; an item that fails or has no
line means the part is not finished."""
from __future__ import annotations

import re
from pathlib import Path

from gatekeeper import saidback

from .layout import OvernightError, read_json, utc_now, write_json

ITEM_MAX = 200
ITEMS_MAX = 12
PROOF_MAX = 400
DRAFT_PREFIX = "DONE-WHEN DRAFT:"

_REPORT = re.compile(r"^(\d+)\s*:\s*(PASS|FAIL)\b\s*(?:[-–—:]\s*)?(.*)$", re.IGNORECASE)
_DRAFT = re.compile(r"^DONE-WHEN\s+DRAFT\s*:\s*(.*)$", re.IGNORECASE)
_MARK = re.compile(r"^DONE-WHEN\s+", re.IGNORECASE)
_LEAD = " \t-*>`#"
SIGN_IN_WHY = "signing in is a person's act"
# Signing in to a real place or with the person's own account; a test account in the project (a user who
# can sign in with the seeded account, a login page) is not the act.
_SIGN_IN = re.compile(
    r"\b(?:sign|log)(?:s|ged|ging)?[ -]in(?:to)?\s+(?:(?:to|with|on)\s+)?"
    r"(?:(?:(?:the|a|an)\s+)?(?:real|live|production|prod)\b|(?:your|my|his|her|their|the person's)\b"
    r"|(?:github|google|gmail|aws|npm|pypi|docker hub|vercel|netlify|stripe|apple)\b)", re.IGNORECASE)
# Plain phrases that name the act: pushing to a remote, deploying to a place, publishing a package or a
# release, an email being sent. Each is matched to a rule of the deny list whose reason it borrows.
_PHRASES = (
    ("Bash(git push:*)", re.compile(
        r"\b(?:force[- ])?push(?:ed|es)?\b(?:\s+\w+){0,3}?\s+(?:to|onto)\s+(?:the\s+|a\s+)?(?:remote|origin|upstream|github)\b"
        r"|\bpush(?:es)?\s+(?:the|its|this|that|a|your)\s+(?:\w+\s+)?branch(?:es)?\b"
        r"|\bbranch(?:es)?\s+(?:is|are|gets|get|has been|have been)\s+pushed\b", re.IGNORECASE)),
    ("Bash(vercel:*)", re.compile(
        r"\bdeploy(?:s|ed|ing|ment)?\b(?:\s+\w+){0,3}?\s+(?:to|on)\s+(?:the\s+|a\s+)?"
        r"(?:production|prod|live|server|staging|vercel|netlify|heroku|railway|fly(?:\.io)?|cloudflare|aws|gcp|azure)\b",
        re.IGNORECASE)),
    ("Bash(npm publish:*)", re.compile(
        r"\bpublish(?:es|ed|ing)?\b(?:\s+\w+){0,3}?\s+(?:to|on)\s+(?:the\s+)?"
        r"(?:npm|pypi|crates\.io|rubygems|docker hub|registry|github)\b"
        r"|\b(?:a|the|new)\s+(?:\w+\s+)?release\s+(?:is|gets|has been|was)\s+published\b", re.IGNORECASE)),
    ("Bash(mail:*)", re.compile(
        r"\be-?mails?\b(?:\s+\w+){0,2}?\s+(?:is|are|was|were|gets|get|has been|have been)\s+sent\s+to\b",
        re.IGNORECASE)),
)
_BACKTICKED = re.compile(r"`([^`\n]+)`")
_COMMAND_JOINS = re.compile(r"&&|\|\||[;|\n]")


# ---- storage -------------------------------------------------------------------------------

def _folder(home) -> Path:
    return Path(home) / "overnight" / "done-when"


def path_of(home, part_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(part_id or "")).strip("._") or "part"
    return _folder(home) / f"{safe}.json"


def load(home, part_id: str) -> dict | None:
    """The part's list file as written, None when there is none or it cannot be read."""
    data = read_json(path_of(home, part_id))
    if data is None or not isinstance(data.get("items"), list):
        return None
    return data


def clean_items(items) -> list[str]:
    """Each item cleaned and cut to 200 characters; empty ones left out; at most 12 kept."""
    out = []
    for item in items or []:
        text = saidback.clean(item)[:ITEM_MAX].strip()
        if text and text not in out:
            out.append(text)
    return out[:ITEMS_MAX]


def _part_of(part) -> dict:
    if isinstance(part, dict):
        return {"id": part.get("id"), "title": part.get("title")}
    return {"id": str(part), "title": str(part)}


def _denied() -> list[tuple[str, str]]:
    """(command prefix, why) for each Bash rule of the run's deny list (`claude.DENIED`), such as
    ("git push", "pushing is a person's act")."""
    from . import claude
    out = []
    for rule, why in claude.DENIED:
        found = re.match(r"Bash\((.+?):\*\)$", rule)
        if found:
            out.append((found.group(1), why))
    return out


def _why_of_rule(rule: str) -> str:
    from . import claude
    return next(why for known, why in claude.DENIED if known == rule)


def _denied_command_why(command: str) -> str | None:
    """Why the deny list refuses `command` (text from between backticks), matched the way a rule
    `Bash(<prefix>:*)` matches: the command is the prefix or starts with the prefix and a space, in each
    part of a command joined by `&&`, `||`, `;` or `|`. A prefix of one word needs an argument after it
    (`gh pr list`, never the bare word `gh`)."""
    for part in _COMMAND_JOINS.split(command):
        part = part.strip().lstrip("$ ").strip()
        for prefix, why in _denied():
            if part.startswith(prefix + " ") or (" " in prefix and part == prefix):
                return why
    return None


def refused_why(item: str) -> str | None:
    """Why no helper can ever meet this item, in the run's own words, or None when it does not name the act
    itself: a backticked command the run's deny list refuses (`git push`, `npm publish`, `gh pr create`),
    a plain phrase of pushing to a remote or pushing the branch, deploying to a place, publishing to a
    registry or a release being published, an email being sent to someone, or signing in to a real place or
    with the person's own account. A word alone (push, deploy, send, a test account) is not enough."""
    text = str(item or "")
    for command in _BACKTICKED.findall(text):
        why = _denied_command_why(command)
        if why:
            return why
    for rule, pattern in _PHRASES:
        if pattern.search(text):
            return _why_of_rule(rule)
    if _SIGN_IN.search(text):
        return SIGN_IN_WHY
    return None


def refused_items(data: dict | None) -> dict[int, str]:
    """{k: why} (k from 1) for the items of a list that no helper can meet: the marks saved with the list,
    else read fresh from the items."""
    if not data:
        return {}
    saved = data.get("refused")
    if isinstance(saved, dict):
        return {int(k): str(v) for k, v in saved.items() if str(k).isdigit()}
    found = {k: refused_why(item) for k, item in enumerate(data.get("items") or [], 1)}
    return {k: why for k, why in found.items() if why}


def _write(home, part, items, status: str, by: str) -> dict | None:
    items = clean_items(items)
    if not items:
        return None
    part = _part_of(part)
    data = {"part": part, "items": items, "status": status, "by": by, "at": utc_now()}
    if status == "draft":
        data["refused"] = {str(k): why for k, why in refused_items({"items": items}).items()}
    write_json(path_of(home, part["id"]), data)
    return data


def write_person(home, part, items) -> dict | None:
    """A person's list: accepted at once, replacing any earlier list. None when no item is left."""
    return _write(home, part, items, "accepted", "person")


def save_draft(home, part, items) -> dict | None:
    """A helper's proposed list. It never replaces an accepted list. Returns what was saved, None when
    nothing was saved."""
    part = _part_of(part)
    old = load(home, part["id"])
    if old is not None and old.get("status") == "accepted":
        return None
    return _write(home, part, items, "draft", "ai")


def accept(home, part_id: str) -> dict | None:
    """A draft becomes accepted (`by` stays "ai"; `accepted_at` is added). None when there is no draft."""
    data = load(home, part_id)
    if data is None or data.get("status") != "draft":
        return None
    data["status"] = "accepted"
    data["accepted_at"] = utc_now()
    write_json(path_of(home, part_id), data)
    return data


def accepted_items(home, part_id: str) -> list[str]:
    data = load(home, part_id)
    if data is None or data.get("status") != "accepted":
        return []
    return [str(i) for i in data["items"]]


# ---- the helper's last message -------------------------------------------------------------

def _lines(text: str):
    for raw in str(text or "").splitlines():
        line = raw.lstrip(_LEAD).rstrip()  # leading marks only: an item may end in a backtick or a star
        if line.endswith("**") and "**" in raw[:len(raw) - len(raw.lstrip(_LEAD))]:
            line = line[:-2].rstrip()  # a bold line (`**DONE-WHEN 1: PASS - ...**`) keeps no closing marks
        if _MARK.match(line):
            yield line


def report_lines(text: str, n_items: int) -> dict:
    """`{k: {"passed": bool, "proof": str}}` from the `DONE-WHEN <k>: PASS|FAIL - <proof>` lines of
    `text`, for k from 1 to `n_items`. The last line for a k wins."""
    out = {}
    for line in _lines(text):
        found = _REPORT.match(_MARK.sub("", line, count=1))
        if not found:
            continue
        k = int(found.group(1))
        if 1 <= k <= n_items:
            out[k] = {"passed": found.group(2).upper() == "PASS", "proof": saidback.clean(found.group(3))[:PROOF_MAX]}
    return out


def draft_lines(text: str) -> list[str]:
    """The items proposed in `text` by `DONE-WHEN DRAFT: <item>` lines, cleaned."""
    out = []
    for line in _lines(text):
        found = _DRAFT.match(line)
        if found:
            out.append(found.group(1))
    return clean_items(out)


def verdict(items: list[str], report: dict) -> dict:
    """`{"all_passed", "items": [{"k","item","passed","proof"}]}`: `passed` is None for an item the helper
    gave no line for, and such an item counts as not passed."""
    rows = []
    for k, item in enumerate(items, 1):
        found = report.get(k)
        rows.append({"k": k, "item": item, "passed": None if found is None else bool(found["passed"]),
                     "proof": "" if found is None else found.get("proof", "")})
    return {"all_passed": bool(rows) and all(r["passed"] is True for r in rows), "items": rows}


# ---- the command ---------------------------------------------------------------------------

def _show(part: dict, data: dict | None) -> None:
    label = f"{part['title']} ({part['id']})"
    if data is None:
        print(f"No 'done when' list for {label}.")
        return
    if data["status"] == "accepted":
        who = "written by a person" if data.get("by") == "person" else "drafted by a helper and accepted"
        print(f"'Done when' list for {label}: accepted, {who}. A helper must report each item before its work counts as finished.")
    else:
        print(f"'Done when' list for {label}: a draft from a helper, not used yet. "
              f"Accept it with: all-nighter done-when {part['id']} --accept")
    for k, item in enumerate(data["items"], 1):
        print(f"  {k}. {item}")


def cmd_done_when(args) -> int:
    """`all-nighter done-when PART [--add ITEM ...] [--accept] [--show] [--project DIR] [--home DIR] [--idea ID]`."""
    from . import plan
    from .layout import find_kit
    project = Path(args.project) if getattr(args, "project", None) else None
    home = Path(args.home) if getattr(args, "home", None) else None
    kit = find_kit(project, home)
    the_plan = plan.read_plan(kit.copy, getattr(args, "idea", None))
    picked, errors = plan.pick(the_plan, [args.part])
    if errors:
        raise OvernightError("; ".join(errors))
    part = {"id": picked[0]["id"], "title": picked[0]["title"]}
    add = getattr(args, "add", None)
    if add and getattr(args, "accept", False):
        raise OvernightError("give --add or --accept, not both")
    if add:
        if len(add) > ITEMS_MAX:
            raise OvernightError(f"a list has at most {ITEMS_MAX} items; {len(add)} were given")
        data = write_person(kit.home, part, add)
        if data is None:
            raise OvernightError("every item was empty")
        print(f"Saved {len(data['items'])} item{'' if len(data['items']) == 1 else 's'} for {part['title']}. "
              "A helper on this part must report each one.")
        _show(part, data)
        return 0
    if getattr(args, "accept", False):
        old = load(kit.home, part["id"])
        if old is None:
            raise OvernightError(f"{part['title']} has no list to accept")
        if old.get("status") == "accepted":
            print(f"The list for {part['title']} is already accepted.")
            return 0
        data = accept(kit.home, part["id"])
        _show(part, data)
        for k, why in sorted(refused_items(data).items()):
            print(f"Warning: item {k} names a call no helper can make ({why}), so a helper can never finish "
                  f"this part while it stays; write the list again with --add if you want the part to be able to finish.")
        return 0
    _show(part, load(kit.home, part["id"]))
    return 0
