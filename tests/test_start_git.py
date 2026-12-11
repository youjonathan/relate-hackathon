"""`start --share git` (docs/start.md, docs/sync.md "Git mode"): the team's plan travels on `all-nighter/records/<copy>`
branches of the project's own repository.

Every run here is the real `start` script under a pseudo-terminal, in temporary folders: a project that is a
git repo whose `origin` is a local bare repository (`file://...`, the stand-in for GitHub; never the network),
a temporary HOME, a temporary --home, a temporary --key, a free port (never 8770) and --no-open. The owner
key's passphrase is typed on the terminal and the person's passkey is a software passkey, as in
`tests/test_start.py`. Every process a test starts is stopped by its process id."""

import contextlib
import http.client
import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import githubkeys, passkeys, start

REPO = Path(__file__).resolve().parent.parent
START = REPO / "start"
PASSPHRASE = "test passphrase for start git"
PERSON = "maya"
OWNER_COPY = "maya-laptop"
ENV = {**os.environ, "DO_NOT_TRACK": "1"}
SAY_BACK = ("When the hooks tell you about a signed change, record in one line, with the say-back command "
            "they name, what the change means for your task.")
PREFIX = "all-nighter/records/"   # the branches of a new team
TEST_FOLDERS = []   # every World's folder of this run, for the check at the end of the module


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert port != 8770
    return port


def git(*args, cwd=None, git_dir=None, **kw):
    base = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    if git_dir is not None:
        base += ["--git-dir", str(git_dir)]
    return subprocess.run([*base, *args], cwd=cwd, check=True, capture_output=True, text=True, **kw)


NEEDS_PTY = "needs a pseudo-terminal (pty) to type the passphrase, which Windows does not have; tests/test_win_startjoin.py runs start and join there"


class Run:
    """One run of a script (`start` or `join`) under a pseudo-terminal; what the person would see and type."""

    def __init__(self, script, argv, cwd, home_dir):
        env = {**ENV, "HOME": str(home_dir), "RELATE_NO_BROWSER": "1"}
        if os.name == "nt":
            pytest.skip(NEEDS_PTY)
        import pty   # POSIX only: the pseudo-terminal that carries the passphrase prompt
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(script), [str(script), *argv], env)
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

    def flat(self):
        return " ".join(self.seen.split())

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

    def abandon(self):
        """Stop the run by its process id and reap it (the terminal's master side is closed first: on macOS a
        child whose output nobody reads cannot finish exiting until it is)."""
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
    """(process id, command) of every process, by `ps`, whose command names one of `folders` (the tests'
    own random folder names, never a pattern that could match another session's processes)."""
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


def stop_all_naming(folders):
    """Stop, by process id, every process whose command names one of the folders: TERM, then KILL for one
    still there after 20 seconds."""
    end = time.monotonic() + 20
    sent = set()
    while True:
        left = processes_naming(folders)
        if not left:
            return
        for pid, _cmd in left:
            if pid not in sent or time.monotonic() > end:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGTERM if time.monotonic() <= end else signal.SIGKILL)
                sent.add(pid)
        if time.monotonic() > end + 20:
            return
        time.sleep(0.3)


class World:
    """A project (a git repo whose `origin` is a local bare repository), an owner key folder, a home, a port."""

    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="start-git-test-", dir=None if os.name == "nt" else "/tmp")).resolve()
        TEST_FOLDERS.append(self.base)
        self.remote = self.base / "remote.git"
        self.url = f"file://{self.remote}"
        git("init", "--bare", "-q", "-b", "main", str(self.remote))
        self.project = self.base / "project"
        self.project.mkdir()
        git("init", "-q", "-b", "main", cwd=self.project)
        (self.project / "README.txt").write_text("a project\n")
        (self.project / "CLAUDE.md").write_text("# Notes\n\n" + SAY_BACK + "\n")   # no say-back question
        git("add", "README.txt", cwd=self.project)
        git("commit", "-q", "-m", "first", cwd=self.project)
        git("remote", "add", "origin", self.url, cwd=self.project)
        git("push", "-q", "origin", "main", cwd=self.project)
        self.fake_home = self.base / "fakehome"
        self.fake_home.mkdir()
        self.key = self.base / "owner" / "owner.key"
        self.home = self.base / "kit"
        self.copy_dir = self.home / "copy"
        self.port = free_port()
        self.runs = []
        self.decoys = []

    @property
    def args(self):
        return ["--person", PERSON, "--key", str(self.key), "--home", str(self.home), "--port", str(self.port),
                "--no-open", "--share", "git"]

    def run(self, extra=(), args=None, cwd=None, script=START):
        r = Run(script, (args if args is not None else self.args) + list(extra), cwd or self.project, self.fake_home)
        self.runs.append(r)
        return r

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

    def admit(self, passkey):
        status, answer = self.post("/api/admission", {
            "name": PERSON, "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
            "credential": passkeys.b64u_encode(passkey.credential_id),
            "origin": f"http://localhost:{self.port}"})
        assert status == 200, answer

    def first_run(self, passkey, extra=()):
        """Type through a first run: the owner key's passphrase twice, the passkey made on the page, "yes" to
        the fingerprint, the passphrase once more for the slips, "no" to the standing sentences. Returns the output."""
        r = self.run(extra)
        r.expect("New passphrase for the owner key:")
        r.send(PASSPHRASE)
        r.expect("Same passphrase again:")
        r.send(PASSPHRASE)
        r.expect("Waiting for it.")
        self.admit(passkey)
        r.expect("Does the page show the same fingerprint? (yes/no)")
        r.send("yes")
        r.expect("Owner key passphrase")
        r.send(PASSPHRASE)
        r.expect("Add these sentences to")   # the project's research-note and decision sentences are asked about once
        r.expect("(yes/no)")
        r.send("no")
        code, out = r.finish(timeout=240)
        assert code == 0, out
        return out

    def branches(self):
        """`<copy>` -> commit id of each records branch on the remote."""
        out = git("for-each-ref", "--format=%(refname:lstrip=4) %(objectname)", f"refs/heads/{PREFIX}", git_dir=self.remote).stdout
        return dict(line.split() for line in out.splitlines())

    def branch_files(self, copy):
        out = git("ls-tree", "-r", "--name-only", f"refs/heads/{PREFIX}{copy}", git_dir=self.remote).stdout
        return out.split()

    def plant_branch(self, copy, subject):
        """A records branch for `copy` on the remote whose only commit says `subject`."""
        tree = git("mktree", git_dir=self.remote, input="").stdout.strip()
        commit = git("commit-tree", tree, "-m", subject, git_dir=self.remote).stdout.strip()
        git("update-ref", f"refs/heads/{PREFIX}{copy}", commit, git_dir=self.remote)

    def cleanup(self):
        for r in self.runs:
            r.abandon()
        for d in self.decoys:
            if d.poll() is None:
                d.terminate()
                d.wait(timeout=30)
        stop_all_naming([self.base])
        shutil.rmtree(self.base, ignore_errors=True)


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


def tree(root: Path, skip=()) -> dict:
    import hashlib
    out = {}
    for p in sorted(root.rglob("*")) if root.exists() else []:
        if p.is_file() and not p.is_socket() and not any(s in p.parts for s in skip):
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


# ---- the whole way: first run, second run, a dead bridge, stop ---------------------------------------------

def test_start_share_git_makes_the_kit_and_the_bridge_a_second_run_changes_nothing_and_stop_stops_the_bridge(world):
    passkey = passkeys.SoftwarePasskey()
    git("config", "core.sshCommand", "ssh -o StrictHostKeyChecking=yes", cwd=world.project)   # the project's own settings
    git("config", "http.extraHeader", "X-Token: s3cr3t-value", cwd=world.project)
    out = world.first_run(passkey)
    flat = " ".join(out.split())
    assert "ssh command: ssh -o StrictHostKeyChecking=yes" in out and "http.extraheader: set" in out
    assert "s3cr3t-value" not in out   # a credential or http value is never printed
    assert f"Git mode: the team's plan will travel on branches named all-nighter/records/<copy> of the project's own repository, {world.url}" in flat
    assert "Started the bridge" in out and "Bridge (git):" in out

    # what is kept: the origin, once; a random home id; the way of sharing
    state = json.loads((world.home / "start.json").read_text())
    assert state["share"] == "git" and state["git_url"] == world.url
    assert re.fullmatch(r"[0-9a-f]{24}", state["home_id"]) and state["git_store"] == str(world.home / "plan.git")
    assert PASSPHRASE not in json.dumps(state)
    assert sorted(state["git_config"]) == ["core.sshcommand=ssh -o StrictHostKeyChecking=yes", "http.extraheader=X-Token: s3cr3t-value"]

    # the bridge: the bridge script under Python (ps shows the real binary behind the venv's link), git mode, this copy, the owner's public key; its process id is kept
    home = start.Home(world.home)
    pid = start.bridge_pid(home)
    assert pid is not None and json.loads(home.bridge.read_text())["pid"] == pid
    cmd = start.command_of(pid)
    assert " -u " in cmd and "shared-bridge/bridge.py" in cmd and f"git:{world.url}" in cmd and f"--mine {OWNER_COPY}" in cmd
    assert f"--git-store {world.home / 'plan.git'}" in cmd and f"--home-id {state['home_id']}" in cmd
    assert f"--owner-pub {world.copy_dir / 'owner.pub'}" in cmd

    # the plan is on the remote: this copy's branch, one commit that names this home, with its slips
    branch = wait_for(lambda: world.branches().get(OWNER_COPY), "the copy's branch on the remote", timeout=120)
    assert git("log", "-1", "--format=%s", branch, git_dir=world.remote).stdout.strip() == f"relate-home {state['home_id']}"
    files = wait_for(lambda: [f for f in world.branch_files(OWNER_COPY) if f.startswith("slips/")], "the slips on the branch", timeout=120)
    assert any(f.startswith(f"slips/{OWNER_COPY}-helper.v1.") for f in files) and any(f.startswith(f"slips/{PERSON}.v1.") for f in files)
    assert not any(b != OWNER_COPY for b in world.branches())   # nothing pushed to any other branch name

    # a second run asks nothing and changes nothing: the same bridge kept
    watched = lambda: {"state": (world.home / "start.json").read_bytes(), "bridge": home.bridge.read_bytes(),
                       "copy.toml": (world.copy_dir / "copy.toml").read_bytes(),
                       "slips": tree(world.copy_dir / "slips"), "keys": tree(world.copy_dir / "keys")}
    before, page_pid, up_pid = watched(), start.page_pid(home), start.up_pid(home.copy)
    code, again = world.run().finish(timeout=120)   # a prompt would hang here: nobody types
    assert code == 0, again
    assert "Started" not in again and "passphrase" not in again.lower() and "Git mode:" not in again
    assert start.bridge_pid(home) == pid and start.page_pid(home) == page_pid and start.up_pid(home.copy) == up_pid
    assert watched() == before

    # the bridge died: the next run starts it again (its file is not believed on its own), the rest kept
    os.kill(pid, signal.SIGKILL)
    wait_for(lambda: start.pid_gone(pid), "the bridge to be gone", timeout=30)
    assert start.bridge_pid(home) is None
    world.plant_branch(OWNER_COPY, "relate-home someotherhome1234")   # one junk commit must not stop a rerun
    git("config", "http.extraHeader", "X-Token: changed-later", cwd=world.project)   # the project's settings move on
    code, again = world.run().finish(timeout=120)   # nobody types: a prompt would hang here
    assert code == 0 and "Started the bridge" in again and "claimed" not in again, again
    assert "git settings for reaching its remote changed since the first run (http.extraheader)" in " ".join(again.split())
    assert "changed-later" not in again and "s3cr3t-value" not in again   # no value is printed
    cmd = start.command_of(start.bridge_pid(home))
    assert "changed-later" not in cmd and "s3cr3t-value" not in cmd and "--git-config " not in cmd   # nothing on the command line
    conf = world.home / "bridge-git.conf"
    assert f"--git-config-file {conf}" in cmd and (conf.stat().st_mode & 0o777) == 0o600
    assert sorted(conf.read_text().splitlines()) == sorted(state["git_config"])   # the kept settings, not the new ones
    new = start.bridge_pid(home)
    assert new is not None and new != pid and start.page_pid(home) == page_pid and start.up_pid(home.copy) == up_pid
    assert json.loads((world.home / "start.json").read_text()) == state

    # --stop stops the bridge by the stop rule, with the page server and up, and nothing else
    decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    world.decoys.append(decoy)
    code, stopped = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=180)
    assert code == 0 and f"The bridge: stopped (process id {new})" in stopped, stopped
    assert start.pid_gone(new) and start.pid_gone(page_pid) and start.pid_gone(up_pid) and decoy.poll() is None
    assert json.loads(home.bridge.read_text())["up"] is False and start.bridge_pid(home) is None
    code, stopped = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=60)
    assert code == 0 and "The bridge: not running" in stopped and decoy.poll() is None


# ---- the stop rule, on its own ------------------------------------------------------------------------

def test_the_stop_rule_stops_only_the_bridge_that_ps_shows_with_this_stores_name(tmp_path, capsys):
    home = start.Home(tmp_path / "kit")
    home.root.mkdir()
    folder_decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])   # not the bridge at all
    bridge_like = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", "bridge.py",
                                    "--git-store", str(home.plan)])   # what `ps` shows for a bridge of this home
    other_store = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", "bridge.py",
                                    "--git-store", str(home.plan) + "-other"])
    try:
        for who in (folder_decoy, other_store):   # the file names a process that is not this home's bridge
            start.write_json(home.bridge, {"up": True, "pid": who.pid})
            assert start.bridge_pid(home) is None and start.stop_bridge(home) == 1
            assert who.poll() is None and "stopped nothing of it" in capsys.readouterr().out
        start.write_json(home.bridge, {"up": False, "pid": bridge_like.pid})
        assert start.stop_bridge(home) == 0 and bridge_like.poll() is None
        assert "not running" in capsys.readouterr().out
        threading.Thread(target=bridge_like.wait, daemon=True).start()   # reaped when it ends, as a shell would
        start.write_json(home.bridge, {"up": True, "pid": bridge_like.pid})
        assert start.bridge_pid(home) == bridge_like.pid and start.stop_bridge(home) == 0
        bridge_like.wait(timeout=30)
        assert f"stopped (process id {bridge_like.pid})" in capsys.readouterr().out
        assert folder_decoy.poll() is None and other_store.poll() is None
    finally:
        for p in (folder_decoy, bridge_like, other_store):
            if p.poll() is None:
                p.terminate()
            p.wait(timeout=30)


# ---- the checks before anything is made --------------------------------------------------------------------

def test_a_copy_name_another_home_claims_on_the_remote_is_shown_and_a_no_makes_nothing(world):
    world.plant_branch(OWNER_COPY, "relate-home someotherhome1234")
    r = world.run()
    r.expect("If you are sure this name is yours or the claim is junk, type yes to carry on:", timeout=90)
    assert f"The copy name {OWNER_COPY} is already claimed on {world.url}" in r.flat() and "id someothe" in r.flat()
    r.send("no")
    code, out = r.finish(timeout=60)
    flat = " ".join(out.split())
    assert code == 1 and "by another home (id someothe)" in flat and "nothing was made" in flat
    assert not world.home.exists() and not world.key.exists() and not (world.project / ".claude").exists()
    assert not processes_naming([world.base])


def test_the_name_check_by_the_remote_branchs_last_commit_and_the_typed_yes(world, typed, capsys):
    url, mine = world.url, "a" * 24
    start.check_copy_name_free(url, OWNER_COPY, mine, "advice", prefix=PREFIX)   # no such branch: fine, nothing asked
    world.plant_branch(OWNER_COPY, f"relate-home {mine}")
    start.check_copy_name_free(url, OWNER_COPY, mine, "advice", prefix=PREFIX)   # this home's own branch: fine
    assert typed == [] and capsys.readouterr().out == ""
    for answer in ("no", "y", ""):   # another home's branch: only a typed yes carries on
        typed.append(answer)
        with pytest.raises(start.StartError, match="claimed .* by another home"):
            start.check_copy_name_free(url, OWNER_COPY, "b" * 24, "advice", prefix=PREFIX)
    typed.append("yes")
    start.check_copy_name_free(url, OWNER_COPY, "b" * 24, "advice", prefix=PREFIX)   # the override
    world.plant_branch("someone-else", "relate-home " + "c" * 24)   # another name: not in the way
    start.check_copy_name_free(url, "mine-too", mine, "advice", prefix=PREFIX)
    world.plant_branch("plain-junk", "just a message")   # a branch that names no home is not another home
    start.check_copy_name_free(url, "plain-junk", mine, "advice", prefix=PREFIX)


def test_an_unreachable_remote_at_first_start_is_one_plain_line_and_nothing_is_made(world):
    git("remote", "set-url", "origin", f"file://{world.base}/not-there.git", cwd=world.project)
    code, out = world.run().finish(timeout=90)
    assert code == 1 and out.strip().count("\n") == 0 and "cannot reach" in out and "nothing was made" in out, out
    assert not world.home.exists() and not world.key.exists()
    assert not processes_naming([world.base])


def test_a_project_with_no_origin_or_an_origin_with_a_login_stops_with_one_plain_line(world):
    git("remote", "remove", "origin", cwd=world.project)
    code, out = world.run().finish(timeout=90)
    assert code == 1 and out.strip().count("\n") == 0 and "no `origin` remote" in out and "Nothing was made" in out, out
    git("remote", "add", "origin", "https://maya:secret-token@example.invalid/team/repo.git", cwd=world.project)
    code, out = world.run().finish(timeout=90)
    assert code == 1 and out.strip().count("\n") == 0 and "holds a password or a token" in out, out
    assert "secret-token" not in out and not world.home.exists() and not world.key.exists()


def test_the_default_is_a_shared_folder_and_a_kit_keeps_the_way_it_was_made(tmp_path, monkeypatch, capsys):
    assert start.build_parser().parse_args([]).share is None   # no --share: the shared folder, as ever
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(project)], check=True, capture_output=True)
    home = tmp_path / "kit"
    home.mkdir()
    start.write_json(home / "start.json", {"version": 1, "project": str(project), "person": PERSON, "copy": OWNER_COPY,
                                           "helper": OWNER_COPY + "-helper", "port": 9, "key": str(tmp_path / "k"),
                                           "mode": "tell", "share": "git", "git_url": "file:///x", "home_id": "a" * 24})
    monkeypatch.chdir(project)
    assert start.main(["--home", str(home), "--person", PERSON, "--share", "folder"]) == 1
    err = capsys.readouterr().err
    assert "shares through git, so --share folder cannot be used" in err and "nothing was changed" in err
    folder_home = tmp_path / "folder-kit"
    folder_home.mkdir()
    start.write_json(folder_home / "start.json", {"version": 1, "project": str(project), "person": PERSON,
                                                  "copy": OWNER_COPY, "helper": OWNER_COPY + "-helper", "port": 9,
                                                  "key": str(tmp_path / "k"), "mode": "tell"})
    assert start.main(["--home", str(folder_home), "--person", PERSON, "--share", "git"]) == 1
    assert "shares through a folder, so --share git cannot be used" in capsys.readouterr().err


# ---- the collaborator rule ------------------------------------------------------------------------------------

@pytest.fixture
def typed(monkeypatch):
    """The terminal answers (a list, used in order) and `need_terminal` passes."""
    answers = []
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "ask", lambda prompt: answers.pop(0))
    return answers


def test_a_login_gh_says_is_not_a_collaborator_is_refused(monkeypatch, typed):
    seen = []
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: seen.append((login, repo)) or False)
    with pytest.raises(start.StartError, match=r"noor is not a collaborator of team/pantry-weekend"):
        start.admit_collaborator("noor", "https://github.com/team/pantry-weekend.git")
    assert seen == [("noor", "team/pantry-weekend")]
    assert typed == []   # nothing was asked: a plain no


def test_a_collaborator_passes_and_asks_nothing(monkeypatch, typed, capsys):
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: True)
    start.admit_collaborator("noor", "git@github.com:team/pantry-weekend.git")
    assert capsys.readouterr().out == ""


def test_with_no_answer_from_gh_one_plain_line_and_only_a_typed_yes_carries_on(monkeypatch, typed, capsys):
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: None)
    typed.append("yes")
    start.admit_collaborator("noor", "https://github.com/team/pantry-weekend")
    out = capsys.readouterr().out
    assert out.count("could not be made") == 1 and "team/pantry-weekend" in out
    for answer in ("no", "y", ""):
        typed.append(answer)
        with pytest.raises(start.StartError, match="was not checked"):
            start.admit_collaborator("noor", "https://github.com/team/pantry-weekend")


def test_off_github_there_is_no_check_and_it_is_said_once(monkeypatch, typed, capsys):
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: pytest.fail("no check off github.com"))
    start.admit_collaborator("noor", "file:///tmp/remote.git")
    out = capsys.readouterr().out
    assert out.count("not on github.com") == 1 and "was not made" in out and typed == []


def test_start_github_in_git_mode_refuses_before_any_key_is_read(monkeypatch, typed):
    monkeypatch.setattr(githubkeys, "read_user", lambda login: SimpleNamespace(login=login, id=7))
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: pytest.fail("the key was read before the collaborator rule"))
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: False)
    with pytest.raises(start.StartError, match="not a collaborator"):
        start.github_slip_job(None, Path("/nonexistent"), "noor", "noor", None, None, "https://github.com/team/pantry-weekend")
    # a kit in folder mode keeps the old warning only: no refusal, the key is read next
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: [])
    with pytest.raises(start.StartError, match="has no Relate key"):
        start.github_slip_job(None, Path("/nonexistent"), "noor", "noor", None, None)


def test_a_plain_username_in_the_address_is_dropped_and_a_password_or_token_is_refused():
    assert start.check_git_address("https://maya@github.com/team/pantry-weekend.git") == "https://github.com/team/pantry-weekend.git"
    assert start.check_git_address("https://github.com/team/repo") == "https://github.com/team/repo"
    assert start.check_git_address("git@github.com:team/repo.git") == "git@github.com:team/repo.git"
    for bad in ("https://maya:secret@github.com/team/repo.git", "https://:ghp_token@github.com/x/y", "git://u@host/x"):
        with pytest.raises(start.StartError, match="password or a token") as e:
            start.check_git_address(bad)
        assert "secret" not in str(e.value) and "ghp_token" not in str(e.value)
    assert start.same_repo("https://maya@example.org/t/r.git", "https://example.org/t/r")


def test_an_origin_with_a_username_is_kept_without_it(world):
    git("remote", "set-url", "origin", "https://maya@example.invalid/team/repo.git", cwd=world.project)
    assert start.project_origin(world.project) == "https://example.invalid/team/repo.git"


# ---- a bridge that is still exiting, and the project's own git settings ------------------------------------------

def test_start_waits_for_an_earlier_bridge_that_is_still_exiting_before_it_starts_a_new_one(tmp_path, monkeypatch):
    home = start.Home(tmp_path / "kit")
    (home.root / "logs").mkdir(parents=True)
    exiting = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)", "bridge.py", "--git-store", str(home.plan)])
    threading.Thread(target=exiting.wait, daemon=True).start()
    start.write_json(home.bridge, {"up": True, "pid": exiting.pid})
    seen = {}

    def fake_spawn(argv, log_path, cwd, drop=()):
        seen["old_gone"] = start.pid_gone(exiting.pid)
        seen["argv"] = argv
        raise start.StartError("stop here")
    monkeypatch.setattr(start, "spawn", fake_spawn)
    began = time.monotonic()
    with pytest.raises(start.StartError, match="stop here"):
        start.start_bridge(home, OWNER_COPY, "a" * 24, "file:///x/remote.git", ["core.sshcommand=ssh -i k", "url.file:///v/.insteadof=alias:"])
    assert seen["old_gone"] is True and time.monotonic() - began >= 1.0   # it waited for the old one
    argv = seen["argv"]
    assert "--git-config" not in argv and "ssh -i k" not in " ".join(argv)   # never on the command line
    conf = home.root / "bridge-git.conf"
    assert argv[argv.index("--git-config-file") + 1] == str(conf) and (conf.stat().st_mode & 0o777) == 0o600
    assert conf.read_text().splitlines() == ["core.sshcommand=ssh -i k", "url.file:///v/.insteadof=alias:"]


def test_the_bridge_is_started_without_anthropic_api_key_in_its_environment(tmp_path, monkeypatch):
    home = start.Home(tmp_path / "kit")
    (home.root / "logs").mkdir(parents=True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in-value-not-a-key")
    real_spawn, seen = start.spawn, {}

    def spawn_a_probe(argv, log_path, cwd, drop=()):   # the real `spawn` with its `drop`, running a program that reports its environment
        probe = real_spawn([sys.executable, "-c", "import os; print('has key:', 'ANTHROPIC_API_KEY' in os.environ)"], log_path, cwd, drop)
        probe.wait(timeout=30)
        seen["log"] = log_path.read_text()
        raise start.StartError("stop here")
    monkeypatch.setattr(start, "spawn", spawn_a_probe)
    with pytest.raises(start.StartError, match="stop here"):
        start.start_bridge(home, OWNER_COPY, "a" * 24, "file:///x/remote.git", [])
    assert "has key: False" in seen["log"]
    assert os.environ["ANTHROPIC_API_KEY"]   # the starting shell still has it


def test_the_projects_own_git_settings_for_reaching_its_remote_are_given_to_the_bridge_and_nothing_else(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    git("init", "-q", "-b", "main", cwd=project)
    assert start.project_git_config(project) == []
    git("config", "core.sshCommand", "ssh -i /k/key", cwd=project)
    git("config", "url.file:///v/.insteadOf", "alias:", cwd=project)
    git("config", "credential.helper", "store", cwd=project)
    git("config", "http.sslVerify", "false", cwd=project)
    git("config", "user.name", "someone", cwd=project)
    git("config", "core.hooksPath", "/x", cwd=project)
    assert sorted(start.project_git_config(project)) == sorted([
        "core.sshcommand=ssh -i /k/key", "url.file:///v/.insteadof=alias:", "credential.helper=store", "http.sslverify=false"])


def test_two_addresses_are_the_same_repo_by_owner_and_name_and_differing_hosts_are_told_apart():
    r = start.repo_relation
    https, scp, alias = "https://github.com/team/Pantry-Weekend.git", "git@github.com:team/pantry-weekend.git", "git@work-alias:team/pantry-weekend"
    assert r(https, scp) == r(https, "ssh://git@github.com/team/pantry-weekend/") == r(https, "https://maya@github.com/team/pantry-weekend") == "same"
    assert r(https, alias) == r(scp, "work-alias:team/pantry-weekend.git") == r("ssh://git@alias.example:2222/team/pantry-weekend", https) == "other-host"
    assert r(https, "https://github.com/team/other-repo.git") == r(https, "git@github.com:other/pantry-weekend.git") == "different"
    assert r(https, "not an address") == r("", https) == "different"
    assert r("file:///a/b/remote.git", "/a/b/remote") == "same"   # local paths: by the folder


def test_the_git_settings_are_shown_in_plain_words_once_and_credentials_and_http_values_never(capsys):
    items = ["core.sshcommand=ssh -i /k/key", "url.file:///v/.insteadof=alias:", "url.file:///w/.pushinsteadof=push:",
             "credential.helper=store-secret", "http.extraheader=X-Token: s3cr3t"]
    shown = "\n".join(start.describe_git_config(items))
    assert "ssh command: ssh -i /k/key" in shown and "address rewrite: file:///v/ replaces alias:" in shown
    assert "address rewrite (push): file:///w/ replaces push:" in shown
    assert "credential.helper: set" in shown and "http.extraheader: set" in shown
    assert "store-secret" not in shown and "s3cr3t" not in shown


def test_a_later_run_keeps_the_first_runs_settings_and_notes_a_change_without_printing_values(tmp_path, capsys):
    project = tmp_path / "p"
    project.mkdir()
    git("init", "-q", "-b", "main", cwd=project)
    git("config", "http.extraHeader", "X-Token: first", cwd=project)
    kept = start.git_settings_step(project, None)   # the first run reads, shows and returns them to be kept
    assert kept == ["http.extraheader=X-Token: first"]
    out = capsys.readouterr().out
    assert "http.extraheader: set" in out and "first" not in out.replace("the first run", "")
    assert start.git_settings_step(project, {"git_config": kept}) == kept and capsys.readouterr().out == ""   # unchanged: silent
    git("config", "http.extraHeader", "X-Token: second", cwd=project)
    git("config", "core.sshCommand", "ssh -x", cwd=project)
    assert start.git_settings_step(project, {"git_config": kept}) == kept   # the kept ones, not the new
    out = " ".join(capsys.readouterr().out.split())
    assert "changed since the first run (core.sshcommand, http.extraheader)" in out and "second" not in out and "ssh -x" not in out
    assert start.git_settings_step(project, {}) == ["core.sshcommand=ssh -x", "http.extraheader=X-Token: second"]   # an older kit with none kept reads them now


@pytest.mark.parametrize("text, shown", [
    ("https://u:p@ss@github.com/o/r", "https://github.com/o/r"),   # a raw @ inside the password: the login runs to the last @
    ("https://user@github.com/o/r", "https://github.com/o/r"),   # a name only
    ("https://u:p%40ss@github.com/o/r", "https://github.com/o/r"),   # a percent-encoded @
    ("credential.https://u:TOKEN@github.com.username", "credential.https://github.com.username"),   # no / after the host
    ("http.https://x-access-token:ghp_FAKE123@github.com/.extraheader", "http.https://github.com/.extraheader"),
    ("https://github.com/o/r", "https://github.com/o/r"),   # no login: unchanged
    ("git@github.com:o/r.git", "git@github.com:o/r.git"),   # no // : unchanged
])
def test_one_function_strips_the_login_from_every_address_and_setting_name(text, shown):
    assert start.strip_login(text) == shown
    import importlib.util
    spec = importlib.util.spec_from_file_location("relate_bridge_strip_under_test", REPO / "tools" / "shared-bridge" / "bridge.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.strip_login(text) == shown   # the bridge's own copy follows the same rule


def test_a_token_that_is_part_of_a_settings_name_is_never_printed_or_noted_as_changed(tmp_path, capsys):
    """`http.<url>.extraHeader` and `credential.<url>.username` carry the login in their NAME; the printout of the project's
    settings and the note that they changed hold no part of it."""
    token = "ghp_FAKE123456789"
    project = tmp_path / "p"
    project.mkdir()
    git("init", "-q", "-b", "main", cwd=project)
    git("config", f"http.https://x-access-token:{token}@github.com/.extraHeader", "X-Other: 1", cwd=project)
    git("config", f"credential.https://u:{token}@github.com.username", "someone", cwd=project)
    kept = start.git_settings_step(project, None)
    out = capsys.readouterr().out
    assert "http.https://github.com/.extraheader: set" in out and "credential.https://github.com.username: set" in out, out
    assert token not in out and token[:6] not in out and "x-access-token" not in out, out
    git("config", f"http.https://x-access-token:{token}@github.com/.extraHeader", "X-Other: 2", cwd=project)
    assert start.git_settings_step(project, {"git_config": kept}) == kept
    out = capsys.readouterr().out
    assert "changed since the first run" in out and "http.https://github.com/.extraheader" in out, out
    assert token not in out and token[:6] not in out and "x-access-token" not in out, out
