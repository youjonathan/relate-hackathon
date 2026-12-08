"""Room readings in the plan and in Talk (docs/room.md, "In the plan" and "In Talk"): `up`'s tick writes one `Room` per tool
through the gatekeeper, only when a reading changes; `PageData.rooms()` and `GET /api/room` read the newest per laptop and
tool; "Who takes <part>?" orders its helpers by room. The readers are stand-ins (builder A's `room.py`); no real
`~/.codex` or `~/.claude` is read."""

import pytest

from gatekeeper import always_on, hooks, keys, room, sorting, talkchat
from gatekeeper.always_on import AlwaysOn
from gatekeeper.copy import Copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper
from test_changes import L, World
from test_research_notes import helper_slip_text
from test_talk_chat import fullpage, full, reply, feed, by_id  # noqa: F401
from test_talk_routes import Live, standin  # noqa: F401
from test_talk_records import world as talk_world  # noqa: F401

NEWEST = ("MATCH (a:Agent)-[:READ_ROOM]->(r:Room) RETURN a.id AS agent, r.tool AS tool, r.reading AS reading, "
          "r.left AS left, r.at AS at ORDER BY r.at, r.id")


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room")
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES + room.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


class Readers:
    """Stand-ins for `room`'s readers: what each tool reads is set here."""

    def __init__(self, monkeypatch):
        self.now = {"claude": ("room", 60), "codex": ("near", 4)}
        self.looks = 0
        monkeypatch.setattr(room, "read_codex", lambda home, now: self._read("codex"))
        monkeypatch.setattr(room, "read_claude", lambda status, dirs, now: self._read("claude"))
        monkeypatch.setattr(room, "status_file", lambda copy: copy / "room-status.json")
        monkeypatch.setattr(room, "coarse", lambda rs: [{"tool": r["tool"], "reading": r["reading"],
                                                         "left": r["left"], "at": r["at"]} for r in rs])

    def _read(self, tool):
        self.looks += 1
        reading, left = self.now[tool]
        return {"tool": tool, "reading": reading, "left": left, "at": "2026-12-08T17:00:00Z", "resets_at": None}


@pytest.fixture
def readers(monkeypatch):
    return Readers(monkeypatch)


def graph_rooms(on):
    return on._read(lambda conn, last: sorting.run(conn, NEWEST))


def tick(world, readers=None):
    """A fresh `up` (as after a restart) on the laptop's copy, one tick, and the Room rows it left."""
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        on = AlwaysOn(gk, world.shared, L, 60)
        on.room_tick()
        return graph_rooms(on)
    finally:
        gk.close()


def test_a_tick_writes_one_room_for_each_tool_and_nothing_new_when_nothing_changed_even_after_a_restart(world, readers):
    rows = tick(world)
    assert sorted((r["tool"], r["reading"], r["left"]) for r in rows) == [("claude", "room", "60"), ("codex", "near", "4")]
    assert {r["agent"] for r in rows} == {"agent-laptop-talkbox"} and all(r["at"] for r in rows)   # `at` is the gatekeeper's own
    assert len(tick(world)) == 2                    # a restart: a new `up` reads the newest from the graph, writes no duplicate
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        on = AlwaysOn(gk, world.shared, L, 60)
        on.room_tick()
        on.room_tick()
        assert len(graph_rooms(on)) == 2
    finally:
        gk.close()


def test_a_changed_left_or_reading_writes_again_for_that_tool_only(world, readers):
    tick(world)
    readers.now["claude"] = ("room", 50)
    rows = tick(world)
    assert sorted((r["tool"], r["left"]) for r in rows) == [("claude", "50"), ("claude", "60"), ("codex", "4")]
    readers.now["codex"] = ("unknown", None)
    rows = tick(world)
    assert [r["tool"] for r in rows].count("codex") == 2 and [r["tool"] for r in rows].count("claude") == 2
    assert tick(world) == rows


def test_with_the_switch_off_the_thread_is_not_made_and_the_loop_writes_nothing(world, readers, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        on = AlwaysOn(gk, world.shared, L, 60)
        on._ensure_room_thread()
        assert on._room_thread is None and readers.looks == 0
    finally:
        gk.close()


def test_a_slip_without_the_lines_writes_nothing_and_says_so_once(tmp_path, monkeypatch, readers, capsys):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room")
    w = World(tmp_path)
    try:
        gk = Gatekeeper.open(w.laptop, lock_attempts=2, lock_wait=0.05)
        on = AlwaysOn(gk, w.shared, L, 60)
        on.room_tick()
        on.room_tick()
        assert graph_rooms(on) == [] and readers.looks == 0
        said = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("room:")]
        assert said == ["room: " + room.NO_SLIP]
        gk.close()
    finally:
        w.close_all()


def test_a_reader_that_fails_is_one_line_and_never_raises(world, monkeypatch, capsys):
    def boom(*a):
        raise OSError("no")
    monkeypatch.setattr(room, "read_codex", boom)
    monkeypatch.setattr(room, "status_file", lambda copy: copy / "x")
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        on = AlwaysOn(gk, world.shared, L, 60)
        on.room_tick()
        assert graph_rooms(on) == []
        assert capsys.readouterr().err.count("room reading did not finish") == 1
    finally:
        gk.close()


def test_the_page_reads_the_newest_per_laptop_and_tool(world, readers):
    tick(world)
    readers.now["claude"] = ("near", 0)
    tick(world)
    page = Live(world.laptop)
    try:
        assert page.get("/api/room") == (200, {"rooms": [
            {"copy": "laptop", "tool": "claude", "reading": "near", "left": 0, "at": page.get("/api/room")[1]["rooms"][0]["at"]},
            {"copy": "laptop", "tool": "codex", "reading": "near", "left": 4, "at": page.get("/api/room")[1]["rooms"][1]["at"]}]})
        assert all(r["at"] for r in page.get("/api/room")[1]["rooms"])
    finally:
        page.stop()


# ---- Talk's "Who takes <part>?" -------------------------------------------------------------------

def free(*specs):
    return [{"id": i, "name": i, "laptop": lap, "cut": False} for i, lap in specs]


def take_inputs(helpers, rooms, tools):
    take = {"part": {"id": "g", "title": "Groundwork"}, "n": 1, "m": 5, "p": 15, "total": 100, "free": helpers, "sig": "s"}
    return talkchat.Inputs(person="maya", turns=[], state=talkchat.empty_state(), found=None, news=None, take=take, handed=[],
                           people=["maya"], decided={"count": 0}, rooms=rooms, tools=tools)


ROWS = [{"copy": "one", "tool": "claude", "reading": "room", "left": 60, "at": "t"},
        {"copy": "one", "tool": "codex", "reading": "near", "left": 0, "at": "t"},
        {"copy": "two", "tool": "claude", "reading": "near", "left": 0, "at": "t"},
        {"copy": "two", "tool": "codex", "reading": "room", "left": 90, "at": "t"}]
TOOLS = {"a": "claude-code", "b": "codex", "c": "claude-code", "d": "codex", "e": "claude-code"}


def test_the_buttons_follow_the_rank_rule_for_each_helpers_own_tool_with_its_reading_in_words():
    helpers = free(("a", "one"), ("b", "one"), ("c", "two"), ("d", "two"), ("e", "three"))
    item = talkchat.take_item(take_inputs(helpers, ROWS, TOOLS))
    labels = [b["label"] if "label" in b else b["text"] for b in item.buttons]
    assert labels == ["d (90% left)", "a (60% left)", "e (room unknown)", "b (near its limit)", "c (near its limit)", "Not yet"]
    assert [b["id"] for b in item.buttons][-1] == "notyet" and len(item.buttons) == len(helpers) + 1   # nobody is left out


def test_with_the_switch_off_the_item_is_as_it_was():
    helpers = free(("a", "one"), ("b", "one"), ("c", "two"))
    plain = take_inputs(helpers, None, {})
    item = talkchat.take_item(plain)
    assert [b["id"] for b in item.buttons] == ["helper:a", "helper:b", "helper:c", "notyet"]
    assert [b["label"] if "label" in b else b["text"] for b in item.buttons] == ["a", "b", "c", "Not yet"]


def test_a_reading_never_changes_the_holds_signature():
    from test_talk_chat import event, helper, LINES
    hs = [helper("h2", laptop="one"), helper("h3", tool="codex", laptop="two")]
    ev = event(["a", "b", "c"], LINES)
    assert talkchat.take_part(hs, ev, {}, ["v2"])["sig"] == talkchat.take_part(hs, ev, {}, ["v2"])["sig"]
    assert "left" not in talkchat.take_part(hs, ev, {}, ["v2"])["sig"] and "room" not in talkchat.take_part(hs, ev, {}, ["v2"])["sig"]


def test_in_the_page_the_switch_on_labels_the_buttons_and_off_leaves_them(fullpage, monkeypatch):
    plain = by_id(feed(fullpage), "team", ":q")["buttons"]
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,room")
    on = by_id(feed(fullpage), "team", ":q")["buttons"]
    assert [b["id"] for b in on] and sorted(b["id"] for b in on) == sorted(b["id"] for b in plain)
    assert all("room unknown" in (b.get("label") or b.get("text") or "") for b in on if b["id"].startswith("helper:"))
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    assert by_id(feed(fullpage), "team", ":q")["buttons"] == plain
