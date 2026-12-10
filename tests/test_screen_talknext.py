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
    i = {"id": f"question:{Q}:researchnote-laptop-n1", "key": Q, "kind": "question", "title": "‘Which paste flow?’ waits for a pick: 2 options, 1 note",
         "why": "Which option the team takes is the team’s call", "at": "2026-12-06T10:30:00Z", "opens": f"#/question/{Q}", "parts": [],
         "helper_waiting": False,
         "question": {"id": Q, "title": "Which paste flow?", "options": [
             option("o1", "Keyboard row paste", for_=[("researchnote-laptop-n1", "Keyboards work")], against=[("researchnote-laptop-n2", "Slow to arrive")]),
             option("o2", "Share sheet paste")]}}
    i.update(over)
    return i


def suggestion(**over):
    s = {"state": "ready", "option": "o1", "option_title": "Keyboard row paste", "reason": "",
         "because": [{"text": "People paste from the keyboard first.", "rests": ["f4"], "lines": ["The note “Keyboards work” supports option o1."]},
                     {"text": "Share sheet arrives late.", "rests": ["f5"], "lines": ["The note “Slow to arrive” contradicts option o1."]}]}
    s.update(over)
    return s


def nxt(**over):
    a = {"ok": True, "item": item(), "more": 2, "happened": "Jonathan asked the team at 2026-12-06T10:30:00Z: “Which paste flow?”",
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
    assert said.startswith("Jonathan asked the team at 10:30: “Which paste flow?” The team’s call: Which paste flow?")
    assert "Keyboard row paste For Keyboards work Against Slow to arrive Share sheet paste" in said
    assert 'data-go="#/research/researchnote-laptop-n1"' in html and 'data-go="#/research/researchnote-laptop-n2"' in html
    assert ("All-Nighter would pick “Keyboard row paste”, because People paste from the keyboard first. 1 Share sheet arrives late. 2" in said)
    assert 'title="The note “Keyboards work” supports option o1."' in html
    assert 'data-go="#/question/question-laptop-q1">Open the question<' in html and ">Not now<" in html
    assert said.endswith("2 more things wait.")
    assert "/api/talk/next" in out["fetched"]


def test_one_more_thing_is_said_in_the_singular_and_none_is_not_said_at_all():
    assert text(block(go(nxt(more=1)))).endswith("1 more thing waits.")
    assert "more" not in text(block(go(nxt(more=0))))


def test_with_no_item_the_block_shows_nothing_at_all():
    out = go(nxt(item=None, more=0, happened="", suggestion={"state": "none"}))
    assert block(out) == ""


def test_an_ask_is_left_to_the_chats_own_buttons_and_is_not_drawn_here_as_a_question():
    ask = item(id="ask:ask-laptop-3f9a1c0be7d24a55", key="ask:ask-laptop-3f9a1c0be7d24a55", kind="ask", title="emma-claude-1 wants to publish something",
               why="A helper is waiting for this. Kind of action: publish.", opens="#/talk", helper_waiting=True,
               question={"id": "ask:x", "title": "t", "options": [{"id": "once", "title": "Allow once", "for": [], "against": []}]})
    html = block(go(nxt(item=ask, more=0, suggestion=None)))
    assert "Allow once" not in html and "Open the question" not in html and "waiting for this" not in html
    assert text(block(go(nxt(item=ask, more=0, suggestion=None, news={"lines": [{"line": "Jonathan asked.", "check": ""}], "more": 0, "summary": None})))).startswith("Since you last looked")


def test_another_kind_of_item_shows_its_title_why_and_its_own_link_and_no_option_or_pick():
    other = {"id": "judgment:line1:", "key": "judgment:line1:", "kind": "judgment", "title": "Is this actually clear?", "why": "Taste: whether it is clear is the team’s call",
             "at": "t", "opens": "#/research", "parts": [], "helper_waiting": False}
    out = go(nxt(item=other, suggestion={"state": "none"}))
    html = block(out)
    assert text(html).startswith("Jonathan asked the team") and "The team’s call: Is this actually clear? Taste: whether it is clear is the team’s call" in text(html)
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
    out = go(nxt(happened="Emma made a change at 2026-12-06T11:02:00Z: “Account sign-in dropped.”"))
    assert text(block(out)).startswith("Emma made a change at 11:02: “Account sign-in dropped.”")


def test_not_now_posts_the_items_id_and_the_next_thing_replaces_it():
    after = nxt(item=None, more=0, happened="Jonathan asked the team", suggestion={"state": "none"})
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
    return run_app({"defaults": False, "hash": "#/product", "answers": {**answers_after(), **answers}, "steps": steps, "person": "jonathan"}, SCREEN, NEXT)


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
    out = run_app({"defaults": False, "hash": "#/product", "answers": answers, "person": "jonathan", "meta": {"display-name": "All-Nighter"}}, SCREEN, NEXT, TALK)
    assert "/api/talk/next" not in out["fetched"]
    off = run_app({"defaults": False, "hash": "#/talk", "answers": answers, "person": "jonathan"}, SCREEN, NEXT, TALK)
    assert "/api/talk/next" not in off["fetched"] and "tn-" not in off["screen"]


def test_the_style_uses_only_the_looks_variables_and_the_script_never_says_signed():
    css = (APP / "talk-next.css").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", css)
    assert "var(--" in css
    selectors = re.findall(r"^([^{}\n]+)\{", css, re.M)
    assert all(re.match(r"^(\.tn[-\w]*|\.tn-acts \.off)", s.strip()) or s.strip().startswith("/*") for s in selectors), selectors
    assert "signed" not in (APP / "talk-next.js").read_text(encoding="utf-8").lower()


# ---- "Since you last looked" ---------------------------------------------------------------------

def nline(id_, line, at="2026-12-06T11:05:00Z", check=""):
    return {"id": id_, "line": line, "at": at, "check": check}


def news(lines, summary=None, more=0, looked_at=""):
    return {"lines": lines, "summary": summary, "more": more, "looked_at": looked_at}


NEWS = news([nline("change:v2", "Emma made a change at 2026-12-06T11:02:00Z: “Drop Account sign-in”", "2026-12-06T11:02:00Z"),
             nline("claim:w1", "emma-claude-2 started “Keyboard paste” at 2026-12-06T11:05:00Z",
                   check="Its demo step worked at 2026-12-06T11:20:00Z.")])


def test_since_you_last_looked_shows_each_line_with_its_check_above_the_decision_and_a_seen_button():
    html = block(go(nxt(news=NEWS)))
    said = text(html)
    assert said.startswith("Since you last looked Emma made a change at 11:02: “Drop Account sign-in” "
                           "emma-claude-2 started “Keyboard paste” at 11:05 Its demo step worked at 11:20. Seen Jonathan asked the team")
    assert html.index("Since you last looked") < html.index("The team’s call") and ">Seen<" in html
    assert 'data-tn="seen"' in html and "and " not in said.split("Seen")[0].split("11:20.")[1]


def test_more_than_four_shows_and_n_more_and_a_working_summary_says_so():
    lines = [nline(f"claim:w{i}", f"emma-claude-2 started “Work {i}” at 2026-12-06T11:0{i}:00Z") for i in range(5, 9)]
    html = block(go(nxt(news=news(lines, {"state": "working"}, more=3))))
    assert "and 3 more" in text(html) and "All-Nighter is writing it up…" in text(html) and "Work 8" in text(html)
    failed = block(go(nxt(news=news(lines, {"state": "failed", "reason": "Anthropic is busy. Try again in a minute."}, more=3))))
    assert "and 3 more" in text(failed) and 'class="tn-fail">Anthropic is busy. Try again in a minute.<' in failed


def test_a_ready_summary_shows_its_sentences_with_marks_and_the_checks_of_the_lines_it_cites_and_not_the_lines():
    summary = {"state": "ready", "reason": "", "sentences": [
        {"text": "Emma started Keyboard paste at 2026-12-06T11:05:00Z and its demo step worked.", "rests": ["claim:w1"],
         "lines": [{"line": "emma-claude-2 started “Keyboard paste” at 2026-12-06T11:05:00Z", "check": "Its demo step worked at 2026-12-06T11:20:00Z."}]},
        {"text": "Jonathan asked for the saver.", "rests": ["message:m1"], "lines": [{"line": "Jonathan sent a message", "check": ""}]}]}
    lines = [nline(f"claim:w{i}", f"line {i}") for i in range(4)]
    html = block(go(nxt(news=news(lines, summary, more=6))))
    said = text(html)
    assert said.startswith("Since you last looked Emma started Keyboard paste at 11:05 and its demo step worked. 1 Its demo step worked at 11:20. Jonathan asked for the saver. 1 Seen")
    assert "line 1" not in said and "more" not in said.split("Seen")[0]
    assert 'title="emma-claude-2 started “Keyboard paste” at 11:05 Its demo step worked at 11:20."' in html


def test_with_no_news_nothing_of_this_part_shows_and_news_alone_shows_when_no_decision_waits():
    assert "Since you last looked" not in block(go(nxt(news=news([]))))
    assert "Since you last looked" not in block(go(nxt()))
    alone = block(go(nxt(item=None, more=0, happened="", suggestion={"state": "none"}, news=NEWS)))
    assert text(alone).startswith("Since you last looked Emma made a change") and "team’s call" not in alone and ">Seen<" in alone


def test_seen_posts_to_seen_and_the_answer_replaces_the_block():
    after = nxt(news=news([]))
    out = go(nxt(news=NEWS), steps=[{"click": {"attrs": {"data-tn": "seen"}}}], extra={"/api/talk/next/seen": after})
    assert [(p["path"], json.loads(p["body"])) for p in out["posted"]] == [("/api/talk/next/seen", {})]
    assert "Since you last looked" not in block(out) and "The team’s call" in block(out)


def test_a_refused_seen_says_so_and_keeps_the_news():
    refused = {"$status": 500, "$body": {"ok": False, "reason": "what you saw could not be kept (Disk full)"}}
    out = go(nxt(news=NEWS), steps=[{"click": {"attrs": {"data-tn": "seen"}}}], extra={"/api/talk/next/seen": refused})
    assert "Emma made a change" in block(out) and "what you saw could not be kept (Disk full)" in text(block(out))


def test_every_news_text_is_escaped():
    bad = "<img src=x onerror=alert(1)>"
    summary = {"state": "ready", "reason": "", "sentences": [{"text": bad, "rests": ["a"], "lines": [{"line": bad + '" onmouseover="x', "check": bad}]}]}
    html = block(go(nxt(news=news([nline("a", bad, check=bad)], summary, more=5))))
    plain = block(go(nxt(news=news([nline("a", bad, check=bad)]))))
    for h in (html, plain):
        assert "<img" not in h and h.count("&lt;img src=x onerror=alert(1)&gt;") >= 2
    assert 'onmouseover="x' not in html.replace("&quot;", "")
