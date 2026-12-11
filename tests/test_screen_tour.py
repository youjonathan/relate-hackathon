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
    assert "the app drawn on the right" in host and "Product requirements" in host   # the first card points at the drawn Product screen (docs/product-drawing.md)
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


# ---- app_setup on: the seven side bar rows (docs/judge-path.md) ----
SETUP_ON = {"talk": True, "research": True, "judge_path": True, "app_setup": True}
ROWS_SEVEN = ["talk", "event", "product", "design", "research", "agents", "graph"]
BAR_SEVEN = "".join('<div class="ni" data-go="#/%s">x</div>' % r for r in ROWS_SEVEN)   # what the side bar draws with tabs_seven on
BAR_TODAY = "".join('<div class="ni" data-go="#/%s">x</div>' % r for r in ["talk", "event", "product", "demo", "pins", "notes", "research", "helpers", "overnight", "graph"])


def setup_tour(bar, steps=(), assistant=None, switches=None):
    spec = {"hash": "#/product", "answers": {"/api/switches": switches or SETUP_ON, "/api/judge": JUDGE,
                                             **({"/api/assistant": assistant} if assistant is not None else {})},
            "steps": [{"eval": "document.getElementById('sb').innerHTML = %s; 0" % json_text(bar)}, *steps]}
    return run_app(spec, "tour.js")


def json_text(s):
    import json
    return json.dumps(s)


def test_with_tabs_seven_on_the_tour_has_seven_cards_for_the_seven_rows_and_the_last_says_now_build_on_it():
    out = setup_tour(BAR_SEVEN, steps=[{"eval": "JudgeTour.current()"}], assistant={"source": "claude"})
    cards = out["values"][1]
    assert [c["go"] for c in cards] == ROWS_SEVEN + ["talk"]
    assert [c["title"] for c in cards] == ["Talk", "Event", "Product", "Design", "Research", "Agents", "Graph", "Now build on it"]
    assert cards[-1]["last"] is True and "add a dark mode" in cards[-1]["text"] and "your own Claude Code helper" in cards[-1]["text"]
    assert all(len(c["text"]) < 200 for c in cards[:-1])   # one or two sentences each


def test_with_tabs_seven_off_design_is_pins_and_agents_is_ai_helpers_and_an_absent_row_is_skipped():
    out = setup_tour(BAR_TODAY, steps=[{"eval": "JudgeTour.current().map(function (c) { return c.go; })"}])
    assert out["values"][1] == ["talk", "event", "product", "pins", "research", "helpers", "graph", "talk"]
    no_research = BAR_TODAY.replace('<div class="ni" data-go="#/research">x</div>', "")
    out = setup_tour(no_research, steps=[{"eval": "JudgeTour.current().map(function (c) { return c.go; })"}])
    assert out["values"][1] == ["talk", "event", "product", "pins", "helpers", "graph", "talk"]
    no_talk = BAR_TODAY.replace('<div class="ni" data-go="#/talk">x</div>', "")
    out = setup_tour(no_talk, steps=[{"eval": "JudgeTour.current().map(function (c) { return c.go; })"}])
    assert out["values"][1][-1] == "product" and "talk" not in out["values"][1]   # Talk absent: no Talk card, the last opens Product


def test_the_last_card_says_plainly_that_building_needs_claude_code_with_the_one_step():
    out = setup_tour(BAR_SEVEN, steps=[{"eval": "JudgeTour.current()[7]"}])   # /api/assistant not answered: no Claude Code
    last = out["values"][1]
    assert last["text"].startswith("Building on Clipboard needs your own Claude Code")
    assert last["text"] == "Building on Clipboard needs your own Claude Code."   # one short sentence
    assert last.get("code") is None and last["after"] == "then run claude once to sign in"   # no answer: no line to show, the server owns it
    assert "dark mode" not in last["text"]
    out = setup_tour(BAR_SEVEN, assistant={"source": "none"}, steps=[{"eval": "JudgeTour.current()[7].last"}])
    assert out["values"][1] is True


def test_the_last_card_follows_the_servers_step():
    def last(answer):
        return setup_tour(BAR_SEVEN, assistant=answer, steps=[{"eval": "JudgeTour.current()[7]"}])["values"][1]
    install = last({"source": "none", "step": "install", "install_line": "paste-this-line --now"})
    assert install["text"] == "Building on Clipboard needs your own Claude Code."
    assert install["code"] == "paste-this-line --now" and install["after"] == "then run claude once to sign in"
    signin = last({"source": "none", "step": "signin"})
    assert signin["text"] == "Claude Code is installed but not signed in: open Terminal, type claude and sign in once"
    assert signin.get("code") is None and signin.get("after") is None   # no install line
    key = last({"source": "key", "step": "signin"})   # an API key, no Claude Code: by step
    assert key["text"] == signin["text"] and key.get("code") is None
    key = last({"source": "key"})   # no step given: install
    assert key["text"] == install["text"] and key["after"] == install["after"]
    assert "dark mode" in last({"source": "claude"})["text"]


def test_the_install_line_is_its_own_code_line_and_a_card_with_claude_code_has_none():
    out = setup_tour(BAR_SEVEN, assistant={"source": "none", "step": "install", "install_line": "curl -fsSL https://claude.ai/install.sh | bash"},
                     steps=[{"eval": "for (var i = 0; i < 9; i++) JudgeTour.act('next'); JudgeTour.state().at"}])
    assert out["values"][1] == 6   # the app draws its own side bar once a card moves on (no Design, no Agents): seven cards
    html = out["steps"][1]["els"]["judge-tour"]
    assert "7 of 7" in html and "Building on Clipboard needs your own Claude Code.</span>" in html
    assert ('<code class="tcode"><span style="white-space:nowrap">curl</span> <span style="white-space:nowrap">-fsSL</span> <span style="white-space:nowrap">https://claude.ai/install.sh</span> '
            '<span style="white-space:nowrap">|</span> <span style="white-space:nowrap">bash</span></code><span class="tx">then run claude once to sign in</span>') in html
    out = setup_tour(BAR_SEVEN, assistant={"source": "claude"}, steps=[{"eval": "JudgeTour.current()[7]"}])
    assert out["values"][1].get("code") is None and out["values"][1].get("after") is None


def test_the_seven_card_tour_opens_by_itself_rings_the_row_and_skips_at_any_card():
    out = setup_tour(BAR_SEVEN, assistant={"source": "claude"}, steps=[
        {"eval": "[JudgeTour.state().open, JudgeTour.state().at]"},
        {"eval": "JudgeTour.act('next'); JudgeTour.act('next'); [location.hash, JudgeTour.state().at]"},
        {"eval": "JudgeTour.act('skip'); JudgeTour.state().open"}])
    assert out["values"][1] == [True, 0] and out["values"][2] == ["#/product", 2] and out["values"][3] is False
    # the app draws its own side bar once a card moves on (tabs_seven and pins are off here: no Design, no Agents), so the cards are the rows it drew
    assert "3 of 7" in out["steps"][2]["els"]["judge-tour"] and "<b>Product</b>" in out["steps"][2]["els"]["judge-tour"]
    assert [p["path"] for p in out["posted"]] == ["/api/judge/tour-seen"]


def test_the_bar_keeps_its_from_the_examples_story_mark_with_app_setup_on():
    out = setup_tour(BAR_SEVEN)
    assert MARK.replace("'", "&#39;") in out["els"]["judge-tour"]


def test_with_app_setup_off_the_old_cards_stand_even_when_the_bar_has_the_seven_rows():
    out = setup_tour(BAR_SEVEN, switches={"talk": True, "research": True, "judge_path": True, "app_setup": False},
                     steps=[{"eval": "JudgeTour.current().map(function (c) { return c.go; })"}])
    assert out["values"][1] == ["product", "graph", "notes", "research", "helpers", "demo", "talk"]
    assert "assistant" not in " ".join(out["fetched"])   # the Claude Code question is asked only with the switch on


def test_every_new_tour_line_is_marked_stand_in():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "tour.js").read_text(encoding="utf-8")
    assert source.count("stand-in words (picks page)") >= 16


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
