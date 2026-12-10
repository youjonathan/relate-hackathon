"""New change opened from a question or a pick Talk drafted (#/new/question/<draft id>), through the New change screen's
driver (tests/test_screen_new.py) on made-up answers in the shape of GET /api/drafts/<id>."""
import json

from test_screen_new import answers, click, run
from talkscreen_util import TID, text
from test_screen_suggested import new_spec, run_new, saved
from test_pageserver import run_app

DRAFT_ID = "version-jonathan-aaaa1111"
ROUTE = "#/new/question/" + DRAFT_ID
URL = "/api/drafts/" + DRAFT_ID
STATEMENT = json.dumps({"what": "change of mind", "person": "jonathan", "version": DRAFT_ID,
                        "sentence": "Keyboard row is the way you paste a copy", "reason": "The team's best call, picked in Talk",
                        "picks": ["question-1|option-2|Keyboard row|"]})
DRAFT = {"id": DRAFT_ID, "statement": STATEMENT, "person": "jonathan", "sentence": "Keyboard row is the way you paste a copy",
         "reason": "The team's best call, picked in Talk", "replaces": [], "idea": "Clipboard"}


def spec(**over):
    a = answers()
    a[URL] = DRAFT
    s = {"hash": ROUTE, "answers": a, "steps": []}
    s.update(over)
    return s


def test_the_drafted_pick_is_shown_in_plain_words_with_a_confirm_button(tmp_path):
    on = spec()
    on["answers"]["/api/switches"] = {"talk": True}
    s = run(on, tmp_path)["screen"]
    t = text(s)
    assert "Drafted in Talk" in t and "Keyboard row is the way you paste a copy" in t and "Picks: Keyboard row" in t
    assert 'data-nw="qd-confirm"' in s and "Review and confirm" not in s


def test_confirm_goes_through_the_desktop_confirm_and_then_to_the_graph(tmp_path):
    out = run(spec(desktop={"ok": True, "outcome": {"ok": True, "outcome": "accepted"}}, steps=[click("qd-confirm")]), tmp_path)
    assert out["confirms"] == [{"id": DRAFT_ID, "shown": STATEMENT}] and out["hash"] == "#/graph"


def test_a_refused_confirm_stays_with_its_reason(tmp_path):
    out = run(spec(desktop={"ok": False, "reason": "Not confirmed: you pressed Cancel."}, steps=[click("qd-confirm")]), tmp_path)
    assert "Not confirmed: you pressed Cancel." in out["screen"] and out["hash"] == ROUTE


def test_a_draft_that_is_not_there_says_so(tmp_path):
    a = answers()
    out = run({"hash": ROUTE, "answers": a, "steps": []}, tmp_path)
    assert "That draft is not here." in out["screen"] and 'data-nw="qd-confirm"' not in out["screen"]


def test_with_the_talk_switch_off_the_drafted_question_page_names_no_talk(tmp_path):
    a = spec()
    a["answers"]["/api/switches"] = {"talk": False}
    off = run(a, tmp_path)["screen"]
    assert "Drafted in Talk" not in text(off) and "Drafted question" in text(off) and 'data-nw="qd-confirm"' in off
    a["answers"]["/api/switches"] = {"talk": True}
    assert "Drafted in Talk" in text(run(a, tmp_path)["screen"])


# ---- New change, for a suggestion Talk drafted ----
def test_new_change_for_a_talk_suggestion_says_it_was_written_from_talk_and_goes_back_to_talk():
    spec = new_spec(saved("ready", kind="talk", turn=TID))
    spec["answers"]["/api/switches"] = {"talk": True}
    right = run_app(spec, "screen-new.js")["screen"].split('<div class="np-r nw-r">')[1]
    assert "Written from what you asked in Talk. It can be wrong: check each line." in right
    assert 'data-go="#/talk"' in right and "Back to Talk" in right
    assert "Edit what I pasted" not in right and "Written from what you pasted" not in right


def test_a_notes_suggestions_heading_is_unchanged():
    right = run_new(saved("ready"))["screen"].split('<div class="np-r nw-r">')[1]
    assert "Written from what you pasted. It can be wrong: check each line." in right
    assert 'data-nw="sg-edit">Edit what I pasted' in right and "Back to Talk" not in right and "Written from what you asked" not in right


def test_with_the_talk_switch_off_a_talk_suggestion_names_no_talk_and_links_to_none():
    spec = new_spec(saved("ready", kind="talk", turn=TID))
    spec["answers"]["/api/switches"] = {"talk": False}
    right = run_app(spec, "screen-new.js")["screen"].split('<div class="np-r nw-r">')[1]
    assert "Back to Talk" not in right and 'data-go="#/talk"' not in right and "Written from what you asked in Talk" not in right
    assert "Suggested change" in right
