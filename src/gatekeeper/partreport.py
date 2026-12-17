"""The report of a part of the plan that ended (switch `part_reports`).

Every part of the team's plan that ends (done, given back, or failed) gets one `PartReport` record (kinds/team.toml):
what was done, what is left in order, where the work is (the branch and its last commit) and the last test result. A
helper writes the words itself, in a file on its branch (`report_path`); when it did not, the program writes them from
the record (`program_report`: only the part, the helper, how it ended, the branch, the commits and the test line, never a
model's words).

The record says so in the plan: `REPORTS_ON` the part, `REPORTED` from the Agent that did the work (the helper's own
Agent, or the laptop's talk-box Agent when the program wrote the report), and `REPORT_OF` the GiveBack when the end was a
give-back. The reports are the team's word, written through the gatekeeper by the laptop's helper identity.

Who writes one, where: the overnight run when a helper ends (`overnight/runner.py`), a helper that gives its part back
itself (`hooks.give_back`) and the program when a gone holder's part is given back (`holdernote.py`). Who reads them:
Talk's "Since you last looked" (`talknext.news`) and the morning summary (`overnight/summary.py`). One end gets one
report, kept by each writer in its own way: the runner takes only the report that is `REPORT_OF` its own record's
GiveBack (`for_giveback`), `hooks.give_back` makes a new GiveBack so none exists, and `holdernote` looks with
`exists_since` first and writes none for an overnight run's helper (the runner writes that part's report).

A run saves a report in a helper's `record.json` under the key `report` (`as_saved`, read back with `from_saved`).

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here. Everything
else is imported inside the functions that need it."""

from __future__ import annotations

import re
from pathlib import Path

from . import giveback

KIND = "PartReport"
FIELDS = ("at", "end", "by", "title", "branch", "commit", "tests", "text", "note")
ENDS = ("done", "given-back", "failed")
BYS = ("helper", "program")
SWITCH = "part_reports"
TESTS_CUT_MAX = 10 * giveback.TESTS_MAX   # a tests line longer than this is cut before it is cleaned down to `giveback.TESTS_MAX`

# the slip lines the laptop's helper needs to record a report
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link {KIND} REPORTS_ON Choice",
    f"link Agent REPORTED {KIND}",
    f"link {KIND} REPORT_OF GiveBack")

REPORT_DIR = ".all-nighter/reports"   # where a helper writes its own report on its branch: <REPORT_DIR>/<part id>.md
TEXT_MAX = 2000   # the store keeps at most 2000 characters in one field (`schema.MAX_TEXT`)
TITLE_MAX = 200
COMMITS_MAX = 20
SUBJECT_MAX = 80
READ_MAX = 1024 * 1024   # a file bigger than this at a ref is not read at all
_ID = re.compile(r"giveback-[a-z0-9-]{1,40}-[0-9a-f]{16}")
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/@-]{0,199}")

# stand-in words (picks page): the verb each end gives in one line
END_WORDS = {
    "done": "finished",   # stand-in words (picks page)
    "given-back": "gave back",   # stand-in words (picks page)
    "failed": "stopped without finishing",   # stand-in words (picks page)
}
# stand-in words (picks page): the same ends after "The program reported “Title”", for a report no helper's Agent made
PROGRAM_END_WORDS = {
    "done": "finished",   # stand-in words (picks page)
    "given-back": "was given back",   # stand-in words (picks page)
    "failed": "stopped without finishing",   # stand-in words (picks page)
}
TALKBOX_NAME = "talk box"   # the name of the talk box's Agent (`decided.TALKBOX_NAME`)
# stand-in words (picks page): what the "why" line of a program report is called for each end
WHY_LABELS = {
    "done": "How it ended",   # stand-in words (picks page)
    "given-back": "Why it went back",   # stand-in words (picks page)
    "failed": "Why it stopped",   # stand-in words (picks page)
}

OPEN_REPORT = "Open the report"   # stand-in words (picks page)
AND_MORE_REPORTS = "and {n} more report{s}"   # stand-in words (picks page)


def more_reports_line(hidden: int) -> str:
    """The news line that follows the part reports shown: how many more there are."""
    return AND_MORE_REPORTS.format(n=hidden, s="" if hidden == 1 else "s")   # stand-in words (picks page)


OFF = "Part reports are switched off here (the switch part_reports in src/gatekeeper/app/switches.json)."   # stand-in words (picks page)
NO_KINDS = "This copy's kinds have no part reports yet; ./start offers the upgrade."   # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow part reports yet; ./start offers a newer one."   # stand-in words (picks page)
NOT_UP = giveback.NOT_UP


class PartReportError(Exception):
    """A plain reason a report cannot be written or recorded."""


def report_path(part_id: str) -> str:
    """The report's path in the repo for one part, where a helper writes its own: `<REPORT_DIR>/<part id>.md`."""
    return f"{REPORT_DIR}/{part_id}.md"


def _secret_pairs(copy=None) -> list[tuple[str, str]]:
    """(text, marker) for the stored Claude token (`[token]`) and each private key text of the kit (`[key]`), longest
    first, read now. A read that fails gives nothing for it: hiding is never what stops a report."""
    from .overnight import safety
    pairs = []
    try:
        pairs += [(t, "[key]") for t in safety.key_texts(copy)]
    except Exception:
        pass
    try:
        token = safety.stored_token()
    except Exception:
        token = None
    if token:
        pairs.append((token, "[token]"))
    return sorted(pairs, key=lambda p: -len(p[0]))


def clean_text(text, limit: int = TEXT_MAX, copy=None, secrets=None) -> str:
    """A report as Markdown made safe to keep: newlines and tabs stay, every other control character is removed, key
    text and the token are shown as `[key]` and `[token]` as the overnight run does (`safety.key_texts` of `copy` and
    `safety.stored_token`, read now; `secrets`, a list of (text, marker), stands in for both when given), any absolute
    or `~` path is removed (as `giveback.clean_tests` does), and it is cut at `limit` characters with `…`."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    for secret, marker in (_secret_pairs(copy) if secrets is None else sorted(secrets, key=lambda p: -len(p[0]))):
        if secret:
            text = text.replace(secret, marker)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    text = giveback._PATH.sub("", text)
    text = "\n".join(line.rstrip() for line in text.split("\n")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _one(text, n: int = giveback.TEXT_MAX) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def program_report(title: str, part_id: str, end: str, why: str, branch: str, commit: str, tests: str, helper: str,
                   commits=()) -> str:
    """The report the program writes from the record: Markdown made only from its arguments (no model, no file content,
    no token, key or home path), at most `TEXT_MAX` characters. It says the part, who worked on it, how it ended and why
    (`why`, one line; the opening lines are `giveback.header_lines`, the ones `giveback.program_note` opens with), the branch and its last
    commit, the last test result (or that none ran), what was left (a helper did not write it down, so read the branch
    and the part's "done when" list) and what was done (`commits`: up to 20 commit subject lines since the helper
    started, each one line; none given says no commits were made). The commit list is last and loses lines from its end
    first when the whole would pass the limit."""
    if end not in ENDS:
        raise PartReportError(f"The end {end!r} is not one of {', '.join(ENDS)}.")   # stand-in words (picks page)
    subjects = [_one(c, SUBJECT_MAX) for c in list(commits)[:COMMITS_MAX]]
    subjects = [s for s in subjects if s]

    def build(shown: int) -> str:
        done = ([f"- {_one(s, SUBJECT_MAX)}" for s in subjects[:shown]]   # stand-in words (picks page)
                + ([f"- … and {len(subjects) - shown} more"] if shown < len(subjects) else []))   # stand-in words (picks page)
        return "\n".join([
            *giveback.header_lines(title, part_id, WHY_LABELS[end], _one(why, giveback.WHY_MAX) or END_WORDS[end], branch,
                                   commit, tests, helper, giveback.WHY_MAX),
            "",
            "## What is left",   # stand-in words (picks page)
            "",
            "No helper wrote down what is left, so read the branch and the part's “done when” list.",   # stand-in words (picks page)
            "",
            "## What was done",   # stand-in words (picks page)
            "",
            *(done or ["No commits were made."]),   # stand-in words (picks page)
            ""])
    for shown in range(len(subjects), -1, -1):
        text = build(shown)
        if len(text) <= TEXT_MAX or shown == 0:
            return text
    return build(0)


def kinds_allow(kinds) -> bool:
    """Whether the kinds in force hold `PartReport` with its fields and the three links with their pairs."""
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and (KIND, "Choice") in kinds.links.get("REPORTS_ON", ())
            and ("Agent", KIND) in kinds.links.get("REPORTED", ())
            and (KIND, "GiveBack") in kinds.links.get("REPORT_OF", ()))


def may_record(copy_dir) -> tuple[bool, str]:
    """(True, "") or (False, OFF / NO_KINDS / NO_SLIP / the gatekeeper is not running), as `giveback.may_record` does,
    with the switch `part_reports`."""
    from . import research, switches, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    if not switches.is_on(SWITCH, copy):
        return False, OFF
    kinds = research._kinds_in_force(copy)
    if not kinds_allow(kinds):
        return False, NO_KINDS
    helper = talkrecords._helper_name(copy)
    if helper is None:
        return False, NOT_UP
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, NO_SLIP
    if talkrecords._slip_allows(book.current(helper), kinds, SLIP_LINES):
        return True, ""
    return False, NO_SLIP


AGENT_QUERY = "MATCH (a:Agent {id: $a}) RETURN a.id AS id"


def agent_in_plan(copy_dir, agent) -> bool:
    """Whether `agent` is an Agent in the plan now (a helper that died before its SessionStart is not), read through the
    copy's read-only connection; False when the plan cannot be read."""
    from .pagedata import PageData, PageDataError
    if not isinstance(agent, str) or not agent:
        return False
    try:
        data = PageData(Path(copy_dir))
    except PageDataError:
        return False
    try:
        return bool(data._read(lambda: data._rows(AGENT_QUERY, {"a": agent})))
    except PageDataError:
        return False
    finally:
        data.close()


def _line(value, what: str, required: bool, limit: int = giveback.TEXT_MAX, cut: bool = False) -> str:
    try:
        return giveback._line(value, what, required, limit, cut)
    except giveback.GiveBackError as e:
        raise PartReportError(str(e)) from None


class _Ctx:
    """What `research._run` needs of a context: the gate."""

    def __init__(self, gate):
        self.gate = gate


def record(copy_dir, part: str, end: str, text: str, branch: str, commit: str, tests: str = "", by: str = "program",
           agent: str | None = None, giveback_id: str | None = None, title: str = "", gate=None, note: str | None = None,
           copy=None) -> str:
    """Record a PartReport through the running gatekeeper as the laptop's helper: the item, `REPORTS_ON` the part,
    `REPORTED` from `agent` (the helper's Agent id, which must be an Agent in the plan) or, when None, the laptop's
    talk-box Agent, and `REPORT_OF` the GiveBack `giveback_id` when given (it must be in the plan). Everything is checked
    before anything is written, so a refusal leaves no half a report. Returns the id (`partreport-<copy>-<16 hex>`).

    `text` goes through `clean_text` (so key text, the token and paths never reach the record) and is refused when
    nothing is left; `tests` through `giveback.clean_tests`; `title` and `commit` are one line; `branch` is
    `giveback.check_branch`'s. `note` is the path of the file the text came from: `report_path(part)` or
    `giveback.note_path(part)` or "" (anything else is refused); when None it is `report_path(part)` for `by="helper"`
    and "" for `by="program"` (the program's own text came from no file). `gate` is a `hooks.Gate` (or anything with
    `submit(request, note=False)`) a caller already holds, as `holdernote.record_end` uses; when None one is opened and
    pinged. `copy` is where `clean_text` finds the kit's keys (the copy folder when None). Raises PartReportError, one
    plain line, when nothing was recorded (switch off, kinds or slip lacking, gatekeeper down, the part or the GiveBack
    not in the plan, a bad end, by, branch, note or text)."""
    import secrets
    from . import actions, client, decided, handout, hooks, research, talkrecords
    from .pagedata import PageData, PageDataError
    copy_path = Path(copy_dir)
    if end not in ENDS:
        raise PartReportError(f"The end {end!r} is not one of {', '.join(ENDS)}, so nothing was recorded.")   # stand-in words (picks page)
    if by not in BYS:
        raise PartReportError(f"Who wrote the report is helper or program, not {by!r}, so nothing was recorded.")   # stand-in words (picks page)
    if not isinstance(part, str) or not giveback._PART.fullmatch(part):
        raise PartReportError("The part must be a part id, so nothing was recorded.")   # stand-in words (picks page)
    if giveback_id is not None and not (isinstance(giveback_id, str) and _ID.fullmatch(giveback_id)):
        raise PartReportError("The give-back is not a give-back id, so nothing was recorded.")   # stand-in words (picks page)
    if note is None:
        note = report_path(part) if by == "helper" else ""
    if note not in ("", report_path(part), giveback.note_path(part)):
        raise PartReportError(f"The note must be at {report_path(part)}, so nothing was recorded.")   # stand-in words (picks page)
    fields = {"end": end, "by": by, "note": note,
              "title": _line(title, "title", False, TITLE_MAX),
              "branch": _line(branch, "branch", True), "commit": _line(commit, "commit", True)}
    try:
        giveback.check_branch(fields["branch"])
    except giveback.GiveBackError as e:
        raise PartReportError(str(e)) from None
    if not isinstance(text, str):
        raise PartReportError("The text must be text, so nothing was recorded.")   # stand-in words (picks page)
    fields["text"] = clean_text(text, TEXT_MAX, copy=copy if copy is not None else copy_path)
    if not fields["text"]:
        raise PartReportError("The text is empty, so nothing was recorded.")   # stand-in words (picks page)
    fields["tests"] = giveback.clean_tests(_line(tests, "tests", False, TESTS_CUT_MAX, cut=True))
    name = client.copy_name(copy_path)
    if name is None:
        raise PartReportError("this folder is not a copy folder")   # stand-in words (picks page)
    ok, line = may_record(copy_path)
    if not ok:
        raise PartReportError(line)
    if gate is None:
        ctx = talkrecords._Gate(copy_path)
        try:
            answer = ctx.gate.call({"op": "ping"})
        except hooks.Abandon:
            raise PartReportError("The gatekeeper was asked but did not answer in time; nothing was recorded.") from None   # stand-in words (picks page)
        if ctx.gate.down or answer is None or not answer.get("ok"):
            raise PartReportError(NOT_UP)
    else:
        ctx = _Ctx(gate)
    if agent is not None and not decided.is_copys_agent(agent, name):
        raise PartReportError(f"{agent} is not an Agent of this laptop, so nothing was recorded.")   # stand-in words (picks page)
    try:
        data = PageData(copy_path)
    except PageDataError as e:
        raise PartReportError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    try:
        try:
            parts = handout._plan(data)
            known = {g["id"] for g in giveback.every(data)} if giveback_id else set()
            agent_there = agent is None or bool(data._read(lambda: data._rows(AGENT_QUERY, {"a": agent})))
        except PageDataError as e:
            raise PartReportError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    finally:
        data.close()
    if part not in parts:
        raise PartReportError(f"The part {part} is not a part in the plan now, so nothing was recorded.")   # stand-in words (picks page)
    if not agent_there:
        raise PartReportError(f"{agent} is not an Agent in the plan, so nothing was recorded.")   # stand-in words (picks page)
    if giveback_id and giveback_id not in known:
        raise PartReportError(f"The give-back {giveback_id} is not in the plan, so nothing was recorded.")   # stand-in words (picks page)
    try:
        giver = agent or decided.talkbox_agent(copy_path)
    except decided.DecidedError as e:
        raise PartReportError(str(e)) from None
    rid = f"{actions.id_prefix(KIND, name)}{secrets.token_hex(8)}"
    steps = [("partreport", {"action": "add_item", "kind": KIND, "item_id": rid, "fields": fields}),
             research._link_step("REPORTS_ON", rid, part),
             research._link_step("REPORTED", giver, rid),
             *([research._link_step("REPORT_OF", rid, giveback_id)] if giveback_id else [])]
    try:
        research._run(ctx, steps, True, "part report")
    except research.ResearchError as e:
        raise PartReportError(str(e)) from None
    return rid


# ---- the reads ----------------------------------------------------------------------------------

REPORTS = ("MATCH (r:PartReport)-[:REPORTS_ON]->(c:Choice) OPTIONAL MATCH (a:Agent)-[:REPORTED]->(r) "
           "OPTIONAL MATCH (r)-[:REPORT_OF]->(g:GiveBack) "
           "RETURN r.id AS id, r.at AS at, r.end AS end, r.by AS by, r.title AS title, r.branch AS branch, "
           "r.commit AS commit, r.tests AS tests, r.text AS text, r.note AS note, c.id AS part, a.id AS agent, "
           "a.name AS helper, g.id AS giveback ORDER BY r.at DESC, r.id DESC")


def every(data) -> list[dict]:
    """Every report, newest first: `{"id", "at", "end", "by", "title", "branch", "commit", "tests", "text", "note",
    "part", "agent", "helper", "giveback"}` (`agent`, `helper` and `giveback` None when the record has none). [] when
    the kinds have no PartReport. Reads through `data`'s own read-only connection."""
    if not kinds_allow(giveback._kinds_of(data)):
        return []

    def ask():
        out: dict[str, dict] = {}
        order = []
        for r in data._rows(REPORTS):
            if r["id"] not in out:
                out[r["id"]] = {k: (r[k] if isinstance(r[k], str) else "") for k in
                                ("id", "at", "end", "by", "title", "branch", "commit", "tests", "text", "note", "part")}
                out[r["id"]].update(agent=r["agent"], helper=r["helper"], giveback=r["giveback"])
                order.append(r["id"])
            else:
                e = out[r["id"]]
                for k in ("agent", "helper", "giveback"):
                    if e[k] is None and r[k] is not None:
                        e[k] = r[k]
        return [out[i] for i in order]
    return data._read(ask)


def get(data, report_id: str) -> dict | None:
    """The report with this id, or None."""
    return next((r for r in every(data) if r["id"] == report_id), None)


def for_part(data, part: str) -> list[dict]:
    """The reports of one part, newest first."""
    return [r for r in every(data) if r["part"] == part]


def newest(data, part: str) -> dict | None:
    """The newest report of one part, or None."""
    return next(iter(for_part(data, part)), None)


def for_giveback(data, giveback_id: str) -> dict | None:
    """The report that is `REPORT_OF` this GiveBack (the newest if several), or None."""
    return next((r for r in every(data) if r["giveback"] == giveback_id), None)


def exists_since(data, part: str, branch: str, since_at: str) -> bool:
    """Whether a report of `part` on `branch` was recorded at or after `since_at` (a UTC time as the records hold it):
    the check a writer makes first, so one end never gets two reports."""
    return any(r["part"] == part and r["branch"] == branch and r["at"] >= (since_at or "") for r in every(data))


# ---- the words ----------------------------------------------------------------------------------

def names_helper(report: dict) -> bool:
    """Whether `line` names a helper for this report (the program's own report names none)."""
    return not (str(report.get("agent") or "").endswith("-talkbox") or (report.get("helper") or "").strip() == TALKBOX_NAME)


def line(report: dict, name: str | None = None) -> str:
    """The one line a person reads for a report: `<helper or "A helper"> <end word> “<title or part id>” at <at>`, such as
    `helper 02 finished “Title” at 2026-12-10T03:04:05Z`; no ` at …` when the report has no time. `name` is the helper's
    name to show in place of the stored one (the news leaves a session id off)."""
    who = (name or report.get("helper") or "").strip() or "A helper"   # stand-in words (picks page)
    what = _one(report.get("title")) or _one(report.get("part")) or "a part"   # stand-in words (picks page)
    at = _one(report.get("at"))
    if str(report.get("agent") or "").endswith("-talkbox") or who == TALKBOX_NAME:   # the program wrote it, no helper's Agent did
        return f"The program reported “{what}” {PROGRAM_END_WORDS.get(report.get('end'), 'ended')}" + (f" at {at}" if at else "")   # stand-in words (picks page)
    return f"{who} {END_WORDS.get(report.get('end'), 'ended')} “{what}”" + (f" at {at}" if at else "")   # stand-in words (picks page)


SAVED_KEYS = ("id", "at", "end", "by", "title", "branch", "commit", "tests", "text", "note", "part")


def as_saved(report: dict) -> dict:
    """The shape a run saves in a helper's `record.json` under `report`: `{"id" (None when it could not be recorded),
    "at", "end", "by", "title", "branch", "commit", "tests", "text", "note", "part", "line"}`. A missing field is ""."""
    saved = {k: (report.get(k) if isinstance(report.get(k), str) else "") for k in SAVED_KEYS}
    saved["id"] = report.get("id") if isinstance(report.get("id"), str) and report.get("id") else None
    saved["line"] = line(report)
    return saved


def from_saved(saved) -> dict:
    """What `as_saved` saved, back in the shape `every` gives (`agent`, `helper` and `giveback` None: the saved shape
    does not keep them); a saved value that is not a dict gives all fields empty."""
    saved = saved if isinstance(saved, dict) else {}
    out = {k: (saved.get(k) if isinstance(saved.get(k), str) else "") for k in SAVED_KEYS}
    out["id"] = saved.get("id") if isinstance(saved.get("id"), str) and saved.get("id") else None
    out.update(agent=None, helper=None, giveback=None)
    return out


# ---- the file on a branch -------------------------------------------------------------------------

def read_on_branch(project_dir, ref: str, path: str) -> str | None:
    """The text of `path` at `ref` in the project's repo, read-only through the run's own git (`overnight.merge._git`
    with `read=True`: no repository hook, no login, no lazy fetch), None when it is not there, is not a file, is bigger
    than 1 MiB or cannot be read. Read as text and cut at `TEXT_MAX * 2` bytes. Never raises."""
    if not (isinstance(ref, str) and _REF.fullmatch(ref) and ".." not in ref and isinstance(path, str)
            and path and not path.startswith(("/", "-", "~")) and ".." not in path.split("/") and "\0" not in path):
        return None
    from .overnight import merge
    spec = f"{ref}:{path}"
    try:
        size = merge._git(Path(project_dir), "cat-file", "-s", spec, read=True)
        if size.returncode != 0 or not size.stdout.strip().isdigit() or int(size.stdout.strip()) > READ_MAX:
            return None
        done = merge._git(Path(project_dir), "cat-file", "blob", spec, read=True)
        if done.returncode != 0:
            return None
        return done.stdout.encode("utf-8", "ignore")[: TEXT_MAX * 2].decode("utf-8", "ignore")
    except Exception:
        return None
