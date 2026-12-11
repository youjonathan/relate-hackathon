"""The work list, end to end (switch `work_list`, docs/work-list.md): one laptop, two Claude sign-ins ("school" with 7
helpers, "personal" with 5), a plan of seven parts and a git project with one branch for each. School takes all seven
while personal is near its limit; school then goes near and each part is given back with a state note committed on its
branch (three written by their helpers, four by the program); personal, with room, takes five and carries the notes on;
school, with room again, takes the last two. Real `up`, real gatekeeper records and real git in temporary folders; the
helpers are stand-ins (the records the hooks would write), so there is no `claude`, `codex` or `opencode`, no model and
no network, and no sign-in is read.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import time

import pytest

from gatekeeper import giveback, handout, handoutheard, hooks, signins
from gatekeeper.overnight import takenext
from gatekeeper.pagedata import PageData, ReadOnlyConnection
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, first
from test_giveback import git, plain_git  # noqa: F401  (git without the person's settings)
from test_handout_records import world  # noqa: F401  (the `world` fixture)
from test_hooks import sign
from test_overnight_takenext import NOW, make_plan, order, reading, tonight

PARTS = [(f"choice-laptop-part{n}", "version-laptop-v1", f"Part {n}") for n in range(1, 8)]
SLUGS = ["calendar", "signin", "drag", "matching", "texts", "alerts", "export"]
HELPER_NAME = "emma-claude"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")


def ok(answer):
    assert answer["outcome"]["outcome"] == "accepted", answer


class Night:
    """The laptop's world for the scenario: the plan, the sign-ins, the project and the stand-in helpers."""

    def __init__(self, world, up, tmp_path):
        self.world, self.up, self.tmp = world, up, tmp_path
        self.root = world.laptop
        self.kit = tmp_path / "kit"
        self.kit.mkdir()
        for label, helpers in (("school", 7), ("personal", 5)):
            (self.kit / f"folder-{label}").mkdir()
            signins.add(self.kit, "claude", label, str(self.kit / f"folder-{label}"), helpers)
        self.ids = None
        self.school = signins.signin_id("laptop", "claude", "school")
        self.personal = signins.signin_id("laptop", "claude", "personal")
        self.running: list[str] = []
        self.helper: dict[str, str] = {}      # part id -> its helper's Agent id
        self.branch: dict[str, str] = {}
        self.tree: dict[str, object] = {}
        self.note_words: dict[str, str] = {}
        self.main = tmp_path / "project"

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

    def plan(self):
        return make_plan(self.root)

    def call(self):
        return takenext.next_for(self.root, self.plan(), tonight(running=set(self.running)), list(self.running), NOW, self.kit)

    def room(self, label, reading_, left):
        sid = signins.ensure(self.root, "claude", label)
        signins.record_room(self.root, sid, reading_, left)

    # a stand-in helper: what its hooks would record, and a commit under its part
    def start_helper(self, part, signin):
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
        self.running.append(part)

    def end_helper(self, part):
        ended = hooks.ended_item_id("laptop", self.helper[part])
        ok(self.up.submit({"action": "add_item", "kind": "Ended", "item_id": ended, "fields": {}}))
        ok(self.up.submit({"action": "add_link", "link": "ENDED", "from_id": self.helper[part], "to_id": ended}))
        self.running.remove(part)

    def give_back(self, part, by):
        title = next(t for p, _, t in PARTS if p == part)
        branch = self.branch[part]
        if by == "helper":
            words = f"NOTE-WORDS-{part}: the grid is done; the header and the tests are left, in that order."
            self.note_words[part] = words
            commit = giveback.write_note(self.tree[part], part, words, f"{title}: a note for whoever takes it next", branch)
            agent = self.helper[part]
        else:
            commit = git(self.tree[part], "rev-parse", "HEAD")
            text = giveback.program_note(title, part, "near", branch, commit, "2 passed", HELPER_NAME)
            self.note_words[part] = text
            commit = giveback.write_note(self.tree[part], part, text, f"{title}: the program's note", branch)
            agent = None
        return giveback.record(self.root, part=part, reason="near", note=giveback.note_path(part), branch=branch, commit=commit,
                               tests="2 passed", by=by, agent=agent)


def lines_for(root, agent):
    conn = ReadOnlyConnection(root / "graph")
    try:
        return [(h["part"], handoutheard.line_text(h)) for h in handoutheard.handouts_to(conn, agent, root)]
    finally:
        conn.close()


def test_two_sign_ins_one_laptop_seven_parts_given_back_and_carried_on(world, ups, on, tmp_path, plain_git):
    up = ups(world.laptop, world.shared, L, every="30").ready()
    sign(world, up, first(adds=PARTS))
    night = Night(world, up, tmp_path)
    night.ids = order(world.laptop)
    assert len(night.ids) == 7
    night.make_project()

    # Step 1: personal reads near, school has room 80: school takes all seven, one call each.
    night.room("personal", "near", 0)
    night.room("school", "room", 80)
    for n, part in enumerate(night.ids):
        got = night.call()
        assert got["part"]["id"] == part and got["carries"] is None and got["by"] == "" and got["took"] is True
        assert got["signin"] == {"id": night.school, "tool": "claude", "label": "school",
                                 "folder": str(night.kit / "folder-school"), "helpers": 7,
                                 "stop_new_at": 85, "give_back_at": 95, "starts": 2}
        night.start_helper(part, night.school)
    held = reading(world.laptop, handout.current)
    assert {p: h["signin"] for p, h in held.items()} == {p: night.school for p in night.ids}
    assert night.call() is None   # school's seven helpers are all busy and personal is near

    # Step 2: school reads near; each part is given back with a note on its branch and its helper's session ends.
    time.sleep(1.1)   # `at` has one-second steps
    night.room("school", "near", 0)
    gids = {}
    for n, part in enumerate(night.ids):
        gids[part] = night.give_back(part, "helper" if n < 3 else "program")
    for part in list(night.running):
        night.end_helper(part)
    assert [giveback.note_on_branch(night.main, night.branch[p], p) for p in night.ids] == [True] * 7
    plan_now = night.plan()
    assert all(p["taken_by"] is None for p in plan_now["parts"])
    held = reading(world.laptop, handout.current)
    assert held == {}   # every Handout was returned
    assert takenext.open_parts(plan_now, tonight(), held) == night.ids
    every = reading(world.laptop, giveback.every)
    assert len(every) == 7 and {g["part"] for g in every} == set(night.ids) and all(g["reason"] == "near" for g in every)
    assert [g["by"] for g in sorted(every, key=lambda g: night.ids.index(g["part"]))] == ["helper"] * 3 + ["program"] * 4
    assert set(reading(world.laptop, giveback.open_givebacks)) == set(night.ids)
    assert takenext.anything_left(world.laptop, plan_now, tonight(), [], NOW, night.kit) is True
    assert night.call() is None   # both sign-ins are near

    # Step 3: personal reads room 90: it takes five parts, carrying each one's give-back; the sixth call gives nothing.
    time.sleep(1.1)
    night.room("personal", "room", 90)
    for part in night.ids[:5]:
        got = night.call()
        assert got["part"]["id"] == part and got["signin"]["id"] == night.personal and got["carries"] == gids[part]
        assert got["signin"]["helpers"] == 5 and got["handout"].startswith("handout-laptop-")
        night.running.append(part)   # the runner starts it
    assert night.call() is None   # personal holds 5 of 5, school is near
    held = reading(world.laptop, handout.current)
    assert {p: h["signin"] for p, h in held.items()} == {p: night.personal for p in night.ids[:5]}

    # Step 4: school reads room 70: the last two come back to it, files first.
    time.sleep(1.1)
    night.room("school", "room", 70)
    for part in night.ids[5:]:
        got = night.call()
        assert got["part"]["id"] == part and got["signin"]["id"] == night.school and got["carries"] == gids[part]
        assert "already changed its files" in got["why"]
        night.running.append(part)
    assert night.call() is None
    assert takenext.anything_left(world.laptop, night.plan(), tonight(running=set(night.running)), list(night.running), NOW, night.kit) is False   # nothing is open and nothing waits

    # the record: seven carry-on Handouts, five to personal and two to school, every give-back carried
    rows = reading(world.laptop, lambda d: d._read(lambda: d._rows(
        "MATCH (h:Handout)-[:CARRIES]->(g:GiveBack), (h)-[:TO_SIGNIN]->(s:SignIn), (h)-[:HANDS]->(c:Choice) "
        "RETURN h.id AS h, g.id AS g, s.id AS s, c.id AS c, h.brief AS brief, h.why AS why ORDER BY c.id")))
    assert len(rows) == 7
    assert [r["s"] for r in rows] == [night.personal] * 5 + [night.school] * 2
    assert {r["c"]: r["g"] for r in rows} == gids
    assert all(g["carried_by"] for g in reading(world.laptop, giveback.every))
    assert reading(world.laptop, giveback.open_givebacks) == {}
    assert {p: h["signin"] for p, h in reading(world.laptop, handout.current).items()} == (
        {p: night.personal for p in night.ids[:5]} | {p: night.school for p in night.ids[5:]})

    # a stand-in helper on personal hears the one fixed line for the first part, naming emma-claude, the note and the branch
    personal_helper = hooks.agent_item_id("laptop", "personal-session-1")
    ok(up.submit({"action": "add_item", "kind": "Agent", "item_id": personal_helper, "fields": {"name": "emma-claude-2", "tool": "claude-code"}}))
    signins.runs_under(world.laptop, personal_helper, night.personal)
    heard = dict(lines_for(world.laptop, personal_helper))
    assert set(heard) == set(night.ids[:5])   # only the five that went to personal
    part = night.ids[0]
    [version] = {h["version"] for h in _heard(world.laptop, personal_helper) if h["part"] == part}
    want = giveback.carry_line("The program", f"“Part 1” (version {version})", HELPER_NAME, giveback.note_path(part), night.branch[part])
    assert heard[part] == want
    assert want == (f"The program handed you “Part 1” (version version-laptop-v1); emma-claude started it; "
                    f"its note is {giveback.note_path(part)} on {night.branch[part]}.")
    # the note is a committed file on that branch, and school's helpers (under school) hear only the two that went to school
    assert giveback.note_on_branch(night.main, night.branch[part], part)
    assert night.note_words[part].split(":")[0] in git(night.tree[part], "show", f"{night.branch[part]}:{giveback.note_path(part)}")
    school_helper = night.helper[night.ids[0]]
    assert sorted(p for p, _ in lines_for(world.laptop, school_helper)) == night.ids[5:]   # the two that went to school
    # the note's words reach nobody but through the file: not in a brief, a reason or any heard line
    spoken = [r["brief"] or "" for r in rows] + [r["why"] or "" for r in rows] + list(heard.values())
    spoken += [line for _, line in lines_for(world.laptop, school_helper)]
    for part, words in night.note_words.items():
        assert words not in "\n".join(spoken) and "NOTE-WORDS" not in "\n".join(spoken) and "the grid is done" not in "\n".join(spoken)


def _heard(root, agent):
    conn = ReadOnlyConnection(root / "graph")
    try:
        return handoutheard.handouts_to(conn, agent, root)
    finally:
        conn.close()
