"""The server-side fixes for design rounds: a pin's round is decided from what was read before the pin was recorded (no waiting,
no read of the new pin); a further round's owner hears the pin; an explicit `options` wins; a pick whose record fails after the
brief went is retried and never sends a second brief; a page cannot record a version's picture; a failing design read leaves the
design lines out of Talk and not the whole feed. Real `up`, real records."""

import pytest

from gatekeeper import design, designroutes, pictures, pinwrites, pins, talkacts, talkrecords
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_design_records import a_round, a_version, a_version_picture
from test_design_routes import ready_round, refused
from test_pins_pictures import png, refusal
from test_pins_records import a_picture, make, pin_body, running  # noqa: F401  (`running` is a fixture)
from test_talk_chat import feed
from test_talk_messages_records import LAPTOP_AGENT, query, world  # noqa: F401  (fixtures)
from test_talk_routes import Live


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")


class Spy:
    """A stand-in for the page's data that keeps every statement asked of it."""

    def __init__(self, data):
        self.data, self.asked = data, []

    def _read(self, fn):
        return self.data._read(fn)

    def _rows(self, statement, params=None):
        self.asked.append(statement)
        return self.data._rows(statement, params) if params is not None else self.data._rows(statement)


def test_a_pin_is_never_waited_for_or_read_back_to_start_its_round(world, running, on):
    assert not hasattr(pinwrites, "_seen") and not hasattr(pinwrites, "_PINNED")
    pic = a_picture(world)
    made = make(world, pin_body(pic, words="move it up"))
    answer = {"pin": made["pin"], "to": made["to"]}
    with PageData(world.laptop) as data:
        spy = Spy(data)
        design.on_pin(world.laptop, spy, JONATHAN, made["pin"], {"words": "show me options"}, answer, "pasted", "")
    assert answer["round"] and not [s for s in spy.asked if ":Pin" in s]


def test_the_round_of_a_pin_on_a_version_picture_is_owned_by_a_helper_the_pin_went_to(world, running, on, monkeypatch):
    first = a_round(world)
    shot = a_version_picture(world)
    v1 = a_version(world, first, 1, picture=shot)
    monkeypatch.setattr(pins, "owners_of", lambda *a, **k: [])   # no helper serves the part now
    got = make(world, pin_body(shot, words="tighter"))
    assert LAPTOP_AGENT in got["to"], got
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS a", i=got["round"]) == [{"a": LAPTOP_AGENT}]
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_AFTER]->(v) RETURN v.id AS v", i=got["round"]) == [{"v": v1}]
    sent = query(world.laptop, "MATCH (p:Pin {id: $i})-[:SENT_TO]->(a:Agent) RETURN a.id AS a", i=got["pin"])
    assert {"a": LAPTOP_AGENT} in sent


def test_a_first_round_is_owned_by_the_first_helper_the_pin_went_to_or_nobody(world, running, on, monkeypatch):
    pic = a_picture(world)
    got = make(world, pin_body(pic, options=True))
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS a", i=got["round"]) == [{"a": got["to"][0]}]
    monkeypatch.setattr(pins, "owners_of", lambda *a, **k: [])
    nobody = make(world, pin_body(a_picture(world, "b"), options=True))
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a) RETURN count(a) AS n", i=nobody["round"]) == [{"n": 0}]


def test_an_explicit_options_choice_wins_over_the_words_and_the_picture(world, running, on):
    pic = a_picture(world)
    off = make(world, pin_body(pic, words="ugly, show me options", options=False))
    assert "round" not in off and "round_error" not in off
    on_ = make(world, pin_body(pic, words="move it up", options=True))
    assert on_["round"]
    words = make(world, pin_body(pic, words="show me options"))   # no `options`: the words decide
    assert words["round"]
    shot = a_version_picture(world)
    a_version(world, a_round(world), 1, picture=shot)
    unticked = make(world, pin_body(shot, words="tighter", options=False))
    assert "round" not in unticked
    assert make(world, pin_body(shot, words="tighter"))["round"]   # a version picture starts a round unless options is false
    assert query(world.laptop, "MATCH (r:DesignRound) RETURN count(r) AS n")[0]["n"] == 4   # the setup round plus three


def test_a_failed_pick_record_is_tried_once_more_and_then_answers_502_without_a_second_brief(world, running, on, monkeypatch):
    rnd = ready_round(world)
    page = Live(world.laptop)
    real = design.record_pick
    try:
        calls = []

        def once(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                raise design.DesignError("the graph could not be read, so nothing was recorded")
            return real(*a, **k)
        monkeypatch.setattr(design, "record_pick", once)
        status, body = page.post(f"/api/design/{rnd}/pick", {"n": 2})[:2]
        assert status == 200 and body["pick"] and body["message"] and len(calls) == 2
        # a round that fails twice
        other = ready_round(world)
        wait_for(lambda: (page.get(f"/api/design/{other}")[1].get("round") or {}).get("state") == "ready", "the page's reader to show the round ready")   # it follows the gatekeeper a moment behind
        monkeypatch.setattr(design, "record_pick", lambda *a, **k: (_ for _ in ()).throw(design.DesignError("down")))
        status, body = page.post(f"/api/design/{other}/pick", {"n": 1})[:2]
        assert status == 502 and body["ok"] is False and body["message"] and "the brief went to" in body["reason"]
        assert "nothing was recorded" not in body["reason"] and "try again" in body["reason"]
        sent = query(world.laptop, "MATCH (m:Message) RETURN count(m) AS n")[0]["n"]
        wait_for(lambda: any(m["id"] == body["message"] for m in talkrecords.messages_sent(page.server.data)), "the page's reader to show the brief")   # the retry looks for it there
        monkeypatch.setattr(design, "record_pick", real)
        status, again = page.post(f"/api/design/{other}/pick", {"n": 1})[:2]
        assert status == 200 and again["message"] == body["message"]
        assert query(world.laptop, "MATCH (m:Message) RETURN count(m) AS n")[0]["n"] == sent   # no second brief
    finally:
        page.stop()


def test_a_page_cannot_record_a_version_picture(world, running, on):
    got = pictures.store_bytes(world.laptop, png(40, 30))
    body = {"hash": got["hash"], "ext": "png", "source": "design-version"}
    status, text = refusal(pictures.record_route, world.laptop, JONATHAN, body)
    assert status == 422 and "design-version" not in text and "demo-step, pasted, video-frame, capture" in text
    assert query(world.laptop, "MATCH (p:Picture) RETURN count(p) AS n") == [{"n": 0}]
    assert pictures.record_route(world.laptop, JONATHAN, {**body, "source": "pasted"})["picture"]


def test_a_failing_design_read_leaves_the_design_lines_out_of_talk_and_not_the_whole_feed(world, running, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,pins,pins_options")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,pins,pins_options")
    rnd = ready_round(world)
    page = Live(world.laptop)
    try:
        assert any(m["id"].startswith(f"design:{rnd}:") for m in talkacts.flat(feed(page)["team"]["messages"]))
        monkeypatch.setattr(design, "read", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
        got = feed(page)
        assert got["ok"] is True and not any(m["id"].startswith("design:") for m in talkacts.flat(got["team"]["messages"]))
    finally:
        page.stop()
