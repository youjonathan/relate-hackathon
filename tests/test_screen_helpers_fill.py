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
    assert html.index('<aside class="hp-side">') < html.index('<aside class="hpanel">') if '<aside class="hpanel">' in html else True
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
