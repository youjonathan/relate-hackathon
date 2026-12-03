"""`start` (docs/start.md): the one command from a finished `./setup` to the kit running for a person.

Every run here is the real `start` script under a pseudo-terminal, in temporary folders: a temporary
git repo with a second working folder as "the project", a temporary --home, a temporary --key and
--no-open. The test types the owner key's passphrase on the terminal. The person's passkey is a
software passkey (`passkeys.SoftwarePasskey`) posted to the page server the way the page posts it,
so these tests show the command's steps work, not that a real passkey protects anyone. Every process
a test starts is stopped by its process id."""

import hashlib
import http.client
import json
import os
import pty
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from conftest import unsigned_team_kinds
from gatekeeper import client, copy as copy_mod, hooks, keys, passkeys, slips, start
from gatekeeper.copy import Copy

REPO = Path(__file__).resolve().parent.parent
START = REPO / "start"
PASSPHRASE = "test passphrase for start"
PERSON = "maya"
SETTINGS = Path(".claude") / "settings.local.json"
ENV = {**os.environ, "DO_NOT_TRACK": "1"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Run:
    """One `start` run under a pseudo-terminal; what the person would see and type."""

    def __init__(self, argv, cwd, home_dir):
        env = {**ENV, "HOME": str(home_dir)}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:  # the child: the real script, as a person types it
            try:
                os.chdir(cwd)
                os.execve(str(START), [str(START), *argv], env)
            finally:
                os._exit(127)
        self.seen = ""
        self.mark = 0
        self.eof = False
        self.code = None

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
        _, status = os.waitpid(self.pid, 0)
        self.code = os.waitstatus_to_exitcode(status)
        os.close(self.fd)
        self.pid = None
        return self.code, self.seen

    def abandon(self):
        if self.pid is not None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.kill(self.pid, sig)
                except ProcessLookupError:
                    break
                time.sleep(0.3)
            with __import__("contextlib").suppress(ChildProcessError, OSError):
                os.waitpid(self.pid, 0)
            with __import__("contextlib").suppress(OSError):
                os.close(self.fd)
            self.pid = None


class World:
    """A project (a git repo with a second working folder), an owner key folder, a home and a port."""

    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="start-test-", dir="/tmp")).resolve()
        self.project = self.base / "project"
        self.second = self.base / "project-second"
        self.project.mkdir()
        git = lambda *a, cwd=self.project: subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=cwd, check=True,
            capture_output=True)
        git("init", "-q", "-b", "main")
        (self.project / "README.txt").write_text("a project\n")
        git("add", "README.txt")
        git("commit", "-q", "-m", "first")
        git("worktree", "add", "-q", str(self.second), "-b", "second")
        self.fake_home = self.base / "fakehome"
        self.fake_home.mkdir()
        self.key = self.base / "owner" / "owner.key"
        self.home = self.base / "kit"
        self.port = free_port()
        self.copy_dir = self.home / "copy"
        self.runs = []
        self.decoys = []

    @property
    def args(self):
        return ["--person", PERSON, "--key", str(self.key), "--home", str(self.home), "--port", str(self.port),
                "--no-open"]

    def run(self, extra=(), args=None):
        r = Run((args if args is not None else self.args) + list(extra), self.project, self.fake_home)
        self.runs.append(r)
        return r

    def make_owner_key(self, passphrase=PASSPHRASE):
        self.key.parent.mkdir(parents=True, exist_ok=True)
        private, public = keys.generate_keypair()
        keys.save_private_key(private, self.key, passphrase)
        keys.save_public_key(public, self.key.parent / "owner.pub")

    def post(self, path, body, method="POST"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        data = b"" if body is None else json.dumps(body).encode()
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", f"localhost:{self.port}")
        c.putheader("Origin", f"http://localhost:{self.port}")
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(data)))
        c.endheaders()
        c.send(data)
        r = c.getresponse()
        out = json.loads(r.read().decode())
        c.close()
        return r.status, out

    def get(self, path):
        return self.post(path, None, method="GET")

    def admit(self, passkey):
        """What the page does when the person makes a passkey: post the request."""
        status, answer = self.post("/api/admission", {
            "name": PERSON, "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
            "credential": passkeys.b64u_encode(passkey.credential_id),
            "origin": f"http://localhost:{self.port}"})
        assert status == 200, answer
        return answer

    def pids(self):
        out = {}
        for label, path in (("page", self.home / "pageserver.json"), ("up", self.copy_dir / "state.json")):
            try:
                data = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if data.get("up") is True:
                out[label] = data["pid"]
        return out

    def cleanup(self):
        for r in self.runs:
            r.abandon()
        # stop what the command started, by process id and only after the same check the command makes
        home = start.Home(self.home)
        for pid in (start.page_pid(home), start.up_pid(home.copy)):
            if pid is not None:
                os.kill(pid, signal.SIGTERM)
        for d in self.decoys:
            if d.poll() is None:
                d.terminate()
                d.wait(timeout=30)
        end = time.monotonic() + 60
        for pid in self.pids().values():
            while time.monotonic() < end and not start.pid_gone(pid):
                time.sleep(0.2)
        subprocess.run(["git", "-C", str(self.project), "worktree", "prune"], capture_output=True)
        shutil.rmtree(self.base, ignore_errors=True)


@pytest.fixture
def world():
    w = World()
    try:
        yield w
    finally:
        w.cleanup()


def tree(root: Path) -> dict:
    """Every file under root and its bytes' hash: to show that a run changed nothing."""
    out = {}
    for p in sorted(root.rglob("*")) if root.exists() else []:
        if p.is_file() and not p.is_socket():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def first_run(world, passkey):
    """Type through a first run: the owner key's passphrase twice, the passkey made on the page,
    "yes" to the fingerprint, the passphrase once more for the slips. Returns the output."""
    r = world.run()
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("Waiting for it.")
    world.admit(passkey)
    r.expect("Does the page show the same fingerprint? (yes/no)")
    assert passkeys.key_fingerprint(passkey.public_key_spki_der) in r.seen
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    return out


def closing(output: str) -> str:
    return output[output.index("Ready. The kit is running"):]


# ---- the pieces that need no running processes ----------------------------------------------------

def test_the_script_runs_from_any_folder_and_the_default_home_is_outside_the_project(tmp_path):
    out = subprocess.run([str(START), "--help"], cwd=tmp_path, env=ENV, capture_output=True, text=True)
    assert out.returncode == 0 and "--no-open" in out.stdout and "--stop" in out.stdout
    project = tmp_path / "my project"
    home = start.default_home(project)
    assert home.parent == Path.home() / ".local" / "share" / "relate-hackathon"
    assert home.name == "my-project-" + hashlib.sha256(str(project).encode()).hexdigest()[:8]
    assert start.default_home(tmp_path / "other" / "my project") != home


def test_person_names_must_fit_a_slip_and_a_copy_name():
    assert start.check_person("maya") == "maya"
    assert start.check_person("a" * start.PERSON_MAX)
    for bad in ("Maya", "owner", "1maya", "ma ya", "a" * (start.PERSON_MAX + 1), ""):
        with pytest.raises(start.StartError):
            start.check_person(bad)
    assert len("a" * start.PERSON_MAX + start.COPY_SUFFIX) <= 30


def test_a_bad_person_name_stops_before_anything_is_made(world):
    r = world.run(args=["--person", "Maya", "--key", str(world.key), "--home", str(world.home), "--no-open"])
    code, out = r.finish()
    assert code == 1 and "is not a name this can use" in out
    assert not world.home.exists() and not world.key.parent.exists()


def test_a_key_with_no_passphrase_is_refused_and_nothing_is_made(world):
    world.key.parent.mkdir()
    private, public = keys.generate_keypair()
    keys.save_private_key(private, world.key)  # no passphrase
    keys.save_public_key(public, world.key.parent / "owner.pub")
    before = tree(world.key.parent)
    code, out = world.run().finish()
    assert code == 1
    assert "has no passphrase" in out and "never uses a key like that" in out
    assert "--key a new path" in out.replace("give --key", "--key a").replace("\n", " ") or "give --key a new path" in out.replace("\n", " ")
    assert tree(world.key.parent) == before   # the old key is not moved, rewritten or deleted
    assert not world.home.exists()


def test_a_copy_made_with_other_kinds_is_refused_and_nothing_is_changed(world):
    world.make_owner_key()
    copy_mod.init_copy(world.copy_dir, f"{PERSON}-laptop", world.key.parent / "owner.pub", unsigned_team_kinds())
    before = tree(world.home)
    code, out = world.run().finish()
    assert code == 1
    flat = " ".join(out.split())
    assert "older kinds file" in flat and "new --home" in flat and "Nothing was changed" in flat
    assert tree(world.home) == before and not (world.home / "start.json").exists()
    assert world.pids() == {}


# ---- a full first run, "ready", twice, stop, restart ----------------------------------------------------------

def test_first_run_ready_to_sign_then_run_twice_stop_and_restart(world):
    passkey = passkeys.SoftwarePasskey()
    out = first_run(world, passkey)
    port, origin = world.port, f"http://localhost:{world.port}"

    # -- what the first run made --
    state = json.loads((world.home / "start.json").read_text())
    assert state["project"] == str(world.project) and state["person"] == PERSON
    assert state["copy"] == "maya-laptop" and state["helper"] == "maya-laptop-helper"
    assert state["port"] == port and state["key"] == str(world.key) and state["mode"] == "tell"
    assert PASSPHRASE not in json.dumps(state) and PASSPHRASE not in out
    assert keys.is_encrypted(world.key)
    team_sha = hashlib.sha256((REPO / "kinds" / "team.toml").read_bytes()).hexdigest()
    assert f'kinds_sha256 = "{team_sha}"' in (world.copy_dir / "copy.toml").read_text()
    assert (world.home / "shared").is_dir() and (world.home / "logs" / "up.log").exists()
    copy = Copy.open(world.copy_dir)
    book, errors = copy_mod.load_slipbook(copy)
    assert errors == []
    person_slip, helper_slip = book.current(PERSON), book.current("maya-laptop-helper")
    assert person_slip.is_person and person_slip.copy == "maya-laptop"
    assert person_slip.origin == origin
    assert person_slip.passkey == passkeys.b64u_encode(passkey.public_key_spki_der)
    assert not helper_slip.is_person and helper_slip.copy == "maya-laptop" and helper_slip.key is not None
    assert {g.line() for g in helper_slip.grants} == start.canonical_lines(hooks.SLIP_LINES, copy.kinds)
    assert (copy.keys_dir / "maya-laptop-helper.key").exists() and (copy.keys_dir / f"{PERSON}.key").exists()

    # -- what is running --
    pids = world.pids()
    assert set(pids) == {"page", "up"}
    assert client.call(world.copy_dir, {"op": "ping"}, timeout=30) == {"ok": True, "pong": True, "copy": "maya-laptop"}
    assert world.get("/api/changes")[0] == 200
    assert start.command_of(pids["up"]).count("gatekeeper up") == 1
    for folder in (world.project, world.second):
        text = (folder / SETTINGS).read_text()
        assert "gatekeeper.hooks run" in text and "--mode tell" in text and str(world.copy_dir) in text
        assert f"--person {PERSON}" in text
    words = closing(out)
    for part in (f"{origin}/", f"process id {pids['up']}", f"process id {pids['page']}", str(world.copy_dir),
                 "2 of 2 working folders", "in tell mode", "--stop", "gatekeeper.hooks claim", "PART_ID",
                 "recorded only after it has taken a task", "run the same command again"):
        assert part in words, part
    assert str(world.copy_dir) in words.split("claim", 1)[1]

    # -- ready: the first version of an idea, drafted and signed through the page server's routes --
    status, draft = world.post("/api/drafts", {"idea_title": "Shift Match", "sentence": "Volunteers sign up in an app",
                                                "reason": "", "add": ["Calendar view", "Google sign-in"]})
    assert status == 201, draft
    status, shown = world.post(f"/api/drafts/{draft['id']}/challenge", {})
    assert status == 200, shown
    status, signed = world.post(f"/api/drafts/{draft['id']}/sign", {
        "statement": shown["statement"],
        "assertion": passkey.assertion(shown["statement"].encode("utf-8"), origin)})
    assert status == 200 and signed["outcome"] == "accepted", signed
    changes = start.wait_until(lambda: world.get("/api/changes")[1]["changes"], 60)
    assert [c["signer"] for c in changes] == [PERSON] and changes[0]["id"] == draft["id"]

    # -- a second run asks nothing and changes nothing --
    watched = [world.home / "start.json", world.copy_dir / "copy.toml", world.copy_dir / "kinds.toml",
               world.project / SETTINGS, world.second / SETTINGS, world.home / "pageserver.json"]
    before_files = {str(p): p.read_bytes() for p in watched}
    before_slips = tree(world.copy_dir / "slips")
    before_keys = tree(copy.keys_dir)
    before_key = tree(world.key.parent)
    r = world.run()
    code, again = r.finish(timeout=90)   # a prompt would hang here: nobody types
    assert code == 0, again
    assert "passphrase" not in again.lower() and "Started" not in again and "Signed" not in again
    assert closing(again) == words
    assert world.pids() == pids
    assert {str(p): p.read_bytes() for p in watched} == before_files
    assert tree(world.copy_dir / "slips") == before_slips and tree(copy.keys_dir) == before_keys
    assert tree(world.key.parent) == before_key

    # -- --stop stops both and only them --
    decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    world.decoys.append(decoy)
    code, stopped = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=120)
    assert code == 0, stopped
    assert start.pid_gone(pids["page"]) and start.pid_gone(pids["up"])
    assert decoy.poll() is None
    assert json.loads((world.copy_dir / "state.json").read_text())["up"] is False
    assert json.loads((world.home / "pageserver.json").read_text())["up"] is False
    with pytest.raises(client.GatekeeperDown):
        client.call(world.copy_dir, {"op": "ping"}, timeout=5)
    # stopping again says there is nothing to stop and kills nothing
    code, again_stop = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=60)
    assert code == 0 and "not running" in again_stop and decoy.poll() is None

    # -- the saved port taken by something else: a plain line, nothing started --
    blocker = socket.socket()
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", port))
    blocker.listen()
    try:
        code, refused = world.run(args=["--home", str(world.home), "--key", str(world.key)]).finish(timeout=60)
        flat = " ".join(refused.split())
        assert code == 1 and f"Port {port} is taken by something else" in flat and "nothing was changed" in flat
        assert world.pids() == {}
    finally:
        blocker.close()

    # -- after a restart of the laptop (nothing running): up and the page server start again, nothing is asked --
    code, restarted = world.run(args=["--home", str(world.home)]).finish(timeout=180)
    assert code == 0, restarted
    assert "passphrase" not in restarted.lower() and "Started the page server" in restarted and "Started up" in restarted
    new = world.pids()
    assert set(new) == {"page", "up"} and new["up"] != pids["up"] and new["page"] != pids["page"]
    assert f"{origin}/" in restarted and f"process id {new['up']}" in restarted
    assert world.get("/api/changes")[1]["changes"][0]["id"] == draft["id"]   # the signed version is still there
    assert {str(p): p.read_bytes() for p in (world.home / "start.json", world.project / SETTINGS)} == {
        str(p): before_files[str(p)] for p in (world.home / "start.json", world.project / SETTINGS)}


# ---- a "no" to the fingerprint ---------------------------------------------------------------------------------

def test_no_to_the_fingerprint_admits_nothing(world):
    world.make_owner_key()
    passkey = passkeys.SoftwarePasskey()
    r = world.run()
    r.expect("Waiting for it.")
    world.admit(passkey)
    r.expect("Does the page show the same fingerprint? (yes/no)")
    r.send("no")
    code, out = r.finish()
    flat = " ".join(out.split())
    assert code == 1 and "Nothing was admitted" in flat and "is not the same" in flat
    assert "Owner key passphrase" not in out
    copy = Copy.open(world.copy_dir)
    assert list(copy.slips_dir.iterdir()) == []   # no slip of any kind
    assert not (copy.keys_dir / f"{PERSON}.key").exists()
    assert world.pids().get("up") is None and not (world.home / "logs" / "up.log").exists()
    code, stopped = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=60)
    assert code == 0 and "The page server: stopped" in stopped and "up: not running" in stopped


def test_a_wrong_passphrase_signs_nothing_and_the_next_run_carries_on(world):
    world.make_owner_key()
    passkey = passkeys.SoftwarePasskey()
    r = world.run()
    r.expect("Waiting for it.")
    world.admit(passkey)
    r.expect("(yes/no)")
    r.send("yes")
    for _ in range(3):
        r.expect("Owner key passphrase")
        r.send("not the passphrase")
    code, out = r.finish()
    assert code == 1 and "wrong three times" in out and "nothing was signed" in out
    assert list(Copy.open(world.copy_dir).slips_dir.iterdir()) == []
    assert world.pids().get("up") is None
    # the next run finds the request already there and carries on from the fingerprint
    r2 = world.run()
    r2.expect("(yes/no)")
    r2.send("yes")
    r2.expect("Owner key passphrase")
    r2.send(PASSPHRASE)
    code, out2 = r2.finish()
    assert code == 0, out2
    assert set(world.pids()) == {"page", "up"}
