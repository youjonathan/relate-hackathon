"""The lines per sign-in, end to end (switches `signin_lines`, `work_list` and `room`, docs/work-list.md "Lines per sign-in"):
the night of the 9th again. One laptop, two Codex sign-ins ("school" with 7 helpers, "personal" with 5; lines at the defaults
85 and 95, `starts` 2) and a plan of seven parts with a git project and one branch for each.
1. Both have room: at one moment a sign-in is handed two parts and no third; eleven minutes later, more.
2. School climbs past 85 percent used: `up`'s room look writes it `near` and school is handed nothing new while personal still takes.
3. School climbs past 95 percent: the runner's give-back line (`Night.keep_signin_lines`) notes it, waits the grace and stops
   school's helpers with reason `near`; their parts are given back with notes; personal carries them on up to its helpers.
4. School's window resets and its reading drops: the two parts no one took go back to it by files first, each Handout's why the
   return line (`takenext.BACK_AFTER_RESET`).
Real `up` (the `AlwaysOn` in this process, with its real socket, as `tests/test_work_list_room.py` does: its room look is
driven by hand), real gatekeeper records and real git in temporary folders. The helpers are stand-ins (the records the hooks
would write); each sign-in's folder holds stand-in Codex rollout files that the test writes: no `claude`, `codex` or `opencode`,
no model, no network. The Handouts are stamped with the real time, so the run's clock is the real one, moved forward.
The runner is the real `Night.keep_signin_lines` on a light stand-in for the rest of the Night.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import time
import types
from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import client, giveback, handout, hooks, room, signins, sorting
from gatekeeper.always_on import AlwaysOn
from gatekeeper import gatekeeper as gatekeeper_mod
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.overnight import runner as runner_mod
from gatekeeper.overnight import takenext
from gatekeeper.pagedata import ReadOnlyConnection
from test_changes import L, first
from test_giveback import git, plain_git  # noqa: F401  (git without the person's settings)
from test_handout_records import world  # noqa: F401  (the `world` fixture)
from test_hooks import sign
from test_overnight_takenext import make_plan, order, reading, tonight
from test_room_read import codex_event, codex_file

PARTS = [(f"choice-laptop-part{n}", "version-laptop-v1", f"Part {n}") for n in range(1, 8)]
SLUGS = ["calendar", "signin", "drag", "matching", "texts", "alerts", "export"]
HELPER_NAME = "emma-claude"
LATER = timedelta(minutes=signins.STAGGER_MINUTES + 1)   # eleven minutes on: every Handout so far is out of the window
SKEW = {"by": timedelta(0)}   # how far the night's clock has moved on: the gatekeeper's stamps and the runner's `now` move together


@pytest.fixture
def lines(monkeypatch, tmp_path):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "signin_lines,work_list,room")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))   # never the real ~/.claude or ~/.codex
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "home" / ".claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "home" / ".codex"))
    monkeypatch.setitem(SKEW, "by", timedelta(0))
    monkeypatch.setattr(gatekeeper_mod, "_now", lambda: (datetime.now(timezone.utc) + SKEW["by"]).strftime("%Y-%m-%dT%H:%M:%SZ"))
    monkeypatch.setattr(room, "EVERY_SECONDS", 3600)   # the room thread makes no look of its own
    monkeypatch.setattr(runner_mod, "SIGNIN_READ_EVERY", 0)   # the runner reads the rollouts afresh each round


def ok(answer):
    assert answer["outcome"]["outcome"] == "accepted", answer


def clock():
    """A moment just after the Handouts made so far (the gatekeeper stamps them with the real time)."""
    return datetime.now(timezone.utc) + SKEW["by"] + timedelta(seconds=2)


def move_on(minutes):
    """The night's clock moves on by `minutes` (the stamps of every later record move with it); the new moment."""
    SKEW["by"] += timedelta(minutes=minutes)
    return clock()


class Up:
    """The laptop's `up` in this process: its real socket, its room look driven by hand."""

    def __init__(self, world):
        self.world = world
        self.gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
        self.on = AlwaysOn(self.gk, world.shared, L, 3600)
        self.on.start()

    def call(self, request, timeout=10):
        return client.call(self.world.laptop, request, timeout=timeout)

    def submit(self, request):
        return self.call({"op": "submit", "request": request})

    def look(self):
        self.on.room_tick()

    def stop(self):
        self.on.stop()


class Night:
    """The laptop's world for the scenario: the plan, the sign-ins, the stand-in rollouts, the project and the stand-in helpers."""

    def __init__(self, world, up, tmp_path):
        self.world, self.up, self.tmp = world, up, tmp_path
        self.root = world.laptop
        self.kit = world.laptop.parent   # `up` reads the laptop's signins.json from here
        self.folder = {}
        for label, helpers in (("school", 7), ("personal", 5)):
            self.folder[label] = tmp_path / f"codex-{label}"
            self.folder[label].mkdir()
            signins.add(self.kit, "codex", label, str(self.folder[label]), helpers)
        self.school = signins.signin_id("laptop", "codex", "school")
        self.personal = signins.signin_id("laptop", "codex", "personal")
        self.ids = None
        self.running: list[str] = []
        self.under: dict[str, str] = {}      # part id -> the sign-in it was handed to
        self.helper: dict[str, str] = {}     # part id -> its helper's Agent id (the stand-in helpers of fresh starts)
        self.branch, self.tree = {}, {}
        self.main = tmp_path / "project"

    # the sign-in's folder: one stand-in rollout file with the newest limits event
    def use(self, label, percent):
        codex_file(self.folder[label], "a", [codex_event(datetime.now(timezone.utc), (percent, datetime.now(timezone.utc) + timedelta(hours=3)))],
                   day=datetime.now(timezone.utc).strftime("%Y/%m/%d"))

    def look(self):
        time.sleep(1.1)   # `at` has one-second steps
        self.up.look()

    def rooms(self):
        return {r["label"]: (r["reading"], r["left"]) for r in reading(self.root, signins.rows)}

    # the project: one branch and worktree for each part
    def make_project(self):
        self.main.mkdir()
        git(self.main, "init", "-q", "-b", "main")
        git(self.main, "config", "user.name", "Emma")
        git(self.main, "config", "user.email", "emma@example.com")
        (self.main / "app.py").write_text("print('hi')\n")
        git(self.main, "add", "app.py")
        git(self.main, "commit", "-q", "-m", "seed")
        for n, part in enumerate(self.ids):
            branch = f"overnight/r1/{n + 1:02d}-{SLUGS[n]}"
            tree = self.tmp / f"tree-{n + 1}"
            git(self.main, "worktree", "add", "-q", "-b", branch, str(tree))
            self.branch[part], self.tree[part] = branch, tree

    def call(self, now):
        return takenext.next_for(self.root, make_plan(self.root), tonight(running=set(self.running)), list(self.running), now, self.kit)

    def start_helper(self, part, signin):
        """A stand-in helper under `signin`: what its hooks would record, and a commit under its part."""
        n = self.ids.index(part) + 1
        agent = hooks.agent_item_id("laptop", f"session-{n}-{signin[-4:]}")
        self.helper[part] = agent
        ok(self.up.submit({"action": "add_item", "kind": "Agent", "item_id": agent, "fields": {"name": HELPER_NAME, "tool": "claude-code"}}))
        signins.runs_under(self.root, agent, signin)
        sid = hooks.session_item_id("laptop", agent)
        ok(self.up.submit({"action": "add_item", "kind": "Session", "item_id": sid,
                           "fields": {"session": f"session-{n}", "reach": f"uds:/tmp/standin-{n}", "folder": str(self.tree[part])}}))
        ok(self.up.submit({"action": "add_link", "link": "REGISTERED", "from_id": agent, "to_id": sid}))
        work = f"work-laptop-{n:016x}"
        ok(self.up.submit({"action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": f"build part {n}"}}))
        ok(self.up.submit({"action": "add_link", "link": "SERVES", "from_id": work, "to_id": part}))
        ok(self.up.submit({"action": "add_link", "link": "TOOK", "from_id": agent, "to_id": work}))
        path = f"part{n}.py"
        ok(self.up.submit({"action": "add_if_absent", "kind": "File", "fields": {"path": path}}))
        fid = reading(self.root, lambda d: d._read(lambda: d._rows("MATCH (f:File {path: '%s'}) RETURN f.id AS id" % path)))[0]["id"]
        ok(self.up.submit({"action": "add_link", "link": "CHANGED", "from_id": work, "to_id": fid}))
        (self.tree[part] / path).write_text(f"x = {n}\n")
        git(self.tree[part], "add", path)
        git(self.tree[part], "commit", "-q", "-m", f"part {n}: first cut")

    def take(self, now, fresh):
        """One call of the runner's choice at `now`; the part it hands is started (`fresh`: a stand-in helper under the
        sign-in, else only counted running, as the runner does for a carried-on part). None when nothing was handed."""
        got = self.call(now)
        if got is None:
            return None
        part, signin = got["part"]["id"], got["signin"]["id"]
        self.under[part] = signin
        if fresh:
            self.start_helper(part, signin)
        self.running.append(part)
        return got

    def take_all(self, now, fresh, most=10):
        out = []
        while len(out) < most:
            got = self.take(now, fresh)
            if got is None:
                return out
            out.append(got)
        raise AssertionError("handed out without end")

    def end_helper(self, part):
        ended = hooks.ended_item_id("laptop", self.helper[part])
        ok(self.up.submit({"action": "add_item", "kind": "Ended", "item_id": ended, "fields": {}}))
        ok(self.up.submit({"action": "add_link", "link": "ENDED", "from_id": self.helper[part], "to_id": ended}))
        self.running.remove(part)

    def give_back(self, part, by):
        title = next(t for p, _, t in PARTS if p == part)
        branch = self.branch[part]
        if by == "helper":
            commit = giveback.write_note(self.tree[part], part, f"NOTE-WORDS-{part}: the grid is done; the rest is left.",
                                         f"{title}: a note for whoever takes it next", branch)
        else:
            text = giveback.program_note(title, part, "near", branch, git(self.tree[part], "rev-parse", "HEAD"), "2 passed", HELPER_NAME)
            commit = giveback.write_note(self.tree[part], part, text, f"{title}: the program's note", branch)
        # the runner's program give-back has no helper (`by="program"`, `agent=None`); a helper's own names its Agent
        return giveback.record(self.root, part=part, reason="near", note=giveback.note_path(part), branch=branch, commit=commit,
                               tests="2 passed", by=by, agent=self.helper[part] if by == "helper" else None)


def run_of(night, up, now):
    """The runner's `Night` as far as `keep_signin_lines` uses it: the real method on a light stand-in for the rest."""
    stood = types.SimpleNamespace(takes_next=True, kit=types.SimpleNamespace(copy=night.root, home=night.kit, project=None),
                                  data={"notes": []}, signin_read={}, signin_unread=set(), stopped=[])
    stood.save = lambda: None
    stood.say = lambda line: None
    stood.note = lambda line: stood.data["notes"].append(line) if line not in stood.data["notes"] else None
    stood.signin_reading = lambda entry, at, only_claude: runner_mod.Night.signin_reading(stood, entry, at, only_claude)

    def stop(record, reason):
        stood.stopped.append((record["n"], reason))
        record["ended_at"] = "2026-12-10T20:00:00Z"
    stood.stop_and_end = stop
    return stood


def test_the_night_of_the_9th_with_lines_per_sign_in(world, lines, tmp_path, plain_git):
    up = Up(world)
    try:
        sign(world, up, first(adds=PARTS))
        night = Night(world, up, tmp_path)
        night.ids = order(world.laptop)
        assert len(night.ids) == 7
        night.make_project()

        # Step 1: both sign-ins have room (20 percent used). At one moment each is handed two parts and no third; eleven minutes on, more.
        night.use("school", 20)
        night.use("personal", 20)
        night.look()
        assert night.rooms() == {"school": ("room", 80), "personal": ("room", 80)}
        now = clock()
        handed = night.take_all(now, True)
        by = {s: [g["part"]["id"] for g in handed if g["signin"]["id"] == s] for s in (night.school, night.personal)}
        assert len(handed) == 4 and {s: len(p) for s, p in by.items()} == {night.school: 2, night.personal: 2}, by
        assert night.call(now) is None   # the two sign-ins have each been handed `starts` parts in ten minutes
        assert night.call(now + timedelta(minutes=signins.STAGGER_MINUTES - 2)) is None
        later = move_on(signins.STAGGER_MINUTES + 1)
        fifth = night.take(later, True)
        assert fifth is not None and fifth["part"]["id"] not in {p for ps in by.values() for p in ps}   # eleven minutes on, a fifth part

        # Step 2: school climbs to 90 percent used: `up` writes it near; school is handed nothing new, personal still takes a part.
        night.use("school", 90)
        night.look()
        assert night.rooms()["school"][0] == "near" and night.rooms()["personal"] == ("room", 80)
        sixth = night.take(later, True)
        assert sixth is not None and sixth["part"]["id"] not in {p for ps in by.values() for p in ps} and sixth["signin"]["id"] == night.personal
        held = {p: s for p, s in night.under.items()}
        assert sum(1 for s in held.values() if s == night.school) == 2 + (fifth["signin"]["id"] == night.school)
        school_parts = [p for p in night.ids if night.under.get(p) == night.school]
        personal_parts = [p for p in night.ids if night.under.get(p) == night.personal]
        assert len(school_parts) + len(personal_parts) == 6 and len(night.under) == 6   # one part is still open
        open_one = [p for p in night.ids if p not in night.under]
        assert len(open_one) == 1

        # Step 3: school climbs to 97 percent used. The runner's give-back line: a note, the grace, then school's helpers (and no
        # one else's) are stopped with reason near; each part is given back with a note on its branch; personal carries them on.
        night.use("school", 97)
        night.look()
        assert night.rooms()["school"][0] == "near"
        records = [{"n": night.ids.index(p) + 1, "pid": 4000 + night.ids.index(p), "program": "codex",
                    "signin": {"id": night.under[p], "label": "school" if night.under[p] == night.school else "personal"}}
                   for p in night.ids if p in night.under]
        at3 = move_on(signins.STAGGER_MINUTES + 1)   # the give-back happens a window later still
        stood = run_of(night, up, None)
        at = datetime.now(timezone.utc)
        assert runner_mod.Night.keep_signin_lines(stood, records, at) is False
        assert stood.data["notes"] == [f"school is past its give-back line: its helpers have {runner_mod.GIVE_BACK_GRACE_MINUTES} minutes to finish their step and give their parts back."]
        assert stood.stopped == []
        grace = timedelta(minutes=runner_mod.GIVE_BACK_GRACE_MINUTES)
        assert runner_mod.Night.keep_signin_lines(stood, records, at + grace - timedelta(minutes=1)) is False and stood.stopped == []
        assert runner_mod.Night.keep_signin_lines(stood, records, at + grace) is True
        assert sorted(stood.stopped) == sorted((night.ids.index(p) + 1, "near") for p in school_parts)   # none of personal's
        gids = {}
        for k, part in enumerate(school_parts):
            gids[part] = night.give_back(part, "helper" if k == 0 else "program")
        for part in school_parts:
            night.end_helper(part)
        assert [giveback.note_on_branch(night.main, night.branch[p], p) for p in school_parts] == [True] * len(school_parts)
        assert all(g["reason"] == "near" for g in reading(world.laptop, giveback.every))
        assert set(reading(world.laptop, giveback.open_givebacks)) == set(school_parts)
        assert all(p["taken_by"] is None for p in make_plan(world.laptop)["parts"] if p["id"] in school_parts)
        # personal, with room, carries them on up to its 5 helpers (its first cut of a part holds a place too); school, near, takes none
        # a real night cannot hand one sign-in more than `starts` parts in a window: the carry-on is staggered too
        carried = night.take_all(at3, False)
        assert {g["signin"]["id"] for g in carried} == {night.personal} and 0 < len(carried) <= signins.STARTS
        assert night.call(at3) is None
        carried += night.take_all(move_on(signins.STAGGER_MINUTES + 1), False)
        assert {g["signin"]["id"] for g in carried} == {night.personal}
        assert len(personal_parts) + len(carried) == 5
        assert all(g["carries"] == gids[g["part"]["id"]] for g in carried)
        assert night.call(clock()) is None   # personal holds 5 of 5; school is near
        left_over = [p for p in school_parts if p not in {g["part"]["id"] for g in carried}] + open_one
        assert len(left_over) == 2, left_over
        assert set(reading(world.laptop, handout.current)) == set(night.ids) - set(left_over)

        # Step 4: school's window resets (3 percent used): its reading drops to room and the two parts no one took go back to it,
        # files first, each Handout's why the return line.
        night.use("school", 3)
        night.look()
        assert night.rooms()["school"][0] == "room"
        reset_at = move_on(signins.STAGGER_MINUTES + 1)
        back = night.take_all(reset_at, False)
        assert {g["part"]["id"] for g in back} == set(left_over) and {g["signin"]["id"] for g in back} == {night.school}
        for g in back:
            title = g["part"]["title"]
            if g["part"]["id"] in gids:
                assert g["carries"] == gids[g["part"]["id"]]
                assert g["why"] == takenext.BACK_AFTER_RESET.format(label="school", part=title)
            else:
                assert "has room again after its reset" not in g["why"]   # never started: no give-back, no return line
        assert any(g["why"].startswith("school has room again after its reset") for g in back)
        assert night.call(reset_at) is None
        # the record: every Handout's why in the plan; the return line only on the parts school itself gave back
        conn = ReadOnlyConnection(world.laptop / "graph")
        try:
            rows = sorting.run(conn, "MATCH (h:Handout)-[:TO_SIGNIN]->(s:SignIn), (h)-[:HANDS]->(c:Choice) "
                                     "RETURN h.id AS h, s.id AS s, c.id AS c, h.why AS why", {})
        finally:
            conn.close()
        stamps = reading(world.laptop, lambda d: d._read(lambda: d._rows(
            "MATCH (h:Handout)-[:TO_SIGNIN]->(s:SignIn) RETURN s.id AS s, h.at AS at ORDER BY h.at")))
        for sid in (night.school, night.personal):   # the stagger held through the whole night, the carry-on and the return too
            times = sorted(datetime.strptime(r["at"], "%Y-%m-%dT%H:%M:%SZ") for r in stamps if r["s"] == sid)
            assert all(times[i + signins.STARTS] - times[i] >= timedelta(minutes=signins.STAGGER_MINUTES)
                       for i in range(len(times) - signins.STARTS)), (sid, times)
        returned = {r["c"] for r in rows if "has room again after its reset" in (r["why"] or "")}
        assert returned == {p for p in left_over if p in gids}
        assert all(r["s"] == night.school for r in rows if r["c"] in returned)
    finally:
        up.stop()
