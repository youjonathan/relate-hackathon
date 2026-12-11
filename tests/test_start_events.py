"""`start --events` and `start --owner-key-stdin` (docs/start.md, "Starting in the app").

Every run is the real `start` script with a pipe on stdin and stdout (no terminal), in a temporary HOME, a temporary git
project and a temporary --home; GitHub is the stand-in of `test_githubkeys.py` (`RELATE_GITHUB_API`) and `gh` is a fake.
Nothing here reads or writes the real ~/.config/relate-hackathon. Every process a run starts is stopped by `--stop`, then
by process id for anything that names the test's folder."""

import base64
import contextlib
import json
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from gatekeeper import githubkeys, keys
from test_githubkeys import StandIn, fake_gh, new_ssh_key
from test_start import processes_naming

REPO = Path(__file__).resolve().parent.parent
START = REPO / "start"
LOGIN = "jonathan-gh"
PERSON = "jonathan"
STEPS = ["copy", "page", "slips", "up", "hooks", "done"]
FOLDERS = []


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    left = processes_naming(FOLDERS)
    for pid, _cmd in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    assert not left, f"processes of this run's test folders were left running: {left}"


def pem_of(private) -> str:
    return private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode("ascii")


def key_line(private) -> str:
    return json.dumps({"owner_key_pem": pem_of(private)}) + "\n"


class World:
    def __init__(self):
        self.base = Path(tempfile.mkdtemp(prefix="start-events-", dir="/tmp")).resolve()
        FOLDERS.append(self.base)
        self.hm = self.base / "home-dir"      # HOME
        self.hm.mkdir()
        self.project = self.base / "project"
        self.project.mkdir()
        self.kit = self.base / "kit-home"      # --home
        git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=self.project,
                                        check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        (self.project / "README.md").write_text("# project\n")
        git("add", "README.md")
        git("commit", "-q", "-m", "first")
        self.github = StandIn()
        self.app_private, self.app_key = new_ssh_key()
        self.github.add_user(LOGIN, 4242, relate_keys=[(self.app_key, 1)])
        self.fp = githubkeys.key_fingerprint(self.app_key)
        folder = self.base / "fakebin"
        folder.mkdir()
        fake_gh(folder)
        self.env = {**os.environ, "HOME": str(self.hm), "DO_NOT_TRACK": "1", "RELATE_GITHUB_API": self.github.url,
                    "PATH": f"{folder}:{os.environ['PATH']}"}
        self.owner = keys.generate_keypair()[0]
        self.config = self.hm / ".config" / "relate-hackathon"

    def args(self, *extra, events=True, stdin_key=True, github=True, person=True, fingerprint=True):
        a = ["--home", str(self.kit), "--no-open"]
        if events:
            a.append("--events")
        if stdin_key:
            a.append("--owner-key-stdin")
        if github:
            a += ["--github", LOGIN]
        if github and fingerprint:
            a += ["--key-fingerprint", self.fp]
        if person:
            a += ["--person", PERSON]
        return [*a, *extra]

    def run(self, args, stdin_text="", timeout=180):
        done = subprocess.run([str(START), *args], cwd=self.project, env=self.env, input=stdin_text, capture_output=True,
                              text=True, timeout=timeout)
        return done.returncode, done.stdout, done.stderr

    def events(self, args, stdin_text="", timeout=180):
        code, out, err = self.run(args, stdin_text, timeout)
        lines = out.splitlines()
        parsed = []
        for line in lines:
            ev = json.loads(line)   # every stdout line is one JSON object, nothing else
            assert isinstance(ev, dict) and isinstance(ev.get("event"), str), line
            parsed.append(ev)
        return code, parsed, err

    def stop(self):
        with contextlib.suppress(Exception):
            self.run(["--stop", "--home", str(self.kit)], timeout=120)
        end = time.monotonic() + 20
        while time.monotonic() < end:
            left = processes_naming([self.base])
            if not left:
                break
            for pid, _cmd in left:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGTERM)
            time.sleep(0.3)
        for pid, _cmd in processes_naming([self.base]):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        self.github.close()


@pytest.fixture
def world():
    w = World()
    try:
        yield w
    finally:
        w.stop()


def nothing_made(w: World):
    assert not w.kit.exists()
    assert not w.config.exists()


def test_a_run_with_events_and_the_owner_key_on_stdin_says_its_steps_and_never_touches_owner_key(world):
    w = world
    w.config.mkdir(parents=True)
    old = w.config / "owner.key"
    old.write_bytes(b"NOT A KEY: start must never read or write this file\n")
    before = old.read_bytes()
    code, evs, err = w.events(w.args(), key_line(w.owner))
    assert code == 0, (evs, err)
    kinds = {e["event"] for e in evs}
    assert kinds <= {"say", "step"}, kinds
    steps = [e for e in evs if e["event"] == "step"]
    assert [s["key"] for s in steps] == STEPS
    assert all(isinstance(s["text"], str) and s["text"] for s in steps)
    done = steps[-1]
    assert Path(done["home"]).resolve() == w.kit.resolve()
    assert Path(done["copy"]).is_dir() and done["copy"].startswith(done["home"])
    assert isinstance(done["port"], int) and done["project"] == str(w.project)
    assert all(isinstance(e["text"], str) for e in evs if e["event"] == "say")
    assert any("Ready" in e["text"] for e in evs if e["event"] == "say")
    # the key: owner.key untouched, owner.pub is the given key's, and nothing carries the private key
    assert old.read_bytes() == before
    assert sorted(p.name for p in w.config.iterdir()) == ["owner.key", "owner.pub"]
    assert (w.config / "owner.pub").read_text().strip() == keys.public_key_b64(w.owner.public_key())
    everything = json.dumps(evs) + err
    for secret in (pem_of(w.owner), base64.b64encode(w.owner.private_bytes_raw()).decode("ascii")):
        assert secret not in everything and secret.strip().splitlines()[-1] not in everything
    for p in w.kit.rglob("*"):
        if p.is_file() and p.stat().st_size < 1_000_000:
            assert pem_of(w.owner).splitlines()[1].encode() not in p.read_bytes(), p   # other keys (the copy's own carrier key) are fine
    # a second run changes nothing: the same lines on the command line as events say (no flags: today's output)
    code, again, err = w.events(w.args(), key_line(w.owner))
    assert code == 0, (again, err)
    assert [s["key"] for s in again if s["event"] == "step"] == STEPS
    said = [e["text"].strip() for e in again if e["event"] == "say" and e["text"].strip()]
    code, plain, err = w.run(w.args(events=False), key_line(w.owner))
    assert code == 0, (plain, err)
    assert [line.strip() for line in plain.splitlines() if line.strip()] == said
    assert old.read_bytes() == before


@pytest.mark.parametrize("given", [
    "",
    "this is not json\n",
    '{"nothing": 1}\n',
    '{"owner_key_pem": "junk"}\n',
    json.dumps({"owner_key_pem": rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()}) + "\n",
    "x" * 70000 + "\n",
])
def test_a_bad_owner_key_line_is_refused_in_one_line_and_nothing_is_made(world, given):
    w = world
    code, evs, _err = w.events(w.args(), given)
    assert code == 1
    assert [e["event"] for e in evs] == ["error"], evs
    assert "\n" not in evs[0]["text"] and evs[0]["text"]
    assert "junk" not in evs[0]["text"] and "BEGIN" not in evs[0]["text"]
    nothing_made(w)
    code, out, err = w.run(w.args(events=False), given)
    assert code == 1 and out == "" and len(err.strip().splitlines()) == 1, (out, err)
    nothing_made(w)


def test_with_events_it_never_asks_what_it_cannot_ask(world):
    w = world
    for kwargs, word in (({"person": False}, "--person"), ({"github": False, "fingerprint": False}, "--github")):
        code, evs, _ = w.events(w.args(**kwargs), key_line(w.owner))
        assert code == 1 and [e["event"] for e in evs] == ["error"] and word in evs[0]["text"], evs
        nothing_made(w)


def test_without_the_apps_fingerprint_the_question_becomes_an_error_event(world):
    w = world
    code, evs, _ = w.events(w.args(fingerprint=False), key_line(w.owner))
    assert code == 1
    assert evs[-1]["event"] == "error" and "cannot ask" in evs[-1]["text"], evs[-1]
    assert not any(e["event"] == "step" and e["key"] in ("slips", "done") for e in evs)


def test_an_owner_pub_of_another_key_stops_the_run_and_is_never_overwritten(world):
    w = world
    w.config.mkdir(parents=True)
    other = keys.generate_keypair()[1]
    keys.save_public_key(other, w.config / "owner.pub")
    before = (w.config / "owner.pub").read_text()
    code, evs, _ = w.events(w.args(), key_line(w.owner))
    assert code == 1 and evs[-1]["event"] == "error" and not any(e["event"] == "step" for e in evs), evs
    assert "another owner key" in evs[-1]["text"]
    assert (w.config / "owner.pub").read_text() == before
    assert not w.kit.exists()


def test_the_plain_command_line_has_the_same_flags_and_help(world):
    code, out, _ = world.run(["--help"])
    assert code == 0 and "--events" in out and "--owner-key-stdin" in out
    for old in ("--person", "--key", "--home", "--mode", "--port", "--github", "--share", "--no-open", "--stop"):
        assert old in out


class _Reached(Exception):
    """Raised by the stand-in for the first check after the copy-name check: the run got past it."""


def test_a_kit_kept_for_one_name_wins_for_the_person_and_the_copy_name_too(tmp_path, monkeypatch):
    """`start --person jonathanyou --events` in a kit kept for `jonathan` is not refused with "names a different copy":
    the kept name is the person for the whole run (the copy and helper names follow it)."""
    from gatekeeper import start
    project = tmp_path / "project"
    project.mkdir()
    (project / ".git").mkdir()
    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "start.json").write_text(json.dumps({
        "version": 1, "project": str(project.resolve()), "person": "jonathan", "copy": "jonathan-laptop",
        "helper": "jonathan-laptop-helper", "port": 8790, "key": str(tmp_path / "owner.key"), "mode": "tell",
        "home": str(kit), "share": "folder"}))
    seen = {}

    def stop_here(key_path, person, *a, **k):
        seen["person"] = person
        raise _Reached

    monkeypatch.setattr(start, "project_of", lambda cwd: project.resolve())
    monkeypatch.setattr(start, "check_owner_key", stop_here)
    monkeypatch.setattr(start, "GIVEN_OWNER_KEY", None)
    args = start.build_parser().parse_args(["--home", str(kit), "--events", "--github", LOGIN, "--person", "jonathanyou"])
    with pytest.raises(_Reached):
        start.run(args)
    assert seen["person"] == "jonathan"


def test_a_judge_owned_home_has_no_key_in_start_json_and_start_does_not_need_one(tmp_path, monkeypatch):
    from gatekeeper import start
    project = tmp_path / "project"
    project.mkdir()
    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "start.json").write_text(json.dumps({
        "version": 1, "project": str(project.resolve()), "person": "judge", "copy": "judge-laptop",
        "helper": "judge-laptop-helper", "port": None, "mode": "tell", "home": str(kit), "owned": True}))
    monkeypatch.setattr(start, "project_of", lambda cwd: project.resolve())
    monkeypatch.setattr(start, "check_owner_key", lambda *a, **k: (_ for _ in ()).throw(_Reached()))
    monkeypatch.setattr(start, "GIVEN_OWNER_KEY", None)
    args = start.build_parser().parse_args(["--home", str(kit), "--github", LOGIN, "--person", "judge"])
    with pytest.raises(_Reached):   # not a KeyError on saved["key"]
        start.run(args)


def test_the_public_repo_ask_event_is_a_short_paragraph_with_no_terminal_flag(monkeypatch):
    from gatekeeper import start
    sent = []
    monkeypatch.setattr(start, "EVENTS", SimpleNamespace(send=lambda name, **f: sent.append((name, f))))
    monkeypatch.setattr(start, "GIVEN_ANSWERS", {})
    url = "https://github.com/team/pantry-weekend"
    for seen in ("public", "unknown"):
        sent.clear()
        monkeypatch.setattr(start, "repo_visibility", lambda u, also=(): seen)
        with pytest.raises(start.Asked):
            start.publish_step(url, None)
        (name, fields), = sent
        text = fields["text"]
        assert name == "ask" and fields["key"] == "publish" and url in text
        assert len(text) < 600 and "--" not in text and text.endswith("Push the team's plan to this repo?")
