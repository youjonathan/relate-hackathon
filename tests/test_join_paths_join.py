"""Piece A of the three ways to join (the `join_paths` switch): `join --no-project`, `--request-only`, `--events`, the
owner's invite file and install line, and the person bound to the invite. The real `join` under a pseudo-terminal (the
owner's side, as `tests/test_join.py` does) or with its output in a file (`--events`), two homes on this Mac under a
temporary `HOME`. Every child starts with `python -m gatekeeper.join` and an environment of the test's own (the
off-case fixture's `PYTHONPATH` and switch file, or `RELATE_SWITCHES_ON=join_paths`), so the shipped switches file
never decides a result. Every process a test starts (`up` included) is stopped by its process id."""

import contextlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import test_always_on
from gatekeeper import invitecodes, join, keys, start
from test_join import (CODE_RE, NEEDS_PTY, KINDS_SHA, NEW_COPY, OWNER_COPY, PASSPHRASE, REPO, TEST_FOLDERS, Run, World,  # noqa: F401
                       answer_question, home_is_a_temporary_folder, processes_naming, wait_for)
from test_join_github import (LOGIN, PERSON, add_user, github, installed, nothing_left_running_at_the_end,  # noqa: F401
                              world_of)

TEAMMATE, TEAM_LOGIN = "emma", "emma-gh"


def env_on() -> dict:
    return {**test_always_on.ENV, "RELATE_SWITCHES_ON": "join_paths"}


class PRun(Run):
    """A `join` run under a pseudo-terminal with an environment of the test's own."""

    def __init__(self, argv, cwd, home_dir, env):
        env = {**env, "HOME": str(home_dir)}
        if os.name == "nt":
            pytest.skip(NEEDS_PTY)
        import pty   # POSIX only: the pseudo-terminal that carries the passphrase prompt
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(sys.executable, [sys.executable, "-m", "gatekeeper.join", *argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof = "", 0, False


class EventsRun:
    """`join ... --events` with its stdout and stderr in files: what a desktop app would read."""

    def __init__(self, argv, cwd, home_dir, env, base, tag):
        self.out_path, self.err_path = base / f"{tag}.out", base / f"{tag}.err"
        with open(self.out_path, "wb") as out, open(self.err_path, "wb") as err:
            self.proc = subprocess.Popen([sys.executable, "-m", "gatekeeper.join", *argv, "--events"], cwd=str(cwd),
                                         env={**env, "HOME": str(home_dir)}, stdin=subprocess.DEVNULL, stdout=out,
                                         stderr=err)

    def lines(self):
        text = self.out_path.read_text(encoding="utf-8")
        whole = text.split("\n")[:-1] if text else []
        assert text == "" or text.endswith("\n"), f"a half line on stdout: {text[-200:]!r}"
        return [json.loads(line) for line in whole]   # every line must be JSON

    def names(self):
        return [e["event"] for e in self.lines() if e["event"] != "say"]

    def wait_event(self, name, timeout=120):
        return wait_for(lambda: next((e for e in self.lines() if e["event"] == name), None), f"the {name} event",
                        timeout=timeout, step=0.2)

    def finish(self, timeout=180):
        end = time.monotonic() + timeout
        while self.proc.poll() is None and time.monotonic() < end:
            time.sleep(0.2)
        assert self.proc.poll() is not None, f"did not end; saw {self.out_path.read_text()!r}"
        return self.proc.returncode

    def abandon(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=10)
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)


class JWorld(World):
    def __init__(self, env):
        super().__init__()
        self.env = env

    def run(self, argv, cwd):
        r = PRun(argv, cwd, self.fake_home, self.env)
        self.runs.append(r)
        return r

    def events(self, argv, cwd, tag):
        r = EventsRun(argv, cwd, self.fake_home, self.env, self.base, tag)
        self.runs.append(r)
        return r

    def command(self, argv, cwd):
        return subprocess.run([sys.executable, "-m", "gatekeeper.join", *argv], cwd=str(cwd), capture_output=True,
                              text=True, timeout=180, env={**self.env, "HOME": str(self.fake_home)})

    def projectless(self) -> Path:
        return self.fake_home / ".local" / "share" / start.PRODUCT_NAME / "no-project"


@pytest.fixture
def jworld():
    w = JWorld(env_on())
    try:
        yield w
    finally:
        w.cleanup()


def one_code(r):
    """The code in a `join invite` run's output; with the install line the same code is shown twice."""
    r.expect("Waiting for")
    found = set(CODE_RE.findall(r.seen))
    assert len(found) == 1, r.seen
    return found.pop()


def bare_code(copy=NEW_COPY):
    """A code for a joining machine that needs no owner (the owner key is made here and never used again)."""
    return join.make_code(keys.generate_keypair()[1], KINDS_SHA, copy, secrets.token_hex(8))


def owner_admits(w, inv, home=None, name=NEW_COPY, key_id=None):
    """The owner's yes: carry the request over, answer the key id question, type the passphrase, carry the slips back."""
    home = home or w.jh
    wait_for(lambda: (home.shared / "joins" / f"{name}.json").exists(), "the request")
    w.carry()
    answer_question(inv, key_id)
    asked = re.search(r"should show the key id ([0-9a-f ]+)\.", inv.flat()).group(1).strip()
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code, out = inv.finish(timeout=120)
    assert code == 0 and PASSPHRASE not in out, out
    w.carry()
    return asked


def command_of(pid):
    return subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=30).stdout


def stop(w, home):
    done = w.command(["--stop", "--home", str(home.root)], w.joiner_project)
    assert done.returncode == 0 and "up: stopped" in done.stdout, (done.stdout, done.stderr)


# ---- A1, A2: no project ------------------------------------------------------------------------------------

def test_a1_no_project_joins_end_to_end_and_ignores_the_folder_it_stands_in(jworld):
    w = jworld
    w.make_owner()
    w.jh = start.Home(w.projectless())
    assert invitecodes.projectless_home() == Path(os.environ["HOME"]) / ".local" / "share" / start.PRODUCT_NAME / "no-project"
    inv = w.invite()
    code = one_code(inv)
    jn = w.run([code, "--no-project", "--person", TEAMMATE], w.joiner_project)
    jn.expect("Tell the owner this machine's key id: ")
    jn.expect("Waiting for the owner to admit")
    owner_admits(w, inv)
    jn.expect("Ready.")
    code_, out = jn.finish()
    flat = " ".join(out.split())
    assert code_ == 0 and "no project folder" in flat and "No AI helper on this laptop is told" in flat, out
    assert "Hooks:" not in out and "CLAUDE.md" not in out
    saved = json.loads((w.jh.root / "join.json").read_text())
    assert saved["project"] is None and saved["role"] == "joiner" and saved["person"] == TEAMMATE
    up = start.up_pid(w.jh.copy)
    assert up is not None
    cmd = command_of(up)
    assert "gatekeeper up" in cmd and "--project" not in cmd, cmd
    repo = w.joiner_project
    assert not [n for n in (".claude", ".relate-hook", ".codex", "CLAUDE.md") if (repo / n).exists()]
    assert subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--ignored"], capture_output=True,
                          text=True).stdout == ""
    stop(w, w.jh)
    assert start.up_pid(w.jh.copy) is None


def test_a2_outside_any_git_repo_it_does_the_same_and_says_so(jworld):
    w = jworld
    w.make_owner()
    w.jh = start.Home(w.projectless())
    nogit = w.base / "not-a-repo"
    nogit.mkdir()
    inv = w.invite()
    code = one_code(inv)
    jn = w.run([code, "--person", TEAMMATE], nogit)
    jn.expect("Tell the owner this machine's key id: ")
    owner_admits(w, inv)
    jn.expect("Ready.")
    code_, out = jn.finish()
    assert code_ == 0 and join.WORDS["no_repo"] in " ".join(out.split()), out
    assert json.loads((w.jh.root / "join.json").read_text())["project"] is None
    assert "--project" not in command_of(start.up_pid(w.jh.copy))
    # a project run on a home that joined with no project is refused in one line, nothing changed
    before = {n: (w.jh.root / n).read_bytes() for n in ("join.json",)}
    again = w.command([code, "--home", str(w.jh.root), "--person", TEAMMATE], w.joiner_project)
    assert again.returncode == 1 and "joined with no project folder" in again.stderr, (again.stdout, again.stderr)
    assert {n: (w.jh.root / n).read_bytes() for n in before} == before
    stop(w, w.jh)


def test_a1_a_home_that_joined_with_a_project_refuses_no_project(jworld):
    w = jworld
    home = w.base / "some-home"
    home.mkdir()
    (home / "join.json").write_text(json.dumps({"version": 1, "role": "joiner", "project": "/somewhere/proj"}))
    done = w.command([bare_code(), "--home", str(home), "--person", TEAMMATE, "--no-project"], w.joiner_project)
    assert done.returncode == 1 and "joined with the project at /somewhere/proj" in done.stderr, done.stderr
    assert sorted(p.name for p in home.iterdir()) == ["join.json"]


# ---- A3: request only --------------------------------------------------------------------------------------

def test_a3_request_only_makes_the_request_installs_nothing_and_the_next_run_carries_on(jworld):
    w = jworld
    w.make_owner()
    inv = w.invite()
    code = one_code(inv)
    argv = [code, "--home", str(w.jh.root), "--person", TEAMMATE]
    first = w.run([*argv, "--request-only"], w.joiner_project)
    code_, out = first.finish()
    assert code_ == 0 and "Tell the owner this machine's key id: " in out and "Ready." not in out, out
    assert (w.jh.shared / "joins" / f"{NEW_COPY}.json").is_file() and start.up_pid(w.jh.copy) is None
    owner_admits(w, inv)   # the signed slip is now in the joiner's shared folder
    assert list((w.jh.shared / "slips").glob(f"{NEW_COPY}-helper*")), "the slip did not arrive"
    request = (w.jh.shared / "joins" / f"{NEW_COPY}.json").read_bytes()
    second = w.run([*argv, "--request-only"], w.joiner_project)
    code_, out = second.finish()
    assert code_ == 0 and "Ready." not in out, out
    assert installed(w.jh.copy, NEW_COPY + "-helper") is None, "request-only installed a slip"
    assert not list((w.jh.copy / "slips").glob(f"{NEW_COPY}-helper*"))
    assert start.up_pid(w.jh.copy) is None
    assert (w.jh.shared / "joins" / f"{NEW_COPY}.json").read_bytes() == request   # nothing made twice
    third = w.run([*argv, "--answer", "sentences=no"], w.joiner_project)   # no question in the way of "Ready."
    third.expect("Ready.")
    code_, out = third.finish()
    assert code_ == 0 and start.up_pid(w.jh.copy) is not None, out
    assert installed(w.jh.copy, NEW_COPY + "-helper") is not None
    stop(w, w.jh)


# ---- A4: events --------------------------------------------------------------------------------------------

def test_a4_events_for_a_normal_join_are_json_lines_with_the_owners_key_id(jworld):
    w = jworld
    w.make_owner()
    inv = w.invite()
    code = one_code(inv)
    ev = w.events([code, "--home", str(w.jh.root), "--person", TEAMMATE], w.joiner_project, "normal")
    key = ev.wait_event("key_id")
    ev.wait_event("waiting")
    asked = owner_admits(w, inv)
    assert ev.finish() == 0, ev.out_path.read_text()
    assert asked == key["grouped"] and key["key_id"] == asked.replace(" ", "") and len(key["key_id"]) == 16
    assert ev.names() == ["key_id", "waiting", "admitted", "offer", "ready"], ev.lines()   # the sentences, not asked: no terminal
    ready = [e for e in ev.lines() if e["event"] == "ready"][0]
    assert key["copy"] == NEW_COPY and key["person"] == TEAMMATE and key["github"] is None
    assert Path(key["home"]) == w.jh.root and Path(key["shared"]) == w.jh.shared
    assert ready["up_pid"] == start.up_pid(w.jh.copy) and Path(ready["copy_dir"]) == w.jh.copy
    assert Path(ready["project"]).resolve() == w.joiner_project.resolve()
    assert all(isinstance(e.get("text"), str) for e in ev.lines() if e["event"] == "say")
    stop(w, w.jh)


def test_a4_events_with_request_only_end_at_requested(jworld):
    w = jworld
    ev = w.events([bare_code(), "--home", str(w.jh.root), "--person", TEAMMATE, "--request-only"], w.joiner_project,
                  "reqonly")
    assert ev.finish() == 0
    assert ev.names() == ["key_id", "requested"], ev.lines()
    assert ev.lines()[-1] == {"event": "requested"}


def test_a4_a_bad_code_is_one_error_event_and_exit_1(jworld):
    w = jworld
    ev = w.events(["rj1.not-a-code", "--home", str(w.jh.root), "--person", TEAMMATE], w.joiner_project, "bad")
    assert ev.finish() == 1
    errors = [e for e in ev.lines() if e["event"] == "error"]
    assert len(errors) == 1 and errors[0]["stopped_waiting"] is False and errors[0]["text"], ev.lines()
    assert ev.names() == ["error"]
    assert not w.jh.root.exists()


def test_a4_a_missing_person_is_an_error_never_a_prompt(jworld):
    w = jworld
    ev = w.events([bare_code("emma-laptop"), "--home", str(w.jh.root)], w.joiner_project, "noperson")
    assert ev.finish() == 1
    assert ev.names() == ["error"] and "--person" in ev.lines()[-1]["text"], ev.lines()
    assert not (w.jh.root / "join.json").exists()


def test_a4_ctrl_c_during_the_wait_is_a_say_and_an_error_that_stopped_waiting(jworld):
    w = jworld
    ev = w.events([bare_code(), "--home", str(w.jh.root), "--person", TEAMMATE, "--wait-seconds", "600"],
                  w.joiner_project, "sigint")
    ev.wait_event("waiting")
    ev.proc.send_signal(signal.SIGINT)
    assert ev.finish(timeout=60) == 1
    lines = ev.lines()
    assert lines[-1]["event"] == "error" and lines[-1]["stopped_waiting"] is True, lines
    assert lines[-2]["event"] == "say" and lines[-2]["text"] == join.WORDS["stopped"], lines
    assert start.up_pid(w.jh.copy) is None and (w.jh.shared / "joins" / f"{NEW_COPY}.json").is_file()


# ---- A5, A5b: the owner's invite file and the person --------------------------------------------------------

def test_a5_a_github_invite_writes_its_file_and_the_install_line_and_the_off_case_is_as_it_was(join_paths_off):
    on, off = JWorld(env_on()), JWorld(dict(test_always_on.ENV))
    try:
        outputs = {}
        for tag, w in (("on", on), ("off", off)):
            w.make_owner()
            inv = w.invite("--github", TEAM_LOGIN, "--person", TEAMMATE)
            code = one_code(inv)
            outputs[tag] = (code, inv.seen, w)
        code, seen, w = outputs["on"]
        invites = list((w.oh.shared / "invites").glob("*.json"))
        parsed = invitecodes.parse_code(code)
        assert [p.name for p in invites] == [f"{TEAM_LOGIN}.{parsed['invite']}.json"]
        found = invitecodes.find_invites(w.oh.shared, TEAM_LOGIN, KINDS_SHA)
        assert len(found) == 1 and found[0]["code"] == code and found[0]["person"] == TEAMMATE, found
        entry = {"github": TEAM_LOGIN, "person": TEAMMATE}
        assert invitecodes.install_line(code, NEW_COPY, entry) in seen
        assert seen.index(invitecodes.invite_line(code, NEW_COPY, entry)) < seen.index("curl -fsSL")
        assert join.WORDS["invite_file"].format(login=TEAM_LOGIN) in " ".join(seen.split())
        off_code, off_seen, off_w = outputs["off"]
        assert not (off_w.oh.shared / "invites").exists()
        assert "curl" not in off_seen and invitecodes.install_line(off_code, NEW_COPY, entry) not in off_seen

        def plain(text, code, world):
            text = text.replace(code, "CODE").replace(str(world.base), "BASE")
            drop = ("curl -fsSL", join.WORDS["install_lead"], join.WORDS["invite_file"].format(login=TEAM_LOGIN))
            return [ln for ln in text.splitlines() if ln.strip() and not any(d in " ".join(ln.split()) for d in drop)]
        assert plain(seen, code, w) == plain(off_seen, off_code, off_w)
    finally:
        on.cleanup()
        off.cleanup()


def test_a5b_a_request_whose_person_differs_from_the_invites_is_refused_and_nothing_is_signed(jworld):
    w = jworld
    w.make_owner()
    inv = w.invite("--github", TEAM_LOGIN, "--person", TEAMMATE)
    code = one_code(inv)
    req = w.run([code, "--home", str(w.jh.root), "--person", "someone-else", "--github", TEAM_LOGIN,
                 "--request-only"], w.joiner_project)
    assert req.finish()[0] == 0
    wait_for(lambda: (w.jh.shared / "joins" / f"{NEW_COPY}.json").exists(), "the request")
    w.carry()
    code_, out = inv.finish(timeout=120)
    flat = " ".join(out.split())
    assert code_ == 1 and f"This invite is for the person {TEAMMATE}, but the request names someone-else. Nothing was signed." in flat, out
    assert "Does it?" not in out and "Owner key passphrase" not in out
    for folder in (w.oh.copy / "slips", w.oh.shared / "slips"):
        assert not [p for p in folder.glob("*") if NEW_COPY in p.name or "someone-else" in p.name]


# ---- A6: GitHub, request first, admitted, then ready --------------------------------------------------------

def test_a6_a_github_request_made_request_only_and_admitted_reaches_ready_on_the_next_run(world_of, github):
    world = world_of()
    add_user(github)
    world.make_owner()
    inv = world.invite()
    code = world.code_of(inv)
    first = world.gjoin(code, "--request-only")
    code_, out = first.finish()
    assert code_ == 0 and "Tell the owner this machine's key id: " in out and f"sign in with GitHub as {LOGIN}" in " ".join(out.split()), out
    assert start.up_pid(world.jh.copy) is None
    wait_for(lambda: world.request_path(world.jh).exists(), "the request")
    request = json.loads(world.request_path(world.jh).read_text())
    world.carry()
    answer_question(inv, request["key_id"])
    inv.send("yes")
    inv.expect("Same? (yes/no)")
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish()
    assert code_ == 0, out
    world.carry()
    assert installed(world.jh.copy, PERSON) is None   # the owner's slips are in the shared folder, not installed
    second = world.gjoin(code, "--answer", "sentences=no")   # no question in the way of "Ready."
    second.expect("Ready.")
    code_, out = second.finish()
    assert code_ == 0 and f"slip for {PERSON} (GitHub account {LOGIN}) is installed" in " ".join(out.split()), out
    person_slip = installed(world.jh.copy, PERSON)
    assert person_slip.form == "github" and person_slip.is_login(LOGIN) and person_slip.copy == NEW_COPY
    assert installed(world.jh.copy, NEW_COPY + "-helper") is not None
    assert start.up_pid(world.jh.copy) is not None


# ---- tools/real-session/run.py counts distinct codes -------------------------------------------------------------

def test_the_real_session_runner_counts_distinct_codes():
    source = (REPO / "tools" / "real-session" / "run.py").read_text()
    assert "if len(set(found)) != 1:" in source and "if len(found) != 1:" not in source
    code = bare_code()
    shown = f"  join {code}\n  curl -fsSL https://example.test/install.sh | bash -s -- --join {code}\n"
    assert len(set(CODE_RE.findall(shown))) == 1 and len(CODE_RE.findall(shown)) == 2
