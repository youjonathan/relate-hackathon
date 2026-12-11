"""The first plan after setup (docs/first-plan.md): what `GET /api/first-plan` answers, with the switch `app_setup` on.

The empty-project walk leaves `<home>/setup.json` (the copy folder's parent is the home): `{"v": 1, "name", "sentence",
"kind": "website" | "cli" | "phone", "team": [{"github", "person"}], "made_at"}`, mode 0600, nothing secret. This file reads it
and puts the words Talk is asked with together; it holds no drafter of its own. The screen asks Talk (`POST /api/talk`, so
`talk.ask` and `TalkWrites` draft it, check it and save it as Talk's drafted first plan) and opens it at `#/talk/change/plan/<id>`.
"""

import json
import re
import unicodedata
from pathlib import Path

SETUP_FILE = "setup.json"
KINDS = ("website", "cli", "phone")
NAME_MAX, SENTENCE_MAX, TEAM_MAX, LINES_MAX, LINE_WORDS_MAX = 80, 400, 20, 30, 300
PERSON_MAX = 60   # the empty-project walk takes any text up to this long for a person
GITHUB_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")

# What the drafted product statement must say first. `productsketch.pick_frame` reads that statement by its words
# (phone, then browser, then desktop, then terminal), so the words here are ones it knows, and each kind's words hold none
# of another kind's (docs/first-plan.md).
KIND_PHRASES = {"website": "a website (a web app)", "cli": "a command-line tool (it runs in the terminal)",
                "phone": "a phone app (a mobile app)"}
# stand-in words (picks page): what Talk is told about the kind of product, the rules and what each part answers
ASKED_KIND = ("It is {phrase}. Begin the product statement with the words “{phrase}”, so the plan says what kind "
              "of product it is.")
ASKED_RULES = "The event the team is building for has these rules. The plan has to answer them."
ASKED_LINES = "Scoring lines:"
ASKED_ITEMS = "Required in the submission:"
ASKED_ANSWERS = ("End each part's description with the words “Answers: ” and then the names of the scoring lines "
                 "that part answers, copied exactly; a part that answers none ends with “Answers: none”.")


def _one_line(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _person(text) -> str:
    """A person's name for display: what the walk accepts, with control characters taken out, one line, at most `PERSON_MAX`."""
    return _one_line("".join(c for c in str(text or "") if unicodedata.category(c) != "Cc"))[:PERSON_MAX].strip()


def read_setup(home) -> dict | None:
    """The walk's `setup.json` as `{"name", "sentence", "kind", "team": [{"github", "person"}]}`, or None when there is none
    or it is not whole (a wrong version, no name, a kind that is not one of three). A team entry that is not whole is left
    out; text is cut to its limit on one line."""
    try:
        raw = json.loads((Path(home) / SETUP_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get("v") != 1 or raw.get("kind") not in KINDS:
        return None
    name, sentence = _one_line(raw.get("name"))[:NAME_MAX], _one_line(raw.get("sentence"))[:SENTENCE_MAX]
    if not name or not sentence:
        return None
    team = []
    for entry in raw.get("team") if isinstance(raw.get("team"), list) else []:
        if not isinstance(entry, dict):
            continue
        github, person = _one_line(entry.get("github")), _person(entry.get("person"))
        if GITHUB_RE.fullmatch(github) and person and len(team) < TEAM_MAX:
            team.append({"github": github, "person": person})
    return {"name": name, "sentence": sentence, "kind": raw["kind"], "team": team}


def event_lines(event) -> list[dict]:
    """The event's scoring lines and required items as the Event screen reads them (`GET /api/event`'s `lines` and
    `items`): `[{"id", "kind": "line" | "item", "name", "points", "words"}]`, at most `LINES_MAX`, each one's words cut at
    `LINE_WORDS_MAX`. `[]` when no event is signed or the answer is not that shape."""
    if not isinstance(event, dict) or not event.get("event"):
        return []
    out = []
    for kind, key in (("line", "lines"), ("item", "items")):
        for ln in event.get(key) or []:
            if not isinstance(ln, dict) or not _one_line(ln.get("words")):
                continue
            out.append({"id": str(ln.get("id") or ""), "kind": kind, "name": _one_line(ln.get("name"))[:NAME_MAX],
                        "points": ln.get("points") if isinstance(ln.get("points"), int) else None,
                        "words": _one_line(ln.get("words"))[:LINE_WORDS_MAX]})
    return out[:LINES_MAX]


def asked_text(setup: dict, lines: list[dict]) -> str:
    """The words Talk is asked with: it starts "We are building", which is how Talk reads an answer that names what the
    team is building as a first plan. Then the sentence, the kind of product and what its statement starts with, and, with an
    event, the event's scoring lines and required items and the instruction to name the lines each part answers. Lines are
    numbered, never started with a dash, so none is read as a part of the plan."""
    parts = [f"We are building {setup['name']}. {setup['sentence']}",
             ASKED_KIND.format(phrase=KIND_PHRASES[setup["kind"]])]
    scoring = [ln for ln in lines if ln["kind"] == "line"]
    items = [ln for ln in lines if ln["kind"] == "item"]
    if scoring or items:
        parts.append(ASKED_RULES)
    if scoring:
        parts.append(ASKED_LINES + "\n" + "\n".join(
            f"{i}. {ln['name']}: {ln['words']}" if ln["name"] else f"{i}. {ln['words']}" for i, ln in enumerate(scoring, 1)))
    if items:
        parts.append(ASKED_ITEMS + "\n" + "\n".join(f"R{i}. {ln['words']}" for i, ln in enumerate(items, 1)))
    if scoring:
        parts.append(ASKED_ANSWERS)
    return "\n\n".join(parts)


def page_state(home, event, assistant_connected: bool) -> dict | None:
    """`GET /api/first-plan`'s answer, or None when the home holds no whole `setup.json`:
    `{"ok": true, "name", "sentence", "kind", "team", "event_lines", "asked", "assistant"}`. `asked` is the words to ask
    Talk with (`asked_text`); nothing in the answer is secret."""
    setup = read_setup(home)
    if setup is None:
        return None
    lines = event_lines(event)
    return {"ok": True, **setup, "event_lines": lines, "asked": asked_text(setup, lines), "assistant": bool(assistant_connected)}
