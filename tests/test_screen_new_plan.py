"""New change opened from a first plan Talk drafted (#/new/plan/<suggestion id>), through the New change screen's driver
(tests/test_screen_new.py) on made-up answers in the shape of GET /api/suggestions/<id> for a talk draft with `first` true."""
import html
import json
import re

from test_screen_new import answers, click, drafted, drafts_posts, paths, run, statement, type_
from talkscreen_util import text

PLAN_ID = "suggestion-20261206-ab12cd34"
ROUTE = "#/new/plan/" + PLAN_ID
URL = "/api/suggestions/" + PLAN_ID
PLAN = {"idea": "Clipboard", "sentence": "An app saves your copies",
        "reason": "The app misses most copies in the background", "product": "A phone app for iPhone users who miss clipboard history. It saves everything you copy so you can find it again on any of your devices.",
        "parts": [{"title": "Background saver", "description": "Pick a copy", "quote": ""},
                  {"title": "Keyboard row", "description": "Tap a copy to paste it", "quote": "tap a copy"},
                  {"title": "Laptop link", "description": "", "quote": ""}]}
REFUSE = {"/api/drafts": {"status": 422, "body": {"ok": False, "reason": "no"}}}


def saved(status="ready", **over):
    d = {"id": PLAN_ID, "created_at": "2026-12-06T09:00:00Z", "person": "jonathan", "version": "", "source": "key", "kind": "talk",
         "first": True, "turn": "talkturn-jonathan-0123456789abcdef", "pasted": "We are building Clipboard.", "state": {}, "status": status}
    if status == "ready":
        d["suggestion"] = PLAN
    if status == "failed":
        d["reason"] = "The language model did not answer."
    d.update(over)
    return d


def plan(sug=None, steps=(), first=True, lists=None, talk=True, **extra):
    a = answers(first=first)
    a["/api/switches"] = {"talk": talk}
    if sug is not None:
        a[URL] = sug
    spec = {"hash": ROUTE, "answers": a, "steps": list(steps), "posts": REFUSE}
    if lists:
        spec["answerLists"] = lists
    spec.update(extra)
    return spec


def val(screen, name):
    m = re.search(r'data-f="%s"[^>]*value="([^"]*)"/>' % re.escape(name), screen) or re.search(r'data-f="%s"[^>]*>([^<]*)</textarea>' % re.escape(name), screen)
    return html.unescape(m.group(1)) if m else None


def test_the_ordinary_first_version_form_is_filled_once_with_the_drafted_plan(tmp_path):
    s = run(plan(saved()), tmp_path)["screen"]
    assert val(s, "name") == "Clipboard" and val(s, "sentence") == PLAN["sentence"] and val(s, "reason") == PLAN["reason"]
    assert val(s, "product") == PLAN["product"]
    assert [val(s, "at:%d" % i) for i in (1, 2, 3)] == ["Background saver", "Keyboard row", "Laptop link"]
    assert [val(s, "ad:%d" % i) for i in (1, 2, 3)] == ["Pick a copy", "Tap a copy to paste it", ""]
    assert s.count('data-nw="rm"') == 3 and 'data-nw="add"' in s and "Review and confirm" in s
    assert "Written from what you told Talk. It can be wrong: check each line." in text(s)
    assert 'data-go="#/talk"' in s and "Back to Talk" in s
    assert "Suggested change" not in s and "What you gave it" not in s and "Accept all" not in s   # the ordinary form, not the suggested one


def test_what_review_posts_is_exactly_what_the_same_fields_typed_by_hand_post(tmp_path):
    by_plan = drafts_posts(run(plan(saved(), [click("review")]), tmp_path))[0]["body"]
    hand = [type_("name", "Clipboard"), type_("sentence", PLAN["sentence"]), type_("reason", PLAN["reason"]), type_("product", PLAN["product"]),
            click("add"), type_("at:1", "Background saver"), type_("ad:1", "Pick a copy"),
            click("add"), type_("at:2", "Keyboard row"), type_("ad:2", "Tap a copy to paste it"),
            click("add"), type_("at:3", "Laptop link"), click("review")]
    by_hand = drafts_posts(run({"answers": answers(first=True), "steps": hand, "posts": REFUSE}, tmp_path))[0]["body"]
    assert by_plan.pop("talk_turn") == "talkturn-jonathan-0123456789abcdef"   # only the plan's draft carries the turn it came from
    assert by_plan == by_hand
    assert by_plan == {"sentence": PLAN["sentence"], "reason": PLAN["reason"], "idea_title": "Clipboard",
                       "add": ["Background saver", "Keyboard row", "Laptop link"],
                       "part_notes": [["Background saver", "Pick a copy"], ["Keyboard row", "Tap a copy to paste it"]], "product": PLAN["product"]}


def test_every_field_and_the_parts_can_be_edited_added_or_removed_and_only_the_first_fill_happens(tmp_path):
    steps = [type_("name", "Clipboard Plus"), type_("sentence", "You paste your copies from the keyboard"), type_("reason", ""), click("rm", key=3),
             type_("at:1", "Pin search"), type_("ad:2", "Tap to paste"), click("add"), type_("at:4", "Pins"), click("review")]
    out = run(plan(saved(), steps), tmp_path)
    assert drafts_posts(out)[0]["body"] == {
        "talk_turn": "talkturn-jonathan-0123456789abcdef", "sentence": "You paste your copies from the keyboard", "reason": "", "idea_title": "Clipboard Plus", "add": ["Pin search", "Keyboard row", "Pins"],
        "part_notes": [["Pin search", "Pick a copy"], ["Keyboard row", "Tap to paste"]], "product": PLAN["product"]}
    # a later redraw (the changes answer comes again) never fills it back
    s = run(plan(saved(), [type_("sentence", "Mine"), {"tick": True, "snap": True}, {"tick": True, "snap": True}]), tmp_path)["steps"][-1]["screen"]
    assert val(s, "sentence") == "Mine"


def test_it_goes_on_to_review_and_confirm_like_a_hand_typed_first_version(tmp_path):
    st = statement(replaces="", idea_title="Clipboard", stays=[], goes=[], reason=PLAN["reason"], sentence=PLAN["sentence"], part_notes=[],
                   drop_reasons=[], adds=["choice-jonathan-c1|version-jonathan-bbbb2222|Background saver"], product=PLAN["product"])
    _, posts = drafted(st, first=True)
    out = run(plan(saved(), [click("review")], posts=posts), tmp_path)
    assert "You are about to confirm" in out["screen"] and "On confirming" not in out["screen"]
    assert paths(out) == ["/api/drafts"]


def test_the_marks_on_the_review_say_which_lines_the_ai_wrote_and_an_edit_clears_one(tmp_path):
    st = statement(replaces="", idea_title="Clipboard", stays=[], goes=[], reason=PLAN["reason"], sentence="Mine", part_notes=[],
                   drop_reasons=[], adds=[], product=PLAN["product"])
    _, posts = drafted(st, first=True)
    s = run(plan(saved(), [type_("sentence", "Mine"), click("review")], posts=posts), tmp_path)["screen"]
    assert s.count("Written by the AI; you have not changed it") == 2   # the why and the product, not the sentence the person changed


def test_a_first_plan_confirmed_since_says_so_and_fills_nothing(tmp_path):
    out = run(plan(saved(), first=False), tmp_path)
    s = out["screen"]
    assert "A first plan has been confirmed since this was drafted." in text(s) and 'data-go="#/talk"' in s and "Back to Talk" in s
    assert "Written from what you told Talk" not in s
    assert val(s, "sentence") == "" and val(s, "reason") == "" and val(s, "name") is None and "Background saver" not in val_parts(s)
    assert drafts_posts(run(plan(saved(), [click("review")], first=False), tmp_path)) == []   # the empty sentence is refused before a draft


def val_parts(s):
    return " ".join(re.findall(r'data-f="at:\d+"[^>]*value="([^"]*)"', s))


def test_a_missing_failed_or_other_suggestion_is_one_plain_line_and_the_ordinary_empty_form(tmp_path):
    cases = [(None, "That drafted plan is not on this laptop. Write the plan yourself."),
             (saved("failed"), "That plan could not be drafted. Write the plan yourself."),
             (saved(first=False, version="version-jonathan-aaaa1111"), "That is not a drafted first plan. Write the plan yourself."),
             (saved(kind="notes"), "That is not a drafted first plan. Write the plan yourself."),
             (saved(suggestion={"fits": True}), "That is not a drafted first plan. Write the plan yourself.")]
    for sug, line in cases:
        s = run(plan(sug), tmp_path)["screen"]
        assert line in text(s) and "Back to Talk" not in s, line
        assert val(s, "name") == "" and val(s, "sentence") == "" and 'data-nw="rm"' not in s and "Add a part" in s
        assert drafts_posts(run(plan(sug, [click("review")]), tmp_path)) == []   # nothing was filled


def test_a_plan_still_being_drafted_is_asked_again_and_fills_when_ready(tmp_path):
    out = run(plan(None, [{"tick": True, "snap": True}], lists={URL: [saved("writing"), saved()]}), tmp_path)
    assert val(out["steps"][0]["screen"], "name") == "Clipboard" and "still being drafted" not in text(out["steps"][0]["screen"])
    assert val(out["screen"], "name") == "Clipboard" and URL in out["fetched"]
    first = run(plan(None, lists={URL: [saved("writing")]}), tmp_path)["screen"]
    assert "The plan is still being drafted." in text(first) and val(first, "name") == ""


def test_the_plain_new_change_and_the_other_modes_are_unchanged(tmp_path):
    for hash in ("#/new", "#/new/suggested/other-id"):
        s = run({"hash": hash, "answers": answers(first=True)}, tmp_path)["screen"]
        assert "Back to Talk" not in s and "drafted plan" not in s and "Written from what you told Talk" not in s
    plain = run({"hash": "#/new", "answers": answers(first=True)}, tmp_path)["screen"]
    assert val(plain, "name") == "" and 'data-nw="rm"' not in plain


def test_server_text_is_escaped_and_made_one_line(tmp_path):
    bad = "<img src=x onerror=alert(1)>"
    sug = dict(PLAN, idea=bad, sentence=bad + "\nsecond", parts=[{"title": bad, "description": bad, "quote": ""}])
    s = run(plan(saved(suggestion=sug)), tmp_path)["screen"]
    assert "<img" not in s and "&lt;img src=x onerror=alert(1)&gt;" in s
    assert val(s, "sentence") == bad + " second"


def test_no_word_signed_is_on_it(tmp_path):
    for sug in (saved(), None, saved("failed")):
        for first in (True, False):
            s = run(plan(sug, first=first), tmp_path)["screen"]
            assert not re.search(r"\bsign(?:s|ed|ing)?\b|\bsignature\b|\bunsigned\b", text(s).replace("Account sign-in", ""), re.I), text(s)   # "Account sign-in" is a part's name in the made-up plan


def test_with_the_talk_switch_off_mid_draft_the_draft_request_carries_no_talk_turn(tmp_path):
    for switches in ({"talk": False}, {"$fail": True}):   # switched off in the file, and the switch request failing
        spec = plan(saved(), [click("review")])
        spec["answers"]["/api/switches"] = switches
        body = drafts_posts(run(spec, tmp_path))[0]["body"]
        assert "talk_turn" not in body and body["idea_title"] == "Clipboard"


def test_with_the_talk_switch_off_a_drafted_plan_page_shows_no_talk_words_and_no_link_to_talk(tmp_path):
    for first in (True, False):
        s = run(plan(saved(), first=first, talk=False), tmp_path)["screen"]
        assert "Back to Talk" not in s and 'data-go="#/talk"' not in s and "Written from what you told Talk" not in s, first
    on = run(plan(saved(), first=False, talk=True), tmp_path)["screen"]
    assert 'data-go="#/talk"' in on and "Back to Talk" in on          # with it on, unchanged
