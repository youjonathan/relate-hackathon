"""Research in Talk, on the screen (docs/talk.md, "Research in Talk"): the Research screen's two window events fill the box with
a quote and report chips, a sent message carries them, the bubble shows the quote above the words, a report that came back is a
card that opens its place on the shelf, and another person's name is in their own colour. Run in node through
tests/js/app_harness.cjs, on feeds written to the contract of `GET /api/talk/chat`."""
import re

import json

from test_pageserver import run_app
from test_screen_talk_dock import click, feed, go, msg, posts, type_
from test_talk_chat_screen import draw, feed as chat_feed, msg as chat_msg, scr

# the window's listeners are kept, so a test can send the events the Research screen sends
CATCH = ("window.__ev = {}; (function (add) { window.addEventListener = function (t, f) { window.__ev[t] = f; return add && add.apply(this, arguments); }; })(window.addEventListener);")
QUOTE = {"report": "report-1", "section": "section-1", "start": 4, "end": 30, "text": "the clipboard is a solved problem"}
SHELF = {"shelf": {"reports": [{"id": "report-1", "title": "Clipboard", "at": "2026-12-10T11:18:00Z"},
                               {"id": "report-2", "title": "Pins", "at": "2026-12-10T11:40:00Z"}], "people": []}}


ON = {"/api/switches": {"talk": True, "research": True}}   # the box only mentions research with its switch on


def out_colour(out):   # what App.personColour says of the name, the number the server works out too
    got = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {}}, "steps": [{"eval": "App.personColour('Emma')"}]}, "people.js", "talk-chat.js")
    return got["steps"][0]["value"]


def send(name, detail):
    return {"eval": "window.__ev[%r]({ detail: %s }); 1" % (name, __import__("json").dumps(detail))}


def foot(out):
    return out["els"]["td-foot"]


def test_a_quote_event_puts_the_passage_in_the_box_and_sending_carries_it_then_clears_it(tmp_path):
    out = go(tmp_path, feed(), held=CATCH, steps=[send("relate:talk-quote", QUOTE), type_("this feels overhyped"), click("ask"), {"eval": "App.talkDock.state().quote"}])
    shown = foot(out["steps"][0])
    assert re.search(r'<div class="td-quote"><span class="td-q-t">the clipboard is a solved problem</span><button type="button" class="td-x" data-td="unquote"', shown)
    assert shown.index("td-quote") < shown.index("<textarea")   # the passage sits above the words
    asked = [b for p, b in posts(out) if p == "/api/talk"]
    assert asked == [{"asked": "this feels overhyped", "everyone": True, "quote": QUOTE}]
    assert out["steps"][-1]["value"] is None and "td-quote" not in foot(out)


def test_the_quote_can_be_taken_back_out_of_the_box(tmp_path):
    out = go(tmp_path, feed(), held=CATCH, steps=[send("relate:talk-quote", QUOTE), click("unquote"), type_("hello"), click("ask")])
    assert "td-quote" not in foot(out)
    assert [b for p, b in posts(out) if p == "/api/talk"] == [{"asked": "hello", "everyone": True}]


def test_a_quote_with_no_words_or_no_place_is_not_taken(tmp_path):
    out = go(tmp_path, feed(), held=CATCH, steps=[send("relate:talk-quote", {"report": "report-1", "text": "  "}), send("relate:talk-quote", {"text": "x"})])
    assert "td-quote" not in foot(out)


def test_a_pick_event_shows_one_chip_for_each_report_and_changes_the_placeholder(tmp_path):
    out = go(tmp_path, feed(), held=CATCH, extra={"/api/research": SHELF}, steps=[send("relate:talk-pick", {"reports": ["report-1", "report-2"]})])
    shown = foot(out)
    assert 'placeholder="Reply, or pick more reports…"' in shown
    chips = re.findall(r'<span class="td-chip">(.*?)<button', shown)
    assert len(chips) == 2 and re.fullmatch(r"Clipboard, \d\d:\d\d", chips[0]) and re.fullmatch(r"Pins, \d\d:\d\d", chips[1])
    assert "/api/research" in out["fetched"]
    plain = go(tmp_path, feed(), extra=ON)
    assert 'placeholder="Ask, ask for research, or answer a question…"' in foot(plain) and "td-chip" not in foot(plain)


def test_a_pick_event_that_carries_the_titles_names_the_chips_before_the_shelf_is_read(tmp_path):
    named = {"report-1": {"title": "Clipboard", "at": "2026-12-10T11:18:00Z"}, "report-2": {"title": "Switching keyboards: what it really costs", "at": "2026-12-10T11:52:00Z"}}
    out = go(tmp_path, feed(), held=CATCH, steps=[send("relate:talk-pick", {"reports": ["report-1", "report-2"], "named": named})])   # no /api/research: the words come with the event
    chips = re.findall(r'<span class="td-chip">(.*?)<button', foot(out))
    assert len(chips) == 2 and re.fullmatch(r"Clipboard, \d\d:\d\d", chips[0]) and re.fullmatch(r"Switching keyboards: what it really costs, \d\d:\d\d", chips[1])


def test_sending_with_chips_names_the_reports_and_a_chip_can_be_left_out(tmp_path):
    steps = [send("relate:talk-pick", {"reports": ["report-1", "report-2"]}), click("unpick", id="report-2"), type_("compare these"), click("ask")]
    out = go(tmp_path, feed(), held=CATCH, extra={"/api/research": SHELF}, steps=steps)
    assert [b for p, b in posts(out) if p == "/api/talk"] == [{"asked": "compare these", "everyone": True, "picked": ["report-1"]}]
    assert "td-chip" not in foot(out)   # sent: the chips go


def test_a_pick_when_the_shelf_cannot_be_read_still_shows_a_chip_with_the_reports_id(tmp_path):
    out = go(tmp_path, feed(), held=CATCH, steps=[send("relate:talk-pick", {"reports": ["report-1"]})])
    assert '<span class="td-chip">report-1<button' in foot(out)


def test_the_dock_opens_for_an_event_when_the_person_had_hidden_it(tmp_path):
    out = go(tmp_path, feed(), held=CATCH, stored=True, steps=[send("relate:talk-quote", QUOTE), {"eval": "window.__store['td-open']"}])
    assert out["steps"][-1]["value"] == "1" and "td-quote" in foot(out)


# ---- the chat's turns ----
def test_a_message_that_quotes_a_passage_shows_it_above_the_words_in_the_bubble():
    asked = chat_msg("t1:asked", "this feels overhyped", "me", by="jonathan", quote={"text": "the clipboard is a solved problem", "by": "jonathan"})
    html, _, _ = draw(chat_feed(asked))
    bubble = re.search(r'<div class="tc-b"><div class="tc-q">(.*?)</div>(.*?)</div>', html)
    assert bubble and bubble.group(1) == "the clipboard is a solved problem" and bubble.group(2) == "this feels overhyped"
    plain, _, _ = draw(chat_feed(chat_msg("t2:asked", "hello", "me", by="jonathan")))
    assert "tc-q" not in plain


def test_a_report_that_came_back_is_a_card_with_its_title_its_time_and_open_to_the_shelf():
    back = chat_msg("research:report-2:back", "They're back. I wrote it up as its own report, under the first one on the shelf.",
                    card={"title": "Clipboard, the keyboard question", "meta": "follow-up · 11:52", "open": "Open", "href": "#/research/report-2"})
    html, _, _ = draw(chat_feed(back))
    assert "They&#39;re back." in html or "They're back." in html
    card = re.search(r'<a class="tc-card" href="#/research/report-2">(.*?)</a>', html, re.S)
    assert card, html
    words = re.sub(r"<[^>]+>", "", card.group(1))
    assert words == "Clipboard, the keyboard questionfollow-up · 11:52Open"   # title, then its kind and time, then Open
    assert 'class="tc-card" href="javascript' not in html


def test_a_card_with_an_unsafe_address_has_none():
    bad = chat_msg("research:r:back", "Here's the report.", card={"title": "T", "meta": "report · 11:00", "open": "Open", "href": "javascript:alert(1)"})
    html, _, _ = draw(chat_feed(bad))
    assert 'href="javascript' not in html and 'href=""' in html


def test_another_persons_name_over_their_bubble_is_in_their_own_colour():
    other = chat_msg("t3:asked", "what about pins?", "person", by="Emma")
    first = ("App.talkChat(document.getElementById('scr'), 'team', %s, function () {}); 1" % json.dumps(chat_feed(other)))
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {}}, "steps": [{"eval": first}]}, "people.js", "talk-chat.js")
    colour = re.search(r'<span class="tc-by" style="color:var\(--person-([0-7])\)">Emma</span>', out["steps"][0]["els"]["scr"])
    assert colour and int(colour.group(1)) == out_colour(out)


# ---- the review fixes: Stop (R5), the shelf's mirror of the chips (R9) ----
DISPATCH = ("window.CustomEvent = function (t, i) { this.type = t; this.detail = i && i.detail; };"
            " window.__sent = []; window.dispatchEvent = function (e) { window.__sent.push({ type: e.type, reports: e.detail && e.detail.reports }); return true; };")


def sent_events(out):
    return out["steps"][-1]["value"]


def test_every_change_of_the_chips_is_sent_to_the_shelf_and_an_unchanged_list_is_not(tmp_path):
    steps = [send("relate:talk-pick", {"reports": ["report-1", "report-2"]}), send("relate:talk-pick", {"reports": ["report-1", "report-2"]}),
             click("unpick", id="report-2"), send("relate:talk-pick", {"reports": []}), {"eval": "window.__sent"}]
    out = go(tmp_path, feed(), held=CATCH + DISPATCH, extra={"/api/research": SHELF}, steps=steps)
    assert sent_events(out) == [{"type": "relate:shelf-pick", "reports": ["report-1", "report-2"]},
                                {"type": "relate:shelf-pick", "reports": ["report-1"]},
                                {"type": "relate:shelf-pick", "reports": []}]
    assert "td-chip" not in foot(out)


def test_an_empty_pick_clears_the_chips_and_does_not_open_the_dock(tmp_path):
    steps = [send("relate:talk-pick", {"reports": ["report-1"]}), send("relate:talk-pick", {"reports": []})]
    out = go(tmp_path, feed(), held=CATCH + DISPATCH, extra={"/api/research": SHELF, **ON}, stored=True, steps=steps)
    assert "td-chip" not in foot(out) and 'placeholder="Ask, ask for research, or answer a question…"' in foot(out)
    only_empty = go(tmp_path, feed(), held=CATCH + DISPATCH, stored=True, steps=[send("relate:talk-pick", {"reports": []}), {"eval": "[window.__store['td-open'], window.__sent]"}])
    assert only_empty["steps"][-1]["value"] == ["0", []]   # nothing was picked, so nothing opens and nothing is sent


def test_sending_the_message_clears_the_chips_and_tells_the_shelf(tmp_path):
    steps = [send("relate:talk-pick", {"reports": ["report-1", "report-2"]}), type_("compare these"), click("ask"), {"eval": "window.__sent"}]
    out = go(tmp_path, feed(), held=CATCH + DISPATCH, extra={"/api/research": SHELF}, steps=steps)
    assert sent_events(out)[-1] == {"type": "relate:shelf-pick", "reports": []}


def running_group():
    stop = {"kind": "researched", "line": "the event's rules and judges: 2 of 4 checked", "names": [], "detail": "Stops by itself at 20 min or $5.",
            "brief": "", "reassign": "", "stop": True}
    a = chat_msg("research:run-1:row0", "", act=stop)
    return chat_msg("acts:research:run-1:row0", "", kind="acts", summary="Sent 1 researcher on images", acts=[a])


def test_a_running_researcher_row_says_when_it_stops_and_has_a_stop_link_that_asks_the_crew_to_stop():
    g = running_group()
    steps = [{"click": {"attrs": {"data-tc-line": g["id"]}, "tag": "BUTTON"}}, {"click": {"attrs": {"data-tc-row": "research:run-1:row0"}, "tag": "BUTTON"}},
             {"click": {"attrs": {"data-tc-stop": "research:run-1:row0"}, "tag": "BUTTON"}}]
    first = ("App.talkChat(document.getElementById('scr'), 'team', %s, function () {}); 1" % json.dumps(chat_feed(g)))
    out = run_app({"defaults": False, "hash": "", "answers": {"/api/switches": {}, "/api/research/crew/stop": {"stopped": True}, "/api/talk/chat": chat_feed(g)},
                   "steps": [{"eval": first}] + steps}, "talk-chat.js")
    opened = out["steps"][2]["els"]["scr"]
    assert "Stops by itself at 20 min or $5." in opened and '<a class="tc-link" href="#" data-tc-stop="research:run-1:row0">Stop</a>' in opened
    assert [(p["path"], json.loads(p["body"])) for p in out["posted"]] == [("/api/research/crew/stop", {})]
    done = chat_msg("research:run-1:row0", "", act={"kind": "researched", "line": "x: finished", "names": [], "detail": "", "brief": "", "reassign": ""})
    _, later, _ = draw(chat_feed(chat_msg("acts:r", "", kind="acts", summary="Sent 1 researcher", acts=[done])),
                       steps=[{"click": {"attrs": {"data-tc-line": "acts:r"}, "tag": "BUTTON"}}, {"click": {"attrs": {"data-tc-row": "research:run-1:row0"}, "tag": "BUTTON"}}])
    assert "x: finished" in scr(later[1]) and "data-tc-stop" not in scr(later[1])
