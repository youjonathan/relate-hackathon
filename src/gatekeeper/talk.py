"""The talk box's answer: one model call that answers a question from the plan's own lines.

`facts` turns the answers the page already gives (`PageData.changes`, `change`, `helpers`, `event`)
and the earlier talk turns into numbered plain lines. `ask` sends them, the product state and the
question to Claude through the person's own Claude Code, or their own `ANTHROPIC_API_KEY` (never the relay), and `validate_answer`
keeps only an answer whose every sentence cites lines that exist. `to_turn` makes the dict that
`talkrecords` records. Nothing here writes to the graph, signs, or reads any other part of the plan.

The caps, the system prompt and the user-message template live in the `talk` section of
`assistant_contract.json`. The request and the failures are the Notes assistant's own
(`assistant._anthropic_answer`). No message made here contains the key.
"""

import re
import unicodedata

from . import assistant, claudecheck, decided, handout, sorting, switches, talkrecords
from .assistant import SuggestionError, _strip
from .eventstate import EventStateError
from .pagedata import PageDataError, cannot_hear

TALK = assistant.CONTRACT["talk"]
NO_KEY = ("Talk needs Claude Code on this laptop. Open Terminal, run claude once "
          "and sign in.")
NO_STATE = "There is no current version of the product, so no change can be drafted."
TALK_BOX_TOOL = "talk box"   # the `tool` of the team's one agent, never a helper
NO_PLAN = "There is no plan yet: nobody has made a first version."
NO_PLAN_STATE = "There is no plan yet, so no product state; a first plan can be drafted from the words."
PLAN_CAPS = {"idea": 80, "sentence": 200, "reason": 1000, "product": 2000, "parts": 20, "title": 80,
             "description": 500}
# Talk's own failure lines name All-Nighter, as its heading does (the Notes assistant keeps its own)
REFUSED = "All-Nighter would not answer this question."
TOO_LONG = "All-Nighter ran out of room before it finished."
COULD_NOT = "All-Nighter could not answer. Try again in a minute."
WENT_WRONG = "Something went wrong while asking All-Nighter. Try again."


class SortingBusy(PageDataError):
    """The store kept changing under the sorting (`sorting.SortingChanged`): "try again", never an answer. Its text
    is Talk's own failure line; a read that wants a quiet skip catches `PageDataError`, as it does for any read."""
# the Notes assistant's own lines for a refusal and a cut-off answer (`assistant._anthropic_answer`), which
# say "suggestion" and "shorter text"
_REFUSED_BY_ASSISTANT = "The assistant declined to write a suggestion for this text."
_CUT_OFF_BY_ASSISTANT = "The assistant ran out of room before it finished."
MESSAGE_WORDS_MAX = talkrecords.WORDS_MAX


class TalkError(Exception):
    """One plain line for the person; never holds a key or a header."""


ASK_TITLE_MAX, ASK_OPTIONS_MIN, ASK_OPTIONS_MAX, ASK_OPTION_MAX = 120, 2, 6, 80
QUESTION_KINDS = ("Question", "Option")
QUESTION_LINKS = (("ASKS", "Version", "Question"), ("ASKED_UNDER", "Question", "Choice"),
                  ("OPTION_OF", "Option", "Question"), ("OFFERS_OPTION", "Version", "Option"))


# What each action class keeps for a person, for Talk's list of the team's calls (the record holds no words for
# a class: `docs/rights.md`, the class table).
CLASS_WORDS = {   # stand-in words (picks page)
    "publish": "Publishing: a push to a public place, making something public, a release, a package, a deploy",
    "send": "Sending: a post to a chat, mail, or a comment on someone else's repo",
    "spend": "Spending: creating something that costs money, or a new account",
    "delete": "Deleting: removing files outside the working folder, a force push, deleting a branch or a repo",
}


def calls_from(rights: dict | None) -> list[dict]:
    """The team's calls for one answer, from the Rights in force (`rights.in_force`; the starter's when None):
    `[{"id", "words"}]`, one for each line whose `who` is not `ai` (`id` the line's key, the starter's order first)
    and one for each action class whose `who` is not `ai` (`id` is `class:<key>`, `words` from `CLASS_WORDS`)."""
    from . import rights as _rights
    force = rights if rights and rights.get("lines") else _rights.starter_in_force()
    starter = _rights.starter_in_force()
    lines = force["lines"]
    keys = [k for k in starter["lines"] if k in lines] + [k for k in lines if k not in starter["lines"]]
    out = [{"id": k, "words": lines[k]["words"]} for k in keys if lines[k].get("who") != "ai"]
    classes = force.get("classes") or {}
    keys = [k for k in starter["classes"] if k in classes] + [k for k in classes if k not in starter["classes"]]
    out += [{"id": f"class:{k}", "words": CLASS_WORDS[k]} for k in keys
            if k in CLASS_WORDS and classes[k].get("who") != "ai"]
    return out


def team_calls(data) -> list[dict]:
    """`calls_from` the Rights in force in the copy `data` (a `PageData`) reads; the starter's when it cannot be read."""
    from . import rights as _rights
    try:
        return calls_from(data._read(lambda: _rights.in_force(data.conn)))
    except Exception:
        return calls_from(None)


def _calls_of(offers) -> list[dict]:
    """The list `offers["calls"]` carries, else the starter's."""
    given = (offers or {}).get("calls")
    return given if given is not None else calls_from(None)


def team_call_label(call_id: str, calls: list[dict] | None = None) -> str:
    """A team call's label: its words up to the first colon, else up to the end of the first sentence, else all of
    them. "" for an id not on the list."""
    words = next((c["words"] for c in (calls if calls is not None else calls_from(None)) if c["id"] == call_id), "")
    if ":" in words:
        return words.split(":", 1)[0].strip()
    return words.split(".", 1)[0].strip()


# ---- research asked in Talk (docs/talk.md, "Research in Talk") ------------------------------------------------

RESEARCH_KINDS = ("", "ask", "view", "compare")
RESEARCH_QUESTION_MAX = 300
RESEARCH_REPORTS_MAX = 6   # the reports one compare names, and the newest reports an answer may name
# stand-in words (picks page): the line added to Talk's system text while the shelf has reports to name
RESEARCH_LINE = ("The facts may hold lines about the shelf's research reports: a ResearchReport line gives a report's title and its "
                 "short version, after the report's id (the id research.follows_up and research.reports take). Set research.kind to \"ask\" with the question in research.question (and follows_up the report it "
                 "builds on, when the person quotes a report passage or names a report) only when the person asks for new "
                 "research; the program then sends researchers, and nothing starts without that. Set it to \"view\" when the "
                 "person reacts to a quoted report passage with a judgment, not a change to the plan. Set it to \"compare\" "
                 "with research.reports (two or more report ids) when the person asks to compare reports they named or "
                 "picked; answer from the reports' own lines, and no new research is needed. Otherwise research.kind is "
                 "\"\". A ResearchReport line is only the report's short version: the full report, with its numbered sources, "
                 "is on the Research page. When asked for sources, say they are numbered in the report on the Research page; "
                 "never say a report has no sources. Do not give the time a report was written unless asked.")


FOOTNOTE_MARK = re.compile(r"\s*\[\^[^\]]*\]")


def shelf_reports(data, also=()) -> list[dict]:
    """The newest `RESEARCH_REPORTS_MAX` reports of the shelf, and any in `also` (ids a person quoted or picked), oldest
    first (`talkrecords.read_research`); none for a copy that cannot be read as having a shelf."""
    try:
        got = talkrecords.read_research(data)["reports"]
    except Exception:   # a copy with no shelf, or one that cannot be read, has no reports to name
        return []
    keep = {r["id"] for r in got[-RESEARCH_REPORTS_MAX:]} | set(also)
    return [r for r in got if r["id"] in keep]


def report_line(rep: dict) -> str:
    """One report as a fact line: its title, when it was written and its short version."""
    follows = " It follows up an earlier report." if rep.get("follows_up") else ""
    short = " ".join(FOOTNOTE_MARK.sub("", str(rep["short"])).split())   # the footnote marks mean nothing in a fact line
    return f'Report {rep["id"]} "{rep["title"]}", written at {_when(rep["at"])}.{follows} {short}'.strip()


def system_text(calls: list[dict] | None = None, offers=None) -> str:
    """The contract's system prompt with `{{team_calls}}` filled from the list, one line for each entry; with
    `offers["video"]` (the switch `video` is on) one more line about the demo video."""
    calls = calls if calls is not None else calls_from(None)
    text = TALK["system"].replace("{{team_calls}}", "\n".join(f"- {c['id']}: {c['words']}" for c in calls))
    if offers and offers.get("video"):
        from .video import talkbits
        text += "\n\n" + talkbits.SYSTEM_LINE
    if offers and offers.get("research") is not None:
        text += "\n\n" + RESEARCH_LINE
    return text


def questions_allowed(kinds, copy_dir=None) -> bool:
    """Whether the `questions` switch is on (read with the copy folder) and the copy's kinds hold the open question kinds, so that a
    person can be offered to ask the team an open question."""
    from . import switches
    return (switches.on("questions", copy_dir) and all(k in kinds.fields for k in QUESTION_KINDS)
            and all((a, b) in kinds.links.get(link, frozenset()) for link, a, b in QUESTION_LINKS))


def _own_words(line: str) -> str:
    """A Notes line in Talk's own words: "The assistant's" and "The assistant" name All-Nighter."""
    return line.replace("The assistant's", "All-Nighter's").replace("The assistant", "All-Nighter")


# ---- the facts --------------------------------------------------------------------------------

def _fit(text, limit: int) -> str:
    """One line of at most `limit` characters: spaces squashed, control and half-emoji characters
    gone, "signed" never written, cut at a word with "…" when too long."""
    text = " ".join(str(text).split())
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cc", "Cs"))
    text = re.sub(r"(?i)signed", "confirmed", text)
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:.-") + "…"


def _when(at) -> str:
    m = re.fullmatch(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d):\d\dZ", at) if isinstance(at, str) else None
    return f"{m.group(1)} {m.group(2)} UTC" if m else str(at or "")


def _current(changes: list) -> list:
    """The current versions, newest first."""
    return sorted((v for v in changes if v["current"]), key=lambda v: v["at"], reverse=True)


def _numbers(changes: list) -> dict:
    """Each version's number: 1 for one that replaces nothing, else one more than the highest it replaces."""
    by_id = {v["id"]: v for v in changes}
    done: dict[str, int] = {}

    def number(vid: str, trail: tuple = ()) -> int:
        if vid in done:
            return done[vid]
        if vid not in by_id or vid in trail:
            return 0
        n = 1 + max([number(r, trail + (vid,)) for r in by_id[vid]["replaces"]] or [0])
        done[vid] = n
        return n
    return {v["id"]: number(v["id"]) for v in changes}


def _who(by: str) -> str:
    return by[:1].upper() + by[1:]


def handout_line(name: str, e: dict, cap: int) -> str:
    """One part's handout in plain words, who chose it last so that a long reason is what gets cut."""
    who = f'({_who(e["by"])} asked for it)' if e["by"] else "(the program chose it)"
    if not e["laptop"]:
        return _fit(f"“{name}” was taken back from every laptop {who}.", cap)
    head = f"“{name}” is handed to {e['laptop']}'s laptop: "
    return head + _fit(e["why"], max(cap - len(head) - len(who) - 1, 0)) + f" {who}"


def _hhmm(at) -> str:
    m = re.fullmatch(r"\d{4}-\d\d-\d\dT(\d\d:\d\d):\d\dZ", at) if isinstance(at, str) else None
    return m.group(1) if m else ""


def message_line(m: dict, cap: int) -> str:
    """One message in plain words and where it stands: sent, not heard yet or heard, and what the agent said
    back. The long parts (the words, the said-back line) are what gets cut."""
    sent = _hhmm(m["at"])
    head = f"{_who(m['by'])} sent {m['agent_name'] or m['agent']} a message" + (f" at {sent}: “" if sent else ": “")
    heard = ("It has not heard it yet." if not m["heard_at"] else
             f"It heard it at {_hhmm(m['heard_at'])}." if _hhmm(m["heard_at"]) else "It heard it.")
    said = m["said_back"]
    tail = f"”. {heard}"
    room = max(cap - len(head) - len(tail), 0)
    if not said:
        return head + _fit(m["words"], room) + tail
    back_head = " It said back: “"
    room = max(room - len(back_head) - 1, 0)
    back = _fit(said["line"], room // 2)
    return head + _fit(m["words"], room - len(back)) + tail + back_head + back + "”"


def handout_context(data) -> dict:
    """What the handouts and messages need from the plan now: `{"parts": {id: title}, "laptops": [copy names],
    "current": handout.current(data), "kinds": whether the copy's kinds have handouts, "agents": {id: {"name",
    "person"}}, "message_kinds": whether they have messages}`; the parts are those live under a current
    version, the agents (never the talk box's own agent)."""
    from pathlib import Path
    from . import research
    parts = {r["id"]: r["title"] or r["id"] for r in data._read(lambda: sorting.live_choices(data._rows))}
    agents = {h["id"]: {"name": h["name"], "person": h.get("person") or ""} for h in data.helpers()["helpers"]
              if h.get("tool") != TALK_BOX_TOOL}
    known = data.copies()
    laptops = sorted({n for n in (known.get("copy"), *(o.get("copy") for o in known.get("others", [])))
                      if isinstance(n, str) and n})
    kinds = research._kinds_in_force(Path(data.root))
    return {"parts": parts, "laptops": laptops, "current": handout.current(data),
            "kinds": handout._kinds_allow(kinds), "agents": agents,
            "message_kinds": talkrecords._message_kinds_allow(kinds)}


FROM_TALK = "{by} asked in Talk at {hm} UTC: “{asked}”"
FROM_TALK_ASKED = 200   # the characters of the question kept, before the line is fitted to a fact line


def from_talk_line(turn: dict, cap: int = 200) -> str:
    """The fixed line the program writes for a turn that led to a change: who asked in Talk, at what time and the
    words word for word (cut at 200 characters with "…", and shorter when the whole line must fit `cap`)."""
    m = re.fullmatch(r"\d{4}-\d\d-\d\dT(\d\d:\d\d):\d\dZ", turn.get("at") or "")
    by = " ".join(str(turn.get("by") or "").split())
    asked = " ".join(str(turn.get("asked") or "").split())
    fixed = len(FROM_TALK.format(by=by, hm=m.group(1) if m else "", asked=""))
    room = max(min(FROM_TALK_ASKED, cap - fixed), 1)
    if len(asked) > room:
        asked = asked[:room - 1].rstrip() + "…"
    return FROM_TALK.format(by=by, hm=m.group(1) if m else "", asked=asked)


def from_talk_lines(data, cap: int = 200) -> list[tuple[str, str]]:
    """`[(version id, line)]` for each version a talk turn led to (`LED_TO`), oldest turn first. Reads the graph's
    talk turns through `data`; nothing when this copy's kinds lack the link."""
    try:
        turns = talkrecords.read_turns(data, 10 ** 6)[0]
    except PageDataError:
        return []
    return [(v, from_talk_line(t, cap)) for t in turns if t["kind"] != "says" and t["by"] for v in t.get("became", [])]


NO_TEST = "No test result yet."
DEMO_READ = "GET /api/event"


def _title_of(r: dict, key: str) -> str:
    return _fit(((r.get(key) or {}).get("title")) or "a part", 40)


def test_again_words(r: dict) -> str:
    """One reason to test a demo step again, in plain words, from the event answer's own reason (read with
    `.get`: a field a reason lacks is left out, never invented)."""
    kind = r.get("kind")
    by = f' (confirmed by {r["who"]} at {_when(r["at"])})' if r.get("who") and r.get("at") else ""
    if kind == "part dropped":
        return f'a later version dropped {_title_of(r, "part")}{by}.'
    if kind == "part added":
        return f'a later version added {_title_of(r, "part")} under {_title_of(r, "parent")}{by}.'
    if kind == "need added":
        return f'a later version made {_title_of(r, "part")} need {_title_of(r, "needed")}{by}.'
    if kind == "work landed":
        files = ", ".join(str(f) for f in (r.get("files") or [])[:3]) or "files the step records"
        return f'work landed in commit {str(r.get("commit_to") or "")[:7]}: {files}.'
    if kind == "no record":
        return "the result's own record is not in this copy's change log, so what changed since cannot be told."
    return "something changed since the result."


def demo_test_facts(ev: dict) -> list[tuple[str, str, str]]:
    """The demo steps' test results as `(item, line)` pairs in the order they are kept when there is no room:
    the `tests` line, then one line for each current demo step (its number, title, state and its test's own
    `line`, or "No test result yet."), then one line for each reason to test a step again. A test's `output`
    is another laptop's text and is never used. Empty when the event answer has no `tests` part."""
    tests = ev.get("tests")
    if not tests or not tests.get("on"):
        return []
    cap = TALK["fact_line_max"]
    out: list[tuple[str, str]] = []
    if tests.get("line"):
        out.append(("", str(tests["line"])))
    again: list[tuple[str, str]] = []
    for n, st in enumerate(ev.get("steps") or [], 1):
        t = st.get("test")
        tail = f' State: {st.get("state") or "unknown"}. {t["line"] if t else NO_TEST}'
        room = max(cap - len(f"Demo step {n} (): ") - len(" ".join(tail.split())), 12)
        out.append((st["id"], f'Demo step {n} ({_fit(st["title"], room)}):{tail}'))
        for r in st.get("test_again") or []:
            again.append((st["id"], f'Demo step {n} ({_fit(st["title"], 40)}) should be tested again: '
                                    f'{test_again_words(r)}'))
    return [*out, *again]


def facts(data, turns, handouts=None) -> list[dict]:
    """The plan as numbered lines: `[{"id": "f1", "kind", "item", "line", "read"}, ...]`.

    `data` is a `PageData`; `turns` are earlier talk turns as dicts (the turn dict plus `id`), oldest
    first; `handouts` is `handout_context(data)`, whose handouts give one line each for a part live now.
    Lines are in plain words, each at most `fact_line_max` characters, at most `facts_max` of
    them. Reads only through `changes()`, `change()`, `helpers()` and `event()`."""
    out: list[dict] = []
    cap = TALK["fact_line_max"]

    def add(kind: str, item: str, line: str, read: str) -> None:
        out.append({"id": f"f{len(out) + 1}", "kind": kind, "item": item, "line": _fit(line, cap), "read": read})

    changes = data.changes()["changes"]
    num = _numbers(changes)
    now = _current(changes)
    if not changes:
        add("", "", NO_PLAN, "GET /api/changes")
    for v in now:
        add("Version", v["id"],
            f'The plan now is version {num[v["id"]]} of the idea "{v["idea"] or "(unnamed)"}", made by '
            f'{v["signer"]} at {_when(v["at"])}: {v["sentence"]}', "GET /api/changes")
    if now and now[0]["product"]:
        add("Version", now[0]["id"], f'The product now: {now[0]["product"]}', "GET /api/changes")
    for v in sorted(changes, key=lambda v: v["at"]):
        reason = f' Reason: {v["reason"]}' if v["reason"] else ""
        add("Version", v["id"], f'Version {num[v["id"]]} was made by {v["signer"]} at {_when(v["at"])}: '
            f'{v["sentence"]}{reason}', "GET /api/changes")
    for line_item, line in from_talk_lines(data, cap):
        add("Version", line_item, line, "GET /api/talk")
    for n in (now[0]["part_notes"] if now else []):
        add("Choice", n["part"], f'Part in the plan now: {n["name"]}. {n["text"]}'.rstrip(". ") + ".",
            "GET /api/changes")
    for v in sorted(changes, key=lambda v: v["at"]):
        for d in v["drop_reasons"]:
            why = f' Reason: {d["reason"]}' if d["reason"] else ""
            add("Choice", d["part"], f'The part {d["name"]} was dropped by version {num[v["id"]]}.{why}',
                "GET /api/changes")

    if now:
        read = f'GET /api/changes/{now[0]["id"]}'
        try:
            shown = data.change(now[0]["id"], last_good=False)
        except sorting.SortingChanged:   # the store kept changing under the sorting: try again, never an answer from it
            raise SortingBusy(COULD_NOT) from None
        label = f'version {num[now[0]["id"]]}'
        means = {"stop": "stop", "warning": "a warning", "carry on": "carry on"}
        listed = {x["id"] for x in data.helpers()["helpers"] if x.get("listed_by")}
        for h in shown.get("helpers", []):
            heard = (f'{h["name"]} heard {label} at {_when(h["heard_at"])}.' if h["heard"]
                     else f'{h["name"]} cannot hear {label}.' if cannot_hear(h["tool"], h["id"] in listed)
                     else f'{h["name"]} has not heard {label} yet.')   # a listed helper or a program with no hooks is never "not heard"
            mean = means.get(h["answer"])
            if mean:
                why = f' ({h["why_text"]})' if h["why_text"] else ""
                heard += f" For it the change means: {mean}{why}."
            add("Agent", h["id"], heard, read)
            if h.get("said"):
                add("Agent", h["id"], f'{h["name"]} said back: {h["said"]}', read)

    for h in data.helpers()["helpers"]:
        where = f'{h["tool"]}, on {h["laptop"]}' if h.get("laptop") else str(h["tool"])
        for w in h["works"]:
            add("Work", w["id"], f'{h["name"]} ({where}) took the task {w["title"]} at {_when(w["at"])}.',
                "GET /api/helpers")

    for part, e in sorted(((handouts or {}).get("current") or {}).items()):
        name = handouts["parts"].get(part)
        if name is not None:
            add("Choice", part, handout_line(name, e, cap), "GET /api/talk")

    for m in talkrecords.messages_sent(data):
        add("Agent", m["agent"], message_line(m, cap), "GET /api/talk")

    try:
        ev = data.event()
    except (EventStateError, PageDataError):
        ev = None
    if ev and ev.get("event"):
        read = "GET /api/event"
        add("", "", f'The event is {ev["event"]["name"]}.', read)
        if ev["clock"].get("line"):
            add("", "", ev["clock"]["line"], read)
        for ln in ev["lines"]:
            said = ("answered by " + ", ".join(a["title"] for a in ln["answered_by"])
                    if ln["answered_by"] else "nothing answers it yet")
            add("ScoringLine", ln["id"], f'Scoring line {ln["name"]}, {ln["points"]} points: {said}.', read)
        for it in ev["items"]:
            said = ("shown by " + ", ".join(s["title"] for s in it["shown_by"])
                    if it["shown_by"] else "nothing in the record shows it yet")
            add("RequiredItem", it["id"], f'Required item ({said}): {it["words"]}', read)

    if switches.is_on("video", data.root):   # the newest check of the demo video (docs/talk.md)
        from .video import talkbits
        for kind, item, line in talkbits.facts_for(data.root):
            add(kind, item, line, "GET /api/video")

    # the shelf's reports, so an answer can name one and compare two (docs/talk.md); only where a turn may rest on a report (the
    # helper slip in force holds that line), else the turn would be half recorded
    for rep in shelf_reports(data) if talkrecords.rests_on_reports(data.root) else []:
        add("ResearchReport", rep["id"], report_line(rep), "GET /api/research")

    shown = list(turns)[-TALK["turns_in_facts"]:]
    # The demo test lines come after the plan's own lines and before the earlier turns. They take only the room
    # the plan's lines leave once the earlier turns' lines are kept, so they never crowd either out; when there
    # is not room for all, the `tests` line and the step lines are kept before the reasons to test again.
    room = max(TALK["facts_max"] - len(out) - len(shown), 0)
    for item, line in (demo_test_facts(ev) if ev and ev.get("event") else [])[:room]:
        add("", item, line, DEMO_READ)

    for t in shown:
        answer = " ".join(s["text"] for s in t["sentences"]) if t["answered"] else "The plan did not say."
        add("TalkTurn", t["id"], f'{t["by"]} asked at {_when(t["at"])}: "{_fit(t["asked"], 60)}" '
            f'Answer: {answer}', "GET /api/talk")
    return out[:TALK["facts_max"]]


# The kinds of fact whose `item` is the same id in every version of the plan, so a line under it can change
# or go. Left out: "Version" (its item is a version id, and the "plan now" lines move with every version),
# "Agent" (what an agent heard and said back moves with every version), "TalkTurn" (what someone said never
# changes) and the facts with no kind (the event's name and deadline have no item).
STABLE_KINDS = ("Choice", "ScoringLine", "RequiredItem", "Work")


def _common(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def changed_since(turn: dict, facts_now: list[dict]) -> list[dict]:
    """The lines an earlier answer rested on that have changed: `[{"was": old line, "now": new line}]`, `now`
    empty when the item is no longer in the record. Pure. Only the kinds in `STABLE_KINDS` are compared. An item
    can have several lines (a part's note, its handout, its drop); the line is unchanged when any line now is
    the same, else the new line is the one now that starts most like the old. When the facts were cut at
    `facts_max` an item that is missing may only be cut, so none is reported gone."""
    now: dict[tuple, list[str]] = {}
    for f in facts_now:
        if f.get("kind") in STABLE_KINDS:
            now.setdefault((f["kind"], f["item"]), []).append(f["line"])
    full = len(facts_now) >= TALK["facts_max"]
    out, seen = [], set()
    for r in (turn.get("rests_on") or []):
        if not isinstance(r, dict) or r.get("kind") not in STABLE_KINDS:
            continue
        lines = now.get((r["kind"], r.get("item")), [])
        if r.get("line") in lines or (r.get("kind"), r.get("item"), r.get("line")) in seen:
            continue
        seen.add((r.get("kind"), r.get("item"), r.get("line")))
        if lines:
            out.append({"was": r["line"], "now": max(lines, key=lambda l: _common(l, r["line"]))})
        elif not full:
            out.append({"was": r["line"], "now": ""})
    return out


def state_for(data):
    """The product state of the current version (`assistant.build_state`), or None when there is no
    current version, or the product cannot go to the assistant (`assistant.check_state`)."""
    now = _current(data.changes()["changes"])
    if not now:
        return None
    try:
        state = assistant.build_state(data, now[0]["id"])
        assistant.check_state(state)
    except SuggestionError:
        return None
    return state


# ---- the request ------------------------------------------------------------------------------

def schema_for(facts_: list[dict], state, first=None, offers=None) -> dict:
    """The answer's JSON schema: a sentence cites only fact ids that exist; `change` is the Notes
    assistant's schema for this product and is left out when there is no state. `first` says there is no
    plan at all (it is true when `state` is None unless told otherwise): the schema then holds `wants_plan`
    and `plan`, the first plan's words, in place of `wants_change` and `change`. `offers` (`{"parts": [ids],
    "laptops": [copy names]}`) adds `handout` when there is a plan: `wants`, a `part` of the plan now or "" and
    a `laptop` the plan knows or "" and the `brief` for the helper. `offers["agents"]` (a list of those agents' ids) adds `message`:
    `wants`, an `agent` from that list or "" and the `words`. Every answer that is not a first plan also holds
    `team_call` (`is`, a `class` from the team's list or "", and `ask`: `wants`, `title`, `options`, `under`) and
    `decided` (`wants`, `chose`, `why`, `rests`: fact ids)."""
    first = state is None if first is None else first
    cite = {"type": "string"}
    if facts_:
        cite["enum"] = [f["id"] for f in facts_]
    props = {"answered": {"type": "boolean"},
             "sentences": {"type": "array", "items": {
                 "type": "object", "properties": {"text": {"type": "string"},
                                                  "facts": {"type": "array", "items": cite}},
                 "required": ["text", "facts"], "additionalProperties": False}}}
    if first:
        text = {"type": "string"}
        part = {"type": "object", "properties": {"title": text, "description": text, "quote": text},
                "required": ["title", "description", "quote"], "additionalProperties": False}
        names = ("idea", "sentence", "reason", "product")
        props["wants_plan"] = {"type": "boolean"}
        props["plan"] = {"type": "object",
                         "properties": {**{n: text for n in names}, "parts": {"type": "array", "items": part}},
                         "required": [*names, "parts"], "additionalProperties": False}
    else:
        props["wants_change"] = {"type": "boolean"}
        if state is not None:
            props["change"] = assistant.schema_for(state)
    if offers is not None and not first and "parts" in offers:
        props["handout"] = {"type": "object", "properties": {
            "wants": {"type": "boolean"}, "part": {"type": "string", "enum": [*offers["parts"], ""]},
            "laptop": {"type": "string", "enum": [*offers["laptops"], ""]},
            "brief": {"type": "string"}},
            "required": ["wants", "part", "laptop", "brief"], "additionalProperties": False}
    if offers is not None and not first and "agents" in offers:
        props["message"] = {"type": "object", "properties": {
            "wants": {"type": "boolean"}, "agent": {"type": "string", "enum": [*offers["agents"], ""]},
            "words": {"type": "string"}},
            "required": ["wants", "agent", "words"], "additionalProperties": False}
    if offers is not None and not first and offers.get("video"):
        from .video import talkbits
        props["video"] = talkbits.SCHEMA
    if offers is not None and not first and offers.get("research") is not None:
        ids = [r["id"] for r in offers["research"]["reports"]]
        props["research"] = {"type": "object", "properties": {
            "kind": {"type": "string", "enum": list(RESEARCH_KINDS)}, "question": {"type": "string"},
            "follows_up": {"type": "string", "enum": [*ids, ""]},
            "reports": {"type": "array", "items": {"type": "string", "enum": ids} if ids else {"type": "string"}}},
            "required": ["kind", "question", "follows_up", "reports"], "additionalProperties": False}
    if not first:
        under = [p["id"] for p in (state or {}).get("parts", [])]
        props["team_call"] = {"type": "object", "properties": {
            "is": {"type": "boolean"}, "class": {"type": "string", "enum": [*(c["id"] for c in _calls_of(offers)), ""]},
            "ask": {"type": "object", "properties": {
                "wants": {"type": "boolean"}, "title": {"type": "string"},
                "options": {"type": "array", "items": {"type": "string"}},
                "under": {"type": "string", "enum": [*under, ""]}},
                "required": ["wants", "title", "options", "under"], "additionalProperties": False}},
            "required": ["is", "class", "ask"], "additionalProperties": False}
        props["decided"] = {"type": "object", "properties": {
            "wants": {"type": "boolean"}, "chose": {"type": "string"}, "why": {"type": "string"},
            "rests": {"type": "array", "items": cite}},
            "required": ["wants", "chose", "why", "rests"], "additionalProperties": False}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _tagless(text: str) -> str:
    return text.replace("</asked>", "</ asked>").replace("<asked>", "< asked>")


def user_message(asked: str, facts_: list[dict], state, first=None) -> str:
    """The user message from the contract's template, in one pass so words that look like a
    placeholder are left alone."""
    values = {"facts": "\n".join(f'{f["id"]}: {_tagless(f["line"])}' for f in facts_) or "(no facts)",
              "state": (assistant.state_text(state) if state is not None
                        else NO_PLAN_STATE if (state is None if first is None else first) else NO_STATE),
              "asked": _tagless(asked)}
    return re.sub(r"\{\{(facts|state|asked)\}\}", lambda m: values[m.group(1)], TALK["user_template"])


def body(asked: str, facts_: list[dict], state, first=None, offers=None) -> dict:
    """The request to Anthropic: the contract's model, prompt and limits, the facts, the product state
    (when there is one) and the question, and a schema built for these facts."""
    c = assistant.CONTRACT
    return {"model": c["model"], "max_tokens": TALK["max_tokens"], "system": system_text(_calls_of(offers), offers),
            "messages": [{"role": "user", "content": user_message(asked, facts_, state, first)}],
            "output_config": {"format": {"type": "json_schema", "schema": schema_for(facts_, state, first, offers)}}}


def ask(asked: str, facts_: list[dict], state, first=None, offers=None) -> dict:
    """The model's answer, not yet validated. Raises TalkError (one plain line) for no assistant (the person's own
    key or Claude Code here), or any failure of the call. The relay does not carry this call."""
    return _call(lambda: assistant._anthropic_answer(body(asked, facts_, state, first, offers)))


def ask_looking_back(asked: str, facts_: list[dict], state, first, offers, lookback):
    """`(answer, facts, looked)` as `ask` gives the answer, but the model may look back through `lookback`
    (`talklookback.Lookback`) first: `facts` are `facts_` with the looked-back lines added and `looked` the ids
    of those lines. With nothing to look back through, or through the person's own Claude Code (one model call,
    no tools), it is one `ask` and `looked` is empty."""
    if not lookback or assistant.source() == "claude":
        return ask(asked, facts_, state, first, offers), facts_, set()
    from . import talklookback
    return _call(lambda: talklookback.converse(asked, facts_, state, first, offers, lookback))


def _call(make):
    if not assistant.connected():
        raise TalkError(claudecheck.not_connected_words(NO_KEY))
    key = assistant._key()   # "" on the Claude Code path
    try:
        return make()
    except SuggestionError as e:
        line = str(e)
        if line == _REFUSED_BY_ASSISTANT:
            line = REFUSED
        elif line.startswith(_CUT_OFF_BY_ASSISTANT):
            line = TOO_LONG
    except Exception:  # never let a message that may hold the key out
        line = COULD_NOT
    raise TalkError(WENT_WRONG if key and key in line else _own_words(line))


# ---- the rules --------------------------------------------------------------------------------

def _bad(why: str) -> TalkError:
    return TalkError(f"All-Nighter's answer could not be used: {why}.")


def check_plan(raw, asked: str) -> dict:
    """The first plan with its quotes checked, or SuggestionError with one plain line. `idea` 1 to 80
    characters, `sentence` 1 to 200, `reason` 0 to 1000, `product` 1 to 2000, 1 to 20 parts whose `title`
    (1 to 80) is not another's (capitals do not count) and `description` 0 to 500; no control character
    but a newline. A `quote` not in the question (runs of whitespace count as one space) becomes ''."""
    caps = PLAN_CAPS
    p = assistant._keys(raw, {"idea", "sentence", "reason", "product", "parts"}, "the plan")
    out = {"idea": assistant._text(p, "idea", caps["idea"], required=True),
           "sentence": assistant._text(p, "sentence", caps["sentence"], required=True),
           "reason": assistant._text(p, "reason", caps["reason"], required=False),
           "product": assistant._text(p, "product", caps["product"], required=True)}
    parts = p["parts"]
    if not isinstance(parts, list) or not 1 <= len(parts) <= caps["parts"]:
        raise SuggestionError(f"the plan has 1 to {caps['parts']} parts")
    squashed, seen, out["parts"] = assistant._squash(asked), set(), []
    for i, raw_part in enumerate(parts, 1):
        part = assistant._keys(raw_part, {"title", "description", "quote"}, f"part {i}")
        title = assistant._text(part, "title", caps["title"], required=True, where=f"part {i} ")
        description = assistant._text(part, "description", caps["description"], required=False,
                                      where=f"part {i} ")
        quote = part["quote"]
        if not isinstance(quote, str):
            raise SuggestionError(f"the part {i} quote is missing or is not text")
        quote = "" if assistant._has_control(quote) else assistant._strip(quote)
        if title.lower() in seen:
            raise SuggestionError(f"the title {title} is used for two parts")
        seen.add(title.lower())
        out["parts"].append({"title": title, "description": description,
                             "quote": quote if quote and assistant._squash(quote) in squashed else ""})
    return out


def validate_answer(raw, facts_: list[dict], state, asked: str, first=None, offers=None, looked=()) -> dict:
    """The checked answer, or TalkError with one plain line naming the first problem.

    `{"answered": bool, "sentences": [{"text", "facts": [ids]}], "change": dict or None, "plan": dict or None,
    "offer": {"part", "laptop"} or None, "message": ..., "offers_held_back": bool, "draft_problem": str,
    "team_call": {"class", "label", "ask"} or None, "decided": {"chose", "why"} or None}`. `first` (true when `state` is None unless told otherwise) says there is no plan:
    the fields are then `wants_plan` and `plan` in place of `wants_change` and `change`, and a plan that the
    rules of `check_plan` refuse is not kept either.
    A wrong shape fails whole. `answered` false: the sentences are dropped and no change is drafted.
    `answered` true: 1 to `sentences_max` sentences of 1 to `sentence_max` characters, each citing 1 or more
    known fact ids, at most `cited_max` different facts in all. A change that the Notes assistant's rules
    refuse is not kept: the answer stands with `draft_problem` holding the plain line. With `offers` (as for
    `schema_for`) an answer may also hold `handout`; its offer is kept only when `wants` is true, `part` is a
    part of the plan now and `laptop` a copy name the plan knows or "" (taken back), else it is dropped and
    the answer stands. `offers["agents"]` likewise lets an answer hold `message`, kept (as `"message":
    {"agent", "words"}`) only when `wants` is true, `agent` is one of those ids and `words` are 1 to
    `MESSAGE_WORDS_MAX` characters with no control character but a newline. `looked` (the ids of lines looked
    back for): something said in the chat is not the team's word, so when any look-up returned a line, the
    offer and the message are both None whatever the sentences cite, and the answer stands.
    `offers_held_back` is true only then, and only when the answer asked for an offer or a message that would
    otherwise have been kept (false on every other path). A change's quotes may be found in the TalkTurn lines (looked back
    or among the last turns) the answer cites as well as in the question.
    Every answer that is not a first plan also holds `team_call` and `decided` (see `schema_for`). `team_call`
    is kept when `is` is true and `class` is on the team's list (`_team_call`), with its `ask` only when
    `offers["questions"]` is true and the title and options pass (`_ask`; `offers["idea"]` is the idea id it
    carries). `decided` is kept only by `_decided`'s rules and only when the answer drafts no change and keeps no
    offer or message; both may be kept, and an answer that says the plan does not answer may hold them."""
    first = state is None if first is None else first
    wish = "wants_plan" if first else "wants_change"
    want = {"answered", "sentences", wish} | ({"plan"} if first else {"change"} if state is not None else set())
    if not first:
        want |= {"team_call", "decided"}
    if isinstance(raw, dict) and offers is not None and not first:
        want |= {k for k, held in (("handout", "parts"), ("message", "agents")) if k in raw and held in offers}
        want |= {"video"} if "video" in raw and offers.get("video") else set()
        want |= {"research"} if "research" in raw and offers.get("research") is not None else set()
    if not isinstance(raw, dict) or set(raw) != want:
        raise _bad("it does not have the fields of an answer")
    if not isinstance(raw["answered"], bool) or not isinstance(raw[wish], bool):
        raise _bad(f"answered and {wish} must be true or false")
    if not isinstance(raw["sentences"], list):
        raise _bad("the sentences are not a list")
    call = None if first else _team_call(raw["team_call"], offers, state)
    video = {}   # with the switch `video` on: whether the answer offers a check of the team's video (docs/talk.md)
    if offers and offers.get("video") and not first:
        from .video import talkbits
        video = {"video": talkbits.checked(raw.get("video"), asked, looked) and raw["answered"]}
    research_ = {}   # with a shelf to name: what the answer asks of the research crew (docs/talk.md, "Research in Talk")
    if offers and offers.get("research") is not None and not first:
        research_ = {"research": _research(raw.get("research"), offers, looked) if raw["answered"] else None}
    if not raw["answered"]:
        return {"answered": False, "sentences": [], "change": None, "plan": None, "offer": None,
                "message": None, "offers_held_back": False, "draft_problem": "", "team_call": call,
                "decided": None if first or raw[wish] else _decided(raw["decided"], facts_, looked), **video, **research_}
    if not 1 <= len(raw["sentences"]) <= TALK["sentences_max"]:
        raise _bad(f"an answer has 1 to {TALK['sentences_max']} sentences")
    known = {f["id"] for f in facts_}
    sentences, cited = [], []
    for i, s in enumerate(raw["sentences"], 1):
        if not isinstance(s, dict) or set(s) != {"text", "facts"}:
            raise _bad(f"sentence {i} does not have the fields text and facts")
        text = s["text"]
        if not isinstance(text, str):
            raise _bad(f"sentence {i} is not text")
        if any(unicodedata.category(c) == "Cc" and c != "\n" for c in text):
            raise _bad(f"sentence {i} holds a control character")
        text = _strip(text)
        if not text:
            raise _bad(f"sentence {i} is empty")
        if len(text) > TALK["sentence_max"]:
            raise _bad(f"sentence {i} is longer than {TALK['sentence_max']} characters")
        ids = s["facts"]
        if not isinstance(ids, list) or not ids:
            raise _bad(f"sentence {i} cites no line of the plan")
        for fid in ids:
            if not isinstance(fid, str) or fid not in known:
                raise _bad(f"sentence {i} cites a line that does not exist")
        ids = list(dict.fromkeys(ids))
        cited += [fid for fid in ids if fid not in cited]
        sentences.append({"text": text, "facts": ids})
    if len(cited) > TALK["cited_max"]:   # keep the answer: only its first `cited_max` lines of the plan stay, and a sentence
        cited = cited[:TALK["cited_max"]]  # that rests on none of them is left out (the first always keeps its first line)
        sentences = [{"text": x["text"], "facts": [f for f in x["facts"] if f in cited]} for x in sentences]
        sentences = [x for x in sentences if x["facts"]]
    change, plan, problem = None, None, ""
    earlier = "\n".join(f["line"] for f in facts_ if f["kind"] == "TalkTurn" and f["id"] in cited)
    if first:
        if raw["wants_plan"]:
            try:
                plan = check_plan(raw["plan"], asked)
            except SuggestionError as e:
                problem = f"The drafted plan could not be used: {e}."
    elif raw["wants_change"]:
        if state is None:
            problem = "There is no current version of the product, so no change can be drafted."
        else:
            try:
                kept = assistant.validate(raw["change"], state, f"{asked}\n{earlier}" if earlier else asked)
                if kept["fits"]:
                    change = kept
                else:
                    problem = f"The words do not decide a change: {kept['why_not']}"
            except SuggestionError as e:
                problem = f"The drafted change could not be used: {e}."
    asked_for = _offer(raw.get("handout"), offers) is not None or _message(raw.get("message"), offers) is not None
    looked_back = bool(looked)
    offer = None if looked_back else _offer(raw.get("handout"), offers)
    message = None if looked_back else _message(raw.get("message"), offers)
    drafts = raw[wish] or change is not None or plan is not None or offer is not None or message is not None
    return {"answered": True, "sentences": sentences, "change": change, "plan": plan, "offer": offer,
            "message": message, "offers_held_back": looked_back and asked_for, "draft_problem": problem,
            "team_call": call, "decided": None if first or drafts else _decided(raw["decided"], facts_, looked), **video,
            **research_}


def _research(raw, offers, looked):
    """The answer's research field as `{"kind", "question", "follows_up", "reports"}`, or None when it asks nothing or is
    not usable. "ask" holds a question of 1 to `RESEARCH_QUESTION_MAX` characters and a `follows_up` that is one of the
    offered reports or ""; "compare" holds two or more different offered reports; "view" holds nothing more. Nothing is kept
    when any look-up returned a line: something said in the chat is not the team's word."""
    if (looked or not isinstance(raw, dict) or set(raw) != {"kind", "question", "follows_up", "reports"}
            or raw["kind"] not in RESEARCH_KINDS[1:]):
        return None
    ids = {r["id"] for r in offers["research"]["reports"]}
    follows, reports = raw["follows_up"], raw["reports"]
    if not isinstance(follows, str) or (follows and follows not in ids) or not isinstance(reports, list):
        return None
    if raw["kind"] == "ask":
        question = _plain_text(raw["question"], RESEARCH_QUESTION_MAX)
        return {"kind": "ask", "question": question, "follows_up": follows, "reports": []} if question else None
    if raw["kind"] == "compare":
        if not all(isinstance(i, str) and i in ids for i in reports) or len(set(reports)) < 2:
            return None
        return {"kind": "compare", "question": "", "follows_up": "", "reports": list(dict.fromkeys(reports))}
    return {"kind": "view", "question": "", "follows_up": follows, "reports": []}


def _plain_text(value, limit: int):
    """`value` cleaned by the one cleaner and kept only as non-empty text of at most `limit` characters, no
    control character; else None."""
    if not isinstance(value, str) or any(unicodedata.category(c) == "Cc" for c in value):
        return None
    value = _strip(value)
    return value if 1 <= len(value) <= limit else None


def _team_call(raw, offers, state):
    """The team call the answer holds, `{"class", "label", "ask"}` (`ask` None or `{"title", "options", "under",
    "idea"}`), or None unless `is` is true and `class` is on the team's list. The ask is kept only when it
    `wants`, `offers["questions"]` is true, the title is 1 to `ASK_TITLE_MAX` characters, there are
    `ASK_OPTIONS_MIN` to `ASK_OPTIONS_MAX` options of 1 to `ASK_OPTION_MAX` characters, no two the same
    (case-blind), and `under` is a part live in the product state or ""; else the call stands without it."""
    if not isinstance(raw, dict) or set(raw) != {"is", "class", "ask"} or raw["is"] is not True:
        return None
    cls = raw["class"]
    if not isinstance(cls, str) or cls not in {c["id"] for c in _calls_of(offers)}:
        return None
    return {"class": cls, "label": team_call_label(cls, _calls_of(offers)), "ask": _ask(raw["ask"], offers, state)}


def _ask(raw, offers, state):
    if (not offers or offers.get("questions") is not True or not isinstance(raw, dict)
            or set(raw) != {"wants", "title", "options", "under"} or raw["wants"] is not True):
        return None
    title = _plain_text(raw["title"], ASK_TITLE_MAX)
    options = raw["options"]
    if title is None or not isinstance(options, list) or not ASK_OPTIONS_MIN <= len(options) <= ASK_OPTIONS_MAX:
        return None
    options = [_plain_text(o, ASK_OPTION_MAX) for o in options]
    if None in options or len({o.casefold() for o in options}) != len(options):
        return None
    under = raw["under"]
    if not isinstance(under, str) or (under and under not in {p["id"] for p in (state or {}).get("parts", [])}):
        return None
    return {"title": title, "options": options, "under": under, "idea": str(offers.get("idea") or "")}


def _decided(raw, facts_, looked):
    """The line the talk box decided, `{"chose", "why"}`, or None. Kept only when `wants` is true, `chose` and
    `why` come through `decided.clean_texts`, every `rests` id is a known fact and none is a TalkTurn, and no
    look-up returned a line. (The caller drops it when the answer drafts or offers anything.)"""
    if not isinstance(raw, dict) or set(raw) != {"wants", "chose", "why", "rests"} or raw["wants"] is not True:
        return None
    if looked or not isinstance(raw["rests"], list):
        return None
    kinds = {f["id"]: f["kind"] for f in facts_}
    if any(not isinstance(i, str) or i not in kinds or kinds[i] == "TalkTurn" for i in raw["rests"]):
        return None
    if not isinstance(raw["chose"], str) or not isinstance(raw["why"], str):
        return None
    try:
        chose, why, _ = decided.clean_texts(raw["chose"], raw["why"])
    except decided.DecidedError:
        return None
    return {"chose": chose, "why": why}


def _offer(raw, offers):
    """The handout the answer offers, `{"part", "laptop", "brief"}`, or None when it offers none or a bad one.
    The brief is cleaned by `handout.clean_brief`; a taking back, or a brief that is not text, holds a bad
    character or is over `handout.BRIEF_MAX`, leaves the offer with brief "" (never cut)."""
    if (offers is None or "parts" not in offers or not isinstance(raw, dict)
            or set(raw) != {"wants", "part", "laptop", "brief"}):
        return None
    part, laptop = raw["part"], raw["laptop"]
    if raw["wants"] is not True or not isinstance(part, str) or not isinstance(laptop, str):
        return None
    if part not in offers["parts"] or (laptop and laptop not in offers["laptops"]):
        return None
    brief = ""
    if laptop:
        try:
            brief = handout.clean_brief(raw["brief"])
        except handout.HandoutError:
            brief = ""
    return {"part": part, "laptop": laptop, "brief": brief}


def _message(raw, offers):
    """The message the answer offers, `{"agent", "words"}`, or None when it offers none or a bad one."""
    if offers is None or "agents" not in offers or not isinstance(raw, dict) or set(raw) != {"wants", "agent", "words"}:
        return None
    agent, words = raw["agent"], raw["words"]
    if raw["wants"] is not True or not isinstance(agent, str) or not isinstance(words, str):
        return None
    if not agent or agent not in offers["agents"]:
        return None
    if any(unicodedata.category(c) == "Cc" and c != "\n" for c in words):
        return None
    words = _strip(words)
    if not 1 <= len(words) <= MESSAGE_WORDS_MAX:
        return None
    return {"agent": agent, "words": words}


# ---- who a turn is for, and the parts it mentions ------------------------------------------------

def audience(asker: str, everyone: bool = False, drafted: bool = False, laptop_people=(), agent_person: str = "") -> list:
    """The names a turn is for, `[]` for everyone; the program decides, never the model. An answer is for the
    asker; a drafted change or first plan (`drafted`) is for everyone; a handout offer adds the people of that
    laptop (`laptop_people`), a message offer the agent's person (`agent_person`). `everyone` is the asker's
    own widening."""
    if everyone or drafted:
        return []
    names: list[str] = []
    for n in (asker, *laptop_people, agent_person):
        if isinstance(n, str) and n and n not in names:
            names.append(n)
    return names


def mentions(texts, parts: dict) -> list:
    """The ids of the parts (`{id: title}`, the live ones) whose title appears in any of `texts`, case-blind and as
    whole words, sorted."""
    text = "\n".join(t for t in texts if isinstance(t, str))
    return sorted(pid for pid, title in parts.items() if names_word(text, title))


def names_word(text, name) -> bool:
    """True when `name` (non-empty text) appears in `text`, case-blind and as whole words (as `mentions` matches)."""
    return bool(isinstance(text, str) and isinstance(name, str) and name
                and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I))


def _named_alone(asked: str, name: str, others) -> bool:
    """True when `asked` names `name` and no other candidate of the same kind (`others`, names or ids) that is also
    named in `asked` contains `name` inside a longer name, case-blind (so "relate-2" does not pass for "relate")."""
    if not names_word(asked, name):
        return False
    return not any(isinstance(x, str) and x and len(x) > len(name) and name.lower() in x.lower() and names_word(asked, x)
                   for x in others)


def offers_asked_for(checked: dict, asked: str, ctx) -> dict:
    """`checked` with each offer dropped unless the person's own question (`asked`) names who it is for: a message
    offer stays only when `asked` names the helper (its name as shown or its id); a hand-off offer only when
    `asked` names the part by its title and, when the offer names a laptop, that laptop. A name that sits inside
    a longer name of another candidate of the same kind, which the question also names, does not count. The model
    never picks who a message is for or who takes a part. The answer's sentences and every other field stay."""
    out = dict(checked)
    parts = ctx["parts"] if ctx else {}
    agents = ctx["agents"] if ctx else {}
    laptops = ctx.get("laptops", []) if ctx else []
    o, m = checked.get("offer"), checked.get("message")
    if o is not None:
        other_parts = [t for pid, t in parts.items() if pid != o["part"]]
        if not (_named_alone(asked, parts.get(o["part"], ""), other_parts)
                and (not o["laptop"] or _named_alone(asked, o["laptop"], [n for n in laptops if n != o["laptop"]]))):
            out["offer"] = None
    if m is not None and m["agent"] in agents:
        rest = [x for aid, a in agents.items() if aid != m["agent"] for x in (a["name"], aid)]
        if not any(_named_alone(asked, n, rest) for n in (agents[m["agent"]]["name"], m["agent"])):
            out["message"] = None
    elif m is not None:
        out["message"] = None
    return out


# ---- the turn ---------------------------------------------------------------------------------

def to_turn(checked: dict, facts_: list[dict], asked: str, person: str, version: str, at: str) -> dict:
    """The turn as `talkrecords` records it: the cited facts become `rests_on` in the order first cited,
    and each sentence's `rests` are indexes into it. The fact's `read` is not part of a turn."""
    by_id = {f["id"]: f for f in facts_}
    order: list[str] = []
    for s in checked["sentences"]:
        order += [fid for fid in s["facts"] if fid not in order]
    return {"at": at, "by": person, "asked": _strip(asked), "answered": checked["answered"],
            "sentences": [{"text": s["text"], "rests": [order.index(fid) for fid in s["facts"]]}
                          for s in checked["sentences"]],
            "rests_on": [{"kind": by_id[fid]["kind"], "item": by_id[fid]["item"], "line": by_id[fid]["line"]}
                         for fid in order],
            "drafted": (checked["change"] or checked.get("plan") or {}).get("sentence", ""),
            "version": version or ""}
