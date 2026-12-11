"""The change screen (#/change/<version id>): its JS runs in node through tests/js/app_harness.cjs on made-up
answers shaped like the real ones (the values are the saved example's, demo/sessions/example)."""
import copy
import json
import re
import shutil
import subprocess
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "tests" / "js" / "app_harness.cjs"

V1, V2, V3 = "version-jonathan-1", "version-jonathan-2", "version-emma-3"
SIGNED = "2026-11-28T11:02:00Z"
HEARD = "2026-11-28T11:02:07Z"
PRODUCT1 = "A phone app for iPhone users who miss clipboard history. It saves everything you copy so you can find it again on any of your devices."
PRODUCT2 = "A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop."


def fill_ticks(html, els):
    """The counters the screen sets in place (its small elements with an id) written into the page's text."""
    return re.sub(r'<span class="ch-tick" id="(ch-[\w-]+)"></span>', lambda m: els.get(m.group(1), ""), html)


def run_screen(spec):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the app is not run without a browser")
    run = subprocess.run([node, str(HARNESS), json.dumps(spec), "screen-change.js"], capture_output=True, text=True,
                         timeout=60, env=dict(os.environ, TZ="UTC"))
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["errors"] == [], out["errors"]
    out["raw"] = out["screen"]
    out["screen"] = fill_ticks(out["screen"], out["els"])
    return out


def versions(extra=None, product2=PRODUCT2, product1=PRODUCT1):
    v2 = {"id": V2, "sentence": "You paste earlier copies from the keyboard, not from an app.", "idea": "Clipboard", "signer": "jonathan",
          "at": SIGNED, "current": True, "replaces": [V1], "reason": "iOS does not let an app read the clipboard in the background",
          "product": product2, "part_notes": [], "drop_reasons": []}
    v1 = {"id": V1, "sentence": "An app saves everything you copy, so you can paste it again later.", "idea": "Clipboard",
          "signer": "jonathan", "at": "2026-11-28T11:00:00Z", "current": False, "replaces": [], "reason": "",
          "product": product1, "part_notes": [], "drop_reasons": []}
    return {"changes": [v2, v1] + (extra or [])}


PARTS2 = {"choice-jonathan-groundwork": "kept", "choice-jonathan-laptoplink": "kept", "choice-jonathan-keyboardrow": "new", "choice-jonathan-pins": "kept",
          "choice-jonathan-history": "kept", "choice-jonathan-accountsignin": "dropped", "choice-jonathan-copyalerts": "dropped", "choice-jonathan-backgroundsaver": "dropped"}
NAMES = {"choice-jonathan-groundwork": "Groundwork", "choice-jonathan-laptoplink": "Laptop link", "choice-jonathan-keyboardrow": "Keyboard row",
         "choice-jonathan-pins": "Pins", "choice-jonathan-history": "History", "choice-jonathan-accountsignin": "Account sign-in",
         "choice-jonathan-copyalerts": "Copy alerts", "choice-jonathan-backgroundsaver": "Background saver"}


def graph(vid, parts):
    return {"version": vid, "links": [], "paths": [], "parts": parts,
            "items": [{"kind": "Choice", "id": k, "name": NAMES[k]} for k in parts]}


def helper(hid, name, answer, task, heard_at, person=None):
    return {"id": hid, "name": name, "tool": "codex", "answer": answer, "works": [{"id": "w-" + hid, "title": task}],
            "heard": heard_at is not None, "heard_at": heard_at, "built": [], "built_before_heard": 0}


def rec(hid, name, laptop, last_seen, person=None):
    return {"id": hid, "name": name, "tool": "codex", "person": person, "laptop": laptop, "works": [],
            "heard": [], "last_seen": last_seen}


HELPERS2 = [
    helper("agent-emma-claude1", "emma-claude", "stop", "Copy alerts", HEARD),
    helper("agent-jonathan-opencode", "jonathan-opencode", "warning", "Laptop link", HEARD),
    helper("agent-emma-claude2", "emma-claude-2", "warning", "Pins", HEARD),
    helper("agent-matthew-codex2", "matthew-codex-2", "carry on", "History", HEARD),
    helper("agent-matthew-codex1", "matthew-codex-1", "stop", "Account sign-in", None),   # the sorting answers "stop" before it has heard
]
RECS = [rec("agent-emma-claude1", "emma-claude", "emma", HEARD),
        rec("agent-jonathan-opencode", "jonathan-opencode", "jonathan", HEARD),
        rec("agent-emma-claude2", "emma-claude-2", "emma", HEARD),
        rec("agent-matthew-codex2", "matthew-codex-2", "matthew", HEARD),
        rec("agent-matthew-codex1", "matthew-codex-1", "matthew", "2026-11-28T11:00:33Z")]
LAPTOPS2 = [{"copy": "jonathan", "signed_here": True, "has_it_at": SIGNED},
            {"copy": "emma", "signed_here": False, "has_it_at": HEARD},
            {"copy": "matthew", "signed_here": False, "has_it_at": HEARD}]


OPENING = "The team changed the product at 11:02: You paste earlier copies from the keyboard, not from an app."


def change2(helpers=None, laptops=None):
    return {"found": True, "current": True, "version": {"id": V2}, "helpers": copy.deepcopy(HELPERS2 if helpers is None else helpers),
            "laptops": copy.deepcopy(LAPTOPS2 if laptops is None else laptops), "coverage": "x",
            "opening": {"agent-matthew-codex1": OPENING}}


def spec(after=48, vid=V2, changes=None, answer=None, parts=PARTS2, recs=None, hash_=None, copies_over=None, extra=None):
    """A page 'after' seconds after the signing (the session clock is the newest record's time)."""
    served = "2026-12-01T18:01:22Z"
    newest = "2026-11-28T11:%02d:%02dZ" % divmod(2 * 60 + after, 60) if after < 3600 else SIGNED
    copies = {"copy": "jonathan-replay", "replay_of": "jonathan", "served_at": served, "own_records": 0, "person": "jonathan",
              "others": [{"copy": c, "newest_record_at": newest, "last_received_at": served} for c in ("jonathan", "emma", "matthew")]}
    copies.update(copies_over or {})
    a = {"/api/copies": copies, "/api/changes": changes or versions(),
         "/api/helpers": {"helpers": copy.deepcopy(RECS if recs is None else recs)},
         "/api/changes/" + V2: answer or change2(),
         "/api/graph?version=" + V2: graph(V2, parts),
         "/api/changes/" + V1: {"found": True, "current": False, "version_id": V1, "helpers": [],
                                "laptops": [{"copy": "jonathan", "signed_here": True, "has_it_at": "2026-11-28T11:00:00Z"}]},
         "/api/graph?version=" + V1: graph(V1, {k: "new" for k in PARTS2 if k != "choice-jonathan-keyboardrow"})}
    a.update(extra or {})
    return {"defaults": False, "hash": hash_ or "#/change/" + vid, "answers": a}


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def goes(html):
    return re.findall(r'data-go="([^"]*)"', html)


# ---- the frame around the page ----

def test_top_bar_crumbs_and_no_lit_row():
    out = run_screen(spec())
    assert text(out["tb"]).startswith("Product › How it got here › v2")
    assert 'data-go="#/product">Product<' in out["tb"] and 'data-go="#/product">How it got here<' in out["tb"]
    assert "searchbox" not in out["tb"] and "Search" not in out["tb"] and "New change" in out["tb"]
    assert 'class="ni act"' not in out["sb"]


def test_the_page_reads_the_change_the_version_list_the_graph_and_asks_again_every_two_seconds():
    out = run_screen(spec(extra={}))
    assert "/api/changes/" + V2 in out["fetched"] and "/api/graph?version=" + V2 in out["fetched"]
    out = run_screen(dict(spec(), steps=[{"fire": 2000}]))
    assert out["fetched"].count("/api/changes/" + V2) >= 3  # the watch, the probe, the next round


# ---- head ----

def test_head_pill_only_after_thirty_seconds():
    page = run_screen(spec(48))["screen"]
    assert '<span class="tag">v2</span><span class="pill attn">' in page
    assert "1 not heard for 48 s" in text(page)
    assert "not heard for" not in run_screen(spec(29))["screen"]
    assert "1 not heard for 30 s" in text(run_screen(spec(30))["screen"])
    # everyone heard: no pill, however long ago
    heard = change2([dict(h, heard=True, heard_at="2026-11-28T11:02:05Z", answer=h["answer"] or "stop") for h in HELPERS2])
    assert "not heard for" not in run_screen(spec(300, answer=heard))["screen"]


def test_head_counts_every_helper_not_heard():
    two = [dict(h) for h in HELPERS2]
    two[0].update(heard=False, heard_at=None, answer=None)
    page = run_screen(spec(75, answer=change2(two)))["screen"]
    assert "2 not heard for 1 min" in text(page)


def test_the_head_has_no_dots_button():
    page = run_screen(spec())["screen"]
    assert 'class="ib' not in page.split('<h1 class="d-title">')[0]


# ---- title, signed line, reason ----

def test_title_and_signed_line_with_a_replaced_version():
    page = run_screen(spec())["screen"]
    assert '<h1 class="d-title">You paste earlier copies from the keyboard, not from an app.</h1>' in page
    assert "Jonathan made this at 11:02, 48 s ago, replacing v1" in text(page)
    assert '<span class="av">J</span>' in page
    assert f'<span class="tag" data-go="#/change/{V1}">v1</span>' in page


def test_signed_line_of_a_first_version_ends_after_the_time():
    ch = versions()
    ch["changes"][0].update(replaces=[])
    page = run_screen(spec(changes=ch))["screen"]
    assert "Jonathan made this at 11:02, 48 s ago" in text(page) and "replacing" not in page
    assert f"#/change/{V1}" not in page.split('class="props')[0]


def test_reason_line_is_the_signed_reason_and_left_out_when_empty():
    assert "Jonathan: “iOS does not let an app read the clipboard in the background”" in text(run_screen(spec())["screen"])
    ch = versions()
    ch["changes"][0]["reason"] = ""
    page = run_screen(spec(changes=ch))["screen"]
    assert "ch-said" not in page and "Jonathan:" not in page
    assert "Written from" not in page


# ---- summary ----

def test_summary_names_dropped_new_and_counts_kept():
    page = run_screen(spec())["screen"]
    assert re.search(r'<span class="k red">Dropped</span>Account sign-in, Background saver, Copy alerts<span class="gap"></span>'
                     r'<span class="k acc">New</span>Keyboard row<span class="gap"></span><span class="k">4 kept</span>'
                     r'<span class="lnk ch-allp" data-ch-tab="parts">All 8 parts</span>', page)


def test_a_replaced_version_has_no_parts_link_since_it_has_no_tabs_to_open():
    page = run_screen(spec(hash_="#/change/" + V1))["screen"]
    assert "All 7 parts" not in page and 'class="sum"' not in page and "data-ch-tab" not in page


def test_summary_leaves_out_dropped_when_nothing_dropped():
    parts = {k: ("kept" if v == "dropped" else v) for k, v in PARTS2.items()}
    page = run_screen(spec(parts=parts))["screen"]
    assert "Dropped" not in page and "7 kept" in text(page)


# ---- what the idea became ----

def test_became_with_both_products_strikes_the_old_one():
    page = run_screen(spec())["screen"]
    assert "What Clipboard became" in page
    assert f'<div class="was">{PRODUCT1}</div><div class="now"><span>{PRODUCT2}</span></div>' in page


def test_became_with_only_this_products_has_no_strike_line():
    page = run_screen(spec(changes=versions(product1=None)))["screen"]
    assert "What Clipboard became" in page and 'class="was"' not in page
    assert PRODUCT2 in page


def test_became_with_neither_is_left_out():
    page = run_screen(spec(changes=versions(product1=None, product2=None)))["screen"]
    assert "became" not in page


# ---- tabs and table ----

def test_tabs():
    page = run_screen(spec())["screen"]
    assert '<span class="tab act" data-ch-tab="helpers">AI helpers<span class="n">5</span></span>' in page
    assert '<span class="tab" data-ch-tab="parts">Parts<span class="n">8</span></span>' in page


def test_groups_come_not_heard_first_then_heard_each_by_name():
    page = run_screen(spec())["screen"]
    assert "Name Task What it did Heard" in text(page)
    assert page.index('thd">Has not heard') < page.index('thd">Heard')
    assert re.search(r'Has not heard<span class="n">1</span>', page) and re.search(r'>Heard<span class="n">4</span>', page)
    names = re.findall(r'<span class="nm"><span class="av">\w</span><span class="ch-nm" title="[\w-]+">([\w-]+)', page)
    assert names == ["matthew-codex-1", "emma-claude", "emma-claude-2", "jonathan-opencode", "matthew-codex-2"]   # each group sorted by name


def test_a_heard_row_has_avatar_task_pill_wait_and_link():
    page = run_screen(spec())["screen"]
    row = re.search(r'<div class="tr g5" data-go="#/helpers/agent-emma-claude1">.*?</div>', page).group(0)
    assert '<span class="av">E</span><span class="ch-nm" title="emma-claude">emma-claude</span>' in row and "Copy alerts" in row
    assert '<span class="dot stop"></span>Stopped' in row and '<span class="secs">7 s</span>' in row
    assert "yours" not in row
    assert '<span class="dot warned"></span>Warned' in page and '<span class="dot go"></span>Carried on' in page
    assert re.search(r'agent-jonathan-opencode">.*?jonathan-opencode</span><span class="mine">yours</span>.*?Laptop link.*?Warned.*?<span class="secs">7 s</span>', page)
    assert re.search(r'agent-matthew-codex2">.*?Carried on.*?<span class="secs">7 s</span>', page)


def test_a_task_joins_the_titles_of_its_works():
    two = copy.deepcopy(HELPERS2)
    two[0]["works"].append({"id": "w2", "title": "Background saver"})
    page = run_screen(spec(answer=change2(two)))["screen"]
    assert "Copy alerts, Background saver" in page


def test_a_not_heard_row_is_dashed_amber_and_counts_the_wait():
    page = run_screen(spec(48))["screen"]
    row = re.search(r'<div class="tr g5 unheard">.*?</div>', page).group(0)
    assert '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>' in row
    assert '<span class="secs">waiting 48 s</span>' in row
    assert "waiting 12 s" in run_screen(spec(12))["screen"]


def test_not_heard_row_opens_with_the_explanation_and_the_last_step():
    page = run_screen(spec(48))["screen"]
    assert "<b>No step since 11:00.</b> It has either stopped or is in the middle of work it started before the change." in page
    assert ("It will hear at its next step, and anything it builds before then is marked “built before it heard”. "
            "Nothing for you to do: if it has stopped, its owner starts it again.") in page
    assert "Copy a message for its owner" in page
    assert f'<span class="btn sm" data-go="#/helpers/agent-matthew-codex1">Open matthew-codex-1</span>' in page


def test_the_explanation_names_the_owner_when_the_helper_has_a_person():
    recs = copy.deepcopy(RECS)
    recs[4]["person"] = "matthew"
    page = run_screen(spec(recs=recs))["screen"]
    assert "if it has stopped, Matthew starts it again." in page and "Copy a message for Matthew" in page


def test_the_explanation_leaves_out_the_last_step_when_there_is_none():
    recs = copy.deepcopy(RECS)
    recs[4]["last_seen"] = None
    page = run_screen(spec(recs=recs))["screen"]
    assert "No step since" not in page and '<div class="open"><span>It has either stopped' in page


def test_yours_is_the_helper_on_this_laptop():
    recs = copy.deepcopy(RECS)
    recs[0]["person"], recs[1]["person"] = "emma", "jonathan"
    page = run_screen(spec(recs=recs, copies_over={"person": "emma"}))["screen"]
    assert re.search(r'emma-claude</span><span class="mine">yours</span>', page)
    assert page.count('class="mine"') == 1


# ---- right panel ----

def test_laptops_that_have_it():
    page = run_screen(spec(48))["screen"]
    side = page.split('<aside class="props')[1]
    assert re.search(r'<span class="k" title="jonathan">jonathan</span><span class="v">made here</span>', side)
    assert re.search(r'<span class="k" title="emma">emma</span><span class="v"><span class="secs">7 s</span></span>', side)
    assert re.search(r'<span class="k" title="matthew">matthew</span><span class="v"><span class="secs">7 s</span>'
                     r'<span class="attn s12">1 helper not heard</span></span>', side)


def test_a_laptop_that_has_not_it_shows_nothing_and_two_helpers_are_plural():
    lap = copy.deepcopy(LAPTOPS2)
    lap[2]["has_it_at"] = None
    two = copy.deepcopy(HELPERS2)
    two[3].update(heard=False, heard_at=None, answer=None)  # matthew-codex-2 has not heard either
    page = run_screen(spec(answer=change2(two, lap)))["screen"]
    assert re.search(r'<span class="k" title="matthew">matthew</span><span class="v"><span class="attn s12">2 helpers not heard</span></span>', page)
    lap[1]["has_it_at"] = None
    page = run_screen(spec(answer=change2(None, lap)))["screen"]
    assert re.search(r'<span class="k" title="emma">emma</span><span class="v"></span>', page)


def test_a_late_arrival_is_a_duration():
    lap = copy.deepcopy(LAPTOPS2)
    lap[1]["has_it_at"] = "2026-11-28T11:08:00Z"
    page = run_screen(spec(answer=change2(None, lap)))["screen"]
    assert '<span class="k" title="emma">emma</span><span class="v"><span class="secs">6 min</span>' in page


def test_replaces_and_replaced_by_nothing_yet():
    side = run_screen(spec())["screen"].split('<aside class="props')[1]
    assert f'<span class="k">Replaces</span><span class="v"><span class="tag" data-go="#/change/{V1}">v1</span><span class="t2">by Jonathan</span>' in side
    assert "An app saves everything you copy, so you can paste it again later. Confirmed at 11:00." in text(side)
    assert '<span class="k">Replaced by</span><span class="v t3">Nothing yet</span>' in side


def test_replaced_by_links_the_later_version():
    v3 = {"id": V3, "sentence": "s", "idea": "Clipboard", "signer": "emma", "at": "2026-11-28T11:30:00Z",
          "current": True, "replaces": [V2], "reason": "", "product": None, "part_notes": [], "drop_reasons": []}
    ch = versions([v3])
    ch["changes"][0]["current"] = False
    side = run_screen(spec(changes=ch, answer={"found": True, "current": False, "version_id": V2, "helpers": [], "laptops": LAPTOPS2}
                           ))["screen"].split('<aside class="props')[1]
    assert f'<span class="k">Replaced by</span><span class="v"><span class="tag" data-go="#/change/{V3}">v3</span><span class="t2">by Emma</span>' in side


def test_a_first_version_has_no_replaces_block():
    side = run_screen(spec(hash_="#/change/" + V1))["screen"].split('<aside class="props')[1]
    assert "Replaces<" not in side and "Replaced by" in side
    assert f'data-go="#/change/{V2}">v2</span><span class="t2">by Jonathan' in side


def test_foot_goes_to_the_graph():
    side = run_screen(spec())["screen"].split('<aside class="props')[1]
    assert 'data-go="#/graph">See it in the Graph</span>' in side


# ---- a replaced version and an unknown id ----

def test_a_replaced_version_has_no_tabs_or_table_but_the_rest():
    page = run_screen(spec(hash_="#/change/" + V1))["screen"]
    assert 'class="tabs"' not in page and 'class="th g5"' not in page and "not heard for" not in page
    assert "An app saves everything you copy, so you can paste it again later." in page
    assert "Jonathan made this at 11:00, 2 min ago" in text(page)
    assert "Replaces" not in page.split('<aside class="props')[1]
    assert '<span class="k" title="jonathan">jonathan</span><span class="v">made here</span>' in page


def test_an_unknown_id_shows_the_frame_and_one_line():
    out = run_screen(spec(hash_="#/change/nope"))
    assert out["screen"] == '<div class="nb note">No change with this id here.</div>'
    assert "Product" in out["sb"] and "New change" in out["tb"]


def test_a_signed_version_with_no_answer_yet_shows_nothing():
    out = run_screen(spec(extra={"/api/changes/" + V2: None}))
    assert "d-title" not in out["screen"]


# ---- going between versions and screens ----

def test_pressing_the_replaced_tag_opens_that_page_and_a_new_page_is_watched():
    out = run_screen(dict(spec(), steps=[{"click": {"attrs": {"data-go": f"#/change/{V1}"}}}]))
    last = out["steps"][-1]
    assert last["hash"] == f"#/change/{V1}"
    assert "An app saves everything you copy" in last["screen"] and 'class="tabs"' not in last["screen"]
    assert "/api/changes/" + V1 in out["fetched"] and "/api/graph?version=" + V1 in out["fetched"]


def test_every_link_goes_where_it_is_drawn_to():
    out = run_screen(spec())
    page = out["screen"]
    assert sorted(set(goes(page))) == sorted({f"#/change/{V1}", "#/graph", "#/helpers/agent-matthew-codex1", "#/helpers/agent-emma-claude1", "#/helpers/agent-jonathan-opencode",
                                              "#/helpers/agent-emma-claude2", "#/helpers/agent-matthew-codex2"})
    assert sorted(set(goes(out["tb"]))) == ["#/new", "#/product"]


def test_the_screen_leaves_no_console_errors_and_survives_missing_data():
    out = run_screen(spec(extra={"/api/graph?version=" + V2: None, "/api/helpers": {"helpers": []}}, recs=[]))
    assert out["errors"] == [] and "d-title" in out["screen"]
    assert "No step since" not in out["screen"] and "Copy a message for its owner" in out["screen"]


def test_going_to_another_version_stops_the_old_watches_and_starts_new_ones():
    def counts(steps):
        f = run_screen(dict(spec(), steps=steps))["fetched"]
        return {p: f.count(p) for p in ("/api/changes/" + V2, "/api/graph?version=" + V2, "/api/changes/" + V1, "/api/graph?version=" + V1)}
    once = counts([{"click": f"#/change/{V1}"}])
    more = counts([{"click": f"#/change/{V1}"}, {"fire": 2000}, {"fire": 2000}])
    assert more["/api/changes/" + V2] == once["/api/changes/" + V2] and more["/api/graph?version=" + V2] == once["/api/graph?version=" + V2]
    assert more["/api/changes/" + V1] > once["/api/changes/" + V1] and more["/api/graph?version=" + V1] > once["/api/graph?version=" + V1]


def test_the_not_heard_pill_is_grey_dashed_at_first_and_amber_once_late():
    for after, want in ((12, '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>'),
                        (29, '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>'),
                        (30, '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>'),
                        (48, '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>')):
        row = re.search(r'<div class="tr g5 unheard">.*?</div>', run_screen(spec(after))["screen"]).group(0)
        assert want in row, after


def test_the_counters_tick_in_their_own_elements_and_the_rest_of_the_page_is_not_replaced():
    out = run_screen(dict(spec(48), steps=[{"clock": 5000}, {"interval": True}]))
    first, last = out["raw"], out["steps"][-1]["screen"]
    assert last == first                     # the page's html is the same: only counters changed
    assert 'id="ch-ago"' in first and 'id="ch-late"' in first and 'id="ch-wait-0"' in first
    assert out["els"]["ch-ago"] == "53 s" and out["els"]["ch-late"] == "53 s" and out["els"]["ch-wait-0"] == "53 s"
    assert "48 s" not in first


def test_crossing_thirty_seconds_replaces_the_page_once_for_the_pill():
    out = run_screen(dict(spec(20), steps=[{"clock": 15000}, {"interval": True}]))
    assert "ch-late" not in out["steps"][0]["screen"]
    assert "ch-late" in out["steps"][-1]["screen"] and out["els"]["ch-late"] == "35 s"


def test_names_sort_naturally():
    many = [helper("h%d" % i, "claude-%d" % i, "stop", "t", HEARD) for i in (10, 2, 1)]
    page = run_screen(spec(answer=change2(many)))["screen"]
    assert re.findall(r'<span class="ch-nm" title="([\w-]+)"', page) == ["claude-1", "claude-2", "claude-10"]


def test_a_long_name_is_one_line_with_its_full_name_and_yours_stays():
    long = "jonathan-opencode-with-a-very-long-name-that-runs-past-its-column"
    hs = copy.deepcopy(HELPERS2)
    hs[1]["name"] = long
    page = run_screen(spec(answer=change2(hs)))["screen"]
    assert f'<span class="ch-nm" title="{long}">{long}</span><span class="mine">yours</span>' in page


def test_a_long_laptop_name_has_its_full_name_in_a_title():
    lap = copy.deepcopy(LAPTOPS2)
    lap[1]["copy"] = "emma-the-very-long-laptop-name"
    page = run_screen(spec(answer=change2(None, lap)))["screen"]
    assert '<span class="k" title="emma-the-very-long-laptop-name">emma-the-very-long-laptop-name</span>' in page


def test_the_copy_button_uses_the_frames_copy_icon():
    page = run_screen(spec())["screen"]
    assert '<rect x="5" y="5" width="6.5" height="6.5" rx="1.2"/>' in page.split("Copy a message")[0].split('<div class="acts">')[-1]


def test_the_copy_button_copies_the_line_the_helper_hears_at_its_next_step():
    page = run_screen(spec())["screen"]
    btn = re.search(r'<button type="button" class="btn sm" data-copy="([^"]*)">', page)
    assert btn and htmllib.unescape(btn.group(1)) == OPENING


def test_no_copy_button_when_the_page_has_no_line_for_the_helper():
    ans = change2()
    ans["opening"] = {}
    page = run_screen(spec(answer=ans))["screen"]
    assert "data-copy" not in page and "Copy a message" not in page and "Open matthew-codex-1" in page


def test_the_parts_tab_lists_the_parts_and_all_parts_opens_it():
    out = run_screen(dict(spec(), steps=[{"click": {"attrs": {"data-ch-tab": "parts"}}}]))
    page = out["steps"][-1]["screen"]
    t = text(page)
    assert '<span class="tab act" data-ch-tab="parts">Parts' in page and "Has not heard" not in t
    assert "Dropped 3 Account sign-in Background saver Copy alerts New 1 Keyboard row Kept 4" in t
    assert 'class="lnk ch-allp" data-ch-tab="parts">All 8 parts' in page


def test_yours_by_laptop_when_the_helper_has_no_person():
    page = run_screen(spec(copies_over={"replay_of": "matthew", "person": None}))["screen"]
    assert re.findall(r'title="([\w-]+)">[\w-]+</span><span class="mine">yours', page) == ["matthew-codex-1", "matthew-codex-2"]


def test_an_unknown_id_is_asked_once_and_never_again():
    out = run_screen(dict(spec(hash_="#/change/nope"), steps=[{"fire": 2000}, {"fire": 2000}, {"interval": True}]))
    assert out["fetched"].count("/api/changes/nope") == 1
    assert [p for p in out["fetched"] if "version=nope" in p] == []
    assert out["screen"] == '<div class="nb note">No change with this id here.</div>'


def test_a_stale_answer_for_the_old_id_is_not_drawn():
    hold = ("window.held = []; App.get = function () { return new Promise(function (r) { window.held.push(r); }); };"
            " App.watch = function () { return { stop: function () {} }; }; 1")
    old, new = json.dumps(change2()), json.dumps({"found": True, "current": False, "version_id": V1, "helpers": [], "laptops": []})
    out = run_screen(dict(spec(hash_="#/graph"), steps=[
        {"eval": hold}, {"hash": "#/change/" + V2}, {"hash": "#/change/" + V1},
        {"eval": f"window.held[0]({old}); 1"},      # the answer for the id left behind arrives late
        {"eval": f"window.held[1]({new}); 1"}]))
    after_stale, after_new = out["steps"][-2]["screen"], out["steps"][-1]["screen"]
    assert after_stale == "" and "d-title" not in after_stale
    assert "An app saves everything you copy" in after_new and "not heard" not in after_new


# ---- say it back: the helper's own line under its row in the Heard group ----

import html as htmllib

LINE = "Copies go to the laptop only; I am taking the account check out of the laptop link."
HOSTILE = [
    "<img src=x onerror=alert(1)>",
    "</span><script>alert(1)</script>",
    '"><b onmouseover=alert(2)>x</b> & \'q\'',
    "x" * 200,
    "line one line two ‮ reversed ⁦ isolated",
]


def with_said(lines):
    helpers = copy.deepcopy(HELPERS2)
    for h in helpers:
        h["said"] = lines.get(h["id"])
        h["said_at"] = "2026-11-28T11:03:10Z" if lines.get(h["id"]) else None
    return change2(helpers)


def saylines(html):
    return re.findall(r'<div class="ch-sayline" title="([^"]*)">([^<]*)</div>', html)


def test_a_line_sits_under_its_helpers_row_in_the_heard_group():
    out = run_screen(spec(answer=with_said({"agent-jonathan-opencode": LINE})))
    html = out["screen"]
    want = "Said back: “" + LINE + "”"
    assert saylines(html) == [(want, want)]
    assert html.index("emma-claude-2") < html.index("jonathan-opencode") < html.index("ch-sayline") < html.index("matthew-codex-2")
    # it belongs to the Heard group: after the Heard heading, never in Has not heard
    assert html.index("ch-sayline") > html.index('<div class="thd">Heard')


def test_no_line_means_nothing_under_the_row():
    for answer in (with_said({}), change2()):   # no line, and an answer with no `said` field at all
        out = run_screen(spec(answer=answer))
        assert "ch-sayline" not in out["screen"] and "Said back" not in out["screen"]


def test_a_helper_that_has_not_heard_shows_no_line_even_with_one():
    out = run_screen(spec(answer=with_said({"agent-matthew-codex1": LINE})))
    assert "Said back" not in out["screen"]


@pytest.mark.parametrize("hostile", HOSTILE)
def test_a_hostile_line_is_only_ever_text(hostile):
    out = run_screen(spec(answer=with_said({"agent-jonathan-opencode": hostile})))
    html = out["screen"]
    assert "<script" not in html and "<img" not in html and "<b onmouseover" not in html
    assert not re.search(r"<(?!/?(?:div|span|aside|section|h1|svg|path|rect|circle|g|kbd|b|button)\b)", html)
    got = saylines(html)
    assert len(got) == 1
    assert htmllib.unescape(got[0][0]) == htmllib.unescape(got[0][1]) == "Said back: “" + hostile + "”"
