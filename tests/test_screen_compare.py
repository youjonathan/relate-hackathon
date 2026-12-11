"""The compare screen (src/gatekeeper/app/screen-compare.js, #/compare/<round id>), run in node through tests/js/app_harness.cjs
with stand-in answers in the shape of GET /api/design/<round id>."""
import json

from test_compare_view import PICK_URL, ROUND, compare, item, text
from test_pageserver import run_app

FILES = ("compare-view.js", "screen-compare.js")
ON = {"pins": True, "pins_options": True}


def round_(**kw):
    d = {"id": ROUND, "state": "ready", "picture": {"id": "picture-emma-laptop-0123456789abcdef", "step_title": "Paste step"}}
    d.update(kw)
    return d


def run(steps=(), switches=ON, answer=None, hash_="#/compare/" + ROUND, extra=None):
    answers = {"/api/switches": switches, f"/api/design/{ROUND}": {"round": round_(), "compare": compare()} if answer is None else answer}
    answers.update(extra or {})
    return run_app({"defaults": False, "hash": hash_, "answers": answers, "steps": list(steps)}, *FILES)


def test_the_screen_draws_the_compare_wide_with_a_heading_and_a_back_link():
    out = run()
    s = out["screen"]
    assert "cm-wrap" in s and 'class="cv"' in s and "cv-compact" not in s
    assert "Options for the Paste step" in text(s) and 'data-go="#/pins"' in s and "All pins" in text(s)
    assert s.count("cv-item") >= 4 and f"/api/design/{ROUND}" in out["fetched"]
    assert "Options" in out["tb"] and "Compare" not in out["sb"]   # no side bar row


def test_a_round_whose_picture_has_no_step_title_is_headed_a_picture():
    out = run(answer={"round": round_(picture=None), "compare": compare(title="a picture")})
    assert "Options for a picture" in text(out["screen"])


def test_the_address_is_unknown_unless_both_switches_are_on():
    for sw in ({"pins": True}, {"pins_options": True}, {"pins": True, "pins_options": False}, {}):
        out = run(switches=sw)
        assert "cm-wrap" not in out["screen"], sw
        assert not any(p.startswith("/api/design") for p in out["fetched"]), sw
    assert "cm-wrap" in run()["screen"]


def test_a_round_that_is_not_there_says_so_in_one_plain_line():
    out = run(answer={"$status": 404, "$body": {"ok": False, "reason": "there is no such round"}})
    t = text(out["screen"])
    assert "There is no such round here." in t and "cv-item" not in out["screen"]


def test_a_pick_posts_and_the_screen_reads_the_round_again():
    picked = compare(items=[item(1, state="kept"), item(2, state="picked"), item(3, state="kept"), item(4, state="kept")],
                     pick={"n": 2, "words": "", "by": "emma", "at": "x"})
    click = {"click": {"attrs": {"data-cv-pick": "2", "data-cv-id": ROUND, "data-cv-url": PICK_URL}, "tag": "BUTTON"}}
    out = run([click], extra={f"/api/design/{ROUND}": [{"round": round_(), "compare": compare()}, {"round": round_(state="picked"), "compare": picked}],
                              PICK_URL: {"pick": "designpick-x", "message": "m1"}})
    assert [json.loads(p["body"]) for p in out["posted"]] == [{"n": 2}]
    assert "Kept on design/ab12cd34-v1" in text(out["screen"])
