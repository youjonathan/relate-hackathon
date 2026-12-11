"""The three ways to join, each end to end, as a person would use it (the `join_paths` switch, on for every test):

1. the join code pasted into the desktop app (no Terminal on the joining machine),
2. GitHub sign-in alone (the invite file in the shared folder, carried by the bridge, found by `gatekeeper.desktop invites`),
3. the install line alone (`install.sh --join`'s join step).

Two machines on this Mac, each with a temporary `HOME` of its own (the owner's is `World.fake_home`, the joining
machine's is `joiner-fakehome` beside it). The owner's side runs under a pseudo-terminal as `tests/test_join.py` does,
GitHub is the stand-in of `tests/test_githubkeys.py` (`RELATE_GITHUB_API`), the joining side runs the exact command the
desktop app's runner builds (`desktop/joinrun.js` `joinArgs`, got through `node`) with its output in a file. No page
server, no browser, no Electron. Every process a test starts is stopped by its process id."""

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gatekeeper import githubkeys, hooks, invitecodes, invites, join, keys, start
from test_githubkeys import new_ssh_key
from test_install_sh import INSTALL, SYSTEM_PATH
from test_join import (KINDS_SHA, OWNER_COPY, PASSPHRASE, REPO, World, answer_question,  # noqa: F401
                       home_is_a_temporary_folder, wait_for)
from test_join_github import GWorld, github, nothing_left_running_at_the_end  # noqa: F401
from test_join_paths_join import EventsRun, command_of

BRIDGE = REPO / "tools" / "shared-bridge" / "bridge.py"
JOINRUN = REPO / "desktop" / "joinrun.js"
LOGIN, PERSON, UID = "emma-gh", "emma", 4343      # the teammate who signs in with GitHub (ways 1 and 2)
GH_COPY = "emma-laptop"                           # the copy `invites.make` names for a person with a login
M2_COPY = "emma-m2"                               # a copy name that gives its person by itself (way 3, no --person)


@pytest.fixture(autouse=True)
def switch_on(monkeypatch):
    """The in-process half of the owner's side (`invites.make`) reads the switch from this process's environment."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "join_paths")


class EWorld(GWorld):
    """The owner's machine as `GWorld` has it (its environment also has the switch on), and a joining machine whose
    `HOME` is a folder of its own; `jh` is that machine's no-project home unless a test sets it otherwise."""

    def __init__(self, gh):
        super().__init__(gh)
        self.env["RELATE_SWITCHES_ON"] = "join_paths"
        self.joiner_home_dir = self.base / "joiner-fakehome"
        self.joiner_home_dir.mkdir()
        self.jh = start.Home(self.joiner_home_dir / ".local" / "share" / start.PRODUCT_NAME / "no-project")
        self.procs = []

    def joiner_env(self, **extra):
        return {"PATH": os.environ["PATH"], "HOME": str(self.joiner_home_dir), "PYTHONPATH": str(REPO / "src"),
                "DO_NOT_TRACK": "1", "RELATE_SWITCHES_ON": "join_paths", **extra}

    def on_joiner(self, argv, **kw):
        """A `python -m` command of the joining machine, run to its end."""
        return subprocess.run([sys.executable, "-m", *argv], capture_output=True, text=True, timeout=120,
                              env=self.joiner_env(), cwd=str(self.joiner_home_dir), **kw)

    def desktop(self, *argv, stdin=""):
        done = self.on_joiner(["gatekeeper.desktop", *argv], input=stdin)
        assert done.returncode == 0, (argv, done.stdout, done.stderr)
        return json.loads(done.stdout)

    def bridge(self):
        """One round of the bridge between the owner's shared folder and the joining machine's (local mode)."""
        self.jh.shared.mkdir(parents=True, exist_ok=True)
        done = subprocess.run([sys.executable, str(BRIDGE), str(self.oh.shared), str(self.jh.shared), "--mine", OWNER_COPY,
                               "--once"], capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, (done.stdout, done.stderr)
        return done

    def app_run(self, tag, **opts):
        """The command the app's runner builds for `opts` (`desktop/joinrun.js`), run as the runner runs it: no project,
        the home folder as its folder, the child's output in a file."""
        args = join_args(**opts)
        run = AppRun(args, self.joiner_home_dir, self.joiner_env(), self.base, tag)
        self.runs.append(run)
        return run

    def stop_joiner(self, home=None):
        home = home or self.jh
        done = self.on_joiner(["gatekeeper.join", "--stop", "--home", str(home.root)])
        assert done.returncode == 0 and "up: stopped" in done.stdout, (done.stdout, done.stderr)
        assert start.up_pid(home.copy) is None

    def up_pids(self):
        return [pid for pid in (start.up_pid(self.oh.copy), start.up_pid(self.jh.copy)) if pid is not None]

    def cleanup(self):
        for proc in self.procs:   # each by its own process id
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
        super().cleanup()


class AppRun(EventsRun):
    """The joining machine's `python -u -m gatekeeper.join CODE --events ...` of the app's runner, output in files."""

    def __init__(self, args, cwd, env, base, tag):
        self.out_path, self.err_path = base / f"{tag}.out", base / f"{tag}.err"
        with open(self.out_path, "wb") as out, open(self.err_path, "wb") as err:
            self.proc = subprocess.Popen([sys.executable, *args], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                         stdout=out, stderr=err)


@pytest.fixture
def eworld(github):
    w = EWorld(github)
    try:
        yield w
    finally:
        w.cleanup()


def node_path() -> str:
    found = shutil.which("node") or next((p for p in (os.path.expanduser("~/.local/bin/node"), "/opt/homebrew/bin/node",
                                                     "/usr/local/bin/node") if os.access(p, os.X_OK)), None)
    assert found, "node is needed to get the app runner's arguments"
    return found


def join_args(**opts) -> list:
    """`joinArgs(opts)` of `desktop/joinrun.js`: what the app's runner runs after the python program."""
    script = "process.stdout.write(JSON.stringify(require(process.argv[1]).joinArgs(JSON.parse(process.argv[2]))))"
    done = subprocess.run([node_path(), "-e", script, str(JOINRUN), json.dumps(opts)], capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0, done.stderr
    args = json.loads(done.stdout)
    assert args[:5] == ["-u", "-m", "gatekeeper.join", opts["code"], "--events"] and "--no-project" in args, args
    return args


def add_teammate(gh):
    """The teammate's Relate key at the stand-in GitHub (the key the desktop app registered); returns its text."""
    private, text = new_ssh_key()
    gh.add_user(LOGIN, UID, relate_keys=[(text, 1)])
    return private, text


def the_code(inv):
    """The one code in a `join invite` run's output (the install line shows it a second time)."""
    inv.expect("Waiting for")
    found = set(re.findall(r"rj1\.[A-Za-z0-9_.-]+", inv.seen))
    assert len(found) == 1, inv.seen
    return found.pop()


def owner_confirms(w, inv, key_id, github=True):
    """The owner's whole confirmation: the key id question (answered yes after checking it is the id the joining
    machine showed), the GitHub fingerprint question, the passphrase; then the slips go back by `carry`."""
    answer_question(inv, key_id)
    inv.send("yes")
    if github:
        inv.expect("Same? (yes/no)")
        inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code, out = inv.finish(timeout=120)
    assert code == 0 and PASSPHRASE not in out, out
    return out


def person_slip_of(w, name):
    return next((p for p in w.desktop("people", str(w.jh.copy)) if p["person"] == name), None)


# ---- way 1: the join code in the desktop app ----------------------------------------------------------------

def test_way1_the_code_pasted_in_the_app_joins_with_no_terminal_on_the_joining_machine(eworld, github):
    w = eworld
    _private, app_key = add_teammate(github)
    w.make_owner()
    inv = w.invite("--github", LOGIN, "--person", PERSON, name=GH_COPY)
    code = the_code(inv)
    line = re.search(r"(?:^|\s)(\S*/join rj1\.\S+ --github \S+ --person \S+)", inv.flat()).group(1)
    install_line = re.search(r"(curl -fsSL \S+ \| bash -s -- (?:--release \S+ )?--join rj1\.\S+ --github \S+ --person \S+)", inv.flat()).group(1)

    # what the app does with the pasted text: it reads it with `parse-line`, then runs `join` itself
    parsed = w.desktop("parse-line", stdin=line)
    assert parsed == {"ok": True, "code": code, "github": LOGIN, "person": PERSON, "copy": GH_COPY, "owner": None}, parsed
    assert w.desktop("parse-line", stdin=install_line) == parsed
    ev = w.app_run("way1", code=parsed["code"], github=parsed["github"], person=parsed["person"])
    key = ev.wait_event("key_id")
    ev.wait_event("waiting")
    assert key["copy"] == GH_COPY and key["person"] == PERSON and key["github"] == LOGIN, key
    assert Path(key["home"]) == w.jh.root and Path(key["shared"]) == w.jh.shared, key

    # the owner's side: the request arrives, the owner hears the key id, compares the fingerprint, types the passphrase
    wait_for(lambda: (w.jh.shared / "joins" / f"{GH_COPY}.json").exists(), "the request")
    w.carry()
    out = owner_confirms(w, inv, key["key_id"])
    assert githubkeys.key_fingerprint(app_key) in " ".join(out.split()), out   # the owner compared this one by voice
    assert start.up_pid(w.jh.copy) is None, "the joining machine started up before the owner's slips arrived"
    w.carry()
    ev.wait_event("ready")
    assert ev.finish() == 0, ev.out_path.read_text()
    lines = ev.lines()
    assert lines[-1]["event"] == "ready" and [e["event"] for e in lines].count("key_id") == 1, lines
    assert lines[-1]["up_pid"] == start.up_pid(w.jh.copy) and Path(lines[-1]["copy_dir"]) == w.jh.copy
    assert "--project" not in command_of(lines[-1]["up_pid"])

    # what the app's pages read afterwards
    homes = w.desktop("homes")
    assert [h for h in homes if h["home"] == str(w.jh.root) and h["kind"] == "join" and h["project"] is None], homes
    found = person_slip_of(w, PERSON)
    assert found is not None and found["form"] == "github" and found["github"] == LOGIN, found
    assert found["github_key"] == app_key, found
    w.stop_joiner()


# ---- way 2: GitHub sign-in alone ----------------------------------------------------------------------------

def make_invite_file(w):
    """What the Invite panel calls; the owner's machine writes the invite file into its shared folder."""
    got = invites.make(w.oh.root, PERSON, github=LOGIN)
    assert got["name"] == GH_COPY and got["published"] is True and got["install_line"], got
    assert (w.oh.shared / "invites" / invitecodes.invite_file_name(LOGIN, join.parse_code(got["code"])["invite"])).is_file()
    return got


def test_way2_github_sign_in_alone_finds_the_invite_requests_waits_for_the_owner_then_installs(eworld, github):
    w = eworld
    _private, app_key = add_teammate(github)
    w.make_owner()
    got = make_invite_file(w)
    # the app, signed in as LOGIN, looks in its no-project shared folder: nothing there until the bridge has carried it
    first = w.desktop("invites", LOGIN)
    assert first["on"] is True and first["invites"] == [] and Path(first["shared"]) == w.jh.shared, first
    w.bridge()
    found = w.desktop("invites", LOGIN)["invites"]
    assert len(found) == 1 and found[0]["code"] == got["code"] and found[0]["person"] == PERSON, found
    assert found[0]["github"] == LOGIN and found[0]["copy"] == GH_COPY, found
    # no invite for another login
    assert w.desktop("invites", "noor-gh")["invites"] == []

    # the request only: nothing trusted, nothing installed, no `up`
    req = w.app_run("way2-request", code=found[0]["code"], github=LOGIN, person=found[0]["person"], requestOnly=True)
    assert req.finish() == 0, req.out_path.read_text()
    assert req.names() == ["key_id", "requested"], req.lines()
    key = next(e for e in req.lines() if e["event"] == "key_id")
    assert start.up_pid(w.jh.copy) is None and not list((w.jh.copy / "slips").glob("*helper*"))
    w.bridge()

    # the owner finishes the invite in Terminal; the key id it asks about is the one the joining machine showed
    inv = w.invite(name=got["name"])
    out = owner_confirms(w, inv, key["key_id"])
    assert "no GitHub" not in out
    w.bridge()
    assert list((w.jh.shared / "slips").glob(f"{GH_COPY}-helper*")), "the owner's slips did not reach the joining machine"
    assert person_slip_of(w, PERSON) is None, "the person's slip was installed before the person pressed 'It matches'"

    # 'It matches': the app starts the wait-mode run, which installs the slips and ends in ready
    wait = w.app_run("way2-wait", code=found[0]["code"], github=LOGIN, person=found[0]["person"])
    wait.wait_event("ready")
    assert wait.finish() == 0, wait.out_path.read_text()
    ready = wait.lines()[-1]
    assert ready["event"] == "ready" and ready["up_pid"] == start.up_pid(w.jh.copy), wait.lines()
    slip = person_slip_of(w, PERSON)
    assert slip is not None and slip["github"] == LOGIN and slip["github_key"] == app_key, slip
    w.stop_joiner()


@pytest.mark.parametrize("same_invite", [False, True], ids=["another-invite-id", "same-invite-id"])
def test_way2_an_invite_planted_with_another_owner_key_never_gets_a_slip(eworld, github, same_invite):
    w = eworld
    add_teammate(github)
    w.make_owner()
    got = make_invite_file(w)
    legit = join.parse_code(got["code"])
    # a throwaway owner key; the planted invite names the same login, copy and (second case) invite id
    other = keys.generate_keypair()[1]
    invite_id = legit["invite"] if same_invite else secrets.token_hex(8)
    planted = invitecodes.make_code(other, KINDS_SHA, GH_COPY, invite_id)
    made = (datetime.now(timezone.utc) + timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    w.desktop("invites", LOGIN)   # the app makes its shared folder
    invitecodes.publish_invite(w.jh.shared, planted, {"github": LOGIN, "person": PERSON, "created_at": made}, "jonathan")
    w.bridge()
    shown = w.desktop("invites", LOGIN)["invites"]
    assert shown and shown[0]["code"] == planted, shown   # the planted one is the newest, so the app's first choice
    assert invitecodes.parse_code(planted)["invite"] == invite_id

    req = w.app_run("attack", code=planted, github=LOGIN, person=PERSON, requestOnly=True)
    assert req.finish() == 0, req.out_path.read_text()
    shown_id = next(e for e in req.lines() if e["event"] == "key_id")["key_id"]
    w.bridge()
    request = json.loads((w.oh.shared / "joins" / f"{GH_COPY}.json").read_text())
    assert request["key_id"] == shown_id

    # the owner's machine never asks the key id question for it, names the request once, and signs nothing
    inv = w.invite("--wait-seconds", "6", name=got["name"])
    code, out = inv.finish(timeout=120)
    flat = " ".join(out.split())
    assert "Does it?" not in out and "Owner key passphrase" not in out, out
    assert flat.count("Still waiting.") == 1, out
    for folder in (w.oh.copy / "slips", w.oh.shared / "slips"):
        assert not [p for p in folder.glob("*") if GH_COPY in p.name or PERSON in p.name], list(folder.glob("*"))

    # the joining machine puts its refused join aside: its copy and join.json move, the shared folder stays
    done = w.desktop("set-aside", str(w.jh.root))
    assert done["ok"] is True and len(done["moved"]) == 2, done
    assert not w.jh.copy.exists() and not (w.jh.root / "join.json").exists()
    assert (w.jh.shared / "joins" / f"{GH_COPY}.json").is_file() and (w.jh.shared / "invites").is_dir()
    assert all(Path(p).exists() for p in done["moved"])


# ---- way 3: the install line alone ----------------------------------------------------------------------------

def install_join(w, cwd, code):
    """`install.sh`'s join step as the install line runs it (the build steps are covered by tests/test_install_sh.py):
    sourced with RELATE_INSTALL_LIB=1, DIR this worktree, the terminal a plain file."""
    tty = w.base / "tty.txt"
    tty.write_text("")
    env = w.joiner_env(RELATE_DIR=str(REPO), RELATE_INSTALL_LIB="1", RELATE_INSTALL_TTY=str(tty), RELATE_NO_BROWSER="1",
                      GIT_CONFIG_GLOBAL="/dev/null")
    env["PATH"] = f"{os.path.dirname(sys.executable)}:{SYSTEM_PATH}"
    out, err = w.base / "install.out", w.base / "install.err"
    with open(out, "wb") as o, open(err, "wb") as e:
        proc = subprocess.Popen(["bash", "-c", '. "$0"; JOIN_CODE=$1; join_team ""', str(INSTALL), code], cwd=str(cwd),
                                env=env, stdin=subprocess.DEVNULL, stdout=o, stderr=e)
    w.procs.append(proc)
    return proc, out, err


@pytest.mark.parametrize("where", ["project", "no-project"])
def test_way3_the_install_line_joins_in_the_project_folder_or_with_no_project(eworld, where):
    w = eworld
    w.make_owner()
    inv = w.invite(name=M2_COPY)
    code = the_code(inv)
    folder = w.base / "where-the-line-ran"
    folder.mkdir()
    if where == "project":
        (folder / "README.txt").write_text("a project\n")
        for argv in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "first"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *argv], cwd=folder, check=True,
                           capture_output=True)
        printed = subprocess.run([sys.executable, "-c", "import sys; from pathlib import Path; from gatekeeper import start; "
                                  "p = start.project_of(Path(sys.argv[1])); print(p); print(start.default_home(p))",
                                  str(folder)], capture_output=True, text=True, env=w.joiner_env(), timeout=60)
        assert printed.returncode == 0, printed.stderr
        project, home = (Path(x) for x in printed.stdout.split("\n")[:2])
        w.jh = start.Home(home)
    proc, out, err = install_join(w, folder, code)
    wait_for(lambda: "Tell the owner this machine's key id: " in out.read_text(), "the key id line", timeout=120)
    flat = " ".join(out.read_text().split())
    key_id = re.search(r"key id: ([0-9a-f ]{19})", flat).group(1).replace(" ", "")
    wait_for(lambda: (w.jh.shared / "joins" / f"{M2_COPY}.json").exists(), "the request")
    w.carry()
    owner_confirms(w, inv, key_id, github=False)
    w.carry()
    wait_for(lambda: proc.poll() is not None, "the install line's join to end", timeout=180)
    assert proc.poll() == 0, (out.read_text(), err.read_text())
    flat = " ".join(out.read_text().split())
    assert "Ready." in flat, out.read_text()
    saved = json.loads((w.jh.root / "join.json").read_text())
    up = start.up_pid(w.jh.copy)
    assert up is not None and saved["role"] == "joiner"
    if where == "project":
        assert saved["project"] == str(project)
        assert (project / hooks.SHARED_SETTINGS).is_file(), "no hooks were put in the project"
        assert str(project) in command_of(up)
    else:
        assert saved["project"] is None and "--project" not in command_of(up)
        assert not list(folder.iterdir()), "the folder the line ran in was changed"   # no project: nothing is written there
    w.stop_joiner()
