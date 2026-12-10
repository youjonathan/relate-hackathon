"""A listing waiting to be confirmed (docs/listed-helpers.md, "Confirming a listing in the app"): the draft the
`list-helper` command writes is one row on the AI helpers screen with Confirm and Drop. The server side runs against a
real `up` and a real page server (as tests/test_app_writes.py does); the screen runs in node (tests/js/app_harness.cjs).

Every passkey is a software passkey, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import re
from pathlib import Path

import pytest

import test_screen_helpers as hp
from gatekeeper.event import build_listing
from test_app_writes import Page, App, free_port, world, app  # noqa: F401  (world and app are fixtures)
from test_always_on import ups, wait_for  # noqa: F401
from test_changes import JONATHAN
from test_pageserver import run_app

AGENT, WORK = "agent-laptop-listed0a1b2c3d", "work-laptop-listed1"


def put_draft(world, part, agent=AGENT, work=WORK, name="jonathan-opencode", program="opencode", person=JONATHAN):
    text = build_listing(person, "laptop", agent, name, program, work, "Laptop link", part)
    folder = Path(world.laptop) / "drafts"
    folder.mkdir(exist_ok=True)
    (folder / f"{agent}.json").write_text(json.dumps({"statement": text}, indent=2) + "\n", encoding="utf-8")
    return text


def listings(page):
    status, answer = page.get("/api/listings")
    assert status == 200, answer
    return answer["listings"]


def helper_rows(page):
    return {h["name"]: h for h in page.get("/api/helpers")[1]["helpers"]}


# ---- the server ------------------------------------------------------------------------------------------

def test_a_draft_on_disk_does_nothing_until_a_person_confirms_it(app):
    _, parts = app.first_signed()
    text = put_draft(app.world, parts[0])
    log_before = (app.world.laptop / "changes.jsonl").read_bytes()
    rows = listings(app.page)
    assert len(rows) == 1 and rows[0]["problem"] is None and rows[0]["statement"] == text
    assert {k: rows[0][k] for k in ("id", "name", "program", "task", "part", "laptop", "person")} == {
        "id": AGENT, "name": "jonathan-opencode", "program": "opencode", "task": "Laptop link", "part": parts[0],
        "laptop": "laptop", "person": JONATHAN}
    assert rows[0]["part_title"] == "Background saver"
    assert "jonathan-opencode" not in helper_rows(app.page)       # nothing is recorded: no helper, no log line
    assert (app.world.laptop / "changes.jsonl").read_bytes() == log_before


def test_confirming_it_records_the_listing_and_the_row_goes(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[0])
    assert app.signed(AGENT)["outcome"] == "accepted"
    wait_for(lambda: "jonathan-opencode" in helper_rows(app.page), "the listed helper on /api/helpers")
    row = helper_rows(app.page)["jonathan-opencode"]
    assert row["listed_by"] == JONATHAN and row["tool"] == "opencode"
    assert listings(app.page) == []


def test_a_draft_whose_part_has_left_the_plan_cannot_be_confirmed_and_says_why(app):
    v1, parts = app.first_signed()
    v2, _ = app.second_draft(v1, parts)      # version 2 drops parts[0]
    app.signed(v2)
    wait_for(lambda: v2 in app.change_ids(), "version 2")
    put_draft(app.world, parts[0])
    rows = listings(app.page)
    assert len(rows) == 1 and "is not in the current version, so a task cannot be listed under it" in rows[0]["problem"]
    assert "Background saver" in rows[0]["problem"]
    status, answer = app.page.post(f"/api/drafts/{AGENT}/challenge")
    assert status == 409 and "not in the current version" in answer["reason"], answer
    assert "jonathan-opencode" not in helper_rows(app.page)


def test_a_draft_whose_name_is_taken_by_then_cannot_be_confirmed(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[1])
    app.signed(AGENT)
    wait_for(lambda: "jonathan-opencode" in helper_rows(app.page), "the first listing")
    other = "agent-laptop-listed99999999"
    put_draft(app.world, parts[1], agent=other, work="work-laptop-listed2")
    rows = listings(app.page)
    assert [r["id"] for r in rows] == [other]
    assert "a helper named jonathan-opencode is already here. Drop this listing and list it again under another name" in rows[0]["problem"]
    status, answer = app.page.post(f"/api/drafts/{other}/challenge")
    assert status == 409 and "already here" in answer["reason"], answer


def test_a_listing_for_another_person_is_not_confirmable_on_this_laptop(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[0], person="matthew")
    rows = listings(app.page)
    assert "only Matthew can confirm it here" in rows[0]["problem"] and "Jonathan is the person" in rows[0]["problem"]
    status, answer = app.page.post(f"/api/drafts/{AGENT}/challenge")   # the refusal reads as the row does
    assert status == 409 and answer["reason"] == "This cannot be confirmed now: " + rows[0]["problem"] + ".", answer


def test_the_refusal_for_a_draft_that_no_longer_fits_says_the_rows_words(app):
    v1, parts = app.first_signed()
    v2, _ = app.second_draft(v1, parts)
    app.signed(v2)
    wait_for(lambda: v2 in app.change_ids(), "version 2")
    put_draft(app.world, parts[0])
    row = listings(app.page)[0]
    status, answer = app.page.post(f"/api/drafts/{AGENT}/challenge")
    assert status == 409 and answer["reason"] == "This cannot be confirmed now: " + row["problem"] + ".", answer


def test_only_the_person_a_draft_names_can_drop_it(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[0], person="matthew")
    status, answer = app.page.post(f"/api/drafts/{AGENT}/drop")
    assert status == 409 and "only Matthew can drop it here" in answer["reason"], answer
    assert (Path(app.world.laptop) / "drafts" / f"{AGENT}.json").exists()


def test_a_page_server_without_a_person_cannot_drop_a_listing(app, world):
    _, parts = app.first_signed()
    put_draft(app.world, parts[0])
    page = Page(world.laptop, free_port(), person=None)
    try:
        status, answer = page.post(f"/api/drafts/{AGENT}/drop")
        assert status == 503 and "--person" in answer["reason"], answer
        assert page.post("/api/drafts", {"idea_title": "x", "sentence": "s"})[0] == 503   # as the other draft routes
    finally:
        page.stop()
    assert (Path(world.laptop) / "drafts" / f"{AGENT}.json").exists()


def test_dropping_removes_only_the_draft(app):
    v1, parts = app.first_signed()
    put_draft(app.world, parts[0])
    draft, _ = app.draft(replaces=v1, goes=[parts[0]], sentence="s", reason="r", add=["Keyboard row"])   # a change draft stays
    log_before = (app.world.laptop / "changes.jsonl").read_bytes()
    status, answer = app.page.post(f"/api/drafts/{AGENT}/drop")
    assert status == 200 and answer["ok"] and "nothing was recorded" in answer["note"], answer
    assert not (Path(app.world.laptop) / "drafts" / f"{AGENT}.json").exists() and listings(app.page) == []
    assert (Path(app.world.laptop) / "drafts" / f"{draft}.json").exists()
    assert (app.world.laptop / "changes.jsonl").read_bytes() == log_before
    assert app.page.post(f"/api/drafts/{AGENT}/drop")[0] == 404
    assert app.page.post(f"/api/drafts/{draft}/drop")[0] == 404      # a change draft is not dropped here


def test_a_confirmed_listing_cannot_be_dropped_or_ended_here(app):
    _, parts = app.first_signed()
    put_draft(app.world, parts[0])
    app.signed(AGENT)
    wait_for(lambda: "jonathan-opencode" in helper_rows(app.page), "the listed helper")
    app.page.post(f"/api/drafts/{AGENT}/drop")          # only the leftover draft file goes
    assert "jonathan-opencode" in helper_rows(app.page)


# ---- the screen ------------------------------------------------------------------------------------------

ROW = {"id": AGENT, "name": "jonathan-opencode", "program": "opencode", "task": "Laptop link", "part": "choice-laptop-rem",
       "part_title": "Laptop link", "laptop": "jonathan-laptop", "person": "jonathan", "statement": '{"what":"list-helper"}', "problem": None}
META = {"display-name": "All-Nighter"}


def screen(row=None, steps=None, extra=None):
    answers = {"/api/listings": {"listings": [dict(ROW, **(row or {}))]}, "/api/passkey": {"state": "passkey"}}
    answers.update(extra or {})
    s = dict(hp.spec(), meta=META)
    s["answers"] = dict(s["answers"], **answers)
    if steps:
        s["steps"] = steps
    return hp.go(s)


def test_the_row_says_what_will_be_recorded_with_a_confirm_button_and_never_the_word_sign():
    out = screen()
    t = re.sub(r"\s+", " ", hp.text(out["screen"]))
    assert ("Listing of jonathan-opencode waiting for Jonathan Confirming records that Jonathan lists jonathan-opencode (OpenCode) with the task "
            "“Laptop link” under the part “Laptop link”, on the laptop jonathan-laptop. "
            "It is listed, so All-Nighter cannot tell it about changes. Nothing is recorded until it is confirmed. Confirm Drop") in t
    row = t[t.index("Listing of"):t.index("Confirm Drop") + len("Confirm Drop")]
    assert "sign" not in row.lower() and f'data-hp-confirm="{AGENT}"' in out["screen"] and f'data-hp-drop="{AGENT}"' in out["screen"]


def test_no_listing_means_no_row():
    out = hp.go(dict(hp.spec(), meta=META))
    assert "Confirm" not in out["screen"] and "hp-pend" not in out["screen"]


def test_a_listing_that_no_longer_fits_has_no_confirm_and_says_why():
    why = "part “Laptop link” is not in the current version, so a task cannot be listed under it"
    out = screen({"problem": why})
    t = re.sub(r"\s+", " ", hp.text(out["screen"]))
    assert "This cannot be confirmed now: " + why + "." in t
    assert "data-hp-confirm" not in out["screen"] and ">Confirm<" not in out["screen"] and "data-hp-drop" in out["screen"]


def test_confirm_goes_through_the_draft_confirm_step_and_shows_a_refusal_in_plain_words():
    reason = "a helper named jonathan-opencode is already here. Drop this listing and list it again under another name"
    out = screen(steps=[{"click": {"attrs": {"data-hp-confirm": AGENT}}}],
                 extra={f"/api/drafts/{AGENT}/challenge": {"$status": 409, "$body": {"ok": False, "reason": reason}}})
    assert [p["path"] for p in out["posted"]] == [f"/api/drafts/{AGENT}/challenge"]
    assert reason in hp.text(out["steps"][-1]["screen"])


def test_drop_posts_to_the_drop_address_and_the_row_goes():
    out = screen(steps=[{"click": {"attrs": {"data-hp-drop": AGENT}}}],
                 extra={f"/api/drafts/{AGENT}/drop": {"ok": True}, "/api/listings": [{"listings": [ROW]}, {"listings": []}]})
    assert [p["path"] for p in out["posted"]] == [f"/api/drafts/{AGENT}/drop"]
    assert "Confirm" not in out["steps"][-1]["screen"]


def test_the_pending_row_shows_the_laptop_the_rest_of_the_screen_uses():
    copies = {"copy": "jonathan-replay", "replay_of": "jonathan", "served_at": hp.NOW, "own_records": 0, "person": "jonathan",
              "others": [{"copy": "jonathan-replay", "newest_record_at": hp.NOW, "last_received_at": hp.NOW}]}
    out = screen({"laptop": "jonathan-replay"}, extra={"/api/copies": copies})
    t = re.sub(r"\s+", " ", hp.text(out["screen"]))
    assert "on the laptop jonathan." in t and "jonathan-replay" not in t
