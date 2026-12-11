"""The judge's tour (`src/gatekeeper/app/tour.js`, switch `judge_path`, docs/judge-path.md), run in `node` through
`tests/js/app_harness.cjs` like every screen: the example's mark and the "Tour" link on a judge's copy, one card per
main screen with Next, Back and Skip, shown by itself once, and nothing at all on any other copy."""

from test_pageserver import run_app

MARK = "From the example's story"
JUDGE = {"judge": True, "tour_seen": False, "mark": MARK, "notes": []}


def tour(judge, switches=None, steps=()):
    spec = {"hash": "#/product",
            "answers": {"/api/switches": switches or {"talk": True, "research": True, "judge_path": True}, **({"/api/judge": judge} if judge is not None else {})},
            "steps": list(steps)}
    return run_app(spec, "tour.js")


def test_cards_one_per_main_screen_and_the_last_opens_talk():
    out = tour(JUDGE, steps=[{"eval": "JudgeTour.cards(function (n) { return n !== 'tabs_seven'; })"},
                             {"eval": "JudgeTour.cards(function () { return false; })"}])
    on, off = out["values"]
    assert [c["go"] for c in on] == ["product", "graph", "notes", "research", "helpers", "demo", "talk"]
    assert [c["go"] for c in off] == ["product", "graph", "notes", "helpers", "demo", "product"]   # Talk off: the last opens Product
    for cards in (on, off):
        assert 5 <= len(cards) <= 7
        assert cards[-1]["title"] == "Now build on it" and cards[-1]["last"] is True
        assert all(c["text"].endswith(".") and c["text"].count(". ") == 0 for c in cards[:-1])   # one sentence each; the last says two things


def test_tabs_seven_drops_notes_and_the_demo_card_becomes_the_event_card():
    seven = "function (n) { return n === 'tabs_seven' || n === 'talk' || n === 'research'; }"
    out = tour(JUDGE, steps=[{"eval": "JudgeTour.cards(%s)" % seven}, {"eval": "JudgeTour.cards(function (n) { return n === 'talk'; })"}])
    on, off = out["values"]
    assert [c["go"] for c in on] == ["product", "graph", "research", "agents", "event", "talk"]
    assert [c["title"] for c in on] == ["Product", "Graph", "Research", "Agents", "Event", "Now build on it"]
    assert "scoring lines" in on[4]["text"] and "demo steps" in on[4]["text"] and on[4]["text"].endswith(".")
    assert [c["go"] for c in off] == ["product", "graph", "notes", "helpers", "demo", "talk"]   # switch off: as before
    assert [c["title"] for c in off][3] == "AI helpers"


def test_on_a_judge_copy_the_mark_and_the_first_card_show_by_themselves():
    out = tour(JUDGE)
    host = out["els"]["judge-tour"]
    assert MARK.replace("'", "&#39;") in host and 'data-jt="open"' in host and ">Tour<" in host
    assert 'class="tourcard"' in host and "1 of 7" in host and "<b>Product</b>" in host
    assert "the app drawn on the right" in host and "IN IT list" in host   # the first card points at the drawn Product screen (docs/product-drawing.md)
    assert 'data-jt="skip"' in host and 'data-jt="next"' in host and 'data-jt="back"' not in host   # no Back on the first
    assert out["errors"] == []


def test_next_back_and_done_move_through_the_screens_and_mark_the_tour_seen_once():
    out = tour(JUDGE, steps=[
        {"eval": "JudgeTour.act('next'); location.hash"},
        {"eval": "JudgeTour.act('next'); JudgeTour.act('back'); location.hash"},
        {"eval": "for (var i = 0; i < 9; i++) JudgeTour.act('next'); JudgeTour.state().at"},
        {"eval": "JudgeTour.html().indexOf('data-jt=\"done\"') > 0"},
        {"eval": "JudgeTour.act('done'); [location.hash, JudgeTour.state().open]"},
        {"eval": "JudgeTour.act('open'); JudgeTour.act('skip'); JudgeTour.state().open"}])
    assert out["values"] == ["#/graph", "#/graph", 6, True, ["#/talk", False], False]
    assert [p["path"] for p in out["posted"]] == ["/api/judge/tour-seen"]   # once, however often it is closed


def test_a_seen_tour_does_not_open_by_itself_and_the_tour_link_brings_it_back():
    out = tour({**JUDGE, "tour_seen": True}, steps=[{"eval": "JudgeTour.state().open"}, {"eval": "JudgeTour.act('open'); JudgeTour.state().open"}])
    assert out["values"] == [False, True]
    assert "tourcard" not in out["steps"][0]["els"]["judge-tour"] and "tourcard" in out["steps"][1]["els"]["judge-tour"]
    assert out["posted"] == []


def test_a_note_is_said_with_its_fix_as_text():
    out = tour({**JUDGE, "tour_seen": True, "notes": [{"line": "Claude Code is not <installed>.", "fix": "Run the installer."}]})
    host = out["els"]["judge-tour"]
    assert "Claude Code is not &lt;installed&gt;." in host and "To fix it: Run the installer." in host


def test_on_any_other_copy_or_with_the_switch_off_nothing_is_drawn():
    for judge in ({"judge": False}, None):   # None: the address answers 404, as it does with the switch off
        out = tour(judge)
        assert "/api/judge" in out["fetched"]
        assert out["els"].get("judge-tour", "") == ""
        assert out["posted"] == [] and out["errors"] == []


def test_the_last_card_says_what_talk_is_for_and_that_it_needs_claude_code():
    out = tour(JUDGE, steps=[{"eval": "JudgeTour.cards(function () { return true; })"}])
    last = out["values"][0][-1]
    assert last["text"] == ("Talk is where you ask what to build next. It needs Claude Code on this laptop; "
                            "without it you can still read everything here.")
    assert "Ask Talk" not in last["text"] and "open the Clipboard folder" not in last["text"]


def test_the_bar_is_a_strip_that_takes_its_own_space_and_the_card_sits_in_the_side_bar_column():
    out = tour({**JUDGE, "notes": [{"line": "Claude Code is not installed.", "fix": "Run the installer."}]})
    host = out["els"]["judge-tour"]
    strip = host[host.index('class="jt-strip"'):]
    assert "position:fixed;left:0;right:0;bottom:0" in strip   # along the whole foot, not a floating pill
    assert "translateX" not in host and "max-width:760px" not in host
    assert strip.index("jt-note") < strip.index("jt-bar") and "Run the installer." in strip   # a note is a line in the strip
    assert 'data-jt="open"' in strip and ">Tour<" in strip
    card = host[host.index('class="tour jt-card"'):]
    assert "left:12px" in card and "width:210px" in card and "left:240px" not in host   # in the side bar's column, never over the screen


def test_the_screens_end_above_the_strip_and_the_card_is_210_wide_in_the_side_bar():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "look.css").read_text(encoding="utf-8")
    assert "#root.jt-on .screen{height:calc(900px - var(--jt-h,36px))}" in css
    assert ".jt-card .tourcard{position:static;width:210px" in css
    source = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "tour.js").read_text(encoding="utf-8")
    assert "'--jt-h'" in source and "toggle('jt-on'" in source and "'.sb .grow'" in source


def test_every_word_is_marked_stand_in_and_set_as_text():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "tour.js").read_text(encoding="utf-8")
    assert source.count("stand-in words (picks page)") >= 6
    assert "innerHTML = html()" in source and "esc(" in source


def test_the_last_card_opens_wide_talk_at_the_talk_address_and_rings_the_talk_row_of_the_side_bar(tmp_path):
    # Talk is the dock, wide at #/talk (talk-dock.js); there is no second Talk screen to open, so the tour's last card
    # must land on the dock's wide view and ring the side bar's Talk row (`.ni[data-go="#/talk"]`).
    from test_screen_talk_dock import go, feed, CLS
    rows = """
window.__asked = []; window.__rows = {};
document.querySelector = function (sel) {
  window.__asked.push(sel);
  var m = /^\\.ni\\[data-go="(#\\/[a-z]+)"\\]$/.exec(sel);
  if (!m) return null;
  return window.__rows[m[1]] || (window.__rows[m[1]] = { tt: false, classList: { add: function (n) { if (n === 'tt') window.__rows[m[1]].tt = true; }, remove: function () {} } });
};
"""
    out = go(tmp_path, feed(), chat=True, held=rows, screens=("tour.js",),
             extra={"/api/judge": JUDGE, "/api/switches": {"talk": True, "research": True, "judge_path": True}},
             steps=[{"eval": "for (var i = 0; i < 6; i++) JudgeTour.act('next'); [JudgeTour.state().at, location.hash]"},
                    {"hash": "#/talk"},
                    {"eval": "[Object.keys(window.__cls).sort(), !!window.__rows['#/talk'] && window.__rows['#/talk'].tt, window.__asked.indexOf('.ni[data-go=\"#/talk\"]') >= 0]"}])
    assert out["steps"][0]["value"] == [6, "#/talk"]
    classes, ringed, asked = out["steps"][2]["value"]
    assert classes == ["td-wide"] and ringed is True and asked is True   # wide Talk, and the Talk row rung
    assert "td-wide-wrap" in out["screen"] and 'data-go="#/talk"' in out["sb"]
    assert "Now build on it" in out["els"]["judge-tour"] and 'data-jt="done"' in out["els"]["judge-tour"]
