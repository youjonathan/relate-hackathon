"""An AI helper's question to the team on the screen (src/gatekeeper/app/talk-chat.js), run in node through
tests/js/app_harness.cjs on a made-up feed in the shape of `GET /api/talk/chat`: the question, its small answer box with
its placeholder and its one button, nothing sent without the click, and the answered shapes."""
import re

from test_talk_chat_screen import draw, feed, msg, reply_btn, scr, tap

Q = msg("t1:helperq", "emma-claude asks the team: “Passkeys or passwords?”", buttons=[reply_btn("answer", "Send to emma-claude")],
        edit={"label": "", "text": "", "max": 500, "placeholder": "Answer emma-claude"})


def test_the_question_has_a_small_box_with_its_placeholder_and_one_button_and_sends_nothing_by_itself():
    html, steps, _ = draw(feed(Q), steps=[{"eval": "window.__calls"}])
    assert "emma-claude</span> asks the team: “Passkeys or passwords?”" in html
    assert re.search(r'<textarea class="tc-edit-t tc-edit-s" rows="2" placeholder="Answer emma-claude" maxlength="500" data-tc-edit="t1:helperq"></textarea>', html)
    assert "tc-edit-l" not in html                       # no label over the box
    assert re.findall(r'<button type="button" class="tc-pill"[^>]*>(.*?)</button>', html) == ['Send to <span class="tc-nb">emma-claude</span>']
    assert steps[0]["value"] == []                       # nothing was sent


def test_the_click_sends_the_typed_words_and_only_the_click_does():
    _, steps, _ = draw(feed(Q), steps=[
        {"input": {"attrs": {"data-tc-edit": "t1:helperq"}, "value": "Passkeys."}}, {"eval": "window.__calls"},
        tap("t1:helperq", "answer"), {"eval": "window.__calls"}])
    assert steps[1]["value"] == []
    assert steps[3]["value"] == [["t1:helperq", "answer", "Passkeys."]]


def test_an_answered_question_has_no_box_and_the_answer_shows_on_the_right_with_its_status_lines():
    asked = msg("t1:helperq", "emma-claude asks the team: “Passkeys or passwords?”")
    mine = msg("t1:helpera", "Passkeys.", frm="me", by="jonathan", note="Sent to emma-claude. It has not heard it yet.")
    html, _, _ = draw(feed(asked, mine))
    assert "tc-edit" not in html and "tc-pill" not in html
    assert 'tc-row tc-me' in html and "Passkeys." in html and "Sent to" in html and "It has not heard it yet." in html
    theirs = msg("t1:helpera", "Matthew answered: “Passkeys.”", note="It heard it at 11:07.")
    html, _, _ = draw(feed(asked, theirs))
    assert "Matthew answered: “Passkeys.”" in scr({"els": {"scr": html}}) and "tc-edit" not in html and "It heard it at 11:07." in html
