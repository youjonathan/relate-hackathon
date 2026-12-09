"""The Product screen (src/gatekeeper/app/screen-product.js), run in node through tests/js/app_harness.cjs
with made-up answers shaped like the real ones and holding the saved example's own values."""

import json
import re
from copy import deepcopy

from test_pageserver import ROOT, run_app

SCREEN = "screen-product.js"
V1, V2 = "version-maya-1", "version-maya-2"

PARTS_V1 = ["calendarview", "dragtoswap", "googlesignin", "reminders", "dashboard", "shiftmatching", "groundwork"]
NAMES = {"calendarview": "Calendar view", "dragtoswap": "Drag-to-swap", "googlesignin": "Google sign-in",
         "reminders": "Reminders", "dashboard": "Dashboard", "shiftmatching": "Shift tables", "groundwork": "Groundwork",
         "texts": "Texts"}


def cid(k):
    return "choice-maya-" + k


def notes(keys, texts):
    return [{"part": cid(k), "name": NAMES[k], "text": texts[k]} for k in keys]


TEXT_V1 = {"calendarview": "Volunteers pick a shift on a calendar.", "dashboard": "Organizers see every shift and who is coming.",
           "dragtoswap": "A volunteer drags a shift onto someone else to swap.", "googlesignin": "Volunteers sign in with a Google account.",
           "groundwork": "The project's setup.", "reminders": "A reminder the day before a shift.",
           "shiftmatching": "Where shifts and sign-ups are kept."}
TEXT_V2 = {"dashboard": "Organizers see every shift and who is coming.", "groundwork": "The project's setup.",
           "reminders": "A text the day before a shift, sent to the volunteer's phone number.",
           "shiftmatching": "Where shifts and sign-ups are kept.",
           "texts": "A volunteer gets a text about an open shift and replies YES to take it."}
PRODUCT_V1 = ("A food bank fills its volunteer shifts in an app. Volunteers sign in with Google and pick shifts on a calendar; "
              "organizers see who is coming on a dashboard.")
PRODUCT_V2 = ("A food bank fills its volunteer shifts by text message. A volunteer gets a text about an open shift and replies YES "
              "to take it; organizers see who is coming on a dashboard.")

VERSION_1 = {"id": V1, "sentence": "Volunteers pick food-bank shifts on a calendar, in an app.", "reason": "", "signer": "maya",
             "at": "2026-11-28T11:00:00Z", "replaces": [], "current": False, "idea": "Shift Match", "idea_id": "idea-maya-shiftapp",
             "idea_forked": False, "product": PRODUCT_V1, "part_notes": notes(sorted(PARTS_V1, key=NAMES.get), TEXT_V1),
             "drop_reasons": []}
VERSION_2 = {"id": V2, "sentence": "Volunteers sign up by text message, not in an app.",
             "reason": "most of their volunteers are over 60 and will not install an app; they answer text messages",
             "signer": "maya", "at": "2026-11-28T11:02:00Z", "replaces": [V1], "current": True, "idea": "Shift Match",
             "idea_id": "idea-maya-shiftapp", "idea_forked": False, "product": PRODUCT_V2,
             "part_notes": notes(["dashboard", "groundwork", "reminders", "shiftmatching", "texts"], TEXT_V2),
             "drop_reasons": [
                 {"part": cid("calendarview"), "name": "Calendar view", "words": "The calendar goes too",
                  "reason": "Volunteers no longer use an app, so there is no calendar to pick from."},
                 {"part": cid("dragtoswap"), "name": "Drag-to-swap", "words": "", "reason": "Dropped with Calendar view."},
                 {"part": cid("googlesignin"), "name": "Google sign-in", "words": "we don't need Google sign-in at all",
                  "reason": "Volunteers are known by their phone number now."}]}

ITEMS = [{"id": cid(k), "kind": "Choice", "name": NAMES[k]} for k in list(NAMES)]
LINKS_PART_OF = [{"from": cid(k), "to": V1, "link": "PART_OF"} for k in PARTS_V1 if k != "dragtoswap"] + [
    {"from": cid("dragtoswap"), "to": cid("calendarview"), "link": "PART_OF"}] + [
    {"from": cid(k), "to": V2, "link": "PART_OF"} for k in ["dashboard", "groundwork", "reminders", "shiftmatching", "texts"]]
PARTS_AFTER = {cid("groundwork"): "kept", cid("reminders"): "kept", cid("texts"): "new", cid("dashboard"): "kept",
               cid("shiftmatching"): "kept", cid("googlesignin"): "dropped", cid("dragtoswap"): "dropped",
               cid("calendarview"): "dropped"}

# helper id, name, tool, laptop, works [(work id, title, at, part key)], last seen
HELPERS = [("agent-maya-opencode", "maya-opencode", "opencode", "maya", [("work-maya-reminders", "Reminders", "11:00:09", "reminders")], "11:02:07"),
           ("agent-priya-claude1", "priya-claude", "claude-code", "priya", [("work-priya-dragtoswap", "Drag-to-swap", "11:00:10", "dragtoswap")], "11:02:07"),
           ("agent-priya-claude2", "priya-claude-2", "claude-code", "priya", [("work-priya-dashboard", "Dashboard", "11:00:32", "dashboard")], "11:02:07"),
           ("agent-theo-codex1", "theo-codex-1", "codex", "theo", [("work-theo-googlesignin", "Google sign-in", "11:00:09", "googlesignin")], "10:58:20"),
           ("agent-theo-codex2", "theo-codex-2", "codex", "theo", [("work-theo-shiftmatching", "Shift tables", "11:00:23", "shiftmatching")], "11:02:07")]
ANSWER = {"agent-maya-opencode": "warning", "agent-priya-claude1": "stop", "agent-priya-claude2": "warning",
          "agent-theo-codex1": "stop", "agent-theo-codex2": "carry on"}


def iso(t):
    return "2026-11-28T" + t + "Z"


def helper_records(person=None, heard_theo1=False):
    out = []
    for hid, name, tool, laptop, works, seen in HELPERS:
        heard = hid != "agent-theo-codex1" or heard_theo1
        out.append({"id": hid, "name": name, "tool": tool, "person": person, "laptop": laptop,
                    "works": [{"id": w, "title": t, "at": iso(at), "choices": [{"id": cid(k), "title": NAMES[k]}]} for w, t, at, k in works],
                    "heard": [{"version": V2, "heard": heard, "at": iso("11:02:07") if heard else None}],
                    "last_seen": iso(seen) if seen else None})
    return out


def paths(heard_theo1=False):
    out = []
    for hid, name, tool, laptop, works, seen in HELPERS:
        heard = hid != "agent-theo-codex1" or heard_theo1
        out.append({"helper": hid, "name": name, "answer": ANSWER[hid] if heard else None, "lit": heard,
                    "heard_at": iso("11:02:07") if heard else None,
                    "path": {"items": [{"id": V2, "kind": "Version", "name": V2}, {"id": hid, "kind": "Agent", "name": name}], "links": []}})
    return out


OPENING = "Maya changed the plan: Google sign-in is dropped."


def sorting(heard_theo1=False):
    return {"version": V2, "opening": {"agent-theo-codex1": OPENING}, "helpers": [
        {"id": hid, "name": name, "answer": ANSWER[hid], "heard": hid != "agent-theo-codex1" or heard_theo1,
         "works": [{"id": w, "title": t, "answer": ANSWER[hid], "choices": [{"id": cid(k), "title": NAMES[k]}]} for w, t, at, k in works]}
        for hid, name, tool, laptop, works, seen in HELPERS]}


def copies(session_now="11:03:00", newest="11:02:48", person="maya"):
    return {"copy": "maya-replay", "replay_of": "maya", "kinds": "team", "served_at": iso(session_now), "own_records": 0,
            "own_newest_at": None, "person": person,
            "others": [{"copy": c, "highest_seq": 9, "records": 9, "newest_record_at": iso(newest), "last_received_at": iso(session_now)}
                       for c in ["maya", "priya", "theo"]]}


def answers_after(heard_theo1=False, **kw):
    """The example after the change: v2 current."""
    v2 = dict(VERSION_2, **kw)
    return {"/api/changes": {"changes": [v2, VERSION_1]},
            "/api/graph?version=" + V2: {"version": V2, "items": ITEMS, "links": LINKS_PART_OF, "parts": PARTS_AFTER,
                                         "paths": paths(heard_theo1)},
            "/api/graph?version=" + V1: {"version": V1, "items": ITEMS, "links": LINKS_PART_OF,
                                         "parts": {cid(k): "new" for k in PARTS_V1}, "paths": []},
            "/api/helpers": {"helpers": helper_records(heard_theo1=heard_theo1)},
            "/api/changes/" + V2: sorting(heard_theo1),
            "/api/copies": copies()}


def answers_first():
    """The example before the change: only version 1, current."""
    v1 = dict(VERSION_1, current=True)
    h = helper_records()
    for rec in h:
        rec["heard"] = [{"version": V1, "heard": True, "at": iso("11:00:09")}]
    return {"/api/changes": {"changes": [v1]},
            "/api/graph?version=" + V1: {"version": V1, "items": ITEMS, "links": LINKS_PART_OF,
                                         "parts": {cid(k): "new" for k in PARTS_V1}, "paths": []},
            "/api/helpers": {"helpers": h}, "/api/changes/" + V1: {"version": V1, "helpers": []},
            "/api/copies": copies("11:01:00", "11:00:40")}


def run(answers, hash="#/product", steps=None):
    spec = {"defaults": False, "answers": answers, "hash": hash}
    if steps:
        spec["steps"] = steps
    out = run_app(spec, SCREEN)
    return out


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def rows_of(html, header):
    """The row elements of the list whose header starts with `header` (to the next header or the end)."""
    start = html.index('<span class="c1">' + header)
    chunk = html[start:]
    nxt = chunk.find('<div class="o1h">', 10)
    chunk = chunk if nxt < 0 else chunk[:nxt]
    return ['<div class="o1 pr-row' + r for r in chunk.split('<div class="o1 pr-row')[1:]]


def names_in(rows):
    return [re.search(r'class="nm"[^>]*>([^<]*)<', r).group(1) for r in rows]


# ---- the screen is built and the frame opens on it ----
def test_the_frame_opens_on_product_and_it_is_built():
    out = run(answers_after(), hash="")
    assert "This screen is not built yet" not in out["screen"]
    assert 'class="ni act" data-go="#/product"' in out["sb"]
    assert out["tb"].count('<span>Product</span>') == 1
    assert "New change" in out["tb"] and 'data-go="#/new"' in out["tb"]
    assert out["errors"] == []


# ---- the statement ----
def test_statement_after_a_change():
    s = run(answers_after())["screen"]
    assert '<div class="ov-name">Shift Match</div>' in s
    assert PRODUCT_V2 in s
    assert re.search(r'As of <span class="lk" data-go="#/change/version-maya-2">the change Maya made at 11:02</span>'
                     r'<span class="tag pr-tag" data-go="#/change/version-maya-2">v2</span>', s)
    assert "write-up" not in s and "Notes" not in s   # the statement leads; the full write-up is on Notes (the side bar)
    assert '<button type="button" class="btn sm" data-go="#/change/version-maya-2">' in s and "See how it came to this version</button>" in s
    # the picture column is left out
    for gone in ["No picture of", "Add a picture", 'class="pic"', 'class="shot"', "added by"]:
        assert gone not in s


def test_statement_for_a_first_version():
    s = run(answers_first())["screen"]
    assert '<div class="ov-name">Shift Match</div>' in s
    assert PRODUCT_V1 in s
    assert re.search(r'As of <span class="lk" data-go="#/change/version-maya-1">the first version, which Maya made at 11:00</span>'
                     r'<span class="tag pr-tag" data-go="#/change/version-maya-1">v1</span>', s)
    assert "See how it came to this version" not in s


def test_a_null_product_leaves_the_sentence_out():
    s = run(answers_after(product=None))["screen"]
    assert "ov-st" not in s and '<div class="ov-name">Shift Match</div>' in s


# ---- In it now ----
def test_in_it_now_after_a_change_rows_order_and_who():
    s = run(answers_after())["screen"]
    now = rows_of(s, "In it now")
    # new first, then the order the team started building (Reminders 11:00:09, Shift tables 11:00:23, Dashboard 11:00:32), unbuilt last
    assert names_in(now) == ["Texts", "Reminders", "Shift tables", "Dashboard", "Groundwork"]
    assert '<span class="c1">In it now<span class="n">5</span></span>' in s
    assert "built by" in s and "who is building it" not in s and "last change" in s
    texts_row, reminders, tables, dashboard, groundwork = now
    assert 'class="mk new"' in texts_row and "No one is building this yet" in texts_row and '<span class="s12 acc">new</span>' in texts_row
    assert "A volunteer gets a text about an open shift…" in texts_row     # cut short at a word
    assert "A text the day before a shift, sent to the…" in reminders
    assert 'class="mk stays"' in reminders
    assert "maya-opencode" in reminders and '<span class="mine">yours</span>' in reminders and '<span class="av">M</span>' in reminders
    # the builder sits beside the part with its program, then what the part is, then the last change
    assert '<span class="pr-hn">maya-opencode</span><span class="pr-pg">OpenCode</span><span class="mine">yours</span>' in reminders
    assert reminders.index('class="nm"') < reminders.index('class="who"') < reminders.index('class="ds"') < reminders.index('class="end"')
    assert '<span class="pr-pg">Codex</span>' in tables and '<span class="pr-pg">Claude Code</span>' in dashboard
    assert '<span class="dot warned"></span>Warned' in reminders
    assert "theo-codex-2" in tables and '<span class="dot go"></span>Carried on' in tables and "yours" not in tables
    assert "priya-claude-2" in dashboard and "Warned" in dashboard
    assert "No one is building this yet" in groundwork and "pill" not in groundwork and "acc" not in groundwork
    assert "The project&#39;s setup." in groundwork


def test_in_it_now_for_a_first_version_has_no_last_change_and_nests():
    s = run(answers_first())["screen"]
    now = rows_of(s, "In it now")
    # by when the team started (a tie by name); Drag-to-swap sits under Calendar view, which counts its start
    assert names_in(now) == ["Google sign-in", "Reminders", "Calendar view", "Drag-to-swap", "Shift tables", "Dashboard", "Groundwork"]
    assert "last change" not in s and "Dropped" not in s
    assert '<span class="c1">In it now<span class="n">7</span></span>' in s
    assert 'class="mk new"' not in s and 'acc">new<' not in s
    drag = [r for r in now if "Drag-to-swap" in r][0]
    assert 'class="o1 pr-row ind' in drag and 'padding-left' not in drag.split('<span class="mk')[0] and 'class="nm" style="padding-left:24px">' in drag   # only the name is indented
    names = names_in(now)
    assert names.index("Drag-to-swap") == names.index("Calendar view") + 1


def test_nesting_and_order_by_what_is_under_a_part():
    out = run(answers_after())
    dropped = rows_of(out["screen"], "Dropped")
    # Google sign-in (11:00:09) before Calendar view (its child Drag-to-swap, 11:00:10); the child sits under its parent
    assert names_in(dropped) == ["Google sign-in", "Calendar view", "Drag-to-swap"]
    assert 'class="o1 pr-row ind pr-gone"' in dropped[2] and "ind" not in dropped[1].split('data-go')[0]


# ---- Dropped ----
def test_dropped_rows():
    a = answers_after(heard_theo1=True)
    a["/api/copies"] = copies("11:09:00", "11:08:00")
    s = run(a)["screen"]
    assert '<span class="c1">Dropped<span class="n">3</span></span>' in s and "was built by" in s
    google, calendar, drag = rows_of(s, "Dropped")
    assert 'class="mk goes"' in google
    assert "Volunteers are known by their phone number…" in google
    assert "theo-codex-1" in google and '<span class="dot stop"></span>Stopped' in google
    assert "Volunteers no longer use an app, so there is…" in calendar
    assert 'class="who"></span>' in calendar and 'class="end"></span>' in calendar
    assert "Dropped with Calendar view." in drag and "priya-claude" in drag and "Stopped" in drag


def test_no_dropped_list_for_a_first_version_or_when_nothing_is_dropped():
    assert "Dropped" not in run(answers_first())["screen"]
    a = answers_after()
    a["/api/graph?version=" + V2]["parts"] = {k: v for k, v in PARTS_AFTER.items() if v != "dropped"}
    assert "Dropped" not in run(a)["screen"]


# ---- the pills while a helper has not heard ----
def test_not_heard_yet_is_amber_when_late_and_dashed_grey_when_soon():
    late = run(answers_after())["screen"]
    google = rows_of(late, "In it now")  # theo-codex-1 serves the dropped Google sign-in
    g = [r for r in rows_of(late, "Dropped") if "Google sign-in" in r][0]
    assert '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>' in g
    a = answers_after()
    a["/api/copies"] = copies("11:02:10", "11:02:05")
    soon = run(a)["screen"]
    g = [r for r in rows_of(soon, "Dropped") if "Google sign-in" in r][0]
    assert '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>' in g


def test_a_helper_with_two_parts_shows_a_line_each_and_its_pill_for_the_work_that_serves_the_part():
    a = answers_after()
    # priya-claude-2 also builds Texts; its answer for that work is carry on, for Dashboard it is warning
    for rec in a["/api/helpers"]["helpers"]:
        if rec["id"] == "agent-priya-claude2":
            rec["works"].append({"id": "work-priya-texts", "title": "Texts", "at": "2026-11-28T11:01:00Z",
                                 "choices": [{"id": cid("texts"), "title": "Texts"}]})
    for h in a["/api/changes/" + V2]["helpers"]:
        if h["id"] == "agent-priya-claude2":
            h["works"].append({"id": "work-priya-texts", "title": "Texts", "answer": "carry on", "choices": [{"id": cid("texts")}]})
    # a second helper on Reminders: two lines in one row
    a["/api/helpers"]["helpers"][3]["works"].append({"id": "work-theo-rem", "title": "Reminders", "at": "2026-11-28T11:00:40Z",
                                                      "choices": [{"id": cid("reminders"), "title": "Reminders"}]})
    s = run(a)["screen"]
    now = rows_of(s, "In it now")
    texts_row = now[0]
    assert 'class="nm">Texts<' in texts_row
    assert "priya-claude-2" in texts_row and "Carried on" in texts_row and "No one is building" not in texts_row
    assert 'acc">new<' not in texts_row           # "new" only when no helper serves the part
    dashboard = [r for r in now if "Organizers see" in r][0]
    assert "Warned" in dashboard and "Carried on" not in dashboard
    reminders = [r for r in now if "A text the day" in r][0]
    assert reminders.count('class="pr-hl"') == 4   # two helpers, each with a line in who and in last change
    assert "maya-opencode" in reminders and "theo-codex-1" in reminders


def test_yours_by_person_when_the_helper_has_one():
    a = answers_after()
    for rec in a["/api/helpers"]["helpers"]:
        rec["person"] = "maya" if rec["id"] == "agent-theo-codex2" else "theo"
    s = run(a)["screen"]
    now = rows_of(s, "In it now")
    tables = [r for r in now if "theo-codex-2" in r][0]
    assert '<span class="mine">yours</span>' in tables
    assert '<span class="mine">yours</span>' not in [r for r in now if "maya-opencode" in r][0]
    assert '<span class="av">M</span><span class="pr-hn">theo-codex-2</span>' in tables       # the letter is the owner's


# ---- a part pressed ----
def test_a_part_pressed_is_selected_and_pressing_again_goes_back():
    out = run(answers_after(), hash="#/product/" + cid("calendarview"))
    s = out["screen"]
    sel = re.findall(r'<div class="o1 pr-row[^"]*\bsel\b[^"]*"', s)
    assert len(sel) == 1
    dropped = rows_of(s, "Dropped")
    assert " sel" in dropped[1].split('data-go')[0] and 'data-go="#/product"' in dropped[1]
    assert 'data-go="#/product/choice-maya-texts"' in s                # the other rows go to their own part
    assert 'class="pr-lists" data-go="#/product"' in s                 # empty space in the list goes back
    plain = run(answers_after())["screen"]
    assert " sel" not in plain
    out = run(answers_after(), steps=[{"click": "#/product/" + cid("reminders")}])
    assert out["hash"] == "#/product/" + cid("reminders") and " sel" in out["steps"][0]["screen"]
    out = run(answers_after(), hash="#/product/" + cid("reminders"), steps=[{"click": "#/product"}])
    assert out["hash"] == "#/product" and " sel" not in out["steps"][0]["screen"]


# ---- Right now ----
def test_right_now_when_every_helper_has_heard():
    a = answers_after(heard_theo1=True)
    a["/api/copies"] = copies("11:09:00", "11:08:00")
    s = run(a)["screen"]
    assert '<div class="hd">Right now</div><div style="display:flex"><span class="pill"><span class="dot go"></span>Every AI helper has heard</span></div>' in s
    assert "has not heard" not in s


def test_right_now_with_one_late_helper():
    s = run(answers_after())["screen"]
    assert "4 of 5 AI helpers have heard the last change." in s
    assert "<b>theo-codex-1 has not heard that Google sign-in was dropped.</b>" in s
    assert "No step since 10:58: it has stopped, or is still on work it started before the change." in s
    assert "It hears at its next step, and what it builds before then is marked “built before it heard”." in s
    assert "If it has stopped, its owner starts it again." in s
    assert "Copy a message for its owner" in s
    assert 'data-go="#/helpers/agent-theo-codex1">Open theo-codex-1</span>' in s and "<kbd>↵</kbd>" not in s
    assert 'class="dot attn"' in s
    assert "was idle" not in s and "woke" not in s
    copy_btn = re.search(r'<button type="button" class="btn sm" data-copy="([^"]*)">', s)
    assert copy_btn and copy_btn.group(1) == OPENING   # the line the helper will hear at its next step


def test_late_helper_with_an_owner_and_without_last_seen():
    a = answers_after()
    for rec in a["/api/helpers"]["helpers"]:
        if rec["id"] == "agent-theo-codex1":
            rec["person"] = "theo"
            rec["last_seen"] = None
    s = run(a)["screen"]
    assert "No step since" not in s
    assert "It has stopped, or is still on work it started before the change." in s
    assert "If it has stopped, Theo starts it again." in s
    assert "Copy a message for Theo" in s


def test_a_late_helper_whose_work_serves_no_dropped_part_and_two_dropped_parts():
    a = answers_after()
    a["/api/helpers"]["helpers"][3]["works"] = [{"id": "w", "title": "x", "at": "2026-11-28T11:00:09Z",
                                                  "choices": [{"id": cid("reminders"), "title": "Reminders"}]}]
    assert "<b>theo-codex-1 has not heard the last change.</b>" in run(a)["screen"]
    a["/api/helpers"]["helpers"][3]["works"] = [
        {"id": "w1", "title": "x", "at": "2026-11-28T11:00:09Z", "choices": [{"id": cid("googlesignin"), "title": "Google sign-in"}]},
        {"id": "w2", "title": "y", "at": "2026-11-28T11:00:10Z", "choices": [{"id": cid("calendarview"), "title": "Calendar view"}]}]
    assert "<b>theo-codex-1 has not heard that Google sign-in and Calendar view were dropped.</b>" in run(a)["screen"]


def test_right_now_for_a_first_version_counts_what_helpers_say():
    s = run(answers_first())["screen"]
    assert "Every AI helper has heard" in s


# ---- How it got here ----
def test_how_it_got_here_for_two_versions():
    out = run(answers_after())
    s = out["screen"]
    assert '<div class="hd" style="margin-top:20px">How it got here<span class="n">2</span></div>' in s
    side = s[s.index('<aside'):]
    first, second = side.split('<div class="och">')[1:]
    assert "<b" in first and "Maya</b> made this at 11:02" in first and '<span class="tag">v2</span>' in first
    assert "Volunteers sign up by text message, not in an app." in first
    assert "Dropped Calendar view, Drag-to-swap and Google sign-in. New: Texts. 4 kept." in first
    assert "Maya: “most of their volunteers are over 60 and will not install an app; they answer text messages”" in first
    assert 'data-go="#/change/version-maya-2">Open this change' in first
    assert "Maya</b> made this at 11:00" in second and '<span class="tag">v1</span>' in second
    assert "The first version: 7 parts." in second
    assert "“" not in second                                          # no signed reason, no quote line
    assert 'data-go="#/change/version-maya-1">Open this change' in second
    assert "/api/graph?version=version-maya-1" in out["fetched"]
    assert out["fetched"].count("/api/graph?version=version-maya-1") == 1   # the older graph is read once at the start


def test_the_older_graph_is_asked_again_only_at_the_slow_rate():
    out = run(answers_after(), steps=[{"interval": True}, {"interval": True}])
    assert out["fetched"].count("/api/graph?version=version-maya-1") == 1
    assert 10000 in out["pending"]


def test_how_it_got_here_for_a_first_version():
    s = run(answers_first())["screen"]
    assert '<span class="n">1</span></div><div class="och">' in s
    assert "The first version: 7 parts." in s and "Maya</b> made this at 11:00" in s


# ---- the two heading constants ----
def test_the_two_headings_are_two_constants_used_once_each():
    src = (ROOT / "src" / "gatekeeper" / "app" / SCREEN).read_text()
    head = src.split("var U = App.util")[0]
    assert "var HEAD_NOW = 'Right now';" in head and "var HEAD_HOW = 'How it got here';" in head
    body = src.split("var U = App.util")[1]
    assert "Right now" not in body and "How it got here" not in body.replace("HEAD_HOW", "")
    assert body.count("HEAD_NOW") == 1 and body.count("HEAD_HOW") == 1


def test_a_changed_constant_changes_the_heading(tmp_path):
    src = (ROOT / "src" / "gatekeeper" / "app" / SCREEN).read_text()
    changed = src.replace("var HEAD_NOW = 'Right now';", "var HEAD_NOW = 'Where it is';").replace(
        "var HEAD_HOW = 'How it got here';", "var HEAD_HOW = 'The line of changes';")
    path = tmp_path / "screen-product-headings.js"
    path.write_text(changed)
    out = run_app({"defaults": False, "answers": answers_after(), "hash": "#/product"}, path)
    assert '<div class="hd">Where it is</div>' in out["screen"]
    assert 'The line of changes<span class="n">2</span>' in out["screen"]


# ---- the empty state ----
def test_the_empty_state():
    a = answers_after()
    a["/api/changes"] = {"changes": []}
    out = run(a)
    s = out["screen"]
    assert 'class="pr-empty"' in s and 'class="emptyst"' in s
    assert "No changes yet" in s and "Say a change once. Every AI helper hears it at its next step." in s
    assert 'data-go="#/new">' in s and "New change<kbd>C</kbd>" in s
    assert "Show me around" not in s and "inert" not in s
    assert "In it now" not in s and "Right now" not in s
    assert "M2.5 4.5h8l-2-2M11.5 9.5h-8l2 2" in s


# ---- every link ----
def test_every_link_of_the_screen():
    out = run(answers_after())
    gos = set(re.findall(r'data-go="([^"]*)"', out["screen"]))
    want = {"#/change/version-maya-2", "#/change/version-maya-1", "#/product", "#/helpers/agent-theo-codex1"}
    want |= {"#/product/" + cid(k) for k in NAMES if k != "calendarview"} | {"#/product/" + cid("calendarview")}
    assert gos == want, gos ^ want
    for tag in re.findall(r'<[^>]*data-go="([^"]*)"[^>]*>', out["screen"]):
        assert tag.startswith("#/")


def test_no_errors_and_no_name_in_the_screen():
    src = (ROOT / "src" / "gatekeeper" / "app" / SCREEN).read_text()
    assert "freed" not in src.lower()
    assert run(answers_after())["errors"] == []


# ---- the fix round ----
def test_a_redraw_that_changes_the_html_keeps_the_scroll_of_the_list_and_the_panel():
    js = ("(function(){var nodes={'.pr-ov':{scrollTop:0},'.pr-side':{scrollTop:0}};"
          "var el={_html:undefined,set innerHTML(v){nodes['.pr-ov'].scrollTop=0;nodes['.pr-side'].scrollTop=0;},"
          "querySelector:function(s){return nodes[s]||null;}};var d=App.screenDef('product');"
          "var v={id:'v',idea:'X',replaces:[],sentence:'s',signer:'maya',at:'2026-11-28T11:00:00Z',part_notes:[],drop_reasons:[]};"
          "var base={params:[],versions:[v],helpers:null,graph:null,work:null};"
          "d.draw(el,Object.assign({ver:null},base));nodes['.pr-ov'].scrollTop=120;nodes['.pr-side'].scrollTop=45;"
          "d.draw(el,Object.assign({ver:v},base));return [nodes['.pr-ov'].scrollTop,nodes['.pr-side'].scrollTop];})()")
    out = run(answers_after(), steps=[{"eval": js}])
    assert out["steps"][0]["value"] == [120, 45], out["steps"][0]


def test_a_part_with_a_helper_under_it_leaves_who_blank_and_a_part_with_none_says_so():
    now = rows_of(run(answers_first())["screen"], "In it now")
    calendar = [r for r in now if 'class="nm">Calendar view<' in r][0]
    assert "No one is building this yet" not in calendar
    groundwork = [r for r in now if 'class="nm">Groundwork<' in r][0]
    assert "No one is building this yet" in groundwork


def test_names_sort_naturally_and_ties_keep_the_start_order():
    a = answers_after()
    for n in (2, 10):
        k = "extra%d" % n
        NAMES[k] = "Extra part %d" % n
        a["/api/graph?version=" + V2]["parts"][cid(k)] = "kept"
        a["/api/graph?version=" + V2]["items"] = a["/api/graph?version=" + V2]["items"] + [{"id": cid(k), "kind": "Choice", "name": NAMES[k]}]
    try:
        now = names_in(rows_of(run(a)["screen"], "In it now"))
    finally:
        NAMES.pop("extra2"), NAMES.pop("extra10")
    assert now[-3:] == ["Extra part 2", "Extra part 10", "Groundwork"]   # nobody built them: by name, numbers as numbers


def test_long_helper_names_sit_in_a_cut_span_and_yours_stays_outside_it():
    a = answers_after()
    a["/api/helpers"]["helpers"][0]["name"] = "maya-opencode-with-a-very-long-name-indeed"
    s = run(a)["screen"]
    assert '<span class="pr-hn">maya-opencode-with-a-very-long-name-indeed</span><span class="pr-pg">OpenCode</span><span class="mine">yours</span>' in s
    css = (ROOT / "src" / "gatekeeper" / "app" / "screen-product.css").read_text()
    assert "text-overflow:ellipsis" in css and ".pr-hl>.av,.pr-hl>.mine{flex:none}" in css


def test_css_hover_wrapped_names_and_statement_width():
    css = (ROOT / "src" / "gatekeeper" / "app" / "screen-product.css").read_text()
    assert ".pr-row:hover{background:var(--raised)}" in css and ".pr-row.sel:hover{background:var(--overlay)}" in css
    assert ".pr-tl{max-width:432px}" in css
    assert "line-height:35px" not in css.split(".pr-row>.nm{")[1].split("}")[0]
    assert 'class="ov-tl pr-tl"' in run(answers_after())["screen"]


def test_handed_to_comes_from_the_field_of_talks_message_even_when_the_sentence_is_reworded(monkeypatch):
    from gatekeeper import talkchat
    monkeypatch.setattr(talkchat, "TAKE_HANDED", "{laptop} will do {part} with {helper} at the wheel.")
    said = talkchat.handed_messages([{"part": "choice-maya-texts", "title": "Texts", "laptop": "priya", "helper": "priya-claude",
                                      "at": "2026-11-28T12:00:00Z", "by": "maya", "brief": "", "handout": "h1"}])[0]
    assert "is free" not in said["text"] and said["handed_to"] == "priya-claude"
    public = {k: v for k, v in said.items() if not k.startswith("_")}   # what /api/talk sends
    feed = {"team": {"messages": [public]}}
    dock = "App.talkDock={state:function(){return {feed:" + json.dumps(feed) + "};}};"
    out = run(answers_after(), steps=[{"eval": dock}, {"hash": "#/product/choice-maya-texts"}])
    now = rows_of(out["steps"][1]["screen"], "In it now")
    texts_row = [r for r in now if 'class="nm">Texts<' in r][0]
    assert "Handed to priya-claude" in texts_row and "No one is building" not in texts_row


def test_the_descriptions_refit_when_the_column_changes_width_and_the_fallback_is_an_ellipsis():
    css = (ROOT / "src" / "gatekeeper" / "app" / "screen-product.css").read_text()
    assert ".pr-lists .o1>.ds{grid-column:4;width:auto;color:var(--text3);text-overflow:ellipsis}" in css
    watch = ("window.clearTimeout = window.clearTimeout || function () {}; window.__ro = []; window.ResizeObserver = function (cb) { this.cb = cb; this.seen = []; this.gone = false;"
             " window.__ro.push(this); }; window.ResizeObserver.prototype.observe = function (n) { this.seen.push(n); };"
             " window.ResizeObserver.prototype.disconnect = function () { this.gone = true; }; 1")
    out = run(answers_after(), steps=[{"eval": watch}, {"hash": "#/graph"}, {"hash": "#/product"},
                                      {"eval": "window.__ro.filter(function (r) { return !r.gone; }).length"},
                                      {"eval": "window.__ro.filter(function (r) { return !r.gone; })[0].seen.length"},
                                      {"eval": "window.__ro.filter(function (r) { return !r.gone; })[0].cb(); 'refit'"}])
    assert out["values"][-3:] == [1, 1, "refit"]   # one observer on the screen's column, and its callback runs the refit without error
    assert not out["errors"]
