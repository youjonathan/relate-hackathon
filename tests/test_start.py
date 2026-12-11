"""`start` (docs/start.md): the one command from a finished `./setup` to the kit running for a person.

Every run here is the real `start` script under a pseudo-terminal, in temporary folders: a temporary
git repo with a second working folder as "the project", a temporary --home, a temporary --key and
--no-open. The test types the owner key's passphrase on the terminal. The person's passkey is a
software passkey (`passkeys.SoftwarePasskey`) posted to the page server the way the page posts it,
so these tests show the command's steps work, not that a real passkey protects anyone. Every process
a test starts is stopped by its process id."""

import contextlib
import hashlib
import http.client
import json
import os
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

from conftest import unsigned_team_kinds
from gatekeeper import cli, client, copy as copy_mod, hooks, keys, launcher, launcher_win, passkeys, slips, start
from gatekeeper.copy import Copy

REPO = Path(__file__).resolve().parent.parent
START = REPO / "start"
PASSPHRASE = "test passphrase for start"
PERSON = "jonathan"
SETTINGS = hooks.SHARED_SETTINGS   # the shared file `start` writes in the main working folder
LAUNCHER = hooks.LAUNCHER_PATH
ENV = {**os.environ, "DO_NOT_TRACK": "1"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


SAY_BACK = ("When the hooks tell you about a signed change, record in one line, with the say-back command "
                 "they name, what the change means for your task.")
DECIDED = ("When you make a choice or leave out part of what was asked, record it in one line, with the "
           "decide command the hooks name: what you chose, why, and what over.")
PAIR = SAY_BACK + "\n\n" + DECIDED   # what `offer_say_back_sentence` writes: the say-back and decide sentences, each its own paragraph


NOTE = ("When you read something for this project that the team should keep (a page, a thread, a talk, "
        "another team's entry), save it as a research note with the note command the hooks name, saying "
        "what it supports, contradicts or concerns.")


NEEDS_PTY = "needs a pseudo-terminal (pty) to type the passphrase, which Windows does not have; tests/test_win_startjoin.py runs start and join there"


class Run:
    """One `start` run under a pseudo-terminal; what the person would see and type."""

    def __init__(self, argv, cwd, home_dir, env_extra=None):
        env = {**ENV, "HOME": str(home_dir), **(env_extra or {})}
        if os.name == "nt":
            pytest.skip(NEEDS_PTY)
        import pty   # POSIX only: the pseudo-terminal that carries the passphrase prompt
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
        end = time.monotonic() + 30
        while True:
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                break
            assert time.monotonic() < end, "the command closed its output but did not exit"
            time.sleep(0.1)
        self.code = os.waitstatus_to_exitcode(status)
        os.close(self.fd)
        self.pid = None
        return self.code, self.seen

    def abandon(self):
        """Stop the run by its process id and reap it, with an upper bound on every step. The terminal's
        master side is closed first: on macOS a child whose output nobody reads cannot finish exiting (it
        sits in the exit, not even SIGKILL ends it) until the master side is read or closed."""
        if self.pid is None:
            return
        with __import__("contextlib").suppress(OSError):
            os.close(self.fd)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with __import__("contextlib").suppress(ProcessLookupError, OSError):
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


TEST_FOLDERS = []   # every World's folder of this run, for the check at the end of the module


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


class World:
    """A project (a git repo with a second working folder), an owner key folder, a home and a port."""

    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="start-test-", dir=None if os.name == "nt" else "/tmp")).resolve()
        TEST_FOLDERS.append(self.base)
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
        # the project already asks for say-backs and notes (sentences added by hand), so a run does not ask about them
        (self.project / "CLAUDE.md").write_text("# Notes\n\n" + SAY_BACK + "\n\n" + NOTE + "\n\n" + DECIDED + "\n")
        self.fake_home = self.base / "fakehome"
        self.fake_home.mkdir()
        self.key = self.base / "owner" / "owner.key"
        self.home = self.base / "kit"
        self.port = free_port()
        self.copy_dir = self.home / "copy"
        self.runs = []
        self.decoys = []

    def use_default_home(self):
        """No --home on any run: the home is the one the command works out from the project's folder."""
        digest = hashlib.sha256(str(self.project).encode()).hexdigest()[:8]
        self.home = self.fake_home / ".local" / "share" / "relate-hackathon" / f"project-{digest}"
        self.copy_dir = self.home / "copy"
        self.default_home = True

    default_home = False

    @property
    def kit_file(self):
        """This clone's kit file, inside the git common folder."""
        return hooks.common_dir(self.project) / launcher.KIT_NAME

    @property
    def args(self):
        home = [] if self.default_home else ["--home", str(self.home)]
        return ["--person", PERSON, "--key", str(self.key), *home, "--port", str(self.port), "--no-open"]

    def run(self, extra=(), args=None, cwd=None, env_extra=None):
        r = Run((args if args is not None else self.args) + list(extra), cwd or self.project, self.fake_home, env_extra)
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

    def stop_all_naming_the_folder(self):
        """Stop, by process id, every process whose command names this test's folder (`up`, the page
        server, its `relate` reader, a fake helper): TERM, then KILL for one still there after 20 seconds.
        A run abandoned while `up` was starting leaves one that no record names yet, so the records are
        not enough."""
        end = time.monotonic() + 20
        sent = set()
        while True:
            left = processes_naming([self.base])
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

    def cleanup(self):
        for r in self.runs:
            r.abandon()
        # stop what the command started, by process id and only after the same check the command makes;
        # the ids are taken before anything is stopped, since a stopping process rewrites its record
        home = start.Home(self.home)
        wanted = [pid for pid in (start.page_pid(home), start.up_pid(home.copy)) if pid is not None]
        for pid in wanted:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
        for d in self.decoys:
            if d.poll() is None:
                d.terminate()
                d.wait(timeout=30)
        end = time.monotonic() + 60
        for pid in wanted:
            while time.monotonic() < end and not start.pid_gone(pid):
                time.sleep(0.2)
        self.stop_all_naming_the_folder()   # whatever is left that names this folder, before the folder goes
        subprocess.run(["git", "-C", str(self.project), "worktree", "prune"], capture_output=True)
        shutil.rmtree(self.base, ignore_errors=True)


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    left = processes_naming(TEST_FOLDERS)
    for pid, _cmd in left:   # stopped by process id, then reported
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


def tree(root: Path, without_up_clock: bool = False) -> dict:
    """Every file under root and its bytes' hash: to show that a run changed nothing. With
    `without_up_clock`, a running `up`'s `state.json` is hashed without its `last_sync` (`up` rewrites
    that at every sync round, so its bytes change with the clock, not with anything `start` did)."""
    out = {}
    for p in sorted(root.rglob("*")) if root.exists() else []:
        if p.is_file() and not p.is_socket():
            raw = p.read_bytes()
            if without_up_clock and p.name == "state.json":
                with contextlib.suppress(ValueError, TypeError, AttributeError):
                    raw = json.dumps({k: v for k, v in json.loads(raw).items() if k != "last_sync"},
                                     sort_keys=True).encode()
            out[str(p.relative_to(root))] = hashlib.sha256(raw).hexdigest()
    return out


def up_synced(copy_dir: Path) -> bool:
    """Whether the running `up`'s state file shows a finished sync round (its `last_sync` has a time)."""
    try:
        state = json.loads((copy_dir / "state.json").read_text())
    except (OSError, ValueError):
        return False
    return bool(isinstance(state, dict) and isinstance(state.get("last_sync"), dict) and state["last_sync"].get("at"))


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


def run_to_sentence_question(world, passkey, answer=None):
    """A first run typed through to the standing-sentence question; answers it when `answer` is given and
    returns (run, output so far)."""
    r = world.run()
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("Waiting for it.")
    world.admit(passkey)
    r.expect("Does the page show the same fingerprint? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    r.expect("? (yes/no) ")
    if answer is not None:
        r.send(answer)
    return r


def claude_md(world) -> Path:
    return world.project / "CLAUDE.md"


def test_yes_adds_the_standing_sentence_once_and_a_second_run_asks_nothing(world):
    path = claude_md(world)
    before = b"# My project\n\nSome notes.\n"
    path.write_bytes(before)
    r = run_to_sentence_question(world, passkeys.SoftwarePasskey())
    assert f"Add these sentences to {path}? (yes/no)" in " ".join(r.seen.split()) and SAY_BACK in " ".join(r.seen.split())
    r.send("yes")
    code, out = r.finish()
    assert code == 0, out
    assert path.read_bytes() == before + b"\n" + SAY_BACK.encode() + b"\n\n" + NOTE.encode() + b"\n\n" + DECIDED.encode() + b"\n"
    flat = " ".join(out.split())
    assert "changed a file in your repo" in flat and "you commit it yourself" in flat
    assert json.loads(world.home.joinpath("start.json").read_text())["say_back_sentence"] == "added"
    after = path.read_bytes()
    state_before = world.home.joinpath("start.json").read_bytes()
    code, out2 = world.run().finish()
    assert code == 0 and "sentence" not in out2 and path.read_bytes() == after
    assert world.home.joinpath("start.json").read_bytes() == state_before
    # a stop never touches it
    code, _ = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=60)
    assert code == 0 and path.read_bytes() == after


def test_no_changes_nothing_and_is_remembered(world):
    path = claude_md(world)
    before = b"# My project\n"
    path.write_bytes(before)
    r = run_to_sentence_question(world, passkeys.SoftwarePasskey(), answer="no")
    code, out = r.finish()
    assert code == 0 and path.read_bytes() == before
    assert "by hand" in " ".join(out.split())
    assert json.loads(world.home.joinpath("start.json").read_text())["say_back_sentence"] == "declined"
    code, out2 = world.run().finish()
    assert code == 0 and "sentence" not in out2 and path.read_bytes() == before


def test_a_sentence_already_in_the_file_is_noticed_and_not_asked_about(world):
    out = first_run(world, passkeys.SoftwarePasskey())
    assert "Add these sentences" not in out and claude_md(world).read_text().count(SAY_BACK) == 1
    assert json.loads(world.home.joinpath("start.json").read_text())["say_back_sentence"] == "present"


@pytest.mark.parametrize("answer", ["n", "y"])
def test_a_missing_file_is_created_only_on_yes(world, answer):
    claude_md(world).unlink()
    r = run_to_sentence_question(world, passkeys.SoftwarePasskey(), answer=answer)
    assert "Create the file and add these sentences" in " ".join(r.seen.split())
    code, out = r.finish()
    assert code == 0, out
    if answer == "y":
        assert claude_md(world).read_bytes() == SAY_BACK.encode() + b"\n\n" + NOTE.encode() + b"\n\n" + DECIDED.encode() + b"\n"
    else:
        assert not claude_md(world).exists()


def offer_on(monkeypatch, project, answer="yes"):
    """`offer_say_back_sentence` with a terminal that answers `answer`; returns (changed, state)."""
    class Tty:
        def isatty(self): return True
        def write(self, x): return len(x)
        def flush(self): pass
    monkeypatch.setattr(start, "ask", lambda prompt: answer)
    monkeypatch.setattr(start.sys, "stdin", Tty())
    monkeypatch.setattr(start.sys, "stdout", Tty())
    state = {}
    return start.offer_say_back_sentence(project, state), state


def test_the_sentence_is_appended_after_a_missing_final_newline(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"line")
    changed, state = offer_on(monkeypatch, tmp_path)
    assert changed and state == {"say_back_sentence": "added", "decided_sentence": "added"}
    assert path.read_bytes() == b"line\n\n" + PAIR.encode() + b"\n"


def test_a_sentence_wrapped_over_two_lines_or_spaced_differently_is_already_there(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    words = PAIR.split()
    before = ("# Notes\n\n" + " ".join(words[:8]) + "\n  " + "   ".join(words[8:]) + "\n").encode()
    path.write_bytes(before)
    changed, state = offer_on(monkeypatch, tmp_path)
    assert changed and state == {"say_back_sentence": "present", "decided_sentence": "present"} and path.read_bytes() == before


def test_the_files_own_line_ending_is_kept(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\r\n\r\nSome notes.\r\n")
    offer_on(monkeypatch, tmp_path)
    assert path.read_bytes() == b"# Notes\r\n\r\nSome notes.\r\n\r\n" + PAIR.replace("\n", "\r\n").encode() + b"\r\n"
    path.write_bytes(b"x\r\ny")   # no final newline, Windows endings
    offer_on(monkeypatch, tmp_path)
    assert path.read_bytes() == b"x\r\ny\r\n\r\n" + PAIR.replace("\n", "\r\n").encode() + b"\r\n"


def test_blank_lines_in_the_file_are_kept_and_the_sentence_goes_after_them(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"\n\n\n")
    offer_on(monkeypatch, tmp_path)
    assert path.read_bytes() == b"\n\n\n" + PAIR.encode() + b"\n"
    path.write_bytes(b"\r\n\r\n")
    offer_on(monkeypatch, tmp_path)
    assert path.read_bytes() == b"\r\n\r\n" + PAIR.replace("\n", "\r\n").encode() + b"\r\n"
    path.write_bytes(b"text\n\n\n")   # already ends in blank lines: nothing is added before the sentence
    offer_on(monkeypatch, tmp_path)
    assert path.read_bytes() == b"text\n\n\n" + PAIR.encode() + b"\n"


def closing(output: str) -> str:
    return output[output.index("Ready. The kit is running"):]


# ---- the pieces that need no running processes ----------------------------------------------------

def test_the_script_runs_from_any_folder_and_the_default_home_is_outside_the_project(tmp_path):
    out = subprocess.run([str(START) + (".cmd" if os.name == "nt" else ""), "--help"], cwd=tmp_path, env=ENV, capture_output=True, text=True)
    assert out.returncode == 0 and "--no-open" in out.stdout and "--stop" in out.stdout
    project = tmp_path / "my project"
    home = start.default_home(project)
    assert home.parent == Path.home() / ".local" / "share" / "relate-hackathon"
    assert home.name == "my-project-" + hashlib.sha256(str(project).encode()).hexdigest()[:8]
    assert start.default_home(tmp_path / "other" / "my project") != home


def test_person_names_must_fit_a_slip_and_a_copy_name():
    assert start.check_person("jonathan") == "jonathan"
    assert start.check_person("a" * start.PERSON_MAX)
    for bad in ("Jonathan", "owner", "1jonathan", "ma ya", "a" * (start.PERSON_MAX + 1), ""):
        with pytest.raises(start.StartError):
            start.check_person(bad)
    assert len("a" * start.PERSON_MAX + start.COPY_SUFFIX) <= 30


def test_a_bad_person_name_stops_before_anything_is_made(world):
    r = world.run(args=["--person", "Jonathan", "--key", str(world.key), "--home", str(world.home), "--no-open"])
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
    assert "a folder of its own" in out and "For example: --key" in out
    assert tree(world.key.parent) == before   # the old key is not moved, rewritten or deleted
    assert not world.home.exists()


def make_plain_owner_key(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    private, public = keys.generate_keypair()
    keys.save_private_key(private, folder / "owner.key")  # no passphrase
    keys.save_public_key(public, folder / "owner.pub")


def example_in(message: str) -> str:
    """The path after `--key` in a refusal's example, with `~` expanded."""
    found = re.search(r"--key (\S+[/\\]owner\.key)", message)
    assert found, message
    return os.path.expanduser(found.group(1))


def test_an_old_unencrypted_owner_key_is_refused_with_a_folder_of_its_own_and_an_example(tmp_path):
    folder = tmp_path / "relate-hackathon"
    make_plain_owner_key(folder)
    before = tree(folder)
    with pytest.raises(start.StartError) as e:
        start.check_owner_key(folder / "owner.key", PERSON)
    text = str(e.value)
    assert "has no passphrase" in text and "a folder of its own" in text and "owner.pub beside it" in text
    assert f"--key {cli.shell_quote(folder / PERSON / 'owner.key')}" in text
    assert tree(folder) == before and not (folder / PERSON).exists()


def test_a_new_key_name_in_a_folder_with_an_owner_pub_is_refused_with_the_same_example(tmp_path):
    folder = tmp_path / "relate-hackathon"
    make_plain_owner_key(folder)
    (folder / "owner.key").rename(folder / "old-owner.key")   # the old key is not the one asked for
    before = tree(folder)
    with pytest.raises(start.StartError) as e:
        start.check_owner_key(folder / "owner-jonathan.key", PERSON)
    text = str(e.value)
    assert "is there but the key is not; not overwriting" in text and "a folder of its own" in text
    assert f"--key {cli.shell_quote(folder / PERSON / 'owner.key')}" in text
    assert tree(folder) == before


def test_the_example_path_is_accepted_and_a_key_is_made_there_and_nothing_else_changes(tmp_path):
    folder = tmp_path / "relate-hackathon"
    make_plain_owner_key(folder)
    before = tree(folder)
    with pytest.raises(start.StartError) as e:
        start.check_owner_key(folder / "owner.key", PERSON)
    example = Path(example_in(str(e.value)))
    assert example.parent.parent == folder
    assert start.check_owner_key(example, PERSON) is False   # no key there yet: one will be made
    assert not example.exists() and not example.parent.exists()
    assert tree(folder) == before


def test_the_example_skips_a_folder_that_already_holds_a_key(tmp_path):
    folder = tmp_path / "relate-hackathon"
    make_plain_owner_key(folder)
    make_plain_owner_key(folder / PERSON)
    with pytest.raises(start.StartError) as e:
        start.check_owner_key(folder / "owner.key", PERSON)
    assert Path(example_in(str(e.value))) == folder / f"{PERSON}-2" / "owner.key"
    assert start.check_owner_key(Path(example_in(str(e.value))), PERSON) is False


def test_the_example_is_written_from_the_home_folder_when_the_key_is_under_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = tmp_path / "relate-hackathon"
    make_plain_owner_key(folder)
    with pytest.raises(start.StartError) as e:
        start.check_owner_key(folder / "owner.key")
    # no person known: `new`; on Windows the whole path (PowerShell hands a `~` on as it is)
    assert f"--key {cli.shell_quote(folder / 'new' / 'owner.key')}" in str(e.value) if os.name == "nt" \
        else "--key ~/relate-hackathon/new/owner.key" in str(e.value)


def test_the_cli_refusal_for_an_owner_key_names_a_folder_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = tmp_path / ".config" / "relate-hackathon"
    make_plain_owner_key(folder)
    before = tree(folder)
    with pytest.raises(cli.CliError) as e:
        cli._check_owner_key_free(folder / "owner.key")
    text = str(e.value)
    assert "already exists; not overwriting" in text and "a folder of its own" in text
    example = cli.shell_quote(folder / "new" / "owner.key") if os.name == "nt" else "~/.config/relate-hackathon/new/owner.key"
    assert f"For example: --key {example}. Nothing was made or changed." in text
    assert tree(folder) == before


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
    assert state["copy"] == "jonathan-laptop" and state["helper"] == "jonathan-laptop-helper"
    assert state["port"] == port and state["key"] == str(world.key) and state["mode"] == "tell"
    assert PASSPHRASE not in json.dumps(state) and PASSPHRASE not in out
    assert keys.is_encrypted(world.key)
    team_sha = hashlib.sha256((REPO / "kinds" / "team.toml").read_bytes()).hexdigest()
    assert f'kinds_sha256 = "{team_sha}"' in (world.copy_dir / "copy.toml").read_text()
    assert (world.home / "shared").is_dir() and (world.home / "logs" / "up.log").exists()
    copy = Copy.open(world.copy_dir)
    book, errors = copy_mod.load_slipbook(copy)
    assert errors == []
    person_slip, helper_slip = book.current(PERSON), book.current("jonathan-laptop-helper")
    assert person_slip.is_person and person_slip.copy == "jonathan-laptop"
    assert person_slip.origin == origin
    assert person_slip.passkey == passkeys.b64u_encode(passkey.public_key_spki_der)
    assert not helper_slip.is_person and helper_slip.copy == "jonathan-laptop" and helper_slip.key is not None
    assert {g.line() for g in helper_slip.grants} == start.canonical_lines(hooks.SLIP_LINES, copy.kinds)
    assert (copy.keys_dir / "jonathan-laptop-helper.key").exists() and (copy.keys_dir / f"{PERSON}.key").exists()

    # -- what is running --
    pids = world.pids()
    assert set(pids) == {"page", "up"}
    assert client.call(world.copy_dir, {"op": "ping"}, timeout=30) == {"ok": True, "pong": True, "copy": "jonathan-laptop"}
    assert world.get("/api/changes")[0] == 200
    assert start.command_of(pids["up"]).count("gatekeeper up") == 1
    text = (world.project / SETTINGS).read_text()   # the shared file: no laptop path, mode, copy or person in it
    assert json.dumps(hooks.SHARED_CLAUDE_COMMAND)[1:-1] in text and str(world.copy_dir) not in text and "--mode" not in text
    assert (world.project / LAUNCHER).is_file() and not (world.second / SETTINGS).exists()
    kit = hooks.read_kit(world.project)   # this clone's kit file names this copy, person and mode
    assert kit["RELATE_COPY"] == str(world.copy_dir.resolve()) and kit["RELATE_MODE"] == "tell" and kit["RELATE_PERSON"] == PERSON
    assert hooks.read_kit(world.second) == kit
    flat_out = " ".join(out.split())   # the commit note, once, with the real file names and the why
    assert flat_out.count("Commit these files in") == 1
    assert f"Commit these files in {world.project}: {hooks.LAUNCHER_PATH}, {hooks.SHARED_SETTINGS}, .gitattributes." in flat_out
    assert "so every working folder made from a commit that has them gets the hooks" in flat_out
    assert "folders on older commits are told once those folders take the commit" in flat_out
    assert subprocess.run(["git", "status", "--porcelain"], cwd=world.project, capture_output=True,
                          text=True).stdout.count("?? .claude") == 1   # written, not committed for the person
    assert subprocess.run(["git", "log", "--oneline"], cwd=world.project, capture_output=True,
                          text=True).stdout.count("\n") == 1
    words = closing(out)
    for part in (f"{origin}/", f"process id {pids['up']}", f"process id {pids['page']}", str(world.copy_dir),
                 "1 of 2 working folders", "not covered yet", str(world.second), "in tell mode", "--stop", "gatekeeper.hooks claim", "PART_ID",
                 "recorded only after it has taken a task", "run the same command again"):
        assert part in words, part
    assert str(world.copy_dir) in words.split("claim", 1)[1]

    # -- ready: the first version of an idea, drafted and signed through the page server's routes --
    status, draft = world.post("/api/drafts", {"idea_title": "Clipboard", "sentence": "Copies are saved in an app",
                                                "reason": "", "add": ["Background saver", "Account sign-in"]})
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
               world.project / SETTINGS, world.project / LAUNCHER, world.kit_file, world.home / "pageserver.json"]
    before_files = {str(p): p.read_bytes() for p in watched}
    before_slips = tree(world.copy_dir / "slips")
    before_keys = tree(copy.keys_dir)
    before_key = tree(world.key.parent)
    r = world.run()
    code, again = r.finish(timeout=90)   # a prompt would hang here: nobody types
    assert code == 0, again
    assert "passphrase" not in again.lower() and "Started" not in again and "Signed" not in again
    assert "Commit these files" not in again and "Installed the hooks" not in again   # nothing changed: nothing said
    assert "write and sign the idea's first version" in words   # nothing signed yet at the first run
    assert "first version" not in closing(again) and "ready for the next change" in closing(again)
    assert closing(again).replace(start.next_step_line(True), start.next_step_line(False)) == words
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
        code, refused = world.run(args=["--home", str(world.home), "--key", str(world.key), "--no-open"]).finish(timeout=60)
        flat = " ".join(refused.split())
        assert code == 1 and f"Port {port} is taken by something else" in flat and "nothing was changed" in flat
        assert world.pids() == {}
    finally:
        blocker.close()

    # -- after a restart of the laptop (nothing running): up and the page server start again, nothing is asked --
    code, restarted = world.run(args=["--home", str(world.home), "--no-open"]).finish(timeout=180)
    assert code == 0, restarted
    assert "passphrase" not in restarted.lower() and "Started the page server" in restarted and "Started up" in restarted
    new = world.pids()
    assert set(new) == {"page", "up"} and new["up"] != pids["up"] and new["page"] != pids["page"]
    assert f"{origin}/" in restarted and f"process id {new['up']}" in restarted
    assert world.get("/api/changes")[1]["changes"][0]["id"] == draft["id"]   # the signed version is still there
    keep = (world.home / "start.json", world.project / SETTINGS, world.project / LAUNCHER, world.kit_file)
    assert {str(p): p.read_bytes() for p in keep} == {str(p): before_files[str(p)] for p in keep}


# ---- a working folder made after `start` -------------------------------------------------------------

from test_always_on import ups  # noqa: E402,F401  (the `ups` fixture)
from test_changes import JONATHAN, first  # noqa: E402
from test_hooks import SESSION, agent_id, cli as hooks_cli, git as hooks_git, rows as hooks_rows, sign as hooks_sign  # noqa: E402
from test_hooks import start as hooks_start, world as hooks_world  # noqa: E402,F401
from test_shared_hooks import BARE_ENV, claude_start, commands, commit_all, repo_with_commit, run_command  # noqa: E402


def test_a_working_folder_made_after_start_and_a_commit_is_covered_and_a_rerun_changes_nothing(hooks_world, ups, capsys):
    world = hooks_world
    up = hooks_start(world, ups)
    hooks_sign(world, up, first())
    repo = repo_with_commit(world.tmp)
    kit_home = types.SimpleNamespace(copy=world.laptop)
    state = {"codex_hooks": "no"}
    rows = start.hooks_step(repo, kit_home, state, JONATHAN, "tell")
    said = " ".join(capsys.readouterr().out.split())
    assert said.count("Commit these files in") == 1
    names = f"{hooks.LAUNCHER_PATH}, {hooks.SHARED_SETTINGS}, .gitattributes" + (f", {launcher_win.LAUNCHER_CMD_PATH}" if os.name == "nt" else "")
    assert f"Commit these files in {repo.resolve()}: {names}." in said   # Windows writes the `.cmd` launcher too
    assert "so every working folder made from a commit that has them gets the hooks" in said and "Nothing is committed for you" in said
    assert [r["installed"] for r in rows] == [True]
    assert hooks_git("status", "--porcelain", "--untracked-files=all", cwd=repo).count("\n") == 3 + (os.name == "nt")   # the two files and .gitattributes (and the Windows `.cmd` launcher), uncommitted
    # the shared files hold no laptop path, mode, copy or person
    shared_text = (repo / hooks.SHARED_SETTINGS).read_text()
    assert all(x not in shared_text for x in (str(world.laptop), JONATHAN, "tell", sys.executable))
    commit_all(repo)
    # a rerun with everything in place changes nothing and says nothing
    files = [repo / hooks.LAUNCHER_PATH, repo / hooks.SHARED_SETTINGS, hooks.common_dir(repo) / launcher.KIT_NAME]
    before = {str(f): f.read_bytes() for f in files}
    start.hooks_step(repo, kit_home, dict(state), JONATHAN, "tell")
    assert capsys.readouterr().out == "" and {str(f): f.read_bytes() for f in files} == before
    assert hooks_git("status", "--porcelain", cwd=repo).strip() == ""
    # a mode change rewrites only the kit file
    start.hooks_step(repo, kit_home, dict(state), JONATHAN, "record")
    out = capsys.readouterr().out
    assert "Commit these files" not in out and hooks_git("status", "--porcelain", cwd=repo).strip() == ""
    assert "RELATE_MODE='record'" in files[2].read_text()
    start.hooks_step(repo, kit_home, dict(state), JONATHAN, "tell")
    capsys.readouterr()
    # THEN a working folder is made: nothing else is done, and it is covered
    later = world.tmp / "later"
    hooks_git("worktree", "add", "-q", "-b", "later", str(later), cwd=repo)
    status = hooks_cli("status", str(repo), cwd=repo).stdout
    assert f"{later.resolve()}: covered by Claude Code: the shared files with this clone's kit file" in status
    assert [r["installed"] for r in start.hook_rows(repo)] == [True, True]
    command = commands(later, hooks.SHARED_SETTINGS)["SessionStart"]
    if os.name == "nt":   # Claude Code runs hook commands through Git Bash on Windows, not cmd.exe
        git = shutil.which("git")
        bash = Path(git).resolve().parents[1] / "bin" / "bash.exe" if git else None
        if not (bash and bash.exists()):
            pytest.skip("no Git Bash to run the hook command in")
        ran = subprocess.run([str(bash), "-c", command], input=json.dumps(claude_start(SESSION, later)), capture_output=True, text=True,
                             cwd=later, env={**BARE_ENV, "CLAUDE_PROJECT_DIR": str(later)}, timeout=120)
    else:
        ran = run_command(command, later, claude_start(SESSION, later))
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    assert hooks_rows(world, "MATCH (a:Agent {id: $a}) RETURN a.name AS name, a.tool AS tool", a=agent_id(world)) == [
        {"name": f"later {SESSION[:8]}", "tool": "claude-code"}]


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


# ---- the helper check before admission -------------------------------------------------------------------------

def fake_helper(world, cwd, name="claude", folder="bin"):
    """A harmless long `sleep` whose argv[0] is `name` (a symlink to sleep) and whose working folder is `cwd`;
    the world stops it by its process id."""
    link = world.base / folder / name
    link.parent.mkdir(exist_ok=True)
    if not link.exists():
        link.symlink_to(shutil.which("sleep"))
    proc = subprocess.Popen([str(link), "300"], cwd=cwd)
    world.decoys.append(proc)
    return proc


def test_a_helper_working_in_the_project_is_named_and_a_no_admits_nothing(world):
    world.make_owner_key()
    helper = fake_helper(world, world.second)   # in the project's other working folder
    r = world.run()
    r.expect("Stop them first. Carry on anyway? (yes/no)")
    assert "stop every AI coding helper" in " ".join(r.seen.split())
    assert f"process id {helper.pid}:" in r.seen and "claude 300" in r.seen
    r.send("no")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in " ".join(out.split()) and "carries on from here" in out and "Waiting for it." not in out
    assert list(Copy.open(world.copy_dir).slips_dir.iterdir()) == []
    assert helper.poll() is None   # never stopped or touched


def test_a_yes_with_a_helper_carries_on_to_the_passkey(world):
    world.make_owner_key()
    helper = fake_helper(world, world.project)
    r = world.run()
    r.expect("Stop them first. Carry on anyway? (yes/no)")
    r.send("yes")
    r.expect("Waiting for it.")
    world.admit(passkeys.SoftwarePasskey())
    r.expect("Does the page show the same fingerprint? (yes/no)")
    r.send("no")
    r.finish()
    assert helper.poll() is None


def test_with_no_helper_it_says_the_check_cannot_see_every_helper_and_carries_on(world):
    world.make_owner_key()
    other = fake_helper(world, world.base)   # a helper whose working folder is outside the project
    r = world.run()
    r.expect("Waiting for it.")
    flat = " ".join(r.seen.split())
    assert "found no AI coding helper working in this project's folders" in flat and "cannot see every helper" in flat
    assert "Carry on anyway" not in flat
    assert other.poll() is None


def test_a_helper_in_a_folder_with_a_space_in_its_name_is_found(world):
    world.make_owner_key()
    helper = fake_helper(world, world.project, folder="Application Support")
    r = world.run()
    r.expect("Stop them first. Carry on anyway? (yes/no)")
    assert f"process id {helper.pid}:" in r.seen
    r.send("no")
    r.finish()
    assert helper.poll() is None


def test_a_helper_whose_child_works_in_the_project_is_named_as_the_parent(world, tmp_path):
    world.make_owner_key()
    link = world.base / "bin" / "claude"
    link.parent.mkdir(exist_ok=True)
    if not link.exists():
        link.symlink_to(shutil.which("sh"))
    # the fake helper's own folder is elsewhere; its child `sleep` works in the project
    parent = subprocess.Popen([str(link), "-c", "trap 'kill $!' TERM; (cd \"$1\"; exec sleep 300) & wait", "x", str(world.project)], cwd=world.base)
    world.decoys.append(parent)
    try:
        r = world.run()
        r.expect("Stop them first. Carry on anyway? (yes/no)")
        assert f"process id {parent.pid}:" in r.seen and "its child, process id" in r.seen
        r.send("no")
        r.finish()
        assert parent.poll() is None
    finally:
        parent.terminate()


def test_a_process_left_running_on_its_own_with_the_claude_code_marker_is_a_helper(world):
    """A shell Claude Code started carries `/.claude/shell-snapshots/` in its command line; here a fake whose
    own working folder is the project and whose parent is gone (process 1 after the launcher ends)."""
    world.make_owner_key()
    marker = start.SHELL_MARKER
    script = f"trap 'kill $!' TERM; sleep 300 & wait # source {world.base}{marker}snapshot-zsh-1.sh"
    proc = subprocess.Popen(["/bin/sh", "-c", script], cwd=world.project)
    world.decoys.append(proc)
    r = world.run()
    r.expect("Stop them first. Carry on anyway? (yes/no)")
    assert f"process id {proc.pid}:" in r.seen
    r.send("no")
    r.finish()
    assert proc.poll() is None


def test_the_marker_in_a_parents_command_line_makes_the_parent_a_helper(monkeypatch):
    assert start.looks_like_helper(f"/bin/zsh -c source /Users/x{start.SHELL_MARKER}snapshot-zsh-1.sh && eval 'ls'")
    assert not start.looks_like_helper("/bin/zsh -c ls")
    monkeypatch.setattr(start, "parent_of", lambda pid: {10: 11, 11: 1}.get(pid))
    monkeypatch.setattr(start, "command_of", lambda pid: f"/bin/zsh source {start.SHELL_MARKER}x.sh" if pid == 11 else "")
    monkeypatch.setattr(start, "program_name_of", lambda pid: "zsh")
    assert [p for p, _c in start.helper_parents(10, set())] == [11]


def test_a_missing_lsof_is_said_and_it_carries_on(tmp_path, monkeypatch, capsys):
    def no_lsof(*a, **k):
        raise FileNotFoundError("lsof")
    monkeypatch.setattr(start.subprocess, "run", no_lsof)
    start.check_helpers(tmp_path, set())
    assert "could not run" in " ".join(capsys.readouterr().out.split())


def test_the_desktop_apps_path_with_a_space_looks_like_a_helper():
    path = ("/Users/x/Library/Application Support/Claude-Acct-D/claude-code/2.1.0/claude.app/Contents/MacOS/"
            "claude --output-format stream-json")
    assert start.looks_like_helper(path)
    assert start.looks_like_helper("whatever", "claude") and start.looks_like_helper("x", "cursor-ag")
    assert not start.looks_like_helper("/usr/bin/vim /x/y", "vim")


def test_runners_are_judged_by_their_script():
    for yes in ("/Library/Frameworks/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python /opt/homebrew/bin/aider --model x",
                "python3.12 /usr/local/bin/aider", "/usr/bin/python3 -u /x/opencode.py", "bun /x/codex.ts run",
                "deno run /x/gemini.js", "node --inspect /x/claude.mjs", "python -m aider"):
        assert start.looks_like_helper(yes), yes
    for no in ("python3.12 /x/server.py --name claude-notes", "Python /x/build.py", "node /x/app.js claude", "/usr/bin/python3 -m pytest"):
        assert not start.looks_like_helper(no), no


def test_what_looks_like_a_helper():
    for yes in ("/usr/local/bin/claude --resume", "node /opt/x/bin/codex.js exec", "aider --model x", "cursor-agent"):
        assert start.looks_like_helper(yes), yes
    for no in ("/bin/zsh -l", "vim claude-notes.txt", "python3 -m gatekeeper.start", "/usr/bin/sleep 300"):
        assert not start.looks_like_helper(no), no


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


# ---- the fingerprint comparison with more than one request ------------------------------------------------------

def two_keys(same_first_group=False):
    """Two software passkeys; with `same_first_group` two whose fingerprints start alike (found by trying)."""
    if not same_first_group:
        return passkeys.SoftwarePasskey(), passkeys.SoftwarePasskey()
    seen = {}
    while True:
        k = passkeys.SoftwarePasskey()
        first = passkeys.key_fingerprint(k.public_key_spki_der).split()[0]
        if first in seen:
            return seen[first], k
        seen[first] = k


def first_group(passkey) -> str:
    return passkeys.key_fingerprint(passkey.public_key_spki_der).split()[0]


def page_up_without_a_passkey(world):
    """A first run that ends because no passkey was made in time (3 seconds here, 20 minutes really):
    the owner key, the copy and the page server stay in place, as they do for a person who closed the
    page. The page server keeps running, so requests can be posted to it before the next run looks."""
    world.make_owner_key()
    code, out = world.run(extra=["--wait-seconds", "3"]).finish()
    assert code == 1 and "No passkey arrived" in out, out


def start_with_two_requests(world, mine, other):
    """Both requests are in the folder before `start` looks, so the order is certain."""
    page_up_without_a_passkey(world)
    world.admit(other)    # a program on the laptop posted its own request first
    world.admit(mine)
    r = world.run()
    r.expect("Type the first four characters of the fingerprint your page shows:")
    for k in (mine, other):
        assert passkeys.key_fingerprint(k.public_key_spki_der) in r.seen   # every request is listed
    assert "(yes/no)" not in r.seen
    return r


def test_with_two_requests_the_group_the_person_types_admits_only_that_one_after_a_last_yes(world):
    mine, other = two_keys()
    r = start_with_two_requests(world, mine, other)
    r.send(first_group(mine))
    r.expect("Is that exactly the fingerprint your page shows? (yes/no)")
    assert r.seen.count(passkeys.key_fingerprint(mine.public_key_spki_der)) >= 2   # the whole one is shown again
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    slip = copy_mod.load_slipbook(Copy.open(world.copy_dir))[0].current(PERSON)
    assert slip.passkey == passkeys.b64u_encode(mine.public_key_spki_der)   # not the newest, not the first: the one typed


def test_with_two_requests_a_no_to_the_last_question_admits_nothing(world):
    mine, other = two_keys()
    r = start_with_two_requests(world, mine, other)
    r.send(first_group(mine))
    r.expect("(yes/no)")
    r.send("no")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in " ".join(out.split()) and "carries on from here" in out
    assert "Owner key passphrase" not in out and list(Copy.open(world.copy_dir).slips_dir.iterdir()) == []


def test_with_two_requests_a_wrong_group_admits_nothing(world):
    mine, other = two_keys()
    r = start_with_two_requests(world, mine, other)
    r.send("zzzz" if first_group(mine) != "zzzz" else "yyyy")
    code, out = r.finish()
    flat = " ".join(out.split())
    assert code == 1 and "Nothing was admitted" in flat and "is not the first four characters of any" in flat
    assert "Owner key passphrase" not in out and list(Copy.open(world.copy_dir).slips_dir.iterdir()) == []


def test_with_two_requests_that_start_alike_the_typed_group_cannot_tell_them_apart_and_admits_nothing(world):
    mine, other = two_keys(same_first_group=True)
    r = start_with_two_requests(world, mine, other)
    r.send(first_group(mine))
    code, out = r.finish()
    flat = " ".join(out.split())
    assert code == 1 and "more than one request for this name starts with" in flat and "Nothing was admitted" in flat
    assert "another program on this laptop" in flat and "Delete the requests you did not make" in flat
    assert "make your passkey again" in flat and "run the same command again" in flat
    for f in (world.copy_dir / "admission").glob(f"{PERSON}-*.json"):
        assert str(f) in out   # the files are named
    assert "Owner key passphrase" not in out and list(Copy.open(world.copy_dir).slips_dir.iterdir()) == []


def test_a_planted_request_that_starts_like_the_persons_own_is_not_admitted_when_the_own_one_arrives_late(world):
    """The review's order: a program plants two requests (one starts like the person's key will), the
    list is shown, only then the person makes the passkey on the page, then the person types the group
    their page shows. The folder is read again after the typing, so the twin and the person's own both
    match and nothing is admitted."""
    mine, twin = two_keys(same_first_group=True)
    other = passkeys.SoftwarePasskey()
    page_up_without_a_passkey(world)
    world.admit(twin)
    world.admit(other)
    r = world.run()
    r.expect("Type the first four characters of the fingerprint your page shows:")
    assert passkeys.key_fingerprint(mine.public_key_spki_der) not in r.seen   # the person's has not been made yet
    world.admit(mine)    # now the person makes the passkey; the page shows its fingerprint
    r.send(first_group(mine))
    code, out = r.finish()
    assert code == 1 and "more than one request for this name starts with" in " ".join(out.split())
    assert "Owner key passphrase" not in out
    assert list(Copy.open(world.copy_dir).slips_dir.iterdir()) == []   # nothing admitted, the planted key included


def test_the_persons_own_request_that_arrives_after_the_list_is_shown_is_still_matched(world):
    mine, other = two_keys()
    page_up_without_a_passkey(world)
    world.admit(other)
    world.admit(passkeys.SoftwarePasskey())
    r = world.run()
    r.expect("Type the first four characters of the fingerprint your page shows:")
    world.admit(mine)
    r.send(first_group(mine))
    r.expect("(yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    slip = copy_mod.load_slipbook(Copy.open(world.copy_dir))[0].current(PERSON)
    assert slip.passkey == passkeys.b64u_encode(mine.public_key_spki_der)


def test_a_request_that_arrived_since_the_first_look_sends_the_one_request_case_to_the_several_requests_path(monkeypatch):
    mine, other = two_keys()
    row = lambda k, n: (Path(f"/x/{n}.json"), {}, k.public_key_spki_der)
    first_look, now = [row(other, "a")], [row(other, "a"), row(mine, "b")]
    asked = []
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "ask", lambda prompt: asked.append(prompt) or first_group(mine))
    monkeypatch.setattr(start, "confirm_fingerprint", lambda der, question="": True)
    chosen = start.choose_admission(first_look, lambda: now)
    assert chosen == now[1] and len(asked) == 1 and "first four characters" in asked[0]


def test_a_request_that_arrives_between_the_yes_and_the_end_sends_the_run_to_the_several_requests_path(monkeypatch):
    mine, other = two_keys()
    row = lambda k, n: (Path(f"/x/{n}.json"), {}, k.public_key_spki_der)
    looks = iter([[row(other, "a")], [row(other, "a"), row(mine, "b")], [row(other, "a"), row(mine, "b")]])
    asked = []
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "ask", lambda prompt: asked.append(prompt) or first_group(mine))
    monkeypatch.setattr(start, "confirm_fingerprint", lambda der, question="": True)
    chosen = start.choose_admission([row(other, "a")], lambda: next(looks))
    assert chosen[0] == Path("/x/b.json") and len(asked) == 1


def test_a_single_request_the_person_says_is_not_the_pages_admits_nothing(world):
    world.make_owner_key()
    r = world.run()
    r.expect("Waiting for it.")
    world.admit(passkeys.SoftwarePasskey())   # the only request is not the key the person's page made
    r.expect("(yes/no)")
    r.send("no")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in " ".join(out.split()) and "carries on from here" in out
    assert list(Copy.open(world.copy_dir).slips_dir.iterdir()) == []


# ---- the run from other folders, the stop line, ports, the passphrase -----------------------------------------

def test_a_run_from_a_subfolder_or_the_second_working_folder_finds_the_first_kit_and_changes_nothing(world):
    world.use_default_home()
    out = first_run(world, passkeys.SoftwarePasskey())
    # `start` returns once `up` says it is running; `up`'s first sync round, which writes this copy's records (none yet)
    # to the shared folder as jonathan-laptop.jsonl, runs on its own thread just after, so the snapshot waits for it to end
    assert start.wait_until(lambda: up_synced(world.copy_dir), 60), "up's first sync round did not end in 60 s"
    sub = world.project / "sub"
    sub.mkdir()
    watched = [world.home / "start.json", world.home / "pageserver.json", world.project / SETTINGS, world.project / LAUNCHER,
               world.kit_file]
    before, before_tree, pids = ({str(p): p.read_bytes() for p in watched}, tree(world.fake_home, without_up_clock=True),
                                 world.pids())
    for folder in (sub, world.second):
        code, again = world.run(cwd=folder).finish(timeout=90)
        assert code == 0, again
        assert "Started" not in again and "passphrase" not in again.lower() and closing(again) == closing(out)
    assert {str(p): p.read_bytes() for p in watched} == before and world.pids() == pids
    assert tree(world.fake_home, without_up_clock=True) == before_tree   # no second home, no second kit
    assert not (sub / ".claude").exists()
    assert len(list((world.fake_home / ".local" / "share" / "relate-hackathon").iterdir())) == 1
    # the stop line and the restart line, pasted into a terminal in another folder, work
    words = closing(out)
    stop_line = next(l for l in words.splitlines() if l.startswith("To stop everything")).split("): ", 1)[1]
    assert f"--home {world.home}" in stop_line
    restart = next(l for l in words.splitlines() if l.startswith("After a restart")).split("): ", 1)[1]
    assert f"cd {world.project} && " in restart and f"--home {world.home}" in restart
    elsewhere = Path(tempfile.mkdtemp(prefix="elsewhere-", dir=None if os.name == "nt" else "/tmp"))
    try:
        done = subprocess.run(stop_line, shell=True, cwd=elsewhere, env={**ENV, "HOME": str(world.fake_home)},
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "The page server: stopped" in done.stdout and "up: stopped" in done.stdout
    finally:
        shutil.rmtree(elsewhere, ignore_errors=True)


def test_the_browser_is_never_opened_in_tests_even_without_no_open(world, tmp_path):
    """The real `start` without --no-open, with fake `open` and `xdg-open` first on PATH: the switch
    (set for every test in conftest.py) means neither is run, and the address is printed instead."""
    assert os.environ.get("RELATE_NO_BROWSER") == "1"
    fakes, marker = tmp_path / "fakes", tmp_path / "opened.txt"
    fakes.mkdir()
    for name in ("open", "xdg-open"):
        (fakes / name).write_text(f'#!/bin/sh\necho "$0 $@" >> "{marker}"\n')
        (fakes / name).chmod(0o755)
    world.make_owner_key()
    args = [a for a in world.args if a != "--no-open"]
    assert "--no-open" not in args
    r = world.run(args=args, extra=["--wait-seconds", "3"], env_extra={"PATH": f"{fakes}:{ENV['PATH']}"})
    code, out = r.finish()
    time.sleep(1)   # a spawned opener would have written its marker by now
    assert not marker.exists(), marker.read_text()
    assert f"http://localhost:{world.port}/#/talk/change" in out and "Opening the browser is switched off" in out, out


def test_open_in_browser_with_the_switch_set_never_calls_subprocess(monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("a program was started")

    monkeypatch.setenv("RELATE_NO_BROWSER", "1")
    monkeypatch.setattr(start.subprocess, "Popen", boom)
    monkeypatch.setattr(start.subprocess, "run", boom)
    start.open_in_browser("http://localhost:1/#/new")
    assert "http://localhost:1/#/new" in capsys.readouterr().out
    monkeypatch.delenv("RELATE_NO_BROWSER")
    with pytest.raises(AssertionError):   # without the switch (a person's own run) the opener is run
        start.open_in_browser("http://localhost:1/#/new")


def test_a_port_outside_1_to_65535_is_one_plain_line_before_anything_is_made(world):
    for port in ("70000", "-5", "0"):
        code, out = world.run(args=["--person", PERSON, "--key", str(world.key), "--home", str(world.home),
                                    f"--port={port}", "--no-open"]).finish()
        assert code == 1 and "is not a port number" in out and "Traceback" not in out, out
        assert not world.home.exists() and not world.key.parent.exists()


def test_a_wait_that_is_not_a_positive_number_is_one_plain_line_before_anything_is_made(world):
    for bad in ("nan", "0", "-1", "inf", "-inf"):
        code, out = world.run(args=["--person", PERSON, "--key", str(world.key), "--home", str(world.home),
                                    f"--wait-seconds={bad}", "--no-open"]).finish()
        assert code == 1 and "is not a number of seconds to wait" in out and "Traceback" not in out, out
        assert not world.home.exists() and not world.key.parent.exists() and world.pids() == {}


def test_the_owner_key_gone_but_the_copy_still_there_stops_and_changes_nothing(world):
    first_run(world, passkeys.SoftwarePasskey())
    assert start.wait_until(lambda: up_synced(world.copy_dir), 60), "up's first sync round did not end in 60 s"
    before_home, pids = tree(world.home, without_up_clock=True), world.pids()
    shutil.rmtree(world.key.parent)
    code, out = world.run().finish(timeout=90)
    flat = " ".join(out.split())
    assert code == 1 and "Traceback" not in out and "Ready" not in out and "Owner key passphrase" not in out, out
    assert f"there is no owner key at {world.key}" in flat and str(world.copy_dir / "owner.pub") in flat
    assert "will not make a new key for an existing copy" in flat and "nothing was changed" in flat
    assert not world.key.parent.exists()   # no new key made
    assert tree(world.home, without_up_clock=True) == before_home and world.pids() == pids


def test_the_closing_words_say_first_version_only_when_none_is_signed():
    assert "first version" in start.next_step_line(False)
    assert "first version" not in start.next_step_line(True) and "ready for the next change" in start.next_step_line(True)
    assert "first version, if none" in start.next_step_line(None)


def test_has_version_reads_the_change_log(tmp_path):
    assert start.has_version(tmp_path) is False   # no log yet
    log = tmp_path / "changes.jsonl"
    other = {"kind": "own", "n": 1, "record": {"action": {"action": "add_item"}}}
    log.write_text(json.dumps(other) + "\n")
    assert start.has_version(tmp_path) is False
    version = {"kind": "own", "n": 2, "record": {"action": {"action": "change_of_mind"}}}
    log.write_text(json.dumps(other) + "\n" + json.dumps(version) + "\n")
    assert start.has_version(tmp_path) is True
    refused = {"kind": "refused", "n": 3, "record": {"action": {"action": "change_of_mind"}}}
    log.write_text(json.dumps(refused) + "\n")
    assert start.has_version(tmp_path) is False   # a refused one is not a version


def test_an_empty_passphrase_at_the_signing_prompt_counts_as_one_wrong_try(world):
    world.make_owner_key()
    r = world.run()
    r.expect("Waiting for it.")
    world.admit(passkeys.SoftwarePasskey())
    r.expect("(yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send("")
    r.expect("counts as one wrong try")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0 and "cannot read the owner key" not in out, out


def test_a_person_slip_for_another_page_address_is_not_ready_and_nothing_is_saved(world):
    passkey = passkeys.SoftwarePasskey()
    first_run(world, passkey)
    saved = (world.home / "start.json").read_bytes()
    (world.home / "start.json").unlink()
    pids = world.pids()
    other_port = free_port()
    code, out = world.run(args=["--person", PERSON, "--key", str(world.key), "--home", str(world.home),
                                "--port", str(other_port), "--no-open"]).finish(timeout=90)
    flat = " ".join(out.split())
    assert code == 1 and "Ready" not in out and f"is for http://localhost:{world.port}" in flat
    assert f"this page is at http://localhost:{other_port}" in flat and f"--port {world.port}" in flat
    assert not (world.home / "start.json").exists() and world.pids() == pids
    (world.home / "start.json").write_bytes(saved)


# ---- the page server started and then interrupted ---------------------------------------------------------------

def test_an_interrupt_while_the_page_server_starts_stops_it_and_its_process_id_was_kept_at_once(tmp_path, monkeypatch):
    home = start.Home(tmp_path / "kit")
    home.root.mkdir()
    home.logs.mkdir()
    seen = {}

    def fake_spawn(argv, log_path, cwd, drop=()):
        return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)

    def interrupted(check, seconds, step=0.2):
        seen["file"] = json.loads(home.page.read_text())   # kept before the wait began
        raise KeyboardInterrupt

    monkeypatch.setattr(start, "spawn", fake_spawn)
    monkeypatch.setattr(start, "wait_until", interrupted)
    with pytest.raises(KeyboardInterrupt):
        start.start_page_server(home, 8799, PERSON)
    pid = seen["file"]["pid"]
    try:
        assert seen["file"]["up"] is True and seen["file"]["port"] == 8799
        assert start.pid_gone(pid)   # stopped, not left running
        assert json.loads(home.page.read_text())["up"] is False
    finally:
        if not start.pid_gone(pid):
            os.kill(pid, signal.SIGKILL)


def test_the_page_server_is_started_with_the_projects_folder_for_the_demo_check(tmp_path, monkeypatch):
    home = start.Home(tmp_path / "kit")
    home.root.mkdir()
    home.logs.mkdir()
    seen = {}

    def fake_spawn(argv, log_path, cwd, drop=()):
        seen["argv"] = argv
        return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)

    def interrupted(check, seconds, step=0.2):
        raise KeyboardInterrupt

    monkeypatch.setattr(start, "spawn", fake_spawn)
    monkeypatch.setattr(start, "wait_until", interrupted)
    with pytest.raises(KeyboardInterrupt):
        start.start_page_server(home, 8799, PERSON, tmp_path / "project")
    pid = json.loads(home.page.read_text())["pid"]
    try:
        assert seen["argv"][-5:] == ["--person", PERSON, "--claude-code", "--project", str(tmp_path / "project")]
        assert "gatekeeper.pageserver" in seen["argv"]
    finally:
        if not start.pid_gone(pid):
            os.kill(pid, signal.SIGKILL)


# ---- plain lines instead of tracebacks ---------------------------------------------------------------------------

ORIGIN = "http://localhost:8770"


def request_file(folder, passkey, name=PERSON, **over):
    body = {"passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
            "credential": passkeys.b64u_encode(passkey.credential_id), "origin": ORIGIN, **over}
    folder.mkdir(exist_ok=True)
    path = folder / f"{name}-{passkeys.key_fingerprint(passkey.public_key_spki_der).replace(' ', '')}.json"
    path.write_text(json.dumps(body))
    return path


def a_copy(tmp_path):
    private, public = keys.generate_keypair()
    keys.save_public_key(public, tmp_path / "owner.pub")
    copy_mod.init_copy(tmp_path / "copy", "jonathan-laptop", tmp_path / "owner.pub", unsigned_team_kinds())
    return Copy.open(tmp_path / "copy")


def test_a_hand_made_request_with_bad_credential_characters_is_a_plain_line_naming_the_file(tmp_path):
    copy = a_copy(tmp_path)
    bad = request_file(copy.root / "admission", passkeys.SoftwarePasskey(), credential="not base64 !!")
    with pytest.raises(start.StartError) as e:
        start.read_admission(bad, ORIGIN)
    assert str(bad) in str(e.value) and "may delete that file" in str(e.value) and "nothing was admitted" in str(e.value)


def test_an_invalid_newer_request_is_named_and_the_good_one_still_comes_back(tmp_path, capsys):
    copy = a_copy(tmp_path)
    good = request_file(copy.root / "admission", passkeys.SoftwarePasskey())
    time.sleep(0.05)
    bad = request_file(copy.root / "admission", passkeys.SoftwarePasskey(), origin="http://localhost:1")
    found = start.wait_for_admission(copy, PERSON, ORIGIN, 5)
    assert [f[0] for f in found] == [good]
    said = capsys.readouterr().out
    assert str(bad) in said and "may delete that file" in said
    good.unlink()
    with pytest.raises(start.StartError) as e:   # only the invalid one is left
        start.wait_for_admission(copy, PERSON, ORIGIN, 5)
    assert str(bad) in str(e.value) and "may delete that file" in str(e.value)


def test_an_unreadable_helper_key_in_the_copy_is_a_plain_line(tmp_path):
    copy = a_copy(tmp_path)
    (copy.keys_dir / f"{PERSON}.key").write_text("this is not a key")
    with pytest.raises(start.StartError) as e:
        start.carrier_public_b64(copy, PERSON)
    assert "not a readable private key" in str(e.value) and "nothing was signed or changed" in str(e.value)


def test_a_process_that_ends_between_the_check_and_the_stop_is_a_stop_not_a_traceback(tmp_path, monkeypatch, capsys):
    home = start.Home(tmp_path / "kit")
    home.root.mkdir()
    start.write_json(home.page, {"up": True, "pid": 2 ** 22 + 12345, "port": 1, "copy": str(home.copy)})
    real_kill = os.kill
    monkeypatch.setattr(start, "page_pid", lambda h: 2 ** 22 + 12345)

    def kill(pid, sig):
        if sig == 15:
            raise ProcessLookupError
        return real_kill(pid, sig)

    monkeypatch.setattr(os, "kill", kill)
    assert start.stop_everything(home) == 0
    assert "The page server: stopped" in capsys.readouterr().out
