"""The Pins screen's design-option parts (src/gatekeeper/app/screen-pins.js with compare-view.js): the pin card's "Show me
options" check box and the compare strip under a big picture, only while the switch `pins_options` is on. Stand-in answers in
the shape of GET /api/pins, GET /api/design and GET /api/design/<round id>; run in node through tests/js/app_harness.cjs."""
import json

from test_compare_view import ROUND, compare
from test_pageserver import run_app
from test_screen_pins import KEYBOARD, LAYER, PICTURE, PICTURE2, HASH2, SCREEN, answer, call, field, pic, pin, posts, press, sel, text

VIEW = "compare-view.js"
ON = {"pins": True, "pins_options": True}
PINS_ONLY = {"pins": True}
MARK = call("App.screenDef('pins').onAdd({x: 0.25, y: 0.5, w: 0, h: 0})")
BOX = 'data-pn-chk="options"'


def run(ans=None, steps=(), switches=ON, hash_="#/pins/" + PICTURE, extra=None, files=(LAYER, VIEW, SCREEN)):
    answers = {"/api/switches": switches, "/api/pins": answer() if ans is None else ans}
    answers.update(extra or {})
    return run_app({"hash": hash_, "answers": answers, "steps": list(steps)}, *files)


def saved(**kw):
    return {**answer([pin("pin-a")], **kw), "pin": "pin-new", "n": 2, "to": []}


def box_of(html):
    i = html.index(BOX)
    return html[html.rindex("<label", 0, i):html.index("</label>", i)]


def chk(value):
    return {"input": {"attrs": {"data-pn-chk": "options"}, "value": value, "tag": "INPUT"}}


def body_of(out):
    return [b for p, b in posts(out) if p == "/api/pins"]


def test_the_box_is_on_the_card_only_with_the_switch_on():
    on = run(steps=[MARK])
    assert "Show me options" in text(box_of(on["screen"]))
    for sw in (PINS_ONLY, {"pins": True, "pins_options": False}):
        off = run(steps=[MARK], switches=sw)
        assert "pn-card" in off["screen"] and BOX not in off["screen"] and "options" not in text(off["screen"]).lower()


def test_the_box_ticks_itself_on_the_look_and_option_words_until_it_is_touched():
    for words, ticked in (("This looks cramped", True), ("make it UGLY no more", True), ("show me options", True),
                          ("Move this above the row", False), ("the aligned thing", False)):
        out = run(steps=[MARK, field("words", words), sel("card-part", KEYBOARD["id"])])
        assert (" checked" in box_of(out["screen"])) is ticked, words
    # touched: the person's own tick stays whatever the words say
    off = run(steps=[MARK, field("words", "ugly"), chk("false"), sel("card-part", KEYBOARD["id"])])
    assert " checked" not in box_of(off["screen"])
    on = run(steps=[MARK, field("words", "Move this"), chk("true"), sel("card-part", KEYBOARD["id"])])
    assert " checked" in box_of(on["screen"])


def test_on_a_version_picture_the_box_is_ticked_fixed_and_says_another_round():
    pics = [pic(source="design-version")]
    out = run(answer(pictures=pics), steps=[MARK])
    b = box_of(out["screen"])
    assert " checked" in b and " disabled" in b and "Pin for another round of options" in text(b) and "Show me options" not in text(b)


def test_the_post_carries_options_true_or_false_with_the_switch_on_and_nothing_with_it_off():
    ugly = run(steps=[MARK, field("words", "ugly"), press("save-pin")], extra={"/api/pins": [answer(), saved()]})
    assert body_of(ugly)[0]["options"] is True
    plain = run(steps=[MARK, field("words", "Move this"), press("save-pin")], extra={"/api/pins": [answer(), saved()]})
    assert body_of(plain)[0]["options"] is False
    touched = run(steps=[MARK, field("words", "ugly"), chk("false"), press("save-pin")], extra={"/api/pins": [answer(), saved()]})
    assert body_of(touched)[0]["options"] is False
    version = run(answer(pictures=[pic(source="design-version")]), steps=[MARK, field("words", "Move this"), press("save-pin")],
                  extra={"/api/pins": [answer(pictures=[pic(source="design-version")]), saved()]})
    assert body_of(version)[0]["options"] is True
    off = run(steps=[MARK, field("words", "ugly"), press("save-pin")], switches=PINS_ONLY, extra={"/api/pins": [answer(), saved()]})
    assert "options" not in body_of(off)[0]


def test_a_saved_pin_starts_the_next_card_untouched():
    out = run(steps=[MARK, field("words", "ugly"), chk("false"), press("save-pin"), MARK, field("words", "ugly"), sel("card-part", KEYBOARD["id"])],
              extra={"/api/pins": [answer(), saved()]})
    assert " checked" in box_of(out["screen"])


def round_(rid, picture=PICTURE, state="ready", owner=True):
    return {"id": rid, "at": "2026-12-10T12:00:00Z", "by": "emma", "count": 4, "state": state,
            "pin": {"id": "pin-a", "n": 1, "words": "ugly, show me options", "picture": picture, "x": 0.4, "y": 0.5, "w": 0, "h": 0},
            "owner": {"id": "agent-emma", "name": "emma-claude"} if owner else None}


DESIGN = {"switched_on": True, "can_record": True, "why": "", "rounds": [
    round_(ROUND), round_("designround-emma-laptop-aaaaaaaaaaaaaaaa", picture=PICTURE2, state="ready"),
    round_("designround-emma-laptop-bbbbbbbbbbbbbbbb", state="waiting")]}


def design_extra():
    return {"/api/design": DESIGN, f"/api/design/{ROUND}": {"round": DESIGN["rounds"][0], "compare": compare()}}


def test_the_compare_strip_of_each_round_started_on_this_picture_is_drawn_compact_under_the_picture():
    pics = [pic(), pic(PICTURE2, HASH2)]
    out = run(answer([pin("pin-a")], pictures=pics), extra=design_extra())
    s = out["screen"]
    assert s.count('class="cv cv-compact"') == 1 and "Options for this picture" in text(s)
    assert s.index("pn-hint") < s.index("pn-opts")   # under the big picture
    assert "Options for pin 1: “ugly, show me options”" in text(s)
    assert "The versions are being made." in text(s)   # the waiting round has no pictures yet
    assert "/api/design" in out["fetched"] and f"/api/design/{ROUND}" in out["fetched"]
    assert "/api/design/designround-emma-laptop-aaaaaaaaaaaaaaaa" not in out["fetched"]   # another picture's round is not read
    other = run(answer([pin("pin-a")], pictures=pics), hash_="#/pins/" + PICTURE2, extra=design_extra())
    assert f'data-cv="{ROUND}"' not in other["screen"] and "designround-emma-laptop-aaaaaaaaaaaaaaaa" in other["screen"]


def test_with_the_switch_off_the_screen_is_what_it_was_and_asks_nothing_of_design():
    spec = dict(steps=[MARK], extra=design_extra())
    before = run(switches=PINS_ONLY, files=(LAYER, SCREEN), **spec)
    after = run(switches=PINS_ONLY, **spec)
    for k in ("sb", "tb", "screen"):
        assert after[k] == before[k]
    assert not any(p.startswith("/api/design") for p in after["fetched"]) and "pn-opts" not in after["screen"]
    list_view = run(switches=PINS_ONLY, hash_="#/pins", extra=design_extra())
    assert not any(p.startswith("/api/design") for p in list_view["fetched"])


def test_a_picture_with_no_round_shows_no_strip():
    out = run(extra={"/api/design": {"switched_on": True, "can_record": True, "why": "", "rounds": []}})
    assert "pn-opts" not in out["screen"] and "/api/design" in out["fetched"]


def test_a_waiting_or_unowned_round_shows_its_one_line_and_is_never_fetched():
    rounds = [round_("designround-emma-laptop-cccccccccccccccc", state="waiting"),
              round_("designround-emma-laptop-dddddddddddddddd", state="unowned", owner=False),
              round_(ROUND, state="ready")]
    extra = {"/api/design": {**DESIGN, "rounds": rounds}, f"/api/design/{ROUND}": {"round": rounds[2], "compare": compare()}}
    out = run(answer([pin("pin-a")], pictures=[pic()]), extra=extra)
    s, shown = out["screen"], text(out["screen"])
    assert "The versions are being made." in shown and "No helper works on this part yet, so the versions wait for one." in shown
    assert "0 versions" not in shown and s.count('class="cv cv-compact"') == 1
    assert f"/api/design/{ROUND}" in out["fetched"]
    assert not any("cccccccccccccccc" in p or "dddddddddddddddd" in p for p in out["fetched"])


def test_the_servers_round_error_shows_in_the_new_pins_foot_line():
    said = "that pin already started a design round, so nothing was recorded"
    both = answer([pin("pin-a"), pin("pin-new", n=2)])
    back = {**both, "pin": "pin-new", "n": 2, "to": [], "round_error": said}
    out = run(steps=[MARK, field("words", "ugly"), press("save-pin")], extra={"/api/pins": back})   # read and write share one answer
    assert said in text(out["screen"])
    clean = run(steps=[MARK, field("words", "ugly"), press("save-pin")], extra={"/api/pins": {**back, "round_error": ""}})
    assert said not in text(clean["screen"])
