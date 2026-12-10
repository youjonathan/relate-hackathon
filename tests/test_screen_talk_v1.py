"""The chat's look (the picked drawing V1): All-Nighter's replies as plain text, one grey summary line for what it did that
opens to rows and rows that open in place, the sentences of an answer as one paragraph, and which tab the dock opens on. Run
in node through tests/js/app_harness.cjs, on feeds written to the contract of `GET /api/talk/chat` (docs/talk.md)."""
import json
import re

from test_screen_talk_dock import DAY, TEAM, click, feed as dock_feed, go, msg as dock_msg
from test_talk_chat_screen import draw, feed, msg, reply_btn, scr
from test_screen_product import SCREEN


def act(id_, kind, line, names=(), detail="", brief="", reassign="", **over):
    m = msg(id_, "", line, act={"kind": kind, "line": line, "names": list(names), "detail": detail, "brief": brief, "reassign": reassign})
    m.update(over)
    return m


def group(*acts, summary="Handed out 2 parts, warned 1 helper"):
    return msg("acts:" + acts[0]["id"], "", summary, kind="acts", summary=summary, acts=list(acts))


KEYBOARD = act("handed:kb", "handout", "Handed Keyboard row to emma-claude", ["Keyboard row", "emma-claude"],
               detail="On emma's laptop.", brief="Build Keyboard row. You are the only one on it.", reassign="Give Keyboard row to ",
               note="Brief for the helper: Build Keyboard row.", buttons=[reply_btn("brief", "Save the brief")],
               edit={"label": "Brief for the helper", "text": "Build Keyboard row. You are the only one on it.", "max": 2000, "opener": "Edit brief"})
GROUND = act("handed:gw", "handout", "Handed Groundwork to matthew-codex-1", ["Groundwork", "matthew-codex-1"], detail="On matthew's laptop.")
WARN = act("w1", "warned", "Warned emma-claude-2 that your 11:02 change touches Pins", ["emma-claude-2"])
S0 = msg("t1:s0", "Keyboard row answers 3 of the 5 lines.", rests_on=[{"label": "Part Keyboard row is in the plan.", "href": "#/product/k"}])
S1 = msg("t1:s1", "It is with emma-claude now.", rests_on=[{"label": "Part Keyboard row is in the plan.", "href": "#/product/k"}, {"label": "Version 2 is current.", "href": ""}])
G = group(KEYBOARD, GROUND, WARN)
LINE = {"click": {"attrs": {"data-tc-line": G["id"]}, "tag": "BUTTON"}}


def row(i):
    return {"click": {"attrs": {"data-tc-row": [KEYBOARD, GROUND, WARN][i]["id"]}, "tag": "BUTTON"}}


def text(html):
    return re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", html)).strip()


def test_the_summary_line_comes_before_the_paragraph_and_no_row_is_drawn_until_it_is_opened():
    html, steps, _ = draw(feed(G, S0, S1), steps=[LINE, row(0)])
    assert html.index("Handed out 2 parts, warned 1 helper") < html.index("Keyboard row answers 3 of the 5 lines.")
    assert 'aria-expanded="false"' in html and "data-tc-row" not in html and "tc-steps" not in html
    opened = scr(steps[0])
    assert opened.count("data-tc-row=") == 3 and 'aria-expanded="true"' in opened and "Brief:" not in opened
    first = scr(steps[1])
    assert "On emma&#39;s laptop." in first or "On emma's laptop." in first
    assert "Brief: Build Keyboard row. You are the only one on it." in first
    assert ">Edit brief</button>" in first and ">Reassign</button>" in first
    assert first.count("tc-detail") == 1          # only the first row opened


def test_a_row_with_neither_detail_nor_brief_shows_the_acts_note_and_its_open_buttons_are_links():
    bare = act("p1", "pin", "Passed on Emma's pin", note="Sent to the Keyboard row helper.",
               buttons=[{"id": "o", "label": "Open the pins", "kind": "open", "href": "#/pins"}])
    g = group(bare, summary="Passed on 1 pin")
    _, steps, _ = draw(feed(g), steps=[{"click": {"attrs": {"data-tc-line": g["id"]}}}, {"click": {"attrs": {"data-tc-row": "p1"}}}])
    html = scr(steps[1])
    assert "Sent to the Keyboard row helper." in html and '<a class="tc-link" href="#/pins">Open the pins</a>' in html
    assert "Edit brief" not in html and "Reassign" not in html


def test_names_are_in_a_brighter_element_and_everything_is_escaped():
    evil = act("e1", "did", "Handed <b>x</b> to emma & co", ["<b>x</b>", "emma", "absent"])
    g = group(evil, summary="Did <i>1</i> thing")
    html, steps, _ = draw(feed(g), steps=[{"click": {"attrs": {"data-tc-line": g["id"]}}}])
    opened = scr(steps[0])
    assert 'Handed <b class="tc-name">&lt;b&gt;x&lt;/b&gt;</b> to <b class="tc-name">emma</b> &amp; co' in opened
    assert "<b>x" not in html + opened and "<i>" not in html + opened
    _, steps, _ = draw(feed(G), steps=[LINE])
    assert '<b class="tc-name"><span class="tc-nb">emma-claude</span></b>' in scr(steps[0])
    assert 'Handed <b class="tc-name">Keyboard row</b> to' in scr(steps[0])


def test_reassign_puts_the_acts_words_in_the_talk_box_and_focuses_it():
    prep = ("var b = document.getElementById('td-in'); window.__focus = 0; b.focus = function () { window.__focus++; };"
            "b.setSelectionRange = function (a, c) { window.__sel = [a, c]; }; 1")
    _, steps, _ = draw(feed(G), steps=[LINE, row(0), {"eval": prep},
                                       {"click": {"attrs": {"data-tc-reassign": "handed:kb"}, "tag": "BUTTON"}},
                                       {"eval": "[document.getElementById('td-in').value, window.__focus, window.__sel]"}])
    assert steps[4]["value"] == ["Give Keyboard row to ", 1, [21, 21]]


def test_edit_brief_opens_the_box_inside_the_row_and_save_posts_the_act_id_the_button_and_the_text():
    _, steps, _ = draw(feed(G), steps=[LINE, row(0), {"click": {"attrs": {"data-tc-open": "handed:kb"}, "tag": "BUTTON"}},
                                       {"input": {"attrs": {"data-tc-edit": "handed:kb"}, "value": "A better brief."}},
                                       {"click": {"attrs": {"data-tc-reply": "brief", "data-tc-msg": "handed:kb"}, "tag": "BUTTON"}},
                                       {"eval": "window.__calls"}])
    box = scr(steps[2])
    assert "<textarea" in box and ">Save the brief</button>" in box and "Edit brief" not in box
    assert "Brief: Build Keyboard row" not in box            # the box takes the brief's place in the row
    assert steps[5]["value"] == [["handed:kb", "brief", "A better brief."]]
    assert "<textarea" not in scr(steps[4])


def test_agent_text_has_no_bubble_and_no_mark_and_a_persons_own_message_has_the_bubble():
    html, _, _ = draw(feed(msg("a", "Plain words."), msg("b", "Mine", "me"), msg("c", "Theirs", "person", by="emma")))
    agent = html.split('<div class="tc-row tc-me">')[0]
    assert '<div class="tc-say">Plain words.</div>' in agent and "tc-b" not in agent and "tc-mark" not in html
    assert '<div class="tc-row tc-me"><div class="tc-col"><div class="tc-b">Mine</div>' in html
    assert '<span class="tc-by">emma</span><div class="tc-b">Theirs</div>' in html


def test_the_sentences_of_one_answer_are_one_paragraph_with_one_fold_of_the_lines_without_duplicates():
    other = msg("t2:s0", "A second answer.")
    html, _, _ = draw(feed(S0, S1, other))
    assert html.count('class="tc-say"') == 2
    assert 'Keyboard row answers 3 of the 5 lines. It is with <span class="tc-nb">emma-claude</span> now.</div>' in html
    assert html.count("<details") == 1 and html.count("Part Keyboard row is in the plan.") == 1 and "Version 2 is current." in html


def test_a_line_that_goes_to_the_other_conversation_is_one_quiet_button_that_switches_to_it():
    go_line = msg("t3:routed", "Answered in You: only you see this", goto="you", answered=True)
    html, _, _ = draw(feed(go_line))
    assert '<button type="button" class="tc-goto" data-td="tabnow" data-tab="you">Answered in You: only you see this</button>' in html


def test_open_lines_and_rows_stay_open_when_a_new_feed_is_drawn():
    redraw = "var f = window.__feed; f.team.messages.push(%s); App.talkChat(document.getElementById('scr'), 'team', f, window.__reply); 1" % json.dumps(msg("t9:s0", "Newer."))
    _, steps, _ = draw(feed(G, S0), steps=[LINE, row(1), {"eval": redraw}])
    html = scr(steps[2])
    assert html.count("data-tc-row=") == 3 and "On matthew&#39;s laptop." in html or "On matthew's laptop." in html
    assert "Newer." in html and html.count("tc-detail") == 1
    again = "App.talkChat(document.getElementById('scr'), 'you', {you: {messages: []}, team: window.__feed.team}, window.__reply); App.talkChat(document.getElementById('scr'), 'team', window.__feed, window.__reply); 1"
    _, steps, _ = draw(feed(G, S0), steps=[LINE, {"eval": again}])
    assert scr(steps[1]).count("data-tc-row=") == 3     # and across a switch of conversation and back


# ---- which tab the dock opens on ----
FIRST = "window.__store['td-day'] = '2000-01-01';"        # an earlier day was the last open
TOMORROW = "var RealDate = Date; window.Date = function () { return new RealDate(2999, 0, 2, 9, 0, 0); }; Date.parse = RealDate.parse; Date.now = RealDate.now;"
TAB = {"eval": "App.talkDock.state().tab"}
STORE = {"eval": "[window.__store['td-tab-product'] || null, window.__store['td-tab-event'] || null, window.__store['td-day'] || null]"}


def dock(tmp_path, f=None, steps=(), held="", hash="#/product"):
    return go(tmp_path, f or dock_feed(), steps=[*steps], held=held, hash=hash, screens=(SCREEN, "screen-event.js"))


def test_the_dock_opens_on_team_when_it_is_not_the_first_open_of_the_day_and_nothing_is_unread(tmp_path):
    out = dock(tmp_path, steps=[TAB])
    assert out["steps"][-1]["value"] == "team"


def test_the_dock_opens_on_you_on_the_first_open_of_the_day_and_remembers_the_day(tmp_path):
    out = dock(tmp_path, steps=[TAB, STORE], held=FIRST)
    assert out["steps"][0]["value"] == "you"
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", out["steps"][1]["value"][2]) and out["steps"][1]["value"][2] != "2000-01-01"
    out = dock(tmp_path, steps=[TAB], held=TOMORROW)          # DAY (today) is stored; a clock one day on is a first open again
    assert out["steps"][0]["value"] == "you"


def test_only_the_first_screen_of_the_day_opens_on_you(tmp_path):
    out = dock(tmp_path, steps=[TAB, {"hash": "#/event"}, TAB], held=FIRST)
    assert [s["value"] for s in out["steps"] if "value" in s and s["value"] in ("you", "team")] == ["you", "team"]


def test_the_dock_opens_on_you_when_you_has_unread_lines_as_it_first_draws(tmp_path):
    out = dock(tmp_path, dock_feed(you_unread=2), steps=[TAB])
    assert out["steps"][-1]["value"] == "you"
    assert dock(tmp_path, dock_feed(team_unread=2), steps=[TAB])["steps"][-1]["value"] == "team"


def test_a_tab_picked_by_hand_is_remembered_for_that_screen_only(tmp_path):
    out = dock(tmp_path, steps=[click("tab", tab="you"), STORE, {"hash": "#/event"}, TAB, {"hash": "#/product"}, TAB])
    s = out["steps"]
    assert s[1]["value"][:2] == ["you", None]
    assert s[3]["value"] == "team" and s[5]["value"] == "you"      # Team on the other screen, You again on this one


def test_a_remembered_tab_replaces_only_the_team_default_and_the_you_rules_still_win(tmp_path):
    assert dock(tmp_path, dock_feed(you_unread=3), steps=[TAB], held=TEAM)["steps"][-1]["value"] == "you"
    assert dock(tmp_path, steps=[TAB], held=FIRST + TEAM)["steps"][-1]["value"] == "you"
    assert dock(tmp_path, steps=[TAB], held=TEAM)["steps"][-1]["value"] == "team"
    assert dock(tmp_path, steps=[TAB], held="window.__store['td-tab-product'] = 'you';")["steps"][-1]["value"] == "you"


def test_the_wide_screen_keeps_its_own_choice_under_its_own_name(tmp_path):
    out = dock(tmp_path, steps=[click("tab", tab="you"), {"eval": "window.__store['td-tab-talk'] || null"}], hash="#/talk")
    assert out["steps"][-1]["value"] == "you"


def test_the_stand_in_text_list_and_the_chat_both_start_on_the_same_tab(tmp_path):
    out = dock(tmp_path, dock_feed(you_unread=1, you=[dock_msg(3, "Demo step 3 is yours.")]))
    assert "Demo step 3 is yours." in out["els"]["td-body"]


def test_with_the_switch_off_the_talk_address_is_unknown_and_nothing_of_the_wide_chat_is_drawn(tmp_path):
    out = go(tmp_path, dock_feed(), on=False, hash="#/talk", steps=[{"eval": "location.hash"}, {"eval": "document.body.classList.contains('td-wide')"}])
    assert "td-head" not in out["els"] and "td-body" not in out["els"]
    assert out["steps"][-1]["value"] is False
    assert not any(p.startswith("/api/talk") for p in out["fetched"])


def test_a_line_that_goes_to_the_other_conversation_switches_for_now_and_is_not_remembered(tmp_path):
    go_line = msg("t3:routed", "Answered in You: only you see this", goto="you", answered=True)
    f = dock_feed(team=[go_line])
    out = dock(tmp_path, f, steps=[{"click": {"attrs": {"data-td": "tabnow", "data-tab": "you"}, "tag": "BUTTON"}}, TAB, STORE])
    s = out["steps"]
    assert s[1]["value"] == "you" and s[2]["value"][:2] == [None, None]
