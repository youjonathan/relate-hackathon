"""Talk's chat draws a message's `compare` through App.compare (src/gatekeeper/app/talk-chat.js), only with the switch
`pins_options` on. Run in node through tests/js/app_harness.cjs on a made-up feed."""
import json

from test_compare_view import ROUND, compare, text
from test_pageserver import run_app
from test_talk_chat_screen import feed, msg

FILES = ("compare-view.js", "talk-chat.js")


def draw(f, switches):
    first = "App.talkChat(document.getElementById('scr'), 'team', %s, function () { return new Promise(function () {}); }); 1" % json.dumps(f)
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": switches}, "steps": [{"eval": first}]}, *FILES)
    return out["steps"][0]["els"]["scr"], out


def ready(**over):
    return msg("m1", "emma-claude made 4 versions of the Paste step. emma-claude’s pick: 2, “one line of why”.", compare=compare(),
               buttons=[{"id": "b1", "label": "Open side by side", "kind": "open", "href": f"#/compare/{ROUND}"}], **over)


def test_a_messages_compare_is_drawn_compact_under_its_text_only_with_the_switch_on():
    on, out = draw(feed(ready()), {"pins": True, "pins_options": True})
    assert on.count('class="cv cv-compact"') == 1 and on.index("tc-say") < on.index("cv-compact")
    assert "Open side by side" in text(on) and on.count("cv-item") >= 4
    assert out["steps"][0]["els"]["scr"] and out["values"][-1] == 1
    for sw in ({"pins": True}, {"pins": True, "pins_options": False}, {}):
        off, _ = draw(feed(ready()), sw)
        assert 'class="cv' not in off and "made 4 versions of the Paste step" in off


def test_a_message_with_no_compare_is_what_it_was_and_the_view_is_attached_once():
    plain, _ = draw(feed(msg("m1", "Who takes Keyboard row?")), {"pins_options": True})
    assert 'class="cv' not in plain
    first = "var el = document.getElementById('scr'); App.talkChat(el, 'team', %s, function () {}); App.talkChat(el, 'team', %s, function () {}); el.__cvAttached === true"
    f = json.dumps(feed(ready()))
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {"pins_options": True}}, "steps": [{"eval": first % (f, f)}]}, *FILES)
    assert out["values"][-1] is True and len(out["steps"][0]["els"]["scr"].split('class="cv cv-compact"')) == 2
