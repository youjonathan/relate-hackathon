"""The work list screen (src/gatekeeper/app/screen-work.js, switch `work_list`), run in node through tests/js/app_harness.cjs
on made-up answers in the shape of GET /api/work. The read is tested in tests/test_work_state.py."""

import re

from test_pageserver import run_app

SCREEN = "screen-work.js"
EVIL = "<img src=x onerror=alert(1)>"
SI = {"id": "signin-jonathan-aaaaaaaaaaaaaaaa", "copy": "jonathan", "tool": "claude", "label": "personal",
      "reading": "room", "left": 40, "at": "2026-12-06T09:00:00Z", "holds": ["choice-2"]}
SI2 = {"id": "signin-matthew-bbbbbbbbbbbbbbbb", "copy": "matthew", "tool": "codex", "label": "school",
       "reading": "near", "left": None, "at": None, "holds": []}


def part(pid, title, state, **kw):
    return {"id": pid, "title": title, "state": state, "held": None, "given_back": None, "waiting_for": [], **kw}


def answer(parts=None, signins=None):
    parts = parts if parts is not None else [
        part("choice-1", "Copy a link", "done"),
        part("choice-2", "Paste history", "held", held={
            "helper": "agent-jonathan-1", "name": "jonathan-opencode", "laptop": "jonathan",
            "signin": {"id": SI["id"], "label": "personal", "tool": "claude"}, "tool": "opencode",
            "since": "2026-12-06T09:30:00Z", "claimed": True}),
        part("choice-3", "Sync across laptops", "ready"),
        part("choice-4", "Search the history", "given_back", given_back={
            "id": "giveback-matthew-1", "at": "2026-12-06T10:00:00Z", "reason": "near",
            "why": "Its sign-in is near its limit, so it gave the part back.", "note": ".all-nighter/given-back/choice-4.md",
            "branch": "overnight/run-1/01-search", "commit": "abc123", "tests": "", "by": "program", "helper": ""}),
        part("choice-5", "Pin an item", "waiting", waiting_for=[{"id": "choice-3", "title": "Sync across laptops"}])]
    counts = {s: sum(1 for p in parts if p["state"] == s) for s in ("done", "given_back", "held", "waiting", "ready")}
    return {"ok": True, "parts": parts, "counts": counts, "signins": [SI, SI2] if signins is None else signins}


def spec(ans=None, switches=None, steps=()):
    return {"hash": "#/work", "answers": {"/api/switches": {"work_list": True} if switches is None else switches,
                                          "/api/work": answer() if ans is None else ans}, "steps": list(steps)}


def run(ans=None, **kw):
    return run_app(spec(ans, **kw), SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def rows(html):
    return dict(re.findall(r'<li class="wk-row" data-part="([^"]+)" data-state="\w+">(.*?)</li>', html, re.S))


def test_one_row_per_part_in_order_each_with_its_state_word():
    out = run()
    got = re.findall(r'data-part="([^"]+)" data-state="(\w+)"', out["screen"])
    assert got == [("choice-1", "done"), ("choice-2", "held"), ("choice-3", "ready"), ("choice-4", "given_back"), ("choice-5", "waiting")]
    by = rows(out["screen"])
    for pid, word in (("choice-1", "Done"), ("choice-2", "Held"), ("choice-3", "Ready"), ("choice-4", "Given back"), ("choice-5", "Waiting")):
        assert word in text(by[pid])
    assert "Work list" in text(out["screen"]) and out["fetched"].count("/api/work") == 1


def test_a_held_part_names_the_helper_laptop_signin_and_the_time():
    by = rows(run()["screen"])
    assert text(by["choice-2"]).endswith("jonathan-opencode on jonathan · personal (Claude Code), since 09:30")


def test_a_part_handed_over_and_not_yet_claimed_says_so():
    held = {"helper": "", "name": "", "laptop": "matthew", "signin": {"id": SI2["id"], "label": "school", "tool": "codex"},
            "tool": "", "since": "2026-12-06T09:10:00Z", "claimed": False}
    out = run(answer([part("choice-3", "Sync across laptops", "held", held=held)]))
    assert "Handed to matthew · school (Codex), not started yet, since 09:10" in text(out["screen"])
    no_signin = dict(held, signin=None)
    assert "no named sign-in" in text(run(answer([part("choice-3", "Sync", "held", held=no_signin)]))["screen"])


def test_a_waiting_part_names_the_part_it_waits_for():
    by = rows(run()["screen"])
    assert "Waits for Sync across laptops" in text(by["choice-5"])
    assert 'data-need="choice-3"' in by["choice-5"]


def test_a_given_back_part_shows_its_reason_note_path_and_branch_as_text_with_no_link():
    by = rows(run()["screen"])
    row = by["choice-4"]
    assert "Its sign-in is near its limit, so it gave the part back." in text(row)
    assert re.search(r'<code class="wk-path">\.all-nighter/given-back/choice-4\.md</code>', row)
    assert re.search(r'<code class="wk-branch">overnight/run-1/01-search</code>', row)
    assert "Given back by the program" in text(row)
    assert "<a " not in row and "href" not in row


def test_a_given_back_part_a_helper_wrote_names_the_helper():
    g = part("choice-4", "Search the history", "given_back", given_back={
        "id": "g", "at": "", "reason": "ended", "why": "w", "note": "n.md", "branch": "b", "commit": "", "tests": "",
        "by": "helper", "helper": "matthew-codex-1"})
    assert "Given back by matthew-codex-1." in text(run(answer([g]))["screen"])


def test_the_signins_are_their_own_rows_with_laptop_tool_label_and_room():
    out = run()
    rs = re.findall(r'<li class="wk-row wk-signin" data-signin="([^"]+)">(.*?)</li>', out["screen"], re.S)
    assert [k for k, _ in rs] == [SI["id"], SI2["id"]]
    assert "jonathan · Claude Code · personal" in text(rs[0][1]) and "Has room · 40% left" in text(rs[0][1]) and "holds 1 part" in text(rs[0][1])
    assert "matthew · Codex · school" in text(rs[1][1]) and "Near its limit" in text(rs[1][1]) and "holds" not in text(rs[1][1])
    assert out["screen"].index("wk-list") < out["screen"].index("wk-signins")


def test_every_text_from_the_server_is_shown_and_never_as_markup():
    ans = answer([part("choice-1", EVIL, "ready")], [{**SI, "label": EVIL}])
    out = run(ans)
    assert EVIL not in out["screen"] and out["screen"].count("&lt;img src=x onerror=alert(1)&gt;") == 2


def test_empty_answers_say_so_in_plain_words():
    out = run(answer([], []))
    assert "The plan has no parts yet." in text(out["screen"]) and "No sign-ins are recorded yet." in text(out["screen"])
    assert "wk-row" not in out["screen"]


def test_a_bad_first_answer_shows_one_quiet_line_not_a_blank_screen():
    for bad in ({"$status": 500, "$body": {"ok": False}}, {"$fail": True}):
        out = run(bad)
        assert "wk-row" not in out["screen"] and "could not be read" in text(out["screen"])


def test_a_later_bad_answer_keeps_the_last_good_list_and_the_list_is_read_again():
    good = answer()
    out = run_app(spec([good, {"$fail": True}], steps=[{"fire": 5000}]), SCREEN)
    assert out["fetched"].count("/api/work") >= 2 and "Paste history" in text(out["screen"])


def test_with_the_switch_on_the_side_bar_row_and_the_address_are_there():
    on = run()
    assert 'class="ni act" data-go="#/work"' in on["sb"] and on["hash"] == "#/work" and "Work list" in text(on["sb"])


def test_with_the_switch_off_there_is_no_row_no_screen_and_nothing_asked_for():
    off = run_app(spec(switches={"work_list": False}), SCREEN)
    assert 'data-go="#/work"' not in off["sb"]
    assert "wk-wrap" not in off["screen"] and "wk-row" not in off["screen"] and off["fetched"].count("/api/work") == 0


def test_the_queue_switch_does_not_bring_the_work_list_in():
    out = run_app(spec(switches={"queue": True, "work_list": False}), SCREEN)
    assert 'data-go="#/work"' not in out["sb"] and out["fetched"].count("/api/work") == 0


def decided_spec(hash_="#/work"):
    s = spec(switches={"work_list": True, "orchestrator_decides": True})
    s["hash"] = hash_
    s["answers"]["/api/agents"] = {"ok": True, "run": None, "choice": None, "agents": []}
    return s


def test_with_orchestrator_decides_on_there_is_no_work_list_row_and_the_work_address_opens_ai_helpers():
    out = run_app(decided_spec(), SCREEN, "screen-helpers.js")
    assert 'data-go="#/work"' not in out["sb"] and "Work list" not in text(out["sb"])
    assert 'class="ni act" data-go="#/helpers"' in out["sb"] and text(out["tb"]).startswith("AI helpers")
    assert "wk-wrap" not in out["screen"] and "wk-row" not in out["screen"] and out["screen"].strip() != ""
    assert out["fetched"].count("/api/work") == 0


def test_with_orchestrator_decides_on_a_work_address_with_more_after_it_opens_ai_helpers_too():
    out = run_app(decided_spec("#/work/part-1"), SCREEN, "screen-helpers.js")
    assert 'class="ni act" data-go="#/helpers"' in out["sb"] and "wk-wrap" not in out["screen"]
    assert out["fetched"].count("/api/work") == 0


def test_with_orchestrator_decides_off_and_work_list_on_the_row_and_the_screen_are_as_before():
    out = run_app(spec(switches={"work_list": True, "orchestrator_decides": False}), SCREEN, "screen-helpers.js")
    assert 'class="ni act" data-go="#/work"' in out["sb"] and "Work list" in text(out["screen"]) and out["fetched"].count("/api/work") == 1
