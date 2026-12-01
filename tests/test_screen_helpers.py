"""The AI helpers screen (docs/app-screens.md), run in node through tests/js/app_harness.cjs with the saved
example's own helpers: the table by laptop, the three chips, the selection and the side panel."""

import re

from test_pageserver import run_app

SCREEN = "screen-helpers.js"
VER = "version-maya-v2"
SIGNED = "2026-11-28T11:02:00Z"
NOW = "2026-11-28T11:02:48Z"      # 48 seconds after the signing


def helper(hid, name, tool, person, laptop, works, last_seen=None, heard_at=None):
    return {"id": hid, "name": name, "tool": tool, "person": person, "laptop": laptop,
            "works": [{"id": "w-" + t, "title": t, "choices": []} for t in works], "last_seen": last_seen,
            "heard": [{"version": VER, "heard": bool(heard_at), "at": heard_at}]}


HELPERS = [
    helper("theo-codex-2", "theo-codex-2", "codex", "theo", "theo", ["Shift tables"], "2026-11-28T11:02:03Z", "2026-11-28T11:02:03Z"),
    helper("theo-codex-1", "theo-codex-1", "codex", "theo", "theo", ["Google sign-in"], "2026-11-28T10:58:00Z"),
    helper("priya-claude-2", "priya-claude-2", "claude-code", "priya", "priya", ["Dashboard"], "2026-11-28T11:02:06Z", "2026-11-28T11:02:06Z"),
    helper("priya-claude-1", "priya-claude", "claude-code", "priya", "priya", ["Drag-to-swap"], "2026-11-28T11:02:04Z", "2026-11-28T11:02:04Z"),
    helper("maya-opencode", "maya-opencode", "opencode", "maya", "maya", ["Reminders"], "2026-11-28T11:02:09Z", "2026-11-28T11:02:09Z"),
]
ANSWERS = {  # helper id: (answer, seconds to hear)
    "maya-opencode": ("warning", 9), "priya-claude-1": ("stop", 4), "priya-claude-2": ("warning", 6),
    "theo-codex-1": (None, None), "theo-codex-2": ("carry on", 3)}


def spec(everyone_heard=False, built=None, helpers=None, now=NOW, **extra):
    helpers = HELPERS if helpers is None else helpers
    paths, sorted_helpers = [], []
    for h in helpers:
        answer, secs = ANSWERS.get(h["id"], (None, None))
        if everyone_heard and answer is None:
            answer, secs = "carry on", 360
        heard_at = None
        if secs is not None:
            heard_at = "2026-11-28T11:%02d:%02dZ" % divmod(2 * 60 + secs, 60)
        paths.append({"helper": h["id"], "name": h["name"], "answer": answer, "lit": heard_at is not None,
                      "heard_at": heard_at, "path": {"items": [], "links": []}})
        sorted_helpers.append({"id": h["id"], "built": [], "built_before_heard": (built or {}).get(h["id"], 0)})
    return dict({
        "hash": "#/helpers", "person": "maya",
        "answers": {
            "/api/changes": {"changes": [{"id": VER, "sentence": "Volunteers sign up by text message, not in an app.",
                                          "idea": "Shift Match", "signer": "maya", "at": SIGNED, "current": True, "replaces": []}]},
            "/api/graph?version=" + VER: {"version": VER, "items": [], "links": [], "parts": {}, "paths": paths},
            "/api/changes/" + VER: {"found": True, "helpers": sorted_helpers},
            "/api/helpers": {"helpers": helpers},
            "/api/copies": {"copy": "maya", "replay_of": None, "served_at": now, "own_records": 0, "person": "maya",
                            "others": [{"copy": c, "newest_record_at": now, "last_received_at": now}
                                       for c in ("maya", "priya", "theo")]}},
    }, **extra)


def run(*args, **kw):
    return run_app(spec(*args, **kw), SCREEN)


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
    return re.findall(r'class="av">\w</span>([\w-]+)(?:<span class="mine">yours</span>)?</span><span class="t2">', html)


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
    assert "Name Program Task Last change Heard Built before it heard" in text(out["screen"])


def test_a_helper_with_no_laptop_is_in_a_last_group_with_no_name():
    lost = helper("zed", "zed-helper", "other-tool", None, None, [])
    out = run(helpers=HELPERS + [lost])
    assert groups(out["screen"])[-1] == "1" and len(groups(out["screen"])) == 4
    assert "zed-helper" in out["screen"] and "other-tool" in out["screen"]
    assert "yours" not in re.search(r"zed-helper.*", out["screen"]).group(0).split("</div>")[0]


def test_every_column_with_each_pill_and_the_waits():
    by = {re.search(r"([a-z]+-[a-z0-9-]+)", r["text"]).group(1): re.sub(r"\s+", " ", r["text"]).strip() for r in rows(run()["screen"])}
    assert by["maya-opencode"] == "M maya-opencode yours OpenCode Reminders Warned 9 s —"
    assert by["priya-claude"] == "P priya-claude Claude Code Drag-to-swap Stopped 4 s —"
    assert by["priya-claude-2"] == "P priya-claude-2 Claude Code Dashboard Warned 6 s —"
    assert by["theo-codex-1"] == "T theo-codex-1 Codex Google sign-in Not heard yet waiting 48 s —"
    assert by["theo-codex-2"] == "T theo-codex-2 Codex Shift tables Carried on 3 s —"
    html = run()["screen"]
    assert '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>' in html
    assert '<span class="pill"><span class="dot stop"></span>Stopped</span>' in html
    assert '<span class="pill"><span class="dot go"></span>Carried on</span>' in html


def test_a_helper_before_the_late_mark_waits_too():
    out = run(now="2026-11-28T11:02:10Z")
    assert "waiting 10 s" in out["screen"]
    assert '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>' in out["screen"]
    assert "pill attn" not in out["screen"]


def test_built_before_it_heard_shows_a_dash_for_none_and_the_number_otherwise():
    out = run(built={"theo-codex-1": 2, "maya-opencode": 1})
    by = {re.search(r"([a-z]+-[a-z0-9-]+)", r["text"]).group(1): re.sub(r"\s+", " ", r["text"]).strip() for r in rows(out["screen"])}
    assert by["theo-codex-1"].endswith("waiting 48 s 2") and by["maya-opencode"].endswith("9 s 1")
    assert by["priya-claude"].endswith("4 s —")


def test_without_a_current_version_the_pill_heard_and_built_cells_are_dashes():
    s = spec()
    s["answers"]["/api/changes"] = {"changes": []}
    out = run_app(s, SCREEN)
    by = {re.search(r"([a-z]+-[a-z0-9-]+)", r["text"]).group(1): re.sub(r"\s+", " ", r["text"]).strip() for r in rows(out["screen"])}
    assert by["theo-codex-1"] == "T theo-codex-1 Codex Google sign-in — — —"
    assert panel(out) is None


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
    out = run_app(dict(spec(), steps=[{"fire": 7001}, {"fire": 7002}, {"fire": 7003}]), SCREEN, f)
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
    out = run_app(dict(spec(everyone_heard=True), steps=[{"fire": 7002}]), SCREEN, f)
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
    assert gos["priya-claude"] == "#/helpers/priya-claude-1" and gos["maya-opencode"] == "#/helpers/maya-opencode"
    s = spec(); s["hash"] = "#/helpers/priya-claude-1"
    out = run_app(s, SCREEN)
    sel = [r for r in rows(out["screen"]) if r["sel"]]
    assert len(sel) == 1 and "priya-claude " in sel[0]["text"] + " " and panel(out) and "priya-claude" in panel(out)
    assert "theo-codex-1" not in panel(out)


def test_pressing_a_row_selects_it_and_the_x_closes_the_panel_even_with_a_late_helper():
    out = run_app(dict(spec(), steps=[{"click": "#/helpers/maya-opencode"}, {"click": "#/helpers"}]), SCREEN)
    picked, closed = out["steps"]
    assert picked["hash"] == "#/helpers/maya-opencode" and "maya-opencode" in re.search(r'class="ph">(.*?)</div>', picked["screen"]).group(1)
    assert closed["hash"] == "#/helpers" and 'class="hpanel"' not in closed["screen"]
    assert not any(r["sel"] for r in rows(closed["screen"]))
    again = run_app(dict(spec(), steps=[{"click": "#/helpers/maya-opencode"}, {"click": "#/helpers"}, {"interval": True},
                                         {"click": "#/helpers/theo-codex-1"}]), SCREEN)
    assert 'class="hpanel"' not in again["steps"][2]["screen"] and 'class="hpanel"' in again["steps"][3]["screen"]


def test_the_x_is_a_link_to_the_helpers_screen():
    assert re.search(r'class="grow"></span><span class="ib" data-go="#/helpers">', panel(run()))


# ---- the panel ----

def test_the_panel_for_a_helper_that_has_not_heard():
    p = panel(run())
    t = text(p)
    assert t.startswith("T theo-codex-1 Program Codex, on theo Task Google sign-in Last change Not heard yet 48 s")
    assert ("No step since 10:58. It has either stopped or is in the middle of work it started before the change. "
            "It will hear at its next step, and anything it builds before then is marked “built before it heard”. "
            "Nothing for you to do: if it has stopped, Theo starts it again.") in t
    assert "Copy a message for Theo" in t and 'class="btn sm inert"' in p
    assert 'data-go="#/change/' + VER + '">Open the change' in p
    assert t.endswith("Timeline 10:58 Last reported step 11:02 The change was signed. It has not heard.")


def test_the_panel_leaves_out_the_step_line_without_last_seen_and_says_its_owner_without_a_person():
    ownerless = helper("theo-codex-1", "theo-codex-1", "codex", None, "theo", ["Google sign-in"])
    p = panel(run(helpers=[ownerless]))
    t = text(p)
    assert "No step since" not in t and t.startswith("T theo-codex-1 Program Codex, on theo") and "Last reported step" not in t
    assert "Nothing for you to do: if it has stopped, its owner starts it again." in t and "Copy a message for its owner" in t
    assert t.endswith("11:02 The change was signed. It has not heard.")


def test_the_panel_for_a_heard_helper_has_the_pill_the_seconds_and_the_heard_line():
    s = spec(); s["hash"] = "#/helpers/priya-claude-1"
    p = panel(run_app(s, SCREEN))
    t = text(p)
    assert t.startswith("P priya-claude Program Claude Code, on priya Task Drag-to-swap Last change Stopped 4 s")
    assert "No step since" not in t and "Copy a message" not in t and "Nothing for you" not in t
    assert t.endswith("Open the change Timeline 11:02 The change was signed. 11:02 It heard.")
    assert "Last reported step" not in t


def test_a_heard_helper_with_a_step_before_the_signing_lists_it():
    early = helper("maya-opencode", "maya-opencode", "opencode", "maya", "maya", ["Reminders"], "2026-11-28T10:59:00Z", "2026-11-28T11:02:09Z")
    s = spec(helpers=[early]); s["hash"] = "#/helpers/maya-opencode"
    t = text(panel(run_app(s, SCREEN)))
    assert t.endswith("Timeline 10:59 Last reported step 11:02 The change was signed. 11:02 It heard.")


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
