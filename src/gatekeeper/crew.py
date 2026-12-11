"""The research crew (docs/crew.md): after a team writes its idea, a small crew of agents researches
it on its own and challenges it, stops at a set point and hands the team a short report. Each crew job
is a `claude -p` session on this laptop's own Claude Code login; this module is the plain Python
process that starts them, runs the rounds, applies the stop rules and writes the report.

Everything the crew writes goes through the running `up` as the laptop's one helper identity: the
`ResearchRun` when a run starts, each job's notes (through the `note` command, `--run RUN_ID`) and the
`ResearchReport` when it ends. The graph is read through Relate's read-only server and never opened
for writing. Helpers draft; nothing the crew writes is signed, and nothing counts until a person signs.
A job process is stopped only by its own process id."""

import argparse
import contextlib
import json
import math
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import actions, changes, client, eventstate, hooks, oscompat, research, researchstate, saidback, slips
from .schema import MAX_TEXT

PROMPTS = Path(__file__).resolve().parent / "crew_prompts"
DEFAULT_MINUTES = 30.0
DEFAULT_CAP_USD = 10.0
DEFAULT_ROUNDS = 4
SATURATION_ROUNDS = 2  # rounds in a row in which the run's notes gained no new link
DEFAULT_MODEL = "sonnet"
KILL_AFTER = 10  # seconds between a job's SIGTERM and SIGKILL
POLL = 0.2
MAX_TURNS = 40
EDITOR_TURNS = 12
SUGGESTIONS_MAX = 3
SENTENCE_MAX = 300
REASON_MAX = 400
WHY_MAX = 200
TITLE_MAX = 100          # a report's title, and a section's heading
SHORT_MAX = 1000         # a report's short version
SECTION_MAX = 2000       # one section's text (a longer one is trimmed at a word, never split)
SECTION_HEADINGS = ("What we found", "What it means for the product", "What we suggest")   # stand-in words (picks page)
COMPARE_HEADINGS = ("What they agree on", "Where they differ", "What we suggest")   # stand-in words (picks page)
FAILS_MAX = 2  # calls in a row without the closing JSON line before a job is given up on
CHECK_FOUND_MAX = 300   # a Check's `found` and `proof`, and a Card's question, as `docs/judgment.md` limits them
CHECK_PROOF_MAX = 500
CARD_QUESTION_MAX = 300
EDITOR_SECONDS = 300.0  # the editor's own time limit: after it the editor is stopped by its process id
EDITOR_RESERVE_SHARE = 0.1  # a tenth of the cap is kept for the editor from the start, and never handed to the jobs
EDITOR_RESERVE_MIN_USD = 0.10  # ...but at least this much
MIN_CALL_USD = 0.01  # the least a call is given; a round that cannot give every active job this does not start
MIN_ROUND_SECONDS = 10.0  # a round with less of the time box left than this does not start

# The sign-in variables a job must not inherit, so that a crew started from a terminal that holds an API key does not
# bill that key: the same names `tools/real-session/helper.py` removes (a test compares the two lists; the helper stays
# standard-library only and is never imported here). Besides these, every CLAUDE_CODE_* name goes except the one kept.
KEEP_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
AUTH_NAMES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_FOUNDRY_API_KEY", "CLAUDECODE",
              "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_MANTLE",
              "CLAUDE_CODE_USE_ANTHROPIC_AWS", "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD", "CLAUDE_CODE_USE_GATEWAY")

JOBS = ("rules", "field", "problem", "review-1", "review-2", "judge")
NEEDS_EVENT = ("rules", "judge")

# the words recorded in a report's `stopped_by`
TIME_BOX, USAGE_CAP, SATURATION = "time box", "usage cap", "saturation"
CHECKLISTS_DONE, ROUND_LIMIT, BY_A_PERSON, NO_JOB_LEFT = ("checklists done", "round limit",
                                                         "stopped by a person", "no job left")

NOTE_USAGE = """\
Save every finding as a research note with ./note (run it from your folder):
  ./note --title "short title" --summary "one line" --address ADDRESS --supports ID [ID ...] --contradicts ID [ID ...] --concerns ID [ID ...]
  ./note --title "short title" --summary "one line" --argument "your own argument, in full" --supports ID
The title is one line of at most 100 characters and the summary one line of at most 300. With --address the note's source is that web address. With --argument the note's source is the text you give (use it for your own reasoning; the note's address is then `crew:` followed by your job's name from the first line of this prompt). A note links to at most 20 ids, only from "Ids you may link a note to". The three stances: supports (the note backs it), contradicts (it argues against it), concerns (it is about it, neither for nor against).
./note-link --note NOTE_ID --supports ID [ID ...] adds more links to a note you saved. Run each command alone: no pipes, no extra commands on the line. If a command is refused it prints one line saying why; fix it and run it again."""

FINAL_LINE = """\
End every reply with exactly one line of JSON and nothing after it: {{"done": [...], "left": [...]{marks}}}
"done" lists, word for word, every checklist item you have finished so far (in this call and the earlier ones); "left" lists the rest.{marks_words}"""

MARKS_WORDS = """ "marks" lists your drafted marks: {"thing": "<part or demo step id>", "target": "<scoring line or required item id>", "why": "one line"}.
"checks" lists what you checked, for lines tagged checkable only: {"line": "<scoring line id>", "given": <whole points, 0 to the line's points>, "found": "what you found, said the way a teammate would say it out loud: one or two short plain sentences, no score, no bracketed lists", "proof": "what a reader can test: a file and lines, a command and the sha256 of its output, or an address"}.
"facts" lists, for lines tagged mixed only, what you used: {"line": "<scoring line id>", "summary": "the facts you used, said the way a teammate would say it out loud: one or two short plain sentences, no score, no bracketed lists, no opener like 'Facts from' or 'The crew'"}.
"questions" lists, for every line tagged judgment, mixed or not tagged: {"line": "<scoring line id>", "question": "one plain question for the team, one line, no number"}."""


class CrewError(Exception):
    """A plain reason the crew cannot go on."""


def dropped_names(environ) -> list:
    """The names to remove from `environ` so the person's own Claude Code login is the only way in."""
    return sorted({*AUTH_NAMES, *(k for k in environ if k.startswith("CLAUDE_CODE_"))} - {KEEP_ENV})


def child_env(environ=None, **extra) -> dict:
    """The environment of a `claude` call or of the runner: `environ` (default: this process's) without the sign-in names."""
    environ = os.environ if environ is None else environ
    env = {k: v for k, v in environ.items() if k not in set(dropped_names(environ))}
    return {**env, "DO_NOT_TRACK": "1", **extra}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean(text) -> str:
    return saidback.clean(text) if isinstance(text, str) else ""


# ---- what the copy's kinds and the helper's slip allow --------------------------------------------

def kinds_allow_crew(kinds) -> bool:
    """True when the kinds file has the run and report kinds and their links (and the notes' own)."""
    links = kinds.links
    return (research.kinds_allow_notes(kinds) and "ResearchRun" in kinds.fields and "ResearchReport" in kinds.fields
            and all(pair in links.get(link, ()) for link, pair in (
                ("RUN_OF", ("ResearchRun", "Idea")), ("RUN_OF", ("ResearchRun", "Version")),
                ("STARTED_BY", ("ResearchRun", "Person")), ("FOUND_IN", ("ResearchNote", "ResearchRun")),
                ("REPORTS_ON", ("ResearchReport", "ResearchRun")))))


def slip_allows_crew(slip, kinds) -> bool:
    """True when the helper's slip grants every line of `research.CREW_SLIP_LINES`."""
    if slip is None:
        return False
    have = {g.line() for g in slip.grants}
    return {slips.parse_grant(line, kinds).line() for line in research.CREW_SLIP_LINES} <= have


# ---- reading the graph ----------------------------------------------------------------------------

def _read(copy_dir, fn):
    from .demostate import Reader
    from .pagedata import PageDataError, ReadOnlyConnection
    try:
        conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    except PageDataError as e:
        raise CrewError(f"the graph could not be read ({e})") from None
    try:
        return fn(Reader(conn))
    finally:
        conn.close()


_IDEA = "MATCH (i:Idea {id: $i}) RETURN i.title AS title, i.text AS text"
_VERSIONS = ("MATCH (v:Version)-[:OF]->(:Idea {id: $i}) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } "
             "RETURN v.id AS id, v.sentence AS sentence, v.product AS product, v.at AS at")
_TOP_PARTS = "MATCH (c:Choice)-[:PART_OF]->(:Version {id: $v}) RETURN DISTINCT c.id AS id"
_PERSON = "MATCH (p:Person {id: $p}) RETURN p.id AS id"
_RUN_NOTES = (
    "MATCH (n:ResearchNote)-[:FOUND_IN]->(:ResearchRun {id: $r}) OPTIONAL MATCH (a:Agent)-[:NOTED]->(n) "
    "OPTIONAL MATCH (n)-[l:SUPPORTS|CONTRADICTS|CONCERNS]->(t) "
    "RETURN n.id AS id, n.title AS title, n.summary AS summary, n.address AS address, n.read AS read, "
    "a.id AS adder, type(l) AS stance, t.id AS target, coalesce(t.name, t.title, t.sentence, t.id) AS tname "
    "ORDER BY id, stance, target")


def read_context(reader, idea=None) -> dict:
    """The idea's current version, its live parts (`top_parts`: the ids of those that are PART_OF the version itself),
    the signed event (or None) and the demo's steps."""
    from . import demo, demostate, event
    try:
        idea_id = eventstate.resolve_idea(reader, idea)
    except eventstate.EventStateError as e:
        raise CrewError(str(e)) from None
    if idea_id is None:
        raise CrewError("this copy has no idea yet, so there is nothing for the crew to research")
    [row] = reader(_IDEA, {"i": idea_id})
    versions = reader(_VERSIONS, {"i": idea_id})
    if not versions:
        raise CrewError(f"the idea {idea_id} has no current version (nobody has confirmed one), so there is nothing "
                        "for the crew to research")
    version = max(versions, key=lambda r: (r["at"] or "", r["id"]))
    parts = [{"id": r["id"], "title": r["title"]} for r in reader(eventstate.LIVE_PARTS, {"i": idea_id})
             if version["id"] in r["live_under"]]
    top = {r["id"] for r in reader(_TOP_PARTS, {"v": version["id"]})}
    current = demo.pick_current(reader(event.CURRENT_EVENTS))
    ev = eventstate.read_event(reader, current) if current else None
    if ev:   # each scoring line's tag; a line nobody tagged counts as a judgment line (docs/judgment.md)
        tags = researchstate.read_line_kinds(reader, None, current)
        for ln in ev["lines"]:
            ln["kind"] = tags.get(ln["id"]) or "judgment"
    demo_id = demo.pick_current(reader(demo.CURRENT_DEMOS, {"i": idea_id}))
    steps, seen = [], set()
    for r in reader(demostate.DEMO_STEPS, {"d": demo_id}) if demo_id else []:
        if r["id"] not in seen:
            seen.add(r["id"])
            steps.append({"id": r["id"], "title": r["text"]})
    return {"idea": {"id": idea_id, "title": row["title"], "text": row["text"] or ""},
            "version": {"id": version["id"], "sentence": version["sentence"], "product": version["product"] or ""},
            "parts": parts, "top_parts": [p["id"] for p in parts if p["id"] in top], "event": ev, "steps": steps}


def read_run_notes(reader, run_id: str) -> dict:
    """`{note id: {"id", "title", "summary", "address", "read", "adder", "links": [(stance, id, name)]}}`."""
    notes: dict[str, dict] = {}
    for r in reader(_RUN_NOTES, {"r": run_id}):
        n = notes.setdefault(r["id"], {"id": r["id"], "title": r["title"], "summary": r["summary"],
                                       "address": r["address"], "read": r["read"], "adder": r["adder"], "links": []})
        if r["stance"]:
            n["links"].append((r["stance"].lower(), r["target"], r["tname"]))
    return notes


_TURN = "MATCH (t:TalkTurn {id: $t}) RETURN t.id AS id"
_QUOTE = "MATCH (q:Quote {id: $q}) RETURN q.by AS by, q.text AS text, q.words AS words"
_REPORT_HEAD = ("MATCH (x:ResearchReport {id: $r}) OPTIONAL MATCH (w:ReportWriting)-[:WRITES_UP]->(x) "
                "RETURN x.id AS id, x.at AS at, x.text AS text, w.title AS title, w.short AS short")


def read_asked(reader, opts: dict) -> dict | None:
    """What a run started from Talk was asked: `{"question", "turn", "follows_up": {"id", "title", "short"} | None,
    "quote": {"by", "text", "words"} | None}`, each id checked in the graph; None for a run started from the button.
    Raises CrewError when the turn, the report or the quote is not there."""
    if not opts.get("asked_in"):
        return None
    if not reader(_TURN, {"t": opts["asked_in"]}):
        raise CrewError(f"{opts['asked_in']} is not a talk turn here, so a run cannot be asked in it")
    follows, quote = None, None
    if opts.get("follows_up"):
        rows = reader(_REPORT_HEAD, {"r": opts["follows_up"]})
        if not rows:
            raise CrewError(f"{opts['follows_up']} is not a research report here, so a run cannot follow it up")
        r = rows[0]
        follows = {"id": r["id"], "title": r["title"] or old_title(r["at"]), "short": r["short"] or r["text"] or ""}
    if opts.get("quote_id"):
        rows = reader(_QUOTE, {"q": opts["quote_id"]})
        if not rows:
            raise CrewError(f"{opts['quote_id']} is not a quote here, so a run cannot start from it")
        quote = {"by": rows[0]["by"], "text": rows[0]["text"], "words": rows[0]["words"] or ""}
    return {"question": opts["question"], "turn": opts["asked_in"], "follows_up": follows, "quote": quote}


def asked_words(asked: dict) -> str:
    """The question a run was started with, as the prompts tell it."""
    lines = [f"The team asked this, so answer it first: {asked['question']}"]
    if asked["follows_up"]:
        lines.append(f"It follows up the earlier report \"{asked['follows_up']['title']}\", whose short version said: "
                     f"{asked['follows_up']['short']}")
    if asked["quote"]:
        by = asked["quote"]["by"]
        lines.append(f"{by} quoted this passage of it: \"{asked['quote']['text']}\"" +
                     (f" and said: \"{asked['quote']['words']}\"" if asked["quote"]["words"] else ""))
    return "\n".join(lines)


# ---- the stop rules and the jobs ------------------------------------------------------------------

def rules_of(opts: dict) -> dict:
    return {"minutes": opts["minutes"], "cap_usd": opts["cap_usd"], "rounds": opts["rounds"],
            "saturation_rounds": SATURATION_ROUNDS, "model": opts["model"]}


def rules_words(rules: dict) -> list[str]:
    return [f"a time box of {rules['minutes']:g} minutes",
            f"a usage cap of {rules['cap_usd']:g} dollars of the cost Claude Code reports for its own calls "
            "(on a subscription that is a figure it reports, not money charged)",
            f"saturation: {rules['saturation_rounds']} rounds in a row in which no note gained a new link",
            "every job's checklist done", f"at most {rules['rounds']} rounds", "`crew DIR --stop`"]


def checklist_of(job: str, ctx: dict) -> list[dict]:
    """The job's checklist: `[{"item": words, "key": text that marks it done, or None}]`."""
    def plain(*items):
        return [{"item": i, "key": None} for i in items]
    if job == "rules":
        return plain("the event's pages read, with the prompt-log and public-repository rules checked",
                     "each judge looked up", "any idea list read")
    if job == "field":
        return plain("the gallery read (or: no gallery found)", "the five closest entries named",
                     "the ideas nobody took named")
    if job == "problem":
        return plain("at least three first-hand accounts noted",
                     "at least one account that contradicts the idea noted (or: none exists)")
    if job == "judge":
        what = {"checkable": "checked with proof", "mixed": "facts listed and a question asked"}
        return [{"item": f"{what.get(ln.get('kind'), 'evidence gathered and a question asked')}: {ln['name']} ({ln['id']})",
                 "key": ln["id"]} for ln in (ctx["event"] or {}).get("lines", [])]
    return [{"item": f"a case made on part {p['id']} ({p['title']})", "key": p["id"]} for p in ctx["parts"]] + [
        {"item": "a case made on the idea as a whole", "key": None}]


def norm(text) -> str:
    return re.sub(r"\s+", " ", str(text).strip().lower())


def done_items(checklist: list[dict], said_done, said_left) -> list[bool]:
    """Which checklist items a closing JSON line says are done: the item's words (or its key) among `done`;
    an item named in `left` is not done."""
    done = [norm(d) for d in said_done if isinstance(d, str)]
    left = [norm(d) for d in said_left if isinstance(d, str)]
    out = []
    for c in checklist:
        words, key = norm(c["item"]), (c["key"] or "").lower()
        named = lambda texts: any(t == words or (key and key in t) for t in texts)  # noqa: E731
        out.append(named(done) and not named(left))
    return out


def final_json(text) -> dict | None:
    """The last line of `text` that is a JSON object with a `done` list."""
    for line in reversed(str(text or "").strip().splitlines()):
        line = line.strip().strip("`")
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("done"), list):
                return obj
    return None


def object_in(text) -> dict | None:
    """The editor's JSON object: the whole text, else the last object in it that carries a `text`."""
    text = str(text or "").strip()
    with contextlib.suppress(ValueError):
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    found, decoder = None, json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        with contextlib.suppress(ValueError):
            obj, _ = decoder.raw_decode(text, m.start())
            if isinstance(obj, dict) and "text" in obj:
                found = obj
    return found


# ---- fitting the report in the text limit ---------------------------------------------------------

def fit_json(entries: list) -> tuple[str, int]:
    """The entries as compact JSON that is at most MAX_TEXT characters: whole entries are dropped from
    the end, never cut. Returns (the JSON, how many entries were dropped)."""
    kept = list(entries)
    while True:
        out = json.dumps(kept, ensure_ascii=False, separators=(",", ":"))
        if len(out) <= MAX_TEXT or not kept:
            return out, len(entries) - len(kept)
        kept.pop()


def _id_list(value, allowed: set, at_least_one: bool = False):
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return None
    out = list(dict.fromkeys(value))
    if (at_least_one and not out) or not set(out) <= allowed:
        return None
    return out


def valid_suggestion(s, part_ids: set, note_ids: set) -> dict | None:
    """A suggestion whose parts to drop are in `part_ids` (the version's own top-level parts: a signed change drops
    those) and whose notes are in `note_ids`; at most `changes.MAX_BASED_ON` notes are kept."""
    if not isinstance(s, dict):
        return None
    sentence, reason = clean(s.get("sentence")), clean(s.get("reason"))
    if not sentence or len(sentence) > SENTENCE_MAX or not reason or len(reason) > REASON_MAX:
        return None
    goes = _id_list(s.get("goes", []), part_ids)
    based = _id_list(s.get("based_on"), note_ids, at_least_one=True)
    if goes is None or based is None:
        return None
    return {"sentence": sentence, "reason": reason, "goes": goes, "based_on": based[:changes.MAX_BASED_ON]}


def valid_mark(m, ctx: dict) -> dict | None:
    """A mark whose thing is a live part and whose target a scoring line of the signed event, or whose
    thing is a step of the current demo and whose target a required item of it."""
    if not isinstance(m, dict) or not isinstance(m.get("thing"), str) or not isinstance(m.get("target"), str):
        return None
    ev = ctx["event"] or {}
    lines, items = {ln["id"] for ln in ev.get("lines", [])}, {i["id"] for i in ev.get("items", [])}
    parts, steps = {p["id"] for p in ctx["parts"]}, {s["id"] for s in ctx["steps"]}
    why = clean(m.get("why"))
    if not why:
        return None
    ok = (m["thing"] in parts and m["target"] in lines) or (m["thing"] in steps and m["target"] in items)
    return {"thing": m["thing"], "target": m["target"], "why": why[:WHY_MAX]} if ok else None


_MARK = re.compile(r"\[\^([^\]\s]+)\]")


def paragraphs(text) -> str:
    """The text with each paragraph cleaned to one line (`clean`), the paragraphs kept apart by one blank line."""
    if not isinstance(text, str):
        return ""
    return "\n\n".join(p for p in (clean(x) for x in re.split(r"\n\s*\n", text)) if p)


def trim_to(text: str, limit: int) -> tuple[str, bool]:
    """`text` cut to at most `limit` characters at a word, ending in "…", never inside a footnote mark; (text, whether cut)."""
    if len(text) <= limit:
        return text, False
    cut = text[:limit - 1]
    at = cut.rfind("[^")
    if at != -1 and "]" not in cut[at:]:
        cut = cut[:at]
    elif text[limit - 1:limit] not in (" ", "\n") and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip() + "…", True


def old_title(at) -> str:
    return researchstate.old_title(at)


def build_prose(obj: dict, note_ids: set, body: str, at: str | None = None, headings=SECTION_HEADINGS, usable: bool = True) -> tuple[dict, int]:
    """The prose of a report from the editor's object (`title`, `short`, `sections`): the title and short version, and
    one section for each of `headings` (matched by its heading, else by place), each text at most SECTION_MAX characters
    (longer is trimmed at a word, never split), with only the footnote marks `[^<id>]` of notes in `note_ids` (any
    other mark is taken out). `body` is the short version when the editor gave none. Returns (`{"title", "short",
    "sections": [{"heading", "text"}]}`, how many marks were taken out and texts trimmed)."""
    dropped = 0
    title = clean(obj.get("title"))
    title = (trim_to(title, TITLE_MAX)[0] if title else old_title(at))
    short = paragraphs(obj.get("short")) or paragraphs(body)

    def marked(text: str) -> str:
        nonlocal dropped

        def keep(m):
            nonlocal dropped
            if m.group(1) in note_ids:
                return m.group(0)
            dropped += 1
            return ""
        return re.sub(r" {2,}", " ", _MARK.sub(keep, text)).strip()

    short = marked(short)
    short, cut = trim_to(short, SHORT_MAX)
    dropped += cut
    raw = [x for x in (obj.get("sections") if isinstance(obj.get("sections"), list) else []) if isinstance(x, dict)]
    sections = []
    for i, heading in enumerate(headings):
        found = next((x for x in raw if clean(x.get("heading")).lower() == heading.lower()), None)
        if found is None and i < len(raw) and clean(raw[i].get("heading")).lower() not in {h.lower() for h in headings}:
            found = raw[i]
        text = marked(paragraphs(found.get("text"))) if found else ""
        if not text:
            continue
        text, cut = trim_to(text, SECTION_MAX)
        dropped += cut
        sections.append({"heading": heading, "text": text})
    if not usable:   # the editor gave no usable answer: one plain section says so, so the shelf shows it with no new kind
        sections = [{"heading": research.UNWRITTEN_HEADING, "text": research.UNWRITTEN_TEXT}]
    return {"title": title, "short": short, "sections": sections, "unwritten": not usable}, dropped


def build_report(editor, ctx: dict, notes: dict, judge_marks: list, stopped_by: str, judged: dict | None = None,
                 capped: bool = False, at: str | None = None) -> dict:
    """What the report holds, from the editor's object: `{"text", "suggestions", "marks"}` where the two
    lists are JSON texts, every id checked. What does not check out is dropped and counted in the
    text's last line. `editor` is None when the editor gave nothing usable. `judged` is `Runner.write_judged`'s
    answer when the judge ran: what it dropped is counted with the rest, and one line says what was checked and
    what waits for the team (never a score for a line a person judges)."""
    dropped = judged["dropped"] if judged else 0
    obj = editor if isinstance(editor, dict) else {}
    part_ids, note_ids = set(ctx["top_parts"]), set(notes)
    raw = obj.get("suggestions") if isinstance(obj.get("suggestions"), list) else []
    good = [s for s in (valid_suggestion(s, part_ids, note_ids) for s in raw) if s]
    dropped += len(raw) - len(good)
    if len(good) > SUGGESTIONS_MAX:
        dropped += len(good) - SUGGESTIONS_MAX
        good = good[:SUGGESTIONS_MAX]
    asked = obj["marks"] if isinstance(obj.get("marks"), list) else judge_marks
    marks, seen = [], set()
    for m in (valid_mark(m, ctx) for m in asked):
        if m and (m["thing"], m["target"]) not in seen:
            seen.add((m["thing"], m["target"]))
            marks.append(m)
    dropped += len(asked) - len(marks)
    suggestions_json, lost = fit_json(good)
    dropped += lost
    marks_json, lost = fit_json(marks)
    dropped += lost
    kept_s, kept_m = len(json.loads(suggestions_json)), len(json.loads(marks_json))
    body = clean(obj.get("text")) if isinstance(obj.get("text"), str) else clean(obj.get("short"))
    if capped:  # no editor ran: the runner's own counts, never an AI summary
        n_checks, n_cards = (len(judged["checked"]), len(judged["waiting"])) if judged else (0, 0)
        counts = ", ".join(f"{n} {word}{'s' if n != 1 else ''}" for n, word in ((len(notes), "note"), (n_checks, "check")))
        body = (f"The crew stopped ({stopped_by}). It found {counts} and {n_cards} card{'s' if n_cards != 1 else ''}. "
                "No summary: the cap was used up.")
    elif not body:
        body = f"The crew stopped ({stopped_by}). The editor gave no report, so this is the runner's note: read the notes."
    last = (f"Checked by the runner: {kept_s} suggestion{'s' if kept_s != 1 else ''} and {kept_m} "
            f"mark{'s' if kept_m != 1 else ''} kept; {dropped} dropped (an id not in this run, or not valid).")
    if judged:
        done = ", ".join(f"{c['line']} ({c['given']} of {c['points']})" for c in judged["checked"]) or "no line"
        left = ", ".join(judged["waiting"]) or "no line"
        last = f"The judge checked with proof: {done}. Waiting for the team's answer: {left}.\n{last}"
    room = MAX_TEXT - len(last) - 1
    if len(body) > room:
        body = body[:room - 1].rsplit(" ", 1)[0].rstrip() + "…"
    prose, lost = build_prose(obj if not capped else {}, note_ids, body, at, usable=capped or isinstance(editor, dict))   # a capped run never ran the editor: the runner's own line is the short version, no sections, no warning; an editor that ran and gave nothing usable gets the plain section and the warning
    return {"text": f"{body}\n{last}", "suggestions": suggestions_json, "marks": marks_json, "dropped": dropped + lost,
            "prose": prose}


# ---- one job's folder, prompt and call ------------------------------------------------------------

def quote(x) -> str:
    return shlex.quote(str(x))


def wrapper_text(copy_dir, run_id: str, session: str, sub: str, job: str) -> str:
    """The small program a job runs to save a note (`./note`) or to add links (`./note-link`): the hooks'
    own command with the copy, the run and the job's session filled in (after the job's own arguments, so they
    cannot be overridden). `./note` also takes
    `--argument TEXT`: the text is kept in the job's folder and given to the command as its source."""
    src = Path(hooks.__file__).resolve().parents[1]
    env = [f"PYTHONPATH={quote(src)}", "DO_NOT_TRACK=1"]
    with contextlib.suppress(Exception):
        from .pagedata import relate_program
        env.append(f"RELATE_PROGRAM={quote(relate_program())}")
    run = f" --run {quote(run_id)}" if sub == "note" else ""
    # the fixed flags come after the job's own arguments: argparse keeps the last, so a job cannot override them
    head = ['#!/bin/sh', 'here=$(cd "$(dirname "$0")" && pwd)']
    if sub == "note":
        head += [
            'text=; n=$#',
            'while [ "$n" -gt 0 ]; do',
            '  a=$1; shift; n=$((n-1))',
            '  if [ "$a" = "--argument" ] && [ "$n" -gt 0 ]; then text=$1; shift; n=$((n-1))',
            '  else set -- "$@" "$a"; fi',
            'done',
            'if [ -n "$text" ]; then',
            '  mkdir -p "$here/arguments"; file="$here/arguments/arg-$$-$(date +%s).txt"',
            '  printf \'%s\' "$text" > "$file"',
            f'  set -- "$@" --text-file "$file" --address {quote("crew:" + job)}',
            'fi']
    head.append(f'exec env {" ".join(env)} {quote(sys.executable)} -m {hooks.MODULE} {sub} "$@" --copy {quote(copy_dir)}'
                f'{run} --session {quote(session)} --folder "$here"')
    return "\n".join(head) + "\n"


def context_text(ctx: dict, pages: dict, tags: bool = False) -> str:
    """The idea, the event and the ids a job may link to, as the prompt shows them; with `tags` (the judge's) each
    scoring line also says how the team tagged it."""
    lines = [f"The idea: {ctx['idea']['title']}"]
    if ctx.get("asked"):
        lines.append(asked_words(ctx["asked"]))
    if ctx["idea"]["text"]:
        lines.append(f"About it: {ctx['idea']['text']}")
    lines += [f"Its one sentence: {ctx['version']['sentence']}",
              f"Its product statement: {ctx['version']['product'] or '(none written yet)'}",
              "Its live parts (id: title):"]
    lines += [f"  {p['id']}: {p['title']}" for p in ctx["parts"]] or ["  (none)"]
    if ctx["steps"]:
        lines.append("The demo's steps (id: what happens):")
        lines += [f"  {s['id']}: {s['title']}" for s in ctx["steps"]]
    ev = ctx["event"]
    if ev is None:
        lines.append("The event: none is signed for this idea yet.")
    else:
        lines.append(f"The event: {ev['name']}" + (f" (deadline: {ev['deadline_words'] or ev['deadline']})" if ev["deadline"] or ev["deadline_words"] else ""))
        lines.append("Its scoring lines (id: name, points" + (", tag" if tags else "") + ": the page's words):")
        lines += [f"  {ln['id']}: {ln['name']}, {ln['points']}" + (f", tagged {ln.get('kind', 'judgment')}" if tags else "")
                  + f": {ln['words']}" for ln in ev["lines"]] or ["  (none)"]
        lines.append("What it requires in a submission (id: the page's words):")
        lines += [f"  {i['id']}: {i['words']}" for i in ev["items"]] or ["  (none)"]
        lines.append("Its sources (key: address, date read; file to Read when this laptop saved the page):")
        for s in ev["sources"]:
            path = pages.get(s["sha256"])
            lines.append(f"  {s['key']}: {s['address']}, read {s['read']}" + (f"; file: {path}" if path else "; no saved page"))
    ids = [f"the idea {ctx['idea']['id']}", f"its version {ctx['version']['id']}",
           *[f"scoring line {ln['id']}" for ln in (ev or {}).get("lines", [])],
           *[f"part {p['id']}" for p in ctx["parts"]]]
    lines.append("Ids you may link a note to: " + "; ".join(ids) + ".")
    return "\n".join(lines)


# every prompt is sent with each at sign swapped for `＠` (claudecode.fence), so the model is told what the swap means; the
# sentence itself names the at sign in words, since the swap would change a literal one
AT_NOTE = ("In this prompt the full-width ＠ stands for the at sign: in any web address you fetch or file path you read, "
           "write a plain at sign in its place.")


def render_prompt(job: str, round_no: int, rounds: int, ctx: dict, pages: dict, checklist: list[dict],
                  done: list[bool], own_titles: list[str]) -> str:
    kind = "review" if job.startswith("review-") else job
    text = (PROMPTS / f"{kind}.md").read_text(encoding="utf-8")
    judge = job == "judge"
    final = FINAL_LINE.format(marks=', "marks": [...], "checks": [...], "facts": [...], "questions": [...]' if judge else "",
                              marks_words=MARKS_WORDS if judge else "")
    mine = ("Your notes so far (titles):\n" + "\n".join(f"  - {t}" for t in own_titles)
            if own_titles else "You have saved no notes yet.")
    if round_no > 1:
        open_items = [c["item"] for c, d in zip(checklist, done) if not d]
        mine = (f"This is round {round_no} of at most {rounds}. Carry on from where you stopped and do not repeat a note "
                f"you saved already.\n{mine}\nChecklist items still open: " + ("; ".join(open_items) or "none"))
    body = (text.replace("{{CONTEXT}}", context_text(ctx, pages, tags=judge)).replace("{{NOTE_USAGE}}", NOTE_USAGE)
            .replace("{{OWN_NOTES}}", mine).replace("{{FINAL_LINE}}", final)
            .replace("{{CHECKLIST}}", "\n".join(f"- [ ] {c['item']}" for c in checklist)))
    return f"Job: {job}\nRound: {round_no} of {rounds}\n\n{AT_NOTE}\n\n{body}"


def editor_reserve(cap_usd: float) -> float:
    """What the editor keeps of the cap from the start: a tenth, at least ten cents, never more than the cap."""
    return round(min(cap_usd, max(cap_usd * EDITOR_RESERVE_SHARE, EDITOR_RESERVE_MIN_USD)), 4)


def split_budget(left: float, calls: int) -> float:
    """What each of `calls` calls may spend of `left` dollars: an equal share rounded down to the cent, so the
    shares never add up to more than `left`. 0.0 when a share would be under MIN_CALL_USD."""
    if calls < 1:
        return 0.0
    share = math.floor(max(left, 0.0) / calls * 100 + 1e-9) / 100
    return share if share >= MIN_CALL_USD else 0.0


def stop_processes(procs, kill_after: float = KILL_AFTER) -> None:
    """Stop each process by its own process id: SIGTERM, then SIGKILL for any still running after
    `kill_after` seconds. Never by name."""
    live = [p for p in procs if p.poll() is None]
    for p in live:
        with contextlib.suppress(OSError):
            p.terminate()
    end = time.monotonic() + kill_after
    while live and time.monotonic() < end:
        live = [p for p in live if p.poll() is None]
        if live:
            time.sleep(0.05)
    for p in live:
        if p.poll() is None:
            with contextlib.suppress(OSError):
                p.kill()
    for p in procs:
        with contextlib.suppress(Exception):
            p.wait(timeout=10)


def tools_argv(claude: str, *, model: str, session: str, resume: bool, budget: float | None,
               add_dir: str | None = None, read_only: bool = False, settings: str | None = None) -> list[str]:
    """`claude -p` with only the tools a job may use; the prompt is not in it (`Call` sends it on standard input). A tool that is not allowed is refused without a prompt
    (`--permission-mode dontAsk`, `--permission-prompts none`); the permission checks are never bypassed.
    `--restricted` confines the file tools (Read, Grep, Glob) to the call's working directory and `add_dir`, and makes
    Claude Code ignore the folder's settings files, so a job's hooks come in through `--settings` (`settings`)."""
    allowed = ["Read"] if read_only else ["WebSearch", "WebFetch", "Read", "Grep", "Glob", "Bash(./note *)", "Bash(./note-link *)"]
    tools = "Read" if read_only else "WebSearch,WebFetch,Read,Grep,Glob,Bash"
    argv = [*shlex.split(claude), "-p", "--model", model, "--max-turns", str(EDITOR_TURNS if read_only else MAX_TURNS)]
    if budget is not None:
        argv += ["--max-budget-usd", f"{budget:.2f}"]
    argv += (["--no-session-persistence"] if read_only else (["--resume", session] if resume else ["--session-id", session]))
    argv += ["--output-format", "stream-json", "--verbose", "--restricted", "--strict-mcp-config",
             "--disable-slash-commands", "--tools", tools, "--permission-mode", "dontAsk", "--permission-prompts", "none"]
    if settings:
        argv += ["--settings", settings]
    if add_dir:
        argv += ["--add-dir", add_dir]
    argv += ["--allowedTools", *allowed]
    return argv


class Call:
    """One `claude -p` call: its process, its transcript, and what its result line said."""

    def __init__(self, argv: list[str], prompt: str, cwd: Path, transcript: Path, log: Path):
        self.argv, self.prompt, self.cwd, self.transcript, self.log = argv, prompt, cwd, transcript, log
        self.proc: subprocess.Popen | None = None
        self.result: dict | None = None
        self.last_text = ""
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        from . import claudecode  # not at the top: claudecode imports this module
        with open(self.log, "w", encoding="utf-8") as err:
            self.proc = subprocess.Popen(self.argv, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=err, text=True, encoding="utf-8", errors="replace",
                                         env=child_env())
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        # the prompt goes on stdin (never the process list), every `@` fenced; a thread, so a full pipe never blocks the runner
        threading.Thread(target=self._write, args=(claudecode.fence(self.prompt),), daemon=True).start()

    def _write(self, text: str) -> None:
        try:
            with self.proc.stdin as stdin:
                stdin.write(text)
        except OSError:
            pass  # BrokenPipeError too: the call ends however the program ends

    def _read(self) -> None:
        with open(self.transcript, "a", encoding="utf-8") as out:
            for raw in self.proc.stdout:
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                out.write(line + "\n")
                out.flush()
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("type") == "result":
                    self.result = obj
                elif obj.get("type") == "assistant":
                    for b in (obj.get("message") or {}).get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "text":
                            self.last_text = b.get("text", "")

    def finished(self) -> bool:
        return self.proc is not None and self.proc.poll() is not None and not (self.thread and self.thread.is_alive())

    def text(self) -> str:
        r = self.result or {}
        return r["result"] if isinstance(r.get("result"), str) else self.last_text

    def cost(self) -> float | None:
        c = (self.result or {}).get("total_cost_usd")
        return float(c) if isinstance(c, (int, float)) and not isinstance(c, bool) else None


# ---- the run's state file -------------------------------------------------------------------------

class State:
    """`<run folder>/state.json`: the runner's process id, the rules, each job's round, status, checklist
    and process id, the cost so far and the stop reason. Written whole, in place, under a lock."""

    def __init__(self, path: Path, data: dict):
        self.path, self.data, self._lock = path, data, threading.Lock()

    def update(self, fn=None) -> None:
        with self._lock:
            if fn:
                fn(self.data)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)


def home_of(copy: Path) -> Path:
    """The team's home: the folder that holds the copy (`start` makes `<home>/copy`, `<home>/shared`,
    `<home>/start.json`). The crew's folders are `<home>/crew/<run id>/`."""
    return copy.parent


def runs_dir(copy: Path) -> Path:
    return home_of(copy) / "crew"


def read_state(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def command_of(pid) -> str | None:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    return oscompat.process_command(pid)


def is_runner(state: dict, copy: Path) -> bool:
    """The stop rule (docs/always-on.md): the state file says the run is going and `ps` shows this runner,
    `gatekeeper crew` with this copy, for that process id."""
    if state.get("running") is not True or state.get("copy_dir") != str(copy):
        return False
    cmd = command_of(state.get("pid"))
    return bool(cmd) and f"gatekeeper crew {state.get('copy_arg')}" in cmd


def runs_of(copy: Path) -> list[tuple[Path, dict]]:
    """Every run folder of this copy with its state, newest first."""
    out = []
    for d in sorted(runs_dir(copy).glob("researchrun-*"), key=lambda p: p.stat().st_mtime, reverse=True):
        st = read_state(d / "state.json")
        if st is not None:
            out.append((d, st))
    return out


def running_run(copy: Path) -> tuple[Path, dict] | None:
    return next(((d, s) for d, s in runs_of(copy) if is_runner(s, copy)), None)


# ---- before anything is written -------------------------------------------------------------------

def check_claude(claude: str) -> None:
    cmd = shlex.split(claude)
    try:
        out = subprocess.run([*cmd, "--version"], capture_output=True, text=True, timeout=60, env=child_env())
    except (OSError, subprocess.SubprocessError):
        out = None
    if out is None or out.returncode != 0:
        raise CrewError("`claude` is not installed or does not run (`claude --version` failed), so the crew has nothing to "
                        "work with; install Claude Code and log in, then run this again")
    try:
        status = json.loads(subprocess.run([*cmd, "auth", "status"], capture_output=True, text=True, timeout=60, env=child_env()).stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        status = {}
    if not isinstance(status, dict) or status.get("loggedIn") is not True:
        raise CrewError("`claude` is not logged in (`claude auth status` does not say loggedIn), so the crew cannot use "
                        "your Claude Code login; run `claude auth login` and try again")


def person_of(copy: Path, wanted: str | None) -> str:
    """The person the run is for: `--person`, else the one `start` recorded for this copy, else the one person with
    a slip in this copy."""
    if wanted:
        return wanted.strip()
    saved = read_state(home_of(copy) / "start.json") or {}
    if isinstance(saved.get("person"), str) and saved["person"]:
        return saved["person"]
    from .copy import Copy, load_slipbook
    book, _ = load_slipbook(Copy.open(copy))
    people = [h for h in book.helpers() if (book.current(h) and book.current(h).is_person)]
    if len(people) != 1:
        raise CrewError("this copy has " + ("no person" if not people else f"{len(people)} people") +
                        " that the crew could run for; say which with --person NAME")
    return people[0]


def preflight(copy_dir, opts: dict) -> dict:
    """Every check, in order, before anything is written. Returns what a run needs: the copy, the helper,
    the context read from the graph, the person and the jobs with their checklists."""
    copy = Path(copy_dir).resolve()
    name = client.copy_name(copy)
    if name is None:
        raise CrewError(f"{copy_dir} is not a copy folder")
    gate = hooks.Gate(copy)
    try:
        answer = gate.call({"op": "ping"})
    except hooks.Abandon:
        answer = None
    if gate.down or not answer or not answer.get("ok"):
        raise CrewError("All-Nighter is not running for this copy, so no research run was started; start it first "
                        "(`./start`).")
    kinds = research._kinds_in_force(copy)
    if not kinds_allow_crew(kinds):
        raise CrewError("this copy's kinds have no research runs, so the crew cannot run; take the newer kinds file")
    from .copy import Copy, load_slipbook
    helper = (read_state(copy / "state.json") or {}).get("helper")
    book, _ = load_slipbook(Copy.open(copy))
    if not slip_allows_crew(book.current(helper) if helper else None, kinds):
        raise CrewError("the laptop's helper slip lacks the crew's lines, so it may not write a run or a report; "
                        "run `./start` to take the newer helper slip")
    person = person_of(copy, opts.get("person"))

    def read(reader):
        ctx = read_context(reader, opts.get("idea"))
        if not reader(_PERSON, {"p": hooks.named_id(copy, "Person", person)}):
            raise CrewError(f"{person} has confirmed nothing on this team yet, so a run cannot be for that person")
        return ctx
    ctx = _read(copy, read)
    shelf, why_not = research.may_write_shelf(copy)
    if opts.get("asked_in"):
        if not shelf:
            raise CrewError(why_not)
        ctx["asked"] = _read(copy, lambda reader: read_asked(reader, opts))
    already = running_run(copy)
    if already is not None:
        raise CrewError(f"a crew run of this copy is already running ({already[0].name}, process id {already[1].get('pid')}); "
                        "stop it with `crew DIR --stop` or wait for it to end")
    wanted = opts.get("jobs")
    names = list(JOBS) if not wanted else wanted
    unknown = [j for j in names if j not in JOBS]
    if unknown:
        raise CrewError(f"no such job: {', '.join(unknown)}; the jobs are {', '.join(JOBS)}")
    if ctx["event"] is None or not ctx["event"]["lines"]:
        missing = [j for j in names if j in NEEDS_EVENT]
        if wanted and missing:
            raise CrewError(f"the job {missing[0]} needs a confirmed event with scoring lines and none is confirmed for this copy")
        names = [j for j in names if j not in NEEDS_EVENT]
    if not names:
        raise CrewError("no job is left to run")
    if not opts.get("standin"):
        check_claude(opts["claude"])
    return {"copy": copy, "name": name, "helper": helper, "person": person, "ctx": ctx, "jobs": names, "shelf": shelf}


# ---- the runner -----------------------------------------------------------------------------------

class Job:
    def __init__(self, name: str, checklist: list[dict]):
        self.name, self.checklist = name, checklist
        self.session = str(uuid.uuid4())
        self.done = [False] * len(checklist)
        self.status, self.round, self.fails, self.cost = "waiting", 0, 0, 0.0
        self.budget = 0.0                     # what the job's current call was allowed to spend
        self.call: Call | None = None
        self.marks: list = []
        self.checks: list = []                # what the judge's closing lines said, in order (`Runner.write_judged` checks each)
        self.facts: list = []
        self.questions: list = []
        self.said_bad = 0                     # entries of the judge's closing lists that were not even objects

    @property
    def sits_out(self) -> bool:
        return self.status in ("done", "failed")

    def view(self) -> dict:
        pid = self.call.proc.pid if self.call and self.call.proc and self.call.proc.poll() is None else None
        return {"status": self.status, "round": self.round, "session": self.session, "pid": pid, "cost_usd": round(self.cost, 4),
                "checklist": [{"item": c["item"], "done": d} for c, d in zip(self.checklist, self.done)]}


def submit(gate, request: dict, what: str) -> None:
    outcome = gate.submit(request, note=False)
    if outcome is None:
        raise CrewError(f"All-Nighter stopped answering, so the {what} was not written")
    if outcome.get("outcome") != "accepted":
        raise CrewError(f"All-Nighter did not take the {what}: {outcome.get('headline')}: {outcome.get('reason')}")


def call_editor(claude: str, model: str, budget: float, folder: Path, prompt: str, seconds: float, stopped, on_timeout=None) -> Call:
    """The editor's one read-only call in `folder`: waits for it, gives up when `stopped()` says so or after `seconds`
    (`on_timeout` is told), and stops it by its own process id when it is still running. Returns the finished `Call`."""
    argv = tools_argv(claude, model=model, session="", resume=False, budget=budget, read_only=True)
    call = Call(argv, prompt, folder, folder / "transcript.jsonl", folder / "stderr")
    limit = time.monotonic() + seconds
    call.start()
    while not call.finished():
        if stopped():
            break
        if time.monotonic() >= limit:
            if on_timeout:
                on_timeout()
            break
        time.sleep(POLL)
    if not call.finished():
        stop_processes([call.proc], KILL_AFTER)
    elif call.thread:
        call.thread.join(timeout=5)
    return call


class Runner:
    def __init__(self, plan: dict, opts: dict, copy_arg: str):
        self.plan, self.opts, self.copy_arg = plan, opts, copy_arg
        self.copy: Path = plan["copy"]
        self.ctx = plan["ctx"]
        self.rules = rules_of(opts)
        self.jobs = [Job(n, checklist_of(n, self.ctx)) for n in plan["jobs"]]
        self.stop_flag = threading.Event()
        self.stops = 0  # signals received
        self.reason: str | None = None
        self._reason_lock = threading.Lock()
        self.cost = 0.0
        self.round = 0
        self.run_id = ""
        self.dir: Path | None = None
        self.state: State | None = None
        self.gate = hooks.Gate(self.copy)
        self.quiet = 0
        self.links: set = set()
        self.notes: dict = {}

    def on_signal(self, signum, frame) -> None:
        self.stops += 1
        self.set_reason(BY_A_PERSON)

    # -- the run and its folders
    def set_reason(self, reason: str) -> None:
        with self._reason_lock:
            if self.reason is None:
                self.reason = reason
        self.stop_flag.set()

    def submit(self, request: dict, what: str) -> None:
        submit(self.gate, request, what)

    def write_run(self) -> None:
        ctx, plan = self.ctx, self.plan
        self.run_id = actions.new_item_id("ResearchRun", plan["name"])
        jobs_json, lost = fit_json([{"job": j.name, "checklist": [c["item"] for c in j.checklist]} for j in self.jobs])
        if lost:  # too long with the checklists: the job names alone
            jobs_json, _ = fit_json([{"job": j.name} for j in self.jobs])
        rules_json = json.dumps({**self.rules, "stop_rules": rules_words(self.rules)}, ensure_ascii=False, separators=(",", ":"))
        if len(rules_json) > MAX_TEXT:
            rules_json = json.dumps(self.rules, separators=(",", ":"))
        person_id = hooks.named_id(self.copy, "Person", plan["person"])
        self.submit({"action": "add_item", "kind": "ResearchRun", "item_id": self.run_id,
                     "fields": {"rules": rules_json, "jobs": jobs_json}}, "research run")
        for link, target in (("RUN_OF", ctx["idea"]["id"]), ("RUN_OF", ctx["version"]["id"]), ("STARTED_BY", person_id)):
            self.submit({"action": "add_link", "link": link, "from_id": self.run_id, "to_id": target}, f"{link} link of the run")
        if ctx.get("asked"):   # a run started from Talk: asked in that turn
            self.submit({"action": "add_link", "link": "ASKED_IN", "from_id": self.run_id, "to_id": ctx["asked"]["turn"]},
                        "ASKED_IN link of the run")

    def register_agents(self) -> None:
        """Each job's Agent is made here, before its job starts: its id is the one the job's hooks work out from its
        session, its tool is `research.CREW_TOOL`, and it WORKS_FOR the person. The record-mode hooks then find it
        taken, so a crew job is never counted as a helper that has not heard."""
        person_id = hooks.named_id(self.copy, "Person", self.plan["person"])
        for j in self.jobs:
            agent = hooks.agent_item_id(self.plan["name"], j.session, "")
            self.submit({"action": "add_item", "kind": "Agent", "item_id": agent,
                         "fields": {"name": f"crew {j.name}", "tool": research.CREW_TOOL}}, f"Agent of the job {j.name}")
            self.submit({"action": "add_link", "link": "WORKS_FOR", "from_id": agent, "to_id": person_id},
                        f"WORKS_FOR link of the job {j.name}")

    def make_folders(self) -> None:
        self.dir = runs_dir(self.copy) / self.run_id
        pages = {}
        for s in (self.ctx["event"] or {}).get("sources", []):
            src = self.copy / "sources" / f"{s['sha256']}.txt"
            if s["sha256"] and src.is_file():
                pages[s["sha256"]] = src
        self.pages_src = pages
        for j in self.jobs:
            folder = self.dir / j.name
            folder.mkdir(parents=True, exist_ok=True)
            hooks.install_one(folder, self.copy, self.plan["person"], "record")
            for sub in ("note", "note-link"):
                path = folder / sub
                path.write_text(wrapper_text(self.copy, self.run_id, j.session, sub, j.name), encoding="utf-8")
                path.chmod(0o755)
            (folder / "pages").mkdir(exist_ok=True)
            for sha, src in pages.items():
                (folder / "pages" / f"{sha}.txt").write_bytes(src.read_bytes())
        self.state = State(self.dir / "state.json", {})

    def pages_for(self, j: Job) -> dict:
        return {sha: str(self.dir / j.name / "pages" / f"{sha}.txt") for sha in self.pages_src}

    def publish(self, final: bool = False) -> None:
        def fill(d):
            d.update({"run": self.run_id, "copy": self.plan["name"], "copy_dir": str(self.copy), "copy_arg": self.copy_arg,
                      "pid": os.getpid(), "running": not final, "idea": self.ctx["idea"]["id"], "version": self.ctx["version"]["id"],
                      "person": self.plan["person"], "rules": self.rules, "stop_rules": rules_words(self.rules),
                      "round": self.round, "cost_usd": round(self.cost, 4), "stopped_by": self.reason,
                      "started_at": d.get("started_at") or now_iso(), "jobs": {j.name: j.view() for j in self.jobs}})
            if final:
                d["ended_at"] = now_iso()
        self.state.update(fill)

    @property
    def jobs_cap(self) -> float:
        """The part of the cap the jobs may spend: the cap less the editor's reserve."""
        return max(self.rules["cap_usd"] - editor_reserve(self.rules["cap_usd"]), 0.0)

    # -- one call of one job
    def count_cost(self, j: Job, call: Call, stopped: bool = False) -> None:
        """A call with a real `total_cost_usd` counts that figure; a call stopped by the time box, the cap or a person
        counts its whole allowed share (what it could have spent); any other call without a figure counts a twentieth."""
        cost = call.cost()
        if cost is None:
            cost = j.budget if stopped else self.rules["cap_usd"] / 20
        j.cost += cost
        self.cost += cost
        if self.cost >= self.jobs_cap:
            self.set_reason(USAGE_CAP)

    def start_call(self, j: Job, budget: float) -> None:
        j.round += 1
        j.budget = budget
        titles = [n["title"] for n in self.notes.values() if n["adder"] == hooks.agent_item_id(self.plan["name"], j.session)]
        prompt = render_prompt(j.name, j.round, self.rules["rounds"], self.ctx, self.pages_for(j), j.checklist, j.done, titles)
        (self.dir / j.name / "prompts").mkdir(exist_ok=True)
        (self.dir / j.name / "prompts" / f"round-{j.round}.md").write_text(prompt, encoding="utf-8")
        project = self.opts.get("project")
        argv = tools_argv(self.opts["claude"], model=self.rules["model"], session=j.session, resume=j.round > 1, budget=budget,
                          add_dir=str(project) if j.name == "judge" and project else None,
                          settings=str(self.dir / j.name / hooks.SETTINGS))
        j.call = Call(argv, prompt, self.dir / j.name, self.dir / j.name / "transcripts" / f"round-{j.round}.jsonl",
                      self.dir / j.name / f"round-{j.round}.stderr")
        j.call.start()
        j.status = "running"

    def end_call(self, j: Job, stopped: bool) -> None:
        call = j.call
        self.count_cost(j, call, stopped)
        from . import claudecode  # not at the top: claudecode imports this module
        said = claudecode.restored(final_json(call.text()))  # `＠` back to `@`, so quotes match the team's words
        if stopped:
            j.status = "stopped"
        elif said is None:
            j.fails += 1
            j.status = "failed" if j.fails >= FAILS_MAX else "waiting"
        else:
            j.fails = 0
            j.done = [was or now for was, now in zip(j.done, done_items(j.checklist, said.get("done", []), said.get("left", [])))]
            if j.name == "judge":
                if isinstance(said.get("marks"), list):
                    j.marks = said["marks"]
                self.take_judged(j, said)
            j.status = "done" if all(j.done) else "waiting"

    def take_judged(self, j: Job, said: dict) -> None:
        """Keep what the judge's closing line says it checked, used and asks; `write_judged` checks and writes it."""
        for key, mine in (("checks", j.checks), ("facts", j.facts), ("questions", j.questions)):
            for e in said.get(key) if isinstance(said.get(key), list) else []:
                if isinstance(e, dict) and isinstance(e.get("line"), str):
                    if e not in mine:   # a later round may say the same thing again
                        mine.append(e)
                else:
                    j.said_bad += 1

    def run_round(self) -> None:
        active = [j for j in self.jobs if not j.sits_out]
        budget = split_budget(self.jobs_cap - self.cost, len(active))  # in total never more than what is left for the jobs
        for j in active:
            self.start_call(j, budget)
        self.publish()
        pending = list(active)
        end = self.t0 + self.rules["minutes"] * 60
        while pending:
            for j in list(pending):
                if j.call.finished():
                    self.end_call(j, stopped=False)
                    pending.remove(j)
                    self.publish()
            if self.stop_flag.is_set():
                break
            if time.monotonic() >= end:
                self.set_reason(TIME_BOX)
                break
            if pending:
                time.sleep(POLL)
        if pending:
            stop_processes([j.call.proc for j in pending], KILL_AFTER)
            for j in pending:
                if j.call.thread:
                    j.call.thread.join(timeout=5)
                self.end_call(j, stopped=True)
        self.publish()

    def read_notes(self) -> dict:
        return _read(self.copy, lambda reader: read_run_notes(reader, self.run_id))

    def after_round(self) -> None:
        self.notes = self.read_notes()
        now = {(n["id"], stance, target) for n in self.notes.values() for stance, target, _ in n["links"]}
        self.quiet = 0 if now - self.links else self.quiet + 1
        self.links = now

    def decide(self) -> None:
        """Whether another round starts: says why not (the stop rules, in the order they are told) or leaves
        `reason` empty. A round the time box or the cap would end at once is not started."""
        if self.reason:
            return
        active = sum(1 for j in self.jobs if not j.sits_out)
        if all(j.sits_out for j in self.jobs):
            self.set_reason(CHECKLISTS_DONE if all(j.status == "done" for j in self.jobs) else NO_JOB_LEFT)
        elif self.quiet >= SATURATION_ROUNDS:
            self.set_reason(SATURATION)
        elif self.round >= self.rules["rounds"]:
            self.set_reason(ROUND_LIMIT)
        elif self.t0 + self.rules["minutes"] * 60 - time.monotonic() < min(MIN_ROUND_SECONDS, self.rules["minutes"] * 30):
            # less than MIN_ROUND_SECONDS (or half a time box shorter than that) left: the box would end the round at once
            self.set_reason(TIME_BOX)
        elif split_budget(self.jobs_cap - self.cost, active) == 0.0:
            self.set_reason(USAGE_CAP)

    # -- what the judge checked and asks
    def write_judged(self) -> dict | None:
        """Write the judge's closing lists through the gatekeeper as the laptop's helper identity: one Check for each
        valid check (a line the event tagged `checkable`, `given` a whole number from 0 to the line's points, a found and a
        proof), one note for each fact (a line tagged `mixed`; the note CONCERNS the line, FOUND_IN the run) and one Card
        for each line tagged judgment or mixed or not tagged (the judge's question, else the default). Anything invalid is
        dropped, never repaired. Returns `{"checked": [{line, given, points, found}], "waiting": [line names], "dropped": n}`, or None when the judge
        did not run."""
        judge = next((j for j in self.jobs if j.name == "judge"), None)
        ev = self.ctx["event"]
        if judge is None or not ev:
            return None
        lines = {ln["id"]: ln for ln in ev["lines"]}
        dropped, checked, waiting = judge.said_bad, [], []
        valid: dict[str, dict] = {}   # a later valid check of a line replaces an earlier one
        for c in judge.checks:
            line_id, ln = c["line"], lines.get(c["line"])
            given, found, proof = c.get("given"), clean(c.get("found")), clean(c.get("proof"))
            whole = isinstance(given, int) and not isinstance(given, bool) or (isinstance(given, str) and given.isascii() and given.isdecimal())
            whole = whole and isinstance(ln and ln["points"], int) and 0 <= int(given) <= ln["points"]
            if (ln and ln.get("kind") == "checkable" and whole and found and proof
                    and len(found) <= CHECK_FOUND_MAX and len(proof) <= CHECK_PROOF_MAX):
                valid[line_id] = {"line": ln, "given": int(given), "found": found, "proof": proof}
            else:
                dropped += 1
        for line_id, c in valid.items():
            ln = c["line"]
            if self.write_one(("Check", {"found": c["found"], "proof": c["proof"], "given": str(c["given"])}),
                              (("CHECKS", line_id), ("CHECKED_IN", self.run_id))):
                checked.append({"line": ln["name"], "given": c["given"], "points": ln["points"], "found": c["found"]})
            else:
                dropped += 1
        for f in judge.facts:
            ln, summary = lines.get(f["line"]), clean(f.get("summary"))
            if not (ln and ln.get("kind") == "mixed" and summary and len(summary) <= research.SUMMARY_MAX):
                dropped += 1
                continue
            title = f"Used for {ln['name']}: {summary}"[:research.TITLE_MAX].rstrip()
            try:
                research.note(self.copy, title=title, summary=summary, address=f"crew:{judge.name}", concerns=[ln["id"]],
                              run=self.run_id, session=judge.session, folder=str(self.dir / judge.name))
            except (research.ResearchError, hooks.HooksError):
                dropped += 1
        asked: dict[str, str] = {}    # the newest valid question of each line the team judges
        for q in judge.questions:
            ln, question = lines.get(q["line"]), clean(q.get("question"))
            if ln and ln.get("kind") != "checkable" and question and len(question) <= CARD_QUESTION_MAX:
                asked[q["line"]] = question
            else:
                dropped += 1
        for ln in ev["lines"]:
            if ln.get("kind") == "checkable":
                continue
            question = asked.get(ln["id"]) or f"Is this actually {str(ln['name']).lower()}?"
            if self.write_one(("Card", {"question": question}), (("ASKS_ABOUT", ln["id"]), ("CARD_IN", self.run_id))):
                waiting.append(ln["name"])
            else:
                dropped += 1
        return {"checked": checked, "waiting": waiting, "dropped": dropped}

    def write_one(self, item: tuple, links: tuple) -> bool:
        """One Check or Card with its two links; False when the gatekeeper did not take it (the report still comes)."""
        kind, fields = item
        item_id = actions.new_item_id(kind, self.plan["name"])
        try:
            self.submit({"action": "add_item", "kind": kind, "item_id": item_id, "fields": fields}, kind.lower())
            for link, target in links:
                self.submit({"action": "add_link", "link": link, "from_id": item_id, "to_id": target}, f"{link} link of the {kind.lower()}")
        except CrewError:
            return False
        return True

    # -- the report
    def write_report(self) -> str | None:
        notes = self.notes
        judged = self.write_judged()
        input_path = self.dir / "editor" / "input.json"
        input_path.parent.mkdir(exist_ok=True)
        jobs_of = {hooks.agent_item_id(self.plan["name"], j.session): j.name for j in self.jobs}
        judge_marks = next((j.marks for j in self.jobs if j.name == "judge"), [])
        ev = self.ctx["event"]
        data = {"asked": self.ctx.get("asked"), "idea": self.ctx["idea"], "version": self.ctx["version"], "parts": self.ctx["parts"], "demo_steps": self.ctx["steps"],
                "event": ev and {"name": ev["name"], "deadline": ev["deadline_words"] or ev["deadline"], "scoring_lines": ev["lines"],
                                 "required_items": ev["items"]},
                "top_level_parts": self.ctx["top_parts"], "stopped_by": self.reason, "rounds_run": self.round,
                "notes": [{"id": n["id"], "job": jobs_of.get(n["adder"], "?"), "title": n["title"], "summary": n["summary"],
                           "address": n["address"], "links": [{"stance": s, "id": i, "name": name} for s, i, name in n["links"]]}
                          for n in notes.values()],
                "judge_marks": judge_marks,
                "judge_results": judged and {"checked_with_proof": judged["checked"], "waiting_for_the_team": judged["waiting"]}}
        input_path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        asked = self.ctx.get("asked")
        prompt = (PROMPTS / "editor.md").read_text(encoding="utf-8").replace("{{STOPPED}}", str(self.reason)).replace(
            "{{INPUT_FILE}}", str(input_path)).replace("{{ASKED}}", asked_words(asked) if asked else "")
        prompt = f"Job: editor\nRound: 1 of 1\n\n{AT_NOTE}\n\n{prompt}"
        left = round(editor_reserve(self.rules["cap_usd"]) + max(self.jobs_cap - self.cost, 0.0), 4)  # the reserve plus what the jobs left
        capped = left < MIN_CALL_USD  # nothing (or under a cent) is left: the runner writes the report itself
        editor, stops_before = None, self.stops
        try:
            if capped:
                raise OSError("the cap was used up")
            call = call_editor(self.opts["claude"], self.rules["model"], left, input_path.parent, prompt,
                               self.opts.get("editor_seconds", EDITOR_SECONDS), lambda: self.stops > stops_before,
                               lambda: self.state.update(lambda d: d.update(editor_timed_out=True)))
            self.count_cost_only(call, left)
            from . import claudecode  # not at the top: claudecode imports this module
            editor = claudecode.restored(object_in(call.text()))
        except OSError:
            editor = None
        report = build_report(editor, self.ctx, notes, judge_marks, str(self.reason), judged, capped=capped, at=now_iso())
        (self.dir / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        report_id = actions.new_item_id("ResearchReport", self.plan["name"])
        self.submit({"action": "add_item", "kind": "ResearchReport", "item_id": report_id,
                     "fields": {"stopped_by": str(self.reason), "text": report["text"], "suggestions": report["suggestions"],
                                "marks": report["marks"]}}, "research report")
        self.submit({"action": "add_link", "link": "REPORTS_ON", "from_id": report_id, "to_id": self.run_id}, "REPORTS_ON link of the report")
        self.write_shelf_records(report_id, report["prose"], asked)
        return report_id

    def write_shelf_records(self, report_id: str, prose: dict, asked: dict | None) -> None:
        """What the shelf shows of the report: where it was asked, what it follows up, and its prose. The report is
        written already, so a refusal here is printed and kept in the state file (`report_warning`), never fatal."""
        problems = []
        if asked:
            for link, target in (("ASKED_IN", asked["turn"]), *((("FOLLOWS_UP", asked["follows_up"]["id"]),) if asked.get("follows_up") else ())):
                try:
                    self.submit({"action": "add_link", "link": link, "from_id": report_id, "to_id": target}, f"{link} link of the report")
                except CrewError as e:
                    problems.append(str(e))
        if self.plan.get("shelf"):
            try:
                research.write_report_prose(self.copy, report_id, prose["title"], prose["short"], prose["sections"])
            except research.ResearchError as e:
                problems.append(str(e))
        if prose.get("unwritten") and self.plan.get("shelf"):   # with the shelf off no write-up was ever going to be written
            problems.append(research.UNWRITTEN_WARNING.format(what="report"))
        if problems:
            print("warning: " + "; ".join(problems), flush=True)
            if self.state:  # a Runner whose folders are not made yet has no state file: the warning is only printed
                self.state.update(lambda d: d.update(report_warning="; ".join(problems)))

    def count_cost_only(self, call: Call, share: float) -> None:
        """The editor's call: its reported figure, else the whole of what it was allowed (`share`)."""
        cost = call.cost()
        self.cost += cost if cost is not None else share

    def run(self) -> int:
        self.write_run()
        self.make_folders()
        self.t0 = time.monotonic()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, self.on_signal)
        self.publish()
        print(f"crew run {self.run_id}: {len(self.jobs)} jobs ({', '.join(j.name for j in self.jobs)}); folder {self.dir}", flush=True)
        error = None
        try:
            self.register_agents()
            self.decide()  # a time box or a cap too small for even one round
            while not self.reason:
                self.round += 1
                self.run_round()
                self.after_round()
                self.decide()
                print(f"round {self.round} done: {self.cost:.2f} dollars so far" + (f"; stopped by {self.reason}" if self.reason else ""), flush=True)
        except CrewError as e:
            error = str(e)
            self.set_reason(f"error: {error}")
        except BaseException as e:  # a crash still stops the jobs and writes the report
            error = f"{type(e).__name__}: {e}"
            self.set_reason(f"error: {error}")
        for j in self.jobs:
            if j.call and j.call.proc and j.call.proc.poll() is None:
                stop_processes([j.call.proc], KILL_AFTER)
        with contextlib.suppress(CrewError):
            self.notes = self.read_notes()
        report_id = None
        try:
            report_id = self.write_report()
        except CrewError as e:
            error = error or str(e)
        self.state.update(lambda d: d.update(report=report_id, report_error=error if report_id is None else None))
        self.publish(final=True)
        print(f"crew run {self.run_id} ended: {self.reason}; " + (f"report {report_id}" if report_id else f"no report was written ({error})"), flush=True)
        return 0 if report_id else 1


# ---- the command ----------------------------------------------------------------------------------

def status_lines(state: dict) -> list[str]:
    rules = state.get("rules", {})
    first = (f"Crew run {state['run']} for idea {state['idea']} (version {state['version']}), started by {state['person']}: "
             + ("running" if state.get("running") else f"ended, stopped by {state.get('stopped_by')}"))
    lines = [first, f"Round {state.get('round', 0)} of at most {rules.get('rounds')}; {state.get('cost_usd', 0):.2f} of {rules.get('cap_usd'):g} "
             "dollars of Claude Code's reported cost used.",
             "It stops at whichever comes first: " + "; ".join(state.get("stop_rules", [])) + "."]
    for name, j in state.get("jobs", {}).items():
        done = sum(1 for c in j["checklist"] if c["done"])
        lines.append(f"  {name}: {j['status']} (round {j['round']}), checklist {done} of {len(j['checklist'])}"
                     + (f", process id {j['pid']}" if j.get("pid") else ""))
    if not state.get("running"):
        lines.append(f"Report: {state['report']}" if state.get("report") else f"No report was written ({state.get('report_error')}).")
    return lines


def request_stop(copy: Path) -> tuple[Path, dict] | None:
    """The stop rule: the running run of this copy (its state file and `ps` agree it is this runner) is sent
    SIGTERM; its folder and state, or None when no run is running and nothing was sent."""
    found = running_run(copy)
    if found is not None:
        os.kill(found[1]["pid"], signal.SIGTERM)
    return found


def stop_run(copy: Path) -> int:
    found = request_stop(copy)
    if found is None:
        print("No crew run of this copy is running, so nothing was stopped.")
        return 0
    d, state = found
    print(f"Asked the crew's runner of {d.name} (process id {state['pid']}) to stop: it stops its jobs and writes the report.")
    return 0


def detach(args, copy: Path) -> int:
    """Start the runner in the background and print its process id. Refusals are printed here first."""
    argv = [sys.executable, "-m", "gatekeeper", "crew", args.dir, "--minutes", f"{args.minutes:g}", "--cap-usd", f"{args.cap_usd:g}",
            "--rounds", str(args.rounds), "--model", args.model, "--claude", args.claude,
            "--editor-seconds", f"{args.editor_seconds:g}"]
    for flag, value in (("--idea", args.idea), ("--person", args.person), ("--project", args.project),
                        ("--jobs", ",".join(args.jobs) if args.jobs else None), ("--asked-in", args.asked_in),
                        ("--follows-up", args.follows_up), ("--quote-id", args.quote_id)):
        if value:
            argv += [flag, str(value)]
    if args.question:
        argv += [f"--question={args.question}"]
    logs = runs_dir(copy)
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"runner-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
    src = str(Path(__file__).resolve().parents[1])
    env = child_env(PYTHONPATH=src + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
    with open(log, "w", encoding="utf-8") as out:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True, env=env)
    end = time.monotonic() + 120
    while time.monotonic() < end:
        for d, st in runs_of(copy):
            if st.get("pid") == child.pid:
                print(f"Started the crew run {st['run']} in the background (process id {child.pid}); its folder is {d}.")
                return 0
        if child.poll() is not None:
            tail = log.read_text(encoding="utf-8").strip().splitlines()
            raise CrewError(tail[-1].removeprefix("error: ") if tail else f"the runner exited with {child.returncode}")
        time.sleep(0.2)
    raise CrewError(f"the runner (process id {child.pid}) did not start a run in two minutes; see {log}")


_COMPARE_SECTIONS = ("MATCH (s:ReportSection)-[:PART_OF]->(:ReportWriting)-[:WRITES_UP]->(:ResearchReport {id: $r}) "
                     "RETURN s.order AS n, s.heading AS heading, s.text AS text")
_COMPARE_NOTES = ("MATCH (n:ResearchNote) WHERE n.id IN $ids RETURN n.id AS id, n.title AS title, n.summary AS summary, "
                  "n.address AS address ORDER BY id")


def compare_input(reader, report_ids: list[str]) -> tuple[dict, dict]:
    """What the comparing editor reads: each report's prose (the old kind's text as its short version) and the notes its
    footnotes name. Returns (the input's object, the notes by id). Raises CrewError for a report that is not here."""
    reports, marks = [], []
    for rid in report_ids:
        head = reader(_REPORT_HEAD, {"r": rid})
        if not head:
            raise CrewError(f"{rid} is not a research report here, so nothing can be compared")
        h = head[0]
        found = sorted(reader(_COMPARE_SECTIONS, {"r": rid}), key=lambda r: int(r["n"]) if str(r["n"]).isdigit() else 0)
        sections = [{"heading": r["heading"], "text": r["text"]} for r in found]
        marks += [m for sec in sections for m in _MARK.findall(sec["text"])]
        reports.append({"id": rid, "title": h["title"] or old_title(h["at"]), "short": h["short"] or h["text"] or "", "sections": sections})
    notes = {r["id"]: {"id": r["id"], "title": r["title"], "summary": r["summary"], "address": r["address"]}
             for r in reader(_COMPARE_NOTES, {"ids": sorted(set(marks))})} if marks else {}
    return {"reports": reports, "notes": list(notes.values())}, notes


def run_compare(args) -> int:
    """`crew DIR --compare a,b --asked-in TURN`: no research job; the editor reads the named reports' prose and writes
    one new report that `COMPARES` each and is `ASKED_IN` the turn. Prints the new report's id. Raises CrewError."""
    copy = Path(args.dir).resolve()
    ids = list(dict.fromkeys(args.compare))
    if len(ids) < 2:
        raise CrewError("--compare needs two or more different reports")
    if not args.asked_in:
        raise CrewError("--compare needs --asked-in: the talk turn that held the question")
    name = client.copy_name(copy)
    if name is None:
        raise CrewError(f"{args.dir} is not a copy folder")
    gate = hooks.Gate(copy)
    try:
        answer = gate.call({"op": "ping"})
    except hooks.Abandon:
        answer = None
    if gate.down or not answer or not answer.get("ok"):
        raise CrewError("All-Nighter is not running for this copy, so nothing was compared; start it first (`./start`).")
    shelf, why_not = research.may_write_shelf(copy)
    if not shelf:
        raise CrewError(why_not)
    person_of(copy, args.person)
    if "crew_standin" not in args.claude:
        check_claude(args.claude)

    def read(reader):
        if not reader(_TURN, {"t": args.asked_in}):
            raise CrewError(f"{args.asked_in} is not a talk turn here, so nothing was compared")
        return compare_input(reader, ids)
    data, notes = _read(copy, read)
    folder = runs_dir(copy) / f"compare-{uuid.uuid4().hex[:8]}" / "editor"
    folder.mkdir(parents=True)
    input_path = folder / "input.json"
    input_path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    prompt = (PROMPTS / "compare.md").read_text(encoding="utf-8").replace("{{INPUT_FILE}}", str(input_path))
    prompt = f"Job: editor\nRound: 1 of 1\n\n{AT_NOTE}\n\n{prompt}"
    editor = None
    try:
        call = call_editor(args.claude, args.model, editor_reserve(args.cap_usd), folder, prompt, args.editor_seconds, lambda: False)
        from . import claudecode
        editor = claudecode.restored(object_in(call.text()))
    except OSError:
        editor = None
    obj = editor if isinstance(editor, dict) else {}
    titles = " and ".join(f"\"{r['title']}\"" for r in data["reports"])
    prose, _ = build_prose(obj, set(notes), f"This compares {titles}. The editor gave no comparison, so read the reports side by side.",
                           now_iso(), headings=COMPARE_HEADINGS, usable=isinstance(editor, dict))
    report_id = actions.new_item_id("ResearchReport", name)
    submit(gate, {"action": "add_item", "kind": "ResearchReport", "item_id": report_id,
                  "fields": {"stopped_by": "compared", "text": prose["short"], "suggestions": "[]", "marks": "[]"}}, "comparing report")
    for link, target in (("ASKED_IN", args.asked_in), *(("COMPARES", r) for r in ids)):
        submit(gate, {"action": "add_link", "link": link, "from_id": report_id, "to_id": target}, f"{link} link of the report")
    try:
        research.write_report_prose(copy, report_id, prose["title"], prose["short"], prose["sections"])
    except research.ResearchError as e:
        print(f"warning: {e}", flush=True)
    if prose.get("unwritten"):
        print("warning: " + research.UNWRITTEN_WARNING.format(what="comparison"), flush=True)   # stand-in words (picks page)
        print(f"crew compare report {report_id}: written without its write-up", flush=True)
    else:
        print(f"crew compare report {report_id}: {len(ids)} reports compared", flush=True)
    return 0


def run(args) -> int:
    """`crew DIR [...]`, `crew DIR --stop`, `crew DIR --status`. Returns the exit code; raises CrewError."""
    copy = Path(args.dir).resolve()
    if args.stop:
        return stop_run(copy)
    if args.status:
        runs = runs_of(copy)
        if not runs:
            print("No crew run has been made for this copy.")
            return 0
        print("\n".join(status_lines(runs[0][1])))
        return 0
    for name, value in (("--minutes", args.minutes), ("--cap-usd", args.cap_usd)):
        if not value > 0:
            raise CrewError(f"{name} must be above 0")
    if args.rounds < 1:
        raise CrewError("--rounds must be at least 1")
    if args.compare:
        return run_compare(args)
    if args.asked_in and not args.question:
        raise CrewError("--asked-in needs --question: the words that were asked")
    if (args.follows_up or args.quote_id) and not args.asked_in:
        raise CrewError("--follows-up and --quote-id need --asked-in: the talk turn that held the question")
    opts = {"asked_in": args.asked_in, "question": args.question, "follows_up": args.follows_up, "quote_id": args.quote_id,
            "idea": args.idea, "person": args.person, "minutes": args.minutes, "cap_usd": args.cap_usd, "rounds": args.rounds,
            "model": args.model, "jobs": args.jobs, "project": args.project, "claude": args.claude,
            "standin": "crew_standin" in args.claude, "editor_seconds": args.editor_seconds}
    if args.project and not Path(args.project).is_dir():
        raise CrewError(f"the project folder {args.project} is not a folder")
    plan = preflight(args.dir, opts)
    if args.detach:
        return detach(args, copy)
    return Runner(plan, opts, args.dir).run()


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("dir")
    p.add_argument("--idea", metavar="ID", help="the idea (not needed when the copy has only one)")
    p.add_argument("--person", metavar="NAME", help="the person whose Claude Code login and name the run uses (default: the copy's own)")
    p.add_argument("--minutes", type=float, default=DEFAULT_MINUTES, help=f"time box (default {DEFAULT_MINUTES:g})")
    p.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD, help=f"usage cap in the cost Claude Code reports (default {DEFAULT_CAP_USD:g})")
    p.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS, help=f"most rounds (default {DEFAULT_ROUNDS})")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--jobs", type=lambda s: [x for x in s.split(",") if x], metavar="a,b,...", help="only these jobs: " + ", ".join(JOBS))
    p.add_argument("--project", metavar="FOLDER", help="the project's folder, which the judge may read (read-only)")
    p.add_argument("--editor-seconds", type=float, default=EDITOR_SECONDS, metavar="N",
                   help=f"the editor's time limit; after it the editor is stopped by its process id (default {EDITOR_SECONDS:g})")
    p.add_argument("--claude", default="claude", metavar="CMD")
    p.add_argument("--question", metavar="WORDS", help="the question this run was asked in Talk (with --asked-in)")
    p.add_argument("--asked-in", metavar="TURN", help="the talk turn that held the question: the run and its report are ASKED_IN it")
    p.add_argument("--follows-up", metavar="REPORT", help="the report this run follows up (with --asked-in)")
    p.add_argument("--quote-id", metavar="QUOTE", help="the quote the question came from (with --asked-in)")
    p.add_argument("--compare", type=lambda s: [x for x in s.split(",") if x], metavar="a,b,...",
                   help="no research: write one report that compares these reports, from their own prose (with --asked-in)")
    p.add_argument("--detach", action="store_true", help="run in the background and print its process id")
    p.add_argument("--stop", action="store_true", help="stop this copy's running crew run, by the stop rule")
    p.add_argument("--status", action="store_true", help="print the newest run's state")
