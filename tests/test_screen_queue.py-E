"""The queue (src/gatekeeper/app/queue.js, docs/app-screens.md "The queue"): the side bar's "Your turn" row and its count,
the amber state, the panel, dismissing, the five moments that open the panel by themselves once each, the product's own
counts and the switch off. Run in node through tests/js/app_harness.cjs on made-up answers in the shape of `GET /api/queue`."""

import copy
import json

from test_pageserver import run_app
from test_screen_judgment_cards import USE, VER, drop_steps, event_run, new_answers
from test_screen_scorecard import BAD, text

SUG = {"id": "suggestion:report-1:0", "kind": "suggestion", "title": "Drop Account sign-in.", "why": "A change of plan is the team's",
       "at": "2026-12-05T12:00:00Z", "opens": "#/new/crew/report-1/0", "parts": ["c1"], "helper_waiting": False}
OTHER = dict(SUG, id="suggestion:report-1:1", title="Say the app texts first.", opens="#/new/crew/report-1/1", parts=["zz"])
JUD = {"id": "judgment:l-use:n1", "kind": "judgment", "title": "Would people use this?", "why": "Taste: whether it is usefulness is the team's call",
       "at": "2026-12-05T11:00:00Z", "opens": "#/research", "parts": [], "helper_waiting": False}
MARKS = {"id": "marks:report-1", "kind": "marks", "title": "Check the crew judge's 2 marks", "why": "What answers what is the team's say",
         "at": "2026-12-05T12:00:00Z", "opens": "#/event", "parts": [], "helper_waiting": False}
LOCAL = {"id": "local-note:n9", "kind": "local-note", "title": "Share “A judge” with the team, or keep it here",
         "why": "It names people: shared only if you say so", "at": "2026-12-05T10:00:00Z", "opens": "#/research", "parts": [], "helper_waiting": False}
ACTED = {"event": "event-1", "report": "report-1", "cut": [], "writeup": []}   # every page-level moment already used
LOOKED = {"event": "event-1", "report": "report-1"}


def queue(items=(JUD, SUG, MARKS, LOCAL), acted=ACTED, since=(), marks=LOOKED, counts=None, **kw):
    items = [dict(i) for i in items]
    a = {"ok": True, "person": "jonathan", "items": items, "count": len(items), "waiting": False, "seen_at": "2026-12-05T09:00:00Z",
         "since": list(since), "marks": dict(marks), "acted": copy.deepcopy(acted),
         "counts": counts or {"asked": len(items), "answered": 0, "dismissed": 0}}
    a.update(kw)
    return a


def go(q=None, on=True, steps=(), hash_="", extra=None, files=()):
    answers = {"/api/queue": q if q is not None else queue(), "/api/switches": {"queue": on},
               "/api/queue/seen": {"$status": 200, "$body": q if q is not None else queue()}}
    answers.update(extra or {})
    return run_app({"hash": hash_, "answers": answers, "steps": list(steps), "person": "jonathan"}, "queue.js", *files)


def posted(out):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == "/api/queue/seen"]


ROW = {"click": {"attrs": {"data-q": "toggle"}}}


# ---- the row and the count ----

def test_the_side_bar_row_says_your_turn_and_counts_the_items():
    out = go()
    assert out["sb"].count("Your turn") == 1 and 'data-q="toggle"' in out["sb"]
    assert '<span class="cnt">4</span>' in out["sb"] and "q-amber" not in out["sb"]
    assert out["els"]["qp"] == ""   # nothing opens by itself when no moment is due


def test_an_empty_queue_shows_the_row_with_no_number():
    out = go(queue(items=[]))
    assert '<span class="cnt"></span>' in out["sb"] and "Your turn" in out["sb"]


def test_the_count_turns_amber_when_a_helper_waits_and_only_then():
    waiting = dict(JUD, helper_waiting=True)
    out = go(queue(items=[waiting, SUG], waiting=True))
    assert "q-amber" in out["sb"] and '<span class="dot attn"></span>2' in out["sb"]
    assert "q-amber" in go(queue(items=[waiting, SUG]))["sb"]   # one item's flag is enough
    assert "q-amber" not in go(queue(items=[JUD, SUG]))["sb"]


# ---- the panel ----

def test_pressing_the_row_opens_the_panel_with_one_question_per_item_its_why_and_a_link_and_pressing_again_closes_it():
    out = go(steps=[ROW])
    qp = out["steps"][0]["els"]["qp"]
    assert qp.count('class="qi"') == 4 and 'role="region"' in qp
    t = text(qp)
    for it in (JUD, SUG, MARKS, LOCAL):
        assert it["title"] in t and it["why"] in t and 'data-go="' + it["opens"] + '"' in qp
    assert "Answer" in t and "Open in New change" in t and "Check the marks" in t and "Decide" in t and "Keep on this laptop" in t
    assert "Everything waiting for you" in t and "4 asked, 0 answered" in t
    assert "data-q=\"close\"" in qp and "modal" not in qp
    closed = go(steps=[ROW, ROW])
    assert closed["steps"][1]["els"]["qp"] == ""
    assert {} in posted(closed)   # closing the panel is a look: the time is kept


def test_an_ask_item_says_a_helper_is_waiting_once():
    ask = {"id": "ask:ask-laptop-1", "kind": "ask", "title": "A helper wants to publish something (publish, pattern “npm-publish”): npm publish",
           "why": "A helper is waiting for this. Kind of action: publish. Pattern: npm-publish.", "at": "2026-12-05T12:00:00Z",
           "opens": "#/talk", "parts": [], "helper_waiting": True, "ask": {"action": "publish", "match": "npm-publish", "what": "npm publish"}}
    qp = go(queue(items=[ask], waiting=True), steps=[ROW])["steps"][0]["els"]["qp"]
    assert text(qp).count("A helper is waiting for this.") == 1


def test_the_panel_foots_the_products_own_counts():
    out = go(queue(counts={"asked": 7, "answered": 4, "dismissed": 1}), steps=[ROW])
    assert "7 asked, 4 answered, 1 left alone" in text(out["steps"][0]["els"]["qp"])


def test_an_empty_panel_says_nothing_is_waiting():
    out = go(queue(items=[]), steps=[ROW])
    assert "Nothing is waiting for you." in text(out["steps"][0]["els"]["qp"])


def test_leaving_an_item_is_kept_and_the_item_goes_from_the_list():
    after = queue(items=[JUD, MARKS, LOCAL], counts={"asked": 4, "answered": 0, "dismissed": 1})
    out = go(steps=[ROW, {"click": {"attrs": {"data-q": "leave", "data-id": SUG["id"]}}}],
             extra={"/api/queue/seen": {"$status": 200, "$body": after}})
    assert {"dismiss": SUG["id"]} in posted(out)
    qp = out["steps"][-1]["els"]["qp"]
    assert SUG["title"] not in text(qp) and qp.count('class="qi"') == 3 and "1 left alone" in text(qp)
    assert '<span class="cnt">3</span>' in out["steps"][-1]["sb"]


def test_following_a_link_closes_the_panel_and_goes_there():
    out = go(steps=[ROW, {"click": {"attrs": {"data-q": "go", "data-go": "#/research"}}}])
    assert out["steps"][-1]["hash"] == "#/research" and out["steps"][-1]["els"]["qp"] == ""


def test_everything_from_the_server_is_escaped_in_the_row_and_the_panel():
    evil = dict(JUD, id=BAD, title=BAD, why=BAD, opens=BAD)
    out = go(queue(items=[evil]), steps=[ROW])
    qp = out["steps"][0]["els"]["qp"]
    assert "<img" not in qp and "<img" not in out["steps"][0]["sb"] and qp.count("&lt;img src=x onerror=alert(1)&gt;") >= 2


# ---- the switch off ----

def test_with_the_switch_off_or_unnamed_or_unreadable_nothing_shows_and_nothing_is_asked():
    for sw in ({"queue": False}, {}, {"$fail": True}):
        out = run_app({"hash": "", "answers": {"/api/queue": queue(acted={}, since=["x"]), "/api/switches": sw}, "person": "jonathan",
                       "steps": [ROW, {"fire": 2000}]}, "queue.js")
        assert "Your turn" not in out["sb"] and out["els"]["qp"] == "" and out["steps"][-1]["els"]["qp"] == ""
        assert "/api/queue" not in out["fetched"] and out["posted"] == []


def test_the_switch_turned_off_while_open_closes_everything():
    on = {"queue": True}
    out = run_app({"hash": "", "answers": {"/api/queue": queue(), "/api/switches": [on, {"queue": False}], "/api/queue/seen": queue()},
                   "person": "jonathan", "steps": [ROW, {"fire": 2000}]}, "queue.js")
    assert "Your turn" in out["steps"][0]["sb"] and out["steps"][0]["els"]["qp"] != ""
    assert "Your turn" not in out["steps"][-1]["sb"] and out["steps"][-1]["els"]["qp"] == ""


# ---- the five moments ----

def test_moment_one_the_event_confirmed_opens_the_panel_once():
    q = queue(acted={"event": None, "report": "report-1", "cut": [], "writeup": []})
    first = go(q)
    assert "The event is confirmed" in text(first["els"]["qp"]) and first["els"]["qp"].count('class="qi"') == 4
    assert {"moment": "event", "key": "event-1"} in posted(first)
    closed = go(q, steps=[{"click": {"attrs": {"data-q": "close"}}}, {"fire": 2000}, {"fire": 2000}])
    assert closed["steps"][-1]["els"]["qp"] == ""   # polled again, the same answer: not opened a second time
    assert posted(closed).count({"moment": "event", "key": "event-1"}) == 1
    assert go(queue())["els"]["qp"] == ""   # the server has it as acted (a reload): nothing opens


def test_moment_two_a_new_crew_report_opens_the_panel_once_and_not_for_the_same_report():
    q = queue(acted={"event": "event-1", "report": "report-0", "cut": [], "writeup": []})
    first = go(q)
    assert "The crew’s report has landed" in text(first["els"]["qp"]) and {"moment": "report", "key": "report-1"} in posted(first)
    assert go(queue())["els"]["qp"] == ""
    newer = go(extra={"/api/queue": [queue(), queue(marks={"event": "event-1", "report": "report-2"})]}, steps=[{"fire": 2000}])
    assert "The crew’s report has landed" in text(newer["steps"][-1]["els"]["qp"])   # a report that lands while the page is open
    assert {"moment": "report", "key": "report-2"} in posted(newer)


def test_moment_three_before_a_cut_shows_the_items_on_the_dropped_parts_and_the_waiting_judgments_only():
    a = new_answers([USE])
    a["/api/switches"] = {"research": True, "queue": True}
    a["/api/queue"] = queue(items=[JUD, SUG, OTHER, MARKS, LOCAL])
    a["/api/queue/seen"] = {"$status": 200, "$body": queue(items=[JUD, SUG, OTHER, MARKS, LOCAL])}
    out = run_app({"hash": "#/new", "person": "jonathan", "answers": a, "steps": drop_steps()}, "queue.js", "screen-new.js")
    qp = out["els"]["qp"]
    assert "Before the cut" in text(qp) and qp.count('class="qi"') == 2
    assert SUG["title"] in text(qp) and JUD["title"] in text(qp) and OTHER["title"] not in text(qp) and LOCAL["title"] not in text(qp)
    assert posted(out).count({"moment": "cut", "key": "draft-1"}) == 1
    assert 'data-nw="sign"' in out["screen"]   # nothing is blocked


def test_the_cut_moment_is_once_per_draft_and_not_without_a_drop_or_with_the_switch_off_or_already_kept():
    def new(q=None, on=True, steps=None, goes=True):
        a = new_answers([USE])
        a["/api/switches"] = {"research": True, "queue": on}
        q = q or queue(items=[JUD, SUG])
        a["/api/queue"], a["/api/queue/seen"] = q, {"$status": 200, "$body": q}
        if not goes:
            a["/api/drafts"]["$body"]["statement"] = json.dumps({"what": "change", "person": "jonathan", "sentence": "x", "reason": "y",
                                                                  "replaces": VER, "goes": [], "stays": ["c1"], "adds": []})
        return run_app({"hash": "#/new", "person": "jonathan", "answers": a, "steps": steps or drop_steps(goes)}, "queue.js", "screen-new.js")
    assert new(goes=False)["els"]["qp"] == "" and posted(new(goes=False)) == [{}]
    assert new(on=False)["els"]["qp"] == "" and posted(new(on=False)) == []
    kept = new(q=queue(items=[JUD, SUG], acted=dict(ACTED, cut=["draft-1"])))
    assert kept["els"]["qp"] == "" and {"moment": "cut", "key": "draft-1"} not in posted(kept)
    again = new(steps=drop_steps() + [{"click": {"attrs": {"data-nw": "back"}}}, {"click": {"attrs": {"data-nw": "review"}}}])
    assert posted(again).count({"moment": "cut", "key": "draft-1"}) == 1   # the same draft is not asked again on this page
    nothing = new(q=queue(items=[OTHER]))
    assert nothing["els"]["qp"] == ""   # no item on the dropped parts and no judgment waiting: no panel


def test_moment_four_before_the_write_up_opens_with_the_judgment_items_once():
    q = queue(items=[JUD, SUG, MARKS])
    out = event_run([USE], extra={"/api/switches": {"research": True, "queue": True}, "/api/queue": q,
                                  "/api/queue/seen": {"$status": 200, "$body": q}}, files=["queue.js"])
    qp = out["els"]["qp"]
    assert "Before the write-up" in text(qp) and qp.count('class="qi"') == 1 and JUD["title"] in text(qp)
    assert posted(out).count({"moment": "writeup", "key": "event-1"}) == 1
    kept = event_run([USE], extra={"/api/switches": {"research": True, "queue": True}, "/api/queue": queue(items=[JUD], acted=dict(ACTED, writeup=["event-1"]))},
                     files=["queue.js"])
    assert kept["els"]["qp"] == ""
    off = event_run([USE], on=False, extra={"/api/switches": {"research": False, "queue": True}, "/api/queue": q}, files=["queue.js"])
    assert off["els"]["qp"] == ""   # without the section there is no moment


def test_moment_five_on_return_shows_what_is_newer_than_the_last_look_once_across_a_reload():
    q = queue(since=[SUG["id"], MARKS["id"]])
    first = go(q)
    qp = first["els"]["qp"]
    assert "Since you last looked" in text(qp) and qp.count('class="qi"') == 2 and JUD["title"] not in text(qp)
    assert {} in posted(first)   # the look is kept, so the next page load has nothing newer
    reload_ = go(queue(since=[]))   # the server answers the new mark
    assert reload_["els"]["qp"] == "" and {} in posted(reload_)
    polled = go(q, steps=[{"click": {"attrs": {"data-q": "close"}}}, {"fire": 2000}])
    assert polled["steps"][-1]["els"]["qp"] == ""   # polling does not open it again on the same page


def test_several_moments_at_once_make_one_panel_not_a_stream():
    q = queue(acted={"event": None, "report": None, "cut": [], "writeup": []}, since=[SUG["id"]])
    out = go(q)
    qp = out["els"]["qp"]
    assert qp.count('class="qp"') == 1 and "Since you last looked" in text(qp)
    p = posted(out)
    assert {"moment": "event", "key": "event-1"} in p and {"moment": "report", "key": "report-1"} in p and {} in p   # every moment is used up


def test_no_moment_opens_an_empty_panel_but_it_is_still_used_up():
    q = queue(items=[], acted={"event": None, "report": None, "cut": [], "writeup": []})
    out = go(q)
    assert out["els"]["qp"] == "" and {"moment": "event", "key": "event-1"} in posted(out)


def test_opening_a_suggested_change_marks_it_opened_once():
    out = go(hash_="#/new/crew/report-1/0", files=["screen-new.js"], steps=[{"fire": 2000}])
    assert posted(out).count({"opened": SUG["id"]}) == 1
    elsewhere = go(hash_="#/new/crew/report-1/9", files=["screen-new.js"])
    assert not any("opened" in b for b in posted(elsewhere))   # not an item of the queue
