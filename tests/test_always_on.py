"""The gatekeeper that stays running (docs/always-on.md): `up`, its socket and state file, the
client, notes taken while it is down, and recovery after it is killed.

Every `up` here is a real subprocess, started and stopped by its own process id. Passkeys are
software passkeys (`passkeys.SoftwarePasskey`), so these tests show the checks work, not that a
real passkey protects anyone."""

import contextlib
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from gatekeeper import cli, client, oscompat
from gatekeeper.client import GatekeeperDown, NoAnswer
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.records import parse_entry
from test_changes import World, first, second, L, C, JONATHAN

REPO = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1"}
WINDOWS = os.name == "nt"
# a Unix socket, which a Windows copy does not have (its `up` listens on a named pipe: tests/test_win_files.py)
unix_socket_only = pytest.mark.skipif(WINDOWS, reason="a Unix socket: a Windows copy listens on a named pipe")


def ask_to_stop(proc):
    """The polite stop. Windows has no SIGTERM (`send_signal` there ends the process at once, exit code 1): `up` is
    started in its own process group and is sent Ctrl-Break, which it handles like SIGTERM."""
    proc.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGTERM)


def wait_for(check, what, timeout=40.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def busy_machine() -> str:
    """On Windows, the runner's own housekeeping that slows every disk write while it runs (Defender scans and signature
    updates, Windows Update, shadow copies): a start that is slow only then is the machine, not `up` (the timed-out starts on
    the Windows runner each showed these running while `up` was still creating its graph, one write at a time)."""
    if not WINDOWS:
        return "n/a"
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return "tasklist failed"
    names = ("MsMpEng", "MpCmdRun", "MpSigStub", "AM_Delta", "wuauclt", "TiWorker", "VSSVC", "TrustedInstaller")
    found = sorted({line.split()[0] for line in out.splitlines() if line.startswith(names)})
    return ", ".join(found) or "none of them"


class Up:
    """One `up` subprocess, noted by its process id."""

    def __init__(self, root, shared, helper, every="0.3", env=None):
        self.root, self.helper = Path(root), helper
        self.log = self.root.parent / f"{self.root.name}-up-{time.monotonic_ns()}.log"
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "gatekeeper", "up", str(root), "--shared", str(shared),
             "--helper", helper, "--every", every],
            env={**ENV, **(env or {})}, stdout=subprocess.DEVNULL, stderr=open(self.log, "w"),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0)
        self.pid = self.proc.pid

    def stderr(self) -> str:
        return self.log.read_text()

    def ready(self):
        last = ["no ping was tried"]   # the last thing the ping met: no pipe at all (down) or a pipe nobody answers on (no answer)

        def answers():
            if self.proc.poll() is not None:
                raise AssertionError(f"up exited with {self.proc.returncode}: {self.stderr()}")
            try:
                return client.call(self.root, {"op": "ping"}, timeout=1)["ok"]
            except (GatekeeperDown, NoAnswer) as e:   # listening but still starting (a slow machine) is not ready yet
                last[0] = f"{type(e).__name__}: {e}"
                return False
        try:
            wait_for(answers, "up to answer")
        except AssertionError as e:   # say what `up` had made and written, so a slow `up` and a stalled machine can be told apart
            raise AssertionError(
                f"{e}; the last ping met {last[0]}; gatekeeper.sock exists: {(self.root / 'gatekeeper.sock').exists()}; "
                f"state.json exists: {(self.root / 'state.json').exists()}; up has written: {self.stderr()!r}; "
                f"machine work running: {busy_machine()}") from None
        return self

    def call(self, request, timeout=10):
        return client.call(self.root, request, timeout=timeout)

    def submit(self, request):
        return self.call({"op": "submit", "request": request})

    def stop(self):
        """SIGTERM (Ctrl-Break on Windows) by process id; returns the exit code."""
        if self.proc.poll() is None:
            ask_to_stop(self.proc)
        return self.proc.wait(timeout=60)

    def kill(self):
        if not WINDOWS:
            self.proc.kill()  # SIGKILL
            self.proc.wait(timeout=30)
            return
        # Windows: the venv `python.exe` is a launcher and the real `up` (holding the graph files) is its child.
        # Kill the whole tree, then return only once the real process has ended, so its handles are closed.
        try:
            real = json.loads((self.root / "state.json").read_text()).get("pid")
        except (OSError, ValueError):
            real = None
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.pid)], capture_output=True)
        self.proc.kill()
        self.proc.wait(timeout=30)
        if isinstance(real, int) and real != self.pid:
            wait_for(lambda: not oscompat.pid_alive(real), "the real up to end", timeout=15)


@pytest.fixture
def ups():
    started = []

    def start(*args, **kw):
        up = Up(*args, **kw)
        started.append(up)
        return up

    yield start
    for up in started:
        if up.proc.poll() is None:
            ask_to_stop(up.proc)
            try:
                up.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                up.proc.kill()
                up.proc.wait()
    assert all(up.proc.poll() is not None for up in started)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


def add_agent(up, n, name="helper"):
    return up.submit({"action": "add_item", "kind": "Agent", "item_id": f"agent-laptop-{n}",
                      "fields": {"name": f"{name} {n}", "tool": "claude-code"}})["outcome"]


def log_entries(root):
    return [parse_entry(line) for line in (Path(root) / "changes.jsonl").read_text().splitlines(keepends=True)]


def items_of(root, kind):
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        return sorted(i["id"] for i in gk.snapshot()["items"] if kind in i["labels"])


# ---- 1. two copies, nobody running a command -------------------------------------------

def test_two_copies_share_by_themselves(world, ups):
    laptop = ups(world.laptop, world.shared, L).ready()
    cloud = ups(world.cloud, world.shared, C).ready()
    for n in range(3):
        assert add_agent(laptop, n)["outcome"] == "accepted"
    wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 3,
             "the cloud copy to hear 3 laptop records")
    status = cloud.call({"op": "status"})["status"]
    assert status["last_sync"]["at"] and status["last_sync"]["arrivals"] >= 0
    assert laptop.stop() == 0 and cloud.stop() == 0
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0
    assert items_of(world.cloud, "Agent") == ["agent-laptop-0", "agent-laptop-1", "agent-laptop-2"]


# ---- state file and the socket's own habits ---------------------------------------------

def test_state_file_socket_mode_and_clean_exit(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    if not WINDOWS:  # a Windows copy's socket path is an empty marker file; the pipe is closed to other users by its access list
        mode = stat.S_IMODE((world.laptop / "gatekeeper.sock").lstat().st_mode)
        assert mode == 0o600
    add_agent(up, 1)
    def synced():
        path = world.laptop / "state.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        return data if data.get("last_sync") else None
    state = wait_for(synced, "a sync in the state file")
    assert state["copy"] == "laptop" and state["up"] is True and (state["pid"] == up.pid or (WINDOWS and oscompat.parent_pid(state["pid"]) == up.pid))   # Windows: the venv `python.exe` is a launcher, the file holds its child
    assert state["last_sync"]["at"] and "brought" in state["last_sync"]
    assert state["last_change"] >= 1 and isinstance(state["positions"], dict)
    assert up.call({"op": "status"})["status"]["pid"] == state["pid"]
    assert (world.laptop / ".gatekeeper.running").exists()
    assert up.stop() == 0
    assert not list(world.laptop.glob(".state.json*.tmp"))  # checked after the clean exit: while `up` runs it rewrites the file every round
    assert not (world.laptop / "gatekeeper.sock").exists()
    assert not (world.laptop / ".gatekeeper.running").exists()
    assert json.loads((world.laptop / "state.json").read_text())["up"] is False
    assert "closed cleanly" in up.stderr()


def test_a_slow_release_marker_does_not_hold_up_the_first_answer(world, ups, tmp_path):
    """`up` writes its release marker with two git calls (each may take 20 s on a busy machine). They must not stand
    between the pipe being made and the first answer: a caller meets a busy pipe until the accept thread runs. The marker
    is made 60 s slow here, as a git that hangs would make it."""
    slow = tmp_path / "slow-marker"
    slow.mkdir()
    (slow / "sitecustomize.py").write_text(
        "import time\nfrom gatekeeper import teamrelease\n_real = teamrelease.write_marker\n"
        f"def _slow(*a, **k):\n    open({str(slow / 'called')!r}, 'w').close()\n    time.sleep(60)\n"
        "    return _real(*a, **k)\nteamrelease.write_marker = _slow\n")
    begun = time.monotonic()
    up = ups(world.laptop, world.shared, L, env={"PYTHONPATH": os.pathsep.join([ENV["PYTHONPATH"], str(slow)])}).ready()
    answered = time.monotonic() - begun
    wait_for((slow / "called").exists, "the slow marker to have begun")   # the stand-in is really the one `up` ran
    assert answered < 30, "up answered only after the slow marker"   # far from both the 60 s delay and a stalled runner
    assert up.call({"op": "ping"})["pong"] is True


def test_a_stale_socket_from_a_crash_is_replaced(world, ups):
    first_up = ups(world.laptop, world.shared, L).ready()
    first_up.kill()
    assert (world.laptop / "gatekeeper.sock").exists()
    again = ups(world.laptop, world.shared, L).ready()
    assert again.call({"op": "ping"})["pong"] is True
    assert again.stop() == 0


def test_a_second_up_on_one_copy_is_refused(world, ups):
    ups(world.laptop, world.shared, L).ready()
    second_up = ups(world.laptop, world.shared, L)
    assert second_up.proc.wait(timeout=60) == 1
    assert "another running All-Nighter" in second_up.stderr()


# ---- 4. malformed and unknown requests, many callers, the signer -------------------------

@unix_socket_only
def test_the_socket_refuses_bad_requests_and_carries_on(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(30)
    with client.socket_address(world.laptop / "gatekeeper.sock") as address:
        s.connect(address)
    f = s.makefile("rwb")

    def ask(raw: bytes):
        f.write(raw + b"\n")
        f.flush()
        return json.loads(f.readline())

    assert ask(b"not json at all")["ok"] is False
    assert ask(b"[1, 2]")["ok"] is False
    assert ask(b'{"op": "dance"}')["error"].startswith("unknown op")
    assert ask(b'{"op": 7}')["ok"] is False
    assert ask(b"\xff\xfe")["ok"] is False
    big = ask(b'{"op": "ping", "pad": "' + b"x" * 1_100_000 + b'"}')
    assert big["ok"] is False and "1 MB" in big["error"]
    assert ask(b'{"op": "submit"}')["ok"] is False
    assert ask(b'{"op": "change", "person": 1}')["ok"] is False
    assert ask(b'{"op": "preview"}')["ok"] is False
    assert ask(b'{"op": "preview", "statement": "not a statement"}')["ok"] is False
    assert ask(b'{"op": "ping"}')["pong"] is True  # the channel carried on
    s.close()
    assert up.proc.poll() is None
    assert up.call({"op": "ping"})["ok"] is True


def test_several_callers_at_once_all_get_answers(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    answers, errors = {}, []

    def worker(n):
        try:
            answers[n] = add_agent(up, n)
        except Exception as e:  # collected, then asserted below
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors and len(answers) == 12
    assert all(a["outcome"] == "accepted" for a in answers.values())
    assert sorted(a["seq"] for a in answers.values()) == list(range(1, 13))
    assert up.stop() == 0
    assert len(items_of(world.laptop, "Agent")) == 12


def test_the_signer_is_always_the_helper_identity(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    out = up.call({"op": "submit", "helper": "cloud-helper", "person": JONATHAN,
                   "request": {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-1",
                               "fields": {"name": "a", "tool": "t"}}})["outcome"]
    assert out["outcome"] == "accepted" and out["helper"] == L
    named = add_agent_with_helper_key(up)
    assert named["outcome"] == "invalid"  # a request that names its helper is invalid
    up.stop()
    assert {e["record"]["helper"] for e in log_entries(world.laptop)} == {L}


def add_agent_with_helper_key(up):
    return up.submit({"action": "add_item", "kind": "Agent", "helper": "cloud-helper",
                      "item_id": "agent-laptop-2", "fields": {"name": "b", "tool": "t"}})["outcome"]


# ---- 5. a person's signed change ----------------------------------------------------------

def test_a_signed_change_through_the_socket_reaches_the_other_copy(world, ups):
    laptop = ups(world.laptop, world.shared, L, every="30").ready()
    cloud = ups(world.cloud, world.shared, C, every="0.3").ready()
    text = first()
    answer = laptop.call({"op": "change", "person": JONATHAN, "statement": text,
                          "assertion": world.sign(text), "credential": world.credential()})
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    # the laptop's own timer is 30 s, so only "sync straight after a change" explains this
    wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 1,
             "the cloud copy to hear the change", timeout=25)
    preview = laptop.call({"op": "preview", "statement": second()})
    assert preview["ok"], preview
    assert laptop.stop() == 0 and cloud.stop() == 0
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0
    assert "version-laptop-v1" in items_of(world.cloud, "Version")


def test_a_helper_request_cannot_sign_a_change(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    text = first()
    action = {"action": "change_of_mind", "statement": text, "assertion": world.sign(text),
              "credential": world.credential()}
    out = up.submit(action)["outcome"]
    assert out["outcome"] == "refused" and out["helper"] == L
    # naming the person as the "person" of a change with a wrong assertion is refused too
    bad = up.call({"op": "change", "person": JONATHAN, "statement": text,
                   "assertion": world.sign(text, origin="http://elsewhere:1"),
                   "credential": world.credential()})
    assert bad["outcome"]["outcome"] != "accepted"
    other = up.call({"op": "change", "person": L, "statement": text,
                     "assertion": world.sign(text), "credential": world.credential()})
    assert other["outcome"]["outcome"] != "accepted"
    up.stop()
    assert log_entries(world.laptop) == []
    refusals = (world.laptop / "refusals.jsonl").read_text().splitlines()
    assert len(refusals) == 3


# ---- the client ---------------------------------------------------------------------------

def test_client_says_down_when_there_is_no_socket_or_no_answer(world, tmp_path):
    with pytest.raises(GatekeeperDown):
        client.call(world.laptop, {"op": "ping"})
    if not WINDOWS:  # a listener that never answers is a Unix socket here; the pipe's busy and silent cases are in test_win_files
        quiet = socket.socket(socket.AF_UNIX)
        with client.socket_address(world.laptop / "gatekeeper.sock") as address:
            quiet.bind(address)
        quiet.listen(1)
        try:
            started = time.monotonic()
            with pytest.raises(NoAnswer):  # it was sent, so it may have been applied
                client.call(world.laptop, {"op": "ping"}, timeout=0.4)
            assert time.monotonic() - started < 3
        finally:
            quiet.close()
    with pytest.raises(GatekeeperDown):  # a socket file with nothing behind it
        client.call(world.laptop, {"op": "ping"})


# ---- 3. notes taken while it is down ------------------------------------------------------

def test_notes_are_taken_in_order_and_the_file_is_set_aside(world, ups):
    def req(n, **kw):
        return {"op": "submit", "request": {"action": "add_item", "kind": "Agent",
                                            "item_id": f"agent-laptop-{n}",
                                            "fields": {"name": f"n{n}", "tool": "t"}, **kw}}
    client.note(world.laptop, req(1))
    client.note(world.laptop, {"op": "submit", "request": {"action": "add_item", "kind": "Nope",
                                                           "fields": {}}})
    client.note(world.laptop, {"op": "change", "person": JONATHAN})  # never from a note
    client.note(world.laptop, req(2))
    with open(world.laptop / "pending.jsonl", "a") as f:
        f.write("this line cannot be read\n")
    lines_before = (world.laptop / "pending.jsonl").read_text()
    notes = [json.loads(x) for x in lines_before.splitlines()[:4]]
    assert all("noted_at" in n for n in notes)
    up = ups(world.laptop, world.shared, L).ready()
    state = up.call({"op": "status"})["status"]
    assert state["notes"] == {"taken": 2, "refused": 2, "unreadable": 1}
    assert not (world.laptop / "pending.jsonl").exists()
    done = list(world.laptop.glob("pending.done-*.jsonl"))
    assert len(done) == 1 and done[0].read_text() == lines_before
    assert not (world.laptop / "pending.working.jsonl").exists()
    assert [e["record"]["action"]["item_id"] for e in log_entries(world.laptop)] == [
        "agent-laptop-1", "agent-laptop-2"]
    refused = [json.loads(x) for x in (world.laptop / "refusals.jsonl").read_text().splitlines()]
    assert len(refused) == 2 and all(r["outcome"] in ("invalid", "refused") for r in refused)
    up.stop()


def test_notes_made_in_one_run_wait_for_the_next_sync_of_a_running_up(world, ups):
    up = ups(world.laptop, world.shared, L, every="0.3").ready()
    client.note(world.laptop, {"op": "submit", "request": {
        "action": "add_item", "kind": "Agent", "item_id": "agent-laptop-9",
        "fields": {"name": "late", "tool": "t"}}})
    wait_for(lambda: up.call({"op": "status"})["status"]["notes"]["taken"] == 1,
             "the note to be counted as taken in")
    assert not (world.laptop / "pending.jsonl").exists()
    wait_for(lambda: not up.call({"op": "status"})["status"]["taking_notes"], "the file to be done")
    up.stop()
    assert len(list(world.laptop.glob("pending.done-*.jsonl"))) == 1


def test_status_shows_notes_being_taken_in_while_it_happens(world):
    """The count rises as each note is taken in, and `taking_notes` is true until the file is
    done and moved aside (so a status call between the rename and the end is never read as
    nothing taken)."""
    from gatekeeper.always_on import AlwaysOn
    for n in (1, 2):
        client.note(world.laptop, {"op": "submit", "request": {
            "action": "add_item", "kind": "Agent", "item_id": f"agent-laptop-n{n}",
            "fields": {"name": f"note {n}", "tool": "t"}}})
    with Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05) as gk:
        on = AlwaysOn(gk, world.shared, L, 60)
        first_done, go, calls = threading.Event(), threading.Event(), []
        real = on._take_one

        def slow(raw):
            if calls:  # the second note: the first is counted by now
                first_done.set()
                go.wait(10)
            calls.append(1)
            return real(raw)
        on._take_one = slow
        runner = threading.Thread(target=on.take_in_notes)
        runner.start()
        try:
            assert first_done.wait(10)
            seen = on.state()
            assert seen["taking_notes"] is True and seen["notes"]["taken"] == 1
            assert not (world.laptop / "pending.jsonl").exists()  # already renamed, not yet done
        finally:
            go.set()
            runner.join(10)
        after = on.state()
        assert after["taking_notes"] is False and after["notes"]["taken"] == 2


# ---- 2. heard survives a crash ------------------------------------------------------------

def heard_by_agent(root, version):
    from gatekeeper import sorting
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        rows = gk._call(lambda: sorting.heard(gk._store.connection, version))
    return {r["agent"]: bool(r["heard"]) for r in rows}


def test_heard_survives_a_kill_five_times(world, ups):
    up = ups(world.laptop, world.shared, L, every="60").ready()
    text = first()
    assert up.call({"op": "change", "person": JONATHAN, "statement": text,
                    "assertion": world.sign(text), "credential": world.credential()}
                   )["outcome"]["outcome"] == "accepted"
    agents = [f"agent-laptop-{n}" for n in range(6)]
    for n, agent in enumerate(agents):
        assert add_agent(up, n)["outcome"] == "accepted"
    acked_heard, sent_heard, acked_items = set(), set(), set()
    for rnd in range(5):
        steps = []
        for k, agent in enumerate(agents):
            hid = f"heard-laptop-r{rnd}a{k}"
            steps += [({"action": "add_item", "kind": "Heard", "item_id": hid, "fields": {}}, None),
                      ({"action": "add_link", "link": "OF", "from_id": hid,
                        "to_id": "version-laptop-v1"}, None),
                      ({"action": "add_link", "link": "HEARD", "from_id": agent, "to_id": hid},
                       agent)]
        stop_at = 4 + 3 * rnd  # kill after this many answers, with a request in the air
        for i, (request, heard_agent) in enumerate(steps):
            if i == stop_at:
                raw = air = None
                if WINDOWS:  # the request in the air goes through the named-pipe client, on its own thread so the kill lands while it waits
                    def in_the_air(request=request):
                        with contextlib.suppress(GatekeeperDown, NoAnswer, OSError):
                            client.call(world.laptop, {"op": "submit", "request": request}, timeout=5)
                    air = threading.Thread(target=in_the_air, daemon=True)
                    air.start()
                else:
                    raw = socket.socket(socket.AF_UNIX)
                    with client.socket_address(world.laptop / "gatekeeper.sock") as address:
                        raw.connect(address)
                    raw.sendall(json.dumps({"op": "submit", "request": request}).encode() + b"\n")
                if heard_agent:
                    sent_heard.add(heard_agent)  # sent, answer unknown
                up.kill()
                if raw:
                    raw.close()
                if air:
                    air.join(10)
                break
            if heard_agent:
                sent_heard.add(heard_agent)
            out = up.submit(request)["outcome"]
            assert out["outcome"] == "accepted", out
            acked_items.add(request.get("item_id"))
            if heard_agent:
                acked_heard.add(heard_agent)
        assert (world.laptop / ".gatekeeper.running").exists()
        up = ups(world.laptop, world.shared, L, every="60").ready()  # recovers
        assert up.call({"op": "status"})["status"]["last_change"] >= 1 + 6 + stop_at - 1
        assert up.stop() == 0  # closed cleanly: the graph can be read now
        found = heard_by_agent(world.laptop, "version-laptop-v1")
        assert set(found) == set(agents)
        for agent in agents:
            if agent in acked_heard:
                assert found[agent] is True, (rnd, agent)  # heard stays heard
            if agent not in sent_heard:
                assert found[agent] is False, (rnd, agent)  # never sent, not heard
        ids = set(items_of(world.laptop, "Heard"))
        assert {i for i in acked_items if i and i.startswith("heard-")} <= ids
        assert not (world.laptop / ".gatekeeper.running").exists()
        if rnd < 4:
            up = ups(world.laptop, world.shared, L, every="60").ready()
    assert acked_heard < set(agents)  # the test really leaves some agents not heard


# ---- 5. crash recovery ----------------------------------------------------------------------

def plant(root, statement):
    import relate
    conn = relate.connect(str(Path(root) / "graph"))
    conn.execute(statement)
    conn.close()


def test_after_a_kill_a_graph_that_differs_is_rebuilt_from_the_log(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    for n in range(3):
        add_agent(up, n)
    up.kill()
    plant(world.laptop, "MATCH (n {id: 'agent-laptop-1'}) SET n.name = 'changed behind its back'")
    again = ups(world.laptop, world.shared, L).ready()
    err = again.stderr()
    assert "rebuilt from the log" in err and "set aside" in err
    assert len(list(world.laptop.glob("graph.before-rebuild-*"))) == 1
    again.stop()
    with Gatekeeper.open(world.laptop) as gk:
        names = {i["id"]: i["fields"]["name"] for i in gk.snapshot()["items"]
                 if "Agent" in i["labels"]}
    assert names["agent-laptop-1"] == "helper 1"


def test_without_the_marker_a_difference_still_refuses_to_start(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    add_agent(up, 1)
    assert up.stop() == 0
    plant(world.laptop, "MATCH (n {id: 'agent-laptop-1'}) SET n.name = 'changed behind its back'")
    refused = ups(world.laptop, world.shared, L)
    assert refused.proc.wait(timeout=60) == 1
    assert "does not match the change log" in refused.stderr()
    assert not list(world.laptop.glob("graph.before-rebuild-*"))


def test_an_unfinished_last_log_line_after_a_kill_is_set_aside(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    for n in range(2):
        add_agent(up, n)
    up.kill()
    with open(world.laptop / "changes.jsonl", "a") as f:
        f.write('{"n":3,"kind":"own","reco')
    again = ups(world.laptop, world.shared, L).ready()
    assert "unfinished last line" in again.stderr()
    torn = list(world.laptop.glob("changes.torn-*.txt"))
    assert len(torn) == 1 and torn[0].read_text() == '{"n":3,"kind":"own","reco'
    assert add_agent(again, 3)["seq"] == 3
    again.stop()
    assert len(log_entries(world.laptop)) == 3


def test_the_marker_is_removed_by_a_clean_close_of_any_gatekeeper(world):
    gk = Gatekeeper.open(world.laptop)
    assert (world.laptop / ".gatekeeper.running").exists()
    gk.close()
    assert not (world.laptop / ".gatekeeper.running").exists()


def test_a_slow_answer_is_no_answer_and_noting_it_still_makes_one_item(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    request = {"op": "submit", "request": {"action": "add_item", "kind": "Agent",
                                           "fields": {"name": "slow", "tool": "t"}}}
    try:
        client.call(world.laptop, request, timeout=0.0005)
    except NoAnswer:
        pass  # sent, so it may have been applied
    except GatekeeperDown:
        pytest.fail("a request that was sent is not 'down'")
    item_id = request["request"]["item_id"]  # given before it was sent
    assert item_id.startswith("agent-laptop-")
    client.note(world.laptop, request)  # a caller that notes anyway
    wait_for(lambda: not (world.laptop / "pending.jsonl").exists(), "the note to be taken in")
    assert up.stop() == 0
    assert items_of(world.laptop, "Agent") == [item_id]


def test_nothing_delivered_is_down_and_the_noted_request_has_its_id(world):
    request = {"op": "submit", "request": {"action": "add_item", "kind": "Agent",
                                           "fields": {"name": "x", "tool": "t"}}}
    with pytest.raises(GatekeeperDown):
        client.call(world.laptop, request)
    client.note(world.laptop, request)
    note = json.loads((world.laptop / "pending.jsonl").read_text().splitlines()[0])
    assert note["request"]["request"]["item_id"].startswith("agent-laptop-")
    other = {"op": "submit", "request": {"action": "add_item", "kind": "Agent",
                                         "item_id": "agent-laptop-mine",
                                         "fields": {"name": "x", "tool": "t"}}}
    assert client.with_item_id(world.laptop, other)["request"]["item_id"] == "agent-laptop-mine"
    assert client.with_item_id(world.laptop, {"op": "ping"}) == {"op": "ping"}


def test_a_note_taken_in_twice_after_a_kill_repeats_as_documented(world, ups):
    for request in (
            {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-a",
             "fields": {"name": "a", "tool": "t"}},
            {"action": "add_item", "kind": "Heard", "item_id": "heard-laptop-h", "fields": {}},
            {"action": "add_link", "link": "HEARD", "from_id": "agent-laptop-a",
             "to_id": "heard-laptop-h"},
            {"action": "add_if_absent", "kind": "File", "fields": {"path": "a.txt"}}):
        client.note(world.laptop, {"op": "submit", "request": request})
    up = ups(world.laptop, world.shared, L).ready()
    assert up.call({"op": "status"})["status"]["notes"]["taken"] == 4
    up.stop()
    assert len(log_entries(world.laptop)) == 4
    done = list(world.laptop.glob("pending.done-*.jsonl"))[0]
    # the state a kill leaves after the notes were applied but before the progress was written
    (world.laptop / "pending.working.jsonl").write_bytes(done.read_bytes())
    (world.laptop / "pending.working.progress").write_text("0\n")
    again = ups(world.laptop, world.shared, L).ready()
    assert again.call({"op": "status"})["status"]["notes"] == {"taken": 1, "refused": 3,
                                                               "unreadable": 0}
    again.stop()
    assert len(log_entries(world.laptop)) == 5  # only add_if_absent signed one more record
    refusals = [json.loads(x) for x in (world.laptop / "refusals.jsonl").read_text().splitlines()]
    assert [r["outcome"] for r in refusals].count("invalid") >= 2
    assert any("already" in r["reason"] for r in refusals)
    assert len(items_of(world.laptop, "Agent")) == 1 and len(items_of(world.laptop, "Heard")) == 1


def test_other_commands_say_when_they_recovered_from_a_kill(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    add_agent(up, 1)
    up.kill()
    plant(world.laptop, "MATCH (n {id: 'agent-laptop-1'}) SET n.name = 'changed behind its back'")
    r = subprocess.run([sys.executable, "-m", "gatekeeper", "serve", str(world.laptop),
                        "--helper", L], env=ENV, input=b"", capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr
    err = r.stderr.decode()
    assert "did not close cleanly" in err and "rebuilt from the log" in err
    assert len(list(world.laptop.glob("graph.before-rebuild-*"))) == 1
    clean = subprocess.run([sys.executable, "-m", "gatekeeper", "sync", str(world.laptop),
                            "--shared", str(world.shared)], env=ENV, capture_output=True,
                           timeout=120)
    assert clean.returncode == 0 and b"did not close cleanly" not in clean.stderr


def test_a_kill_between_the_rebuild_renames_restarts_by_itself(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    for n in range(3):
        add_agent(up, n)
    up.kill()
    # the state between the two renames: the old graph is aside, graph/ is not there yet
    os.rename(world.laptop / "graph", world.laptop / "graph.before-rebuild-20261128T000000Z")
    again = ups(world.laptop, world.shared, L).ready()
    assert "graph was missing" in again.stderr() and "rebuilt from the log" in again.stderr()
    again.stop()
    assert len(items_of(world.laptop, "Agent")) == 3
    assert (world.laptop / "graph.before-rebuild-20261128T000000Z").is_dir()


def test_a_missing_graph_without_the_marker_still_refuses(world, ups):
    up = ups(world.laptop, world.shared, L).ready()
    add_agent(up, 1)
    assert up.stop() == 0
    os.rename(world.laptop / "graph", world.laptop / "graph.moved")
    refused = ups(world.laptop, world.shared, L)
    assert refused.proc.wait(timeout=60) == 1
    assert "graph folder is missing" in refused.stderr()


# ---- 3. one time limit for the whole stop ---------------------------------------------------

def test_a_stop_is_clean_and_fast_when_nothing_is_slow(world, capsys):
    from gatekeeper import always_on
    from gatekeeper.always_on import AlwaysOn
    with Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05) as gk:
        on = AlwaysOn(gk, world.shared, L, 0.3)
        on.start()
        wait_for(lambda: on.state()["last_sync"], "a first sync round")
        began = time.monotonic()
        on.stop()
        took = time.monotonic() - began
    assert took < always_on.STOP_WAIT / 2, took
    assert "did not finish" not in capsys.readouterr().err
    assert json.loads((world.laptop / "state.json").read_text())["up"] is False


def test_a_stop_ends_within_its_one_limit_with_two_threads_stuck_and_names_both(world, capsys, monkeypatch):
    """Two threads that ignore the stop share the one limit (the old stop waited the limit for each, one after the
    other, so it took twice as long); one plain line names both, and the store still closes."""
    from gatekeeper import always_on
    from gatekeeper.always_on import AlwaysOn
    monkeypatch.setattr(always_on, "STOP_WAIT", 1.5)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    release = threading.Event()
    with Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05) as gk:
        on = AlwaysOn(gk, world.shared, L, 0.3)
        entered = [threading.Event(), threading.Event()]

        def stuck(n):
            def run():  # a round that does not look at the stop
                entered[n].set()
                release.wait(30)
            return run
        on._sync_loop, on._wake_loop = stuck(0), stuck(1)
        on.start()
        try:
            assert all(e.wait(10) for e in entered)
            began = time.monotonic()
            on.stop()
            took = time.monotonic() - began
        finally:
            release.set()
    assert 1.4 < took < 2.5, took  # one limit, not one per thread (that would be 3 s)
    err = capsys.readouterr().err
    lines = [line for line in err.splitlines() if "did not finish within" in line]
    assert len(lines) == 1 and "gatekeeper-sync" in lines[0] and "gatekeeper-wake" in lines[0] and "1.5 s" in lines[0], err
    assert json.loads((world.laptop / "state.json").read_text())["up"] is False


def test_a_stop_with_a_request_still_in_hand_at_the_limit_names_it_and_closes(world, capsys, monkeypatch):
    from gatekeeper import always_on
    from gatekeeper.always_on import AlwaysOn
    monkeypatch.setattr(always_on, "STOP_WAIT", 1.0)
    with Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05) as gk:
        on = AlwaysOn(gk, world.shared, L, 0.3)
        on.start()
        with on._cond:
            on._busy = 1  # a request that never ends
        began = time.monotonic()
        on.stop()
        took = time.monotonic() - began
    assert 0.9 < took < 3.0, took
    err = capsys.readouterr().err
    assert "1 request in hand" in err and "closing anyway" in err and err.count("did not finish within") == 1, err
    assert json.loads((world.laptop / "state.json").read_text())["up"] is False
