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


def run(tmp_path, steps, second, *more):
    saved, dock.CHAT = dock.CHAT, CHAT
    try:
        return go(tmp_path, [feed(team=[msg(1, "a")]), feed(team=second)] + [feed(team=m) for m in more], chat=True, steps=steps)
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


CMP_FEED = [msg(1, "a"), msg(2, "emma-claude made 4 versions", **CMP)]
LATER = CMP_FEED + [msg(3, "AI helpers decided something")]


def test_a_line_after_the_versions_keeps_their_top_in_view(tmp_path):
    out = run(tmp_path, [{"fire": 4000}, SCROLL, {"fire": 4000}, SCROLL], CMP_FEED, LATER)
    assert out["steps"][1]["value"] == 600 and out["steps"][3]["value"] == 600


def test_a_person_who_scrolled_after_the_versions_is_left_alone_when_a_line_follows(tmp_path):
    out = run(tmp_path, [{"fire": 4000}, {"eval": "window.__body.scrollTop = 900"}, {"fire": 4000}, SCROLL], CMP_FEED, LATER)
    assert out["steps"][3]["value"] == 900


# the dock lists the versions message above older lines, so it is not the last message
UNDER = [msg(1, "a"), msg(2, "emma-claude made 4 versions", **CMP), msg(3, "Jonathan made a change at 11:02")]


def test_versions_listed_above_an_older_line_still_have_their_top_at_the_top_of_the_list(tmp_path):
    out = run(tmp_path, [{"fire": 4000}, SCROLL], UNDER)
    assert out["steps"][1]["value"] == 600


def test_versions_already_shown_do_not_pin_again(tmp_path):
    out = run(tmp_path, [{"fire": 4000}, {"eval": "window.__body.scrollTop = 900"}, {"fire": 4000}, SCROLL], UNDER, UNDER + [msg(4, "later")])
    assert out["steps"][3]["value"] == 900
