"""The talk box's heads-up when two parts touch (docs/talk.md): two pieces of work on different parts, taken by
different agents, that changed the same file. The program finds them from the record and tells both agents in fixed
words, with no person's click, and says it once in the team's conversation. The model never writes it, and a
heads-up asks no agent to do, stop or change anything.

`find(data)` reads the pairs (two read-only queries through the given `PageData`). `run_once(copy_dir, data)` records
what this laptop writes for each pair not yet recorded:
- to each agent that is this laptop's, a `Message` with `by` "" and an id worked out from the two works, the file and
  the agent;
- when the earlier of the two works is this laptop's, one `says` turn for everyone, resting on the two works, with an
  id worked out from the two works and the file; each message is `ASKED_IN` it once the turn is in this laptop's graph.
Writing again adds nothing. An agent is this laptop's when its id or its work's id starts with this copy's name (its
claims came from this copy), or when it works for a person whose installed person slip names this copy. An agent whose
`tool` is `talk box` is never part of a pair.

`Background` runs `run_once` every `INTERVAL` seconds for the page server while the switch is on."""

import json
import re
import threading
from pathlib import Path

from . import actions, client, talkrecords
from .hooks import sha16

TALK_BOX_TOOL = "talk box"
STOP_WAIT_SECONDS = 30   # how long `stop` waits for the background thread to end
INTERVAL = 30.0          # seconds between two checks of the page server's background run

# the fixed words: the message to an agent (`{mine}`, `{other}`, `{theirs}` and `{path}` are filled in) and the line
# in the team's conversation
MESSAGE_WORDS = ("Heads-up from the talk box: your part “{mine}” and {other}'s part “{theirs}” "
                 "both change {path}. Nothing is asked of you.")
SAYS_WORDS = "“{first}” ({first_agent}) and “{second}” ({second_agent}) both change {path}."
# how much of a part's title, an agent's name and a path the words keep, tried in this order until both fit
CUTS = ((60, 60, 150), (30, 30, 80), (16, 16, 40))

_TAKEN = ("MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) "
          "RETURN w.id AS work, w.at AS at, c.id AS part, c.title AS part_title, a.id AS agent, a.name AS agent_name, "
          "a.tool AS tool")
_CHANGED = "MATCH (w:Work)-[:CHANGED]->(f:File) RETURN w.id AS work, f.path AS path"
_WORKS_FOR = "MATCH (a:Agent)-[:WORKS_FOR]->(p:Person) RETURN a.id AS agent, p.name AS person"
_MESSAGES = ("MATCH (m:Message) OPTIONAL MATCH (m)-[:ASKED_IN]->(t:TalkTurn) "
             "RETURN m.id AS id, t.id AS turn")
_TURNS = "MATCH (t:TalkTurn) RETURN t.id AS id"


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _rows(data, statement: str) -> list[dict]:
    return data._read(lambda: data._rows(statement))


def _kinds_allow(data) -> bool:
    from . import research
    kinds = research._kinds_in_force(Path(data.root))
    return (all(k in kinds.fields for k in ("Work", "File", "Agent", "Choice"))
            and ("Work", "File") in kinds.links.get("CHANGED", ())
            and ("Agent", "Work") in kinds.links.get("TOOK", ())
            and ("Work", "Choice") in kinds.links.get("SERVES", ()))


def find(data) -> list[dict]:
    """Every pair of works that serve different parts, were taken by different agents and changed the same file
    (two queries through `data`'s read-only connection). Each is
    `{"file", "works": [earlier, later], "parts": [{"id", "title"}, {"id", "title"}],
    "agents": [{"id", "name"}, {"id", "name"}]}`, the lists in the order of the works; the earlier work is the one
    with the smaller (`at`, id). An agent whose `tool` is `talk box` is left out. Sorted by file and works. A copy
    whose kinds lack work, files or parts gives `[]`."""
    if not _kinds_allow(data):
        return []
    takers: dict[str, list[dict]] = {}
    for r in _rows(data, _TAKEN):
        if _text(r.get("tool")) == TALK_BOX_TOOL:
            continue
        takers.setdefault(_text(r["work"]), []).append(
            {"work": _text(r["work"]), "at": _text(r.get("at")), "part": _text(r["part"]),
             "part_title": _text(r.get("part_title")), "agent": _text(r["agent"]),
             "agent_name": _text(r.get("agent_name"))})
    by_file: dict[str, set[str]] = {}
    for r in _rows(data, _CHANGED):
        if _text(r["work"]) in takers:
            by_file.setdefault(_text(r["path"]), set()).add(_text(r["work"]))
    found, seen = [], set()
    for path in sorted(by_file):
        for w1 in sorted(by_file[path]):
            for w2 in sorted(by_file[path]):
                if w1 >= w2:
                    continue
                for a in takers[w1]:
                    for b in takers[w2]:
                        if a["part"] == b["part"] or a["agent"] == b["agent"]:
                            continue
                        first, second = sorted((a, b), key=lambda e: (e["at"], e["work"]))
                        key = (path, first["work"], second["work"], first["agent"], second["agent"])
                        if key in seen:
                            continue
                        seen.add(key)
                        found.append({"file": path,
                                      "works": [first["work"], second["work"]],
                                      "parts": [{"id": e["part"], "title": e["part_title"]} for e in (first, second)],
                                      "agents": [{"id": e["agent"], "name": e["agent_name"]} for e in (first, second)]})
    return found


# ---- the ids and the words --------------------------------------------------------------------

def turn_id(copy_name: str, pair: dict) -> str:
    """The `says` turn's id for a pair: `talkturn-<copy>-<16 hex of the two works and the file>`."""
    works = sorted(pair["works"])
    return f"{actions.id_prefix(talkrecords.KIND, copy_name)}{sha16('heads-up turn', works[0], works[1], pair['file'])}"


def message_id(copy_name: str, pair: dict, agent_id: str) -> str:
    """The message's id: `message-<copy>-<16 hex of the two works, the file and the agent>`."""
    works = sorted(pair["works"])
    return (f"{actions.id_prefix(talkrecords.MESSAGE, copy_name)}"
            f"{sha16('heads-up message', works[0], works[1], pair['file'], agent_id)}")


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", text)).strip()


def _short(text: str, limit: int) -> str:
    text = _one_line(text)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def words(pair: dict) -> dict:
    """The fixed words for a pair: `{"says": the line for the team's conversation, "messages": [the words to the
    first work's agent, the words to the second's]}`. A long title, name or path is cut so the lines fit the
    records' limits."""
    (pa, pb), (aa, ab) = ([_one_line(p["title"]) or p["id"] for p in pair["parts"]],
                          [_one_line(a["name"]) or a["id"] for a in pair["agents"]])
    for part_cut, agent_cut, path_cut in CUTS:
        path = _short(pair["file"], path_cut)
        ta, tb, na, nb = _short(pa, part_cut), _short(pb, part_cut), _short(aa, agent_cut), _short(ab, agent_cut)
        says = SAYS_WORDS.format(first=ta, first_agent=na, second=tb, second_agent=nb, path=path)
        to_a = MESSAGE_WORDS.format(mine=ta, other=nb, theirs=tb, path=path)
        to_b = MESSAGE_WORDS.format(mine=tb, other=na, theirs=ta, path=path)
        if len(says) <= talkrecords.SENTENCE_MAX and max(len(to_a), len(to_b)) <= talkrecords.WORDS_MAX:
            break
    return {"says": says, "messages": [to_a, to_b]}


# ---- whose agent it is ------------------------------------------------------------------------

def _people_of(copy: Path, name: str) -> set[str]:
    """The names of the persons whose installed person slip names this copy."""
    from .copy import Copy, load_slipbook
    book, _ = load_slipbook(Copy.open(copy))
    return {h for h in book.helpers() if (s := book.current(h)) is not None and s.is_person and s.copy == name}


def _is_ours(name: str, agent: str, work: str, works_for: dict[str, set[str]], people: set[str]) -> bool:
    return (actions.is_own_id("Agent", name, agent) or actions.is_own_id("Work", name, work)
            or bool(works_for.get(agent, set()) & people))


# ---- recording --------------------------------------------------------------------------------

def run_once(copy_dir, data) -> list[str]:
    """Record, for each pair `find` gives that is not yet recorded, this laptop's part of the heads-up (see the
    top of this file). Returns one plain line for each thing recorded (`[]` when nothing was); running it again
    adds nothing. Raises `TalkRecordError` with one plain line when a record could not be made (the other pairs are
    still tried) or when pairs wait and this copy cannot record them."""
    copy = Path(copy_dir)
    pairs = find(data)
    if not pairs:
        return []
    name = client.copy_name(copy)
    if name is None:
        raise talkrecords.TalkRecordError(f"{copy} is not a copy folder")
    for may in (talkrecords.may_send, talkrecords.may_record):
        ok, why = may(copy)
        if not ok:
            raise talkrecords.TalkRecordError(why)
    people = _people_of(copy, name)
    works_for: dict[str, set[str]] = {}
    for r in _rows(data, _WORKS_FOR):
        works_for.setdefault(_text(r["agent"]), set()).add(_text(r["person"]))
    messages = {_text(r["id"]): _text(r.get("turn")) for r in _rows(data, _MESSAGES)}
    turns = {_text(r["id"]) for r in _rows(data, _TURNS)}
    lines, problems = [], []
    for pair in pairs:
        text = words(pair)
        suffix = turn_id(name, pair).rsplit("-", 1)[1]
        here = turn_id(name, pair)
        try:
            if here not in turns and _is_ours(name, pair["agents"][0]["id"], pair["works"][0], works_for, people):
                turn = {"at": _now(), "by": "", "asked": "", "answered": True,
                        "sentences": [{"text": text["says"], "rests": [0, 1]}],
                        "rests_on": [{"kind": "Work", "item": pair["works"][i],
                                      "line": _short(f"{pair['agents'][i]['name'] or pair['agents'][i]['id']} took the "
                                                     f"work on “{pair['parts'][i]['title']}”.",
                                                     talkrecords.LINE_MAX)} for i in (0, 1)],
                        "drafted": "", "version": ""}
                talkrecords.record_turn(copy, here, turn, "", kind="says")
                turns.add(here)
                lines.append(f"Told the team that {pair['agents'][0]['name'] or pair['agents'][0]['id']} and "
                             f"{pair['agents'][1]['name'] or pair['agents'][1]['id']} both change {pair['file']}")
        except talkrecords.TalkRecordError as e:
            problems.append(str(e))
        shown = next((t for t in sorted(turns) if t.rsplit("-", 1)[-1] == suffix and t.startswith("talkturn-")), None)
        for i in (0, 1):
            agent = pair["agents"][i]
            mid = message_id(name, pair, agent["id"])
            if not _is_ours(name, agent["id"], pair["works"][i], works_for, people):
                continue
            if mid in messages and (messages[mid] or not shown):
                continue
            try:
                talkrecords.record_heads_up(copy, agent["id"], text["messages"][i], mid, shown)
            except talkrecords.TalkRecordError as e:
                problems.append(str(e))
                continue
            messages[mid] = shown or ""
            lines.append(f"Told {agent['name'] or agent['id']} that its part touches {pair['file']} ({mid})")
    if problems:
        raise talkrecords.TalkRecordError(problems[0])
    return lines


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the link from a turn to the change it became ---------------------------------------------

_LED_TO = "MATCH (t:TalkTurn)-[:LED_TO]->(v:Version) RETURN t.id AS turn, v.id AS version"
_VERSIONS = "MATCH (v:Version) RETURN v.id AS id"


def link_became(copy_dir, data) -> list[str]:
    """Write `LED_TO` from each turn this copy recorded to the version a person confirmed from what the turn
    drafted. The page server keeps each draft's version id in the turn's file (`became`, `TalkWrites.note_version`);
    a version that is in the graph and not yet linked gets its link. Only this copy writes a turn's link (the turn's id
    starts with this copy's prefix), so two copies never write it twice. Nothing is written, and nothing said, when
    the kinds or the slip lack the link or no turn waits. Returns one plain line for each link made."""
    copy = Path(copy_dir)
    folder = copy / "talk"
    name = client.copy_name(copy)
    if name is None or not folder.is_dir():
        return []
    prefix = actions.id_prefix(talkrecords.KIND, name)
    waiting = {}
    for path in sorted(folder.glob(f"{prefix}*.json")):
        if not actions.is_own_id(talkrecords.KIND, name, path.stem):   # not `talkturn-<name>-2-…`, another copy's
            continue
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        kept = rec.get("became") if isinstance(rec, dict) and rec.get("id") == path.stem else None
        if isinstance(kept, list) and kept:
            waiting[path.stem] = [v for v in kept if isinstance(v, str)]
    if not waiting or not talkrecords.may_link(copy)[0]:
        return []
    have = {(_text(r["turn"]), _text(r["version"])) for r in _rows(data, _LED_TO)}
    versions = {_text(r["id"]) for r in _rows(data, _VERSIONS)}
    turns = {_text(r["id"]) for r in _rows(data, _TURNS)}
    lines = []
    for turn, kept in waiting.items():
        for version in kept:
            if turn in turns and version in versions and (turn, version) not in have:
                if talkrecords.record_link(copy, "LED_TO", turn, version):
                    lines.append(f"Linked talk turn {turn} to the change {version} it became")
    return lines


# ---- the page server's background check -------------------------------------------------------

class Background:
    """Runs `run_once` every `INTERVAL` seconds in a thread of its own while `switch_on()` is true, there is a
    person and `up` answers. It reads the graph through a `PageData` of its own (opened on the first check, so no
    other request shares its connection). A failure is logged in one plain line (a line that repeats is logged
    once) and the check carries on; `stop` ends the thread and closes what it opened."""

    def __init__(self, copy_dir, person, switch_on, log=print):
        self.copy = Path(copy_dir)
        self.person = person
        self.switch_on = switch_on
        self.log = log
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._data = None
        self._last = ""

    def start(self) -> None:
        if self.person is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="talk-box heads-up")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=STOP_WAIT_SECONDS)
            self._thread = None
        self._close()

    def _close(self) -> None:
        data, self._data = self._data, None
        if data is not None:
            try:
                data.close()
            except Exception:
                pass

    def _loop(self) -> None:
        while not self._stop.wait(INTERVAL):
            self.check()

    def check(self) -> list[str]:
        """One check now (the loop's body): nothing at all unless the switch is on, `up` answers and a person is
        set; the plain lines recorded."""
        if self.person is None or not self.switch_on() or not self._up():
            return []
        from .pagedata import PageData
        try:
            if self._data is None:
                self._data = PageData(self.copy)
            lines = run_once(self.copy, self._data)
            lines += link_became(self.copy, self._data)
            self._last = ""
            return lines
        except talkrecords.TalkRecordError as e:
            self._complain(str(e))
        except Exception as e:  # the check must never stop; the message may not be safe to show
            self._close()
            self._complain(f"the heads-up check could not run ({type(e).__name__})")
        return []

    def _up(self) -> bool:
        try:
            return bool(client.call(self.copy, {"op": "ping"}).get("ok"))
        except (client.GatekeeperDown, client.NoAnswer):
            return False

    def _complain(self, reason: str) -> None:
        line = f"talk box heads-up: {reason}"
        if line != self._last:
            self._last = line
            self.log(line)
