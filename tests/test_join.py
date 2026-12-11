"""`join` (docs/join.md): a second machine joins the team's record with one command the owner's machine
prints, and the owner admits it with one confirmation.

Two machines on this Mac: two homes, each with its own shared folder, and `carry` (a stand-in for the bridge
of `tools/shared-bridge/`) that copies files between the two shared folders. Every run is the real `join`
script under a pseudo-terminal, in temporary folders; the owner key is an encrypted test key and its test
passphrase is typed on the terminal. The owner's home is built from the lower-level pieces `start` uses (no
passkey page), with one software passkey slip so a person's slip travels too. Every process a test starts is
stopped by its process id."""

import contextlib
import hashlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from gatekeeper import client, copy as copy_mod, hooks, join, keys, passkeys, slips, start
from gatekeeper.copy import Copy

REPO = Path(__file__).resolve().parent.parent
JOIN = REPO / "join"
PASSPHRASE = "test passphrase for join"
OWNER_COPY, NEW_COPY = "jonathan-laptop", "jonathan-m2"
ENV = {**os.environ, "DO_NOT_TRACK": "1"}
KINDS_SHA = hashlib.sha256((REPO / "kinds" / "team.toml").read_bytes()).hexdigest()
CODE_RE = re.compile(r"rj1\.[A-Za-z0-9_.-]+")
TEST_FOLDERS = []


NEEDS_PTY = "needs a pseudo-terminal (pty) to type the passphrase, which Windows does not have; tests/test_win_startjoin.py runs start and join there"


class Run:
    """One `join` run under a pseudo-terminal; what the person would see and type."""

    def __init__(self, argv, cwd, home_dir):
        env = {**ENV, "HOME": str(home_dir)}
        if os.name == "nt":
            pytest.skip(NEEDS_PTY)
        import pty   # POSIX only: the pseudo-terminal that carries the passphrase prompt
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(JOIN), [str(JOIN), *argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof = "", 0, False

    def _read(self, timeout):
        if self.eof:
            return
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            return
        try:
            chunk = os.read(self.fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            self.eof = True
            return
        self.seen += chunk.decode("utf-8", "replace").replace("\r", "")

    def expect(self, text, timeout=120):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            at = self.seen.find(text, self.mark)
            if at >= 0:
                self.mark = at + len(text)
                return
            if self.eof:
                break
            self._read(0.2)
        raise AssertionError(f"waited for {text!r}; saw:\n{self.seen[self.mark:]}")

    def send(self, line):
        os.write(self.fd, (line + "\n").encode())

    def finish(self, timeout=120):
        end = time.monotonic() + timeout
        while not self.eof and time.monotonic() < end:
            self._read(0.2)
        assert self.eof, f"the command did not end; saw:\n{self.seen[self.mark:]}"
        end = time.monotonic() + 30
        while True:
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                break
            assert time.monotonic() < end, "the command closed its output but did not exit"
            time.sleep(0.1)
        code = os.waitstatus_to_exitcode(status)
        os.close(self.fd)
        self.pid = None
        return code, self.seen

    def flat(self):
        return " ".join(self.seen.split())

    def abandon(self):
        """Stop the run by its process id and reap it, with an upper bound on every step. The terminal's
        master side is closed first: on macOS a child whose output nobody reads cannot finish exiting (it
        sits in the exit, not even SIGKILL ends it) until the master side is read or closed."""
        if self.pid is None:
            return
        with contextlib.suppress(OSError):
            os.close(self.fd)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError, OSError):
                os.kill(self.pid, sig)
            end = time.monotonic() + 10
            while time.monotonic() < end:
                try:
                    done, _status = os.waitpid(self.pid, os.WNOHANG)
                except ChildProcessError:
                    done = self.pid
                if done:
                    self.pid = None
                    return
                time.sleep(0.1)
        self.pid = None


def processes_naming(folders):
    if os.name == "nt":
        return []   # no `ps`; the tests that start processes are skipped there
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=30).stdout
    found = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if pid.isdigit() and int(pid) != os.getpid() and any(str(f) in cmd for f in folders):
            found.append((int(pid), cmd.strip()))
    return found


def wait_for(check, what, timeout=90.0, step=0.3):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(step)
    raise AssertionError(f"timed out waiting for {what}")


def tree(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")) if root.exists() else []:
        if p.is_file() and not p.is_socket():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class World:
    """An owner's machine and a joining machine: two projects, two homes, two shared folders."""

    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="join-test-", dir=None if os.name == "nt" else "/tmp")).resolve()
        TEST_FOLDERS.append(self.base)
        self.fake_home = self.base / "fakehome"
        self.fake_home.mkdir()
        self.owner_project, self.joiner_project = self.base / "owner-project", self.base / "joiner-project"
        for p in (self.owner_project, self.joiner_project):
            p.mkdir()
            git = lambda *a, cwd=p: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                                                   cwd=cwd, check=True, capture_output=True)
            git("init", "-q", "-b", "main")
            (p / "README.txt").write_text("a project\n")
            git("add", "README.txt")
            git("commit", "-q", "-m", "first")
        self.key = self.base / "owner" / "owner.key"
        self.oh, self.jh = start.Home(self.base / "owner-home"), start.Home(self.base / "joiner-home")
        self.runs = []
        self.private = None

    # -- the owner's machine, built from the pieces `start` uses --

    def make_owner(self, with_up=False):
        self.key.parent.mkdir(parents=True)
        self.private, self.public = keys.generate_keypair()
        keys.save_private_key(self.private, self.key, PASSPHRASE)
        keys.save_public_key(self.public, self.key.parent / "owner.pub")
        oh = self.oh
        for d in (oh.root, oh.shared, oh.logs):
            d.mkdir(parents=True, exist_ok=True)
        copy_mod.init_copy(oh.copy, OWNER_COPY, self.key.parent / "owner.pub", start.TEAM_KINDS)
        copy = Copy.open(oh.copy)
        helper = OWNER_COPY + "-helper"
        passkey = passkeys.SoftwarePasskey()
        texts = [start.helper_slip_text(helper, start.carrier_public_b64(copy, helper), copy.name, hooks.SLIP_LINES),
                 slips.person_slip_text("jonathan", start.carrier_public_b64(copy, "jonathan"), copy.name,
                                        passkeys.b64u_encode(passkey.public_key_spki_der),
                                        passkeys.b64u_encode(passkey.credential_id), "http://localhost:8799",
                                        copy.kinds)]
        for text in texts:
            data = text.encode() if isinstance(text, str) else text
            copy_mod.install_slip(copy, data, keys.sign(self.private, data))
        start.write_json(oh.state, {"version": 1, "project": str(self.owner_project), "person": "jonathan",
                                    "copy": OWNER_COPY, "helper": helper, "port": 8799, "key": str(self.key),
                                    "mode": "tell", "home": str(oh.root), "copy_dir": str(oh.copy),
                                    "shared": str(oh.shared)})
        if with_up:
            start.start_up(oh, copy, helper)
        return copy

    def invite(self, *extra, name=NEW_COPY):
        argv = ["invite", "--home", str(self.oh.root), "--key", str(self.key), *(["--name", name] if name else []), *extra]
        return self.run(argv, self.owner_project)

    def join(self, code, *extra):
        return self.run([code, "--home", str(self.jh.root), "--person", "jonathan", *extra], self.joiner_project)

    def run(self, argv, cwd):
        r = Run(argv, cwd, self.fake_home)
        self.runs.append(r)
        return r

    def code_of(self, r):
        r.expect("Waiting for")
        found = sorted(set(CODE_RE.findall(r.seen)))   # with `join_paths` on the install line repeats the one code
        assert len(found) == 1, r.seen
        return found[0]

    def request_path(self, home=None, name=NEW_COPY):
        return (home or self.oh).shared / "joins" / f"{name}.json"

    def request_id_of(self, data, github=None):
        """The key id a request's own fields give for this world's owner key (the joining machine's formula)."""
        return join.request_id(data["key"], github, owner_b64=keys.public_key_b64(self.public), invite=data["invite"],
                               copy=data["copy"], kinds_sha256=data["kinds_sha256"])

    def plant_request(self, name, invite, **over):
        """A request file as a program on the owner's machine could write it (its own key, which is not any
        machine's): returns its key id."""
        _private, public = keys.generate_keypair()
        data = {"copy": name, "helper": name + "-helper", "key": keys.public_key_b64(public),
                "kinds_sha256": KINDS_SHA, "invite": invite, "made_at": "2026-12-03T00:00:00Z", **over}
        data.setdefault("key_id", self.request_id_of(data))
        join.atomic_write(self.request_path(name=name), json.dumps(data).encode())
        return data["key_id"]

    def carry(self):
        """The stand-in for the bridge: the owner's record file and slips go to the joining machine; the joining
        machine's record file and join requests go to the owner's. A file is replaced only by a changed record
        file; slips and requests are only added."""
        def copy_file(src, dst, replace):
            data = src.read_bytes()
            if dst.exists() and (not replace or dst.read_bytes() == data):
                return
            join.atomic_write(dst, data)
        for src_home, dst_home, own in ((self.oh, self.jh, OWNER_COPY), (self.jh, self.oh, NEW_COPY)):
            f = src_home.shared / f"{own}.jsonl"
            if f.is_file():
                copy_file(f, dst_home.shared / f.name, True)
        for f in (self.oh.shared / "slips").glob("*") if (self.oh.shared / "slips").is_dir() else ():
            copy_file(f, self.jh.shared / "slips" / f.name, False)
        for f in (self.jh.shared / "joins").glob("*") if (self.jh.shared / "joins").is_dir() else ():
            copy_file(f, self.oh.shared / "joins" / f.name, False)

    def up_pids(self):
        return [pid for pid in (start.up_pid(self.oh.copy), start.up_pid(self.jh.copy)) if pid is not None]

    def cleanup(self):
        for r in self.runs:
            r.abandon()
        wanted = self.up_pids()
        for pid in wanted:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
        end = time.monotonic() + 60
        for pid in wanted:
            while time.monotonic() < end and not start.pid_gone(pid):
                time.sleep(0.2)
        end = time.monotonic() + 20
        while processes_naming([self.base]) and time.monotonic() < end + 20:   # whatever still names this folder
            for pid, _cmd in processes_naming([self.base]):
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGTERM if time.monotonic() <= end else signal.SIGKILL)
            time.sleep(0.3)
        subprocess.run(["git", "-C", str(self.owner_project), "worktree", "prune"], capture_output=True)
        shutil.rmtree(self.base, ignore_errors=True)


@pytest.fixture(scope="module", autouse=True)
def home_is_a_temporary_folder():
    """HOME is a temporary folder for the whole module, so anything that falls back to the real home
    (`start.default_home`, `Path.home()`, `~` in a path, the default owner key path) lands there and never
    in the person's own folders. Put back at the end."""
    folder = Path(tempfile.mkdtemp(prefix="join-test-home-", dir=None if os.name == "nt" else "/tmp")).resolve()
    old = os.environ.get("HOME")
    os.environ["HOME"] = str(folder)
    try:
        yield folder
    finally:
        if old is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    left = processes_naming(TEST_FOLDERS)
    for pid, _cmd in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    assert not left, f"processes of this run's test folders were left running: {left}"


@pytest.fixture
def world():
    if os.name == "nt":
        pytest.skip(NEEDS_PTY)
    w = World()
    try:
        yield w
    finally:
        w.cleanup()


def answer_question(r, key_id=None):
    r.expect("Does it? (yes/no)")
    if key_id is not None:
        assert f"should show the key id {join.group4(key_id)}." in r.flat()


def received_from(copy_dir, origin):
    found = []
    for line in (Path(copy_dir) / "changes.jsonl").read_text().splitlines():
        with contextlib.suppress(ValueError, KeyError):
            e = json.loads(line)
            if e["kind"] == "received" and e["record"]["copy"] == origin:
                found.append(e)
    return found


def add_agent(copy_dir, name):
    answer = client.call(copy_dir, {"op": "submit", "request": {
        "action": "add_item", "kind": "Agent", "fields": {"name": name, "tool": "claude-code"}}}, timeout=60)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    return answer


# ---- the whole way ---------------------------------------------------------------------------------------

def test_invite_join_yes_both_up_running_records_travel_run_twice_and_stop(world):
    world.make_owner(with_up=True)
    owner_up_before = start.up_pid(world.oh.copy)
    inv = world.invite()
    code = world.code_of(inv)
    assert str(JOIN) in inv.seen and "from you" in inv.flat() and "chooses which owner" in inv.flat()
    assert PASSPHRASE not in inv.seen

    # the joining machine: copy, helper key, request; it says its key id and waits
    jn = world.join(code)
    jn.expect("Tell the owner this machine's key id: ")
    jn.expect("Waiting for the owner to admit")
    request = json.loads(world.request_path(world.jh).read_text())
    assert request["copy"] == NEW_COPY and request["helper"] == NEW_COPY + "-helper"
    assert request["kinds_sha256"] == KINDS_SHA and request["invite"] == code.split(".")[4]
    assert f"key id: {join.group4(request['key_id'])}" in jn.flat()
    joiner_copy = Copy.open(world.jh.copy)
    assert keys.public_key_b64(joiner_copy.owner_public_key) == keys.public_key_b64(world.public)
    assert not list(world.jh.root.rglob("owner.key")) and not any("owner.key" in n for n in tree(world.jh.root))

    # the owner's machine gets the request (the bridge), compares the key id and says yes
    world.carry()
    answer_question(inv, request["key_id"])
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish()
    assert code_ == 0, out
    assert PASSPHRASE not in out and "nothing needs restarting" in " ".join(out.split()) and "restart it" not in out
    owner_copy = Copy.open(world.oh.copy)
    book, errors = copy_mod.load_slipbook(owner_copy)
    slip = book.current(NEW_COPY + "-helper")
    assert errors == [] and slip is not None and slip.copy == NEW_COPY and not slip.is_person
    assert keys.public_key_b64(slip.key) == request["key"]
    assert {g.line() for g in slip.grants} == start.canonical_lines(hooks.SLIP_LINES, owner_copy.kinds)
    published = sorted(p.name for p in (world.oh.shared / "slips").glob("*.toml"))
    assert len(published) == 3 and any(n.startswith(NEW_COPY + "-helper.v1.") for n in published)   # person, laptop helper, new helper
    assert all((world.oh.shared / "slips" / (n + ".sig")).is_file() for n in published)

    # the joining machine installs the slips that came, starts up and the hooks, and says it is ready
    world.carry()
    jn.expect("these sentences to")   # the standing sentences are offered once; this run says no
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.")
    code_, out = jn.finish()
    assert code_ == 0, out
    flat = " ".join(out.split())
    assert (start.SAY_BACK_SENTENCE in flat and start.DECIDED_SENTENCE in flat and start.NOTE_SENTENCE in flat
            and "Create the file and add these sentences to" in flat and not (world.joiner_project / "CLAUDE.md").exists())
    kept = json.loads((world.jh.root / "join.json").read_text())   # the declined answers are kept in the state file
    assert [kept[k] for k, *_ in start.SENTENCES] == ["declined"] * len(start.SENTENCES)
    assert str(world.jh.copy) in out and "in tell mode" in out and "--stop" in out
    up_pid = start.up_pid(world.jh.copy)
    assert up_pid is not None and f"process id {up_pid}" in out
    settings = (world.joiner_project / hooks.SHARED_SETTINGS).read_text()   # the shared file: nothing of this laptop in it
    assert json.dumps(hooks.SHARED_CLAUDE_COMMAND)[1:-1] in settings and str(world.jh.copy) not in settings and "--mode" not in settings
    assert (world.joiner_project / hooks.LAUNCHER_PATH).is_file()
    kit = hooks.read_kit(world.joiner_project)
    assert kit["RELATE_COPY"] == str(world.jh.copy.resolve()) and kit["RELATE_MODE"] == "tell" and kit["RELATE_PERSON"] == "jonathan"
    assert " ".join(out.split()).count("Commit these files in") == 1   # the project has no committed shared files yet
    book, errors = copy_mod.load_slipbook(joiner_copy)
    assert errors == [] and book.current(NEW_COPY + "-helper") is not None
    assert book.current(OWNER_COPY + "-helper") is not None and book.current("jonathan").is_person
    assert PASSPHRASE not in out and not (world.jh.root / "join.json").read_text().count("PRIVATE")

    # the owner's running up takes the new slip in by itself (no restart): its own up is the one running
    assert start.up_pid(world.oh.copy) == owner_up_before

    # a helper write on the joining machine arrives on the owner's copy, an owner-side record on the joining copy
    add_agent(world.jh.copy, "joiner helper")
    add_agent(world.oh.copy, "owner helper")

    def both_arrived():
        world.carry()
        return (received_from(world.oh.copy, NEW_COPY) and received_from(world.jh.copy, OWNER_COPY))
    wait_for(both_arrived, "both records to arrive", timeout=120, step=1.0)
    assert "joiner helper" in json.dumps(received_from(world.oh.copy, NEW_COPY))
    assert "owner helper" in json.dumps(received_from(world.jh.copy, OWNER_COPY))

    # each command a second time changes nothing
    watched = lambda: {"owner slips": tree(world.oh.copy / "slips"), "owner shared slips": tree(world.oh.shared / "slips"),
                       "join.json": (world.oh.root / "join.json").read_bytes(),
                       "joiner slips": tree(world.jh.copy / "slips"), "joiner keys": tree(world.jh.copy / "keys"),
                       "joiner request": world.request_path(world.jh).read_bytes(),
                       "joiner join.json": (world.jh.root / "join.json").read_bytes(), "settings": settings,
                       "joiner copy.toml": (world.jh.copy / "copy.toml").read_bytes()}
    before = watched()
    again = world.invite()
    code_, out = again.finish(timeout=60)   # a prompt would hang here: nobody types
    assert code_ == 0 and "already admitted" in " ".join(out.split()) and "passphrase" not in out.lower(), out
    jn2 = world.join(code)
    code_, out = jn2.finish(timeout=120)
    assert code_ == 0 and "Ready." in out and "Started up" not in out and f"process id {up_pid}" in out, out
    assert "these sentences to" not in out and "(yes/no)" not in out and "Not asked" not in out   # the kept answers: no second question
    assert {k: v for k, v in json.loads((world.jh.root / "join.json").read_text()).items() if k in kept} == kept
    assert start.up_pid(world.jh.copy) == up_pid
    assert (world.joiner_project / hooks.SHARED_SETTINGS).read_text() == settings
    assert "Commit these files" not in out and "Installed the hooks" not in out
    assert watched() == before

    # join --stop stops this machine's up and nothing else
    decoy = subprocess.Popen(["sleep", "600"])
    try:
        code_, out = world.run(["--stop", "--home", str(world.jh.root)], world.joiner_project).finish(timeout=120)
        assert code_ == 0 and "stopped" in out, out
        assert start.pid_gone(up_pid) and start.up_pid(world.jh.copy) is None
        assert start.up_pid(world.oh.copy) is not None and decoy.poll() is None   # the owner's up and others are untouched
        code_, out = world.run(["--stop", "--home", str(world.jh.root)], world.joiner_project).finish(timeout=60)
        assert code_ == 0 and "not running" in out and decoy.poll() is None
    finally:
        decoy.terminate()
        decoy.wait(timeout=30)


# ---- the owner's confirmation ----------------------------------------------------------------------------

def test_a_no_admits_nothing(world):
    world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    key_id = world.plant_request(NEW_COPY, invite)
    answer_question(inv, key_id)
    inv.send("no")
    code, out = inv.finish(timeout=60)
    assert code == 1 and "Nothing was admitted" in out and "passphrase" not in out.lower()
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name]
    assert not [p for p in (world.oh.shared / "slips").glob("*") if NEW_COPY in p.name]
    assert json.loads((world.oh.root / "join.json").read_text())["invites"][NEW_COPY]["admitted"] is False


def test_anything_but_yes_or_y_admits_nothing(world):
    world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    world.plant_request(NEW_COPY, invite)
    answer_question(inv)
    inv.send("sure")
    code, out = inv.finish(timeout=60)
    assert code == 1 and "Nothing was admitted" in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name]


def test_a_request_whose_key_changes_between_the_question_and_the_answer_admits_nothing(world):
    world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    key_id = world.plant_request(NEW_COPY, invite)
    answer_question(inv, key_id)
    other_id = world.plant_request(NEW_COPY, invite)   # another key, same names, after the question
    assert other_id != key_id
    inv.send("yes")
    code, out = inv.finish(timeout=60)
    assert code == 1 and "changed while you were answering" in " ".join(out.split()) and "Owner key passphrase" not in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name]
    assert not [p for p in (world.oh.shared / "slips").glob("*") if NEW_COPY in p.name]


def test_a_request_for_another_invite_or_kinds_file_is_ignored_and_the_wait_goes_on(world):
    world.make_owner()
    inv = world.invite("--wait-seconds", "6")
    invite = world.code_of(inv).split(".")[4]
    world.plant_request(NEW_COPY, "0" * 16)
    code, out = inv.finish(timeout=60)
    assert code == 1 and "another invite" in out and "Stopped waiting" in out and "Does it?" not in out
    inv = world.invite("--wait-seconds", "6")
    world.plant_request(NEW_COPY, invite, kinds_sha256="1" * 64)
    code, out = inv.finish(timeout=60)
    assert code == 1 and "another kinds file" in out and "Does it?" not in out


def test_a_rerun_with_the_same_name_carries_on_with_the_same_code(world):
    world.make_owner()
    first = world.invite("--wait-seconds", "2")
    code = world.code_of(first)
    out = first.finish(timeout=60)[1]
    assert "`join invite --name jonathan-m2` again" in " ".join(out.split())
    saved = (world.oh.root / "join.json").read_bytes()
    second = world.invite("--wait-seconds", "2")
    assert world.code_of(second) == code
    second.finish(timeout=60)
    third = world.invite("--wait-seconds", "2", name=None)   # no name: the outstanding invite is carried on
    assert world.code_of(third) == code
    third.finish(timeout=60)
    assert (world.oh.root / "join.json").read_bytes() == saved


def test_the_default_name_is_the_person_m2_then_m3(world):
    world.make_owner()
    (world.oh.shared / "jonathan-m2.jsonl").write_text("")   # taken
    inv = world.invite("--wait-seconds", "2", name=None)
    inv.expect("Waiting for")
    assert ".jonathan-m3." in inv.seen
    inv.finish(timeout=60)


def test_a_default_name_that_would_be_too_long_stops_and_asks_for_name(world):
    world.make_owner()
    state = json.loads(world.oh.state.read_text())
    state["person"] = "p" * 23   # "<person>-m2" is then 26 characters
    world.oh.state.write_text(json.dumps(state))
    before = tree(world.oh.root)
    code, out = world.invite(name=None).finish(timeout=60)
    flat = " ".join(out.split())
    assert code == 1 and "too long" in flat and "--name NAME" in flat and "at most 23 characters" in flat, out
    assert tree(world.oh.root) == before


@pytest.mark.parametrize("how", ["jsonl", "request", "shared slip", "copy slip", "too long", "own copy", "bad chars"])
def test_a_name_in_use_or_too_long_stops_invite(world, how):
    world.make_owner()
    name = NEW_COPY
    if how == "jsonl":
        (world.oh.shared / f"{name}.jsonl").write_text("")
    elif how == "request":
        world.plant_request(name, "a" * 16)
    elif how == "shared slip":
        (world.oh.shared / "slips").mkdir()
        (world.oh.shared / "slips" / "x.v1.toml").write_text(f'helper = "{name}-helper"\nversion = 1\nallow = []\n')
    elif how == "copy slip":
        name = OWNER_COPY + "-helper"   # the owner's own helper's slip names it, and so does the copy's own name
        name = "jonathan"                   # the person's slip's name
    elif how == "too long":
        name = "jonathan-" + "x" * 15
        assert len(name) == 24
    elif how == "own copy":
        name = OWNER_COPY
    else:
        name = "Jonathan_M2"
    before = tree(world.oh.root)
    code, out = world.invite(name=name).finish(timeout=60)
    flat = " ".join(out.split())
    assert code == 1 and ("Nothing was made" in flat or "already used" in flat or "own copy" in flat), out
    if how == "too long":
        assert "at most 23 characters" in flat
    assert tree(world.oh.root) == before   # nothing written, no invite kept


# ---- the joining machine's checks ------------------------------------------------------------------------

def a_code(world, name=NEW_COPY, sha=KINDS_SHA, public=None):
    _private, other = keys.generate_keypair()
    return join.make_code(public or world.public or other, sha, name, "ab" * 8)


def test_a_wrong_kinds_sha_stops_join_before_anything_is_made(world):
    world.public = keys.generate_keypair()[1]
    code = a_code(world, sha="9" * 64)
    out_code, out = world.join(code).finish(timeout=60)
    assert out_code == 1 and "another version of All-Nighter" in " ".join(out.split()) and "new invite" in out and "same commit" not in out
    assert not world.jh.root.exists()


@pytest.mark.parametrize("damage", ["cut", "letter", "word"])
def test_a_damaged_code_stops_join_before_anything_is_made(world, damage):
    world.public = keys.generate_keypair()[1]
    code = a_code(world)
    bad = {"cut": code[:-9], "letter": code[:20] + ("A" if code[20] != "A" else "B") + code[21:],
           "word": "hello"}[damage]
    out_code, out = world.join(bad).finish(timeout=60)
    assert out_code == 1 and "Made the copy" not in out and not world.jh.root.exists()


def test_the_code_round_trips_and_holds_nothing_but_the_five_things():
    private, public = keys.generate_keypair()
    text = join.make_code(public, KINDS_SHA, "jonathan-m2", "0123456789abcdef")
    parts = text.split(".")
    assert parts[0] == "rj1" and parts[2] == KINDS_SHA and parts[3] == "jonathan-m2" and parts[4] == "0123456789abcdef"
    back = join.parse_code(text)
    assert back["owner_b64"] == keys.public_key_b64(public) and back["copy"] == "jonathan-m2"
    assert back["invite"] == "0123456789abcdef" and back["kinds_sha256"] == KINDS_SHA
    assert len(parts) == 6 and not any(s in text for s in (" ", "\n"))


def test_a_home_that_holds_a_copy_of_another_team_is_refused(world):
    world.public = keys.generate_keypair()[1]
    first = world.join(a_code(world), "--wait-seconds", "2")
    code, out = first.finish(timeout=60)
    assert code == 1 and "Made the copy" in out and "Stopped waiting" in out
    before = tree(world.jh.root)
    other_team = keys.generate_keypair()[1]
    code, out = world.join(a_code(world, public=other_team), "--wait-seconds", "2").finish(timeout=60)
    assert code == 1 and "different team" in " ".join(out.split())
    assert tree(world.jh.root) == before
    code, out = world.join(a_code(world, name="jonathan-m3"), "--wait-seconds", "2").finish(timeout=60)   # same team, another name
    assert code == 1 and "holds the copy 'jonathan-m2'" in " ".join(out.split())
    assert tree(world.jh.root) == before


def test_the_joining_machine_never_makes_or_holds_an_owner_key(world):
    world.public = keys.generate_keypair()[1]
    code, out = world.join(a_code(world), "--wait-seconds", "2").finish(timeout=60)
    assert code == 1
    assert not [p for p in world.jh.root.rglob("*") if p.name in ("owner.key",) or p.suffix == ".key" and p.parent.name != "keys"]
    assert sorted(p.name for p in (world.jh.copy / "keys").glob("*")) == [NEW_COPY + "-helper.key"]
    assert (world.jh.copy / "owner.pub").read_text().strip() == keys.public_key_b64(world.public)


def test_a_slip_signed_by_another_owner_is_never_installed(world):
    world.public = keys.generate_keypair()[1]
    jn = world.join(a_code(world), "--wait-seconds", "9")
    jn.expect("Tell the owner this machine's key id: ")
    request = json.loads(world.request_path(world.jh).read_text())
    stranger, _pub = keys.generate_keypair()[0], None
    text = start.helper_slip_text(NEW_COPY + "-helper", request["key"], NEW_COPY, hooks.SLIP_LINES)
    sig = keys.sign(stranger, text)
    folder = world.jh.shared / "slips"
    name = f"{NEW_COPY}-helper.v1.{hashlib.sha256(text).hexdigest()[:12]}.toml"
    join.atomic_write(folder / (name + ".sig"), (sig + "\n").encode())
    join.atomic_write(folder / name, text)
    code, out = jn.finish(timeout=90)
    flat = " ".join(out.split())
    assert code == 1 and out.count(f"slip file {name} in the shared folder was not taken in") == 1, out
    assert "Stopped waiting for the owner's slip" in flat and "Ready." not in out
    assert list((world.jh.copy / "slips").glob("*")) == []
    assert start.up_pid(world.jh.copy) is None


# ---- no test reaches the person's own folders ------------------------------------------------------------

def test_the_default_home_and_default_key_land_in_a_temporary_folder(world, home_is_a_temporary_folder):
    tmp = home_is_a_temporary_folder
    assert Path.home() == tmp and os.path.expanduser("~") == str(tmp)
    assert tmp.name.startswith("join-test-home-") and tmp.parent == Path("/tmp").resolve()
    assert start.default_home(world.joiner_project).is_relative_to(tmp)
    assert Path("~/.config/relate-hackathon/owner.key").expanduser().is_relative_to(tmp)
    # the real script, given no --home, under the run's fake home: the home it names is inside that folder
    code, out = world.run(["--stop"], world.joiner_project).finish(timeout=60)
    flat = " ".join(out.split())
    assert code == 1 and str(world.fake_home) in flat and "nothing was started with this --home" in flat, out
    assert not (world.fake_home / ".config").exists()


def test_a_clone_that_already_has_the_committed_shared_files_gets_only_its_kit_file(tmp_path):
    """join's hooks step (`start.hooks_in_place`, then `start.install_hooks`) on a second machine's clone."""
    def git(*a, cwd):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", *a], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    (copy_dir / "copy.toml").write_text('name = "jonathan-m2"\n')
    other = tmp_path / "other-copy"
    other.mkdir()
    (other / "copy.toml").write_text('name = "owner-m1"\n')
    first = tmp_path / "first-machine"
    first.mkdir()
    git("init", "-q", "-b", "main", cwd=first)
    (first / "a.txt").write_text("a\n")
    git("add", ".", cwd=first)
    git("commit", "-q", "-m", "one", cwd=first)
    start.install_hooks(first, other, "owner", "tell")   # the first machine's install, committed
    git("add", "-A", cwd=first)
    git("commit", "-q", "-m", "hooks", cwd=first)
    clone = tmp_path / "clone"
    git("clone", "-q", str(first), str(clone), cwd=tmp_path)
    committed = {rel: (clone / rel).read_bytes() for rel in (hooks.LAUNCHER_PATH, hooks.SHARED_SETTINGS)}
    assert not start.hooks_in_place(clone, copy_dir, "jonathan", "tell")   # no kit file in this clone yet
    assert start.install_hooks(clone, copy_dir, "jonathan", "tell") == []   # no shared file written or changed
    assert {rel: (clone / rel).read_bytes() for rel in committed} == committed
    assert git("status", "--porcelain", cwd=clone).strip() == ""
    kit = hooks.read_kit(clone)
    assert kit["RELATE_COPY"] == str(copy_dir.resolve()) and kit["RELATE_PERSON"] == "jonathan"
    assert start.hooks_in_place(clone, copy_dir, "jonathan", "tell")
    assert start.commit_note(clone, []) == []   # so nothing is said about committing


JOIN_MISMATCH = ("do not match this code and this run's switches (they have fewer moments than this laptop's switches want, or more), "
                 "so only this clone's kit file was written")


def test_join_never_changes_committed_hook_files_that_are_older_than_the_code(tmp_path, capsys, monkeypatch):
    """join's hooks step on a clone whose committed files lack a moment added since (SessionEnd): only the kit
    file is written, one line says the owner's next `start` updates the files; missing files are still written."""
    import json as _json
    from gatekeeper import join as join_mod

    def git(*a, cwd):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", *a], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    (copy_dir / "copy.toml").write_text('name = "jonathan-m2"\n')
    other = tmp_path / "other-copy"
    other.mkdir()
    (other / "copy.toml").write_text('name = "owner-m1"\n')
    first = tmp_path / "first-machine"
    first.mkdir()
    git("init", "-q", "-b", "main", cwd=first)
    (first / "a.txt").write_text("a\n")
    git("add", ".", cwd=first)
    git("commit", "-q", "-m", "one", cwd=first)
    start.install_hooks(first, other, "owner", "tell")
    settings = first / hooks.SHARED_SETTINGS   # the old event set: no SessionEnd entry
    data = _json.loads(settings.read_text())
    data["hooks"].pop("SessionEnd")
    settings.write_text(_json.dumps(data, indent=2) + "\n")
    git("add", "-A", cwd=first)
    git("commit", "-q", "-m", "hooks, before SessionEnd", cwd=first)
    clone = tmp_path / "clone"
    git("clone", "-q", str(first), str(clone), cwd=tmp_path)
    committed = {rel: (clone / rel).read_bytes() for rel in (hooks.LAUNCHER_PATH, hooks.SHARED_SETTINGS)}
    capsys.readouterr()
    join_mod.join_hooks(clone, copy_dir, "jonathan", "tell")
    out = capsys.readouterr().out
    assert {rel: (clone / rel).read_bytes() for rel in committed} == committed   # not touched
    assert git("status", "--porcelain", cwd=clone).strip() == ""
    assert hooks.read_kit(clone)["RELATE_PERSON"] == "jonathan"
    assert JOIN_MISMATCH in out
    assert "Commit these files" not in out
    # a clone with no shared files at all gets them written, with the note
    bare = tmp_path / "bare"
    bare.mkdir()
    git("init", "-q", "-b", "main", cwd=bare)
    (bare / "a.txt").write_text("a\n")
    git("add", ".", cwd=bare)
    git("commit", "-q", "-m", "one", cwd=bare)
    join_mod.join_hooks(bare, copy_dir, "jonathan", "tell")
    out = capsys.readouterr().out
    assert (bare / hooks.LAUNCHER_PATH).is_file() and hooks.shared_current(bare, hooks.SHARED_SETTINGS, False)
    assert "Commit these files" in out


def test_join_says_the_same_line_when_the_committed_files_have_more_moments_than_this_laptops_switches_want(tmp_path, capsys, monkeypatch, wake_off):
    """The owner ran `start` with `wake` on (the files hold Stop and the waiting entries); this laptop's switches are off."""
    from gatekeeper import join as join_mod

    def git(*a, cwd):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", *a], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    (copy_dir / "copy.toml").write_text('name = "jonathan-m2"\n')
    other = tmp_path / "other-copy"
    other.mkdir()
    (other / "copy.toml").write_text('name = "owner-m1"\n')
    first = tmp_path / "first-machine"
    first.mkdir()
    git("init", "-q", "-b", "main", cwd=first)
    (first / "a.txt").write_text("a\n")
    git("add", ".", cwd=first)
    git("commit", "-q", "-m", "one", cwd=first)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    start.install_hooks(first, other, "owner", "tell")
    git("add", "-A", cwd=first)
    git("commit", "-q", "-m", "hooks, wake on", cwd=first)
    assert "Stop" in json.loads((first / hooks.SHARED_SETTINGS).read_text())["hooks"]
    clone = tmp_path / "clone"
    git("clone", "-q", str(first), str(clone), cwd=tmp_path)
    committed = {rel: (clone / rel).read_bytes() for rel in (hooks.LAUNCHER_PATH, hooks.SHARED_SETTINGS)}
    monkeypatch.delenv("RELATE_SWITCHES_ON")
    capsys.readouterr()
    join_mod.join_hooks(clone, copy_dir, "jonathan", "tell")
    out = capsys.readouterr().out
    assert {rel: (clone / rel).read_bytes() for rel in committed} == committed
    assert JOIN_MISMATCH in out
    assert "next `start` run with these switches rewrites the committed files" in out
    # the docs say the same, both ways
    assert "The files depend on the switches the person who ran `start` had on" in (REPO / "docs" / "hooks.md").read_text()
    assert "so two people who run `start` with different switches each find the committed files not current and each rewrite them" in (REPO / "docs" / "hooks.md").read_text()
    assert "fewer moments than this laptop's switches want, or more" in (REPO / "docs" / "join.md").read_text()


def test_an_invite_made_in_the_app_without_a_login_is_finished_with_join_invite_name_when_the_request_is_already_there(world):
    from gatekeeper import invites
    world.make_owner()
    made = invites.make(world.oh.root, NEW_COPY)
    assert made["line"] == f"{join.script_line()} {made['code']}" and "--github" not in made["line"]
    jn = world.join(made["code"])
    jn.expect("Waiting for the owner to admit")
    request = json.loads(world.request_path(world.jh).read_text())
    world.carry()
    assert [(d["name"], d["status"], d["key_id"]) for d in invites.state(world.oh.root)] == [(NEW_COPY, "asked", request["key_id"])]
    inv = world.invite()   # the request is there: it is read, not waited for
    answer_question(inv, request["key_id"])
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish()
    assert code_ == 0 and PASSPHRASE not in out, out
    book, errors = copy_mod.load_slipbook(Copy.open(world.oh.copy))
    assert errors == [] and book.current(NEW_COPY + "-helper") is not None
    assert [d["status"] for d in invites.state(world.oh.root)] == ["admitted"]
    world.carry()
    jn.expect("these sentences to")
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.")
    assert jn.finish()[0] == 0


def test_start_and_join_notes_tell_the_person_to_push_the_files_too(tmp_path, capsys, wake_off):
    """The note both `start` (hooks_step) and `join` (join_hooks) show is start.commit_note: it says to push as well."""
    from gatekeeper import join as join_mod

    def git(*a, cwd):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e.com", *a], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    (copy_dir / "copy.toml").write_text('name = "emma-m2"\n')
    bare = tmp_path / "clipboard"
    bare.mkdir()
    git("init", "-q", "-b", "main", cwd=bare)
    (bare / "a.txt").write_text("a\n")
    git("add", ".", cwd=bare)
    git("commit", "-q", "-m", "one", cwd=bare)
    capsys.readouterr()
    join_mod.join_hooks(bare, copy_dir, "emma", "tell")
    flat = " ".join(capsys.readouterr().out.split())
    assert flat.count("The files must reach the remote's default branch (for example main) too: a working folder Claude Code makes with --worktree starts from it") == 1
    assert "Commit these files in" in flat and "Nothing is committed for you." in flat
    note = start.commit_note(bare, [hooks.LAUNCHER_PATH])   # start's own run says the same, from the same function
    assert len(note) == 1 and "The files must reach the remote's default branch" in note[0]


def test_a_join_request_is_written_in_one_step_by_a_temporary_file_in_its_folder(tmp_path, monkeypatch):
    """What a waiting `join invite` can see: the request path holds nothing, or the whole request; the whole request is
    in a temporary file in the same folder when `os.replace` puts it in place."""
    folder = tmp_path / "shared" / "joins"
    path = folder / "m2.json"
    data = json.dumps({"copy": "m2", "key": "k" * 40}).encode()
    seen = []
    real = os.replace

    def watching(src, dst):
        seen.append((Path(src).parent, Path(src).read_bytes(), Path(dst), Path(dst).exists()))
        real(src, dst)
    monkeypatch.setattr(os, "replace", watching)
    join.atomic_write(path, data)
    assert seen == [(folder, data, path, False)]
    assert path.read_bytes() == data and [p.name for p in folder.iterdir()] == ["m2.json"]
    seen.clear()
    join.atomic_write(path, data + b" ")   # a rewrite is one replace of a whole file too, never a write into the request itself
    assert seen == [(folder, data + b" ", path, True)] and path.read_bytes() == data + b" "


def test_no_code_writes_into_a_join_request_except_by_atomic_write():
    root = Path(join.__file__).parent
    for name in ("join.py", "invitecodes.py", "invites.py"):
        for n, line in enumerate((root / name).read_text().splitlines(), 1):
            if "requests" in line:
                assert not re.search(r"write_(text|bytes)|open\(|\.touch|shutil\.", line), f"{name}:{n} writes a request by itself: {line}"
