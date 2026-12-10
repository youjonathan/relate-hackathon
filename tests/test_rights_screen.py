"""The Rights screen's two routes (docs/rights.md, "The Rights screen"; docs/app-writes.md): `GET /api/rights` and
`POST /api/rights/drafts`, behind the switch `team_calls`. A real `up` takes the writes and a page server subprocess
answers, as in test_ask_items.py. Stand-in helpers only: no model call, the Keychain never read."""

import json
from pathlib import Path

import pytest

import test_hooks
from gatekeeper import hooks, keys, rights, talk
from gatekeeper.copy import Copy, install_slip
from gatekeeper.overnight import plan
from test_always_on import ENV, items_of, ups, wait_for  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, world  # noqa: F401  (world is a fixture)
from test_changes import L, MAYA
from test_hooks import world as hooks_world  # noqa: F401  (the hooks' world, under its own name)
from test_research_notes import helper_slip_text
from test_rights_hooks import fake, prompt as prompt_hook, told  # noqa: F401
from test_team_calls import LINE_KEYS, STARTER, decide_block, helper_prompt, person_block

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "team_calls")


def build(world, ups, person=MAYA):
    data = helper_slip_text(L, "laptop", world.helper_keys[L][1], hooks.SLIP_LINES, 2)
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    up = ups(world.laptop, world.shared, L, every="30").ready()
    return up, Page(world.laptop, world.port, person=person)


@pytest.fixture
def app(world, ups, on):  # noqa: F811
    up, page = build(world, ups)
    try:
        yield App(world, up, page)
    finally:
        page.stop()


@pytest.fixture
def off_app(world, ups):  # noqa: F811
    up, page = build(world, ups)
    try:
        yield App(world, up, page)
    finally:
        page.stop()


def flip(app, line, who):
    status, draft = app.page.post("/api/rights/drafts", {"line": line, "who": who})
    assert status == 201 and draft["ok"], draft
    return draft


def current(app):
    status, got = app.page.get("/api/rights")
    assert status == 200 and got["ok"], got
    return got


def lines_of(got):
    return {ln["key"]: ln for ln in got["lines"]}


def rights_drafts(app):
    folder = app.world.laptop / "drafts"
    return sorted(p.name for p in folder.iterdir() if p.name.startswith("rights-")) if folder.exists() else []


# ---- the switch off -----------------------------------------------------------------------------

def test_with_the_switch_off_the_routes_answer_as_addresses_the_server_does_not_know(off_app):
    assert off_app.page.get("/api/rights") == off_app.page.get("/api/nothing")
    assert off_app.page.get("/api/rights")[0] == 404
    got = off_app.page.post("/api/rights/drafts", {"line": "taste", "who": "ai"})
    assert got == off_app.page.post("/api/nothing/drafts", {"line": "taste", "who": "ai"}) and got[0] == 405
    assert rights_drafts(off_app) == []


def test_with_the_switch_off_a_rights_draft_is_not_there_to_read_challenge_or_sign(off_app):
    rid = "rights-laptop-ffff0000ffff0000"
    text = rights.build_from(MAYA, "laptop", rid, None, "", {"taste": "ai"})
    folder = off_app.world.laptop / "drafts"
    folder.mkdir(exist_ok=True)
    (folder / f"{rid}.json").write_text(json.dumps({"statement": text}), encoding="utf-8")
    missing = "version-laptop-0000ffff0000ffff"  # an ordinary draft that is not there: the usual 404
    for path, post in ((f"/api/drafts/{rid}", False), (f"/api/drafts/{rid}/challenge", True), (f"/api/drafts/{rid}/sign", True)):
        usual = path.replace(rid, missing)
        got = off_app.page.post(path, {}) if post else off_app.page.get(path)
        want = off_app.page.post(usual, {}) if post else off_app.page.get(usual)
        assert got[0] == 404 and got == want, (path, got, want)


# ---- the read ----------------------------------------------------------------------------------------------

def test_a_copy_with_nothing_signed_gives_the_starters_14_lines_byte_for_byte_and_the_floors_fixed_lines(app):
    got = current(app)
    assert got["source"] == "starter" and got["id"] == "" and got["signed_by"] == ""
    assert [ln["key"] for ln in got["lines"]] == LINE_KEYS and len(got["lines"]) == 14
    signed = Copy.open(app.world.laptop).kinds.signed_kinds
    assert signed
    for ln, start in zip(got["lines"], STARTER["lines"]):
        assert ln["words"] == start["words"] and ln["who"] == start["who"] and ln["kinds"] == start["kinds"]
        assert ln["fixed"] == any(k in signed for k in start["kinds"]), ln["key"]
    by = lines_of(got)
    assert by["idea"]["fixed"] is True and by["taste"]["fixed"] is False
    assert [c["key"] for c in got["classes"]] == list(rights.CLASS_KEYS) and len(got["classes"]) == 4
    assert all(set(c) == {"key", "who", "line"} for c in got["classes"])


# ---- a flip, signed -------------------------------------------------------------------------------------

def test_a_draft_flipping_taste_signs_and_the_runner_talk_and_a_helper_follow_it(app, hooks_world, ups, fake):  # noqa: F811
    draft = flip(app, "taste", "ai")
    assert draft["id"].startswith("rights-laptop-")
    assert (app.world.laptop / "drafts" / f"{draft['id']}.json").is_file()
    st = json.loads(draft["statement"])
    assert st["what"] == "rights" and st["person"] == MAYA and st["replaces"] == ""
    assert [ln for ln in st["lines"] if ln.startswith("taste|")][0].startswith("taste|ai|")
    status, card = app.page.get(f"/api/drafts/{draft['id']}")   # what the confirm card reads
    assert status == 200 and card["statement"] == draft["statement"] and card["person"] == MAYA
    assert STARTER["lines"][LINE_KEYS.index("taste")]["words"] in card["sentence"] and "ai" in card["sentence"]
    assert current(app)["source"] == "starter"   # a draft alone changes nothing
    assert app.signed(draft["id"])["outcome"] == "accepted"
    wait_for(lambda: current(app)["source"] == "signed", "the signed record to be read")
    got = current(app)
    assert lines_of(got)["taste"]["who"] == "ai" and got["id"] == st["rights"] and got["signed_by"] == MAYA
    assert [ln["who"] for ln in got["lines"] if ln["key"] != "taste"] == [
        ln["who"] for ln in STARTER["lines"] if ln["key"] != "taste"]
    assert [ln["words"] for ln in got["lines"]] == [ln["words"] for ln in STARTER["lines"]]
    app.up.stop()
    assert items_of(app.world.laptop, "Rights") == [st["rights"]]
    # the runner's prompt and Talk's list, read from the copy, no longer hold taste as a person's call
    force = plan.read_rights(app.world.laptop)
    taste = STARTER["lines"][LINE_KEYS.index("taste")]["words"]
    assert force["source"] == "signed" and force["lines"]["taste"]["who"] == "ai"
    text = helper_prompt(force)
    assert len(person_block(text)) == 13 and not any(taste in ln for ln in person_block(text))
    assert decide_block(text) == [f"1. {taste}"]
    assert "taste" not in [c["id"] for c in talk.calls_from(force)]
    # a stand-in helper under the hooks hears it at its next prompt
    test_hooks.started(hooks_world, ups)
    assert "rights changed" not in told(prompt_hook(hooks_world, "a"))
    fake.rights = lambda: force
    assert "The team's rights changed: taste: person to ai" in told(prompt_hook(hooks_world, "b"))


def test_a_second_flip_replaces_the_first_and_keeps_the_rest(app):
    first = flip(app, "taste", "ai")
    app.signed(first["id"])
    wait_for(lambda: current(app)["source"] == "signed", "the first record")
    second = flip(app, "time", "draft")
    assert json.loads(second["statement"])["replaces"] == current(app)["id"]
    app.signed(second["id"])
    wait_for(lambda: lines_of(current(app))["time"]["who"] == "draft", "the second record")
    assert lines_of(current(app))["taste"]["who"] == "ai"


# ---- refusals --------------------------------------------------------------------------------------

def test_a_flip_of_a_fixed_line_and_other_bad_asks_are_refused_before_any_draft_is_saved(app):
    assert lines_of(current(app))["idea"]["fixed"] is True
    for body, status in (({"line": "idea", "who": "ai"}, 422), ({"line": "idea", "who": "draft"}, 422),
                         ({"line": "taste", "who": "person"}, 422),   # the line is set that way already
                         ({"line": "nothing", "who": "ai"}, 422), ({"line": "taste", "who": "robot"}, 422),
                         ({"line": "taste"}, 400), ({"line": "taste", "who": "ai", "extra": 1}, 400),
                         ({"line": 5, "who": "ai"}, 400)):
        got, answer = app.page.post("/api/rights/drafts", body)
        assert (got, answer["ok"]) == (status, False) and answer["reason"] and "\n" not in answer["reason"], (body, answer)
    assert rights_drafts(app) == []


def test_a_hand_written_draft_that_changes_more_than_a_line_s_who_is_refused_at_the_read_and_the_challenge(app):
    base = rights.starter_in_force()
    base["lines"]["taste"] = {**base["lines"]["taste"], "words": "something else entirely"}
    base["classes"]["send"] = {**base["classes"]["send"], "bash": [["x", "starts", "^x$"]]}
    folder = app.world.laptop / "drafts"
    folder.mkdir(exist_ok=True)
    for n, which in enumerate(("lines", "classes")):
        rid = f"rights-laptop-aaaa0000bbbb000{n}"
        use = {**rights.starter_in_force(), which: base[which]}
        text = rights.build_from(MAYA, "laptop", rid, use, "", {"taste": "ai"})
        (folder / f"{rid}.json").write_text(json.dumps({"statement": text}), encoding="utf-8")
        for got in (app.page.get(f"/api/drafts/{rid}"), app.page.post(f"/api/drafts/{rid}/challenge")):
            assert got[0] == 422 and got[1]["ok"] is False and "more than who holds a line" in got[1]["reason"], got
    good = flip(app, "taste", "ai")   # the screen's own draft still reads and challenges
    assert app.page.get(f"/api/drafts/{good['id']}")[0] == 200
    assert app.confirm(good["id"])["statement"] == good["statement"]


def test_the_route_needs_a_person(world, ups, on):  # noqa: F811
    up, page = build(world, ups, person=None)
    try:
        status, answer = page.post("/api/rights/drafts", {"line": "taste", "who": "ai"})
        assert status in (400, 403, 409, 503) and answer["ok"] is False
    finally:
        page.stop()
        up.stop()


def test_a_draft_that_is_never_signed_changes_nothing(app):
    draft = flip(app, "taste", "ai")
    app.up.stop()
    assert items_of(app.world.laptop, "Rights") == []
    assert current(app)["source"] == "starter" and lines_of(current(app))["taste"]["who"] == "person"
    assert draft["id"] not in {d["id"] for d in app.page.get("/api/drafts")[1]["drafts"]}   # not a change of mind


def test_a_sign_with_the_wrong_statement_text_is_refused_and_changes_nothing(app):
    draft = flip(app, "taste", "ai")
    shown = app.confirm(draft["id"])["statement"]
    other = json.dumps({**json.loads(shown), "lines": [ln.replace("taste|ai|", "taste|person|") for ln in json.loads(shown)["lines"]]})
    status, answer = app.sign(draft["id"], text=other, assertion=app.assertion(other))
    assert status == 409 and answer["ok"] is False
    app.up.stop()
    assert items_of(app.world.laptop, "Rights") == [] and current(app)["source"] == "starter"


def test_a_stale_flip_is_refused_at_the_challenge_before_any_passkey_is_asked(app):
    old = flip(app, "taste", "ai")
    newer = flip(app, "time", "ai")
    app.signed(newer["id"])
    wait_for(lambda: current(app)["source"] == "signed", "the newer record")
    # the first draft replaces nothing, but a record is now in force: the challenge refuses it
    status, answer = app.page.post(f"/api/drafts/{old['id']}/challenge")
    assert status == 409 and answer["ok"] is False and "challenge" not in answer, answer
    app.up.stop()
    assert len(items_of(app.world.laptop, "Rights")) == 1 and lines_of(current(app))["taste"]["who"] == "person"


def test_a_helpers_slip_cannot_sign_a_flip(world, ups, on):  # noqa: F811
    up, page = build(world, ups, person=L)
    try:
        status, draft = page.post("/api/rights/drafts", {"line": "taste", "who": "ai"})
        if status == 201:   # if the draft is made, it is not signable by a helper
            app = App(world, up, page)
            status, answer = page.post(f"/api/drafts/{draft['id']}/challenge")
            if status == 200:
                shown = answer["statement"]
                status, answer = page.post(f"/api/drafts/{draft['id']}/sign", {"statement": shown, "assertion": app.assertion(shown)})
            assert status != 200, answer
        else:
            assert status in (400, 403, 409, 422, 503), draft
        up.stop()
        assert items_of(world.laptop, "Rights") == []
        assert page.get("/api/rights")[1]["source"] == "starter"
    finally:
        page.stop()
        up.stop()
