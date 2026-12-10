"""The page server's judgment route and the event draft's line tags (docs/app-writes.md, docs/judgment.md):
`POST /api/judgments/drafts` saves an unsigned `judgment-...` draft that is challenged and signed through the
shared routes like an answers draft, and `POST /api/event/drafts` takes a `kind` on each scoring-line row and
`line_kinds` by id. A real `up` and a real page server run in temporary folders and sign with a software
passkey (`passkeys.SoftwarePasskey`), which gives none of the protection a real passkey gives."""

import json

import pytest

from test_always_on import items_of, wait_for, ups  # noqa: F401  (ups is a fixture)
from test_app_writes import world  # noqa: F401  (world is a fixture)
from test_event_routes import EventApp, STARTED, good_body, page_for  # noqa: F401
from test_changes import L, JONATHAN


@pytest.fixture
def app(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = page_for(world)
    try:
        yield EventApp(world, up, page)
    finally:
        page.stop()


def judge(app, body, status=201):
    got, answer = app.page.post("/api/judgments/drafts", body)
    assert got == status, answer
    return answer


def lines_of(app):
    return [l["id"] for l in app.event()["lines"]]


# ---- the judgment route ---------------------------------------------------------------------------

def test_a_judgment_draft_is_saved_unsigned_challenged_signed_and_never_listed_in_new_change(app):
    app.signed_event()
    line = lines_of(app)[0]
    draft = judge(app, {"line": line, "answer": "yes", "words": "It is useful: I would use it.",
                        "evidence": []})
    assert draft["ok"] and draft["id"].startswith("judgment-laptop-")
    d = json.loads(draft["statement"])
    assert d == {"what": "judgment", "person": JONATHAN, "copy": "laptop", "judgment": draft["id"], "line": line,
                 "answer": "yes", "words": "It is useful: I would use it.", "evidence": [], "replaces": ""}
    assert (app.world.laptop / "drafts" / f"{draft['id']}.json").is_file()
    status, listed = app.page.get("/api/drafts")
    assert draft["id"] not in {x["id"] for x in listed["drafts"]}
    assert app.page.get(f"/api/drafts/{draft['id']}")[0] == 404
    status, refused = app.page.post(f"/api/drafts/{draft['id']}/preview")
    assert status == 422 and "no preview" in refused["reason"]
    shown = app.confirm(draft["id"])
    assert shown["statement"] == draft["statement"] and shown["person"] == JONATHAN
    status, out = app.sign(draft["id"])
    assert status == 200 and out["outcome"] == "accepted", out
    # a replacing one
    second = judge(app, {"line": line, "answer": "no", "words": "On reflection no.", "evidence": [],
                         "replaces": draft["id"]})
    assert json.loads(second["statement"])["replaces"] == draft["id"]
    assert app.sign(second["id"])[1]["outcome"] == "accepted"
    assert app.up.stop() == 0
    assert items_of(app.world.laptop, "Judgment") == sorted([draft["id"], second["id"]])


def test_a_judgment_draft_that_does_not_fit_is_refused_before_any_passkey(app):
    status, a = app.page.post("/api/judgments/drafts",
                              {"line": "line-laptop-x", "answer": "yes", "words": "w", "evidence": []})
    assert status == 409 and a["ok"] is False  # no event yet
    app.signed_event()
    line = lines_of(app)[0]
    for body, why in (
            ({"line": "line-laptop-none", "answer": "yes", "words": "w", "evidence": []}, "no scoring line"),
            ({"line": line, "answer": "yes", "words": "w", "evidence": ["researchnote-laptop-none"]}, "no research note"),
            ({"line": line, "answer": "yes", "words": "w", "evidence": [], "card": "card-laptop-none"}, "no card"),
            ({"line": line, "answer": "yes", "words": "w", "evidence": [], "replaces": "judgment-laptop-none"}, "no judgment")):
        status, a = app.page.post("/api/judgments/drafts", body)
        assert status == 409 and why in a["reason"], a
    folder = app.world.laptop / "drafts"
    assert not list(folder.glob("judgment-*"))


def test_a_judgment_draft_with_the_wrong_shape_is_refused(app):
    app.signed_event()
    line = lines_of(app)[0]
    ok = {"line": line, "answer": "yes", "words": "w", "evidence": []}
    for body, status in (
            ({}, 400), ({**ok, "extra": 1}, 400), ({k: v for k, v in ok.items() if k != "words"}, 400),
            ({**ok, "evidence": "x"}, 400), ({**ok, "line": 5}, 400), ({**ok, "card": 5}, 400),
            ({**ok, "answer": "maybe"}, 422), ({**ok, "words": ""}, 422), ({**ok, "words": "a\nb"}, 422),
            ({**ok, "words": "w" * 2001}, 422), ({**ok, "evidence": ["a"] * 2}, 422)):
        got, answer = app.page.post("/api/judgments/drafts", body)
        assert got == status, (body, answer)
    assert not list((app.world.laptop / "drafts").glob("judgment-*"))


def test_the_write_guards_cover_the_judgment_route(app):
    path = "/api/judgments/drafts"
    assert app.page.post(path, {}, origin=None)[0] == 403
    assert app.page.post(path, {}, origin="http://evil.example")[0] == 403
    assert app.page.post(path, {}, ctype="text/plain")[0] == 415
    assert app.page.post(path, raw=b"[1]")[0] == 400
    assert app.page.get(path)[0] == 404
    assert app.page.post(path, {})[0] == 400


# ---- line tags on the event draft ------------------------------------------------------------------

def tagged_body(kinds):
    body = good_body()
    for row, kind in zip(body["lines"], kinds):
        if kind:
            row["kind"] = kind
    return body


def test_a_kind_on_each_new_line_row_is_kept_under_the_id_the_draft_makes(app):
    body = tagged_body(["checkable", "judgment", "mixed", None, "judgment"])
    draft = app.event_draft(body)
    d = json.loads(draft["statement"])
    ids = [l.split("|")[0] for l in d["lines"]]
    assert d["line_kinds"] == sorted(f"{i}|{k}" for i, k in zip(ids, ["checkable", "judgment", "mixed", None, "judgment"]) if k)
    app.sign_it(draft["id"])
    assert app.up.stop() == 0
    tags = items_of(app.world.laptop, "LineKinds")
    assert len(tags) == 1 and tags[0].startswith("linekinds-")


def test_an_event_draft_with_no_tags_has_no_line_kinds_key(app):
    d = json.loads(app.event_draft(good_body())["statement"])
    assert "line_kinds" not in d


def test_line_kinds_by_id_tag_a_reused_line_and_the_row_kind_may_repeat_it(app):
    app.signed_event(tagged_body(["checkable", None, None, None, None]))
    now = app.event()
    held = {l["id"]: l for l in now["lines"]}
    first = now["lines"][0]
    rows = [{"id": l["id"], "source": "a", "name": l["name"], "points": str(l["points"]), "words": l["words"]}
            for l in now["lines"]]
    body = {**good_body(), "lines": rows}
    body["line_kinds"] = {first["id"]: "judgment"}
    draft = app.event_draft(body)
    d = json.loads(draft["statement"])
    assert d["line_kinds"] == [f"{first['id']}|judgment"]
    assert [l.split("|")[0] for l in d["lines"]] == list(held)  # reused: the ids are kept
    rows[0]["kind"] = "judgment"  # the same tag twice is fine
    assert app.event_draft({**body, "lines": rows})["ok"]


def test_a_row_kind_and_line_kinds_that_differ_are_a_400_and_bad_tags_or_ids_are_refused(app):
    app.signed_event()
    saved = app.saved_event_files()
    now = app.event()
    rows = [{"id": l["id"], "source": "a", "name": l["name"], "points": str(l["points"]), "words": l["words"]}
            for l in now["lines"]]
    first = rows[0]["id"]
    rows[0]["kind"] = "checkable"
    body = {**good_body(), "lines": rows, "line_kinds": {first: "judgment"}}
    got, a = app.page.post("/api/event/drafts", body)
    assert got == 400 and "checkable" in a["reason"] and "judgment" in a["reason"], a
    del rows[0]["kind"]
    for kinds, status in (({first: "great"}, 422), ({"line-laptop-zzz": "mixed"}, 422), ({first: 5}, 400),
                          ([first], 400)):
        got, a = app.page.post("/api/event/drafts", {**body, "line_kinds": kinds})
        assert got == status, (kinds, a)
    rows[0]["kind"] = "great"
    assert app.page.post("/api/event/drafts", {**body, "line_kinds": {}})[0] == 422
    assert app.saved_event_files() == saved  # no refused draft was saved
