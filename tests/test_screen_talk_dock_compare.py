"""The Talk dock scrolls to the top of a newest message that carries a design round's versions, not to the end of it, and
leaves the chat alone when the person has scrolled up."""
import test_screen_talk_dock as dock
from test_screen_talk_dock import feed, go, msg

# the chat stand-in draws one row marked data-tc-cmp 600px down a 2000px list and reports where it sits in the body
CHAT = """
App.talkChat = function (el, conv, feed, onReply) {
  window.__body = el;
  el.innerHTML = '<div class="tc-stand-in">' + conv + '</div>';
  var has = feed[conv].messages.some(function (m) { return m.compare; });
  el.scrollHeight = 2000; el.clientHeight = 300;
  if (el.scrollTop === undefined) el.scrollTop = 1700;
  el.getBoundingClientRect = function () { return { top: 100 }; };
  el.querySelectorAll = function (sel) {
    return has && sel === '[data-tc-cmp]' ? [{ getBoundingClientRect: function () { return { top: 100 + 600 - el.scrollTop }; } }] : [];
  };
};
"""
CMP = {"compare": {"id": "r1"}}
SCROLL = {"eval": "window.__body.scrollTop"}


def run(tmp_path, steps, second):
    saved, dock.CHAT = dock.CHAT, CHAT
    try:
        return go(tmp_path, [feed(team=[msg(1, "a")]), feed(team=second)], chat=True, steps=steps)
    finally:
        dock.CHAT = saved


def test_a_newest_message_with_versions_has_its_top_at_the_top_of_the_list(tmp_path):
    out = run(tmp_path, [SCROLL, {"fire": 4000}, SCROLL], [msg(1, "a"), msg(2, "emma-claude made 4 versions", **CMP)])
    assert out["steps"][0]["value"] == 2000 and out["steps"][2]["value"] == 600


def test_a_person_who_scrolled_up_is_left_where_they_are(tmp_path):
    out = run(tmp_path, [{"eval": "window.__body.scrollTop = 500"}, {"fire": 4000}, SCROLL], [msg(1, "a"), msg(2, "emma-claude made 4 versions", **CMP)])
    assert out["steps"][2]["value"] == 500


def test_a_newest_message_without_versions_still_scrolls_to_the_end(tmp_path):
    out = run(tmp_path, [{"fire": 4000}, SCROLL], [msg(1, "a"), msg(2, "plain")])
    assert out["steps"][1]["value"] == 2000
