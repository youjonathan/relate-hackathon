"""The Product screen (src/gatekeeper/app/screen-product.js), run in node through tests/js/app_harness.cjs
with made-up answers shaped like the real ones and holding the saved example's own values."""

import json
import re
from copy import deepcopy

from test_pageserver import ROOT, run_app

SCREEN = "screen-product.js"
V1, V2 = "version-jonathan-1", "version-jonathan-2"

PARTS_V1 = ["backgroundsaver", "copyalerts", "accountsignin", "laptoplink", "pins", "history", "groundwork"]
NAMES = {"backgroundsaver": "Background saver", "copyalerts": "Copy alerts", "accountsignin": "Account sign-in",
         "laptoplink": "Laptop link", "pins": "Pins", "history": "History", "groundwork": "Groundwork",
         "keyboardrow": "Keyboard row"}


def cid(k):
    return "choice-jonathan-" + k


def notes(keys, texts):
    return [{"part": cid(k), "name": NAMES[k], "text": texts[k]} for k in keys]


TEXT_V1 = {"backgroundsaver": "The app watches the clipboard and saves each copy.", "pins": "Copies you pin stay at the top and are never cleared.",
           "copyalerts": "A notice each time a copy is saved.", "accountsignin": "You sign in so your copies follow you between devices.",
           "groundwork": "The project's setup.", "laptoplink": "What you copy on the laptop shows up on the phone.",
           "history": "Where copies are kept, with when and where each was copied."}
TEXT_V2 = {"pins": "Copies you pin stay at the top and are never cleared.", "groundwork": "The project's setup.",
           "laptoplink": "What you copy on the laptop shows up on the phone, with no account.",
           "history": "Where copies are kept, with when and where each was copied.",
           "keyboardrow": "A row above the keyboard shows your latest copies; tap one to paste it."}
PRODUCT_V1 = ("Everything you copy on your iPhone is saved in one app. You sign in so your copies follow you to your laptop; "
              "pinned copies stay at the top.")
PRODUCT_V2 = ("Everything you copied today is one tap away, in a row above the keyboard. A row above the keyboard shows your latest copies; tap one "
              "to take it; pinned copies stay at the top.")

VERSION_1 = {"id": V1, "sentence": "An app saves everything you copy, so you can paste it again later.", "reason": "", "signer": "jonathan",
             "at": "2026-11-28T11:00:00Z", "replaces": [], "current": False, "idea": "Clipboard", "idea_id": "idea-jonathan-clipboardapp",
             "idea_forked": False, "product": PRODUCT_V1, "part_notes": notes(sorted(PARTS_V1, key=NAMES.get), TEXT_V1),
             "drop_reasons": []}
VERSION_2 = {"id": V2, "sentence": "You paste earlier copies from the keyboard, not from an app.",
             "reason": "iOS does not let an app read the clipboard in the background, so it missed most copies; people paste from the keyboard",
             "signer": "jonathan", "at": "2026-11-28T11:02:00Z", "replaces": [V1], "current": True, "idea": "Clipboard",
             "idea_id": "idea-jonathan-clipboardapp", "idea_forked": False, "product": PRODUCT_V2,
             "part_notes": notes(["pins", "groundwork", "laptoplink", "history", "keyboardrow"], TEXT_V2),
             "drop_reasons": [
                 {"part": cid("backgroundsaver"), "name": "Background saver", "words": "The saver goes too",
                  "reason": "iOS does not let an app read the clipboard in the background, so it missed most copies."},
                 {"part": cid("copyalerts"), "name": "Copy alerts", "words": "", "reason": "Dropped with Background saver."},
                 {"part": cid("accountsignin"), "name": "Account sign-in", "words": "we don't need sign-in at all",
                  "reason": "Copies go only between your own phone and laptop now, so there is no account."}]}

ITEMS = [{"id": cid(k), "kind": "Choice", "name": NAMES[k]} for k in list(NAMES)]
LINKS_PART_OF = [{"from": cid(k), "to": V1, "link": "PART_OF"} for k in PARTS_V1 if k != "copyalerts"] + [
    {"from": cid("copyalerts"), "to": cid("backgroundsaver"), "link": "PART_OF"}] + [
    {"from": cid(k), "to": V2, "link": "PART_OF"} for k in ["pins", "groundwork", "laptoplink", "history", "keyboardrow"]]
PARTS_AFTER = {cid("groundwork"): "kept", cid("laptoplink"): "kept", cid("keyboardrow"): "new", cid("pins"): "kept",
               cid("history"): "kept", cid("accountsignin"): "dropped", cid("copyalerts"): "dropped",
               cid("backgroundsaver"): "dropped"}

# helper id, name, tool, laptop, works [(work id, title, at, part key)], last seen
HELPERS = [("agent-jonathan-opencode", "jonathan-opencode", "opencode", "jonathan", [("work-jonathan-laptoplink", "Laptop link", "11:00:09", "laptoplink")], "11:02:07"),
           ("agent-emma-claude1", "emma-claude", "claude-code", "emma", [("work-emma-copyalerts", "Copy alerts", "11:00:10", "copyalerts")], "11:02:07"),
           ("agent-emma-claude2", "emma-claude-2", "claude-code", "emma", [("work-emma-pins", "Pins", "11:00:32", "pins")], "11:02:07"),
           ("agent-matthew-codex1", "matthew-codex-1", "codex", "matthew", [("work-matthew-accountsignin", "Account sign-in", "11:00:09", "accountsignin")], "10:58:20"),
           ("agent-matthew-codex2", "matthew-codex-2", "codex", "matthew", [("work-matthew-history", "History", "11:00:23", "history")], "11:02:07")]
ANSWER = {"agent-jonathan-opencode": "warning", "agent-emma-claude1": "stop", "agent-emma-claude2": "warning",
          "agent-matthew-codex1": "stop", "agent-matthew-codex2": "carry on"}


def iso(t):
    return "2026-11-28T" + t + "Z"


def helper_records(person=None, heard_matthew1=False):
    out = []
    for hid, name, tool, laptop, works, seen in HELPERS:
        heard = hid != "agent-matthew-codex1" or heard_matthew1
        out.append({"id": hid, "name": name, "tool": tool, "person": person, "laptop": laptop,
                    "works": [{"id": w, "title": t, "at": iso(at), "choices": [{"id": cid(k), "title": NAMES[k]}]} for w, t, at, k in works],
                    "heard": [{"version": V2, "heard": heard, "at": iso("11:02:07") if heard else None}],
                    "last_seen": iso(seen) if seen else None})
    return out


def paths(heard_matthew1=False):
    out = []
    for hid, name, tool, laptop, works, seen in HELPERS:
        heard = hid != "agent-matthew-codex1" or heard_matthew1
        out.append({"helper": hid, "name": name, "answer": ANSWER[hid] if heard else None, "lit": heard,
                    "heard_at": iso("11:02:07") if heard else None,
                    "path": {"items": [{"id": V2, "kind": "Version", "name": V2}, {"id": hid, "kind": "Agent", "name": name}], "links": []}})
    return out


OPENING = "Jonathan changed the plan: Account sign-in is dropped."


def sorting(heard_matthew1=False):
    return {"version": V2, "opening": {"agent-matthew-codex1": OPENING}, "helpers": [
        {"id": hid, "name": name, "answer": ANSWER[hid], "heard": hid != "agent-matthew-codex1" or heard_matthew1,
         "works": [{"id": w, "title": t, "answer": ANSWER[hid], "choices": [{"id": cid(k), "title": NAMES[k]}]} for w, t, at, k in works]}
        for hid, name, tool, laptop, works, seen in HELPERS]}


def copies(session_now="11:03:00", newest="11:02:48", person="jonathan"):
    return {"copy": "jonathan-replay", "replay_of": "jonathan", "kinds": "team", "served_at": iso(session_now), "own_records": 0,
            "own_newest_at": None, "person": person,
            "others": [{"copy": c, "highest_seq": 9, "records": 9, "newest_record_at": iso(newest), "last_received_at": iso(session_now)}
                       for c in ["jonathan", "emma", "matthew"]]}


def answers_after(heard_matthew1=False, **kw):
    """The example after the change: v2 current."""
    v2 = dict(VERSION_2, **kw)
    return {"/api/changes": {"changes": [v2, VERSION_1]},
            "/api/graph?version=" + V2: {"version": V2, "items": ITEMS, "links": LINKS_PART_OF, "parts": PARTS_AFTER,
                                         "paths": paths(heard_matthew1)},
            "/api/graph?version=" + V1: {"version": V1, "items": ITEMS, "links": LINKS_PART_OF,
                                         "parts": {cid(k): "new" for k in PARTS_V1}, "paths": []},
            "/api/helpers": {"helpers": helper_records(heard_matthew1=heard_matthew1)},
            "/api/changes/" + V2: sorting(heard_matthew1),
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
    spec = {"defaults": False, "answers": {"/api/switches": {"talk": True}, **answers}, "hash": hash, "talkScreen": True}   # Talk on: the link goes to Talk's change block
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
    assert out["screen"] != ""
    assert 'class="ni act" data-go="#/product"' in out["sb"]
    assert out["tb"].count('<span>Product</span>') == 1
    assert "New change" not in out["tb"] and 'data-go="#/new"' not in out["tb"]
    assert out["errors"] == []


# ---- the statement ----
def test_statement_after_a_change():
    s = run(answers_after())["screen"]
    assert '<div class="ov-name">Clipboard</div>' in s
    assert PRODUCT_V2 in s
    assert re.search(r'As of <span class="lk" data-go="#/change/version-jonathan-2">the change Jonathan made at 11:02</span>'
                     r'<span class="tag pr-tag" data-go="#/change/version-jonathan-2">v2</span>', s)
    assert "write-up" not in s and "Notes" not in s   # the statement leads; the full write-up is on Notes (the side bar)
    assert '<button type="button" class="btn sm" data-go="#/change/version-jonathan-2">' in s and "See how it came to this version</button>" in s
    # the picture column is left out
    for gone in ["No picture of", "Add a picture", 'class="pic"', 'class="shot"', "added by"]:
        assert gone not in s


def test_statement_for_a_first_version():
    s = run(answers_first())["screen"]
    assert '<div class="ov-name">Clipboard</div>' in s
    assert PRODUCT_V1 in s
    assert re.search(r'As of <span class="lk" data-go="#/change/version-jonathan-1">the first version, which Jonathan made at 11:00</span>'
                     r'<span class="tag pr-tag" data-go="#/change/version-jonathan-1">v1</span>', s)
    assert "See how it came to this version" not in s


def test_a_null_product_leaves_the_sentence_out():
    s = run(answers_after(product=None))["screen"]
    assert "ov-st" not in s and '<div class="ov-name">Clipboard</div>' in s


# ---- In it now ----
def test_in_it_now_after_a_change_rows_order_and_who():
    s = run(answers_after())["screen"]
    now = rows_of(s, "In it now")
    # new first, then the order the team started building (Laptop link 11:00:09, History 11:00:23, Pins 11:00:32), unbuilt last
    assert names_in(now) == ["Keyboard row", "Laptop link", "History", "Pins", "Groundwork"]
    assert '<span class="c1">In it now<span class="n">5</span></span>' in s
    assert "built by" in s and "who is building it" not in s and "last change" in s
    keyboard_row, laptop_link, history_row, pins, groundwork = now
    assert 'class="mk new"' in keyboard_row and "No one is building this yet" in keyboard_row and '<span class="s12 acc">new</span>' in keyboard_row
    assert "A row above the keyboard shows your latest…" in keyboard_row     # cut short at a word
    assert "What you copy on the laptop shows up on the…" in laptop_link
    assert 'class="mk stays"' in laptop_link
    assert "jonathan-opencode" in laptop_link and '<span class="mine">yours</span>' in laptop_link and '<span class="av">J</span>' in laptop_link
    # the builder sits beside the part with its program, then what the part is, then the last change
    assert '<span class="pr-hn">jonathan-opencode</span><span class="pr-pg">OpenCode</span><span class="mine">yours</span>' in laptop_link
    assert laptop_link.index('class="nm"') < laptop_link.index('class="who"') < laptop_link.index('class="ds"') < laptop_link.index('class="end"')
    assert '<span class="pr-pg">Codex</span>' in history_row and '<span class="pr-pg">Claude Code</span>' in pins
    assert '<span class="dot warned"></span>Warned' in laptop_link
    assert "matthew-codex-2" in history_row and '<span class="dot go"></span>Carried on' in history_row and "yours" not in history_row
    assert "emma-claude-2" in pins and "Warned" in pins
    assert "No one is building this yet" in groundwork and "pill" not in groundwork and "acc" not in groundwork
    assert "The project&#39;s setup." in groundwork


def test_in_it_now_for_a_first_version_has_no_last_change_and_nests():
    s = run(answers_first())["screen"]
    now = rows_of(s, "In it now")
    # by when the team started (a tie by name); Copy alerts sits under Background saver, which counts its start
    assert names_in(now) == ["Account sign-in", "Laptop link", "Background saver", "Copy alerts", "History", "Pins", "Groundwork"]
    assert "last change" not in s and "Dropped" not in s
    assert '<span class="c1">In it now<span class="n">7</span></span>' in s
    assert 'class="mk new"' not in s and 'acc">new<' not in s
    alerts = [r for r in now if "Copy alerts" in r][0]
    assert 'class="o1 pr-row ind' in alerts and 'padding-left' not in alerts.split('<span class="mk')[0] and 'class="nm" style="padding-left:24px">' in alerts   # only the name is indented
    names = names_in(now)
    assert names.index("Copy alerts") == names.index("Background saver") + 1


def test_nesting_and_order_by_what_is_under_a_part():
    out = run(answers_after())
    dropped = rows_of(out["screen"], "Dropped")
    # Account sign-in (11:00:09) before Background saver (its child Copy alerts, 11:00:10); the child sits under its parent
    assert names_in(dropped) == ["Account sign-in", "Background saver", "Copy alerts"]
    assert 'class="o1 pr-row ind pr-gone"' in dropped[2] and "ind" not in dropped[1].split('data-go')[0]


# ---- Dropped ----
def test_dropped_rows():
    a = answers_after(heard_matthew1=True)
    a["/api/copies"] = copies("11:09:00", "11:08:00")
    s = run(a)["screen"]
    assert '<span class="c1">Dropped<span class="n">3</span></span>' in s and "was built by" in s
    account, saver, alerts = rows_of(s, "Dropped")
    assert 'class="mk goes"' in account
    assert "Copies go only between your own phone and…" in account
    assert "matthew-codex-1" in account and '<span class="dot stop"></span>Stopped' in account
    assert "iOS does not let an app read the clipboard in…" in saver
    assert 'class="who"></span>' in saver and 'class="end"></span>' in saver
    assert "Dropped with Background saver." in alerts and "emma-claude" in alerts and "Stopped" in alerts


def test_no_dropped_list_for_a_first_version_or_when_nothing_is_dropped():
    assert "Dropped" not in run(answers_first())["screen"]
    a = answers_after()
    a["/api/graph?version=" + V2]["parts"] = {k: v for k, v in PARTS_AFTER.items() if v != "dropped"}
    assert "Dropped" not in run(a)["screen"]


# ---- the pills while a helper has not heard ----
def test_not_heard_yet_is_amber_when_late_and_dashed_grey_when_soon():
    late = run(answers_after())["screen"]
    account = rows_of(late, "In it now")  # matthew-codex-1 serves the dropped Account sign-in
    g = [r for r in rows_of(late, "Dropped") if "Account sign-in" in r][0]
    assert '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>' in g
    a = answers_after()
    a["/api/copies"] = copies("11:02:10", "11:02:05")
    soon = run(a)["screen"]
    g = [r for r in rows_of(soon, "Dropped") if "Account sign-in" in r][0]
    assert '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>' in g


def test_a_helper_with_two_parts_shows_a_line_each_and_its_pill_for_the_work_that_serves_the_part():
    a = answers_after()
    # emma-claude-2 also builds Keyboard row; its answer for that work is carry on, for Pins it is warning
    for rec in a["/api/helpers"]["helpers"]:
        if rec["id"] == "agent-emma-claude2":
            rec["works"].append({"id": "work-emma-keyboardrow", "title": "Keyboard row", "at": "2026-11-28T11:01:00Z",
                                 "choices": [{"id": cid("keyboardrow"), "title": "Keyboard row"}]})
    for h in a["/api/changes/" + V2]["helpers"]:
        if h["id"] == "agent-emma-claude2":
            h["works"].append({"id": "work-emma-keyboardrow", "title": "Keyboard row", "answer": "carry on", "choices": [{"id": cid("keyboardrow")}]})
    # a second helper on Laptop link: two lines in one row
    a["/api/helpers"]["helpers"][3]["works"].append({"id": "work-matthew-link", "title": "Laptop link", "at": "2026-11-28T11:00:40Z",
                                                      "choices": [{"id": cid("laptoplink"), "title": "Laptop link"}]})
    s = run(a)["screen"]
    now = rows_of(s, "In it now")
    keyboard_row = now[0]
    assert 'class="nm">Keyboard row<' in keyboard_row
    assert "emma-claude-2" in keyboard_row and "Carried on" in keyboard_row and "No one is building" not in keyboard_row
    assert 'acc">new<' not in keyboard_row           # "new" only when no helper serves the part
    pins = [r for r in now if "Copies you pin stay" in r][0]
    assert "Warned" in pins and "Carried on" not in pins
    laptop_link = [r for r in now if "What you copy on the laptop" in r][0]
    assert laptop_link.count('class="pr-hl"') == 4   # two helpers, each with a line in who and in last change
    assert "jonathan-opencode" in laptop_link and "matthew-codex-1" in laptop_link


def test_yours_by_person_when_the_helper_has_one():
    a = answers_after()
    for rec in a["/api/helpers"]["helpers"]:
        rec["person"] = "jonathan" if rec["id"] == "agent-matthew-codex2" else "matthew"
    s = run(a)["screen"]
    now = rows_of(s, "In it now")
    history_row = [r for r in now if "matthew-codex-2" in r][0]
    assert '<span class="mine">yours</span>' in history_row
    assert '<span class="mine">yours</span>' not in [r for r in now if "jonathan-opencode" in r][0]
    assert '<span class="av">J</span><span class="pr-hn">matthew-codex-2</span>' in history_row       # the letter is the owner's


# ---- a part pressed ----
def test_a_part_pressed_is_selected_and_pressing_again_goes_back():
    out = run(answers_after(), hash="#/product/" + cid("backgroundsaver"))
    s = out["screen"]
    sel = re.findall(r'<div class="o1 pr-row[^"]*\bsel\b[^"]*"', s)
    assert len(sel) == 1
    dropped = rows_of(s, "Dropped")
    assert " sel" in dropped[1].split('data-go')[0] and 'data-go="#/product"' in dropped[1]
    assert 'data-go="#/product/choice-jonathan-keyboardrow"' in s                # the other rows go to their own part
    assert 'class="pr-lists" data-go="#/product"' in s                 # empty space in the list goes back
    plain = run(answers_after())["screen"]
    assert " sel" not in plain
    out = run(answers_after(), steps=[{"click": "#/product/" + cid("laptoplink")}])
    assert out["hash"] == "#/product/" + cid("laptoplink") and " sel" in out["steps"][0]["screen"]
    out = run(answers_after(), hash="#/product/" + cid("laptoplink"), steps=[{"click": "#/product"}])
    assert out["hash"] == "#/product" and " sel" not in out["steps"][0]["screen"]


# ---- Right now ----
def test_right_now_when_every_helper_has_heard():
    a = answers_after(heard_matthew1=True)
    a["/api/copies"] = copies("11:09:00", "11:08:00")
    s = run(a)["screen"]
    assert '<div class="hd">Right now</div><div style="display:flex"><span class="pill"><span class="dot go"></span>Every AI helper has heard</span></div>' in s
    assert "has not heard" not in s


def test_right_now_with_one_late_helper():
    s = run(answers_after())["screen"]
    assert "4 of 5 AI helpers have heard the last change." in s
    assert "<b>matthew-codex-1 has not heard that Account sign-in was dropped.</b>" in s
    assert "No step since 10:58: it has stopped, or is still on work it started before the change." in s
    assert "It hears at its next step, and what it builds before then is marked “built before it heard”." in s
    assert "If it has stopped, its owner starts it again." in s
    assert "Copy a message for its owner" in s
    assert 'data-go="#/helpers/agent-matthew-codex1">Open matthew-codex-1</span>' in s and "<kbd>↵</kbd>" not in s
    assert 'class="dot attn"' in s
    assert "was idle" not in s and "woke" not in s
    copy_btn = re.search(r'<button type="button" class="btn sm" data-copy="([^"]*)">', s)
    assert copy_btn and copy_btn.group(1) == OPENING   # the line the helper will hear at its next step


def test_late_helper_with_an_owner_and_without_last_seen():
    a = answers_after()
    for rec in a["/api/helpers"]["helpers"]:
        if rec["id"] == "agent-matthew-codex1":
            rec["person"] = "matthew"
            rec["last_seen"] = None
    s = run(a)["screen"]
    assert "No step since" not in s
    assert "It has stopped, or is still on work it started before the change." in s
    assert "If it has stopped, Matthew starts it again." in s
    assert "Copy a message for Matthew" in s


def test_a_late_helper_whose_work_serves_no_dropped_part_and_two_dropped_parts():
    a = answers_after()
    a["/api/helpers"]["helpers"][3]["works"] = [{"id": "w", "title": "x", "at": "2026-11-28T11:00:09Z",
                                                  "choices": [{"id": cid("laptoplink"), "title": "Laptop link"}]}]
    assert "<b>matthew-codex-1 has not heard the last change.</b>" in run(a)["screen"]
    a["/api/helpers"]["helpers"][3]["works"] = [
        {"id": "w1", "title": "x", "at": "2026-11-28T11:00:09Z", "choices": [{"id": cid("accountsignin"), "title": "Account sign-in"}]},
        {"id": "w2", "title": "y", "at": "2026-11-28T11:00:10Z", "choices": [{"id": cid("backgroundsaver"), "title": "Background saver"}]}]
    assert "<b>matthew-codex-1 has not heard that Account sign-in and Background saver were dropped.</b>" in run(a)["screen"]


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
    assert "<b" in first and "Jonathan</b> made this at 11:02" in first and '<span class="tag">v2</span>' in first
    assert "You paste earlier copies from the keyboard, not from an app." in first
    assert "Dropped Account sign-in, Background saver and Copy alerts. New: Keyboard row. 4 kept." in first
    assert "Jonathan: “iOS does not let an app read the clipboard in the background, so it missed most copies; people paste from the keyboard”" in first
    assert 'data-go="#/change/version-jonathan-2">Open this change' in first
    assert "Jonathan</b> made this at 11:00" in second and '<span class="tag">v1</span>' in second
    assert "The first version: 7 parts." in second
    assert "“" not in second                                          # no signed reason, no quote line
    assert 'data-go="#/change/version-jonathan-1">Open this change' in second
    assert "/api/graph?version=version-jonathan-1" in out["fetched"]
    assert out["fetched"].count("/api/graph?version=version-jonathan-1") == 1   # the older graph is read once at the start


def test_the_older_graph_is_asked_again_only_at_the_slow_rate():
    out = run(answers_after(), steps=[{"interval": True}, {"interval": True}])
    assert out["fetched"].count("/api/graph?version=version-jonathan-1") == 1
    assert 10000 in out["pending"]


def test_how_it_got_here_for_a_first_version():
    s = run(answers_first())["screen"]
    assert '<span class="n">1</span></div><div class="och">' in s
    assert "The first version: 7 parts." in s and "Jonathan</b> made this at 11:00" in s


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
    assert 'class="lk" data-go="#/' in s and ">Write a change yourself</span>" in s and "New change<kbd>C</kbd>" not in s and 'class="btn" data-go="#/new"' not in s
    assert "Show me around" not in s and "inert" not in s
    assert "In it now" not in s and "Right now" not in s
    assert "M2.5 4.5h8l-2-2M11.5 9.5h-8l2 2" in s


# ---- every link ----
def test_every_link_of_the_screen():
    out = run(answers_after())
    gos = set(re.findall(r'data-go="([^"]*)"', out["screen"]))
    want = {"#/change/version-jonathan-2", "#/change/version-jonathan-1", "#/product", "#/helpers/agent-matthew-codex1"}
    want |= {"#/product/" + cid(k) for k in NAMES if k != "backgroundsaver"} | {"#/product/" + cid("backgroundsaver")}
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
          "var v={id:'v',idea:'X',replaces:[],sentence:'s',signer:'jonathan',at:'2026-11-28T11:00:00Z',part_notes:[],drop_reasons:[]};"
          "var base={params:[],versions:[v],helpers:null,graph:null,work:null};"
          "d.draw(el,Object.assign({ver:null},base));nodes['.pr-ov'].scrollTop=120;nodes['.pr-side'].scrollTop=45;"
          "d.draw(el,Object.assign({ver:v},base));return [nodes['.pr-ov'].scrollTop,nodes['.pr-side'].scrollTop];})()")
    out = run(answers_after(), steps=[{"eval": js}])
    assert out["steps"][0]["value"] == [120, 45], out["steps"][0]


def test_a_part_with_a_helper_under_it_leaves_who_blank_and_a_part_with_none_says_so():
    now = rows_of(run(answers_first())["screen"], "In it now")
    saver = [r for r in now if 'class="nm">Background saver<' in r][0]
    assert "No one is building this yet" not in saver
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
    a["/api/helpers"]["helpers"][0]["name"] = "jonathan-opencode-with-a-very-long-name-indeed"
    s = run(a)["screen"]
    assert '<span class="pr-hn">jonathan-opencode-with-a-very-long-name-indeed</span><span class="pr-pg">OpenCode</span><span class="mine">yours</span>' in s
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
    said = talkchat.handed_messages([{"part": "choice-jonathan-keyboardrow", "title": "Keyboard row", "laptop": "emma", "helper": "emma-claude",
                                      "at": "2026-11-28T12:00:00Z", "by": "jonathan", "brief": "", "handout": "h1"}])[0]
    assert "is free" not in said["text"] and said["handed_to"] == "emma-claude"
    public = {k: v for k, v in said.items() if not k.startswith("_")}   # what /api/talk sends
    from gatekeeper import talkacts
    folded = talkacts.fold([{**public, "act": talkacts.make("handout", public["text"])}])
    assert folded[0]["kind"] == "acts"   # the feed comes folded, as talkchat.build sends it
    feed = {"team": {"messages": folded}}
    dock = "App.talkDock={state:function(){return {feed:" + json.dumps(feed) + "};}};"
    out = run(answers_after(), steps=[{"eval": dock}, {"hash": "#/product/choice-jonathan-keyboardrow"}])
    now = rows_of(out["steps"][1]["screen"], "In it now")
    keyboard_row = [r for r in now if 'class="nm">Keyboard row<' in r][0]
    assert "Handed to emma-claude" in keyboard_row and "No one is building" not in keyboard_row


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
