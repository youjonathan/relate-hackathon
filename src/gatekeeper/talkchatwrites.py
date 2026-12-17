"""The talk box as a chat on the page (docs/talk.md): `GET /api/talk/chat`, `POST /api/talk/reply` and
`POST /api/talk/chat/read`, served only while the switch `talk` is on (with it off they answer like any unknown address, 404, as every
other `/api/talk` address does).

The feed is built by `talkchat.py` from what exists. A tapped reply does what the same click does elsewhere, by the
same code: a hand-off and a message go through `TalkWrites.hand_over` and `send_message` with all their guards, an
open question's option drafts the pick through `questiondraft.page_draft`, "Ask the team" drafts the open question
the same way, and a tap on "Who takes <part>?" records a Handout through `handout.record`. Nothing is confirmed
here: a draft is opened in Talk, where a person confirms it. A tap is kept as a `TalkTurn` of kind `reply`
(`asked` is the button's words), for everyone in Team and for the person alone in You, so every laptop sees it.
"""

import copy as copymod
import threading
import types
import time
from datetime import datetime, timezone
from pathlib import Path

from . import assistant, claudecheck, client, decided, design, handout, handoutauto, invites, invitetalk, noteswrites, notesrecords, questiondraft, queuestate, switches, talkacts, talknext, talkchat, talkrecords
from . import judgepath
from .appwrites import WriteError
from .pagedata import PageDataError

OFF = "the talk box is switched off on this laptop: switches.json"
PULL_UNAVAILABLE = "All-Nighter could not start a run from here."  # stand-in words (picks page)
NO_PERSON = "this page server was started without --person, so it replies for nobody"
GONE = "that question is not waiting any more"
ASK_DRAFTED = {"once": "Allow “{what}” once", "always": "Allow every {action} action that matches “{match}”, for this team",
               "no": "Say no to “{what}”"}
NO_LAPTOP = "{name}'s laptop is not known, so the part cannot be handed to it"
PENDING_FOR = 20.0       # seconds a hand-off just made is held here while the reader has not shown it yet
FIT = 60                 # the longest part title kept in a handout's reason
ASKED_MAX = 200          # the characters of a turn's question or text kept in a drafted reason or a record's line


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _OnePoll:
    """The page server's reader for the length of one poll: each read the feed needs more than once (the helpers, the
    changes, the event, the queue and every raw query) is made once and handed out as a copy, so a poll reads the
    graph once for each question, not once for each part of the feed that asks it."""

    MEMO = ("helpers", "changes", "event", "queue", "_questions_for_queue", "research", "copies", "_rows", "answers_of")

    def __init__(self, data):
        self._data = data
        self._seen: dict = {}

    def __getattr__(self, name):
        found = getattr(self._data, name)
        if name not in self.MEMO or not callable(found):
            return found

        def once(*args, **kw):
            key = (name, repr(args), repr(sorted(kw.items())))
            if key not in self._seen:
                self._seen[key] = found(*args, **kw)
            return copymod.deepcopy(self._seen[key])
        return once


class TalkChatWrites:
    def __init__(self, copy_dir, person, data, talk, talk_next, writes, project=None):
        self.root = copy_dir
        self.person = person
        self.data = data
        self.talk = talk              # TalkWrites: the turns, the hand-off and the message send
        self.talk_next = talk_next    # TalkNextWrites: the news
        self.writes = writes          # AppWrites: question drafts
        self.project = project
        self._lock = threading.Lock()
        self.server = None            # the page server, when `pageserver` sets it: the tap on "Pull an all-nighter" starts its run through it
        self._pending: dict = {}      # part -> (when, the hand-off just recorded): the live reader lags `up` by a moment
        talk.typed_reply = self.typed_reply   # `TalkWrites.ask` offers each typed message to the conversation's waiting question first
        talk.start_night = self.start_night   # `talkrun` starts a night from the words "pull an all-nighter" through this same function

    # ---- what the feed is built from -------------------------------------------------------------

    def _team_people(self) -> list:
        from . import judgepath
        if self.person is not None and judgepath.is_judge_copy(self.root) and judgepath.owned_person(self.root) != self.person:
            return [self.person]   # the viewer's copy plays the example's people; the one who reads it is the judge
        # an owned copy whose page server runs as the judge's real person lists the slips like any copy: the judge asks as themselves
        from .copy import Copy, load_slipbook
        try:
            book, _ = load_slipbook(Copy.open(self.root))
            return sorted(n for n in book.helpers() if (s := book.current(n)) is not None and s.is_person)
        except Exception:
            return []

    def _decided(self, data) -> dict:
        """How many choices agents made without a person, read on the page server's own connection."""
        try:
            name = client.copy_name(self.root) or ""
            shown = data._read(lambda: decided.read_decided(data.conn, name))
        except Exception:
            return {"count": 0}
        return {"count": sum(1 for i in shown.get("decided") or []
                             if not ((i.get("helper") or {}).get("program") == "talk box"))}

    def _held(self, data) -> dict:
        """The hand-offs in force as the reader shows them, with each one this page server just recorded that the
        reader does not show yet (it follows `up` a moment late): until it does, the answer must still reflect the tap."""
        held = handout.current(data)
        for part, (when, entry) in list(self._pending.items()):
            if (held.get(part) or {}).get("handout") == entry["handout"] or time.monotonic() - when > PENDING_FOR:
                del self._pending[part]
            else:
                held = {**held, part: entry}
        return held

    def _recorded(self, part, hid, laptop, why, brief) -> None:
        self._pending[part] = (time.monotonic(), {"handout": hid, "laptop": laptop, "by": self.person or "", "why": why,
                                                  "at": _now(), "brief": brief})

    def _inputs(self):
        data = _OnePoll(self.data)
        try:
            turns, _ = self.talk._turns()
            self.talk._mark_changed(turns)
            asks = self.talk.helper_questions()
            helpers = data.helpers()["helpers"]
            changes = data.changes()["changes"]
            held = self._held(data)
            nstate = talknext.read_state(self.root, self.person)
            cstate = talkchat.read_state(self.root, self.person)
            found = talknext.next_thing(data, self.person, nstate) if self.person else None
            news = self.talk_next.chat_news(nstate["looked_at"], data, talkchat.news_skip(cstate, nstate["looked_at"])) if self.person else None
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        try:
            event = data.event(None, self.person, self.project)
        except Exception:
            event = None
        versions = [c["id"] for c in changes if c.get("current")]
        demo_versions = sorted(c["at"] for c in changes if c.get("current") and c.get("at"))
        titles = {p["id"]: p["title"] or p["id"] for p in (event or {}).get("parts") or []}
        listed = []
        if switches.is_on("invite", self.root) and switches.is_on("invite_talk", self.root):
            try:
                home = invites.owner_home(self.root)
                listed = invites.state(home) if home is not None else []
            except invites.InviteError:   # a join.json that cannot be read lists no invites; the page's own screen says why
                listed = []
        rooms = None
        if switches.is_on("room", self.root):
            try:
                rooms = data.rooms()
            except Exception:   # a reading that cannot be read leaves the order as it was, with every reading unknown
                rooms = []
        rounds = []
        if design.switched_on(self.root):
            try:
                rounds = design.read(self.root, data, self.person)["rounds"]
            except Exception:   # a design read that fails leaves the design lines out, not the whole feed
                rounds = []
        pins = talknext.pins_read(data)   # empty unless the switch `pins` is on
        live = {p["id"] for p in (event or {}).get("parts") or []}
        unowned = {"pinned": u} if (u := talknext.unowned_pins(pins, helpers, live)) else {}   # the open pins no helper serves
        notes = None
        if self.person is not None and switches.is_on("tabs_seven", self.root) and switches.is_on(noteswrites.SWITCH, self.root):
            try:   # the Notes edits and this person's seen mark: Talk says what changed and what is not decided yet
                notes = {"edits": notesrecords.read_edits(data), "seen": noteswrites.read_seen(self.root, self.person)}
            except Exception:   # a copy whose notes cannot be read says nothing about them
                notes = None
        return talkchat.Inputs(
            demo_versions=demo_versions, notes=notes, design_tab=switches.is_on("tabs_seven", self.root), research=self._research(data, turns), pins=talknext.pin_events(pins), design=rounds,
            rooms=rooms, tools={h["id"]: h.get("tool") for h in helpers},
            auto=handoutauto.enabled(self.root), pull=self._pull_offered(),
            person=self.person, turns=turns, state=cstate, found=found, news=news,
            take=talkchat.take_part(helpers, event, held, versions, cstate["held"], **unowned), handed=talkchat.handed_of(held, titles),
            people=self._team_people(), decided=self._decided(data), asks=asks, invites=listed), helpers, held, nstate

    def _research(self, data, turns: list):
        """What Talk shows of the shelf (`talkrecords.read_research`): the runs asked in a turn with each researcher's job and how
        far along it is, and the reports that came back. None when there is nothing, or the copy cannot say."""
        try:
            found = talkrecords.read_research(self.data)
        except Exception:
            return None
        ids = {t["id"] for t in turns}
        found["runs"] = [r for r in found["runs"] if r["turn"] in ids]
        found["reports"] = [r for r in found["reports"] if r["turn"] in ids]
        found["refused"] = self._refused(turns, found["runs"])
        if not found["runs"] and not found["reports"] and not found["refused"]:
            return None
        live = {}
        if found["runs"]:
            try:
                live = {r["id"]: r for r in data.research(self.person)["runs"]}
            except Exception:   # the rows then say only that the researchers are looking
                live = {}
        for run in found["runs"]:
            seen = live.get(run["id"]) or {}
            run["running"] = bool(seen.get("running"))
            run["rules"] = seen.get("rules") or {}
            run["jobs"] = [{"name": j.get("name") or "", "topic": j.get("topic") or "", "status": j.get("status"),
                            "items": [c.get("item") for c in j.get("checklist") or []],
                            "done": sum(1 for c in j.get("checklist") or [] if c.get("done")), "total": len(j.get("checklist") or [])}
                           for j in seen.get("jobs") or []]
        return found

    def _refused(self, turns: list, runs: list) -> dict:
        """`{turn id: why}` for the newest turn that asked for research and has no run: the runner's own refusal, read from
        its log (`crewwrites.last_error`); empty when the runner is still starting or left no refusal."""
        from . import crewwrites
        asked = [t for t in turns if isinstance(t.get("research"), dict) and t["research"].get("kind") == "ask"]
        have = {r["turn"] for r in runs}
        waiting = [t for t in asked if t["id"] not in have]
        if not waiting:
            return {}
        try:
            why = crewwrites.last_error(Path(self.root))
        except Exception:
            why = None
        return {waiting[-1]["id"]: why} if why else {}

    def _the_server(self):
        """The page server `agentroutes` reads the project, its kit and the started runs from, and whose cache it clears: the
        one `pageserver` sets in `server`, else (in a test with no page server) a stand-in with this page server's writes."""
        if self.server is None:
            self.server = types.SimpleNamespace(writes=self.writes)
        return self.server

    def _pull_ready(self) -> bool:
        """Whether a night can be started from here at all: the switch `orchestrator_decides` (with `talk`) is on and the page
        server has a project with an All-Nighter kit of this copy. The tap and the typed words both need it."""
        if not handoutauto.enabled(self.root) or self.project is None:
            return False
        from . import agentroutes
        try:
            agentroutes._kit_of(self._the_server())
            return True
        except Exception:   # no kit, a kit of another copy: nothing to start
            return False

    def _pull_offered(self) -> bool:
        """Whether Team ends with the standing "Pull an all-nighter" message: a night can be started from here and no run is
        going on this laptop."""
        if not self._pull_ready():
            return False
        from . import agentroutes
        try:
            return agentroutes._running(agentroutes._kit_of(self._the_server())) is None
        except Exception:   # a run folder that cannot be read: no standing message
            return False

    def start_night(self) -> str:
        """Starts a run whose every setting All-Nighter decides, the one start the tap on "Pull an all-nighter" and the words
        "pull an all-nighter" in Team both make. Returns the first line of its answer (what it chose; "" when it said none);
        a refusal is a WriteError with its plain reason."""
        from . import agentroutes
        if not self._pull_ready():   # the gate of the button, so the words never answer with a line about a screen that is not there
            raise WriteError(409, PULL_UNAVAILABLE)
        start = getattr(agentroutes, "decided_start", None)
        if start is None:
            raise WriteError(503, PULL_UNAVAILABLE)
        try:
            code, body = start(self._the_server())
        except WriteError:
            raise
        except Exception as e:
            raise WriteError(503, f"All-Nighter could not start: {e}") from None  # stand-in words (picks page)
        if code != 200 or not isinstance(body, dict) or body.get("ok") is not True:
            reason = " ".join(str((body or {}).get("reason") or PULL_UNAVAILABLE).split()) if isinstance(body, dict) else PULL_UNAVAILABLE
            raise WriteError(code if code in (400, 409, 422, 503) else 409, reason)
        lines = body.get("lines") or []
        return str(lines[0]) if lines else ""

    def _pull(self, state):
        """The tap on "Pull an all-nighter": `start_night`. The answer's first line (what it chose) is shown as the reply
        until the run's own line is read; a refusal is its reason."""
        line = self.start_night()
        if not line:
            return None
        return {"text": line, "note": "", "buttons": [], "draft": "pull-" + _now().replace(":", "").replace("-", "")}

    def _feed(self):
        inp, helpers, held, nstate = self._inputs()
        return talkchat.build(inp), inp, helpers, held, nstate

    def _answer(self, feed: dict) -> dict:
        if self.person is not None and assistant.connected():
            ask = {"can_ask": True, "cannot_ask": ""}
        else:
            ask = {"can_ask": False, "cannot_ask": judgepath.no_person_words(self.root, talkchat.NO_PERSON) if self.person is None else claudecheck.not_connected_words(talkchat.NO_KEY)}
        return {"ok": True, "person": feed["person"], **ask, "team": feed["team"], "you": feed["you"],
                "decided": feed["decided"]}

    # ---- the routes -------------------------------------------------------------------------------

    def get(self) -> tuple[int, dict]:
        return 200, self._answer(self._feed()[0])

    def read(self, body: dict) -> tuple[int, dict]:
        """`POST /api/talk/chat/read {"conversation", "news"?}`: the messages in it count as read for this person. `news` is
        the ids of the news lines the page drew; in You the oldest waiting lines among them (in order, with no gap) are kept
        as the person's own messages and `looked_at` moves to the newest of them, so the lines are no longer unread; a read
        that keeps none counts none read."""
        if self.person is None:
            raise WriteError(503, judgepath.no_person_words(self.root, NO_PERSON))
        unknown = sorted(set(body) - {"conversation", "news"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are conversation and news")
        sent = body.get("news")
        if sent is not None and (not isinstance(sent, list) or not all(isinstance(i, str) for i in sent)):
            raise WriteError(400, "give news as a list of message ids")
        sent = None if sent is None else set(sent)
        conv = body.get("conversation")
        if conv not in talkchat.CONVERSATIONS:
            raise WriteError(400, "conversation is team or you")
        with self._lock:
            feed, inp, _, _, nstate = self._feed()
            seen = talkacts.flat(feed[conv]["messages"])   # what the person had in front of them, each group's actions one by one
            if conv == "you":   # the news lines the page drew stay in You as the person's own kept messages, then `looked_at` moves to the newest
                waiting = [m for m in seen if m["id"].startswith("news:") and m["id"] not in ("news:more", talkchat.MORE_REPORTS_ID) and m["id"] not in {k["id"] for k in inp.state["news"]}]
                ids, upto = talkchat.read_news(waiting, sent)
                if ids:
                    talkchat.keep_news(inp.state, [m for m in waiting if m["id"] in ids], nstate.get("looked_at") or "", upto)
                    self._write(inp.state)
                    self._looked(nstate, upto)
                    self._notes_seen(inp, ids)
                    feed, inp, _, _, nstate = self._feed()
            state = inp.state
            shown = [m for m in seen if m["status"] != "waiting" and not (conv == "you" and m["id"].startswith("news:"))]   # the news counts by being kept, not by being read
            state["read"][conv] = [m["id"] for m in shown][-talkchat.READ_KEPT:]
            newest = max((m["at"] for m in shown if m["at"]), default="")
            state["read_at"][conv] = max(state["read_at"][conv], newest)
            self._write(state)
        return 200, self._answer(self._feed()[0])

    def _notes_seen(self, inp, kept_ids: list) -> None:
        """The notes' lines a read kept move the person's notes seen mark (as `POST /api/notes/seen` writes it) to the
        newest edit among them, so Notes and Talk agree on what was looked at."""
        edits = (inp.notes or {}).get("edits") or []
        done = {i[len("news:notes-"):] for i in kept_ids if i.startswith("news:notes-")}
        newest = next((e for e in reversed(edits) if e["id"] in done), None)
        if newest is None:
            return
        old = (inp.notes.get("seen") or {}).get("version") or ""
        noteswrites.write_seen(self.root, self.person, {"edit": newest["id"], "version": old, "at": _now()})

    def _looked(self, nstate: dict, newest: str) -> None:
        """Reading You is looking at the news: `looked_at` moves to `newest` (`talkchat.read_news`: the newest line the read
        kept, every older one having been kept before), so the same lines are not news again; what the read showed is
        kept as the person's messages first (`talkchat.keep_news`), so none vanishes (`POST /api/talk/next/seen` does the
        same for the older next-thing panel, which keeps nothing)."""
        if not newest:
            return
        if newest <= (nstate.get("looked_at") or ""):
            return
        nstate["looked_at"] = newest
        try:
            talknext.write_state(self.root, self.person, nstate)
        except OSError as e:
            raise WriteError(500, f"what you read could not be kept ({e.strerror or e})") from None

    def _write(self, state: dict) -> None:
        try:
            talkchat.write_state(self.root, self.person, state)
        except OSError as e:
            raise WriteError(500, f"what you did could not be kept ({e.strerror or e})") from None

    def reply(self, body: dict) -> tuple[int, dict]:
        """`POST /api/talk/reply {"message", "button", "text"?}`: do what the button asks, keep the tap as the person's
        own message, and answer the whole feed again; 422 with one plain line when it cannot be done."""
        if self.person is None:
            raise WriteError(503, judgepath.no_person_words(self.root, NO_PERSON))
        unknown = sorted(set(body) - {"message", "button", "text"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are message, button and text")
        mid, bid, text = body.get("message"), body.get("button"), body.get("text")
        if not isinstance(mid, str) or not isinstance(bid, str) or (text is not None and not isinstance(text, str)):
            raise WriteError(400, "give message and button as text, and text as text")
        with self._lock:
            self._tap(mid, bid, text, self._feed())
        return 200, self._answer(self._feed()[0])

    def typed_reply(self, asked: str, everyone: bool) -> str | None:
        """`POST /api/talk` calls this first (`TalkWrites.ask`): a typed message that answers a question waiting in the
        conversation it was typed in (`talkchat.match_typed`) does what the tap on that answer does, by `_tap`, with the same
        guards, and is kept as the person's own message (the typed words, not the button's label). Answers the id of that
        message (`""` when the answer keeps none), or None when the words answer nothing, so the message goes on as an
        ordinary ask. A refusal the tap would make is a WriteError, as for the tap."""
        if self.person is None:
            return None
        conv = "team" if everyone else "you"
        with self._lock:
            try:
                made = self._feed()
            except WriteError:
                return None   # a feed that cannot be read answers nothing here; the ask below says why in its own way
            found = talkchat.match_typed(made[0][conv]["messages"], asked)
            if found is None:
                return None
            message, bid, text = found
            return self._tap(message["id"], bid, text, made, typed=asked, conv=conv)

    def _tap(self, mid, bid, text, made, typed=None, conv=None) -> str:
        """The one place a tap or a typed answer is done (the caller holds the lock and has built the feed): returns the id of
        the person's message it kept ("" when the graph keeps the answer). `typed` is the person's own words, kept as their message
        in place of the button's label; `conv` limits the question to that conversation."""
        feed, inp, helpers, held, nstate = made
        convs = (conv,) if conv else talkchat.CONVERSATIONS
        conv, found = next(((c, m) for c in convs for m in talkacts.flat(feed[c]["messages"]) if m["id"] == mid), (None, None))
        if found is None:
            raise WriteError(409, GONE)
        btn = next((b for b in found["buttons"] if b["id"] == bid and b["kind"] == "reply"), None)
        if btn is None:
            raise WriteError(404, "that message has no such button")
        if text is not None and found["edit"] is None:
            raise WriteError(422, "that message has no words to edit")
        state = inp.state
        said = self._do(mid, bid, text, found, conv, inp, helpers, held, nstate, state)
        rid = ""
        if not mid.endswith(":helperq"):   # the answer itself is the person's message, from the graph
            rid = self._keep(mid, " ".join(typed.split()) if typed else btn["label"], conv, found, state, said, feed[conv]["messages"], bid)
        self._step_to_next(mid, bid, state)
        return rid

    # ---- what each button does ----------------------------------------------------------------------

    def _do(self, mid, bid, text, found, conv, inp, helpers, held, nstate, state):
        """Do the tap's action (raising WriteError with the plain reason when it cannot be done); returns the agent's
        own line to add (`{"text", "note", "buttons"}`) or None."""
        edited = found["edit"]["text"] if text is None and found["edit"] else text
        if mid.endswith(":compare") and bid == "writeup":
            self.talk.write_up(mid[:-len(":compare")])
            return None
        if mid == "pull:q" and bid == "pull":
            return self._pull(state)
        if mid.endswith(":handout") and bid == "hand":
            self.talk.hand_over(mid[:-len(":handout")], {} if text is None else {"brief": text})
            return None
        if mid.endswith(":message") and bid == "send":
            self.talk.send_message(mid[:-len(":message")], {"words": edited or ""})
            return None
        if mid.endswith(":helperq") and bid == "answer":
            self.talk.answer_helper(mid[:-len(":helperq")], {"words": edited or ""})
            return None
        if mid.startswith("design:") and mid.endswith(":ready") and bid.startswith("pick:"):   # a typed pick: the route the button on the version posted to
            routes = getattr(self.server, "design", None)
            if routes is None:
                raise WriteError(409, "this page server has no design routes, so nothing was picked")
            routes.post("pick", mid[len("design:"):-len(":ready")], {"n": int(bid[len("pick:"):])}, self.data)
            return None
        if mid.endswith(":ask") and bid == "ask":
            return self._ask_team(mid[:-len(":ask")], inp, state)
        if mid.endswith(":step") and mid.startswith(("take:", "next:", "invite:", "notes:")):
            return self._step(mid[:-len(":step")], bid, inp, held, nstate, state)
        if mid.startswith("take:") and mid.endswith(":q"):
            return self._take(mid[5:-2], bid, edited, inp, held, state)
        if mid.startswith("handed:") and bid == "brief":
            return self._update_brief(mid[len("handed:"):], edited, inp, state)
        if mid.startswith("next:") and mid.endswith(":q"):
            return self._next(mid[5:-2], bid, nstate)
        if mid.startswith("invite:"):
            return invitetalk.reply(self, mid, bid, text, state)
        if mid.startswith("notes:") and mid.endswith(":q"):
            return self._notes(mid[:-2], bid, inp, state)
        if mid.startswith("news:") and bid == "later":
            state["later"] = [*state["later"], mid[5:]][-talkchat.LOCAL_KEPT:]
            return None
        raise WriteError(404, "that message has no such button")

    def _step(self, item_id, bid, inp, held, nstate, state):
        """The "Next: ..." step: "Go on" shows that item's full question; "Later" hides the item for this person the
        way "Not yet" does."""
        if bid == "go":
            state["step"] = {**state["step"], item_id: "on"}
            return None
        if bid != "later":
            raise WriteError(404, "that message has no such button")
        if item_id.startswith("take:"):
            return self._take(item_id[5:], "notyet", None, inp, held, state)
        if item_id.startswith("invite:"):
            return invitetalk.reply(self, item_id + ":q", "notyet", None, state)
        if item_id.startswith("notes:"):
            return self._notes(item_id, "notyet", inp, state)
        return self._next(item_id[5:], "notyet", nstate)

    def _step_to_next(self, mid, bid, state):
        """After a tap on an item's question, the item that comes next is first offered as a "Next: ..." step (the
        design's 2d.png), kept per person; "Go on" in `_step` ends it."""
        if not mid.startswith(("take:", "next:")) or not (mid.endswith(":q") or (mid.endswith(":step") and bid == "later")):
            return
        try:
            after = talkchat.the_item(self._inputs()[0])
        except WriteError:
            return
        if after is None or after.id == mid.rsplit(':', 1)[0] or after.id in state["step"]:
            return
        state["step"] = {**state["step"], after.id: "wait"}
        self._write(state)

    def _notes(self, item_id, bid, inp, state):
        """"Not yet" on a question the notes say is not decided: hidden for this person (that question alone) while it stands."""
        edits = (inp.notes or {}).get("edits") or []
        if bid != "notyet":
            raise WriteError(404, "that message has no such button")
        if not edits or item_id not in {talkchat.notes_id(q) for q in edits[-1]["undecided"]}:
            raise WriteError(409, GONE)
        state["held"] = {**state["held"], item_id: "notyet"}
        return None

    def _hand_error(self, e: handout.HandoutError):
        reason = str(e)
        code = 409 if "is not a part in the plan now" in reason or "is not a copy name" in reason else 503
        return WriteError(code, reason)

    def _brief(self, text):
        try:
            return handout.clean_brief(text)
        except handout.HandoutError as e:
            raise WriteError(422, str(e)) from None

    def _take(self, part, bid, text, inp, held, state):
        take = inp.take
        if take is None or take["part"]["id"] != part:
            raise WriteError(409, GONE)
        if bid == "notyet":   # nothing in the plan changes; the item is hidden until its sig changes
            state["held"] = {**state["held"], "take:" + part: take["sig"]}
            return None
        if not bid.startswith("helper:"):
            raise WriteError(404, "that message has no such button")
        pick = next((f for f in take["free"] if f["id"] == bid[len("helper:"):]), None)
        if pick is None:
            raise WriteError(409, GONE)
        if not pick["laptop"]:
            raise WriteError(422, NO_LAPTOP.format(name=pick["name"]))
        title = take["part"]["title"] or part
        brief = self._brief(text if text is not None else talkchat.TAKE_BRIEF.format(part=title))
        why = talkchat.TAKE_WHY.format(helper=pick["name"], part=talknext._fit(title, FIT))
        try:
            hid = handout.record(self.root, part, pick["laptop"], why, by=self.person,
                                 replaces=(held.get(part) or {}).get("handout"), brief=brief)
        except handout.HandoutError as e:
            raise self._hand_error(e) from None
        self._recorded(part, hid, pick["laptop"], why, brief)
        return None

    def _update_brief(self, part, text, inp, state):
        mine = next((h for h in inp.handed if h["part"] == part and h["by"] == self.person), None)
        if mine is None:
            raise WriteError(409, GONE)
        brief = self._brief(text if text is not None else mine["brief"])
        why = talkchat.TAKE_WHY.format(helper=mine["helper"], part=talknext._fit(mine["title"], FIT))
        try:
            hid = handout.record(self.root, part, mine["laptop"], why, by=self.person, replaces=mine["handout"], brief=brief)
        except handout.HandoutError as e:
            raise self._hand_error(e) from None
        self._recorded(part, hid, mine["laptop"], why, brief)
        # the new hand-off takes the old one's place under the taps that made it
        old = f"handed:{part}#{mine['handout']}"
        state["replies"] = [{**r, "after": [f"handed:{part}#{hid}" if a in (old, f"handed:{part}") else a for a in r.get("after") or []]}
                            for r in state["replies"]]
        return None

    def _ask_team(self, turn_id, inp, state):
        t = next((t for t in inp.turns if t["id"] == turn_id), None)
        a = ((t or {}).get("team_call") or {}).get("ask")
        if not t or not isinstance(a, dict) or turn_id in state["asked"] or not t.get("mine"):
            raise WriteError(409, GONE)
        title = str(a.get("title") or "")
        draft = {"ask": {"title": title, "options": a.get("options"), "under": a.get("under") or ""},
                 "idea": a.get("idea") or "", "sentence": "Open question: " + title,
                 "reason": "Asked in Talk: “" + " ".join(str(t.get("asked") or "").split())[:ASKED_MAX] + "”"}
        made = questiondraft.page_draft(self.writes, draft)[1]
        self.talk.note_version(turn_id, made["id"])   # the draft is tied to its turn, as the Talk screen's button ties it (`talk_turn` in pageserver.py)
        state["asked"] = [*state["asked"], turn_id][-talkchat.LOCAL_KEPT:]
        return self._drafted(made["id"], "“" + title + "”")

    def _next(self, key, bid, nstate):
        try:
            found = talknext.next_thing(self.data, self.person, nstate)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        item = found["item"]
        if item is None or item["key"] != key:
            raise WriteError(409, GONE)
        said = None
        if item["kind"] == "local-note" and bid in ("share", "keep"):
            if bid == "share":   # the note is recorded in this person's name, through the research route's own function
                self.talk._crew().share({"note": item["note"]})
        elif item["kind"] == "ask" and bid.startswith("opt:"):
            said = self._ask_answered(item, bid[4:])
        elif bid.startswith("opt:"):
            q = found["question"]
            o = next((o for o in (q or {}).get("options") or [] if o["id"] == bid[4:]), None)
            if o is None:
                raise WriteError(409, GONE)
            notes = [n["note"] for n in o.get("evidence") or [] if n.get("stance") == "supports"]
            spec = {"pick": {"question": q["id"], "option": o["id"], "as": o.get("title") or o["id"],
                             "rested_on": notes, "best_call": not notes},
                    "idea": q.get("idea") or "",
                    "reason": next((n.get("title") for n in o.get("evidence") or [] if n.get("stance") == "supports" and n.get("title")),
                                   "The team’s best call, picked in Talk")}
            made = questiondraft.page_draft(self.writes, spec)[1]
            said = self._drafted(made["id"], o.get("title") or o["id"])
        elif bid != "notyet":
            raise WriteError(404, "that message has no such button")
        nstate["dismissed"][key] = _now()
        try:
            talknext.write_state(self.root, self.person, nstate)
        except OSError as e:
            raise WriteError(500, f"the answer could not be kept ({e.strerror or e})") from None
        return said

    def _ask_answered(self, item: dict, answer: str) -> dict:
        """A tap on a waiting ask's "Allow once", "Always for this team" or "No": the person's `ask answer` draft
        (`AppWrites.make_ask_draft`), left for them to confirm."""
        label = dict(queuestate.ASK_BUTTONS).get(answer)
        if label is None:
            raise WriteError(409, GONE)
        made = self.writes.make_ask_draft({"ask": item["id"].removeprefix("ask:"), "answer": answer})[1]
        return self._drafted(made["id"], ASK_DRAFTED[answer].format(**item["ask"]))

    @staticmethod
    def _drafted(draft_id: str, what: str) -> dict:
        return {"text": talkchat.DRAFTED.format(what=what), "note": "",
                "buttons": [], "change": f"question/{draft_id}", "draft": draft_id}

    # ---- keeping the tap ------------------------------------------------------------------------------

    @staticmethod
    def _answered(mid: str, found: dict, messages: list) -> list:
        """What the program built that the tap answers (the question with the line that went before it, or the "Next:"
        step), kept as it was read, so the conversation still holds it when the item is gone. Turn-made messages
        are kept by their own turns."""
        if not mid.startswith(("take:", "next:")) or not mid.endswith((":q", ":step")):
            return []
        ids = (mid[:-len(":q")] + ":happened", mid) if mid.endswith(":q") else (mid,)
        return [m for i in ids for m in messages if m["id"] == i]

    def _keep(self, mid: str, label: str, conv: str, found: dict, state: dict, said, messages: list = (), bid: str = "") -> str:
        """The tap is the person's own message (a `reply` turn, for everyone in Team and for the person alone in
        You); the agent's own line, when there is one, stays here with its button. The state keeps with the tap
        what it answered (`before`, oldest first) and what it caused (`after`: the hand-off's id, the agent's line),
        so the conversation reads in the order it happened."""
        at = _now()
        name = client.copy_name(self.root)
        rid = talkrecords.turn_id(name) if name else f"talkturn-local-{at.replace(':', '')}"
        tid = mid.split(":", 1)[0] if mid.startswith("talkturn-") else ""
        rests = [{"kind": "TalkTurn", "item": tid, "line": " ".join(str(found["text"]).split())[:ASKED_MAX]}] if tid else []
        try:
            talkrecords.record_turn(self.root, rid, {"at": at, "by": self.person, "asked": label, "answered": False,
                                                     "sentences": [], "rests_on": rests, "drafted": "", "version": ""},
                                    self.person, kind="reply", for_people=[] if conv == "team" else [self.person])
        except Exception:
            pass   # kept here only: the person's own message still shows
        before = [{k: m[k] for k in ("id", "text", "note", "to")} for m in self._answered(mid, found, messages)]
        after = []
        if mid.startswith("take:") and mid.endswith(":q") and bid.startswith("helper:"):
            hid = (self._pending.get(mid[5:-2]) or (0, {}))[1].get("handout")   # the hand-off this tap made, so no other one is drawn under it
            after.append("handed:" + mid[5:-2] + ("#" + hid if hid else ""))
        if said:
            after.append("said:" + said["draft"])
        state["replies"] = [*state["replies"], {"id": rid, "conv": conv, "at": at, "text": label, "before": before,
                                                "after": after}][-talkchat.LOCAL_KEPT:]
        if said:
            state["said"] = [*state["said"], {"id": "said:" + said["draft"], "conv": conv, "at": at, "text": said["text"],
                                              "note": said["note"], "buttons": said["buttons"], "change": said.get("change", "")}][-talkchat.LOCAL_KEPT:]
        self._write(state)
        return rid
