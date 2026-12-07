"""The questions read (docs/page-data.md `GET /api/questions`, `python -m gatekeeper.questions show`) on real copies built
through the gatekeeper: an open question, options with notes of each stance and a replaced note, helpers' work on an
option, a pick with evidence, a best call, two picks, the idea filter, the order, the queries, the command's lines and
exit codes, and the route over a real page server.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real
passkey protects anyone."""

import json
import shlex
import sys
import socket
from pathlib import Path

import pytest

import test_always_on
import test_demo_state as dstate
from gatekeeper import hooks, keys, questions, questionstate, research
from gatekeeper import gatekeeper as gkmod
from gatekeeper.changes import build_statement
from gatekeeper.copy import Copy, install_slip
from test_app_writes import Page
from test_changes import C, L, MAYA, World, first
from test_question_statements import IDEA, O1, O2, O3, Q1, Q2, SIGNIN, TEXTS, TOP, V2, V3, asking, picking
from test_research_notes import NOTE1, add_note, helper_slip_text

def port_from_8860() -> int:
    for port in range(8860, 8900):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as the page server's HTTPServer binds, so a port a stopped server left in TIME_WAIT counts as free
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free port from 8860 to 8899")


NOTE2, NOTE3, NOTE4 = "researchnote-laptop-n2", "researchnote-laptop-n3", "researchnote-laptop-n4"
A1, A2 = "agent-laptop-a1", "agent-laptop-a2"
NEW_LINES = ("link Work SERVES Option", "link ResearchNote SUPPORTS Option", "link ResearchNote CONTRADICTS Option",
             "link ResearchNote CONCERNS Option")
T = {"first": "2026-12-06T10:00:00Z", "note": "2026-12-06T10:05:00Z", "ask": "2026-12-06T10:30:00Z",
     "work": "2026-12-06T10:40:00Z", "late note": "2026-12-06T10:50:00Z", "pick": "2026-12-06T11:02:00Z",
     "heard": "2026-12-06T11:03:00Z", "second pick": "2026-12-06T11:30:00Z"}


@pytest.fixture
def clock(monkeypatch):
    c = dstate.Clock()
    c.t = T["first"]
    monkeypatch.setattr(gkmod, "_now", c)
    return c


@pytest.fixture
def world(tmp_path, clock):
    """A laptop and a cloud copy whose helpers may record hooks' lines, research notes and work and notes on options."""
    w = World(tmp_path)
    lines = tuple(dict.fromkeys(hooks.SLIP_LINES + research.SLIP_LINES + NEW_LINES))
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], lines)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def put(gk, **request):
    return dstate.put(gk, L, **request)


def note(gk, note_id, option, stance, agent=A1, **fields):
    add_note(gk, L, note_id, **fields)
    put(gk, action="add_link", link="NOTED", from_id=agent, to_id=note_id)
    put(gk, action="add_link", link=stance, from_id=note_id, to_id=option)


def work(gk, n, option, agent, title, path=None):
    w = f"work-laptop-w{n}"
    put(gk, action="add_item", kind="Work", item_id=w, fields={"title": title})
    put(gk, action="add_link", link="TOOK", from_id=agent, to_id=w)
    put(gk, action="add_link", link="SERVES", from_id=w, to_id=option)
    if path:
        dstate.touch(gk, w, path)
    return w


def heard(gk, agent, version, n):
    put(gk, action="add_item", kind="Heard", item_id=f"heard-laptop-h{n}", fields={})
    put(gk, action="add_link", link="HEARD", from_id=agent, to_id=f"heard-laptop-h{n}")
    put(gk, action="add_link", link="OF", from_id=f"heard-laptop-h{n}", to_id=version)


def asked(world, clock):
    """The laptop with the first version at 10:00, two helpers, a note at 10:05 and the question asked at 10:30."""
    gk = world.open(world.laptop)
    assert world.submit(gk, first()).outcome == "accepted"
    put(gk, action="add_item", kind="Agent", item_id=A1, fields={"name": "Priya", "tool": "claude-code"})
    put(gk, action="add_item", kind="Agent", item_id=A2, fields={"name": "Theo", "tool": "codex"})
    clock.t = T["note"]
    add_note(gk, L, NOTE1)
    clock.t = T["ask"]
    out = world.submit(gk, asking())
    assert out.outcome == "accepted", out
    return gk


def read(gk, **kw):
    return gk._call(lambda: questionstate.read(gk._store._conn, **kw))


# ---- an open question ---------------------------------------------------------------------------

def test_an_open_question_reads_with_its_title_part_options_and_no_pick(world, clock):
    gk = asked(world, clock)
    answer = read(gk)
    assert answer["open"] == 1 and answer["settled"] == 0
    q, = answer["questions"]
    assert (q["id"], q["title"], q["at"], q["asked_by"], q["asked_in"]) == (Q1, "Which sign-up flow?", T["ask"], "maya", V2)
    assert q["under"] == {"id": SIGNIN, "title": "Google sign-in"} and q["idea"] == IDEA
    assert q["state"] == "open" and q["pick"] is None and q["picks"] == 0
    assert [(o["id"], o["title"], o["state"], o["offered_in"]) for o in q["options"]] == [
        (O1, "Text message sign-up", "open", V2), (O2, "Email link sign-up", "open", V2)]
    assert all(o["evidence"] == [] and o["work"] == [] for o in q["options"])


def test_a_question_about_the_whole_product_has_no_part(world, clock):
    gk = world.open(world.laptop)
    assert world.submit(gk, first()).outcome == "accepted"
    assert world.submit(gk, asking(asks=[(Q1, "", "Which sign-up flow?")])).outcome == "accepted"
    assert read(gk)["questions"][0]["under"] is None


def test_notes_of_each_stance_are_listed_newest_first_and_a_replaced_note_is_left_out(world, clock):
    gk = asked(world, clock)
    put(gk, action="add_link", link="SUPPORTS", from_id=NOTE1, to_id=O1)
    note(gk, NOTE2, O1, "CONTRADICTS", agent=A2, title="Volunteers like email", summary="two of five said so")
    note(gk, NOTE3, O2, "CONCERNS", title="Old inbox note")
    clock.t = T["late note"]
    note(gk, NOTE4, O2, "CONCERNS", title="Newer inbox note")
    put(gk, action="add_link", link="REPLACES", from_id=NOTE4, to_id=NOTE3)
    q = read(gk)["questions"][0]
    first_, second = q["options"]
    assert [(n["note"], n["stance"], n["added_by"]) for n in first_["evidence"]] == [
        (NOTE2, "contradicts", "Theo"), (NOTE1, "supports", None)]
    n2 = first_["evidence"][0]
    assert n2["title"] == "Volunteers like email" and n2["summary"] == "two of five said so" and n2["about_people"] is False
    assert [(n["note"], n["stance"]) for n in second["evidence"]] == [(NOTE4, "is about")]   # NOTE3 is replaced by NOTE4


def test_helpers_work_on_an_option_shows_the_helper_the_files_and_the_laptop(world, clock):
    gk = asked(world, clock)
    clock.t = T["work"]
    work(gk, 1, O1, A1, "Build text sign-up", "a.py")
    dstate.touch(gk, "work-laptop-w1", "b.py")
    work(gk, 2, O2, A2, "Build email sign-up")
    q = read(gk, laptops={A1: "laptop"})["questions"][0]
    w1, = q["options"][0]["work"]
    assert w1 == {"work": "work-laptop-w1", "title": "Build text sign-up", "agent": A1, "agent_name": "Priya",
                  "program": "claude-code", "laptop": "laptop", "files": 2, "heard_pick": None, "heard_at": None}
    w2, = q["options"][1]["work"]
    assert (w2["agent_name"], w2["program"], w2["files"], w2["laptop"]) == ("Theo", "codex", 0, None)


# ---- a pick -------------------------------------------------------------------------------------

def picked(world, clock, picks=((Q1, O1, TEXTS, "evidence"),), rested_on=((Q1, NOTE1),)):
    gk = asked(world, clock)
    put(gk, action="add_link", link="SUPPORTS", from_id=NOTE1, to_id=O1)
    clock.t = T["work"]
    work(gk, 1, O1, A1, "Build text sign-up")
    work(gk, 2, O2, A2, "Build email sign-up")
    clock.t = T["pick"]
    out = world.submit(gk, picking(picks=picks, rested_on=rested_on))
    assert out.outcome == "accepted", out
    clock.t = T["heard"]
    heard(gk, A1, V3, 1)
    return gk


def test_a_pick_with_evidence_settles_the_question_and_sets_the_other_option_aside(world, clock):
    gk = picked(world, clock)
    answer = read(gk)
    assert answer["open"] == 0 and answer["settled"] == 1
    q = answer["questions"][0]
    pid = questions.pick_item_id("laptop", V3, Q1)
    assert q["state"] == "picked" and q["picks"] == 1
    assert q["pick"] == {"id": pid, "option": O1, "option_title": "Text message sign-up",
                         "became": {"id": TEXTS, "title": "Text message sign-up"}, "rested": "evidence",
                         "rested_on": [{"note": NOTE1, "title": "One thing working perfectly"}], "by": "maya",
                         "at": T["pick"], "version": V3}
    assert [(o["id"], o["state"]) for o in q["options"]] == [(O1, "picked"), (O2, "set aside")]
    # who heard the pick: Priya did, Theo did not
    assert q["options"][0]["work"][0]["heard_pick"] is True and q["options"][0]["work"][0]["heard_at"] == T["heard"]
    assert q["options"][1]["work"][0]["heard_pick"] is False and q["options"][1]["work"][0]["heard_at"] is None


def test_a_best_call_pick_rests_on_no_notes(world, clock):
    gk = picked(world, clock, picks=((Q1, O2, TEXTS, "best call"),), rested_on=())
    p = read(gk)["questions"][0]["pick"]
    assert p["rested"] == "best call" and p["rested_on"] == [] and p["option"] == O2


def test_two_picks_for_one_question_show_the_newest_and_count_both(world, clock):
    gk = picked(world, clock)
    clock.t = T["second pick"]
    again = build_statement(MAYA, "laptop", "version-laptop-v4", IDEA, "Email link sign-up: picked", "second thoughts", V3,
                            (*TOP, TEXTS), (), [("choice-laptop-email", "version-laptop-v4", "Email link sign-up")],
                            picks=((Q1, O2, "choice-laptop-email", "best call"),))
    assert world.submit(gk, again).outcome == "accepted"
    q = read(gk)["questions"][0]
    assert q["picks"] == 2 and q["pick"]["option"] == O2 and q["pick"]["version"] == "version-laptop-v4"
    assert [(o["id"], o["state"]) for o in q["options"]] == [(O1, "set aside"), (O2, "picked")]


def test_every_pick_is_listed_newest_first_with_the_newest_as_the_pick(world, clock):
    gk = picked(world, clock)
    clock.t = T["second pick"]
    again = build_statement(MAYA, "laptop", "version-laptop-v4", IDEA, "Email link sign-up: picked", "second thoughts", V3,
                            (*TOP, TEXTS), (), [("choice-laptop-email", "version-laptop-v4", "Email link sign-up")],
                            picks=((Q1, O2, "choice-laptop-email", "best call"),))
    assert world.submit(gk, again).outcome == "accepted"
    q = read(gk)["questions"][0]
    assert [(p["option"], p["version"], p["rested"], p["at"]) for p in q["all_picks"]] == [
        (O2, "version-laptop-v4", "best call", T["second pick"]), (O1, V3, "evidence", T["pick"])]
    assert q["all_picks"][0] == q["pick"] and q["all_picks"][1]["rested_on"] == [
        {"note": NOTE1, "title": "One thing working perfectly"}]
    assert read(gk, idea=IDEA)["questions"][0]["all_picks"] == q["all_picks"]


def test_an_open_question_has_no_picks_listed(world, clock):
    gk = asked(world, clock)
    assert read(gk)["questions"][0]["all_picks"] == []


def test_a_helper_that_heard_a_later_version_that_replaces_the_pick_heard_the_pick(world, clock):
    gk = picked(world, clock)
    clock.t = "2026-12-06T11:10:00Z"
    later = build_statement(MAYA, "laptop", "version-laptop-v4", IDEA, "A small tweak", "after the pick", V3,
                            (*TOP, TEXTS), (), [("choice-laptop-tweak", "version-laptop-v4", "Tweak")])
    assert world.submit(gk, later).outcome == "accepted"
    clock.t = "2026-12-06T11:12:00Z"
    heard(gk, A2, "version-laptop-v4", 2)     # Theo heard only the change that followed the pick
    q = read(gk)["questions"][0]
    one, two = q["options"][0]["work"][0], q["options"][1]["work"][0]
    assert (one["heard_pick"], one["heard_at"]) == (True, T["heard"])
    assert (two["heard_pick"], two["heard_at"]) == (True, "2026-12-06T11:12:00Z")


def test_a_helper_that_heard_only_an_earlier_version_has_not_heard_the_pick(world, clock):
    gk = picked(world, clock)
    heard(gk, A2, V2, 2)
    two = read(gk)["questions"][0]["options"][1]["work"][0]
    assert (two["heard_pick"], two["heard_at"]) == (False, None)


# ---- the claim line ------------------------------------------------------------------------------

def test_each_option_carries_the_exact_claim_line_and_the_hook_guard_passes_it(world, clock):
    gk = asked(world, clock)
    folder = world.laptop.resolve()
    answer = gk._call(lambda: questionstate.read(gk._store._conn, copy_dir=folder))
    src = Path(hooks.__file__).resolve().parents[1]
    for o, title in zip(answer["questions"][0]["options"], ("Text message sign-up", "Email link sign-up")):
        want = (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m gatekeeper.hooks claim "
                f"--copy {shlex.quote(str(folder))} --option {o['id']} \"Build {title}\"")
        assert o["claim"] == want
        assert "--session" not in o["claim"]
        assert len(o["claim"]) <= hooks.FORM_MAX and hooks.CLAIM_FORM.match(o["claim"])
    assert read(gk)["questions"][0]["options"][0]["claim"] is None    # no folder given: no line


def test_the_claim_line_of_an_awkward_title_is_still_accepted_by_the_guard(tmp_path):
    folder = tmp_path / "my copy" / "it's"
    for title in ('Say "hi" to $HOME', "Build `ls` \\ now", "It's a $(rm -rf x); echo", "Two\nlines", "x" * 400):
        line = questionstate.claim_line(folder, "option-laptop-o1", title)
        assert hooks.CLAIM_FORM.match(line) and len(line) <= hooks.FORM_MAX, line
        task = line.split(" --option option-laptop-o1 ", 1)[1]
        assert not any(c in task for c in "$`\\")
    line = questionstate.claim_line(tmp_path, "option-laptop-o1", 'Say "hi" to $HOME')
    assert line.endswith(" --option option-laptop-o1 \"Build Say 'hi' to HOME\"")


# ---- what a pick rested on ----------------------------------------------------------------------

def test_the_command_says_a_pick_rested_on_notes_this_laptop_does_not_hold():
    pick = {"id": "pick-x", "option": O1, "option_title": "Text", "became": {"id": TEXTS, "title": "Text"},
            "rested": "evidence", "rested_on": [], "by": "maya", "at": T["pick"], "version": V3}
    state = {"open": 0, "settled": 1, "queries": {}, "questions": [{
        "id": Q1, "title": "Which?", "asked_by": "maya", "asked_in": V2, "under": None, "state": "picked", "options": [],
        "pick": pick, "picks": 1}]}
    lines = questionstate._lines(state)
    assert "  Rested on notes this laptop does not hold" in lines
    assert not any(l.startswith("  Rested on:") or "Best call" in l for l in lines)
    state["questions"][0]["pick"] = dict(pick, rested="best call")
    assert "  Best call: nothing clear came back" in questionstate._lines(state)


# ---- the idea filter and the order --------------------------------------------------------------

def other_idea(world, gk, clock, at, question=Q2, options=((O3, "Blue"), ("option-laptop-o4", "Green"))):
    clock.t = at
    one = build_statement(MAYA, "laptop", "version-laptop-w1", "idea-laptop-i2", "Another idea", "", "", (), (),
                          [("choice-laptop-x2", "version-laptop-w1", "Thing")], "Other idea")
    assert world.submit(gk, one).outcome == "accepted"
    ask = build_statement(MAYA, "laptop", "version-laptop-w2", "idea-laptop-i2", "Open question: colour", "undecided",
                          "version-laptop-w1", ("choice-laptop-x2",), (), (), asks=[(question, "", "Which colour?")],
                          options=[(o, question, t) for o, t in options])
    assert world.submit(gk, ask).outcome == "accepted"


def test_the_idea_limits_the_questions_and_open_ones_come_first_newest_first(world, clock):
    gk = asked(world, clock)
    other_idea(world, gk, clock, "2026-12-06T10:45:00Z")
    both = read(gk)["questions"]
    assert [q["id"] for q in both] == [Q2, Q1]           # both open: the newest first
    assert [q["id"] for q in read(gk, idea=IDEA)["questions"]] == [Q1]
    assert [q["id"] for q in read(gk, idea="idea-laptop-i2")["questions"]] == [Q2]
    assert read(gk, idea="idea-laptop-none") == {"questions": [], "open": 0, "settled": 0, "queries": questionstate.QUERIES}
    # settle the older one: it goes after the open one
    clock.t = T["pick"]
    assert world.submit(gk, picking()).outcome == "accepted"
    answer = read(gk)
    assert [(q["id"], q["state"]) for q in answer["questions"]] == [(Q2, "open"), (Q1, "picked")]
    assert (answer["open"], answer["settled"]) == (1, 1)


def test_a_settled_question_list_has_the_newest_pick_first(world, clock):
    gk = asked(world, clock)
    other_idea(world, gk, clock, "2026-12-06T10:45:00Z")
    clock.t = T["pick"]
    assert world.submit(gk, picking()).outcome == "accepted"
    clock.t = T["second pick"]
    pick2 = build_statement(MAYA, "laptop", "version-laptop-w3", "idea-laptop-i2", "Blue: picked", "it is our colour",
                            "version-laptop-w2", ("choice-laptop-x2",), (), [("choice-laptop-blue", "version-laptop-w3", "Blue")],
                            picks=((Q2, O3, "choice-laptop-blue", "best call"),))
    assert world.submit(gk, pick2).outcome == "accepted"
    assert [q["id"] for q in read(gk)["questions"]] == [Q2, Q1]


# ---- the queries --------------------------------------------------------------------------------

def test_every_query_is_one_match_and_the_answer_carries_them(world, clock):
    gk = asked(world, clock)
    queries = read(gk)["queries"]
    assert queries == questionstate.QUERIES and len(queries) == 10
    assert all(q.startswith("MATCH ") for q in queries.values())


# ---- the command --------------------------------------------------------------------------------

def test_the_command_prints_plain_lines_json_and_the_queries(world, clock, capsys):
    gk = picked(world, clock)
    world.close_all()
    assert questions.main(["show", str(world.laptop)]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "0 open, 1 settled"
    assert "'Which sign-up flow?' (question-laptop-q1): picked, asked by maya in version-laptop-v2, about 'Google sign-in' (choice-laptop-signin)" in lines
    assert "  option 'Text message sign-up' (option-laptop-o1): picked" in lines
    assert "  option 'Email link sign-up' (option-laptop-o2): set aside" in lines
    assert "    note 'One thing working perfectly' (researchnote-laptop-n1): supports" in lines
    assert any(l.startswith("    helper Priya (agent-laptop-a1) on 'Build text sign-up', 0 files, heard the pick") for l in lines)
    assert any(l.startswith("    helper Theo (agent-laptop-a2) on 'Build email sign-up', 0 files, has not heard the pick") for l in lines)
    assert any(l.startswith("  Picked 'Text message sign-up' (option-laptop-o1) by maya at 2026-12-06T11:02:00Z") for l in lines)
    assert "  Rested on: 'One thing working perfectly' (researchnote-laptop-n1)" in lines
    assert questions.main(["show", str(world.laptop), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["questions"][0]["pick"]["option"] == O1
    assert questions.main(["show", str(world.laptop), "--show-query", "--idea", IDEA]) == 0
    out = capsys.readouterr().out
    for name, text in questionstate.QUERIES.items():
        assert f"{name}: {text}" in out
    assert questions.main(["show", str(world.laptop), "--idea", "idea-laptop-none"]) == 0
    assert capsys.readouterr().out == "No question is asked.\n"


def test_the_best_call_line_and_two_picks_in_the_command(world, clock, capsys):
    gk = picked(world, clock, picks=((Q1, O2, TEXTS, "best call"),), rested_on=())
    world.close_all()
    assert questions.main(["show", str(world.laptop)]) == 0
    assert "  Best call: nothing clear came back" in capsys.readouterr().out.splitlines()


def test_the_command_refuses_in_one_line_and_exits_1(world, clock, capsys, tmp_path):
    for argv in ([], ["--json"], ["--idea"], [str(tmp_path / "nowhere")], [str(world.laptop), "--bogus"],
                 [str(world.laptop), str(world.laptop)]):
        assert questions.main(["show", *argv]) == 1
        err = capsys.readouterr().err
        assert err.startswith("error: ") and err.count("\n") == 1, (argv, err)


# ---- the route over a real page server ----------------------------------------------------------

@pytest.fixture
def page_env(tmp_path, monkeypatch):
    monkeypatch.setitem(test_always_on.ENV, "HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.delitem(test_always_on.ENV, "RELATE_SWITCHES_ON", raising=False)


def test_get_questions_answers_the_read_with_the_switch_the_build_flag_the_folder_and_each_branch(world, clock, page_env, monkeypatch):
    gk = picked(world, clock)
    world.close_all()
    page = Page(world.laptop, port_from_8860())
    try:
        status, answer = page.get("/api/questions")
        assert status == 200 and answer["ok"] is True
        assert answer["switched_on"] is False and answer["can_build"] is False
        assert answer["copy_dir"] == str(world.laptop.resolve())
        assert (answer["open"], answer["settled"]) == (0, 1)
        q = answer["questions"][0]
        assert q["pick"]["option"] == O1 and q["options"][0]["branch"] is None and q["options"][0]["folder"] is None
        assert set(answer["queries"]) == set(questionstate.QUERIES)
        assert page.get(f"/api/questions?idea={IDEA}")[1]["questions"] == answer["questions"]
        assert page.get("/api/questions?idea=idea-laptop-none")[1]["questions"] == []
        # a branch record written by a test shows on its option
        folder = world.laptop.parent / "options" / Q1
        folder.mkdir(parents=True)
        (folder / f"{O2}.json").write_text(json.dumps({"question": Q1, "option": O2, "branch": "option/which-1a2b/email-link-sign-up",
                                                       "folder": str(folder / "email-link-sign-up")}))
        (folder / f"{O1}.json").write_text("{not json")
        q = page.get("/api/questions")[1]["questions"][0]
        assert (q["options"][0]["branch"], q["options"][0]["folder"]) == (None, None)
        assert q["options"][1]["branch"] == "option/which-1a2b/email-link-sign-up"
        assert q["options"][1]["folder"] == str(folder / "email-link-sign-up")
    finally:
        page.stop()
    monkeypatch.setitem(test_always_on.ENV, "RELATE_SWITCHES_ON", "questions")
    page = Page(world.laptop, port_from_8860())
    try:
        assert page.get("/api/questions")[1]["switched_on"] is True
    finally:
        page.stop()


def test_the_copys_run_file_switches_questions_on_for_the_hooks_the_read_and_the_switches_route(world, clock, page_env, monkeypatch):
    """`up` writes `switches-on.json` in the copy folder; the hooks, `GET /api/questions` and `GET /api/switches` all read it,
    so a page server started without `RELATE_SWITCHES_ON` agrees with the hooks (no variable in this environment)."""
    from gatekeeper import questionhooks, switches
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    picked(world, clock)
    world.close_all()
    (world.laptop / switches.RUN_FILE).write_text(json.dumps({"on": ["questions"]}) + "\n", encoding="utf-8")
    page = Page(world.laptop, port_from_8860())
    try:
        assert page.get("/api/questions")[1]["switched_on"] is True
        assert page.get("/api/switches")[1]["questions"] is True
        assert questionhooks.on(world.laptop) is True
    finally:
        page.stop()
    assert questionhooks.on(world.cloud) is False  # another copy has no such file


# ---- the fixture the screens' tests use is the real read -----------------------------------------

def kinds_at(value, path="", out=None):
    """Each path in a value (list items share one path) with the kinds of value found there."""
    out = {} if out is None else out
    kind = ("null" if value is None else "bool" if isinstance(value, bool) else "number" if isinstance(value, (int, float))
            else "text" if isinstance(value, str) else "list" if isinstance(value, list) else "object")
    out.setdefault(path, set()).add(kind)
    if isinstance(value, dict):
        for k, v in value.items():
            kinds_at(v, f"{path}.{k}", out)
    elif isinstance(value, list):
        for v in value:
            kinds_at(v, f"{path}[]", out)
    return out


def test_the_screens_fixture_has_only_keys_the_real_read_has_with_the_same_kind_of_value(world, clock, page_env, monkeypatch):
    gk = picked(world, clock)
    other_idea(world, gk, clock, "2026-12-06T10:45:00Z")
    note(gk, NOTE2, O3, "SUPPORTS", title="Blue is calm")
    clock.t = T["work"]
    work(gk, 3, O3, A1, "Build blue")
    world.close_all()
    folder = world.laptop.parent / "options"
    for q, o, branch in ((Q1, O1, "option/a/one"), (Q2, O3, "option/b/two")):
        (folder / q).mkdir(parents=True)
        (folder / q / f"{o}.json").write_text(json.dumps({"question": q, "option": o, "branch": branch, "folder": f"/f/{branch}"}))
    page = Page(world.laptop, port_from_8860())
    try:
        status, real = page.get("/api/questions")
    finally:
        page.stop()
    assert status == 200 and (real["open"], real["settled"]) == (1, 1)
    fixture = json.loads((Path(__file__).parent / "fixtures" / "questions-answers.json").read_text(encoding="utf-8"))
    have, used = kinds_at(real), kinds_at(fixture)
    for path, kinds in sorted(used.items()):
        assert path in have, f"the fixture has {path or 'the top'}, the real read has not"
        assert kinds <= have[path], f"{path}: the fixture holds {sorted(kinds)}, the real read {sorted(have[path])}"
