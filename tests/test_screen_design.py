"""The Design screen (src/gatekeeper/app/screen-design.js, #/design) with the shared compare view's stage, run in node through
tests/js/app_harness.cjs with stand-in answers in the shape of GET /api/pins, GET /api/design and GET /api/design/<round id>.
The harness has no canvas, so drawCopy answers null and a pin posts without `drawn`."""
import json

from test_compare_view import EVIL, PICK_URL, ROUND, compare, item, text
from test_pageserver import run_app
from test_screen_pins import HASH, HASH2, KEYBOARD, PASTE, PICTURE, answer, pic, pin

FILES = ("pin-layer.js", "compare-view.js", "screen-design.js")
ON = {"pins": True, "pins_options": True}
OWNER = {"id": "agent-emma", "name": "emma-claude"}
VER = "version-laptop-q7x2k9ab"
SCREEN_DEF = "App.screenDef('design')"


def point(x=0.4, y=0.5):
    return {"eval": f"{SCREEN_DEF}.onPoint({x}, {y})"}


def words(v):
    return {"input": {"attrs": {"data-dz-field": "words"}, "value": v, "tag": "TEXTAREA"}}


def nxt(v):
    return {"input": {"attrs": {"data-dz-field": "next"}, "value": v, "tag": "TEXTAREA"}}


def press(what):
    return {"click": {"attrs": {"data-dz": what}, "tag": "BUTTON"}}


def step_pic(pid=PICTURE, h=HASH, **kw):
    return pic(pid, h, source="demo-step", step="step-paste", step_title="Paste step", **kw)


def rnd(state="waiting", picture=PICTURE, pin_id="pin-a", n=1, after="", rid=ROUND, owner=OWNER, **kw):
    d = {"id": rid, "at": "2026-12-10T11:05:00Z", "by": "emma", "count": 4, "state": state,
         "pin": {"id": pin_id, "n": n, "words": "ugly", "picture": picture, "x": 0.4213, "y": 0.5, "w": 0, "h": 0},
         "picture": None, "parts": [KEYBOARD], "owner": owner, "after": after,
         "versions": [{"id": f"designversion-{i}", "n": i, "title": f"Version {i} title", "branch": f"design/ab12cd34-v{i}", "by": "agent-emma",
                       "picture": {"id": f"picture-emma-laptop-000000000000000{i}", "hash": str(i) * 64, "ext": "png", "width": 800, "height": 600}}
                      for i in (1, 2, 3, 4)] if state in ("ready", "picked") else [],
         "advice": {"n": 2, "why": "It keeps the row clear", "by": "agent-emma", "at": "x"} if state in ("ready", "picked") else None,
         "pick": {"n": 2, "words": "", "by": "emma", "at": "x", "id": "p", "message": "m"} if state == "picked" else None}
    d.update(kw)
    return d


def design(rounds=(), owners=None):
    return {"switched_on": True, "can_record": True, "why": "", "rounds": list(rounds),
            "owners": {KEYBOARD["id"]: [OWNER]} if owners is None else owners}


def pins_answer(pins=None, pictures=None, **kw):
    a = answer(pins or [], pictures if pictures is not None else [step_pic()], **kw)
    a["helpers"] = [{"id": "agent-emma", "name": "emma-claude"}, {"id": "agent-matthew", "name": "matthew-claude"}]
    return a


def run(steps=(), switches=ON, pins=None, des=None, extra=None, hash_="#/design", **kw):
    answers = {"/api/switches": switches, "/api/pins": pins or pins_answer(), "/api/design": des or design()}
    answers.update(extra or {})
    return run_app({"defaults": kw.pop("defaults", False), "hash": hash_, "answers": answers, "steps": list(steps)}, *FILES)


def posts(out, path="/api/pins"):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == path]


def staged(state="ready", extra=None, **kw):
    cmp = compare(**kw)
    ans = {f"/api/design/{ROUND}": {"round": rnd(state), "compare": cmp}}
    ans.update(extra or {})
    return dict(pins=pins_answer([pin("pin-a", words="ugly")]), des=design([rnd(state)]), extra=ans)


def test_the_address_is_unknown_unless_both_switches_are_on():
    for sw in ({"pins": True}, {"pins_options": True}, {"pins": True, "pins_options": False}, {}):
        out = run(switches=sw)
        assert "dz-wrap" not in out["screen"] and "/api/design" not in out["fetched"], sw
    assert "dz-wrap" in run()["screen"]


def test_pointing_draws_the_newest_demo_step_picture_and_one_quiet_hint():
    older = step_pic("picture-old", HASH, at="2026-12-09T10:00:00Z")
    newer = step_pic("picture-new", HASH2, at="2026-12-10T10:00:00Z")
    other = pic("picture-pasted", "c" * 64, at="2026-12-11T10:00:00Z")   # a pasted picture is not the product
    s = run(pins=pins_answer(pictures=[older, newer, other]))["screen"]
    assert f"/api/pictures/{HASH2}.png" in s and f"/api/pictures/{HASH}.png" not in s and "c" * 64 not in s
    assert 'class="dz-pic"' in s and "--r:1.3333" in s and text(s).count("Click the spot that should change.") == 1
    assert "dz-card" not in s and "dz-marker" not in s


def test_the_plans_picture_drawing_is_the_product_and_its_regions_name_the_part():
    drawing = {"shows": "picture", "picture": {"hash": HASH2, "ext": "png", "width": 800, "height": 600},
               "regions": [{"part": PASTE["id"], "x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5}, {"part": KEYBOARD["id"], "x": 0.3, "y": 0.3, "w": 0.5, "h": 0.5}],
               "parts": [PASTE, KEYBOARD]}
    pics = [step_pic("picture-demo", HASH, at="2026-12-11T10:00:00Z"), pic("picture-drawn", HASH2, at="2026-12-01T10:00:00Z", parts=[])]
    ex = {"/api/product/drawing?version=" + VER: drawing}
    out = run([point(0.1, 0.1), {"eval": "1"}], switches={**ON, "product_drawn": True}, pins=pins_answer(pictures=pics), extra=ex, defaults=True)
    s = out["screen"]
    assert f"/api/pictures/{HASH2}.png" in s and f"/api/pictures/{HASH}.png" not in s
    assert "Paste button" in text(s) and "<select" not in s   # one region holds the spot
    both = run([point(0.4, 0.4)], switches={**ON, "product_drawn": True}, pins=pins_answer(pictures=pics), extra=ex, defaults=True)["screen"]
    assert "<select" in both and both.count("<option") == 2


def test_a_click_opens_the_card_with_the_part_its_owner_and_both_buttons():
    s = run([point()])["screen"]
    assert 'class="dz-card dz-card-r"' in s and "dz-link" in s and "emma-claude works on Keyboard row" in text(s)
    assert '<textarea class="dz-words"' in s and 'class="btn sm dz-change"' in s and 'class="btn sm pri dz-options"' in s
    assert ">Change it<" in s and ">Show me options<" in s and "dz-spot" in s
    no = run([point()], des=design(owners={}))["screen"]
    assert "No agent works on this part yet" in text(no)
    assert "dz-card" not in run([point(), press("close")])["screen"]


def test_each_button_posts_the_pin_with_the_spot_the_part_the_words_and_options():
    ch = run([point(), words("Move this up"), press("change")], extra={"/api/pins": {**pins_answer(), "pin": "pin-new", "n": 1, "to": []}})
    assert posts(ch) == [{"picture": PICTURE, "x": 0.4, "y": 0.5, "w": 0, "h": 0, "words": "Move this up", "parts": [KEYBOARD["id"]], "options": False}]
    op = run([point(0.25, 0.75), words("ugly"), press("options")], extra={"/api/pins": {**pins_answer(), "pin": "pin-new", "n": 1, "to": []}})
    b = posts(op)[0]
    assert b["options"] is True and b["x"] == 0.25 and b["y"] == 0.75 and b["words"] == "ugly" and b["parts"] == [KEYBOARD["id"]]
    assert "dz-card" not in op["screen"]
    none = run([point(), press("options")])
    assert posts(none) == [] and "Write what should change." in text(none["screen"])


def test_the_round_error_shows_in_the_card_and_every_server_text_is_escaped():
    out = run([point(), words("ugly"), press("options")], extra={"/api/pins": {**pins_answer(), "pin": "pin-new", "round_error": EVIL}})
    s = out["screen"]
    assert "dz-card" in s and "<img src=x" not in s and "&lt;img src=x" in s
    odd = run([point()], des=design(owners={KEYBOARD["id"]: [{"id": "a", "name": EVIL}]}))["screen"]
    assert "<img src=x" not in odd and "&lt;img src=x" in odd


def test_a_marker_and_a_quiet_line_stay_while_a_round_waits_and_reading_goes_on_every_four_seconds():
    p = pins_answer([pin("pin-a", words="ugly", to=["agent-emma"])])
    out = run(pins=p, des=design([rnd("waiting")]))
    s = out["screen"]
    assert s.count("dz-marker") == 1 and "emma-claude is making 4 versions" in text(s) and "left:42.13%" in s and 4000 in out["pending"]
    un = run(pins=p, des=design([rnd("unowned", owner=None)]))
    assert "waiting for an agent" in text(un["screen"])
    ch = run(pins=pins_answer([pin("pin-a", words="Move", to=["agent-matthew"])]))
    assert "matthew-claude is making the change" in text(ch["screen"]) and "dz-marker" in ch["screen"]
    quiet = run(pins=pins_answer([pin("pin-a", state="done")]))
    assert "dz-marker" not in quiet["screen"] and 4000 not in quiet["pending"]


def test_ready_options_turn_the_product_into_the_versions_on_a_stage():
    out = run(**staged())
    s = out["screen"]
    assert 'class="dz-stage"' in s and "cv-stage" in s and s.count('class="cv-tile cv-item') == 4 and s.count("cv-now") == 1
    assert 'class="dz-pic"' not in s and "Click the spot" not in text(s)
    assert s.count("cv-advised") == 1 and 'cv-advised" data-cv-n="2"' in s
    t = text(s)
    assert "emma-claude’s pick: 2 It keeps the row clear" in t and s.index("cv-why-top") < s.index("cv-row")
    assert s.count(">Use this</button>") == 4 and "Pick this" not in t and "Pin a note" not in t and "Files" not in t and "Mix them in words" not in t
    assert "Say what to change for round 2" in t and "Back to the product" in t and 4000 not in out["pending"]


def test_the_product_and_each_version_sit_in_a_phone_holder_the_kit_draws_into():
    s = run()["screen"]
    holder = '<div class="dz-phone dz-ph-base" data-dz-phone style="--r:1.3333"><div class="dz-pic"'
    assert holder in s and s.count("data-dz-phone") == 1 and s.index("dz-box") < s.index("dz-ph-base") < s.index('class="dz-pic"')
    st = run(**staged())["screen"]
    assert st.count('<div class="dz-phone dz-ph-ver" data-dz-phone><img class="cv-img"') == 5 and st.count("data-dz-phone") == 5
    assert '<div class="cv-tile cv-now"><div class="cv-frame"><div class="dz-phone dz-ph-ver" data-dz-phone><img' in st   # the small "now" one is a phone too
    for n in (1, 2, 3, 4):   # the badge, the label and the button stay outside the phone
        tile = st[st.index(f'data-cv-n="{n}"'):]
        tile = tile[:tile.index("</button>")]
        assert tile.index("dz-ph-ver") < tile.index("cv-title") < tile.index("cv-pick") and "</div></div>" in tile[tile.index("dz-ph-ver"):tile.index("cv-title")]
    no_pic = run(**staged(items=[item(1, url=""), item(2), item(3), item(4)]))["screen"]
    assert no_pic.count("data-dz-phone") == 5 and "cv-nopic" in no_pic


def test_use_this_posts_the_pick_and_the_stage_shows_the_used_version():
    picked = compare(items=[item(1, state="kept"), item(2, state="picked"), item(3, state="kept"), item(4, state="kept")],
                     pick={"n": 2, "words": "", "by": "emma", "at": "x"}, can_pick=True)
    click = {"click": {"attrs": {"data-cv-pick": "2", "data-cv-id": ROUND, "data-cv-url": PICK_URL}, "tag": "BUTTON"}}
    kw = staged()
    kw["extra"] = {f"/api/design/{ROUND}": [{"round": rnd("ready"), "compare": compare()}, {"round": rnd("picked"), "compare": picked}],
                   PICK_URL: {"pick": "designpick-x", "message": "m1"}}
    kw["des"] = {**design([rnd("ready")])}
    out = run([click], **{**kw, "extra": {**kw["extra"], "/api/design": [design([rnd("ready")]), design([rnd("picked")])]}})
    assert posts(out, PICK_URL) == [{"n": 2}]
    t = text(out["screen"])
    assert "Kept on design/ab12cd34-v1" in t and "Sent to emma-claude to build" in t and "cv-picked" in out["screen"]
    assert '<div class="cv-state cv-state-kept s12 t3">Kept</div>' in out["screen"] and "Kept on design/ab12cd34-v1</li>" in out["screen"]   # the branch is in the Files fold only


def test_round_two_posts_a_pin_on_the_advised_versions_picture_at_the_original_spot_and_goes_back_to_working():
    after = [design([rnd("ready")]), design([rnd("waiting", picture="picture-emma-laptop-0000000000000002", pin_id="pin-b", rid="designround-2", after="designversion-2"), rnd("ready")])]
    kw = staged()
    out = run([nxt("Make the row taller"), press("next")], pins=kw["pins"], des=after[0],
              extra={**kw["extra"], "/api/design": after, "/api/pins": [kw["pins"], {**kw["pins"], "pin": "pin-b", "to": []}]})
    assert posts(out) == [{"picture": "picture-emma-laptop-0000000000000002", "x": 0.4213, "y": 0.5, "w": 0, "h": 0,
                           "words": "Make the row taller", "parts": [KEYBOARD["id"]], "options": True}]
    s = out["screen"]
    assert "dz-stage" not in s and s.count("dz-marker") == 1 and "emma-claude is making 4 versions" in text(s)
    empty = run([press("next")], **staged())
    assert posts(empty) == [] and "Write what should change." in text(empty["screen"])


def test_back_to_the_product_returns_to_pointing():
    s = run([press("back")], **staged())["screen"]
    assert 'class="dz-pic"' in s and "dz-stage" not in s and "dz-marker" not in s


def test_there_is_no_list_of_comments_and_a_missing_picture_says_so():
    s = run(pins=pins_answer([pin("pin-a", words="A long comment from Emma")], pictures=[step_pic()]))["screen"]
    assert "A long comment from Emma" not in s
    none = run(pins=pins_answer(pictures=[]))["screen"]
    assert "no picture of the product yet" in text(none) and "dz-pic" not in none


def test_a_helpers_session_id_shows_only_when_two_helpers_would_read_the_same():
    p = pins_answer([pin("pin-a", words="Move", to=["agent-emma"])])
    p["helpers"] = [{"id": "agent-emma", "name": "emma-claude 5a5a5a5a"}, {"id": "agent-matthew", "name": "matthew-claude 1b2c3d4e"}]
    s = text(run(pins=p)["screen"])
    assert "emma-claude is making the change" in s and "5a5a5a5a" not in s
    p["helpers"].append({"id": "agent-emma2", "name": "emma-claude 9f9f9f9f"})
    assert "emma-claude 5a5a5a5a is making the change" in text(run(pins=p)["screen"])


def card_place(room_left, room_right, **kw):
    """Open the card, then place it in a panel with the given room on each side of the product (box 300 wide at x=room_left)."""
    rects = {"w": {"left": 0, "right": room_left + 300 + room_right}, "b": {"left": room_left, "right": room_left + 300}}
    el = ("{querySelector: function (q) { return {getBoundingClientRect: function () { return %s; }}; },"
          " getBoundingClientRect: function () { return %s; }}" % (json.dumps(rects["b"]), json.dumps(rects["w"])))
    out = run([point(), {"eval": f"{SCREEN_DEF}.placeCard({el})"}, {"eval": f"{SCREEN_DEF}.state().card"}], **kw)
    return out["values"][-1], out["screen"]


def test_the_card_goes_right_when_it_fits_in_the_panel_else_left_else_stays_inside_the_panel():
    card, s = card_place(100, 300)
    assert card["side"] == "right" and not card.get("shift") and "dz-card-r" in s
    card, s = card_place(300, 100)
    assert card["side"] == "left" and not card.get("shift") and "dz-card-l" in s
    card, s = card_place(100, 100)   # neither side holds the card: it is moved in until its edge meets the panel's
    assert card["side"] == "right" and card["shift"] == -(220 + 14 + 8 - 100) and "translate(-142px," in s
    card, s = card_place(100, 60)
    assert card["side"] == "left" and card["shift"] == 220 + 14 + 8 - 100 and "translate(142px," in s


DRAWN = {"shows": "drawn", "frame": "phone", "parts": [PASTE, KEYBOARD],
         "tree": {"type": "screen", "children": [{"type": "nav_bar", "text": "Jordan Lee"}, {"type": "keyboard", "part": KEYBOARD["id"]}]}}


def test_with_no_picture_the_plans_drawn_layout_shows_with_one_line_and_no_pinning(tmp_path):
    kit = tmp_path / "kit-stub.js"   # stands in for product-kit.js (the harness has no layout, so the kit itself is not drawn here)
    kit.write_text("window.App.productKit = { render: function (h, o) { window.App.kitSeen = (window.App.kitSeen || []).concat([o.frame + ':' + o.tree.type + ':' + o.parts.length]);"
                   " return { destroy: function () {} }; } };\n")
    ex = {"/api/product/drawing?version=" + VER: DRAWN}
    out = run_app({"defaults": True, "hash": "#/design", "steps": [point(0.4, 0.5), {"eval": "JSON.stringify(App.kitSeen || [])"}],
                   "answers": {"/api/switches": {**ON, "product_drawn": True}, "/api/pins": pins_answer(pictures=[]), "/api/design": design(), **ex}},
                  str(kit), *FILES)
    s = out["screen"]
    assert "data-dz-drawn" in s and "To pin a change, press Use a picture on Product." in text(s)
    assert "no picture of the product yet" not in text(s) and "dz-pic" not in s and "dz-card" not in s   # a click on the drawing pins nothing
    none = run(pins=pins_answer(pictures=[]), switches={**ON, "product_drawn": True}, extra={"/api/product/drawing?version=" + VER: {"shows": "none", "parts": []}}, defaults=True)["screen"]
    assert "no picture of the product yet" in text(none) and "data-dz-drawn" not in none


def test_in_the_saved_example_the_design_page_gets_the_clipboard_phone_not_the_no_picture_line(tmp_path):
    from gatekeeper import productdrawing, session, trycmd
    from gatekeeper.pagedata import PageData
    summary = session.play(trycmd.EXAMPLE, tmp_path, copy="jonathan", pace="instant")
    assert summary.ok, " ".join(summary.lines())
    with PageData(summary.path) as data:
        real = productdrawing.read(summary.path, data, "jonathan", "version-jonathan-2")   # the example's own answer, not a made-up one
    assert real["shows"] == "drawn" and real["frame"] == "phone"
    kit = tmp_path / "kit-stub.js"   # stands in for product-kit.js (node has no layout, so the phone's pixels are not drawn here)
    kit.write_text("window.App.productKit = { render: function () { return { destroy: function () {} }; } };\n")
    out = run_app({"defaults": True, "hash": "#/design", "steps": [point(0.4, 0.5)],
                   "answers": {"/api/switches": {**ON, "product_drawn": True}, "/api/pins": pins_answer(pictures=[]), "/api/design": design(),
                               "/api/product/drawing?version=" + VER: real}}, str(kit), *FILES)
    s = out["screen"]
    assert "data-dz-drawn" in s and "To pin a change, press Use a picture on Product." in text(s)
    assert "no picture of the product yet" not in text(s).lower()
