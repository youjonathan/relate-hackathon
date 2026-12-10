"""Cards: the calls that go to a person, one file each in the run folder."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from gatekeeper import saidback

from .layout import RunPaths, utc_now, write_json
from .procs import read_stamped
from .prompt import line_words, needs_person_lines

COMMAND_MAX = 120
EVIDENCE_MAX = 400
REFUSED_EVIDENCE_MAX = 2000
HELPER_ASKED = "the helper said this needs a person"
NOT_ALLOWED = "a call the run does not let a helper make"

# Which line of the team's Rights record a refused command falls under: the first row whose pattern finds
# the command wins. Rows are (pattern, line key).
REFUSED_LINES = [
    (re.compile(r"\bgit\b.*\s(-d|-D|--delete|--force|-f|--force-with-lease)\b|\bgit\s+(branch\s+-[dD]|reset\s+--hard|clean\b)"), "smaller"),
    (re.compile(r"\bgit\s+push\b|\bpublish\b|\bdeploy|\brelease\b|\btwine\s+upload\b|\bgh\s+(pr|release|repo|issue|gist)\b"), "public"),
    (re.compile(r"\b(sendmail|mail|mutt|msmtp|slack|telegram|discord)\b|hooks\.slack\.com|\bgh\s+api\b"), "public"),
    (re.compile(r"\b(aws|gcloud|az|terraform|railway|wrangler|modal|vercel|flyctl|fly|heroku|netlify|doctl)\b|\bsign.?up\b"), "money"),
    (re.compile(r"\b(security|ssh|ssh-keygen|ssh-add|scp|sudo|gpg|passwd)\b|\blogin\b|\bauth\b|API_KEY|\.pem\b"), "signin"),
]


def why_for(command: str, rights: dict | None = None) -> str:
    """The words of the Rights line a refused command falls under (`rights` is the record in force; the
    starter's words when it is None or lacks the line), or a plain sentence when none of the table's rows
    finds it. A refused call is a card whatever the line's `who`: the run's sandbox refused it."""
    for pattern, key in REFUSED_LINES:
        if pattern.search(command or ""):
            return line_words(rights, key)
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
_HEREDOC = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|([\w.-]+))")


def _skip_heredocs(command: str, i: int, pending: list[tuple[str, bool]]) -> int:
    """The index after the here-document bodies that start at `i` (the line after the one that named them):
    each body runs up to the line that is exactly its word (tabs stripped first for `<<-`), and that line
    goes with it. A body with no closing line runs to the end."""
    for word, strip in pending:
        while i < len(command):
            end = command.find("\n", i)
            line = command[i:len(command) if end < 0 else end]
            i = len(command) if end < 0 else end + 1
            if (line.lstrip("\t") if strip else line) == word:
                break
    return i


def _arith_end(command: str, start: int) -> int:
    """The index just past the `))` that closes the `((` whose first `(` is at `start`, or the end of the command."""
    depth, i = 0, start
    while i < len(command):
        if command[i] == "(":
            depth += 1
        elif command[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(command)


_ARITH_LEAD = re.compile(r"(?:(?:if|elif|while|until|for|then|do|else)\s*)?")  # what may stand before `((`


def _segments(command: str) -> list[str]:
    """The parts of a compound command, cut at `;`, `&&`, `||`, `|` and new lines outside quotes. The body
    of a here-document (`<<WORD`, `<<'WORD'`, `<<"WORD"`, `<<-WORD`: every line up to the one that is exactly
    the word) is never a part. In double quotes `\\"` does not close the quote, and a backslash outside quotes
    keeps the next character with it. An unclosed quote is not split further."""
    parts, buf, quote, i = [], "", "", 0
    pending: list[tuple[str, bool]] = []
    while i < len(command):
        ch = command[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < len(command):
                buf += command[i:i + 2]
                i += 2
                continue
            buf += ch
            if ch == quote:
                quote = ""
        elif ch == "\\" and i + 1 < len(command):
            buf += command[i:i + 2]
            i += 2
            continue
        elif ch in "\"'":
            quote, buf = ch, buf + ch
        else:
            if command.startswith("$((", i) or (command.startswith("((", i) and _ARITH_LEAD.fullmatch(buf.strip())):
                # arithmetic (bare, or after if/for/while): its `<<` is a shift, never a here-document
                end = _arith_end(command, i + 1 if command[i] == "$" else i)
                buf += command[i:end]
                i = end
                continue
            if command.startswith("<<", i) and re.match(r"let\s", buf.lstrip()):  # `let x=1<<3`: a shift
                buf += "<<"
                i += 2
                continue
            doc = _HEREDOC.match(command, i) if command.startswith("<<", i) and not command.startswith("<<<", i) \
                and not (i and command[i - 1] == "<") else None
            if doc:
                word = doc.group(2) if doc.group(2) is not None else doc.group(3) if doc.group(3) is not None else doc.group(4)
                pending.append((word, doc.group(1) == "-"))
                buf += doc.group(0)
                i = doc.end()
                continue
            found = _SEPARATORS.match(command, i)
            if found:
                parts.append(buf)
                buf, i = "", found.end()
                if found.group(0) == "\n" and pending:
                    i = _skip_heredocs(command, i, pending)
                    pending = []
                continue
            buf += ch
        i += 1
    parts.append(buf)
    return [part.strip() for part in parts if part.strip()]


def _deny_prefixes() -> list[str]:
    from .claude import DENIED  # late: claude imports the real-session tools
    return [rule[len("Bash("):-1].removesuffix(":*") for rule, _ in DENIED if rule.startswith("Bash(")]


def _first_refused_segment(command: str) -> str | None:
    prefixes = _deny_prefixes()
    for segment in _segments(command or ""):
        if any(segment == p or segment.startswith(p + " ") for p in prefixes):
            return segment
    return None


def refused_part(command: str, denial_text: str = "") -> str:
    """The part of a command that was refused: the command named in Claude Code's denial text (cut to its
    first part the deny list refuses, when one is), else the first part the run's deny list refuses, else
    the command itself."""
    found = _DENIED_COMMAND.search(denial_text or "")
    if found:
        named = found.group(1).strip()
        return _first_refused_segment(named) or named
    return _first_refused_segment(command) or command


def _refused_card(part: dict, n: int, command: str, evidence: str, at: str | None, denial_text: str = "",
                  rights: dict | None = None) -> dict:
    """The card of a refused call. `why_for` reads the whole refused part (before it is cut to `COMMAND_MAX`),
    else the whole command. `evidence` is kept in this order up to `REFUSED_EVIDENCE_MAX` characters: the
    refused part, the denial text, then the whole command."""
    whole = refused_part(command, denial_text)
    shown = _cut(whole, COMMAND_MAX)
    why = why_for(whole, rights)
    if why == NOT_ALLOWED:
        why = why_for(command, rights)
    question = f"The helper on {part.get('title', '')} wanted to run {shown}. Should it?"
    kept = []
    for text in (whole, (denial_text or "").strip(), command, evidence):
        if text and text not in kept:
            kept.append(text)
    kept = "\n".join(kept)
    card = _card(part, n, question, kept, why, "refused-call", shown, at)
    card["evidence"] = _cut(kept, REFUSED_EVIDENCE_MAX)
    return card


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


def from_claude(stream: Path, part: dict, n: int, rights: dict | None = None) -> list[dict]:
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
                        _result_text(block), rights))
        elif kind == "result":
            result_text = str(obj.get("result") or "")
            for i, denial in enumerate(obj.get("permission_denials") or []):
                if not isinstance(denial, dict):
                    continue
                tool = str(denial.get("tool_name") or "a tool")
                given = denial.get("tool_input") if isinstance(denial.get("tool_input"), dict) else {}
                key = str(denial.get("tool_use_id") or f"denial-{i}")
                refused.setdefault(key, _refused_card(
                    part, n, _denial_command(tool, given), f"{tool} {json.dumps(given, sort_keys=True)}", when,
                    rights=rights))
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


def from_codex(stream: Path, part: dict, n: int, rights: dict | None = None) -> list[dict]:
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
                cards.append(_refused_card(part, n, _unwrap(item.get("command")), evidence, when,
                                           rights=rights))
    return cards + asked


def from_final_text(text: str, part: dict, n: int) -> list[dict]:
    """Cards from a helper's last words: one per NEEDS A PERSON line."""
    return [_card(part, n, question, f"NEEDS A PERSON: {question}", HELPER_ASKED, "helper-asked", None)
            for question in needs_person_lines(text)]


def from_left_out(decided: list[dict], parts_by_work: dict, rights: dict | None = None) -> list[dict]:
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
        cards.append(_card(part, 0, question, evidence, line_words(rights, "smaller"), "left-out", None, line.get("at")))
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
