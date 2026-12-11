"""The Notes paste box and New change written from a suggestion (screen-notes.js, screen-new.js), run in node through
tests/js/app_harness.cjs with made-up answers for GET /api/assistant, POST /api/suggestions and GET /api/suggestions/<id>
(the shapes are in the page server's docs: source key, relay or none; a suggestion that is writing, failed or ready)."""
import json
import re

from test_pageserver import run_app
from test_screen_new import NOTES, PARTS, VER, answers as new_answers
from test_screen_product import answers_after, V2

PASTE = "Jonathan: Nobody opens a clipboard app in the middle of typing.\nMatthew: so you just tap a copy to paste it\n\nEmma: the saver goes too"
SUG_ID = "suggestion-jonathan-0001"
ROUTE = "#/new/suggested/" + SUG_ID
SUG_URL = "/api/suggestions/" + SUG_ID


def suggestion(**over):
    s = {"fits": True, "why_not": "", "sentence": "You paste earlier copies from the keyboard", "reason": "Nobody opens a clipboard app in the middle of typing",
         "product": "A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop.",
         "parts": [{"part": "choice-bgs", "keep": False, "drop_reason": "Nobody opens a saver", "quote": "the saver goes too"},
                   {"part": "choice-acct", "keep": True, "drop_reason": "", "quote": ""},
                   {"part": "choice-link", "keep": True, "drop_reason": "", "quote": "NOT in the paste"},
                   {"part": "choice-pins", "keep": True, "drop_reason": "", "quote": "Nobody  opens a\nclipboard app in the middle of typing"}],
         "new_parts": [{"title": "Keyboard row", "description": "Tap a copy to paste it", "quote": "you just tap a copy to paste it"}]}
    s.update(over)
    return s


def saved(status="ready", version=VER, **over):
    d = {"id": SUG_ID, "created_at": "2026-12-01T12:00:00Z", "person": "jonathan", "version": version, "source": "key",
         "pasted": PASTE, "state": {}, "status": status}
    if status == "ready":
        d["suggestion"] = suggestion()
    if status == "failed":
        d["reason"] = "The language model did not answer."
    d.update(over)
    return d


def new_spec(sug, steps=None, **extra):
    a = new_answers()
    a[SUG_URL] = sug
    spec = {"defaults": False, "answers": a, "hash": ROUTE, "person": "jonathan"}
    spec.update(extra)
    if steps:
        spec["steps"] = steps
    return spec


def run_new(sug, steps=None, **extra):
    return run_app(new_spec(sug, steps, **extra), "screen-new.js")


def posts(out, path):
    return [json.loads(p["body"]) for p in out["posted"] if p["path"] == path]


def nw(action, **attrs):
    return {"click": {"attrs": dict({"data-nw": action}, **{"data-" + k: v for k, v in attrs.items()})}}


def type_(f, value):
    return {"input": {"attrs": {"data-f": f}, "value": value, "tag": "TEXTAREA"}}


# ---- the paste box is not on New change any more ----
def test_nothing_in_the_app_still_hands_the_paste_to_notes():
    from pathlib import Path
    app = Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app"
    assert all("notesPaste" not in f.read_text(encoding="utf-8") for f in app.glob("*.js"))


# ---- New change from a suggestion ----
def test_the_route_keeps_notes_lit_and_plain_new_change_is_unchanged():
    out = run_new(saved("writing"))
    assert 'class="ni act" data-go="#/notes"' in out["sb"]
    plain = run_app({"defaults": False, "answers": new_answers(), "hash": "#/new", "person": "jonathan"}, "screen-new.js")["screen"]
    assert "Suggested change" not in plain and "What you gave it" not in plain and "data-nw=\"review\"" in plain
    assert "What should change" in plain and 'data-nw="drop"' in plain and "Accept all" not in plain


def test_writing_shows_grey_shapes_and_polls_every_second():
    a = new_spec([saved("writing"), saved("writing"), saved("ready")])
    out = run_app(dict(a, steps=[{"fire": 1000}, {"fire": 1000}]), "screen-new.js")
    s0 = out["steps"][1]["screen"]
    assert "Reading the draft…" in out["steps"][0]["screen"]   # still writing after one second
    assert out["fetched"].count(SUG_URL) == 3
    first = run_app(a, "screen-new.js")["screen"]
    assert "Reading the draft…" in first and 'class="sk"' in first and "What you gave it" not in first and 'class="say"' not in first   # a paste's own draft shows no source
    talk = run_app(new_spec(saved("writing", kind="talk", turn="talkturn-jonathan-1")), "screen-new.js")["screen"]
    assert "From Talk" in talk and talk.count('<div class="say">') == 3 and "Nobody opens a clipboard app in the middle of typing." in talk
    assert "Accept all" not in first and re.search(r'btn pri off">Review and confirm', first)
    assert "Accept all" in s0   # the third answer is the ready one


def test_failed_says_why_and_offers_try_again_and_write_it_myself():
    out = run_new(saved("failed"))
    s = out["screen"]
    assert "No suggestion could be written." in s
    assert "The language model did not answer." in s and "What you pasted" not in s
    assert 'data-nw="sg-again">Try again' in s and 'data-nw="sg-self">Write the sentence myself' in s and "sg-edit" not in s


def test_try_again_posts_the_same_paste_and_goes_to_the_new_suggestion():
    a = new_spec(saved("failed"), steps=[nw("sg-again")])
    a["answers"]["/api/suggestions"] = {"$status": 202, "$body": {"id": "suggestion-jonathan-0002", "status": "writing"}}
    a["answers"]["/api/suggestions/suggestion-jonathan-0002"] = saved("writing", id="suggestion-jonathan-0002")
    out = run_app(a, "screen-new.js")
    assert posts(out, "/api/suggestions") == [{"pasted": PASTE, "version": VER}]
    assert out["hash"] == "#/new/suggested/suggestion-jonathan-0002" and "Reading the draft…" in out["screen"]


def test_write_the_sentence_myself_opens_plain_new_change():
    out = run_new(saved("failed"), steps=[nw("sg-self")])
    assert out["hash"] == "#/new"
    assert "What you gave it" not in out["screen"] and 'data-f="sentence"' in out["screen"]
    assert "You paste copies" not in out["screen"]


def test_ready_draws_the_form_with_no_paste_column_or_numbers_and_a_talk_draft_shows_where_it_came_from():
    s = run_new(saved("ready"))["screen"]
    left, right = s.split('<div class="np-r nw-r">')
    assert "What you gave it" not in s and 'class="hl"' not in s and 'class="ref"' not in s and "sg-edit" not in s and "Edit what I pasted" not in s
    assert 'class="say"' not in left
    assert "Suggested change" in right and '<span class="tag">Draft</span>' in right and "It can be wrong: check each line." in right
    assert "Written from what you pasted" not in s
    assert "What Clipboard becomes" in right
    assert PARTS[0][1] in right and "Background saver" in right
    assert "What should change<span class=\"n\">5</span>" in right    # four parts and one new part
    assert 'data-nw="sg-all"' in right and "Accept all" in right
    assert "0 of 5 accepted. Confirming accepts the rest." in s
    assert "Confirming as" in s and "Review and confirm<kbd>⌘</kbd><kbd>↵</kbd>" in s
    t = run_new(saved("ready", kind="talk", turn="talkturn-jonathan-1", created_at="2026-12-01T12:00:00Z"))["screen"]
    left = t.split('<div class="np-r nw-r">')[0]
    assert "From Talk" in left and "What you gave it" not in t
    assert re.search(r'From <span class="tr-go" role="link" tabindex="0" data-go="#/talk/talkturn-jonathan-1">Talk</span>: Jonathan asked at \d\d:\d\d: ', left)
    assert left.count('<div class="say">') == 3


def test_ready_fills_every_field_and_shows_the_suggested_look_until_accepted():
    s = run_new(saved("ready"))["screen"]
    assert ">You paste earlier copies from the keyboard</textarea>" in s and ">Nobody opens a clipboard app in the middle of typing</textarea>" in s
    assert ">A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop.</textarea>" in s
    assert '<div class="was">A phone app for iPhone users who miss clipboard history. It saves everything you copy so you can find it again on any of your devices.</div>' in s
    cal = s[s.index("Background saver"):s.index("Laptop link")]   # the parts are listed by id: Account sign-in, Background saver, Copy alerts, Laptop link, Pins
    assert 'class="on goes sug" data-nw="sg-goes"' in cal and 'class="" data-nw="sg-stays"' in cal
    assert 'value=""' not in cal and "Why it goes" in cal and 'data-f="dw:choice-bgs"' in cal and 'value="Nobody opens a saver"' in cal
    assert "dropped with Background saver" in cal   # Copy alerts goes with its parent
    assert 'class="on sug" data-nw="sg-stays" data-id="choice-acct"' in s
    assert 'value="Keyboard row"' in s and 'value="Tap a copy to paste it"' in s and 'data-nw="sg-acc-new"' in s
    assert "Accepted" not in s


def test_accepting_one_row_accept_all_and_the_count():
    out = run_new(saved("ready"), steps=[nw("sg-stays", id="choice-acct"), nw("sg-acc-new", key="1")])
    mid = out["steps"][1]["screen"]
    assert "2 of 5 accepted." in mid and mid.count("Accepted</span>") == 2
    assert 'class="on" data-nw="sg-stays" data-id="choice-acct"' in mid     # no longer the suggested look
    out = run_new(saved("ready"), steps=[nw("sg-all")])
    s = out["screen"]
    assert "5 of 5 accepted. Confirming accepts the rest." in s and s.count("Accepted</span>") == 5 and " sug" not in s.split("What should change")[1].split("Add a part")[0]


def test_changing_a_suggested_row_accepts_it_with_the_new_value():
    out = run_new(saved("ready"), steps=[nw("sg-stays", id="choice-bgs")])
    s = out["screen"]
    assert "1 of 5 accepted." in s and 'data-f="dw:choice-bgs"' not in s and "dropped with" not in s
    out = run_new(saved("ready"), steps=[nw("sg-goes", id="choice-acct")])
    assert 'data-f="dw:choice-acct"' in out["screen"] and "1 of 5 accepted." in out["screen"]


def test_review_and_sign_posts_the_edited_fields_to_the_drafts_route_as_today():
    steps = [type_("sentence", "You paste copies from the keyboard"), type_("dw:choice-bgs", "Nobody uses a saver"),
             nw("sg-goes", id="choice-acct"), type_("at:1", "Keyboard paste"), nw("review")]
    out = run_new(saved("ready"), steps=steps)
    body = posts(out, "/api/drafts")[0]
    assert body["sentence"] == "You paste copies from the keyboard" and body["reason"] == "Nobody opens a clipboard app in the middle of typing" and body["replaces"] == VER
    assert body["goes"] == ["choice-acct", "choice-bgs"]   # in the parts' own order
    assert body["drop_reasons"] == [["choice-bgs", "Nobody uses a saver", ""]]
    assert body["add"] == ["Keyboard paste"]
    assert ["Keyboard paste", "Tap a copy to paste it"] in body["part_notes"]
    assert ["choice-link", NOTES[0]["text"]] in body["part_notes"] and all(n[0] != "choice-alert" for n in body["part_notes"])
    assert body["product"] == "A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop."
    assert set(body) == {"sentence", "reason", "replaces", "goes", "drop_reasons", "add", "part_notes", "product"}   # the same fields as by hand


def test_review_refused_keeps_the_suggestion_on_screen_and_the_key_chord_also_reviews():
    refused = {"$status": 422, "$body": {"ok": False, "reason": "A sentence is needed."}}
    out = run_new(saved("ready"), steps=[{"keydown": {"key": "Enter", "meta": True, "attrs": {}}}],
                  **{})
    assert len(posts(out, "/api/drafts")) == 1
    a = new_spec(saved("ready"), steps=[nw("review")])
    a["answers"]["/api/drafts"] = refused
    out = run_app(a, "screen-new.js")
    s = out["screen"]
    assert "A sentence is needed." in s and "Accept all" in s


def test_a_stale_suggestion_says_so_and_offers_only_to_write_the_sentence_myself():
    out = run_new(saved("ready", version="version-jonathan-older"))
    s = out["screen"]
    assert "This suggestion is out of date." in s and "earlier version of Clipboard" in s
    assert 'data-nw="sg-self">Write the sentence myself' in s
    assert "Accept all" not in s and 'data-nw="review"' not in s and "Review and confirm" in s and "btn pri off" in s


def test_a_suggestion_that_is_not_on_this_laptop_is_said_plainly():
    a = new_spec(None)
    del a["answers"][SUG_URL]
    s = run_app(a, "screen-new.js")["screen"]
    assert "No suggestion was found." in s and 'data-nw="sg-self"' in s and "Reading what the team said" not in s


def test_a_new_id_inside_the_screen_starts_afresh():
    a = new_spec(saved("ready"), steps=[type_("sentence", "my own words"), {"hash": "#/new/suggested/other"}])
    a["answers"]["/api/suggestions/other"] = saved("writing", id="other")
    out = run_app(a, "screen-new.js")
    assert "Reading the draft…" in out["screen"] and "my own words" not in out["screen"]


def test_the_suggestion_files_make_no_other_calls():
    out = run_new(saved("ready"))
    assert set(out["fetched"]) <= {"/api/changes", "/api/graph?version=" + VER, "/api/helpers", "/api/copies", "/api/passkey", "/api/switches", SUG_URL}
    assert out["posted"] == []   # nothing is sent until Review and confirm


# ---- the fix round ----
def test_a_suggestion_that_says_the_paste_holds_no_change_is_the_failed_box_not_an_empty_form():
    sug = suggestion(fits=False, why_not="The team only said hello.", parts=[], new_parts=[], sentence="", reason="", product="")
    s = run_new(saved("ready", suggestion=sug))["screen"]
    assert "No suggestion could be written." in s and "The team only said hello." in s and "What you pasted" not in s
    assert 'data-nw="sg-again">Try again' in s and 'data-nw="sg-self">Write the sentence myself' in s
    assert 'data-f="sentence"' not in s and "Accept all" not in s and "Edit what I pasted" not in s and "btn pri off" in s


def test_try_again_after_no_change_posts_the_paste_and_edit_stays_on_the_screen():
    sug = suggestion(fits=False, why_not="Nothing was decided.")
    a = new_spec(saved("ready", suggestion=sug), steps=[nw("sg-again")])
    a["answers"]["/api/suggestions"] = {"$status": 202, "$body": {"id": "suggestion-jonathan-0002", "status": "writing"}}
    a["answers"]["/api/suggestions/suggestion-jonathan-0002"] = saved("writing", id="suggestion-jonathan-0002")
    out = run_app(a, "screen-new.js")
    assert posts(out, "/api/suggestions") == [{"pasted": PASTE, "version": VER}] and out["hash"] == "#/new/suggested/suggestion-jonathan-0002"
    out = run_new(saved("ready", suggestion=sug), steps=[nw("sg-edit")])
    assert out["hash"] == ROUTE and out["errors"] == []


def test_review_by_key_chord_or_by_click_refuses_a_stale_a_no_change_or_a_writing_suggestion():
    chord = {"keydown": {"key": "Enter", "meta": True, "attrs": {}}}
    for sug in (saved("ready", version="version-jonathan-older"), saved("ready", suggestion=suggestion(fits=False, why_not="No.")), saved("writing")):
        out = run_new(sug, steps=[chord, nw("review")])
        assert posts(out, "/api/drafts") == [] and out["posted"] == []


def test_a_stale_suggestion_offers_try_again_and_write_it_myself():
    s = run_new(saved("ready", version="version-jonathan-older"))["screen"]
    assert 'data-nw="sg-again">Try again' in s and "Edit what I pasted" not in s and 'data-nw="sg-self">Write the sentence myself' in s
    a = new_spec(saved("ready", version="version-jonathan-older"), steps=[nw("sg-again")])
    a["answers"]["/api/suggestions"] = {"$status": 202, "$body": {"id": "suggestion-jonathan-0003", "status": "writing"}}
    a["answers"]["/api/suggestions/suggestion-jonathan-0003"] = saved("writing", id="suggestion-jonathan-0003")
    out = run_app(a, "screen-new.js")
    assert posts(out, "/api/suggestions") == [{"pasted": PASTE, "version": VER}]   # against the current version
    assert out["hash"] == "#/new/suggested/suggestion-jonathan-0003"


def test_the_switches_read_keep_and_drop_and_no_line_repeats_the_kept_parts():
    s = run_new(saved("ready"))["screen"]
    right = s.split('<div class="np-r nw-r">')[1]
    assert re.search(r'data-nw="sg-stays" data-id="choice-acct">Keep</span>', right) and re.search(r'data-nw="sg-goes" data-id="choice-bgs">Drop</span>', right)
    assert "Stays" not in right and "Goes" not in right and "Stays:" not in right and "Kept:" not in right


def test_no_errors_in_the_fix_round():
    assert run_new(saved("ready", version="version-jonathan-older"))["errors"] == []




def test_a_suggestion_not_from_talk_has_no_paste_words_in_its_heading():
    right = run_new(saved("ready"))["screen"].split('<div class="np-r nw-r">')[1]
    assert "It can be wrong: check each line." in right and "Written from what you pasted" not in right
    assert "Edit what I pasted" not in right and "Back to Talk" not in right and "Written from what you asked" not in right
