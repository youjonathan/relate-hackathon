"""Two laptops, each running its own All-Nighter in takes-next mode (switch `runner_next` on, `room` off, no `--parts`, two
helpers each) over one shared folder: two real copies with their own `up`, each with its own project and kit, the stand-in
`claude` (held until the test lets it go, so the order of the night is the test's), a quick test command. No model, no Keychain
read (the guard in conftest covers this module). Both runs are the real runner in its own process; the copies carry their
records to each other through the shared folder every second.

The plan has five parts in the plan's own order (O0 to O4: the ids sort), and the night goes like this:
  - the cloud laptop's run starts first (the laptop is already taking work): the cloud ranks first among laptops whose room is
    unknown, so it is handed O0, the plan's first open part, and then O2, because O1 is the part the laptop's helpers already
    changed the files of (files first);
  - the laptop's run starts next and is handed O1 by files first; a person then hands it O3 while both run;
  - O4 needs O3: it waits, then goes to the laptop whose run merged O3.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""
import json
import sys
import threading
import time
from datetime import datetime, timezone

import pytest

from gatekeeper import changes, handout, handoutheard, taking
from gatekeeper.overnight import plan, procs
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import C, L, JONATHAN as SIGNER  # the signing key every shared fixture holds (test_changes, test_hooks): a stand-in person key, not a name in this file
from test_handout_records import items_of, world  # noqa: F401  (the `world` fixture: slips that allow handouts and taking work)
from test_hooks import cli, sign
from test_overnight_run import NO_SUCH_SERVICE, WRAPPER, Kitchen, never_the_real_keychain  # noqa: F401  (the guard is autouse)
from test_overnight_takenext import A_AGENT, ADDS, FAR, seed_work
from test_overnight_takes_next import argv, next_on, taking_rows  # noqa: F401  (the `next_on` fixture)
from test_shared_hooks import commit_all, repo_with_commit

VERSION, IDEA = "version-laptop-v1", "idea-laptop-i1"
PERSON = "Emma"
BRIEF_WHY = "Emma asked for it"
# the wrapper's hold is a sleep; here a helper waits until a file exists (the test lets it go), or this many seconds
GATED = WRAPPER.replace('time.sleep(float(os.environ.get("STANDIN_HOLD", "0")))',
                        'end = time.time() + float(os.environ.get("STANDIN_HOLD", "0"))\n'
                        'while not os.path.exists(os.environ.get("STANDIN_GO", "/nonexistent")) and time.time() < end:\n'
                        '    time.sleep(0.2)')
assert GATED != WRAPPER


class Stand(Kitchen):
    """One laptop's kitchen: its copy with `up`, its own project with the shared hooks, its own home and stand-in command."""

    def __init__(self, world, up, root, name):
        self.world, self.up, self.root, self.name = world, up, root, name
        self.repo = repo_with_commit(world.tmp, f"proj-{name}")
        done = cli("install", str(self.repo), "--copy", str(root), "--person", SIGNER, "--mode", "tell", "--shared", "--codex",
                   cwd=self.repo)
        assert done.returncode == 0, done.stderr
        commit_all(self.repo)
        self.home = world.tmp / f"home-{name}"
        wrap = world.tmp / f"standin_claude_wrap_{name}.py"
        wrap.write_text(GATED)
        self.claude_cmd = f"{sys.executable} {wrap}"
        self.test_cmd = f'{sys.executable} -c "import sys; sys.exit(0)"'
        self.go = world.tmp / f"go-{name}"
        self.env = {**ENV, "RELATE_OVERNIGHT_TICK": "0.5", "RELATE_NO_BROWSER": "1", "STANDIN_PAUSE": "0",
                    "RELATE_REAL_SESSION_TOKEN_SERVICE": NO_SUCH_SERVICE, "STANDIN_GO": str(self.go), "STANDIN_HOLD": "240"}

    def started(self):
        """The helper records that have a process (or ended already)."""
        return [r for r in self.records() if r.get("pid")] if self.runs() else []


def reading(root, fn):
    data = PageData(root)
    try:
        return fn(data)
    finally:
        data.close()


def newest_taking(root):
    return reading(root, taking.newest)


def sync_wait(a, b, what="the copies to carry each other's records"):
    """Both copies hold the same Handouts and Takings (their `up`s swap records every second)."""
    def same():
        return ([(r["id"], r["part"], r["laptop"], r["by"]) for r in items_of(a)]
                == [(r["id"], r["part"], r["laptop"], r["by"]) for r in items_of(b)]
                and taking_rows(a) == taking_rows(b)
                and newest_taking(a) == newest_taking(b))   # a Taking's TAKES link can come one swap after it, and `newest` reads through it
    wait_for(same, what, 60)


@pytest.fixture
def two(next_on, world, ups):
    """The cloud and the laptop: version 1 of the idea (five parts, O4 needs O3) on both, the laptop's helper's Work on O1's
    file, both `up`s swapping every second, and the laptop already taking work."""
    up_l = ups(world.laptop, world.shared, L, every="1").ready()
    text = changes.build_statement(SIGNER, "laptop", VERSION, IDEA, "volunteers use a clipboard app", "the first plan", "", (), (),
                                   ADDS, "Clipboard", needs=[("choice-laptop-texts", "choice-laptop-signin")])
    sign(world, up_l, text)
    up_c = ups(world.cloud, world.shared, C, every="1").ready()
    assert up_c.submit({"action": "add_item", "kind": "Agent", "item_id": "agent-cloud-1",
                        "fields": {"name": "cloud helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    for agent in (A_AGENT,):
        assert up_l.submit({"action": "add_item", "kind": "Agent", "item_id": agent,
                            "fields": {"name": "laptop helper", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    # the plan in order, and the part whose files the laptop's helper changed
    def cloud_parts():  # the cloud copy has no idea until a swap brings it the laptop's signed version: not yet, not an error
        try:
            return len(plan.read_plan(world.cloud)["parts"])
        except plan.OvernightError as error:
            if str(error) != "this copy has no idea yet":  # any other plan error is a real failure, not "not yet"
                raise
            return 0
    wait_for(lambda: cloud_parts() == 5, "the plan on the cloud copy", 60)
    order = [p["id"] for p in plan.read_plan(world.cloud)["parts"]]
    seed_work(up_l, A_AGENT, "work-laptop-0000000000000001", order[1], "shared.py")
    fid = reading(world.laptop, lambda d: d._read(lambda: d._rows("MATCH (f:File {path: 'shared.py'}) RETURN f.id AS id")))[0]["id"]
    assert up_l.submit({"action": "add_link", "link": "CHANGED", "from_id": "work-laptop-0000000000000001",
                        "to_id": fid})["outcome"]["outcome"] == "accepted"
    taking.record(world.laptop, FAR, 1, 1)   # the laptop is taking work before the cloud's run starts
    stands = {}
    for name, root in (("cloud", world.cloud), ("laptop", world.laptop)):
        stands[name] = Stand(world, up_c if name == "cloud" else up_l, root, name)
    # the cloud copy knows the laptop's Taking and its Work before its run reads them
    wait_for(lambda: [r for r in newest_taking(world.cloud) if r["copy"] == "laptop"], "the laptop's Taking on the cloud copy", 60)
    wait_for(lambda: reading(world.cloud, lambda d: d._read(lambda: d._rows(
        "MATCH (:Agent {id: $a})-[:TOOK]->(:Work)-[:CHANGED]->(:File) RETURN 1 AS x".replace("$a", repr(A_AGENT))))),
        "the laptop's Work on the cloud copy", 60)
    yield stands["cloud"], stands["laptop"], order
    for s in stands.values():
        s.reap()
        for kind, pid in s.pids():
            assert not (procs.any_left(pid) if kind == "helper" else procs.alive(pid)), (kind, pid)


def utc(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def test_two_laptops_each_take_the_plans_next_parts_and_no_part_is_held_twice(world, two):
    cloud, laptop, order = two
    o0, o1, o2, o3, o4 = order
    titles = {p["id"]: p["title"] for p in plan.read_plan(world.laptop)["parts"]}
    done = {}

    def run(stand):
        done[stand.name] = stand.cli(*argv(stand, "--foreground", minutes=6, helpers=2), timeout=330)

    c_thread = threading.Thread(target=run, args=(cloud,))
    l_thread = threading.Thread(target=run, args=(laptop,))
    try:
        # -- the cloud's run starts first: O0 by the rule's rank, then O2 (O1 is the laptop's by files)
        c_thread.start()
        wait_for(lambda: len(cloud.started()) == 2, "the cloud's two helpers", 150)
        sync_wait(world.laptop, world.cloud)
        assert [r["part"]["id"] for r in cloud.started()] == [o0, o2]
        # -- a person hands the laptop O3, which no run has started, while the cloud's two helpers run (the cloud says it has no free
        # slot, so the laptop would otherwise take O3 itself the moment its run starts)
        held = reading(world.laptop, handout.current)
        assert o3 not in held and o4 not in held
        person_id = handout.record(world.laptop, o3, "laptop", BRIEF_WHY, by=PERSON)
        sync_wait(world.laptop, world.cloud)
        # -- the laptop's run starts: the person's O3 first, then O1 by files
        l_thread.start()
        wait_for(lambda: len(laptop.started()) == 2, "the laptop's two helpers", 150)
        sync_wait(world.laptop, world.cloud)
        # while both O1 and O3 run on the laptop and the cloud's two helpers run, O4 (which needs O3) is handed to nobody
        for root in (world.laptop, world.cloud):
            assert o4 not in reading(root, handout.current)
        assert [r["part"]["id"] for r in laptop.started()] == [o3, o1]
        assert not any(r.get("merge") for r in laptop.records())
        # -- the laptop's helpers go: O3 merges, then O4 goes to the laptop that merged it
        laptop.go.write_text("go")
        wait_for(lambda: len([r for r in laptop.records() if r.get("merge")]) == 3, "the laptop's three parts merged", 200)
        assert [r["part"]["id"] for r in cloud.started()] == [o0, o2]   # the cloud took nothing meanwhile (its helpers hold both slots)
        # nothing more can come to the laptop: the cloud's two parts are acted on (its helpers claimed them), so they
        # never come back, and no part is open or handed here, so the laptop's run ends with no-parts while the cloud works
        l_thread.join(timeout=200)
        assert not l_thread.is_alive() and laptop.data()["stop_reason"] == "no-parts"
        assert cloud.data().get("stopped_at") is None and c_thread.is_alive()
        cloud.go.write_text("go")
        c_thread.join(timeout=300)
        assert not c_thread.is_alive()
        l_thread.join(timeout=300)
        assert not l_thread.is_alive()
    finally:
        laptop.go.write_text("go")
        cloud.go.write_text("go")
        for t in (c_thread, l_thread):
            if t.is_alive():
                t.join(timeout=200)
    for name in ("cloud", "laptop"):
        assert done[name].returncode == 0, done[name].stdout + done[name].stderr
    sync_wait(world.laptop, world.cloud)

    c_data, l_data = cloud.data(), laptop.data()
    c_records, l_records = cloud.records(), laptop.records()
    rows = {r["part"]: r for r in items_of(world.laptop)}

    # 4. no part is held twice: one Handout per part, and each part started by exactly the laptop it names
    all_rows = items_of(world.laptop)
    assert sorted(r["part"] for r in all_rows) == sorted(order), [(r["part"][-8:], r["laptop"], r["by"], r["id"][-6:], r["at"]) for r in all_rows]
    assert items_of(world.laptop) == items_of(world.cloud)
    c_took, l_took = [t["id"] for t in c_data["took"]], [t["id"] for t in l_data["took"]]
    assert sorted(c_took + l_took) == sorted(order) and not set(c_took) & set(l_took)
    assert c_took == [o0, o2] and l_took == [o3, o1, o4]
    assert [r["part"]["id"] for r in c_records] == c_took and [r["part"]["id"] for r in l_records] == l_took
    for part in order:
        assert rows[part]["laptop"] == ("cloud" if part in c_took else "laptop")
    held = reading(world.laptop, handout.current)
    assert {p: h["laptop"] for p, h in held.items()} == {p: rows[p]["laptop"] for p in order}
    for data in (c_data, l_data):
        for t in data["took"]:
            assert t["handout"] == held[t["id"]]["handout"]
    for r in c_records + l_records:
        assert r["end_reason"] == "finished" and r["merge"] and r["merge"]["tests_passed"]

    # 1. parts go out in the plan's order across both laptops: the cloud ranks first (the room of neither is known, so the
    # copy name decides), so the plan's first open part is its first, and its next is the next open one the laptop has no claim
    # on by files (O1 is the laptop's)
    assert rows[o0]["laptop"] == "cloud" and all(rows[o0]["at"] <= r["at"] for r in all_rows)   # (`at` has one-second steps: a tie is fine)
    assert rows[o0]["at"] <= rows[o2]["at"] <= rows[o1]["at"]   # the cloud's run began first and took its two before the laptop's began
    assert rows[o0]["by"] == "" and rows[o2]["by"] == ""
    for part in (o0, o2):
        assert rows[part]["why"] == f"{titles[part]} is the next open part in the plan, and this laptop's room is not known, so it still takes work."
    assert [t["id"] for t in c_data["took"]] == sorted(c_took, key=order.index)   # the cloud's parts are in the plan's order

    # 2. files first: O1's files were changed by the laptop's helper, so O1 went to the laptop, though the cloud ranks first
    assert rows[o1]["laptop"] == "laptop" and rows[o1]["by"] == ""
    assert rows[o1]["why"] == f"{titles[o1]} is open, and this laptop's helpers already changed its files."

    # 3. O4 waits for O3's merge and then goes to the laptop that merged it
    by_part = {r["part"]["id"]: r for r in l_records}
    assert by_part[o3]["merge"] and by_part[o3]["end_reason"] == "finished"
    assert rows[o4]["laptop"] == "laptop" and rows[o4]["by"] == ""
    assert rows[o4]["at"] >= by_part[o3]["merge"]["at"]   # handed out after the merge, to the second
    assert by_part[o4]["started_at"] >= by_part[o3]["merge"]["at"]
    assert o4 not in c_took
    assert rows[o4]["why"] == f"{titles[o4]} is open, and this laptop's helpers already changed its files."

    # 5. the person's Handout made while the cloud ran: only the laptop started O3, its `took` entry shows the person
    assert rows[o3]["id"] == person_id and rows[o3]["by"] == PERSON and rows[o3]["why"] == BRIEF_WHY
    (took3,) = [t for t in l_data["took"] if t["id"] == o3]
    assert took3["by"] == PERSON and took3["why"] == BRIEF_WHY and took3["handout"] == person_id
    assert o3 not in c_took and all(t["by"] == "" for t in c_data["took"])

    # 6. every Handout reads as its line says: the program's "The program handed you ...", the person's with the name
    for r in all_rows:
        line = handoutheard.line_text({"by": r["by"], "title": titles[r["part"]], "version": VERSION})
        if r["by"]:
            assert r["id"] == person_id and line.startswith(f"{PERSON} handed you ")
        else:
            assert line.startswith("The program handed you ")
            assert line == f"The program handed you “{titles[r['part']]}” (version {VERSION})."

    # 7. both runs end with a Taking whose until is their stop: neither laptop counts as taking work afterwards
    for stand, data in ((cloud, c_data), (laptop, l_data)):
        assert data["stop_reason"] == "no-parts"
        mine = [t for t in newest_taking(world.laptop) if t["copy"] == stand.name]
        assert len(mine) == 1 and utc(mine[0]["until"]) <= utc(data["stopped_at"])
        assert utc(mine[0]["until"]) > utc(data["started_at"])
    for root in (world.laptop, world.cloud):
        assert taking.live(newest_taking(root), datetime.now(timezone.utc)) == []
    # and nothing the run read or wrote carries a part twice in the summaries
    assert "Parts the run took" in cloud.run().summary_txt.read_text()
    assert '- "' + titles[o3] + '": handed to this laptop by ' + PERSON in laptop.run().summary_txt.read_text()
    json.dumps(l_data)   # (the run's own file is plain JSON)
