"""The queue (docs/page-data.md `GET /api/queue`, docs/app-writes.md `POST /api/queue/seen`) on real copies built through the
gatekeeper: each kind of item (a waiting judgment or mixed line, a crew report's suggested change, its drafted marks, a note
kept on this laptop because it names people), the count, `since`, the moments' marks, the person's kept answers and the
counts of questions asked and answered.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a real
passkey protects anyone."""

import json
from pathlib import Path

import pytest

from gatekeeper import queuestate
from gatekeeper.appwrites import WriteError
from gatekeeper.event import build_answers
from gatekeeper.pagedata import PageData
from test_app_writes import Page, free_port
from test_changes import JONATHAN
from test_demo_statements import sign as sign_statement
from test_event_statements import EV1
from test_scorecard_reads import (CRE, FN, N, POL, REL, RUN, TAGS, USE, card, check, item, judge, link, note, start, tick,  # noqa: F401
                                  world)

PARTS = ("choice-laptop-backgroundsaver", "choice-laptop-accountsignin")
REPORT = "researchreport-laptop-r1"


def report(gk, suggestions=(), marks=(), id_=REPORT):
    item(gk, "ResearchReport", id_, stopped_by="saturation", text="What the crew found.",
         suggestions=json.dumps(list(suggestions)), marks=json.dumps(list(marks)))
    link(gk, "REPORTS_ON", id_, RUN)


SUG = [{"sentence": "Drop Account sign-in.", "reason": "People will not use it.", "goes": [PARTS[1]], "based_on": [N["for"]]},
       {"sentence": "Say the app texts first.", "reason": "A talk said so.", "goes": [], "based_on": []}]
MARKS = [{"thing": PARTS[0], "target": FN, "why": "The saver is the demo."},
         {"thing": PARTS[1], "target": FN, "why": "Sign-in is the first step."}]


def kept_note(world, id_="researchnote-laptop-loc", title="What a judge praised"):
    folder = world.laptop / "local-notes"
    folder.mkdir(exist_ok=True)
    (folder / f"{id_}.json").write_text(json.dumps({"id": id_, "title": title, "summary": "About a named judge.", "address": "",
                                                    "sha256": "", "read": "2026-12-05", "at": "2026-12-05T10:00:00Z",
                                                    "added_by": None, "links": [], "replaces": None, "run": None}), encoding="utf-8")


def ask(world, person="jonathan"):
    with PageData(world.laptop) as data:
        return data.queue(person)


def by_kind(answer):
    out = {}
    for i in answer["items"]:
        out.setdefault(i["kind"], []).append(i)
    return out


# ---- the shape and the judgment items --------------------------------------------------------

def test_a_copy_with_no_event_has_an_empty_queue(world):
    gk = world.open(world.laptop)
    from test_changes import first
    assert world.submit(gk, first()).outcome == "accepted"
    a = ask(world)
    assert list(a) == ["ok", "person", "items", "count", "waiting", "seen_at", "since", "marks", "acted", "counts"]
    assert (a["items"], a["count"], a["waiting"], a["since"], a["marks"]) == ([], 0, False, [], {"event": None, "report": None})
    assert a["counts"] == {"asked": 0, "answered": 0, "dismissed": 0}


def test_each_waiting_judgment_and_mixed_line_is_one_item_with_its_why_and_a_checkable_line_is_none(world):
    gk = start(world)
    note(gk, "for", "agent-laptop-matthew", "History win", supports=[USE])
    a = ask(world)
    assert a["count"] == 4   # Usefulness, Creativity, Relate (mixed) and Polish (no tag counts as judgment); never Functionality or Documentation
    names = {i["title"]: i for i in a["items"]}
    assert set(names) == {"Is this actually usefulness?", "Is this actually creativity?", "Is this actually relate features?",
                          "Is this actually polish?"}
    use = names["Is this actually usefulness?"]
    assert list(use) == ["id", "kind", "title", "why", "at", "opens", "parts", "helper_waiting", "line"]
    assert (use["kind"], use["opens"], use["helper_waiting"]) == ("judgment", "#/event/ask/" + USE, False)
    assert use["id"] == f"judgment:{USE}:{N['for']}" and use["at"].endswith("Z")   # the newest evidence note names the ask
    assert use["why"] == "Taste: whether it is usefulness is the team's call"
    assert names["Is this actually relate features?"]["why"] == ("Judgment: the AI listed the facts; whether it is relate "
                                                                  "features is the team's call")


def test_an_answered_line_leaves_the_queue_and_new_evidence_asks_a_new_question(world):
    gk = start(world)
    judge(world, gk, "judgment-laptop-j1", USE, evidence=[])
    a = ask(world)
    assert a["count"] == 3 and not any(i["id"].startswith(f"judgment:{USE}") for i in a["items"])
    tick()
    note(gk, "late", "agent-laptop-matthew", "A new finding", concerns=[USE])
    b = ask(world)
    [again] = [i for i in b["items"] if i["id"].startswith(f"judgment:{USE}")]
    assert again["id"] == f"judgment:{USE}:{N['late']}"   # not the same ask: it names the evidence that came after the answer


# ---- the crew report's items -----------------------------------------------------------------

def test_a_reports_suggested_changes_are_items_and_a_cut_says_so(world):
    gk = start(world)
    report(gk, suggestions=SUG)
    sug = by_kind(ask(world))["suggestion"]
    assert [s["title"] for s in sug] == ["Drop Account sign-in.", "Say the app texts first."]
    assert [s["id"] for s in sug] == [f"suggestion:{REPORT}:0", f"suggestion:{REPORT}:1"]
    assert [s["opens"] for s in sug] == [f"#/new/crew/{REPORT}/0", f"#/new/crew/{REPORT}/1"]
    assert sug[0]["parts"] == [PARTS[1]] and sug[1]["parts"] == []
    assert sug[0]["why"].startswith("A change of plan is the team's") and "cut" in sug[0]["why"]
    assert sug[1]["why"] == "A change of plan is the team's"


def test_drafted_marks_are_one_item_until_they_are_in_the_confirmed_answers_list(world):
    gk = start(world)
    report(gk, marks=MARKS)
    [m] = by_kind(ask(world))["marks"]
    assert (m["id"], m["title"], m["opens"]) == (f"marks:{REPORT}", "Check the crew judge's 2 marks", "#/event")
    assert m["why"].startswith("What answers what is the team's say") and m["parts"] == sorted(PARTS)
    out = sign_statement(world, gk, build_answers(JONATHAN, "laptop", "answers-laptop-a1", "idea-laptop-i1", EV1, [(PARTS[0], FN)]))
    assert out.outcome == "accepted"
    [left] = by_kind(ask(world))["marks"]
    assert left["title"] == "Check the crew judge's 1 mark"   # one of the two is confirmed
    tick()
    out = sign_statement(world, gk, build_answers(JONATHAN, "laptop", "answers-laptop-a2", "idea-laptop-i1", EV1,
                                                  [(PARTS[0], FN), (PARTS[1], FN)], replaces="answers-laptop-a1"))
    assert out.outcome == "accepted"
    assert "marks" not in by_kind(ask(world))


def test_only_each_ideas_newest_report_counts(world):
    gk = start(world)
    report(gk, suggestions=SUG[:1])
    tick()
    report(gk, suggestions=SUG[1:], id_="researchreport-laptop-r2")
    sug = by_kind(ask(world))["suggestion"]
    assert [s["id"] for s in sug] == ["suggestion:researchreport-laptop-r2:0"]
    assert ask(world)["marks"]["report"] == "researchreport-laptop-r2"


def test_a_note_kept_on_this_laptop_is_an_item_until_it_is_shared(world):
    start(world)
    kept_note(world)
    [n] = by_kind(ask(world))["local-note"]
    assert n["id"] == "local-note:researchnote-laptop-loc" and n["why"] == "It names people: shared only if you say so"
    assert n["title"] == "Share “What a judge praised” with the team, or keep it here" and n["opens"] == "#/research"
    (world.laptop / "local-notes" / "researchnote-laptop-loc.json").unlink()   # shared: the file is gone
    assert "local-note" not in by_kind(ask(world))


# ---- the person's kept answers ---------------------------------------------------------------

def test_since_lists_the_items_newer_than_the_last_look_and_a_seen_mark_empties_it(world):
    gk = start(world)
    kept_note(world)
    with PageData(world.laptop) as data:
        w = queuestate.QueueWrites(world.laptop, "jonathan", data.queue)
        assert data.queue("jonathan")["since"] == [] and data.queue("jonathan")["seen_at"] is None   # a first visit has no return
        code, a = w.seen({})
        assert code == 200 and a["seen_at"].endswith("Z") and a["since"] == []
    tick()
    note(gk, "for", "agent-laptop-matthew", "History win", supports=[USE])
    report(gk, suggestions=SUG[:1])
    a = ask(world)
    assert sorted(a["since"]) == sorted([f"judgment:{USE}:{N['for']}", f"suggestion:{REPORT}:0"])   # kept across a new request, and for a new page server
    assert ask(world, "matthew")["seen_at"] is None   # each person's own mark


def test_a_dismissed_or_opened_item_leaves_and_is_never_asked_again(world):
    gk = start(world)
    report(gk, suggestions=SUG)
    kept_note(world)
    with PageData(world.laptop) as data:
        w = queuestate.QueueWrites(world.laptop, "jonathan", data.queue)
        code, a = w.seen({"opened": f"suggestion:{REPORT}:0"})
        assert code == 200 and f"suggestion:{REPORT}:0" not in [i["id"] for i in a["items"]]
        assert a["seen_at"] is None   # opening an item is not a look at the whole list
        _, a = w.seen({"dismiss": "local-note:researchnote-laptop-loc"})
        assert "local-note" not in by_kind(a)
        with pytest.raises(WriteError) as e:
            w.seen({"dismiss": "local-note:researchnote-laptop-loc"})
        assert e.value.status == 404
    again = ask(world)   # a fresh read, a new page server: the answers are kept in the copy folder
    assert f"suggestion:{REPORT}:0" not in [i["id"] for i in again["items"]] and "local-note" not in by_kind(again)
    assert (world.laptop / "queue" / "jonathan.json").is_file() and not (world.laptop / "queue" / "matthew.json").exists()
    assert any(i["id"] == f"suggestion:{REPORT}:1" for i in again["items"])   # the other suggestion is still asked
    assert ask(world, "matthew")["count"] == again["count"] + 2   # another person is not answered for


def test_the_product_counts_its_own_questions(world):
    gk = start(world)
    report(gk, suggestions=SUG)
    with PageData(world.laptop) as data:
        w = queuestate.QueueWrites(world.laptop, "jonathan", data.queue)
        n = data.queue("jonathan")["count"]
        assert data.queue("jonathan")["counts"] == {"asked": n, "answered": 0, "dismissed": 0}
        _, a = w.seen({})   # the items are kept as asked
        assert a["counts"]["asked"] == n
        _, a = w.seen({"dismiss": f"suggestion:{REPORT}:1"})
        assert a["counts"] == {"asked": n, "answered": 0, "dismissed": 1}
        _, a = w.seen({"opened": f"suggestion:{REPORT}:0"})
        assert a["counts"] == {"asked": n, "answered": 1, "dismissed": 1}
    judge(world, gk, "judgment-laptop-j1", USE, evidence=[])   # answered on the Research screen: it leaves by itself
    a = ask(world)
    assert a["counts"] == {"asked": n, "answered": 2, "dismissed": 1} and a["count"] == n - 3
    tick()
    note(gk, "late", "agent-laptop-matthew", "A new finding", concerns=[USE])
    assert ask(world)["counts"]["asked"] == n + 1   # new evidence is a new question


def test_the_moments_marks_are_kept_per_person(world):
    gk = start(world)
    report(gk, suggestions=SUG[:1])
    with PageData(world.laptop) as data:
        w = queuestate.QueueWrites(world.laptop, "jonathan", data.queue)
        a = data.queue("jonathan")
        assert a["marks"] == {"event": EV1, "report": REPORT} and a["acted"] == {"event": None, "report": None, "cut": [], "writeup": []}
        _, a = w.seen({"moment": "event", "key": EV1})
        _, a = w.seen({"moment": "report", "key": REPORT})
        _, a = w.seen({"moment": "cut", "key": "draft-1"})
        _, a = w.seen({"moment": "cut", "key": "draft-1"})
        _, a = w.seen({"moment": "writeup", "key": EV1})
        assert a["acted"] == {"event": EV1, "report": REPORT, "cut": ["draft-1"], "writeup": [EV1]}
        assert a["seen_at"] is None   # a moment is not a look at the list
    assert ask(world)["acted"]["event"] == EV1
    assert ask(world, "matthew")["acted"]["event"] is None


@pytest.mark.parametrize("body,status", [({"nope": 1}, 400), ({"dismiss": 7}, 400), ({"moment": "later", "key": "x"}, 400),
                                         ({"moment": "cut"}, 400), ({"key": "x"}, 400), ({"opened": "x" * 400}, 400),
                                         ({"opened": "no-such-item"}, 404)])
def test_the_seen_route_refuses_what_it_cannot_keep_in_plain_words(world, body, status):
    start(world)
    with PageData(world.laptop) as data:
        with pytest.raises(WriteError) as e:
            queuestate.QueueWrites(world.laptop, "jonathan", data.queue).seen(body)
    assert e.value.status == status and e.value.reason and "Traceback" not in e.value.reason


def test_a_page_server_with_no_person_reads_the_queue_and_keeps_no_answers(world):
    start(world)
    with PageData(world.laptop) as data:
        assert data.queue(None)["count"] == 4
        with pytest.raises(WriteError) as e:
            queuestate.QueueWrites(world.laptop, None, data.queue).seen({})
    assert e.value.status == 422 and not (world.laptop / "queue").exists()


def test_helper_waiting_is_false_for_every_item_today(world):
    start(world)
    a = ask(world)
    assert a["waiting"] is False and all(i["helper_waiting"] is False for i in a["items"])


# ---- over HTTP -------------------------------------------------------------------------------

def test_the_page_server_answers_the_queue_and_keeps_the_seen_mark(world):
    gk = start(world)
    report(gk, suggestions=SUG[:1])
    world.close_all()
    page = Page(world.laptop, free_port(), person="jonathan")
    try:
        code, a = page.get("/api/queue")
        assert code == 200 and a["count"] == 5 and a["person"] == "jonathan"
        assert page.post("/api/queue", {})[0] == 405
        assert page.get("/api/queue", host="evil.example")[0] == 403
        assert page.post("/api/queue/seen", {}, origin="http://evil.example")[0] == 403
        assert page.get("/api/queue/seen")[0] == 404 or page.get("/api/queue/seen")[0] == 405
        code, b = page.post("/api/queue/seen", {})
        assert code == 200 and b["seen_at"].endswith("Z")
        assert page.post("/api/queue/seen", {"dismiss": f"suggestion:{REPORT}:0"})[1]["count"] == 4
        assert page.post("/api/queue/seen", {"dismiss": f"suggestion:{REPORT}:0"})[0] == 404
        assert page.post("/api/queue/seen", {"moment": "later", "key": "x"})[0] == 400
        assert page.get("/app/queue.js")[0] == 200 and page.get("/app/queue.css")[0] == 200
    finally:
        page.stop()
    quiet = Page(world.laptop, free_port(), person=None)
    try:
        assert quiet.get("/api/queue")[0] == 200
        assert quiet.post("/api/queue/seen", {})[0] == 422
    finally:
        quiet.stop()
