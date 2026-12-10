"""A helper whose program has no hooks (here aider; the saved example's jonathan-opencode is a listed OpenCode helper, which
cannot hear because it is listed) never hears: its row says so
instead of waiting (docs/app-screens.md). A Claude Code or Codex helper that has not heard is unchanged."""
import copy
import re

import pytest

import test_screen_change as ch
import test_screen_graph_links as gl
import test_screen_helpers as hp
import test_screen_product as pr
from test_pageserver import run_app

LINE = "All-Nighter has no hooks for aider, so it cannot hear."
LEAD = "4 of 5 AI helpers have heard it. 1 cannot hear: All-Nighter has no hooks for aider."
META = {"display-name": "All-Nighter"}   # the name the page server writes into the page


# ---- the AI helpers screen ----

def helpers_spec(monkeypatch, tool="aider", now=hp.NOW, everyone_but=True, tool_less=False):
    """The saved example as the app has it: jonathan-opencode never heard (no Heard record); matthew-codex-1 heard, so the
    only one not heard is the no-hooks one."""
    monkeypatch.setitem(hp.ANSWERS, "agent-jonathan-opencode", (None, None))
    monkeypatch.setitem(hp.ANSWERS, "agent-matthew-codex1", ("stop", 360))
    list_ = copy.deepcopy(hp.HELPERS)
    for h in list_:
        if h["id"] == "agent-jonathan-opencode":
            h["tool"] = None if tool_less else tool
            h["heard"] = [{"version": hp.VER, "heard": False, "at": None}]
    return dict(hp.spec(helpers=list_, now=now), meta=META)


def jonathan_row(out):
    return [r for r in hp.rows(out["screen"]) if "jonathan-opencode" in r["text"]][0]["text"]


def test_the_opencode_row_shows_grey_not_heard_yet_and_the_no_hooks_line(monkeypatch):
    out = hp.go(helpers_spec(monkeypatch))
    t = re.sub(r"\s+", " ", jonathan_row(out))
    assert "aider Laptop link Cannot hear " + LINE in t
    assert 'class="pill soon"' in out["screen"] and "pill attn" not in out["screen"]
    assert "yet" not in LINE and "Not heard yet" not in re.sub(r"\s+", " ", jonathan_row(out))
    assert "Waiting for its next step" not in out["screen"] and "It will hear" not in out["screen"]


def test_it_never_turns_amber_however_long_it_waits(monkeypatch):
    out = hp.go(helpers_spec(monkeypatch, now="2026-11-28T13:02:00Z"))   # two hours after the signing
    assert 'class="pill attn"' not in out["screen"] and "pill attn" not in out["screen"]
    assert LINE in out["screen"] and "Waiting for its next step" not in out["screen"]
    assert 'class="hpanel"' not in out["screen"]   # nothing is late, so no panel opens by itself


def test_the_lead_line_counts_it_and_says_why(monkeypatch):
    out = hp.go(helpers_spec(monkeypatch))
    assert LEAD in hp.text(out["screen"])


def test_two_with_no_hooks_read_two_have(monkeypatch):
    s = helpers_spec(monkeypatch)
    for h in s["answers"]["/api/helpers"]["helpers"]:
        if h["id"] == "agent-matthew-codex2":
            h["tool"] = "aider"
    monkeypatch.setitem(hp.ANSWERS, "agent-matthew-codex2", (None, None))
    s = dict(hp.spec(helpers=s["answers"]["/api/helpers"]["helpers"]), meta=META)
    assert "3 of 5 AI helpers have heard it. 2 cannot hear: All-Nighter has no hooks for aider." in hp.text(hp.go(s)["screen"])


def test_two_programs_read_one_or_the_other(monkeypatch):
    s = helpers_spec(monkeypatch)
    for h in s["answers"]["/api/helpers"]["helpers"]:
        if h["id"] == "agent-matthew-codex2":
            h["tool"] = "goose"
    monkeypatch.setitem(hp.ANSWERS, "agent-matthew-codex2", (None, None))
    s = dict(hp.spec(helpers=s["answers"]["/api/helpers"]["helpers"]), meta=META)
    assert "2 cannot hear: All-Nighter has no hooks for goose or aider." in hp.text(hp.go(s)["screen"])


def test_every_helper_heard_keeps_its_line_and_has_no_second_sentence():
    out = hp.run(everyone_heard=True)
    assert "Every AI helper has heard it." in hp.text(out["screen"]) and "no hooks" not in out["screen"]


def test_the_not_heard_chip_still_lists_it(monkeypatch):
    f = hp.CHIPS
    import pathlib, tempfile
    p = pathlib.Path(tempfile.mkdtemp()) / "chips.js"
    p.write_text(f, encoding="utf-8")
    out = hp.go(dict(helpers_spec(monkeypatch), steps=[{"fire": 7002}]), p)
    assert hp.names(out["steps"][0]["screen"]) == ["jonathan-opencode"]


def test_its_panel_says_the_line_once_with_no_wait_and_no_copy_button(monkeypatch):
    s = helpers_spec(monkeypatch)
    s["hash"] = "#/helpers/agent-jonathan-opencode"
    p = hp.panel(hp.go(s))
    t = hp.text(p)
    assert t.count(LINE) == 1
    assert "Last change Cannot hear " + LINE + " Open the change" in t and "Not heard yet" not in t
    assert "Copy a message" not in t and "It will hear" not in t and "waiting" not in t.lower()
    assert "Open the change" in t


@pytest.mark.parametrize("tool", ["claude-code", "codex"])
def test_a_helper_with_hooks_that_has_not_heard_is_unchanged(monkeypatch, tool):
    s = helpers_spec(monkeypatch, tool=tool, now="2026-11-28T11:02:20Z")   # 20 seconds after the signing
    soon = hp.go(s)
    t = re.sub(r"\s+", " ", jonathan_row(soon))
    assert "Not heard yet Waiting for its next step. It will hear: “Jonathan made a change at 11:02. Your task may be affected.”" in t
    assert 'class="pill soon"' in soon["screen"] and LINE not in soon["screen"]
    assert "no hooks" not in hp.text(soon["screen"]) and "cannot hear" not in hp.text(soon["screen"]) and "Cannot hear" not in soon["screen"]
    late = hp.go(helpers_spec(monkeypatch, tool=tool, now="2026-11-28T11:03:30Z"))
    assert "pill attn" in late["screen"] and "Waiting for its next step" in late["screen"]


def test_a_helper_with_no_program_keeps_waiting(monkeypatch):
    out = hp.go(helpers_spec(monkeypatch, tool_less=True))
    assert "Waiting for its next step" in out["screen"] and LINE not in out["screen"]


def listed_spec(monkeypatch, waiting=False, now=hp.NOW, tool="aider"):
    """The example as the app has it with jonathan-opencode listed by Jonathan (listed_by, one task taken at 11:00:21); with
    `waiting` matthew-codex-1 has not heard yet (the example at 11:05)."""
    s = helpers_spec(monkeypatch, tool=tool, now=now)
    for h in s["answers"]["/api/helpers"]["helpers"]:
        if h["id"] == "agent-jonathan-opencode":
            h["listed_by"] = "Jonathan"
            h["last_seen"] = "2026-11-28T11:00:21Z"
            h["works"] = [{"id": "w-Laptoplink", "title": "Laptop link", "at": "2026-11-28T11:00:21Z", "choices": []}]
        else:
            h["listed_by"] = None
    if waiting:
        monkeypatch.setitem(hp.ANSWERS, "agent-matthew-codex1", (None, None))
        for h in s["answers"]["/api/helpers"]["helpers"]:
            if h["id"] == "agent-matthew-codex1":
                h["heard"] = [{"version": hp.VER, "heard": False, "at": None}]
        s = dict(hp.spec(helpers=s["answers"]["/api/helpers"]["helpers"], now=now), meta=META)
    return s


NAMES_WAITING = ("3 of 5 AI helpers have heard it. 1 has not heard yet. "
                 "1 cannot hear: All-Nighter has no hooks for aider.")


def test_the_lead_names_the_waiting_helper_too_and_drops_it_once_it_hears(monkeypatch):
    out = hp.go(listed_spec(monkeypatch, waiting=True, now="2026-11-28T11:05:00Z"))
    assert NAMES_WAITING in hp.text(out["screen"])
    heard = hp.go(listed_spec(monkeypatch))
    assert LEAD in hp.text(heard["screen"]) and "has not heard yet" not in hp.text(heard["screen"])


def test_two_waiting_read_have_not_heard_yet(monkeypatch):
    s = listed_spec(monkeypatch, waiting=True, now="2026-11-28T11:05:00Z")
    monkeypatch.setitem(hp.ANSWERS, "agent-emma-claude1", (None, None))
    s = dict(hp.spec(helpers=s["answers"]["/api/helpers"]["helpers"], now="2026-11-28T11:05:00Z"), meta=META)
    assert "2 have not heard yet." in hp.text(hp.go(s)["screen"])


def test_a_listed_row_says_listed_by_under_its_program(monkeypatch):
    out = hp.go(listed_spec(monkeypatch))
    t = re.sub(r"\s+", " ", jonathan_row(out))
    assert "jonathan-opencode yours aider Listed by Jonathan Laptop link Cannot hear " + LINE in t
    other = [r["text"] for r in hp.rows(out["screen"]) if "matthew-codex-2" in r["text"]][0]
    assert "Listed by" not in other


def test_a_listed_panel_opens_with_the_listing_not_a_last_step(monkeypatch):
    s = listed_spec(monkeypatch)
    s["hash"] = "#/helpers/agent-jonathan-opencode"
    t = hp.text(hp.panel(hp.go(s)))
    assert "Listed by Jonathan" in t and "Last reported step" not in t and "It has not heard" not in t
    timeline = t.split("Timeline")[1]
    assert timeline.strip().startswith("11:00 Listed by Jonathan.") or timeline.strip().startswith("11:00:21 Listed by Jonathan.")
    assert "The change was confirmed. It cannot hear." in timeline


def test_the_timeline_of_a_helper_with_no_hooks_that_nobody_listed_says_it_cannot_hear(monkeypatch):
    s = helpers_spec(monkeypatch)
    s["hash"] = "#/helpers/agent-jonathan-opencode"
    t = hp.text(hp.panel(hp.go(s)))
    assert "The change was confirmed. It cannot hear." in t and "It has not heard" not in t


# ---- the Product screen ----

def product_answers(tool):
    a = pr.answers_after(heard_matthew1=True)
    for h in a["/api/helpers"]["helpers"]:
        if h["id"] == "agent-jonathan-opencode":
            h["tool"] = tool
            h["heard"] = [{"version": pr.V2, "heard": False, "at": None}]
    for p in a["/api/graph?version=" + pr.V2]["paths"]:
        if p["helper"] == "agent-jonathan-opencode":
            p.update(answer=None, lit=False, heard_at=None)
    return a


def test_the_product_screen_shows_the_grey_pill_the_second_sentence_and_names_no_late_helper():
    out = run_app({"defaults": False, "answers": product_answers("aider"), "hash": "#/product", "meta": META}, pr.SCREEN)
    t = pr.text(out["screen"])
    assert "4 of 5 AI helpers have heard the last change. 1 cannot hear: All-Nighter has no hooks for aider." in t
    assert "Waiting for its next step" not in t and "It will hear" not in t and "pill attn" not in out["screen"]
    assert "jonathan-opencode has not heard" not in t and "Copy a message" not in t
    assert "Cannot hear" in out["screen"] and 'class="pill soon"' in out["screen"]


def test_the_product_screen_names_the_waiting_helper_too():
    a = pr.answers_after(heard_matthew1=False)
    for h in a["/api/helpers"]["helpers"]:
        if h["id"] == "agent-jonathan-opencode":
            h["tool"] = "aider"
            h["heard"] = [{"version": pr.V2, "heard": False, "at": None}]
    for p in a["/api/graph?version=" + pr.V2]["paths"]:
        if p["helper"] == "agent-jonathan-opencode":
            p.update(answer=None, lit=False, heard_at=None)
    t = pr.text(run_app({"defaults": False, "answers": a, "hash": "#/product", "meta": META}, pr.SCREEN)["screen"])
    assert ("3 of 5 AI helpers have heard the last change. 1 has not heard yet. "
            "1 cannot hear: All-Nighter has no hooks for aider.") in t


def test_the_product_screen_is_unchanged_for_a_helper_with_hooks():
    t = pr.text(run_app({"defaults": False, "answers": product_answers("codex"), "hash": "#/product", "meta": META}, pr.SCREEN)["screen"])
    assert "4 of 5 AI helpers have heard the last change." in t and "no hooks" not in t


# ---- the change page ----

def change_spec(tool, after=48):
    recs = copy.deepcopy(ch.RECS)
    for r in recs:
        if r["id"] == "agent-jonathan-opencode":
            r["tool"] = tool
    helpers = copy.deepcopy(ch.HELPERS2)
    for h in helpers:
        if h["id"] == "agent-jonathan-opencode":
            h.update(heard=False, heard_at=None, answer=None, tool=tool)
        if h["id"] == "agent-matthew-codex1":
            h.update(heard=True, heard_at=ch.HEARD, answer="stop")
    return dict(ch.spec(after=after, recs=recs, answer=ch.change2(helpers=helpers)), meta=META)


def test_the_change_page_shows_the_line_and_no_late_count_for_it():
    out = ch.run_screen(change_spec("aider", after=3000))
    assert LINE in out["screen"] and "Cannot hear" in out["screen"] and "Not heard yet" not in out["screen"].replace("Not heard yet</span></span><span class=\"secs\">", "", 0)
    assert "Waiting" not in out["screen"] and "It will hear" not in out["screen"] and "will hear at its next" not in out["screen"]
    assert "pill attn" not in out["screen"] and "not heard for" not in ch.text(out["screen"])
    assert "Copy a message" not in out["screen"]


def test_the_change_page_is_unchanged_for_a_helper_with_hooks():
    out = ch.run_screen(change_spec("codex", after=3000))
    assert "1 not heard for" in ch.text(out["screen"]) and "pill attn" in out["screen"] and LINE not in out["screen"]


# ---- the Graph ----

def graph_answers(tool):
    a = gl.odd_answers()
    for h in a["/api/helpers"]["helpers"]:
        if h["id"] == gl.ODD_HELPER:
            h["tool"] = tool
    return a


def test_the_graph_panel_says_the_line_once_and_nothing_is_late():
    out = run_app({"answers": graph_answers("aider"), "meta": META, "steps": [{"canvas": {"helper": gl.ODD_HELPER}}]})
    panel = out["els"]["props"]
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", panel))
    assert t.count(LINE) == 1 and "Cannot hear" in t and "yet" not in t.split("Why this change")[0]
    assert "pill attn" not in panel and "It hears at its next step" not in t and "Copy a message" not in t
    assert gl.gos(out["tb"]) == ["#/new"]   # no "not heard for" pill in the top bar


def test_the_graph_label_says_cannot_hear_and_a_helper_with_hooks_keeps_its_own_line():
    out = run_app({"answers": graph_answers("aider"), "meta": META})
    assert out["renders"][-1]["view"]["helpers"][gl.ODD_HELPER]["line"] == "Cannot hear"
    out = run_app({"answers": graph_answers("claude-code"), "meta": META})
    assert out["renders"][-1]["view"]["helpers"][gl.ODD_HELPER]["line"].startswith("Not heard")


def test_the_graph_panel_is_unchanged_for_a_helper_with_hooks():
    answers = graph_answers("claude-code")
    # the Graph draws "Copy a message for" only when the change's answer gives the helper's `opening` line (the exact line it will hear)
    answers["/api/changes/" + gl.quote(gl.ODD_VER, safe="")] = {"found": True, "opening": {gl.ODD_HELPER: "Jonathan made a change at 11:02: \u201cYou paste earlier copies from the keyboard, not from an app.\u201d"}}
    out = run_app({"answers": answers, "meta": META})
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out["els"]["props"]))
    assert "It hears at its next step" in t and LINE not in t and "Copy a message for" in t


# ---- the helper that cannot hear is never counted as not heard (the Graph card, the Graph toast, the change page) ----

def graph_toast_answers(tool="aider"):
    """The Graph's answers with a third helper that can hear and has not: so the toast has someone still to wait for."""
    a = graph_answers(tool)
    path = copy.deepcopy(a["/api/graph?version=" + gl.quote(gl.ODD_VER, safe="")]["paths"][1])
    path["helper"] = "h3"
    path["name"] = "Emma helper two"
    path["path"]["items"][1].update(id="h3", name="Emma helper two")
    helper = {"id": "h3", "name": "Emma helper two", "tool": "claude-code", "person": "emma", "laptop": "emma-laptop", "works": []}
    for k in ("/api/graph?version=" + gl.quote(gl.ODD_VER, safe=""), "/api/graph?version=" + gl.ODD_VER):
        a[k]["paths"].append(copy.deepcopy(path))
    a["/api/helpers"]["helpers"].append(helper)
    return a


def test_the_graph_card_counts_it_as_cannot_hear_never_as_not_heard_yet():
    out = run_app({"answers": graph_toast_answers(), "meta": META, "steps": [{"canvas": {"card": True}}]})
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", out["els"]["props"]))
    assert "1 stopped, 1 not heard yet, 1 cannot hear" in t
    assert t.count("not heard yet") == 1   # the one that can hear, not the one with no hooks
    only = run_app({"answers": graph_answers("aider"), "meta": META, "steps": [{"canvas": {"card": True}}]})
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", only["els"]["props"]))
    assert "1 stopped, 1 cannot hear" in t and "not heard" not in t


def test_the_graph_toast_leaves_it_out_of_the_total_and_says_it_cannot_hear():
    answers = graph_toast_answers()
    answers["/api/changes"]["changes"][0]["at"] = "2026-11-28T12:00:40Z"   # signed a few seconds before the page's clock
    spec = {"answers": answers, "meta": META}
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", run_app(spec)["els"]["toastbox"]))
    assert "1 of 2 so far; 1 cannot hear" in t and "1 of 3" not in t
    spec["answers"] = graph_answers("aider")
    spec["answers"]["/api/changes"]["changes"][0]["at"] = "2026-11-28T12:00:40Z"   # the only one left cannot hear: nobody to wait for, so no toast
    assert run_app(spec)["els"]["toastbox"] == ""


def test_the_change_page_groups_it_under_cannot_hear_and_not_under_has_not_heard():
    html = ch.run_screen(change_spec("aider", after=3000))["screen"]
    groups = re.findall(r'<div class="thd">([^<]*)<span class="n">(\d+)</span></div>(.*?)(?=<div class="thd">|$)', html, re.S)
    by = {g[0]: (int(g[1]), g[2]) for g in groups}
    assert "Has not heard" not in by
    assert by["Cannot hear"][0] == 1 and "jonathan-opencode" in by["Cannot hear"][1]
    assert "jonathan-opencode" not in by.get("Heard", (0, ""))[1]
    late = ch.run_screen(change_spec("codex", after=3000))["screen"]   # with hooks, the same helper is one that has not heard
    assert "Has not heard" in late and "Cannot hear" not in late


# ---- a listed OpenCode helper: OpenCode has hooks, so it cannot hear because it is listed ----

def test_a_listed_opencode_row_says_it_is_listed_not_that_opencode_has_no_hooks(monkeypatch):
    out = hp.go(listed_spec(monkeypatch, tool="opencode"))
    t = re.sub(r"\s+", " ", jonathan_row(out))
    assert "jonathan-opencode yours OpenCode Listed by Jonathan Laptop link Cannot hear It is listed, so All-Nighter cannot tell it about changes." in t
    assert "no hooks" not in out["screen"]
    assert "4 of 5 AI helpers have heard it. 1 cannot hear: All-Nighter cannot tell 1 listed helper about changes." in hp.text(out["screen"])
