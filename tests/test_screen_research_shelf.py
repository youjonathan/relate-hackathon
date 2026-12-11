"""The Research screen as a shelf of reports (#/research, docs/research-shelf.md), run in node through tests/js/app_harness.cjs
on the fixture tests/fixtures/research-shelf.json, which is in the shape of the `shelf` key of GET /api/research.

The harness has no storage, no custom events and no text selection, so a test that needs one puts a small stand-in on the
page first, with an `eval` step."""

import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from test_pageserver import run_app

APP = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app"
SHELF = json.loads((Path(__file__).parent / "fixtures" / "research-shelf.json").read_text(encoding="utf-8"))
SCREEN = "screen-research.js"
R1, R2, R3, R4, R5 = "report-clip", "report-keys", "report-gallery", "report-ideas", "report-compare"

# a stand-in for what the harness's page lacks: storage, custom events and their log
STAND_INS = ("window.__store = {}; window.localStorage = { getItem: function (k) { return k in window.__store ? window.__store[k] : null; },"
             " setItem: function (k, v) { window.__store[k] = String(v); } };"
             " window.CustomEvent = function (t, i) { this.type = t; this.detail = i && i.detail; };"
             " window.__ev = []; window.dispatchEvent = function (e) { window.__ev.push({ type: e.type, detail: e.detail }); return true; }; 1")


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def run(shelf=None, hash_="#/research", steps=(), answers=()):
    ans = {"/api/research": {"shelf": SHELF if shelf is None else shelf}, "/api/switches": {"research": True},
           "/api/research/reading": {"$status": 501, "$body": {"reason": "not yet"}}}
    ans.update(answers)
    return run_app({"hash": hash_, "answers": ans, "steps": list(steps)}, "people.js", SCREEN)


def ev(js):
    return {"eval": js}


def stand_ins():
    return ev(STAND_INS)


def sent():
    return ev("window.__ev")


def click(**attrs):
    return {"click": {"attrs": attrs, "tag": "BUTTON"}}


def report(rid):
    return next(r for r in SHELF["reports"] if r["id"] == rid)


def shelf_html(s):
    return s.split('<div class="rs-main"')[0]


def article(s):
    return s.split('<article')[1]


# ---- the shelf ----

def test_the_shelf_lists_reports_with_the_follow_up_indented_under_the_report_it_follows():
    s = run()["screen"]
    sh = shelf_html(s)
    titles = re.findall(r'<span class="rs-st">([^<]*)</span>', sh)
    assert titles == ["Clipboard and keyboards, side by side", "Clipboard: what the research found",
                      "Switching keyboards: what it really costs", "Gallery check", "The organizers&#39; idea list"]
    items = re.findall(r'<div class="rs-si((?: [^"]*)?)"([^>]*)>', sh)
    assert ["rs-child" in c for c, _ in items] == [False, False, True, False, False]
    assert "margin-left:14px" in items[2][1] and "margin-left" not in items[1][1]
    assert "REPORTS" in text(sh)


def test_each_report_shows_its_date_and_who_asked_and_a_follow_up_says_so_instead():
    t = text(shelf_html(run()["screen"]))
    assert "11:52 \u00b7 follow-up to the report above" in t
    assert "Dec 4 \u00b7 asked by Matthew" in t and "Dec 2 \u00b7 asked by Emma" in t
    assert "Dec 8 \u00b7 asked by Jonathan" in t   # the report Jonathan asked, on a day that is not today


def test_a_report_of_today_says_today_with_its_time():
    now = datetime.now(timezone.utc).replace(hour=11, minute=18, second=0, microsecond=0)
    shelf = copy.deepcopy(SHELF)
    report_ = next(r for r in shelf["reports"] if r["id"] == R1)
    report_["at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert "today 11:18 \u00b7 asked by Jonathan" in text(shelf_html(run(shelf)["screen"]))


def test_the_open_report_is_highlighted_and_a_row_goes_to_its_address():
    s = run(hash_="#/research/" + R2)["screen"]
    sh = shelf_html(s)
    on = re.findall(r'<div class="rs-si rs-on[^"]*"', sh)
    assert len(on) == 1 and sh.index("rs-on") < sh.index("Switching keyboards: what it really costs")
    assert 'data-go="#/research/report-gallery"' in sh


# ---- picking reports for Talk ----

def test_picking_reports_dispatches_relate_talk_pick_and_says_how_many_are_in_the_talk_message():
    assert "Pick reports to ask Talk about them." in text(shelf_html(run()["screen"]))
    out = run(steps=[stand_ins(), click(**{"data-rs": "pick", "data-id": R1}), click(**{"data-rs": "pick", "data-id": R2}),
                     click(**{"data-rs": "pick", "data-id": R1}), sent()])
    after_two = out["steps"][2]["screen"]
    assert "2 picked \u00b7 in your Talk message" in text(shelf_html(after_two))
    assert 'aria-checked="true"' in after_two and 'rs-pick' in after_two
    events = out["steps"][4]["value"]
    assert [e["type"] for e in events] == ["relate:talk-pick"] * 3
    assert [e["detail"]["reports"] for e in events] == [[R1], [R1, R2], [R2]]
    assert "1 picked" in text(shelf_html(out["steps"][3]["screen"]))


# ---- the fold ----

def test_the_shelf_folds_to_its_edge_and_the_open_title_stays_with_a_way_back():
    out = run(hash_="#/research/" + R2, steps=[stand_ins(), click(**{"data-rs": "shelf-toggle"})])
    folded = out["steps"][1]["screen"]
    assert "rs-folded" in folded and "<nav" not in folded and "Gallery check" not in text(folded)
    bar = folded.split('<div class="rs-bar">')[1].split("</div>")[0]
    assert 'data-rs="shelf-toggle"' in bar and "Reports" in text(bar) and "Switching keyboards: what it really costs" in text(bar)
    again = run(hash_="#/research/" + R2, steps=[stand_ins(), click(**{"data-rs": "shelf-toggle"}), click(**{"data-rs": "shelf-toggle"})])
    assert "<nav" in again["steps"][2]["screen"] and "rs-folded" not in again["steps"][2]["screen"]


def test_the_fold_is_remembered_after_leaving_the_screen_and_coming_back():
    out = run(steps=[stand_ins(), click(**{"data-rs": "shelf-toggle"}), {"hash": "#/graph"}, {"hash": "#/research"}, ev("window.__store")])
    assert "rs-folded" in out["steps"][3]["screen"]
    assert list(out["steps"][4]["value"].values()) == ["1"]


def test_picks_stay_reachable_by_reopening_the_shelf():
    out = run(steps=[stand_ins(), click(**{"data-rs": "pick", "data-id": R3}), click(**{"data-rs": "shelf-toggle"}), click(**{"data-rs": "shelf-toggle"})])
    assert "1 picked" in text(shelf_html(out["steps"][3]["screen"]))


# ---- the open report ----

def test_the_newest_report_opens_at_the_bare_address_and_the_route_names_another():
    s = run()["screen"]
    assert "Written by the crew" not in s and "Asked by Jonathan in Talk" in text(article(s))
    assert "<h1 class=\"rs-h1\">Clipboard and keyboards, side by side</h1>" in s
    t = run(hash_="#/research/" + R3)["screen"]
    assert '<h1 class="rs-h1">Gallery check</h1>' in t and "THE SHORT VERSION The gallery has nine entries." in text(article(t))


def test_a_note_address_opens_the_report_that_cites_it_and_an_unknown_one_opens_the_newest():
    s = run(hash_="#/research/note-c")["screen"]
    assert '<h1 class="rs-h1">Clipboard: what the research found</h1>' in s
    assert '<h1 class="rs-h1">Clipboard and keyboards, side by side</h1>' in run(hash_="#/research/nothing-here")["screen"]


def test_a_report_the_crew_wrote_alone_says_so():
    shelf = copy.deepcopy(SHELF)
    report("report-gallery")["asked_by"] = ""
    shelf["reports"][3]["asked_by"] = ""
    s = run(shelf, hash_="#/research/" + R3)["screen"]
    assert "Written by the crew \u00b7 Dec 4, 09:00" in text(article(s))
    assert "asked by" not in text(shelf_html(s).split("Gallery check")[1].split("The organizers")[0])


def test_a_follow_up_has_its_origin_block_with_one_click_back_to_the_first_report():
    s = run(hash_="#/research/" + R2)["screen"]
    o = s.split('<div class="rs-origin">')[1].split("</div>")[0]
    assert 'data-go="#/research/report-clip"' in o
    assert re.sub(r"<[^>]+>", "", o) == ("A follow-up to Clipboard: what the research found. Jonathan asked about "
                                         "\u201cevery paste means switching keyboards and back\u201d: \u201cHow much does it really cost people?\u201d")


def test_a_comparison_says_which_two_reports_it_compares_each_a_link():
    o = run()["screen"].split('<div class="rs-origin">')[1].split("</div>")[0]
    assert text(o) == "Compares Clipboard: what the research found and Switching keyboards: what it really costs"
    assert 'data-go="#/research/report-clip"' in o and 'data-go="#/research/report-keys"' in o


def test_the_short_version_then_each_section_heading_and_text():
    a = article(run(hash_="#/research/" + R1)["screen"])
    t = text(a)
    assert t.index("THE SHORT VERSION") < t.index("What we found") < t.index("What it means for the product")
    assert "People who move to iPhone miss clipboard history" in t and "Two worries came up in review." in t
    assert '<div class="rs-short"><span class="rs-k">THE SHORT VERSION</span>' in a
    assert a.count("<h2") == 2 and "<p " in a.split("<h2")[1]
    assert a.count("<p class=\"rs-p\"") == 3   # section one holds two paragraphs, section two one


def test_footnote_marks_become_numbers_that_go_to_the_sources_line_with_where_each_was_read():
    a = article(run(hash_="#/research/" + R1)["screen"])
    assert "[^" not in a
    assert re.findall(r'<sup class="rs-fn"[^>]*data-n="(\d)"', a) == ["1", "2", "3"]
    assert 'data-rs="fn"' in a
    src = a.split('<div class="rs-sources">')[1]
    t = text(src)
    assert t.startswith("1 Apple's keyboard guide (support.apple.com) 2 PastePal on the App Store (apps.apple.com) 3 Reviews of clipboard keyboards")
    assert 'id="rs-src-1"' in src and 'id="rs-src-3"' in src
    assert 'href="https://support.apple.com/keyboards"' in src and 'href="crew:' not in src
    assert "the crew\u2019s own argument" in t


# ---- people's marks ----

def colour(name):
    return run(steps=[ev("App.personColour('%s')" % name)])["steps"][0]["value"]


def test_each_quote_tints_its_passage_in_the_persons_colour_with_a_flag_and_a_margin_note():
    s = run(hash_="#/research/" + R1)["screen"]
    emma, jon = colour("emma"), colour("jonathan")
    tinted = re.findall(r'<span class="rs-q[^"]*" style="--pc:var\(--person-(\d)\);--pt:var\(--person-\d-tint\)" data-s="\d+" data-q="([^"]+)">([^<]*)</span>', s)
    assert [(c, q) for c, q, _ in tinted] == [(str(emma), "quote-emma-1"), (str(jon), "quote-jon-1"), (str(jon), "quote-jon-2")]
    assert tinted[0][2] == "PastePal already has a keyboard that reaches your saved copies."
    assert tinted[1][2] == "every paste means switching keyboards and back"
    flags = re.findall(r'<span class="rs-flag[^"]*" style="--pc:var\(--person-(\d)\)[^"]*" data-q="([^"]+)" aria-hidden="true">([^<]*)</span>', s)
    assert [(q, n) for _, q, n in flags] == [("quote-emma-1", "Emma"), ("quote-jon-1", "Jonathan"), ("quote-jon-2", "Jonathan")]
    notes = re.findall(r'<div class="rs-note[^"]*" style="--pc:var\(--person-(\d)\)[^"]*" data-q="([^"]+)">(.*?)</div></div>', s)
    assert [q for _, q, _ in notes] == ["quote-emma-1", "quote-jon-1", "quote-jon-2"]
    first = text(notes[0][2])
    assert first.startswith("Emma") and "The keyboard row feels overhyped next to PastePal." in first and "11:40" in first
    assert "quoted this passage" in text(notes[2][2])   # a quote with no words of its own


def test_no_name_tag_sits_in_the_text_until_pointing_or_a_new_quote_and_a_margin_note_is_level_with_its_paragraph():
    s = run(hash_="#/research/" + R1)["screen"]
    css = (APP / "screen-research.css").read_text(encoding="utf-8")
    assert re.search(r"\.rs-flag\{display:none;", css) and ".rs-flag.rs-lit,.rs-flag.rs-new{display:inline-block}" in css
    rows = re.findall(r'<div class="rs-row"><p class="rs-p"[^>]*>(.*?)</p><div class="rs-margin">(.*?)</div></div>(?=<div class="rs-row">|</section>)', s)
    assert any("quote-emma-1" in margin and "quote-emma-1" in para for para, margin in rows)
    assert "quote-jon-1" in [m for p, m in rows if "Two worries" in p][0]
    assert "quote-emma-1" not in [m for p, m in rows if "Two worries" in p][0]


def test_pointing_at_a_passage_or_its_note_lights_both_and_the_light_stays_across_a_redraw():
    out = run(hash_="#/research/" + R1, steps=[ev("App.screenDef('research').light('quote-emma-1')"), ev("App.screenDef('research').state().lit"), ev("App.redraw()")])
    assert out["steps"][1]["value"] == "quote-emma-1"
    s = out["steps"][2]["screen"]
    lit = re.findall(r'class="rs-(?:q|flag|note)[^"]*rs-lit[^"]*"[^>]*data-q="([^"]+)"', s)
    assert lit == ["quote-emma-1"] * 3
    assert "quote-jon-1\"" in s and not re.search(r'rs-lit[^>]*data-q="quote-jon-1"', s)


def test_a_quote_that_is_new_since_the_last_draw_shows_its_flag_for_a_moment_and_then_not():
    more = copy.deepcopy(SHELF)
    r = next(x for x in more["reports"] if x["id"] == R1)
    sec = r["sections"][1]
    r["quotes"].append({"id": "quote-matt-1", "by": "matthew", "section": sec["id"], "start": 0, "end": 14, "text": sec["text"][:14],
                        "words": "Fair.", "at": "2026-12-08T12:40:00Z", "turn": "turn-9"})
    answers = {"/api/research": [{"shelf": SHELF}, {"shelf": more}]}
    out = run(hash_="#/research/" + R1, answers=answers, steps=[{"fire": 3000}, {"fire": 3000}])
    assert "rs-flag" in out["screen"]
    before = out["steps"][0]["screen"]
    assert re.search(r'rs-flag rs-new[^>]*data-q="quote-matt-1"', before) and re.search(r'rs-note rs-new[^>]*data-q="quote-matt-1"', before)
    assert "quote-matt-1" in before and "rs-new" not in out["steps"][1]["screen"]
    # the quotes already there on the first draw are not new
    assert "rs-new" not in run(hash_="#/research/" + R1)["screen"]


def avatars(s):
    top = s.split('<div class="rs-avs">')[1].split("</div><h1")[0]
    avs = re.findall(r'<span class="rs-av (rs-av-(?:open|read|ask))" style="--pc:var\(--person-(\d)\)[^"]*" title="([^"]*)"><span aria-hidden="true">(\w)</span><span class="rs-sr">([^<]*)</span>', top)
    return {a[3]: (a[0], a[2], a[4]) for a in avs}


def test_avatars_at_the_top_right_show_who_has_it_open_with_a_ring_and_who_has_read_it_faded():
    names = avatars(run(hash_="#/research/" + R1)["screen"])
    assert names["E"] == ("rs-av-open", "Emma has this open now", "Emma, open now")
    assert names["M"] == ("rs-av-read", "Matthew has read it", "Matthew, has read it")
    assert names["J"][0] == "rs-av-ask" and "has read it" not in names["J"][1]   # asked and quoted, never read it
    css = (APP / "screen-research.css").read_text(encoding="utf-8")
    assert re.search(r"\.rs-av-open\{border:2px solid var\(--pc\)", css) and re.search(r"\.rs-av-read,\.rs-av-ask\{opacity:\.6\}", css)


def test_a_person_who_only_asked_or_only_quoted_is_not_said_to_have_read_it():
    assert avatars(run(hash_="#/research/" + R1)["screen"])["J"][1:] == ("Jonathan asked and quoted", "Jonathan, asked and quoted")
    keys = avatars(run(hash_="#/research/" + R2)["screen"])   # Jonathan asked; Emma quoted; nobody has a reading
    assert keys["J"][1] == "Jonathan asked" and keys["E"][1] == "Emma quoted"
    assert all(v[0] == "rs-av-ask" for v in keys.values()) and "has read it" not in str(keys)


def test_every_person_mark_has_words_beside_the_colour_in_both_looks():
    css = (APP / "screen-research.css").read_text(encoding="utf-8")
    for token in (".rs-flag{", ".rs-note{", ".rs-q{"):
        rule = css.split(token)[1].split("}")[0]
        assert "var(--pc)" in rule or "var(--pt)" in rule
    # the words a person reads sit in the app's own text colour, never in the person's colour
    for token in (".rs-flag{", ".rs-note{"):
        assert "color:var(--text)" in css.split(token)[1].split("}")[0]
    people = (APP / "people.css").read_text(encoding="utf-8")
    assert "--person-7-tint" in people and "look-light" in people


# ---- selecting and quoting ----

def seg_start(s, snippet):
    m = re.search(r'<span[^>]*data-s="(\d+)"[^>]*>%s' % re.escape(snippet), s)
    assert m, snippet
    return int(m.group(1))


def selection_js(start_s, start_off, end_s, end_off, sec):
    node = ("(function (s, sec) { var secEl = { getAttribute: function () { return sec; } };"
            " var el = { nodeType: 1, getAttribute: function (n) { return n === 'data-s' ? String(s) : null; },"
            " closest: function (q) { return q === '[data-s]' ? el : q === '[data-sec]' ? secEl : null; } };"
            " return { nodeType: 3, parentElement: el }; })")
    return ("(function () { var node = %s; var a = node(%d, '%s'), b = node(%d, '%s');"
            " window.getSelection = function () { return { rangeCount: 1, isCollapsed: false, removeAllRanges: function () {},"
            " getRangeAt: function () { return { startContainer: a, startOffset: %d, endContainer: b, endOffset: %d }; } }; };"
            " return 1; })()") % (node, start_s, sec, end_s, sec, start_off, end_off)


def test_selecting_text_offers_quote_in_talk_and_it_sends_the_passage_with_its_raw_offsets():
    s = run(hash_="#/research/" + R1)["screen"]
    raw = report(R1)["sections"][0]["text"]
    seg = seg_start(s, "PastePal already has")
    out = run(hash_="#/research/" + R1, steps=[stand_ins(), ev(selection_js(seg, 9, seg, 20, "sec-c1")), {"click": {"attrs": {}}},
                                               ev("App.screenDef('research').state().sel"), click(**{"data-rs": "quote"}), sent()])
    sel = out["steps"][3]["value"]
    assert (sel["start"], sel["end"], sel["text"]) == (seg + 9, seg + 20, "already has")
    assert raw[seg + 9:seg + 20] == "already has"
    events = out["steps"][5]["value"]
    assert events == [{"type": "relate:talk-quote", "detail": {"report": R1, "section": "sec-c1", "start": seg + 9, "end": seg + 20, "text": "already has"}}]
    assert "Quote in Talk" in out["screen"] and 'id="rs-quote"' in out["screen"] and " hidden>" in out["screen"]


def test_a_selection_across_a_footnote_mark_counts_the_mark_in_the_offsets_and_leaves_it_out_of_the_words():
    s = run(hash_="#/research/" + R1)["screen"]
    raw = report(R1)["sections"][0]["text"]
    first, quoted = seg_start(s, "The need is real"), seg_start(s, "PastePal already has")
    out = run(hash_="#/research/" + R1, steps=[stand_ins(), ev(selection_js(first, 100, quoted, 8, "sec-c1")), {"click": {"attrs": {}}},
                                               click(**{"data-rs": "quote"}), sent()])
    d = out["steps"][4]["value"][0]["detail"]
    assert (d["start"], d["end"]) == (first + 100, quoted + 8)
    assert "[^" in raw[d["start"]:d["end"]] and d["text"] == re.sub(r"\s+", " ", raw[d["start"]:d["end"]].replace("[^note-a]", "")).strip()
    assert "PastePal" in d["text"] and "[^" not in d["text"]


def test_with_nothing_selected_there_is_no_quote_action_and_nothing_is_sent():
    out = run(hash_="#/research/" + R1, steps=[stand_ins(), ev("window.getSelection = function () { return { rangeCount: 0, isCollapsed: true }; }; 1"),
                                               {"click": {"attrs": {}}}, ev("App.screenDef('research').state().sel"), click(**{"data-rs": "quote"}), sent()])
    assert out["steps"][3]["value"] is None and out["steps"][5]["value"] == []


# ---- reading ----

def readings(out):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == "/api/research/reading"]


def secs(until):
    return (datetime.strptime(until, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds()


def test_an_open_report_posts_a_reading_on_opening_and_every_5_minutes_holding_6_and_nothing_about_a_selection():
    out = run(hash_="#/research/" + R1, steps=[{"fire": 300000}, {"fire": 300000}])
    reads = readings(out)
    assert len(reads) == 3 and {b["report"] for b in reads} == {R1}
    for body in reads:
        assert sorted(body) == ["report", "until"]
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", body["until"])   # whole seconds, UTC
        assert 355 <= secs(body["until"]) <= 361
    assert all(p["path"] == "/api/research/reading" for p in out["posted"])


def test_the_exact_until_the_screen_sends_is_read_by_the_servers_time_parser():
    from gatekeeper import research
    until = readings(run(hash_="#/research/" + R1))[0]["until"]
    parsed = research._parse_time(until)
    assert parsed is not None and parsed.tzinfo is not None


def test_leaving_the_report_closes_its_reading_with_until_now():
    out = run(hash_="#/research/" + R1, steps=[{"hash": "#/graph"}])
    reads = readings(out)
    assert [b["report"] for b in reads] == [R1, R1]
    assert secs(reads[0]["until"]) > 300 and -3 <= secs(reads[1]["until"]) <= 1


def test_opening_another_report_closes_the_first_and_posts_a_reading_for_it():
    out = run(hash_="#/research/" + R1, steps=[{"hash": "#/research/" + R2}])
    reads = readings(out)
    assert [b["report"] for b in reads] == [R1, R1, R2]
    assert -3 <= secs(reads[1]["until"]) <= 1 and secs(reads[2]["until"]) > 300


def test_the_page_hidden_closes_the_reading_and_shown_again_reads_it_anew():
    out = run(hash_="#/research/" + R1, steps=[ev("document.hidden = true; App.screenDef('research').onVisible(); 1"),
                                               ev("document.hidden = false; App.screenDef('research').onVisible(); 1")])
    reads = readings(out)
    assert [b["report"] for b in reads] == [R1, R1, R1]
    assert -3 <= secs(reads[1]["until"]) <= 1 and secs(reads[2]["until"]) > 300


def test_nothing_on_the_screen_suggests_a_live_cursor_or_a_selection_in_progress():
    css = (APP / "screen-research.css").read_text(encoding="utf-8")
    js = (APP / SCREEN).read_text(encoding="utf-8")
    assert "cursor-name" not in css and "typing" not in js.lower() and "is selecting" not in js.lower()
    assert "selecting now" not in run(hash_="#/research/" + R1)["screen"]


# ---- an empty shelf, and what is gone ----

def test_an_empty_shelf_says_plainly_how_to_ask_for_research_in_talk():
    for shelf in ({"reports": [], "people": []}, None):
        s = run({"reports": [], "people": []} if shelf is not None else None, answers={"/api/research": {}} if shelf is None else {})["screen"]
        t = text(s)
        assert "No research reports yet" in t and "Ask for research in Talk" in t
        assert "<nav" not in s


def test_before_the_first_answer_the_screen_is_blank():
    out = run_app({"hash": "#/research", "answers": {"/api/research": {"$fail": True}, "/api/switches": {"research": True}}}, SCREEN)
    assert out["screen"] == ""


def test_what_a_report_says_is_text_never_markup():
    shelf = copy.deepcopy(SHELF)
    r = shelf["reports"][2]
    r["title"] = "<img src=x onerror=alert(1)>"
    r["sections"][0]["heading"] = "<b>bold</b>"
    r["sources"][0]["address"] = "javascript:alert(1)"
    s = run(shelf, hash_="#/research/" + R1)["screen"]
    assert "<img" not in s and "<b>bold" not in s and 'href="javascript' not in s


def test_the_old_form_the_crew_panel_the_scorecard_notes_and_answer_boxes_are_gone():
    js = (APP / SCREEN).read_text(encoding="utf-8")
    css = (APP / "screen-research.css").read_text(encoding="utf-8")
    for word in ("startHtml", "RULE_FIELDS", "startRun", "stopRun", "scorecard", "judgeCards", "/api/research/crew", "/api/research/share"):
        assert word not in js, word
    for cls in (".rs-side", ".rs-crew", ".rs-turn", ".rs-card", ".rs-sl{border-top", ".rs-rules"):
        assert cls not in css, cls
    out = run(hash_="#/research/" + R1)
    t = text(out["screen"])
    for words in ("Research and challenge", "How we would score now", "Your turn", "Research notes", "Start the crew", "Show proof", "Supports"):
        assert words not in t, words
    assert out["fetched"].count("/api/research") >= 1 and [p["path"] for p in out["posted"]] == ["/api/research/reading"]


# ---- Talk's chips and the shelf stay in step (relate:shelf-pick) ----

def test_the_shelf_mirrors_talks_chips_including_an_empty_list():
    out = run(steps=[stand_ins(), ev("App.screenDef('research').onShelfPick({detail: {reports: ['%s', '%s', 'gone']}}); 1" % (R1, R3)),
                     ev("App.screenDef('research').onShelfPick({detail: {reports: []}}); 1")])
    two = out["steps"][1]["screen"]
    assert "2 picked \u00b7 in your Talk message" in text(shelf_html(two)) and two.count('aria-checked="true"') == 2
    cleared = out["steps"][2]["screen"]
    assert 'aria-checked="true"' not in cleared and "Pick reports to ask Talk about them." in text(shelf_html(cleared))


def test_the_shelf_listens_for_relate_shelf_pick_on_window_and_lets_go_on_leaving():
    js = (APP / SCREEN).read_text(encoding="utf-8")
    assert "window.addEventListener('relate:shelf-pick', onShelfPick)" in js and "window.removeEventListener('relate:shelf-pick', onShelfPick)" in js
    assert run(hash_="#/research", steps=[{"hash": "#/graph"}])["errors"] == []


# ---- footnote marks in the short version ----

def test_the_short_version_shows_footnote_marks_as_superscript_numbers_never_raw():
    shelf = copy.deepcopy(SHELF)
    r = next(x for x in shelf["reports"] if x["id"] == R1)
    r["short"] = "The need is real.[^note-a] PastePal already sells one.[^note-b] Unknown.[^no-such]"
    a = article(run(shelf, hash_="#/research/" + R1)["screen"])
    short = a.split('<div class="rs-short">')[1].split("</div>")[0]
    assert "[^" not in short and re.findall(r'data-n="(\d)"', short) == ["1", "2"]
    assert text(short) == "THE SHORT VERSION The need is real. 1 PastePal already sells one. 2 Unknown."


# ---- a note's address ----

NOTES = [{"id": "note-lonely", "title": "A note nobody cites", "summary": "Nobody has used this yet.", "address": "https://example.com/lonely",
          "sha256": "", "read": "2026-12-05", "links": [{"id": "choice-x", "kind": "Choice", "name": "Keyboard row", "stance": "supports", "dropped": False},
                                                         {"id": "choice-y", "kind": "Choice", "name": "Photo row", "stance": "concerns", "dropped": False}]}]


def test_a_note_no_report_cites_shows_as_itself_with_the_shelf_beside_it():
    s = run(hash_="#/research/note-lonely", answers={"/api/research": {"shelf": SHELF, "notes": NOTES}})["screen"]
    main = s.split('<div class="rs-main"')[1]
    t = text(main)
    assert '<h1 class="rs-h1">A note nobody cites</h1>' in main and "Nobody has used this yet." in t
    assert "Where read https://example.com/lonely" in t and "supports Keyboard row" in t and "is about Photo row" in t
    assert "Show proof" in t and 'href="https://example.com/lonely"' in main
    assert "<nav" in s and "rs-on" not in shelf_html(s) and "Clipboard and keyboards, side by side" in text(shelf_html(s))
    assert '<article class="rs-art rs-noteview"' in s and "THE SHORT VERSION" not in t


def test_a_note_a_report_cites_opens_that_report_and_lights_its_footnote_for_a_moment():
    out = run(hash_="#/research/note-c", answers={"/api/research": {"shelf": SHELF, "notes": NOTES}}, steps=[{"fire": 3000}])
    first = run(hash_="#/research/note-c", answers={"/api/research": {"shelf": SHELF, "notes": NOTES}})["screen"]
    later = out["steps"][0]["screen"]
    assert '<h1 class="rs-h1">Clipboard: what the research found</h1>' in first
    assert 'class="rs-source rs-hit" id="rs-src-3"' in first and "rs-fn rs-hit" in first
    assert "rs-hit" not in later


def test_an_id_that_is_no_report_and_no_note_opens_the_newest_and_a_note_view_posts_no_reading():
    s = run(hash_="#/research/nothing-here", answers={"/api/research": {"shelf": SHELF, "notes": NOTES}})["screen"]
    assert "Clipboard and keyboards, side by side" in s.split('<article')[1]
    out = run(hash_="#/research/note-lonely", answers={"/api/research": {"shelf": SHELF, "notes": NOTES}})
    assert readings(out) == []
