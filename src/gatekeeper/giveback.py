"""Giving a part back to the open list, with a state note (switch `work_list`, docs/work-list.md).

When a helper cannot finish its part (its sign-in is near its limit, its process ended, or the overnight run stopped it
at the cap) the part goes back to open instead of staying stuck. Before it does, a short state note is committed on the
part's own branch: what is finished, what is left in order, and where the work is. A helper writes it itself; when the
helper is gone first, the program writes it from the record (the branch, its last commit, the last test results).

The `GiveBack` record (kinds/team.toml) says so in the plan: `GIVES_BACK` to the part, `RETURNS` to the Handout that was
in force (which is then no longer in force, so the part is open again), and `GAVE_BACK` from the Agent that gave it
back (the helper's own Agent, or the laptop's talk-box Agent when the program did it). A Handout that hands the part on
afterwards `CARRIES` the GiveBack, and the helper it goes to hears one fixed line the program makes from the record
(`carry_line`), never a model's words; the note reaches that helper only as a file in the repo it works in.

This module is deliberately small and self-contained so that other builds that free a part (a dead holder's claim) can
reuse `program_note`, `write_note` and `record`.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here.
Everything else is imported inside the functions that need it."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

KIND = "GiveBack"
FIELDS = ("at", "reason", "why", "note", "branch", "commit", "tests", "by")
REASONS = ("near", "ended", "cap")
BYS = ("helper", "program")

# the slip lines the laptop's helper needs to record a give-back and a carry-on
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link {KIND} GIVES_BACK Choice",
    f"link {KIND} RETURNS Handout",
    f"link Agent GAVE_BACK {KIND}",
    f"link Handout CARRIES {KIND}")

NOTE_DIR = ".all-nighter/given-back"   # where a state note lives in the repo, one file per part: <NOTE_DIR>/<part id>.md
WHY_MAX = 300
TESTS_MAX = 300
TESTS_CUT_MAX = 10 * TESTS_MAX   # a tests line longer than this is cut before it is cleaned down to `TESTS_MAX`

# stand-in words (picks page): the plain line each reason gives in the record and on the work list
REASON_WHY = {
    "near": "Its sign-in is near its limit, so it gave the part back.",   # stand-in words (picks page)
    "ended": "Its process ended before the part was done, so the part went back.",   # stand-in words (picks page)
    "cap": "The overnight run stopped it at the cap, so the part went back.",   # stand-in words (picks page)
}

NO_KINDS = "This copy's kinds have no give-backs yet; ./start offers the upgrade."   # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow give-backs yet; ./start offers a newer one."   # stand-in words (picks page)
OFF = "Giving a part back is switched off here (the switch work_list in src/gatekeeper/app/switches.json)."   # stand-in words (picks page)
NOT_UP = "The gatekeeper is not running, so nothing was recorded."   # stand-in words (picks page)
NOT_YOURS = ("That part was handed to another laptop, so this laptop cannot give it back; nothing was recorded.")   # stand-in words (picks page)
NOT_HELD = "This helper's current task is not on that part, so it cannot give it back; nothing was recorded."   # stand-in words (picks page)
TEXT_MAX = 200
BRANCH_MAX = 200
_PART = re.compile(r"[a-z][a-z0-9-]{0,63}")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,%d}" % (BRANCH_MAX - 1))
# an absolute or home path inside a test result line: it names this laptop's folders and is never recorded
_PATH = re.compile(r"(?<![\w./~-])~?/[^\s:;,)\]\"']+")


class GiveBackError(Exception):
    """A plain reason a give-back cannot be written or recorded."""


def note_path(part_id: str) -> str:
    """The note's path in the repo for one part: `<NOTE_DIR>/<part id>.md` (a part id is `choice-...`, safe as a name)."""
    return f"{NOTE_DIR}/{part_id}.md"


def clean_tests(text, limit: int = TESTS_MAX) -> str:
    """A test result as one line of printable text, any absolute (or `~`) path removed, cut at `limit` with `…`."""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))
    text = re.sub(r"\s+", " ", _PATH.sub("", "".join(c for c in text if c.isprintable() or c == " "))).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def check_branch(branch) -> str:
    """The branch name when it is one a run or a helper's folder can have (letters, digits, `.`, `_`, `/` and `-`, at
    most 200, not starting with `-` or `.`, no `..`, not ending `.lock`: the run's own `overnight/<run id>/<nn>-<slug>`
    is one), else GiveBackError."""
    if (not isinstance(branch, str) or not _BRANCH.fullmatch(branch) or ".." in branch or branch.endswith((".lock", "/", "."))):
        raise GiveBackError("The branch is not a plain branch name, so nothing was recorded.")   # stand-in words (picks page)
    return branch


def kinds_allow(kinds) -> bool:
    """Whether the kinds in force hold `GiveBack` with its fields and the four links (`GIVES_BACK`, `RETURNS`,
    `GAVE_BACK`, `CARRIES`) with their pairs."""
    return (KIND in kinds.fields and set(FIELDS) <= set(kinds.fields[KIND])
            and (KIND, "Choice") in kinds.links.get("GIVES_BACK", ())
            and (KIND, "Handout") in kinds.links.get("RETURNS", ())
            and ("Agent", KIND) in kinds.links.get("GAVE_BACK", ())
            and ("Handout", KIND) in kinds.links.get("CARRIES", ()))


def may_record(copy_dir) -> tuple[bool, str]:
    """(True, "") or (False, NO_KINDS / NO_SLIP / the gatekeeper is not running), as `handout.may_record` does."""
    from . import research, switches, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    if not switches.is_on("work_list", copy):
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


def one_line(text, n: int = TEXT_MAX) -> str:
    """`text` as one trimmed line (control characters and runs of space become one space), cut at `n` with `…`."""
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def header_lines(part_title: str, part_id: str, why_label: str, why: str, branch: str, commit: str, tests: str,
                 helper: str, why_limit: int = TEXT_MAX) -> list[str]:
    """The lines a program-written note or report opens with, shared by `program_note` and `partreport.program_report`:
    the title, a blank line, then the part, who started it, the why (under `why_label`), the branch and its last commit
    and the last test results (or that none ran)."""
    return [
        f"# {one_line(part_title) or part_id}",   # stand-in words (picks page)
        "",
        f"- Part: {one_line(part_id)}",   # stand-in words (picks page)
        f"- Started by: {one_line(helper) or 'a helper'}",   # stand-in words (picks page)
        f"- {why_label}: {one_line(why, why_limit)}",   # stand-in words (picks page)
        f"- Branch: {one_line(branch)}, last commit {one_line(commit)}",   # stand-in words (picks page)
        f"- Last test results: {clean_tests(tests) or 'none ran'}"]   # stand-in words (picks page)


def program_note(part_title: str, part_id: str, reason: str, branch: str, commit: str, tests: str,
                 helper: str) -> str:
    """The state note the program writes from the record when the helper is gone: Markdown, plain words, made only from
    its arguments (no model, no file content, no token, key or home path). It says the part, who started it, why it went
    back (`REASON_WHY`), the branch and its last commit, the last test results (or that none ran), and that what is
    finished and what is left must be read from the branch's commits since a helper did not write them down."""
    if reason not in REASONS:
        raise GiveBackError(f"The reason {reason!r} is not one of {', '.join(REASONS)}.")   # stand-in words (picks page)
    return "\n".join([
        *header_lines(part_title, part_id, "Why it went back", REASON_WHY[reason], branch, commit, tests, helper),
        "",
        "No helper wrote down what is finished and what is left, so read it from the commits on this branch.",   # stand-in words (picks page)
        ""])


def write_note(worktree, part_id: str, text: str, message: str, branch: str) -> str:
    """Write `text` to `note_path(part_id)` in the git worktree and commit it on `branch`, which must be the branch
    checked out there. Every git command is the run's own (`overnight.merge._git`: no repository hook, no fsmonitor, no
    replace objects, no logins, no lazy fetch, no optional locks, the author from the repo's own settings falling back
    to the run's) and the diff takes no textconv or external program. Returns the new commit id. Raises GiveBackError,
    one plain line, when the folder is not a worktree on `branch`, a link stands where the note goes, or git fails."""
    from .overnight import merge   # late: this module imports nothing heavy at load
    if not isinstance(part_id, str) or not _PART.fullmatch(part_id):
        raise GiveBackError(f"{part_id!r} is not a part id, so no note was written.")   # stand-in words (picks page)
    check_branch(branch)
    tree = Path(worktree)

    def git(*args, **kw):
        try:
            return merge._git(tree, *args, **kw)
        except (OSError, ValueError, subprocess.SubprocessError, merge.CouldNotCheck) as e:
            raise GiveBackError(f"git could not run in the working folder ({type(e).__name__}), so no note was written.") from None   # stand-in words (picks page)

    inside = git("rev-parse", "--is-inside-work-tree")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise GiveBackError("The working folder is not a git worktree, so no note was written.")   # stand-in words (picks page)
    head = git("symbolic-ref", "--short", "-q", "HEAD")
    if head.returncode != 0 or not head.stdout.strip():
        raise GiveBackError("The working folder is not on a branch, so no note was written.")   # stand-in words (picks page)
    if head.stdout.strip() != branch:
        raise GiveBackError(f"The working folder is on {head.stdout.strip()}, not {branch}, so no note was written.")   # stand-in words (picks page)
    path = tree / note_path(part_id)
    for link in (tree / NOTE_DIR.split("/")[0], tree / NOTE_DIR, path):   # a link a helper left would send the note elsewhere
        if link.is_symlink():
            raise GiveBackError("A link stands where the note goes, so no note was written.")   # stand-in words (picks page)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    except OSError as e:
        raise GiveBackError(f"The note could not be written in the working folder ({type(e).__name__}).") from None   # stand-in words (picks page)
    added = git("add", "--", note_path(part_id))
    if added.returncode != 0:
        raise GiveBackError(f"git did not take the note: {added.stderr.strip()[:200]}")   # stand-in words (picks page)
    if git("diff", "--cached", "--quiet", *safety_diff(), "--", note_path(part_id)).returncode != 0:
        done = git("-c", "commit.gpgsign=false", "commit", "--no-verify", "--no-gpg-sign", "-m", message or "Give the part back",
                   "--", note_path(part_id), identity=True)
        if done.returncode != 0:
            raise GiveBackError(f"git did not commit the note: {(done.stderr or done.stdout).strip()[:200]}")   # stand-in words (picks page)
    out = git("rev-parse", "HEAD")
    if out.returncode != 0:
        raise GiveBackError("git could not name the note's commit, so no note was written.")   # stand-in words (picks page)
    return out.stdout.strip()


def safety_diff() -> tuple:
    """The flags that keep a diff from starting a program (`overnight.safety.READ_DIFF`)."""
    from .overnight import safety
    return safety.READ_DIFF


def note_on_branch(worktree, branch: str, part_id: str) -> bool:
    """Whether `note_path(part_id)` is committed on `branch` (`git cat-file -e <branch>:<path>`), read-only."""
    import subprocess
    if not isinstance(branch, str) or not branch or branch.startswith("-") or not _PART.fullmatch(part_id or ""):
        return False
    try:
        done = subprocess.run(["git", "-C", str(worktree), "cat-file", "-e", f"{branch}:{note_path(part_id)}"],
                              capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def agent_holds(copy_dir, agent: str, part: str) -> bool:
    """Whether the Agent `agent` has a current task (its newest claim, `workstate.tasks_of`) that serves `part`, read
    through the copy's read-only connection. False for an Agent with no task, an ended one, or one the plan does not
    know. Raises GiveBackError, one plain line, when the plan cannot be read."""
    from . import workstate
    from .pagedata import PageData, PageDataError
    try:
        data = PageData(Path(copy_dir))
    except PageDataError as e:
        raise GiveBackError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    try:
        try:
            helpers = data.helpers().get("helpers", [])
        except PageDataError as e:
            raise GiveBackError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    finally:
        data.close()
    return any(t["helper"] == agent and part in t["parts"] for t in workstate.tasks_of(helpers))


def record(copy_dir, part: str, reason: str, note: str, branch: str, commit: str, tests: str = "", by: str = "program",
           agent: str | None = None, why: str = "") -> str:
    """Record a GiveBack through the running gatekeeper as the laptop's helper: the item, `GIVES_BACK` to the part,
    `RETURNS` to the part's Handout in force (when it has one), and `GAVE_BACK` from `agent` (the helper's Agent id) or,
    when None, from the laptop's talk-box Agent `agent-<copy>-talkbox`. `why` defaults to `REASON_WHY[reason]`.
    Returns the GiveBack's id (`giveback-<copy>-<16 hex>`). Raises GiveBackError, one plain line, when nothing was
    recorded (switch off, kinds or slip lacking, gatekeeper down, the part not in the plan, a bad reason or by)."""
    import secrets
    from . import actions, client, decided, handout, hooks, research, talkrecords
    from .pagedata import PageData, PageDataError
    copy = Path(copy_dir)
    if reason not in REASONS:
        raise GiveBackError(f"The reason {reason!r} is not one of {', '.join(REASONS)}, so nothing was recorded.")   # stand-in words (picks page)
    if by not in BYS:
        raise GiveBackError(f"Who wrote the note is helper or program, not {by!r}, so nothing was recorded.")   # stand-in words (picks page)
    if not isinstance(part, str):
        raise GiveBackError("The part must be text, so nothing was recorded.")   # stand-in words (picks page)
    fields = {"reason": reason, "by": by}
    for key, value in (("note", note), ("branch", branch), ("commit", commit)):
        fields[key] = _line(value, key, True)
    if not _PART.fullmatch(part) or fields["note"] != note_path(part):   # the note is where the program says, never a path a helper names
        raise GiveBackError(f"The note must be at {note_path(part)}, so nothing was recorded.")   # stand-in words (picks page)
    check_branch(fields["branch"])
    fields["tests"] = clean_tests(_line(tests, "tests", False, TESTS_CUT_MAX, cut=True))
    fields["why"] = _line(why or REASON_WHY[reason], "why", True, WHY_MAX)
    name = client.copy_name(copy)
    if name is None:
        raise GiveBackError(f"{copy} is not a copy folder")   # stand-in words (picks page)
    ok, line = may_record(copy)
    if not ok:
        raise GiveBackError(line)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise GiveBackError("The gatekeeper was asked but did not answer in time; nothing was recorded.") from None   # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise GiveBackError(NOT_UP)
    if agent is not None and not decided.is_copys_agent(agent, name):
        raise GiveBackError(f"{agent} is not an Agent of this laptop, so nothing was recorded.")   # stand-in words (picks page)
    try:
        data = PageData(copy)
    except PageDataError as e:
        raise GiveBackError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    try:
        try:
            parts = handout._plan(data)
            held = handout.current(data).get(part)
        except PageDataError as e:
            raise GiveBackError(f"The plan could not be read ({e}), so nothing was recorded.") from None   # stand-in words (picks page)
    finally:
        data.close()
    if part not in parts:
        raise GiveBackError(f"The part {part} is not a part in the plan now, so nothing was recorded.")   # stand-in words (picks page)
    if held and held["laptop"] and held["laptop"] != name:   # another laptop's part (a person's choice or the program's) is not this laptop's to reopen
        raise GiveBackError(NOT_YOURS)
    try:
        giver = agent or decided.talkbox_agent(copy)
    except decided.DecidedError as e:
        raise GiveBackError(str(e)) from None
    gid = f"{actions.id_prefix(KIND, name)}{secrets.token_hex(8)}"
    steps = [("giveback", {"action": "add_item", "kind": KIND, "item_id": gid, "fields": fields}),
             research._link_step("GIVES_BACK", gid, part),
             *([research._link_step("RETURNS", gid, held["handout"])] if held and held["laptop"] else []),
             research._link_step("GAVE_BACK", giver, gid)]
    try:
        research._run(ctx, steps, True, "give-back")
    except research.ResearchError as e:
        raise GiveBackError(str(e)) from None
    return gid


def _line(value, what: str, required: bool, limit: int = TEXT_MAX, cut: bool = False) -> str:
    """One line of a record: trimmed, one line, no control character; over the limit it is refused (never cut), but for
    `cut` (a test result line, which the program did not write by hand) it is cut at the limit."""
    if not isinstance(value, str):
        raise GiveBackError(f"The {what} must be text, so nothing was recorded.")   # stand-in words (picks page)
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", value)).strip()
    if required and not text:
        raise GiveBackError(f"The {what} is empty, so nothing was recorded.")   # stand-in words (picks page)
    if len(text) > limit:
        if not cut:
            raise GiveBackError(f"The {what} is {len(text)} characters, longer than the {limit} allowed, so nothing was recorded.")   # stand-in words (picks page)
        text = text[: limit - 1].rstrip() + "…"
    return text


GIVEBACKS = ("MATCH (g:GiveBack)-[:GIVES_BACK]->(c:Choice) OPTIONAL MATCH (a:Agent)-[:GAVE_BACK]->(g) "
             "OPTIONAL MATCH (g)-[:RETURNS]->(h:Handout) OPTIONAL MATCH (h2:Handout)-[:CARRIES]->(g) "
             "RETURN g.id AS id, g.at AS at, g.reason AS reason, g.why AS why, g.note AS note, g.branch AS branch, "
             "g.commit AS commit, g.tests AS tests, g.by AS by, c.id AS part, a.id AS agent, a.name AS helper, "
             "h.id AS returns, h2.id AS carried_by ORDER BY g.at, g.id")
CARRIERS = "MATCH (h:Handout)-[:CARRIES]->(g:GiveBack) RETURN h.id AS handout, g.id AS giveback"
RETURNED = "MATCH (g:GiveBack)-[:RETURNS]->(h:Handout) RETURN DISTINCT h.id AS id"


def _kinds_of(data):
    """The kinds in force a `PageData` reads under (a stand-in with no `kinds` is read from its copy folder)."""
    kinds = getattr(data, "kinds", None)
    if kinds is not None:
        return kinds
    from . import research
    return research._kinds_in_force(Path(data.root))


def returned(data) -> set[str]:
    """The ids of the Handouts a GiveBack RETURNS (no longer in force). A copy whose kinds have no GiveBack gives an
    empty set. Reads through `data`'s own read-only connection."""
    if not kinds_allow(_kinds_of(data)):
        return set()
    return {r["id"] for r in data._read(lambda: data._rows(RETURNED))}


def every(data) -> list[dict]:
    """Every GiveBack, oldest first: `{"id", "at", "reason", "why", "note", "branch", "commit", "tests", "by", "part",
    "agent", "helper", "returns", "carried_by"}` (`carried_by` the Handout that carries it on, or None). [] when the
    kinds have none."""
    if not kinds_allow(_kinds_of(data)):
        return []

    def ask():
        out: dict[str, dict] = {}
        for r in data._rows(GIVEBACKS):
            e = out.setdefault(r["id"], {k: (r[k] if isinstance(r[k], str) else "") for k in
                                         ("id", "at", "reason", "why", "note", "branch", "commit", "tests", "by", "part")})
            e["agent"], e["helper"], e["returns"] = r["agent"], r["helper"], r["returns"]
            if r["carried_by"] and (e.get("carried_by") is None or r["carried_by"] > e["carried_by"]):
                e["carried_by"] = r["carried_by"]
            e.setdefault("carried_by", None)
        return sorted(out.values(), key=lambda g: (g["at"], g["id"]))
    return data._read(ask)


def open_givebacks(data) -> dict:
    """{part id: the newest GiveBack of that part that no Handout carries on yet}: the parts given back and waiting."""
    from . import handout
    all_ = every(data)
    if not all_:
        return {}
    force = {h["handout"] for h in handout.current(data).values()}
    carried = {r["giveback"] for r in data._read(lambda: data._rows(CARRIERS)) if r["handout"] in force}
    out: dict[str, dict] = {}
    for g in all_:   # oldest first, so the newest of a part is the last one kept
        if g["part"]:
            out[g["part"]] = g
    return {part: g for part, g in out.items() if g["id"] not in carried}


def carry_line(name: str, part: str, helper: str, path: str, branch: str) -> str:
    """The one fixed line the helper a carried-on part goes to hears, in place of `handoutheard`'s plain hand-off line:
    "<name> handed you <part>; <helper> started it; its note is <path> on <branch>." `name` is who handed it as
    `handoutheard` writes it (`The program` when the program did), `part` is `handoutheard`'s own
    `“<title>” (version <id>)`, `helper` the name of the Agent that gave it back (`The program` when a program
    give-back has no helper name). Every piece comes from the record; none from a model."""
    return f"{name} handed you {part}; {helper} started it; its note is {path} on {branch}."  # stand-in words (picks page)


def carried(data) -> dict:
    """{Handout id: the id of the GiveBack it CARRIES}, for the Handouts that carry one."""
    if not kinds_allow(_kinds_of(data)):
        return {}
    return {r["handout"]: r["giveback"] for r in data._read(lambda: data._rows(CARRIERS))}
