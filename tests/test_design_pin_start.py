"""A pin that asks for options starts a design round (pinwrites.make_pin calls design.on_pin; POST /api/pins answers `round`):
with `options: true` or the words "show me options"; a pin on a version picture starts a further round with `after` and the
previous owner; switched off no round and `options` is ignored. Real `up`, real records."""

import pytest

from gatekeeper import design
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_design_records import a_round, a_version, a_version_picture
from test_pins_records import a_picture, pin_body, running  # noqa: F401  (`running` is a fixture)
from test_talk_messages_records import LAPTOP_AGENT, query, world  # noqa: F401  (fixtures)
from test_talk_routes import Live


def rounds(world):
    return query(world.laptop, "MATCH (r:DesignRound) RETURN count(r) AS n")[0]["n"]


def test_options_true_or_the_words_start_a_round_with_the_owner(world, running, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")
    pic = a_picture(world)
    page = Live(world.laptop)
    try:
        status, a = page.post("/api/pins", pin_body(pic, options=True))[:2]
        assert status == 200 and a["round"].startswith("designround-") and "round_error" not in a
        status, b = page.post("/api/pins", pin_body(pic, words="ugly, show me options"))[:2]
        assert status == 200 and b["round"] and b["round"] != a["round"]
        status, c = page.post("/api/pins", pin_body(pic, words="move it up"))[:2]
        assert status == 200 and "round" not in c
        assert rounds(world) == 2
        assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS a", i=a["round"]) == [{"a": LAPTOP_AGENT}]
        assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_ON]->(p:Pin) RETURN p.id AS p", i=a["round"]) == [{"p": a["pin"]}]
    finally:
        page.stop()


def test_a_pin_on_a_version_picture_starts_a_further_round_after_it(world, running, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")
    first = a_round(world)
    shot = a_version_picture(world)
    v1 = a_version(world, first, 1, picture=shot)
    page = Live(world.laptop)
    try:
        status, got = page.post("/api/pins", pin_body(shot, words="tighter"))[:2]
        assert status == 200 and got.get("round"), got
        assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_AFTER]->(v:DesignVersion) RETURN v.id AS v", i=got["round"]) == [{"v": v1}]
        assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS a", i=got["round"]) == [{"a": LAPTOP_AGENT}]
    finally:
        page.stop()


def test_switched_off_no_round_and_options_is_ignored(world, running, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    pic = a_picture(world)
    page = Live(world.laptop)
    try:
        status, got = page.post("/api/pins", pin_body(pic, words="show me options", options=True))[:2]
        assert status == 200 and "round" not in got and "round_error" not in got and got["pin"]
        assert rounds(world) == 0
    finally:
        page.stop()
