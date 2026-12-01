"""The three things a signed change carries beside its sentence and reason: the product
statement, a short description of each part and a reason for each dropped part
(docs/changes.md). Statement checks, drafting at the command line and through the page server,
signing, the graph, replay and rebuild, a second copy, and what `pagedata` answers.

The words are the design's, word for word from the Product screen's source (`s_product`, the
Notes page and the TALK lines of `make_app_screens.py`). Every passkey is a software passkey:
these tests show the checks work, not that a real passkey protects anyone.
"""

import json
from pathlib import Path

import pytest

import test_changes
from test_always_on import ups, wait_for  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, free_port
from test_changes import MAYA, TEAM_FILE, L, C, World, snap

from gatekeeper import changes, cli, passkeys
from gatekeeper.actions import InvalidAction
from gatekeeper.changes import ChangeError, build_statement, parse_statement
from gatekeeper.cypher import statements_for_change
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.pagedata import PageData
from gatekeeper.store import same_snapshot
from gatekeeper.sync import sync

REPO = Path(__file__).resolve().parent.parent
EXAMPLE = REPO / "demo" / "sessions" / "example"

PRODUCT = ("A food bank fills its volunteer shifts by text message. A volunteer gets a text about an "
           "open shift and replies YES to take it; organizers see who is coming on a dashboard.")
NOTES = {  # the five parts of version 2, by the id each has below
    "texts": "A volunteer gets a text about an open shift and replies YES to take it.",
    "reminders": "A text the day before a shift, sent to the volunteer's phone number.",
    "dashboard": "Organizers see every shift and who is coming.",
    "shifttables": "Where shifts and sign-ups are kept.",
    "groundwork": "The project's setup.",
}
REASONS = {  # the three dropped parts: reason, and the team's words where the design gives them
    "calendarview": ("Volunteers no longer use an app, so there is no calendar to pick from.",
                     "The calendar goes too"),
    "dragtoswap": ("It was part of Calendar view.", ""),
    "googlesignin": ("Volunteers are known by their phone number now.",
                     "we don't need Google sign-in at all"),
}
V1, V2, IDEA = "version-laptop-v1", "version-laptop-v2", "idea-laptop-shiftmatch"


def cid(name: str) -> str:
    return f"choice-laptop-{name}"


def first_text() -> str:
    adds = [(cid("calendarview"), V1, "Calendar view"),
            (cid("dragtoswap"), cid("calendarview"), "Drag-to-swap"),
            (cid("googlesignin"), V1, "Google sign-in"), (cid("reminders"), V1, "Reminders"),
            (cid("dashboard"), V1, "Dashboard"), (cid("shifttables"), V1, "Shift tables"),
            (cid("groundwork"), V1, "Groundwork")]
    return build_statement(MAYA, "laptop", V1, IDEA, "Volunteers pick food-bank shifts on a "
                           "calendar, in an app.", "", "", (), (), adds, "Shift Match")


def second_text(product=PRODUCT, notes=None, drops=None, **kw) -> str:
    notes = [(cid(n), t) for n, t in NOTES.items()] if notes is None else notes
    drops = ([(cid(n), r, w) for n, (r, w) in REASONS.items()] if drops is None else drops)
    args = dict(stays=[cid(n) for n in ("reminders", "dashboard", "shifttables", "groundwork")],
                goes=[cid("calendarview"), cid("googlesignin")],
                adds=[(cid("texts"), V2, "Texts")])
    args.update(kw)
    return build_statement(MAYA, "laptop", V2, IDEA, "Volunteers sign up by text message, not in "
                           "an app.", "Nobody at the food bank is going to install an app.", V1,
                           args["stays"], args["goes"], args["adds"], None, product, notes, drops)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


def signed_both(world, gk):
    assert world.submit(gk, first_text()).outcome == "accepted"
    out = world.submit(gk, second_text())
    assert out.outcome == "accepted", out


def version_fields(gk, version):
    item = next(i for i in snap(gk)["items"] if i["id"] == version)
    return item["fields"]


# ---- the statement -------------------------------------------------------------------------

def test_a_statement_with_all_three_parses_back_and_is_canonical():
    text = second_text()
    assert passkeys.is_canonical(text.encode())
    st = parse_statement(text)
    assert st.product == PRODUCT
    assert {n.part: n.text for n in st.part_notes} == {cid(n): t for n, t in NOTES.items()}
    assert {r.part: (r.reason, r.words) for r in st.drop_reasons} == {
        cid(n): v for n, v in REASONS.items()}
    assert changes.to_text(st) == text
    d = json.loads(text)
    assert d["part_notes"] == sorted(d["part_notes"]) and d["drop_reasons"] == sorted(d["drop_reasons"])
    assert d["drop_reasons"][0].startswith(cid("calendarview") + "|Volunteers no longer use")


def test_a_statement_without_them_has_none_of_the_three_keys_and_the_same_text_as_before():
    d = json.loads(second_text(product=None, notes=[], drops=[]))
    assert set(d) == {"what", "person", "copy", "version", "idea", "sentence", "reason",
                      "replaces", "stays", "goes", "adds"}
    # the text is byte for byte what it was before these fields existed
    assert second_text(product=None, notes=[], drops=[]) == (
        '{"adds":["choice-laptop-texts|version-laptop-v2|Texts"],"copy":"laptop","goes":'
        '["choice-laptop-calendarview","choice-laptop-googlesignin"],"idea":"idea-laptop-shiftmatch",'
        '"person":"maya","reason":"Nobody at the food bank is going to install an app.","replaces":'
        '"version-laptop-v1","sentence":"Volunteers sign up by text message, not in an app.","stays":'
        '["choice-laptop-dashboard","choice-laptop-groundwork","choice-laptop-reminders",'
        '"choice-laptop-shifttables"],"version":"version-laptop-v2","what":"change of mind"}')


def test_every_statement_in_the_saved_example_parses_and_writes_back_to_the_same_bytes():
    seen = 0
    for path in sorted((EXAMPLE / "records").glob("*.jsonl")):
        for line in path.read_text().splitlines():
            action = json.loads(line)["action"]
            if action.get("action") == "change_of_mind":
                st = parse_statement(action["statement"])
                assert changes.to_text(st) == action["statement"]
                assert st.product and st.part_notes
                assert bool(st.drop_reasons) == (st.replaces != "")
                seen += 1
    assert seen == 2


def raises(make, fragment):
    with pytest.raises(ChangeError) as e:
        make()
    assert fragment in str(e.value)


@pytest.mark.parametrize("make, fragment", [
    (lambda: second_text(product="  "), "product statement is empty"),
    (lambda: second_text(product="a\x07b"), "control character"),
    (lambda: second_text(product="x" * 2001), "too long"),
    (lambda: second_text(notes=[(cid("texts"), "one"), (cid("texts"), "two")]),
     "one part two notes"),
    (lambda: second_text(notes=[(cid("texts"), "")]), "is empty"),
    (lambda: second_text(notes=[(cid("texts"), "line\nbreak")]), "control character"),
    (lambda: second_text(notes=[("not an id", "x")]), "is not a valid item id"),
    (lambda: second_text(notes=[(cid("texts"), "x" * 2001)]), "too long"),
    (lambda: second_text(notes=[(cid(f"n{i}"), "x" * 100) for i in range(30)]),
     "together are too long"),
    (lambda: second_text(drops=[(cid("calendarview"), "a", ""), (cid("calendarview"), "b", "")]),
     "one part two reasons"),
    (lambda: second_text(drops=[(cid("calendarview"), "", "")]), "is empty"),
    (lambda: second_text(drops=[(cid("calendarview"), "a|b", "")]), "holds no '|'"),
    (lambda: second_text(drops=[(cid("calendarview"), "ok", "tab\there")]), "control character"),
    (lambda: second_text(drops=[(cid("calendarview"), "ok", "x" * 2001)]), "too long"),
])
def test_bad_text_is_refused_when_the_statement_is_built(make, fragment):
    raises(make, fragment)


def test_words_may_hold_a_bar_and_a_reason_may_not():
    st = parse_statement(second_text(drops=[(cid("calendarview"), "ok", "a|b")]))
    assert st.drop_reasons[0].words == "a|b"


@pytest.mark.parametrize("key, value", [
    ("product", ""), ("part_notes", []), ("drop_reasons", []), ("part_notes", "texts|x"),
    ("product", ["a"]), ("drop_reasons", ["only-an-id"]), ("drop_reasons", [5]),
])
def test_a_present_but_empty_or_wrongly_shaped_field_does_not_parse(key, value):
    d = json.loads(second_text())
    d[key] = value
    text = json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    with pytest.raises(ChangeError):
        parse_statement(text)


def test_an_oversize_record_is_still_caught_by_the_size_check():
    big = second_text(notes=[(cid("texts"), "x" * 1900)], product="y" * 2000,
                      drops=[(cid("calendarview"), "r" * 900, "w" * 900)])
    assert changes.size_problem(big, MAYA, "laptop") is None  # the most each field holds fits
    # a record whose line would pass 1,000,000 bytes is the size check's, as before
    assert changes.size_problem("x" * 1_000_000, MAYA, "laptop") is not None


# ---- checks against the graph -------------------------------------------------------------

def apply(world, text):
    gk = world.open(world.laptop)
    return world.submit(gk, text)


def test_the_graph_checks_which_parts_a_note_or_a_reason_may_name(world):
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    cases = {
        "an unknown part": second_text(notes=[(cid("nothing"), "x")]),
        "a dropped part given a note": second_text(notes=[(cid("calendarview"), "x")]),
        "a part nested under a dropped part given a note": second_text(
            notes=[(cid("dragtoswap"), "x")]),
        "a kept part given a drop reason": second_text(drops=[(cid("dashboard"), "x", "")]),
        "a new part given a drop reason": second_text(drops=[(cid("texts"), "x", "")]),
        "an unknown part given a drop reason": second_text(drops=[(cid("nothing"), "x", "")]),
    }
    for what, text in cases.items():
        out = world.submit(gk, text)
        assert out.outcome == "invalid", (what, out)
    assert "takes a reason, not a description" in world.submit(gk, cases[
        "a dropped part given a note"]).reason
    assert "is not dropped by this change" in world.submit(gk, cases[
        "a kept part given a drop reason"]).reason
    assert [i["id"] for i in snap(gk)["items"] if "Version" in i["labels"]] == [V1]


def test_a_part_dropped_earlier_is_not_there_to_describe_and_a_first_version_takes_notes_not_reasons(world):
    gk = world.open(world.laptop)
    first = build_statement(MAYA, "laptop", V1, IDEA, "s", "", "", (), (), [
        (cid("a"), V1, "A")], "Shift Match", product="P", part_notes=[(cid("a"), "about A")])
    assert world.submit(gk, first).outcome == "accepted"
    assert version_fields(gk, V1)["part_notes"] == '[["choice-laptop-a","about A"]]'
    again = build_statement(MAYA, "laptop", "version-laptop-w1", "idea-laptop-other", "s", "", "",
                            (), (), [(cid("b"), "version-laptop-w1", "B")], "Other",
                            drop_reasons=[(cid("b"), "why", "")])
    assert world.submit(gk, again).outcome == "invalid"


# ---- saved in the graph, replayed, rebuilt, synced --------------------------------------------

def test_the_three_are_saved_on_the_version_and_a_version_without_them_has_no_such_field(world):
    gk = world.open(world.laptop)
    signed_both(world, gk)
    fields = version_fields(gk, V2)
    assert fields["product"] == PRODUCT
    assert json.loads(fields["part_notes"]) == sorted([cid(n), t] for n, t in NOTES.items())
    assert json.loads(fields["drop_reasons"]) == sorted([cid(n), r, w]
                                                        for n, (r, w) in REASONS.items())
    assert set(version_fields(gk, V1)) == {"sentence", "reason", "at", "created_by"}


def test_replay_and_rebuild_give_the_same_graph_and_a_second_copy_holds_the_same_fields(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    signed_both(world, laptop)
    sync(laptop, world.shared)
    outcomes = sync(cloud, world.shared)
    assert [o.outcome for o in outcomes] == ["received", "received"], outcomes
    assert same_snapshot(snap(laptop), snap(cloud))
    assert version_fields(cloud, V2) == version_fields(laptop, V2)
    assert version_fields(cloud, V2)["product"] == PRODUCT
    before = snap(cloud)
    laptop.close()
    cloud.close()
    cloud = world.open(world.cloud)  # replay at start
    assert same_snapshot(snap(cloud), before)
    cloud.close()
    Gatekeeper.rebuild(world.cloud)
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before)
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0


def test_a_copy_made_with_the_old_kinds_file_takes_old_records_and_refuses_the_new_fields(tmp_path):
    older = TEAM_FILE.read_text().replace(
        'fields = ["sentence", "reason", "at", "product", "part_notes", "drop_reasons"]',
        'fields = ["sentence", "reason", "at"]')
    assert older != TEAM_FILE.read_text()
    (tmp_path / "older.toml").write_text(older)
    old = load_kinds(tmp_path / "older.toml")
    assert "product" not in old.fields["Version"]
    st_old = parse_statement(second_text(product=None, notes=[], drops=[]))
    steps = statements_for_change(st_old, MAYA, "person-maya", "2026-11-28T11:02:00Z", old)
    assert set(steps[0][1]["fields"]) == {"sentence", "reason", "at"}
    st_new = parse_statement(second_text())
    with pytest.raises(InvalidAction) as e:
        statements_for_change(st_new, MAYA, "person-maya", "2026-11-28T11:02:00Z", old)
    assert "no product on a Version" in str(e.value)
    new = load_kinds(TEAM_FILE)
    fields = statements_for_change(st_new, MAYA, "person-maya", "2026-11-28T11:02:00Z", new)[0][1]["fields"]
    assert set(fields) == {"sentence", "reason", "at", "product", "part_notes", "drop_reasons"}


# ---- drafting at the command line ----------------------------------------------------------

def test_the_cli_drafts_all_three_by_id_and_by_the_title_of_a_part_added_in_the_draft(world, capsys):
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    gk.close()
    code = cli.main([
        "change-draft", str(world.laptop), "--person", MAYA, "--replaces", V1,
        "--sentence", "Volunteers sign up by text message, not in an app.",
        "--reason", "Nobody at the food bank is going to install an app.",
        "--goes", cid("calendarview"), "--goes", cid("googlesignin"), "--add", "Texts",
        "--product", PRODUCT,
        "--part-note", "Texts", NOTES["texts"], "--part-note", cid("reminders"), NOTES["reminders"],
        "--drop-reason", cid("calendarview"), REASONS["calendarview"][0],
        "--words", REASONS["calendarview"][1],
        "--drop-reason", cid("dragtoswap"), REASONS["dragtoswap"][0],
        "--drop-reason", cid("googlesignin"), REASONS["googlesignin"][0]])
    out = capsys.readouterr().out
    assert code == 0, out
    (draft,) = (Path(world.laptop) / "drafts").glob("version-laptop-*.json")
    text = json.loads(draft.read_text())["statement"]
    assert text in out  # the printed text is the saved text
    st = parse_statement(text)
    texts_id = st.adds[0].id
    assert st.product == PRODUCT
    assert {n.part: n.text for n in st.part_notes} == {
        texts_id: NOTES["texts"], cid("reminders"): NOTES["reminders"]}
    assert {r.part: (r.reason, r.words) for r in st.drop_reasons} == {
        cid("calendarview"): REASONS["calendarview"], cid("dragtoswap"): (REASONS["dragtoswap"][0], ""),
        cid("googlesignin"): (REASONS["googlesignin"][0], "")}
    # the draft is unsigned: nothing was written; and a person can sign exactly that text
    gk = world.open(world.laptop)
    assert [i["id"] for i in snap(gk)["items"] if "Version" in i["labels"]] == [V1]
    assert world.submit(gk, text).outcome == "accepted"
    assert version_fields(gk, st.version)["product"] == PRODUCT


def test_the_cli_refuses_a_note_on_a_dropped_part_and_a_words_with_no_reason(world, capsys):
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    gk.close()
    base = ["change-draft", str(world.laptop), "--person", MAYA, "--replaces", V1,
            "--sentence", "s", "--reason", "r", "--goes", cid("calendarview")]
    assert cli.main(base + ["--part-note", cid("calendarview"), "x"]) == 1
    assert "takes a reason, not a description" in capsys.readouterr().err
    assert not (Path(world.laptop) / "drafts").exists()
    with pytest.raises(SystemExit):
        cli.main(base + ["--words", "orphan"])
    assert cli.main(base + ["--part-note", "Nothing here", "x"]) == 1  # not a title, so an id


# ---- pagedata ------------------------------------------------------------------------------

def test_pagedata_gives_the_three_for_each_version_and_empty_when_absent(world):
    gk = world.open(world.laptop)
    signed_both(world, gk)
    gk.close()
    with PageData(world.laptop) as data:
        listed = {c["id"]: c for c in data.changes()["changes"]}
        v1, v2 = listed[V1], listed[V2]
        assert (v1["product"], v1["part_notes"], v1["drop_reasons"]) == (None, [], [])
        assert v2["product"] == PRODUCT
        names = {"texts": "Texts", "reminders": "Reminders", "dashboard": "Dashboard",
                 "shifttables": "Shift tables", "groundwork": "Groundwork"}
        assert sorted(v2["part_notes"], key=lambda n: n["part"]) == sorted(
            ({"part": cid(n), "name": names[n], "text": NOTES[n]} for n in NOTES),
            key=lambda n: n["part"])
        by_part = {r["part"]: r for r in v2["drop_reasons"]}
        assert by_part[cid("calendarview")] == {
            "part": cid("calendarview"), "name": "Calendar view",
            "reason": REASONS["calendarview"][0], "words": REASONS["calendarview"][1]}
        assert by_part[cid("dragtoswap")]["name"] == "Drag-to-swap"
        assert by_part[cid("dragtoswap")]["words"] == ""
        assert set(by_part) == {cid(n) for n in REASONS}
        # the coverage line still says what it covered
        assert data.changes()["coverage"].startswith("all 2 versions, newest first")
        # one version's page: the replaced version (V1) and the current one (V2) both carry them
        assert data.change(V2)["product"] == PRODUCT
        assert len(data.change(V2)["part_notes"]) == 5 and len(data.change(V2)["drop_reasons"]) == 3
        replaced = data.change(V1)
        assert replaced["current"] is False and replaced["product"] is None
        assert replaced["part_notes"] == [] and replaced["drop_reasons"] == []


# ---- through the page server -------------------------------------------------------------------

@pytest.fixture(name="port_world")
def port_world_fixture(tmp_path, monkeypatch):
    port = free_port()
    monkeypatch.setattr(test_changes, "ORIGIN", f"http://localhost:{port}")
    w = World(tmp_path)
    w.port = port
    yield w
    w.close_all()


def test_the_page_server_drafts_previews_and_signs_all_three_and_the_other_copy_receives_them(
        port_world, ups):  # noqa: F811
    world = port_world
    laptop = ups(world.laptop, world.shared, L, every="30").ready()
    cloud = ups(world.cloud, world.shared, C, every="0.3").ready()
    page = Page(world.laptop, world.port)
    try:
        a = App(world, laptop, page)
        status, answer = page.post("/api/drafts", {
            "idea_title": "Shift Match", "sentence": "Volunteers pick food-bank shifts on a "
            "calendar, in an app.", "reason": "", "product": "An app for shifts.",
            "add": ["Calendar view", "Reminders", "Dashboard"],
            "part_notes": [["Dashboard", NOTES["dashboard"]]]})
        assert status == 201, answer
        v1 = answer["id"]
        assert json.loads(answer["statement"])["part_notes"][0].endswith("|" + NOTES["dashboard"])
        a.signed(v1)
        wait_for(lambda: v1 in a.change_ids(), "the first change")
        ids = {a_.split("|")[2]: a_.split("|")[0] for a_ in json.loads(answer["statement"])["adds"]}

        body = {"replaces": v1, "sentence": "Volunteers sign up by text message, not in an app.",
                "reason": "Nobody at the food bank is going to install an app.",
                "goes": [ids["Calendar view"]], "add": ["Texts"], "product": PRODUCT,
                "part_notes": [["Texts", NOTES["texts"]], [ids["Dashboard"], NOTES["dashboard"]],
                               [ids["Reminders"], NOTES["reminders"]]],
                "drop_reasons": [[ids["Calendar view"], REASONS["calendarview"][0],
                                  REASONS["calendarview"][1]]]}
        status, answer = page.post("/api/drafts", body)
        assert status == 201, answer
        v2, text = answer["id"], answer["statement"]
        st = parse_statement(text)
        assert st.product == PRODUCT and len(st.part_notes) == 3 and len(st.drop_reasons) == 1
        assert st.part_notes and any(n.part == st.adds[0].id for n in st.part_notes)  # by title
        assert page.get(f"/api/drafts/{v2}")[1]["statement"] == text

        status, preview = page.post(f"/api/drafts/{v2}/preview")
        assert status == 200 and preview["ok"], preview
        assert a.confirm(v2)["statement"] == text  # the person is shown exactly these words
        a.signed(v2)
        wait_for(lambda: v2 in a.change_ids(), "the second change")
        got = {c["id"]: c for c in page.get("/api/changes")[1]["changes"]}[v2]
        assert got["product"] == PRODUCT
        assert {n["name"] for n in got["part_notes"]} == {"Texts", "Dashboard", "Reminders"}
        assert got["drop_reasons"][0]["name"] == "Calendar view"
        assert page.get(f"/api/changes/{v2}")[1]["product"] == PRODUCT
        wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 2,
                 "the cloud copy to hear the second change", timeout=25)

        # a bad field is refused with a plain line and saves nothing
        bad = dict(body, part_notes=[[ids["Calendar view"], "x"]])
        status, answer = page.post("/api/drafts", bad)
        assert status == 422 and "takes a reason" in answer["reason"], answer
        assert page.post("/api/drafts", dict(body, part_notes=[["x"]]))[0] == 400
        assert page.post("/api/drafts", dict(body, product=5))[0] == 400
    finally:
        page.stop()
    assert laptop.stop() == 0 and cloud.stop() == 0
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0
    gk = world.open(world.cloud)
    assert version_fields(gk, v2)["product"] == PRODUCT


# ---- part ids, a second --words, an older kinds file, one draft's fields ----------------------

BAD_PART = f"{cid('laptopdashboard')}|Not what Maya typed"


@pytest.mark.parametrize("make", [
    lambda: second_text(notes=[(BAD_PART, "Her description")]),
    lambda: second_text(drops=[(BAD_PART, "What Maya typed as the reason", "Her words")]),
    lambda: second_text(drops=[(cid("calendarview") + "|x", "A reason", "Her words")]),
    lambda: second_text(notes=[("", "x")]),
])
def test_a_part_id_that_is_not_an_item_id_is_refused_when_the_statement_is_built(make):
    raises(make, "is not a valid item id")


def test_the_cli_refuses_a_bar_in_a_part_id_and_stores_nothing(world, capsys):
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    gk.close()
    base = ["change-draft", str(world.laptop), "--person", MAYA, "--replaces", V1,
            "--sentence", "s", "--reason", "r", "--goes", cid("calendarview")]
    assert cli.main(base + ["--drop-reason", BAD_PART, "What Maya typed as the reason",
                            "--words", "Her words"]) == 1
    assert "not a valid item id" in capsys.readouterr().err
    assert cli.main(base + ["--part-note", BAD_PART, "Her description"]) == 1
    assert "not a valid item id" in capsys.readouterr().err
    assert not (Path(world.laptop) / "drafts").exists()


def test_the_page_server_refuses_a_bar_in_a_part_id(world):
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    gk.close()
    page = Page(world.laptop, free_port())
    try:
        body = {"replaces": V1, "sentence": "s", "reason": "r", "goes": [cid("calendarview")]}
        status, answer = page.post("/api/drafts", dict(
            body, drop_reasons=[[BAD_PART, "What Maya typed as the reason", "Her words"]]))
        assert status == 422 and "not a valid item id" in answer["reason"], answer
        status, answer = page.post("/api/drafts", dict(body, part_notes=[[BAD_PART, "x"]]))
        assert status == 422 and "not a valid item id" in answer["reason"], answer
        assert not (Path(world.laptop) / "drafts").exists()
    finally:
        page.stop()


@pytest.mark.parametrize("words", ["", "first"])
def test_a_second_words_for_one_drop_reason_is_refused_whatever_the_first_was(
        world, words):
    base = ["change-draft", str(world.laptop), "--person", MAYA, "--replaces", V1,
            "--sentence", "s", "--reason", "r", "--drop-reason", cid("calendarview"), "why"]
    with pytest.raises(SystemExit):
        cli.main(base + ["--words", words, "--words", "second"])
    assert not (Path(world.laptop) / "drafts").exists()


def test_each_drop_reason_takes_its_own_words_once(world, capsys):
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    gk.close()
    code = cli.main([
        "change-draft", str(world.laptop), "--person", MAYA, "--replaces", V1,
        "--sentence", "s", "--reason", "r", "--goes", cid("calendarview"),
        "--goes", cid("googlesignin"),
        "--drop-reason", cid("calendarview"), "one", "--words", "first words",
        "--drop-reason", cid("dragtoswap"), "two",
        "--drop-reason", cid("googlesignin"), "three", "--words", "third words"])
    assert code == 0, capsys.readouterr()
    (draft,) = (Path(world.laptop) / "drafts").glob("version-laptop-*.json")
    st = parse_statement(json.loads(draft.read_text())["statement"])
    assert {r.part: r.words for r in st.drop_reasons} == {
        cid("calendarview"): "first words", cid("dragtoswap"): "", cid("googlesignin"): "third words"}


@pytest.fixture(name="old_world")
def old_world_fixture(tmp_path, monkeypatch):
    """A laptop and a cloud copy made with the earlier team kinds file (no new Version fields)."""
    older = tmp_path / "older-kinds.toml"
    older.write_text((EXAMPLE / "kinds.toml").read_text().replace(
        'fields = ["sentence", "reason", "at", "product", "part_notes", "drop_reasons"]',
        'fields = ["sentence", "reason", "at"]'))
    assert older.read_text() != (EXAMPLE / "kinds.toml").read_text()
    monkeypatch.setattr(test_changes, "TEAM_FILE", older)
    w = World(tmp_path)
    gk = w.open(w.laptop)
    assert "product" not in gk.copy.kinds.fields["Version"]
    gk.close()
    yield w
    w.close_all()


LINE = "this copy's kinds have no product on a Version, so it takes no change that carries one"


def test_drafting_and_preview_check_the_copys_kinds_before_any_signing(old_world, capsys):
    world = old_world
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    with pytest.raises(ChangeError) as e:
        gk.preview_change(second_text())
    assert LINE in str(e.value)
    assert gk.preview_change(second_text(product=None, notes=[], drops=[]))
    gk.close()
    base = ["change-draft", str(world.laptop), "--person", MAYA, "--replaces", V1,
            "--sentence", "s", "--reason", "r", "--goes", cid("calendarview")]
    assert cli.main(base + ["--product", PRODUCT]) == 1
    assert LINE in capsys.readouterr().err
    assert cli.main(base + ["--part-note", cid("reminders"), "x"]) == 1
    assert "no part_notes on a Version" in capsys.readouterr().err
    assert not (Path(world.laptop) / "drafts").exists()
    assert cli.main(base) == 0  # a draft without the fields still works there
    assert len(list((Path(world.laptop) / "drafts").glob("version-laptop-*.json"))) == 1
    page = Page(world.laptop, free_port())
    try:
        body = {"replaces": V1, "sentence": "s", "reason": "r", "goes": [cid("calendarview")]}
        status, answer = page.post("/api/drafts", dict(body, product=PRODUCT))
        assert status == 422 and LINE in answer["reason"], answer
        status, answer = page.post("/api/drafts", dict(body, drop_reasons=[[cid("calendarview"), "y"]]))
        assert status == 422 and "no drop_reasons on a Version" in answer["reason"], answer
        assert len(list((Path(world.laptop) / "drafts").glob("version-laptop-*.json"))) == 1
        assert page.post("/api/drafts", body)[0] == 201
    finally:
        page.stop()


def test_one_draft_carries_the_three_fields_in_the_shape_pagedata_uses(world):
    gk = world.open(world.laptop)
    assert world.submit(gk, first_text()).outcome == "accepted"
    gk.close()
    page = Page(world.laptop, free_port())
    try:
        status, made = page.post("/api/drafts", {
            "replaces": V1, "sentence": "Volunteers sign up by text message.", "reason": "r",
            "goes": [cid("calendarview")], "add": ["Texts"], "product": PRODUCT,
            "part_notes": [["Texts", NOTES["texts"]], [cid("reminders"), NOTES["reminders"]]],
            "drop_reasons": [[cid("calendarview"), "No calendar", "the team's words"]]})
        assert status == 201, made
        status, one = page.get(f"/api/drafts/{made['id']}")
        assert status == 200
        assert one["product"] == PRODUCT
        texts_id = parse_statement(made["statement"]).adds[0].id
        assert sorted(one["part_notes"], key=lambda n: n["part"]) == sorted([
            {"part": texts_id, "name": "Texts", "text": NOTES["texts"]},
            {"part": cid("reminders"), "name": "Reminders", "text": NOTES["reminders"]}],
            key=lambda n: n["part"])
        assert one["drop_reasons"] == [{"part": cid("calendarview"), "name": "Calendar view",
                                        "reason": "No calendar", "words": "the team's words"}]
        status, bare = page.post("/api/drafts", {"replaces": V1, "sentence": "s", "reason": "r"})
        assert page.get(f"/api/drafts/{bare['id']}")[1]["product"] is None
        assert page.get(f"/api/drafts/{bare['id']}")[1]["part_notes"] == []
        assert page.get(f"/api/drafts/{bare['id']}")[1]["drop_reasons"] == []
    finally:
        page.stop()
