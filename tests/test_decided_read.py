"""The "AI decided" read and the overturn draft route (docs/decided.md "Overturn", docs/page-data.md,
docs/app-writes.md): `GET /api/decided` hands the listeners build's JSON on as it is with each item's
`overturned`, or says the code is not here; each said-back line in `/api/helpers` and `/api/changes/<id>` carries
its `overturned`; `POST /api/overturns/drafts` saves an unsigned `overturn-...` draft signed through the shared
routes. The listeners build's module is not on this branch, so one test puts a small stand-in with the shape
`docs/decided.md` gives where `gatekeeper.decided` would be."""

import json
import sys
import types

import pytest
import relate

from gatekeeper import hooks, keys
from gatekeeper.copy import Copy, install_slip
from gatekeeper.eventstate import EventStateError
from gatekeeper.pagedata import PageData
from test_always_on import items_of, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, world  # noqa: F401  (world is a fixture)
from test_changes import L, MAYA
from test_pagedata import add_said, make_copy
from test_research_notes import helper_slip_text

ITEM = {"id": "decided-laptop-0123456789abcdef", "type": "left out", "chose": "Left out the calendar link",
        "why": "Reminders go out by text only", "over": "Reminders by text and calendar link",
        "at": "2026-12-05T18:04:09Z",
        "helper": {"agent": "agent-laptop-89abcdef01234567", "name": "project 1a2b3c4d", "program": "claude-code",
                   "laptop": "laptop"},
        "task": {"work": "work-laptop-1a2b3c4d", "title": "reminder texts"}}
OTHER = {**ITEM, "id": "decided-laptop-fedcba9876543210", "type": "choice", "chose": "Used plain text",
         "at": "2026-12-05T18:00:00Z"}
QUIET = {"work": "work-laptop-5e6f7a8b", "title": "dashboard", "at": "2026-12-05T17:40:00Z", "files": 3,
         "helper": ITEM["helper"]}
SAID = "said-priya-claude-1-version-2"


def page_json():
    """The JSON `gatekeeper.decided.show` returns (docs/decided.md), as a fresh dict each time."""
    return json.loads(json.dumps({"copy": "laptop", "since": None, "count": 2, "left_out": 1,
                                  "decided": [ITEM, OTHER], "no_choices_logged": [QUIET], "note": "..."}))


class DecidedError(Exception):
    pass


def stand_in(monkeypatch, calls=None):
    module = types.ModuleType("gatekeeper.decided")
    module.DecidedError = DecidedError

    def show(copy_dir, since=None):
        if calls is not None:
            calls.append((str(copy_dir), since))
        if since == "bad":
            raise DecidedError("--since 'bad' is not a time (write it like 2026-12-05T18:00:00Z)")
        return page_json()

    module.show = show
    monkeypatch.setitem(sys.modules, "gatekeeper.decided", module)
    return module


def overturn(gk_conn, oid, target, words, at, by="Maya"):
    gk_conn.execute("CREATE (:Overturn {id: $id, words: $w, at: $at})", {"id": oid, "w": words, "at": at})
    gk_conn.execute("MATCH (o:Overturn {id: $o}), (t {id: $t}) CREATE (o)-[:OVERTURNS]->(t)", {"o": oid, "t": target})
    gk_conn.execute("MERGE (p:Person {id: $p}) SET p.name = $p", {"p": by})
    gk_conn.execute("MATCH (o:Overturn {id: $o}), (p:Person {id: $p}) CREATE (o)-[:RECORDED_BY]->(p)",
                    {"o": oid, "p": by})


def add_decided_nodes(d):
    c = relate.connect(str(d / "graph"))
    try:
        for item in (ITEM, OTHER):
            c.execute("CREATE (:Decided {id: $id, chose: $c, why: $w, over: '', type: $t, at: $at})",
                      {"id": item["id"], "c": item["chose"], "w": item["why"], "t": item["type"], "at": item["at"]})
    finally:
        c.close()


# ---- the read ---------------------------------------------------------------------------------

def test_without_the_listeners_module_the_read_says_so(tmp_path):
    sys.modules.pop("gatekeeper.decided", None)
    try:
        import gatekeeper.decided  # noqa: F401
        pytest.skip("the listeners build's module is here: the no-code answer cannot be shown")
    except ImportError:
        pass
    d = make_copy(tmp_path / "copy")
    with PageData(d) as pd:
        assert pd.decided() == {"no_code": True, "decided": [], "no_choices_logged": []}
        assert pd.decided("2026-12-05T18:00:00Z") == {"no_code": True, "decided": [], "no_choices_logged": []}


def test_with_the_module_its_json_is_handed_on_as_is_and_each_item_gains_overturned(tmp_path, monkeypatch):
    calls = []
    stand_in(monkeypatch, calls)
    d = make_copy(tmp_path / "copy")
    add_decided_nodes(d)
    with PageData(d) as pd:
        got = pd.decided("2026-12-05T17:00:00Z")
        assert calls == [(str(d), "2026-12-05T17:00:00Z")]
        expected = page_json()
        for item in expected["decided"]:
            item["overturned"] = None
        assert got == expected  # every key of the page's JSON is there, untouched
        assert pd.decided()["count"] == 2 and calls[-1] == (str(d), None)
    c = relate.connect(str(d / "graph"))
    try:
        overturn(c, "overturn-laptop-o1", ITEM["id"], "Add the calendar link.", "2026-12-05T19:00:00Z")
        overturn(c, "overturn-laptop-o2", ITEM["id"], "Keep it as it is.", "2026-12-05T20:00:00Z", by="Noor")
    finally:
        c.close()
    with PageData(d) as pd:
        got = pd.decided()
        by = {i["id"]: i for i in got["decided"]}
        assert by[ITEM["id"]]["overturned"] == {"id": "overturn-laptop-o2", "words": "Keep it as it is.",
                                                "by": "Noor", "at": "2026-12-05T20:00:00Z"}  # the newest one shows
        assert by[OTHER["id"]]["overturned"] is None
        assert got["no_choices_logged"] == [QUIET] and got["note"] == "..."


def test_a_bad_since_is_a_plain_400(tmp_path, monkeypatch):
    stand_in(monkeypatch)
    d = make_copy(tmp_path / "copy")
    with PageData(d) as pd:
        with pytest.raises(EventStateError) as caught:
            pd.decided("bad")
    assert caught.value.status == 400 and "is not a time" in str(caught.value)


def test_a_copy_whose_kinds_have_no_overturn_gives_null_everywhere(tmp_path, monkeypatch):
    stand_in(monkeypatch)
    d = make_copy(tmp_path / "copy")
    text = (d / "kinds.toml").read_text()
    (d / "kinds.toml").write_text(text.replace("[kinds.Overturn]\nfields = [\"at\", \"words\"]\n", "").replace(
        'OVERTURNS     = [["Overturn", "SaidBack"], ["Overturn", "Decided"]]\n', "").replace(', ["Overturn", "Person"]', "").replace(
        ', "Overturn"]', "]").replace('  ["RECORDED_BY", "Overturn", "Person"],\n  ["OVERTURNS", "Overturn", "SaidBack"],\n  ["OVERTURNS", "Overturn", "Decided"],\n', ""))
    add_said(d, "priya-claude-1", "version-2", "Reminders go out by text only.")
    with PageData(d) as pd:
        assert all(i["overturned"] is None for i in pd.decided()["decided"])
        by = {h["id"]: h for h in pd.helpers()["helpers"]}
        assert by["priya-claude-1"]["heard"][0]["said_overturned"] is None
        assert by["priya-claude-1"]["heard"][0]["said_id"] == SAID


# ---- said-back lines --------------------------------------------------------------------------

def test_a_said_back_line_carries_its_overturned_on_helpers_and_on_the_change(tmp_path):
    d = make_copy(tmp_path / "copy")
    add_said(d, "priya-claude-1", "version-2", "Reminders go out by text only.")
    with PageData(d) as pd:
        by = {h["id"]: h for h in pd.helpers()["helpers"]}
        assert by["priya-claude-1"]["heard"][0]["said_id"] == SAID
        assert by["priya-claude-1"]["heard"][0]["said_overturned"] is None
        assert by["priya-claude-2"]["heard"][0]["said_id"] is None and by["priya-claude-2"]["heard"][0]["said_overturned"] is None
    c = relate.connect(str(d / "graph"))
    try:
        overturn(c, "overturn-laptop-o1", SAID, "Say it by text and email.", "2026-12-05T19:00:00Z")
    finally:
        c.close()
    with PageData(d) as pd:
        want = {"id": "overturn-laptop-o1", "words": "Say it by text and email.", "by": "Maya",
                "at": "2026-12-05T19:00:00Z"}
        by = {h["id"]: h for h in pd.helpers()["helpers"]}
        assert by["priya-claude-1"]["heard"][0]["said_overturned"] == want
        assert by["priya-claude-1"]["heard"][0]["said"] == "Reminders go out by text only."
        assert by["priya-claude-2"]["heard"][0]["said_overturned"] is None
        helpers = {h["id"]: h for h in pd.change("version-2")["helpers"]}
        assert helpers["priya-claude-1"]["said_id"] == SAID and helpers["priya-claude-1"]["said_overturned"] == want
        assert helpers["theo-codex-1"]["said_id"] is None and helpers["theo-codex-1"]["said_overturned"] is None


# ---- the draft route and the read through the page server -------------------------------------

@pytest.fixture
def app(world, ups):  # noqa: F811
    data = helper_slip_text(L, "laptop", world.helper_keys[L][1], hooks.SLIP_LINES, 2)
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = Page(world.laptop, world.port, person=MAYA)
    try:
        yield App(world, up, page)
    finally:
        page.stop()


def said_line(app, said="saidback-laptop-s1"):
    out = app.up.submit({"action": "add_item", "kind": "SaidBack", "item_id": said,
                         "fields": {"line": "Reminders go out by text only."}})
    assert out["outcome"]["outcome"] == "accepted", out
    return said


def test_an_overturn_draft_is_saved_unsigned_challenged_signed_and_never_listed_in_new_change(app):
    said = said_line(app)
    status, draft = app.page.post("/api/overturns/drafts", {"target": said, "words": "Also send a calendar link."})
    assert status == 201 and draft["ok"] and draft["id"].startswith("overturn-laptop-"), draft
    assert json.loads(draft["statement"]) == {"what": "overturn", "person": MAYA, "copy": "laptop",
                                              "overturn": draft["id"], "target": said,
                                              "words": "Also send a calendar link."}
    assert (app.world.laptop / "drafts" / f"{draft['id']}.json").is_file()
    status, listed = app.page.get("/api/drafts")
    assert draft["id"] not in {x["id"] for x in listed["drafts"]}
    assert app.page.get(f"/api/drafts/{draft['id']}")[0] == 404
    status, refused = app.page.post(f"/api/drafts/{draft['id']}/preview")
    assert status == 422 and "no preview" in refused["reason"]
    shown = app.confirm(draft["id"])
    assert shown["statement"] == draft["statement"] and shown["person"] == MAYA
    status, out = app.sign(draft["id"])
    assert status == 200 and out["outcome"] == "accepted", out
    assert app.up.stop() == 0
    assert items_of(app.world.laptop, "Overturn") == [draft["id"]]


def test_an_overturn_draft_that_does_not_fit_is_refused_before_any_passkey(app):
    said = said_line(app)
    for body, status, why in (
            ({"target": said}, 400, "exactly target"),
            ({"target": said, "words": "w", "extra": 1}, 400, "exactly target"),
            ({"target": 5, "words": "w"}, 400, "target must be text"),
            ({"target": said, "words": ""}, 422, "empty"),
            ({"target": said, "words": "w" * 301}, 422, "too long"),
            ({"target": "line-laptop-x", "words": "w"}, 422, "Decided or SaidBack"),
            ({"target": "saidback-laptop-none", "words": "w"}, 409, "no SaidBack item"),
            ({"target": "decided-laptop-0123456789abcdef", "words": "w"}, 409, "no Decided kind")):
        got, answer = app.page.post("/api/overturns/drafts", body)
        assert (got, answer["ok"]) == (status, False) and why in answer["reason"], (body, answer)
    folder = app.world.laptop / "drafts"
    assert not folder.exists() or not [p for p in folder.iterdir() if p.name.startswith("overturn-")]


def test_an_overturn_draft_needs_a_person(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = Page(world.laptop, world.port, person=None)
    try:
        status, answer = page.post("/api/overturns/drafts", {"target": "saidback-laptop-s1", "words": "w"})
        assert status in (400, 403, 409, 503) and answer["ok"] is False
    finally:
        page.stop()
        up.stop()


def test_the_decided_route_answers_through_the_page_server(app):
    status, answer = app.page.get("/api/decided")
    assert status == 200, answer
    assert answer["decided"] == [] and answer["no_choices_logged"] == []
    assert answer.get("no_code") is True or answer.get("no_kinds") is True  # before and after the listeners build
    status, answer = app.page.get("/api/decided?since=2026-12-05T18:00:00Z")
    assert status == 200 and answer["decided"] == []
