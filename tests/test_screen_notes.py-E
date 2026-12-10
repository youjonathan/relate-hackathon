"""The Notes screen (src/gatekeeper/app/screen-notes.js), run in node through tests/js/app_harness.cjs with the
Product screen's made-up answers, which hold the saved example's own values (real ids, names, times)."""

import html as htmllib
import re

from test_pageserver import ROOT, run_app
from test_screen_product import V1, V2, answers_after, answers_first, PRODUCT_V2

SCREEN = "screen-notes.js"
APP = ROOT / "src" / "gatekeeper" / "app"


def run(answers, hash="#/notes", steps=None):
    spec = {"defaults": False, "answers": answers, "hash": hash}
    if steps:
        spec["steps"] = steps
    return run_app(spec, SCREEN)


def text(html):
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def section(html, title):
    """The html of one heading's rows: from its heading to the next heading."""
    start = html.index(title)
    start = html.rindex('<div class="nt-h', 0, start)
    nxt = html.find('<div class="nt-h', start + 10)
    return html[start:] if nxt < 0 else html[start:nxt]


def rows(html, title):
    return [(re.search(r'title="([^"]*)"', r).group(1), text(r.split("</span>", 1)[1]), r)
            for r in section(html, title).split('<div class="nt-li"')[1:]]


# ---- the frame opens it, built ----
def test_the_screen_is_built_and_the_top_bar_is_the_designs():
    out = run(answers_after())
    assert "This screen is not built yet" not in out["screen"]
    assert 'class="ni act" data-go="#/notes"' in out["sb"]
    assert out["tb"].count("<span>Notes</span>") == 1
    assert "searchbox" not in out["tb"] and "Search" not in out["tb"] and "New change" in out["tb"] and 'data-go="#/new"' in out["tb"]


# ---- the document ----
def test_top_line_title_and_what_it_is():
    s = run(answers_after())["screen"]
    assert "Notes shows what has been confirmed. Nothing else writes here yet." in s
    assert "Only the assistant writes here" not in s
    assert "<span>Updated 11:02</span>" in s
    assert '<div class="nt-t">Clipboard</div>' in s
    what = section(s, "What it is")
    assert '<span class="sg">confirmed, v2</span>' in what and PRODUCT_V2 in what


def test_what_it_is_is_left_out_without_a_product():
    s = run(answers_after(product=None))["screen"]
    assert "What it is" not in s and "What is in it" in s


def test_what_is_in_it_rows_in_products_order_with_the_tag():
    s = run(answers_after())["screen"]
    assert '<span class="sg">confirmed, v2</span>' in section(s, "What is in it")
    got = rows(s, "What is in it")
    # new first; then by when the team started each part (Laptop link 11:00:09, History 11:00:23, Pins 11:00:32);
    # Groundwork nobody has built, last
    assert [r[0] for r in got] == ["Keyboard row", "Laptop link", "History", "Pins", "Groundwork"]
    assert got[0][1] == "A row above the keyboard shows your latest copies; tap one to paste it."
    assert got[1][1] == "What you copy on the laptop shows up on the phone, with no account."


def test_nested_parts_sit_under_their_parent_and_a_first_version_is_ordered_the_same_way():
    a = answers_first()
    s = run(a)["screen"]
    got = rows(s, "What is in it")
    names = [r[0] for r in got]
    assert '<span class="sg">confirmed, v1</span>' in section(s, "What is in it")
    # Copy alerts is a part of Background saver; Background saver is started by what is under it (Copy alerts 11:00:10)
    assert names == ["Account sign-in", "Laptop link", "Background saver", "Copy alerts", "History", "Pins", "Groundwork"]
    assert "padding-left" not in got[2][2] and 'class="n nt-nm" style="padding-left:8px"' in got[3][2]   # the name moves in, the row does not
    assert "What was dropped" not in s


def test_what_was_dropped_rows_and_the_teams_words():
    s = run(answers_after())["screen"]
    sec = section(s, "What was dropped, and why")
    assert '<span class="sg">confirmed, v2</span>' in sec
    got = rows(s, "What was dropped, and why")
    assert [r[0] for r in got] == ["Background saver", "Copy alerts", "Account sign-in"]
    assert got[0][1] == "iOS does not let an app read the clipboard in the background, so it missed most copies. “The saver goes too”"
    assert '<span class="t3 nt-words">“The saver goes too”</span>' in got[0][2]
    assert got[1][1] == "Dropped with Background saver." and "“" not in got[1][2]     # empty words: none shown
    assert got[2][1].endswith("“we don't need sign-in at all”")


def test_the_not_decided_and_who_it_is_for_sections_and_source_marks_are_left_out():
    s = run(answers_after())["screen"]
    for gone in ["Who it is for", "Not decided yet", "from notes", 'class="src"', "Add a picture", "Send"]:
        assert gone not in s, gone


def test_where_this_came_from_one_line_per_version_newest_first_linked():
    s = run(answers_after())["screen"]
    sec = section(s, "Where this came from")
    lines = re.findall(r'<div class="nt-src"><span class="tag">(v\d)</span><span class="lk" data-go="([^"]*)">([^<]*)</span></div>', sec)
    assert lines == [("v2", "#/change/" + V2, "the change Jonathan made at 11:02"),
                     ("v1", "#/change/" + V1, "the change Jonathan made at 11:00")]
    assert 'class="nt-h nt-from"' in s


def test_only_the_current_versions_signed_words_are_in_the_document():
    s = run(answers_after())["screen"]
    assert "The app watches the clipboard and saves each copy." not in s     # version 1's note for Background saver
    assert "You sign in so your copies follow you between devices." not in s


# ---- the empty state ----
def test_the_empty_state():
    a = answers_after()
    a["/api/changes"] = {"changes": []}
    s = run(a)["screen"]
    assert "No changes yet" in s and "Say a change once. Every AI helper hears it at its next step." in s
    assert re.search(r'<span class="btn" data-go="#/new">.*New change<kbd>C</kbd></span>', s)
    assert "nt-doc" not in s and "What is in it" not in s


# ---- the panel ----
def test_the_panel_says_the_assistant_is_not_connected_and_has_one_button():
    s = run(answers_after())["screen"]
    panel = s[s.index('<aside class="asst">'):]
    assert re.search(r'<div class="asst-h">.*Assistant</div>', panel)
    assert "The assistant is not connected yet. It uses Claude Code on this laptop: open Terminal, run claude once and sign in." in panel
    assert "Nothing here reads what you paste or writes Notes for you until then." in panel
    assert "To change the product, write the change yourself." in panel
    assert re.search(r'<span class="btn sm" data-go="#/new">.*New change<kbd>C</kbd></span>', panel)
    for gone in ["It writes Notes from what you give it", "class=\"msg", "Paste or say anything", "Add a picture", "Send", "asst-in"]:
        assert gone not in panel, gone
    assert panel.count("data-go") == 1


def test_every_link_of_the_screen():
    s = run(answers_after())["screen"]
    assert sorted(re.findall(r'data-go="([^"]*)"', s)) == sorted(["#/change/" + V2, "#/change/" + V1, "#/new"])


# ---- redraw and leaving ----
def test_a_redraw_with_nothing_changed_leaves_the_html_alone():
    out = run(answers_after(), steps=[{"interval": True}, {"interval": True}])
    assert out["steps"][0]["screen"] == out["steps"][1]["screen"] == out["screen"]


def test_what_is_in_it_waits_for_the_graph_and_then_comes_in_order():
    a = answers_after()
    good = a["/api/graph?version=" + V2]
    a["/api/graph?version=" + V2] = [{"$status": 500, "$body": {}}, good]
    out = run(a, steps=[{"interval": True}, {"fire": 1000}, {"interval": True}])   # the frame asks again after 1 s
    early = out["steps"][0]["screen"]
    assert "What is in it" not in early and "What was dropped, and why" in early and "Clipboard" in early
    assert [r[0] for r in rows(out["screen"], "What is in it")] == ["Keyboard row", "Laptop link", "History", "Pins", "Groundwork"]


def test_after_leaving_the_screens_own_slow_fetch_does_not_run():   # the frame stops a screen's watches itself
    left = run(answers_after(), steps=[{"hash": "#/graph"}])
    later = run(answers_after(), steps=[{"hash": "#/graph"}, {"interval": True}, {"fire": 5000}, {"interval": True}])
    assert later["fetched"].count("/api/changes") == left["fetched"].count("/api/changes")   # its own watch asks no more


# ---- no language model, no name, no invented words ----
def test_no_call_to_a_language_model_and_no_fetch_but_the_page_servers():
    src = (APP / SCREEN).read_text()
    assert "freed" not in src.lower()
    for call in re.findall(r"\b(?:fetch|XMLHttpRequest|WebSocket|sendBeacon|EventSource|import)\b\s*\(?\s*([^)\n,;]{0,60})", src):
        raise AssertionError("a network call in the Notes file: " + call)
    assert "http://" not in src and "https://" not in src
    assert not re.findall(r"App\.(?:get|post|watch)\(\s*([^),]*)", src) or all(
        a.strip().startswith("'/api/") for a in re.findall(r"App\.(?:get|post|watch)\(\s*([^),]*)", src))
    assert "OpenAI" not in src
    # the one place the file names the model's maker is the notice shown before anything is sent
    assert src.count("Anthropic") == 1 and "What you paste is sent to Anthropic" in src


def test_no_errors():
    assert run(answers_after())["errors"] == []
