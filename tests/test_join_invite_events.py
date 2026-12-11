"""`join invite --events --owner-key-stdin` (docs/join.md, "Confirming in the app"): the owner's side of `join` for the
desktop app. One JSON object per line on stdout and nothing else; the answers to the key id and fingerprint checks come
as JSON lines on stdin, and after a yes the owner key as one more line. The real `join` script with pipes, in temporary
folders (the worlds of `test_join.py` and `test_join_github.py`); HOME is a temporary folder; the joining machine runs
under a pseudo-terminal as in the other join tests. The owner key is a test key made here. Every process a test starts
is stopped by its process id."""

import contextlib
import json
import os
import select
import signal
import subprocess
import time

import pytest
from cryptography.hazmat.primitives import serialization

from gatekeeper import copy as copy_mod, githubkeys, join, keys
from gatekeeper.copy import Copy
from test_join import (ENV, JOIN, NEW_COPY, PASSPHRASE, TEST_FOLDERS, World,  # noqa: F401
                       home_is_a_temporary_folder, nothing_left_running_at_the_end, processes_naming, world)
from test_join_github import GWorld, LOGIN, PERSON, add_user, github, installed, world_of  # noqa: F401


def pem_of(private) -> str:
    return private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode()


class EventsRun:
    """`join invite ... --events --owner-key-stdin` with pipes: lines in, JSON events out."""

    def __init__(self, world, *extra, name=NEW_COPY, flags=("--events", "--owner-key-stdin")):
        argv = ["invite", "--home", str(world.oh.root), "--key", str(world.key), *(["--name", name] if name else []),
                *extra, *flags]
        env = {**ENV, "HOME": str(world.fake_home), **getattr(world, "env", {})}
        self.proc = subprocess.Popen([str(JOIN), *argv], cwd=world.owner_project, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.raw, self.events, self.buffer = [], [], b""

    def event(self, name, timeout=120):
        """The next event; it must be `name` (the ones before it are kept in `events`)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            while b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                self.raw.append(line)
                found = json.loads(line)   # every line of stdout is JSON, or this raises
                assert isinstance(found, dict) and "event" in found, line
                self.events.append(found)
                if found["event"] == name:
                    return found
                if name != "say" and found["event"] in ("error", "refused", "admitted"):
                    raise AssertionError(f"waited for {name}; got {found}")
            ready, _, _ = select.select([self.proc.stdout], [], [], 0.2)
            if ready:
                chunk = os.read(self.proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                self.buffer += chunk
        raise AssertionError(f"waited for the event {name}; saw {self.events}")

    def send(self, obj):
        self.proc.stdin.write((json.dumps(obj) + "\n").encode())
        self.proc.stdin.flush()

    def send_raw(self, text):
        self.proc.stdin.write(text.encode())
        self.proc.stdin.flush()

    def finish(self, timeout=60):
        self.proc.stdin.close()
        code = self.proc.wait(timeout=timeout)
        rest = self.proc.stdout.read()
        for line in (self.buffer + rest).split(b"\n"):
            if line.strip():
                self.raw.append(line)
                self.events.append(json.loads(line))
        return code, self.events

    def abandon(self):
        if self.proc.poll() is None:
            with contextlib.suppress(OSError):
                self.proc.kill()
            with contextlib.suppress(Exception):
                self.proc.wait(timeout=10)


@pytest.fixture
def runs():
    made = []
    yield made
    for r in made:
        r.abandon()


def events_invite(world, runs, *extra, **kw):
    r = EventsRun(world, *extra, **kw)
    runs.append(r)
    return r


def helper_slip(world):
    book, errors = copy_mod.load_slipbook(Copy.open(world.oh.copy))
    assert errors == []
    return book.current(NEW_COPY + "-helper")


def join_and_carry(world, code, joiner="join"):
    jn = world.join(code) if joiner == "join" else world.gjoin(code)
    jn.expect("Waiting for the owner to admit")
    request = json.loads(world.request_path(world.jh).read_text())
    world.carry()
    return jn, request


# ---- a machine ---------------------------------------------------------------------------------------------

def test_a_yes_and_the_owner_key_on_stdin_admit_the_machine_and_nothing_is_asked_in_a_terminal(world, runs):
    world.make_owner()
    inv = events_invite(world, runs)
    made = inv.event("invite")
    assert made["copy"] == NEW_COPY and made["github"] is None and made["person"] is None
    assert made["code"].startswith("rj1.") and made["code"] in made["join_line"] and str(JOIN) in made["join_line"]
    inv.event("waiting")
    jn, request = join_and_carry(world, made["code"])
    asked = inv.event("request")
    assert asked["copy"] == NEW_COPY and asked["key_id"] == join.group4(request["key_id"])
    assert "fingerprint" not in asked and asked["owner_key_file"] == "encrypted"
    inv.send({"answer": "yes"})
    inv.send({"owner_key_pem": pem_of(world.private)})
    done = inv.event("admitted")
    assert done["copy"] == NEW_COPY and done["already"] is False
    code, events = inv.finish()
    assert code == 0, events
    slip = helper_slip(world)
    assert slip is not None and slip.copy == NEW_COPY and not slip.is_person
    everything = b"".join(inv.raw).decode()
    assert "BEGIN" not in everything and PASSPHRASE not in everything
    assert not [e for e in events if e["event"] in ("error", "refused")]


def test_a_no_admits_nothing_and_the_event_is_refused(world, runs):
    world.make_owner()
    inv = events_invite(world, runs)
    made = inv.event("invite")
    join_and_carry(world, made["code"])
    inv.event("request")
    inv.send({"answer": "no"})
    refused = inv.event("refused")
    assert refused["copy"] == NEW_COPY and "Nothing was admitted" in refused["text"]
    code, _events = inv.finish()
    assert code == 1 and helper_slip(world) is None


@pytest.mark.parametrize("line", ["", "yes\n", '{"answer": "maybe"}\n', '{"answer": true}\n', "[1]\n"])
def test_an_answer_line_that_is_not_yes_or_no_in_json_admits_nothing(world, runs, line):
    world.make_owner()
    inv = events_invite(world, runs)
    made = inv.event("invite")
    join_and_carry(world, made["code"])
    inv.event("request")
    if line:
        inv.send_raw(line)
    else:   # no line at all: the app went away
        inv.proc.stdin.close()
    inv.event("error")
    code, _events = inv.finish()
    assert code == 1 and helper_slip(world) is None


def test_a_bad_owner_key_line_signs_nothing(world, runs):
    world.make_owner()
    other, _public = keys.generate_keypair()
    lines = ['not json\n', '{"owner_key_pem": 5}\n', '{"owner_key_pem": "-----BEGIN PRIVATE KEY-----\\nnope"}\n',
             json.dumps({"owner_key_pem": pem_of(other)}) + "\n"]   # the last is a good key, but not this team's
    for n, line in enumerate(lines):
        inv = events_invite(world, runs)   # a run after the first reads the request already there
        made = inv.event("invite")
        if n == 0:
            join_and_carry(world, made["code"])
        inv.event("request")
        inv.send({"answer": "yes"})
        inv.send_raw(line)
        failed = inv.event("error")
        assert "owner key" in failed["text"].lower() and "BEGIN" not in failed["text"]
        code, _events = inv.finish()
        assert code == 1 and helper_slip(world) is None
        assert b"nope" not in b"".join(inv.raw)


def test_events_and_owner_key_stdin_come_together(world, runs):
    world.make_owner()
    for flags in (("--events",), ("--owner-key-stdin",)):
        r = events_invite(world, runs, flags=flags)
        code = r.proc.wait(timeout=60)
        out = b"".join(r.proc.stdout.readlines()).decode()
        assert code == 1
        if "--events" in flags:   # the error comes as an event; without it, as plain stderr text
            assert json.loads(out.strip().splitlines()[-1])["event"] == "error"
        assert helper_slip(world) is None


def test_the_say_events_are_the_lines_the_terminal_prints_and_the_plain_command_is_unchanged(world, runs):
    world.make_owner()
    inv = world.invite()   # the plain command, under a terminal: the invite and its lines
    world.code_of(inv)
    inv.expect("carries on")
    terminal_lines = [l.strip() for l in inv.seen.splitlines() if l.strip()]
    inv.abandon()
    ev = events_invite(world, runs)
    ev.event("waiting")
    said = [e["text"].strip() for e in ev.events if e["event"] == "say"]
    assert said == terminal_lines
    assert [e["event"] for e in ev.events if e["event"] != "say"] == ["invite", "waiting"]


# ---- a person who signs with GitHub ---------------------------------------------------------------------

def test_one_yes_covers_the_key_id_and_the_fingerprint_for_a_github_teammate(world_of, github, runs):
    world = world_of(access="404")
    _app_private, app_key = add_user(github)
    world.make_owner()
    inv = events_invite(world, runs, "--github", LOGIN, "--person", PERSON)
    made = inv.event("invite")
    assert made["github"] == LOGIN and made["person"] == PERSON
    assert f"--github {LOGIN} --person {PERSON}" in made["join_line"]
    jn, request = join_and_carry(world, made["code"], joiner="gjoin")
    asked = inv.event("request")
    assert asked["github"] == LOGIN and asked["person"] == PERSON and asked["copy"] == NEW_COPY
    assert asked["fingerprint"] == githubkeys.key_fingerprint(app_key)
    assert asked["key_id"] == join.group4(request["key_id"])
    inv.send({"answer": "yes"})
    inv.send({"owner_key_pem": pem_of(world.private)})
    inv.event("admitted")
    code, events = inv.finish()
    assert code == 0, events
    person = installed(world.oh.copy, PERSON)
    assert person.form == "github" and person.is_login(LOGIN) and person.github_key == app_key
    assert helper_slip(world) is not None
    assert len([e for e in events if e["event"] == "request"]) == 1


def test_a_no_for_a_github_teammate_signs_nothing(world_of, github, runs):
    world = world_of(access="404")
    add_user(github)
    world.make_owner()
    inv = events_invite(world, runs, "--github", LOGIN, "--person", PERSON)
    made = inv.event("invite")
    join_and_carry(world, made["code"], joiner="gjoin")
    inv.event("request")
    inv.send({"answer": "no"})
    inv.event("refused")
    code, _events = inv.finish()
    assert code == 1 and installed(world.oh.copy, PERSON) is None and helper_slip(world) is None


# ---- a home the app owns: its start.json has no key (the owner key is in the Keychain) ---------------------------

class _Args:
    def __init__(self, home, owner_key_stdin, key=None):
        self.home, self.key, self.owner_key_stdin = str(home), key, owner_key_stdin


@pytest.fixture
def judge_home(tmp_path, monkeypatch):
    from gatekeeper import start
    project = tmp_path / "project"
    project.mkdir()
    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "start.json").write_text(json.dumps({"judge": True, "project": str(project), "person": "judge", "copy": "judge-laptop",
                                                "helper": "judge-laptop-helper", "home": str(kit), "owned": True}))
    monkeypatch.setattr(start, "project_of", lambda cwd: project)
    return kit


def test_an_owned_home_with_the_owner_key_on_stdin_needs_no_key_path(judge_home):
    home, saved, key_path = join.owner_home(_Args(judge_home, True))
    assert saved["person"] == "judge" and key_path is None


def test_an_owned_home_without_stdin_says_in_one_line_the_key_is_kept_by_the_app(judge_home):
    with pytest.raises(join.JoinError) as e:
        join.owner_home(_Args(judge_home, False))
    assert str(e.value) == join.OWNER_KEY_KEPT_BY_APP and "kept by the app" in str(e.value)
