"""The talk box as a chat (docs/talk.md): the two conversations, Team and You, one person reads, built from what
exists. Nothing here is asked of a model and nothing is written to the graph; `talkchatwrites.py` serves the feed
and does what a tapped reply asks.

The feed is the talk turns (an answer becomes one message for each sentence, each with the lines it rests on; an offer,
a drafted change and the team's call become messages with a button), the news ("Since you last looked", with the demo
checks), the one thing at a time, and a count of what agents decided without a person. The program decides what
comes first and who a message is for; the agent names no pick among the buttons of a question.

Where a new kind of item plugs in: `ITEM_BUILDERS` lists, in order, the functions that may make the one thing that
waits at the foot of the chat. Each is called with the `Inputs` and answers an `Item` or None; the first that answers
wins, so a new kind goes in the list at the place it should come in. `take_item` ("Who takes <part>?") is the first,
then the queue's own item (`queue_item`), then the Notes question (`notes_item`); `invite_item` (the key-id check of an invite that has asked, the switch
`invite_talk`) is the last.

A person's own messages never count as unread. Unread is kept per person and conversation in
`DIR/talk/chat/<person>.json` (`read_state`, `write_state`), beside the talk box's `DIR/talk/next/<person>.json`.

What All-Nighter did in a turn (a hand-off, a heads-up, a message to a helper, a drafted change, a call, a pin passed
on) is an action: its message carries an `act` (`talkacts.make`), and `build` folds the actions into groups
with one summary line (`talkacts.fold`) before unread is counted; a group is unread while any action in it is. Other
builds add actions by appending a function to `talkacts.SOURCES`.
"""

import hashlib
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import designtalk, handout, partreport, sorting, talkacts, talknext
from .name import DISPLAY_NAME

STATE_DIR = ("talk", "chat")
CONVERSATIONS = ("team", "you")
READ_KEPT = 600          # message ids kept as read for each conversation
TIED_KEPT = 5000          # ids kept at the one second `looked_at` names, so more than 100 lines in one second still drain
LOCAL_KEPT = 100         # replies and said lines kept in the person's file
BRIEF_MAX = 2000
WORDS_MAX = 500

# the words people see; each one is the design's own words (talk-v1's V1 drawing, the design's words.json) or Jonathan's pick,
# or a stand-in word the picks page has not settled (marked where it is used)
CHANGED_A = "Out of date: this rested on “"
CHANGED_B = "”, which now reads “"
GONE_B = "”, which is no longer in the plan."
HELD_BACK = "This answer looked back through old chat, so it offers nothing to an agent. Type what you want sent in your own words."
KEPT = "Kept on this laptop only"
ANSWERED_IN_YOU = "Answered in You: only you see this"   # stand-in words (picks page): Team's one line where a kept answer would be
NOT_SAID = ("The plan does not cover that yet. Ask me about the plan, ask for research, "
            "or describe a change to make.")   # stand-in words (picks page)
WAITING = "Reading the plan…"
NO_ANSWER = "No answer could be written."
BRIEF_LABEL = "Brief for the helper"
MESSAGE_LABEL = "Message for the helper"           # the screen has no label over its message box
CALL = "The team’s call: "
ASK_BUTTON = "Ask the team"
ASKED = "Asked the team: "
DECIDED = "Decided by "
DECIDED_TAIL = "Anyone on the team can overturn it."
WHY = "Why: "
DECIDED_PROBLEM = " choice could not be written down: "
HAND_IT = "Hand it over"
HANDED_OVER = "Handed over."
SENT_TO = "Sent to {name}."
HEARD = "It heard it at {at}."
NOT_HEARD = "It has not heard it yet."
SAID_BACK = "It said back: “{line}”"
SENT_BY = "{who} sent {name} a message: “{words}”"
GIVEN = "{who} was given a drafted {what}: “{sentence}”"
HELPER_ASKS = "{name} asks the team: “{question}”"
HELPER_ANSWER = "Answer {name}"                    # the box's placeholder
HELPER_SEND = "Send to {name}"
HELPER_ANSWERED = "{who} answered: “{words}”"
HELPER_ALSO = "{who} also answered, later: “{words}”"
PULL_LINE = "All-Nighter can work through the plan's next ready parts tonight, choosing the stop time, spending, tests and helpers itself."  # stand-in words (picks page)
PULL_BUTTON = "Pull an all-nighter"  # stand-in words (picks page)
WORDS_BASIS = "{person} asked for this in Talk."  # stand-in words (picks page): what a word command's answer rests on
NOT_YET = "Not yet"
LATER = "Later"
OPEN_DEMO = "Open the demo"
MORE_REPORTS_ID = "news:reports_more"   # "and N more reports": never a news line to keep or read, like "news:more"
REPORT_ID = "news:report:"   # the id of a part report's news line in You (switch `part_reports`): "news:report:<report id>"
OPTIONS = "Options: "
DRAFTED = "Drafted: {what}. It waits in Talk until a person confirms it."   # stand-in words (picks page)
MORE_WAIT = "{n} more thing{s} wait{es} after this one."
AND_MORE = "and {n} more"                          # the design's own words for the news's rest
UPDATE_BRIEF = "Save the brief"
EDIT_BRIEF = "Edit brief"                           # the V1 drawing's word
GO_ON = "Go on"                                    # the design's own words (2d.png)
NEXT = "Next: {subject}"
NEXT_FREE = " {names} {is_are} still free."
NEXT_AFTER = " After that, {n} more thing{s} {wait}."
SEE_LOG = "See the choice log"
NO_KEY = ("Talk needs Claude Code on this laptop. Open Terminal, run claude once and sign in. "
          "You can still read the chat.")
NO_PERSON = "Talk needs a person for this page. Start the page server with --person NAME."
EVERYONE_SEES = "Everyone sees this"   # when no person is admitted yet
ONLY_YOU = "Only you see this"

# the unbuilt part's item (the partner chat's wording; fixed, no model)
TAKE_ANSWERS = "{part} answers {n} of the {m} scoring lines ({p} of the {total} points), and no one is building it."
TAKE_QUESTION = "Who takes {part}?"
# stand-in words (picks page)
TAKE_PIN_WAITS = "{who}'s pin waits on it: {words}"
TAKE_PINS_WAIT = "{who}'s pins wait on it: {words}"   # one person's several pins: said once, the pins' words listed
OPEN_PINS = "Open the pins"   # with `tabs_seven` off
OPEN_DESIGN = "Open Design"   # with `tabs_seven` on
OPEN_PRODUCT = talknext.LIVE_OPEN_PRODUCT   # the words are marked where they are defined, in talknext.py
PIN_NOTES_MAX = 3                                  # the pins a "Who takes" note names
PINS_TEAM_MAX = 40                                 # the newest pin lines in Team
TAKE_BRIEF = "Build “{part}”. You are the only one on it."   # the brief's first words
TAKE_WHY = "Chosen in Talk: {helper} takes “{part}”"
TAKE_WHY_RE = re.compile(r"(?:Chosen in Talk|Handed by All-Nighter): (.+?) takes “.*?”(?:: .*)?\Z", re.S)   # the helper's name, from a tap's reason or the program's own
AUTO_WHY_RE = re.compile(r"Handed by All-Nighter: .+? takes “(.*?)”: (.*)\Z", re.S)   # the part's name and the reason, from the program's own hand-off
AUTO_HANDED = "Handed {part} to {helper}: {reason}"   # stand-in words (picks page)
# a free helper's room, said on its button while the switch `room` is on
ROOM_LEFT = "{left}% left"
ROOM_HAS = "has room"
ROOM_NEAR = "near its limit"
ROOM_UNKNOWN = "room unknown"
ROOM_TOOLS = {"claude-code": "claude", "codex": "codex"}   # a helper's program to the tool its laptop's reading is for
TAKE_HANDED = "Handed {part} to {helper} on {laptop}'s laptop."


@dataclass
class Item:
    """The one thing that waits: `what_happened` (a line or ""), the question's text, note and buttons, and who it
    is for (`for_people`, `[]` for everyone)."""
    id: str
    text: str
    buttons: list
    note: str = ""
    happened: str = ""
    for_people: list = field(default_factory=list)
    edit: dict | None = None
    rests_on: list = field(default_factory=list)
    subject: str = ""                # what "Next: ..." says about this item
    after: int = 0                   # how many more things wait after it


@dataclass
class Inputs:
    """What the builders read, all worked out by the caller, so the builders here only read these."""
    person: str | None
    turns: list                      # talkwrites' shown turns, oldest first, each with `changed`
    state: dict                      # `read_state`
    found: dict | None               # talknext.next_thing's answer
    news: dict | None                # talknext news answer (TalkNextWrites.news)
    take: dict | None                # `take_part`'s facts, or None
    handed: list                     # the parts handed out by a tap on "Who takes ...?"
    people: list                     # the names of the team's people
    decided: dict
    local_replies: list = field(default_factory=list)
    asks: list = field(default_factory=list)   # the agents' questions to the team (`talkrecords.helper_questions`)
    invites: list = field(default_factory=list)   # `invites.state`, filled only while the switch `invite_talk` is on and this laptop is the owner's
    rooms: list | None = None        # `PageData.rooms()`'s rows while the switch `room` is on, else None (the take item is then as it always was)
    tools: dict = field(default_factory=dict)   # helper id to its program (`claude-code`, `codex`), read with `rooms`
    research: dict | None = None     # `talkrecords.read_research` with each run's jobs: the shelf as `talkacts.research_messages` reads it
    auto: bool = False               # the switch `orchestrator_decides` (with `talk`): All-Nighter hands parts out itself, so Talk asks no "Who takes <part>?"
    pull: bool = False               # the switch `orchestrator_decides`, a project with a kit and no run going on this laptop: Team ends with the standing "Pull an all-nighter" message
    pins: list = field(default_factory=list)   # `talknext.pin_events`, filled only while the switch `pins` is on
    design_tab: bool = False         # the switch `tabs_seven`: a pin line's button says "Open Design" and goes to `#/design`; off, "Open the pins" and `#/pins`
    notes: dict | None = None        # `{"edits", "seen"}` (the Notes edits and the person's notes seen mark), filled only while `tabs_seven` and `notes_writer` are on; else None (Talk is then as it was)
    design: list = field(default_factory=list)   # `design.read`'s rounds, filled only while design options are on
    demo_versions: list = field(default_factory=list)   # the times of the current versions: each demo version gets its own "Open the demo" link


# ---- small words ---------------------------------------------------------------------------------

def who(name) -> str:
    return talknext._who(name)


def join_names(names: list) -> str:
    names = [str(n) for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def clock(at: str) -> str:
    """A UTC time as this laptop's own time of day, as the app shows every time."""
    try:
        return datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return str(at or "")


_ISO = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def plain_times(text: str) -> str:
    """The UTC times in a line of the record's own words, as this laptop's time of day (as the app shows every time)."""
    return _ISO.sub(lambda m: clock(m.group(0)), text or "")


def href_of(kind: str, item: str) -> str:
    if not item:
        return ""
    if kind == "Version":
        return f"#/change/{item}"
    if kind == "Choice":
        return f"#/product/{item}"
    if kind == "Agent":
        return f"#/helpers/{item}"
    if kind in ("ScoringLine", "RequiredItem"):
        return "#/event"
    if kind == "TalkTurn":
        return f"#/talk/{item}"
    if kind == "ResearchReport":
        return f"#/research/{item}"
    return ""


def msg(id_, from_, text, at="", by="", to="", status="ready", note="", rests_on=None, buttons=None, edit=None, act=None, link=None, change="") -> dict:
    out = {"id": id_, "from": from_, "by": by, "at": at or "", "text": text, "to": to, "status": status, "note": note,
           "rests_on": rests_on or [], "buttons": buttons or [], "edit": edit}
    if act is not None:
        out["act"] = act   # an action: `talkacts.fold` takes it into the run's group
    if link is not None:
        out["link"] = link   # `{"label", "href"}`, plus `"report": <id>` for a part report the chat opens itself: a plain link, never a button
    if change:
        out["change"] = change   # the key of the change block Talk draws under this message (`suggested/<id>`, `plan/<id>`, `question/<draft id>`)
    return out


def button(id_, label, kind="reply", href="") -> dict:
    out = {"id": id_, "label": label, "kind": kind}
    if kind == "open":
        out["href"] = href
    return out


# ---- the person's own state ----------------------------------------------------------------------

def empty_state() -> dict:
    return {"read": {c: [] for c in CONVERSATIONS}, "read_at": {c: "" for c in CONVERSATIONS}, "held": {}, "step": {}, "later": [], "replies": [], "said": [], "asked": [], "news": [], "tied": {"at": "", "ids": []}}


def _state_path(root, person: str) -> Path:
    return Path(root).joinpath(*STATE_DIR, f"{person}.json")


def read_state(root, person: str | None) -> dict:
    state = empty_state()
    if person is None:
        return state
    try:
        found = json.loads(_state_path(root, person).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if not isinstance(found, dict):
        return state
    if isinstance(found.get("read"), dict):
        for c in CONVERSATIONS:
            ids = found["read"].get(c)
            if isinstance(ids, list):
                state["read"][c] = [i for i in ids if isinstance(i, str)][-READ_KEPT:]
    if isinstance(found.get("read_at"), dict):
        for c in CONVERSATIONS:
            at = found["read_at"].get(c)
            if isinstance(at, str):
                state["read_at"][c] = at
    if isinstance(found.get("held"), dict):
        state["held"] = {k: v for k, v in found["held"].items() if isinstance(k, str) and isinstance(v, str)}
    if isinstance(found.get("step"), dict):
        state["step"] = {k: v for k, v in list(found["step"].items())[-LOCAL_KEPT:]
                         if isinstance(k, str) and v in ("wait", "on")}
    for name in ("later", "asked"):
        if isinstance(found.get(name), list):
            state[name] = [i for i in found[name] if isinstance(i, str)][-LOCAL_KEPT:]
    tied = found.get("tied")
    if isinstance(tied, dict) and isinstance(tied.get("at"), str) and isinstance(tied.get("ids"), list):
        state["tied"] = {"at": tied["at"], "ids": [i for i in tied["ids"] if isinstance(i, str)][-TIED_KEPT:]}
    for name, clean in (("replies", _clean_reply), ("said", _clean_said), ("news", _clean_news)):
        if isinstance(found.get(name), list):
            state[name] = [c for c in map(clean, found[name]) if c is not None][-LOCAL_KEPT:]
    return state


def _strs(found: dict, *names) -> dict | None:
    """The named fields as text, or None when one is missing or is not text: such an entry is dropped when the file is
    read, so one bad entry never stops the person's chat and the next write heals the file."""
    if not isinstance(found, dict) or not all(isinstance(found.get(n), str) for n in names):
        return None
    return {n: found[n] for n in names}


def _clean_buttons(found, *names) -> list:
    return [{**{n: b[n] for n in names}, **({"href": b["href"]} if isinstance(b.get("href"), str) else {})}
            for b in (found if isinstance(found, list) else []) if _strs(b, *names) is not None]


def _clean_reply(r) -> dict | None:
    out = _strs(r, "id", "at", "text")
    if out is None:
        return None
    out["conv"] = r["conv"] if r.get("conv") in CONVERSATIONS else ""
    out["before"] = [{**{n: b.get(n) if isinstance(b.get(n), str) else "" for n in ("note", "to")}, **_strs(b, "id", "text")}
                     for b in (r.get("before") if isinstance(r.get("before"), list) else []) if _strs(b, "id", "text") is not None]
    out["after"] = [a for a in (r.get("after") if isinstance(r.get("after"), list) else []) if isinstance(a, str)]
    return out


def _clean_said(s) -> dict | None:
    out = _strs(s, "id", "at", "text")
    if out is None or s.get("conv") not in CONVERSATIONS:
        return None
    buttons = _clean_buttons(s.get("buttons"), "id", "label", "href")
    change = s["change"] if isinstance(s.get("change"), str) else ""
    if not change:   # a message saved before the change block: its "Open in New change" button (href `#/new/<key>`) is the block now
        old = next((b for b in buttons if b["label"] == "Open in New change" and re.match(r"#/(?:talk/change|new)/.", b.get("href") or "")), None)
        if old is not None:
            change = re.sub(r"^#/(?:talk/change|new)/", "", old["href"])
            buttons = [b for b in buttons if b is not old]
    out.update(conv=s["conv"], note=s["note"] if isinstance(s.get("note"), str) else "", buttons=buttons, change=change)
    return out


def _clean_news(n) -> dict | None:
    out = _strs(n, "id", "at", "text")
    if out is None:
        return None
    out.update(note=n["note"] if isinstance(n.get("note"), str) else "", buttons=_clean_buttons(n.get("buttons"), "id", "label", "kind"))
    if _strs(n.get("link"), "label", "href") is not None:
        out["link"] = {**_strs(n["link"], "label", "href"), **({"report": n["link"]["report"]} if isinstance(n["link"].get("report"), str) else {})}
    return out


def write_state(root, person: str, state: dict) -> None:
    folder = Path(root).joinpath(*STATE_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{person}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, _state_path(root, person))
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


# ---- which conversation --------------------------------------------------------------------------

def conversation_of(for_people: list, person: str | None) -> str | None:
    """`team` for everyone or for more than one person, `you` for this person alone, None for another person alone."""
    if not for_people:
        return "team"
    if len(for_people) > 1:
        return "team"
    return "you" if for_people[0] == person else None


def to_label(for_people: list) -> str:
    return "To " + join_names([who(n) for n in for_people]) if for_people else ""


# ---- the turns -----------------------------------------------------------------------------------

def _rests(t: dict, indexes) -> list:
    out = []
    for i in indexes:
        if isinstance(i, int) and 0 <= i < len(t.get("rests_on") or []):
            r = t["rests_on"][i]
            out.append({"label": r.get("line") or "", "href": href_of(r.get("kind") or "", r.get("item") or "")})
    return out


def _join_note(m: dict, text: str) -> None:
    m["note"] = (m["note"] + " " + text).strip() if m["note"] else text


def _quiet(t: dict, asked: str) -> bool:
    """Whether an unanswered turn gets no NOT_SAID line: it did something else the chat shows (a kept view, researchers sent,
    reports compared), or it is a plain statement of more than three words that asks nothing. A greeting still gets the line,
    which says what Talk can do."""
    r = t.get("research")
    q = t.get("quote")
    if (isinstance(r, dict) and r.get("kind")) or (isinstance(q, dict) and q.get("words")):
        return True
    return bool(asked) and "?" not in asked and len(asked.split()) > 3


def turn_messages(t: dict, person: str | None) -> list:
    """The messages of one talk turn, oldest first. `person` is the one who reads."""
    tid, at, by = t["id"], t.get("at") or "", t.get("by") or ""
    kind = t.get("kind") or "asked"
    to = to_label(t.get("for") or [])
    out = []
    asked = t.get("asked") or ""
    if asked and kind in ("asked", "reply"):
        out.append(msg(f"{tid}:asked", "me" if by == person else "person", asked, at, by=by, to=to))
        q = t.get("quote")
        if isinstance(q, dict) and q.get("text"):
            out[-1]["quote"] = {"text": q["text"], "by": q.get("by") or ""}   # the report passage the person quoted, shown above their words
    if kind == "reply":
        return out
    status = t.get("status") or "ready"
    if status == "writing":
        out.append(msg(f"{tid}:wait", "agent", WAITING, at, status="waiting"))
        return out
    if status == "failed":
        out.append(msg(f"{tid}:fail", "agent", t.get("reason") or NO_ANSWER, at, status="failed"))
        return out
    first = len(out)
    if t.get("answered"):
        for i, s in enumerate(t.get("sentences") or []):
            out.append(msg(f"{tid}:s{i}", "agent", s["text"], at, rests_on=_rests(t, s.get("rests") or []),
                           act=talkacts.warned(s["text"]) if kind == "says" and talkacts.SAYS.match(s["text"]) else None))   # only the heads-up when two parts touch is an action; the run's own start line is All-Nighter speaking
    elif _quiet(t, asked):
        pass   # a plain statement, or a turn that kept a view or sent researchers: no "not covered" line under it
    else:
        out.append(msg(f"{tid}:s0", "agent", NOT_SAID, at))
    last = out[-1] if len(out) > first else None
    if last is not None:
        for c in t.get("changed") or []:
            if isinstance(c, dict) and isinstance(c.get("was"), str):
                now = c.get("now") if isinstance(c.get("now"), str) else ""
                _join_note(last, CHANGED_A + c["was"] + (CHANGED_B + now + "”." if now else GONE_B))
        if t.get("offers_held_back") is True:
            _join_note(last, HELD_BACK)
        if t.get("shared") is False and t.get("status") == "ready":
            _join_note(last, KEPT + (": " + t["shared_reason"] if t.get("shared_reason") else "."))
        if isinstance(t.get("research_problem"), str) and t["research_problem"]:
            _join_note(last, t["research_problem"])
    out += _drafted(t, person) + _handout(t, person) + _message(t, person) + _whose(t, person) + _research(t, person)
    return out


KEPT_VIEW = "Kept as {who}’s view"   # the final mock's words
READ_REPORTS = "Read {both} reports; no new research needed"   # the final mock's words, "both" for two
WRITE_UP = "Write this up as a report on the shelf"   # the final mock's words
WRITE_UP_TEXT = "I can write this comparison up for the shelf."   # stand-in words (picks page)


def _research(t: dict, person) -> list:
    """What a turn did with the shelf besides sending researchers (those come from `talkacts.research_messages`): a judgment of
    a quoted passage kept as the person's view, and a comparison answered from the reports read, with the offer to write it up."""
    out, at = [], t.get("at")
    q, r = t.get("quote"), t.get("research")
    if isinstance(q, dict) and q.get("words") and not (isinstance(r, dict) and r.get("kind") == "ask"):
        name = who(q.get("by") or t.get("by"))
        line = KEPT_VIEW.format(who=name)
        out.append(msg(f"{t['id']}:view", "agent", line, at,
                       act=talkacts.make("kept", line, [name], detail="“" + str(q["words"]) + "”", phrase=line)))
    if isinstance(r, dict) and r.get("kind") == "compare":
        n = len(r.get("reports") or [])
        line = READ_REPORTS.format(both="both" if n == 2 else f"all {n}")
        out.append(msg(f"{t['id']}:read", "agent", line, at, act=talkacts.make("read", line, phrase=line)))
        if t.get("mine") and not t.get("writeup"):
            out.append(msg(f"{t['id']}:compare", "agent", WRITE_UP_TEXT, at, buttons=[button("writeup", WRITE_UP)]))
    return out


def _drafted(t: dict, person) -> list:
    if not t.get("drafted"):
        return []
    draft = t.get("draft")
    first = draft["first"] if isinstance(draft, dict) and isinstance(draft.get("first"), bool) else not t.get("version")
    what = "first plan" if first else "change"
    if isinstance(draft, dict) and draft.get("id") and t.get("mine"):
        key = f"{'plan' if first else 'suggested'}/{draft['id']}"
        return [msg(f"{t['id']}:draft", "agent", f"Drafted {what}: {t['drafted']}", t.get("at"),
                    note="Nothing changes until someone confirms it.", change=key)]
    text = GIVEN.format(who=who(t.get("by")), what=what, sentence=t["drafted"])
    return [msg(f"{t['id']}:draft", "agent", text, t.get("at"), act=talkacts.make("drafted", text))]


def _handout(t: dict, person) -> list:
    if not t.get("mine"):
        return []
    o, h = t.get("offer"), t.get("handout")
    if isinstance(h, dict) and h.get("id"):
        line = o.get("line") if isinstance(o, dict) else ""
        title = (re.match(r"Hand “(.*)” to ", line or "") or [None, h.get("part") or ""])[1]   # the offer's own words name the part
        laptop = h.get("laptop") or ""
        # stand-in words (picks page)
        act = talkacts.make("handout", f"Handed {title} to {laptop}'s laptop" if laptop else f"Took {title} back from every laptop",
                            [title, f"{laptop}'s laptop"], brief=h.get("brief") or "", reassign=f"Give {title} to " if title else "")
        return [msg(f"{t['id']}:handout", "agent", (HANDED_OVER + (" " + line if line else "")), t.get("at"),
                    note=(BRIEF_LABEL + ": " + h["brief"]) if h.get("brief") else "", act=act)]
    if not isinstance(o, dict) or not o.get("line"):
        return []
    edit = ({"label": BRIEF_LABEL, "text": str(o.get("brief") or ""), "max": BRIEF_MAX} if o.get("laptop") else None)
    return [msg(f"{t['id']}:handout", "agent", o["line"], t.get("at"), buttons=[button("hand", HAND_IT)], edit=edit,
                note=(BRIEF_LABEL + ": " + edit["text"]) if edit and edit["text"] else "")]   # no box in the chat: the draft is said in words


def _message(t: dict, person) -> list:
    m = t.get("message")
    at = t.get("at")
    if isinstance(m, dict) and m.get("id"):
        name = m.get("name") or m.get("agent") or ""
        if m.get("by") == person:
            text = SENT_TO.format(name=name) + " " + str(m.get("words") or "")
        else:
            text = SENT_BY.format(who=who(m.get("by")), name=name, words=m.get("words") or "")
        notes = [HEARD.format(at=clock(m["heard_at"])) if m.get("heard_at") else NOT_HEARD]
        if m.get("said_back") and m["said_back"].get("line"):
            notes.append(SAID_BACK.format(line=m["said_back"]["line"]))
        # stand-in words (picks page)
        line = f"Sent {name} a message" if m.get("by") == person else f"{who(m.get('by'))} sent {name} a message"
        act = talkacts.make("message", line, [name], detail=" ".join(notes), brief=str(m.get("words") or ""))
        return [msg(f"{t['id']}:message", "agent", text, at, note=" ".join(notes), act=act)]
    o = t.get("message_offer")
    if not t.get("mine") or not isinstance(o, dict) or not o.get("agent"):
        return []
    return [msg(f"{t['id']}:message", "agent", f"{o.get('name') or o['agent']}: {o.get('words') or ''}", at,
                buttons=[button("send", f"Send to {o.get('name') or o['agent']}")],
                edit={"label": MESSAGE_LABEL, "text": str(o.get("words") or ""), "max": WORDS_MAX})]


def _whose(t: dict, person) -> list:
    out, at = [], t.get("at")
    c, d = t.get("team_call"), t.get("decided")
    if isinstance(c, dict):
        label = c.get("label") or c.get("class") or ""
        a = c.get("ask")
        if isinstance(a, dict) and a.get("title"):
            opts = [str(o) for o in a.get("options") or []]
            note = CALL + label + "." + (" " + OPTIONS + ", ".join(opts) + "." if opts else "")
            out.append(msg(f"{t['id']}:ask", "agent", str(a["title"]), at, note=note,
                           buttons=[button("ask", ASK_BUTTON)] if t.get("mine") else []))
        else:
            out.append(msg(f"{t['id']}:call", "agent", CALL + label + ".", at))
    if isinstance(d, dict):
        out.append(msg(f"{t['id']}:decided", "agent", f"{DECIDED}{DISPLAY_NAME}: {d.get('chose')}.", at,
                       note=((WHY + str(d["why"]) + " ") if d.get("why") else "") + DECIDED_TAIL,
                       act=talkacts.make("decided", f"{DECIDED}{DISPLAY_NAME}: {d.get('chose')}.",
                                         detail=((WHY + str(d["why"]) + " ") if d.get("why") else "") + DECIDED_TAIL)))
    if isinstance(t.get("decided_problem"), str) and t["decided_problem"]:
        out.append(msg(f"{t['id']}:decidedwhy", "agent", f"{DISPLAY_NAME}’s{DECIDED_PROBLEM}{t['decided_problem']}", at))
    return out


# ---- the unbuilt part: "Who takes <part>?" ---------------------------------------------------------

def current_tasks(helpers: list, live: set) -> dict:
    """`{helper id: {"work", "parts", "live"}}` for each helper (never the talk box's or the crew's): the helper's
    current task is its latest claim (the newest `at`, then the id), `parts` the parts it serves and `live` whether
    any of them is in the current version. A helper with no claim is not in the answer."""
    out = {}
    for h in helpers:
        if h.get("tool") in sorting.NON_HELPER_TOOLS:
            continue
        works = [w for w in h.get("works") or [] if w.get("id")]
        if not works:
            continue
        w = max(works, key=lambda w: (w.get("at") or "", w["id"]))
        parts = [c["id"] for c in w.get("choices") or []]
        out[h["id"]] = {"work": w["id"], "parts": parts, "live": any(p in live for p in parts)}
    return out


def unclaimed_laptops(helpers: list, handouts: dict, live: set | None = None) -> set:
    """The laptops that hold a hand-off no helper on that laptop has claimed yet: a Handout in force that names the
    laptop, for a part still in the current version (`live`, when given: a cut part holds nobody back), and no
    helper of that laptop with a claim, made at or after the hand-off, that serves the part."""
    out = set()
    for part, h in (handouts or {}).items():
        laptop = h.get("laptop")
        if not laptop or (live is not None and part not in live):
            continue
        claimed = any(
            x.get("laptop") == laptop and x.get("tool") not in sorting.NON_HELPER_TOOLS
            and any(part in [c["id"] for c in w.get("choices") or []] and (w.get("at") or "") >= (h.get("at") or "")
                    for w in x.get("works") or [])
            for x in helpers)
        if not claimed:
            out.add(laptop)
    return out


def free_helpers(helpers: list, live: set, handouts: dict | None = None) -> list:
    """The helpers that are free, in the record's own order, each `{"id", "name", "laptop", "cut"}`: one with no
    claim, or whose latest claim serves parts that are none of them in the current version (`cut` true). A claim
    that serves no part at all is still a task, so its helper is not free.

    Free keeps that one meaning. Separately, when the program OFFERS helpers for "Who takes <part>?", it leaves out
    any helper whose laptop holds a hand-off that no helper on that laptop has claimed yet (`unclaimed_laptops`):
    that laptop has been given work and its helper has not started it, so it is not offered a second part. This
    rule is applied only where `handouts` is given."""
    tasks = current_tasks(helpers, live)
    waiting = unclaimed_laptops(helpers, handouts or {}, live)
    out = []
    for h in helpers:
        if h.get("tool") in sorting.NON_HELPER_TOOLS or (h.get("laptop") or "") in waiting:
            continue
        t = tasks.get(h["id"])
        if t is None or (t["parts"] and not t["live"]):
            out.append({"id": h["id"], "name": h.get("name") or h["id"], "laptop": h.get("laptop") or "", "cut": t is not None})
    return out


def held_holds(stored: str | None, part: str, free_ids: set, versions: list) -> bool:
    """Whether a "Not yet" kept as `stored` (a card's sig) still hides this part: the same part and version, and no free
    helper that was not free then. A helper that has since been handed work leaves the set and does not bring the
    card back; one that newly becomes free does."""
    bits = (stored or "").split("|")
    return (len(bits) == 3 and bits[0] == part and bits[2] == ",".join(sorted(versions))
            and free_ids <= {i for i in bits[1].split(",") if i})


def _best_part(helpers: list, event: dict, handouts: dict, versions: list, held: dict, pinned: dict | None = None) -> dict | None:
    """The one part `take_part` offers next, given who holds which part: the unbuilt part that answers the most
    points, with the facts of its card. A part the person said "Not yet" to (its `take:<part>` in `held`, with the
    sig it was held under, see `held_holds`) is passed over, so the next part comes in its place."""
    pinned = pinned or {}
    parts = list(event.get("parts") or []) or [{"id": i, "title": v["title"]} for i, v in sorted(pinned.items())]   # no plan to read: the pinned parts are the live ones
    live = {p["id"] for p in parts}
    free = free_helpers(helpers, live, handouts)
    if not free:
        return None
    served = {p for t in current_tasks(helpers, live).values() for p in t["parts"]}
    lines = event.get("lines") or []
    sig_of = lambda pid: "|".join([pid, ",".join(sorted(f["id"] for f in free)), ",".join(sorted(versions))])
    best = None
    for p in parts:
        if p["id"] in served or (handouts.get(p["id"]) or {}).get("laptop") or held_holds(held.get("take:" + p["id"]), p["id"], {f["id"] for f in free}, versions):
            continue
        answered = [ln for ln in lines if any(a["id"] == p["id"] for a in ln.get("answered_by") or [])]
        waiting = (pinned.get(p["id"]) or {}).get("pins") or []   # open pins no helper serves: the part is offered even when it answers no line
        if not answered and not waiting:
            continue
        points = sum(ln["points"] for ln in answered if isinstance(ln.get("points"), int))
        if best is None or (points, bool(waiting)) > (best["p"], bool(best["pins"])):
            best = {"part": p, "n": len(answered), "p": points, "free": free, "sig": sig_of(p["id"]), "pins": waiting}
    return best


def take_part(helpers: list, event: dict | None, handouts: dict, versions: list, held: dict | None = None, pinned: dict | None = None) -> dict | None:
    """The part no one builds that answers the most points of the event's scoring lines, with what the item says,
    or None. Unbuilt: live in the current version, no helper's current task serves it, and no laptop was handed it.
    Most points: the sum of the points of the lines it answers; a tie goes to the part that comes first in the plan's
    own order of parts (`event["parts"]`, by id). A part that answers no scoring line is never chosen, and nothing
    appears with no free helper. `held` is the person's `take:<part>` "Not yet" taps (`read_state`'s `held`).

    `pinned` is `talknext.unowned_pins`' answer (with the switch `pins` on): a part with an open pin no helper serves is
    offered even when it answers no scoring line, and its facts carry those pins (`pins`). Without it nothing changes.

    `others` is how many more "Who takes ...?" cards follow this one when it is tapped: the same choice, run again
    with this part handed to a free helper's laptop (which holds back every helper on that laptop), until nothing
    is offered. So the count is made by the code that decides what comes next, never estimated beside it."""
    event = event if event and event.get("event") else {}
    lines = event.get("lines") or []
    if not lines and not pinned:
        return None
    held = held or {}
    best = _best_part(helpers, event, handouts, versions, held, pinned)
    if best is None:
        return None
    best["total"] = sum(ln["points"] for ln in lines if isinstance(ln.get("points"), int))
    best["m"] = len(lines)
    sim, cur, others = dict(handouts), best, 0
    while True:
        pick = next((f for f in cur["free"] if f["laptop"]), None)
        if pick is None:
            break
        sim[cur["part"]["id"]] = {"laptop": pick["laptop"], "at": "9999"}   # handed, and no claim yet
        cur = _best_part(helpers, event, sim, versions, held, pinned)
        if cur is None:
            break
        others += 1
    best["others"] = others
    return best


def free_sentence(free: list) -> str:
    cut = [f["name"] for f in free if f["cut"]]
    none = [f["name"] for f in free if not f["cut"]]
    out = []
    if cut:
        out.append(f"{join_names(cut)} {'is' if len(cut) == 1 else 'are'} free, since "
                   f"{'its part was' if len(cut) == 1 else 'their parts were'} dropped.")
    if none:
        out.append(f"{join_names(none)} {'is' if len(none) == 1 else 'are'} free.")
    return " ".join(out)


def room_of(f: dict, rooms: list, tools: dict) -> dict:
    """The reading for one free helper: its laptop's newest `Room` for the helper's own tool, as `{"room", "left"}`
    (`unknown` and no `left` when the laptop has none for that tool or the helper's program has no reading)."""
    tool = ROOM_TOOLS.get(tools.get(f["id"]))
    row = next((r for r in rooms if r["copy"] == f["laptop"] and r["tool"] == tool), None)
    if row is None or row["reading"] not in ("room", "near", "unknown"):
        return {"room": "unknown", "left": None}
    return {"room": row["reading"], "left": row["left"] if isinstance(row["left"], int) else None}


def room_words(r: dict) -> str:
    if r["room"] == "near":
        return ROOM_NEAR
    if r["room"] == "unknown":
        return ROOM_UNKNOWN
    return ROOM_LEFT.format(left=r["left"]) if r["left"] is not None else ROOM_HAS


def room_order(free: list, rooms: list, tools: dict) -> list:
    """The free helpers as `(helper, reading)`, in `handout.assign`'s rank order for a laptop (room first, the larger
    `left` first, then unknown, then near last); the record's own order breaks a tie. Nobody is left out."""
    ranked = [(f, room_of(f, rooms, tools)) for f in free]
    return sorted(ranked, key=lambda x: handout.rank_key(x[1]))


def take_item(inp: Inputs) -> Item | None:
    take = inp.take
    if not take or inp.auto:
        return None
    title = take["part"]["title"] or take["part"]["id"]
    more = 0
    if inp.found:
        more = inp.found["more"] + (1 if inp.found["item"] else 0)
    more += take.get("others", 0)
    note = MORE_WAIT.format(n=more, s="" if more == 1 else "s", es="s" if more == 1 else "") if more else ""
    by_who: dict[str, list] = {}
    for p in (take.get("pins") or [])[:PIN_NOTES_MAX]:
        by_who.setdefault(who(p["by"]) or "Someone", []).append(talknext._fit(p["words"], talknext.QUOTE_MAX))
    waits = " ".join(with_stop((TAKE_PIN_WAITS if len(w) == 1 else TAKE_PINS_WAIT).format(who=name, words="; ".join(w)))
                     for name, w in by_who.items())
    note = " ".join(x for x in (waits, note) if x)
    free = take["free"]
    if inp.rooms is None:
        buttons = [button("helper:" + f["id"], f["name"]) for f in free]
    else:   # the switch `room`: the ranked order, each helper's reading in the note (a button's label is what is recorded as the person's reply)
        ranked = room_order(free, inp.rooms, inp.tools)
        free = [f for f, _ in ranked]
        buttons = [button("helper:" + f["id"], f["name"]) for f in free]
        note = " ".join(x for x in (note, "; ".join(f"{f['name']}: {room_words(r)}" for f, r in ranked) + ".") if x)
    buttons.append(button("notyet", NOT_YET))
    names = [f["name"] for f in free]
    subject = (f"Who takes {title}?" + NEXT_FREE.format(names=join_names(names), is_are="is" if len(names) == 1 else "are")).strip()
    # no brief box before the tap: the brief shows once, in the agent's "Handed ..." message
    return Item(id="take:" + take["part"]["id"], text=free_sentence(free) + " " + TAKE_QUESTION.format(part=title),
                buttons=buttons, note=note, happened=TAKE_ANSWERS.format(part=title, n=take["n"], m=take["m"], p=take["p"], total=take["total"]) if take["n"] else "",
                subject=subject, after=more)


def with_stop(text: str) -> str:
    """The words with a full stop after them, unless they already end in one, or in "?" or "!"."""
    return text if text and text[-1] in ".?!" else text + "."


SHARE_NOTE = "Share with the team"   # stand-in words (picks page)
KEEP_NOTE = "Keep it here"   # stand-in words (picks page)


def queue_item(inp: Inputs) -> Item | None:
    found = inp.found
    if not found or not found["item"]:
        return None
    item = found["item"]
    if item.get("kind") == "judgment":   # a scoring line is answered on the Event screen, never in Talk
        return None
    q = item.get("question")
    buttons = []
    if item.get("kind") == "local-note" and item.get("note"):   # a note kept on this laptop: shared or kept here, in Talk
        buttons += [button("share", SHARE_NOTE), button("keep", KEEP_NOTE)]
    elif q and q.get("options"):
        buttons += [button("opt:" + o["id"], o["title"]) for o in q["options"]]
    elif isinstance(item.get("opens"), str) and item["opens"].startswith("#/"):
        buttons.append(button("open", "Open", "open", item["opens"]))
    if item.get("kind") != "local-note" or not item.get("note"):
        buttons.append(button("notyet", NOT_YET))
    more = found["more"]
    why = str(item.get("why") or "")
    tail = MORE_WAIT.format(n=more, s="" if more == 1 else "s", es="s" if more == 1 else "") if more else ""
    note = " ".join(x for x in ((with_stop(why) if why else ""), tail) if x)
    return Item(id="next:" + item["key"], text=CALL + str(item.get("title") or ""), buttons=buttons, note=note,
                happened=plain_times(found.get("happened") or ""), for_people=found.get("for") or [],
                subject=with_stop(str(item.get("title") or "")), after=more)


# ---- the notes, said in Talk (the switches `tabs_seven` and `notes_writer`; docs/talk.md) ----------------
# stand-in words (picks page)
NOTES_CHANGED = "The notes changed: {parts}."
NOTES_ADDED = "added “{line}” under {section}"
NOTES_GONE = "gone “{line}” under {section}"
NOTES_SECTIONS = {"who": "Who it is for", "undecided": "Not decided yet"}
NOTES_ASK = "Not decided yet: {question}"
NOTES_WAITING = "Waiting for you."
NOTES_TALK = "Talk about it"
NOTES_NEWS_MAX = 5                                 # the newest edits one look says
NOTES_NEWS = "news:notes-"                         # the id every notes news line starts with
NOTES_LINE_MAX = 120


def notes_id(question: str) -> str:
    """One undecided question's own id, from its words, so a hidden one stays hidden and a new one can show."""
    return "notes:" + hashlib.sha1(question.encode("utf-8")).hexdigest()[:12]


def notes_unseen(edits: list, seen: dict | None) -> list:
    """The edits newer than the person's seen mark, oldest first (as `noteswrites.compose` reads the mark: none or one
    that is not in the list is the newest edit alone)."""
    ids = [e["id"] for e in edits]
    if seen is not None and seen.get("edit") == "":
        return edits
    if seen is not None and seen.get("edit") in ids:
        return edits[ids.index(seen["edit"]) + 1:]
    return edits[-1:]


def notes_line(edit: dict, before: dict) -> str:
    """What one edit changed in the two sections against the edit (or the empty notes) before it; "" when neither changed."""
    parts = []
    for name, section in NOTES_SECTIONS.items():
        for line in edit[name]:
            if line not in before[name]:
                parts.append(NOTES_ADDED.format(line=talknext._fit(line, NOTES_LINE_MAX), section=section))
        for line in before[name]:
            if line not in edit[name]:
                parts.append(NOTES_GONE.format(line=talknext._fit(line, NOTES_LINE_MAX), section=section))
    return NOTES_CHANGED.format(parts="; ".join(parts)) if parts else ""


def notes_news(notes: dict | None) -> list:
    """One news line for each unseen edit that changed "Who it is for" or "Not decided yet", by the edit's own time, oldest first."""
    if not notes or not notes.get("edits"):
        return []
    edits = notes["edits"]
    before = {e["id"]: (edits[i - 1] if i else {"who": [], "undecided": []}) for i, e in enumerate(edits)}
    out = []
    for e in notes_unseen(edits, notes.get("seen")):
        line = notes_line(e, before[e["id"]])
        if line:
            out.append(msg(NOTES_NEWS + e["id"], "agent", line, e["at"]))
    return out[-NOTES_NEWS_MAX:]


def notes_item(inp: Inputs) -> Item | None:
    """One question the notes say is not decided yet, as a waiting card; the first one the person has not set aside."""
    edits = (inp.notes or {}).get("edits") or []
    if not edits:
        return None
    waiting = [q for q in edits[-1]["undecided"] if not inp.state["held"].get(notes_id(q))]
    if not waiting:
        return None
    q = waiting[0]
    fill = {"id": "talk", "label": NOTES_TALK, "kind": "fill", "text": q}   # the screen puts the words in Talk's box; no reply is sent
    return Item(id=notes_id(q), text=NOTES_ASK.format(question=q), buttons=[fill, button("notyet", NOT_YET)], note=NOTES_WAITING,
                subject=with_stop(q), after=len(waiting) - 1, for_people=[inp.person] if inp.person else [])   # the question is for the person who has it, so it sits in You and "Not yet" is theirs alone


def invite_item(inp: Inputs) -> Item | None:
    """The key-id check of an invite that has asked (the switch `invite_talk`); `invitetalk.py` makes it."""
    from . import invitetalk   # inside the function: invitetalk reads this module's types
    return invitetalk.item(inp)


ITEM_BUILDERS = (take_item, queue_item, invite_item, notes_item)


def the_item(inp: Inputs) -> Item | None:
    for build in ITEM_BUILDERS:
        found = build(inp)
        if found is not None:
            return found
    return None


# ---- answering by typing (docs/talk.md) -------------------------------------------------------------
# A chat has one place to type. Every message that asks for a choice ends by saying the words that answer it, and a typed
# message that matches those words does what the tap on the button did (`TalkChatWrites.typed_reply`).

REPLY_WITH = "Reply with {words}."   # stand-in words (picks page)
REPLY_TALK = "Type your own words to talk about it, or reply with {words}."   # stand-in words (picks page)
REPLY_EDIT = "Reply with {first}, or {key}: and your own words."   # stand-in words (picks page)
REPLY_EDIT_ONLY = "Reply with {key}: and your own words."   # stand-in words (picks page)
EDIT_KEYS = ((":handout", "brief"), (":message", "message"), (":helperq", "answer"))   # the end of a message's id, the word before the colon that carries the new words
# the plain forms of the answers that have no label of their own to type; each is a whole typed message (case and punctuation ignored)
# only the words a question names dismiss it: a "no" is a person pushing back, never a way to hide the question
PLAIN = {"notyet": ("not yet", "later"),
         "later": ("later", "not yet"),
         "go": ("go on",)}
REPLY_PICK = "Reply with pick and a number."   # stand-in words (picks page)
PICK_TYPED = re.compile(r"(?:pick )?(?:version |number |option |no |n |#)?(\d{1,3})")


def words_of(text) -> str:
    """The words of a typed message with case and punctuation ignored, in single spaces."""
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").lower()).split())


def join_or(words: list) -> str:
    return words[0] if len(words) == 1 else (" or ".join(words) if len(words) == 2 else ", ".join(words[:-1]) + ", or " + words[-1])


def edit_key(mid: str) -> str:
    """The word that carries new words for a message with a draft the person can change ("" for one with none)."""
    if mid.startswith("handed:"):
        return "brief"
    return next((k for tail, k in EDIT_KEYS if mid.endswith(tail)), "")


def numbered(m: dict) -> bool:
    """A queue question lists its options by number."""
    return m["id"].startswith("next:") and m["id"].endswith(":q") and any(b["id"].startswith("opt:") for b in m["buttons"] if b["kind"] == "reply")


def reply_hint(m: dict) -> str:
    """The one short sentence that says what to type to answer a message ("" for a message with no reply to make)."""
    replies = [b for b in m["buttons"] if b["kind"] == "reply"]
    if not replies:
        return ""
    if any(b["kind"] == "fill" for b in m["buttons"]):   # the Notes question: Talk about it is typing, and the one answer is "not yet"
        return REPLY_TALK.format(words=join_or([b["label"].lower() for b in replies]))
    key = edit_key(m["id"]) if m.get("edit") is not None else ""
    if key and m["id"].endswith(":helperq"):
        return REPLY_EDIT_ONLY.format(key=key)
    if key and m["id"].startswith("handed:"):
        return REPLY_EDIT_ONLY.format(key=key)
    if key:
        return REPLY_EDIT.format(first=replies[0]["label"].lower(), key=key)
    if numbered(m):
        n = 0
        words = []
        for b in replies:
            if b["id"].startswith("opt:"):
                n += 1
                words.append(f"{n} for {b['label']}")
            else:
                words.append(b["label"].lower())
        return REPLY_WITH.format(words=join_or(words))
    return REPLY_WITH.format(words=join_or([b["label"].lower() for b in replies]))


def is_pick(m: dict) -> bool:
    """A design round's message that waits for a pick: it has one reply button for each version."""
    return m["id"].startswith("design:") and m["id"].endswith(":ready") and any(b["id"].startswith("pick:") for b in m["buttons"] if b["kind"] == "reply")


def say_answers(messages: list, waiting: set = frozenset()) -> None:
    """Ends the text of the question that waits now with the sentence that says what to type (`reply_hint`): the item Talk is
    asking (`waiting`, its message ids), the newest helper question, the round waiting for a pick and the standing pull line.
    An older message that still has buttons reads as plain history."""
    flat = talkacts.flat(messages)
    now = set(waiting) | {"pull:q"}
    asks = [m["id"] for m in flat if m["id"].endswith((":helperq", ":handout", ":message")) and any(b["kind"] == "reply" for b in m["buttons"])]
    if asks:   # the newest agent question or offer that waits for a tap
        now.add(asks[-1])
    picks = [m["id"] for m in flat if is_pick(m)]
    if picks:
        now.add(picks[-1])
    for m in messages:
        if m["id"] not in now:
            continue
        hint = REPLY_PICK if is_pick(m) else reply_hint(m)
        if hint and hint not in m["text"]:
            m["text"] = with_stop(m["text"]) + " " + hint


def _one_button(m: dict, typed: str):
    """The button of message `m` a typed message answers, or None: its label as typed, the plain form of "not yet", "later" or
    "go on", the option's number in a numbered question, or a start of one label that no other label shares."""
    replies = [b for b in m["buttons"] if b["kind"] == "reply"]
    word = words_of(typed)
    if not replies or not word:
        return None
    if m["id"].endswith(":helperq"):
        return None   # a helper's question is answered only by "answer: <words>": a bare label has no words to send
    if is_pick(m):   # "pick 2", "2" or the version's title
        found = PICK_TYPED.fullmatch(word)
        if found:
            return next((b for b in replies if b["id"] == "pick:" + found.group(1)), None)
        titled = [b for b in replies if words_of(b["label"]) == word]
        return titled[0] if len(titled) == 1 else None
    exact = [b for b in replies if words_of(b["label"]) == word]
    if len(exact) == 1:
        return exact[0]
    plain = [b for b in replies if word in PLAIN.get(b["id"], ())]
    if len(plain) == 1:
        return plain[0]
    if numbered(m):
        found = re.fullmatch(r"(?:option |number |no |n |#)?(\d{1,3})", word)
        options = [b for b in replies if b["id"].startswith("opt:")]
        if found and 1 <= int(found.group(1)) <= len(options):
            return options[int(found.group(1)) - 1]
    if len(word) >= 2:
        starts = [b for b in replies if b["id"] not in PLAIN and words_of(b["label"]).startswith(word)]   # a start never dismisses: "no" is not "not yet"
        if len(starts) == 1:
            return starts[0]
    return None


_EDITED = re.compile(r"\s*(brief|message|answer)\s*:\s*(\S.*)\Z", re.S | re.I)


def match_typed(messages: list, typed: str):
    """What a typed message answers among the `messages` of one conversation: `(message, button id, text or None)`, or None
    when it answers nothing (it is then an ordinary ask). The newest message that takes it wins. A message with a draft is
    also answered by "brief: ...", "message: ..." or "answer: ..." (the word its question names, `edit_key`), and the words after the
    colon replace the draft (`text`); the message's one button is the answer."""
    flat = [m for m in talkacts.flat(messages) if m["id"] != "pull:q" and any(b["kind"] == "reply" for b in m["buttons"])]
    edited = _EDITED.fullmatch(typed or "")
    for m in reversed(flat):
        if edited and m.get("edit") is not None and edit_key(m["id"]) == edited.group(1).lower():
            return m, next(b["id"] for b in m["buttons"] if b["kind"] == "reply"), edited.group(2).strip()
        b = _one_button(m, typed)
        if b is not None:
            return m, b["id"], None
    return None


def next_line(item: Item) -> str:
    """The agent's "Next: ..." step, in the record's own words: what the next item is about, who is still free when
    it is a part no one builds, and how many more things wait after it (nothing said when none do)."""
    n = item.after
    tail = NEXT_AFTER.format(n=n, s="" if n == 1 else "s", wait="waits" if n == 1 else "wait") if n else ""
    return NEXT.format(subject=item.subject) + tail


def handed_messages(handed: list) -> list:
    """What each tap on "Who takes <part>?" left in the record: the hand-off, for everyone, with the brief still
    editable by the person who handed it."""
    out = []
    for h in handed:
        text = TAKE_HANDED.format(part=h["title"], laptop=h["laptop"], helper=h["helper"])
        if h.get("reason"):   # the program's own hand-off: one line built from its record, never changing after
            text = AUTO_HANDED.format(part=h["title"], helper=h["helper"], reason=h["reason"])
        m = msg(f"handed:{h['part']}", "agent", text, h["at"], note=(BRIEF_LABEL + ": " + h["brief"]) if h["brief"] else "")
        # stand-in words (picks page)
        m["act"] = talkacts.make("handout", f"Handed {h['title']} to {h['helper']}", [h["title"], h["helper"]],
                                 detail=h["reason"] if h.get("reason") else f"On {h['laptop']}'s laptop.", brief=h["brief"],
                                 reassign=f"Give {h['title']} to ")
        m["handed_to"] = h["helper"]   # the helper's name as its own field: the screens read this, never the sentence
        m["_by"], m["_brief"], m["_handout"] = h["by"], h["brief"], h["handout"]
        out.append(m)
    return out


def handed_of(handouts: dict, titles: dict) -> list:
    out = []
    for part, h in handouts.items():
        found = TAKE_WHY_RE.match(h.get("why") or "")
        if found and h.get("laptop") and part in titles:
            auto = None if h["by"] else AUTO_WHY_RE.match(h["why"])
            out.append({"part": part, "title": auto.group(1) if auto else titles[part], "laptop": h["laptop"], "helper": found.group(1),
                        "at": h["at"], "by": h["by"], "brief": h["brief"], "handout": h["handout"],
                        **({"reason": auto.group(2)} if auto else {})})
    return sorted(out, key=lambda h: (h["at"], h["part"]))


# ---- the news --------------------------------------------------------------------------------------

def news_skip(state: dict, looked_at: str) -> set:
    """The ids the news leaves out: the lines kept (at most 100), the ones set aside with "Later", and the lines kept at
    exactly the second `looked_at` names (the news counts a line at that second, so the ones already kept must not
    come back; once `looked_at` moves on, they are dropped from the state)."""
    ids = set(state["later"]) | {k["id"][len("news:"):] for k in state["news"]}
    tied = state["tied"]
    if tied["at"] and tied["at"] == looked_at:
        ids.update(tied["ids"])
    return ids


def read_news(waiting: list, sent) -> tuple[list, str]:
    """What a read of You keeps of the news, `(ids to keep, the time looked_at moves to or "")`. `waiting` are the news
    lines drawn now (never "and N more"; the part reports come first in the feed, so they are put in time order here);
    `sent` the ids the page says it drew (None: all). The read keeps the longest run from the oldest that the page drew,
    with no gap, so nothing older is left waiting behind a kept line,
    and `looked_at` moves to the newest of them. A read that keeps none moves and marks nothing. No summary is made."""
    kept = []
    for m in sorted(waiting, key=lambda m: (not m["at"], m["at"])):   # oldest first (stable: the feed's order within a second)
        if sent is not None and m["id"] not in sent:
            break
        kept.append(m)
    dated = [m["at"] for m in kept if not m["id"].startswith(NOTES_NEWS) and talknext.TIME_RE.fullmatch(m["at"] or "")]   # the notes' lines keep their own seen mark: their time never moves `looked_at`
    return [m["id"] for m in kept], max(dated, default="")


def keep_news(state: dict, messages: list, looked_at: str, upto: str) -> None:
    """Keep the lines a read covered as the person's own messages (`news` in the state, each with its own event time, the
    newest 100 by that time, so what this read just kept is never the one trimmed), and remember the ones at `upto`, the
    second `looked_at` moves to, so a line at that second is not news again. A line already kept is not kept twice;
    the buttons are kept as drawn."""
    have = {m["id"] for m in state["news"]}
    out = list(state["news"])
    for m in messages:
        if m["id"] not in have:
            have.add(m["id"])
            out.append({"id": m["id"], "at": m["at"], "text": m["text"], "note": m["note"],
                        "buttons": [{"id": b["id"], "label": b["label"], "kind": b["kind"], "href": b.get("href", "")} for b in m["buttons"]],
                        **({"link": m["link"]} if m.get("link") else {})})
    state["news"] = sorted(out, key=lambda k: k["at"])[-LOCAL_KEPT:]
    if upto:
        ids = [m["id"][len("news:"):] for m in messages if m["at"] == upto and not m["id"].startswith(NOTES_NEWS)]
        same = state["tied"]["at"] == upto and upto == looked_at
        state["tied"] = {"at": upto, "ids": ([*state["tied"]["ids"], *ids] if same else ids)[-TIED_KEPT:]}


def demo_version_of(at: str, versions) -> str:
    """The demo version a line belongs to: the time of the newest current version at or before the line's own time ("" before any)."""
    return max((v for v in versions if v <= (at or "")), default="")


def news_messages(news: dict | None, later: list, kept: list = (), notes: list = (), versions=()) -> list:
    """What the news shows in You: the lines kept at an earlier read (unless set aside with "Later"), then what is
    new now, all in time order."""
    now = (news or {}).get("kept_lines") or {}   # a kept line reads as it reads now (a message heard since, or said back)
    out = [msg(k["id"], "agent", plain_times(now[k["id"][len("news:"):]]) if k["id"][len("news:"):] in now else k["text"], k["at"], note=k.get("note") or "",
               buttons=[button(b["id"], b["label"], b["kind"], b.get("href") or "") for b in k.get("buttons") or [] if b["id"] not in OLD_NEWS_BUTTONS],
               link=_kept_link(k))
           for k in kept if k["id"][len("news:"):] not in later]
    have = {m["id"] for m in out}
    linked = {demo_version_of(m["at"], versions) for m in out if (m.get("link") or {}).get("href") == DEMO_HREF}
    out += [m for m in _live_news(news, later, linked, versions) if m["id"] not in have]
    have |= {m["id"] for m in out}
    out += [m for m in notes if m["id"] not in have and m["id"][len("news:"):] not in later]   # the notes' lines, kept or set aside like any other
    out = sorted(out, key=lambda m: (m["id"] == "news:more", not m["at"], m["at"]))   # "and N more" last: after the lines it follows, the notes' lines (placed by their own time) before it
    reports = [m for m in out if m["id"].startswith(REPORT_ID)]
    if reports:   # the part reports first, newest first, then the rest as they were
        hidden = (news or {}).get("reports_more") or 0
        note = [msg(MORE_REPORTS_ID, "agent", partreport.more_reports_line(hidden), reports[-1]["at"])] if hidden else []
        return [*reversed(reports), *note, *[m for m in out if m not in reports]]
    return out


DEMO_HREF = "#/demo"
OLD_NEWS_BUTTONS = ("demo", "later", "report", "product")   # buttons kept lines carried before news lines had a link; the link says it now


def _kept_link(k: dict) -> dict | None:
    """The link of a kept news line: the one it was kept with, else the one its old "Open ..." button meant."""
    if k.get("link"):
        return k["link"]
    for b in k.get("buttons") or []:
        if b["id"] == "demo":
            return {"label": OPEN_DEMO, "href": DEMO_HREF}
        if b["id"] == "product":
            return {"label": b["label"], "href": b.get("href") or "#/product"}
        if b["id"] == "report" and k["id"].startswith(REPORT_ID):
            return {"label": b["label"], "href": "", "report": k["id"][len(REPORT_ID):]}
    return None


def _live_news(news: dict | None, later: list, linked=frozenset(), versions=()) -> list:
    """The news lines. No line has a button. A part report's line links to its report (the chat opens it); the live frame's line
    links to Product; the demo is linked once for each demo version (`versions`, the times of the current versions), on the
    first line of that version (by its time) whose part the demo shows; `linked` holds the versions a kept line already links."""
    if not news:
        return []
    out = []
    lines = [l for l in news.get("lines") or [] if l["id"] not in later]
    firsts = {}   # demo version -> the first line (by its time) whose part the demo shows
    for l in sorted((l for l in lines if l.get("shown") and not l.get("report") and not l["id"].startswith("productlive:live:")),
                    key=lambda l: l.get("at") or ""):
        firsts.setdefault(demo_version_of(l.get("at"), versions), l["id"])
    for l in lines:
        link = None
        if l["id"].startswith("productlive:live:"):   # the live frame's line: a link to the Product screen
            link = {"label": OPEN_PRODUCT, "href": "#/product"}
        elif l.get("report"):   # a part report's line opens the full report in the chat (talk-chat.js reads GET /api/reports/<id>)
            link = {"label": partreport.OPEN_REPORT, "href": "", "report": l["report"]}
        elif firsts.get(demo_version_of(l.get("at"), versions)) == l["id"] and demo_version_of(l.get("at"), versions) not in linked:
            link = {"label": OPEN_DEMO, "href": DEMO_HREF}
        out.append(msg(f"news:{l['id']}", "agent", plain_times(l["line"]), l.get("at") or "", note=plain_times(l.get("check") or ""), link=link))
    if news.get("more"):
        out.append(msg("news:more", "agent", AND_MORE.format(n=news["more"]), news.get("more_at") or ""))   # by the time of the newest line it hides
    return out


# ---- the feed --------------------------------------------------------------------------------------

def merge_by_time(base: list, extra: list) -> list:
    """`extra` (in its own order) set into `base` (kept as it is): each dated line of `extra` goes before the first line of
    `base` dated later than it, the undated and the rest after everything."""
    out, waiting = [], list(extra)
    for m in base:
        if m["at"]:
            while waiting and waiting[0]["at"] and waiting[0]["at"] < m["at"]:
                out.append(waiting.pop(0))
        out.append(m)
    return out + waiting


def pin_messages(pins: list, design: bool = False) -> list:
    """The pins made and the pins marked done or won't do, by their own times, as lines from the program with a link that opens
    the pins screen (`design`, the switch `tabs_seven` on: the Design screen); the newest `PINS_TEAM_MAX`."""
    link = button("pins", OPEN_DESIGN, "open", "#/design") if design else button("pins", OPEN_PINS, "open", "#/pins")
    return [msg(f"pin:{e['id']}", "agent", plain_times(e["line"]), e["at"], buttons=[link])
            for e in sorted(pins, key=lambda e: (e["at"], e["id"]))[-PINS_TEAM_MAX:]]


def helper_messages(asks: list, person: str | None) -> list:
    """Each agent's question to the team, by its own time, as a turn from the program that names the helper and
    quotes the question; under an unanswered one a small box and one button, and once it is answered the answer: this
    person's as their own message with the status lines under it, another person's as "<who> answered: ...", and
    under it each later answer as "<who> also answered, later: ...". Never
    sent here: the click on the button is what sends."""
    out = []
    for a in asks:
        name = a.get("agent_name") or a["agent"]
        q = msg(f"{a['id']}:helperq", "agent", HELPER_ASKS.format(name=name, question=a["asked"]), a.get("at") or "")
        ans = a.get("answer")
        if ans is None:
            q["buttons"] = [button("answer", HELPER_SEND.format(name=name))]
            q["edit"] = {"label": "", "text": "", "max": WORDS_MAX, "placeholder": HELPER_ANSWER.format(name=name)}
            out.append(q)
            continue
        out.append(q)
        notes = [HEARD.format(at=clock(ans["heard_at"])) if ans.get("heard_at") else NOT_HEARD]
        if ans.get("said_back") and ans["said_back"].get("line"):
            notes.append(SAID_BACK.format(line=ans["said_back"]["line"]))
        if ans.get("by") == person:
            out.append(msg(f"{a['id']}:helpera", "me", ans["words"], ans.get("at") or "", by=ans["by"],
                           note=" ".join([SENT_TO.format(name=name), *notes])))
        else:
            out.append(msg(f"{a['id']}:helpera", "agent", HELPER_ANSWERED.format(who=who(ans.get("by")) or DISPLAY_NAME, words=ans["words"]),
                           ans.get("at") or "", note=" ".join(notes)))
        for l in a.get("later") or []:   # each later answer, in time order, under the counted one, kept by its own id
            out.append(msg(f"{a['id']}:helperlater:{l['id']}", "agent", HELPER_ALSO.format(who=who(l.get("by")) or DISPLAY_NAME, words=l["words"]), l.get("at") or ""))
    return sorted(out, key=lambda m: m["at"])


def decided_block(d: dict) -> dict:
    n = int(d.get("count") or 0)
    if not n:
        return {"count": 0, "line": "", "link": ""}
    return {"count": n, "line": f"Agents decided {n} thing{'' if n == 1 else 's'} without a person.", "link": "#/product"}


def _word_command(t: dict) -> bool:
    """A turn that is the answer to a word command (`talkrun`): its one basis line says the person asked for it in Talk."""
    return any((r.get("line") or "") == WORDS_BASIS.format(person=t.get("by")) for r in t.get("rests_on") or [])


def build(inp: Inputs) -> dict:
    """The feed: `{"person", "team", "you", "decided"}` (the route adds `can_ask` and `cannot_ask`)."""
    person = inp.person
    convs = {c: [] for c in CONVERSATIONS}
    turns = list(inp.turns)
    have = {t["id"] for t in turns}
    for r in inp.state["replies"]:
        if r.get("id") and r["id"] not in have:
            turns.append({"id": r["id"], "at": r.get("at") or "", "by": person, "asked": r.get("text") or "", "kind": "reply",
                          "for": [] if r.get("conv") == "team" else [person], "status": "ready"})
    # what this person tapped keeps, with the tap, what it answered (`before`) and what it caused (`after`), so the
    # conversation reads in the order it happened: the question, the tap, its result, the next step, the next tap
    kept = {r["id"]: (n, r) for n, r in enumerate(inp.state["replies"]) if r.get("id")}
    turns.sort(key=lambda t: (t.get("at") or "", kept.get(t["id"], (-1,))[0], t["id"]))
    said = {s["id"]: s for s in inp.state["said"] if s.get("conv") in CONVERSATIONS and s.get("id")}
    handed, handed_ids = {}, {}
    for m in handed_messages(inp.handed):
        mine, brief, handout_id = m.pop("_by") == person, m.pop("_brief"), m.pop("_handout")
        if mine:
            m["buttons"] = [button("brief", UPDATE_BRIEF)]
            # the brief shows once, as the grey note; the box opens only from the small button
            m["edit"] = {"label": BRIEF_LABEL, "text": brief, "max": BRIEF_MAX, "opener": EDIT_BRIEF}
        handed[m["id"]] = m
        handed_ids[m["id"]] = handout_id
    placed = set()
    # a part handed again (taken back in between, offered again) has one hand-off message, the newest: it goes after the
    # last tap that named the part, so the first tap's place is not taken by the second one's result
    last_tap = {}
    for t in turns:
        for a in kept.get(t["id"], (0, {}))[1].get("after") or []:
            last_tap[a] = t["id"]

    def said_msg(s):
        return msg(s["id"], "agent", s.get("text") or "", s.get("at") or "", note=s.get("note") or "",
                   buttons=[button(b["id"], b["label"], "open", b["href"]) for b in s.get("buttons") or []], change=s.get("change") or "")

    for t in turns:
        conv = conversation_of(t.get("for") or [], person)
        if conv == "team" and t.get("status") == "ready" and t.get("shared") is False and t.get("kind", "asked") == "asked":
            # an answer kept on this laptop only is not the team's: it is read in You; Team keeps the question and one line that goes there
            # (the answer to a typed command, such as the start of a night, stays in Team only once the turn is shared, and a shared turn does not come here)
            made = turn_messages(t, person)
            convs["team"] += [{**m, "to": m["to"] or to_label(t.get("for") or [])} for m in made if m["id"].endswith(":asked")]
            go = msg(f"{t['id']}:routed", "agent", ANSWERED_IN_YOU, t.get("at") or "", to=to_label(t.get("for") or []))
            go["goto"], go["answered"] = "you", True   # the screen draws it as a line that switches to You; it is never unread
            convs["team"].append(go)
            conv = "you"
        if conv is not None:
            r = kept.get(t["id"], (0, {}))[1]
            for b in r.get("before") or []:
                convs[conv].append(msg(b["id"] + "~" + t["id"], "agent", b.get("text") or "", t.get("at") or "", to=b.get("to") or "",
                                       note=b.get("note") or ""))
                convs[conv][-1]["answered"] = True
            made = turn_messages(t, person)
            for m in made:
                m["to"] = m["to"] or (to_label(t.get("for") or []) if conv == "team" else "")
                if m["id"].endswith(":ask") and t["id"] in inp.state["asked"]:
                    m["buttons"] = []
                    _join_note(m, ASKED + "“" + m["text"] + "”.")
            convs[conv] += made
            for a in r.get("after") or []:   # what the tap caused, right after it
                part, _, hid = a.partition("#")   # a hand-off is named with its own id: only that one goes here
                if part in handed and conv == "team" and part not in placed and last_tap.get(a) == t["id"] and hid in ("", handed_ids[part]):
                    convs[conv].append(handed[part])
                    placed.add(part)
                elif a in said and said[a]["conv"] == conv and a not in placed:
                    convs[conv].append(said_msg(said[a]))
                    placed.add(a)
    for s in said.values():
        if s["id"] not in placed:
            convs[s["conv"]].append(said_msg(s))
    convs["team"] = merge_by_time(convs["team"], [m for i, m in handed.items() if i not in placed])   # a hand-off no tap of this person's caused goes by its own time
    convs["team"] = merge_by_time(convs["team"], helper_messages(inp.asks, person))   # an agent's question and its answer go by their own times
    for source in talkacts.SOURCES:   # what other builds did, by their own times
        made = source(inp)
        for c in CONVERSATIONS:   # a message may say which conversation it is for; Team otherwise
            convs[c] = merge_by_time(convs[c], [m for m in made if m.get("conv", "team") == c])
        for m in made:
            m.pop("conv", None)
    convs["team"] = merge_by_time(convs["team"], pin_messages(inp.pins, inp.design_tab))   # so does each pin line
    convs["team"] = merge_by_time(convs["team"], designtalk.messages(inp.design, person))   # and each design round line
    convs["you"] = merge_by_time(convs["you"], news_messages(inp.news, inp.state["later"], inp.state["news"], notes_news(inp.notes), inp.demo_versions))   # and so does each news line
    item = the_item(inp)
    asking = set()   # the ids of the message Talk is asking now
    if item is not None:
        conv = conversation_of(item.for_people, person)
        if conv is not None:
            to = to_label(item.for_people) if conv == "team" else ""
            if inp.state["step"].get(item.id) == "wait" and item.subject:
                convs[conv].append(msg(item.id + ":step", "agent", next_line(item), "", to=to,
                                       buttons=[button("go", GO_ON), button("later", LATER)]))
                asking.add(item.id + ":step")
            else:
                if item.happened:
                    convs[conv].append(msg(item.id + ":happened", "agent", item.happened, "", to=to))
                question = msg(item.id + ":q", "agent", item.text, "", to=to, note=item.note, buttons=item.buttons, edit=item.edit)
                convs[conv].append(question)
                asking.add(question["id"])
    # the answer's first line, shown at the tap, goes once the run's own line (read by then) says the same; so does the
    # answer to the typed start words (a word command's one answer), as the run's own line was recorded before it
    own = [m["text"] for m in convs["team"] if not m["id"].startswith("said:pull-")]
    said_ids = {t["id"] for t in turns if t.get("kind") == "says"}
    typed = {f"{t['id']}:s0" for t in turns if t.get("kind", "asked") == "asked" and t.get("answered") and len(t.get("sentences") or []) == 1
             and _word_command(t)}
    says = [m["text"] for m in convs["team"] if m["id"].partition(":")[0] in said_ids]
    convs["team"] = [m for m in convs["team"] if not ((m["id"].startswith("said:pull-") and any(m["text"] in t for t in own))
                                                       or (m["id"] in typed and any(m["text"] in t for t in says)))]
    if inp.pull:   # the standing message is no item: it never takes the one-waiting-thing slot and has no "Not yet"
        convs["team"].append(msg("pull:q", "agent", PULL_LINE, "", buttons=[button("pull", PULL_BUTTON)]))
    for c in CONVERSATIONS:
        say_answers(convs[c], asking)   # the question waiting now ends with the words that answer it
        convs[c] = talkacts.fold(convs[c])   # each run's actions become one group, before unread is counted
    out = {"person": person}
    names = [who(n) for n in inp.people]
    for c in CONVERSATIONS:
        read = set(inp.state["read"][c])
        # past READ_KEPT ids the oldest are forgotten: what is no newer than the newest time read counts as read
        upto = inp.state["read_at"][c] if len(read) >= READ_KEPT else ""
        kept_news_ids = {k["id"] for k in inp.state["news"]}

        def is_unread(m):
            if m["from"] not in ("agent", "person") or m["status"] == "waiting" or m.get("answered"):
                return False
            if c == "you" and m["id"].startswith("news:"):   # a news line is unread until a read keeps it; "and N more" is never counted
                return m["id"] not in ("news:more", MORE_REPORTS_ID) and m["id"] not in kept_news_ids
            return m["id"] not in read and not (upto and m["at"] and m["at"] <= upto)   # a kept question was read when it was asked
        # a group (actions or news lines) is unread while any line in it is
        unread = sum(1 for m in convs[c] if any(map(is_unread, talkacts.flat([m]))))
        out[c] = {"who": (join_names(names) + (" sees this" if len(names) == 1 else " see this")) if c == "team" and names
                  else EVERYONE_SEES if c == "team" else ONLY_YOU,
                  "unread": unread, "messages": convs[c]}
    out["decided"] = decided_block(inp.decided)
    return out
