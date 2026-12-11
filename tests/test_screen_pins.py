"""The Pins screen (src/gatekeeper/app/screen-pins.js), run in node through tests/js/app_harness.cjs with stand-in answers in
the shape of GET /api/pins (docs/pins.md). The routes are tested with the server (tests/test_pins_routes.py); here the
answers are made up. The harness has no canvas, so drawCopy answers null and a pin posts without `drawn`."""

import json
import re

import pytest

from test_pageserver import run_app

LAYER = "pin-layer.js"
SCREEN = "screen-pins.js"
HASH = "a" * 64
HASH2 = "b" * 64
PICTURE = "picture-emma-laptop-0123456789abcdef"
PICTURE2 = "picture-emma-laptop-fedcba9876543210"
KEYBOARD = {"id": "choice-keyboard", "title": "Keyboard row"}
PASTE = {"id": "choice-paste", "title": "Paste button"}
EVIL = "<img src=x onerror=alert(1)>"


def pic(pid=PICTURE, h=HASH, **kw):
    d = {"id": pid, "hash": h, "ext": "png", "url": f"/api/pictures/{h}.png", "width": 800, "height": 600, "source": "pasted",
         "step": None, "step_title": "", "seconds": "", "address": "", "parts": [KEYBOARD], "at": "2026-12-10T10:00:00Z",
         "by": "emma", "here": True}
    d.update(kw)
    return d


def pin(pid, n=1, words="Move this above the keyboard row", state="open", by="emma", at="2026-12-10T11:00:00Z", picture=PICTURE, **kw):
    d = {"id": pid, "picture": picture, "n": n, "x": 0.4213, "y": 0.5, "w": 0, "h": 0, "words": words, "drawn_url": "", "drawn_here": False,
         "at": at, "by": by, "parts": [KEYBOARD], "to": [], "state": state, "offer_done": False, "replies": []}
    d.update(kw)
    return d


def answer(pins=None, pictures=None, can_record=True, why="", **kw):
    a = {"switched_on": True, "can_record": can_record, "why": why, "pictures": [pic()] if pictures is None else pictures,
         "pins": pins if pins is not None else [], "counts": {}, "parts": [KEYBOARD, PASTE],
         "helpers": [{"id": "agent-matthew", "name": "matthew-claude"}], "people": ["emma", "matthew", "jonathan"]}
    a.update(kw)
    return a


def spec(ans=None, steps=(), switches=None, hash_="#/pins", extra=None):
    answers = {"/api/switches": {"pins": True} if switches is None else switches, "/api/pins": answer() if ans is None else ans}
    answers.update(extra or {})
    return {"hash": hash_, "answers": answers, "steps": list(steps)}


def run(ans=None, steps=(), **kw):
    return run_app(spec(ans, steps, **kw), LAYER, SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"').replace("&amp;", "&")


def row_ids(html):
    return re.findall(r'<li class="pn-row[^"]*" data-pin="([^"]+)">', html)


def posts(out, path=None):
    return [(p["path"], json.loads(p["body"]) if isinstance(p["body"], str) and p["body"].startswith("{") else p["body"])
            for p in out["posted"] if path is None or p["path"] == path]


def fake(**kw):
    return {"$js": kw}


def sel(name, value):
    return {"input": {"attrs": {"data-pn-sel": name}, "value": value, "tag": "SELECT"}}


def field(name, value):
    return {"input": {"attrs": {"data-field": name}, "value": value, "tag": "TEXTAREA"}}


def press(what, **attrs):
    a = {"data-pn": what}
    a.update({f"data-{k}": v for k, v in attrs.items()})
    return {"click": {"attrs": a, "tag": "BUTTON"}}


def call(js):
    return {"eval": js}


PINS = [
    pin("pin-a", n=1, words="Older open note", at="2026-12-10T09:00:00Z"),
    pin("pin-b", n=2, words="Finished note", state="done", at="2026-12-10T12:00:00Z"),
    pin("pin-c", n=3, words="Newer open note", at="2026-12-10T10:30:00Z", by="matthew", parts=[PASTE]),
    pin("pin-d", n=4, words="Dropped note", state="wont", at="2026-12-10T08:00:00Z"),
]


def test_open_pins_come_first_newest_first_then_done_and_wont():
    out = run(answer(PINS))
    assert row_ids(out["screen"]) == ["pin-c", "pin-a", "pin-b", "pin-d"]
    t = text(out["screen"])
    assert t.index("Open") < t.index("Newer open note") < t.index("Done and won’t do") < t.index("Finished note")
    assert "Done and won’t do" in out["screen"]


def test_filter_by_part_and_by_person():
    out = run(answer(PINS), [sel("filter-part", PASTE["id"])])
    assert row_ids(out["steps"][0]["screen"]) == ["pin-c"]
    out = run(answer(PINS), [sel("filter-person", "matthew")])
    assert row_ids(out["steps"][0]["screen"]) == ["pin-c"]
    out = run(answer(PINS), [sel("filter-person", "matthew"), sel("filter-part", KEYBOARD["id"])])
    assert row_ids(out["steps"][1]["screen"]) == [] and "No pin matches this filter." in out["steps"][1]["screen"]
    out = run(answer(PINS), [sel("filter-person", "matthew"), sel("filter-person", "")])
    assert len(row_ids(out["steps"][1]["screen"])) == 4


def test_a_row_shows_the_words_who_heard_the_replies_and_escapes_the_server_text():
    p = pin("pin-a", words=EVIL, to=[{"agent": "agent-matthew", "name": "matthew-claude", "heard": True, "heard_at": "2026-12-10T11:05:00Z"},
                                      {"agent": "agent-jonathan", "name": "jonathan-codex", "heard": False, "heard_at": None}],
            replies=[{"id": "r1", "at": "2026-12-10T11:10:00Z", "by": "matthew-claude", "agent": "agent-matthew", "words": "On it"},
                     {"id": "r2", "at": "2026-12-10T11:20:00Z", "by": "emma", "agent": "", "words": "Thanks"}])
    out = run(answer([p]))
    s = out["screen"]
    assert EVIL not in s and "&lt;img" in s
    t = text(s)
    assert "matthew-claude heard 11:05" in t and "jonathan-codex not heard yet" in t
    assert "matthew-claude helper On it" in t and "emma Thanks" in t
    assert 'class="pn-num">1<' in s
    assert 'data-go="#/pins/' + PICTURE + '"' in s   # the small picture opens it big


def test_state_buttons_post_the_right_bodies():
    out = run(answer(PINS), [press("state", pin="pin-a", state="done"), press("state", pin="pin-a", state="wont"),
                             press("state", pin="pin-b", state="open")],
              extra={"/api/pins/pin-a/state": {"state": "pinstate-x"}, "/api/pins/pin-b/state": {"state": "pinstate-y"}})
    assert posts(out, "/api/pins/pin-a/state") == [("/api/pins/pin-a/state", {"state": "done"}), ("/api/pins/pin-a/state", {"state": "wont"})]
    assert posts(out, "/api/pins/pin-b/state") == [("/api/pins/pin-b/state", {"state": "open"})]
    s = out["screen"]
    assert 'data-state="done" data-pin="pin-a"' in s and "Reopen" in s


def test_button_set_follows_the_state():
    out = run(answer(PINS))
    rows = dict(re.findall(r'<li class="pn-row[^"]*" data-pin="([^"]+)">(.*?)</li>', out["screen"], re.S))
    for k in ("pin-a", "pin-c"):
        assert "pn-st-" in rows[k] and 'data-state="done"' in rows[k] and 'data-state="wont"' in rows[k] and "Reopen" not in rows[k]
    for k in ("pin-b", "pin-d"):
        assert "Reopen" in rows[k] and 'data-state="open"' in rows[k] and 'data-state="done"' not in rows[k]


def test_offer_done_shows_mark_done_with_the_reason():
    p = pin("pin-a", offer_done=True, to=[{"agent": "agent-matthew", "name": "matthew-claude", "heard": True, "heard_at": "2026-12-10T11:05:00Z"}])
    out = run(answer([p], parts=[KEYBOARD]))
    s = out["screen"]
    assert ">Mark done<" in s and "btn sm\" data-pn=\"state\" data-state=\"done\"" not in s
    assert "matthew-claude changed files on Keyboard row after hearing it" in text(s)
    quiet = run(answer([pin("pin-a")]))
    assert "Mark done" not in quiet["screen"] and "after hearing it" not in quiet["screen"]


def test_a_reply_posts_its_words_and_clears_the_box():
    out = run(answer([pin("pin-a")]), [field("reply:pin-a", "  Will do  "), press("reply", pin="pin-a")],
              extra={"/api/pins/pin-a/reply": {"reply": "pinreply-x"}})
    assert posts(out, "/api/pins/pin-a/reply") == [("/api/pins/pin-a/reply", {"words": "Will do"})]
    assert out["fetched"].count("/api/pins") >= 2   # read again after the write
    empty = run(answer([pin("pin-a")]), [press("reply", pin="pin-a")])
    assert posts(empty, "/api/pins/pin-a/reply") == []


def test_a_refused_state_change_shows_the_reason_on_the_row():
    out = run(answer([pin("pin-a")]), [press("state", pin="pin-a", state="done")],
              extra={"/api/pins/pin-a/state": {"$status": 403, "$body": {"ok": False, "reason": "no helper may do that"}}})
    assert "That did not change: no helper may do that" in text(out["screen"])


def test_without_can_record_the_why_shows_and_there_are_no_write_controls():
    why = "This copy's kinds have no pins yet; ./start offers the upgrade."
    out = run(answer([pin("pin-a")], can_record=False, why=why))
    s = out["screen"]
    assert why in text(s)
    for gone in ("data-pn=", "data-field=", "Cmd+V", "Pin this screen", "pn-drop"):
        assert gone not in s
    assert "Older" not in s and "Move this above the keyboard row" in s   # the pins are still read
    big = run(answer([pin("pin-a")], can_record=False, why=why), hash_="#/pins/" + PICTURE)
    assert "data-field=" not in big["screen"] and "Click a numbered mark" in text(big["screen"])


def test_a_picture_that_is_not_here_says_it_is_on_its_way():
    out = run(answer([pin("pin-a")], pictures=[pic(here=False)]))
    s = out["screen"]
    assert "On its way from another laptop" in text(s)
    assert 'id="pn-th-pin-a"' not in s and "/api/pictures/" not in s
    big = run(answer([pin("pin-a")], pictures=[pic(here=False)]), hash_="#/pins/" + PICTURE)
    assert "On its way from another laptop" in text(big["screen"]) and 'id="pn-big"' not in big["screen"]


def test_the_empty_state_invites_a_paste():
    out = run(answer(pictures=[]))
    t = text(out["screen"])
    assert "No pins yet" in t and "Paste a screenshot to start." in t and "data-pn=\"capture\"" in out["screen"]


def test_a_picture_address_opens_it_big_and_the_back_link_goes_to_the_list():
    out = run(answer([pin("pin-a")]), hash_="#/pins/" + PICTURE)
    s = out["screen"]
    assert 'id="pn-big"' in s and "Click a spot to drop a pin" in text(s) and 'data-go="#/pins"' in s
    assert "Keyboard row" in out["tb"]
    other = run(answer([pin("pin-a"), pin("pin-z", picture=PICTURE2)], pictures=[pic(), pic(PICTURE2, HASH2)]), hash_="#/pins/" + PICTURE2)
    assert row_ids(other["screen"]) == ["pin-z"]
    missing = run(answer(), hash_="#/pins/picture-nope")
    assert "There is no such picture here." in text(missing["screen"])


def test_a_mark_opens_the_card_and_saving_posts_the_pin_without_a_drawn_copy():
    out = run(answer([pin("pin-a")]), [call("App.screenDef('pins').onAdd({x: 0.25, y: 0.5, w: 0, h: 0})"),
                                       field("words", "  Make this bigger "), sel("helper", "agent-matthew"), press("save-pin")],
              hash_="#/pins/" + PICTURE,
              extra={"/api/pins": [answer([pin("pin-a")]), {**answer([pin("pin-a")]), "pin": "pin-new", "n": 2, "to": ["agent-matthew"]}]})
    card = out["steps"][0]["screen"]
    assert 'class="pn-card' in card and 'data-field="words"' in card and "Save pin" in card
    body = [b for p, b in posts(out) if p == "/api/pins"]
    assert body == [{"picture": PICTURE, "x": 0.25, "y": 0.5, "w": 0, "h": 0, "words": "Make this bigger", "parts": [KEYBOARD["id"]], "to": ["agent-matthew"]}]
    assert "drawn" not in body[0]
    assert 'class="pn-card' not in out["screen"]   # the mark is gone once saved


def mark(js="App.screenDef('pins').onAdd({x: 0.25, y: 0.5, w: 0, h: 0})"):
    return call(js)


def test_the_card_asks_about_which_part_and_starts_on_the_pictures_own_part():
    out = run(answer(), [mark()], hash_="#/pins/" + PICTURE)
    card = out["screen"][out["screen"].index('class="pn-card'):]
    assert "About which part?" in text(card)
    assert 'value="choice-keyboard" selected' in card and 'value="none"' in card
    assert card.index('value="none"') > card.index('value="choice-paste"')   # "Not about one part" is the last choice


def test_a_picture_with_no_part_makes_the_person_pick_one_before_the_pin_saves():
    pics = [pic(parts=[])]
    out = run(answer(pictures=pics), [mark(), field("words", "x"), press("save-pin"), sel("card-part", PASTE["id"]), press("save-pin")],
              hash_="#/pins/" + PICTURE, extra={"/api/pins": [answer(pictures=pics), {**answer(pictures=pics), "pin": "pin-new", "n": 1, "to": []}]})
    assert "Pick the part this is about" in text(out["steps"][2]["screen"])
    assert [b["parts"] for p, b in posts(out) if p == "/api/pins"] == [[PASTE["id"]]]
    card = out["steps"][0]["screen"]
    assert 'value="" selected disabled' in card   # nothing is picked for them


def test_not_about_one_part_is_an_explicit_choice_sends_no_parts_and_says_no_helper_hears_it():
    pics = [pic(parts=[])]
    saved = answer([pin("pin-new", parts=[])], pictures=pics)
    out = run(answer(pictures=pics), [mark(), field("words", "x"), sel("card-part", "none"), press("save-pin")],
              hash_="#/pins/" + PICTURE, extra={"/api/pins": [answer(pictures=pics), {**saved, "pin": "pin-new", "n": 1, "to": []}, saved]})
    assert [b["parts"] for p, b in posts(out) if p == "/api/pins"] == [[]]
    assert "No helper hears this until someone takes a part" in text(out["screen"])


def test_an_unrouted_answer_shows_the_same_line_on_the_pin():
    saved = answer([pin("pin-new")])
    out = run(answer(), [mark(), field("words", "x"), press("save-pin")], hash_="#/pins/" + PICTURE,
              extra={"/api/pins": {**saved, "pin": "pin-new", "n": 1, "to": [], "unrouted": True}})   # read and write share one answer
    assert "No helper hears" not in text(out["steps"][0]["screen"])   # the pin has parts and no flag until the answer says so
    assert "No helper hears this until someone takes a part" in text(out["screen"])
    quiet = run(answer([pin("pin-a")]))
    assert "No helper hears" not in text(quiet["screen"])


def test_the_paste_boxs_part_picker_starts_on_nothing_and_a_part_is_needed_to_open():
    info = {"hash": HASH2, "ext": "png", "width": 800, "height": 600}
    out = run(answer(), [paste(PNG), press("draft-open")], extra={"/api/pictures": info})
    first, last = out["steps"][0]["screen"], text(out["screen"])
    assert 'value="" selected disabled' in first and 'value="none"' in first
    assert "Pick the part this is about" in last and [p["path"] for p in out["posted"]] == ["/api/pictures"]
    none = run(answer(), [paste(PNG), sel("draft-part", "none"), press("draft-open")],
               extra={"/api/pictures": info, "/api/pictures/record": {"picture": PICTURE2}})
    assert posts(none, "/api/pictures/record")[0][1] == {"hash": HASH2, "ext": "png", "source": "pasted"}


def test_a_paste_on_a_pictures_own_address_shows_the_part_box_and_opens_the_new_picture():
    info = {"hash": HASH2, "ext": "png", "width": 800, "height": 600}
    after = answer([], pictures=[pic(), pic(PICTURE2, HASH2)])
    out = run(answer(), [paste(PNG), sel("draft-part", PASTE["id"]), press("draft-open")], hash_="#/pins/" + PICTURE,
              extra={"/api/pictures": info, "/api/pictures/record": {"picture": PICTURE2}, "/api/pins": [answer(), after]})
    assert "Which part is it about?" in text(out["steps"][0]["screen"])
    assert out["hash"] == "#/pins/" + PICTURE2


def pasting(inside):
    closest = "function (s) { return %s; }" % ("{}" if inside else "null")
    return call("""(function () {
      var e = { target: { closest: %s }, preventDefault: function () {}, clipboardData: { items: [{ kind: 'file', type: 'image/png', getAsFile: function () { return { type: 'image/png', size: 4 }; } }] } };
      App.screenDef('pins').paste(e);
      return App.screenDef('pins').state().draft && App.screenDef('pins').state().draft.status;
    })()""" % closest)


def test_a_paste_or_drop_inside_the_talk_dock_is_left_to_the_dock():
    info = {"hash": HASH2, "ext": "png", "width": 800, "height": 600}
    inside = run(answer(), [pasting(True)], extra={"/api/pictures": info})
    assert inside["values"][-1] is None and inside["posted"] == []
    outside = run(answer(), [pasting(False)], extra={"/api/pictures": info})
    assert outside["values"][-1] == "uploading"


def test_the_person_filter_lists_people_only():
    p = pin("pin-a", replies=[{"id": "r1", "at": "x", "by": "matthew-claude", "agent": "agent-matthew", "words": "On it"}])
    out = run(answer([p], people=["emma", "matthew-claude", "jonathan"]))
    opts = re.findall(r'data-pn-sel="filter-person".*?</select>', out["screen"], re.S)[0]
    assert re.findall(r'<option value="([^"]+)"', opts) == ["emma", "jonathan"]


def test_the_card_goes_beside_the_mark_inside_the_picture_and_never_over_it():
    cases = [({"x": 0.1, "y": 0.5, "w": 0, "h": 0}, "right"),
             ({"x": 0.9, "y": 0.5, "w": 0, "h": 0}, "left"),
             ({"x": 0.05, "y": 0.2, "w": 0.9, "h": 0.2}, "below"),
             ({"x": 0.05, "y": 0.7, "w": 0.9, "h": 0.25}, "above")]
    js = "(function () { var f = App.screenDef('pins').cardSpot; return %s.map(function (m) { return f(m, 720, 460, 264, 180); }); })()" % json.dumps([c[0] for c in cases])
    out = run(answer(), [call(js)])
    for (m, where), s in zip(cases, out["values"][-1]):
        assert 0 <= s["left"] and s["left"] + 264 <= 720 and 0 <= s["top"] and s["top"] + 180 <= 460, (m, s)
        mx, my, mw, mh = m["x"] * 720, m["y"] * 460, m["w"] * 720, m["h"] * 460
        apart = s["left"] >= mx + mw or s["left"] + 264 <= mx or s["top"] >= my + mh or s["top"] + 180 <= my
        assert apart, (m, s)
        if where == "right":
            assert s["left"] > mx
        if where == "left":
            assert s["left"] + 264 < mx
        if where == "below":
            assert s["top"] > my + mh
        if where == "above":
            assert s["top"] + 180 < my


def test_saving_with_no_words_asks_for_them_and_posts_nothing():
    out = run(answer(), [call("App.screenDef('pins').onAdd({x: 0.1, y: 0.1, w: 0.2, h: 0.1})"), press("save-pin")], hash_="#/pins/" + PICTURE)
    assert posts(out, "/api/pins") == [] and "Write what should change." in text(out["screen"])


def test_a_refused_pin_keeps_the_mark_and_shows_the_reason():
    mark = call("App.screenDef('pins').onAdd({x: 0.1, y: 0.1, w: 0, h: 0})")
    # the first save is taken (the first answer of the list), the second is refused (the second answer)
    out = run(answer(), [mark, field("words", "x"), press("save-pin"), mark, field("words", "y"), press("save-pin")],
              hash_="#/pins/" + PICTURE, extra={"/api/pins": [answer(), {"$status": 400, "$body": {"ok": False, "reason": "too long"}}]})
    assert "The pin was not saved: too long" in text(out["screen"]) and 'class="pn-card' in out["screen"]


def test_a_cancelled_mark_is_gone():
    out = run(answer(), [call("App.screenDef('pins').onAdd({x: 0.1, y: 0.1, w: 0, h: 0})"), press("cancel-mark")], hash_="#/pins/" + PICTURE)
    assert 'class="pn-card' in out["steps"][0]["screen"] and 'class="pn-card' not in out["screen"]


PNG = {"type": "image/png", "size": 10}


def paste(blob):
    return call("App.screenDef('pins').take(" + json.dumps(blob) + ")")


def test_paste_flow_uploads_records_and_opens_the_picture():
    info = {"hash": HASH2, "ext": "png", "width": 800, "height": 600}
    after = answer([], pictures=[pic(), pic(PICTURE2, HASH2)])
    out = run(answer(), [paste(PNG), sel("draft-part", PASTE["id"]), press("draft-open")],
              extra={"/api/pictures": info, "/api/pictures/record": {"picture": PICTURE2}, "/api/pins": [answer(), after]})
    assert "Which part is it about?" in text(out["steps"][0]["screen"])
    assert [p["path"] for p in out["posted"]] == ["/api/pictures", "/api/pictures/record"]
    assert posts(out, "/api/pictures/record")[0][1] == {"hash": HASH2, "ext": "png", "source": "pasted", "part": PASTE["id"]}
    assert out["hash"] == "#/pins/" + PICTURE2
    assert 'id="pn-big"' in out["screen"]


def test_a_refused_upload_shows_the_servers_reason():
    out = run(answer(), [paste(PNG)], extra={"/api/pictures": {"$status": 413, "$body": {"ok": False, "reason": "that picture is too big"}}})
    assert "The picture was not saved: that picture is too big" in text(out["screen"])
    other = run(answer(), [paste({"type": "text/plain"})])
    assert other["posted"] == [] and "Only a PNG or JPEG picture can be pinned." in text(other["screen"])


def test_pasting_does_nothing_when_nothing_may_be_recorded():
    out = run(answer(can_record=False, why="no"), [paste(PNG)])
    assert out["posted"] == []


def test_capture_flow_shows_taking_the_picture_then_opens_it():
    out = run(answer(), [field("address", " http://localhost:5173/ "), sel("capture-part", KEYBOARD["id"]), press("capture"), {"fire": 1500}],
              extra={"/api/pins/capture": {"$status": 202, "$body": {"id": "cap-1"}},
                     "/api/pins/capture/cap-1": [{"state": "running"}, {"state": "done", "picture": PICTURE}]})
    assert posts(out, "/api/pins/capture")[0][1] == {"address": "http://localhost:5173/", "part": KEYBOARD["id"]}
    assert "Taking the picture" in text(out["steps"][2]["screen"])


def test_capture_runs_to_done_and_to_failed():
    done = run(answer(), [field("address", "http://localhost:5173/"), press("capture"), {"fire": 1500}, {"fire": 1500}],
               extra={"/api/pins/capture": {"$status": 202, "$body": {"id": "cap-1"}},
                      "/api/pins/capture/cap-1": [{"state": "running"}, {"state": "done", "picture": PICTURE}]})
    assert done["hash"] == "#/pins/" + PICTURE
    failed = run(answer(), [field("address", "http://localhost:5173/"), press("capture"), {"fire": 1500}],
                 extra={"/api/pins/capture": {"$status": 202, "$body": {"id": "cap-2"}},
                        "/api/pins/capture/cap-2": {"state": "failed", "why": "nothing is running there"}})
    assert "The picture was not taken: nothing is running there" in text(failed["screen"])
    refused = run(answer(), [field("address", "http://example.com/"), press("capture")],
                  extra={"/api/pins/capture": {"$status": 400, "$body": {"ok": False, "reason": "only a page on this laptop"}}})
    assert "The picture was not taken: only a page on this laptop" in text(refused["screen"])


def test_switched_off_there_is_no_screen_and_no_side_bar_row():
    for sw in ({"pins": False}, {}):
        out = run(answer(), switches=sw)
        assert "pn-wrap" not in out["screen"] and "Pins" not in out["sb"]
    off = run(answer(), switches={"pins": False}, hash_="#/pins/" + PICTURE)
    assert "pn-wrap" not in off["screen"]
    on = run(answer())
    assert "Pins" in on["sb"] and "pn-wrap" in on["screen"]


def test_an_unreadable_answer_says_so():
    out = run_app({"hash": "#/pins", "answers": {"/api/switches": {"pins": True}, "/api/pins": {"$status": 500, "$body": {}}}}, LAYER, SCREEN)
    assert "The pins could not be read just now." in text(out["screen"])
