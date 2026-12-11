"""The chat's turns (src/gatekeeper/app/talk-chat.js, the switch `talk`), run in node through tests/js/app_harness.cjs on made-up
feeds in the shape of `GET /api/talk/chat` (the server's route is tested elsewhere). The chat is drawn into the page's `scr`
element, so the harness's clicks and typing reach it."""
import copy
import json
import re
from pathlib import Path

from test_pageserver import run_app

CHAT = "talk-chat.js"
CSS = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app" / "talk-chat.css"
JS = Path(__file__).resolve().parent.parent / "src" / "gatekeeper" / "app" / "talk-chat.js"


def msg(id, text, frm="agent", **over):
    m = {"id": id, "from": frm, "by": "", "at": "2026-11-28T11:05:00Z", "text": text, "to": "", "status": "ready", "note": "",
         "rests_on": [], "buttons": [], "edit": None}
    m.update(over)
    return m


def reply_btn(id, label):
    return {"id": id, "label": label, "kind": "reply", "href": ""}


QUESTION = msg("m2", "emma-claude and matthew-codex-1 are free, since their parts were cut. Who takes Keyboard row?",
               buttons=[reply_btn("b-emma", "emma-claude"), reply_btn("b-matthew", "matthew-codex-1"), reply_btn("b-no", "Not yet")])


def feed(*messages, you=(), decided=None, **over):
    f = {"person": "jonathan", "can_ask": True, "cannot_ask": "",
         "team": {"who": "Jonathan, Emma and Matthew see this", "unread": 1, "messages": copy.deepcopy(list(messages))},
         "you": {"who": "Only you see this", "unread": 0, "messages": list(you)},
         "decided": decided or {"count": 2, "line": "Agents decided 2 things without a person.", "link": "#/product"}}
    f.update(over)
    return f


def draw(f, conv="team", steps=(), reply="new Promise(function () {})", switches=None):
    """Draw the feed, run the steps (clicks, typing, evals), return (first html, snapshots, the harness's output)."""
    first = ("window.__calls = []; window.__resolve = null; window.__reject = null; window.__feed = %s;"
             "var reply = function (m, b, t) { window.__calls.push([m, b, t === undefined ? null : t]); return %s; };"
             "window.__reply = reply; App.talkChat(document.getElementById('scr'), %s, window.__feed, reply); 1"
             % (json.dumps(f), reply, json.dumps(conv)))
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": switches or {}}, "steps": [{"eval": first}] + list(steps)}, CHAT)
    return out["steps"][0]["els"]["scr"], out["steps"][1:], out


def scr(step):
    return step["els"]["scr"]


def test_question_waiting_is_plain_text_with_no_button_and_no_box_under_it():
    html, _, _ = draw(feed(msg("m1", "Keyboard row answers 3 of the 5 scoring lines (55 of the 100 points), and no one is building it."), QUESTION))
    assert "tc-mark" not in html and ">A</span>" not in html          # no "A" mark
    assert html.count('class="tc-say"') == 2 and "tc-b" not in html   # plain text, no bubble
    assert "Who takes Keyboard row?" in html
    assert "tc-pill" not in html and "<button" not in html and "<textarea" not in html and "<input" not in html
    assert "Not yet" not in html and "data-tc-reply" not in html     # the buttons are in the data and not drawn


def test_helper_names_do_not_break_at_their_hyphen():
    html, _, _ = draw(feed(QUESTION))
    assert '<span class="tc-nb">emma-claude</span> and <span class="tc-nb">matthew-codex-1</span>' in html


def test_waiting_message_is_the_reading_bubble_and_failed_is_plain():
    html, _, _ = draw(feed(msg("w", "", status="waiting"), msg("f", "It could not read the plan.", status="failed")))
    assert 'tc-wait">Reading the plan…</div>' in html
    assert 'tc-failed">It could not read the plan.</div>' in html
    assert "tc-pill" not in html
    html, _, _ = draw(feed(msg("w", "Looking at the lines…", status="waiting")))
    assert "Looking at the lines…" in html and "Reading the plan" not in html


def test_my_message_is_a_bubble_on_the_right_a_teammates_on_the_left_with_a_name_and_the_agents_has_none():
    html, _, _ = draw(feed(msg("a", "Who takes Keyboard row?"), msg("b", "emma-claude", "me"), msg("c", "I would wait.", "person", by="emma")))
    assert '<div class="tc-row tc-me"><div class="tc-col"><div class="tc-b">' in html
    assert '<div class="tc-row tc-other"><div class="tc-col"><span class="tc-by">emma</span>' in html
    assert html.count('class="tc-b"') == 2 and html.count('class="tc-say"') == 1   # the two people's are bubbles, the agent's is plain
    css = CSS.read_text()
    assert re.search(r"\.tc-row\.tc-me\{justify-content:flex-end\}", css) and "tc-other{justify-content" not in css.replace(" ", "")   # only my row is pushed right
    assert not re.search(r"\.tc-other \.tc-col\{[^}]*align-items:flex-end", css)   # a teammate's column starts at the left


def test_no_agent_message_has_a_mark_before_or_after_a_persons_turn():
    html, _, _ = draw(feed(msg("a", "One."), msg("b", "Two."), msg("c", "Mine", "me"), msg("d", "Three.")))
    assert "tc-mark" not in html and html.count('class="tc-say"') == 3 and html.count('class="tc-b"') == 1


def test_to_and_note_and_rests_on_fold():
    m = msg("m", "Emma, Keyboard row is yours.", to="To Emma", note="Kept on this laptop.",
            rests_on=[{"label": "Version 2 was made by Jonathan.", "href": "#/change/v2"}, {"label": "No link here", "href": ""},
                      {"label": "Bad", "href": "javascript:alert(1)"}])
    html, _, _ = draw(feed(m))
    assert '<span class="tc-to">To Emma</span><div class="tc-say">' in html
    assert '</div><span class="tc-note">Kept on this laptop.</span>' in html
    assert '<details class="tc-rests"><summary>What this rests on</summary>' in html and "open" not in html.split("<details")[1].split(">")[0]
    assert '<a class="tc-lk" href="#/change/v2">Version 2 was made by Jonathan.</a>' in html
    assert "<li>No link here</li>" in html and "<li>Bad</li>" in html and "javascript" not in html
    assert "<details" not in draw(feed(msg("m", "No lines.")))[0]


def test_open_buttons_and_the_link_field_are_one_plain_link_after_the_words():
    m = msg("m", "Drafted: emma-claude takes Keyboard row.", buttons=[{"id": "o", "label": "Open in New change", "kind": "open", "href": "#/new/suggested/s1"},
                                                                       {"id": "p", "label": "Open the demo", "kind": "open", "href": "#/demo"}])
    html, _, _ = draw(feed(m))
    assert 'Drafted: <span class="tc-nb">emma-claude</span> takes Keyboard row. <a class="tc-lk" href="#/new/suggested/s1">Open in New change</a></div>' in html
    assert html.count("<a ") == 1 and "tc-pill" not in html and "data-tc-reply" not in html and "Open the demo" not in html
    m = msg("m", "The demo moved.", link={"label": "See the demo", "href": "#/demo"}, buttons=[{"id": "o", "label": "Open elsewhere", "kind": "open", "href": "#/x"}])
    html, _, _ = draw(feed(m))
    assert html.count("<a ") == 1 and 'href="#/demo">See the demo</a>' in html and "Open elsewhere" not in html
    html, _, _ = draw(feed(msg("m", "Bad.", link={"label": "Go", "href": "javascript:alert(1)"})))
    assert "<a " not in html and "javascript" not in html


def test_a_new_feed_on_the_same_element_replaces_the_drawing_without_a_second_set_of_listeners():
    spec_eval = ("var h = document.getElementById('scr'); var f = window.__feed; f.team.messages = f.team.messages.slice(0, 1);"
                 "App.talkChat(h, 'team', f, window.__reply); (h.listeners.click || []).length + ':' + (h.listeners.input || []).length")
    _, steps, _ = draw(feed(msg("a", "First."), QUESTION), steps=[{"eval": spec_eval}])
    assert steps[0]["value"] == "1:0" and "Who takes Keyboard row?" not in scr(steps[0])


def test_a_brief_to_edit_is_not_drawn_but_its_note_is():
    offer = msg("h", "Matthew's laptop can take Groundwork. Reply with hand over, or not yet.", buttons=[reply_btn("go", "Hand it over"), reply_btn("no", "Not yet")],
                note="Brief for the helper: Write the setup steps.", edit={"label": "Brief for the helper", "text": "Write the setup steps.", "max": 2000, "opener": "Edit the brief"})
    html, _, _ = draw(feed(offer))
    assert "Reply with hand over, or not yet." in html and "Brief for the helper: Write the setup steps." in html
    assert not re.search(r"<textarea|<input|<button|tc-edit|tc-count|Edit the brief|Hand it over", html)


def test_choice_log_line_with_and_without_a_link_and_with_count_zero():
    html, _, _ = draw(feed(msg("a", "Hi.")), switches={"decided": True})
    assert html.rstrip().endswith('<div class="tc-decided">Agents decided 2 things without a person. <a class="tc-lk" href="#/product">See the choice log</a></div></div>')
    html, _, _ = draw(feed(msg("a", "Hi."), decided={"count": 1, "line": "Agents decided 1 thing without a person.", "link": ""}))
    assert "decided 1 thing without a person.</div>" in html and "choice log" not in html
    html, _, _ = draw(feed(msg("a", "Hi."), decided={"count": 0, "line": "", "link": ""}))
    assert "tc-decided" not in html
    for link in ("https://x", "//x", "javascript:alert(1)"):   # only a link that starts with #/ is drawn
        html, _, _ = draw(feed(msg("a", "Hi."), decided={"count": 1, "line": "Agents decided 1 thing without a person.", "link": link}), switches={"decided": True})
        assert "decided 1 thing without a person.</div>" in html and "choice log" not in html and "href" not in html
    html, _, _ = draw(feed(msg("a", "Hi."), you=[msg("y", "Yours.")]), conv="you")
    assert "Yours." in html and "tc-decided" not in html and "Hi." not in html


def test_all_text_is_escaped():
    evil = '<img src=x onerror=alert(1)> & "q"'
    m = msg("m", evil, to=evil, note=evil, rests_on=[{"label": evil, "href": '#/x" onclick="y'}], buttons=[reply_btn('b"x', evil)],
            edit={"label": evil, "text": "</textarea>" + evil, "max": 99}, link={"label": evil, "href": '#/y" a="'})
    html, _, _ = draw(feed(m, msg("p", evil, "person", by=evil), decided={"count": 1, "line": evil, "link": '#/d" x="'}), switches={"decided": True})
    assert "<img" not in html and "<textarea" not in html
    assert 'href="#/x&quot; onclick=&quot;y"' in html and 'href="#/y&quot; a=&quot;"' in html and 'href="#/d&quot; x=&quot;"' in html
    assert html.count("&lt;img") >= 8


def test_empty_conversation_draws_no_words():
    html, _, _ = draw(feed(decided={"count": 0, "line": "", "link": ""}))
    assert re.sub("<[^>]+>", "", html) == ""


def test_no_amber_in_the_turns_css_and_the_script():
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(), flags=re.S)
    for amber in ("--attn", "232,180,79", "E8B44F", "F2BE5C", "242,190,92", "amber", "attn", "#f5", "#fb", "#fc", "#e8b"):
        assert amber.lower() not in css.lower() and amber.lower() not in JS.read_text().lower(), amber
    assert not re.search(r"#(?:f[a-f0-9]|e[a-f])[a-f0-9]{2}[0-4][0-9a-f]\b", css, re.I)   # no warm yellow or orange hex


def test_css_uses_only_tc_names_and_the_scripts_words_are_few():
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(), flags=re.S)
    classes = set(re.findall(r"\.([A-Za-z][\w-]*)", re.sub(r"\([^)]*\)", "", css)))
    assert {c for c in classes if not c.startswith("tc")} == set(), classes
    for word in ("signed", "—"):
        assert word not in JS.read_text() and word not in css


def test_loading_the_script_changes_nothing_a_person_sees():
    spec = {"hash": "#/product", "steps": [{"hash": "#/graph"}]}
    base = run_app(spec)
    loaded = run_app(spec, CHAT)
    for k in ("sb", "tb", "screen", "fetched"):
        assert loaded[k] == base[k], k
    assert loaded["fetched"] == base["fetched"] and loaded["errors"] == []
    probe = {"hash": "", "steps": [{"eval": "Object.keys(App).sort().join()"}]}
    assert set(run_app(probe, CHAT)["steps"][0]["value"].split(",")) - set(run_app(probe)["steps"][0]["value"].split(",")) == {"talkChat"}


def test_a_next_step_with_go_on_and_later_in_its_data_is_plain_text():
    step = msg("take:g:step", "Next: Who takes Groundwork? matthew-codex-1 is still free. After that, 5 more things wait.",
               buttons=[reply_btn("go", "Go on"), reply_btn("later", "Later")])
    html, _, _ = draw(feed(step))
    assert "Next: Who takes Groundwork?" in html and "Go on" not in html and "Later" not in html and "<button" not in html


def test_a_message_of_kind_change_has_its_slot_and_without_the_block_draws_nothing():
    change = msg("c1", "A change is drafted.", kind="change")
    html, _, _ = draw(feed(msg("a", "Hi."), change))
    assert "A change is drafted." not in html
    html, steps, _ = draw(feed(msg("a", "Hi."), change), steps=[{"eval": "App.talkChangeBlock = function (m) { return '<div class=\\"cb\\">BLOCK ' + m.id + '</div>'; }; App.talkChat(document.getElementById('scr'), 'team', window.__feed); 1"}])
    assert "BLOCK c1" in scr(steps[0]) and 'class="cb"' in scr(steps[0])


def test_choice_log_has_no_link_while_the_decided_switch_is_off():
    html, _, _ = draw(feed(msg("a", "Hi.")))
    assert "decided 2 things without a person.</div>" in html and "choice log" not in html and "<a" not in html.split("tc-decided")[1]


def test_choice_log_link_is_empty_or_a_route_app_js_knows_and_reaches_the_list():
    from gatekeeper import talkchat
    link = talkchat.decided_block({"count": 2})["link"]
    assert talkchat.decided_block({"count": 0})["link"] == ""
    app_js = (JS.parent / "app.js").read_text()
    names = re.search(r"var ROUTE_NAMES = \{([^}]*)\}", app_js).group(1)
    known = {n.strip().strip("'\"") for n in re.findall(r"('?\w+'?)\s*:", names)}
    m = re.fullmatch(r"#/(\w+)", link)
    assert m and m.group(1) in known
    # the list is on that screen: Product draws "AI decided" while the switch is on
    assert m.group(1) == "product" and "AI decided" in (JS.parent / "screen-product.js").read_text()


def test_a_persons_asked_bubble_keeps_the_line_breaks_of_a_pasted_chat():
    assert ".tc-me .tc-b,.tc-other .tc-b{white-space:pre-wrap}" in CSS.read_text(encoding="utf-8")
