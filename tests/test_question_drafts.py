"""Drafting a question and a pick (docs/app-writes.md `POST /api/questions/drafts`, `python -m gatekeeper.questions
ask|offer|pick`): each draft through the command and through a real page server and a real `up`, its shape, every
refusal, the switch off, and then a draft confirmed with a software passkey through `/api/drafts/<id>/challenge` and
`/sign` and read back through `GET /api/questions`.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real
passkey protects anyone."""

import json

import pytest

import test_always_on
import test_changes
from gatekeeper import changes, hooks, keys, questions, research
from gatekeeper.copy import Copy, install_slip
from test_always_on import ups, wait_for  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page
from test_changes import L, MAYA, World
from test_question_reads import asked, clock, other_idea, picked, port_from_8860, put, world as cli_world  # noqa: F401  (fixtures)
from test_question_statements import IDEA, O1, O2, Q1, Q2, SIGNIN, TEXTS, TOP, V2, V3, asking
from test_research_notes import NOTE1, helper_slip_text

OFF = "questions are switched off on this laptop: switches.json"
NOTE = "researchnote-laptop-n1"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setitem(test_always_on.ENV, "HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")


@pytest.fixture
def world(tmp_path, monkeypatch, home):
    port = port_from_8860()
    monkeypatch.setattr(test_changes, "ORIGIN", f"http://localhost:{port}")
    w = World(tmp_path)
    w.port = port
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES + research.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


@pytest.fixture
def app(world, ups):  # noqa: F811
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = Page(world.laptop, world.port)
    try:
        yield App(world, up, page)
    finally:
        page.stop()


def post(app, body):
    return app.page.post("/api/questions/drafts", body)


def questions_of(app):
    status, answer = app.page.get("/api/questions")
    assert status == 200, answer
    return answer["questions"]


def drafts(app):
    folder = app.world.laptop / "drafts"
    return sorted(p.name for p in folder.glob("*.json")) if folder.is_dir() else []


def first_version(app):
    version, choices = app.first_signed()
    return version, choices


def ask_one(app, title="Which sign-up flow?", options=("Text message sign-up", "Email link sign-up"), **extra):
    status, answer = post(app, {"ask": {"title": title, "options": list(options), **extra.pop("ask", {})},
                                "reason": "we cannot decide", **extra})
    assert status == 201, answer
    return answer


def add_note(app):
    out = app.up.submit({"action": "add_item", "kind": "ResearchNote", "item_id": NOTE,
                         "fields": {"title": "Volunteer interview", "summary": "never reads email on her phone",
                                    "address": "https://example.org/talk", "sha256": "", "read": "2026-12-06"}})
    assert out["ok"] and out["outcome"]["outcome"] == "accepted", out


def settled_ask(app):
    """The first version, a note, and the question asked and confirmed; returns (question, options, parts)."""
    version, parts = first_version(app)
    add_note(app)
    answer = ask_one(app)
    app.signed(answer["id"])
    wait_for(lambda: questions_of(app), "the question to show on /api/questions")
    q = questions_of(app)[0]
    return q, q["options"], parts


# ---- an ask -------------------------------------------------------------------------------------

def test_an_ask_is_drafted_with_every_part_kept_confirmed_and_read_back(app):
    v1, parts = first_version(app)
    answer = ask_one(app, ask={"under": parts[1]})
    assert set(answer) == {"ok", "id", "statement"}
    d = json.loads(answer["statement"])
    assert d["replaces"] == v1 and sorted(d["stays"]) == sorted(parts) and d.get("goes", []) == []
    assert d["sentence"] == "Open question: Which sign-up flow?" and d["reason"] == "we cannot decide"
    (ask,) = d["asks"]
    qid, part, title = ask.split("|", 2)
    assert qid.startswith("question-laptop-") and part == parts[1] and title == "Which sign-up flow?"
    assert sorted(o.split("|", 2)[2] for o in d["options"]) == ["Email link sign-up", "Text message sign-up"]
    assert all(o.split("|")[1] == qid for o in d["options"]) and "picks" not in d
    path = app.world.laptop / "drafts" / f"{answer['id']}.json"
    assert json.loads(path.read_text()) == {"statement": answer["statement"]}
    app.signed(answer["id"])
    q, = wait_for(lambda: questions_of(app), "the question")
    assert q["id"] == qid and q["state"] == "open" and q["under"]["id"] == parts[1] and q["asked_by"] == "maya"
    assert [o["title"] for o in q["options"]] == ["Text message sign-up", "Email link sign-up"] or \
        sorted(o["title"] for o in q["options"]) == ["Email link sign-up", "Text message sign-up"]
    assert q["asked_in"] == answer["id"]


def test_a_question_about_the_whole_product_and_a_custom_sentence(app):
    first_version(app)
    answer = ask_one(app, sentence="Which colour?", options=("Blue", "Green", "Red"))
    d = json.loads(answer["statement"])
    assert d["sentence"] == "Which colour?" and d["asks"][0].split("|")[1] == "" and len(d["options"]) == 3


# ---- an offer -----------------------------------------------------------------------------------

def test_an_offer_adds_options_to_an_open_question(app):
    q, options, parts = settled_ask(app)
    status, answer = post(app, {"offer": {"question": q["id"], "options": ["Phone call sign-up"]},
                                "reason": "volunteers also call us"})
    assert status == 201, answer
    d = json.loads(answer["statement"])
    assert d["sentence"] == "More options for: Which sign-up flow?" and "asks" not in d
    assert [o.split("|")[1] for o in d["options"]] == [q["id"]] and d["options"][0].endswith("|Phone call sign-up")
    assert sorted(d["stays"]) == sorted(parts)
    app.signed(answer["id"])
    wait_for(lambda: len(questions_of(app)[0]["options"]) == 3, "the third option")
    assert "Phone call sign-up" in [o["title"] for o in questions_of(app)[0]["options"]]


# ---- a pick -------------------------------------------------------------------------------------

def test_a_pick_on_evidence_joins_the_plan_and_settles_the_question(app):
    q, options, parts = settled_ask(app)
    text = next(o for o in options if o["title"] == "Text message sign-up")
    status, answer = post(app, {"pick": {"question": q["id"], "option": text["id"], "rested_on": [NOTE]},
                                "reason": "volunteers never read email on a phone"})
    assert status == 201, answer
    d = json.loads(answer["statement"])
    assert d["sentence"] == "Text message sign-up: picked for Which sign-up flow?"
    qid, oid, part, rested = d["picks"][0].split("|")
    assert (qid, oid, rested) == (q["id"], text["id"], "evidence") and d["rested_on"] == [f"{q['id']}|{NOTE}"]
    assert d["adds"] == [f"{part}|{answer['id']}|Text message sign-up"] or any(
        a.startswith(f"{part}|") and a.endswith("|Text message sign-up") for a in d["adds"])
    app.signed(answer["id"])
    done = wait_for(lambda: questions_of(app)[0]["pick"], "the pick")
    assert done["option"] == text["id"] and done["rested"] == "evidence" and done["rested_on"][0]["note"] == NOTE
    assert done["became"] == {"id": part, "title": "Text message sign-up"} and done["by"] == "maya"
    after = questions_of(app)[0]
    assert after["state"] == "picked" and sorted(o["state"] for o in after["options"]) == ["picked", "set aside"]
    mine = next(c for c in app.page.get("/api/changes")[1]["changes"] if c["id"] == answer["id"])
    assert mine["current"]
    assert app.page.get(f"/api/graph?version={answer['id']}")[1]["parts"][part] == "new"   # the pick's part is in the plan


def test_a_best_call_pick_takes_its_own_title_parent_and_sentence(app):
    q, options, parts = settled_ask(app)
    email = next(o for o in options if o["title"] == "Email link sign-up")
    status, answer = post(app, {"pick": {"question": q["id"], "option": email["id"], "best_call": True, "as": "Email links",
                                         "under": parts[0]},
                                "sentence": "Email it is.", "reason": "Our best call: nothing clear came back"})
    assert status == 201, answer
    d = json.loads(answer["statement"])
    assert d["sentence"] == "Email it is." and d["picks"][0].endswith("|best call") and "rested_on" not in d
    (add,) = d["adds"]
    assert add.endswith("|Email links") and add.split("|")[1] == parts[0]
    app.signed(answer["id"])
    assert wait_for(lambda: questions_of(app)[0]["pick"], "the pick")["rested"] == "best call"


def test_a_pick_goes_under_the_questions_part_when_that_part_is_still_there(app):
    version, parts = first_version(app)
    add_note(app)
    answer = ask_one(app, ask={"under": parts[1]})
    app.signed(answer["id"])
    q = wait_for(lambda: questions_of(app), "the question")[0]
    status, picked_ = post(app, {"pick": {"question": q["id"], "option": q["options"][0]["id"], "best_call": True},
                                 "reason": "our call"})
    assert status == 201, picked_
    add, = json.loads(picked_["statement"])["adds"]
    assert add.split("|")[1] == parts[1] and add.split("|")[2] == q["options"][0]["title"]


# ---- the refusals -------------------------------------------------------------------------------

def refused(app, body, line, status=422):
    before = drafts(app)
    got, answer = post(app, body)
    assert got == status and answer["ok"] is False, (got, answer)
    assert line in answer["reason"], answer
    assert "\n" not in answer["reason"] and "sign" not in answer["reason"].lower().replace("sign-up", "")
    assert drafts(app) == before


def test_every_drafting_refusal_answers_422_with_a_plain_line_and_saves_nothing(app):
    refused(app, {"ask": {"title": "Which?", "options": ["a", "b"]}, "reason": "r"}, "no plan yet")
    q, options, parts = settled_ask(app)
    o1, o2 = options[0]["id"], options[1]["id"]
    r = "because"
    refused(app, {"ask": {"title": "Which?", "options": ["only one"]}, "reason": r}, "2 to 12 options")
    refused(app, {"ask": {"title": "Which?", "options": [f"o{n}" for n in range(13)]}, "reason": r}, "2 to 12 options")
    refused(app, {"ask": {"title": "  ", "options": ["a", "b"]}, "reason": r}, "give the question a title")
    refused(app, {"ask": {"title": "Which?", "options": ["a", "b"]}}, "give the reason")
    refused(app, {"ask": {"title": "Which?", "options": ["a", "b"], "under": "choice-laptop-nowhere"}, "reason": r},
            "no part choice-laptop-nowhere")
    refused(app, {"offer": {"question": "question-laptop-none", "options": ["x"]}, "reason": r}, "no question")
    refused(app, {"offer": {"question": q["id"], "options": []}, "reason": r}, "at least one option")
    refused(app, {"pick": {"question": q["id"], "option": "option-laptop-none", "best_call": True}, "reason": r},
            "is not an option of the question")
    refused(app, {"pick": {"question": q["id"], "option": o1}, "reason": r}, "not both and not neither")
    refused(app, {"pick": {"question": q["id"], "option": o1, "best_call": True, "rested_on": [NOTE]}, "reason": r},
            "not both and not neither")
    refused(app, {"pick": {"question": q["id"], "option": o1, "rested_on": ["researchnote-laptop-none"]}, "reason": r},
            "is not a research note")
    refused(app, {"pick": {"question": q["id"], "option": o1, "best_call": True}}, "give the reason")
    # a pick, then no option for a settled question and no second pick
    status, answer = post(app, {"pick": {"question": q["id"], "option": o1, "best_call": True}, "reason": r})
    assert status == 201
    app.signed(answer["id"])
    wait_for(lambda: questions_of(app)[0]["pick"], "the pick")
    refused(app, {"offer": {"question": q["id"], "options": ["more"]}, "reason": r}, "was picked already")
    refused(app, {"pick": {"question": q["id"], "option": o2, "best_call": True}, "reason": r}, "was picked already")


def test_a_forked_idea_refuses_a_question(app):
    version, parts = first_version(app)
    for sentence in ("one way", "another way"):   # two changes replacing the same version: two current versions
        status, answer = app.page.post("/api/drafts", {"replaces": version, "sentence": sentence, "reason": "r"})
        assert status == 201, answer
        app.signed(answer["id"])
    wait_for(lambda: app.page.get("/api/changes")[1]["forked_ideas"], "the fork to show")
    refused(app, {"ask": {"title": "Which?", "options": ["a", "b"]}, "reason": "r"}, "a fork")


def test_the_body_must_be_one_known_shape(app):
    first_version(app)
    for body, line in (({"reason": "r"}, "exactly one of ask, offer and pick"),
                       ({"ask": {"title": "t", "options": ["a", "b"]}, "offer": {"question": "q", "options": ["x"]},
                         "reason": "r"}, "exactly one"),
                       ({"ask": {"title": "t", "options": ["a", "b"]}, "reason": "r", "extra": 1}, "unknown field 'extra'"),
                       ({"ask": {"title": "t", "options": ["a", "b"], "colour": "red"}, "reason": "r"}, "unknown field 'colour' in ask"),
                       ({"ask": "text", "reason": "r"}, "ask must be an object"),
                       ({"ask": {"title": 5, "options": ["a", "b"]}, "reason": "r"}, "must be text"),
                       ({"ask": {"title": "t", "options": "ab"}, "reason": "r"}, "must be a list of text"),
                       ({"pick": {"question": "q", "option": "o", "best_call": "yes"}, "reason": "r"}, "true or false")):
        refused(app, body, line)


def test_switched_off_answers_409_and_writes_no_draft(world, ups, monkeypatch):  # noqa: F811
    monkeypatch.delitem(test_always_on.ENV, "RELATE_SWITCHES_ON")
    up = ups(world.laptop, world.shared, L, every="30").ready()
    page = Page(world.laptop, world.port)
    try:
        a = App(world, up, page)
        a.first_signed()
        before = drafts(a)
        for body in ({"ask": {"title": "Which?", "options": ["a", "b"]}, "reason": "r"},
                     {"offer": {"question": Q1, "options": ["x"]}, "reason": "r"},
                     {"pick": {"question": Q1, "option": O1, "best_call": True}, "reason": "r"}):
            status, answer = post(a, body)
            assert (status, answer) == (409, {"ok": False, "reason": OFF}), body
        assert drafts(a) == before
    finally:
        page.stop()


# ---- the commands -------------------------------------------------------------------------------

@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")


def saved(world):
    return sorted((world.laptop / "drafts").glob("*.json"))


def test_the_commands_write_the_same_drafts_and_print_the_exact_text(cli_world, clock, on, capsys):
    world = cli_world
    gk = world.open(world.laptop)
    from test_changes import first
    assert world.submit(gk, first()).outcome == "accepted"
    world.close_all()
    assert questions.main(["ask", str(world.laptop), "--person", "maya", "--title", "Which sign-up flow?",
                           "--option", "Text message sign-up", "--option", "Email link sign-up",
                           "--under", "choice-laptop-signin", "--reason", "we cannot decide"]) == 0
    out = capsys.readouterr().out.splitlines()
    (path,) = saved(world)
    assert out[0] == f"draft written to {path} (a person confirms it in the app; nothing is confirmed here)"
    text = json.loads(path.read_text())["statement"]
    assert out[1] == "the exact text a person confirms:" and out[2] == text
    st = changes.parse_statement(text)
    assert st.asks[0].title == "Which sign-up flow?" and st.asks[0].part == "choice-laptop-signin" and len(st.options) == 2
    assert st.replaces == "version-laptop-v1" and len(st.stays) == 3 and "sign" not in out[0].lower().replace("sign-up", "")


def test_the_pick_and_offer_commands(cli_world, clock, on, capsys):
    world = cli_world
    gk = asked(world, clock)
    world.close_all()
    assert questions.main(["offer", str(world.laptop), "--person", "maya", "--question", Q1, "--option", "Phone call sign-up",
                           "--reason", "volunteers call us"]) == 0
    (path,) = saved(world)
    assert changes.parse_statement(json.loads(path.read_text())["statement"]).options[0].title == "Phone call sign-up"
    capsys.readouterr()
    assert questions.main(["pick", str(world.laptop), "--person", "maya", "--question", Q1, "--option", O1,
                           "--rested-on", NOTE1, "--as", "Texts", "--reason", "the interview"]) == 0
    st = next(s for s in (changes.parse_statement(json.loads(p.read_text())["statement"]) for p in saved(world)) if s.picks)
    assert st.picks[0].option == O1 and st.picks[0].rested == "evidence" and st.rested_on[0].note == NOTE1
    assert st.adds[0].title == "Texts" and st.adds[0].parent == st.adds[0].parent and st.sentence == "Text message sign-up: picked for Which sign-up flow?"
    assert questions.main(["pick", str(world.laptop), "--person", "maya", "--question", Q1, "--option", O1,
                           "--best-call", "--reason", "our call"]) == 0


def test_the_commands_refuse_in_one_error_line_and_write_nothing(cli_world, clock, on, capsys, monkeypatch):
    world = cli_world
    gk = picked(world, clock)
    world.close_all()
    base = [str(world.laptop), "--person", "maya"]

    def refuse(sub, *args, line):
        assert questions.main([sub, *args]) == 1
        err = capsys.readouterr().err
        assert err.startswith("error: ") and err.count("\n") == 1 and line in err, (args, err)
        assert not (world.laptop / "drafts").exists() or saved(world) == []

    refuse("offer", *base, "--question", Q1, "--option", "x", "--reason", "r", line="was picked already")
    refuse("pick", *base, "--question", Q1, "--option", O2, "--best-call", "--reason", "r", line="was picked already")
    refuse("ask", *base, "--title", "t", "--option", "only", "--reason", "r", line="2 to 12 options")
    refuse("ask", *base, "--title", "t", "--option", "a", "--option", "b", line="--reason")
    refuse("ask", str(world.laptop), "--title", "t", "--option", "a", "--option", "b", "--reason", "r", line="--person")
    refuse("ask", *base[:1], "--person", "Bad Name", "--title", "t", "--option", "a", "--option", "b", "--reason", "r",
           line="bad person name")
    refuse("pick", *base, "--question", Q1, "--option", O2, "--reason", "r", line="not both and not neither")
    refuse("ask", "/nonexistent-copy", "--person", "maya", "--title", "t", "--option", "a", "--option", "b",
           "--reason", "r", line="")
    monkeypatch.delenv("RELATE_SWITCHES_ON")
    refuse("ask", *base, "--title", "t", "--option", "a", "--option", "b", "--reason", "r", line=OFF)
    refuse("offer", *base, "--question", Q1, "--option", "x", "--reason", "r", line=OFF)
    refuse("pick", *base, "--question", Q1, "--option", O2, "--best-call", "--reason", "r", line=OFF)


def pick_draft(world, capsys, *extra):
    assert questions.main(["pick", str(world.laptop), "--person", "maya", "--question", Q1, "--option", O1,
                           "--best-call", "--reason", "our call", *extra]) == 0
    capsys.readouterr()
    return changes.parse_statement(json.loads(saved(world)[-1].read_text())["statement"])


def test_a_pick_goes_under_the_version_when_the_questions_part_is_gone(cli_world, clock, on, capsys):
    world = cli_world
    gk = asked(world, clock)
    from gatekeeper.changes import build_statement
    from test_changes import MAYA
    gone = build_statement(MAYA, "laptop", V3, IDEA, "Sign-in is dropped", "not needed", V2, ("choice-laptop-calendar", "choice-laptop-matching"),
                           (SIGNIN,), (), part_notes=(), drop_reasons=())
    assert world.submit(gk, gone).outcome == "accepted"
    world.close_all()
    st = pick_draft(world, capsys)
    assert st.adds[0].parent == st.version
    # (nested question parts: the check refuses a nested parent for a pick; see the report)



def test_an_idea_and_a_question_of_another_idea_are_refused_with_one_line_and_nothing_is_written(
        cli_world, clock, on, capsys):
    world = cli_world
    gk = asked(world, clock)
    other_idea(world, gk, clock, "2026-12-06T10:45:00Z")
    world.close_all()
    base = [str(world.laptop), "--person", "maya", "--reason", "r"]
    for sub, args in (("offer", ["--question", Q2, "--option", "x"]),
                      ("pick", ["--question", Q2, "--option", "option-laptop-o3", "--best-call"])):
        assert questions.main([sub, *base, *args, "--idea", IDEA]) == 1
        err = capsys.readouterr().err
        assert err.startswith("error: ") and err.count("\n") == 1 and "belongs to the idea idea-laptop-i2" in err, err
        assert not (world.laptop / "drafts").exists() or saved(world) == []
    # the same questions with no idea, or with their own idea, are drafted
    assert questions.main(["offer", *base, "--question", Q2, "--option", "x", "--idea", "idea-laptop-i2"]) == 0
    assert questions.main(["offer", *base, "--question", Q2, "--option", "y"]) == 0
    capsys.readouterr()
    assert len(saved(world)) == 2


def test_a_copy_with_two_ideas_asks_with_the_idea_it_is_given(cli_world, clock, on, capsys):
    world = cli_world
    gk = asked(world, clock)
    other_idea(world, gk, clock, "2026-12-06T10:45:00Z")
    world.close_all()
    args = ["ask", str(world.laptop), "--person", "maya", "--title", "t", "--option", "a", "--option", "b", "--reason", "r"]
    assert questions.main(args) == 1
    assert "more than one idea" in capsys.readouterr().err
    assert questions.main([*args, "--idea", IDEA]) == 0
    assert changes.parse_statement(json.loads(saved(world)[-1].read_text())["statement"]).idea == IDEA


def nested_part(app):
    """The first version, then a change that nests a part under its first part; returns that nested part's id."""
    version, parts = first_version(app)
    status, answer = app.page.post("/api/drafts", {"replaces": version, "sentence": "A detail", "reason": "r",
                                                   "add_under": [[parts[0], "Detail"]]})
    assert status == 201, answer
    app.signed(answer["id"])
    wait_for(lambda: answer["id"] in app.change_ids(), "the nesting change")
    return [a.split("|")[0] for a in json.loads(answer["statement"])["adds"]][0]


def test_a_question_under_a_nested_part_picks_to_the_top_of_the_plan_and_refuses_the_nested_part_as_under(app):
    nested = nested_part(app)
    add_note(app)
    asked_ = ask_one(app, ask={"under": nested})
    app.signed(asked_["id"])
    q = wait_for(lambda: questions_of(app), "the question")[0]
    assert q["under"]["id"] == nested
    pick = {"question": q["id"], "option": q["options"][0]["id"], "best_call": True}
    status, answer = post(app, {"pick": pick, "reason": "our call"})
    assert status == 201, answer
    add, = json.loads(answer["statement"])["adds"]
    assert add.split("|")[1] == answer["id"]          # the new version itself: the top of the plan
    refused(app, {"pick": dict(pick, under=nested), "reason": "our call"}, "is not the new version, a part that is kept")


def test_a_copy_with_no_current_version_refuses_in_the_command(cli_world, clock, on, capsys):
    world = cli_world
    world.open(world.laptop)
    world.close_all()   # the graph exists, with no change in it
    assert questions.main(["ask", str(world.laptop), "--person", "maya", "--title", "t", "--option", "a", "--option", "b",
                           "--reason", "r"]) == 1
    assert "no plan yet" in capsys.readouterr().err
