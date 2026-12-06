"""The "one thing at a time" block (src/gatekeeper/app/talk-next.js, `App.talkNext(el)`), run in node through
tests/js/app_harness.cjs on made-up answers in the shape of `GET /api/talk/next` (the server's route is tested in
tests/test_talknext_routes.py). The harness runs with TZ=UTC."""
import json
import re
from pathlib import Path

from test_pageserver import run_app
from test_screen_product import SCREEN, answers_after, text
from test_screen_talk import TALK, click, go as go_talk, turn, talk

NEXT = "talk-next.js"
APP = Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app"
Q = "question-laptop-q1"


def option(oid, title, for_=(), against=()):
    return {"id": oid, "title": title, "for": [note(n, t) for n, t in for_], "against": [note(n, t) for n, t in against]}


def note(nid, title):
    return {"note": nid, "title": title, "summary": "", "at": "2026-12-06T10:05:00Z", "about_people": False}


def item(**over):
    i = {"id": f"question:{Q}:researchnote-laptop-n1", "key": Q, "kind": "question", "title": "‘Which sign-up flow?’ waits for a pick: 2 options, 1 note",
         "why": "Which option the team takes is the team’s call", "at": "2026-12-06T10:30:00Z", "opens": f"#/question/{Q}", "parts": [],
         "helper_waiting": False,
         "question": {"id": Q, "title": "Which sign-up flow?", "options": [
             option("o1", "Text message sign-up", for_=[("researchnote-laptop-n1", "Texts work")], against=[("researchnote-laptop-n2", "Slow to arrive")]),
             option("o2", "Email link sign-up")]}}
    i.update(over)
    return i


def suggestion(**over):
    s = {"state": "ready", "option": "o1", "option_title": "Text message sign-up", "reason": "",
         "because": [{"text": "Volunteers read texts first.", "rests": ["f4"], "lines": ["The note “Texts work” supports option o1."]},
                     {"text": "Email arrives late.", "rests": ["f5"], "lines": ["The note “Slow to arrive” contradicts option o1."]}]}
    s.update(over)
    return s


def nxt(**over):
    a = {"ok": True, "item": item(), "more": 2, "happened": "Maya asked the team at 2026-12-06T10:30:00Z: “Which sign-up flow?”",
         "for": [], "suggestion": suggestion()}
    a.update(over)
    return a


def go(next_answer, steps=(), extra=None):
    ans = {"/api/talk/next": next_answer}
    ans.update(extra or {})
    return go_talk(talk(turn()), True, steps, ans, files=(NEXT,))


def block(out):
    return out["els"].get("tn-slot", "")


def test_the_block_shows_what_happened_the_call_each_option_with_its_notes_the_pick_and_the_count():
    out = go(nxt())
    html = block(out)
    said = text(html)
    assert said.startswith("Maya asked the team at 10:30: “Which sign-up flow?” The team’s call: Which sign-up flow?")
    assert "Text message sign-up For Texts work Against Slow to arrive Email link sign-up" in said
    assert 'data-go="#/research/researchnote-laptop-n1"' in html and 'data-go="#/research/researchnote-laptop-n2"' in html
    assert ("All-Nighter would pick “Text message sign-up”, because Volunteers read texts first. 1 Email arrives late. 2" in said)
    assert 'title="The note “Texts work” supports option o1."' in html
    assert 'data-go="#/question/question-laptop-q1">Open the question<' in html and ">Not now<" in html
    assert said.endswith("2 more things wait.")
    assert "/api/talk/next" in out["fetched"]


def test_one_more_thing_is_said_in_the_singular_and_none_is_not_said_at_all():
    assert text(block(go(nxt(more=1)))).endswith("1 more thing waits.")
    assert "more" not in text(block(go(nxt(more=0))))


def test_with_no_item_the_block_shows_nothing_at_all():
    out = go(nxt(item=None, more=0, happened="", suggestion={"state": "none"}))
    assert block(out) == ""


def test_another_kind_of_item_shows_its_title_why_and_its_own_link_and_no_option_or_pick():
    other = {"id": "judgment:line1:", "key": "judgment:line1:", "kind": "judgment", "title": "Is this actually clear?", "why": "Taste: whether it is clear is the team’s call",
             "at": "t", "opens": "#/research", "parts": [], "helper_waiting": False}
    out = go(nxt(item=other, suggestion={"state": "none"}))
    html = block(out)
    assert text(html).startswith("Maya asked the team") and "The team’s call: Is this actually clear? Taste: whether it is clear is the team’s call" in text(html)
    assert 'data-go="#/research">Open it<' in html and "would pick" not in html and "tn-opt" not in html


def test_no_pick_or_a_suggestion_still_working_or_failed_shows_the_right_line_and_never_an_invented_pick():
    assert "would pick" not in block(go(nxt(suggestion=suggestion(option="", option_title="", because=[]))))
    assert "would pick" not in block(go(nxt(suggestion={"state": "none"})))
    waiting = block(go(nxt(suggestion={"state": "working"})))
    assert "All-Nighter is reading the notes…" in waiting and "would pick" not in waiting
    failed = block(go(nxt(suggestion={"state": "failed", "reason": "Anthropic is busy or the key has used its limit. Try again in a minute."})))
    assert 'class="tn-fail">Anthropic is busy or the key has used its limit. Try again in a minute.<' in failed and "would pick" not in failed


def test_every_text_from_the_server_is_escaped():
    bad = "<img src=x onerror=alert(1)>"
    q = item()["question"]
    q["title"] = bad
    q["options"][0]["title"] = bad
    q["options"][0]["for"][0]["title"] = bad
    out = go(nxt(item=item(question=q), happened=f"{bad} made a change", suggestion=suggestion(option_title=bad, because=[
        {"text": bad, "rests": ["f4"], "lines": [bad + '" onmouseover="x']}])))
    html = block(out)
    assert "<img" not in html and html.count("&lt;img src=x onerror=alert(1)&gt;") >= 6
    assert 'onmouseover="x' not in html.replace("&quot;", "")


def test_times_in_the_words_are_shown_as_the_persons_own_time_of_day():
    out = go(nxt(happened="Priya made a change at 2026-12-06T11:02:00Z: “Google sign-in dropped.”"))
    assert text(block(out)).startswith("Priya made a change at 11:02: “Google sign-in dropped.”")


def test_not_now_posts_the_items_id_and_the_next_thing_replaces_it():
    after = nxt(item=None, more=0, happened="Maya asked the team", suggestion={"state": "none"})
    out = go(nxt(), steps=[click_dismiss(f"question:{Q}:researchnote-laptop-n1")], extra={"/api/talk/next/dismiss": after})
    assert [(p["path"], json.loads(p["body"])) for p in out["posted"]] == [("/api/talk/next/dismiss", {"item": f"question:{Q}:researchnote-laptop-n1"})]
    assert block(out) == ""


def click_dismiss(item_id):
    return {"click": {"attrs": {"data-tn": "dismiss", "data-item": item_id}}}


def test_a_refused_dismissal_says_so_and_keeps_the_thing_and_one_already_answered_shows_the_next():
    refused = {"$status": 500, "$body": {"ok": False, "reason": "the dismissal could not be kept (Disk full)"}}
    out = go(nxt(), steps=[click_dismiss("x")], extra={"/api/talk/next/dismiss": refused})
    assert "The team’s call" in block(out) and "the dismissal could not be kept (Disk full)" in text(block(out))
    gone = {"$status": 404, "$body": {"ok": False, "reason": "that item is not waiting"}}
    nothing = nxt(item=None, more=0, happened="", suggestion={"state": "none"})
    out = go([nxt(), nothing], steps=[click_dismiss("x")], extra={"/api/talk/next/dismiss": gone})
    assert block(out) == "" and out["fetched"].count("/api/talk/next") == 2


def test_it_is_read_again_every_five_seconds_while_it_is_on_the_page():
    out = go([nxt(), nxt(more=1)], steps=[{"fire": 5000}])
    assert 5000 in out["pending"]   # the next read is waiting
    assert out["fetched"].count("/api/talk/next") == 2
    assert text(block(out)).endswith("1 more thing waits.")


MOUNT = ("(function () { window.__el = { innerHTML: '' }; App.talkNext(window.__el); return 1; })()")


def bare(steps, answers):
    return run_app({"defaults": False, "hash": "#/product", "answers": {**answers_after(), **answers}, "steps": steps, "person": "maya"}, SCREEN, NEXT)


def test_it_stops_reading_when_its_element_is_no_longer_on_the_page_and_never_asked_before_it_was_mounted():
    out = bare([{"eval": MOUNT}, {"fire": 5000}, {"eval": "window.__el.isConnected = false; 1"}, {"fire": 5000}, {"fire": 5000},
                {"eval": "App.talkNextState() === null"}], {"/api/talk/next": nxt()})
    assert out["fetched"].count("/api/talk/next") == 2   # when mounted, and once more while it was on the page
    assert out["steps"][-1]["value"] is True


def test_a_second_element_takes_over_the_one_block_and_keeps_what_it_had_read():
    out = bare([{"eval": MOUNT}, {"eval": "window.__b = { innerHTML: '' }; App.talkNext(window.__b); window.__b.innerHTML.indexOf('The team’s call') > 0"}],
               {"/api/talk/next": nxt()})
    assert out["steps"][-1]["value"] is True and out["fetched"].count("/api/talk/next") == 1


def test_with_the_talk_switch_off_the_block_is_never_asked_for():
    answers = dict(answers_after())
    answers["/api/switches"] = {}
    answers["/api/talk/next"] = nxt()
    out = run_app({"defaults": False, "hash": "#/product", "answers": answers, "person": "maya", "meta": {"display-name": "All-Nighter"}}, SCREEN, NEXT, TALK)
    assert "/api/talk/next" not in out["fetched"]
    off = run_app({"defaults": False, "hash": "#/talk", "answers": answers, "person": "maya"}, SCREEN, NEXT, TALK)
    assert "/api/talk/next" not in off["fetched"] and "tn-" not in off["screen"]


def test_the_style_uses_only_the_looks_variables_and_the_script_never_says_signed():
    css = (APP / "talk-next.css").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", css)
    assert "var(--" in css
    selectors = re.findall(r"^([^{}\n]+)\{", css, re.M)
    assert all(re.match(r"^(\.tn[-\w]*|\.tn-acts \.off)", s.strip()) or s.strip().startswith("/*") for s in selectors), selectors
    assert "signed" not in (APP / "talk-next.js").read_text(encoding="utf-8").lower()
