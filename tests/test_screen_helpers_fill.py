"""The Agents screen's side column (docs/app-screens.md): "Who heard the change" and "Work over time", run in node
through tests/js/app_harness.cjs with the helpers of tests/test_screen_helpers.py."""

import re

from test_screen_helpers import CHIPS, HELPERS, VER, go, spec, text

EVIL = "<img src=x onerror=alert(1)>"


def with_works(helpers, works):
    """Copies of the helpers with `works` ({helper id: [(at, title, [part titles])]}) and nothing else changed."""
    out = []
    for h in helpers:
        h = dict(h)
        h["works"] = [{"id": "w-%s-%d" % (h["id"], i), "title": t, "at": at, "choices": [{"id": "c%d" % j, "title": p} for j, p in enumerate(parts)]}
                      for i, (at, t, parts) in enumerate(works.get(h["id"], []))]
        out.append(h)
    return out


def fill_side(out):
    """The waiting seconds sit in elements the screen fills in place: put them back."""
    out["screen"] = re.sub(r'id="(hp-sw-\d+)"></span>', lambda m: 'id="%s">%s</span>' % (m.group(1), out["els"].get(m.group(1), "")), out["screen"])
    return out


def run(**kw):
    return fill_side(go(spec(**kw)))


def side(out):
    m = re.search(r'<aside class="hp-side">.*?</aside>', out["screen"], re.S)
    return m.group(0) if m else None


def heard_lines(out):
    card = re.search(r'<div class="hp-card hp-heard">.*?</div></div>(?=<div class="hp-card|</aside>|$)', side(out), re.S)
    return [text(m) for m in re.findall(r'<div class="hp-hrow">.*?(?=<div class="hp-hrow">|$)', card.group(0), re.S)]


def test_both_panels_are_drawn_beside_the_table_inside_hp_table():
    works = {"agent-emma-claude1": [("2026-11-28T09:00:00Z", "Copy alerts", ["Alerts", "Sound"])]}
    out = run(helpers=with_works(HELPERS, works))
    html = out["screen"]
    assert html.index('class="hp-col"') < html.index('<aside class="hp-side">')
    assert html.count('<aside class="hp-side">') == 1
    if '<aside class="hpanel">' in html:   # a helper's panel, when one is open, comes after the side column
        assert html.index('<aside class="hp-side">') < html.index('<aside class="hpanel">')
    assert re.search(r'<div class="tfull hp-table[^"]*">.*<aside class="hp-side">.*</aside></div>', html, re.S)   # the column is inside .hp-table, after .hp-col
    assert 'class="hp-card hp-heard"' in html and 'class="hp-card hp-over"' in html
    assert re.search(r'class="hd">Who heard the change<', html) and re.search(r'class="hd">Work over time<', html)


def test_heard_come_first_by_seconds_then_waiting_then_cannot_hear():
    hs = [dict(h) for h in HELPERS]
    hs.append({"id": "agent-zed", "name": "zed-bare", "tool": "other-tool", "person": None, "laptop": "jonathan", "works": [], "last_seen": None,
               "heard": [{"version": VER, "heard": False, "at": None}]})
    s = spec(helpers=hs)
    paths = s["answers"]["/api/graph?version=" + VER]["paths"]
    for p in paths:   # different seconds so the order shows
        p["heard_at"] = {"agent-emma-claude1": "2026-11-28T11:02:20Z", "agent-emma-claude2": "2026-11-28T11:02:10Z"}.get(p["helper"], p["heard_at"])
    paths.append({"helper": "agent-zed", "name": "zed-bare", "answer": None, "lit": False, "heard_at": None, "path": {"items": [], "links": []}})
    out = fill_side(go(s))
    names = re.findall(r'class="hp-hname lk"[^>]*>([^<]*)</span>', re.search(r'class="hp-card hp-heard">.*?(?=class="hp-card hp-over"|</aside>)', side(out), re.S).group(0))
    assert names.index("emma-claude-2") < names.index("emma-claude")             # 10 s before 20 s
    assert names.index("emma-claude") < names.index("matthew-codex-1")          # the one still waiting follows those that heard
    assert names[-1] == "zed-bare"                                              # cannot hear is last
    assert "Cannot hear" in side(out)


def test_seconds_match_dur_of_the_wait_and_the_waiting_one_ticks_in_place():
    out = run()
    lines = heard_lines(out)
    assert any(l.startswith("emma-claude Stopped 7 s") for l in lines), lines
    assert any(l.startswith("matthew-codex-1 Not heard yet 48 s") for l in lines), lines
    assert 'id="hp-sw-' in out["raw"] and 'id="hp-sw-4"></span>' in out["raw"]   # the raw html holds no seconds for the waiting one
    assert re.search(r'class="hp-bar"><span style="width:100%"', side(out))


def test_works_older_than_24_hours_are_left_out_and_the_axis_starts_at_the_earliest_start():
    works = {"agent-emma-claude1": [("2026-11-27T10:00:00Z", "Too old", []), ("2026-11-28T10:30:00Z", "Recent", ["Alerts"])],
             "agent-emma-claude2": [("2026-11-28T10:45:00Z", "Later one", [])]}
    out = run(helpers=with_works(HELPERS, works))
    over = side(out).split('hp-over')[1]
    assert "Too old" not in over and "Recent" in over and "Later one" in over
    t = text(over)
    assert "10:30 11:02" in t   # the clock times at both ends of the axis
    assert "Parts: Alerts" in over
    assert re.search(r'title="Recent, 10:30\. Parts: Alerts"', over)


def test_panel_one_is_absent_with_no_rows_and_panel_two_is_absent_with_no_works_in_the_window():
    out = run()   # the example helpers have no `at` on their works
    assert "hp-over" not in out["screen"] and "hp-heard" in out["screen"]
    s = spec()
    s["answers"]["/api/graph?version=" + VER]["paths"] = []
    works = {"agent-emma-claude1": [("2026-11-28T10:30:00Z", "Recent", [])]}
    s["answers"]["/api/helpers"]["helpers"] = with_works(HELPERS, works)
    out = fill_side(go(s))
    assert "hp-heard" not in out["screen"] and "hp-over" in out["screen"]


def test_no_aside_at_all_when_both_are_empty_and_no_version_means_no_panel_one():
    s = spec()
    s["answers"]["/api/changes"] = {"changes": []}
    out = fill_side(go(s))
    assert "hp-side" not in out["screen"] and "hp-card" not in out["screen"]
    s = spec()
    s["answers"]["/api/graph?version=" + VER]["paths"] = []
    assert "hp-side" not in fill_side(go(s))["screen"]


def test_a_helper_whose_listing_ended_is_left_out_of_panel_one():
    hs = [dict(h) for h in HELPERS]
    hs[2]["ended"] = {"by": "jonathan", "at": "2026-11-28T10:00:00Z", "out_of": [VER]}   # emma-claude-2
    out = run(helpers=hs)
    heard = re.search(r'class="hp-card hp-heard">.*', side(out), re.S).group(0)
    assert "emma-claude-2" not in heard and "emma-claude<" in heard


def test_untrusted_names_and_titles_are_escaped():
    hs = with_works(HELPERS, {"agent-emma-claude1": [("2026-11-28T10:30:00Z", EVIL, [EVIL])]})
    hs[3]["name"] = EVIL
    out = run(helpers=hs)
    assert EVIL not in out["screen"]
    assert "&lt;img src=x onerror=alert(1)&gt;" in side(out)


def test_the_mine_chip_applies_to_both_panels(tmp_path):
    f = tmp_path / "chips.js"
    f.write_text(CHIPS, encoding="utf-8")
    works = {"agent-emma-claude1": [("2026-11-28T10:30:00Z", "Copy alerts", [])], "agent-jonathan-opencode": [("2026-11-28T10:40:00Z", "Laptop link", [])]}
    everyone = run(helpers=with_works(HELPERS, works))
    assert "emma-claude" in side(everyone) and "jonathan-opencode" in side(everyone)
    mine = fill_side(go(dict(spec(helpers=with_works(HELPERS, works)), steps=[{"fire": 7001}]), f)["steps"][0])
    assert "jonathan-opencode" in side(mine) and "emma-claude" not in side(mine) and "Copy alerts" not in side(mine)


# ---- the screen's html stays the same between the once-a-second draws; the edge cases ----

def with_extra(works, extra=(), last_seen=None):
    """The example helpers with `works`, then the `extra` helpers (id, name, tool, works) added."""
    hs = with_works(HELPERS, works)
    for hid, name, tool, ws in extra:
        h = {"id": hid, "name": name, "tool": tool, "person": None, "laptop": "jonathan", "last_seen": None, "heard": [{"version": VER, "heard": False, "at": None}]}
        hs.extend(with_works([h], {hid: ws}))
    for h in hs:
        if h["id"] in (last_seen or {}):
            h["last_seen"] = last_seen[h["id"]]
    return hs


def over_text(out):
    return text(re.search(r'class="hp-card hp-over">.*?</aside>', side(out), re.S).group(0))


def test_two_draws_in_one_minute_give_the_same_html():
    works = {"agent-emma-claude1": [("2026-11-28T10:30:00Z", "Copy alerts", ["Alerts"]), ("2026-11-28T11:02:30Z", "Later work", [])],
             "agent-emma-claude2": [("2026-11-28T10:45:00Z", "Pins", [])]}
    s = dict(spec(helpers=with_works(HELPERS, works)), steps=[{"clock": 3000}, {"interval": True}, {"clock": 11000}, {"interval": True}])   # 11:02:48, :51, :59
    out = go(s)
    assert "hp-over" in out["raw"] and "hp-heard" in out["raw"]
    assert out["steps"][1]["raw"] == out["raw"] and out["steps"][3]["raw"] == out["raw"]
    assert 'id="hp-sw-4"></span>' in out["steps"][3]["raw"]   # the waiting seconds tick in their own element, not in the html


def test_a_new_minute_moves_the_axis_end_only():
    works = {"agent-emma-claude1": [("2026-11-28T10:30:00Z", "Copy alerts", [])]}
    s = spec(helpers=with_works(HELPERS, works))
    assert "10:30 11:02" in over_text(fill_side(go(s)))
    out = go(dict(s, steps=[{"clock": 15000}, {"interval": True}]))   # 11:03:03
    assert "10:30 11:03" in over_text(fill_side(out["steps"][1]))


def test_the_not_heard_chip_filters_both_panels(tmp_path):
    f = tmp_path / "chips.js"
    f.write_text(CHIPS, encoding="utf-8")
    works = {"agent-emma-claude1": [("2026-11-28T10:30:00Z", "Copy alerts", [])], "agent-matthew-codex1": [("2026-11-28T10:40:00Z", "Account work", [])]}
    out = go(dict(spec(helpers=with_works(HELPERS, works)), steps=[{"fire": 7002}]), f)
    nh = fill_side(out["steps"][0])
    assert "matthew-codex-1" in side(nh) and "Account work" in side(nh)
    assert "emma-claude" not in side(nh) and "Copy alerts" not in side(nh)


def test_a_last_step_before_the_work_began_or_none_at_all_adds_no_length_and_no_tick():
    works = {"agent-emma-claude1": [("2026-11-28T10:30:00Z", "Early", [])], "agent-emma-claude2": [("2026-11-28T10:40:00Z", "Never seen", [])]}
    hs = with_works(HELPERS, works)
    for h in hs:
        if h["id"] == "agent-emma-claude1":
            h["last_seen"] = "2026-11-28T10:00:00Z"
        if h["id"] == "agent-emma-claude2":
            h["last_seen"] = None
    over = side(run(helpers=hs)).split("hp-over")[1]
    assert re.search(r'title="Early, 10:30"[^>]*width:1\.50%', over) and re.search(r'title="Never seen, 10:40"[^>]*width:1\.50%', over)
    assert "hp-seen" not in over


def test_an_axis_shorter_than_a_minute_is_a_minute_long_and_the_right_label_is_its_end():
    works = {"agent-emma-claude1": [("2026-11-28T11:02:30Z", "Just now", [])]}   # the screen's time is 11:02:48, the whole minute 11:02:00
    out = run(helpers=with_works(HELPERS, works))
    over = side(out).split("hp-over")[1]
    t = over_text(out)
    assert "11:02 11:03" in t, t
    assert 'title="Just now, 11:02"' in over and "left:0.00%" in over


def test_a_work_later_than_now_is_left_out_and_one_inside_the_minute_stays_on_the_axis():
    works = {"agent-emma-claude1": [("2026-11-28T10:30:00Z", "Early", []), ("2026-11-28T11:05:00Z", "Future", [])],
             "agent-emma-claude2": [("2026-11-28T11:02:30Z", "This minute", [])]}
    over = side(run(helpers=with_works(HELPERS, works))).split("hp-over")[1]
    assert "Future" not in over and "This minute" in over
    for left, width in re.findall(r'class="hp-seg"[^>]*left:([\d.]+)%;width:([\d.]+)%', over):
        assert float(left) + float(width) <= 100.001 and float(left) >= 0


def test_waiting_rows_with_the_same_wait_go_by_name_and_cannot_hear_rows_by_name():
    # every row still waiting has the same wait (the time since the signing, app.js `worked`), so a case of different waits cannot be built from the app's data
    extra = [("agent-aaa", "aaa-late", "claude-code", []), ("agent-zed", "zed-bare", "other-tool", []), ("agent-bee", "bee-bare", "other-tool", [])]
    s = spec(helpers=with_extra({}, extra))
    out = fill_side(go(s))
    card = re.search(r'class="hp-card hp-heard">.*?(?=class="hp-card hp-over"|</aside>)', side(out), re.S).group(0)
    names = re.findall(r'class="hp-hname lk"[^>]*>([^<]*)</span>', card)
    assert names.index("aaa-late") < names.index("matthew-codex-1")          # the same wait: by name
    assert names[-2:] == ["bee-bare", "zed-bare"]


def test_work_over_time_rows_go_by_first_start_then_name():
    works = {"agent-emma-claude1": [("2026-11-28T10:40:00Z", "B", [])], "agent-emma-claude2": [("2026-11-28T10:30:00Z", "A", [])],
             "agent-jonathan-opencode": [("2026-11-28T10:40:00Z", "C", [])], "agent-matthew-codex2": [("2026-11-28T10:20:00Z", "D", [])]}
    out = run(helpers=with_works(HELPERS, works))
    over = side(out).split("hp-over")[1]
    assert re.findall(r'class="hp-hname lk"[^>]*>([^<]*)</span>', over) == ["matthew-codex-2", "emma-claude-2", "emma-claude", "jonathan-opencode"]
