"""Design rounds, the records (src/gatekeeper/design.py): each write through a real running `up` as the laptop's helper and
its refusals in one plain line, `on_pin` with the switch on and off, `wants_options`, and `read` / `read_round` (shapes and
the states waiting, unowned, ready and picked, the newest pick in force). Real copies with `up` running; Clipboard's people
are Jonathan, Matthew and Emma."""

import json
import re
import time

import pytest

from gatekeeper import design, pageserver, pins, talkrecords
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_hooks import CHOICE_DRAG, CHOICE_MATCH
from test_pins_records import a_picture, make, pin_body, running  # noqa: F401  (`running` is a fixture)
from test_talk_messages_records import CLOUD_AGENT, LAPTOP_AGENT, query, world  # noqa: F401  (fixtures)

BASE, TIP, TIP2 = "a" * 40, "b" * 40, "c" * 40


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")


def refused(fn, *args, **kw):
    with pytest.raises(design.DesignError) as e:
        fn(*args, **kw)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


def a_round(world, **kw):
    pin = kw.pop("pin", None) or make(world, pin_body(a_picture(world)))["pin"]
    args = dict(pin=pin, by=JONATHAN, owner=LAPTOP_AGENT)
    return design.start_round(world.laptop, **{**args, **kw})


def a_version(world, rnd, n=1, **kw):
    args = dict(round=rnd, agent=LAPTOP_AGENT, n=n, title=f"Version {n}", branch=f"design/ab12cd34-v{n}", base=BASE, commit=TIP,
                files=["src/paste.tsx", "src/row.tsx"])
    return design.record_version(world.laptop, **{**args, **kw})


def a_version_picture(world, tag="v1"):
    return pins.record_picture(world.laptop, hash=__import__("test_pins_records").png(world, tag), ext="png", width=400,
                               height=300, source=design.SOURCE, by=LAPTOP_AGENT, part=CHOICE_MATCH)


def read(world):
    with PageData(world.laptop) as data:
        return design.read(world.laptop, data, JONATHAN)


# ---- the names, the switch, the words --------------------------------------------------------------

def test_the_constants_ids_and_slip_lines():
    assert (design.ROUND, design.VERSION, design.ADVICE, design.PICK) == ("DesignRound", "DesignVersion", "DesignAdvice", "DesignPick")
    assert design.SWITCH == "pins_options" and design.SOURCE == "design-version" and pins.SOURCES[-1] == design.SOURCE
    assert (design.COUNT_DEFAULT, design.COUNT_MIN, design.COUNT_MAX) == (4, 3, 4)
    assert "show me options" in design.OPTION_WORDS and "ugly" in design.LOOK_WORDS
    assert re.fullmatch(r"designround-laptop-[0-9a-f]{16}", design.round_id("laptop"))
    assert re.fullmatch(r"designversion-laptop-[0-9a-f]{16}", design.version_id("laptop"))
    assert re.fullmatch(r"designadvice-laptop-[0-9a-f]{16}", design.advice_id("laptop"))
    assert re.fullmatch(r"designpick-laptop-[0-9a-f]{16}", design.pick_id("laptop"))
    assert len(set(design.SLIP_LINES)) == len(design.SLIP_LINES) == 13


def test_switched_on_needs_pins_and_pins_options(monkeypatch, tmp_path):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    assert design.switched_on(tmp_path) is True   # the shipped file has both on
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")
    assert design.switched_on(tmp_path) is True


def test_switched_off_when_the_file_has_pins_options_off(options_off, monkeypatch, tmp_path):
    assert design.switched_on(tmp_path) is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    assert design.switched_on(tmp_path) is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins_options")
    assert design.switched_on(tmp_path) is True   # the environment turns it on for a run


def test_wants_options_reads_whole_words_in_any_case():
    for words in ("ugly, show me options", "SHOW ME  OPTIONS please", "options?", "give me options", "Show options"):
        assert design.wants_options(words, None) and design.wants_options(words, False), words
    for words in ("optional", "this is ugly", "an option", "", None, 5):
        assert not design.wants_options(words, None), words
    assert design.wants_options("move it", True) is True
    assert design.wants_options("move it", "yes") is False   # only True asks


# ---- recording -------------------------------------------------------------------------------------

def test_a_round_its_versions_the_advice_and_a_pick_are_recorded_with_their_links(world, running):
    assert design.may_record(world.laptop) == (True, "")
    pin = make(world, pin_body(a_picture(world)))["pin"]
    rnd = design.start_round(world.laptop, pin=pin, by=JONATHAN, owner=LAPTOP_AGENT, count=3)
    assert rnd.startswith("designround-laptop-")
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i}) RETURN r.by AS by, r.count AS count, r.at AS at", i=rnd)[0]["count"] == "3"
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_ON]->(p:Pin) RETURN p.id AS p", i=rnd) == [{"p": pin}]
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS a", i=rnd) == [{"a": LAPTOP_AGENT}]
    shot = a_version_picture(world)
    v1 = a_version(world, rnd, 1, picture=shot)
    v2 = a_version(world, rnd, 2, files=json.dumps(["x.py"]), commit=TIP2)
    [row] = query(world.laptop, "MATCH (v:DesignVersion {id: $i}) RETURN v.n AS n, v.title AS title, v.branch AS b, v.base AS base, "
                                "v.commit AS c, v.files AS files, v.by AS by", i=v1)
    assert row == {"n": "1", "title": "Version 1", "b": "design/ab12cd34-v1", "base": BASE, "c": TIP,
                   "files": '["src/paste.tsx","src/row.tsx"]', "by": LAPTOP_AGENT}
    assert query(world.laptop, "MATCH (v:DesignVersion {id: $i}) RETURN v.files AS f", i=v2) == [{"f": '["x.py"]'}]
    assert query(world.laptop, "MATCH (v:DesignVersion {id: $i})-[:VERSION_OF]->(r:DesignRound) RETURN r.id AS r", i=v1) == [{"r": rnd}]
    assert query(world.laptop, "MATCH (a:Agent)-[:MADE_VERSION]->(v:DesignVersion) RETURN count(v) AS n") == [{"n": 2}]
    assert query(world.laptop, "MATCH (v:DesignVersion {id: $i})-[:SHOWN_AS]->(p:Picture) RETURN p.id AS p, p.source AS s", i=v1) == [{"p": shot, "s": "design-version"}]
    assert query(world.laptop, "MATCH (v:DesignVersion {id: $i})-[:SHOWN_AS]->(p:Picture) RETURN count(p) AS n", i=v2) == [{"n": 0}]
    adv = design.record_advice(world.laptop, round=rnd, agent=LAPTOP_AGENT, n=2, why="the row stays where the thumb is")
    assert query(world.laptop, "MATCH (a:DesignAdvice {id: $i})-[:ADVICE_OF]->(r:DesignRound) RETURN a.n AS n, a.why AS w, r.id AS r", i=adv) == [
        {"n": "2", "w": "the row stays where the thumb is", "r": rnd}]
    assert query(world.laptop, "MATCH (a:Agent)-[:ADVISED]->(x:DesignAdvice) RETURN a.id AS a, x.id AS x") == [{"a": LAPTOP_AGENT, "x": adv}]
    msg = talkrecords.record_message(world.laptop, LAPTOP_AGENT, "Emma picked version 2", by=JONATHAN)
    plain = design.record_pick(world.laptop, round=rnd, by=JONATHAN, n=2, message=msg)
    mix = design.record_pick(world.laptop, round=rnd, by=JONATHAN, words="left side of 1, right side of 2")
    assert query(world.laptop, "MATCH (k:DesignPick {id: $i})-[:PICK_IN]->(r:DesignRound) RETURN k.n AS n, k.words AS w, k.message AS m, k.by AS by", i=plain) == [
        {"n": "2", "w": "", "m": msg, "by": JONATHAN}]
    assert query(world.laptop, "MATCH (k:DesignPick {id: $i}) RETURN k.n AS n, k.words AS w, k.message AS m", i=mix) == [
        {"n": "", "w": "left side of 1, right side of 2", "m": ""}]
    # a round with no owner and no earlier version, and a further round after a version
    bare = design.start_round(world.laptop, pin=make(world, pin_body(a_picture(world, "b", part=CHOICE_DRAG)))["pin"], by=JONATHAN)
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a) RETURN count(a) AS n", i=bare) == [{"n": 0}]
    again = make(world, pin_body(shot))["round"]   # a pin on a version's picture starts the next round by itself while the switch is on
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_AFTER]->(v:DesignVersion) RETURN v.id AS v", i=again) == [{"v": v1}]


def test_every_refusal_is_one_plain_line_and_records_nothing(world, ups):  # noqa: F811
    from test_talk_messages_records import with_agents
    pin_id = "pin-laptop-0123456789abcdef"
    assert refused(design.start_round, world.laptop, pin=pin_id, by=JONATHAN) == "All-Nighter is not running, so nothing was recorded."
    assert design.may_record(world.laptop) == (False, "All-Nighter is not running, so nothing was recorded.")
    with_agents(world, ups)
    import test_pins_records as t
    from test_pins_records import take
    pic = a_picture(world)
    pin = make(world, pin_body(pic))["pin"]
    count = lambda kind: query(world.laptop, f"MATCH (n:{kind}) RETURN count(n) AS n")[0]["n"]
    # the round
    assert "not a valid id" in refused(design.start_round, world.laptop, pin="no good", by=JONATHAN)
    assert "is not a pin" in refused(design.start_round, world.laptop, pin=pic, by=JONATHAN)
    assert "is not a pin" in refused(design.start_round, world.laptop, pin="pin-laptop-nothere", by=JONATHAN)
    assert "not an AI helper in the plan" in refused(design.start_round, world.laptop, pin=pin, by=JONATHAN, owner=pic)
    assert "is not a design version" in refused(design.start_round, world.laptop, pin=pin, by=JONATHAN, after=pic)
    assert "name of who pinned it is empty" in refused(design.start_round, world.laptop, pin=pin, by=" ")
    for bad in (2, 5, "four", True, None, 3.5):
        assert "number of versions asked" in refused(design.start_round, world.laptop, pin=pin, by=JONATHAN, count=bad)
    assert count("DesignRound") == 0
    rnd = design.start_round(world.laptop, pin=pin, by=JONATHAN, owner=LAPTOP_AGENT, count="4")
    assert "already started a design round" in refused(design.start_round, world.laptop, pin=pin, by=JONATHAN)
    assert count("DesignRound") == 1
    # the version
    shot = a_version_picture(world)
    assert "is not a design round" in refused(a_version, world, pin)
    assert "not a valid id" in refused(a_version, world, "No Good")
    assert "not an AI helper in the plan" in refused(a_version, world, rnd, agent=pic)
    for bad in (0, -1, "x", True, 1.5):
        assert "version's number" in refused(a_version, world, rnd, n=bad)
    assert "title is empty" in refused(a_version, world, rnd, title="  ")
    assert "title is 121 characters, longer than the 120 allowed" in refused(a_version, world, rnd, title="t" * 121)
    assert "branch's name" in refused(a_version, world, rnd, branch="")
    assert "branch's name" in refused(a_version, world, rnd, branch="has space")
    assert "branch's name" in refused(a_version, world, rnd, branch="b" * 201)
    for field in ("base", "commit"):
        assert f"{field} is not a 40-character git id" in refused(a_version, world, rnd, **{field: "abc"})
        assert f"{field} is not a 40-character git id" in refused(a_version, world, rnd, **{field: "A" * 40})
    assert "changed files are not a list" in refused(a_version, world, rnd, files="nope")
    assert "changed files are not a list" in refused(a_version, world, rnd, files={"a": 1})
    assert "more than the 50 allowed" in refused(a_version, world, rnd, files=[f"f{i}" for i in range(51)])
    assert "longer than 300" in refused(a_version, world, rnd, files=["p" * 301])
    assert "path is not text" in refused(a_version, world, rnd, files=[1])
    assert "not a picture" in refused(a_version, world, rnd, picture=pin)
    assert "is not a picture of a design version" in refused(a_version, world, rnd, picture=pic)   # a pasted picture
    assert count("DesignVersion") == 0
    ok = a_version(world, rnd, 1, picture=shot, files=[f"f{i}" for i in range(50)], title="t" * 120)
    assert ok.startswith("designversion-laptop-")
    assert "version 1 of that round is already recorded" in refused(a_version, world, rnd, n=1)
    assert count("DesignVersion") == 1
    # the advice
    assert "is not a design round" in refused(design.record_advice, world.laptop, round=pin, agent=LAPTOP_AGENT, n=1, why="x")
    assert "not an AI helper in the plan" in refused(design.record_advice, world.laptop, round=rnd, agent=pic, n=1, why="x")
    assert "version picked" in refused(design.record_advice, world.laptop, round=rnd, agent=LAPTOP_AGENT, n=0, why="x")
    assert "not one of that round's versions" in refused(design.record_advice, world.laptop, round=rnd, agent=LAPTOP_AGENT, n=2, why="x")
    assert "line of why is empty" in refused(design.record_advice, world.laptop, round=rnd, agent=LAPTOP_AGENT, n=1, why=" ")
    assert "longer than the 300" in refused(design.record_advice, world.laptop, round=rnd, agent=LAPTOP_AGENT, n=1, why="w" * 301)
    assert "more than one line" in refused(design.record_advice, world.laptop, round=rnd, agent=LAPTOP_AGENT, n=1, why="a\nb")
    assert count("DesignAdvice") == 0
    # the pick
    assert "is not a design round" in refused(design.record_pick, world.laptop, round=pin, by=JONATHAN, n=1)
    assert "has neither" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN)
    assert "has neither" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN, words="  ")
    assert "not one of that round's versions" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN, n=3)
    assert "version picked" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN, n="x")
    assert "longer than the 500" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN, words="w" * 501)
    assert "character that cannot be kept" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN, words="a\x00b")
    assert "name of who picked is empty" in refused(design.record_pick, world.laptop, round=rnd, by="", n=1)
    assert "is not a message" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN, n=1, message=pin)
    assert "not a valid id" in refused(design.record_pick, world.laptop, round=rnd, by=JONATHAN, n=1, message="no good")
    assert "is not a copy folder" in refused(design.record_pick, world.laptop / "graph", round=rnd, by=JONATHAN, n=1)
    assert count("DesignPick") == 0


# ---- a pin starts a round ---------------------------------------------------------------------------

def test_on_pin_starts_a_round_only_with_the_switch_on_and_a_pin_that_asks(world, running, on, options_off_later):
    pic = a_picture(world)
    asked = make(world, pin_body(pic, words="move it up"))
    plain = make(world, pin_body(pic, words="move it up"))
    ticked = make(world, pin_body(pic, words="move it up"))
    answer = {"pin": asked["pin"], "to": asked["to"]}
    with PageData(world.laptop) as data:
        design.on_pin(world.laptop, data, JONATHAN, asked["pin"], {"words": "ugly, show me options"}, answer)
        assert answer["round"].startswith("designround-laptop-") and "round_error" not in answer
        quiet = {"pin": plain["pin"], "to": plain["to"]}
        design.on_pin(world.laptop, data, JONATHAN, plain["pin"], {"words": "move it up"}, quiet)
        assert quiet == {"pin": plain["pin"], "to": plain["to"]}   # no ask, no round
        box = {"pin": ticked["pin"], "to": ticked["to"]}
        design.on_pin(world.laptop, data, JONATHAN, ticked["pin"], {"words": "move it up", "options": True}, box)
        assert box["round"]
        dup = {"to": asked["to"]}
        design.on_pin(world.laptop, data, JONATHAN, asked["pin"], {"words": "options"}, dup)
        assert "already started" in dup["round_error"] and "round" not in dup   # the pin itself stands
    [row] = query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS a", i=answer["round"])
    assert row == {"a": LAPTOP_AGENT}
    assert query(world.laptop, "MATCH (r:DesignRound) RETURN count(r) AS n") == [{"n": 2}]
    # no helper owns the part: a round with no owner
    other = make(world, pin_body(a_picture(world, "b", part=CHOICE_DRAG), words="move it up"))
    answer = {"to": other["to"]}
    with PageData(world.laptop) as data:
        design.on_pin(world.laptop, data, JONATHAN, other["pin"], {"words": "show me options"}, answer)
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a) RETURN count(a) AS n", i=answer["round"]) == [{"n": 0}]
    # switched off: nothing, whatever the pin says
    options_off_later()
    off = make(world, pin_body(pic, words="move it up"))
    answer = {"to": off["to"]}
    with PageData(world.laptop) as data:
        design.on_pin(world.laptop, data, JONATHAN, off["pin"], {"words": "show me options", "options": True}, answer)
    assert answer == {"to": off["to"]}
    assert query(world.laptop, "MATCH (r:DesignRound) RETURN count(r) AS n") == [{"n": 3}]


def test_a_pin_on_a_version_picture_starts_the_next_round_after_that_version_with_the_same_owner(world, running, on):
    first = a_round(world)
    shot = a_version_picture(world)
    v1 = a_version(world, first, 1, picture=shot)
    pin = make(world, pin_body(shot, words="tighter"))
    again = pin["round"]   # make_pin started the next round itself: a pin on a version picture always does
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_AFTER]->(v:DesignVersion) RETURN v.id AS v", i=again) == [{"v": v1}]
    assert query(world.laptop, "MATCH (r:DesignRound {id: $i})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS a", i=again) == [{"a": LAPTOP_AGENT}]
    with PageData(world.laptop) as data:
        got = design.read_round(world.laptop, data, JONATHAN, again)
    assert got["after"] == v1 and got["owner"]["id"] == LAPTOP_AGENT and got["picture"]["source"] == "design-version"


# ---- reading -----------------------------------------------------------------------------------------

def test_read_gives_each_round_its_state_versions_advice_and_the_newest_pick(world, running, on):
    empty = read(world)
    assert empty == {"switched_on": True, "can_record": True, "why": "", "rounds": [],
                     "owners": {"choice-laptop-history": [{"id": "agent-laptop-1", "name": "laptop helper"}]}}   # the part its helper's current task serves
    pic = a_picture(world)
    pin = make(world, pin_body(pic, words="ugly, show me options"))
    rnd = pin["round"]   # make_pin started the round for the pin that asks
    [r] = read(world)["rounds"]
    assert r["id"] == rnd and r["state"] == "waiting" and r["count"] == 4 and r["by"] == JONATHAN and r["at"].endswith("Z")
    assert r["pin"] == {"id": pin["pin"], "n": 1, "words": "ugly, show me options", "picture": pic, "x": 0.25, "y": 0.5, "w": 0.0, "h": 0.0}
    assert r["picture"]["id"] == pic and r["picture"]["url"].startswith("/api/pictures/") and r["picture"]["source"] == "pasted"
    assert set(r["picture"]) == {"id", "hash", "ext", "url", "width", "height", "step", "step_title", "source"}
    assert r["owner"] == {"id": LAPTOP_AGENT, "name": "laptop helper"} and r["after"] == "" and r["versions"] == []
    assert r["advice"] is None and r["pick"] is None and [p["id"] for p in r["parts"]] == [CHOICE_MATCH]
    # versions in, no advice yet: still waiting
    shot = a_version_picture(world)
    a_version(world, rnd, 2, picture=shot, title="Second")
    a_version(world, rnd, 1, title="First", files=["a.py"])
    [r] = read(world)["rounds"]
    assert r["state"] == "waiting" and [v["n"] for v in r["versions"]] == [1, 2]
    one, two = r["versions"]
    assert one["picture"] is None and one["files"] == ["a.py"] and one["title"] == "First" and one["base"] == BASE and one["commit"] == TIP
    assert two["picture"]["id"] == shot and two["picture"]["url"] == f"/api/pictures/{two['picture']['hash']}.png"
    assert two["picture"]["here"] is True and set(two["picture"]) == {"id", "hash", "ext", "url", "width", "height", "here"}
    assert set(one) == {"id", "n", "title", "branch", "base", "commit", "files", "at", "by", "picture"}
    design.record_advice(world.laptop, round=rnd, agent=LAPTOP_AGENT, n=2, why="the clearest")
    [r] = read(world)["rounds"]
    assert r["state"] == "ready" and r["advice"]["n"] == 2 and r["advice"]["why"] == "the clearest" and r["advice"]["by"] == LAPTOP_AGENT
    assert set(r["advice"]) == {"n", "why", "by", "at", "who"} and r["advice"]["who"] == "laptop helper"
    design.record_pick(world.laptop, round=rnd, by=JONATHAN, n=1)
    time.sleep(1.1)   # `at` is whole seconds: the newer pick must be a second later
    newest = design.record_pick(world.laptop, round=rnd, by=JONATHAN, words="left of 1, right of 2")
    [r] = read(world)["rounds"]
    assert r["state"] == "picked" and r["pick"]["id"] == newest and r["pick"]["n"] is None
    assert r["pick"]["words"] == "left of 1, right of 2" and r["pick"]["by"] == JONATHAN and r["pick"]["message"] == ""
    assert set(r["pick"]) == {"id", "n", "words", "by", "at", "message"}


def test_a_round_with_no_owner_is_unowned_until_advice_arrives_and_read_round_finds_one(world, running, on):
    pin = make(world, pin_body(a_picture(world, "b", part=CHOICE_DRAG), words="options"))
    rnd = pin["round"]   # make_pin started the round for the pin that asks
    other = a_round(world)
    rounds = {r["id"]: r for r in read(world)["rounds"]}
    assert rounds[rnd]["state"] == "unowned" and rounds[rnd]["owner"] is None and rounds[other]["state"] == "waiting"
    assert rounds[rnd]["parts"] == [] or all(set(p) == {"id", "title"} for p in rounds[rnd]["parts"])
    with PageData(world.laptop) as data:
        assert design.read_round(world.laptop, data, JONATHAN, rnd)["id"] == rnd
        assert design.read_round(world.laptop, data, JONATHAN, "designround-laptop-nothere") is None
        assert [r["id"] for r in design.read(world.laptop, data, JONATHAN)["rounds"]] == sorted(rounds, key=lambda i: (rounds[i]["at"], i), reverse=True)


def test_read_says_when_the_switch_is_off_but_still_gives_the_records(world, running, options_off):
    rnd = a_round(world)
    answer = read(world)
    assert answer["switched_on"] is False and answer["can_record"] is True and answer["why"] == ""
    assert [r["id"] for r in answer["rounds"]] == [rnd]   # records arrive and are read whatever the switch says
    assert pageserver.switches(world.laptop).get("pins_options") is False


def test_owners_map_each_live_part_to_the_helpers_serving_it(monkeypatch):
    from gatekeeper import handout

    class Data:
        def helpers(self):
            return {"helpers": [
                {"id": "a1", "name": "emma-claude", "tool": "claude-code", "works": [{"id": "w1", "at": "2026-12-10T10:00:00Z", "choices": [{"id": "p1"}]}]},
                {"id": "a2", "name": "", "tool": "claude-code", "works": [{"id": "w2", "at": "2026-12-10T10:00:00Z", "choices": [{"id": "p1"}, {"id": "gone"}]}]},
                {"id": "a3", "name": "idle", "tool": "claude-code", "works": []}]}
    monkeypatch.setattr(handout, "_plan", lambda data: {"p1", "p2"})
    assert design._owners(Data()) == {"p1": [{"id": "a1", "name": "emma-claude"}, {"id": "a2", "name": "a2"}]}
