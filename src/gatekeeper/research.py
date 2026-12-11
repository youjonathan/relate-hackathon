"""Research notes (docs/research.md): a helper saves a note about something the team read, with a
short summary, linked to the scoring lines, parts, signed changes and ideas it supports, contradicts
or is about. Beside `claim` and `say-back` in `hooks.py`: the same shape, the same way of finding the
session's own Agent, the same half-recorded rule. `python -m gatekeeper.hooks note ...` and
`note-link ...` run it; `python -m gatekeeper.research` runs it directly.

Every step goes through the running gatekeeper as the laptop's one helper identity; the graph is read
through Relate's read-only server and never opened for writing."""

import argparse
import contextlib
import json
import os
import re
import secrets
import stat
import shlex
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from . import actions, client, eventtext, hooks, saidback, switches
from . import oscompat
from .schema import ITEM_ID
from .name import DISPLAY_NAME


def _page_saved(copy_dir, sha: str) -> bool:
    """`researchstate.page_saved`, imported only when a local note is read: a hook imports this module, and
    `researchstate` brings in `sorting`, which a hook run must never load (tests/test_fast_hooks.py)."""
    from .researchstate import page_saved
    return page_saved(copy_dir, sha)

TITLE_MAX = 100
SUMMARY_MAX = 300
ADDRESS_MAX = 500
CREW_TOOL = "crew"  # the tool recorded on a crew job's Agent (docs/crew.md)
SUPPORTS_MAX = 20  # the most links to what a note is about, of all three stances together

# the three stances of a note's link to what it is about, and what it may be about, in the order
# the slip lines and the printed lines follow
STANCES = ("SUPPORTS", "CONTRADICTS", "CONCERNS")
TARGETS = ("ScoringLine", "Choice", "Version", "Idea", "Option")
NOTE_FIELDS = ("title", "summary", "address", "sha256", "read", "at")

# the slip lines the laptop's helper needs for the research crew's runs and reports (docs/crew.md)
CREW_SLIP_LINES = (
    "add ResearchRun (at, rules, jobs)", "link ResearchRun RUN_OF Idea", "link ResearchRun RUN_OF Version",
    "link ResearchRun STARTED_BY Person", "link ResearchNote FOUND_IN ResearchRun",
    "add ResearchReport (at, stopped_by, text, suggestions, marks)", "link ResearchReport REPORTS_ON ResearchRun",
    "add Check (at, found, proof, given)", "link Check CHECKS ScoringLine", "link Check CHECKED_IN ResearchRun",
    "add Card (at, question)", "link Card ASKS_ABOUT ScoringLine", "link Card CARD_IN ResearchRun")

# the slip lines for a report's prose, its follow-up and compare links and where it was asked, and for what a person
# does with a report: a quote and a reading (docs/research-shelf.md). Kept apart from `CREW_SLIP_LINES`, so a slip
# made before the shelf still runs the crew
SHELF_SLIP_LINES = (
    "add ReportWriting (at, title, short)", "link ReportWriting WRITES_UP ResearchReport",
    "add ReportSection (at, order, heading, text)", "link ReportSection PART_OF ReportWriting",
    "link ReportSection CITES ResearchNote",
    "link ResearchReport FOLLOWS_UP ResearchReport", "link ResearchReport COMPARES ResearchReport",
    "link ResearchReport ASKED_IN TalkTurn", "link ResearchRun ASKED_IN TalkTurn", "link TalkTurn RESTS_ON ResearchReport",
    "add Quote (at, by, text, start, end, words)", "link Quote QUOTES ReportSection", "link Quote QUOTED_IN TalkTurn",
    "add Reading (at, by, until)", "link Reading READS ResearchReport")

# the slip lines the laptop's helper needs to record notes, then the crew's
SLIP_LINES = (
    "add ResearchNote (title, summary, address, sha256, read, at)",
    "link Agent NOTED ResearchNote", "link Person NOTED ResearchNote",
    *(f"link ResearchNote {stance} {target}" for stance in STANCES for target in TARGETS),
    "link ResearchNote REPLACES ResearchNote",
    *CREW_SLIP_LINES, *SHELF_SLIP_LINES)

LOCAL_DIR = "local-notes"  # a note that names people stays here, on this laptop (docs/research.md)

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SHA = re.compile(r"[0-9a-f]{64}")


class ResearchError(Exception):
    """A plain reason a note cannot be recorded."""


def kinds_allow_notes(kinds) -> bool:
    """True when the kinds file has ResearchNote, NOTED from an Agent, and SUPPORTS to a Choice."""
    return ("ResearchNote" in kinds.fields and ("Agent", "ResearchNote") in kinds.links.get("NOTED", ())
            and ("ResearchNote", "Choice") in kinds.links.get("SUPPORTS", ()))


def slip_allows_notes(slip) -> bool:
    """True when the helper's slip grants adding a ResearchNote and `link Agent NOTED ResearchNote`."""
    if slip is None:
        return False
    adds = any(g.verb == "add" and g.kind == "ResearchNote" and set(NOTE_FIELDS) <= set(g.fields)
               for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and ("Agent", "NOTED", "ResearchNote") in links


def may_note(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a note: the copy's kinds have ResearchNote
    with NOTED from an Agent and SUPPORTS to a Choice, and its slip grants `add ResearchNote (...)`
    and `link Agent NOTED ResearchNote`."""
    return kinds_allow_notes(kinds) and slip_allows_notes(slip)


def note_item_id(copy_name: str, adder_id: str, source: str, title: str) -> str:
    """The note's id, worked out the same way every time from who added it, its source (the
    fingerprint of the pasted text, else the address) and its title: `researchnote-<copy>-<16 hex>`."""
    return f"{actions.id_prefix('ResearchNote', copy_name)}{hooks.sha16(adder_id, source, title)}"


def _command(copy_dir, sub: str, rest: str, session: str) -> str:
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {hooks.MODULE} {sub} "
            f"--copy {shlex.quote(str(copy_dir))} --session {shlex.quote(session)} {rest}")


def note_command(copy_dir, session: str = "SESSION_ID") -> str:
    """The command as a helper is shown it: pasted text first (saved to a file and passed with --text-file);
    a web page's address goes in --address URL in place of --text-file."""
    return _command(copy_dir, "note", '--title "title" --summary "one-line summary" --text-file FILE '
                    "--supports ID", session)


def note_link_command(copy_dir, session: str = "SESSION_ID") -> str:
    return _command(copy_dir, "note-link", "--note ID --supports ID", session)


# ---- checking what was asked ----------------------------------------------------------------

def _line(text, what: str, limit: int, required: bool = True) -> str:
    cleaned = saidback.clean(text)
    if required and not cleaned:
        raise ResearchError(f"the {what} is empty, so no note was recorded")
    if len(cleaned) > limit:
        raise ResearchError(f"the {what} is {len(cleaned)} characters, longer than the {limit} allowed, "
                            "so no note was recorded")
    return cleaned


_ID_SHAPE = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+){2,}")  # <kind>-<copy>-<letters and digits>


def _check_address(address: str) -> None:
    """An address is where a note was read (a web address or a label), never the id of an item of the graph."""
    if _ID_SHAPE.fullmatch(address):
        raise ResearchError(f"the address {address} looks like the id of an item, not where the note was read; "
                            "pass a web address with --address, or save the text to a file and pass --text-file, "
                            "so no note was recorded")


def _links(supports, contradicts, concerns, required: bool = False) -> list[tuple[str, str]]:
    """The (stance, id) pairs asked for, in stance order, each pair once."""
    out: list[tuple[str, str]] = []
    seen: dict[str, str] = {}
    for stance, ids in zip(STANCES, (supports, contradicts, concerns)):
        for item in ids or ():
            if not isinstance(item, str) or not item.strip():
                raise ResearchError("an id after --supports, --contradicts or --concerns is empty, so nothing was recorded")
            if item in seen and seen[item] != stance:
                raise ResearchError(f"{item} is given both as {seen[item].lower()} and as {stance.lower()}, so nothing was recorded")
            if item not in seen:
                seen[item] = stance
                out.append((stance, item))
    if len(out) > SUPPORTS_MAX:
        raise ResearchError(f"a note links at most {SUPPORTS_MAX} things and {len(out)} were given, so nothing was recorded")
    if required and not out:
        raise ResearchError("no id was given to link, so nothing was recorded")
    return out


def _read_date(read) -> str:
    if read is None:
        return date.today().isoformat()
    if not isinstance(read, str) or not _DATE.fullmatch(read):
        raise ResearchError(f"the date read, {read!r}, is not a date written YYYY-MM-DD, so no note was recorded")
    try:
        date.fromisoformat(read)
    except ValueError:
        raise ResearchError(f"the date read, {read!r}, is not a real date, so no note was recorded") from None
    return read


def _read_text_file(path) -> tuple[str, str]:
    """(the text, its sha256) of a pasted page held in a file. The file must be a regular file, and no
    more than the most bytes a page of the allowed length can take is ever read."""
    limit = eventtext.PASTE_MAX * 4  # a character is at most four bytes in UTF-8
    too_long = (f"the text file {path} is longer than the {eventtext.PASTE_MAX} characters a pasted page "
                "may hold, so no note was recorded")
    try:
        fd = os.open(path, os.O_RDONLY | oscompat.O_NONBLOCK | getattr(os, "O_BINARY", 0))  # never waits on a pipe
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise ResearchError(f"the text file {path} is not a regular file, so no note was recorded")
            if st.st_size > limit:
                raise ResearchError(too_long)
            data = f.read(limit + 1)
        if len(data) > limit:
            raise ResearchError(too_long)
        text = data.decode("utf-8")
    except (OSError, ValueError) as e:
        raise ResearchError(f"the text file {path} could not be read as UTF-8 text ({type(e).__name__}), "
                            "so no note was recorded") from None
    if not text.strip():
        raise ResearchError(f"the text file {path} is empty, so no note was recorded")
    if len(text) > eventtext.PASTE_MAX:
        raise ResearchError(f"the text file is {len(text)} characters, longer than the {eventtext.PASTE_MAX} "
                            "a pasted page may hold, so no note was recorded")
    return text, eventtext.sha256_text(text)


def _save_text(copy: Path, sha: str, text: str) -> None:
    """The pasted text at `sources/<sha256>.txt`, where the event keeps its pasted pages; never signed
    and never synced. A file that is there already stays."""
    folder = copy / "sources"
    final = folder / f"{sha}.txt"
    if final.is_file():
        return
    tmp = folder / f".{sha}.{secrets.token_hex(4)}.tmp"
    try:
        folder.mkdir(exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        oscompat.replace(tmp, final)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise ResearchError("the pasted text could not be saved in the sources folder, so no note was recorded") from None


# ---- reading the graph ----------------------------------------------------------------------

_ITEMS = ("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n) AS labels, "
          "coalesce(n.name, n.title, n.sentence, n.id) AS name")


def read_items(copy_dir, ids) -> dict[str, tuple[str, str]]:
    """Each id that is in the graph: `{id: (kind, name)}`, through Relate's read-only server."""
    from . import sorting
    from .pagedata import PageDataError, ReadOnlyConnection
    ids = sorted(set(ids))
    if not ids:
        return {}
    try:
        conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    except PageDataError as e:
        raise ResearchError(f"the graph could not be read ({e}), so nothing was recorded") from None
    try:
        rows = sorting.run(conn, _ITEMS, {"ids": ids})
    finally:
        conn.close()
    return {r["id"]: (r["labels"][0], str(r["name"])) for r in rows}


def _kinds_in_force(copy: Path):
    from .copy import Copy
    try:
        return Copy.open(copy).kinds
    except Exception:
        return hooks._kinds(copy)


class _Context:
    """What a command works out before any step: the copy, its name, the gate, who adds the note."""

    def __init__(self, copy_dir, session, person, folder, what: str):
        self.copy = Path(copy_dir)
        self.name = client.copy_name(self.copy)
        if self.name is None:
            raise ResearchError(f"{self.copy} is not a copy folder")
        kinds = _kinds_in_force(self.copy)
        if not kinds_allow_notes(kinds):
            raise ResearchError("this copy's kinds have no ResearchNote, so it takes no research notes; "
                                "take the newer kinds file")
        if person is not None:
            person = person.strip()
            if not person:
                raise ResearchError("the person's name is empty, so nothing was recorded")
            self.adder = hooks.named_id(self.copy, "Person", person)
            self.adder_kind, self.adder_name = "Person", person
        else:
            _, session = hooks.find_session(folder, session, what, strict=True)
            self.adder = hooks.agent_item_id(self.name, session)
            self.adder_kind, self.adder_name = "Agent", ""
        self.gate = hooks.Gate(self.copy)

    def check_up(self) -> None:
        try:
            answer = self.gate.call({"op": "ping"})
        except hooks.Abandon:
            raise ResearchError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
        if self.gate.down or answer is None or not answer.get("ok"):
            raise ResearchError(f"{DISPLAY_NAME} is not running, so nothing was recorded.")  # stand-in words (picks page)

    def check_adder(self, found: dict) -> None:
        if self.adder not in found or found[self.adder][0] != self.adder_kind:
            if self.adder_kind == "Person":
                raise ResearchError(f"{self.adder_name} has confirmed nothing on this team yet, so a note "
                                    "cannot be recorded under that name")
            raise ResearchError("this session's helper is not in the graph yet (no hook has run in this "
                                "session), so nothing was recorded")


def _check_targets(links, found: dict, copy_dir) -> None:
    options = switches.on("questions", copy_dir)  # an option is a target only while the `questions` switch is on
    targets = TARGETS if options else TARGETS[:-1]
    kinds = "change, an idea or an option" if options else "change or an idea"
    for stance, item in links:
        if item not in found or (found[item][0] == "Option" and not options):
            raise ResearchError(f"no item has the id {item}, so nothing was recorded")
        if found[item][0] not in targets:
            raise ResearchError(f"{item} is a {found[item][0]}, not a scoring line, a part, a signed "
                                f"{kinds}, so nothing was recorded")


def _shown(links, found: dict) -> list[str]:
    return [f'  {stance.lower()} {found[item][0]} "{hooks.plain(found[item][1], 80)}" ({item})'
            for stance, item in links]


def _run(ctx: _Context, steps, item_step: bool, label: str) -> tuple[bool, list[str], int]:
    """Send the steps in order, as `say_back` does. `steps` is a list of (name, request). Returns
    (the item was there already, the names of what this run made, how many steps there were)."""
    item_there, made = False, []
    try:
        for n, (name, request) in enumerate(steps):
            outcome = ctx.gate.submit(request, note=False)
            if outcome is None:
                raise ResearchError(f"{DISPLAY_NAME} is not running, so nothing was recorded." if n == 0 else  # stand-in words (picks page)
                                    f"{DISPLAY_NAME} stopped answering part way, so the {label} may be only partly "  # stand-in words (picks page)
                                    "recorded; nothing was noted. Run the command again to finish it")
            is_link = not (item_step and n == 0)
            if outcome.get("outcome") == "accepted":
                if is_link:
                    made.append(name)
            elif not is_link and "taken" in str(outcome.get("reason")):
                item_there = True  # an earlier run made the item; the links are made below if missing
            elif not (is_link and hooks.settled(outcome)):  # a link that is already there counts as done
                raise ResearchError(f"{DISPLAY_NAME} did not take the {label}: {outcome.get('headline')}: "  # stand-in words (picks page)
                                    f"{outcome.get('reason')}")
    except hooks.Abandon:
        raise ResearchError(f"{DISPLAY_NAME} was asked but did not answer in time; the {label} may or may "  # stand-in words (picks page)
                            "not be recorded, and nothing was noted. Check again before asking twice") from None
    return item_there, made, len(steps)


def _link_step(link, from_id, to_id):
    return (link, {"action": "add_link", "link": link, "from_id": from_id, "to_id": to_id})


# ---- the two commands -----------------------------------------------------------------------

def note(copy_dir, *, title, summary, address="", text_file=None, read=None, supports=(), contradicts=(),
         concerns=(), replaces=None, run=None, session=None, person=None, folder=None,
         about_people=False) -> list[str]:
    """Record a note: a ResearchNote item, the NOTED link from this session's Agent (or from
    `person`), one link for each thing it supports, contradicts or is about, `replaces`, and
    `FOUND_IN` the research run `run` (the crew's jobs give it). Returns
    the plain lines to print; raises ResearchError (or `hooks.HooksError` from `find_session`) when
    nothing was recorded. Running it again finishes a half-recorded note. With `about_people` the note
    names people: it is kept only in this laptop's `local-notes/` folder, never recorded or synced, until
    a person shares it (`share_local`)."""
    title = _line(title, "title", TITLE_MAX)
    summary = _line(summary, "summary", SUMMARY_MAX)
    address = _line(address, "address", ADDRESS_MAX, required=False)
    _check_address(address)
    if not address and text_file is None:
        raise ResearchError("a note needs the address it was read at or a text file, so no note was recorded")
    when = _read_date(read)
    links = _links(supports, contradicts, concerns)
    text, sha = _read_text_file(text_file) if text_file is not None else (None, "")
    ctx = _Context(copy_dir, session, person, folder, "the note")
    note_id = note_item_id(ctx.name, ctx.adder, sha or address, title)
    if replaces is not None and replaces == note_id:
        raise ResearchError("a note cannot replace itself, so no note was recorded")
    if about_people:
        return _keep_local(ctx, note_id, title=title, summary=summary, address=address, text=text, sha=sha, when=when,
                           links=links, replaces=replaces, run=run)
    ctx.check_up()
    found = read_items(ctx.copy, [ctx.adder, *([address] if ITEM_ID.fullmatch(address) else []), *(i for _, i in links), *([replaces] if replaces else []),
                                  *([run] if run else [])])
    ctx.check_adder(found)
    if address in found:
        raise ResearchError(f"the address {address} is the id of an item in the graph, not where the note was read; "
                            "pass a web address with --address, or save the text to a file and pass --text-file, "
                            "so no note was recorded")
    _check_targets(links, found, ctx.copy)
    if replaces and found.get(replaces, ("",))[0] != "ResearchNote":
        raise ResearchError(f"{replaces} is not a research note, so nothing was recorded")
    if run and found.get(run, ("",))[0] != "ResearchRun":
        raise ResearchError(f"{run} is not a research run here, so nothing was recorded")
    if text is not None:
        _save_text(ctx.copy, sha, text)
    steps = [("note", {"action": "add_item", "kind": "ResearchNote", "item_id": note_id,
                       "fields": {"title": title, "summary": summary, "address": address, "sha256": sha,
                                  "read": when}}),
             _link_step("NOTED", ctx.adder, note_id),
             *(_link_step(stance, note_id, item) for stance, item in links),
             *([_link_step("REPLACES", note_id, replaces)] if replaces else []),
             *([_link_step("FOUND_IN", note_id, run)] if run else [])]
    item_there, made, total = _run(ctx, steps, True, "note")
    if item_there and not made:
        raise ResearchError(f"A note {note_id} is already recorded for this helper; it stays as it was.")
    if item_there:
        return [f'Finished the note {note_id} that was only partly recorded: the {" and ".join(made)} link '
                "was missing and is made now; the note already there stays as it was",
                *_shown(links, found)]
    return [f'Recorded note {note_id}: "{title}" ({total} of {total} steps accepted)', *_shown(links, found),
            *([f'  replaces "{hooks.plain(found[replaces][1], 80)}" ({replaces})'] if replaces else [])]


# ---- a note that names people stays on this laptop (section "Notes about named people" of docs/research.md) ----

def local_dir(copy_dir) -> Path:
    return Path(copy_dir) / LOCAL_DIR


def _keep_local(ctx: _Context, note_id: str, *, title, summary, address, text, sha, when, links, replaces, run) -> list[str]:
    """Save a note only at `DIR/local-notes/<id>.json`: its intended links are checked against the graph and kept in
    the file; nothing is recorded, so nothing is synced. The pasted text is saved in `sources/` as for any note."""
    found = read_items(ctx.copy, [ctx.adder, *(i for _, i in links), *([replaces] if replaces else []), *([run] if run else [])])
    _check_targets(links, found, ctx.copy)
    if replaces and found.get(replaces, ("",))[0] != "ResearchNote":
        raise ResearchError(f"{replaces} is not a research note, so nothing was kept")
    if run and found.get(run, ("",))[0] != "ResearchRun":
        raise ResearchError(f"{run} is not a research run here, so nothing was kept")
    if text is not None:
        _save_text(ctx.copy, sha, text)
    adder = found.get(ctx.adder)
    added_by = ({"kind": "person", "id": ctx.adder, "name": ctx.adder_name, "tool": None, "person": None}
                if ctx.adder_kind == "Person" else
                {"kind": "helper", "id": ctx.adder, "name": adder[1] if adder else "a helper", "tool": None, "person": None})
    data = {"id": note_id, "title": title, "summary": summary, "address": address, "sha256": sha, "read": when,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "added_by": added_by,
            "links": [{"stance": stance.lower(), "kind": found[item][0], "id": item, "name": found[item][1]}
                      for stance, item in links],
            "replaces": replaces, "run": run}
    folder = local_dir(ctx.copy)
    tmp = folder / f".{note_id}.{secrets.token_hex(4)}.tmp"
    try:
        folder.mkdir(exist_ok=True)
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        oscompat.replace(tmp, folder / f"{note_id}.json")
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise ResearchError("the note could not be saved in the local-notes folder, so nothing was kept") from None
    return [f'Kept on this laptop only: note {note_id}: "{title}". It is about named people, so it was not recorded '
            "and the team does not see it.", *_shown(links, found),
            "A person shares it with the team from the Research screen (Share with the team); until then it stays here."]


def read_local(copy_dir, note_id: str) -> dict | None:
    """One kept note's file as a dict, or None when there is no readable file for that id."""
    if not isinstance(note_id, str) or not ITEM_ID.fullmatch(note_id):
        return None
    try:
        data = json.loads((local_dir(copy_dir) / f"{note_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("id") == note_id else None


def local_notes(copy_dir) -> list[dict]:
    """The notes kept on this laptop, as `GET /api/research` lists them: the note's own keys, `local` true, the links
    it is meant to have (never in the graph, never `dropped`), and nothing cited, replaced or flagged."""
    out = []
    try:
        names = sorted(p.name for p in local_dir(copy_dir).glob("*.json"))
    except OSError:
        return []
    for name in names:
        d = read_local(copy_dir, name[:-5])
        if d is None or not isinstance(d.get("links"), list):
            continue
        out.append({"id": d["id"], "title": d.get("title", ""), "summary": d.get("summary", ""), "address": d.get("address", ""),
                    "sha256": d.get("sha256", ""), "read": d.get("read"), "at": d.get("at"),
                    "saved": _page_saved(copy_dir, d.get("sha256", "")), "added_by": d.get("added_by"),
                    "links": [{"id": l.get("id"), "kind": l.get("kind"), "name": l.get("name"), "stance": l.get("stance"),
                               "dropped": False} for l in d["links"] if isinstance(l, dict)],
                    "cited_by": [], "replaces": d.get("replaces"), "replaced_by": None, "flags": [], "local": True})
    return out


def share_local(copy_dir, note_id: str, person: str) -> list[str]:
    """Record a kept note and its links through the running gatekeeper, NOTED by `person`, then remove the local file.
    A note that is not kept here (shared already, or never made here) is refused in one line."""
    d = read_local(copy_dir, note_id)
    gone = (f"the note {note_id} is not kept on this laptop (it was shared already, or never made here), "
            "so nothing was recorded")
    if d is None:
        raise ResearchError(gone)
    by = {"supports": [], "contradicts": [], "concerns": []}
    for link in d.get("links", []):
        if isinstance(link, dict) and link.get("stance") in by and isinstance(link.get("id"), str):
            by[link["stance"]].append(link["id"])
    sha = d.get("sha256") or ""
    text_file = str(Path(copy_dir) / "sources" / f"{sha}.txt") if sha and _page_saved(copy_dir, sha) else None
    try:
        lines = note(copy_dir, title=d.get("title", ""), summary=d.get("summary", ""), address=d.get("address", ""),
                     text_file=text_file, read=d.get("read"), replaces=d.get("replaces"), run=d.get("run"),
                     person=person, **by)
    except ResearchError as e:
        if "already recorded" in str(e):
            with contextlib.suppress(OSError):
                (local_dir(copy_dir) / f"{note_id}.json").unlink()
            raise ResearchError(gone) from None
        raise
    with contextlib.suppress(OSError):
        (local_dir(copy_dir) / f"{note_id}.json").unlink()
    return lines


def note_link(copy_dir, *, note_id, supports=(), contradicts=(), concerns=(), session=None, person=None,
              folder=None) -> list[str]:
    """Add links from an existing note to what it supports, contradicts or is about."""
    links = _links(supports, contradicts, concerns, required=True)
    ctx = _Context(copy_dir, session, person, folder, "the links")
    ctx.check_up()
    found = read_items(ctx.copy, [ctx.adder, note_id, *(i for _, i in links)])
    ctx.check_adder(found)
    if note_id not in found or found[note_id][0] != "ResearchNote":
        raise ResearchError(f"{note_id} is not a research note here, so nothing was recorded")
    _check_targets(links, found, ctx.copy)
    steps = [_link_step(stance, note_id, item) for stance, item in links]
    _, made, total = _run(ctx, steps, False, "links")
    if not made:
        raise ResearchError(f"The links from {note_id} are already recorded; nothing changed.")
    return [f'Linked note {note_id}: "{hooks.plain(found[note_id][1], 80)}" ({len(made)} of {total} steps accepted)',
            *_shown(links, found)]


# ---- the command line -----------------------------------------------------------------------

# ---- the report shelf (docs/research-shelf.md) -------------------------------------------------

SHELF_NO_KINDS = "This copy's kinds have no report writing, quotes or readings yet; ./start offers the upgrade."  # stand-in words (picks page)
SHELF_NO_SLIP = "This laptop's helper slip does not allow report writing, quotes or readings yet; ./start offers a newer one."  # stand-in words (picks page)
HEADING_MAX = 100
UNWRITTEN_HEADING = "The write-up is missing"   # stand-in words (picks page)
UNWRITTEN_TEXT = ("The write-up could not be written, so this report has only its title and short version. "
                  "Ask Talk to research it again.")   # stand-in words (picks page)
UNWRITTEN_WARNING = "the write-up could not be written; the {what} has only its title and short version"   # stand-in words (picks page)
SHORT_MAX = 1000
SECTION_MAX = 2000
QUOTE_WORDS_MAX = 500
READING_AHEAD = 420   # seconds: a reading may hold to 7 minutes from now (the screen renews every 5 and writes 6)
_NOTE_MARK = re.compile(r"\[\^([^\]\s]+)\]")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z")   # with or without fractional seconds, as the browser's toISOString gives
_BAD_CHAR = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")


class BadInput(ResearchError):
    """A shelf record cannot be made from what was sent (a 400 on the page's routes): the plain reason."""


def note_marks(text: str) -> list[str]:
    """The ids of the notes whose `[^<id>]` footnote mark is in `text`, once each, in order of first mark."""
    return list(dict.fromkeys(_NOTE_MARK.findall(text)))


def may_write_shelf(copy_dir) -> tuple[bool, str]:
    """Whether this copy's kinds and the laptop's helper slip allow the shelf's records (`SHELF_SLIP_LINES`):
    (True, "") or (False, the plain reason)."""
    from . import slips, talkrecords
    from .copy import Copy, load_slipbook
    copy = Path(copy_dir)
    kinds = _kinds_in_force(copy)
    try:
        wanted = {slips.parse_grant(line, kinds).line() for line in SHELF_SLIP_LINES}
    except (slips.SlipError, ValueError):
        return False, SHELF_NO_KINDS
    helper = talkrecords._helper_name(copy)
    if helper is None:
        return False, f"{DISPLAY_NAME} is not running, so nothing was recorded."  # stand-in words (picks page)
    try:
        book, _ = load_slipbook(Copy.open(copy))
    except Exception:
        return False, SHELF_NO_SLIP
    slip = book.current(helper)
    if slip is None or not wanted <= {g.line() for g in slip.grants}:
        return False, SHELF_NO_SLIP
    return True, ""


def _shelf_gate(home):
    """The copy, its name and the gate for a shelf record, after the checks that need no read: the copy is a copy
    folder, the kinds and slip allow the records, the gatekeeper answers. Raises ResearchError."""
    from . import talkrecords
    copy = Path(home)
    name = client.copy_name(copy)
    if name is None:
        raise ResearchError(f"{copy} is not a copy folder")
    ok, reason = may_write_shelf(copy)
    if not ok:
        raise ResearchError(reason)
    ctx = talkrecords._Gate(copy)
    try:
        answer = ctx.gate.call({"op": "ping"})
    except hooks.Abandon:
        raise ResearchError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    if ctx.gate.down or answer is None or not answer.get("ok"):
        raise ResearchError(f"{DISPLAY_NAME} is not running, so nothing was recorded.")  # stand-in words (picks page)
    return copy, name, ctx


def _plain(value, what: str, limit: int, required: bool = True, paragraphs: bool = False) -> str:
    """The text of `what`, stripped, with the checks of a shelf record; `paragraphs` keeps line breaks."""
    if not isinstance(value, str):
        raise BadInput(f"the {what} is not text, so nothing was recorded")
    text = value.strip()
    if _BAD_CHAR.search(text) or (not paragraphs and "\n" in text):
        raise BadInput(f"the {what} holds a character that cannot be kept, so nothing was recorded")
    if required and not text:
        raise BadInput(f"the {what} is empty, so nothing was recorded")
    if len(text) > limit:
        raise BadInput(f"the {what} is {len(text)} characters, longer than the {limit} allowed, so nothing was recorded")
    return text


def _item_id(kind: str, name: str) -> str:
    return actions.new_item_id(kind, name)


def write_report_prose(home, report_id: str, title: str, short: str, sections) -> list[str]:
    """Record the prose head of a report: a `ReportWriting` (`title`, `short`) with `WRITES_UP` the `ResearchReport`
    `report_id`, and one `ReportSection` per entry of `sections` (a list of `{heading, text}` in reading order; `order`
    is 1, 2, ...; each `text` at most 2000 characters), each `PART_OF` the writing and `CITES` each note whose
    `[^<ResearchNote id>]` mark is in its text. Through the running gatekeeper as the laptop's helper. Returns the
    plain lines to print; raises ResearchError, one plain line, with nothing recorded when it cannot."""
    title = _plain(title, "title", HEADING_MAX)
    short = _plain(short, "short version", SHORT_MAX, paragraphs=True)
    if not isinstance(report_id, str) or not ITEM_ID.fullmatch(report_id):
        raise BadInput("the report id is not an id, so nothing was recorded")
    if not isinstance(sections, (list, tuple)) or len(sections) > 12:
        raise BadInput("the sections are not a list of at most 12, so nothing was recorded")
    parts = []
    for n, sec in enumerate(sections, 1):
        if not isinstance(sec, dict):
            raise BadInput(f"section {n} is not a heading and text, so nothing was recorded")
        parts.append((_plain(sec.get("heading"), f"heading of section {n}", HEADING_MAX),
                      _plain(sec.get("text"), f"text of section {n}", SECTION_MAX, paragraphs=True)))
    copy, name, ctx = _shelf_gate(home)
    cited = sorted({i for _, text in parts for i in note_marks(text)})
    found = read_items(copy, [report_id, *cited])
    if found.get(report_id, ("",))[0] != "ResearchReport":
        raise BadInput(f"{report_id} is not a research report here, so nothing was recorded")
    for note_id in cited:
        if found.get(note_id, ("",))[0] != "ResearchNote":
            raise BadInput(f"the footnote mark [^{note_id}] is not a research note here, so nothing was recorded")
    writing = _item_id("ReportWriting", name)
    steps = [("writing", {"action": "add_item", "kind": "ReportWriting", "item_id": writing, "fields": {"title": title, "short": short}}),
             _link_step("WRITES_UP", writing, report_id)]
    for order, (heading, text) in enumerate(parts, 1):
        section = _item_id("ReportSection", name)
        steps += [(f"section {order}", {"action": "add_item", "kind": "ReportSection", "item_id": section,
                                         "fields": {"order": str(order), "heading": heading, "text": text}}),
                  _link_step("PART_OF", section, writing),
                  *(_link_step("CITES", section, i) for i in note_marks(text))]
    _, _, total = _run(ctx, steps, True, "report writing")
    return [f'Recorded the writing {writing}: "{title}" with {len(parts)} section{"" if len(parts) == 1 else "s"} ({total} of {total} steps accepted)']


def _person_of(copy: Path, person) -> str:
    if not isinstance(person, str) or not person.strip():
        raise BadInput("there is no person to record this for, so nothing was recorded")
    return person.strip()


def _whole(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BadInput(f"the {what} is not a whole number from 0, so nothing was recorded")
    return value


def record_quote(home, person: str, section_id: str, start: int, end: int, text: str, words: str, turn_id: str) -> str:
    """Record that `person` quoted `text` (the characters `start` to `end` of the `ReportSection` `section_id`'s text)
    into the talk turn `turn_id`: a `Quote` (`words` is their reaction, 0 to 500 characters, may be empty), `QUOTES` the
    section and `QUOTED_IN` the turn. Returns the quote's id; raises ResearchError, one plain line, with nothing
    recorded when it cannot (BadInput, a ResearchError, when what was sent is not usable)."""
    person = _person_of(Path(home), person)
    start, end = _whole(start, "start"), _whole(end, "end")
    if end <= start:
        raise BadInput("the quote's end is not after its start, so nothing was recorded")
    text = _plain(text, "quoted passage", SECTION_MAX, paragraphs=True)
    words = _plain("" if words is None else words, "reaction", QUOTE_WORDS_MAX, required=False)
    for what, value in (("section", section_id), ("turn", turn_id)):
        if not isinstance(value, str) or not ITEM_ID.fullmatch(value):
            raise BadInput(f"the {what} is not an id, so nothing was recorded")
    copy, name, ctx = _shelf_gate(home)
    person_id = hooks.named_id(copy, "Person", person)
    found = read_items(copy, [person_id, section_id, turn_id])
    if found.get(person_id, ("",))[0] != "Person":
        raise BadInput(f"{person} has confirmed nothing on this team yet, so a quote cannot be recorded under that name")
    if found.get(section_id, ("",))[0] != "ReportSection":
        raise BadInput(f"{section_id} is not a section of a report here, so nothing was recorded")
    if found.get(turn_id, ("",))[0] != "TalkTurn":
        raise BadInput(f"{turn_id} is not a talk turn here, so nothing was recorded")
    section = _section_text(copy, section_id)
    if end > len(section) or " ".join(_without_marks(section[start:end]).split()) != " ".join(_without_marks(text).split()):
        raise BadInput("the quoted passage is not the text between start and end of that section, so nothing was recorded")
    quote_id = _item_id("Quote", name)
    steps = [("quote", {"action": "add_item", "kind": "Quote", "item_id": quote_id,
                        "fields": {"by": person, "text": text, "start": str(start), "end": str(end), "words": words}}),
             _link_step("QUOTES", quote_id, section_id), _link_step("QUOTED_IN", quote_id, turn_id)]
    _run(ctx, steps, True, "quote")
    return quote_id


_FOOTNOTE_MARK = re.compile(r"\[\^[^\]\s]+\]")


def _without_marks(text: str) -> str:
    """`text` with its footnote marks (`[^<note id>]`) taken out: a quote's offsets stay in the section's raw text, and
    the passage the screen sends is the text a person saw, which has no marks."""
    return _FOOTNOTE_MARK.sub("", text)


def _section_text(copy: Path, section_id: str) -> str:
    """The text of one `ReportSection`, through Relate's read-only server."""
    from . import sorting
    from .pagedata import PageDataError, ReadOnlyConnection
    try:
        conn = ReadOnlyConnection(copy / "graph")
    except PageDataError as e:
        raise ResearchError(f"the graph could not be read ({e}), so nothing was recorded") from None
    try:
        rows = sorting.run(conn, "MATCH (s:ReportSection {id: $id}) RETURN s.text AS text", {"id": section_id})
    finally:
        conn.close()
    return str(rows[0]["text"]) if rows else ""


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str) or not _TIME.fullmatch(value):
        return None
    try:
        return datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def record_reading(home, person: str, report_id: str, until: str, now: datetime | None = None) -> str:
    """Record that `person` has the report `report_id` open until `until` (UTC, as `Taking`'s): a `Reading` that
    `READS` the report. No selection is recorded. `until` is UTC text with or without fractional seconds (kept without)
    and at most `READING_AHEAD` (7 minutes) ahead of `now` (default: the clock); a time already passed is a closing reading. Returns the reading's id; raises ResearchError, one plain line, with nothing recorded when it cannot
    (BadInput, a ResearchError, when what was sent is not usable)."""
    person = _person_of(Path(home), person)
    if not isinstance(report_id, str) or not ITEM_ID.fullmatch(report_id):
        raise BadInput("the report is not an id, so nothing was recorded")
    when = _parse_time(until)
    if when is None:
        raise BadInput("The time must be UTC text like 2026-12-08T17:00:00Z, so nothing was recorded.")  # stand-in words (picks page)
    if (when - (now or datetime.now(timezone.utc))).total_seconds() > READING_AHEAD:
        raise BadInput(f"A reading may hold for 7 minutes at most, so a time more than {READING_AHEAD // 60} minutes ahead was not recorded.")  # stand-in words (picks page)
    copy, name, ctx = _shelf_gate(home)
    person_id = hooks.named_id(copy, "Person", person)
    found = read_items(copy, [person_id, report_id])
    if found.get(person_id, ("",))[0] != "Person":
        raise BadInput(f"{person} has confirmed nothing on this team yet, so a reading cannot be recorded under that name")
    if found.get(report_id, ("",))[0] != "ResearchReport":
        raise BadInput(f"{report_id} is not a research report here, so nothing was recorded")
    reading_id = _item_id("Reading", name)
    steps = [("reading", {"action": "add_item", "kind": "Reading", "item_id": reading_id,
                          "fields": {"by": person, "until": when.strftime("%Y-%m-%dT%H:%M:%SZ")}}),
             _link_step("READS", reading_id, report_id)]
    _run(ctx, steps, True, "reading")
    return reading_id


def add_arguments(sub) -> None:
    """The two sub-commands on an argparse sub-parser set, for `hooks.py` to share."""
    def common(p):
        p.add_argument("--copy", required=True)
        p.add_argument("--session")
        p.add_argument("--person")
        p.add_argument("--folder")
        for stance in STANCES:
            p.add_argument(f"--{stance.lower()}", nargs="+", action="extend", default=[], metavar="ID")
    n = sub.add_parser("note", help="save a research note, linked to what it supports, contradicts or is about")
    common(n)
    n.add_argument("--title", required=True)
    n.add_argument("--summary", required=True)
    n.add_argument("--address", default="")
    n.add_argument("--text-file")
    n.add_argument("--read")
    n.add_argument("--replaces")
    n.add_argument("--run", metavar="RUN_ID", help="the research run this note was found in (the crew's jobs give it)")
    n.add_argument("--about-people", action="store_true",
                   help="the note names people (a judge, a rival entry's makers): keep it on this laptop only, never recorded")
    k = sub.add_parser("note-link", help="link an existing note to more of what it supports, contradicts or is about")
    common(k)
    k.add_argument("--note", required=True)


def run_command(args) -> int:
    """Run a parsed `note` or `note-link`: 0 recorded, 1 refused with the plain line on stderr."""
    try:
        if args.session and args.person:
            raise ResearchError("give --session or --person, not both")
        common = dict(supports=args.supports, contradicts=args.contradicts, concerns=args.concerns,
                      session=args.session, person=args.person, folder=args.folder)
        if args.cmd == "note":
            lines = note(args.copy, title=args.title, summary=args.summary, address=args.address,
                         text_file=args.text_file, read=args.read, replaces=args.replaces, run=args.run,
                         about_people=args.about_people, **common)
        else:
            lines = note_link(args.copy, note_id=args.note, **common)
    except (ResearchError, hooks.HooksError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m gatekeeper.research")
    add_arguments(p.add_subparsers(dest="cmd", required=True))
    return run_command(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
