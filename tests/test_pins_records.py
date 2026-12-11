"""Pins, the writes the page makes (src/gatekeeper/pinwrites.py, docs/pins.md "POST /api/pins" and the two after it) and the
page's read (`pinstate.read`, `GET /api/pins`): who a pin is sent to, numbering per picture, replies and states recorded
and read back, the refusals and their codes, and the routes on a real page server with the switch on. Real copies with
`up` running; Clipboard's people are Jonathan, Matthew and Emma."""

import hashlib
import time

import pytest

from gatekeeper import hooks, pageserver, pins, pinstate, pinwrites
from gatekeeper.appwrites import WriteError
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first
from test_demo_statements import S1, steps_text
from test_hooks import CHOICE_DRAG, CHOICE_MATCH
from test_pins_routes import Page
from test_talk_messages_records import CLOUD_AGENT, LAPTOP_AGENT, query, with_agents, world  # noqa: F401  (fixtures)

PERSON = JONATHAN


def png(world, tag="a") -> str:
    """A picture file in the copy's pictures folder (the store module is built apart): its hash."""
    body = b"\x89PNG-" + tag.encode()
    h = hashlib.sha256(body).hexdigest()
    folder = world.laptop / "pictures"
    folder.mkdir(exist_ok=True)
    (folder / f"{h}.png").write_bytes(body)
    return h


def a_picture(world, tag="a", **kw):
    args = dict(hash=png(world, tag), ext="png", width=800, height=600, source="pasted", by=PERSON, part=CHOICE_MATCH)
    return pins.record_picture(world.laptop, **{**args, **kw})


def take(up, agent, work, part, *paths):
    """A helper takes a task serving `part` and changes files for it, as the hooks write it."""
    def put(step):
        assert up.submit(step)["outcome"]["outcome"] == "accepted", step
    put({"action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": "a task"}})
    put({"action": "add_link", "link": "SERVES", "from_id": work, "to_id": part})
    put({"action": "add_link", "link": "TOOK", "from_id": agent, "to_id": work})
    for path in paths:
        fid = hooks.named_id(up.root, "File", path)
        put({"action": "add_if_absent", "kind": "File", "fields": {"path": path}})
        put({"action": "add_link", "link": "CHANGED", "from_id": work, "to_id": fid})


def make(world, body, person=PERSON):
    with PageData(world.laptop) as data:
        return pinwrites.make_pin(world.laptop, data, person, body)


def pin_body(picture, **kw):
    return {"picture": picture, "x": 0.25, "y": 0.5, "w": 0, "h": 0, "words": "move this above the keyboard row", **kw}


def read(world, person=PERSON):
    with PageData(world.laptop) as data:
        return pinstate.read(world.laptop, data, person)


def refused(fn, status, *args):
    with PageData(args[0]) as data:
        with pytest.raises(WriteError) as e:
            fn(args[0], data, *args[1:])
    assert e.value.status == status, (e.value.status, e.value.reason)
    assert "\n" not in e.value.reason and "Traceback" not in e.value.reason
    return e.value.reason


@pytest.fixture
def running(world, ups):  # noqa: F811
    """Two copies running, version 1 signed, Matthew's helper (laptop) taking the history part (Keyboard row stand-in) and
    the cloud helper taking the copy alerts."""
    up_l, up_c = with_agents(world, ups)
    assert up_c.submit({"action": "add_item", "kind": "Agent", "item_id": CLOUD_AGENT + "-b", "fields": {"name": "x", "tool": "claude-code"}})
    take(up_l, LAPTOP_AGENT, "work-laptop-w1", CHOICE_MATCH)
    return up_l


# ---- making a pin ----------------------------------------------------------------------------

def test_a_pin_goes_to_the_helper_serving_the_part_and_not_to_the_others(world, running):
    pic = a_picture(world)
    other = make(world, pin_body(a_picture(world, "b", part=CHOICE_DRAG)))
    assert other["to"] == [] and other["n"] == 1   # no helper serves the copy alerts: sent to no one
    got = make(world, pin_body(pic))
    assert got["to"] == [LAPTOP_AGENT] and got["n"] == 1 and got["pin"].startswith("pin-laptop-")
    assert query(world.laptop, "MATCH (p:Pin {id: $i})-[:SENT_TO]->(a:Agent) RETURN a.id AS a", i=got["pin"]) == [{"a": LAPTOP_AGENT}]
    assert query(world.laptop, "MATCH (p:Pin {id: $i}) RETURN p.by AS by", i=got["pin"]) == [{"by": PERSON}]


def test_a_named_helper_is_added_once_and_the_numbers_run_per_picture(world, running):
    pic, pic2 = a_picture(world), a_picture(world, "b")
    one = make(world, pin_body(pic, to=[CLOUD_AGENT, LAPTOP_AGENT]))
    assert one["to"] == [LAPTOP_AGENT, CLOUD_AGENT] and one["n"] == 1
    assert make(world, pin_body(pic))["n"] == 2
    assert make(world, pin_body(pic, parts=[]))["to"] == [] and make(world, pin_body(pic))["n"] == 4
    third = a_picture(world, "c")
    assert make(world, pin_body(third, parts=[]))["unrouted"] is True   # no parts and no helper: no one hears it
    assert "unrouted" not in make(world, pin_body(third, parts=[], to=[CLOUD_AGENT]))
    assert "unrouted" not in make(world, pin_body(third))
    assert make(world, pin_body(pic2))["n"] == 1


def test_given_parts_replace_the_pictures_and_a_drawn_copy_is_kept(world, running):
    pic = a_picture(world)
    drawn = "ab" * 32
    got = make(world, pin_body(pic, parts=[CHOICE_DRAG], drawn=drawn))
    assert got["to"] == []   # nobody serves the copy alerts
    assert query(world.laptop, "MATCH (p:Pin {id: $i})-[:ABOUT]->(c:Choice) RETURN c.id AS c", i=got["pin"]) == [{"c": CHOICE_DRAG}]
    assert query(world.laptop, "MATCH (p:Pin {id: $i}) RETURN p.drawn AS d", i=got["pin"]) == [{"d": drawn}]


def test_a_demo_step_picture_takes_the_parts_the_step_shows(world, running):
    text = steps_text(steps=[(S1, [CHOICE_MATCH], "Paste from the keyboard row")])
    answer = running.call({"op": "person_statement", "person": JONATHAN, "statement": text,
                           "assertion": world.sign(text), "credential": world.credential()})
    assert answer["outcome"]["outcome"] == "accepted", answer
    pic = a_picture(world, step=S1, part=None, source="demo-step")
    got = make(world, pin_body(pic))
    assert got["to"] == [LAPTOP_AGENT]
    assert query(world.laptop, "MATCH (p:Pin {id: $i})-[:ABOUT]->(c:Choice) RETURN c.id AS c", i=got["pin"]) == [{"c": CHOICE_MATCH}]
    seen = read(world)
    [picture] = [p for p in seen["pictures"] if p["id"] == pic]
    assert picture["step"] == S1 and picture["step_title"] == "Paste from the keyboard row"
    assert [p["id"] for p in picture["parts"]] == [CHOICE_MATCH]


def test_a_pin_is_refused_with_its_code(world, running):
    pic = a_picture(world)
    ask = lambda body, status: refused(pinwrites.make_pin, status, world.laptop, PERSON, body)
    assert "no such picture" in ask(pin_body("picture-laptop-nothere"), 404)
    assert "no such picture" in ask({**pin_body(pic), "picture": 5}, 404)
    assert "not a part in the plan" in ask(pin_body(pic, parts=[LAPTOP_AGENT]), 422)
    assert "not a part in the plan" in ask(pin_body(pic, parts=["choice-laptop-nothere"]), 422)
    assert "not an AI helper" in ask(pin_body(pic, to=[CHOICE_MATCH]), 422)
    assert "not a list" in ask(pin_body(pic, to=CLOUD_AGENT), 422)
    assert "not a list" in ask(pin_body(pic, parts="x"), 422)
    assert "words is empty" in ask(pin_body(pic, words=" "), 422)
    assert "longer than the 500" in ask(pin_body(pic, words="w" * 501), 422)
    assert "box runs past" in ask(pin_body(pic, x=0.9, w=0.5), 422)
    assert "x is not a number" in ask(pin_body(pic, x="0.5"), 422)
    assert "drawn copy's hash" in ask(pin_body(pic, drawn="nope"), 422)
    assert "not a set of fields" in ask([], 422)
    body = pin_body(pic)
    del body["x"]
    assert "x is not a number" in ask(body, 422)
    assert query(world.laptop, "MATCH (p:Pin) RETURN count(p) AS n") == [{"n": 0}]


def test_nothing_is_recorded_when_all_nighter_is_not_running(world):
    def refusal(fn, *args):
        with pytest.raises(WriteError) as e:
            fn(world.laptop, None, PERSON, *args)   # refused before anything is read
        assert e.value.status == 409
        return e.value.reason
    assert refusal(pinwrites.make_pin, pin_body("picture-laptop-x")) == pins.NOT_UP
    assert refusal(pinwrites.reply, "pin-laptop-x", {"words": "hi"}) == pins.NOT_UP
    assert refusal(pinwrites.set_state, "pin-laptop-x", {"state": "done"}) == pins.NOT_UP


# ---- replies and states ----------------------------------------------------------------------

def test_replies_and_states_record_and_read_back(world, running):
    pin = make(world, pin_body(a_picture(world)))["pin"]
    with PageData(world.laptop) as data:
        r1 = pinwrites.reply(world.laptop, data, PERSON, pin, {"words": "Emma, can you check the spacing?"})["reply"]
    r2 = pins.record_reply(world.laptop, pin=pin, words="Moved it.", by="laptop helper", agent=LAPTOP_AGENT)
    with PageData(world.laptop) as data:
        s = pinwrites.set_state(world.laptop, data, PERSON, pin, {"state": "wont"})["state"]
    assert s.startswith("pinstate-laptop-") and r1.startswith("pinreply-laptop-")
    [seen] = read(world)["pins"]
    assert [(r["id"], r["by"], r["agent"], r["words"]) for r in seen["replies"]] == [
        (r1, PERSON, "", "Emma, can you check the spacing?"), (r2, "laptop helper", LAPTOP_AGENT, "Moved it.")]
    assert seen["state"] == "wont"


def test_reply_and_state_refusals(world, running):
    pin = make(world, pin_body(a_picture(world)))["pin"]
    assert "no such pin" in refused(pinwrites.reply, 404, world.laptop, PERSON, "pin-laptop-nothere", {"words": "hi"})
    assert "no such pin" in refused(pinwrites.set_state, 404, world.laptop, PERSON, "pin-laptop-nothere", {"state": "done"})
    assert "no such pin" in refused(pinwrites.reply, 404, world.laptop, PERSON, "pin laptop", {"words": "hi"})
    assert "words is empty" in refused(pinwrites.reply, 422, world.laptop, PERSON, pin, {"words": ""})
    assert "words is not text" in refused(pinwrites.reply, 422, world.laptop, PERSON, pin, {})
    assert "longer than the 500" in refused(pinwrites.reply, 422, world.laptop, PERSON, pin, {"words": "w" * 501})
    assert "state is not one of open, done, wont" in refused(pinwrites.set_state, 422, world.laptop, PERSON, pin, {"state": "shipped"})
    assert "state is not one of" in refused(pinwrites.set_state, 422, world.laptop, PERSON, pin, {})
    assert "not a set of fields" in refused(pinwrites.set_state, 422, world.laptop, PERSON, pin, "done")
    assert query(world.laptop, "MATCH (r:PinReply) RETURN count(r) AS n") == [{"n": 0}]
    assert query(world.laptop, "MATCH (s:PinState) RETURN count(s) AS n") == [{"n": 0}]


# ---- the read ----------------------------------------------------------------------------------

def test_the_read_answers_the_contract_shape(world, running):
    pic = a_picture(world)
    h = png(world, "gone")
    (world.laptop / "pictures" / f"{h}.png").unlink()
    missing = pins.record_picture(world.laptop, hash=h, ext="png", width=10, height=20, source="pasted", by="emma")
    drawn = png(world, "drawn")
    pin = make(world, pin_body(pic, x=0.25, y=0.5, w=0.1, h=0.2, drawn=drawn), person="emma")["pin"]
    got = read(world, person="matthew")
    assert got["switched_on"] is False   # the shipped switch file has pins off; the routes turn it on by the switch
    assert got["can_record"] is True and got["why"] == ""
    assert set(got) == {"switched_on", "can_record", "why", "pictures", "pins", "counts", "parts", "helpers", "people"}
    assert [p["id"] for p in got["pictures"]] == sorted([pic, missing], key=lambda i: (
        next(p["at"] for p in got["pictures"] if p["id"] == i), i), reverse=True)
    p1 = next(p for p in got["pictures"] if p["id"] == pic)
    assert p1["here"] is True and p1["url"] == f"/api/pictures/{p1['hash']}.png" and (p1["width"], p1["height"]) == (800, 600)
    assert p1["parts"] == [{"id": CHOICE_MATCH, "title": "History"}] and p1["step"] == "" and p1["seconds"] == ""
    assert next(p for p in got["pictures"] if p["id"] == missing)["here"] is False
    [seen] = got["pins"]
    assert seen["id"] == pin and seen["picture"] == pic and seen["n"] == 1
    assert (seen["x"], seen["y"], seen["w"], seen["h"]) == (0.25, 0.5, 0.1, 0.2)
    assert seen["words"] == "move this above the keyboard row" and seen["by"] == "emma"
    assert seen["drawn_url"] == f"/api/pictures/{drawn}.png" and seen["drawn_here"] is True
    assert seen["to"] == [{"agent": LAPTOP_AGENT, "name": "laptop helper", "heard": False, "heard_at": None}]
    assert seen["state"] == "open" and seen["offer_done"] is False and seen["replies"] == []
    assert seen["parts"] == [{"id": CHOICE_MATCH, "title": "History"}]
    assert got["counts"] == {CHOICE_MATCH: 1}
    assert {"id": CHOICE_MATCH, "title": "History"} in got["parts"] and CHOICE_DRAG in {p["id"] for p in got["parts"]}
    assert LAPTOP_AGENT in {h["id"] for h in got["helpers"]}
    assert got["people"] == ["emma", "jonathan", "matthew"]   # who pinned, who added the picture, and the page's person


def test_a_drawn_copy_that_is_not_in_the_folder_is_not_here(world, running):
    pin = make(world, pin_body(a_picture(world), drawn="cd" * 32))["pin"]
    [seen] = read(world)["pins"]
    assert seen["id"] == pin and seen["drawn_url"] == "/api/pictures/" + "cd" * 32 + ".png" and seen["drawn_here"] is False
    plain = make(world, pin_body(a_picture(world, "b")))["pin"]
    assert next(p for p in read(world)["pins"] if p["id"] == plain)["drawn_url"] == ""


def test_a_copy_without_the_pins_kinds_reads_as_empty(tmp_path, monkeypatch):
    from test_pagedata import make_copy
    root = make_copy(tmp_path / "copy")
    monkeypatch.setattr(pins, "_kinds_allow", lambda kinds: False)
    with PageData(root) as data:
        got = pinstate.read(root, data, "emma")
    assert got["pictures"] == [] and got["pins"] == [] and got["can_record"] is False and got["people"] == ["emma"]
    assert got["why"] == pins.NO_KINDS


# ---- the routes on a real page server ------------------------------------------------------------

def test_the_routes_on_a_real_page_server(world, running, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    pic = a_picture(world)
    page = Page(world.laptop, person="emma")
    try:
        status, _, empty = page.request("GET", "/api/pins")
        assert status == 200 and empty["switched_on"] is True and empty["pins"] == [] and len(empty["pictures"]) == 1
        status, _, made = page.request("POST", "/api/pins", pin_body(pic))
        assert status == 200 and made["n"] == 1 and made["to"] == [LAPTOP_AGENT]
        pin = made["pin"]
        for _ in range(20):   # the page's long-lived reader may trail a write by a moment: a reply to the pin waits until it is read
            if page.request("GET", "/api/pins")[2]["pins"]:
                break
            time.sleep(0.5)
        assert page.request("POST", f"/api/pins/{pin}/reply", {"words": "Looks right to me."})[2]["reply"].startswith("pinreply-")
        assert page.request("POST", f"/api/pins/{pin}/state", {"state": "done"})[2]["state"].startswith("pinstate-")
        for _ in range(20):   # the page's long-lived reader may trail a write by a moment
            status, _, got = page.request("GET", "/api/pins")
            if got["pins"] and got["pins"][0]["state"] == "done":
                break
            time.sleep(0.5)
        [seen] = got["pins"]
        assert seen["id"] == pin and seen["state"] == "done" and seen["by"] == "emma" and seen["replies"][0]["by"] == "emma"
        assert got["counts"] == {} and got["people"] == ["emma", "jonathan"]
        # refusals keep their codes and plain reasons
        status, _, bad = page.request("POST", "/api/pins", pin_body("picture-laptop-nothere"))
        assert status == 404 and bad["ok"] is False and "no such picture" in bad["reason"]
        status, _, bad = page.request("POST", "/api/pins", pin_body(pic, words=""))
        assert status == 422 and "words is empty" in bad["reason"]
        assert page.request("POST", "/api/pins/pin-laptop-nothere/state", {"state": "done"})[0] == 404
        assert page.request("POST", f"/api/pins/{pin}/state", {"state": "nope"})[0] == 422
    finally:
        page.stop()
