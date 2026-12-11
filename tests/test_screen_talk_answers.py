"""An agent's question to the team on the screen (src/gatekeeper/app/talk-chat.js), run in node through
tests/js/app_harness.cjs on a made-up feed in the shape of `GET /api/talk/chat`: the question as plain text (the answer is typed in the dock's box), and the answered shapes."""
import re

from test_talk_chat_screen import draw, feed, msg, reply_btn, scr

Q = msg("t1:helperq", "emma-claude asks the team: “Passkeys or passwords?”", buttons=[reply_btn("answer", "Send to emma-claude")],
        edit={"label": "", "text": "", "max": 500, "placeholder": "Answer emma-claude"})


def test_the_question_is_plain_text_with_no_box_and_no_button_and_sends_nothing_by_itself():
    html, steps, _ = draw(feed(Q), steps=[{"eval": "window.__calls"}])
    assert "emma-claude</span> asks the team: “Passkeys or passwords?”" in html
    assert not re.search(r"<textarea|<input|<button|tc-edit|tc-pill|Send to", html)   # the answer is typed in the dock's one box
    assert steps[0]["value"] == []                       # nothing was sent


def test_an_answered_question_has_no_box_and_the_answer_shows_on_the_right_with_its_status_lines():
    asked = msg("t1:helperq", "emma-claude asks the team: “Passkeys or passwords?”")
    mine = msg("t1:helpera", "Passkeys.", frm="me", by="jonathan", note="Sent to emma-claude. It has not heard it yet.")
    html, _, _ = draw(feed(asked, mine))
    assert "tc-edit" not in html and "tc-pill" not in html
    assert 'tc-row tc-me' in html and "Passkeys." in html and "Sent to" in html and "It has not heard it yet." in html
    theirs = msg("t1:helpera", "Matthew answered: “Passkeys.”", note="It heard it at 11:07.")
    html, _, _ = draw(feed(asked, theirs))
    assert "Matthew answered: “Passkeys.”" in scr({"els": {"scr": html}}) and "tc-edit" not in html and "It heard it at 11:07." in html
