"""Pins, the seam (src/gatekeeper/pins.py, docs/pins.md): the four kinds and the links, the slip lines, the writes through a
real running `up` as the laptop's helper (a picture, a pin, a reply, a state, a hearing), each refusal in one plain line, a
copy made with the kinds before pins, and the app's side bar row and address while the switch is off and on. Clipboard's
people are Jonathan, Matthew and Emma."""

import re
import subprocess
import sys

import pytest

import test_changes
from gatekeeper import hooks, keys, design, partreport, pins, productdrawing, slips, start
from gatekeeper import kinds as kinds_mod
from gatekeeper import kindsupgrade
from gatekeeper.copy import Copy, install_slip, load_slipbook
from gatekeeper.gatekeeper import Gatekeeper
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, L, REPO, TEAM_FILE, World, first
from test_hooks import CHOICE_DRAG, CHOICE_MATCH, sign, start as start_up
from test_pageserver import run_app
from test_research_notes import helper_slip_text
from test_talk_messages_records import CLOUD_AGENT, LAPTOP_AGENT, query, with_agents, world  # noqa: F401  (fixtures)

OLD_FILE = REPO / "tests" / "fixtures" / "team-before-pins.toml"
HASH = "ab" * 32
OTHER = "cd" * 32


def refused(fn, *args, **kw):
    with pytest.raises(pins.PinsError) as e:
        fn(*args, **kw)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


def a_picture(world, **kw):
    args = dict(hash=HASH, ext="png", width=800, height=600, source="pasted", by=JONATHAN, part=CHOICE_MATCH)
    return pins.record_picture(world.laptop, **{**args, **kw})


def a_pin(world, picture, **kw):
    args = dict(picture=picture, x=0.25, y=0.5, w=0, h=0, words="move this above the keyboard row", by=JONATHAN,
                parts=[CHOICE_MATCH], to=[LAPTOP_AGENT], n=1)
    return pins.record_pin(world.laptop, **{**args, **kw})


# ---- the kinds, the slip lines, the ids ----------------------------------------------------------

def test_the_kinds_load_with_their_links_and_no_person_signs_them():
    kinds = kinds_mod.load(TEAM_FILE)
    assert kinds.fields["Picture"] == set(pins.PICTURE_FIELDS) and kinds.fields["Pin"] == set(pins.PIN_FIELDS)
    assert kinds.fields["PinReply"] == {"at", "by", "words"} and kinds.fields["PinState"] == {"at", "by", "state"}
    assert kinds.links["PINNED_ON"] == {("Pin", "Picture")} and kinds.links["REPLIED"] == {("Agent", "PinReply")}
    assert {("Picture", "DemoStep"), ("PinReply", "Pin"), ("PinState", "Pin"), ("Heard", "Pin")} <= kinds.links["OF"]
    assert {("Pin", "Choice"), ("Picture", "Choice")} <= kinds.links["ABOUT"] and ("Pin", "Agent") in kinds.links["SENT_TO"]
    assert pins._kinds_allow(kinds)
    mine = {"Picture", "Pin", "PinReply", "PinState"}
    assert not mine & kinds.signed_kinds
    assert not any(mine & set(l[1:]) or l[0] in ("PINNED_ON", "REPLIED") for l in kinds.signed_links)


def test_the_slip_lines_are_slip_lines_and_the_hooks_list_ends_with_them():
    kinds = kinds_mod.load(TEAM_FILE)
    for line in pins.SLIP_LINES:
        slips.parse_grant(line, kinds)
    from gatekeeper import productdrawing   # the product drawing's lines come after pins', the part reports' after those
    after = len(productdrawing.SLIP_LINES) + len(partreport.SLIP_LINES) + len(design.SLIP_LINES)
    assert hooks.SLIP_LINES[-after - len(pins.SLIP_LINES):-after] == pins.SLIP_LINES
    assert len(set(pins.SLIP_LINES)) == len(pins.SLIP_LINES)


def test_the_newer_team_file_only_adds_to_the_one_before_pins():
    old, new = kinds_mod.loads(OLD_FILE.read_bytes()), kinds_mod.load(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.problems(new, old) != []
    assert set(new.fields) - set(old.fields) == {"ReportWriting", "ReportSection", "Quote", "Reading", "RunChange", "Picture", "Pin", "PinReply", "PinState", "ProductDrawing", "PartReport", "DesignRound", "DesignVersion", "DesignAdvice", "DesignPick"}   # the fixture is main's team file before pins, which has no run changes either
    assert set(new.links) - set(old.links) == {"WRITES_UP", "CITES", "FOLLOWS_UP", "COMPARES", "QUOTES", "QUOTED_IN", "READS", "CHANGES_RUN", "PINNED_ON", "REPLIED", "DRAWS", "DRAWN_ON", "REPORTED", "REPORT_OF", "ROUND_ON", "ROUND_FOR", "ROUND_AFTER", "VERSION_OF", "SHOWN_AS", "MADE_VERSION", "ADVICE_OF", "ADVISED", "PICK_IN"}
    assert new.signed_kinds == old.signed_kinds and new.signed_links == old.signed_links


def test_ids_and_limits():
    assert re.fullmatch(r"picture-laptop-[0-9a-f]{16}", pins.picture_id("laptop"))
    assert re.fullmatch(r"pin-laptop-[0-9a-f]{16}", pins.pin_id("laptop"))
    assert re.fullmatch(r"pinreply-laptop-[0-9a-f]{16}", pins.reply_id("laptop"))
    assert re.fullmatch(r"pinstate-laptop-[0-9a-f]{16}", pins.state_id("laptop"))
    assert pins.STATES == ("open", "done", "wont") and pins.SOURCES == ("demo-step", "pasted", "video-frame", "capture", "design-version")
    assert pins.MAX_PICTURE_BYTES == 5 * 1024 * 1024 and pins.WORDS_MAX == 500 and pins.BY_MAX == 100
    assert pins.PICTURE_EXTS == {"png": "image/png", "jpg": "image/jpeg"}


def test_the_module_imports_nothing_heavy():
    code = ("import sys; import gatekeeper.pins\n"
            "print([m for m in ('gatekeeper.pagedata', 'gatekeeper.research', 'gatekeeper.sorting', 'mcp', "
            "'gatekeeper.always_on', 'gatekeeper.talkchat') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={"PYTHONPATH": "src", "PATH": ""}, cwd=REPO).stdout.splitlines()
    assert out == ["[]"]


# ---- reading who owns a part ---------------------------------------------------------------------

def test_owners_of_reads_each_helpers_current_task_the_way_talk_does():
    def work(i, at, *parts):
        return {"id": i, "at": at, "choices": [{"id": p} for p in parts]}
    helpers = [
        {"id": "agent-a", "tool": "claude-code", "works": [work("w1", "2026-12-01T10:00:00Z", "choice-x"),
                                                           work("w2", "2026-12-01T11:00:00Z", "choice-y")]},   # now on y
        {"id": "agent-b", "tool": "codex", "works": [work("w3", "2026-12-01T10:00:00Z", "choice-x", "choice-y")]},
        {"id": "agent-c", "tool": "claude-code", "works": []},
        {"id": "agent-d", "tool": "talk box", "works": [work("w4", "2026-12-01T10:00:00Z", "choice-x")]},
        {"id": "agent-e", "tool": "claude-code", "works": [work("w5", "2026-12-01T10:00:00Z", "choice-z")]}]
    live = {"choice-x", "choice-y", "choice-z"}
    assert pins.owners_of(helpers, live, ["choice-x"]) == ["agent-b"]
    assert pins.owners_of(helpers, live, ["choice-y"]) == ["agent-a", "agent-b"]
    assert pins.owners_of(helpers, live, ["choice-x", "choice-z"]) == ["agent-b", "agent-e"]
    assert pins.owners_of(helpers, live, []) == [] and pins.owners_of([], live, ["choice-x"]) == []


# ---- recording -----------------------------------------------------------------------------------

def test_a_picture_a_pin_a_reply_a_state_and_a_hearing_are_recorded_with_their_links(world, ups):
    with_agents(world, ups)
    assert pins.may_record(world.laptop) == (True, "")
    pic = a_picture(world)
    pin = a_pin(world, pic, x=0.25, y=0.5, w=0.1, h=0.2, drawn=OTHER)
    assert pic.startswith("picture-laptop-") and pin.startswith("pin-laptop-")
    [p] = query(world.laptop, "MATCH (p:Picture {id: $i}) RETURN p.hash AS h, p.ext AS e, p.width AS w, p.height AS ht, "
                              "p.source AS s, p.seconds AS sec, p.address AS a, p.by AS by, p.at AS at", i=pic)
    assert (p["h"], p["e"], p["w"], p["ht"], p["s"], p["sec"], p["a"], p["by"]) == (HASH, "png", "800", "600", "pasted", "", "", JONATHAN)
    assert p["at"].endswith("Z")
    assert query(world.laptop, "MATCH (p:Picture {id: $i})-[:ABOUT]->(c:Choice) RETURN c.id AS c", i=pic) == [{"c": CHOICE_MATCH}]
    [row] = query(world.laptop, "MATCH (p:Pin {id: $i}) RETURN p.n AS n, p.x AS x, p.y AS y, p.w AS w, p.h AS h, p.words AS words, "
                                "p.drawn AS drawn, p.by AS by", i=pin)
    assert row == {"n": "1", "x": "0.25", "y": "0.5", "w": "0.1", "h": "0.2", "words": "move this above the keyboard row",
                   "drawn": OTHER, "by": JONATHAN}
    assert query(world.laptop, "MATCH (p:Pin {id: $i})-[:PINNED_ON]->(c:Picture) RETURN c.id AS c", i=pin) == [{"c": pic}]
    assert query(world.laptop, "MATCH (p:Pin {id: $i})-[:ABOUT]->(c:Choice) RETURN c.id AS c", i=pin) == [{"c": CHOICE_MATCH}]
    assert query(world.laptop, "MATCH (p:Pin {id: $i})-[:SENT_TO]->(a:Agent) RETURN a.id AS a", i=pin) == [{"a": LAPTOP_AGENT}]
    # a point has w = h = 0 and no drawn copy
    point = a_pin(world, pic, x=1, y=0, n=2, parts=[], to=[])
    [row] = query(world.laptop, "MATCH (p:Pin {id: $i}) RETURN p.x AS x, p.y AS y, p.w AS w, p.h AS h, p.drawn AS drawn", i=point)
    assert row == {"x": "1", "y": "0", "w": "0", "h": "0", "drawn": ""}
    # a person's reply and a helper's reply
    r1 = pins.record_reply(world.laptop, pin=pin, words="Done in the next change.", by=JONATHAN)
    r2 = pins.record_reply(world.laptop, pin=pin, words="Moved it.", by="laptop helper", agent=LAPTOP_AGENT)
    assert query(world.laptop, "MATCH (r:PinReply)-[:OF]->(p:Pin {id: $i}) RETURN r.id AS r ORDER BY r", i=pin) == sorted(
        [{"r": r1}, {"r": r2}], key=lambda r: r["r"])
    assert query(world.laptop, "MATCH (a:Agent)-[:REPLIED]->(r:PinReply) RETURN a.id AS a, r.id AS r") == [{"a": LAPTOP_AGENT, "r": r2}]
    # a state
    s1 = pins.record_state(world.laptop, pin=pin, state="done", by=JONATHAN)
    assert query(world.laptop, "MATCH (s:PinState)-[:OF]->(p:Pin {id: $i}) RETURN s.id AS s, s.state AS state, s.by AS by", i=pin) == [
        {"s": s1, "state": "done", "by": JONATHAN}]
    # a helper hearing the pin: one Heard, the same on a second call
    h1 = pins.record_heard(world.laptop, agent=LAPTOP_AGENT, pin=pin)
    assert h1 == hooks.heard_item_id("laptop", LAPTOP_AGENT, pin) and pins.record_heard(world.laptop, agent=LAPTOP_AGENT, pin=pin) == h1
    assert query(world.laptop, "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(p:Pin) RETURN a.id AS a, h.id AS h, p.id AS p") == [
        {"a": LAPTOP_AGENT, "h": h1, "p": pin}]
    # a capture and a video frame keep their address and time
    cap = a_picture(world, hash=OTHER, source="capture", address="http://localhost:3000/paste", part=None)
    vid = a_picture(world, hash="ef" * 32, ext="jpg", source="video-frame", seconds=12, part=None)
    assert query(world.laptop, "MATCH (p:Picture {id: $i}) RETURN p.address AS a, p.source AS s", i=cap) == [{"a": "http://localhost:3000/paste", "s": "capture"}]
    assert query(world.laptop, "MATCH (p:Picture {id: $i}) RETURN p.seconds AS a, p.ext AS e", i=vid) == [{"a": "12", "e": "jpg"}]


def test_every_refusal_is_one_plain_line_and_records_nothing(world, ups):
    assert refused(a_picture, world) == "All-Nighter is not running, so nothing was recorded."
    assert pins.may_record(world.laptop) == (False, "All-Nighter is not running, so nothing was recorded.")
    with_agents(world, ups)
    pic = a_picture(world)
    count = lambda: query(world.laptop, "MATCH (p:Pin) RETURN count(p) AS n")[0]["n"]
    # the picture
    assert "64 lowercase hex" in refused(a_picture, world, hash="xyz")
    assert "64 lowercase hex" in refused(a_picture, world, hash=HASH.upper())
    assert "PNG or a JPEG" in refused(a_picture, world, ext="gif")
    assert "source is not one of" in refused(a_picture, world, source="scan")
    assert "width is not a whole number" in refused(a_picture, world, width=0)
    assert "height is not a whole number" in refused(a_picture, world, height="tall")
    assert "only a video frame has a time" in refused(a_picture, world, seconds=3)
    assert "only a capture has a page address" in refused(a_picture, world, address="http://localhost/")
    assert "name of who added it is empty" in refused(a_picture, world, by=" ")
    assert "not a part in the plan" in refused(a_picture, world, part=LAPTOP_AGENT)
    assert "not a part in the plan" in refused(a_picture, world, part="choice-laptop-nothere")
    assert "not a step of the demo" in refused(a_picture, world, step=CHOICE_MATCH, part=None)
    assert "not a valid id" in refused(a_picture, world, part="no good")
    # the pin
    assert "box runs past" in refused(a_pin, world, pic, x=0.9, w=0.2)
    assert "box runs past" in refused(a_pin, world, pic, y=0.5, h=0.6)
    assert "x is not a number from 0 to 1" in refused(a_pin, world, pic, x=-0.1)
    assert "y is not a number from 0 to 1" in refused(a_pin, world, pic, y=1.5)
    assert "width is not a number" in refused(a_pin, world, pic, w=-1)
    assert "x is not a number" in refused(a_pin, world, pic, x=float("nan"))
    assert "x is not a number" in refused(a_pin, world, pic, x="0.5")
    assert "x is not a number" in refused(a_pin, world, pic, x=True)
    assert "words is empty" in refused(a_pin, world, pic, words="  ")
    assert "words is 501 characters, longer than the 500 allowed" in refused(a_pin, world, pic, words="w" * 501)
    assert "character that cannot be kept" in refused(a_pin, world, pic, words="a\x00b")
    assert "name of who pinned it is empty" in refused(a_pin, world, pic, by="")
    assert "pin's number" in refused(a_pin, world, pic, n=0)
    assert "drawn copy's hash" in refused(a_pin, world, pic, drawn="nope")
    assert "not a valid id" in refused(a_pin, world, "not an id")
    assert "is not a picture" in refused(a_pin, world, "picture-laptop-nothere")
    assert "is not a picture" in refused(a_pin, world, LAPTOP_AGENT)
    assert "not a part in the plan" in refused(a_pin, world, pic, parts=[LAPTOP_AGENT])
    assert "not an AI helper in the plan" in refused(a_pin, world, pic, to=[CHOICE_MATCH])
    assert "parts are not a list" in refused(a_pin, world, pic, parts=CHOICE_MATCH)
    assert count() == 0
    pin = a_pin(world, pic)
    # the rest
    assert "is not a pin" in refused(pins.record_reply, world.laptop, pin=pic, words="hi", by=JONATHAN)
    assert "not an AI helper in the plan" in refused(pins.record_reply, world.laptop, pin=pin, words="hi", by="x", agent=pic)
    assert "words is empty" in refused(pins.record_reply, world.laptop, pin=pin, words="", by=JONATHAN)
    assert "longer than the 500" in refused(pins.record_reply, world.laptop, pin=pin, words="w" * 501, by=JONATHAN)
    assert "state is not one of open, done, wont" in refused(pins.record_state, world.laptop, pin=pin, state="shipped", by=JONATHAN)
    assert "is not a pin" in refused(pins.record_state, world.laptop, pin="pin-laptop-nothere", state="done", by=JONATHAN)
    assert "not a valid id" in refused(pins.record_state, world.laptop, pin="No Good", state="done", by=JONATHAN)
    assert "name of who changed it is empty" in refused(pins.record_state, world.laptop, pin=pin, state="done", by="")
    assert "is not a pin" in refused(pins.record_heard, world.laptop, agent=LAPTOP_AGENT, pin=pic)
    assert "not an AI helper in the plan" in refused(pins.record_heard, world.laptop, agent=pin, pin=pin)
    assert "is not a copy folder" in refused(pins.record_state, world.laptop / "graph", pin=pin, state="done", by=JONATHAN)
    assert count() == 1
    assert query(world.laptop, "MATCH (r:PinReply) RETURN count(r) AS n") == [{"n": 0}]
    assert query(world.laptop, "MATCH (s:PinState) RETURN count(s) AS n") == [{"n": 0}]


# ---- a copy made with the kinds before pins ----------------------------------------------------------

@pytest.fixture
def old_world(tmp_path, monkeypatch):
    """A laptop copy on the team's kinds before pins, with the helper slip of the lines it then listed."""
    monkeypatch.setattr(test_changes, "TEAM_FILE", OLD_FILE)
    w = World(tmp_path)
    from gatekeeper import research, runchange   # this file has no run changes or shelf either, so its copy lists none of their lines
    lines = [x for x in hooks.SLIP_LINES[:-len(pins.SLIP_LINES) - len(productdrawing.SLIP_LINES) - len(partreport.SLIP_LINES) - len(design.SLIP_LINES)] if x not in runchange.SLIP_LINES and x not in research.SHELF_SLIP_LINES]
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], lines, 2)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def test_an_old_copy_refuses_plainly_then_takes_the_whole_file_and_the_newer_slip(old_world, ups):
    world = old_world
    up = start_up(world, ups)
    sign(world, up, first())
    no_kinds = "This copy's kinds have no pins yet; ./start offers the upgrade."
    assert pins.may_record(world.laptop) == (False, no_kinds)
    assert refused(a_picture, world) == no_kinds
    assert refused(pins.record_state, world.laptop, pin="pin-laptop-1", state="done", by=JONATHAN) == no_kinds
    up.stop()
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        assert gk.upgrade_kinds((REPO / "kinds" / "team.toml").read_bytes(), world.owner).outcome == "accepted"
    finally:
        gk.close()
    up = start_up(world, ups)
    no_slip = "This laptop's helper slip does not allow pins yet; ./start offers a newer one."
    assert pins.may_record(world.laptop) == (False, no_slip)
    assert refused(a_picture, world) == no_slip
    up.stop()
    copy = Copy.open(world.laptop)
    book, _ = load_slipbook(copy)
    text = start.helper_slip_job(copy, L, book.current(L))
    assert text is not None
    install_slip(copy, text, keys.sign(world.owner, text))
    up = start_up(world, ups)
    assert pins.may_record(world.laptop) == (True, "")
    assert a_picture(world, part=None).startswith("picture-laptop-")


# ---- the app's side bar row and address -----------------------------------------------------------

SCREEN = "screen-pins.js"
LAYER = "pin-layer.js"


NO_PINS = {"switched_on": True, "can_record": True, "why": "", "pictures": [], "pins": [], "counts": {}, "parts": [], "helpers": [],
           "people": []}


def test_the_side_bar_row_follows_demo_and_the_address_opens_only_with_the_switch_on():
    on = run_app({"hash": "#/pins", "answers": {"/api/switches": {"pins": True}, "/api/pins": NO_PINS}}, LAYER, SCREEN)
    assert on["hash"] == "#/pins" and 'class="ni act" data-go="#/pins"' in on["sb"]
    assert on["sb"].index('data-go="#/demo"') < on["sb"].index('data-go="#/pins"') < on["sb"].index('data-go="#/notes"')
    assert "Pins" in on["screen"] and "pn-h1" in on["screen"]
    off = run_app({"hash": "#/pins", "answers": {"/api/switches": {"pins": False}, "/api/pins": NO_PINS}}, LAYER, SCREEN)
    assert 'data-go="#/pins"' not in off["sb"] and "pn-h1" not in off["screen"] and 'id="graphview"' in off["screen"]   # an unknown address opens the Graph


def test_the_pin_layer_stand_ins_do_nothing_harmful():
    out = run_app({"hash": "#/pins", "answers": {"/api/switches": {"pins": True}}, "steps": [
        {"eval": "[App.pins.url({hash: '" + HASH + "', ext: 'png'}), App.pins.url({hash: 'x', ext: 'png'}), "
                 "App.pins.imageFrom({}), Object.keys(App.pins).sort()]"}]}, LAYER, SCREEN)
    assert out["values"] == [[f"/api/pictures/{HASH}.png", "", None, ["drawCopy", "imageFrom", "layer", "upload", "url"]]]
