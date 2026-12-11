"""The review of a part (src/gatekeeper/app/screen-review.js), run in node through tests/js/app_harness.cjs with stand-in
answers in the shape of GET /api/agents and GET /api/agents/<run>/<n>/diff (with its `review`). The routes themselves are
tested with the server; here the answers are made up, and they are full of paths, test names and git text on purpose."""

import copy
import json
import re
from pathlib import Path

import pytest

from test_pageserver import run_app
from test_screen_agents import agent, answer, spec, text

SCREENS = ("screen-agents.js", "screen-review.js")
EVIL = "<img src=x onerror=alert(1)>"
HIST = "Clipboard/History/History.swift"
PINS = "Clipboard/Pins/PinStore.swift"

DIFF_TEXT = "\n".join([
    "diff --git a/%s b/%s" % (HIST, HIST), "index 1a2b3c4..5d6e7f8 100644", "--- a/%s" % HIST, "+++ b/%s" % HIST,
    "@@ -41,3 +41,4 @@ func clearOld() {",
    "     func clearOld() {", "-        copies.removeAll { $0.age > .hours(8) }", "+        copies.removeAll {", "+            %s" % EVIL, "     }",
    "diff --git a/%s b/%s" % (PINS, PINS), "new file mode 100644", "index 0000000..9f8e7d6", "--- /dev/null", "+++ b/%s" % PINS,
    "@@ -0,0 +1,2 @@", "+import Foundation", "+final class PinStore {}", ""])

PROMISES = [
    {"k": 1, "text": "Pinned copies don’t get cleared after 8 hours.", "state": "passing", "test": "test_pinnedCopySurvivesClearing",
     "proof": "Checked by test_pinnedCopySurvivesClearing in " + HIST},
    {"k": 2, "text": "A copy you pin goes to the top of the row.", "state": "passing", "test": "test_pinnedCopyStaysAtTop", "proof": "see " + PINS},
    {"k": 3, "text": "Unpinning a copy takes it off the top.", "state": "passing", "test": None, "proof": "tests/test_unpin.py"}]


def review_of(promises=PROMISES, **kw):
    r = {"name": "emma-claude-2", "laptop": "emma", "ended": True, "finished": True, "promises_from": "accepted",
         "promises": copy.deepcopy(promises), "tests": {"ran": True, "passed": True}, "files_new": 1, "files_changed": 1,
         "changed": ["Pinned copies are kept when old ones are cleared.", "Made 1 new file and changed 1 other."]}
    r.update(kw)
    return r


def diff_of(review=None, **kw):
    d = {"ok": True, "key": "run-1/1", "branch": "agent/run-1-1", "against": "main",
         "part": {"id": "p-cal", "title": "Pins", "note": "", "done_when": None},
         "files": [{"path": HIST, "added": 3, "removed": 1}, {"path": PINS, "added": 2, "removed": 0}],
         "diff": DIFF_TEXT, "cut": False, "review": review_of() if review is None else review}
    d.update(kw)
    return d


def view(path="#/review/run-1/1", d=None, agents=None, steps=(), switches=None, pre=()):
    extra = {"/api/agents/run-1/1/diff": diff_of() if d is None else d}
    if switches is not None:
        extra["/api/switches"] = switches
    ags = [agent(state="done", can_merge=True, merge_why_not=None)] if agents is None else agents
    return run_app(spec(answer(agents=ags), hash_=path, steps=list(pre) + list(steps), extra=extra), *SCREENS)


def lines_of(out):
    return text(out["screen"]).replace(" ,", ",")


def sentence(promises, ended=True):
    out = run_app(spec(answer(agents=[agent(state="done")]), hash_="#/review/run-1/1",
                       extra={"/api/agents/run-1/1/diff": diff_of(review_of(promises, ended=ended, finished=ended))}), *SCREENS)
    return re.search(r'<div class="rv-big">(.*?)</div>', out["screen"]).group(1).replace("<b>", "").replace("</b>", "")


def states(*names):
    return [{"k": i + 1, "text": "Promise %d" % (i + 1), "state": s, "test": None, "proof": ""} for i, s in enumerate(names)]


# ---- the frame ----

def test_the_route_opens_with_its_crumbs_and_the_ai_helpers_row_lit_by_default():
    out = view()
    assert out["hash"] == "#/review/run-1/1"
    assert text(out["tb"]) == "AI helpers / emma-claude-2 / Pins"
    assert 'class="rv-up" data-go="#/helpers"' in out["tb"]
    assert 'class="ni act" data-go="#/helpers"' in out["sb"] and 'class="ni act" data-go="#/agents"' not in out["sb"]
    assert out["fetched"].count("/api/agents") == 1 and out["fetched"].count("/api/agents/run-1/1/diff") == 1


def test_opened_from_the_agents_screen_the_root_is_agents_and_its_row_is_lit():
    d = diff_of()
    out = run_app(spec(answer(agents=[agent(state="done")]), hash_="#/agents", extra={"/api/agents/run-1/1/diff": d},
                       steps=[{"click": {"attrs": {"data-go": "#/review/run-1/1"}}}]), *SCREENS)
    assert out["hash"] == "#/review/run-1/1"
    assert text(out["tb"]) == "Agents / emma-claude-2 / Pins"
    assert 'class="rv-up" data-go="#/agents"' in out["tb"]
    assert 'class="ni act" data-go="#/agents"' in out["sb"]


def test_with_orchestrator_decides_on_the_root_is_ai_helpers_even_from_the_agents_screen_and_nothing_links_to_agents():
    on = {"overnight": True, "orchestrator_decides": True}
    out = run_app(spec(answer(agents=[agent(state="done")]), hash_="#/agents", extra={"/api/agents/run-1/1/diff": diff_of(), "/api/switches": on},
                       steps=[{"click": {"attrs": {"data-go": "#/review/run-1/1"}}}]), *SCREENS)
    assert out["hash"] == "#/review/run-1/1"
    assert text(out["tb"]) == "AI helpers / emma-claude-2 / Pins"
    assert 'class="rv-up" data-go="#/helpers"' in out["tb"]
    assert 'class="ni act" data-go="#/helpers"' in out["sb"]
    for opened in ("#/review/run-1/1", "#/review/run-1/1/code"):
        o = view(opened, switches=on)
        assert "#/agents" not in o["tb"] + o["screen"], opened   # the screen's own top bar and content; the side bar's Agents row is the frame's


def test_with_orchestrator_decides_off_the_root_is_still_agents_from_the_agents_screen():
    off = {"overnight": True, "orchestrator_decides": False}
    out = run_app(spec(answer(agents=[agent(state="done")]), hash_="#/agents", extra={"/api/agents/run-1/1/diff": diff_of(), "/api/switches": off},
                       steps=[{"click": {"attrs": {"data-go": "#/review/run-1/1"}}}]), *SCREENS)
    assert text(out["tb"]) == "Agents / emma-claude-2 / Pins"
    assert 'class="ni act" data-go="#/agents"' in out["sb"]


def test_with_the_switch_off_the_address_is_an_unknown_one():
    for off in ({"overnight": False}, {}, {"$fail": True}):
        out = view(switches=off, steps=[{"interval": True}, {"fire": 5000}])
        assert not [p for p in out["fetched"] if p.startswith("/api/agents")], off
        unknown = run_app({"hash": "#/nothing-here", "answers": {"/api/switches": off}, "steps": [{"interval": True}]}, *SCREENS)
        assert out["screen"] == unknown["screen"] and "rv-" not in out["screen"], off
        assert "rv-" not in view("#/review/run-1/1/code", switches=off)["screen"]


def test_the_answer_is_read_every_two_seconds_and_the_diff_again_only_when_the_state_changes():
    out = view(steps=[{"fire": 2000}, {"fire": 2000}])
    assert out["fetched"].count("/api/agents") >= 3 and out["fetched"].count("/api/agents/run-1/1/diff") == 1
    both = [answer(agents=[agent()]), answer(agents=[agent(state="done")])]
    out = run_app(spec(both, hash_="#/review/run-1/1", steps=[{"fire": 2000}, {"fire": 2000}],
                       extra={"/api/agents/run-1/1/diff": diff_of()}), *SCREENS)
    assert out["fetched"].count("/api/agents/run-1/1/diff") == 2


def test_the_diff_is_read_again_when_the_merge_changes_and_not_when_nothing_does():
    done = dict(state="done", can_merge=True, merge_why_not=None)
    same = [answer(agents=[agent(**done)]), answer(agents=[agent(**done)])]
    out = run_app(spec(same, hash_="#/review/run-1/1", steps=[{"fire": 2000}, {"fire": 2000}],
                       extra={"/api/agents/run-1/1/diff": diff_of()}), *SCREENS)
    assert out["fetched"].count("/api/agents/run-1/1/diff") == 1
    merge = {"state": "done", "merged": True, "tests_passed": True, "reason": None, "at": "2026-12-10T02:00:00"}
    for change in ({"state": "running", "merged": None, "tests_passed": None, "reason": None}, {"tests_passed": False},
                   {"merged": False, "reason": "The tests failed."}, {"at": "2026-12-10T03:00:00"}):
        both = [answer(agents=[agent(**done, merge=merge)]), answer(agents=[agent(**done, merge={**merge, **change})])]
        out = run_app(spec(both, hash_="#/review/run-1/1", steps=[{"fire": 2000}, {"fire": 2000}],
                           extra={"/api/agents/run-1/1/diff": diff_of()}), *SCREENS)
        assert out["fetched"].count("/api/agents/run-1/1/diff") == 2, change


def test_the_address_exposes_its_link_for_the_agents_list():
    out = run_app({"hash": "#/graph", "steps": [{"eval": "App.reviewHref('run 1', 2)"}]}, *SCREENS)
    assert out["values"] == ["#/review/run%201/2"]


def test_an_unreadable_start_and_a_missing_agent_say_so_in_one_quiet_line():
    assert text(run_app({"hash": "#/review/run-1/1", "answers": {"/api/switches": {"overnight": True}}}, *SCREENS)["screen"]) == "The review could not be read just now."
    assert text(view(d={"$status": 404, "$body": {"ok": False}}, agents=[])["screen"]) == "No agent with this number here."
    gone = view(d={"$fail": True})
    assert "The changes could not be read just now." in lines_of(gone) and "Merge into" in lines_of(gone)


# ---- the closed view ----

def test_the_head_is_the_part_the_bold_sentence_the_promise_sentence_and_who_built_it():
    html = view()["screen"]
    assert html.index('class="rv-rt d-title">Pins<') < html.index("<b>emma-claude-2 finished Pins.</b>") < html.index("av\">E<")
    t = lines_of(view())
    assert "emma-claude-2 finished Pins. It promised three things, and all three are checked and passing." in t
    assert "emma-claude-2, Claude Code on emma’s laptop" in t


def test_the_promise_sentence_comes_from_the_states_alone():
    S = states
    assert sentence(S("passing")) == "emma-claude-2 finished Pins. It promised one thing, and it is checked and passing."
    assert sentence(S("passing", "passing")) == "emma-claude-2 finished Pins. It promised two things, and both are checked and passing."
    assert sentence(S("passing", "passing", "not-done")) == "emma-claude-2 finished Pins. It promised three things: two are checked and passing, one is not done."
    assert sentence(S("not-reported", "passing", "tests-failed", "reported", "not-done", "passing")).endswith(
        "It promised six things: two are checked and passing, one is reported done but not tested yet, one is failing the tests, "
        "one is not done, one is not reported.")
    assert sentence(S("not-done", "not-done", "not-done")).endswith("It promised three things: all three are not done.")
    assert sentence(S("tests-failed")).endswith("It promised one thing: it is failing the tests.")
    assert sentence(S(*["passing"] * 13)).endswith("It promised 13 things, and all 13 are checked and passing.")
    assert sentence([]).endswith("Its part had no promises written down, so nothing was checked against them.")


def test_a_helper_still_working_or_stopped_is_said_so_and_never_counted_as_passing():
    ps = states("not-checked", "not-checked", "not-checked")
    assert sentence(ps, ended=False) == "emma-claude-2 is working on Pins. It promised three things; they are checked when it ends."
    assert sentence(states("not-checked"), ended=False).endswith("It promised one thing; it is checked when it ends.")
    out = run_app(spec(answer(agents=[agent(state="stopped", state_text="Stopped at the cap")]), hash_="#/review/run-1/1",
                       extra={"/api/agents/run-1/1/diff": diff_of(review_of(states("not-reported", "not-done"), finished=False))}), *SCREENS)
    t = text(out["screen"])
    assert "emma-claude-2 stopped on Pins: stopped at the cap. It promised two things: one is not done, one is not reported." in t
    assert "Checked and passing" not in t


def test_the_name_falls_back_to_the_agents_program_when_the_server_has_none():
    out = view(d=diff_of(review_of(name=None, laptop=None)))
    t = lines_of(out)
    assert "Claude Code finished Pins." in t and "Claude Code" in t and "laptop" not in t
    assert "Claude Code, Claude Code" not in t and t.count("Claude Code") == 2   # the sentence and the agent line, once each
    with_laptop = lines_of(view(d=diff_of(review_of(name=None))))
    assert "Claude Code on emma’s laptop" in with_laptop and "Claude Code, Claude Code" not in with_laptop
    assert "Built by C Claude Code on emma’s laptop" in lines_of(view("#/review/run-1/1/code", d=diff_of(review_of(name=None))))
    assert text(out["tb"]) == "AI helpers / Claude Code / Pins"


def test_each_promise_shows_its_text_and_one_pill_and_checked_and_passing_is_only_for_passing():
    names = ["passing", "reported", "tests-failed", "not-done", "not-reported", "not-checked"]
    out = view(d=diff_of(review_of(states(*names))))
    pills = re.findall(r'<span class="rv-pill rv-(\w+)"><span class="dot ([\w ]+)"></span>([^<]+)</span>', out["screen"])
    assert [p[2] for p in pills] == ["Checked and passing", "Reported done, not tested yet", "Failing the tests", "Not done", "Not reported", "Not checked yet"]
    assert [p[0] for p in pills] == ["go", "attn", "stop", "stop", "attn", "hollow"]
    for k in range(1, 7):
        assert "Promise %d" % k in out["screen"]
    assert out["screen"].count("Checked and passing") == 1
    assert "Checked and passing" not in view(d=diff_of(review_of(states(*names[1:]))))["screen"]


def test_the_closed_view_shows_no_test_name_no_path_no_git_words_and_no_proof_text():
    out = view()
    t = lines_of(out)
    for word in ("test_pinnedCopy", "Clipboard/", ".swift", "PinStore", "History.swift", "Tested by", "Hide code", "diff --git", "index 1a2b3c4", "+++", "---", "@@",
                 "agent/run-1-1", "tests/test_unpin.py", "Checked by"):
        assert word not in out["screen"], word
    assert "See the code " not in t.replace("See the code changes", "")
    assert "See the code changes" in t and "2 files, nothing else touched." in t
    assert "What it changed" in t and "Pinned copies are kept when old ones are cleared." in t and "Made 1 new file and changed 1 other." in t


def test_the_closed_view_stays_clean_when_the_commit_text_and_proofs_are_full_of_paths_and_test_names():
    messy = [{"k": 1, "text": "Pins are kept", "state": "passing", "test": "test_keepPins", "proof": "tests/test_pins.py::test_keepPins passes, src/pins.py line 4"}]
    rv = review_of(messy, changed=["Pinned copies are kept when old ones are cleared."])
    rv["tests"] = {"ran": True, "passed": True}
    out = view(d=diff_of(rv))
    for word in ("test_keepPins", "tests/test_pins.py", "src/pins.py", "line 4"):
        assert word not in out["screen"], word
    assert 'class="rv-open" data-go="#/review/run-1/1/code"' in out["screen"]


def test_one_file_reads_one_file_and_a_finished_helper_with_no_files_says_so():
    one = view(d=diff_of(files=[{"path": HIST, "added": 3, "removed": 1}]))
    assert "1 file, nothing else touched." in lines_of(one)
    none = view(d=diff_of(files=[], diff=""))
    assert "No file was changed." in lines_of(none)
    running = view(d=diff_of(review_of(states("not-checked"), ended=False, finished=False), files=[], diff=""), agents=[agent()])
    assert "No file has changed yet." in lines_of(running) and "emma-claude-2 is working on Pins." in lines_of(running)


def test_the_closed_view_leaves_paths_out_of_a_merge_reason_and_the_opened_view_shows_it_whole():
    hooks = "The hooks refused the commit: src/app/Pins.swift and tests/test_pins.py were changed."
    tests = "The tests failed (see /Users/e/runs/run-1/tests.txt)"
    cases = [(hooks, "The hooks refused the commit."), (tests, "The tests failed."), ("The branch moved.", "The branch moved."),
             ("See /tmp/x.txt", "It was not merged.")]
    for reason, plain in cases:
        merge = {"state": "done", "merged": False, "reason": reason}
        closed = view(agents=[agent(state="done", can_merge=True, merge=merge)])
        assert plain in lines_of(closed), reason
        shown = re.search(r'<span class="rv-why attn">(.*?)</span>', closed["screen"]).group(1)
        assert shown == plain and not any(bit in shown for bit in ("/", ".swift", ".py", "tests.txt", "(see")), reason
        opened = view("#/review/run-1/1/code", agents=[agent(state="done", can_merge=True, merge=merge)])
        assert reason in text(opened["tb"]), reason


def test_a_helper_merged_by_something_else_says_so_and_never_that_no_file_was_changed():
    rv = review_of(files_new=0, files_changed=0, changed=[], merged_elsewhere=True)
    gone = diff_of(rv, files=[], diff="")
    t = lines_of(view(d=gone))
    assert "It was merged already, so its changes are not shown here." in t
    assert "No file was changed." not in t and "Changed no files." not in t and "What it changed" not in t
    assert "It was merged already, so its changes are not shown here." in lines_of(view("#/review/run-1/1/code", d=gone))
    assert "No file has changed yet." not in lines_of(view("#/review/run-1/1/code", d=gone))
    assert "It was merged already" not in lines_of(view(d=diff_of(review_of(merged_elsewhere=False))))
    assert "It was merged already" not in lines_of(view(d=diff_of()))


def test_a_helper_still_working_has_no_what_it_changed_list_while_it_has_no_files():
    working = diff_of(review_of(states("not-checked"), ended=False, finished=False, changed=["Changed no files."]), files=[], diff="")
    t = lines_of(view(d=working, agents=[agent()]))
    assert "Changed no files." not in t and "What it changed" not in t and "No file has changed yet." in t
    assert "Its changes show here once it ends: the run saves its work when the agent stops." in lines_of(view("#/review/run-1/1/code", d=working, agents=[agent()]))
    with_files = diff_of(review_of(states("not-checked"), ended=False, finished=False, changed=["Made 1 new file."]))
    assert "What it changed" in lines_of(view(d=with_files, agents=[agent()]))


def test_the_foot_button_goes_to_the_opened_route_and_browser_back_returns():
    out = view(steps=[{"click": {"attrs": {"data-go": "#/review/run-1/1/code"}}}])
    assert out["hash"] == "#/review/run-1/1/code"
    assert "Back to the summary" in lines_of(out)
    assert out["fetched"].count("/api/agents/run-1/1/diff") == 1   # the same diff, not asked again
    back = view(steps=[{"click": {"attrs": {"data-go": "#/review/run-1/1/code"}}}, {"hash": "#/review/run-1/1"}])
    assert back["hash"] == "#/review/run-1/1" and "See the code changes" in lines_of(back)


def test_text_from_the_server_is_shown_as_text_not_markup():
    ps = states("passing")
    ps[0]["text"] = EVIL
    rv = review_of(ps, name=EVIL, laptop=EVIL, changed=[EVIL])
    for path in ("#/review/run-1/1", "#/review/run-1/1/code"):
        out = view(path, d=diff_of(rv, part={"id": "p", "title": EVIL}))
        for part in ("screen", "tb"):
            assert "<img" not in out[part], (path, part)
        assert "&lt;img src=x onerror=alert(1)&gt;" in out["screen"]


# ---- merge ----

def test_the_merge_button_says_main_or_tonights_work_and_posts_when_pressed():
    assert "Merge into main" in lines_of(view())
    out = view(d=diff_of(against="allnighter/run-1"))
    assert "Merge into tonight’s work" in lines_of(out) and "Merge into main" not in lines_of(out)
    go = run_app(spec(answer(agents=[agent(state="done", can_merge=True, merge_why_not=None)]), hash_="#/review/run-1/1",
                      extra={"/api/agents/run-1/1/diff": diff_of(), "/api/agents/run-1/1/merge": {"$status": 202, "$body": {"ok": True, "merging": True}}},
                      steps=[{"click": {"attrs": {"data-rv": "merge", "data-key": "run-1/1"}}}]), *SCREENS)
    assert [p["path"] for p in go["posted"]] == ["/api/agents/run-1/1/merge"]
    assert "Merging…" in lines_of(go)


def test_merge_is_off_with_its_reason_and_shows_merging_merged_and_a_refusal():
    off = view(agents=[agent(state="done", can_merge=False, merge_why_not="Its tests have not passed yet.")])
    assert re.search(r'<span class="btn pri off">Merge into main</span>', off["screen"]) and "Its tests have not passed yet." in lines_of(off)
    running = view(agents=[agent(state="done", merge={"state": "running"})])
    assert "Merging…" in lines_of(running) and "data-rv=\"merge\"" not in running["screen"]
    merged = view(agents=[agent(state="done", merge={"state": "done", "merged": True})])
    assert "Merged" in lines_of(merged) and "Merge into" not in lines_of(merged)
    refused = view(agents=[agent(state="done", can_merge=True, merge={"state": "done", "merged": False, "reason": "The tests failed."})])
    assert "The tests failed." in lines_of(refused) and "data-rv=\"merge\"" in refused["screen"]
    posted = run_app(spec(answer(agents=[agent(state="done", can_merge=True, merge_why_not=None)]), hash_="#/review/run-1/1",
                          extra={"/api/agents/run-1/1/diff": diff_of(), "/api/agents/run-1/1/merge": {"$status": 409, "$body": {"ok": False, "reason": "The branch moved."}}},
                          steps=[{"click": {"attrs": {"data-rv": "merge", "data-key": "run-1/1"}}}]), *SCREENS)
    assert "The branch moved." in lines_of(posted) and "Merging…" not in lines_of(posted)


# ---- the opened view ----

def test_the_opened_view_has_the_back_link_the_promises_with_their_tests_and_who_built_it():
    out = view("#/review/run-1/1/code")
    html, t = out["screen"], lines_of(out)
    assert 'class="rv-back" data-go="#/review/run-1/1"' in html and "Back to the summary" in t
    assert "Promised, all checked and passing" in t
    assert 'class="rv-testn">test_pinnedCopySurvivesClearing<' in html and 'class="rv-testn">test_pinnedCopyStaysAtTop<' in html
    assert 'class="rv-testn rv-words">Checked and passing<' in html   # no test name: its state in words in its place
    assert "Built by E emma-claude-2 Claude Code on emma’s laptop" in t
    assert "Merge into main" in out["tb"] and "rv-tbm" in out["tb"] and text(out["tb"]).startswith("AI helpers / emma-claude-2 / Pins")


def test_the_opened_label_counts_the_promises_that_pass():
    t = lines_of(view("#/review/run-1/1/code", d=diff_of(review_of(states("passing", "passing", "not-done")))))
    assert "Promised: two of three checked and passing" in t and "Promised, all" not in t
    assert "Promised: none of two checked and passing" in lines_of(view("#/review/run-1/1/code", d=diff_of(review_of(states("reported", "not-done")))))
    assert "Not done" in lines_of(view("#/review/run-1/1/code", d=diff_of(review_of(states("not-done")))))


def test_the_opened_views_branch_element_carries_the_full_text_in_a_title():
    out = view("#/review/run-1/1/code")
    assert 'class="rv-mono" title="agent/run-1-1 against main"' in out["screen"]


def test_the_files_show_clean_headers_new_tags_counts_and_quiet_tinted_lines_without_git_header_text():
    out = view("#/review/run-1/1/code")
    html, t = out["screen"], lines_of(out)
    assert "2 files +5 −1" in t and "agent/run-1-1 against main" in t
    for raw in ("diff --git", "index 1a2b3c4", "index 0000000", "--- a/", "+++ b/", "--- /dev/null", "new file mode", "@@ -41", "@@ -0,0"):
        assert raw not in html, raw
    assert '<span class="rv-dir">Clipboard/History/</span>History.swift' in html and '<span class="rv-dir">Clipboard/Pins/</span>PinStore.swift' in html
    assert html.count('class="rv-new">new<') == 1 and html.index("History.swift") < html.index("PinStore.swift") < html.index('rv-new">new')
    assert re.search(r'<div class="rv-cl rv-a"><span class="rv-n">42</span><span class="rv-m">\+</span><span>        copies.removeAll \{</span></div>', html)
    assert re.search(r'<div class="rv-cl rv-d"><span class="rv-n">42</span><span class="rv-m">-</span><span>        copies.removeAll \{ \$0.age &gt; .hours\(8\) \}</span></div>', html)
    assert re.search(r'<div class="rv-cl"><span class="rv-n">41</span><span class="rv-m"></span><span>    func clearOld\(\) \{</span></div>', html)
    assert re.search(r'<div class="rv-cl rv-h"><span class="rv-n"></span><span class="rv-m"></span><span>⋯ func clearOld\(\) \{</span></div>', html)   # the hunk is a quiet gap
    assert "<img" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "The diff is cut here." not in t


def test_a_cut_diff_says_so_and_the_running_empty_and_failed_states_are_in_plain_words():
    assert "The diff is cut here." in lines_of(view("#/review/run-1/1/code", d=diff_of(cut=True)))
    empty = diff_of(files=[], diff="")
    assert "No file has changed yet." in lines_of(view("#/review/run-1/1/code", d=empty))
    running = view("#/review/run-1/1/code", d=empty, agents=[agent()])
    assert "Its changes show here once it ends: the run saves its work when the agent stops." in lines_of(running)
    assert "No file has changed yet." not in lines_of(running)
    assert "The changes could not be read just now." in lines_of(view("#/review/run-1/1/code", d={"$fail": True}))


def test_a_file_the_server_names_but_the_cut_text_lacks_shows_its_header_alone():
    cut = diff_of(diff=DIFF_TEXT.split("diff --git a/" + PINS)[0], cut=True)
    html = view("#/review/run-1/1/code", d=cut)["screen"]
    assert "PinStore.swift" in html and html.count('class="rv-file"') == 2 and 'rv-new">new<' not in html


def test_a_part_with_no_promises_shows_none_and_nothing_is_passing():
    out = view(d=diff_of(review_of([], promises_from=None)))
    assert "Its part had no promises written down, so nothing was checked against them." in lines_of(out) and "rv-prom" not in out["screen"]
    assert "Its part had no promises written down." in lines_of(view("#/review/run-1/1/code", d=diff_of(review_of([], promises_from=None))))


def test_the_diff_parser_handles_renames_deleted_and_binary_files():
    text_ = "\n".join(["diff --git a/old.txt b/new.txt", "similarity index 90%", "rename from old.txt", "rename to new.txt", "index 1..2 100644",
                       "@@ -1 +1 @@", "-a", "+b", "\\ No newline at end of file",
                       "diff --git a/gone.txt b/gone.txt", "deleted file mode 100644", "index 3..0", "--- a/gone.txt", "+++ /dev/null", "@@ -1 +0,0 @@", "-bye",
                       "diff --git a/pic.png b/pic.png", "index 4..5 100644", "Binary files a/pic.png and b/pic.png differ", ""])
    out = run_app({"hash": "#/graph", "steps": [{"eval": "JSON.stringify(App.screenDef('review').parseDiff(%s))" % json.dumps(text_)}]}, *SCREENS)
    files = json.loads(out["values"][0])
    assert [f["path"] for f in files] == ["new.txt", "gone.txt", "pic.png"]
    assert [(f["added"], f["removed"]) for f in files] == [(1, 1), (0, 1), (0, 0)]
    assert files[1]["deleted"] and files[2]["binary"] and not files[0]["isNew"]
    assert [r["k"] for r in files[0]["rows"]] == ["gap", "del", "add"]


def test_the_diff_parser_reads_git_quoted_names():
    text_ = "\n".join(['diff --git "a/caf\\303\\251/m\\303\\274.js" "b/caf\\303\\251/m\\303\\274.js"', "new file mode 100644", "@@ -0,0 +1 @@", "+x",
                       'diff --git "a/old \\"q\\".txt" "b/new\\ttab.txt"', "similarity index 90%", 'rename from "old \\"q\\".txt"',
                       'rename to "new\\ttab.txt"', "@@ -1 +1 @@", "-a", "+b",
                       'diff --git a/plain.txt "b/\\346\\227\\245\\346\\234\\254.txt"', "@@ -1 +1 @@", "-a", "+b", ""])
    out = run_app({"hash": "#/graph", "steps": [{"eval": "JSON.stringify(App.screenDef('review').parseDiff(%s))" % json.dumps(text_)}]}, *SCREENS)
    files = json.loads(out["values"][0])
    assert [f["path"] for f in files] == ["café/mü.js", "new\ttab.txt", "日本.txt"]
    assert files[0]["isNew"] and [r["k"] for r in files[0]["rows"]] == ["gap", "add"]


def test_a_renamed_file_shows_its_lines_under_the_name_the_server_gives():
    text_ = "\n".join(["diff --git a/src/{old => new}.js b/src/new.js".replace("{old => new}", "old"), "similarity index 90%", "rename from src/old.js",
                       "rename to src/new.js", "@@ -1 +1 @@", "-a", "+b", ""])
    d = diff_of(files=[{"path": "src/new.js", "added": 1, "removed": 1}], diff=text_)
    html = view("#/review/run-1/1/code", d=d)["screen"]
    assert '<span class="rv-dir">src/</span>new.js' in html and "+b" not in html and "<span>b</span>" in html


def test_an_answer_with_no_review_still_draws_the_head_and_the_foot_and_nothing_made_up():
    d = diff_of()
    del d["review"]
    out = view(d=d)
    t = lines_of(out)
    assert "Calendar view" not in t and "Pins" in t and "rv-prom" not in out["screen"] and "checked" not in t.lower()
    assert "See the code changes" in t and "2 files, nothing else touched." in t


def test_the_code_changes_button_is_in_the_accent_colour_with_hover_and_focus_states():
    css = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "screen-review.css").read_text()
    rules = {m.group(1): m.group(2) for m in re.finditer(r"(\.rv-open[^{]*)\{([^}]*)\}", css)}
    assert "var(--accent-fill)" in rules[".rv-open"] and "var(--on-fill" in rules[".rv-open"]
    assert ".rv-open:hover" in rules and ".rv-open:focus-visible" in rules and "var(--accent)" in rules[".rv-open:focus-visible"]


def test_the_code_changes_button_keeps_its_words_and_fill_when_the_sky_marks_it_near_the_moon():
    css = (Path(__file__).resolve().parents[1] / "src" / "gatekeeper" / "app" / "screen-review.css").read_text()
    assert re.search(r"\.sky-on \.rv-open\.moonlit[^{]*\{color:var\(--on-fill", css)
    assert re.search(r"\.sky-on \.rv-open\.near-moon[^{]*\{background-image:none\}", css)
    assert "box-shadow:0 0 0 3px" not in css
