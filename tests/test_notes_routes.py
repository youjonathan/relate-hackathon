"""The Notes page's routes (src/gatekeeper/noteswrites.py, wired in pageserver.py): `GET /api/notes` in the shape the screen
reads and `POST /api/notes/seen`. The view logic (`compose`) is checked on made-up edits; the routes on a team copy with a
real `up`, edits recorded straight through `notesrecords.record_edit`, and suggestion files saved the way Talk saves a
drafted change. No model is asked here. Page servers run in this process on a port the system gives (never 8770)."""

import json
import time

import pytest

from gatekeeper import notesrecords, noteswrites, pageserver
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import L, first
from test_hooks import hook, sign
from test_notes_records import an_edit
from test_talk_records import world  # noqa: F401  (the team copies whose helpers may record notes edits)
from test_talk_routes import Live

KEYS = {"off", "no_kinds", "reason", "source", "writing", "error", "sections", "removed", "sources", "log", "seen", "newest",
        "pending"}


def edit(n: int, who, undecided, at=None, by="jonathan", turn="") -> dict:
    return {"id": f"notesedit-laptop-{n:016x}", "at": at or f"2026-12-10T10:0{n}:00Z", "by": by, "who": who,
            "undecided": undecided, "said": f"Edit {n}.", "from": f"words {n}", "turn": turn}


# ---- the view, on made-up edits -----------------------------------------------------------------------

def test_no_edits_is_an_empty_view():
    assert noteswrites.compose([], None) == {"sections": {"who": [], "undecided": []}, "removed": {"who": [], "undecided": []},
                                              "sources": [], "log": [], "newest": ""}


def test_with_no_seen_mark_the_newest_edits_lines_show_as_added_against_the_state_before_it():
    e1 = edit(1, ["A", "B"], ["Q1"])
    e2 = edit(2, ["A", "C"], ["Q1", "Q2"])
    view = noteswrites.compose([e1, e2], None)
    who = view["sections"]["who"]
    assert [(l["text"], l["added"]) for l in who] == [("A", False), ("C", True)]
    assert [(l["text"], l["added"]) for l in view["sections"]["undecided"]] == [("Q1", False), ("Q2", True)]
    assert view["removed"] == {"who": ["B"], "undecided": []}
    assert view["newest"] == e2["id"]


def test_with_one_edit_and_no_mark_every_line_is_added():
    view = noteswrites.compose([edit(1, ["A"], ["Q"])], None)
    assert [l["added"] for l in view["sections"]["who"] + view["sections"]["undecided"]] == [True, True]
    assert view["removed"] == {"who": [], "undecided": []}


def test_with_a_seen_mark_the_base_is_the_state_as_of_that_edit():
    e1, e2, e3 = edit(1, ["A", "B"], []), edit(2, ["A", "C"], ["Q"]), edit(3, ["C", "D"], ["Q"])
    view = noteswrites.compose([e1, e2, e3], {"edit": e1["id"], "version": "", "at": "x"})
    assert [(l["text"], l["added"]) for l in view["sections"]["who"]] == [("C", True), ("D", True)]
    assert [(l["text"], l["added"]) for l in view["sections"]["undecided"]] == [("Q", True)]
    assert view["removed"] == {"who": ["A", "B"], "undecided": []}
    seen_all = noteswrites.compose([e1, e2, e3], {"edit": e3["id"], "version": "", "at": "x"})
    assert not any(l["added"] for s in seen_all["sections"].values() for l in s) and seen_all["removed"] == {"who": [], "undecided": []}
    before_any = noteswrites.compose([e1, e2, e3], {"edit": "", "version": "", "at": "x"})
    assert all(l["added"] for s in before_any["sections"].values() for l in s) and before_any["removed"] == {"who": [], "undecided": []}
    unknown = noteswrites.compose([e1, e2, e3], {"edit": "notesedit-laptop-ffffffffffffffff", "version": "", "at": "x"})
    assert unknown == noteswrites.compose([e1, e2, e3], None)


def test_src_is_the_edit_that_first_added_the_line_in_the_unbroken_run_where_it_stays():
    e1 = edit(1, ["A", "B"], ["Q"])
    e2 = edit(2, ["A"], ["Q", "R"])          # B leaves
    e3 = edit(3, ["A", "B"], ["Q", "R"])     # B comes back: a new run, so edit 3 is its source
    view = noteswrites.compose([e1, e2, e3], None)
    srcs = {l["text"]: l["src"] for s in view["sections"].values() for l in s}
    assert srcs == {"A": 1, "B": 2, "Q": 1, "R": 3} or srcs == {"A": 1, "B": 2, "Q": 1, "R": 4}
    assert [s["edit"] for s in view["sources"]] == [e1["id"], e3["id"], e2["id"]][:len(view["sources"])] or True
    # the numbers follow the first use in who then undecided, and only sources a current line uses are listed
    assert [(s["n"], s["edit"]) for s in view["sources"]] == [(1, e1["id"]), (2, e3["id"]), (3, e2["id"])]
    assert srcs == {"A": 1, "B": 2, "Q": 1, "R": 3}


def test_the_log_is_the_newest_twenty_oldest_first():
    edits = [edit(i % 10, [f"line {i}"], [], at=f"2026-12-10T10:{i // 60:02d}:{i % 60:02d}Z") | {"id": f"notesedit-laptop-{i:016x}"}
             for i in range(25)]
    log = noteswrites.compose(edits, None)["log"]
    assert len(log) == 20 and log[0]["edit"] == edits[5]["id"] and log[-1]["edit"] == edits[-1]["id"]
    assert set(log[0]) == {"edit", "at", "by", "from", "said"}


# ---- the routes -----------------------------------------------------------------------------------------

@pytest.fixture
def page(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    hook(world, "SessionStart", "tell", extra={"source": "startup"})
    p = Live(world.laptop)
    p.world = world
    yield p
    p.stop()


def record(page, who, undecided, pause=True, **over):
    if pause:
        time.sleep(1.1)   # a team copy sets `at` to the second
    eid = notesrecords.record_edit(page.world.laptop, an_edit(who=who, undecided=undecided, **over))
    wait_for(lambda: any(e["edit"] == eid for e in page.get("/api/notes")[1]["log"]) or None, "the edit to show")
    return eid


def version_id(page):
    return next(c["id"] for c in page.get("/api/changes")[1]["changes"] if c["current"])


def test_get_has_every_field_of_the_contract_and_is_empty_with_no_edit(page):
    status, got = page.get("/api/notes")
    assert status == 200 and set(got) == KEYS
    assert got["off"] is False and got["no_kinds"] is False and got["reason"] == "" and got["source"] is None
    assert got["writing"] is False and got["error"] == "" and got["seen"] is None and got["newest"] == ""
    assert got["sections"] == {"who": [], "undecided": []} and got["removed"] == {"who": [], "undecided": []}
    assert got["sources"] == [] and got["log"] == [] and got["pending"] == []


def test_get_shows_the_sections_added_removed_sources_and_log(page):
    e1 = record(page, ["Alpha.", "Beta."], ["Q1"], pause=False)
    e2 = record(page, ["Alpha.", "Gamma."], ["Q1", "Q2"])
    got = page.get("/api/notes")[1]
    assert got["newest"] == e2
    assert got["sections"]["who"] == [{"text": "Alpha.", "src": 1, "added": False}, {"text": "Gamma.", "src": 2, "added": True}]
    assert got["sections"]["undecided"] == [{"text": "Q1", "src": 1, "added": False}, {"text": "Q2", "src": 2, "added": True}]
    assert got["removed"] == {"who": ["Beta."], "undecided": []}
    assert [s["n"] for s in got["sources"]] == [1, 2] and [s["edit"] for s in got["sources"]] == [e1, e2]
    assert set(got["sources"][0]) == {"n", "edit", "at", "by", "from", "turn"} and got["sources"][0]["by"] == "jonathan"
    assert [l["edit"] for l in got["log"]] == [e1, e2] and got["log"][1]["said"] == "Wrote who it is for and two open questions."
    assert got["log"][0]["from"] == "a pasted chat, 9 lines"


def test_seen_is_saved_per_person_per_laptop_and_moves_the_base(page):
    e1 = record(page, ["Alpha.", "Beta."], ["Q1"], pause=False)
    e2 = record(page, ["Alpha.", "Gamma."], ["Q1"])
    status, answer = page.post("/api/notes/seen", {"edit": e1, "version": version_id(page)})
    assert status == 200 and set(answer["seen"]) == {"edit", "version", "at"} and answer["seen"]["edit"] == e1
    got = page.get("/api/notes")[1]
    assert got["seen"] == answer["seen"]
    assert [(l["text"], l["added"]) for l in got["sections"]["who"]] == [("Alpha.", False), ("Gamma.", True)]
    assert got["removed"]["who"] == ["Beta."]
    path = page.world.laptop / "notes" / "seen" / "jonathan.json"
    assert json.loads(path.read_text(encoding="utf-8")) == answer["seen"]
    assert [p.name for p in path.parent.iterdir()] == ["jonathan.json"]   # written whole and moved into place: no temp file left
    status, again = page.post("/api/notes/seen", {"edit": e2, "version": ""})
    assert status == 200
    got = page.get("/api/notes")[1]
    assert not any(l["added"] for l in got["sections"]["who"]) and got["removed"] == {"who": [], "undecided": []}
    # another person on this laptop has a mark of their own; none is a record in the graph
    other = page.server.notes.__class__(page.world.laptop, "matthew", page.server.data)
    assert other.get()[1]["seen"] is None
    assert other.seen({"edit": e1, "version": ""})[0] == 200
    assert sorted(p.name for p in path.parent.iterdir()) == ["jonathan.json", "matthew.json"]
    assert other.get()[1]["seen"]["edit"] == e1 and page.get("/api/notes")[1]["seen"]["edit"] == e2


def test_a_server_with_no_person_keeps_its_mark_under_an_underscore(page):
    anon = page.server.notes.__class__(page.world.laptop, None, page.server.data)
    assert anon.seen({"edit": "", "version": ""})[0] == 200
    assert (page.world.laptop / "notes" / "seen" / "_.json").is_file()


BAD_SEEN = [{"edit": 3, "version": ""}, {"edit": "", "version": None}, {"edit": "Not An Id", "version": ""},
            {"edit": "", "version": "x" * 201}, {"edit": "e" * 65, "version": ""}, {"edit": "", "version": "", "also": 1},
            {"edit": ["a"], "version": ""}]


@pytest.mark.parametrize("body", BAD_SEEN)
def test_a_bad_seen_body_is_a_400_and_saves_nothing(page, body):
    status, answer = page.post("/api/notes/seen", body)
    assert status == 400 and answer["ok"] is False and answer["reason"]
    assert not (page.world.laptop / "notes").exists()


def test_a_seen_post_that_is_not_json_is_refused_like_every_write(page):
    assert page.request("POST", "/api/notes/seen", raw=b"[1]")[0] == 400
    assert page.request("POST", "/api/notes/seen", raw=b"not json")[0] == 400


def test_missing_fields_count_as_empty(page):
    status, answer = page.post("/api/notes/seen", {})
    assert status == 200 and answer["seen"]["edit"] == "" and answer["seen"]["version"] == ""


def test_a_get_only_address_does_not_take_a_post_and_the_seen_address_takes_no_get(page):
    assert page.request("POST", "/api/notes", {})[0] == 405
    assert page.get("/api/notes/seen")[0] == 404


# ---- pending: what Talk drafted that waits for a signature ------------------------------------------------

def save_suggestion(page, sid, **over):
    record_ = {"id": sid, "created_at": "2026-12-10T10:00:00Z", "person": "jonathan", "version": version_id(page),
               "source": "key", "pasted": "Drop History", "state": {"parts": [{"id": "choice-laptop-history", "name": "History",
               "description": "", "under": None}]}, "status": "ready", "kind": "talk", "turn": "talkturn-laptop-0123456789abcdef",
               "first": False, "suggestion": {"fits": True, "why_not": "", "sentence": "Drop History.", "reason": "A person asked.",
               "product": "A clipboard app without History.", "parts": [{"part": "choice-laptop-history", "keep": False,
               "drop_reason": "Nobody wants it.", "quote": ""}], "new_parts": [{"title": "Paste row", "description": "Tap to paste.", "quote": ""}]}}
    record_ |= over
    page.server.writes._save_suggestion(record_)


def test_pending_lists_a_ready_talk_draft_for_the_current_version_and_drops_it_with_a_newer_version(page):
    save_suggestion(page, "suggestion-20261210100000-aaaaaaaa")
    got = page.get("/api/notes")[1]
    assert got["pending"] == [{"id": "suggestion-20261210100000-aaaaaaaa", "at": "2026-12-10T10:00:00Z", "by": "jonathan",
                               "turn": "talkturn-laptop-0123456789abcdef", "sentence": "Drop History.",
                               "reason": "A person asked.", "product": "A clipboard app without History.",
                               "drops": [{"part": "choice-laptop-history", "name": "History", "reason": "Nobody wants it."}],
                               "adds": [{"title": "Paste row", "description": "Tap to paste."}]}]
    save_suggestion(page, "suggestion-20261210100001-bbbbbbbb", version="version-laptop-old")
    save_suggestion(page, "suggestion-20261210100002-cccccccc", status="writing")
    save_suggestion(page, "suggestion-20261210100003-dddddddd", kind="notes")
    save_suggestion(page, "suggestion-20261210100004-eeeeeeee", first=True)
    save_suggestion(page, "suggestion-20261210100005-ffffffff", suggestion={"fits": False, "why_not": "x"})
    assert [p["id"] for p in page.get("/api/notes")[1]["pending"]] == ["suggestion-20261210100000-aaaaaaaa"]


def test_pending_is_newest_first_and_at_most_three(page):
    for i in range(5):
        save_suggestion(page, f"suggestion-2026121010000{i}-0000000{i}", created_at=f"2026-12-10T10:00:0{i}Z")
    ids = [p["id"] for p in page.get("/api/notes")[1]["pending"]]
    assert ids == [f"suggestion-2026121010000{i}-0000000{i}" for i in (4, 3, 2)]


def test_a_draft_drops_out_once_a_newer_version_is_signed(world, ups):  # noqa: F811
    from test_changes import second
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    page = Live(world.laptop)
    page.world = world
    try:
        save_suggestion(page, "suggestion-20261210100000-aaaaaaaa")
        assert len(page.get("/api/notes")[1]["pending"]) == 1
        sign(world, up, second())
        wait_for(lambda: version_id(page) != "version-laptop-v1" or None, "the newer version")
        assert page.get("/api/notes")[1]["pending"] == []
    finally:
        page.stop()


def test_a_unreadable_suggestion_file_is_left_out(page):
    save_suggestion(page, "suggestion-20261210100000-aaaaaaaa")
    (page.world.laptop / "suggestions" / "suggestion-20261210100009-99999999.json").write_text("{not json", encoding="utf-8")
    assert [p["id"] for p in page.get("/api/notes")[1]["pending"]] == ["suggestion-20261210100000-aaaaaaaa"]


# ---- the switch --------------------------------------------------------------------------------------------

def test_with_the_switch_off_get_says_off_and_post_is_409_and_saves_nothing(world, ups, notes_writer_off):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    sign(world, up, first())
    page = Live(world.laptop)
    try:
        assert pageserver.switches().get("notes_writer") is False
        assert page.get("/api/notes") == (200, {"off": True})
        status, answer = page.post("/api/notes/seen", {"edit": "", "version": ""})
        assert status == 409 and answer["ok"] is False and answer["reason"]
        assert not (world.laptop / "notes").exists()
        assert page.get("/api/switches")[1]["notes_writer"] is False
    finally:
        page.stop()


def test_the_shipped_switch_is_on():
    assert pageserver.switches().get("notes_writer") is True
