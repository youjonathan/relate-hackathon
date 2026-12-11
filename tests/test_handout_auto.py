"""All-Nighter hands unbuilt parts to free helpers itself (docs/handout.md, "All-Nighter hands parts out itself"), behind the
switches `orchestrator_decides` and `talk`: the pick and its rank, one laptop recording, the words, Talk showing the hand-out
as a done thing, hearing by the named helper only, and two real copies that sync. No model is asked."""

import threading
from datetime import datetime, timedelta, timezone

import pytest

import test_handout_records as hr
from gatekeeper import client, handout, handoutauto, talkacts, talkchat, talknext
from gatekeeper.always_on import AlwaysOn
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.pagedata import PageData
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, World
from test_handout_heard import context, hook, name_of, step, heard_handouts, two_helpers, hand, world as heard_world, on as heard_on  # noqa: F401
from test_handout_records import world as records_world  # noqa: F401
from test_talk_chat import LINES, event, fullpage, full, by_id, feed, helper  # noqa: F401
from test_talk_routes import standin  # noqa: F401

BOTH_ON = "orchestrator_decides,talk"


@pytest.fixture(autouse=True)
def fresh():
    for d in (handoutauto._RECENT, handoutauto._SEEN, handoutauto._WAIT):
        d.clear()
    yield
    for d in (handoutauto._RECENT, handoutauto._SEEN, handoutauto._WAIT):
        d.clear()


@pytest.fixture
def switch_on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", BOTH_ON)


# ---- a laptop's tick with the plan read stubbed: who records ----------------------------------------------------

class Plan:
    """What a tick reads and writes, in memory: the hand-offs in force, and a `record` that adds one."""

    def __init__(self, monkeypatch, tmp_path, me, helpers, ev=None, rooms=None, held=None, quiet=()):
        self.me, self.helpers, self.ev, self.rooms = me, helpers, ev or event(["a", "b", "c"], LINES), rooms
        self.held, self.calls, self.pinned_seen = dict(held or {}), [], []
        plan = self

        class Data:
            def changes(self):
                return {"changes": [{"id": "v2", "current": True}]}

            def rooms(self):
                return plan.rooms or []

            def copies(self):   # every other laptop wrote a record a minute ago, except the quiet ones
                return {"others": [{"copy": h["laptop"], "newest_record_at": "2000-01-01T00:00:00Z" if h["laptop"] in quiet
                                    else (datetime.now(timezone.utc) - timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")}
                                   for h in plan.helpers if h["laptop"] != plan.me]}

            def close(self):
                pass

        monkeypatch.setattr("gatekeeper.pagedata.PageData", lambda copy: Data())
        monkeypatch.setattr(handoutauto, "_helpers_event", lambda data, project: (plan.helpers, plan.ev))
        monkeypatch.setattr(handout, "current", lambda data: dict(plan.held))
        monkeypatch.setattr(handout, "record", self.record)
        monkeypatch.setattr(client, "copy_name", lambda d: plan.me)
        self.dir = tmp_path / me   # a laptop's own folder: the picks it saw at its last tick are its own
        for memory in (handoutauto._RECENT, handoutauto._SEEN, handoutauto._WAIT):   # a new Plan is a new run of the laptop
            memory.clear()

    def record(self, copy_dir, part, laptop, why, by="", replaces=None, brief=""):
        hid = f"handout-{laptop}-{len(self.calls):016x}"
        self.calls.append({"part": part, "laptop": laptop, "why": why, "by": by, "replaces": replaces, "brief": brief, "id": hid})
        self.held[part] = {"handout": hid, "laptop": laptop, "by": by, "why": why, "at": "2026-12-10T10:00:00Z", "brief": brief}
        return hid

    def tick(self, times=2):
        """`times` ticks: a pick is recorded at the second tick it holds."""
        return [h for _ in range(times) for h in handoutauto.tick(self.dir, "now")]


def three(tmp_path, monkeypatch, me, **kw):
    hs = [helper("x", laptop="one"), helper("y", laptop="two"), helper("z", laptop="three")]
    return Plan(monkeypatch, tmp_path, me, hs, **kw)


def test_without_readings_the_pick_is_the_first_free_helper_in_the_records_order_and_only_its_laptop_records(tmp_path, monkeypatch, switch_on):
    for me, expected in (("one", 1), ("two", 0), ("three", 0)):
        p = three(tmp_path, monkeypatch, me)
        assert (len(p.tick()), len(p.calls)) == (expected, expected)
    p = three(tmp_path, monkeypatch, "one")
    p.tick()
    [c] = p.calls
    assert (c["part"], c["laptop"], c["by"], c["replaces"]) == ("b", "one", "", None)   # b answers the most points (45)
    assert c["brief"] == "Build “B”. You are the only one on it."
    assert c["why"] == "Handed by All-Nighter: x takes “B”: it answers 2 of the 3 scoring lines, and x's usage is not known."


def test_with_readings_the_pick_is_the_first_in_the_room_rank_the_same_on_every_laptop(tmp_path, monkeypatch, switch_on):
    monkeypatch.setenv("RELATE_SWITCHES_ON", BOTH_ON + ",room")
    rows = [{"copy": "one", "tool": "claude", "reading": "near", "left": 0, "at": "t"},
            {"copy": "two", "tool": "claude", "reading": "room", "left": 60, "at": "t"},
            {"copy": "three", "tool": "claude", "reading": "room", "left": 20, "at": "t"}]
    recorded = {}
    for me in ("one", "two", "three"):
        p = three(tmp_path, monkeypatch, me, rooms=rows)
        p.tick()
        recorded[me] = [(c["part"], c["laptop"]) for c in p.calls]
    assert recorded == {"one": [], "two": [("b", "two")], "three": []}   # two has the most left: the one laptop that records
    p = three(tmp_path, monkeypatch, "two", rooms=rows)
    p.tick()
    assert p.calls[0]["why"].endswith("it answers 2 of the 3 scoring lines, and two has 60% of their usage left.")


def test_the_loop_stops_at_a_pick_on_another_laptop_and_each_laptop_hands_one_part_to_its_free_helper(tmp_path, monkeypatch, switch_on):
    store = {}
    for me in ("one", "two", "three", "one"):   # each laptop's tick, then the first again: all three parts are handed, none twice
        p = three(tmp_path, monkeypatch, me, held=store)
        p.tick()
        store = p.held
    assert {part: h["laptop"] for part, h in store.items()} == {"b": "one", "a": "two", "c": "three"}   # the most points first, the helpers in the records' order
    assert all(h["by"] == "" for h in store.values())


def test_a_laptop_that_picks_itself_again_after_a_hand_out_goes_on_until_the_pick_is_elsewhere(tmp_path, monkeypatch, switch_on):
    hs = [helper("x", laptop="one"), helper("y", laptop="one"), helper("z", laptop="two")]
    p = Plan(monkeypatch, tmp_path, "one", hs)
    p.tick()
    assert [c["part"] for c in p.calls] == ["b"]   # a laptop holding an unstarted hand-off is not offered a second part, so the next pick is two's


def test_a_persons_hand_out_and_a_take_back_are_never_replaced_or_undone(tmp_path, monkeypatch, switch_on):
    held = {"b": {"handout": "h-p", "laptop": "two", "by": "jonathan", "why": "Chosen in Talk: y takes “B”", "at": "2026-12-10T09:00:00Z", "brief": ""},
            "c": {"handout": "h-t", "laptop": "", "by": "jonathan", "why": "Taken back", "at": "2026-12-10T09:00:00Z", "brief": ""}}
    for me in ("one", "two", "three"):
        p = three(tmp_path, monkeypatch, me, held=held)
        p.tick()
        assert [c["part"] for c in p.calls] in ([], ["a"])   # only the part nobody holds and nobody took back
        assert p.held["b"]["handout"] == "h-p" and p.held["c"]["handout"] == "h-t"
    assert [c["laptop"] for c in p.calls] == [] and p.held["b"]["by"] == "jonathan"


def test_a_part_a_helper_already_builds_is_not_handed_out(tmp_path, monkeypatch, switch_on):
    hs = [helper("x", laptop="one", works=[("w", "t", ["a", "b", "c"])]), helper("y", laptop="one")]
    p = Plan(monkeypatch, tmp_path, "one", hs)
    assert p.tick() == [] and p.calls == []


def open_pin(part, by="jonathan", state="open"):
    """A pin as `talknext.pins_read` gives it."""
    return {"id": f"pin-{part}", "at": "2026-12-10T09:00:00Z", "by": by, "words": "fix this", "step": "", "parts": [(part, part.title())],
            "to": [], "state": state, "state_id": "", "state_at": "", "state_by": ""}


def test_the_pins_hook_gives_what_talks_take_item_reads_and_is_passed_to_take_part(tmp_path, monkeypatch, switch_on):
    hs = [helper("x", laptop="one")]
    ev = event(["a", "b", "c", "d"], LINES)
    monkeypatch.setattr(talknext, "pins_read", lambda data: [open_pin("d"), open_pin("a", state="done")])
    got = handoutauto.pinned(object(), hs, ev)
    assert list(got) == ["d"] and got["d"]["pins"][0]["by"] == "jonathan"   # an open pin no helper serves; a done pin counts for nothing
    busy = [helper("x", laptop="one", works=[("w", "t", ["d"])])]
    assert handoutauto.pinned(object(), busy, ev) is None   # a helper already serves the part
    monkeypatch.setattr(talknext, "pins_read", lambda data: [])
    assert handoutauto.pinned(object(), hs, ev) is None
    real = talkchat.take_part
    seen = []

    def with_pins(helpers, event, handouts, versions, held=None, pinned=None):
        seen.append(pinned)
        return real(helpers, event, handouts, versions, held)

    monkeypatch.setattr(talkchat, "take_part", with_pins)
    three(tmp_path, monkeypatch, "one").tick()
    assert seen and set(seen) == {None}   # no pins: nothing is passed
    seen.clear()
    monkeypatch.setattr(handoutauto, "pinned", lambda data, helpers, event: {"b": ["Jonathan"]})
    three(tmp_path / "p", monkeypatch, "one").tick()
    assert seen and all(x == {"b": ["Jonathan"]} for x in seen)


def test_with_pins_on_a_pinned_part_that_answers_no_scoring_line_is_handed_out(tmp_path, monkeypatch, switch_on):
    ev = event(["d"], LINES)   # d answers no line
    plain = Plan(monkeypatch, tmp_path / "plain", "one", [helper("x", laptop="one")], ev=ev)
    plain.tick()
    assert plain.calls == []   # without a pin, d is never offered
    monkeypatch.setattr(talknext, "pins_read", lambda data: [open_pin("d")])
    p = Plan(monkeypatch, tmp_path / "pin", "one", [helper("x", laptop="one")], ev=ev)
    p.tick()
    assert [(c["part"], c["laptop"], c["by"]) for c in p.calls] == [("d", "one", "")]
    assert p.calls[0]["why"] == "Handed by All-Nighter: x takes “D”: it answers 0 of the 3 scoring lines, it has an open pin from Jonathan, and x's usage is not known."


def test_with_pins_off_the_real_pins_read_gives_no_pins_and_nothing_changes(tmp_path, monkeypatch, pins_off, switch_on):
    class Data:   # a copy that holds one open pin: with the switch `pins` on the real read gives it
        root = tmp_path

        def _read(self, fn):
            return fn()

        def _rows(self, query):
            return {talknext._PINS: [{"id": "p1", "at": "2026-12-10T09:00:00Z", "by": "jonathan", "words": "fix"}]}.get(query, [])

        def _log_entries(self):
            return [], None

    data = Data()
    monkeypatch.setattr("gatekeeper.pins._kinds_allow", lambda kinds: True)
    monkeypatch.setattr("gatekeeper.research._kinds_in_force", lambda root: None)
    monkeypatch.setattr("gatekeeper.pins.tied_seqs", lambda entries, states: {})
    assert talknext.pins_read(data) == []   # the switch `pins` is off (`pins_off`, then the run's own names on): no pins whatever the copy holds
    monkeypatch.setenv("RELATE_SWITCHES_ON", BOTH_ON + ",pins")
    assert [p["id"] for p in talknext.pins_read(data)] == ["p1"]   # the same copy with the switch on does give its pin
    monkeypatch.setenv("RELATE_SWITCHES_ON", BOTH_ON)
    assert handoutauto.pinned(data, [helper("x")], event(["a", "d"], LINES)) is None
    ev = event(["a", "b", "c", "d"], LINES)
    p = Plan(monkeypatch, tmp_path, "one", [helper("x", laptop="one"), helper("y", laptop="one")], ev=ev)
    p.tick()
    assert p.calls and "d" not in [c["part"] for c in p.calls]   # d answers no line and no pin counts


def test_a_part_a_person_took_back_is_not_offered_by_its_open_pin(tmp_path, monkeypatch, switch_on):
    back = {"handout": "h-t", "laptop": "", "by": "jonathan", "why": "Taken back", "at": "2026-12-10T09:00:00Z", "brief": ""}
    ev = event(["a", "b"], LINES)
    for taken in (["a"], ["a", "b"]):   # one part taken back, then every part taken back, each with its open pin
        monkeypatch.setattr(talknext, "pins_read", lambda data, taken=taken: [open_pin(k) for k in taken])
        p = Plan(monkeypatch, tmp_path / "".join(taken), "one", [helper("x", laptop="one")], ev=event(taken, LINES) if len(taken) == 1 else ev,
                 held={k: dict(back) for k in taken})
        assert p.tick(times=4) == [] and p.calls == []
        assert all(p.held[k]["handout"] == "h-t" for k in taken)


def test_a_take_part_without_the_pinned_keyword_is_never_given_it(tmp_path, monkeypatch, switch_on):
    real = talkchat.take_part
    monkeypatch.setattr(talkchat, "take_part", lambda helpers, event, handouts, versions, held=None: real(helpers, event, handouts, versions, held))
    monkeypatch.setattr(handoutauto, "pinned", lambda data, helpers, event: {"b": ["Jonathan"]})
    p = three(tmp_path, monkeypatch, "one")
    assert len(p.tick()) == 1   # no TypeError, and the choice is made without pins


def test_a_pick_seen_once_is_not_recorded_and_one_seen_twice_is(tmp_path, monkeypatch, switch_on):
    p = three(tmp_path, monkeypatch, "one")
    assert p.tick(times=1) == [] and p.calls == []
    assert len(p.tick(times=1)) == 1 and len(p.calls) == 1
    q = three(tmp_path / "x", monkeypatch, "one")   # a pick that changes between ticks starts the count again
    q.tick(times=1)
    q.helpers = [helper("w", laptop="one"), *q.helpers]
    assert q.tick(times=1) == [] and len(q.tick(times=1)) == 1


def test_a_reading_younger_than_two_minutes_does_not_count_toward_the_rank():
    now = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)
    rows = [{"copy": "a", "tool": "claude", "reading": "room", "left": 50, "at": "2026-12-10T11:59:00Z"},
            {"copy": "b", "tool": "claude", "reading": "room", "left": 40, "at": "2026-12-10T11:57:00Z"},
            {"copy": "c", "tool": "claude", "reading": "room", "left": 30, "at": "t"}]
    assert [r["copy"] for r in handoutauto.settled_rooms(rows, now)] == ["b", "c"]


def test_a_laptop_that_shows_no_life_is_left_out_of_the_pick(tmp_path, monkeypatch, switch_on):
    quiet = three(tmp_path, monkeypatch, "two", quiet={"one"})
    quiet.tick()
    assert [(c["part"], c["laptop"]) for c in quiet.calls] == [("b", "two")]   # one's up is closed: two takes the part its x would have had
    alive = three(tmp_path / "a", monkeypatch, "two")
    assert alive.tick() == []   # one shows life, so it is one's to hand
    # a laptop shows life by a step of one of its helpers too
    hs = [{**helper("x", laptop="one"), "last_seen": (datetime.now(timezone.utc) - timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ")},
          helper("y", laptop="two")]
    p = Plan(monkeypatch, tmp_path / "s", "two", hs, quiet={"one"})
    assert p.tick() == []
    now = datetime.now(timezone.utc)
    assert handoutauto.alive_laptops("two", {"others": [{"copy": "one", "newest_record_at": "2000-01-01T00:00:00Z"}]}, [], now) == {"two"}
    assert handoutauto.alive_laptops("two", {"others": []}, [{"laptop": "one", "last_seen": "2000-01-01T00:00:00Z"}], now) == {"two"}


def test_a_pick_that_never_hands_the_part_is_left_out_after_120_seconds_plus_60_for_each_place_in_the_rank(tmp_path, monkeypatch, switch_on):
    clock = [1000.0]
    monkeypatch.setattr(handoutauto, "_clock", lambda: clock[0])
    result = {}
    for me, wait in (("two", 180), ("three", 240)):
        p = three(tmp_path, monkeypatch, me)
        clock[0] = 1000.0
        p.tick(times=1)
        clock[0] = 1000.0 + wait - 1
        assert p.tick(times=1) == [] and p.calls == []   # not yet
        clock[0] = 1000.0 + wait + 1
        p.tick(times=1)                                    # past the wait: the pick is seen once ...
        assert p.calls == []
        clock[0] += 1
        assert len(p.tick(times=1)) == 1                   # ... and held at the next tick
        result[me] = (p.calls[0]["laptop"], p.calls[0]["part"])
    assert result == {"two": ("two", "b"), "three": ("three", "b")}   # each hands the part to its own best free helper
    first = three(tmp_path / "f", monkeypatch, "one")      # the pick's own laptop never waits
    clock[0] = 5000.0
    assert len(first.tick()) == 1


def test_with_either_switch_off_a_tick_reads_nothing_and_records_nothing(tmp_path, monkeypatch, orchestrator_decides_off):
    p = three(tmp_path, monkeypatch, "one")
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("read the plan"))
    monkeypatch.setattr(handoutauto, "_helpers_event", boom)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")   # `orchestrator_decides` is off through its fixture
    assert (handoutauto.tick(tmp_path, "now"), p.calls) == ([], [])


# ---- the words ---------------------------------------------------------------------------------------------------

def test_the_reason_and_the_why_words(monkeypatch):
    take = {"n": 1, "m": 5}
    pick = {"id": "i", "name": "emma-claude", "laptop": "emma"}
    reading = {"room": "room", "left": 60}
    assert handoutauto.reason_words(take, pick, reading) == "it answers 1 of the 5 scoring lines, and emma has 60% of their usage left"
    assert handoutauto.reason_words(take, pick, None) == "it answers 1 of the 5 scoring lines, and emma-claude's usage is not known"
    assert handoutauto.reason_words(take, pick, {"room": "unknown", "left": None}).endswith("and emma-claude's usage is not known")
    assert handoutauto.reason_words(take, pick, {"room": "room", "left": None}).endswith("and emma has room")
    assert handoutauto.reason_words(take, pick, {"room": "near", "left": 0}).endswith("and emma is near the limit of their usage")
    assert handoutauto.reason_words({**take, "pins": ["jonathan"]}, pick, reading) == (
        "it answers 1 of the 5 scoring lines, it has an open pin from Jonathan, and emma has 60% of their usage left")
    why = handoutauto.why_of("emma-claude", "Groundwork", "it answers 1 of the 5 scoring lines, and emma has 60% of their usage left")
    assert why == "Handed by All-Nighter: emma-claude takes “Groundwork”: it answers 1 of the 5 scoring lines, and emma has 60% of their usage left."
    assert len(handoutauto.why_of("h" * 90, "T" * 400, "r" * 400)) <= handoutauto.WHY_MAX


def test_the_why_reads_back_on_both_forms_giving_the_helpers_name():
    for why in ("Chosen in Talk: emma-claude takes “Groundwork”",
                "Handed by All-Nighter: emma-claude takes “Groundwork”: it answers 1 of the 5 scoring lines, and emma has 60% of their usage left."):
        assert talkchat.TAKE_WHY_RE.match(why).group(1) == "emma-claude"
    assert talkchat.TAKE_WHY_RE.match("Handed by someone else: emma-claude takes “Groundwork”") is None
    assert talkchat.TAKE_WHY_RE.match("Chosen by the program") is None


def test_only_the_named_helper_hears_the_programs_hand_off(heard_world, ups, heard_on):  # noqa: F811
    two_helpers(heard_world, ups)
    why = handoutauto.why_of(name_of(heard_world), "Keyboard row", "it answers 1 of the 5 scoring lines, and laptop has 60% of their usage left")
    hid = hand(heard_world, why=why, by="")
    out, _, _ = hook(heard_world, "UserPromptSubmit", extra={"prompt": "go"})
    assert context(out) == "The program handed you “Keyboard row” (version version-laptop-v2)."
    assert [r["id"] for r in heard_handouts(heard_world)] == [hid]
    assert step(heard_world, "other-helper") == "" and heard_handouts(heard_world, "other-helper") == []


# ---- Talk: no question, the hand-out as a done thing --------------------------------------------------------------

def inputs(**kw):
    base = dict(person="jonathan", turns=[], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[],
                people=["jonathan"], decided={"count": 0})
    return talkchat.Inputs(**{**base, **kw})


AUTO_WHY = "Handed by All-Nighter: emma-claude takes “Groundwork”: it answers 1 of the 5 scoring lines, and emma has 60% of their usage left."


def test_with_the_switch_on_take_item_gives_no_item_and_off_it_is_as_it_was():
    take = {"part": {"id": "g", "title": "Groundwork"}, "n": 1, "m": 5, "p": 15, "total": 100, "sig": "s",
            "free": [{"id": "a", "name": "emma-claude", "laptop": "emma", "cut": False}]}
    assert talkchat.take_item(inputs(take=take)).text == "emma-claude is free. Who takes Groundwork?"
    assert talkchat.take_item(inputs(take=take, auto=True)) is None
    assert talkchat.the_item(inputs(take=take, auto=True)) is None


def test_a_program_hand_out_is_one_team_message_with_no_buttons_and_the_brief_once_under_it():
    held = {"g": {"handout": "h1", "laptop": "emma", "by": "", "why": AUTO_WHY, "at": "2026-12-10T10:00:00Z", "brief": "Build “Groundwork”. You are the only one on it."}}
    handed = talkchat.handed_of(held, {"g": "Groundwork"})
    [m] = [m for m in talkacts.flat(talkchat.build(inputs(handed=handed, auto=True))["team"]["messages"]) if m["id"].startswith("handed:")]
    assert m["from"] == "agent" and m["text"] == "Handed Groundwork to emma-claude: it answers 1 of the 5 scoring lines, and emma has 60% of their usage left."
    assert m["buttons"] == [] and m["edit"] is None and m["handed_to"] == "emma-claude"
    assert m["note"] == "Brief for the helper: Build “Groundwork”. You are the only one on it."
    # the words come from the record, so a later title change in the plan never changes them
    again = talkchat.handed_of(held, {"g": "Groundwork, renamed"})
    assert talkchat.handed_messages(again)[0]["text"] == m["text"]


def test_a_persons_hand_out_shows_as_it_does_today_with_its_button():
    held = {"g": {"handout": "h1", "laptop": "emma", "by": "jonathan", "why": "Chosen in Talk: emma-claude takes “Groundwork”",
                  "at": "2026-12-10T10:00:00Z", "brief": "Take it."}}
    [m] = [m for m in talkacts.flat(talkchat.build(inputs(handed=talkchat.handed_of(held, {"g": "Groundwork"}), auto=True))["team"]["messages"]) if m["id"].startswith("handed:")]
    assert m["text"] == "Handed Groundwork to emma-claude on emma's laptop." and [b["label"] for b in m["buttons"]] == ["Save the brief"]


def test_on_the_page_the_switch_removes_the_question_and_shows_the_hand_out(fullpage, monkeypatch, orchestrator_decides_off):  # noqa: F811
    assert by_id(feed(fullpage), "team", "take:choice-jonathan-keyboardrow:q") is not None   # off: the question is there
    monkeypatch.setenv("RELATE_SWITCHES_ON", BOTH_ON)
    body = feed(fullpage)
    assert not [m for m in body["team"]["messages"] if ":q" in m["id"] and m["id"].startswith("take:")]
    assert not [m for m in body["team"]["messages"] if "Who takes" in m["text"] or "no one is building" in m["text"]]
    held = {"choice-jonathan-keyboardrow": {"handout": "handout-jonathan-0123456789abcdef", "laptop": "jonathan", "by": "",
                                            "why": AUTO_WHY.replace("Groundwork", "Keyboard row"), "at": "2026-11-28T12:00:00Z", "brief": "Build “Keyboard row”."}}
    monkeypatch.setattr(handout, "current", lambda data: held)
    said = by_id(feed(fullpage), "team", "handed:choice-jonathan-keyboardrow")
    assert said["text"].startswith("Handed Keyboard row to emma-claude: it answers 1 of the 5 scoring lines")
    assert said["buttons"] == [] and said["edit"] is None


# ---- up's tick ------------------------------------------------------------------------------------------------

def test_up_runs_the_tick_only_with_the_switches_on_and_a_failure_logs_one_line(tmp_path, monkeypatch, capsys, orchestrator_decides_off):
    w = World(tmp_path)
    gk = Gatekeeper.open(w.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        on = AlwaysOn(gk, w.shared, L, 60)
        monkeypatch.setenv("RELATE_SWITCHES_ON", "")
        on._ensure_handout_thread()
        assert on._handout_thread is None
        calls = []
        monkeypatch.setattr(handoutauto, "tick", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(RuntimeError("no plan")))
        on.handout_tick()
        assert len(calls) == 1
        err = capsys.readouterr().err
        assert err.count("\n") == 1 and "handing parts out did not finish (RuntimeError: no plan)" in err
        monkeypatch.setenv("RELATE_SWITCHES_ON", BOTH_ON)
        on._ensure_handout_thread()
        assert isinstance(on._handout_thread, threading.Thread) and on._handout_thread.name == "gatekeeper-handout"
        on.stop_event.set()
        on._handout_thread.join(5)
        assert not on._handout_thread.is_alive()
    finally:
        gk.close()
        w.close_all()


# ---- two real copies that sync -----------------------------------------------------------------------------------

def plan_event():
    return {"event": {"id": "e"}, "parts": [{"id": hr.CAL, "title": "Background saver"}],
            "lines": [{"id": "l1", "points": 30, "answered_by": [{"id": hr.CAL}]}]}


HELPERS = [helper("laptop-claude", laptop="laptop"), helper("cloud-claude", laptop="cloud")]


def run_both(world, monkeypatch, rooms=None):
    monkeypatch.setenv("RELATE_SWITCHES_ON", BOTH_ON + (",room" if rooms is not None else ""))
    monkeypatch.setattr(handoutauto, "_helpers_event", lambda data, project: (HELPERS, plan_event()))
    if rooms is not None:
        monkeypatch.setattr(PageData, "rooms", lambda self: rooms)
    out = {"laptop": [], "cloud": []}
    for _ in range(2):   # a pick is recorded at the second tick it holds
        out["laptop"] += handoutauto.tick(world.laptop, "now")
        out["cloud"] += handoutauto.tick(world.cloud, "now")
    return out


def test_two_copies_each_running_the_tick_record_exactly_one_handout_by_the_picks_laptop(records_world, ups, monkeypatch, switch_on):  # noqa: F811
    world = records_world
    up_a, up_b = hr.two_copies(world, ups)
    made = run_both(world, monkeypatch)
    assert len(made["laptop"]) == 1 and made["cloud"] == []   # no readings: the first free helper in the records' order, laptop's
    assert [(r["part"], r["laptop"], r["by"]) for r in hr.items_of(world.laptop)] == [(hr.CAL, "laptop", "")]
    assert hr.items_of(world.cloud) == []
    # a second round before the reader shows it records nothing more
    assert run_both(world, monkeypatch) == {"laptop": [], "cloud": []}
    hr.sync_all(world, up_a, up_b)
    assert hr.now_of(world.laptop) == hr.now_of(world.cloud)
    assert hr.now_of(world.cloud)[hr.CAL]["laptop"] == "laptop" and len(hr.items_of(world.cloud)) == 1


def test_two_copies_with_readings_that_favour_the_cloud_have_the_cloud_record_and_both_agree_after_the_sync(records_world, ups, monkeypatch, switch_on):  # noqa: F811
    world = records_world
    up_a, up_b = hr.two_copies(world, ups)
    rows = [{"copy": "laptop", "tool": "claude", "reading": "near", "left": 0, "at": "t"},
            {"copy": "cloud", "tool": "claude", "reading": "room", "left": 70, "at": "t"}]
    made = run_both(world, monkeypatch, rooms=rows)
    assert made["laptop"] == [] and len(made["cloud"]) == 1
    assert [(r["part"], r["laptop"], r["by"]) for r in hr.items_of(world.cloud)] == [(hr.CAL, "cloud", "")]
    assert "cloud has 70% of their usage left" in hr.items_of(world.cloud)[0]["why"]
    hr.sync_all(world, up_a, up_b)
    assert hr.now_of(world.laptop) == hr.now_of(world.cloud) and hr.now_of(world.laptop)[hr.CAL]["laptop"] == "cloud"
