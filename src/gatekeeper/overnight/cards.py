"""Cards: the calls that go to a person, one file each in the run folder."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from gatekeeper import saidback

from .layout import RunPaths, utc_now, write_json
from .procs import read_stamped
from .prompt import PERSON_LIST, needs_person_lines

COMMAND_MAX = 120
EVIDENCE_MAX = 400
HELPER_ASKED = "the helper said this needs a person"
NOT_ALLOWED = "a call the run does not let a helper make"

# Which line of prompt.PERSON_LIST a refused command falls under: the first row whose pattern finds
# the command wins. Rows are (pattern, line number).
REFUSED_LINES = [
    (re.compile(r"\bgit\b.*\s(-d|-D|--delete|--force|-f|--force-with-lease)\b|\bgit\s+(branch\s+-[dD]|reset\s+--hard|clean\b)"), 12),
    (re.compile(r"\bgit\s+push\b|\bpublish\b|\bdeploy|\brelease\b|\btwine\s+upload\b|\bgh\s+(pr|release|repo|issue|gist)\b"), 9),
    (re.compile(r"\b(sendmail|mail|mutt|msmtp|slack|telegram|discord)\b|hooks\.slack\.com|\bgh\s+api\b"), 9),
    (re.compile(r"\b(aws|gcloud|az|terraform|railway|wrangler|modal|vercel|flyctl|fly|heroku|netlify|doctl)\b|\bsign.?up\b"), 8),
    (re.compile(r"\b(security|ssh|ssh-keygen|ssh-add|scp|sudo|gpg|passwd)\b|\blogin\b|\bauth\b|API_KEY|\.pem\b"), 11),
]


def why_for(command: str) -> str:
    """The line of the review's list a refused command falls under (its number and words), or a plain
    sentence when none of the table's rows finds it."""
    for pattern, number in REFUSED_LINES:
        if pattern.search(command or ""):
            return PERSON_LIST[number - 1]
    return NOT_ALLOWED


def _cut(text, limit: int) -> str:
    return saidback.clean(text)[:limit].rstrip()


def _card(part: dict, n: int, question: str, evidence: str, why: str, source: str,
          call: str | None, at: str | None = None) -> dict:
    return {"part": {"id": str(part.get("id", "")), "title": str(part.get("title", ""))}, "n": n,
            "question": question, "evidence": _cut(evidence, EVIDENCE_MAX), "why_person": why,
            "source": source, "call": call, "at": at or utc_now(),
            "id": card_id(part, question)}


def card_id(part: dict, question: str) -> str:
    """The id: the part's id and a short fingerprint of the cleaned, lower-case question."""
    key = re.sub(r"\s+", " ", saidback.clean(question).lower())
    slug = re.sub(r"[^a-z0-9]+", "-", str(part.get("id", "")).lower()).strip("-")[:40] or "part"
    return f"{slug}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:10]}"


def _stream_objects(stream: Path):
    for when, line in read_stamped(stream):
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                yield when, obj


def _refused_card(part: dict, n: int, command: str, evidence: str, at: str | None) -> dict:
    shown = _cut(command, COMMAND_MAX)
    question = f"The helper on {part.get('title', '')} wanted to run {shown}. Should it?"
    return _card(part, n, question, evidence, why_for(command), "refused-call", shown, at)


def from_claude(stream: Path, part: dict, n: int) -> list[dict]:
    """Cards (the `cards/<id>.json` shape in layout) from a Claude helper's stream: each refused call
    (the final `result` line's `permission_denials`, entries of `tool_name`, `tool_use_id`, `tool_input`)
    and each NEEDS A PERSON line of its text. The command is shown, never run. Real runs so far had
    no denial (the list was empty), so the entry shape is Claude Code's documented one: best effort."""
    result, stamp = None, None
    for when, obj in _stream_objects(stream):
        if obj.get("type") == "result":
            result, stamp = obj, when
    if result is None:
        return []
    cards = []
    for denial in result.get("permission_denials") or []:
        if not isinstance(denial, dict):
            continue
        tool = str(denial.get("tool_name") or "a tool")
        given = denial.get("tool_input") if isinstance(denial.get("tool_input"), dict) else {}
        command = given.get("command") or " ".join(
            [tool] + [str(v) for v in given.values() if isinstance(v, (str, int))][:1])
        cards.append(_refused_card(part, n, str(command), f"{tool} {json.dumps(given, sort_keys=True)}", stamp))
    cards += from_final_text(str(result.get("result") or ""), part, n)
    return cards


_WRAPPER = re.compile(r"^/bin/(?:ba|z)?sh\s+-lc\s+")
_REFUSED_OUTPUT = re.compile(r"operation not permitted|permission denied|read-only file system|"
                             r"could not resolve host|network is unreachable|sandbox", re.IGNORECASE)


def _unwrap(command: str) -> str:
    command = _WRAPPER.sub("", str(command or "").strip())
    if len(command) >= 2 and command[0] == command[-1] and command[0] in "\"'":
        command = command[1:-1]
    return command


def from_codex(stream: Path, part: dict, n: int) -> list[dict]:
    """Cards from a Codex helper's stream: each command the sandbox refused and each NEEDS A PERSON line
    of its last agent message. Best effort: no real refusal was seen. A refused command is a finished
    `command_execution` item whose status is `declined` or `rejected`, or whose status is `failed` and
    whose output says the sandbox stopped it (operation not permitted, permission denied, read-only
    file system, no network). Real failed commands that only returned an error (exit 1) are not cards."""
    cards, last_message = [], ""
    for when, obj in _stream_objects(stream):
        item = obj.get("item") if isinstance(obj.get("item"), dict) else None
        if not item or obj.get("type") != "item.completed":
            continue
        if item.get("type") == "agent_message":
            last_message = str(item.get("text") or "")
        elif item.get("type") == "command_execution":
            status = str(item.get("status") or "")
            output = str(item.get("aggregated_output") or "")
            if status in ("declined", "rejected") or (
                    status == "failed" and _REFUSED_OUTPUT.search(output)):
                evidence = f"command {status}, exit {item.get('exit_code')}: {output}"
                cards.append(_refused_card(part, n, _unwrap(item.get("command")), evidence, when))
    return cards + from_final_text(last_message, part, n)


def from_final_text(text: str, part: dict, n: int) -> list[dict]:
    """Cards from a helper's last words: one per NEEDS A PERSON line."""
    return [_card(part, n, question, f"NEEDS A PERSON: {question}", HELPER_ASKED, "helper-asked", None)
            for question in needs_person_lines(text)]


def from_left_out(decided: list[dict], parts_by_work: dict) -> list[dict]:
    """Cards from the left-out Decided lines (the `decided.show` shape: `type`, `chose`, `why`, `over`,
    `at`, `task`); `parts_by_work` maps a Work id to its part {"id","title"}. A line whose work is not in
    the map is put under the work's own id and title."""
    cards = []
    for line in decided:
        if line.get("type") != "left out":
            continue
        task = line.get("task") or {}
        part = parts_by_work.get(task.get("work")) or {
            "id": task.get("work") or "no-task", "title": task.get("title") or "no task"}
        question = (f"The helper left out: {line.get('chose', '')} (because {line.get('why', '')}). "
                    "Keep it out, or put it back?")
        evidence = f"{line.get('chose', '')}; over: {line.get('over') or 'nothing named'}"
        cards.append(_card(part, 0, question, evidence, PERSON_LIST[11], "left-out", None, line.get("at")))
    return cards


def save(run: RunPaths, cards: list[dict]) -> list[dict]:
    """Writes the cards that are new and returns only those; the same question on the same part is one card."""
    new = []
    for card in cards:
        card = dict(card, id=card_id(card.get("part") or {}, card.get("question", "")))
        path = run.cards / f"{card['id']}.json"
        if path.exists():
            continue
        write_json(path, card)
        new.append(card)
    return new


def load(run: RunPaths) -> list[dict]:
    """Every card saved in the run: left-out first, then oldest first."""
    cards = []
    try:
        files = sorted(run.cards.glob("*.json"))
    except OSError:
        files = []
    for path in files:
        try:
            cards.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(cards, key=lambda c: (c.get("source") != "left-out", c.get("at") or "", c.get("id", "")))
