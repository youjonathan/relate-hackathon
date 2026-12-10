"""The Notes screen (src/gatekeeper/app/screen-notes.js), run in node through tests/js/app_harness.cjs with the
Product screen's made-up answers (the saved example's own ids, names and times) and made-up answers for GET /api/notes
in the shape of the contract: Notes is read-only, the assistant's lines show as added lines, a Talk draft that waits
for a signature shows as a diff, what changed since the person last looked is marked, and leaving posts the seen mark."""

import html as htmllib
import json
import re

from test_pageserver import ROOT, run_app
from test_screen_product import V1, V2, answers_after, answers_first, cid, PRODUCT_V2

SCREEN = "screen-notes.js"
APP = ROOT / "src" / "gatekeeper" / "app"
E1 = "notesedit-jonathan-0001"


def notes(**over):
    """GET /api/notes: one edit by Jonathan, the person has seen version 2 but not the edit."""
    n = {"off": False, "no_kinds": False, "reason": "", "source": "claude", "writing": False, "error": "",
         "sections": {"who": [{"text": "People who copy on a phone and paste on a laptop", "src": 1, "added": True},
                              {"text": "Anyone who types a lot", "src": 1, "added": False}],
                      "undecided": [{"text": "Does a copy stay after a restart?", "src": 1, "added": True}]},
         "removed": {"who": ["Only people with an account"], "undecided": []},
         "sources": [{"n": 1, "edit": E1, "at": "2026-11-28T11:03:00Z", "by": "jonathan", "from": "a pasted chat, 9 lines", "turn": ""}],
         "log": [{"edit": E1, "at": "2026-11-28T11:03:00Z", "by": "jonathan", "from": "a pasted chat, 9 lines",
                  "said": "Added who it is for and one open question from Jonathan\u2019s paste."}],
         "seen": {"edit": "", "version": V2, "at": "2026-11-28T11:02:30Z"}, "newest": E1, "pending": []}
    n.update(over)
    return n


def pending(**over):
    p = {"id": "suggestion-jonathan-0007", "at": "2026-11-28T11:04:00Z", "by": "emma", "turn": "",
         "sentence": "You paste earlier copies from the keyboard, and pin the ones you reuse.",
         "reason": "People reuse a few copies all day.",
         "product": "Everything you copied today is one tap away, and pinned copies never leave the row.",
         "drops": [{"part": cid("pins"), "name": "Pins", "reason": "Pinned copies move into the row itself."}],
         "adds": [{"title": "Pinned row", "description": "A short row of copies you pinned."}]}
    p.update(over)
    return p


def with_notes(n, a=None):
    a = a or answers_after()
    a["/api/notes"] = n
    return a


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


def lines(html, title):
    """Each line of a section as (mark, name, text without the source chip): mark is '', 'add' or 'del'."""
    out = []
    for r in re.split(r'(?=<div class="ln )', section(html, title))[1:]:
        r = r.split("</div>")[0] + "</div>"
        mark = re.search(r'data-mark="(\w+)"', r)
        name = re.search(r'<span class="n nt-nm"[^>]*title="([^"]*)"', r)
        body = re.search(r'<span class="c">(.*)</span></div>', r, re.S).group(1)
        out.append((mark.group(1) if mark else "", name.group(1) if name else "", text(re.sub(r'<span class="src[^>]*>.*?</span>', "", body))))
    return out


def posts(out, path):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == path]


def bar(html):
    m = re.search(r'<div class="nt-bar">.*?</div>', html, re.S)
    return m.group(0) if m else ""


# ---- the frame opens it, built ----
def test_the_screen_is_built_and_the_top_bar_is_the_designs():
    out = run(with_notes(notes()))
    assert "This screen is not built yet" not in out["screen"]
    assert 'class="ni act" data-go="#/notes"' in out["sb"]
    assert out["tb"].count("<span>Notes</span>") == 1
    assert "searchbox" not in out["tb"] and "Search" not in out["tb"] and "New change" in out["tb"] and 'data-go="#/new"' in out["tb"]


# ---- B1: nothing to type into ----
def test_notes_has_no_place_to_type_and_no_paste_box_hint_or_send():
    for a in (with_notes(notes()), answers_after(), with_notes(notes(off=True, sections={}, source=None))):
        s = run(a)["screen"]
        assert not re.search(r"<(?:textarea|input)\b", s) and "contenteditable" not in s
        for gone in ["Paste or say anything", "Send", "Add a picture", "data-nt-f", "asst-in", "⌘"]:
            assert gone not in s, gone


def test_the_read_only_line_title_and_the_sections_in_order():
    s = run(with_notes(notes()))["screen"]
    assert "Only the assistant writes here. People read it, and confirm what changes the product." in s
    assert "<span>Updated 11:02</span>" in s and '<div class="nt-t">Clipboard</div>' in s
    heads = [text(h) for h in re.findall(r'<div class="nt-h[^"]*">.*?</div>', s)]
    names = [re.sub(r"(confirmed, v\d|from Talk|Needs a signature).*", "", h).strip() for h in heads]
    assert names == ["What it is", "Who it is for", "What is in it", "What was dropped, and why", "Not decided yet", "Where this came from"]
    assert s.index('<div class="nt-t">') < s.index('<div class="nt-bar">') < s.index("What it is")


# ---- B2: the assistant's sections ----
def test_added_lines_carry_the_plus_removed_lines_the_minus_and_every_line_its_source_chip():
    s = run(with_notes(notes()))["screen"]
    assert lines(s, "Who it is for") == [("add", "", "People who copy on a phone and paste on a laptop"),
                                          ("", "", "Anyone who types a lot"), ("del", "", "Only people with an account")]
    assert lines(s, "Not decided yet") == [("add", "", "Does a copy stay after a restart?")]
    who = section(s, "Who it is for")
    assert '<span class="sg">from Talk</span>' in who and "Needs a signature" not in who
    assert who.count('<span class="src nt-chip" title="Source 1">1</span>') == 2          # the removed line has no number
    assert '<span class="g" aria-hidden="true">+</span>' in who and '<span class="g" aria-hidden="true">−</span>' in who
    assert "Needs a signature" not in s


def test_the_sources_are_listed_under_where_this_came_from_by_number():
    s = run(with_notes(notes()))["screen"]
    sec = section(s, "Where this came from")
    assert re.search(r'<div class="nt-src nt-srcn"><span class="src nt-chip">1</span><span>a pasted chat, 9 lines, Jonathan at 11:03</span></div>', sec)
    got = re.findall(r'<div class="nt-src"><span class="tag">(v\d)</span><span class="lk" data-go="([^"]*)">([^<]*)</span></div>', sec)
    assert got == [("v2", "#/change/" + V2, "the change Jonathan made at 11:02"), ("v1", "#/change/" + V1, "the change Jonathan made at 11:00")]


def test_a_section_with_no_lines_says_the_assistant_writes_it_from_talk():
    n = notes(sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []}, sources=[], log=[])
    s = run(with_notes(n))["screen"]
    for title in ("Who it is for", "Not decided yet"):
        assert section(s, title).count("The assistant writes this from what the team says in Talk.") == 1
        assert 'class="ln' not in section(s, title)
    assert bar(s) == ""


# ---- the signed sections ----
def test_the_signed_sections_are_drawn_from_the_version_with_nothing_marked_when_seen():
    n = notes(sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []})
    s = run(with_notes(n))["screen"]
    what = section(s, "What it is")
    assert '<span class="sg">confirmed, v2</span>' in what and PRODUCT_V2 in what and "Needs a signature" not in what
    got = lines(s, "What is in it")
    assert [g[1] for g in got] == ["Keyboard row", "Laptop link", "History", "Pins", "Groundwork"]   # Product's order
    assert all(g[0] == "" for g in got)
    assert got[0][2] == "A row above the keyboard shows your latest copies; tap one to paste it."
    drops = lines(s, "What was dropped, and why")
    assert [g[1] for g in drops] == ["Background saver", "Copy alerts", "Account sign-in"] and all(g[0] == "" for g in drops)
    assert drops[0][2] == "iOS does not let an app read the clipboard in the background, so it missed most copies. “The saver goes too”"
    assert 'data-mark' not in s and bar(s) == ""


def test_nested_parts_sit_under_their_parent_and_a_first_version_has_no_drops():
    n = notes(seen={"edit": E1, "version": V1, "at": ""}, sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []})
    s = run(with_notes(n, answers_first()))["screen"]
    got = lines(s, "What is in it")
    assert [g[1] for g in got] == ["Account sign-in", "Laptop link", "Background saver", "Copy alerts", "History", "Pins", "Groundwork"]
    assert 'class="n nt-nm" style="padding-left:8px" title="Copy alerts"' in s
    assert "What was dropped" not in s and '<span class="sg">confirmed, v1</span>' in s


def test_what_it_is_is_left_out_without_a_product():
    a = with_notes(notes(), answers_after(product=None))
    s = run(a)["screen"]
    assert "What it is" not in s and "What is in it" in s


def test_what_is_in_it_waits_for_the_graph_and_then_comes_in_order():
    a = with_notes(notes())
    good = a["/api/graph?version=" + V2]
    a["/api/graph?version=" + V2] = [{"$status": 500, "$body": {}}, good]
    out = run(a, steps=[{"interval": True}, {"fire": 1000}, {"interval": True}])   # the frame asks again after 1 s
    early = out["steps"][0]["screen"]
    assert "What is in it" not in early and "What was dropped, and why" in early and "Clipboard" in early
    assert [g[1] for g in lines(out["screen"], "What is in it")] == ["Keyboard row", "Laptop link", "History", "Pins", "Groundwork"]


# ---- B3: a Talk draft that waits for a signature ----
def test_a_pending_draft_draws_as_a_diff_with_the_pill_and_a_review_link():
    s = run(with_notes(notes(pending=[pending()], sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []})))["screen"]
    what = section(s, "What it is")
    assert lines(s, "What it is") == [("del", "", PRODUCT_V2), ("add", "", pending()["product"])]
    assert what.count('<span class="pill attn"><span class="dot hollow attn"></span>Needs a signature</span>') == 1
    init = lines(s, "What is in it")
    assert ("del", "Pins", "Copies you pin stay at the top and are never cleared.") in init   # struck in place, not removed from the list
    assert init[-1] == ("add", "Pinned row", "A short row of copies you pinned.")
    assert [g[0] for g in init].count("") == 4
    assert section(s, "What is in it").count("Needs a signature") == 1
    assert ("add", "Pins", "Pinned copies move into the row itself.") in lines(s, "What was dropped, and why")
    assert section(s, "What was dropped, and why").count("Needs a signature") == 1
    assert s.count("Needs a signature") == 3
    assert 'data-go="#/new/suggested/suggestion-jonathan-0007">Review the change</span>' in s


def test_with_no_pending_draft_there_is_no_pill_and_no_review_button():
    s = run(with_notes(notes()))["screen"]
    assert "Needs a signature" not in s and "Review the change" not in s and "Some change the product" not in s


def test_the_review_link_goes_to_the_draft():
    out = run(with_notes(notes(pending=[pending()])), steps=[{"click": "#/new/suggested/suggestion-jonathan-0007"}])
    assert out["hash"] == "#/new/suggested/suggestion-jonathan-0007"


# ---- B4: the signed words since the person last looked ----
def test_signed_lines_new_since_the_seen_version_are_added_and_gone_ones_struck():
    n = notes(seen={"edit": E1, "version": V1, "at": ""}, sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []})
    s = run(with_notes(n))["screen"]
    assert [g[0] for g in lines(s, "What it is")] == ["del", "add"] and "Needs a signature" not in s
    init = lines(s, "What is in it")
    assert init[0] == ("add", "Keyboard row", "A row above the keyboard shows your latest copies; tap one to paste it.")
    assert init[1:3] == [("del", "Laptop link", "What you copy on the laptop shows up on the phone."),
                         ("add", "Laptop link", "What you copy on the laptop shows up on the phone, with no account.")]
    assert [g[0] for g in init[3:6]] == ["", "", ""]
    assert sorted(g[1] for g in init if g[0] == "del" and g[1] not in ("Laptop link",)) == ["Account sign-in", "Background saver", "Copy alerts"]
    assert [g[0] for g in lines(s, "What was dropped, and why")] == ["add", "add", "add"]


def test_with_no_seen_mark_the_drawn_version_is_compared_with_the_one_before_it():
    n = notes(seen=None, sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []})
    s = run(with_notes(n))["screen"]
    assert "Keyboard row" in "".join(g[1] for g in lines(s, "What is in it") if g[0] == "add")
    assert [g[0] for g in lines(s, "What it is")] == ["del", "add"]
    n = notes(seen=None, sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []})
    s = run(with_notes(n, answers_first()))["screen"]                  # a first version has nothing before it
    assert "data-mark" not in s


def test_nothing_in_the_signed_sections_is_marked_when_the_seen_version_is_the_drawn_one():
    s = run(with_notes(notes()))["screen"]
    assert "data-mark" not in section(s, "What it is") + section(s, "What is in it") + section(s, "What was dropped, and why")


# ---- B5: the bar ----
def test_the_bar_counts_the_added_replaced_and_removed_lines_and_says_whose_words():
    n = notes(seen={"edit": E1, "version": V1, "at": ""})
    b = bar(run(with_notes(n))["screen"])
    # added: Keyboard row, three drops, a who line and an open question = 6; replaced: the statement and Laptop link = 2; removed: three parts, one who line = 4
    assert "<b>6 lines added, 2 replaced, 4 removed</b>, from Jonathan’s pasted chat, 9 lines in Talk at 11:03." in b
    assert "wait for a signature" not in b and '>Mark as seen</span>' in b and "Review the change" not in b


def test_the_bar_with_a_draft_names_the_signature_and_has_the_review_button():
    n = notes(pending=[pending()], sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []})
    b = bar(run(with_notes(n))["screen"])
    assert "<b>2 lines added, 1 replaced, 1 removed</b>" in b                       # Pinned row and the drop's reason; the statement; Pins
    assert "Some change the product and wait for a signature." in b
    assert re.search(r'data-go="#/new/suggested/suggestion-jonathan-0007">Review the change</span>', b) and 'data-nt="seen">Mark as seen</span>' in b
    assert "from Emma’s draft in Talk at 11:04" in b


def test_the_bar_is_left_out_when_nothing_is_marked():
    n = notes(sections={"who": [{"text": "Anyone", "src": 1, "added": False}], "undecided": []}, removed={"who": [], "undecided": []})
    s = run(with_notes(n))["screen"]
    assert 'class="nt-bar"' not in s and "Mark as seen" not in s


def test_the_screens_fixed_new_sentences_carry_the_marker():
    src = (APP / SCREEN).read_text(encoding="utf-8")
    for sentence in ["Only the assistant writes here.", "Some change the product and wait for a signature.", "Needs a signature",
                     "The assistant writes this from what the team says in Talk.", "The assistant is writing Notes from what was just said.",
                     "Only the assistant writes Notes, from what the team says in Talk."]:
        line = [l for l in src.splitlines() if sentence in l and not l.lstrip().startswith("//")]
        assert line and all("stand-in words (picks page)" in l for l in line), sentence


def test_mark_as_seen_posts_what_was_drawn_and_clears_every_mark():
    n = notes(seen={"edit": "", "version": V1, "at": ""})
    a = with_notes(n)
    a["/api/notes/seen"] = {"seen": {"edit": E1, "version": V2, "at": ""}}
    out = run(a, steps=[{"click": {"attrs": {"data-nt": "seen"}}}])
    assert posts(out, "/api/notes/seen") == [{"edit": E1, "version": V2}]
    s = out["screen"]
    assert "data-mark" not in s and 'class="nt-bar"' not in s
    assert "People who copy on a phone and paste on a laptop" in s                       # the lines stay, only the marks go


def test_the_marks_stay_for_the_whole_visit_and_a_later_edit_marks_again():
    a = with_notes(notes())
    out = run(a, steps=[{"fire": 3000}, {"fire": 3000}])
    assert out["steps"][1]["screen"].count('data-mark="add"') == out["screen"].count('data-mark="add"') >= 2
    assert posts(out, "/api/notes/seen") == []
    b = with_notes([notes(), notes(newest="notesedit-jonathan-0002")])
    b["/api/notes/seen"] = {"seen": {}}
    out = run(b, steps=[{"click": {"attrs": {"data-nt": "seen"}}}, {"fire": 3000}])
    assert posts(out, "/api/notes/seen") == [{"edit": E1, "version": V2}]
    assert out["steps"][1]["screen"].count('data-mark="add"') >= 2                          # a newer edit is not covered by that mark


def test_leaving_posts_the_seen_mark_of_what_was_drawn():
    a = with_notes(notes())
    a["/api/notes/seen"] = {"seen": {}}
    out = run(a, steps=[{"hash": "#/graph"}])
    assert posts(out, "/api/notes/seen") == [{"edit": E1, "version": V2}]
    assert "/api/notes" in out["fetched"]


def test_leaving_with_no_edit_yet_posts_an_empty_edit_and_off_or_missing_answers_post_nothing():
    n = notes(newest="", log=[], sources=[], sections={"who": [], "undecided": []}, removed={"who": [], "undecided": []}, seen=None)
    out = run(with_notes(n), steps=[{"hash": "#/graph"}])
    assert posts(out, "/api/notes/seen") == [{"edit": "", "version": V2}]
    for bad in (notes(off=True), notes(no_kinds=True, reason="x"), {"$status": 404, "$body": {}}):
        out = run(with_notes(bad), steps=[{"hash": "#/graph"}])
        assert posts(out, "/api/notes/seen") == [], bad


# ---- B6: the panel ----
def panel(out):
    s = out["screen"]
    return s[s.index('<aside class="asst">'):]


def test_the_panel_is_read_only_and_shows_the_log_oldest_first():
    n = notes(log=[{"edit": "e0", "at": "2026-11-28T11:00:30Z", "by": "emma", "from": "Can we drop the saver?", "said": "Noted two open questions."},
                   notes()["log"][0]])
    p = panel(run(with_notes(n)))
    assert "Only the assistant writes Notes, from what the team says in Talk." in p
    assert re.search(r'<div class="by">Emma 11:00</div><div class="bub"><span class="chipf">Can we drop the saver\?</span></div>', p)
    assert re.search(r'<div class="by">.*Assistant 11:00</div><div class="bub">Noted two open questions\.</div>', p)
    assert p.index("Noted two open questions.") < p.index("Added who it is for") and "Jonathan 11:03" in p and "Assistant 11:03" in p
    assert "writing" not in p and "nt-warn" not in p and "needs Claude Code" not in p


def test_the_panel_says_it_is_writing_and_shows_an_error_as_a_warning():
    p = panel(run(with_notes(notes(writing=True, error="The assistant could not write Notes: no answer."))))
    assert '<div class="note nt-writing">The assistant is writing Notes from what was just said.</div>' in p
    assert '<div class="note nt-warn">The assistant could not write Notes: no answer.</div>' in p


def test_the_panel_when_not_connected_has_the_existing_lines_and_the_new_change_button():
    p = panel(run(with_notes(notes(source=None, log=[]))))
    assert "The assistant needs Claude Code on this laptop. Open Terminal, run claude once and sign in." in p
    assert "To change the product, write the change yourself." in p
    assert re.search(r'<span class="btn sm" data-go="#/new">.*New change<kbd>C</kbd></span>', p)


def test_the_panel_for_no_kinds_shows_the_reason_and_the_document_has_no_assistant_sections():
    out = run(with_notes(notes(no_kinds=True, reason="This copy cannot keep Notes yet: update it.")))
    assert '<div class="note nt-warn">This copy cannot keep Notes yet: update it.</div>' in panel(out)
    assert "Who it is for" not in out["screen"] and "What it is" in out["screen"] and 'class="nt-bar"' not in out["screen"]


def test_the_panel_when_the_switch_is_off_is_only_the_read_only_line():
    out = run(with_notes({"off": True}))
    p = panel(out)
    assert "Only the assistant writes Notes" in p and 'class="msg' not in p and "nt-warn" not in p and "needs Claude Code" not in p
    assert "Who it is for" not in out["screen"] and "Not decided yet" not in out["screen"] and "What it is" in out["screen"]


def test_a_failed_or_missing_answer_draws_the_signed_sections_and_the_read_only_line():
    for a in (answers_after(), with_notes({"$status": 404, "$body": {}}), with_notes({"$fail": True})):
        out = run(a)
        s = out["screen"]
        assert "Only the assistant writes here." in s and "What it is" in s and "What is in it" in s and "Where this came from" in s
        assert "Who it is for" not in s and "data-mark" not in s and 'class="nt-bar"' not in s and "Only the assistant writes Notes" in panel(out)
        assert out["errors"] == []


TALK_STUB = """
window.__cls = {}; window.__store = {}; window.clearTimeout = function () {};
document.body = { classList: { add: function (n) { window.__cls[n] = true; }, remove: function (n) { delete window.__cls[n]; } } };
window.localStorage = { getItem: function (k) { return k in window.__store ? window.__store[k] : null; },
                        setItem: function (k, v) { window.__store[k] = String(v); } };
window.__store['td-open'] = '0';
"""


def test_the_open_talk_button_opens_the_dock_with_its_box_asked_for_focus(tmp_path):
    stub = tmp_path / "dock-stub.js"
    stub.write_text(TALK_STUB, encoding="utf-8")
    a = with_notes(notes())
    a["/api/switches"] = {"talk": True}
    a["/api/talk/chat"] = {"person": "jonathan", "can_ask": True, "cannot_ask": "", "decided": {"count": 0, "line": "", "link": ""},
                           "team": {"who": "Jonathan sees this", "unread": 0, "messages": []},
                           "you": {"who": "Only you see this", "unread": 0, "messages": []}}
    spec = {"defaults": False, "answers": a, "hash": "#/notes", "person": "jonathan",
            "steps": [{"fire": 4000}, {"eval": "window.__store['td-open']"}, {"click": {"attrs": {"data-nt": "talk"}}},
                      {"eval": "window.__store['td-open']"}, {"eval": "App.talkDock.state().tab + '|' + App.talkDock.state().text"},
                      {"eval": "App.talkDock.state().focus"}]}
    out = run_app(spec, SCREEN, stub, "talk-dock.js")
    assert 'data-nt="talk">Open Talk</span>' in out["steps"][0]["screen"]
    assert out["values"] == ["0", "1", "team|", True]                          # hidden, then opened on Team with an empty box
    assert 'id="td-in"' in out["els"]["td-foot"] and out["hash"] == "#/notes"


def test_there_is_no_open_talk_button_when_talk_is_off():
    assert "Open Talk" not in run(with_notes(notes()))["screen"]


# ---- the empty state ----
def test_the_empty_state():
    a = with_notes(notes())
    a["/api/changes"] = {"changes": []}
    s = run(a)["screen"]
    assert "No changes yet" in s and "Say a change once. Every AI helper hears it at its next step." in s
    assert re.search(r'<span class="btn" data-go="#/new">.*New change<kbd>C</kbd></span>', s)
    assert "nt-doc" not in s and "What is in it" not in s and "Only the assistant writes Notes" in s


# ---- redraw and leaving ----
def test_every_link_of_the_screen():
    s = run(with_notes(notes(pending=[pending()])))["screen"]
    assert sorted(re.findall(r'data-go="([^"]*)"', s)) == sorted(["#/change/" + V2, "#/change/" + V1, "#/new/suggested/suggestion-jonathan-0007"])


def test_a_redraw_with_nothing_changed_leaves_the_html_alone():
    out = run(with_notes(notes()), steps=[{"interval": True}, {"interval": True}])
    assert out["steps"][0]["screen"] == out["steps"][1]["screen"] == out["screen"]


def test_notes_is_read_every_three_seconds_and_not_after_leaving():
    out = run(with_notes(notes()), steps=[{"fire": 3000}, {"fire": 3000}])
    assert out["fetched"].count("/api/notes") >= 3
    left = run(with_notes(notes()), steps=[{"hash": "#/graph"}])
    later = run(with_notes(notes()), steps=[{"hash": "#/graph"}, {"interval": True}, {"fire": 5000}, {"interval": True}])
    assert later["fetched"].count("/api/notes") == left["fetched"].count("/api/notes")
    assert later["fetched"].count("/api/changes") == left["fetched"].count("/api/changes")


# ---- no language model, no name, no invented words ----
def test_no_call_to_a_language_model_and_no_fetch_but_the_page_servers():
    src = (APP / SCREEN).read_text(encoding="utf-8")
    for call in re.findall(r"\b(?:fetch|XMLHttpRequest|WebSocket|sendBeacon|EventSource|import)\b\s*\(?\s*([^)\n,;]{0,60})", src):
        raise AssertionError("a network call in the Notes file: " + call)
    assert "http://" not in src and "https://" not in src
    paths = re.findall(r"App\.(?:get|post|watch)\(\s*([^),]*)", src)
    assert paths and all(a.strip().startswith("'/api/") for a in paths)
    assert "OpenAI" not in src and "Anthropic" not in src and "notesPaste" not in src
    for name in ("Shift Match", "Maya", "Theo", "Priya"):
        assert name not in src


def test_no_errors():
    assert run(with_notes(notes(pending=[pending()])))["errors"] == []
