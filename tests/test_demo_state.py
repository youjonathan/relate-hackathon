"""The reads of "Can we demo right now?" (docs/demo-check.md): each step's state, what changed under
it since its run and from where, what a cut would break, and the `demo` command.

Copies are built with the core's signed statements and software passkeys, as
`test_demo_statements.py` does; the gatekeeper's clock is replaced so every record has a time the
test chose. These tests show the reads, not that a real passkey protects anyone."""

import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from gatekeeper import actions, cli, demo, demostate
from gatekeeper import gatekeeper as gkmod
from gatekeeper.changes import build_statement
from gatekeeper.kinds import load as load_kinds
from test_always_on import ups  # noqa: F401  (a fixture)
from test_changes import C, L, JONATHAN, TEAM_FILE, World
from test_demo_statements import (DEMO1, DEMO2, IDEA, NOOR, apart, forge, nsteps, run_text,  # noqa: F401
                                  steps_text, sign, sync_both)

V1, V2, V3 = "version-laptop-v1", "version-laptop-v2", "version-laptop-v3"
CAL, SIGNIN, DRAG, SLOT = "choice-laptop-backgroundsaver", "choice-laptop-accountsignin", "choice-laptop-copyalerts", "choice-laptop-slot"
MATCHING, AUTH, REPORTS, WIDGET = ("choice-laptop-history", "choice-laptop-auth", "choice-laptop-reports",
                                   "choice-laptop-widget")
S1, S2, S3, S4 = "demostep-laptop-s1", "demostep-laptop-s2", "demostep-laptop-s3", "demostep-laptop-s4"
STEPS = [(S1, [CAL], "Open the background saver"), (S2, [MATCHING], "See the history"),
         (S3, [REPORTS], "Open the reports"), (S4, [DRAG], "Get a copy alert")]
KINDS = load_kinds(TEAM_FILE)
RUN_AT = "2026-11-28T11:20:00Z"
RUN_EPOCH = datetime(2026, 11, 28, 11, 20, tzinfo=timezone.utc).timestamp()


class Clock:
    def __init__(self):
        self.t = "2026-11-28T11:00:00Z"

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(gkmod, "_now", c)
    return c


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


HELP = "choice-laptop-help"


def v1_text(adds=(), needs=()):
    """Jonathan's first version: background saver (copy alerts, a slot inside it), Account sign-in, history,
    an auth part and reports (a widget in it). History needs sign-in, sign-in needs auth, and the
    slot needs auth too (a nested part's need: the background saver step shows the background saver, and a part
    inside it needing a part that goes breaks the step). `adds` and `needs` add more."""
    base = [(CAL, V1, "Background saver"), (SIGNIN, V1, "Account sign-in"), (DRAG, CAL, "Copy alerts"),
            (SLOT, DRAG, "Slot"), (MATCHING, V1, "History"), (AUTH, V1, "Auth"),
            (REPORTS, V1, "Reports"), (WIDGET, REPORTS, "Widget"), *adds]
    return build_statement(JONATHAN, "laptop", V1, IDEA, "an app saves everything you copy", "the first plan", "", (), (),
                           base, "Clipboard", needs=[(MATCHING, SIGNIN), (SIGNIN, AUTH), (SLOT, AUTH), *needs])


def scene_with(world, clock, adds=(), needs=(), **kw):
    """`scene`, with more parts and needs in the first version."""
    return scene(world, clock, v1=v1_text(adds, needs), **kw)


def v2_text(goes, stays=None, adds=(), needs=(), version=V2, replaces=V1, person=JONATHAN, copy="laptop"):
    tops = (CAL, SIGNIN, MATCHING, AUTH, REPORTS)
    stays = [t for t in tops if t not in goes] if stays is None else stays
    return build_statement(person, copy, version, IDEA, "a later plan", "r", replaces, stays, goes, list(adds),
                           needs=needs)


def put(gk, who, **request):
    out = gk.submit(who, request)
    assert out.outcome == "accepted", out
    return out


def take(gk, n, part, agent="agent-laptop-a1", who=L, copy="laptop"):
    """The helper takes work n for the part: the Work, who took it, what it serves."""
    work = f"work-{copy}-w{n}"
    put(gk, who, action="add_item", kind="Work", item_id=work, fields={"title": f"task {n}"})
    put(gk, who, action="add_link", link="TOOK", from_id=agent, to_id=work)
    put(gk, who, action="add_link", link="SERVES", from_id=work, to_id=part)
    return work


def touch(gk, work, path, who=L):
    put(gk, who, action="add_if_absent", kind="File", fields={"path": path})
    put(gk, who, action="add_link", link="CHANGED", from_id=work,
        to_id=actions.named_item_id("File", {"path": path}, KINDS))


def at(gk, clock, when, fn):
    clock.t = when
    return fn()


def scene(world, clock, runs=(S1, S2, S3, S4), deadline="2026-12-05T17:00:00Z", v1=None):
    """The laptop with version 1, one agent and old work under the background saver (touching watcher.swift), a
    demo of four steps signed at 11:10, and a run of each step in `runs` at 11:20."""
    laptop = world.open(world.laptop)
    clock.t = "2026-11-28T11:00:00Z"
    assert world.submit(laptop, v1 or v1_text()).outcome == "accepted"
    put(laptop, L, action="add_item", kind="Agent", item_id="agent-laptop-a1", fields={"name": "Emma", "tool": "claude-code"})
    touch(laptop, take(laptop, 1, CAL), "watcher.swift")
    clock.t = "2026-11-28T11:10:00Z"
    assert sign(world, laptop, steps_text(steps=STEPS, deadline=deadline)).outcome == "accepted"
    clock.t = RUN_AT
    for n, step in enumerate(runs, 1):
        assert sign(world, laptop, run_text(f"run-laptop-r{n}", step)).outcome == "accepted"
    clock.t = "2026-11-28T11:40:00Z"
    return laptop


def read(gk, **kw):
    """`demo_state` through the gatekeeper's own connection, on its writer thread."""
    project = kw.pop("project", None)
    return gk._call(lambda: demostate.demo_state(gk._store._conn, gk.copy.changes_path, now=kw.pop("now", None),
                                                 project=project, **kw))


def cut(gk, *parts, **kw):
    return gk._call(lambda: demostate.cut_breaks(gk._store._conn, cut=parts, **kw))


def states(answer):
    return {s["id"]: s["state"] for s in answer["steps"]}


def step(answer, step_id):
    return next(s for s in answer["steps"] if s["id"] == step_id)


# ---- the states ------------------------------------------------------------------------------

def test_a_step_never_run_says_so_and_a_run_with_nothing_changed_says_it_worked(world, clock):
    laptop = scene(world, clock, runs=(S1,))
    a = read(laptop)
    assert states(a) == {S1: demostate.WORKED, S2: demostate.NEVER_RUN, S3: demostate.NEVER_RUN,
                         S4: demostate.NEVER_RUN}
    assert [s["number"] for s in a["steps"]] == [1, 2, 3, 4]
    s1 = step(a, S1)
    assert s1["run"] == {"id": "run-laptop-r1", "who": JONATHAN, "at": RUN_AT} and s1["changes"] == []
    assert s1["parts"] == [{"id": CAL, "title": "Background saver"}] and s1["text"] == "Open the background saver"
    assert a["idea"]["id"] == IDEA and a["demo"]["id"] == DEMO1 and a["demo"]["signer"] == JONATHAN
    assert a["cannot_see"] == list(demostate.CANNOT_SEE)


def test_the_newest_run_of_a_step_counts(world, clock):
    laptop = scene(world, clock, runs=())
    for n, when in ((1, "2026-11-28T11:20:00Z"), (2, "2026-11-28T11:50:00Z")):
        clock.t = when
        assert sign(world, laptop, run_text(f"run-laptop-r{n}", S1)).outcome == "accepted"
    assert read(laptop)["steps"][0]["run"]["id"] == "run-laptop-r2"


def test_the_deadline_and_the_hours_left_from_the_clock_given(world, clock):
    laptop = scene(world, clock)
    a = read(laptop, now="2026-12-05T05:00:00Z")
    assert a["deadline"] == {"at": "2026-12-05T17:00:00Z", "hours_left": 12.0, "minutes_left": 720,
                             "seconds_left": 43200, "passed": False, "span": "12 hours",
                             "line": "Deadline 2026-12-05T17:00:00Z: 12 hours left.",
                             "source": "demo", "words": None}
    late = read(laptop, now=datetime(2026, 12, 5, 19, 30, tzinfo=timezone.utc))["deadline"]
    assert late["hours_left"] == -2.5 and "passed 2.5 hours ago" in late["line"]
    assert demostate.deadline_line("", "2026-12-05T05:00:00Z") == {
        "at": None, "hours_left": None, "minutes_left": None, "seconds_left": None, "passed": None,
        "span": None, "line": "No deadline is set.", "source": None, "words": None}


@pytest.mark.parametrize("now, passed, seconds, span", [
    ("2026-12-05T17:00:20Z", True, -20, "less than a minute"), ("2026-12-05T16:59:20Z", False, 40, "less than a minute"),
    ("2026-12-05T17:00:00Z", False, 0, "less than a minute"), ("2026-12-05T17:02:00Z", True, -120, "2 minutes"),
    ("2026-12-05T16:58:00Z", False, 120, "2 minutes"), ("2026-12-05T17:02:59Z", True, -179, "3 minutes")])
def test_the_deadline_says_whether_it_has_passed_and_the_words_the_screen_uses(now, passed, seconds, span):
    d = demostate.deadline_line("2026-12-05T17:00:00Z", now)
    assert (d["passed"], d["seconds_left"], d["span"]) == (passed, seconds, span)
    assert d["line"] == (f"Deadline 2026-12-05T17:00:00Z: passed {span} ago." if passed
                         else f"Deadline 2026-12-05T17:00:00Z: {span} left.")


@pytest.mark.parametrize("now, line", [
    ("2026-12-05T17:02:00Z", "passed 2 minutes ago."), ("2026-12-05T17:00:20Z", "passed less than a minute ago."),
    ("2026-12-05T16:59:50Z", "less than a minute left."), ("2026-12-05T16:43:00Z", "17 minutes left."),
    ("2026-12-05T16:59:00Z", "1 minute left."), ("2026-12-05T16:00:00Z", "1 hour left."),
    ("2026-12-05T18:30:00Z", "passed 1.5 hours ago."), ("2026-12-05T05:00:00Z", "12 hours left.")])
def test_the_deadline_says_minutes_near_it_and_never_minus_zero_or_zero_hours(now, line):
    d = demostate.deadline_line("2026-12-05T17:00:00Z", now)
    assert d["line"].endswith(line) and "-0" not in d["line"].split(": ", 1)[1] and " 0 hours" not in d["line"]
    assert str(d["hours_left"]) != "-0.0"


def test_a_recorded_file_edited_again_in_a_worktree_after_the_run_is_run_it_again_and_names_the_folder(
        world, clock, tmp_path, monkeypatch):
    laptop = scene(world, clock)
    main = project(tmp_path, name="main", **{"watcher.swift": RUN_EPOCH - 600})
    wt = project(tmp_path, name="wt", **{"watcher.swift": RUN_EPOCH + 600})
    monkeypatch.setattr("gatekeeper.hooks.worktrees", lambda folder: [Path(folder).resolve(), wt.resolve()])
    a = read(laptop, project=main)
    assert states(a)[S1] == demostate.RUN_AGAIN
    [c] = step(a, S1)["changes"]
    assert (c["file"], c["folder"], c["at"]) == ("watcher.swift", str(wt.resolve()), "2026-11-28T11:30:00Z")
    assert a["files"]["folders"] == [str(main.resolve()), str(wt.resolve())] and "2 working folders" in a["files"]["line"]
    # a file only the main folder has, or one edited before the run everywhere, leaves the step worked
    (wt / "watcher.swift").unlink()
    assert states(read(laptop, project=main))[S1] == demostate.WORKED
    assert step(read(laptop, project=main), S1)["files_missing"] == []


def real_worktree(tmp_path):
    """A real temporary repo with watcher.swift, and a real `git worktree add` of it: the repo's file is
    made older than the run, the worktree's file carries the time git made it (now, after the run)."""
    import subprocess
    main = tmp_path / "repo"
    main.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(main)]
    subprocess.run([*git, "init", "-q"], check=True)
    (main / "watcher.swift").write_text("x")
    subprocess.run([*git, "add", "watcher.swift"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "one"], check=True)
    os.utime(main / "watcher.swift", (RUN_EPOCH - 600, RUN_EPOCH - 600))
    wt = tmp_path / "linked"
    subprocess.run([*git, "worktree", "add", "-q", str(wt), "-b", "side"], check=True)
    return main, wt


def test_a_new_real_worktree_made_after_the_run_does_not_flip_the_steps_but_a_later_edit_in_it_does(
        world, clock, tmp_path):
    import time
    laptop = scene(world, clock)
    main, wt = real_worktree(tmp_path)
    assert (wt / "watcher.swift").stat().st_mtime > RUN_EPOCH   # git wrote it after the run, with no edit
    born = demostate._worktree_born(wt.resolve())
    assert born is not None and born >= (wt / "watcher.swift").stat().st_mtime - 60
    assert demostate._worktree_born(main.resolve()) is None
    a = read(laptop, project=main)
    assert a["files"]["folders"] == [str(main.resolve()), str(wt.resolve())]
    assert states(a)[S1] == demostate.WORKED and step(a, S1)["changes"] == []
    later = time.time() + 120   # a later edit in the worktree still counts
    os.utime(wt / "watcher.swift", (later, later))
    a = read(laptop, project=main)
    assert states(a)[S1] == demostate.RUN_AGAIN
    [c] = step(a, S1)["changes"]
    assert (c["file"], c["folder"]) == ("watcher.swift", str(wt.resolve()))


def test_each_file_is_looked_up_once_per_folder_for_the_whole_answer(world, clock, tmp_path, monkeypatch):
    laptop = scene(world, clock, runs=())
    main = project(tmp_path, name="main", **{"watcher.swift": RUN_EPOCH - 600})
    wt = project(tmp_path, name="wt", **{"watcher.swift": RUN_EPOCH - 600})
    monkeypatch.setattr("gatekeeper.hooks.worktrees", lambda folder: [Path(folder).resolve(), wt.resolve()])
    clock.t = "2026-11-28T11:15:00Z"
    touch(laptop, take(laptop, 2, SLOT), "watcher.swift")   # the background saver step and the copy alerts step both have it under them
    clock.t = RUN_AT
    for n, st in enumerate((S1, S4), 1):
        assert sign(world, laptop, run_text(f"run-laptop-r{n}", st)).outcome == "accepted"
    clock.t = "2026-11-28T11:40:00Z"
    made = []
    real = demostate._FileTimes
    monkeypatch.setattr(demostate, "_FileTimes", lambda *a, **kw: made.append(real(*a, **kw)) or made[-1])
    a = read(laptop, project=main)
    assert states(a)[S1] == states(a)[S4] == demostate.WORKED
    [files] = made
    assert files.lookups == 2   # watcher.swift in each of the two folders, not once per step


# ---- what changed since the run, by source ----------------------------------------------------

def kinds_of(answer, step_id):
    return sorted(c["kind"] for c in step(answer, step_id)["changes"])


def test_new_work_under_the_step_is_new_and_names_who_and_when(world, clock):
    laptop = scene(world, clock)
    take(laptop, 2, CAL)
    a = read(laptop)
    assert states(a)[S1] == demostate.RUN_AGAIN
    [c] = step(a, S1)["changes"]
    assert (c["kind"], c["source"], c["work"], c["who"], c["at"]) == (
        "new work", "the change log", "work-laptop-w2", "agent-laptop-a1", "2026-11-28T11:40:00Z")
    assert c["part"] == {"id": CAL, "title": "Background saver"}
    assert (c["work_title"], c["agent_name"]) == ("task 2", "Emma")   # names beside the ids
    assert states(a)[S2] == states(a)[S3] == demostate.WORKED


def test_new_work_under_a_part_nested_two_deep_marks_the_step(world, clock):
    laptop = scene(world, clock)
    take(laptop, 2, SLOT)  # background saver > copy alerts > slot
    a = read(laptop)
    assert states(a)[S1] == states(a)[S4] == demostate.RUN_AGAIN
    assert states(a)[S2] == states(a)[S3] == demostate.WORKED


def test_new_work_under_a_part_a_step_needs_two_links_away_marks_the_step(world, clock):
    laptop = scene(world, clock)
    take(laptop, 2, AUTH)  # history need sign-in, sign-in needs auth
    a = read(laptop)
    assert states(a)[S2] == demostate.RUN_AGAIN
    assert {u["id"]: u["how"] for u in step(a, S2)["under"]} == {
        MATCHING: "part", SIGNIN: "needed", AUTH: "needed"}
    # the slot (inside the background saver) needs auth as well, so the background saver steps are under it too
    assert states(a)[S1] == states(a)[S4] == demostate.RUN_AGAIN and states(a)[S3] == demostate.WORKED


def test_new_work_under_a_part_nested_in_the_steps_own_part_marks_the_step(world, clock):
    laptop = scene(world, clock)
    take(laptop, 2, WIDGET)  # the widget is nested under the reports
    a = read(laptop)
    assert states(a)[S3] == demostate.RUN_AGAIN and states(a)[S1] == demostate.WORKED


def test_work_under_a_part_higher_up_or_unrelated_does_not_mark_the_step(world, clock):
    laptop = scene(world, clock)
    take(laptop, 2, CAL)  # the copy alerts step sits under the background saver, not above it
    take(laptop, 3, REPORTS)
    a = read(laptop)
    assert states(a) == {S1: demostate.RUN_AGAIN, S2: demostate.WORKED, S3: demostate.RUN_AGAIN,
                         S4: demostate.WORKED}
    # never up to the background saver or a version; auth is there because the slot needs it
    assert sorted(u["id"] for u in step(a, S4)["under"]) == sorted([AUTH, DRAG, SLOT])


def test_a_file_touched_for_the_first_time_by_work_under_the_step_is_named(world, clock):
    laptop = scene(world, clock)
    touch(laptop, "work-laptop-w1", "search.py")  # the old work under the background saver
    a = read(laptop)
    [c] = step(a, S1)["changes"]
    assert (c["kind"], c["source"], c["file"], c["work"], c["who"]) == (
        "new file", "the change log", "search.py", "work-laptop-w1", "agent-laptop-a1")
    assert (c["work_title"], c["agent_name"]) == ("task 1", "Emma")
    assert states(a)[S2] == states(a)[S3] == demostate.WORKED


def test_a_name_the_graph_read_does_not_have_yet_comes_from_the_change_logs_own_record(world, clock, monkeypatch):
    """The graph read can be a moment behind the log: here the three name reads find nothing."""
    laptop = scene(world, clock)
    take(laptop, 2, CAL)
    touch(laptop, "work-laptop-w2", "src/new.py")
    for name, var in (("WORK_TITLES", "w"), ("AGENT_NAMES", "a"), ("FILE_PATHS", "f")):
        monkeypatch.setattr(demostate, name, getattr(demostate, name).replace(
            f"WHERE {var}.id IN $ids", f"WHERE {var}.id IN $ids AND {var}.id = 'not there yet'"))
    changes = {c["kind"]: c for c in step(read(laptop), S1)["changes"]}
    assert changes["new file"]["file"] == "src/new.py"   # the path of the log's add_if_absent, found by its hash
    assert changes["new file"]["work_title"] == changes["new work"]["work_title"] == "task 2"
    assert changes["new work"]["agent_name"] == "Emma"


def test_a_name_in_neither_the_graph_nor_the_log_is_not_shown_as_the_id(world, clock, monkeypatch, today, capsys):
    laptop = scene(world, clock)
    monkeypatch.setattr(demostate._Log, "_name", lambda self, act: None)   # no record carries a name
    for name, var in (("WORK_TITLES", "w"), ("AGENT_NAMES", "a")):
        monkeypatch.setattr(demostate, name, getattr(demostate, name).replace(
            f"WHERE {var}.id IN $ids", f"WHERE {var}.id IN $ids AND {var}.id = 'not there yet'"))
    take(laptop, 2, CAL)
    [c] = step(read(laptop), S1)["changes"]
    assert c["work_title"] is None and c["agent_name"] is None and c["work"] == "work-laptop-w2"
    from gatekeeper import cli
    line = cli._change_line(c)
    assert demostate.NOT_READ in line and "work-laptop-w2" not in line and "agent-laptop-a1" not in line


def test_a_file_touched_under_an_unrelated_step_does_not_mark_this_one(world, clock):
    laptop = scene(world, clock)
    take(laptop, 2, REPORTS)  # a piece of work under the reports, before its file
    clock.t = "2026-11-28T11:45:00Z"
    touch(laptop, "work-laptop-w2", "reports.py")
    a = read(laptop)
    assert kinds_of(a, S3) == ["new file", "new work"]
    assert states(a)[S1] == states(a)[S2] == demostate.WORKED


def sign_v2(world, laptop, clock, text, when="2026-11-28T12:00:00Z"):
    clock.t = when
    out = world.submit(laptop, text)
    assert out.outcome == "accepted", out


def test_a_signed_change_that_drops_a_part_under_the_step_is_named_with_its_signer(world, clock):
    # history need sign-in; a help part nested under sign-in needs the widget (inside the
    # reports). The help part sits under a needed part, so it is "run it again" material, not "broken"
    laptop = scene_with(world, clock, adds=[(HELP, SIGNIN, "Sign-in help")], needs=[(HELP, WIDGET)])
    sign_v2(world, laptop, clock, v2_text((REPORTS,)))
    a = read(laptop)
    [c] = step(a, S2)["changes"]
    assert (c["kind"], c["part"]["id"], c["who"], c["at"], c["version"], c["source"]) == (
        "part dropped", WIDGET, JONATHAN, "2026-11-28T12:00:00Z", V2, "the change log")
    assert c["cut_part"] == {"id": REPORTS, "title": "Reports"} and c["nested"] is True
    assert states(a)[S2] == demostate.RUN_AGAIN and states(a)[S3] == demostate.BROKEN
    assert states(a)[S1] == states(a)[S4] == demostate.WORKED


def test_a_dropped_part_a_step_shows_is_named_as_the_part_dropped_itself(world, clock):
    laptop = scene_with(world, clock, adds=[(HELP, SIGNIN, "Sign-in help")], needs=[(HELP, REPORTS)])
    sign_v2(world, laptop, clock, v2_text((REPORTS,)))
    a = read(laptop)  # the help part needs the reports, which go: still only "run it again"
    assert {c["part"]["id"]: (c["cut_part"]["id"], c["nested"]) for c in step(a, S2)["changes"]} == {
        REPORTS: (REPORTS, False), WIDGET: (REPORTS, True)}
    assert states(a)[S2] == demostate.RUN_AGAIN


def test_a_part_that_needs_a_part_nested_under_a_dropped_part_breaks_the_step_not_a_quiet_worked(world, clock):
    # the slot (inside background saver > copy alerts) needs the widget (inside the reports); version 2 drops
    # the reports. The widget goes with them, so the background saver and copy alerts steps are broken, not "worked"
    laptop = scene_with(world, clock, needs=[(SLOT, WIDGET)])
    sign_v2(world, laptop, clock, v2_text((REPORTS,)))
    a = read(laptop)
    assert states(a) == {S1: demostate.BROKEN, S4: demostate.BROKEN, S3: demostate.BROKEN, S2: demostate.WORKED}
    [r] = step(a, S1)["reasons"]
    assert (r["part"]["id"], r["within"]["id"], r["needed"]["id"]) == (CAL, SLOT, WIDGET)
    assert r["cut_part"] == {"id": REPORTS, "title": "Reports"} and r["nested"] is True
    assert r["version"] == {"id": V2, "signer": JONATHAN, "at": "2026-11-28T12:00:00Z"}
    [r4] = step(a, S4)["reasons"]
    assert (r4["part"]["id"], r4["within"]["id"], r4["needed"]["id"]) == (DRAG, SLOT, WIDGET)


def test_a_need_of_a_part_nested_under_a_needed_part_is_under_the_step_and_only_run_it_again(world, clock):
    # history need sign-in; help, nested under sign-in, needs the widget (nested under the
    # reports): the help part is under the step as nested under a needed part, the widget as needed by
    # a part nested under a needed part (the broken rule follows no such need)
    laptop = scene_with(world, clock, adds=[(HELP, SIGNIN, "Sign-in help")], needs=[(HELP, WIDGET)])
    assert {u["id"]: u["how"] for u in step(read(laptop), S2)["under"]} == {
        MATCHING: "part", SIGNIN: "needed", AUTH: "needed", HELP: "nested under a needed part",
        WIDGET: "needed by a part nested under a needed part"}


def test_a_signed_change_that_adds_a_part_nested_under_the_steps_parts_is_named(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((), adds=[("choice-laptop-new", CAL, "New view")]))
    a = read(laptop)
    [c] = step(a, S1)["changes"]
    assert (c["kind"], c["part"], c["parent"], c["who"]) == (
        "part added", {"id": "choice-laptop-new", "title": "New view"}, {"id": CAL, "title": "Background saver"}, JONATHAN)
    # the copy alerts step sits under the background saver: a part added higher up does not mark it
    assert states(a)[S4] == states(a)[S2] == states(a)[S3] == demostate.WORKED


def test_a_signed_change_that_adds_a_need_from_a_part_under_the_step_is_named(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((), needs=[(WIDGET, MATCHING)]))
    a = read(laptop)
    [c] = step(a, S3)["changes"]
    assert (c["kind"], c["part"]["id"], c["needed"]["id"], c["who"]) == ("need added", WIDGET, MATCHING, JONATHAN)
    assert states(a)[S2] == states(a)[S1] == demostate.WORKED  # history need nothing new


def test_a_change_signed_before_the_run_does_not_mark_the_step(world, clock):
    laptop = world.open(world.laptop)
    clock.t = "2026-11-28T11:00:00Z"
    assert world.submit(laptop, v1_text()).outcome == "accepted"
    sign_v2(world, laptop, clock, v2_text((), adds=[("choice-laptop-new", CAL, "New view")]),
            when="2026-11-28T11:05:00Z")
    clock.t = "2026-11-28T11:10:00Z"
    assert sign(world, laptop, steps_text(steps=STEPS)).outcome == "accepted"
    clock.t = RUN_AT
    assert sign(world, laptop, run_text("run-laptop-r1", S1)).outcome == "accepted"
    a = read(laptop)
    assert states(a)[S1] == demostate.WORKED


# ---- this laptop's files ------------------------------------------------------------------------

WORKED_NO_PROJECT = (
    "no new work and no file touched for the first time under this step, and, in the change log since the run, no change that drops a part under it, adds a part under its parts or adds a need from a part under it"
    " (this laptop's files were not compared)")
WORKED_PROJECT = (
    "no new work and no file touched for the first time under this step, and, in the change log since the run, no change that drops a part under it, adds a part under its parts or adds a need from a part under it"
    "; and no recorded file under it newer than the run in the project's working folders on this laptop (in a linked working folder, newer than that folder's own creation too)")


def project(tmp_path, name="project", **files):
    root = tmp_path / name
    root.mkdir()
    for name, when in files.items():
        (root / name).write_text("x")
        os.utime(root / name, (when, when))
    return root


def test_a_recorded_file_changed_on_this_laptop_after_the_run_says_where_it_knows_it_from(world, clock, tmp_path):
    laptop = scene(world, clock)
    root = project(tmp_path, **{"watcher.swift": RUN_EPOCH + 600})
    a = read(laptop, project=root)
    [c] = step(a, S1)["changes"]
    assert (c["kind"], c["source"], c["file"], c["at"]) == (
        "file changed on this laptop", "on this laptop, by the file's modification time", "watcher.swift",
        "2026-11-28T11:30:00Z")
    assert c["folder"] == str(root.resolve()) and c["run_at"] == "2026-11-28T11:20:00Z"
    assert states(a)[S1] == demostate.RUN_AGAIN and states(a)[S2] == demostate.WORKED
    assert a["project"] == str(root) and "file modification times" in a["other_sources"][1]


def test_a_file_not_changed_since_the_run_or_no_project_folder_leaves_the_step_worked(world, clock, tmp_path):
    laptop = scene(world, clock)
    root = project(tmp_path, **{"watcher.swift": RUN_EPOCH - 600})
    assert states(read(laptop, project=root))[S1] == demostate.WORKED
    # without a project folder a file's time is not read at all
    assert len(read(laptop)["other_sources"]) == 1


def test_a_recorded_file_that_is_missing_on_this_laptop_is_said_and_is_not_an_error(world, clock, tmp_path):
    laptop = scene(world, clock)
    root = project(tmp_path)
    a = read(laptop, project=root)
    assert step(a, S1)["files_missing"] == ["watcher.swift"]
    assert states(a)[S1] == demostate.WORKED


def test_a_file_already_named_as_new_in_the_log_is_not_named_again_by_its_time(world, clock, tmp_path):
    laptop = scene(world, clock)
    touch(laptop, "work-laptop-w1", "search.py")
    root = project(tmp_path, **{"search.py": RUN_EPOCH + 600, "watcher.swift": RUN_EPOCH - 5})
    [c] = step(read(laptop, project=root), S1)["changes"]
    assert c["kind"] == "new file" and c["source"] == "the change log"


def test_a_file_time_for_a_step_with_no_recorded_files_says_nothing(world, clock, tmp_path):
    laptop = scene(world, clock)
    root = project(tmp_path, **{"watcher.swift": RUN_EPOCH + 600})
    assert states(read(laptop, project=root))[S3] == demostate.WORKED


def test_a_run_whose_own_record_is_not_in_the_log_is_to_be_run_again_and_says_why(world, clock, tmp_path):
    laptop = scene(world, clock)
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    a = laptop._call(lambda: demostate.demo_state(laptop._store._conn, empty))
    [c] = step(a, S1)["changes"]
    assert c["kind"] == "no record" and states(a)[S1] == demostate.RUN_AGAIN


# ---- broken by a cut ---------------------------------------------------------------------------

def test_a_dropped_part_breaks_its_step_and_names_who_cut_it_and_when(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((REPORTS,)))
    a = read(laptop)
    s3 = step(a, S3)
    assert s3["state"] == demostate.BROKEN and s3["rank"] == 0
    [r] = s3["reasons"]
    assert r["part"] == {"id": REPORTS, "title": "Reports"} and r["needed"] is None and r["nested"] is False
    assert r["cut_part"] == {"id": REPORTS, "title": "Reports"}
    assert r["version"] == {"id": V2, "signer": JONATHAN, "at": "2026-11-28T12:00:00Z"}
    assert states(a)[S1] == states(a)[S2] == states(a)[S4] == demostate.WORKED
    assert s3["run"]["id"] == "run-laptop-r3"  # the run is still shown


def test_a_part_nested_under_a_dropped_part_is_broken_and_names_the_part_it_was_nested_under(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((CAL,)))
    a = read(laptop)
    assert states(a) == {S1: demostate.BROKEN, S4: demostate.BROKEN, S2: demostate.WORKED, S3: demostate.WORKED}
    [r] = step(a, S4)["reasons"]
    assert r["part"]["id"] == DRAG and r["nested"] is True
    assert r["cut_part"] == {"id": CAL, "title": "Background saver"} and r["version"]["signer"] == JONATHAN


def test_a_step_whose_part_needs_a_dropped_part_is_broken_through_needs_two_links_away(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((AUTH,)))
    a = read(laptop)
    [r] = step(a, S2)["reasons"]  # history need sign-in (live), which needs auth (dropped)
    assert step(a, S2)["state"] == demostate.BROKEN
    assert (r["part"]["id"], r["needed"]["id"], [v["id"] for v in r["via"]]) == (MATCHING, AUTH, [SIGNIN])
    assert r["cut_part"]["id"] == AUTH and r["version"] == {"id": V2, "signer": JONATHAN, "at": "2026-11-28T12:00:00Z"}


def test_one_link_away_through_needs_and_the_broken_steps_come_first(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((SIGNIN,)))
    a = read(laptop)
    assert [s["id"] for s in a["steps"]] == [S2, S1, S3, S4]  # broken first, then the demo's order
    [r] = step(a, S2)["reasons"]
    assert (r["part"]["id"], r["needed"]["id"], r["via"]) == (MATCHING, SIGNIN, [])
    assert [s["number"] for s in a["steps"]] == [2, 1, 3, 4]


def test_a_broken_step_that_was_never_run_is_still_broken(world, clock):
    laptop = scene(world, clock, runs=())
    sign_v2(world, laptop, clock, v2_text((REPORTS,)))
    assert states(read(laptop))[S3] == demostate.BROKEN and states(read(laptop))[S1] == demostate.NEVER_RUN


# ---- a fork of demos, and two copies --------------------------------------------------------------

def test_a_fork_of_demos_reads_the_newest_demo_on_both_copies(world, clock):
    from test_demo_statements import Noor
    noor = Noor(world)
    laptop = scene(world, clock)
    cloud = world.open(world.cloud)
    sync_both(world, laptop, cloud)
    clock.t = "2026-11-28T11:30:00Z"
    assert sign(world, laptop, steps_text(DEMO2, steps=STEPS[:2], replaces=DEMO1)).outcome == "accepted"
    clock.t = "2026-11-28T11:35:00Z"
    assert noor.sign(world, cloud, nsteps("demo-cloud-d2", "demostep-cloud-s2", DEMO1)).outcome == "accepted"
    sync_both(world, laptop, cloud)
    a, b = read(laptop), read(cloud)
    assert a["demo"]["id"] == b["demo"]["id"] == "demo-cloud-d2"
    assert a["steps"] == b["steps"] and [s["id"] for s in a["steps"]] == ["demostep-cloud-s2"]
    assert states(a) == {"demostep-cloud-s2": demostate.NEVER_RUN}


def test_two_copies_that_hold_the_same_records_give_the_same_answer_whatever_order_they_arrived_in(world, clock):
    laptop = world.open(world.laptop)
    cloud = world.open(world.cloud)
    clock.t = "2026-11-28T11:00:00Z"
    assert world.submit(laptop, v1_text()).outcome == "accepted"
    put(laptop, L, action="add_item", kind="Agent", item_id="agent-laptop-a1", fields={"name": "Emma", "tool": "claude-code"})
    put(cloud, C, action="add_item", kind="Agent", item_id="agent-cloud-a1", fields={"name": "Matthew", "tool": "codex"})
    sync_both(world, laptop, cloud)
    # while apart: the cloud's helper takes work under the background saver at 11:05, and Jonathan signs the
    # steps and a run at 11:20 without having read it
    clock.t = "2026-11-28T11:05:00Z"
    cw = take(cloud, 7, CAL, agent="agent-cloud-a1", who=C, copy="cloud")
    touch(cloud, cw, "late.py", who=C)
    clock.t = "2026-11-28T11:10:00Z"
    assert sign(world, laptop, steps_text(steps=STEPS)).outcome == "accepted"
    clock.t = RUN_AT
    for n, st in enumerate((S1, S2, S3, S4), 1):
        assert sign(world, laptop, run_text(f"run-laptop-r{n}", st)).outcome == "accepted"
    clock.t = "2026-11-28T11:40:00Z"
    take(laptop, 2, REPORTS)
    sync_both(world, laptop, cloud)
    a, b = read(laptop), read(cloud)
    assert a["steps"] == b["steps"] and a["deadline"] == b["deadline"]
    assert states(a) == {S1: demostate.RUN_AGAIN, S2: demostate.WORKED, S3: demostate.RUN_AGAIN, S4: demostate.WORKED}
    # the cloud's work was written before the run in time, but the run's record had not read it
    assert [(c["kind"], c["who"], c["at"]) for c in step(a, S1)["changes"]] == [
        ("new file", "agent-cloud-a1", "2026-11-28T11:05:00Z"), ("new work", "agent-cloud-a1", "2026-11-28T11:05:00Z")]


# ---- what a cut would break -----------------------------------------------------------------------

def broken_by(result):
    return {b["id"]: b for b in result["breaks"]}


def test_a_cut_of_a_part_a_step_shows_breaks_that_step_and_nothing_else(world, clock):
    laptop = scene(world, clock)
    r = cut(laptop, REPORTS)
    assert [b["id"] for b in r["breaks"]] == [S3] and r["already_broken"] == [] and r["unaffected"] == 3
    [reason] = r["breaks"][0]["reasons"]
    assert reason["part"]["id"] == REPORTS and reason["needed"] is None and reason["nested"] is False
    assert reason["cut_part"]["id"] == REPORTS and reason["version"] is None  # a draft: nobody has signed it
    assert r["cut"] == [{"id": REPORTS, "title": "Reports"}]


def test_a_cut_reads_the_store_and_changes_nothing(world, clock):
    laptop = scene(world, clock)
    before = laptop.snapshot()
    cut(laptop, CAL)
    assert laptop.snapshot() == before and states(read(laptop))[S1] == demostate.WORKED


def test_a_cut_of_a_part_breaks_a_step_that_shows_a_part_nested_under_it(world, clock):
    laptop = scene(world, clock)
    r = broken_by(cut(laptop, CAL))
    assert sorted(r) == [S1, S4]
    [reason] = r[S4]["reasons"]
    assert reason["part"]["id"] == DRAG and reason["nested"] is True and reason["cut_part"]["id"] == CAL


def test_a_cut_breaks_a_step_through_needs_any_number_of_links_away(world, clock):
    laptop = scene(world, clock)
    r = broken_by(cut(laptop, AUTH))
    # history need sign-in needs auth; the slot inside the background saver needs auth too (steps 1 and 4)
    assert sorted(r) == [S1, S2, S4]
    [reason] = r[S2]["reasons"]
    assert (reason["part"]["id"], reason["needed"]["id"], [v["id"] for v in reason["via"]]) == (
        MATCHING, AUTH, [SIGNIN])
    assert sorted(broken_by(cut(laptop, SIGNIN))) == [S2]


def test_a_step_already_broken_is_said_as_already_broken_and_not_as_broken_by_this_cut(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((SIGNIN,)))
    r = cut(laptop, MATCHING)
    assert [b["id"] for b in r["already_broken"]] == [S2] and r["breaks"] == []
    assert r["unaffected"] == 3


def test_parts_are_named_by_id_or_by_title_and_an_unknown_one_is_refused(world, clock):
    laptop = scene(world, clock)
    assert cut(laptop, "reports")["cut"] == [{"id": REPORTS, "title": "Reports"}]
    assert cut(laptop, "Account sign-in", AUTH)["cut"] == [{"id": SIGNIN, "title": "Account sign-in"},
                                                           {"id": AUTH, "title": "Auth"}]
    with pytest.raises(demostate.DemoStateError, match="not a part of the current version: Nope"):
        cut(laptop, "Nope")


def test_a_part_the_draft_adds_and_a_need_it_adds_are_read_with_the_cut(world, clock):
    laptop = scene(world, clock)
    # reports are cut; a need added from the background saver to the widget (which goes with them) breaks step 1
    r = broken_by(cut(laptop, REPORTS, needs=[(CAL, WIDGET)]))
    assert sorted(r) == [S1, S3]
    [reason] = r[S1]["reasons"]
    assert (reason["part"]["id"], reason["needed"]["id"], reason["nested"]) == (CAL, WIDGET, True)
    # a need to a part the draft adds is fine, and a need to a part that stays is fine
    ok = cut(laptop, REPORTS, adds=["choice-draft-new"], needs=[(CAL, "choice-draft-new"), (CAL, MATCHING)])
    assert sorted(broken_by(ok)) == [S3]


# ---- the command ----------------------------------------------------------------------------------

@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(demostate, "utcnow", lambda: datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc))


def run_cli(capsys, *argv):
    code = cli.main(["demo", *map(str, argv)])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_the_command_prints_the_deadline_each_step_and_what_it_cannot_see(world, clock, today, capsys):
    laptop = scene(world, clock)
    take(laptop, 2, CAL)
    touch(laptop, "work-laptop-w2", "search.py")
    sign_v2(world, laptop, clock, v2_text((REPORTS,)))
    world.close_all()
    code, out, err = run_cli(capsys, world.laptop)
    assert code == 0 and err == ""
    lines = out.splitlines()
    assert lines[0].startswith("Demo for 'Clipboard' (demo-laptop-d1, signed by jonathan at 2026-11-28T11:10:00Z)")
    assert lines[1] == "Deadline 2026-12-05T17:00:00Z: 24 hours left."
    assert lines[2] == "4 steps, 1 broken by a cut, shown first:"
    assert lines[3] == "3. Open the reports  [broken by a cut]"
    assert any("broken: a part of the step, 'Reports': 'Reports' was cut by jonathan at 2026-11-28T12:00:00Z "
               "(version version-laptop-v2)" in ln for ln in lines)
    assert "1. Open the background saver  [run it again]" in lines
    assert any("changed since the run: new work 'task 2' for 'Background saver', taken by Emma" in ln
               and ln.endswith("[the change log]") for ln in lines)
    assert any("search.py touched for the first time by 'task 2' (Emma)" in ln for ln in lines)
    assert "2. See the history  [worked]" in lines
    assert any(f"last run: jonathan at 2026-11-28T11:20:00Z, and {WORKED_NO_PROJECT}" in ln for ln in lines)
    assert "What this cannot see:" in lines
    for line in demostate.CANNOT_SEE:
        assert f"  {line}" in lines
    assert "Cypher" not in out and "would break" not in out


def test_the_command_with_cut_by_title_says_which_steps_it_would_break(world, clock, today, capsys):
    scene(world, clock)
    world.close_all()
    code, out, _ = run_cli(capsys, world.laptop, "--cut", "Background saver", "Reports")
    assert code == 0
    assert "A draft that cuts 'Background saver', 'Reports':" in out
    assert "  would break step 1, Open the background saver" in out
    assert "  would break step 4, Get a copy alert" in out
    assert ("a part of the step, 'Copy alerts': 'Copy alerts' is nested under 'Background saver', "
            "which the cut drops") in out
    assert "  would break step 3, Open the reports" in out and "step 2" not in out.split("A draft that cuts")[1]


def test_the_command_cut_names_a_step_already_broken(world, clock, today, capsys):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((SIGNIN,)))
    world.close_all()
    code, out, _ = run_cli(capsys, world.laptop, "--cut", "History")
    assert code == 0 and "step 2, See the history: already broken, not by this cut" in out
    assert "it would break no step that works now" in out


def test_the_command_show_query_prints_each_graph_read_and_names_the_other_sources(world, clock, today, capsys, tmp_path):
    scene(world, clock)
    world.close_all()
    root = project(tmp_path)
    code, out, _ = run_cli(capsys, world.laptop, "--show-query", "--cut", "Reports", "--project", root)
    assert code == 0
    for name in ("ideas", "idea_versions", "current_demos", "demo_facts", "demo_steps", "runs", "live_step",
                 "nested_step", "needs_out", "live_step_cut", "file_paths"):
        assert f"-- {name} (ran " in out, name
    assert "MATCH (s:DemoStep)-[:STEP_OF]->(:Demo {id: $d})" in out
    assert out.splitlines()[-1].startswith("Other sources, not read from the graph: the change log (changes.jsonl), "
                                           "in causal order")
    assert f"file modification times in {root} (on this laptop, by the file's modification time)." in out
    plain = run_cli(capsys, world.laptop)[1]
    assert "Other sources" not in plain and "MATCH" not in plain


def test_the_command_reports_a_file_time_when_a_project_folder_is_given(world, clock, today, capsys, tmp_path):
    scene(world, clock)
    world.close_all()
    root = project(tmp_path, **{"watcher.swift": RUN_EPOCH + 120})
    _, out, _ = run_cli(capsys, world.laptop, "--project", root)
    assert f"changed since the run: file watcher.swift was changed in {root.resolve()} at 2026-11-28T11:22:00Z, " \
           "after the run at 2026-11-28T11:20:00Z [on this laptop, by the file's modification time]" in out
    _, out, _ = run_cli(capsys, world.laptop, "--project", project(tmp_path, "empty"))
    assert "not on this laptop (not checked): watcher.swift" in out


def test_the_command_says_no_deadline_when_the_demo_has_none(world, clock, today, capsys):
    scene(world, clock, deadline="")
    world.close_all()
    assert run_cli(capsys, world.laptop)[1].splitlines()[1] == "No deadline is set."


def test_the_command_refuses_in_one_plain_line(world, clock, today, capsys):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, v1_text()).outcome == "accepted"
    world.close_all()
    code, out, err = run_cli(capsys, world.laptop)  # an idea with no demo yet
    assert (code, out) == (1, "") and err == f"error: idea {IDEA} has no demo: no demo steps have been confirmed for it\n"


def test_the_command_refuses_a_part_it_does_not_know_an_unknown_idea_and_a_project_that_is_no_folder(world, clock, today, capsys):
    scene(world, clock)
    world.close_all()
    code, out, err = run_cli(capsys, world.laptop, "--cut", "Nope")
    assert (code, out) == (1, "") and err == "error: not a part of the current version: Nope\n"
    code, _, err = run_cli(capsys, world.laptop, "--idea", "idea-laptop-zzz")
    assert code == 1 and err == "error: there is no idea idea-laptop-zzz in this copy\n"
    code, _, err = run_cli(capsys, world.laptop, "--project", world.laptop / "nowhere")
    assert code == 1 and err.startswith("error: the project folder ") and err.count("\n") == 1


def test_the_command_refuses_more_than_one_idea_without_idea_and_reads_each_with_it(world, clock, today, capsys):
    laptop = scene(world, clock)
    other = build_statement(JONATHAN, "laptop", "version-laptop-v9", "idea-laptop-i2", "another app", "r", "", (), (),
                            [("choice-laptop-other", "version-laptop-v9", "Other part")], "Other idea")
    assert world.submit(laptop, other).outcome == "accepted"
    world.close_all()
    code, out, err = run_cli(capsys, world.laptop)
    assert (code, out) == (1, "")
    assert err == f"error: this copy has more than one idea ({IDEA}, idea-laptop-i2): give --idea ID\n"
    code, out, _ = run_cli(capsys, world.laptop, "--idea", IDEA)
    assert code == 0 and "1. Open the background saver  [worked]" in out
    code, _, err = run_cli(capsys, world.laptop, "--idea", "idea-laptop-i2")
    assert code == 1 and err == "error: idea idea-laptop-i2 has no demo: no demo steps have been confirmed for it\n"


def test_the_command_refuses_a_copy_that_is_not_a_team_copy(tmp_path, capsys):
    from gatekeeper import keys
    from gatekeeper.copy import init_copy
    owner, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner.pub")
    shop = init_copy(tmp_path / "shop", "shop", tmp_path / "owner.pub")
    code, out, err = run_cli(capsys, shop)
    assert (code, out) == (1, "") and err.startswith("error: shop is not a team copy: its kinds have no Demo")
    assert err.count("\n") == 1


def test_the_command_works_while_up_runs_on_the_copy(world, clock, today, capsys, ups):
    scene(world, clock)
    world.close_all()
    up = ups(world.laptop, world.shared, L, every="30").ready()
    code, out, err = run_cli(capsys, world.laptop)
    assert code == 0 and "1. Open the background saver  [worked]" in out and up.proc.poll() is None


# ---- a cut names a part of a version; what else it would do ----------------------------------------

def test_a_cut_of_a_nested_part_is_refused_naming_its_parent(world, clock):
    laptop = scene(world, clock)
    with pytest.raises(demostate.DemoStateError) as e:
        cut(laptop, DRAG)
    assert str(e.value) == ("'Copy alerts' is nested under 'Background saver': cut 'Background saver', "
                            "the part a change can drop")
    with pytest.raises(demostate.DemoStateError, match="'Slot' is nested under 'Copy alerts'"):
        cut(laptop, "slot")  # a title is held to the same rule as an id


def test_the_command_refuses_a_nested_part_in_one_plain_line(world, clock, today, capsys):
    scene(world, clock)
    world.close_all()
    code, out, err = run_cli(capsys, world.laptop, "--cut", "Widget")
    assert (code, out) == (1, "") and err == ("error: 'Widget' is nested under 'Reports': cut 'Reports', "
                                              "the part a change can drop\n")


def test_a_cut_lists_separately_the_steps_it_would_only_send_to_run_it_again(world, clock):
    # sign-in help sits under the needed sign-in and needs the widget: cutting the reports drops the
    # widget under history without breaking them
    laptop = scene_with(world, clock, adds=[(HELP, SIGNIN, "Sign-in help")], needs=[(HELP, WIDGET)])
    r = cut(laptop, REPORTS)
    assert [b["id"] for b in r["breaks"]] == [S3] and r["already_broken"] == []
    [again] = r["run_again"]
    assert again["id"] == S2 and again["number"] == 2
    [d] = again["dropped"]
    assert (d["part"]["id"], d["how"], d["cut_part"]["id"], d["nested"], d["version"]) == (
        WIDGET, "needed by a part nested under a needed part", REPORTS, True, None)
    assert r["unaffected"] == 2  # the background saver and the copy alerts steps


def test_the_command_cut_says_which_steps_it_would_send_to_run_it_again(world, clock, today, capsys):
    scene_with(world, clock, adds=[(HELP, SIGNIN, "Sign-in help")], needs=[(HELP, WIDGET)])
    world.close_all()
    _, out, _ = run_cli(capsys, world.laptop, "--cut", "Reports")
    assert "  would send step 2, See the history, to run it again, without breaking it" in out
    assert "    'Widget' is nested under 'Reports', which the cut drops (needed by a part nested under a needed part)" in out


# ---- what the answer says about this laptop's files and about who took work -------------------------

def test_without_a_project_folder_every_answer_says_this_laptops_files_were_not_compared(world, clock, tmp_path):
    laptop = scene(world, clock)
    a = read(laptop)
    assert a["files"] == {"compared": False, "folders": [],
                          "line": "This laptop's files were not compared: no project folder was given."}
    assert step(a, S2)["worked_means"] == WORKED_NO_PROJECT
    b = read(laptop, project=project(tmp_path))
    assert b["files"]["compared"] is True and step(b, S2)["worked_means"] == WORKED_PROJECT


def test_the_command_says_worked_means_nothing_recorded_in_the_graph_changed(world, clock, today, capsys, tmp_path):
    scene(world, clock)
    world.close_all()
    _, out, _ = run_cli(capsys, world.laptop)
    assert f"   last run: jonathan at 2026-11-28T11:20:00Z, and {WORKED_NO_PROJECT}" in out
    assert "nothing under the step has changed since" not in out
    assert "This laptop's files were not compared: no project folder was given." in out.splitlines()
    _, out, _ = run_cli(capsys, world.laptop, "--project", project(tmp_path))
    assert f", and {WORKED_PROJECT}" in out
    assert "were not compared" not in out


def test_work_with_no_agent_recorded_as_taking_it_says_so(world, clock, today, capsys):
    laptop = scene(world, clock)
    put(laptop, L, action="add_item", kind="Work", item_id="work-laptop-w9", fields={"title": "untaken"})
    put(laptop, L, action="add_link", link="SERVES", from_id="work-laptop-w9", to_id=CAL)
    [c] = step(read(laptop), S1)["changes"]
    assert c["who"] is None and c["recorded_through"] == "laptop-helper"
    world.close_all()
    _, out, _ = run_cli(capsys, world.laptop)
    assert ("new work 'untaken' for 'Background saver', no agent recorded as taking it, "
            "record written through laptop-helper, this copy's helper identity") in out
    assert "taken by laptop-helper" not in out


# ---- errors ---------------------------------------------------------------------------------------

def test_an_unreadable_change_log_says_so_and_a_bug_shows_as_a_bug(world, clock, today, capsys, monkeypatch):
    scene(world, clock)
    world.close_all()
    log = world.laptop / "changes.jsonl"
    good = log.read_text()
    log.write_text(good + "this is not a log entry\n")
    code, out, err = run_cli(capsys, world.laptop)
    assert (code, out) == (1, "") and err.startswith("error: cannot read the change log of ") and err.count("\n") == 1
    log.write_text(good)

    def boom(*a, **k):
        raise KeyError("part")
    monkeypatch.setattr(demostate, "demo_and_cut", boom)
    code, out, err = run_cli(capsys, world.laptop)
    assert (code, out) == (1, "")
    assert err == "error: the demo read failed on a bug, not on the copy (KeyError: 'part')\n"

    def locked(*a, **k):
        import relate
        raise relate.OperationalError("locked")
    monkeypatch.setattr(demostate, "demo_and_cut", locked)
    code, _, err = run_cli(capsys, world.laptop)
    assert code == 1 and err == ("error: cannot read the graph of laptop (OperationalError); "
                                 "is something else using it?\n")


# ---- how many reads ---------------------------------------------------------------------------------

class Counting:
    """A connection that records each statement it is asked to run."""

    def __init__(self, conn):
        self.conn, self.asked = conn, []

    def execute(self, statement, params=None):
        self.asked.append((statement, repr(sorted((params or {}).items()))))
        return self.conn.execute(statement, params or {})


def test_the_state_and_the_cut_share_their_setup_reads_and_no_read_runs_twice(world, clock):
    laptop = scene(world, clock)
    sign_v2(world, laptop, clock, v2_text((SIGNIN,)))

    def run(fn):
        def go():
            counting = Counting(laptop._store._conn)
            reader = demostate.Reader(counting)
            out = fn(reader)
            return out, counting.asked, reader
        return laptop._call(go)

    both, asked, reader = run(lambda r: demostate.demo_and_cut(r, laptop.copy.changes_path, cut=[REPORTS],
                                                             now="2026-12-04T17:00:00Z"))
    assert len(asked) == len(set(asked)) == reader.reads  # a read with the same parameters ran once
    times = {q["name"]: q["times"] for q in reader.queries()}
    for name in ("ideas", "idea_versions", "current_demos", "demo_facts", "demo_steps", "runs"):
        assert times[name] == 1, name
    assert both["state"]["reads"] == both["cut"]["reads"] == reader.reads
    _, asked_state, _ = run(lambda r: demostate.demo_state(r, laptop.copy.changes_path, now="2026-12-04T17:00:00Z"))
    _, asked_cut, _ = run(lambda r: demostate.cut_breaks(r, cut=[REPORTS]))
    assert reader.reads < len(asked_state) + len(asked_cut)
    assert reader.reads <= 25  # this four-step copy; the answer once took 60 reads


def test_show_query_says_how_many_reads_ran_in_all(world, clock, today, capsys):
    scene(world, clock)
    world.close_all()
    _, out, _ = run_cli(capsys, world.laptop, "--cut", "Reports", "--show-query")
    n = sum(int(line.split("(ran ")[1].split(" ")[0]) for line in out.splitlines() if line.startswith("-- "))
    assert f"Graph reads run in all: {n}." in out.splitlines()
    assert "-- ideas (ran 1 time)" in out and "-- live_step_cut (ran " in out


# ---- the shared pieces ----------------------------------------------------------------------------

def test_pick_current_is_the_one_rule_for_a_fork():
    rows = [{"id": "demo-a-d2", "at": "2026-11-28T11:30:00Z"}, {"id": "demo-b-d2", "at": "2026-11-28T11:35:00Z"}]
    assert demo.pick_current(rows) == "demo-b-d2"
    assert demo.pick_current([{"id": "demo-a-d2", "at": "T"}, {"id": "demo-b-d2", "at": "T"}]) == "demo-b-d2"
    assert demo.pick_current([{"id": "demo-a-d2", "at": None}, {"id": "demo-b-d2", "at": "T"}]) == "demo-b-d2"
    assert demo.pick_current([]) is None


def test_the_docs_show_the_cannot_see_list_word_for_word():
    text = (Path(__file__).resolve().parent.parent / "docs" / "demo-check.md").read_text()
    for line in demostate.CANNOT_SEE:
        assert f"- {line}\n" in text
    for name in demostate.STATES:
        assert name in text
