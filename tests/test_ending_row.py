"""Ending a confirmed listing in the app (docs/listed-helpers.md, "Ending a listing"; docs/app-screens.md, the AI helpers
panel). The server side runs against a real `up` and a real page server (as tests/test_listing_row.py does); the screen
runs in node (tests/js/app_harness.cjs).

Every passkey is a software passkey, so these tests show the checks work, not that a real passkey protects anyone."""

import copy
import json
import re
from pathlib import Path

import pytest

import test_screen_helpers as hp
from gatekeeper.event import build_ending
from test_app_writes import Page, App, free_port, world, app  # noqa: F401  (world and app are fixtures)
from test_always_on import ups, wait_for  # noqa: F401
from test_changes import JONATHAN
from test_listing_row import AGENT, WORK, helper_rows, listings, put_draft

ENDING_ID = "ending-" + AGENT


def listed_app(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[0])
    app.signed(AGENT)
    wait_for(lambda: "jonathan-opencode" in helper_rows(app.page), "the listed helper")
    return parts


# ---- the server ------------------------------------------------------------------------------------------

def test_the_listing_person_makes_the_ending_draft_and_confirms_it_as_any_person_draft_is(app):
    listed_app(app)
    log_before = (app.world.laptop / "changes.jsonl").read_bytes()
    status, answer = app.page.post(f"/api/listings/{AGENT}/end")
    assert status == 201 and answer["id"] == ENDING_ID and answer["statement"] == build_ending(JONATHAN, "laptop", AGENT), answer
    assert (Path(app.world.laptop) / "drafts" / f"{ENDING_ID}.json").exists()
    assert (app.world.laptop / "changes.jsonl").read_bytes() == log_before         # a draft records nothing
    assert helper_rows(app.page)["jonathan-opencode"]["ended"] is None
    again = app.page.post(f"/api/listings/{AGENT}/end")                             # pressing twice is the same draft
    assert again[0] == 201 and again[1]["statement"] == answer["statement"]
    shown = app.confirm(ENDING_ID)                                                  # /challenge: the exact text to confirm
    assert shown["statement"] == answer["statement"] and shown["person"] == JONATHAN
    assert app.signed(ENDING_ID)["outcome"] == "accepted"                           # /sign
    wait_for(lambda: helper_rows(app.page)["jonathan-opencode"]["ended"] is not None, "the ending on /api/helpers")
    row = helper_rows(app.page)["jonathan-opencode"]
    assert row["ended"]["by"] == JONATHAN and row["ended"]["at"].endswith("Z")
    assert listings(app.page) == []                                                 # the draft file is no pending listing
    changes = app.page.get("/api/drafts")[1]
    assert ENDING_ID not in [d["id"] for d in changes["drafts"]]                    # nor a change draft


def test_only_the_listing_person_can_end_it_a_page_without_a_person_is_refused_and_nothing_is_recorded(app, world):
    listed_app(app)
    log_before = (app.world.laptop / "changes.jsonl").read_bytes()
    other = Page(world.laptop, free_port(), person="matthew")
    try:
        status, answer = other.post(f"/api/listings/{AGENT}/end")
        assert status == 409 and answer["reason"] == "This listing was made by Jonathan, so only Jonathan can end it; Matthew is the person on this laptop.", answer
    finally:
        other.stop()
    nobody = Page(world.laptop, free_port(), person=None)
    try:
        status, answer = nobody.post(f"/api/listings/{AGENT}/end")
        assert status == 503 and "--person" in answer["reason"], answer
    finally:
        nobody.stop()
    assert app.page.post("/api/listings/agent-laptop-listednope/end") == (404, {"ok": False, "reason": "This listing was dropped, so there is nothing to end."})
    assert app.page.post("/api/listings/agent-laptop-0123456789abcdef/end")[0] == 404
    assert not (Path(world.laptop) / "drafts" / f"{ENDING_ID}.json").exists()
    assert (app.world.laptop / "changes.jsonl").read_bytes() == log_before
    assert helper_rows(app.page)["jonathan-opencode"]["ended"] is None


def test_a_listing_that_has_ended_cannot_be_ended_again_and_the_name_can_be_listed_again(app):
    parts = listed_app(app)
    app.page.post(f"/api/listings/{AGENT}/end")
    app.signed(ENDING_ID)
    wait_for(lambda: helper_rows(app.page)["jonathan-opencode"]["ended"] is not None, "the ending")
    status, answer = app.page.post(f"/api/listings/{AGENT}/end")
    assert status == 409 and answer["reason"] == "This listing has already ended.", answer
    other = "agent-laptop-listed99999999"
    put_draft(app.world, parts[0], agent=other, work="work-laptop-listed2")
    assert listings(app.page)[0]["problem"] is None                                 # the name is free again
    assert app.signed(other)["outcome"] == "accepted"
    wait_for(lambda: len([h for h in app.page.get("/api/helpers")[1]["helpers"] if h["name"] == "jonathan-opencode"]) == 2, "two helpers of the name")


def test_the_refused_listing_row_and_the_challenge_tell_the_person_what_to_do(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[1])
    app.signed(AGENT)
    wait_for(lambda: "jonathan-opencode" in helper_rows(app.page), "the first listing")
    other = "agent-laptop-listed99999999"
    put_draft(app.world, parts[1], agent=other, work="work-laptop-listed2")
    words = ("This cannot be confirmed now: a helper named jonathan-opencode is already here. "
             "Drop this listing and list it again under another name.")
    assert listings(app.page)[0]["problem"] + "." == words.split("now: ")[1]
    status, answer = app.page.post(f"/api/drafts/{other}/challenge")
    assert status == 409 and answer["reason"] == words, answer


def test_ending_says_why_a_waiting_a_dropped_and_a_not_listed_helper_cannot_be_ended(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[0])
    status, answer = app.page.post(f"/api/listings/{AGENT}/end")                   # a draft nobody has confirmed
    assert status == 409 and answer["reason"] == "This listing is still waiting to be confirmed, so it cannot be ended. Drop it instead.", answer
    assert app.page.post(f"/api/drafts/{AGENT}/drop")[0] == 200
    status, answer = app.page.post(f"/api/listings/{AGENT}/end")                   # the draft is gone and the graph never held it
    assert status == 404 and answer["reason"] == "This listing was dropped, so there is nothing to end.", answer
    ordinary = [h["id"] for h in app.page.get("/api/helpers")[1]["helpers"] if not h.get("listed_by")]
    if ordinary:                                                                    # an ordinary helper is no listed helper
        status, answer = app.page.post(f"/api/listings/{ordinary[0]}/end")
        assert status == 404 and answer["reason"] == "There is no listed helper with this name.", answer


# ---- the screen ------------------------------------------------------------------------------------------

LISTED_AT, ENDED_AT = "2026-11-28T11:00:07Z", "2026-11-28T11:20:00Z"
META = {"display-name": "All-Nighter"}


def listed_helper(ended=None):
    h = hp.helper(AGENT, "jonathan-opencode", "opencode", "jonathan", "jonathan", ["Laptop link"])
    h["listed_by"], h["ended"] = "jonathan", ended
    h["works"][0]["at"] = LISTED_AT
    h["heard"] = [{"version": hp.VER, "heard": False, "at": None}]
    return h


def screen(ended=None, out=False, hash_="#/helpers/" + AGENT, steps=None, extra=None, mine=True):
    helpers = [h for h in copy.deepcopy(hp.HELPERS) if h["id"] != "agent-jonathan-opencode"] + [listed_helper(ended)]
    if not mine:
        helpers[-1]["person"] = "matthew"
    s = dict(hp.spec(helpers=helpers), meta=META, hash=hash_)
    if out:                                         # a change signed after the ending: the page server leaves the helper out of its answers
        answers = copy.deepcopy(s["answers"])
        g = answers["/api/graph?version=" + hp.VER]
        g["paths"] = [p for p in g["paths"] if p["helper"] != AGENT]
        c = answers["/api/changes/" + hp.VER]
        c["helpers"] = [x for x in c["helpers"] if x["id"] != AGENT]
        s["answers"] = answers
    s["answers"] = dict(s["answers"], **(extra or {}))
    if steps:
        s["steps"] = steps
    return hp.go(s)


def panel_text(out):
    return re.sub(r"\s+", " ", hp.text(hp.panel(out) or ""))


def test_the_panel_of_a_listed_helper_has_the_listing_time_and_an_end_button():
    out = screen()
    t = panel_text(out)
    assert "Listed by Jonathan at 11:00" in t and "Listed Listed by" not in t          # the row "Listed" holds "by Jonathan at 11:00"
    assert "End this listing" in t and f'data-hp-end="{AGENT}"' in out["screen"] and "data-hp-end-yes" not in out["screen"]
    assert "sign" not in t.lower()


def test_only_the_person_who_listed_it_sees_the_button():
    assert "End this listing" not in screen(mine=False)["screen"]
    assert "End this listing" not in screen(hash_="#/helpers/agent-emma-claude1")["screen"]


def test_pressing_it_asks_once_and_keep_it_goes_back():
    out = screen(steps=[{"click": {"attrs": {"data-hp-end": AGENT}}}])
    t = panel_text({"screen": out["steps"][-1]["screen"]})
    assert ("End the listing of jonathan-opencode? Changes made after this leave it out of their counts. "
            "Earlier changes keep saying it could not hear. End this listing Keep it") in t
    assert out["posted"] == [] and "sign" not in t.lower()
    back = screen(steps=[{"click": {"attrs": {"data-hp-end": AGENT}}}, {"click": {"attrs": {"data-hp-end-no": AGENT}}}])
    assert "Keep it" not in back["steps"][-1]["screen"] and "End this listing" in back["steps"][-1]["screen"]


def test_the_confirm_makes_the_draft_and_goes_through_the_draft_confirm_step():
    reason = "This cannot be confirmed now: something."
    extra = {f"/api/listings/{AGENT}/end": {"$status": 201, "$body": {"ok": True, "id": ENDING_ID, "statement": '{"what":"end-listing"}'}},
             f"/api/drafts/{ENDING_ID}/challenge": {"$status": 409, "$body": {"ok": False, "reason": reason}}}
    out = screen(steps=[{"click": {"attrs": {"data-hp-end": AGENT}}}, {"click": {"attrs": {"data-hp-end-yes": AGENT}}}], extra=extra)
    assert [p["path"] for p in out["posted"]] == [f"/api/listings/{AGENT}/end", f"/api/drafts/{ENDING_ID}/challenge"]
    assert reason in hp.text(out["steps"][-1]["screen"])


def test_the_server_refusing_to_make_the_draft_is_said_in_its_words():
    extra = {f"/api/listings/{AGENT}/end": {"$status": 409, "$body": {"ok": False, "reason": "This listing has already ended."}}}
    out = screen(steps=[{"click": {"attrs": {"data-hp-end": AGENT}}}, {"click": {"attrs": {"data-hp-end-yes": AGENT}}}], extra=extra)
    assert [p["path"] for p in out["posted"]] == [f"/api/listings/{AGENT}/end"]
    assert "This listing has already ended." in hp.text(out["steps"][-1]["screen"])


def test_an_ended_listing_looks_like_a_part_that_is_gone_with_the_dashed_grey_pill_and_a_timeline_line():
    ended = {"by": "jonathan", "at": ENDED_AT, "out_of": [hp.VER]}
    out = screen(ended, out=True)
    row = [r for r in re.findall(r'<div class="tr h6 hp-row[^"]*"[^>]*>.*?</div>(?=<div class="(?:tr|thd)|</div>)', out["screen"], re.S) if "jonathan-opencode" in r][0]
    assert "pr-gone" in row and 'class="pill soon"' in row and "Listing ended" in row
    assert "Jonathan ended this listing at 11:20." in re.sub(r"\s+", " ", hp.text(row))
    t = panel_text(out)
    assert "Jonathan ended this listing at 11:20. Changes made after that do not count it." in t
    assert "11:20 Listing ended by Jonathan." in t
    assert "End this listing" not in out["screen"] and "Cannot hear" not in panel_text(out)
    assert "cannot hear" not in hp.text(out["screen"])


def test_the_lead_counts_follow_the_change_and_not_the_helper():
    ended = {"by": "jonathan", "at": ENDED_AT, "out_of": [hp.VER]}
    after = hp.text(screen(ended, out=True)["screen"])
    assert "1 cannot hear" not in after and "AI helpers have heard it" in after
    before = hp.text(screen({"by": "jonathan", "at": ENDED_AT, "out_of": []})["screen"])
    assert "Jonathan ended this listing at 11:20." in before                       # ended, and the change still counts it
    assert re.search(r"\d of 5 AI helpers have heard it", before)


def _row_of(out):
    return [r for r in re.findall(r'<div class="tr h6 hp-row[^"]*"[^>]*>.*?</div>(?=<div class="(?:tr|thd)|</div>)', out["screen"], re.S) if "jonathan-opencode" in r][0]


def test_a_change_signed_before_the_ending_keeps_cannot_hear_in_row_and_panel_and_adds_the_ended_line():
    out = screen({"by": "jonathan", "at": ENDED_AT, "out_of": []})             # ended, but this change was signed before it
    row = _row_of(out)
    assert "Cannot hear" in hp.text(row) and "pr-gone" not in row and "Listing ended" not in hp.text(row)
    assert "Jonathan ended this listing at 11:20." in re.sub(r"\s+", " ", hp.text(row))
    t = panel_text(out)
    assert "Cannot hear" in t and "Jonathan ended this listing at 11:20." in t and "Listing ended" not in t.replace("Listing ended by", "")
    assert "Changes made after that do not count it." not in t
    assert "by Jonathan at" in t and ", ended at 11:20" in t


def test_a_change_signed_after_the_ending_shows_the_ended_pill_and_no_cannot_hear():
    out = screen({"by": "jonathan", "at": ENDED_AT, "out_of": [hp.VER]}, out=True)
    assert "Listing ended" in hp.text(_row_of(out)) and "Cannot hear" not in hp.text(_row_of(out))
    assert "Cannot hear" not in panel_text(out)
    assert "ended at 11:20" in panel_text(out)


def test_the_panel_timeline_goes_by_time_so_a_line_after_the_ending_comes_after_it():
    late = re.sub(r"\s+", " ", panel_text(screen({"by": "jonathan", "at": ENDED_AT, "out_of": []})))       # ended 11:20, change 11:02
    assert late.index("11:02 The change was confirmed.") < late.index("11:20 Listing ended by Jonathan.")
    early = re.sub(r"\s+", " ", panel_text(screen({"by": "jonathan", "at": "2026-11-28T11:00:30Z", "out_of": []})))   # ended 11:00, change 11:02
    assert early.index("11:00 Listing ended by Jonathan.") < early.index("11:02 The change was confirmed.")


def test_the_refused_listing_row_says_what_to_do():
    why = "a helper named jonathan-opencode is already here. Drop this listing and list it again under another name"
    row = {"id": AGENT, "name": "jonathan-opencode", "program": "opencode", "task": "Laptop link", "part": "p", "part_title": "Laptop link",
           "laptop": "jonathan-laptop", "person": "jonathan", "statement": "{}", "problem": why}
    s = dict(hp.spec(), meta=META)
    s["answers"] = dict(s["answers"], **{"/api/listings": {"listings": [row]}, "/api/passkey": {"state": "passkey"}})
    assert ("This cannot be confirmed now: a helper named jonathan-opencode is already here. "
            "Drop this listing and list it again under another name.") in re.sub(r"\s+", " ", hp.text(hp.go(s)["screen"]))
