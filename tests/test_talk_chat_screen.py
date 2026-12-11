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


def tap(msg_id, btn_id):
    return {"click": {"attrs": {"data-tc-reply": btn_id, "data-tc-msg": msg_id}, "tag": "BUTTON"}}


def scr(step):
    return step["els"]["scr"]


def test_question_waiting_is_plain_text_with_pills_under_it_and_no_pick():
    html, _, _ = draw(feed(msg("m1", "Keyboard row answers 3 of the 5 scoring lines (55 of the 100 points), and no one is building it."), QUESTION))
    assert "tc-mark" not in html and ">A</span>" not in html          # no "A" mark
    assert html.count('class="tc-say"') == 2 and "tc-b" not in html   # plain text, no bubble
    assert "Who takes Keyboard row?" in html
    pills = re.findall(r'<button type="button" class="tc-pill"[^>]*>(.*?)</button>', html)
    assert [re.sub("<[^>]+>", "", p) for p in pills] == ["emma-claude", "matthew-codex-1", "Not yet"]
    assert html.count('class="tc-pill"') == 3          # every pill alike: nothing is marked or drawn differently
    assert 'class="tc-pill tc-pri' not in html and "tc-pick" not in html and "tc-sel" not in html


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


def test_open_buttons_are_links_and_not_taps():
    m = msg("m", "Drafted: emma-claude takes Keyboard row.", buttons=[{"id": "o", "label": "Open in New change", "kind": "open", "href": "#/new/suggested/s1"}])
    html, _, _ = draw(feed(m))
    assert '<a class="tc-pill tc-open" href="#/new/suggested/s1">Open in New change</a>' in html
    assert "data-tc-reply" not in html


def test_a_tap_calls_the_reply_and_swaps_pills_for_my_bubble_at_once():
    html, steps, out = draw(feed(msg("m1", "Hello."), QUESTION), steps=[tap("m2", "b-emma"), {"eval": "window.__calls"}])
    after = scr(steps[0])
    assert "tc-pill" not in after and "data-tc-reply" not in after
    assert '<div class="tc-row tc-me"><div class="tc-col"><div class="tc-b"><span class="tc-nb">emma-claude</span></div>' in after
    assert steps[1]["value"] == [["m2", "b-emma", None]]
    # a second tap on the same message while it goes does nothing
    _, steps, _ = draw(feed(QUESTION), steps=[tap("m2", "b-emma"), tap("m2", "b-no"), {"eval": "window.__calls"}])
    assert steps[2]["value"] == [["m2", "b-emma", None]]


def test_a_failed_reply_brings_the_pills_back_with_the_one_plain_line():
    _, steps, _ = draw(feed(QUESTION), reply="Promise.reject(new Error('Emma is not on this team.'))", steps=[tap("m2", "b-emma")])
    after = scr(steps[0])
    assert after.count('class="tc-pill"') == 3 and '<span class="tc-err">Emma is not on this team.</span>' in after
    assert 'tc-me' not in after
    _, steps, _ = draw(feed(QUESTION), reply="Promise.resolve({error: 'Not now.'})", steps=[tap("m2", "b-no")])
    assert 'tc-err">Not now.</span>' in scr(steps[0]) and scr(steps[0]).count('class="tc-pill"') == 3
    _, steps, _ = draw(feed(QUESTION), reply="Promise.reject(new Error(''))", steps=[tap("m2", "b-no")])
    assert 'tc-err">That did not go through. Try again.</span>' in scr(steps[0])
    # a tap after a failure goes again, and the line is gone while it does
    _, steps, _ = draw(feed(QUESTION), reply="Promise.reject(new Error('Nope.'))", steps=[tap("m2", "b-no"), tap("m2", "b-no")])
    assert len(steps) == 2


def test_a_reply_that_answers_a_whole_feed_draws_it():
    new = feed(QUESTION, msg("m3", "emma-claude", "me"), msg("m4", "Drafted: emma-claude takes Keyboard row.", buttons=[
        {"id": "o", "label": "Open in New change", "kind": "open", "href": "#/new/suggested/s1"}]))
    new["team"]["messages"][0]["buttons"] = []
    _, steps, _ = draw(feed(QUESTION), reply="Promise.resolve(window.__feed2)",
                       steps=[{"eval": "window.__feed2 = %s; 1" % json.dumps(new)}, tap("m2", "b-emma")])
    after = scr(steps[1])
    assert "Drafted: " in after and "Open in New change" in after and "data-tc-reply" not in after
    assert after.count("tc-row tc-me") == 1            # the tapped label is the server's own message now, once


def test_a_new_feed_on_the_same_element_replaces_the_drawing_without_a_second_set_of_listeners():
    spec_eval = ("var h = document.getElementById('scr'); var f = window.__feed; f.team.messages = f.team.messages.slice(0, 1);"
                 "App.talkChat(h, 'team', f, window.__reply); (h.listeners.click || []).length + ':' + (h.listeners.input || []).length")
    _, steps, _ = draw(feed(msg("a", "First."), QUESTION), steps=[{"eval": spec_eval}])
    assert steps[0]["value"] == "1:1" and "Who takes Keyboard row?" not in scr(steps[0])


def test_a_brief_to_edit_is_a_textarea_with_a_count_and_goes_with_the_reply():
    offer = msg("h", "Matthew's laptop can take Groundwork. Hand it over?", buttons=[reply_btn("go", "Hand it over"), reply_btn("no", "Not yet")],
                edit={"label": "Brief for the helper", "text": "Write the setup steps.", "max": 2000})
    html, steps, _ = draw(feed(offer), steps=[
        {"input": {"attrs": {"data-tc-edit": "h"}, "value": "Write the setup steps, then run them."}},
        tap("h", "go"), {"eval": "window.__calls"}])
    assert '<span class="tc-edit-l">Brief for the helper</span>' in html
    assert re.search(r'<textarea class="tc-edit-t"[^>]*maxlength="2000"[^>]*data-tc-edit="h">Write the setup steps\.</textarea>', html)
    assert '>22 / 2000</span>' in html
    assert "tc-edit" not in scr(steps[1])              # the box goes with the pills
    assert steps[2]["value"] == [["h", "go", "Write the setup steps, then run them."]]
    # untouched, the prefilled text goes; and a message without an edit sends none
    _, steps, _ = draw(feed(offer), steps=[tap("h", "no"), {"eval": "window.__calls"}])
    assert steps[1]["value"] == [["h", "no", "Write the setup steps."]]
    _, steps, _ = draw(feed(QUESTION), steps=[tap("m2", "b-no"), {"eval": "window.__calls"}])
    assert steps[1]["value"] == [["m2", "b-no", None]]


def test_the_edit_is_cut_to_its_max_and_keeps_what_was_typed_across_a_redraw():
    offer = msg("h", "Hand it over?", buttons=[reply_btn("go", "Hand it over")], edit={"label": "Brief for the helper", "text": "Hi", "max": 10})
    redraw = "App.talkChat(document.getElementById('scr'), 'team', window.__feed, window.__reply); 1"
    _, steps, _ = draw(feed(offer), steps=[{"input": {"attrs": {"data-tc-edit": "h"}, "value": "0123456789ABC"}}, {"eval": redraw},
                                           tap("h", "go"), {"eval": "window.__calls"}])
    assert ">0123456789</textarea>" in scr(steps[1]) and steps[3]["value"] == [["h", "go", "0123456789"]]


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
            edit={"label": evil, "text": "</textarea>" + evil, "max": 99})
    html, _, _ = draw(feed(m, msg("p", evil, "person", by=evil), decided={"count": 1, "line": evil, "link": '#/d" x="'}), switches={"decided": True})
    assert "<img" not in html and "&lt;/textarea&gt;" in html and "</textarea></textarea>" not in html
    assert 'href="#/x&quot; onclick=&quot;y"' in html and 'data-tc-reply="b&quot;x"' in html and 'href="#/d&quot; x=&quot;"' in html
    assert html.count("&lt;img") >= 7


def test_empty_conversation_draws_one_quiet_line_that_writes_a_change():
    html, _, _ = draw(feed(decided={"count": 0, "line": "", "link": ""}))
    assert re.sub("<[^>]+>", "", html) == "Write a change yourself" and 'href="#/talk/change"' in html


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


def test_a_brief_with_an_opener_shows_once_as_the_note_and_opens_its_box_only_from_the_small_button():
    handed = msg("handed:p", "Handed Keyboard row to emma-claude on emma's laptop.", note="Brief for the helper: Build “Keyboard row”.",
                 buttons=[reply_btn("brief", "Save the brief")],
                 edit={"label": "Brief for the helper", "text": "Build “Keyboard row”.", "max": 2000, "opener": "Edit the brief"})
    html, steps, _ = draw(feed(handed), steps=[
        {"click": {"attrs": {"data-tc-open": "handed:p"}, "tag": "BUTTON"}},
        {"input": {"attrs": {"data-tc-edit": "handed:p"}, "value": "A better brief."}},
        tap("handed:p", "brief"), {"eval": "window.__calls"}])
    assert "Brief for the helper: Build" in html and "tc-edit" not in html and "Save the brief" not in html
    assert html.count(">Edit the brief</button>") == 1
    opened = scr(steps[0])
    assert "<textarea" in opened and "Save the brief" in opened and "Edit the brief" not in opened
    assert "Brief for the helper: Build" not in opened     # the second copy is gone while the box is open
    assert steps[3]["value"] == [["handed:p", "brief", "A better brief."]]


def test_a_next_step_is_a_bubble_with_go_on_and_later_pills():
    step = msg("take:g:step", "Next: Who takes Groundwork? matthew-codex-1 is still free. After that, 5 more things wait.",
               buttons=[reply_btn("go", "Go on"), reply_btn("later", "Later")])
    html, steps, _ = draw(feed(step), steps=[tap("take:g:step", "go"), {"eval": "window.__calls"}])
    assert "Next: Who takes Groundwork?" in html and ">Go on</button>" in html and ">Later</button>" in html
    assert "tc-edit" not in html
    assert steps[1]["value"] == [["take:g:step", "go", None]]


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
