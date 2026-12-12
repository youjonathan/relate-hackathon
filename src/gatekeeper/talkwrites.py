"""The talk box on the page (docs/app-writes.md): the routes `GET /api/talk`, `GET /api/talk/<id>`,
`POST /api/talk`, `POST /api/talk/<id>/handout` and `POST /api/talk/<id>/message`, served only while the switch
`talk` is on (pageserver.py answers them like an unknown address otherwise).

A question is answered on a background thread: the facts and the product state are read in the request, so
the thread never touches the page's read-only connection. Each turn is first a file `DIR/talk/<id>.json`
(written whole and moved into place, the question in plain text, this laptop only); a drafted change is saved
as a Notes suggestion file with `kind` `talk`, so Talk opens it as it opens any suggestion; the turn is
then recorded through the running gatekeeper (`talkrecords.record_turn`), and when it cannot be it stays on
this laptop with the plain reason. The page shows the turns in the graph together with this laptop's own.
Nothing here confirms a change, and no key is ever in a file or an answer.
"""

import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import assistant, claudecheck, client, decided, handout, hooks, invitetalk, research, switches, talk, talklookback, talkrecords, talkrun
from .appwrites import STOPPED, WriteError
from .schema import ITEM_ID
from .pagedata import PageDataError

TURN_ID = re.compile(r"talkturn-[a-z0-9][a-z0-9-]{0,40}-[0-9a-f]{16}")
TURNS_AT_ONCE = 3   # turns being answered in one server process; more would only spend the key
NO_KEY = ("Claude Code on this laptop is not signed in (open Terminal, run claude once "
          "and sign in)")
FAILED = "Something went wrong while answering. Try again."
CANNOT_CHECK = "This laptop could not check whether it may share talk turns."
# refused in any turn, in the text as typed (before the strip): C0 controls but the newline (ordinary messages may run over
# lines), DEL, C1, the line and paragraph separators and the bidi marks
_REFUSED = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\u200e\u200f\u202a-\u202e\u2066-\u2069]")
BROKEN = "The question holds a character that cannot be kept."
OFFER_USED = "this turn has no handout offer that is still open"
NOT_HELPER_TURN = "that is not a question an agent asked the team"
HELPER_ANSWERED = "that question has been answered already"
NO_MESSAGE_OFFER = "this turn has no message offer that is still open"
DECIDED_FAILED = "All-Nighter's choice could not be written down."
BAD_WORDS = "the words must be 1 to {} characters, with no character that cannot be kept"
QUOTE_TEXT_MAX = 2000
ASKED_REASON_MAX = 200   # the characters of a turn's question kept in the reason of a change drafted from it
PICKED_MAX = 6
NO_RESEARCH_START = "Research didn't start: {why}"   # stand-in words (picks page)
NO_WRITEUP_START = "The write-up could not be started: {why}"   # stand-in words (picks page)
VIEW_WORDS_MAX = 500   # the characters of a person's message kept as their view of a quoted passage
NO_QUOTE = "The quote could not be kept: {why}"   # stand-in words (picks page)
NO_WRITEUP = "this turn has no comparison that can still be written up"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TalkWrites:
    def __init__(self, copy_dir, person: str | None, data, writes, crew=None):
        self.root = Path(copy_dir)
        self.person = person
        self.data = data
        self.writes = writes   # AppWrites: the suggestion files are saved through it
        self.crew = crew   # CrewWrites: research asked in Talk starts through it (`start_from_talk`); one is made when not given
        self._busy: set[str] = set()   # turn ids whose answer is being written in this process
        self._handing: set[str] = set()   # turn ids whose handout is being recorded in this process
        self._sending: set[str] = set()   # turn ids whose message is being recorded in this process
        self._given: dict[str, dict] = {}   # helper turn id -> the answer this server just recorded (the reader follows `up` a moment late)
        self.notes = None   # the page server's Notes writer (noteswrites.py), set by `make_server`
        self._lock = threading.Lock()

    def _crew(self):
        """The `CrewWrites` research asked in Talk goes through: the one given, else one for this copy, made once."""
        if self.crew is None:
            from .crewwrites import CrewWrites
            self.crew = CrewWrites(self.root, self.person)
        return self.crew

    # ---- this laptop's own turn files ---------------------------------------------------------

    def _path(self, turn_id) -> Path:
        if not isinstance(turn_id, str) or not TURN_ID.fullmatch(turn_id):
            raise WriteError(404, "there is no such turn")
        return self.root / "talk" / f"{turn_id}.json"

    def _save(self, rec: dict) -> None:
        folder = self.root / "talk"
        folder.mkdir(exist_ok=True)
        final = folder / f"{rec['id']}.json"
        tmp = folder / f".{rec['id']}.{secrets.token_hex(4)}.tmp"
        try:
            tmp.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, final)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def _read(self, path: Path, was_running: bool):
        """The saved turn, or None when the file cannot be read; a turn still "writing" that no running
        call owns is reported failed."""
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(rec, dict) or rec.get("id") != path.stem:
            return None
        if rec.get("status") == "writing" and not was_running:
            rec = {**rec, "status": "failed", "reason": STOPPED}
        return rec

    def _locals(self) -> list[dict]:
        folder = self.root / "talk"
        files = sorted(folder.glob("talkturn-*.json")) if folder.is_dir() else []
        with self._lock:   # who is running is asked BEFORE the files are read, as for suggestions
            running = set(self._busy)
        out = [self._read(p, p.stem in running) for p in files]
        return [r for r in out if r is not None]

    # ---- the shape a turn is served in --------------------------------------------------------

    def _message_shown(self, rec: dict, sent: dict | None):
        """The turn's sent message, `{"id", "agent", "name", "words", "by", "heard_at", "said_back"}`: the one in the
        graph (on every laptop), else the one this laptop's file says it recorded, else None."""
        if sent is not None:
            return {"id": sent["id"], "agent": sent["agent"], "name": sent["agent_name"], "words": sent["words"],
                    "by": sent["by"], "heard_at": sent["heard_at"], "said_back": sent["said_back"]}
        own = rec.get("message")
        return {**own, "heard_at": None, "said_back": None} if isinstance(own, dict) else None

    def _shown(self, rec: dict, shared: bool, reason: str, sent: dict | None = None) -> dict:
        shown = self._shown_turn(rec, shared, reason, sent)
        if switches.is_on("video", self.root):   # the offer of a check of the team's video, while the switch is on
            shown["video_offer"] = rec.get("video_offer") if rec.get("status") == "ready" else None
        return shown

    def _shown_turn(self, rec: dict, shared: bool, reason: str, sent: dict | None = None) -> dict:
        message = self._message_shown(rec, sent)
        return {"id": rec["id"], "at": rec.get("at", ""), "by": rec.get("by", ""), "asked": rec.get("asked", ""),
                "status": rec.get("status", "failed"), "reason": rec.get("reason", ""),
                "answered": bool(rec.get("answered")), "sentences": rec.get("sentences", []),
                "rests_on": rec.get("rests_on", []), "drafted": rec.get("drafted", ""),
                "draft": rec.get("draft"), "draft_problem": rec.get("draft_problem", ""),
                "offer": None if rec.get("handout") else rec.get("offer"), "handout": rec.get("handout"),
                "message_offer": None if message else rec.get("message_offer"), "message": message,
                "offers_held_back": bool(rec.get("offers_held_back")),
                "team_call": rec.get("team_call") if rec.get("status") == "ready" else None,
                "decided": rec.get("decided") if rec.get("status") == "ready" else None,
                "decided_problem": str(rec.get("decided_problem") or "") if rec.get("status") == "ready" else "",
                "kind": rec.get("kind", "asked"), "for": rec.get("for", []),
                "version": rec.get("version", ""), "shared": shared, "shared_reason": reason,
                "mine": rec.get("by") == self.person,
                "became": sorted(set(rec.get("became") or [])),
                "quote": rec.get("quote"), "research": rec.get("research"),
                "research_problem": str(rec.get("research_problem") or ""), "writeup": bool(rec.get("writeup"))}

    def _graph_turn(self, t: dict, sent: dict | None = None) -> dict:
        rec = {"id": t["id"], "at": t["at"], "by": t["by"], "asked": t["asked"], "status": "ready",
               "answered": t["answered"], "sentences": t["sentences"], "rests_on": t["rests_on"],
               "drafted": t["drafted"], "version": t["version"], "kind": t["kind"], "for": t["for"],
               "became": t.get("became", [])}
        return self._shown(rec, True, "", sent)

    def _sent_by_turn(self) -> dict:
        """The messages in the graph by the turn they were asked in (the first sent for a turn)."""
        out: dict[str, dict] = {}
        for m in talkrecords.messages_sent(self.data):
            if m["turn"]:
                out.setdefault(m["turn"], m)
        return out

    def _turns(self, limit: int = 50) -> tuple[list[dict], str]:
        """(every turn in the graph and this laptop's own turns not in it, oldest first; the coverage line)."""
        graph, coverage = talkrecords.read_turns(self.data, limit)
        mine = {r["id"]: r for r in self._locals()}
        sent = self._sent_by_turn()
        out, ids = [], set()
        for t in graph:
            own = mine.get(t["id"])
            ids.add(t["id"])
            # this laptop's own file says what the turn is and who it is for; a read of the graph a moment behind
            # the record must not show a half-linked turn
            out.append(self._shown({"kind": t["kind"], "for": t["for"], **own,
                                "became": [*t.get("became", []), *(own.get("became") or [])]}, True, "", sent.get(t["id"]))
                       if own else self._graph_turn(t, sent.get(t["id"])))
        kept = 0
        for rec in mine.values():
            if rec["id"] in ids:
                continue
            shared = rec.get("shared") is True
            if rec.get("status") == "ready" and not shared:
                kept += 1
            out.append(self._shown(rec, shared, str(rec.get("shared_reason", "")), sent.get(rec["id"])))
        quotes = talkrecords.read_quotes(self.data)   # what the graph holds of each turn's quoted passage, for every laptop's turns
        for t in out:
            if quotes.get(t["id"]) and not (t.get("quote") or {}).get("words"):
                t["quote"] = {**(t.get("quote") or {}), **quotes[t["id"]]}
        out.sort(key=lambda t: (t["at"], mine[t["id"]].get("ns", 0) if t["id"] in mine else 0, t["id"]))   # turns asked in one second keep their order
        if kept:
            coverage += f", {kept} kept on this laptop only"
        return out, coverage

    # ---- the reads ----------------------------------------------------------------------------

    def list_turns(self) -> tuple[int, dict]:
        try:
            can, why = talkrecords.may_record(self.root)
        except Exception:
            can, why = False, CANNOT_CHECK
        turns, coverage = self._turns()
        try:
            self._mark_changed(turns)
        except talk.SortingBusy as e:
            raise WriteError(503, str(e)) from None
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        try:
            has_plan = bool(self.data.changes()["changes"])
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        try:
            handouts = self._handouts()
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        return 200, {"ok": True, "person": self.person, "source": assistant.source() if assistant.connected() else "none",
                     "can_share": can, "why_not_shared": why, "has_plan": has_plan, "turns": turns,
                     "handouts": handouts, "coverage": coverage}

    def _mark_changed(self, turns: list[dict]) -> None:
        """Give each turn `changed`: the lines it rested on that have changed since (`talk.changed_since`), worked
        out against the facts as they are now, built once. Reads only."""
        for t in turns:
            t["changed"] = []
        ready = [t for t in turns if t["status"] == "ready" and t["rests_on"]]
        if not ready:
            return
        now = talk.facts(self.data, [], talk.handout_context(self.data))
        for t in ready:
            t["changed"] = talk.changed_since(t, now)

    def _handouts(self) -> list[dict]:
        """Who has which part: the handouts in force for the parts of the plan now, by part name."""
        ctx = talk.handout_context(self.data)
        return [{"part": part, "name": ctx["parts"][part], "laptop": e["laptop"], "by": e["by"], "why": e["why"],
                 "at": e["at"]} for part, e in sorted(ctx["current"].items(), key=lambda kv: (ctx["parts"].get(kv[0], ""), kv[0]))
                if part in ctx["parts"]]

    def get_turn(self, turn_id: str) -> tuple[int, dict]:
        path = self._path(turn_id)
        with self._lock:
            running = turn_id in self._busy
        rec = self._read(path, running) if path.is_file() else None
        turns = talkrecords.read_turns(self.data, 10 ** 6)[0]
        sent = self._sent_by_turn()
        if rec is not None:
            graph = {t["id"]: t for t in turns}
            shared = rec.get("shared") is True or turn_id in graph
            if turn_id in graph:
                rec = {"kind": graph[turn_id]["kind"], "for": graph[turn_id]["for"], **rec}
            return 200, self._shown(rec, shared, "" if shared else str(rec.get("shared_reason", "")),
                                    sent.get(turn_id))
        for t in turns:
            if t["id"] == turn_id:
                return 200, self._graph_turn(t, sent.get(turn_id))
        raise WriteError(404, "there is no such turn")

    # ---- asking -------------------------------------------------------------------------------

    def ask(self, body: dict) -> tuple[int, dict]:
        """`POST /api/talk`: save the turn as writing, answer 202, and answer on a background thread."""
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it asks for nobody")
        unknown = sorted(set(body) - {"asked", "everyone", "quote", "picked"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the fields are asked, everyone, quote and picked")
        asked = body.get("asked")
        if not isinstance(asked, str):
            raise WriteError(400, "give asked, as text")
        everyone = body.get("everyone", False)
        if not isinstance(everyone, bool):
            raise WriteError(400, "everyone is true or false")
        quote, picked = self._check_quote(body.get("quote")), self._check_picked(body.get("picked"))
        if not quote and not picked:   # the words may answer a question waiting in this conversation: then they do what its tap does
            try:
                said = self._check_asked(asked)
            except WriteError:
                said = None   # the refusals are made below, as for any turn
            typed = getattr(self, "typed_reply", None)   # set by `TalkChatWrites`, which reads the conversation's questions
            if said is not None and typed is not None and (rid := typed(said, everyone)) is not None:
                return 202, {"ok": True, "id": rid, "replied": True}
        if switches.is_on("invite", self.root) and switches.is_on("invite_talk", self.root) and invitetalk.parse(asked) is not None:
            self._check_asked(asked)   # an invite turn gets the refusals any turn gets, before the program answers it
            kept = self._invite_turn(asked)
            if kept is not None:
                return kept
        kept = talkrun.turn(self, asked)   # the switch `orchestrator_decides`: a message that is wholly a command is done by the program
        if kept is not None:
            return kept
        if not assistant.connected():
            raise WriteError(503, claudecheck.not_connected_words(NO_KEY))
        asked = self._check_asked(asked)
        name = client.copy_name(self.root)
        if name is None:
            raise WriteError(503, "this folder is not a full copy, so nothing can be asked")
        with self._lock:
            if len(self._busy) >= TURNS_AT_ONCE:
                raise WriteError(429, "questions are already being answered; wait for one to finish and "
                                      "try again")
        try:
            earlier, _ = self._turns()
            ready = [t for t in earlier if t["status"] == "ready"]
            now = talk._current(self.data.changes()["changes"])
            ctx = talk.handout_context(self.data) if now else None
            facts = talk.facts(self.data, ready, ctx)
            state = talk.state_for(self.data)
            # the team's shared turns in the graph, read here so the thread never touches the connection
            lookback = talklookback.Lookback(talkrecords.read_turns(self.data, 10 ** 6)[0],
                                             ctx["parts"] if ctx else {},
                                             skip={f["item"] for f in facts if f["kind"] == "TalkTurn"})
            shelf = self._shelf(quote, picked)
        except talk.SortingBusy as e:
            raise WriteError(503, str(e)) from None
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        version = now[0]["id"] if now else ""
        at = _now()
        rec = {"id": talkrecords.turn_id(name), "at": at, "by": self.person, "asked": asked, "status": "writing",
               "ns": time.time_ns(), "everyone": everyone}
        if quote:
            rec["quote"] = {**quote, "by": self.person, "words": ""}
        if picked:
            rec["picked"] = picked
        with self._lock:
            if len(self._busy) >= TURNS_AT_ONCE:
                raise WriteError(429, "questions are already being answered; wait for one to finish and "
                                      "try again")
            try:
                self._save(rec)
            except OSError:
                raise WriteError(500, "the turn could not be written to the talk folder") from None
            self._busy.add(rec["id"])
        threading.Thread(target=self._answer, args=(rec, facts, state, version, ctx, lookback, shelf), daemon=True).start()
        return 202, {"ok": True, "id": rec["id"]}

    @staticmethod
    def _check_quote(q) -> dict | None:
        """The passage a person quoted into their message (`{"report", "section", "start", "end", "text"}`, docs/research-shelf.md
        `relate:talk-quote`), or None when there is none; WriteError for one that is not well formed."""
        if q is None:
            return None
        bad = WriteError(400, "quote is {report, section, start, end, text}: two ids, two whole numbers and the passage")
        if not isinstance(q, dict) or set(q) != {"report", "section", "start", "end", "text"}:
            raise bad
        ok = (all(isinstance(q[k], str) and ITEM_ID.fullmatch(q[k]) for k in ("report", "section"))
              and all(isinstance(q[k], int) and not isinstance(q[k], bool) and q[k] >= 0 for k in ("start", "end"))
              and q["start"] <= q["end"] and isinstance(q["text"], str))
        if not ok:
            raise bad
        text = q["text"].strip()
        if not text or len(text) > QUOTE_TEXT_MAX or assistant._broken(text) or talkrecords._BAD_CHAR.search(text):
            raise WriteError(422, f"the quoted passage must be 1 to {QUOTE_TEXT_MAX} characters, with no character that cannot be kept")
        return {**q, "text": text}

    @staticmethod
    def _check_picked(ids) -> list[str]:
        """The reports a person picked on the shelf (`relate:talk-pick`), at most `PICKED_MAX`, each once."""
        if ids is None:
            return []
        if (not isinstance(ids, list) or not all(isinstance(i, str) and ITEM_ID.fullmatch(i) for i in ids)
                or len(set(ids)) > PICKED_MAX):
            raise WriteError(400, f"picked is a list of at most {PICKED_MAX} report ids")
        return list(dict.fromkeys(ids))

    def _shelf(self, quote, picked) -> dict | None:
        """The research the answer may ask for (`{"reports": [...]}`, `talk.shelf_reports`), or None when the switch
        `research` is off or this copy's kinds have no shelf. The reports a person quoted or picked are always in it."""
        try:
            if not switches.is_on("research", self.root) or not talkrecords.shelf_kinds_allow(research._kinds_in_force(self.root)):
                return None
        except Exception:
            return None
        return {"reports": talk.shelf_reports(self.data, [*picked, *([quote["report"]] if quote else [])])}

    @staticmethod
    def _asked_with(asked: str, rec: dict, shelf: dict | None) -> str:
        """The words the model reads: the person's own, after the passage they quoted and the reports they picked."""
        titles = {r["id"]: r["title"] for r in (shelf or {}).get("reports", [])}
        lines = []
        q = rec.get("quote")
        if q:
            lines.append(f'The person quotes this passage from the report "{titles.get(q["report"], "a report")}": “{q["text"]}”')
        if rec.get("picked"):
            lines.append("The person picked these reports: " + ", ".join(f'"{titles.get(i, i)}"' for i in rec["picked"]))
        return "\n".join([*lines, asked])

    @staticmethod
    def _check_asked(asked: str) -> str:
        """The refusals every turn gets (control characters, nothing asked, too long); answers the text stripped."""
        if assistant._broken(asked) or _REFUSED.search(asked):
            raise WriteError(422, BROKEN)
        asked = asked.strip()
        if not asked:
            raise WriteError(422, "there is nothing asked")
        if len(asked) > talk.TALK["asked_max_chars"]:
            raise WriteError(422, f"the question is longer than {talk.TALK['asked_max_chars']} characters")
        return asked

    def _invite_turn(self, asked: str) -> tuple[int, dict] | None:
        """The switch `invite_talk`: an invite request (`invitetalk.answer`) is answered with the program's own words, with no
        model call and no key, and saved as a finished turn the way a model's is (one sentence, no facts, nothing drafted).
        None when it is not an invite request."""
        made = invitetalk.answer(self.root, self.person, asked)
        if made is None:
            return None
        name = client.copy_name(self.root)
        if name is None:
            raise WriteError(503, "this folder is not a full copy, so nothing can be asked")
        rec = {"id": talkrecords.turn_id(name), "at": _now(), "by": self.person, "asked": asked.strip(),
               "status": "ready", "reason": "", "ns": time.time_ns(), "everyone": False, "answered": True,
               "sentences": [{"text": made["answer"], "rests": []}], "rests_on": [], "drafted": "", "draft": None,
               "draft_problem": "", "offers_held_back": False, "version": "", "shared": False, "shared_reason": "",
               "team_call": None, "decided": None, "decided_problem": "", "kind": "asked", "for": [self.person]}
        try:
            self._save(rec)
        except OSError:
            raise WriteError(500, "the turn could not be written to the talk folder") from None
        return 202, {"ok": True, "id": rec["id"]}

    def _answer(self, rec: dict, facts: list, state, version: str, ctx=None, lookback=None, shelf=None) -> None:
        """The background work: ask, check, save a drafted change, record, save the end state."""
        try:
            try:
                done = self._finish(rec, facts, state, version, ctx, lookback, shelf)
            except (talk.TalkError, talkrecords.TalkRecordError) as e:
                done = {**rec, "status": "failed", "reason": str(e)}
            except Exception as e:  # never leave a turn "writing"; the message may not be safe
                print(f"talk turn {rec['id']} failed: {type(e).__name__}", flush=True)
                done = {**rec, "status": "failed", "reason": FAILED}
            key = assistant._key()
            if key and key in json.dumps(done):
                done = {**rec, "status": "failed", "reason": FAILED}
            try:
                self._save(done)
            except OSError:
                print(f"talk turn {rec['id']} could not be saved", flush=True)
            if self.notes is not None:
                self.notes.queue(done)   # a Team turn that was recorded feeds the Notes page (docs/notes.md)
        finally:
            with self._lock:
                self._busy.discard(rec["id"])

    def _finish(self, rec: dict, facts: list, state, version: str, ctx=None, lookback=None, shelf=None) -> dict:
        asked = rec["asked"]
        said = self._asked_with(asked, rec, shelf)   # what the model reads; the turn keeps the person's own words
        first = version == ""   # no plan at all: the box may draft a first one
        offers = {}
        if ctx and ctx["kinds"] and not first:
            offers.update(parts=sorted(ctx["parts"]), laptops=ctx["laptops"])
        if ctx and ctx["message_kinds"] and not first:
            offers.update(agents=sorted(ctx["agents"]))
        if not first:
            offers.update(questions=talk.questions_allowed(research._kinds_in_force(self.root), self.root),
                          idea=self._idea_id(), calls=talk.team_calls(self.data))
        if not first and switches.is_on("video", self.root):
            offers.update(video=True)   # the answer may offer a check of the team's video (docs/talk.md)
        if not first and shelf is not None:
            offers.update(research=shelf)   # the answer may ask for research, name reports and compare them (docs/talk.md)
        offers = offers or None
        raw, facts, looked = talk.ask_looking_back(said, facts, state, first, offers, lookback)
        checked = talk.validate_answer(raw, facts, state, said, first, offers, looked)
        checked = talk.offers_asked_for(checked, asked, ctx)
        turn = talk.to_turn(checked, facts, asked, rec["by"], version, rec["at"])
        by_id, order = {f["id"]: f for f in facts}, []
        for s in checked["sentences"]:
            order += [fid for fid in s["facts"] if fid not in order]
        done = {**rec, "status": "ready", "reason": "", "answered": turn["answered"],
                "sentences": turn["sentences"],
                "rests_on": [{**r, "read": by_id[fid]["read"]} for r, fid in zip(turn["rests_on"], order)],
                "drafted": turn["drafted"], "draft": None, "draft_problem": checked["draft_problem"],
                "offers_held_back": checked["offers_held_back"], "version": version, "shared": False, "shared_reason": "",
                "team_call": checked["team_call"], "decided": None, "decided_problem": ""}
        if checked["decided"] is not None:
            done["decided"], done["decided_problem"] = self._write_decided(checked["decided"])
        if checked["offer"] is not None:
            o = checked["offer"]
            line = (f"Hand “{ctx['parts'][o['part']]}” to {o['laptop']}'s laptop." if o["laptop"]
                    else f"Take “{ctx['parts'][o['part']]}” back from every laptop.")
            done["offer"] = {**o, "line": line}
        if checked.get("video"):
            from .video import talkbits
            done["video_offer"] = talkbits.newest_cut(self.root)
        if checked["message"] is not None:
            m = checked["message"]
            done["message_offer"] = {"agent": m["agent"], "name": ctx["agents"][m["agent"]]["name"], "words": m["words"]}
        if checked["change"] is not None or checked["plan"] is not None:
            done["draft"] = self._save_draft(rec, state, version, checked["change"] or checked["plan"], first,
                                           self._cited_earlier(checked, facts, looked, asked))
        parts = ctx["parts"] if ctx else {}
        mentioned = talk.mentions([asked, *(s["text"] for s in turn["sentences"])], parts)
        for_people = self._known_people(self._audience(rec, checked, done, ctx))
        done["for"], done["kind"] = for_people, "asked"
        try:
            talkrecords.record_turn(self.root, rec["id"], turn, rec["by"], kind="asked", for_people=for_people,
                                    mentions=mentioned)
            done["shared"] = True
            self._link_decided(rec["id"], done["decided"])
            self._research(done, checked.get("research"))
        except talkrecords.TalkRecordError as e:
            done["shared_reason"] = str(e)
        except Exception as e:
            print(f"talk turn {rec['id']} could not be recorded: {type(e).__name__}", flush=True)
            done["shared_reason"] = "The turn could not be recorded."
        return done

    def _research(self, done: dict, asked_for: dict | None) -> None:
        """After the turn is recorded: keep the quote the person sent (a `Quote` for the turn; their words when the answer
        takes the message as a judgment, kept as their view) and do what the answer asked of the research crew: start
        research (`CrewWrites.start_from_talk`, a follow-up when the message quotes a report passage or names a report) or
        keep the reports to compare. A refusal is kept as `research_problem`, one plain line shown under the answer."""
        kind = (asked_for or {}).get("kind")
        quote = done.get("quote")
        quote_id = None
        if quote:
            words = self._view_words(done["asked"]) if kind == "view" else ""
            try:
                quote_id = research.record_quote(self.root, done["by"], quote["section"], quote["start"], quote["end"],
                                                 quote["text"], words, done["id"])
                done["quote"] = {**quote, "id": quote_id, "words": words}
            except (NotImplementedError, research.ResearchError) as e:
                done["research_problem"] = NO_QUOTE.format(why=str(e))
        if kind == "ask":
            follows = asked_for["follows_up"] or (quote["report"] if quote else None)
            try:
                status, body = self._crew().start_from_talk(done["by"], asked_for["question"], done["id"], quote_id, follows or None)
                if isinstance(body, dict) and body.get("started") is False:   # the crew says why it did not start
                    done["research_problem"] = NO_RESEARCH_START.format(why=str(body.get("why") or "no reason was given"))
                else:
                    done["research"] = {"kind": "ask", "question": asked_for["question"], "follows_up": follows or ""}
            except WriteError as e:
                done["research_problem"] = NO_RESEARCH_START.format(why=str(e))
            except NotImplementedError as e:
                done["research_problem"] = NO_RESEARCH_START.format(why=str(e))
        elif kind == "compare":
            done["research"] = {"kind": "compare", "reports": asked_for["reports"]}

    @staticmethod
    def _view_words(asked: str) -> str:
        """The message a person sent with a quoted passage, kept as their view: on one line, cut at a word with "…" so that
        it is at most `VIEW_WORDS_MAX` characters."""
        one = " ".join(str(asked).split())
        if len(one) <= VIEW_WORDS_MAX:
            return one
        cut = one[:VIEW_WORDS_MAX - 1]
        if one[VIEW_WORDS_MAX - 1] != " " and " " in cut:   # not in the middle of a word
            cut = cut.rsplit(" ", 1)[0]
        return cut.rstrip() + "…"

    def write_up(self, turn_id: str) -> tuple[int, dict]:
        """The tap on "Write this up as a report on the shelf": `CrewWrites.compare_writeup` for the reports this turn
        compared. Once only; 409 when the turn compared nothing or was written up already; 422 with the crew's own reason."""
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it asks for nobody")
        with self._lock:
            rec = self._read(self._path(turn_id), False) if self._path(turn_id).is_file() else None
            r = (rec or {}).get("research")
            if (rec is None or rec.get("by") != self.person or not isinstance(r, dict) or r.get("kind") != "compare"
                    or rec.get("writeup")):
                raise WriteError(409, NO_WRITEUP)
            try:
                status, body = self._crew().compare_writeup(self.person, list(r["reports"]), turn_id)
            except NotImplementedError as e:
                raise WriteError(422, NO_WRITEUP_START.format(why=str(e))) from None
            self._save({**rec, "writeup": True})
        return status, body

    def _link_decided(self, turn_id: str, decided_: dict | None) -> None:
        """`DECIDED_IN` from the line the talk box just decided to this turn. The line's id is worked out from the
        agent and the cleaned words (`hooks.decided_item_id`), the same way `decided.record` works it out, so it is
        found without reading `decided.py`'s return. Nothing is said when the kinds or slip lack the link."""
        if not decided_ or not talkrecords.may_link(self.root)[0]:
            return
        try:
            name = client.copy_name(self.root)
            chose, why, over = decided.clean_texts(decided_["chose"], decided_["why"], "")
            did = hooks.decided_item_id(name, f"agent-{name}-talkbox", decided.CHOICE, chose, why, over)
            talkrecords.record_link(self.root, "DECIDED_IN", did, turn_id)
        except Exception as e:   # a missing link never fails the turn
            print(f"talk turn {turn_id}: DECIDED_IN not written ({type(e).__name__})", flush=True)

    def note_version(self, turn_id, version) -> None:
        """Keep `version` (the id of a draft made from this turn's drafted change or question) in the turn's file
        under `became` (a list, this laptop only); the background check writes `LED_TO` once that version is in the graph. Nothing is
        kept for a turn that is not this laptop's own file."""
        if not isinstance(version, str) or not talkrecords.ITEM_ID.fullmatch(version):
            return
        try:
            path = self._path(turn_id)
        except WriteError:
            return
        with self._lock:
            rec = self._read(path, turn_id in self._busy) if path.is_file() else None
            if rec is None or rec.get("status") != "ready":
                return
            kept = list(rec.get("became") or [])
            if version in kept:
                return
            try:
                self._save({**rec, "became": [*kept, version]})
            except OSError:
                print(f"talk turn {turn_id}: the draft's version could not be kept", flush=True)

    def _idea_id(self) -> str:
        """The id of the idea whose current version the plan is now ("" when there is none or no id)."""
        try:
            now = talk._current(self.data.changes()["changes"])
        except PageDataError:
            return ""
        return str((now[0].get("idea_id") if now else "") or "")

    def _write_decided(self, kept: dict) -> tuple:
        """`(decided, problem)`: the line the talk box decided, written in the choice log as its own Agent with
        no click, as `{"chose", "why", "line"}` and ""; or None and one plain line when it could not be."""
        try:
            agent = decided.talkbox_agent(self.root)
            line = decided.record(self.root, agent, kept["chose"], kept["why"])
        except decided.DecidedError as e:
            return None, str(e)
        except Exception as e:
            print(f"talk box choice could not be written: {type(e).__name__}", flush=True)
            return None, DECIDED_FAILED
        return {"chose": kept["chose"], "why": kept["why"], "line": line}, ""

    def _audience(self, rec: dict, checked: dict, done: dict, ctx) -> list[str]:
        """Who the turn is for (`talk.audience`): the program's rule, never the model's."""
        offer = done.get("offer")
        people = self._people_of(offer["laptop"]) if offer and offer["laptop"] else []
        message = checked["message"]
        person = ctx["agents"][message["agent"]]["person"] if message and ctx else ""
        return talk.audience(rec["by"], bool(rec.get("everyone")), checked["change"] is not None
                             or checked["plan"] is not None, people, person)

    def _people_of(self, laptop: str) -> list[str]:
        """The people of a laptop: the persons whose installed person slip names that copy."""
        from .copy import Copy, load_slipbook
        try:
            book, _ = load_slipbook(Copy.open(self.root))
        except Exception:
            return []
        out = []
        for name in book.helpers():
            slip = book.current(name)
            if slip is not None and slip.is_person and slip.copy == laptop:
                out.append(name)
        return out

    def _known_people(self, names: list[str]) -> list[str]:
        """`names` that are a Person in the graph; the ones that are not are left out, as a turn's `ASKED`
        link is when its asker is not one."""
        if not names:
            return []
        try:
            ids = {hooks.named_id(self.root, "Person", n): n for n in names}
            found = research.read_items(self.root, list(ids))
        except Exception:
            return list(names)
        return [n for i, n in ids.items() if found.get(i, ("",))[0] == "Person"]

    @staticmethod
    def _cited_earlier(checked: dict, facts: list, looked: set, asked: str) -> str:
        """The words a drafted change is saved with: the question, and the TalkTurn lines (looked back or among
        the last turns) the answer cites under "Said earlier in the chat", so that the change shows where an
        old turn's words come from."""
        cited = [f["line"] for f in facts if f["kind"] == "TalkTurn"
                 and any(f["id"] in s["facts"] for s in checked["sentences"])]
        return asked + ("\n\nSaid earlier in the chat:\n" + "\n".join(cited) if cited else "")

    def _save_draft(self, rec: dict, state, version: str, change: dict, first: bool, pasted: str = "") -> dict:
        """The drafted change, or the drafted first plan (`first`, with no state and no version), as a Notes
        suggestion file of kind `talk`: {"id", "status", "first"}. The file keeps the whole question (`pasted`
        adds the old lines the answer cites)."""
        now = datetime.now(timezone.utc)
        sid = f"suggestion-{now:%Y%m%d%H%M%S}-{secrets.token_hex(4)}"
        self.writes._save_suggestion({
            "id": sid, "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "person": rec["by"], "version": version,
            "source": assistant.source(), "pasted": pasted or rec["asked"], "state": state, "status": "ready", "suggestion": change,
            "kind": "talk", "turn": rec["id"], "first": first})
        return {"id": sid, "status": "ready", "first": first}

    # ---- handing a part over ------------------------------------------------------------------

    def hand_over(self, turn_id: str, body: dict) -> tuple[int, dict]:
        """`POST /api/talk/<id>/handout`: record the turn's open offer as a Handout through the running
        gatekeeper, by the page server's person, replacing the one in force for that part. An optional
        `{"brief"}` is the person's edited brief (422 when over the limit); a taking back has none. The model records
        nothing; only this click does."""
        path = self._path(turn_id)
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it hands over for nobody")
        unknown = sorted(set(body) - {"brief"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the only field is brief")
        edited = None
        if "brief" in body:
            try:
                edited = handout.clean_brief(body["brief"])
            except handout.HandoutError as e:
                raise WriteError(422, str(e)) from None
        with self._lock:
            rec = self._read(path, turn_id in self._busy) if path.is_file() else None
            if rec is None:
                raise WriteError(404, "there is no such turn")
            offer = rec.get("offer")
            if rec.get("status") != "ready" or not isinstance(offer, dict) or rec.get("handout") or turn_id in self._handing:
                raise WriteError(409, OFFER_USED)
            self._handing.add(turn_id)
        brief = (edited if edited is not None else str(offer.get("brief") or "")) if offer["laptop"] else ""
        try:
            try:
                held = handout.current(self.data).get(offer["part"])
            except PageDataError as e:
                raise WriteError(503, f"the read-only server could not answer: {e}") from None
            why = f"Asked for in Talk: “{' '.join(rec.get('asked', '').split())[:ASKED_REASON_MAX]}”"
            try:
                hid = handout.record(self.root, offer["part"], offer["laptop"], why, by=self.person,
                                     replaces=held["handout"] if held else None, brief=brief)
            except handout.HandoutError as e:
                reason = str(e)
                code = 409 if "is not a part in the plan now" in reason or "is not a copy name" in reason else 503
                raise WriteError(code, reason) from None
            try:
                self._save({**rec, "handout": {"id": hid, "part": offer["part"], "laptop": offer["laptop"],
                                                "brief": brief}})
            except OSError:
                raise WriteError(500, "the handout was recorded but the turn could not be updated here") from None
            return 200, {"ok": True, "handout": hid}
        finally:
            with self._lock:
                self._handing.discard(turn_id)

    # ---- sending a message to a named agent -----------------------------------------------------

    def send_message(self, turn_id: str, body: dict) -> tuple[int, dict]:
        """`POST /api/talk/<id>/message {"words"}`: record the turn's open message offer, with the words as the
        person left them, through the running gatekeeper, by the page server's person. The model records
        nothing; only this click does."""
        path = self._path(turn_id)
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it sends for nobody")
        unknown = sorted(set(body) - {"words"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the field is words")
        words = body.get("words")
        if not isinstance(words, str):
            raise WriteError(400, "give words, as text")
        with self._lock:
            rec = self._read(path, turn_id in self._busy) if path.is_file() else None
            if rec is None:
                raise WriteError(404, "there is no such turn")
            offer = rec.get("message_offer")
            if (rec.get("status") != "ready" or not isinstance(offer, dict) or rec.get("message")
                    or turn_id in self._sending):
                raise WriteError(409, NO_MESSAGE_OFFER)
            words = words.strip()
            if not 1 <= len(words) <= talkrecords.WORDS_MAX or talkrecords._BAD_CHAR.search(words):
                raise WriteError(422, BAD_WORDS.format(talkrecords.WORDS_MAX))
            self._sending.add(turn_id)
        try:
            try:
                mid = talkrecords.record_message(self.root, offer["agent"], words, self.person, turn_id)
            except talkrecords.TalkRecordError as e:
                reason = str(e)
                raise WriteError(409 if "is not an agent in the plan" in reason else 503, reason) from None
            try:
                self._save({**rec, "message": {"id": mid, "agent": offer["agent"], "name": offer["name"],
                                               "words": words, "by": self.person}})
            except OSError:
                raise WriteError(500, "the message was recorded but the turn could not be updated here") from None
            return 200, {"ok": True, "message": mid}
        finally:
            with self._lock:
                self._sending.discard(turn_id)

    # ---- an agent's question to the team ----------------------------------------------------

    def helper_questions(self) -> list[dict]:
        """The helpers' questions with their answers, each `talkrecords.helper_questions`' shape; an answer this server
        has just recorded stands in until the reader shows it."""
        asks = talkrecords.helper_questions(self.data)
        with self._lock:
            for a in asks:
                if a["answer"] is not None:
                    self._given.pop(a["id"], None)
                elif a["id"] in self._given:
                    a["answer"] = self._given[a["id"]]
        return asks

    def answer_helper(self, turn_id: str, body: dict) -> tuple[int, dict]:
        """`POST /api/talk/<id>/answer {"words"}`: send the team's answer to the agent that asked the turn's question,
        as a message to that helper in that turn, through the running gatekeeper, by the page server's person. Only
        this click sends; 404 for a turn that is not a helper's question, 409 for one already answered, 422 for
        empty or bad words."""
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it sends for nobody")
        unknown = sorted(set(body) - {"words"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the field is words")
        words = body.get("words")
        if not isinstance(words, str):
            raise WriteError(400, "give words, as text")
        words = words.strip()
        if not 1 <= len(words) <= talkrecords.WORDS_MAX or talkrecords._BAD_CHAR.search(words):
            raise WriteError(422, BAD_WORDS.format(talkrecords.WORDS_MAX))
        try:
            ask = next((a for a in self.helper_questions() if a["id"] == turn_id), None)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        if ask is None:
            raise WriteError(404, NOT_HELPER_TURN)
        with self._lock:
            if ask["answer"] is not None or turn_id in self._sending or turn_id in self._given:
                raise WriteError(409, HELPER_ANSWERED)
            self._sending.add(turn_id)
        given = None
        try:
            try:
                mid = talkrecords.record_message(self.root, ask["agent"], words, self.person, turn_id)
            except talkrecords.TalkRecordError as e:
                reason = str(e)
                raise WriteError(409 if "is not an agent in the plan" in reason else 503, reason) from None
            given = {"id": mid, "at": _now(), "by": self.person, "words": words, "agent": ask["agent"],
                     "agent_name": ask["agent_name"], "turn": turn_id, "heard_at": None, "said_back": None}
            return 200, {"ok": True, "message": mid}
        finally:
            with self._lock:   # one section: the answer just recorded stands in, and the turn is free again
                if given is not None:
                    self._given[turn_id] = given
                self._sending.discard(turn_id)
