"""The shared compare view (src/gatekeeper/app/compare-view.js, App.compare), run in node through tests/js/app_harness.cjs on
stand-in COMPARE answers written to the contract (the answer's `compare` of GET /api/design/<round id>). The server's
routes are tested with the server; here a pick is posted to a made-up route."""
import json
import re

from test_pageserver import run_app

VIEW = "compare-view.js"
ROUND = "designround-emma-laptop-0123456789abcdef"
PICK_URL = f"/api/design/{ROUND}/pick"
EVIL = "<img src=x onerror=alert(1)>"


def item(n, **kw):
    d = {"n": n, "label": str(n), "title": f"Version {n} title", "url": f"/api/pictures/{n}{'a' * 63}.png", "width": 800, "height": 600,
         "picture": f"picture-emma-laptop-000000000000000{n}", "files": [f"src/File{n}.tsx", "src/Shared.tsx"],
         "branch": f"design/ab12cd34-v{n}", "state": "open", "try": None}
    d.update(kw)
    return d


def compare(**kw):
    d = {"kind": "design", "id": ROUND, "title": "the Paste step",
         "now": {"label": "Now", "url": "/api/pictures/" + "f" * 64 + ".png", "width": 800, "height": 600},
         "items": [item(n) for n in (1, 2, 3, 4)], "advice": {"n": 2, "why": "It keeps the row clear", "by": "agent-emma"},
         "pick": None, "can_pick": True, "pick_url": PICK_URL, "open": f"#/compare/{ROUND}"}
    d.update(kw)
    return d


def run(steps, answers=None):
    return run_app({"defaults": False, "hash": "", "answers": dict(answers or {}), "steps": steps}, VIEW)


def draw(spec, opts=None):
    out = run([{"eval": "App.compare.html(%s, %s)" % (json.dumps(spec), json.dumps(opts))}])
    return out["values"][-1]


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"').replace("&amp;", "&")


def test_a_ready_round_draws_now_then_the_versions_side_by_side():
    h = draw(compare())
    assert h.count('class="cv-tile cv-item') == 4 and h.count("cv-now") == 1
    assert h.index("cv-now") < h.index('data-cv-n="1"') < h.index('data-cv-n="4"')   # the small "Now" sits at the left
    t = text(h)
    assert "4 versions" in t and "of the Paste step" not in t and "Now" in t and "Version 3 title" in t
    assert h.count('class="btn sm pri cv-pick"') == 4 and 'data-cv-pick="3"' in h
    assert h.count('class="cv-badge"') == 4 and 'aspect-ratio:800 / 600' in h   # a number badge and the picture's own ratio
    assert h.count(">Pin a note</a>") == 4 and 'href="#/pins/picture-emma-laptop-0000000000000003"' in h
    assert h.count("<details class=\"cv-files\"") == 4 and "src/File2.tsx" in h
    assert "Mix them in words" in t and 'data-cv-send="' + ROUND + '"' in h


def test_the_advised_version_has_the_quiet_mark_and_the_why_sits_under_the_row():
    h = draw(compare())
    tile2 = re.search(r'<div class="cv-tile cv-item[^"]*" data-cv-n="2">.*?(?=<div class="cv-tile|</div><div class="cv-why)', h, re.S).group(0)
    assert "cv-advised" in tile2 and "All-Nighter’s pick" in tile2
    assert h.count("cv-mark") == 1
    assert h.index("cv-why") > h.index('data-cv-n="4"')
    assert "All-Nighter’s pick: 2, “It keeps the row clear”" in text(h)
    assert "cv-mark" not in draw(compare(advice=None)) and "cv-why" not in draw(compare(advice=None))


def test_without_can_pick_there_is_no_pick_button_and_no_mix_box_but_a_pin_note_stays():
    h = draw(compare(can_pick=False))
    assert "cv-pick" not in h and "cv-mix" not in h and "cv-send" not in h
    assert h.count(">Pin a note</a>") == 4


def test_a_picked_round_outlines_the_picked_tile_and_dims_the_others_with_their_branch():
    items = [item(1, state="kept"), item(2, state="picked"), item(3, state="kept"), item(4, state="kept")]
    h = draw(compare(items=items, pick={"n": 2, "words": "", "by": "emma", "at": "2026-12-10T12:00:00Z"}))
    assert "cv-pick" not in h.replace("cv-picked", "")   # no "Pick this" once picked
    assert re.search(r'cv-item cv-picked[^"]*" data-cv-n="2"', h) and h.count("cv-item cv-kept") == 3
    t = text(h)
    assert "Kept on design/ab12cd34-v1" in t and "Kept on design/ab12cd34-v4" in t and "Kept on design/ab12cd34-v2" not in t
    assert "Picked" in t and "Mixed:" not in t


def test_a_mix_shows_its_words_and_keeps_every_tile():
    items = [item(n, state="kept") for n in (1, 2, 3, 4)]
    h = draw(compare(items=items, pick={"n": None, "words": "left side of 1, right side of 3", "by": "emma", "at": "x"}))
    assert "Mixed: “left side of 1, right side of 3”" in text(h)
    assert h.count("cv-item cv-kept") == 4 and "cv-item cv-picked" not in h


def test_a_version_with_no_picture_says_so_and_has_no_pin_note_link():
    h = draw(compare(items=[item(1, url="", picture=""), item(2)]))
    assert "No picture was taken" in text(h) and h.count(">Pin a note</a>") == 1
    assert "1 version" not in text(h) and "2 versions" in text(h)


def test_compact_is_the_same_layout_with_its_own_class():
    wide, small = draw(compare()), draw(compare(), {"compact": True})
    assert 'class="cv"' in wide and 'class="cv cv-compact"' in small
    assert re.sub(r'class="cv cv-compact"', 'class="cv"', small) == wide


def test_every_server_text_is_escaped():
    bad = compare(title=EVIL, now={"label": EVIL, "url": "/x.png", "width": 1, "height": 1},
                  items=[item(1, title=EVIL, branch=EVIL, files=[EVIL], state="kept", url='"><script>x</script>'), item(2, state="kept")],
                  advice={"n": 1, "why": EVIL, "by": EVIL}, pick={"n": None, "words": EVIL, "by": "emma", "at": "x"})
    h = draw(bad)
    assert "<img src=x" not in h and "<script" not in h and "onerror=alert(1)>" not in h.replace("onerror=alert(1)&gt;", "")
    assert "&lt;img src=x onerror=alert(1)&gt;" in h


def attach_steps():
    return [{"eval": "window.__n = 0; App.redraw = function () { window.__n++; }; App.compare.attach(document.getElementById('scr')); App.compare.attach(document.getElementById('scr')); 1"}]


def pick_btn(n):
    return {"click": {"attrs": {"data-cv-pick": str(n), "data-cv-id": ROUND, "data-cv-url": PICK_URL}, "tag": "BUTTON"}}


def test_a_pick_posts_n_as_json_and_redraws_once():
    out = run(attach_steps() + [pick_btn(3), {"eval": "window.__n"}], {PICK_URL: {"pick": "designpick-x", "message": ""}})
    assert [(p["path"], json.loads(p["body"])) for p in out["posted"]] == [(PICK_URL, {"n": 3})]   # attached twice, one listener
    assert out["values"][-1] == 1


def test_a_mix_posts_the_words_and_empty_words_do_nothing():
    mix = {"click": {"attrs": {"data-cv-send": ROUND, "data-cv-id": ROUND, "data-cv-url": PICK_URL}, "tag": "BUTTON"}}
    typed = lambda v: {"input": {"attrs": {"data-cv-words": ROUND}, "value": v, "tag": "TEXTAREA"}}
    empty = run(attach_steps() + [mix, typed("   "), mix], {PICK_URL: {"pick": "x", "message": ""}})
    assert empty["posted"] == []
    out = run(attach_steps() + [typed("  left side of 1, right side of 3 "), mix], {PICK_URL: {"pick": "x", "message": ""}})
    assert [json.loads(p["body"]) for p in out["posted"]] == [{"words": "left side of 1, right side of 3"}]


def test_a_refusal_shows_its_plain_reason_and_the_buttons_come_back():
    reason = "that round has no versions yet"
    spec = compare()
    out = run(attach_steps() + [pick_btn(1), {"eval": "App.compare.html(%s)" % json.dumps(spec)}, pick_btn(2)],
              {PICK_URL: {"$status": 409, "$body": {"ok": False, "reason": reason}}})
    assert reason in text(out["values"][-1]) and 'role="status"' in out["values"][-1]
    assert len(out["posted"]) == 2   # not left disabled after the refusal
    assert " disabled" not in out["values"][-1]
    unreached = run(attach_steps() + [pick_btn(1), {"eval": "App.compare.html(%s)" % json.dumps(spec)}], {PICK_URL: {"$fail": True}})
    assert "The server could not be reached." in text(unreached["values"][-1])


def test_a_pick_on_its_way_shows_the_buttons_disabled():
    js = "window.__c = 0; App.post = function () { window.__c++; return new Promise(function () {}); }; 1"
    out = run(attach_steps() + [{"eval": js}, pick_btn(1), {"eval": "App.compare.html(%s)" % json.dumps(compare())}])
    h = out["values"][-1]
    assert h.count(" disabled") == 5 and "Sending…" in h   # four Pick this and Send
    again = run(attach_steps() + [{"eval": js}, pick_btn(1), pick_btn(2), {"eval": "window.__c"}])
    assert again["values"][-1] == 1   # the second press while the first is on its way is ignored


def test_the_stage_draws_the_versions_big_with_the_pick_outlined_and_use_this():
    h = draw(compare(), {"stage": True, "who": "emma-claude"})
    t = text(h)
    assert 'class="cv cv-stage"' in h and "cv-head" not in h and "4 versions" not in t and h.count("cv-now") == 1
    assert h.index("cv-why-top") < h.index('class="cv-row"') and "emma-claude’s pick: 2 It keeps the row clear" in t and "—" not in h and '<div class="cv-why-text">It keeps the row clear</div>' in h
    assert h.count('class="cv-tile cv-item cv-open cv-advised"') == 1 and 'cv-advised" data-cv-n="2"' in h
    assert h.count(">Use this</button>") == 4 and "Pick this" not in t and "Pin a note" not in t and "Files" not in t and "Mix them in words" not in t
    assert "emma-claude" in text(draw(compare(), {"stage": True, "who": "emma-claude"}))
    assert "All-Nighter’s pick: 2 It keeps the row clear" in text(draw(compare(), {"stage": True}))


def test_the_stage_after_a_pick_outlines_the_used_version_and_keeps_the_others():
    spec = compare(items=[item(1, state="kept"), item(2, state="picked"), item(3, state="kept"), item(4, state="kept")],
                   pick={"n": 2, "words": "", "by": "emma", "at": "x"})
    h = draw(spec, {"stage": True})
    assert "Use this" not in text(h) and "Kept on design/ab12cd34-v1" in text(h) and "cv-picked" in h
    assert "cv-state-kept s12 t3\">Kept on" not in h and "cv-branch\">Kept on design/ab12cd34-v1</li>" in h and "cv-branch\">Kept on design/ab12cd34-v2" not in h   # the stage keeps the branch in the Files fold


def test_without_the_stage_option_the_view_draws_as_before():
    h = draw(compare())
    assert "cv-stage" not in h and "cv-why-top" not in h and "Use this" not in text(h) and "Pin a note" in text(h) and "Files" in text(h)


def test_every_pick_line_and_label_names_the_same_helper():
    spec = compare(advice={"n": 2, "why": "It keeps the row clear", "by": "agent-emma", "who": "emma-claude"})
    for h in (draw(spec), draw(spec, {"stage": True}), draw(spec, {"compact": True}), draw(spec, {"stage": True, "who": "emma-claude"})):
        assert "All-Nighter" not in text(h) and text(h).count("emma-claude’s pick") == 2
    assert 'class="cv-mark s12">emma-claude’s pick<' in draw(spec)
    assert "kim-claude’s pick: 2" in text(draw(spec, {"stage": True, "who": "kim-claude"}))
