"""Pins in Talk (src/gatekeeper/talknext.py, talkchat.py, talkchatwrites.py, docs/pins.md): a pin made and a pin marked done
or won't do are a line in "Since you last looked" and in Team, with a link to the Design screen; a pin no helper serves brings
its part into "Who takes <part>?" with a note; with the switch off none of it. Real `up`, real records, page servers in this
process on a port the system gives (never 8770). Clipboard's people are Jonathan, Matthew and Emma."""

import pytest

from gatekeeper import pins, talkchat, talknext
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_hooks import CHOICE_DRAG, CHOICE_MATCH
from test_pins_seam import HASH, OTHER, a_picture, a_pin
from test_talk_chat import by_id, feed
from test_talk_messages_records import LAPTOP_AGENT, world, with_agents  # noqa: F401  (fixtures)
from test_talk_routes import Live

EMMA = "emma"
WORDS = "move this above the keyboard row"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,pins")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,pins")


def pin_lines(f, conv):
    flat = [x for m in f[conv]["messages"] for x in (m["acts"] if m.get("kind") == "acts" else [m])]   # a pin line is an action: it sits in a group
    return [m for m in flat if m["id"].startswith(("news:pin", "pin:"))]


def made(world, **kw):
    """One picture and one pin by Emma on the Match part."""
    pic = a_picture(world, by=EMMA)
    return pins.record_pin(world.laptop, **{**dict(picture=pic, x=0.25, y=0.5, w=0, h=0, words=WORDS, by=EMMA,
                                                    parts=[CHOICE_MATCH], to=[LAPTOP_AGENT], n=1), **kw})


def test_a_pin_made_is_a_news_line_and_a_team_line_with_a_link(world, ups, on):
    with_agents(world, ups)
    pin = made(world)
    page = Live(world.laptop)
    try:
        f = feed(page)
        [line] = pin_lines(f, "you")
        assert line["id"] == f"news:pin:{pin}" and line["text"] == f"Emma pinned a note on a picture: {WORDS}"
        [team] = pin_lines(f, "team")
        assert team["id"] == f"pin:pin:{pin}" and team["text"] == line["text"] and team["at"] == line["at"]
        assert [(b["id"], b["label"], b["kind"], b["href"]) for b in team["buttons"]] == [("pins", "Open Design", "open", "#/design")]
        assert team["from"] == "agent"
    finally:
        page.stop()


def test_with_tabs_seven_off_the_pin_line_says_open_the_pins_and_goes_to_the_pins(world, ups, on, tabs_seven_off):
    with_agents(world, ups)
    made(world)
    page = Live(world.laptop)
    try:
        [team] = pin_lines(feed(page), "team")
        assert [(b["id"], b["label"], b["kind"], b["href"]) for b in team["buttons"]] == [("pins", "Open the pins", "open", "#/pins")]
    finally:
        page.stop()


def test_a_pin_marked_done_or_wont_do_is_a_second_line(world, ups, on):
    with_agents(world, ups)
    done, wont = made(world), made(world, n=2, words="and the paste button too")
    pins.record_state(world.laptop, pin=done, state="done", by=JONATHAN)
    pins.record_state(world.laptop, pin=wont, state="wont", by=JONATHAN)
    page = Live(world.laptop)
    try:
        f = feed(page)
        texts = [m["text"] for m in pin_lines(f, "team")]
        assert f"Jonathan marked Emma's pin done: {WORDS}" in texts
        assert "Jonathan marked Emma's pin as won't do: and the paste button too" in texts
        assert len(texts) == 4 and [m["at"] for m in pin_lines(f, "team")] == sorted(m["at"] for m in pin_lines(f, "team"))
        assert len(pin_lines(f, "you")) == 4
        pins.record_state(world.laptop, pin=done, state="open", by=JONATHAN)   # reopened: only its made line stays
        assert len(pin_lines(feed(page), "team")) == 3
    finally:
        page.stop()


def test_a_pin_on_a_demo_step_names_the_step():
    [e] = talknext.pin_events([{"id": "pin-a-1", "at": "2026-12-01T10:00:00Z", "by": "emma", "words": WORDS, "step": "paste",
                                "parts": [("c1", "Paste")], "to": [], "state": "open", "state_id": "", "state_at": "", "state_by": ""}])
    assert e["line"] == f"Emma pinned a note on the picture of the step “paste”: {WORDS}" and e["parts"] == [("c1", "Paste")]


def test_a_pin_on_a_step_with_a_sentence_title_reads_whole():
    title = "Someone copies a link and pastes it into a message from the row above the keyboard."
    [e] = talknext.pin_events([{"id": "pin-a-2", "at": "2026-12-01T10:00:00Z", "by": "emma", "words": WORDS, "step": title,
                                "parts": [], "to": [], "state": "open", "state_id": "", "state_at": "", "state_by": ""}])
    assert e["line"] == f"Emma pinned a note on the picture of the step “Someone copies a link and pastes it into a message from the…”: {WORDS}"


def test_with_the_switch_off_there_are_no_pin_lines(world, ups, monkeypatch, pins_off):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    with_agents(world, ups)
    pin = made(world)
    pins.record_state(world.laptop, pin=pin, state="done", by=JONATHAN)
    page = Live(world.laptop)
    try:
        f = feed(page)
        assert pin_lines(f, "team") == [] and pin_lines(f, "you") == []
        assert not [m for m in f["team"]["messages"] if "Open Design" in str(m["buttons"])]
    finally:
        page.stop()


# ---- Who takes <part>? --------------------------------------------------------------------------------

HELPERS = [{"id": "agent-a", "name": "a-helper", "tool": "claude-code", "laptop": "laptop", "works": []},
           {"id": "agent-b", "name": "b-helper", "tool": "claude-code", "laptop": "cloud", "works": []}]


def a_pin_row(**kw):
    return {"id": "pin-x-1", "at": "2026-12-01T10:00:00Z", "by": "emma", "words": WORDS, "step": "", "parts": [("part-1", "Keyboard row")],
            "to": [], "state": "open", "state_id": "", "state_at": "", "state_by": "", **kw}


def test_an_unowned_open_pin_brings_its_part_into_who_takes_with_a_note():
    unowned = talknext.unowned_pins([a_pin_row()], HELPERS, set())
    assert unowned == {"part-1": {"title": "Keyboard row", "pins": [{"id": "pin-x-1", "by": "emma", "words": WORDS}]}}
    take = talkchat.take_part(HELPERS, None, {}, [], {}, unowned)   # the plan's scoring lines answer nothing: no event
    assert take["part"]["id"] == "part-1" and take["n"] == 0
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=take, handed=[],
                          people=[], decided={})
    item = talkchat.take_item(inp)
    assert item.text == "a-helper and b-helper are free. Who takes Keyboard row?"
    assert item.note == f"Emma's pin waits on it: {WORDS}." and item.happened == ""


def test_several_pins_of_one_person_are_said_once_with_their_words_listed():
    rows = [a_pin_row(), a_pin_row(id="pin-x-2", words="the clips list needs more room here")]
    unowned = talknext.unowned_pins(rows, HELPERS, set())
    take = talkchat.take_part(HELPERS, None, {}, [], {}, unowned)
    inp = talkchat.Inputs(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=take, handed=[],
                          people=[], decided={})
    note = talkchat.take_item(inp).note
    assert note == f"Emma's pins wait on it: {WORDS}; the clips list needs more room here."
    assert note.count("wait") == 1


def test_done_then_open_in_one_second_reads_open_in_the_talk_reader(world, ups, on):
    with_agents(world, ups)
    pin = made(world)
    for state in ("done", "open", "done", "open"):   # ids are random, so only the change-log order can settle these
        pins.record_state(world.laptop, pin=pin, state=state, by=JONATHAN)
    from gatekeeper.pagedata import PageData
    with PageData(world.laptop) as data:
        [row] = talknext.pins_read(data)
    assert row["state"] == "open"


def test_a_part_a_helper_serves_or_a_pin_that_is_done_is_not_offered():
    busy = [{**HELPERS[0], "works": [{"id": "work-1", "at": "2026-12-01T09:00:00Z", "choices": [{"id": "part-1"}]}]}, HELPERS[1]]
    assert talknext.unowned_pins([a_pin_row()], busy, {"part-1"}) == {}
    assert talknext.unowned_pins([a_pin_row(state="done")], HELPERS, set()) == {}
    assert talknext.unowned_pins([a_pin_row(parts=[])], HELPERS, set()) == {}
    assert talkchat.take_part(HELPERS, None, {}, [], {}, None) is None


def test_the_take_item_shows_in_the_chat_for_a_real_unowned_pin(orchestrator_decides_off, world, ups, on):
    with_agents(world, ups)
    made(world, to=[])
    page = Live(world.laptop)
    try:
        f = feed(page)
        q = by_id(f, "team", ":q")
        assert q is not None and q["id"] == f"take:{CHOICE_MATCH}:q" and q["text"].endswith("?")
        assert q["note"].startswith(f"Emma's pin waits on it: {WORDS}.")
        assert by_id(f, "team", ":happened") is None
    finally:
        page.stop()


def test_with_the_switch_on_a_real_unowned_pins_part_is_handed_out_by_all_nighter_and_no_take_item_shows(world, ups, on, tmp_path, monkeypatch):
    from gatekeeper import handoutauto, talknext
    from gatekeeper.pagedata import PageData
    from test_handout_auto import LINES, Plan, event, helper
    monkeypatch.setenv("RELATE_SWITCHES_ON", "orchestrator_decides,talk,pins")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "orchestrator_decides,talk,pins")
    with_agents(world, ups)
    made(world, to=[])
    page = Live(world.laptop)
    try:
        assert not [m for m in feed(page)["team"]["messages"] if m["id"].startswith("take:")]   # no "Who takes" question
    finally:
        page.stop()
    data = PageData(world.laptop)
    try:
        rows = talknext.pins_read(data)   # the real pin, read from the copy
    finally:
        data.close()
    assert [r["parts"][0][0] for r in rows] == [CHOICE_MATCH]
    monkeypatch.setattr(talknext, "pins_read", lambda data: rows)
    handoutauto._RECENT.clear(), handoutauto._SEEN.clear(), handoutauto._WAIT.clear()
    plan = Plan(monkeypatch, tmp_path, "one", [helper("x", laptop="one")], ev=event([CHOICE_MATCH], LINES))   # the part answers no scoring line
    plan.tick()
    assert [(c["part"], c["laptop"], c["by"]) for c in plan.calls] == [(CHOICE_MATCH, "one", "")]
    assert "it has an open pin from Emma" in plan.calls[0]["why"]


def test_the_take_item_does_not_show_for_a_pin_with_the_switch_off(world, ups, monkeypatch, pins_off):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk")
    with_agents(world, ups)
    made(world, to=[])
    page = Live(world.laptop)
    try:
        assert not [m for m in feed(page)["team"]["messages"] if m["id"].startswith("take:")]
    finally:
        page.stop()
