"""The AI helpers screen (docs/app-screens.md), run in node through tests/js/app_harness.cjs with the saved
example's own helpers: the table by laptop, the three chips, the selection and the side panel."""

import copy
import html as htmllib
import re

import pytest

from test_pageserver import run_app

SCREEN = "screen-helpers.js"
VER = "version-maya-v2"
SIGNED = "2026-11-28T11:02:00Z"
NOW = "2026-11-28T11:02:48Z"      # 48 seconds after the signing


def fill(snap):
    """The values that tick sit in their own elements the screen fills in place: put them back into the html."""
    snap["raw"] = snap["screen"]
    snap["screen"] = re.sub(r'id="(hp-(?:wait-\d+|pwait))"></span>',
                            lambda m: 'id="%s">%s</span>' % (m.group(1), snap["els"].get(m.group(1), "")), snap["screen"])
    return snap


def go(spec_, *files):
    out = run_app(spec_, SCREEN, *files)
    fill(out)
    for st in out["steps"]:
        fill(st)
    return out


def helper(hid, name, tool, person, laptop, works, last_seen=None, heard_at=None):
    return {"id": hid, "name": name, "tool": tool, "person": person, "laptop": laptop,
            "works": [{"id": "w-" + t, "title": t, "choices": []} for t in works], "last_seen": last_seen,
            "heard": [{"version": VER, "heard": bool(heard_at), "at": heard_at}]}


HEARD = "2026-11-28T11:02:07Z"   # the four helpers that heard, all at 11:02:07 in the example
HELPERS = [
    helper("agent-theo-codex2", "theo-codex-2", "codex", None, "theo", ["Shift tables"], HEARD, HEARD),
    helper("agent-theo-codex1", "theo-codex-1", "codex", None, "theo", ["Google sign-in"], "2026-11-28T11:00:33Z"),
    helper("agent-priya-claude2", "priya-claude-2", "claude-code", None, "priya", ["Dashboard"], HEARD, HEARD),
    helper("agent-priya-claude1", "priya-claude", "claude-code", None, "priya", ["Drag-to-swap"], HEARD, HEARD),
    helper("agent-maya-opencode", "maya-opencode", "opencode", None, "maya", ["Reminders"], HEARD, HEARD),
]
# each helper's entry in the change's sorting: its answer and why, and the path from the version to its work
SORTING = {
    "agent-maya-opencode": ("warning", [{"way": "needs", "choice": "c-rem", "choice_title": "Reminders"}], {"items": [], "links": []}),
    "agent-priya-claude1": ("stop", [{"way": "dropped choice", "choice": "c-drag", "choice_title": "Drag-to-swap"}],
                            {"items": [{"id": "c-cal", "kind": "Choice", "name": "Calendar view"}, {"id": "c-drag", "kind": "Choice", "name": "Drag-to-swap"}],
                             "links": [{"link": "DROPS", "from": VER, "to": "c-cal"}, {"link": "PART_OF", "from": "c-drag", "to": "c-cal"}]}),
    "agent-priya-claude2": ("warning", [], {"items": [], "links": []}),
    "agent-theo-codex1": ("stop", [{"way": "dropped choice", "choice": "c-g", "choice_title": "Google sign-in"}],
                          {"items": [{"id": "c-g", "kind": "Choice", "name": "Google sign-in"}], "links": [{"link": "DROPS", "from": VER, "to": "c-g"}]}),
    "agent-theo-codex2": ("carry on", [], {"items": [], "links": []}),
}
OPENING = {  # the change answer's `opening`: the line the page server works out with the hooks' code, for every helper
    "agent-maya-opencode": "Maya made a change at 11:02. Your task may be affected.",
    "agent-priya-claude1": "Calendar view was dropped by Maya at 11:02, and Drag-to-swap with it. Drag-to-swap was your task. Stop.",
    "agent-priya-claude2": "Maya made a change at 11:02. Your task may be affected.",
    "agent-theo-codex1": "Google sign-in was dropped by Maya at 11:02. That was your task. Stop.",
    "agent-theo-codex2": "Maya made a change at 11:02. Your task carries on."}
ANSWERS = {  # helper id: (answer, seconds to hear)
    "agent-maya-opencode": ("warning", 7), "agent-priya-claude1": ("stop", 7), "agent-priya-claude2": ("warning", 7),
    "agent-theo-codex1": (None, None), "agent-theo-codex2": ("carry on", 7)}


def spec(everyone_heard=False, built=None, helpers=None, now=NOW, replaces=(), **extra):
    helpers = HELPERS if helpers is None else helpers
    paths, sorted_helpers = [], []
    for h in helpers:
        answer, secs = ANSWERS.get(h["id"], (None, None))
        if everyone_heard and answer is None:
            answer, secs = "stop", 360
        heard_at = None
        if secs is not None:
            heard_at = "2026-11-28T11:%02d:%02dZ" % divmod(2 * 60 + secs, 60)
        paths.append({"helper": h["id"], "name": h["name"], "answer": answer, "lit": heard_at is not None,
                      "heard_at": heard_at, "path": {"items": [], "links": []}})
        sans, why, spath = SORTING.get(h["id"], (None, [], {"items": [], "links": []}))
        sorted_helpers.append({"id": h["id"], "built": [], "built_before_heard": (built or {}).get(h["id"], 0), "answer": sans, "why": why, "path": spath})
    return dict({
        "hash": "#/helpers", "person": "maya",
        "answers": {
            "/api/changes": {"changes": [{"id": VER, "sentence": "Volunteers sign up by text message, not in an app.",
                                          "idea": "Shift Match", "signer": "maya", "at": SIGNED, "current": True, "replaces": list(replaces)}]},
            "/api/graph?version=" + VER: {"version": VER, "items": [], "links": [], "parts": {}, "paths": paths},
            "/api/changes/" + VER: {"found": True, "helpers": sorted_helpers,
                                    "opening": {h["id"]: OPENING.get(h["id"]) for h in helpers},
                                    "dropped": [{"id": "c-cal", "title": "Calendar view"}, {"id": "c-drag", "title": "Drag-to-swap"}, {"id": "c-g", "title": "Google sign-in"}]},
            "/api/helpers": {"helpers": helpers},
            "/api/copies": {"copy": "maya", "replay_of": None, "served_at": now, "own_records": 0, "person": "maya",
                            "others": [{"copy": c, "newest_record_at": now, "last_received_at": now}
                                       for c in ("maya", "priya", "theo")]}},
    }, **extra)


def run(*args, **kw):
    return go(spec(*args, **kw))


def rows(html):
    """Each table row: selected or not, its link and its text."""
    out = []
    for m in re.finditer(r'<div class="tr h6 hp-row( sel)?" data-go="([^"]*)">(.*?)</div>(?=<div class="(?:tr|thd)|</div>)', html, re.S):
        out.append({"sel": bool(m.group(1)), "go": m.group(2), "text": re.sub(r"<[^>]+>", " ", m.group(3))})
    return out


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def groups(html):
    return [text(g) for g in re.findall(r'<div class="thd">(.*?)</div>', html, re.S)]


def names(html):
    return re.findall(r'class="av">\w</span><span class="hp-name" title="[^"]*">([^<]*)</span>', html)


def panel(out):
    m = re.search(r'<aside class="hpanel">.*?</aside>', out["screen"], re.S)
    return m.group(0) if m else None


def pill_of(row_text):
    return re.search(r"(Stopped|Warned|Carried on|Not heard yet)", row_text).group(1)


# ---- the table ----

def test_the_table_is_grouped_by_laptop_this_laptop_first_and_counted():
    out = run()
    assert groups(out["screen"]) == ["maya 1 (this laptop)", "priya 2", "theo 2"]
    assert names(out["screen"]) == ["maya-opencode", "priya-claude", "priya-claude-2", "theo-codex-1", "theo-codex-2"]
    assert text(out["tb"]).startswith("AI helpers Mine All laptops Not heard")
    assert "Helper Task What it heard" in text(out["screen"]) and "Built before it heard" not in text(out["screen"])


def test_a_helper_with_no_laptop_is_in_a_last_group_with_no_name():
    lost = helper("zed", "zed-helper", "other-tool", None, None, [])
    out = run(helpers=HELPERS + [lost])
    assert groups(out["screen"])[-1] == "1" and len(groups(out["screen"])) == 4
    assert "zed-helper" in out["screen"] and "other-tool" in out["screen"]
    assert "yours" not in re.search(r"zed-helper.*", out["screen"]).group(0).split("</div>")[0]


def by_name(html):
    return {re.search(r"([a-z]+-[a-z0-9-]+)", r["text"]).group(1): re.sub(r"\s+", " ", r["text"]).strip() for r in rows(html)}


def test_every_row_has_the_name_the_program_under_it_the_task_the_pill_and_the_first_line_heard():
    by = by_name(run()["screen"])
    assert by["maya-opencode"] == "M maya-opencode yours OpenCode Reminders Warned Maya made a change at 11:02. Your task may be affected."
    assert by["priya-claude"] == ("P priya-claude Claude Code Drag-to-swap Stopped Calendar view was dropped by Maya at 11:02, "
                                  "and Drag-to-swap with it. Drag-to-swap was your task. Stop.")
    assert by["priya-claude-2"] == "P priya-claude-2 Claude Code Dashboard Warned Maya made a change at 11:02. Your task may be affected."
    assert by["theo-codex-1"] == ("T theo-codex-1 Codex Google sign-in Not heard yet Waiting for its next step. "
                                  "It will hear: “Google sign-in was dropped by Maya at 11:02. That was your task. Stop.”")
    assert by["theo-codex-2"] == "T theo-codex-2 Codex Shift tables Carried on Maya made a change at 11:02. Your task carries on."
    html = run()["screen"]
    assert '<span class="hp-prog">OpenCode</span>' in html
    assert '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>' in html
    assert '<span class="pill"><span class="dot stop"></span>Stopped</span>' in html
    assert '<span class="pill"><span class="dot go"></span>Carried on</span>' in html


def test_the_page_builds_no_line_of_its_own_and_shows_only_when_a_helper_heard_when_the_server_gives_none():
    s = spec()
    opening = s["answers"]["/api/changes/" + VER]["opening"]
    opening["agent-theo-codex2"] = None          # heard, and the graph cannot say the line is still the one it heard
    opening["agent-priya-claude1"] = "Words only the server could write."
    by = by_name(go(s)["screen"])
    assert by["theo-codex-2"] == "T theo-codex-2 Codex Shift tables Carried on Heard at 11:02."
    assert by["priya-claude"].endswith("Stopped Words only the server could write.")
    opening["agent-theo-codex1"] = None          # the frame still calls it not heard, the change answer says it heard: never "Heard at" then
    assert by_name(go(s)["screen"])["theo-codex-1"].endswith("Not heard yet Waiting for its next step.")
    del s["answers"]["/api/changes/" + VER]["opening"]   # a server with no line: no line, and nothing built by the page
    by = by_name(go(s)["screen"])
    assert by["priya-claude"].endswith("Stopped") and by["theo-codex-1"].endswith("Not heard yet Waiting for its next step.")


def test_the_heard_times_are_not_in_the_table_but_the_panel_keeps_the_wait():
    out = run()
    assert " 7 s" not in text(out["screen"].split('<aside')[0]) and "waiting 48 s" not in text(out["screen"].split('<aside')[0])
    assert "48 s" in text(panel(out))


def test_a_helper_before_the_late_mark_waits_too():
    out = run(now="2026-11-28T11:02:10Z")
    assert "Waiting for its next step." in text(out["screen"])
    assert '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>' in out["screen"]
    assert "pill attn" not in out["screen"]


def test_built_before_it_heard_is_a_column_only_when_something_is_in_it():
    out = run(built={"agent-theo-codex1": 2, "agent-maya-opencode": 1})
    assert "Helper Task What it heard Built before it heard" in text(out["screen"]) and "hp-hasbuilt" in out["screen"]
    by = by_name(out["screen"])
    assert by["theo-codex-1"].endswith("Stop.” 2") and by["maya-opencode"].endswith("affected. 1")
    assert by["priya-claude"].endswith("Stop. —")
    none = run()["screen"]
    assert "hp-hasbuilt" not in none and "hp-built" not in none and "Built before it heard" not in none


def test_without_a_current_version_a_row_has_no_pill_and_no_line():
    s = spec()
    s["answers"]["/api/changes"] = {"changes": []}
    out = go(s)
    assert by_name(out["screen"])["theo-codex-1"] == "T theo-codex-1 Codex Google sign-in"
    assert panel(out) is None and "hp-lead" not in out["screen"]


# ---- the change that leads ----

def test_the_change_being_told_leads_with_its_sentence_what_it_dropped_and_how_many_heard():
    out = go(spec(replaces=["version-maya-v1"]))
    html = out["screen"]
    assert html.index("hp-lead") < html.index('class="th h6"')
    assert re.search(r'<div class="hp-q">“Volunteers sign up by text message, not in an app.”</div>', html)
    assert ("Maya’s change at 11:02 dropped Calendar view, Drag-to-swap and Google sign-in. 4 of 5 AI helpers have heard it."
            in text(html))


def test_a_first_version_has_no_dropped_parts_and_every_helper_heard_says_so():
    t = text(go(spec())["screen"])
    assert "Maya made the first version at 11:02. 4 of 5 AI helpers have heard it." in t
    assert "Every AI helper has heard it." in text(go(spec(everyone_heard=True, replaces=["v1"]))["screen"])


# ---- the chips ----

CHIPS = """
function press(f) { var el = document.getElementById('tb');
  el.listeners.click.forEach(function (h) { h({ target: { closest: function (s) { return s.indexOf('[data-hp-filter]') >= 0 ? { getAttribute: function () { return f; } } : null; } } }); }); }
setTimeout(function () { press('mine'); }, 7001);
setTimeout(function () { press('notheard'); }, 7002);
setTimeout(function () { press('all'); }, 7003);
"""


def test_the_three_chips_filter_one_lit_at_a_time(tmp_path):
    f = tmp_path / "chips.js"
    f.write_text(CHIPS, encoding="utf-8")
    out = go(dict(spec(), steps=[{"fire": 7001}, {"fire": 7002}, {"fire": 7003}]), f)
    first = out["tb"]
    assert '<span class="chip on" data-hp-filter="all">All laptops</span>' in first
    mine, nh, allg = out["steps"]
    assert names(mine["screen"]) == ["maya-opencode"] and groups(mine["screen"]) == ["maya 1 (this laptop)"]
    assert '<span class="chip on" data-hp-filter="mine">Mine</span>' in mine["tb"] and mine["tb"].count("chip on") == 1
    assert names(nh["screen"]) == ["theo-codex-1"] and groups(nh["screen"]) == ["theo 1"]
    assert '<span class="chip on" data-hp-filter="notheard">Not heard</span>' in nh["tb"] and nh["tb"].count("chip on") == 1
    assert len(names(allg["screen"])) == 5 and '<span class="chip on" data-hp-filter="all">' in allg["tb"]


def test_mine_follows_the_person_and_not_heard_is_empty_once_everyone_heard(tmp_path):
    f = tmp_path / "chips.js"
    f.write_text(CHIPS, encoding="utf-8")
    out = go(dict(spec(everyone_heard=True), steps=[{"fire": 7002}]), f)
    assert names(out["steps"][0]["screen"]) == []


# ---- selecting ----

def test_the_late_helper_is_selected_by_default_and_the_hash_stays():
    out = run()
    assert out["hash"] == "#/helpers"
    sel = [r for r in rows(out["screen"]) if r["sel"]]
    assert len(sel) == 1 and "theo-codex-1" in sel[0]["text"]
    assert 'class="ph"' in out["screen"] and "theo-codex-1" in panel(out)


def test_with_none_late_no_row_is_selected_and_there_is_no_panel():
    out = run(everyone_heard=True)
    assert not any(r["sel"] for r in rows(out["screen"])) and panel(out) is None


def test_a_row_goes_to_its_helper_and_an_explicit_id_selects_it():
    out = run()
    gos = {re.search(r"([a-z]+-[a-z0-9-]+)", r["text"]).group(1): r["go"] for r in rows(out["screen"])}
    assert gos["priya-claude"] == "#/helpers/agent-priya-claude1" and gos["maya-opencode"] == "#/helpers/agent-maya-opencode"
    s = spec(); s["hash"] = "#/helpers/agent-priya-claude1"
    out = go(s)
    sel = [r for r in rows(out["screen"]) if r["sel"]]
    assert len(sel) == 1 and "priya-claude " in sel[0]["text"] + " " and panel(out) and "priya-claude" in panel(out)
    assert "theo-codex-1" not in panel(out)


def test_pressing_a_row_selects_it_and_the_x_closes_the_panel_even_with_a_late_helper():
    out = go(dict(spec(), steps=[{"click": "#/helpers/agent-maya-opencode"}, {"click": "#/helpers"}]))
    picked, closed = out["steps"]
    assert picked["hash"] == "#/helpers/agent-maya-opencode" and "maya-opencode" in re.search(r'class="ph">(.*?)</div>', picked["screen"]).group(1)
    assert closed["hash"] == "#/helpers" and 'class="hpanel"' not in closed["screen"]
    assert not any(r["sel"] for r in rows(closed["screen"]))
    again = go(dict(spec(), steps=[{"click": "#/helpers/agent-maya-opencode"}, {"click": "#/helpers"}, {"interval": True},
                                         {"click": "#/helpers/agent-theo-codex1"}]), SCREEN)
    assert 'class="hpanel"' not in again["steps"][2]["screen"] and 'class="hpanel"' in again["steps"][3]["screen"]


def test_the_x_is_a_link_to_the_helpers_screen():
    assert re.search(r'</span><span class="ib" data-go="#/helpers">', panel(run()))


# ---- the panel ----

def test_the_panel_for_a_helper_that_has_not_heard():
    p = panel(run())
    t = text(p)
    assert t.startswith("T theo-codex-1 Program Codex, on theo Task Google sign-in Last change Not heard yet 48 s")
    assert ("No step since 11:00. It has either stopped or is in the middle of work it started before the change. "
            "It will hear at its next step, and anything it builds before then is marked “built before it heard”. "
            "Nothing for you to do: if it has stopped, its owner starts it again.") in t
    assert "Copy a message for its owner" in t and 'data-copy="' in p and 'inert' not in p   # a working copy button, holding the line the helper will hear
    assert 'data-go="#/change/' + VER + '">Open the change' in p
    assert t.endswith("Timeline 11:00 Last reported step 11:02 The change was confirmed. It has not heard.")


def test_the_panel_leaves_out_the_step_line_without_last_seen_and_says_its_owner_without_a_person():
    ownerless = helper("theo-codex-1", "theo-codex-1", "codex", None, "theo", ["Google sign-in"])
    p = panel(run(helpers=[ownerless]))
    t = text(p)
    assert "No step since" not in t and t.startswith("T theo-codex-1 Program Codex, on theo") and "Last reported step" not in t
    assert "Nothing for you to do: if it has stopped, its owner starts it again." in t and "Copy a message" not in t   # no line known for it: nothing to copy
    assert t.endswith("11:02 The change was confirmed. It has not heard.")


def test_the_panel_for_a_heard_helper_has_the_pill_the_seconds_and_the_heard_line():
    s = spec(); s["hash"] = "#/helpers/agent-priya-claude1"
    p = panel(go(s))
    t = text(p)
    assert t.startswith("P priya-claude Program Claude Code, on priya Task Drag-to-swap Last change Stopped 7 s")
    assert "No step since" not in t and "Copy a message" not in t and "Nothing for you" not in t
    assert t.endswith("Open the change Timeline 11:02 The change was confirmed. 11:02 It heard.")
    assert "Last reported step" not in t


def test_a_heard_helper_with_a_step_before_the_signing_lists_it():
    early = helper("agent-maya-opencode", "maya-opencode", "opencode", "maya", "maya", ["Reminders"], "2026-11-28T10:59:00Z", "2026-11-28T11:02:09Z")
    s = spec(helpers=[early]); s["hash"] = "#/helpers/agent-maya-opencode"
    t = text(panel(go(s)))
    assert t.endswith("Timeline 10:59 Last reported step 11:02 The change was confirmed. 11:02 It heard.")


def test_every_link_is_a_data_go_and_leads_where_the_design_says():
    out = run()
    gos = set(re.findall(r'data-go="([^"]*)"', out["screen"]))
    assert gos == {"#/helpers", "#/change/" + VER} | {"#/helpers/" + h["id"] for h in HELPERS}
    assert 'data-go="#/new"' in out["tb"]


def test_the_screen_asks_for_the_sorting_of_the_drawn_version():
    out = run()
    assert "/api/changes/" + VER in out["fetched"]


def test_the_screen_is_built_and_lights_ai_helpers():
    out = run()
    assert re.findall(r'class="ni act" data-go="(#/\w+)"', out["sb"]) == ["#/helpers"]
    assert "not built yet" not in out["screen"]


# ---- the fix round ----

def test_the_x_closes_the_panel_that_opened_by_itself_and_it_stays_closed_until_a_row_is_pressed():
    out = go(dict(spec(), steps=[{"click": "#/helpers"}, {"interval": True}, {"clock": 3000}, {"interval": True},
                                 {"click": "#/helpers/agent-theo-codex1"}]))
    assert 'class="hpanel"' in out["screen"]   # it opened by itself
    closed, still, later, reopened = out["steps"][0], out["steps"][1], out["steps"][3], out["steps"][4]
    for st in (closed, still, later):
        assert 'class="hpanel"' not in st["screen"] and not any(r["sel"] for r in rows(st["screen"]))
    assert 'class="hpanel"' in reopened["screen"] and "theo-codex-1" in panel(reopened)


CHIP_STEPS = [{"fire": 7001}, {"fire": 7002}, {"fire": 7003}]


def chips(tmp_path, s, steps):
    f = tmp_path / "chips.js"
    f.write_text(CHIPS, encoding="utf-8")
    return go(dict(s, steps=steps), f)


def test_a_chip_that_hides_the_selected_helper_closes_its_panel(tmp_path):
    out = chips(tmp_path, spec(), [{"fire": 7001}, {"fire": 7003}])   # Mine, then All laptops
    mine, again = out["steps"]
    assert 'class="hpanel"' in out["screen"] and "theo-codex-1" in panel(out)
    assert names(mine["screen"]) == ["maya-opencode"] and 'class="hpanel"' not in mine["screen"]
    assert 'class="hpanel"' in again["screen"] and "theo-codex-1" in panel(again)


def test_a_chip_that_keeps_the_selected_helper_keeps_its_panel(tmp_path):
    out = chips(tmp_path, spec(), [{"fire": 7002}])   # Not heard: theo-codex-1 is the only one
    assert names(out["steps"][0]["screen"]) == ["theo-codex-1"] and "theo-codex-1" in panel(out["steps"][0])


def test_a_filter_with_no_rows_shows_one_line_under_the_header(tmp_path):
    out = chips(tmp_path, spec(everyone_heard=True), [{"fire": 7002}])
    html = out["steps"][0]["screen"]
    assert html.count("No AI helpers here.") == 1 and groups(html) == []
    assert '<div class="hp-empty t3 s12">No AI helpers here.</div></div>' in html
    assert "No AI helpers here." not in go(spec(everyone_heard=True))["screen"]


def test_names_and_laptops_sort_naturally():
    many = [helper("a%d" % n, "helper-%d" % n, "codex", None, lap, []) for n, lap in
            [(10, "laptop-10"), (2, "laptop-10"), (1, "laptop-2"), (11, "laptop-2"), (9, "maya")]]
    html = go(spec(helpers=many))["screen"]
    assert groups(html) == ["maya 1 (this laptop)", "laptop-2 2", "laptop-10 2"]
    assert names(html) == ["helper-9", "helper-1", "helper-11", "helper-2", "helper-10"]


def test_a_long_name_is_cut_to_one_line_with_the_full_text_in_a_title_and_a_long_task_wraps():
    long_name = "maya-" + "opencode-" * 12 + "end"
    long_task = ", ".join("Task number %d with a long title" % n for n in range(6))
    mine = helper("agent-long", long_name, "opencode", None, "maya", long_task.split(", "))
    out = go(spec(helpers=[mine]))
    html = out["screen"]
    assert 'class="hp-name" title="%s">%s</span><span class="mine">yours</span>' % (long_name, long_name) in html
    assert '<span class="hp-task">%s</span>' % long_task in html
    s = spec(helpers=[mine]); s["hash"] = "#/helpers/agent-long"
    p = panel(go(s))
    assert 'class="hp-pname" title="%s"' % long_name in p and long_task in p
    css = open("src/gatekeeper/app/screen-helpers.css", encoding="utf-8").read()
    assert ".hp-name,.hp-pname{overflow:hidden;text-overflow:ellipsis;white-space:nowrap" in css
    assert re.search(r"\.hp-task,\.hp-built\{[^}]*overflow-wrap:anywhere", css)


def test_a_long_helper_name_is_cut_in_the_row_so_the_letter_the_name_and_yours_share_a_line():
    long_name = "email-link-sign-up 8cb10464"
    mine = helper("agent-long", long_name, "claude-code", "maya", "laptop", ["Build Email link sign-up"], HEARD, HEARD)
    html = run(helpers=[mine])["screen"]
    assert ('<span class="hp-name" title="%s">%s</span><span class="mine">yours</span>'
            '<span class="hp-prog">Claude Code</span>' % (long_name, long_name)) in html
    css = open("src/gatekeeper/app/screen-helpers.css", encoding="utf-8").read()
    cap = re.search(r"\.hp-row \.nm \.hp-name\{([^}]*)\}", css).group(1)
    # the cap leaves room for the 18 px letter, the two 8 px gaps and "yours": a name past it is cut, never wrapped to its own line
    assert cap == "max-width:calc(100% - 70px)"
    assert ".hp-name,.hp-pname{overflow:hidden;text-overflow:ellipsis;white-space:nowrap" in css
    # the example's names are well inside the cap: 190 px column - 8 px padding - 70 px = 112 px of name
    assert all(len(h["name"]) <= 14 for h in HELPERS)


def test_a_ticking_value_changes_in_its_own_element_and_the_rest_is_not_replaced():
    out = go(dict(spec(), steps=[{"clock": 2000}, {"interval": True}, {"clock": 5000}, {"interval": True}]))
    a, b = out["steps"][1], out["steps"][3]
    assert a["raw"] == b["raw"] and a["els"]["hp-pwait"] != b["els"]["hp-pwait"]
    assert out["els"]["hp-pwait"] == "53 s" and "hp-wait-" not in out["raw"]


def test_leaving_the_screen_and_coming_back_starts_fresh(tmp_path):
    out = chips(tmp_path, spec(), [{"fire": 7001}, {"click": "#/helpers"}, {"hash": "#/graph"}, {"hash": "#/helpers"}])
    mine, x, graph, back = out["steps"]
    assert len(names(back["screen"])) == 5
    assert '<span class="chip on" data-hp-filter="all">All laptops</span>' in back["tb"]
    assert 'class="hpanel"' in back["screen"] and "theo-codex-1" in panel(back)
    assert 'class="split"' in graph["screen"] and 'class="hpanel"' not in graph["screen"]
    assert out["errors"] == []


def test_the_x_when_the_panel_was_opened_by_a_row_still_closes_it():
    out = go(dict(spec(), steps=[{"click": "#/helpers/agent-priya-claude1"}, {"click": "#/helpers"}]))
    assert 'class="hpanel"' in out["steps"][0]["screen"] and 'class="hpanel"' not in out["steps"][1]["screen"]


# ---- say it back: the helper's own line beside its heard ----

LINE = "Reminders go out by text only; I am taking the calendar link out of the reminder."
HOSTILE = [
    "<img src=x onerror=alert(1)>",
    "</span><script>alert(1)</script>",
    '"><b onmouseover=alert(2)>x</b> & \'q\'',
    "x" * 200,
    "line one line two ‮ reversed ⁦ isolated",   # as the server hands it on: breaks and controls already spaces
]


def with_lines(lines, **kw):
    """The spec with each helper id's line (for the drawn version) written into the helpers answer."""
    s = spec(**kw)
    helpers = copy.deepcopy(s["answers"]["/api/helpers"]["helpers"])
    for h in helpers:
        h["heard"][0]["said"] = lines.get(h["id"])
        h["heard"][0]["said_at"] = "2026-11-28T11:03:10Z" if lines.get(h["id"]) else None
    s["answers"]["/api/helpers"]["helpers"] = helpers
    return s


def said_rows(html):
    return re.findall(r'<span class="hp-said">([^<]*)</span>', html)


def test_a_line_sits_in_its_helpers_row_under_what_it_heard_in_full_and_the_rows_stay_rows():
    out = go(with_lines({"agent-maya-opencode": LINE}))
    html = out["screen"]
    assert said_rows(html) == ["It said back: “" + LINE + "”"]
    mine = [r for r in rows(html) if "maya-opencode" in r["text"]][0]["text"]
    assert "Your task may be affected. It said back: “" + LINE + "”" in re.sub(r"\s+", " ", mine)
    assert len(rows(html)) == 5


def test_a_helper_with_no_line_shows_heard_only_no_box_and_no_words():
    out = go(with_lines({}))
    assert "hp-said" not in out["screen"] and "Said back" not in out["screen"]
    s = with_lines({"agent-maya-opencode": None, "agent-priya-claude1": ""})
    out = go(s)
    assert "hp-said" not in out["screen"] and "Said back" not in out["screen"]
    s["hash"] = "#/helpers/agent-maya-opencode"
    assert "Said back" not in panel(go(s))


def test_the_old_helpers_answer_with_no_said_field_shows_nothing():
    out = go(spec())   # heard entries carry no `said` at all
    assert "hp-said" not in out["screen"] and "Said back" not in out["screen"]
    s = spec(); s["hash"] = "#/helpers/agent-maya-opencode"
    assert "Said back" not in panel(go(s))


def test_the_panel_timeline_has_the_line_after_it_heard():
    s = with_lines({"agent-priya-claude1": LINE}); s["hash"] = "#/helpers/agent-priya-claude1"
    out = go(s)
    t = text(panel(out))
    assert t.endswith("Timeline 11:02 The change was confirmed. 11:02 It heard. 11:03 Said back: “" + LINE + "”")


def test_a_line_for_another_version_is_not_shown():
    s = with_lines({"agent-maya-opencode": LINE})
    for h in s["answers"]["/api/helpers"]["helpers"]:
        h["heard"][0]["version"] = "version-other"
    out = go(s)
    assert "Said back" not in out["screen"]


@pytest.mark.parametrize("hostile", HOSTILE)
def test_a_hostile_line_is_only_ever_text(hostile):
    s = with_lines({"agent-maya-opencode": hostile}); s["hash"] = "#/helpers/agent-maya-opencode"
    out = go(s)
    html = out["screen"]
    assert "<script" not in html and "<img" not in html and "<b onmouseover" not in html
    # no tag the line made: every `<` in the page opens a tag of the screen itself
    assert not re.search(r"<(?!/?(?:div|span|aside|svg|path|rect|circle|g|kbd|b)\b)", html)
    shown = "Said back: \u201c" + hostile + "\u201d"
    # every place the line appears (the row and the panel) holds it as escaped text
    row = said_rows(html)
    assert len(row) == 1
    assert htmllib.unescape(row[0]) == "It said back: \u201c" + hostile + "\u201d"
    pn = panel(out)
    assert "<script" not in pn and "<img" not in pn
    assert htmllib.unescape(re.search(r'<span class="hp-saidtl">(.*?)</span>', pn, re.S).group(1)) == shown


def test_a_long_line_cannot_widen_the_table():
    # The node harness draws no layout, so this reads the style: the cell of what it heard is a column that may shrink
    # (`minmax(0,1fr)`, `min-width:0`) and its words break anywhere, so a 200-character line wraps inside the table.
    css = open("src/gatekeeper/app/screen-helpers.css", encoding="utf-8").read()
    assert "grid-template-columns:190px 120px minmax(0,1fr)" in css
    rule = re.search(r"\.hp-told\{([^}]*)\}", css).group(1)
    assert "min-width:0" in rule and "overflow-wrap:anywhere" in rule
    assert "white-space:nowrap" not in re.search(r"\.hp-said\{([^}]*)\}", css).group(1)
