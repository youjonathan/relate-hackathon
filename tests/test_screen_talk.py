"""The Talk screen (src/gatekeeper/app/screen-talk.js, the switch `talk`), run in node through tests/js/app_harness.cjs on
made-up answers in the shape of `GET /api/talk` and `GET /api/talk/<id>` (the server's routes are tested elsewhere)."""
import json
import re

from test_pageserver import run_app
from test_screen_new import APP
from test_screen_product import SCREEN, answers_after, text
from test_screen_suggested import ROUTE as SUG_ROUTE, SUG_URL, run_new, saved

TALK = "screen-talk.js"
V2 = "version-jonathan-2"
AGENT = "agent-matthew-codex1"
TID = "talkturn-jonathan-0123456789abcdef"
TID2 = "talkturn-emma-fedcba9876543210"


def rests(**over):
    r = {"kind": "Agent", "item": AGENT, "line": "matthew-codex-1 has not heard version 2 yet.", "read": "GET /api/changes/" + V2}
    r.update(over)
    return r


def turn(**over):
    t = {"id": TID, "at": "2026-11-28T11:05:12Z", "by": "jonathan", "asked": "Who has not heard the change?", "status": "ready", "reason": "",
         "answered": True, "sentences": [{"text": "matthew-codex-1 has not heard version 2 yet.", "rests": [0]},
                                         {"text": "The change is version 2, made by Jonathan.", "rests": [1, 2]}],
         "rests_on": [rests(), rests(kind="Version", item=V2, line="Version 2 was made by Jonathan at 11:00."),
                      rests(kind="Choice", item="choice-bgs", line="Background saver was dropped: nobody opens a saver.", read="")],
         "drafted": "", "draft": None, "version": V2, "shared": True, "shared_reason": "", "mine": True}
    t.update(over)
    return t


def talk(*turns, source="key", **over):
    a = {"ok": True, "person": "jonathan", "source": source, "can_share": True, "why_not_shared": "", "turns": list(turns),
         "coverage": "%d talk turns read from the graph, 0 kept on this laptop only" % len(turns)}
    a.update(over)
    return a


def go(talk_answer=None, on=True, steps=(), extra=None, files=(), hash="#/talk"):
    answers = dict(answers_after())
    answers["/api/switches"] = {"talk": on}
    if talk_answer is not None:
        answers["/api/talk"] = talk_answer
    answers.update(extra or {})
    return run_app({"defaults": False, "hash": hash, "answers": answers, "steps": list(steps), "person": "jonathan",
                    "meta": {"display-name": "All-Nighter"}}, SCREEN, *files, TALK)


def click(tk, **attrs):
    return {"click": {"attrs": dict({"data-tk": tk}, **{"data-" + k: v for k, v in attrs.items()})}}


def type_(value):
    return {"input": {"attrs": {"data-tk-f": "ask"}, "value": value}}


def posts(out):
    return [(p["path"], json.loads(p["body"])) for p in out["posted"]]


# ---- the switch off ----
def off_spec(switches, hash, files):
    answers = dict(answers_after())
    if switches is not None:
        answers["/api/switches"] = switches
    answers["/api/talk"] = talk(turn())
    return {"defaults": False, "hash": hash, "answers": answers, "person": "jonathan", "meta": {"display-name": "All-Nighter"}}


def test_the_switch_off_leaves_the_side_bar_and_the_screens_exactly_as_they_are_and_never_asks():
    for switches in ({}, {"talk": False}):
        for hash, screens in (("#/product", [SCREEN]), ("#/event", ["screen-event.js"]), ("#/notes", ["screen-notes.js"])):
            plain = run_app(off_spec(switches, hash, screens), *screens)
            with_talk = run_app(off_spec(switches, hash, screens), *screens, TALK)
            for k in ("sb", "tb", "screen"):
                assert with_talk[k] == plain[k], (switches, hash, k)
            assert 'data-go="#/talk"' not in with_talk["sb"]
            assert not any(p.startswith("/api/talk") for p in with_talk["fetched"])


def test_the_address_is_an_unknown_one_while_the_switch_is_off():
    for switches in ({}, {"talk": False}):
        unknown = run_app(off_spec(switches, "#/nothing-here", [SCREEN]), SCREEN, TALK)
        talk_ = run_app(off_spec(switches, "#/talk", [SCREEN]), SCREEN, TALK)
        assert talk_["screen"] == unknown["screen"] and talk_["sb"] == unknown["sb"] and talk_["tb"] == unknown["tb"]
        assert "Talk to" not in talk_["screen"]
        assert not any(p.startswith("/api/talk") for p in talk_["fetched"])


# ---- the switch on ----
def test_talk_is_the_first_row_of_the_side_bar_and_lit_on_its_screen():
    out = go(talk(turn()))
    rows = re.findall(r'class="ni(?: act)?" data-go="(#/\w+)"', out["sb"])
    assert rows[0] == "#/talk" and rows[1] == "#/event"
    assert 'class="ni act" data-go="#/talk"' in out["sb"]
    assert "/api/talk" in out["fetched"]
    assert 'data-go="#/talk"' not in go(talk(turn()), on=False, hash="#/product")["sb"]


def test_the_heading_uses_the_display_name_and_the_quiet_line_says_what_it_is():
    t = text(go(talk(turn()))["screen"])
    assert t.startswith("Talk to All-Nighter")
    assert "Ask about the plan, or ask for a change. It answers only from what is in the plan, and a drafted change waits for someone to confirm it." in t
    assert "Nobody has asked anything yet." in text(go(talk())["screen"])


def test_the_conversation_is_oldest_first_with_who_asked_and_when():
    first = turn(id="talkturn-matthew-1", by="matthew", mine=False, at="2026-11-28T10:00:00Z", asked="What is the plan?")
    second = turn()
    s = go(talk(first, second))["screen"]
    assert s.index("What is the plan?") < s.index("Who has not heard the change?")
    t = text(s)
    assert "Matthew asked at 10:00" in t and "You asked at 11:05" in t


def test_each_sentence_has_numbered_marks_for_the_lines_it_rests_on():
    s = go(talk(turn()))["screen"]
    assert s.count('data-tk="sentence"') == 2 and s.count('data-tk="mark"') == 3
    first = s[s.index('data-i="0">matthew-codex-1'):s.index('data-i="1">The change')]
    assert re.findall(r'data-tk="mark"[^>]*>(\d+)<', first) == ["1"]
    assert re.findall(r'data-tk="mark"[^>]*>(\d+)<', s[s.index('data-i="1">The change'):]) == ["2", "3"]


def test_the_right_column_starts_with_what_it_answers_from_and_that_it_never_makes_a_change():
    side = go(talk(turn()))["screen"].split('<aside class="tk-side">')[1]
    t = text(side)
    assert t.startswith("What it answers from")
    for w in ("Who has heard the latest change", "What each AI helper is working on", "What answers each scoring line",
              "What was dropped, and why", "The team’s earlier questions"):
        assert w in t
    assert "It never makes a change: it drafts one, and a person confirms it in New change." in t


def test_pressing_a_sentence_shows_each_cited_line_word_for_word_with_its_link():
    out = go(talk(turn()), steps=[click("sentence", turn=TID, i="1")])
    side = out["screen"].split('<aside class="tk-side">')[1]
    t = text(side)
    assert t.startswith("What this rests on")
    assert "Version 2 was made by Jonathan at 11:00." in t and "Background saver was dropped: nobody opens a saver." in t
    assert "matthew-codex-1 has not heard" not in t
    assert 'data-go="#/change/' + V2 + '"' in side and "Open the change" in t
    assert 'data-go="#/product/choice-bgs"' in side
    # pressing it again goes back to the default
    again = go(talk(turn()), steps=[click("sentence", turn=TID, i="1"), click("sentence", turn=TID, i="1")])
    assert text(again["screen"].split('<aside class="tk-side">')[1]).startswith("What it answers from")


def test_pressing_a_mark_shows_that_one_line_and_where_it_was_read_from():
    side = go(talk(turn()), steps=[click("mark", turn=TID, i="0")])["screen"].split('<aside class="tk-side">')[1]
    assert text(side).count("matthew-codex-1 has not heard version 2 yet.") == 1
    assert "Read from /api/changes/" + V2 in text(side)
    assert 'data-go="#/helpers/' + AGENT + '"' in side and "Open the AI helper" in text(side)
    assert "Version 2 was made" not in text(side)


def test_every_kind_of_cited_line_links_to_its_screen():
    r = [rests(kind="ScoringLine", item="line-1", line="Usefulness: 25 points."), rests(kind="RequiredItem", item="item-1", line="A demo video."),
         rests(kind="TalkTurn", item=TID2, line="Emma asked: what changed?"), rests(kind="Work", item="work-1", line="Jonathan’s task."),
         rests(kind="", item="", line="Said without a source.")]
    t = turn(sentences=[{"text": "All of it.", "rests": [0, 1, 2, 3, 4]}], rests_on=r)
    side = go(talk(t), steps=[click("sentence", turn=TID, i="0")])["screen"].split('<aside class="tk-side">')[1]
    assert side.count('data-go="#/event"') == 2
    assert 'data-go="#/talk/' + TID2 + '"' in side
    assert "Jonathan’s task." in side and "Said without a source." in side
    assert side.count("data-go=") == 3   # the two event lines, the question and none for the rest


def test_a_link_to_a_turn_opens_the_talk_screen_with_that_turn_marked():
    other = turn(id=TID2, by="emma", mine=False, asked="What changed?")
    out = go(talk(other, turn()), hash="#/talk/" + TID2)
    assert out["screen"].count('class="tk-turn hit"') == 1 and 'class="tk-turn hit" id="tk-' + TID2 + '"' in out["screen"]


def test_a_turn_the_plan_cannot_answer_says_so_in_fixed_words():
    t = turn(answered=False, sentences=[], rests_on=[])
    s = go(talk(t))["screen"]
    assert "The plan does not say." in text(s) and 'data-tk="sentence"' not in s


def test_a_drafted_change_on_the_asking_laptop_opens_in_new_change():
    t = turn(drafted="Drop Background saver", draft={"id": "suggestion-20261128-ab12cd34", "status": "ready"})
    s = go(talk(t))["screen"]
    assert "Drop Background saver" in s and "Nothing changes until someone confirms it." in text(s)
    assert 'data-go="#/new/suggested/suggestion-20261128-ab12cd34"' in s and "Open in New change" in text(s)


def test_a_drafted_change_on_another_laptop_is_only_told_about():
    t = turn(id=TID2, by="emma", mine=False, drafted="Drop Background saver", draft=None)
    s = go(talk(t))["screen"]
    assert "Emma was given a drafted change: “Drop Background saver”" in text(s)
    assert "Open in New change" not in s and "#/new/suggested" not in s


def test_a_turn_being_written_shows_reading_the_plan_and_is_asked_again_every_1_5_seconds():
    writing = turn(status="writing", answered=False, sentences=[], rests_on=[])
    ready = turn()
    url = "/api/talk/" + TID
    out = go(talk(writing), extra={url: [writing, writing, ready], "/api/talk": [talk(writing), talk(ready)]},
             steps=[{"fire": 1500}, {"fire": 1500}, {"fire": 1500}])
    assert "Reading the plan…" in text(out["steps"][0]["screen"])
    assert out["fetched"].count(url) == 3
    assert "Reading the plan…" in text(out["steps"][1]["screen"])
    last = out["steps"][2]["screen"]
    assert "Reading the plan…" not in text(last) and "matthew-codex-1 has not heard version 2 yet." in last


def test_a_turn_that_was_never_written_is_not_asked_about_again_once_failed():
    writing = turn(status="writing", answered=False, sentences=[], rests_on=[])
    failed = turn(status="failed", reason="The language model did not answer.", answered=False, sentences=[], rests_on=[])
    url = "/api/talk/" + TID
    out = go(talk(writing), extra={url: [failed], "/api/talk": [talk(writing), talk(failed)]}, steps=[{"fire": 1500}, {"fire": 1500}])
    assert "The language model did not answer." in text(out["steps"][0]["screen"])
    assert out["fetched"].count(url) == 1


def test_a_turn_kept_on_this_laptop_only_says_so_with_its_reason():
    t = turn(shared=False, shared_reason="All-Nighter is not running")
    s = text(go(talk(t))["screen"])
    assert "Kept on this laptop only: All-Nighter is not running" in s
    assert "Kept on this laptop only" not in text(go(talk(turn()))["screen"])


def test_the_box_has_its_words_and_the_line_says_where_what_you_ask_goes():
    s = go(talk(turn()))["screen"]
    assert 'placeholder="Ask about the plan, or ask for a change"' in s and 'maxlength="20000"' in s
    assert "What you ask and the plan’s lines, names included, go to Anthropic’s Claude through this laptop’s Claude Code or the key this page was started with." in text(s)


def test_ask_posts_the_trimmed_words_to_api_talk_and_reads_the_conversation_again():
    new = turn(id=TID2, asked="Drop Background saver", status="writing", answered=False, sentences=[], rests_on=[])
    # one answer serves the GET and the POST (the harness keeps one list for a path): a 202 whose body is also the conversation
    both = {"$status": 202, "$body": dict(talk(turn()), id=TID2)}
    after = talk(turn(), new)
    out = go(None, extra={"/api/talk": [both, after]}, steps=[type_("  Drop Background saver "), click("ask")])
    assert posts(out) == [("/api/talk", {"asked": "Drop Background saver"})]
    assert out["fetched"].count("/api/talk") >= 2
    assert 'data-tk-f="ask" placeholder="Ask about the plan, or ask for a change"></textarea>' in out["screen"]   # the box is empty again


def test_an_empty_box_posts_nothing():
    out = go(talk(turn()), steps=[click("ask"), type_("   "), click("ask")])
    assert out["posted"] == []
    assert 'class="btn sm off" data-tk="ask"' in out["screen"]


POST_STUB = """
window.postCalls = [];
App.post = function (path, body) { window.postCalls.push([path, body]); return Promise.resolve(window.postAnswer); };
"""


def refused(tmp_path, status, body):
    stub = tmp_path / "screen-post-stub.js"
    stub.write_text(POST_STUB + "window.postAnswer = " + json.dumps({"status": status, "body": body}) + ";", encoding="utf-8")
    out = go(talk(turn()), steps=[type_("hello"), click("ask"), {"eval": "window.postCalls"}], files=[stub])
    assert out["values"][-1] == [["/api/talk", {"asked": "hello"}]]
    return text(out["steps"][-1]["screen"])


def test_a_refusal_is_shown_in_plain_words(tmp_path):
    assert "The question is empty." in refused(tmp_path, 422, {"ok": False, "reason": "The question is empty."})
    assert "That cannot be asked. It must have words, and be at most 20000 characters." in refused(tmp_path, 422, {})
    assert "Talk needs Claude Code on this laptop. Open Terminal, run claude once and sign in, then ask again." in refused(tmp_path, 503, {})
    assert "no assistant is connected: this page server has no ANTHROPIC_API_KEY" in refused(
        tmp_path, 503, {"reason": "no assistant is connected: this page server has no ANTHROPIC_API_KEY"})
    assert "Three questions are being answered already." in refused(tmp_path, 429, {})
    assert "The server answered 500." in refused(tmp_path, 500, {})


def test_a_page_server_answering_source_claude_shows_talk_connected():
    s = go(talk(turn(), source="claude"))["screen"]
    assert 'data-tk="ask"' in s and "<textarea" in s and "Talk needs Claude Code on this laptop." not in text(s)
    assert "through this laptop’s Claude Code" in text(s)


def test_no_key_shows_the_not_connected_panel_and_no_box():
    s = go(talk(turn(), source="none"))["screen"]
    assert "Talk needs Claude Code on this laptop. Open Terminal, run claude once and sign in. You can still read the chat." in text(s) and "ANTHROPIC_API_KEY" not in s
    assert "<textarea" not in s and 'data-tk="ask"' not in s
    assert "Who has not heard the change?" in s   # the team's questions can still be read


def test_every_text_from_the_server_is_escaped():
    bad = turn(asked="<img src=x onerror=alert(1)>", sentences=[{"text": "<b>x</b>", "rests": [0]}], rests_on=[rests(line="<script>1</script>")],
               drafted="<i>y</i>", draft=None, by="<u>z</u>", mine=False)
    out = go(talk(bad), steps=[click("sentence", turn=TID, i="0")])
    s = out["steps"][0]["screen"]
    assert "<img" not in s and "<script>1" not in s and "<b>x" not in s and "<i>y" not in s and "&lt;img src=x" in s


def test_no_word_signed_is_on_the_screen():
    t = turn(drafted="Drop Background saver", draft={"id": "suggestion-1", "status": "ready"}, shared=False, shared_reason="All-Nighter is not running")
    for source in ("key", "none"):
        out = go(talk(t, source=source), steps=[click("sentence", turn=TID, i="0")])
        for s in (out["screen"], out["steps"][0]["screen"], out["sb"], out["tb"]):
            words = text(s).replace("run claude once and sign in", "")   # the not-connected line asks for a sign-in to Claude Code, not a signed change
            assert not re.search(r"\bsign(?:s|ed|ing)?\b|\bsignature\b|\bunsigned\b", words, re.I), text(s)


# ---- New change, for a suggestion Talk drafted ----
def test_new_change_for_a_talk_suggestion_says_it_was_written_from_talk_and_goes_back_to_talk():
    from test_screen_suggested import new_spec
    from test_pageserver import run_app
    spec = new_spec(saved("ready", kind="talk", turn=TID))
    spec["answers"]["/api/switches"] = {"talk": True}
    right = run_app(spec, "screen-new.js")["screen"].split('<div class="np-r nw-r">')[1]
    assert "Written from what you asked in Talk. It can be wrong: check each line." in right
    assert 'data-go="#/talk"' in right and "Back to Talk" in right
    assert "Edit what I pasted" not in right and "Written from what you pasted" not in right


def test_a_suggestion_not_from_talk_has_no_paste_words_in_its_heading():
    right = run_new(saved("ready"))["screen"].split('<div class="np-r nw-r">')[1]
    assert "It can be wrong: check each line." in right and "Written from what you pasted" not in right
    assert "Edit what I pasted" not in right and "Back to Talk" not in right and "Written from what you asked" not in right


# ---- a team with no plan yet: the box drafts the first plan ----
FIRST = "suggestion-20261206-ab12cd34"
QUIET_FIRST = ("Tell it what you are building, in your own words or by pasting your team’s chat, and it drafts your first plan. "
               "A person confirms it in New change.")
HINT_FIRST = "Say what you’re building, or paste a chat"


def test_with_a_plan_or_an_older_server_the_words_are_the_ordinary_ones():
    for has_plan in ({}, {"has_plan": True}):
        s = go(talk(turn(), **has_plan))["screen"]
        assert 'placeholder="Ask about the plan, or ask for a change"' in s and QUIET_FIRST not in text(s) and HINT_FIRST not in s
        assert "It answers only from what is in the plan" in text(s)


def test_with_no_plan_the_quiet_line_and_the_placeholder_say_to_tell_it_what_you_are_building():
    s = go(talk(has_plan=False))["screen"]
    assert QUIET_FIRST in text(s) and "It answers only from what is in the plan" not in text(s)
    assert 'placeholder="%s"' % HINT_FIRST in s and 'maxlength="20000"' in s
    assert "Talk to All-Nighter" in text(s) and "Nobody has asked anything yet." in text(s)
    assert 'data-tk="ask"' in s and "go to Anthropic’s Claude through this laptop’s Claude Code or the key this page was started with." in text(s)


def test_the_box_takes_a_pasted_chat_of_twenty_thousand_characters_and_posts_it_trimmed():
    chat = "Jonathan: we are building a clipboard app\n" * 475
    assert len(chat) < 20000
    out = go(talk(has_plan=False), steps=[type_("  " + chat + " "), click("ask")], extra={"/api/talk": {"$status": 202, "$body": {"id": TID2}}})
    assert posts(out) == [("/api/talk", {"asked": chat.strip()})]


def test_the_box_grows_with_its_words_up_to_a_height_and_never_beyond_the_screen():
    css = (APP / "screen-talk.css").read_text(encoding="utf-8")
    rule = re.search(r"\.tk-in\{[^}]*\}", css, re.S).group(0)
    assert "field-sizing:content" in rule and re.search(r"max-height:min\(40vh,\s*320px\)", rule) and "overflow-y:auto" in rule


def test_a_first_plan_drafted_on_this_laptop_opens_in_new_change_as_a_plan_and_a_change_still_as_a_change():
    t = turn(version="", drafted="Clipboard: an app saves your copies", draft={"id": FIRST, "status": "ready", "first": True})
    s = go(talk(t, has_plan=False))["screen"]
    assert "Drafted first plan" in text(s) and "Clipboard: an app saves your copies" in text(s)
    assert "Nothing changes until someone confirms it." in text(s) and "Open in New change" in text(s)
    assert 'data-go="#/new/plan/%s"' % FIRST in s and "#/new/suggested" not in s
    c = turn(drafted="Drop Background saver", draft={"id": "suggestion-1", "status": "ready", "first": False})
    s = go(talk(c))["screen"]
    assert 'data-go="#/new/suggested/suggestion-1"' in s and "#/new/plan" not in s and "Drafted change" in text(s)


def test_a_first_plan_on_another_laptop_is_only_told_about():
    t = turn(id=TID2, by="emma", mine=False, version="", drafted="Clipboard: an app saves your copies", draft=None)
    s = go(talk(t, has_plan=False))["screen"]
    assert "Emma was given a drafted first plan: “Clipboard: an app saves your copies”" in text(s)
    assert "Open in New change" not in s and "#/new/" not in s


def test_no_word_signed_is_on_the_first_plan_words():
    t = turn(version="", drafted="Clipboard", draft={"id": FIRST, "status": "ready", "first": True})
    s = go(talk(t, has_plan=False))["screen"]
    assert not re.search(r"\bsign(?:s|ed|ing)?\b|\bsignature\b|\bunsigned\b", text(s), re.I), text(s)


# ---- handing a part to a laptop ----
OFFER = {"part": "choice-jonathan-backgroundsaver", "laptop": "emma", "line": "Hand “Background saver” to emma's laptop."}
HID = "handout-jonathan-0123456789abcdef"
HAND_PATH = "/api/talk/" + TID + "/handout"
HANDOUTS = [{"part": "choice-jonathan-backgroundsaver", "name": "Background saver", "laptop": "emma", "by": "jonathan", "why": "Asked for in Talk", "at": "2026-11-28T11:06:00Z"},
            {"part": "choice-jonathan-search", "name": "Search", "laptop": "", "by": "", "why": "", "at": "2026-11-28T11:07:00Z"},
            {"part": "choice-jonathan-login", "name": "Login", "laptop": "matthew", "by": "", "why": "open", "at": "2026-11-28T11:08:00Z"}]


def offered(**over):
    return turn(offer=dict(OFFER), handout=None, **over)


def test_an_unused_offer_shows_its_line_and_a_button_on_the_asking_laptop():
    s = go(talk(offered()))["screen"]
    assert "Hand “Background saver” to emma&#39;s laptop." in s
    assert s.count('data-tk="handout"') == 1 and 'data-turn="' + TID + '"' in s and "Hand it over" in text(s)
    assert "Handed over." not in text(s)


def test_a_turn_on_another_laptop_never_shows_a_button():
    s = go(talk(offered(mine=False, by="emma")))["screen"]
    assert 'data-tk="handout"' not in s and "Hand it over" not in text(s)


def test_a_turn_with_no_offer_or_an_older_server_draws_nothing_new():
    s = go(talk(turn()))["screen"]
    assert 'data-tk="handout"' not in s and "Handed over." not in text(s) and "Who has which part" not in text(s)


def test_pressing_the_button_posts_an_empty_body_waits_then_shows_handed_over_with_the_line():
    before = talk(offered())
    after = talk(turn(offer=dict(OFFER), handout={"id": HID, "part": OFFER["part"], "laptop": "emma"}))
    answers = {"/api/talk": [before, after], HAND_PATH: {"ok": True, "handout": HID}}
    out = go(None, extra=answers, steps=[click("handout", turn=TID)])
    assert posts(out) == [(HAND_PATH, {"brief": ""})]
    t = text(out["screen"])
    assert "Handed over." in t and "Hand “Background saver” to emma&#39;s laptop." in out["screen"]
    assert 'data-tk="handout"' not in out["screen"]


BRIEF = "Background saver saves each copy.\nDone when a copy shows an alert."


def brief_in(value):
    return {"input": {"attrs": {"data-tk-f": "brief", "data-turn": TID}, "value": value}}


def test_the_brief_shows_prefilled_in_an_editable_area_under_the_offer_before_the_button():
    s = go(talk(turn(offer={**OFFER, "brief": BRIEF}, handout=None)))["screen"]
    assert "Brief for the helper" in text(s) and 'data-tk-f="brief"' in s and 'maxlength="2000"' in s
    assert "Background saver saves each copy.\nDone when a copy shows an alert.</textarea>" in s
    assert s.index("Brief for the helper") < s.index('data-tk="handout"')
    # a take back has no brief area, and a turn from an older server has an empty one
    back = go(talk(turn(offer={"part": OFFER["part"], "laptop": "", "line": "Take it back.", "brief": ""}, handout=None)))["screen"]
    assert 'data-tk-f="brief"' not in back and "Brief for the helper" not in text(back) and 'data-tk="handout"' in back


def test_the_click_posts_the_edited_brief_and_it_shows_read_only_under_handed_over():
    before = talk(turn(offer={**OFFER, "brief": BRIEF}, handout=None))
    after = talk(turn(offer=dict(OFFER), handout={"id": HID, "part": OFFER["part"], "laptop": "emma", "brief": "My own brief."}))
    answers = {"/api/talk": [before, after], HAND_PATH: {"ok": True, "handout": HID}}
    out = go(None, extra=answers, steps=[brief_in("My own brief."), click("handout", turn=TID)])
    assert posts(out) == [(HAND_PATH, {"brief": "My own brief."})]
    s = out["screen"]
    assert "Handed over." in text(s) and "Brief for the helper" in text(s) and "My own brief." in s
    assert 'data-tk-f="brief"' not in s and 'data-tk="handout"' not in s
    plain = go(None, extra={"/api/talk": [before, after], HAND_PATH: {"ok": True, "handout": HID}}, steps=[click("handout", turn=TID)])
    assert posts(plain) == [(HAND_PATH, {"brief": BRIEF})]   # unedited: the prefilled text is sent


def test_a_take_back_posts_an_empty_body():
    back = {"part": OFFER["part"], "laptop": "", "line": "Take it back.", "brief": ""}
    answers = {"/api/talk": [talk(turn(offer=back, handout=None))], HAND_PATH: {"ok": True, "handout": HID}}
    assert posts(go(None, extra=answers, steps=[click("handout", turn=TID)])) == [(HAND_PATH, {})]


def test_the_brief_is_escaped():
    s = go(talk(turn(offer={**OFFER, "brief": "<img src=x onerror=1>"}, handout=None)))["screen"]
    assert "<img src=x" not in s and "&lt;img src=x" in s


def test_the_button_shows_a_waiting_state_while_the_post_is_out(tmp_path):
    stub = tmp_path / "screen-hand-stub.js"
    stub.write_text("App.post = function () { return new Promise(function () {}); };", encoding="utf-8")
    out = go(talk(offered()), steps=[click("handout", turn=TID), click("handout", turn=TID)], files=[stub])
    s = out["screen"]
    assert "Handing it over…" in text(s) and 'class="btn sm off" data-tk="handout"' in s


def hand_refused(tmp_path, status, body):
    stub = tmp_path / "screen-hand-refused.js"
    stub.write_text("App.post = function () { return Promise.resolve(" + json.dumps({"status": status, "body": body}) + "); };", encoding="utf-8")
    return go(talk(offered()), steps=[click("handout", turn=TID)], files=[stub])["screen"]


def test_a_503_shows_the_reason_and_keeps_the_button_a_409_shows_it_and_removes_it(tmp_path):
    s = hand_refused(tmp_path, 503, {"ok": False, "reason": "All-Nighter is not running."})
    assert "All-Nighter is not running." in text(s) and 'data-tk="handout"' in s and "Handing it over…" not in text(s)
    s = hand_refused(tmp_path, 409, {"ok": False, "reason": "That was already handed over."})
    assert "That was already handed over." in text(s) and 'data-tk="handout"' not in s
    assert "Hand “Background saver” to emma&#39;s laptop." in s


def test_who_has_which_part_lists_each_part_with_its_laptop_taken_back_and_who_asked():
    side = go(talk(turn(), handouts=HANDOUTS))["screen"].split('<aside class="tk-side">')[1]
    t = re.sub(r" ([:)])", r"\1", text(side).replace("( ", "("))   # tags leave a space beside a colon and a bracket
    assert t.index("What it answers from") < t.index("Who has which part") < t.index("It never makes a change")
    assert "Background saver: emma's laptop (Jonathan asked)" in t
    assert "Search: taken back" in t and "Search: taken back (" not in t
    assert "Login: matthew's laptop" in t and "Login: matthew's laptop (" not in t


def test_the_list_is_left_out_when_empty_or_missing():
    for extra in ({}, {"handouts": []}):
        assert "Who has which part" not in text(go(talk(turn(), **extra))["screen"])


def test_the_list_is_replaced_by_what_a_sentence_rests_on_when_one_is_pressed():
    out = go(talk(turn(), handouts=HANDOUTS), steps=[click("sentence", turn=TID, i="0")])
    side = text(out["steps"][0]["screen"].split('<aside class="tk-side">')[1])
    assert "What this rests on" in side and "Who has which part" not in side


def test_every_handout_text_is_escaped_and_no_word_signed_is_in_the_new_words(tmp_path):
    bad = [dict(HANDOUTS[0], name="<b>x</b>", laptop="<i>y</i>", by="<u>z</u>")]
    s = go(talk(offered(), handouts=bad))["screen"]
    assert "<b>x" not in s and "<i>y" not in s and "&lt;b&gt;x" in s
    done = talk(turn(offer=dict(OFFER), handout={"id": HID, "part": OFFER["part"], "laptop": "emma"}), handouts=HANDOUTS)
    for a in (talk(offered(), handouts=HANDOUTS), done, {"/x": hand_refused(tmp_path, 503, {})}.get("/x")):
        scr = go(a)["screen"] if isinstance(a, dict) else a
        assert not re.search(r"\bsign(?:s|ed|ing)?\b|\bsignature\b|\bunsigned\b", text(scr), re.I)


# ---- a message to one named agent ----
MOFFER = {"agent": "agent-emma-claude2", "name": "emma-claude-2", "words": "Stop the saver work and help with Keyboard row."}
MID = "message-jonathan-0123456789abcdef"
MSG_PATH = "/api/talk/" + TID + "/message"


def sent(**over):
    m = {"id": MID, "agent": "agent-emma-claude2", "name": "emma-claude-2", "words": "Stop the saver work and help with Keyboard row.",
         "by": "jonathan", "heard_at": None, "said_back": None}
    m.update(over)
    return m


def msg_type(value):
    return {"input": {"attrs": {"data-tk-f": "msg", "data-turn": TID}, "value": value}}


def test_an_unused_message_offer_shows_its_words_in_an_editable_box_and_a_button():
    s = go(talk(turn(message_offer=dict(MOFFER))))["screen"]
    assert 'data-tk-f="msg"' in s and 'maxlength="500"' in s
    assert ">Stop the saver work and help with Keyboard row.</textarea>" in s
    assert s.count('data-tk="message"') == 1 and "Send to emma-claude-2" in text(s)


def test_a_message_offer_on_another_laptop_or_an_older_server_draws_nothing():
    s = go(talk(turn(message_offer=dict(MOFFER), mine=False, by="emma")))["screen"]
    assert 'data-tk="message"' not in s and 'data-tk-f="msg"' not in s
    s = go(talk(turn()))["screen"]
    assert 'data-tk="message"' not in s and "It has not heard it yet." not in text(s)


def test_pressing_send_posts_the_edited_words_waits_then_shows_the_sent_message():
    before = talk(turn(message_offer=dict(MOFFER)))
    after = talk(turn(message_offer=dict(MOFFER), message=sent(words="Help with Keyboard row.")))
    answers = {"/api/talk": [before, after], MSG_PATH: {"ok": True, "message": MID}}
    out = go(None, extra=answers, steps=[msg_type("  Help with Keyboard row. "), click("message", turn=TID)])
    assert posts(out) == [(MSG_PATH, {"words": "Help with Keyboard row."})]
    t = text(out["screen"])
    assert "Sent to emma-claude-2." in t and "Help with Keyboard row." in t and "It has not heard it yet." in t
    assert 'data-tk="message"' not in out["screen"] and 'data-tk-f="msg"' not in out["screen"]


def test_an_empty_message_box_sends_nothing():
    out = go(talk(turn(message_offer=dict(MOFFER))), steps=[msg_type("   "), click("message", turn=TID)])
    assert out["posted"] == [] and 'class="btn sm off" data-tk="message"' in out["screen"]


def test_the_message_button_shows_a_waiting_state_while_the_post_is_out(tmp_path):
    stub = tmp_path / "screen-msg-stub.js"
    stub.write_text("App.post = function () { return new Promise(function () {}); };", encoding="utf-8")
    out = go(talk(turn(message_offer=dict(MOFFER))), steps=[click("message", turn=TID)], files=[stub])
    assert "Sending…" in text(out["screen"]) and 'class="btn sm off" data-tk="message"' in out["screen"]


def msg_refused(tmp_path, status, body):
    stub = tmp_path / "screen-msg-refused.js"
    stub.write_text("App.post = function () { return Promise.resolve(" + json.dumps({"status": status, "body": body}) + "); };", encoding="utf-8")
    return go(talk(turn(message_offer=dict(MOFFER))), steps=[click("message", turn=TID)], files=[stub])["screen"]


def test_a_409_shows_the_reason_and_removes_the_button_a_422_and_a_503_keep_it(tmp_path):
    s = msg_refused(tmp_path, 409, {"ok": False, "reason": "That was already sent."})
    assert "That was already sent." in text(s) and 'data-tk="message"' not in s and "Sending…" not in text(s)
    for status, why in ((422, "Those words are too long."), (503, "All-Nighter is not running.")):
        s = msg_refused(tmp_path, status, {"ok": False, "reason": why})
        assert why in text(s) and 'data-tk="message"' in s and "Sending…" not in text(s)


def test_a_sent_message_reads_by_who_sent_it_and_where_it_stands():
    s = text(go(talk(turn(message=sent())))["screen"])
    assert "Sent to emma-claude-2." in s and "Stop the saver work and help with Keyboard row." in s
    assert "It has not heard it yet." in s and "It said back" not in s
    s = text(go(talk(turn(message=sent(by="emma"), mine=False, by="emma")))["screen"])
    assert "Emma sent emma-claude-2 a message: “Stop the saver work and help with Keyboard row.”" in s and "Sent to" not in s


def test_a_heard_message_says_when_and_a_say_back_shows_its_line():
    heard = sent(heard_at="2026-11-28T11:07:00Z", said_back={"line": "I stopped the saver work.", "at": "2026-11-28T11:07:30Z"})
    s = text(go(talk(turn(message=heard)))["screen"])
    assert "It heard it at " + text(go(talk(turn(at="2026-11-28T11:07:00Z")))["screen"]).split(" asked at ")[1].split(" ")[0] + "." in s
    assert "It has not heard it yet." not in s and "It said back: “I stopped the saver work.”" in s


def test_every_message_text_is_escaped_and_no_word_signed_is_in_the_new_words(tmp_path):
    bad = dict(MOFFER, name="<b>x</b>", words="<i>y</i>")
    s = go(talk(turn(message_offer=bad)))["screen"]
    assert "<b>x" not in s and "<i>y" not in s and "&lt;b&gt;x" in s and "&lt;i&gt;y" in s
    m = sent(name="<b>x</b>", words="<i>y</i>", said_back={"line": "<u>z</u>", "at": "2026-11-28T11:07:30Z"}, heard_at="2026-11-28T11:07:00Z")
    plain = dict(MOFFER, words="Help with keyboards.")   # the made-up words themselves hold "sign-up", so the word check uses others
    for a in (talk(turn(message=m)), talk(turn(message=dict(m, by="emma")))):
        scr = go(a)["screen"]
        assert "<b>x" not in scr and "<i>y" not in scr and "<u>z" not in scr
    for a in (talk(turn(message_offer=plain)), talk(turn(message=sent(words="Help with keyboards."))), talk(turn(message=sent(by="emma", words="Help with keyboards.")))):
        scr = go(a)["screen"]
        assert not re.search(r"\bsign(?:s|ed|ing)?\b|\bsignature\b|\bunsigned\b", text(scr), re.I)


# ---- who a turn is for, and ask everyone ----

def to_lines(*turns_):
    return re.findall(r'<div class="tk-for s12 t3">(.*?)</div>', go(talk(*turns_))["screen"])


def test_each_turn_says_quietly_who_it_is_for_from_its_for_names():
    assert to_lines(turn(**{"for": []})) == ["To everyone"]
    assert to_lines(turn(**{"for": ["emma"]})) == ["To Emma"]
    assert to_lines(turn(**{"for": ["jonathan", "matthew"]})) == ["To Jonathan and Matthew"]
    assert to_lines(turn(**{"for": ["jonathan", "emma", "matthew"]})) == ["To Jonathan, Emma and Matthew"]
    assert to_lines(turn(**{"for": ["emma"]}), turn(id=TID2, **{"for": []})) == ["To Emma", "To everyone"]
    s = go(talk(turn(**{"for": ["emma"]})))["screen"]
    assert s.index("To Emma") < s.index('class="tk-q"') and "To Emma" in text(s)


def test_a_turn_with_no_for_from_an_older_server_says_nothing_about_who_it_is_for():
    assert to_lines(turn()) == [] and "To everyone" not in text(go(talk(turn()))["screen"])


def test_who_a_turn_is_for_is_escaped_and_never_says_signed():
    s = go(talk(turn(**{"for": ["<b>x</b>"]})))["screen"]
    assert "<b>x</b>" not in s and "&lt;b&gt;x&lt;/b&gt;" in s and "signed" not in text(s).lower()


def test_under_the_box_is_a_tick_box_ask_everyone_off_by_default():
    s = go(talk(turn()))["screen"]
    assert s.count('data-tk="everyone"') == 1 and "Ask everyone" in text(s)
    box = s[s.index('data-tk="everyone"'):]
    assert "checked" not in box.split(">")[0] and s.index('data-tk="ask"') < s.index('data-tk="everyone"')


def test_no_tick_box_when_no_key_is_connected():
    assert "Ask everyone" not in text(go(talk(turn(), source="none"))["screen"])


def test_ticked_the_post_carries_everyone_true_and_the_box_is_off_again_afterwards():
    both = {"$status": 202, "$body": dict(talk(turn()), id=TID2)}
    out = go(None, extra={"/api/talk": [both, talk(turn())]},
             steps=[click("everyone"), type_("Drop Background saver"), click("ask")])
    assert posts(out) == [("/api/talk", {"asked": "Drop Background saver", "everyone": True})]
    assert "checked" not in out["screen"][out["screen"].index('data-tk="everyone"'):].split(">")[0]


def test_unticked_the_post_has_no_everyone_and_ticking_twice_is_off():
    both = {"$status": 202, "$body": dict(talk(turn()), id=TID2)}
    out = go(None, extra={"/api/talk": [both, talk(turn())]}, steps=[type_("Hello"), click("ask")])
    assert posts(out) == [("/api/talk", {"asked": "Hello"})]
    both = {"$status": 202, "$body": dict(talk(turn()), id=TID2)}
    out = go(None, extra={"/api/talk": [both, talk(turn())]},
             steps=[click("everyone"), click("everyone"), type_("Hello"), click("ask")])
    assert posts(out) == [("/api/talk", {"asked": "Hello"})]


def test_the_tick_stays_when_the_screen_is_drawn_again():
    out = go(talk(turn()), steps=[click("everyone"), {"fire": 5000}])
    s = out["steps"][-1]["screen"]
    assert "checked" in s[s.index('data-tk="everyone"'):].split(">")[0]


HELD = "This answer looked back through old chat, so it offers nothing to an AI helper. Type what you want sent in your own words."


def test_a_turn_that_held_its_offers_back_says_why_once_and_has_no_button():
    s = go(talk(turn(offers_held_back=True)))["screen"]
    assert text(s).count(HELD) == 1
    assert 'data-tk="message"' not in s and 'data-tk="handout"' not in s and "Send to" not in text(s)


def test_a_turn_that_held_nothing_back_or_an_older_server_shows_no_such_line():
    assert HELD not in text(go(talk(turn(offers_held_back=False)))["screen"])
    assert HELD not in text(go(talk(turn()))["screen"])


CHANGED_LINE = "Out of date: this rested on “Part in the plan now: Background saver. Weeks.”, which now reads “Part in the plan now: Background saver. Months.”."
GONE_LINE = "Out of date: this rested on “Part in the plan now: Background saver. Weeks.”, which is no longer in the plan."


def test_a_turn_whose_line_changed_or_went_shows_one_quiet_line_for_each_in_fixed_words():
    both = [{"was": "Part in the plan now: Background saver. Weeks.", "now": "Part in the plan now: Background saver. Months."},
            {"was": "Part in the plan now: Background saver. Weeks.", "now": ""}]
    s = text(go(talk(turn(changed=both)))["screen"])
    assert s.count(CHANGED_LINE) == 1 and s.count(GONE_LINE) == 1
    assert "which now reads “Part in the plan now: Background saver. Months.”" in s


def test_a_turn_with_nothing_changed_or_from_an_older_server_shows_no_such_line():
    assert "which has changed" not in text(go(talk(turn(changed=[])))["screen"])
    assert "which has changed" not in text(go(talk(turn()))["screen"])
    assert "no longer in the plan" not in text(go(talk(turn(changed=None)))["screen"])


def test_the_changed_lines_are_set_as_text():
    bad = go(talk(turn(changed=[{"was": "<b>x</b>", "now": "<i>y</i>"}])))["screen"]
    assert "<b>x" not in bad and "<i>y" not in bad and "&lt;b&gt;x" in bad


def test_with_the_talk_switch_off_a_talk_suggestion_names_no_talk_and_links_to_none():
    from test_screen_suggested import new_spec
    from test_pageserver import run_app
    spec = new_spec(saved("ready", kind="talk", turn=TID))
    spec["answers"]["/api/switches"] = {"talk": False}
    right = run_app(spec, "screen-new.js")["screen"].split('<div class="np-r nw-r">')[1]
    assert "Back to Talk" not in right and 'data-go="#/talk"' not in right and "Written from what you asked in Talk" not in right
    assert "Suggested change" in right


def test_a_persons_asked_bubble_keeps_the_line_breaks_of_a_pasted_chat():
    css = (APP / "talk-chat.css").read_text(encoding="utf-8")
    assert ".tc-me .tc-b,.tc-other .tc-b{white-space:pre-wrap}" in css
