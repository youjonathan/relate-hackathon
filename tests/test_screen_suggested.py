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
         "product": "Everything you copied today is one tap away, in a row above the keyboard.",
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


# ---- Notes: the paste box ----
def notes_answers(source=None, **extra):
    a = answers_after()
    if source:
        a["/api/assistant"] = dict({"source": source, "model": "claude-opus-5-5", "relay_host": "relay.example" if source == "relay" else None}, **extra)
    return a


def run_notes(a, steps=None):
    spec = {"defaults": False, "answers": a, "hash": "#/notes"}
    if steps:
        spec["steps"] = steps
    return run_app(spec, "screen-notes.js", "screen-new.js")


def panel(out):
    s = out["screen"]
    return s[s.index('<aside class="asst">'):]


def test_source_none_or_a_missing_route_is_todays_panel_word_for_word():
    for a in (notes_answers("none"), notes_answers(None), notes_answers("bogus")):
        p = panel(run_notes(a))
        assert "The assistant needs Claude Code on this laptop. Open Terminal, run claude once and sign in." in p
        assert "Nothing here reads what you paste or writes Notes for you until then." in p
        assert "To change the product, write the change yourself." in p
        assert "Paste or say anything" not in p and "asst-in" not in p and "Send" not in p and "Anthropic" not in p
        assert p.count("data-go") == 1
    a = notes_answers()
    a["/api/assistant"] = {"$status": 500, "$body": {}}
    assert "The assistant needs Claude Code on this laptop." in panel(run_notes(a))


def test_a_key_shows_the_box_the_notice_and_a_disabled_send():
    p = panel(run_notes(notes_answers("key")))
    assert "What you paste goes to Anthropic’s Claude to write a suggestion." in p
    assert "through Jonathan" not in p
    assert "A suggestion can be wrong: you check every line before you confirm." in p
    assert 'placeholder="Paste or say anything: a transcript, a chat, rough notes"' in p
    assert re.search(r'<span class="btn sm off" data-nt="send">Send<kbd>⌘</kbd><kbd>↵</kbd></span>', p)
    assert "needs Claude Code on this laptop" not in p


def test_claude_code_shows_the_box_and_says_it_goes_through_this_laptops_claude_code():
    p = panel(run_notes(notes_answers("claude")))
    assert "What you paste goes to Anthropic’s Claude, through this laptop’s own Claude Code, to write a suggestion." in p
    assert 'placeholder="Paste or say anything: a transcript, a chat, rough notes"' in p and "needs Claude Code on this laptop" not in p


def test_a_relay_says_so_in_the_notice_before_anything_is_sent():
    p = panel(run_notes(notes_answers("relay")))
    assert "What you paste goes to Anthropic’s Claude, through Jonathan’s relay, to write a suggestion." in p
    assert "A suggestion can be wrong: you check every line before you confirm." in p
    assert p.index("goes to Anthropic") < p.index('data-nt="send"')   # the notice is above Send


def test_with_no_signed_version_the_panel_says_a_first_version_is_written_by_hand():
    a = notes_answers("key")
    a["/api/changes"] = {"changes": []}
    p = panel(run_notes(a))
    assert "A first version is written by hand, with the New change button." in p and "data-nt" not in p
    assert 'data-go="#/new"' in p


def test_send_is_enabled_by_text_and_posts_the_paste_and_the_current_version_and_opens_the_suggestion():
    a = notes_answers("key")
    a["/api/suggestions"] = {"$status": 202, "$body": {"id": SUG_ID, "status": "writing"}}
    a[SUG_URL] = saved("writing")
    out = run_notes(a, steps=[{"input": {"attrs": {"data-nt-f": "paste"}, "value": PASTE, "tag": "TEXTAREA"}},
                              {"click": {"attrs": {"data-nt": "send"}}}])
    typed = out["steps"][0]["screen"]
    assert 'data-nt="send">Send' in typed and "btn sm off" not in typed.split('data-nt-f="paste"')[1]
    assert posts(out, "/api/suggestions") == [{"pasted": PASTE, "version": V2}]
    assert out["hash"] == ROUTE and "Reading what the team said…" in out["screen"]


def test_send_does_nothing_while_the_box_is_empty_or_blank_and_the_key_chord_sends():
    a = notes_answers("key")
    a["/api/suggestions"] = {"$status": 202, "$body": {"id": SUG_ID, "status": "writing"}}
    a[SUG_URL] = saved("writing")
    out = run_notes(a, steps=[{"click": {"attrs": {"data-nt": "send"}}},
                              {"input": {"attrs": {"data-nt-f": "paste"}, "value": "  \n "}},
                              {"click": {"attrs": {"data-nt": "send"}}}])
    assert posts(out, "/api/suggestions") == []
    out = run_notes(a, steps=[{"input": {"attrs": {"data-nt-f": "paste"}, "value": "hello"}},
                              {"keydown": {"key": "Enter", "meta": True}}])
    assert posts(out, "/api/suggestions") == [{"pasted": "hello", "version": V2}]


def test_a_refused_send_keeps_the_paste_and_says_why():
    a = notes_answers("key")
    a["/api/suggestions"] = {"$status": 422, "$body": {"ok": False, "reason": "The paste is too long."}}
    out = run_notes(a, steps=[{"input": {"attrs": {"data-nt-f": "paste"}, "value": "hello"}}, {"click": {"attrs": {"data-nt": "send"}}}])
    p = panel(out)
    assert "The paste is too long." in p and ">hello</textarea>" in p and out["hash"] == "#/notes"


def test_edit_what_i_pasted_puts_the_paste_back_in_the_notes_box():
    a = notes_answers("key")
    a[SUG_URL] = saved("ready")
    spec = {"defaults": False, "answers": a, "hash": ROUTE, "person": "jonathan"}
    # the Notes answers hold version V2; the suggestion is for V2 here
    a[SUG_URL] = saved("ready", version=V2)
    spec["steps"] = [nw("sg-edit")]
    out = run_app(spec, "screen-notes.js", "screen-new.js")
    assert out["hash"] == "#/notes"
    assert PASTE.replace("\n", "&#10;") in out["screen"] or ">" + PASTE + "</textarea>" in out["screen"]


# ---- New change from a suggestion ----
def test_the_route_keeps_notes_lit_and_plain_new_change_is_unchanged():
    out = run_new(saved("writing"))
    assert 'class="ni act" data-go="#/notes"' in out["sb"]
    plain = run_app({"defaults": False, "answers": new_answers(), "hash": "#/new", "person": "jonathan"}, "screen-new.js")["screen"]
    assert "Suggested change" not in plain and "What you gave it" not in plain and "data-nw=\"review\"" in plain
    assert "What should change" in plain and 'data-nw="drop"' in plain and "Accept all" not in plain


def test_writing_shows_the_paste_and_grey_shapes_and_polls_every_second():
    a = new_spec([saved("writing"), saved("writing"), saved("ready")])
    out = run_app(dict(a, steps=[{"fire": 1000}, {"fire": 1000}]), "screen-new.js")
    s0 = out["steps"][1]["screen"]
    assert "Reading what the team said…" in out["steps"][0]["screen"]   # still writing after one second
    assert out["fetched"].count(SUG_URL) == 3
    first = run_app(a, "screen-new.js")["screen"]
    assert "Reading what the team said…" in first and 'class="sk"' in first and "What you gave it" in first
    assert first.count('<div class="say">') == 3 and "Nobody opens a clipboard app in the middle of typing." in first
    assert "Accept all" not in first and re.search(r'btn pri off">Review and confirm', first)
    assert "Accept all" in s0   # the third answer is the ready one


def test_failed_says_why_and_offers_try_again_and_write_it_myself():
    out = run_new(saved("failed"))
    s = out["screen"]
    assert "No suggestion could be written." in s
    assert "The language model did not answer. What you pasted is kept." in s
    assert 'data-nw="sg-again">Try again' in s and 'data-nw="sg-self">Write the sentence myself' in s
    assert "Nobody opens a clipboard app in the middle of typing." in s   # what was pasted is kept on the left


def test_try_again_posts_the_same_paste_and_goes_to_the_new_suggestion():
    a = new_spec(saved("failed"), steps=[nw("sg-again")])
    a["answers"]["/api/suggestions"] = {"$status": 202, "$body": {"id": "suggestion-jonathan-0002", "status": "writing"}}
    a["answers"]["/api/suggestions/suggestion-jonathan-0002"] = saved("writing", id="suggestion-jonathan-0002")
    out = run_app(a, "screen-new.js")
    assert posts(out, "/api/suggestions") == [{"pasted": PASTE, "version": VER}]
    assert out["hash"] == "#/new/suggested/suggestion-jonathan-0002" and "Reading what the team said…" in out["screen"]


def test_write_the_sentence_myself_opens_plain_new_change():
    out = run_new(saved("failed"), steps=[nw("sg-self")])
    assert out["hash"] == "#/new"
    assert "What you gave it" not in out["screen"] and 'data-f="sentence"' in out["screen"]
    assert "You paste copies" not in out["screen"]


def test_ready_draws_the_two_columns_with_the_numbers_and_the_highlights():
    s = run_new(saved("ready"))["screen"]
    left, right = s.split('<div class="np-r nw-r">')
    assert "What you gave it" in left and left.count('<div class="say">') == 3   # the blank line is not a line
    # the quote found: row 1 (saver) and 2 (keyboard row) and 3 (pins, whitespace differs); the one not in the paste has no number
    assert '<span class="hl">the saver goes too</span> <span class="ref">3</span>' in left or '<span class="ref">' in left
    nums = re.findall(r'<span class="hl">([^<]*)</span> <span class="ref">(\d+)</span>', left)
    assert sorted(n for _, n in nums) == ["1", "2", "3"]
    assert dict((n, t) for t, n in nums)["1"] == "the saver goes too"
    assert "Suggested change" in right and '<span class="tag">Draft</span>' in right
    assert "Written from what you pasted. It can be wrong: check each line." in right
    assert 'data-nw="sg-edit">Edit what I pasted' in right
    assert "What Clipboard becomes" in right
    assert PARTS[0][1] in right and "Background saver" in right
    assert "What should change<span class=\"n\">5</span>" in right    # four parts and one new part
    assert 'data-nw="sg-all"' in right and "Accept all" in right
    assert "0 of 5 accepted. Confirming accepts the rest." in s
    assert "Confirming as" in s and "Review and confirm<kbd>⌘</kbd><kbd>↵</kbd>" in s


def test_ready_fills_every_field_and_shows_the_suggested_look_until_accepted():
    s = run_new(saved("ready"))["screen"]
    assert ">You paste earlier copies from the keyboard</textarea>" in s and ">Nobody opens a clipboard app in the middle of typing</textarea>" in s
    assert ">Everything you copied today is one tap away, in a row above the keyboard.</textarea>" in s
    assert '<div class="was">Everything you copy on your iPhone is saved in one app.</div>' in s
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
    assert body["product"] == "Everything you copied today is one tap away, in a row above the keyboard."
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
    assert "Reading what the team said…" in out["screen"] and "my own words" not in out["screen"]


def test_the_suggestion_files_make_no_other_calls():
    out = run_new(saved("ready"))
    assert set(out["fetched"]) <= {"/api/changes", "/api/graph?version=" + VER, "/api/helpers", "/api/copies", "/api/passkey", "/api/switches", SUG_URL}
    assert out["posted"] == []   # nothing is sent until Review and confirm


# ---- the fix round ----
def test_a_suggestion_that_says_the_paste_holds_no_change_is_the_failed_box_not_an_empty_form():
    sug = suggestion(fits=False, why_not="The team only said hello.", parts=[], new_parts=[], sentence="", reason="", product="")
    s = run_new(saved("ready", suggestion=sug))["screen"]
    assert "No suggestion could be written." in s and "The team only said hello. What you pasted is kept." in s
    assert 'data-nw="sg-again">Try again' in s and 'data-nw="sg-self">Write the sentence myself' in s and 'data-nw="sg-edit">Edit what I pasted' in s
    assert 'data-f="sentence"' not in s and "Accept all" not in s and "Written from what you pasted" not in s
    assert "Nobody opens a clipboard app in the middle of typing." in s and "btn pri off" in s


def test_try_again_after_no_change_posts_the_paste_and_edit_goes_back_to_notes():
    sug = suggestion(fits=False, why_not="Nothing was decided.")
    a = new_spec(saved("ready", suggestion=sug), steps=[nw("sg-again")])
    a["answers"]["/api/suggestions"] = {"$status": 202, "$body": {"id": "suggestion-jonathan-0002", "status": "writing"}}
    a["answers"]["/api/suggestions/suggestion-jonathan-0002"] = saved("writing", id="suggestion-jonathan-0002")
    out = run_app(a, "screen-new.js")
    assert posts(out, "/api/suggestions") == [{"pasted": PASTE, "version": VER}] and out["hash"] == "#/new/suggested/suggestion-jonathan-0002"
    out = run_new(saved("ready", suggestion=sug), steps=[nw("sg-edit")])
    assert out["hash"] == "#/notes"


def test_review_by_key_chord_or_by_click_refuses_a_stale_a_no_change_or_a_writing_suggestion():
    chord = {"keydown": {"key": "Enter", "meta": True, "attrs": {}}}
    for sug in (saved("ready", version="version-jonathan-older"), saved("ready", suggestion=suggestion(fits=False, why_not="No.")), saved("writing")):
        out = run_new(sug, steps=[chord, nw("review")])
        assert posts(out, "/api/drafts") == [] and out["posted"] == []


def test_a_stale_suggestion_offers_try_again_edit_and_write_it_myself():
    s = run_new(saved("ready", version="version-jonathan-older"))["screen"]
    assert 'data-nw="sg-again">Try again' in s and 'data-nw="sg-edit">Edit what I pasted' in s and 'data-nw="sg-self">Write the sentence myself' in s
    a = new_spec(saved("ready", version="version-jonathan-older"), steps=[nw("sg-again")])
    a["answers"]["/api/suggestions"] = {"$status": 202, "$body": {"id": "suggestion-jonathan-0003", "status": "writing"}}
    a["answers"]["/api/suggestions/suggestion-jonathan-0003"] = saved("writing", id="suggestion-jonathan-0003")
    out = run_app(a, "screen-new.js")
    assert posts(out, "/api/suggestions") == [{"pasted": PASTE, "version": VER}]   # against the current version
    assert out["hash"] == "#/new/suggested/suggestion-jonathan-0003"


def test_overlapping_quotes_on_one_line_each_show_their_number_in_one_highlight():
    sug = suggestion(parts=[{"part": "choice-bgs", "keep": False, "drop_reason": "x", "quote": "the saver goes"},
                            {"part": "choice-acct", "keep": True, "drop_reason": "", "quote": "saver goes too"},
                            {"part": "choice-link", "keep": True, "drop_reason": "", "quote": ""},
                            {"part": "choice-pins", "keep": True, "drop_reason": "", "quote": ""}],
                     new_parts=[{"title": "Keyboard row", "description": "d", "quote": "not in the paste"}])
    s = run_new(saved("ready", suggestion=sug))["screen"]
    left, right = s.split('<div class="np-r nw-r">')
    assert '<span class="hl">the saver goes too</span> <span class="ref">1</span> <span class="ref">2</span>' in left
    assert sorted(re.findall(r'<span class="ref">(\d+)</span>', right)) == ["1", "2"]   # every number in a row has its mark; the missing quote has none


def test_the_switches_read_keep_and_drop_and_no_line_repeats_the_kept_parts():
    s = run_new(saved("ready"))["screen"]
    right = s.split('<div class="np-r nw-r">')[1]
    assert re.search(r'data-nw="sg-stays" data-id="choice-acct">Keep</span>', right) and re.search(r'data-nw="sg-goes" data-id="choice-bgs">Drop</span>', right)
    assert "Stays" not in right and "Goes" not in right and "Stays:" not in right and "Kept:" not in right


def test_notes_top_line_follows_whether_an_assistant_is_connected():
    for src in ("key", "relay"):
        s = run_notes(notes_answers(src))["screen"]
        assert "Notes shows what has been confirmed. The assistant suggests changes; it writes nothing here." in s
        assert "Nothing else writes here yet." not in s
    for a in (notes_answers("none"), notes_answers(None)):
        assert "Notes shows what has been confirmed. Nothing else writes here yet." in run_notes(a)["screen"]


def test_typing_in_the_paste_box_does_not_redraw_the_box():
    a = notes_answers("key")
    t = lambda v: {"input": {"attrs": {"data-nt-f": "paste"}, "value": v, "tag": "TEXTAREA"}}
    mark = {"eval": "(document.getElementById('scr').kids.mark = 1, 1)"}
    check = {"eval": "document.getElementById('scr').kids.mark || 0"}
    out = run_notes(a, steps=[mark, t("nihon"), t("nihongo"), check, {"fire": 5000}, check])
    vals = out["values"]
    assert vals[-2] == 1 and vals[-1] == 1                    # the screen's children were never thrown away
    assert re.search(r'<span class="btn sm" data-nt="send">', out["steps"][2]["screen"])   # Send is on
    out = run_notes(a, steps=[t("x"), t("")])
    assert re.search(r'<span class="btn sm off" data-nt="send">', out["screen"])


def test_no_errors_in_the_fix_round():
    assert run_new(saved("ready", version="version-jonathan-older"))["errors"] == []


def test_merged_numbers_in_one_highlight_run_in_ascending_order():
    sug = suggestion(parts=[{"part": "choice-bgs", "keep": False, "drop_reason": "x", "quote": "saver goes too"},
                            {"part": "choice-acct", "keep": True, "drop_reason": "", "quote": "the saver goes"},
                            {"part": "choice-link", "keep": True, "drop_reason": "", "quote": ""},
                            {"part": "choice-pins", "keep": True, "drop_reason": "", "quote": ""}],
                     new_parts=[])
    left = run_new(saved("ready", suggestion=sug))["screen"].split('<div class="np-r nw-r">')[0]
    assert '<span class="hl">the saver goes too</span> <span class="ref">1</span> <span class="ref">2</span>' in left
