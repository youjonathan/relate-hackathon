"""The work list's read (src/gatekeeper/workstate.py, `GET /api/work`; switch `work_list`, docs/work-list.md): the five
states of a part, the sign-ins, the route's switch, and a read of the saved example. `build` is pure, so the states are
tested on made-up rows; the seam reads (give-backs, sign-ins, handouts) are stood in where another piece owns them."""

import json
from pathlib import Path

import pytest

from gatekeeper import giveback, handout, pageserver, signins, sorting, switches, workstate
from test_talk_routes import Live, example  # noqa: F401  (the saved example copy)

PARTS = [{"id": f"choice-{n}", "title": t} for n, t in
         enumerate(["Copy a link", "Paste history", "Sync across laptops", "Search the history", "Pin an item"], 1)]
P1, P2, P3, P4, P5 = (p["id"] for p in PARTS)
SI_CLAUDE = {"id": "signin-jonathan-aaaaaaaaaaaaaaaa", "copy": "jonathan", "tool": "claude", "label": "personal",
             "reading": "room", "left": 40, "at": "2026-12-06T09:00:00Z"}
SI_CODEX = {"id": "signin-matthew-bbbbbbbbbbbbbbbb", "copy": "matthew", "tool": "codex", "label": "school",
            "reading": "near", "left": None, "at": None}
TASKS = [
    {"helper": "agent-jonathan-1", "name": "jonathan-opencode", "laptop": "jonathan", "tool": "opencode",
     "parts": [P2], "at": "2026-12-06T09:30:00Z"},
    {"helper": "agent-emma-1", "name": "emma-claude", "laptop": "emma", "tool": "claude-code",
     "parts": [P1], "at": "2026-12-06T08:00:00Z"}]
GIVEBACK = {"id": "giveback-matthew-1", "at": "2026-12-06T10:00:00Z", "reason": "near", "why": giveback.REASON_WHY["near"],
            "note": giveback.note_path(P4), "branch": "overnight/run-1/01-search", "commit": "abc123", "tests": "",
            "by": "program", "part": P4, "agent": None, "helper": "", "returns": "handout-x", "carried_by": None}


def built(**kw):
    args = dict(parts=PARTS, needs={}, done=set(), handouts={}, opens={}, tasks=[], agent_signin={},
                signin_rows=[SI_CLAUDE, SI_CODEX])
    args.update(kw)
    return workstate.build(**args)


def states(ans):
    return {p["id"]: p["state"] for p in ans["parts"]}


def part(ans, pid):
    return next(p for p in ans["parts"] if p["id"] == pid)


def test_every_part_has_one_row_in_the_plans_order_and_a_ready_part_is_ready():
    ans = built()
    assert [p["id"] for p in ans["parts"]] == [p["id"] for p in PARTS]
    assert set(states(ans).values()) == {"ready"}
    assert ans["counts"] == {"done": 0, "given_back": 0, "held": 0, "waiting": 0, "ready": 5}


def test_done_wins_over_everything_and_waits_for_nothing():
    ans = built(done={P1}, needs={P1: [P2]}, tasks=TASKS)
    assert part(ans, P1)["state"] == "done" and part(ans, P1)["waiting_for"] == [] and part(ans, P1)["held"] is None


def test_held_names_the_helper_laptop_signin_and_since_when_from_runs_under():
    ans = built(tasks=TASKS, agent_signin={"agent-emma-1": SI_CLAUDE["id"]})
    held = part(ans, P1)["held"]
    assert part(ans, P1)["state"] == "held"
    assert held == {"helper": "agent-emma-1", "name": "emma-claude", "laptop": "emma",
                    "signin": {"id": SI_CLAUDE["id"], "label": "personal", "tool": "claude"}, "tool": "claude-code",
                    "since": "2026-12-06T08:00:00Z", "claimed": True}
    assert part(ans, P2)["held"]["signin"] is None   # no RUNS_UNDER, no named sign-in
    assert [s["holds"] for s in ans["signins"]] == [[P1], []]


def test_a_handout_holds_a_part_before_anyone_claims_it_and_its_signin_comes_from_to_signin():
    ho = {P3: {"handout": "handout-1", "laptop": "matthew", "by": "", "why": "", "at": "2026-12-06T09:10:00Z",
               "brief": "", "signin": SI_CODEX["id"]}}
    ans = built(handouts=ho, tasks=TASKS)
    held = part(ans, P3)["held"]
    assert part(ans, P3)["state"] == "held"
    assert held["claimed"] is False and held["helper"] == "" and held["laptop"] == "matthew" and held["since"] == "2026-12-06T09:10:00Z"
    assert held["signin"] == {"id": SI_CODEX["id"], "label": "school", "tool": "codex"}


def test_a_handout_is_claimed_by_the_helper_on_its_laptop_whose_claim_came_after_it():
    tasks = TASKS + [{"helper": "agent-matthew-1", "name": "matthew-codex-1", "laptop": "matthew", "tool": "codex",
                      "parts": [P3], "at": "2026-12-06T09:20:00Z"},
                     {"helper": "agent-matthew-0", "name": "matthew-codex-2", "laptop": "matthew", "tool": "codex",
                      "parts": [P3], "at": "2026-12-06T09:00:00Z"}]   # claimed before the hand-off: not its helper
    ho = {P3: {"handout": "handout-1", "laptop": "matthew", "by": "", "why": "", "at": "2026-12-06T09:10:00Z", "brief": ""}}
    held = part(built(handouts=ho, tasks=tasks, agent_signin={"agent-matthew-1": SI_CODEX["id"]}), P3)["held"]
    assert held["helper"] == "agent-matthew-1" and held["claimed"] is True and held["signin"]["label"] == "school"


def test_a_handout_that_takes_a_part_back_from_every_laptop_holds_nothing():
    ho = {P3: {"handout": "handout-1", "laptop": "", "by": "jonathan", "why": "", "at": "2026-12-06T09:10:00Z", "brief": ""}}
    assert part(built(handouts=ho), P3)["state"] == "ready"


def test_waiting_names_each_part_not_done_and_a_done_need_does_not_wait():
    ans = built(needs={P3: [P1, P2], P4: [P1]}, done={P1})
    assert part(ans, P3)["state"] == "waiting" and part(ans, P3)["waiting_for"] == [{"id": P2, "title": "Paste history"}]
    assert part(ans, P4)["state"] == "ready" and part(ans, P4)["waiting_for"] == []


def test_a_need_that_is_no_longer_in_the_plan_does_not_make_a_part_wait():
    assert part(built(needs={P3: ["choice-gone"]}), P3)["state"] == "ready"


def test_a_part_that_is_held_is_held_even_when_it_needs_an_undone_part():
    ans = built(needs={P2: [P1]}, tasks=TASKS)
    assert part(ans, P2)["state"] == "held" and part(ans, P2)["waiting_for"] == [{"id": P1, "title": "Copy a link"}]


def test_given_back_carries_its_note_path_branch_and_reason_and_wins_over_a_stale_claim():
    old = {"helper": "agent-matthew-1", "name": "matthew-codex-1", "laptop": "matthew", "tool": "codex",
           "parts": [P4], "at": "2026-12-06T08:30:00Z"}
    ans = built(opens={P4: GIVEBACK}, tasks=[old])
    row = part(ans, P4)
    assert row["state"] == "given_back" and row["held"] is None
    assert row["given_back"]["note"] == f".all-nighter/given-back/{P4}.md" and row["given_back"]["branch"] == "overnight/run-1/01-search"
    assert row["given_back"]["reason"] == "near" and row["given_back"]["by"] == "program"


def test_all_five_states_in_one_answer_and_the_counts_add_up():
    ans = built(done={P1}, opens={P4: GIVEBACK}, tasks=TASKS[:1], needs={P5: [P3]})
    assert states(ans) == {P1: "done", P2: "held", P3: "ready", P4: "given_back", P5: "waiting"}
    assert ans["counts"] == {"done": 1, "given_back": 1, "held": 1, "waiting": 1, "ready": 1}


def test_the_signins_are_the_rows_as_read_each_with_the_parts_it_holds():
    ans = built(tasks=TASKS, agent_signin={"agent-jonathan-1": SI_CLAUDE["id"]})
    assert [s["id"] for s in ans["signins"]] == [SI_CLAUDE["id"], SI_CODEX["id"]]
    assert ans["signins"][0]["holds"] == [P2] and ans["signins"][0]["reading"] == "room" and ans["signins"][1]["reading"] == "near"


def test_tasks_leave_out_the_talk_box_the_crew_and_an_ended_helper():
    helpers = [
        {"id": "a1", "name": "emma-claude", "tool": "claude-code", "laptop": "emma", "ended": None,
         "works": [{"id": "w1", "at": "2026-12-06T08:00:00Z", "choices": [{"id": P1}]},
                   {"id": "w2", "at": "2026-12-06T09:00:00Z", "choices": [{"id": P2}]}]},
        {"id": "a2", "name": "talk", "tool": "talk-box", "laptop": "emma", "ended": None,
         "works": [{"id": "w3", "at": "x", "choices": [{"id": P3}]}]},
        {"id": "a3", "name": "emma-claude-2", "tool": "claude-code", "laptop": "emma", "ended": {"by": "jonathan"},
         "works": [{"id": "w4", "at": "x", "choices": [{"id": P4}]}]},
        {"id": "a4", "name": "idle", "tool": "codex", "laptop": "matthew", "ended": None, "works": []}]
    helpers[1]["tool"] = sorting.TALKBOX_TOOL
    assert workstate.tasks_of(helpers) == [{"helper": "a1", "name": "emma-claude", "laptop": "emma", "tool": "claude-code",
                                            "parts": [P2], "at": "2026-12-06T09:00:00Z"}]   # its newest claim only


def test_merged_parts_reads_the_kits_runs_and_ignores_what_it_cannot_read(tmp_path):
    from gatekeeper.overnight import layout
    home = tmp_path / "home"
    (home / "copy").mkdir(parents=True)
    run = home / "overnight" / "run-1"
    for n, record in enumerate([{"part": {"id": P1}, "merge": {"commit": "abc"}}, {"part": {"id": P2}},
                                {"part": {"id": P3}, "merge": {"commit": "def"}}], 1):
        folder = run / "helpers" / f"{n:02d}"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(json.dumps(record), encoding="utf-8")
    (run / "helpers" / "04").mkdir()                                   # no record
    (run / "helpers" / "05").mkdir()
    (run / "helpers" / "05" / "record.json").write_text("not json", encoding="utf-8")
    (run / "run.json").write_text("{}", encoding="utf-8")
    assert workstate.merged_parts(home / "copy") == {P1, P3}
    assert workstate.merged_parts(tmp_path / "nowhere" / "copy") == set()
    assert layout.list_runs(home)


# ---- the route and the read of a copy -------------------------------------------------------------------------

def seams(monkeypatch, opens=None, rows=None, agents=None, current=None):
    """Stand in for the reads another piece owns, while it may still be unbuilt."""
    monkeypatch.setattr(giveback, "open_givebacks", lambda data: opens or {})
    monkeypatch.setattr(signins, "rows", lambda data: rows or [])
    monkeypatch.setattr(signins, "agents", lambda data: agents or {})
    monkeypatch.setattr(handout, "current", lambda data: current or {})


def test_the_switch_is_shipped_on_and_apart_from_queue():
    shipped = json.loads(switches.FILE.read_text(encoding="utf-8"))
    assert shipped["work_list"] is True and "queue" in shipped and shipped["queue"] is False


def test_the_route_is_listed_and_not_a_write():
    assert "/api/work" in pageserver.ADDRESSES and "/api/work" not in pageserver.WRITE_ADDRESSES
    assert "work" in pageserver.SCREENS and "screen-work.js" in pageserver.APP_FILES and "screen-work.css" in pageserver.APP_FILES


def test_off_the_route_answers_like_an_unknown_address(work_list_off, example, monkeypatch):  # noqa: F811
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    page = Live(example)
    try:
        assert pageserver.switches().get("work_list") is False
        got, want = page.request("GET", "/api/work"), page.request("GET", "/api/nothing-here")
        assert got[0] == want[0] == 404 and got[2] == want[2]
        assert page.request("POST", "/api/work", {})[0] == page.request("POST", "/api/nothing-here", {})[0]
        assert page.get("/api/switches")[1]["work_list"] is False
    finally:
        page.stop()


def test_the_queue_switch_alone_does_not_turn_the_work_list_on(work_list_off, example, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "queue")
    page = Live(example)
    try:
        assert page.request("GET", "/api/work")[0] == 404
    finally:
        page.stop()


def test_on_the_route_reads_the_plans_parts_and_the_seam_reads(example, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    page = Live(example)
    try:
        seams(monkeypatch)
        status, ans = page.get("/api/work")
        assert status == 200 and ans["ok"] is True and ans["signins"] == []
        assert ans["parts"] and all(p["state"] in workstate.STATES for p in ans["parts"])
        assert sum(ans["counts"].values()) == len(ans["parts"])
        first = ans["parts"][0]["id"]
        seams(monkeypatch, opens={first: {**GIVEBACK, "part": first}}, rows=[SI_CLAUDE])
        status, ans = page.get("/api/work")
        assert status == 200 and ans["parts"][0]["state"] == "given_back" and ans["signins"][0]["label"] == "personal"
        assert page.get("/api/switches")[1]["work_list"] is True
    finally:
        page.stop()


def test_the_read_never_writes_the_copy(example, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    before = (Path(example) / "changes.jsonl").read_bytes()
    page = Live(example)
    try:
        seams(monkeypatch)
        assert page.get("/api/work")[0] == 200
    finally:
        page.stop()
    assert (Path(example) / "changes.jsonl").read_bytes() == before


def test_the_real_seam_reads_answer_on_the_example_once_they_are_built(example, monkeypatch):  # noqa: F811
    """No stand-ins: whatever `giveback`, `signins` and `handout` give, the list is well formed (skips while they raise
    NotImplementedError)."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    page = Live(example)
    try:
        status, ans = page.get("/api/work")
        if status == 500:
            pytest.skip("a seam read is not built yet")
        assert status == 200 and ans["ok"] is True and isinstance(ans["signins"], list)
        assert all(p["state"] in workstate.STATES for p in ans["parts"])
    finally:
        page.stop()


def test_a_give_back_older_than_a_handout_in_force_or_a_later_claim_shows_the_part_as_held():
    """The state of a given-back part is stale once the part is handed on or claimed again, with or without a carrying link."""
    new = {"handout": "handout-matthew-2", "laptop": "matthew", "by": "", "why": "w", "at": "2026-12-06T10:30:00Z", "brief": ""}
    ans = built(opens={P4: GIVEBACK}, handouts={P4: new})
    row = next(r for r in ans["parts"] if r["id"] == P4)
    assert row["state"] == "held" and row["held"]["laptop"] == "matthew" and row["given_back"] is None
    older = {**new, "at": "2026-12-06T09:59:59Z"}   # a Handout older than the give-back (a runner-up) is not the part handed on
    assert next(r for r in built(opens={P4: GIVEBACK}, handouts={P4: older})["parts"] if r["id"] == P4)["state"] == "given_back"
    claimed = {"helper": "agent-matthew-9", "name": "m", "laptop": "matthew", "tool": "claude-code", "parts": [P4],
               "at": "2026-12-06T10:05:00Z"}
    row = next(r for r in built(opens={P4: GIVEBACK}, tasks=[claimed])["parts"] if r["id"] == P4)
    assert row["state"] == "held" and row["held"]["helper"] == "agent-matthew-9"
    before = {**claimed, "at": "2026-12-06T09:00:00Z"}   # the helper that gave it back: its claim is older
    assert next(r for r in built(opens={P4: GIVEBACK}, tasks=[before])["parts"] if r["id"] == P4)["state"] == "given_back"
