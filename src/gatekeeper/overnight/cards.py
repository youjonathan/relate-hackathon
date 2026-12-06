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


_DENIED_COMMAND = re.compile(r"Permission to use \S+ with command (.+?) has been denied\.", re.DOTALL)
_SEPARATORS = re.compile(r"\n|;|&&|\|\||\|")


def _segments(command: str) -> list[str]:
    """The parts of a compound command, cut at `;`, `&&`, `||`, `|` and new lines outside quotes. A here-document
    body is skipped; an unclosed quote is not split further."""
    parts, buf, quote, i = [], "", "", 0
    while i < len(command):
        ch = command[i]
        if quote:
            buf += ch
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote, buf = ch, buf + ch
        else:
            found = _SEPARATORS.match(command, i)
            if found:
                parts.append(buf)
                buf, i = "", found.end()
                continue
            buf += ch
        i += 1
    parts.append(buf)
    return [part.strip() for part in parts if part.strip()]


def refused_part(command: str, denial_text: str = "") -> str:
    """The part of a command that was refused: the command named in Claude Code's denial text when there is
    one, else the first part the run's deny list refuses, else the command itself."""
    found = _DENIED_COMMAND.search(denial_text or "")
    if found:
        return found.group(1).strip()
    from .claude import DENIED  # late: claude imports the real-session tools
    prefixes = [rule[len("Bash("):-1].removesuffix(":*") for rule, _ in DENIED if rule.startswith("Bash(")]
    for segment in _segments(command or ""):
        if any(segment == p or segment.startswith(p + " ") for p in prefixes):
            return segment
    return command


def _refused_card(part: dict, n: int, command: str, evidence: str, at: str | None, denial_text: str = "") -> dict:
    shown = _cut(refused_part(command, denial_text), COMMAND_MAX)
    question = f"The helper on {part.get('title', '')} wanted to run {shown}. Should it?"
    return _card(part, n, question, evidence, why_for(shown), "refused-call", shown, at)


# The text Claude Code gives back for a call it refused for want of permission (headless, no one to
# ask). No real example was seen; these are the documented forms: "Claude requested permissions to use
# Bash, but you haven't granted it yet.", "Permission to use Bash has been denied.", "Permission denied:
# ...", "... requires approval".
_DENIED_TEXT = re.compile(r"requested permissions? to use|haven.t granted it|permission to use .{0,60}?(?:has been )?denied|"
                          r"permission denied|requires? (?:approval|permission)|not allowed to use|was denied", re.IGNORECASE)


def _blocks(message) -> list[dict]:
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        content = " ".join(str(b.get("text") or "") for b in content if isinstance(b, dict))
    return str(content or "")


# Best effort: what a Bash `tool_result` says when Claude Code's sandbox refused the command (not a
# permission denial: a write outside the folder, a network call). No real refusal was seen. Only these
# signs count: "Operation not permitted", a Seatbelt line ("deny(1)", or "Sandbox: ... deny"), and a
# refused or unresolved connection to a host that is neither this computer nor a package registry, and
# Claude Code's own network refusals ("Connection blocked by network allowlist", "CONNECT tunnel failed,
# response 403"). A test
# name that holds "sandbox" or a refused connection to localhost is an ordinary failure, not a refusal.
_SANDBOX_TEXT = re.compile(r"operation not permitted|\bdeny\(\d+\)|^\s*sandbox:.*\bdeny\b|"
                           r"connection blocked by network allowlist|connect tunnel failed,? response 403", re.IGNORECASE | re.MULTILINE)
_HOST_TEXT = re.compile(r"failed to connect to\s+\[?([^\s\]:]+)|could not resolve host:?\s*([^\s:]+)|"
                        r"unable to access\s+'?(?:\w+://)?\[?([^\s/'\]:]+)|"
                        r"connect(?:ion)? (?:to|refused:?)\s+(?:\w+://)?\[?([a-z0-9][a-z0-9.-]*\.[a-z]{2,})", re.IGNORECASE)
_REGISTRIES = ("registry.npmjs.org", "pypi.org", "files.pythonhosted.org")


def _local_host(host: str) -> bool:
    host = host.strip("[]").lower()
    return (host in ("localhost", "::1", "0.0.0.0") or host.startswith("127.") or host.endswith(".localhost")
            or host.endswith(".local"))


def sandbox_refused(text: str) -> bool:
    """True when a tool result's error text shows the sandbox refused the command."""
    if _SANDBOX_TEXT.search(text):
        return True
    if any(host in text for host in _REGISTRIES):
        return False
    for found in _HOST_TEXT.finditer(text):
        host = next((g for g in found.groups() if g), "")
        if host and not _local_host(host):
            return True
    return False


def _denial_command(tool: str, given: dict) -> str:
    return str(given.get("command") or " ".join(
        [tool] + [str(v) for v in given.values() if isinstance(v, (str, int))][:1]))


def from_claude(stream: Path, part: dict, n: int) -> list[dict]:
    """Cards (the `cards/<id>.json` shape in layout) from the whole of a Claude helper's stream, so a
    helper the run stopped (no `result` line) still gives its cards: every NEEDS A PERSON line of every
    assistant message's text blocks, and every refused call. A refused call is read from two places,
    counted once by its `tool_use_id`: a `user` message's `tool_result` block with `is_error` true and a
    permission-denied text (matched to its `tool_use` block in an earlier assistant message for the
    command), and the final `result` line's `permission_denials` (entries of `tool_name`, `tool_use_id`,
    `tool_input`). Best effort: real runs so far had no denial, so both shapes are Claude Code's
    documented ones and the denied text is matched on its documented wordings. A call a hook blocked is
    not a card. A Bash result that is an error and whose text shows the sandbox refused the command (an
    operation not permitted, a Seatbelt deny line, a network refusal to a host that is not a package registry)
    is a card too, best effort: no real refusal was seen, so the words are matched plainly. The command is
    shown, never run."""
    uses: dict[str, tuple[str, dict]] = {}
    refused: dict[str, dict] = {}
    asked: list[dict] = []
    result_text = ""
    for when, obj in _stream_objects(stream):
        kind = obj.get("type")
        if kind == "assistant":
            for block in _blocks(obj.get("message")):
                if block.get("type") == "tool_use" and block.get("id"):
                    given = block.get("input") if isinstance(block.get("input"), dict) else {}
                    uses[str(block["id"])] = (str(block.get("name") or "a tool"), given)
                elif block.get("type") == "text":
                    asked += from_final_text(str(block.get("text") or ""), part, n)
        elif kind == "user":
            for block in _blocks(obj.get("message")):
                if (block.get("type") == "tool_result" and block.get("is_error") is True
                        and (_DENIED_TEXT.search(_result_text(block)) or (
                            uses.get(str(block.get("tool_use_id") or ""), ("Bash", {}))[0] == "Bash"
                            and sandbox_refused(_result_text(block))))):
                    tid = str(block.get("tool_use_id") or "")
                    tool, given = uses.get(tid, ("a tool", {}))
                    key = tid or f"line-{len(refused)}"
                    refused.setdefault(key, _refused_card(
                        part, n, _denial_command(tool, given),
                        f"{tool} {json.dumps(given, sort_keys=True)}: {_result_text(block)}", when,
                        _result_text(block)))
        elif kind == "result":
            result_text = str(obj.get("result") or "")
            for i, denial in enumerate(obj.get("permission_denials") or []):
                if not isinstance(denial, dict):
                    continue
                tool = str(denial.get("tool_name") or "a tool")
                given = denial.get("tool_input") if isinstance(denial.get("tool_input"), dict) else {}
                key = str(denial.get("tool_use_id") or f"denial-{i}")
                refused.setdefault(key, _refused_card(
                    part, n, _denial_command(tool, given), f"{tool} {json.dumps(given, sort_keys=True)}", when))
    cards = list(refused.values()) + asked
    if result_text:
        cards += from_final_text(result_text, part, n)  # the same line as in a message: one card in `save`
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
    """Cards from a Codex helper's whole stream: each command the sandbox refused and each NEEDS A PERSON
    line of every agent message (a question asked mid-run is kept). Best effort: no real refusal was seen. A refused command is a finished
    `command_execution` item whose status is `declined` or `rejected`, or whose status is `failed` and
    whose output says the sandbox stopped it (operation not permitted, permission denied, read-only
    file system, no network). Real failed commands that only returned an error (exit 1) are not cards."""
    cards, asked = [], []
    for when, obj in _stream_objects(stream):
        item = obj.get("item") if isinstance(obj.get("item"), dict) else None
        if not item or obj.get("type") != "item.completed":
            continue
        if item.get("type") == "agent_message":
            asked += from_final_text(str(item.get("text") or ""), part, n)
        elif item.get("type") == "command_execution":
            status = str(item.get("status") or "")
            output = str(item.get("aggregated_output") or "")
            if status in ("declined", "rejected") or (
                    status == "failed" and _REFUSED_OUTPUT.search(output)):
                evidence = f"command {status}, exit {item.get('exit_code')}: {output}"
                cards.append(_refused_card(part, n, _unwrap(item.get("command")), evidence, when))
    return cards + asked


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
