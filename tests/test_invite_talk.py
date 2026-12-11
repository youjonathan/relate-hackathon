"""Talk's side of "Invite a teammate" (`invitetalk.py`, docs/talk.md "Inviting a teammate"): the request forms, the
program's answer with no model call, and the one-at-a-time item that shows the key id. All against the real `invites`
module on a real owner home (built as `tests/test_invites.py` builds one). Page servers run in this process."""

import json

import pytest

from gatekeeper import invites, invitetalk, join, keys, queuestate, start, talkchat
from test_invites import Owned, owned, world  # noqa: F401
from test_join import home_is_a_temporary_folder  # noqa: F401
from test_talk_chat import feed, reply
from test_talk_routes import Live, example, standin  # noqa: F401


def plant(home, name):
    """The join request a teammate's laptop would write for the invite `name` (as `tests/test_join.py`'s
    `plant_request`): returns its key id. A second call changes the request, so the key id is another one."""
    entry = json.loads((home / "join.json").read_text())["invites"][name]
    _private, public = keys.generate_keypair()
    data = {"copy": name, "helper": name + "-helper", "key": keys.public_key_b64(public),
            "kinds_sha256": entry["kinds_sha256"], "invite": entry["invite"], "made_at": "2026-12-03T00:00:00Z"}
    owner_b64 = keys.public_key_b64(join.Copy.open(home / "copy").owner_public_key)
    data["key_id"] = join.request_id(data["key"], None, owner_b64=owner_b64, invite=data["invite"], copy=name,
                                     kinds_sha256=data["kinds_sha256"])
    (home / "shared" / "joins").mkdir(parents=True, exist_ok=True)
    join.atomic_write(home / "shared" / "joins" / f"{name}.json", json.dumps(data).encode())
    return data["key_id"]


# ---- the request forms -----------------------------------------------------------------------------------

@pytest.mark.parametrize("asked, want", [
    ("invite Emma", ("emma", None)),
    ("Invite Emma.", ("emma", None)),
    ("  invite emma-dev  ", ("emma-dev", None)),
    ("invite Emma @emma-dev", ("emma", "emma-dev")),
    ("invite Emma, @emma-dev", ("emma", "emma-dev")),
    ("please invite Emma @emma-dev", ("emma", "emma-dev")),
    ("can you invite Emma @emma-dev?", ("emma", "emma-dev")),
    ("could you invite Emma github login emma-dev", ("emma", "emma-dev")),
    ("invite Emma GitHub: emma-dev", ("emma", "emma-dev")),
    ("invite Emma github emma-dev!", ("emma", "emma-dev")),
])
def test_the_request_forms_that_the_program_answers(asked, want):
    assert invitetalk.parse(asked) == want


@pytest.mark.parametrize("asked", [
    "who did we invite", "invite them to the call", "invite Emma please", "invite", "invite Emma and Sam",
    "invite Emma @emma-dev and then say hi", "did you invite Emma", "invite Emma @-bad-", "", None, 5,
])
def test_what_goes_to_the_model(asked):
    assert invitetalk.parse(asked) is None


# ---- the program's answer --------------------------------------------------------------------------------

def test_with_a_login_an_invite_is_made_and_the_answer_holds_the_line(world):  # noqa: F811
    got = invitetalk.answer(world.oh.copy, "jonathan", "invite Emma @emma-dev")
    made = invites.state(world.oh.root)
    assert [i["name"] for i in made] == ["emma-laptop"] and made[0]["person"] == "emma"
    assert got == {"answer": "\n".join((invitetalk.MADE.format(name="emma"), made[0]["line"],
                                        invitetalk.MADE_NEXT.format(name="emma")))}
    assert made[0]["line"].endswith("--github emma-dev --person emma")


def test_without_a_login_it_asks_for_one_and_makes_nothing(world):  # noqa: F811
    got = invitetalk.answer(world.oh.copy, "jonathan", "invite Emma")
    assert got == {"answer": invitetalk.NEEDS_LOGIN.format(name="emma")}
    assert invites.state(world.oh.root) == []


def test_a_refused_invite_is_its_one_plain_line(world):  # noqa: F811
    invitetalk.answer(world.oh.copy, "jonathan", "invite Emma @emma-dev")
    again = invitetalk.answer(world.oh.copy, "jonathan", "invite Emma @emma-dev")
    assert "already taken" in again["answer"] and "\n" not in again["answer"]


def test_on_a_laptop_that_is_not_the_owners(example):  # noqa: F811
    assert invitetalk.answer(example, "jonathan", "invite Emma @emma-dev") == {"answer": invitetalk.NOT_OWNER}


def test_a_turn_that_is_not_an_invite_request_is_left_alone(world):  # noqa: F811
    assert invitetalk.answer(world.oh.copy, "jonathan", "who did we invite") is None


def test_the_request_through_the_page_makes_the_invite_and_calls_no_model(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        turn = page.ask("invite Quinn @quinn-dev")
        assert turn["status"] == "ready" and standin.calls == 0
        made = invites.state(owned.oh.root)
        assert [i["name"] for i in made] == ["quinn-laptop"]
        assert made[0]["line"] in json.dumps(turn) and standin.calls == 0
        page.ask("who did we invite")   # any other turn still reaches the model
        assert standin.calls >= 1
    finally:
        page.stop()


def test_without_a_key_the_request_is_still_answered(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    page = Live(owned.oh.copy)
    try:
        assert page.ask("invite Quinn @quinn-dev")["status"] == "ready" and standin.calls == 0
    finally:
        page.stop()


def test_with_the_switch_off_an_invite_request_is_just_a_turn_for_the_model(owned, standin, invite_talk_off, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite")
    page = Live(owned.oh.copy)
    try:
        page.ask("invite Quinn @quinn-dev")
        assert invites.state(owned.oh.root) == [] and standin.calls >= 1
    finally:
        page.stop()


def test_with_invite_on_and_invite_talk_off_a_turn_makes_no_invite_and_gets_no_program_sentence(owned, standin, invite_talk_off, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite")
    page = Live(owned.oh.copy)
    try:
        page.ask("invite emma @emma-gh")
        assert invites.state(owned.oh.root) == [] and standin.calls >= 1
        seen = json.dumps(feed(page))
        for sentence in (invitetalk.MADE, invitetalk.MADE_NEXT, invitetalk.NEEDS_LOGIN):
            assert sentence.format(name="emma") not in seen
        assert invitetalk.NOT_OWNER not in seen
    finally:
        page.stop()


# ---- the item --------------------------------------------------------------------------------------------

def the_item(page):
    f = feed(page)
    return next((m for conv in ("team", "you") for m in f[conv]["messages"] if m["id"].startswith("invite:")), None)


def set_the_others_aside(page):
    """The saved example has queue items of its own, which come before an invite's; tap them away as the person would, so
    that the invite's is the one thing that waits."""
    for _ in range(12):
        f = feed(page)
        waiting = [m for conv in ("team", "you") for m in f[conv]["messages"]
                   if m["from"] == "agent" and any(b["id"] in ("notyet", "later") for b in m["buttons"])
                   and not m["id"].startswith("news:")]
        if not waiting or waiting[-1]["id"].startswith("invite:"):
            return
        last = waiting[-1]
        status, body = reply(page, last["id"], "later" if last["id"].endswith(":step") else "notyet")
        assert status == 200, body
    raise AssertionError("the example's own items did not clear")


def test_the_item_waits_for_the_request_shows_the_key_in_fours_and_goes_when_admitted(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        made = invites.make(owned.oh.root, "kim")
        set_the_others_aside(page)
        assert the_item(page) is None   # waiting: no request yet
        key_id = plant(owned.oh.root, "kim")
        got = the_item(page)
        assert got and got["id"] == "invite:kim:q"
        assert join.group4(key_id) in got["text"] and key_id not in got["text"]
        assert invites.state(owned.oh.root)[0]["admit"] in got["note"] and "Terminal" in got["note"]
        assert [b["id"] for b in got["buttons"]] == ["notyet"]
        data = json.loads((owned.oh.root / "join.json").read_text())
        data["invites"]["kim"]["admitted"] = True
        (owned.oh.root / "join.json").write_text(json.dumps(data))
        assert the_item(page) is None and made["name"] == "kim"
    finally:
        page.stop()


def test_not_yet_holds_the_item_until_the_request_changes(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        invites.make(owned.oh.root, "kim")
        set_the_others_aside(page)
        plant(owned.oh.root, "kim")
        assert the_item(page)
        status, body = reply(page, "invite:kim:q", "notyet")
        assert status == 200, body
        assert the_item(page) is None
        assert the_item(page) is None   # and it stays held
        plant(owned.oh.root, "kim")     # a new request: another key id
        assert the_item(page)
    finally:
        page.stop()


def test_a_tap_on_an_invite_that_is_gone_or_has_no_such_button_is_refused(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        invites.make(owned.oh.root, "kim")
        set_the_others_aside(page)
        assert reply(page, "invite:kim:q", "notyet")[0] == 409   # no request has arrived
        plant(owned.oh.root, "kim")
        assert reply(page, "invite:kim:q", "yes")[0] == 404
    finally:
        page.stop()


def test_with_the_switch_off_there_is_no_item(owned, standin, invite_talk_off, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite")
    page = Live(owned.oh.copy)
    try:
        invites.make(owned.oh.root, "kim")
        plant(owned.oh.root, "kim")
        set_the_others_aside(page)
        assert the_item(page) is None
    finally:
        page.stop()


# ---- review fixes ------------------------------------------------------------------------------------------

def visible(page, conv):
    return [m for m in feed(page)[conv]["messages"]]


@pytest.fixture
def earlier_item(monkeypatch):
    """A stand-in queue item of the kind `marks` that comes before the invite's: the example's own earlier items were scoring
    lines, which Talk no longer offers, so a "Next: ..." step only follows a tap on an item planted here."""
    real = queuestate._mark_items
    monkeypatch.setattr(queuestate, "_mark_items", lambda *a, **k: [*real(*a, **k), queuestate._item(
        "marks:stand-in", "marks", "Check the marks", "A stand-in earlier item", "2026-12-01T00:00:00Z", "#/event")])   # stand-in words (picks page)


def test_the_item_behind_a_next_step_goes_on_and_later_holds_it(owned, standin, earlier_item, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        invites.make(owned.oh.root, "kim")
        plant(owned.oh.root, "kim")   # the request has arrived before the example's own items are set aside
        step = None
        for _ in range(12):
            f = feed(page)
            ms = [m for conv in ("team", "you") for m in f[conv]["messages"]]
            step = next((m for m in ms if m["id"] == "invite:kim:step"), None)
            if step is not None:
                break
            waiting = [m for m in ms if m["from"] == "agent" and any(b["id"] in ("notyet", "later") for b in m["buttons"])
                       and not m["id"].startswith("news:")]
            assert waiting, "the example's own items cleared and no invite step came"
            status, body = reply(page, waiting[-1]["id"], "later" if waiting[-1]["id"].endswith(":step") else "notyet")
            assert status == 200, body
        assert step is not None and "kim" in step["text"] and {"go", "later"} <= {b["id"] for b in step["buttons"]}
        assert reply(page, "invite:kim:step", "go")[0] == 200
        got = the_item(page)
        assert got and got["id"] == "invite:kim:q" and [b["id"] for b in got["buttons"]] == ["notyet"]
        status, body = reply(page, "invite:kim:q", "notyet")   # Not yet holds it, as for any item
        assert status == 200, body
        assert the_item(page) is None
    finally:
        page.stop()


def test_later_on_the_invite_step_holds_the_item(owned, standin, earlier_item, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        invites.make(owned.oh.root, "kim")
        plant(owned.oh.root, "kim")
        for _ in range(12):
            f = feed(page)
            ms = [m for conv in ("team", "you") for m in f[conv]["messages"]]
            if any(m["id"] == "invite:kim:step" for m in ms):
                break
            waiting = [m for m in ms if m["from"] == "agent" and any(b["id"] in ("notyet", "later") for b in m["buttons"])
                       and not m["id"].startswith("news:")]
            reply(page, waiting[-1]["id"], "later" if waiting[-1]["id"].endswith(":step") else "notyet")
        assert reply(page, "invite:kim:step", "later")[0] == 200
        assert the_item(page) is None
    finally:
        page.stop()


def test_an_unreadable_join_json_does_not_take_talk_down(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        (owned.oh.root / "join.json").write_text("{not json")
        status, body = page.get("/api/talk/chat")
        assert status == 200, body
        assert the_item(page) is None
    finally:
        page.stop()


@pytest.mark.parametrize("asked", ["Invite everyone!", "invite them.", "Invite me", "invite who?", "invite the team",
                                   "invite Everybody", "invite someone @someone-gh", "invite us"])
def test_ordinary_words_are_not_names(asked):
    assert invitetalk.parse(asked) is None


def test_a_request_with_an_ordinary_word_goes_to_the_model(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        page.ask("Invite everyone!")
        assert standin.calls >= 1 and invites.state(owned.oh.root) == []
    finally:
        page.stop()


@pytest.mark.parametrize("asked, other", [("invite\tkim @kim-gh", "who did\twe invite"), ("invite\x1cjo @jo-gh", "who did\x1cwe invite"), ("invite\x01kim @kim-gh", "who\x01 is"),
                                          ("invite " + "a" * 20001, "who " + "a" * 20001)])
def test_an_invite_turn_gets_the_refusals_any_turn_gets(owned, standin, monkeypatch, asked, other):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        status, body = page.post("/api/talk", {"asked": asked})
        assert status == 422, body
        assert invites.state(owned.oh.root) == [] and standin.calls == 0
        assert page.post("/api/talk", {"asked": other})[0] == 422   # the refusal a turn that is not an invite gets
    finally:
        page.stop()


def test_5000_letters_are_a_bad_name_not_a_crash(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        page.ask("invite " + "a" * 5000 + " @a-gh")
        assert any(invites.BAD_PERSON.format(person="a" * 5000, max=start.PERSON_MAX) in (m.get("text") or "")
                   for m in visible(page, "you"))
        assert invites.state(owned.oh.root) == [] and standin.calls == 0
    finally:
        page.stop()


def test_the_programs_invite_answer_is_for_the_asker_alone(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        page.ask("invite Quinn @quinn-dev")
        line = invites.state(owned.oh.root)[0]["line"]
        assert any(line in (m.get("text") or "") for m in visible(page, "you"))
        assert not any(line in (m.get("text") or "") for m in visible(page, "team"))
        rec = next(p for p in (owned.oh.copy / "talk").glob("*.json") if "Quinn" in p.read_text())
        assert json.loads(rec.read_text())["for"] == ["jonathan"]
    finally:
        page.stop()


def test_an_asked_invite_with_a_problem_shows_it_instead_of_the_key_id_words(owned, standin, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,invite,invite_talk")
    page = Live(owned.oh.copy)
    try:
        invites.make(owned.oh.root, "kim", "kim-gh")
        set_the_others_aside(page)
        plant(owned.oh.root, "kim-laptop")   # a request with no GitHub login: `join invite` would refuse it
        got = the_item(page)
        assert got and got["text"] == invites.PROBLEM_NO_LOGIN.format(expected="kim-gh") + " Reply with not yet."
        assert "Terminal" not in (got["note"] or "") and "key id" not in got["text"]
    finally:
        page.stop()
