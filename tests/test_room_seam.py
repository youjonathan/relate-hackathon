"""The seam of room readings (CLAUDE.md, "The room switch"): with the switch `room` off nothing changes (no route, `up`
makes no room thread); with `RELATE_SWITCHES_ON=room` the route answers an empty list and `up` runs its tick. The kinds
file holds the `Room` kind and its `READ_ROOM` link, and a helper's slip with the new lines writes a `Room` through `up`."""

import json
import threading

import pytest

from gatekeeper import always_on, hooks, kinds, keys, pageserver, room, switches
from gatekeeper.copy import Copy, install_slip
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, REPO, World
from test_research_notes import helper_slip_text
from test_talk_routes import Live, example  # noqa: F401  (the saved example copy)

TEAM = REPO / "kinds" / "team.toml"


@pytest.fixture
def room_off(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)


def test_the_switch_is_shipped_off():
    assert json.loads(switches.FILE.read_text(encoding="utf-8"))["room"] is False


def test_the_route_is_listed_and_not_a_write():
    assert "/api/room" in pageserver.ADDRESSES and "/api/room" not in pageserver.WRITE_ADDRESSES


def test_off_the_route_answers_like_an_unknown_address(example, room_off):  # noqa: F811
    page = Live(example)
    try:
        assert pageserver.switches().get("room") is False
        got, want = page.request("GET", "/api/room"), page.request("GET", "/api/nothing-here")
        assert got[0] == want[0] == 404 and got[2] == want[2]
        assert page.request("POST", "/api/room", {})[0] == page.request("POST", "/api/nothing-here", {})[0]
        assert page.get("/api/switches")[1]["room"] is False
    finally:
        page.stop()


def test_on_the_route_answers_an_empty_list(example, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room")
    page = Live(example)
    try:
        assert page.get("/api/room") == (200, {"rooms": []})
        assert page.get("/api/switches")[1]["room"] is True
    finally:
        page.stop()


def test_the_kinds_file_holds_the_kind_and_the_link():
    team = kinds.load(TEAM)
    assert set(team.fields["Room"]) == {"tool", "reading", "left", "at"}
    assert team.links["READ_ROOM"] == {("Agent", "Room")}
    assert "Room" not in team.signed_kinds


def test_the_slip_lines_are_in_the_helpers_lines_and_name_no_secret_field():
    assert room.SLIP_LINES == ("add Room (tool, reading, left, at)", "link Agent READ_ROOM Room")
    assert set(room.SLIP_LINES) <= set(hooks.SLIP_LINES)
    assert set(room.FIELDS) == {"tool", "reading", "left", "at"}


def test_the_contract_is_stubs_with_its_constants():
    assert (room.NEAR_BELOW, room.STALE_HOURS, room.EVERY_SECONDS) == (10, 12, 300)
    for call in (lambda: room.read_codex("x", None), lambda: room.read_claude("x", [], None), lambda: room.coarse([]),
                 lambda: room.status_file("x"), lambda: room.statusline("{}", "x"), lambda: room.for_assign([])):
        with pytest.raises(NotImplementedError):
            call()


def test_the_tick_is_a_stub_that_does_nothing_and_off_makes_no_thread(example, room_off):  # noqa: F811
    up = always_on.AlwaysOn.__new__(always_on.AlwaysOn)
    assert up.room_tick() is None
    assert not any(t.name == "gatekeeper-room" for t in threading.enumerate())


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_a_helper_with_the_lines_writes_a_room_through_up(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="30").ready()
    assert up.submit({"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-1",
                      "fields": {"name": "laptop helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    made = up.submit({"action": "add_item", "kind": "Room", "item_id": "room-laptop-claude",
                      "fields": {"tool": "claude", "reading": "room", "left": "80"}})  # `at` is the gatekeeper's own time
    assert made["outcome"]["outcome"] == "accepted", made
    linked = up.submit({"action": "add_link", "link": "READ_ROOM", "from_id": "agent-laptop-1", "to_id": "room-laptop-claude"})
    assert linked["outcome"]["outcome"] == "accepted", linked
