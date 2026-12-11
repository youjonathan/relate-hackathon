"""How fast a signed change reaches a teammate (docs/sync.md, "Speed"): real git, local bare repositories, no network.
A record written on laptop A is pushed at once (a push marker wakes the bridge, whatever the wait); laptop B looks at the
remote every 5 seconds while the team is active and every 30 seconds when idle, and fetches only the branches that moved."""
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_shared_bridge_git import BRIDGE, ENV, World, git  # noqa: F401  (world is the fixture below)

spec = importlib.util.spec_from_file_location("bridge_for_speed_tests", BRIDGE)
bridge_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge_mod)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def make(world, lap, *extra, cls=None):
    args = bridge_mod.parse_args([str(lap["shared"]), world.url, "--mine", lap["copy"], "--git-store", str(lap["store"]),
                                  "--home-id", lap["home"], "--owner-pub", str(world.pub), "--python", sys.executable,
                                  "--log", str(lap["log"]), *extra])
    b = (cls or bridge_mod.GitBridge)(args, bridge_mod.Logger(args.log))
    b.check_start()
    return b


def loop(world, lap, *extra):
    """The bridge as `start` runs it (a loop, not `--once`); returns the process."""
    cmd = [sys.executable, str(BRIDGE), str(lap["shared"]), world.url, "--mine", lap["copy"], "--git-store", str(lap["store"]),
           "--home-id", lap["home"], "--owner-pub", str(world.pub), "--python", sys.executable, "--log", str(lap["log"]), *extra]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ENV)


def stop(*procs):
    for p in procs:
        p.terminate()
    for p in procs:
        p.wait(timeout=30)


def until(test, timeout):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if test():
            return time.monotonic() - t0
        time.sleep(0.05)
    return None


def test_the_wait_is_5_seconds_while_active_and_30_when_idle(world):
    b = make(world, world.laptop("alpha"))
    clock = [1000.0]
    b.now = lambda: clock[0]
    b.last_active = clock[0]
    assert (b.args.every, b.args.idle_every, b.args.active_window) == (5.0, 30.0, 600.0)
    assert b.next_wait() == 5.0
    clock[0] += 599
    assert b.next_wait() == 5.0  # a record in the last 10 minutes: still active
    clock[0] += 2
    assert b.next_wait() == 30.0  # nothing for 10 minutes: idle
    b.last_active = clock[0]  # a record sent or received
    assert b.next_wait() == 5.0


def test_a_round_that_sends_or_receives_a_record_makes_the_team_active(world):
    a, c = world.laptop("alpha"), world.laptop("gamma")
    ba, bc = make(world, a), make(world, c)
    for b in (ba, bc):
        b.last_active = b.now() - 10_000  # idle
        assert b.next_wait() == 30.0
    ba.round()
    assert ba.next_wait() == 30.0  # nothing to send, nothing arrived
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    ba.round()
    assert ba.next_wait() == 5.0  # sent one
    bc.round()
    assert bc.next_wait() == 5.0  # received one
    assert (c["shared"] / "alpha.jsonl").read_text() == "a1\n"


def test_the_wait_ends_at_once_for_a_new_marker_and_not_again_for_one_that_stays(world, tmp_path):
    marker = tmp_path / "home" / "push-now"
    marker.parent.mkdir()
    b = make(world, world.laptop("alpha"), "--push-marker", str(marker), "--every", "20")
    t0 = time.monotonic()
    marker.write_text("1\n")
    b.wait_next()
    assert time.monotonic() - t0 < 2  # woke for the marker, not after 20 seconds
    t0 = time.monotonic()
    b.args.every = 1.2
    b.wait_next()  # the same marker is still there (the remote is down): it wakes nothing again
    assert 1.0 < time.monotonic() - t0 < 5
    t0 = time.monotonic()
    marker.write_text("a newer one\n")
    b.wait_next()
    assert time.monotonic() - t0 < 1  # a new marker wakes it again


def test_a_record_written_on_a_is_pushed_without_waiting_for_a_round_and_b_hears_it_within_one_check(world, tmp_path):
    a, b = world.laptop("alpha"), world.laptop("beta")
    marker = tmp_path / "home-a" / "push-now"
    marker.parent.mkdir()
    pa = loop(world, a, "--push-marker", str(marker), "--every", "30")  # A's own wait between rounds is 30 seconds
    pb = loop(world, b)  # B: the default, a look every 5 seconds while active
    try:
        time.sleep(1.5)  # both have had their first (empty) round
        (a["shared"] / "alpha.jsonl").write_text("signed change 1\n")
        t0 = time.monotonic()
        marker.write_text("now\n")
        pushed = until(lambda: world.branch_commit("relate/alpha"), 10)
        assert pushed is not None and pushed < 4, pushed  # not 30 seconds: the marker woke the bridge
        heard = until(lambda: (b["shared"] / "alpha.jsonl").exists(), 15)
        assert heard is not None
        assert time.monotonic() - t0 < 5 + 4, time.monotonic() - t0  # one 5-second check plus the pushing and fetching
        assert (b["shared"] / "alpha.jsonl").read_text() == "signed change 1\n"
        assert not marker.exists()  # the push was made, the marker is gone
    finally:
        stop(pa, pb)


def test_idle_checks_are_one_look_every_idle_seconds(world):
    b = world.laptop("beta")
    p = loop(world, b, "--every", "1", "--idle-every", "3", "--active-window", "0")
    try:
        time.sleep(10.5)
    finally:
        stop(p)
    rounds = [json.loads(x) for x in b["log"].read_text().splitlines() if '"round"' in x]
    assert 3 <= len(rounds) <= 5, len(rounds)  # one at the start, then about one every 3 seconds (not every second)
    assert all(r["pulled"] == 0 and r["pushed"] == 0 for r in rounds)


def test_a_branch_that_did_not_move_is_not_fetched(world):
    a, g, b = world.laptop("alpha"), world.laptop("gamma"), world.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    (g["shared"] / "gamma.jsonl").write_text("g1\n")
    assert world.run(a).returncode == 0 and world.run(g).returncode == 0
    ran = []

    class Spy(bridge_mod.GitBridge):
        def git(self, *args, **kw):
            ran.append(args[0])
            return super().git(*args, **kw)

    bb = make(world, b, cls=Spy)
    ran.clear()
    bb.round()
    assert ran.count("fetch") == 1 and ran.count("ls-remote") == 1  # one fetch for both new branches, one look
    assert (b["shared"] / "alpha.jsonl").exists() and (b["shared"] / "gamma.jsonl").exists()
    ran.clear()
    bb.round()
    assert ran.count("ls-remote") == 1 and ran.count("fetch") == 0  # nothing moved: the look alone
    (a["shared"] / "alpha.jsonl").write_text("a1\na2\n")
    assert world.run(a).returncode == 0
    ran.clear()
    bb.round()
    assert ran.count("fetch") == 1
    assert (b["shared"] / "alpha.jsonl").read_text() == "a1\na2\n"


def test_up_starts_its_round_when_another_copys_records_arrive_in_the_shared_folder(tmp_path):
    import threading
    from types import SimpleNamespace

    from gatekeeper.always_on import AlwaysOn

    shared = tmp_path / "shared"
    shared.mkdir()
    me = SimpleNamespace(shared=shared, copy=SimpleNamespace(name="alpha"), every=30.0, stop_event=threading.Event(),
                         sync_now=threading.Event(), push_marker=tmp_path / "push-now", _inbound_seen=())   # git mode: the marker is given
    me._inbound_signature = lambda: AlwaysOn._inbound_signature(me)
    me._inbound_seen = AlwaysOn._inbound_signature(me)   # what the last round left
    t0 = time.monotonic()
    threading.Timer(1.0, lambda: (shared / "alpha.jsonl").write_text("mine\n")).start()  # its own file: no round
    threading.Timer(2.0, lambda: (shared / "beta.jsonl").write_text("theirs\n")).start()  # another copy's: a round
    AlwaysOn._wait_for_round(me)
    took = time.monotonic() - t0
    assert 1.8 < took < 4, took
    me._inbound_seen = AlwaysOn._inbound_signature(me)   # the round it started has run
    t0 = time.monotonic()
    threading.Timer(0.6, me.sync_now.set).start()  # an accepted change asks for a round
    AlwaysOn._wait_for_round(me)
    assert time.monotonic() - t0 < 2


def test_the_measured_figure_is_shown_only_once_it_is_filled_in(tmp_path, monkeypatch):
    from gatekeeper import share

    home = tmp_path / "home"
    (home / "shared").mkdir(parents=True)
    (home / "join.json").write_text(json.dumps({"copy": "emma-laptop", "share": "git", "shared": str(home / "shared"),
                                                "git_url": "https://github.com/acme/proj.git", "git_store": str(home / "plan.git")}))
    assert share.MEASURED_SECONDS is None   # the real measurement fills it (docs/sync.md "Speed")
    assert "speed" not in share.connection(home)
    monkeypatch.setattr(share, "MEASURED_SECONDS", (6.2, 9.0))
    assert share.connection(home)["speed"] == "A signed change reaches a teammate in about 6.2 seconds (the slowest took 9)."
    (home / "join.json").write_text(json.dumps({"copy": "emma-laptop", "share": "folder", "shared": str(home / "shared")}))
    assert "speed" not in share.connection(home)   # a shared folder has no measured figure


def test_the_readme_holds_the_placeholder_line_until_the_measurement_fills_it():
    from gatekeeper import share

    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
    assert ("<!-- MEASURED: median and slowest, filled by the real measurement -->" in readme) == (share.MEASURED_SECONDS is None)
