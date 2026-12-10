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

# stand-in words (picks page): the plain line each reason gives in the record and on the work list
REASON_WHY = {
    "near": "Its sign-in is near its limit, so it gave the part back.",   # stand-in words (picks page)
    "ended": "Its process ended before the part was done, so the part went back.",   # stand-in words (picks page)
    "cap": "The overnight run stopped it at the cap, so the part went back.",   # stand-in words (picks page)
}

NO_KINDS = "This copy's kinds have no give-backs yet; ./start offers the upgrade."   # stand-in words (picks page)
NO_SLIP = "This laptop's helper slip does not allow give-backs yet; ./start offers a newer one."   # stand-in words (picks page)


class GiveBackError(Exception):
    """A plain reason a give-back cannot be written or recorded."""


def note_path(part_id: str) -> str:
    """The note's path in the repo for one part: `<NOTE_DIR>/<part id>.md` (a part id is `choice-...`, safe as a name)."""
    return f"{NOTE_DIR}/{part_id}.md"


def kinds_allow(kinds) -> bool:
    """Whether the kinds in force hold `GiveBack` with its fields and the four links (`GIVES_BACK`, `RETURNS`,
    `GAVE_BACK`, `CARRIES`) with their pairs."""
    raise NotImplementedError


def may_record(copy_dir) -> tuple[bool, str]:
    """(True, "") or (False, NO_KINDS / NO_SLIP / the gatekeeper is not running), as `handout.may_record` does."""
    raise NotImplementedError


def program_note(part_title: str, part_id: str, reason: str, branch: str, commit: str, tests: str,
                 helper: str) -> str:
    """The state note the program writes from the record when the helper is gone: Markdown, plain words, made only from
    its arguments (no model, no file content, no token, key or home path). It says the part, who started it, why it went
    back (`REASON_WHY`), the branch and its last commit, the last test results (or that none ran), and that what is
    finished and what is left must be read from the branch's commits since a helper did not write them down."""
    raise NotImplementedError


def write_note(worktree, part_id: str, text: str, message: str) -> str:
    """Write `text` to `note_path(part_id)` in the git worktree and commit it on the branch checked out there (author and
    committer from the repo's own settings, falling back to the overnight run's; no repository hooks run:
    `-c core.hooksPath=/dev/null`). Returns the new commit id. Raises GiveBackError, one plain line, when the folder is
    not a worktree on a branch or git fails."""
    raise NotImplementedError


def note_on_branch(worktree, branch: str, part_id: str) -> bool:
    """Whether `note_path(part_id)` is committed on `branch` (`git cat-file -e <branch>:<path>`), read-only."""
    raise NotImplementedError


def record(copy_dir, part: str, reason: str, note: str, branch: str, commit: str, tests: str = "", by: str = "program",
           agent: str | None = None, why: str = "") -> str:
    """Record a GiveBack through the running gatekeeper as the laptop's helper: the item, `GIVES_BACK` to the part,
    `RETURNS` to the part's Handout in force (when it has one), and `GAVE_BACK` from `agent` (the helper's Agent id) or,
    when None, from the laptop's talk-box Agent `agent-<copy>-talkbox`. `why` defaults to `REASON_WHY[reason]`.
    Returns the GiveBack's id (`giveback-<copy>-<16 hex>`). Raises GiveBackError, one plain line, when nothing was
    recorded (switch off, kinds or slip lacking, gatekeeper down, the part not in the plan, a bad reason or by)."""
    raise NotImplementedError


GIVEBACKS = ("MATCH (g:GiveBack)-[:GIVES_BACK]->(c:Choice) OPTIONAL MATCH (a:Agent)-[:GAVE_BACK]->(g) "
             "OPTIONAL MATCH (g)-[:RETURNS]->(h:Handout) OPTIONAL MATCH (h2:Handout)-[:CARRIES]->(g) "
             "RETURN g.id AS id, g.at AS at, g.reason AS reason, g.why AS why, g.note AS note, g.branch AS branch, "
             "g.commit AS commit, g.tests AS tests, g.by AS by, c.id AS part, a.id AS agent, a.name AS helper, "
             "h.id AS returns, h2.id AS carried_by ORDER BY g.at, g.id")
RETURNED = "MATCH (g:GiveBack)-[:RETURNS]->(h:Handout) RETURN DISTINCT h.id AS id"


def returned(data) -> set[str]:
    """The ids of the Handouts a GiveBack RETURNS (no longer in force). A copy whose kinds have no GiveBack gives an
    empty set. Reads through `data`'s own read-only connection."""
    raise NotImplementedError


def every(data) -> list[dict]:
    """Every GiveBack, oldest first: `{"id", "at", "reason", "why", "note", "branch", "commit", "tests", "by", "part",
    "agent", "helper", "returns", "carried_by"}` (`carried_by` the Handout that carries it on, or None). [] when the
    kinds have none."""
    raise NotImplementedError


def open_givebacks(data) -> dict:
    """{part id: the newest GiveBack of that part that no Handout carries on yet}: the parts given back and waiting."""
    raise NotImplementedError


def carry_line(name: str, part: str, helper: str, path: str, branch: str) -> str:
    """The one fixed line the helper a carried-on part goes to hears, in place of `handoutheard`'s plain hand-off line:
    "<name> handed you <part>; <helper> started it; its note is <path> on <branch>." `name` is who handed it as
    `handoutheard` writes it (`The program` when the program did), `part` is `handoutheard`'s own
    `“<title>” (version <id>)`, `helper` the name of the Agent that gave it back (`The program` when a program
    give-back has no helper name). Every piece comes from the record; none from a model."""
    return f"{name} handed you {part}; {helper} started it; its note is {path} on {branch}."  # stand-in words (picks page)
