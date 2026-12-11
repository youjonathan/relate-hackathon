"""The Design screen's way back to the product (screen-design.js, #/design): the old round's versions stay away until a new
round answers, the used version alone is outlined, and "Back to the product" answers the keyboard."""
from pathlib import Path

from test_compare_view import ROUND, compare, item, text
from test_screen_design import KEYBOARD, nxt, pin, pins_answer, point, press, rnd, run, staged, words, design, posts

APP = Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app"


def key(k="Enter"):
    return {"keydown": {"key": k, "attrs": {"data-dz": "back"}, "tag": "SPAN"}}


def test_back_to_the_product_answers_enter_and_space():
    for k in ("Enter", " "):
        s = run([key(k)], **staged())["screen"]
        assert 'class="dz-pic"' in s and "dz-stage" not in s, k
    assert "dz-stage" in run([key("a")], **staged())["screen"]


def test_a_change_with_no_round_after_going_back_leaves_the_product_in_view():
    kw = staged()
    kw["extra"] = {**kw["extra"], "/api/pins": {**kw["pins"], "pin": "pin-new", "n": 2, "to": []}}
    out = run([press("back"), point(), words("Move this up"), press("change")], **kw)
    s = out["screen"]
    assert 'class="dz-pic"' in s and "dz-stage" not in s and len(posts(out)) == 1


def test_options_answered_with_a_round_error_keep_the_product_and_show_the_error():
    kw = staged()
    kw["extra"] = {**kw["extra"], "/api/pins": {**kw["pins"], "pin": "pin-new", "n": 2, "round_error": "No helper is free"}}
    out = run([press("back"), point(), words("ugly"), press("options")], **kw)
    s = out["screen"]
    assert "dz-stage" not in s and 'class="dz-pic"' in s and "No helper is free" in text(s)


def test_the_next_round_refused_keeps_the_stage_and_shows_the_error():
    kw = staged()
    kw["extra"] = {**kw["extra"], "/api/pins": {**kw["pins"], "pin": "pin-b", "n": 2, "round_error": "No helper is free"}}
    s = run([nxt("Make the row taller"), press("next")], **kw)["screen"]
    assert "dz-stage" in s and "No helper is free" in text(s)


def test_a_version_used_other_than_the_advised_one_is_the_only_outlined_tile():
    picked = compare(items=[item(1, state="kept"), item(2, state="kept"), item(3, state="picked"), item(4, state="kept")],
                     pick={"n": 3, "words": "", "by": "emma", "at": "x"}, can_pick=True)
    kw = staged()
    kw["extra"] = {**kw["extra"], f"/api/design/{ROUND}": {"round": rnd("picked", pick={"n": 3, "words": "", "by": "emma", "at": "x", "id": "p", "message": "m"}), "compare": picked}}
    kw["des"] = design([rnd("picked")])
    s = run(**kw)["screen"]
    assert s.count("cv-advised") == 1 and s.count("cv-picked") >= 1 and 'cv-advised" data-cv-n="2"' in s
    css = (APP / "compare-view.css").read_text(encoding="utf-8")
    assert ".cv-stage .cv-row:has(.cv-picked) .cv-advised:not(.cv-picked){border-color:transparent;box-shadow:none}" in css
    assert ".cv-stage .cv-advised,.cv-stage .cv-picked{border-color:var(--accent)" in css
