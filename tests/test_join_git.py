"""`join` in git mode (docs/join.md, docs/sync.md "Git mode"): the owner runs `start --share git` and `join invite`,
a teammate runs `join CODE` in a clone of the same repo, and everything between them travels on `all-nighter/records/<copy>`
branches of that repo: here a local bare repository (`file://...`), never the network.

Every run is the real `start` or `join` script under a pseudo-terminal, in temporary folders with a temporary
HOME; the owner key is made by the real `start` and its test passphrase is typed on the terminal; the owner's
passkey is a software one. There is no stand-in for the bridge: the real bridge, in git mode, carries every file.
Every process a test starts is stopped by its process id."""

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import copy as copy_mod, githubkeys, join, keys, passkeys, start
from gatekeeper.copy import Copy
from test_start_git import (NEEDS_PTY, PASSPHRASE, Run, World, git, processes_naming, wait_for)

REPO = Path(__file__).resolve().parent.parent
JOIN = REPO / "join"
OWNER_COPY, NEW_COPY = "maya-laptop", "maya-m2"
CODE_RE = re.compile(r"rj[12]\.[A-Za-z0-9_.:-]+")
TEST_FOLDERS = []


class JoinWorld(World):
    """The owner's project (origin: a local bare repo) and a teammate's clone of it, each with its own home."""

    def __init__(self):
        super().__init__()
        TEST_FOLDERS.append(self.base)
        self.joiner_project = self.base / "joiner-project"
        git("clone", "-q", self.url, str(self.joiner_project))
        (self.joiner_project / "CLAUDE.md").write_text("# Notes\n")
        self.oh, self.jh = start.Home(self.home), start.Home(self.base / "joiner-home")

    def alias_joiner_origin(self):
        """The teammate reaches the same repo by another spelling: an alias that `url.<base>.insteadOf` in the
        project's own git config turns into a path through a link (the stand-in for an ssh host alias)."""
        (self.base / "via").symlink_to(self.base)
        git("config", f"url.file://{self.base}/via/.insteadOf", "alias:", cwd=self.joiner_project)
        git("remote", "set-url", "origin", "alias:remote.git", cwd=self.joiner_project)
        self.joiner_url = f"file://{self.base}/via/remote.git"

    def invite(self, *extra):
        return self.run(args=["invite", "--home", str(self.home), "--key", str(self.key), "--name", NEW_COPY, *extra],
                        script=JOIN)

    def join(self, code, *extra, cwd=None, home=None):
        return self.run(args=[code, "--home", str(home or self.jh.root), "--person", "maya", *extra],
                        cwd=cwd or self.joiner_project, script=JOIN)

    def code_of(self, r):
        r.expect("Waiting for")
        found = CODE_RE.findall(r.seen)
        assert len(set(found)) == 1, r.seen   # the form prints the same code in the join command and in the install line
        return found[0]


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
    w = JoinWorld()
    try:
        yield w
    finally:
        w.cleanup()


def received_from(copy_dir, origin):
    found = []
    for line in (Path(copy_dir) / "changes.jsonl").read_text().splitlines():
        with contextlib.suppress(ValueError, KeyError):
            e = json.loads(line)
            if e["kind"] == "received" and e["record"]["copy"] == origin:
                found.append(e)
    return found


def add_agent(copy_dir, name):
    from gatekeeper import client
    answer = client.call(copy_dir, {"op": "submit", "request": {
        "action": "add_item", "kind": "Agent", "fields": {"name": name, "tool": "claude-code"}}}, timeout=60)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer


def slip_names(copy_dir):
    book, errors = copy_mod.load_slipbook(Copy.open(copy_dir))
    assert errors == []
    return {n for n in (OWNER_COPY + "-helper", NEW_COPY + "-helper", "maya") if book.current(n) is not None}


# ---- the whole way ---------------------------------------------------------------------------------------

def test_start_share_git_then_a_teammates_join_both_slips_travel_by_the_branches_and_a_change_is_heard(world):
    passkey = passkeys.SoftwarePasskey()
    world.alias_joiner_origin()   # the owner is on one spelling of the address, the teammate on another
    out = world.first_run(passkey)
    assert "Started the bridge" in out
    owner_state = json.loads(world.oh.state.read_text())

    # the owner's invite: the code also carries the transport and the repo address
    inv = world.invite()
    code = world.code_of(inv)
    assert code.startswith("rj2.") and len(code.split(".")) == 6
    parsed = join.parse_code(code)
    assert parsed["transport"] == "git" and parsed["repo"] == world.url and parsed["copy"] == NEW_COPY
    assert world.url not in code and "Everything else travels on the branches all-nighter/records/*" in inv.flat()

    # the teammate, in a clone of the same repo: a copy, a request, the bridge, then it waits for its slip
    jn = world.join(code)
    jn.expect("Tell the owner this machine's key id: ")
    jn.expect("Started the bridge to ")
    jn.expect("Waiting for the owner to admit")
    request = json.loads((world.jh.shared / "joins" / f"{NEW_COPY}.json").read_text())
    joiner_state = json.loads((world.jh.root / "join.json").read_text())
    assert joiner_state["share"] == "git" and joiner_state["git_url"] == world.joiner_url != world.url   # its own form
    assert re.fullmatch(r"[0-9a-f]{24}", joiner_state["home_id"]) and joiner_state["home_id"] != owner_state["home_id"]
    joiner_bridge = start.bridge_pid(world.jh)
    assert joiner_bridge is not None and f"--mine {NEW_COPY}" in start.command_of(joiner_bridge)
    assert f"git:{world.joiner_url}" in start.command_of(joiner_bridge)   # not the owner's form of the address
    assert f"--git-config-file {world.jh.root / 'bridge-git.conf'}" in start.command_of(joiner_bridge)
    assert "insteadof" not in start.command_of(joiner_bridge)   # the settings are not on the command line
    pair = f"url.file://{world.base}/via/.insteadof=alias:"
    assert joiner_state["git_config"] == [pair]   # read once at the first join, kept beside the address
    assert (world.jh.root / "bridge-git.conf").read_text().splitlines() == [pair]
    assert f"address rewrite: file://{world.base}/via/ replaces alias:" in jn.seen

    # the owner reads the request through the bridge (no stand-in), compares the key id and says yes
    inv.expect("Does it? (yes/no)", timeout=240)
    assert f"should show the key id {join.group4(request['key_id'])}." in inv.flat()
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish(timeout=120)
    assert code_ == 0, out

    # the slip comes back by the owner's branch; the teammate's up and hooks start; both copies hold both slips
    jn.expect("these sentences to", timeout=240)   # the standing sentences are offered once; this run says no
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.", timeout=240)
    code_, out = jn.finish(timeout=120)
    assert code_ == 0 and "Bridge (git):" in out, out
    assert slip_names(world.oh.copy) == slip_names(world.jh.copy) == {OWNER_COPY + "-helper", NEW_COPY + "-helper", "maya"}
    assert set(world.branches()) == {OWNER_COPY, NEW_COPY}   # one branch per copy, nothing else
    assert any(f.startswith(f"slips/{NEW_COPY}-helper.v1.") for f in world.branch_files(OWNER_COPY))
    assert world.branch_files(NEW_COPY) and "joins/maya-m2.json" in world.branch_files(NEW_COPY)

    # a signed change on one copy is heard on the other, both ways
    add_agent(world.oh.copy, "owner helper")
    add_agent(world.jh.copy, "joiner helper")
    wait_for(lambda: received_from(world.jh.copy, OWNER_COPY) and received_from(world.oh.copy, NEW_COPY),
             "both records to cross the branches", timeout=240, step=1.0)
    assert "owner helper" in json.dumps(received_from(world.jh.copy, OWNER_COPY))
    assert "joiner helper" in json.dumps(received_from(world.oh.copy, NEW_COPY))

    # join a second time: the same bridge and up kept, nothing changed
    up_pid = start.up_pid(world.jh.copy)
    watched = lambda: {"join.json": (world.jh.root / "join.json").read_bytes(), "bridge": world.jh.bridge.read_bytes(),
                       "request": (world.jh.shared / "joins" / f"{NEW_COPY}.json").read_bytes()}
    before = watched()
    code_, out = world.join(code).finish(timeout=180)
    assert code_ == 0 and "Ready." in out and "Started" not in out, out
    assert start.up_pid(world.jh.copy) == up_pid and start.bridge_pid(world.jh) == joiner_bridge and watched() == before

    # join --stop stops this machine's up and bridge by the stop rule, and nothing else
    owner_bridge, owner_up = start.bridge_pid(world.oh), start.up_pid(world.oh.copy)
    decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    world.decoys.append(decoy)
    code_, out = world.run(args=["--stop", "--home", str(world.jh.root)], script=JOIN, cwd=world.joiner_project).finish(timeout=180)
    assert code_ == 0 and f"up: stopped (process id {up_pid})" in out and f"bridge: stopped (process id {joiner_bridge})" in out, out
    assert start.pid_gone(up_pid) and start.pid_gone(joiner_bridge) and decoy.poll() is None
    assert start.bridge_pid(world.oh) == owner_bridge and start.up_pid(world.oh.copy) == owner_up   # the owner's, untouched
    code_, out = world.run(args=["--stop", "--home", str(world.jh.root)], script=JOIN, cwd=world.joiner_project).finish(timeout=60)
    assert code_ == 0 and "up: not running" in out and "bridge: not running" in out and decoy.poll() is None

    # with the owner's bridge stopped, `join invite` says so before it waits for anything
    code_, out = world.run(args=["--stop", "--home", str(world.home)], script=start.START_SCRIPT).finish(timeout=180)
    assert code_ == 0 and f"The bridge: stopped (process id {owner_bridge})" in out, out
    code_, out = world.invite().finish(timeout=60)
    assert code_ == 1 and "its bridge is not running" in " ".join(out.split()) and "Waiting for" not in out, out


# ---- the code ----------------------------------------------------------------------------------------------

def old_reader(text):
    """The rule of a reader that knows only `rj1` (this function's checks, as `parse_code` made them before
    git codes): what such a machine does with a code."""
    parts = (text or "").strip().split(".")
    if len(parts) != 6 or not parts[0].startswith("rj"):
        return "that is not a join code; copy the whole line"
    if parts[0] != "rj1":
        return "this code is from a different version of join; ask the owner for a new code"
    return "read"


def test_a_git_code_is_a_new_version_an_old_reader_refuses_plainly_and_new_code_still_reads_todays_codes():
    _private, public = keys.generate_keypair()
    sha = "ab" * 32
    old = join.make_code(public, sha, "maya-m2", "0123456789abcdef")
    new = join.make_code(public, sha, "maya-m2", "0123456789abcdef", "https://github.com/team/pantry-weekend.git")
    assert old.startswith("rj1.") and new.startswith("rj2.") and len(old.split(".")) == len(new.split(".")) == 6
    assert old_reader(old) == "read" and "different version of join" in old_reader(new)
    for text, transport, repo in ((old, "folder", None), (new, "git", "https://github.com/team/pantry-weekend.git")):
        back = join.parse_code(text)
        assert (back["transport"], back["repo"], back["invite"], back["copy"]) == (transport, repo, "0123456789abcdef", "maya-m2")
    # today's code is unchanged by git mode (rj1 stays what it was when no repo is given)
    assert join.parse_code(old)["owner_b64"] == keys.public_key_b64(public)
    # a damaged git code, or a different version, or an address that holds a login, is refused plainly
    with pytest.raises(join.JoinError, match="does not check out"):
        join.parse_code(new[:30] + ("A" if new[30] != "A" else "B") + new[31:])
    with pytest.raises(join.JoinError, match="not a join code"):
        join.parse_code(new[:-9])
    with pytest.raises(join.JoinError, match="different version"):
        join.parse_code("rj3." + new.split(".", 1)[1])
    leaky = join.make_code(public, sha, "maya-m2", "0123456789abcdef", "https://maya:token@example.invalid/team/repo.git")
    with pytest.raises(join.JoinError, match="repo address in the code is not one this can use"):
        join.parse_code(leaky)


# ---- the checks before anything is made --------------------------------------------------------------------

def test_join_in_a_clone_of_another_repo_is_one_plain_line_and_nothing_is_made(world):
    private, public = keys.generate_keypair()
    code = join.make_code(public, join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest(), NEW_COPY,
                          "ab" * 8, "https://github.com/team/pantry-weekend.git")
    code_, out = world.join(code).finish(timeout=60)   # this project's origin is the local bare repo
    flat = " ".join(out.split())
    assert code_ == 1 and "this code is for the repo https://github.com/team/pantry-weekend.git" in flat
    assert f"this project folder's origin is {world.url}" in flat and "run join in a clone of that repo" in flat
    assert not world.jh.root.exists() and out.strip().count("\n") == 0


NO_SIGN_IN = "git@github.example: Permission denied (publickey).\nfatal: Could not read from remote repository.\n"
NOT_ADDED_YET = "ERROR: Repository not found.\nfatal: Could not read from remote repository.\n"
SSH_REPO = "ssh://git@github.example/team/clipboard.git"


def ssh_says(world, text, code=255):
    """The laptop's own git settings (in the test HOME) name an ssh stand-in that prints `text`, as ssh and git do, and
    exits at once: no network. Returns nothing; the stand-in never reads or prints a credential."""
    script = world.base / "ssh-stand-in.sh"
    script.write_text(f"#!/bin/sh\ncat >&2 <<'EOF'\n{text}EOF\nexit {code}\n")
    script.chmod(0o755)
    (world.fake_home / ".gitconfig").write_text(f"[core]\n\tsshCommand = {script}\n")


def ssh_code(world):
    _private, public = keys.generate_keypair()
    return join.make_code(public, join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest(), NEW_COPY, "ab" * 8, SSH_REPO)


def made_nothing(world):
    assert not world.jh.root.exists() and sorted(p.name for p in world.fake_home.iterdir()) == [".gitconfig"]
    assert not processes_naming([world.jh.root, world.fake_home])


@pytest.mark.parametrize("no_project", [False, True])
@pytest.mark.parametrize("case", ["no-sign-in", "not-added", "missing-path"])
def test_each_sign_in_stop_line_appears_once_exit_1_and_nothing_is_made(world, case, no_project):
    if case == "missing-path":   # a repo that is not there at all reads as one that is not found for this sign-in
        repo = f"file://{world.base}/not-there.git"
        _private, public = keys.generate_keypair()
        code = join.make_code(public, join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest(), NEW_COPY, "ab" * 8, repo)
        (world.fake_home / ".gitconfig").write_text("")
    else:
        repo, code = SSH_REPO, ssh_code(world)
        ssh_says(world, NO_SIGN_IN if case == "no-sign-in" else NOT_ADDED_YET)
    where = world.base / "not-a-repo"
    where.mkdir()
    if no_project:
        extra, cwd = ["--no-project"], where
    else:
        git("remote", "set-url", "origin", repo, cwd=world.joiner_project)
        extra, cwd = [], world.joiner_project
    code_, out = world.join(code, *extra, cwd=cwd).finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and out.strip().count("\n") == 0 and repo in flat and flat.endswith("Nothing was made"), out
    if case == "no-sign-in":
        assert "cannot reach" in flat and "`gh auth login`" in flat and "https://cli.github.com" in flat and "GitHub Desktop" not in flat and "desktop.github.com" not in flat and "run the same join line again" in flat
        assert "Ask the owner to add you on GitHub" in flat and "Collaborators" in flat
    else:
        assert "is signed in, but" in flat and "Ask the owner to add you on GitHub" in flat and "run the same join line again" in flat
        assert "gh auth login" not in flat
    made_nothing(world)


def test_a_stop_line_is_the_error_event_of_join_events(world):
    ssh_says(world, NOT_ADDED_YET)
    where = world.base / "not-a-repo"
    where.mkdir()
    done = subprocess.run([sys.executable, "-m", "gatekeeper.join", ssh_code(world), "--home", str(world.jh.root), "--person",
                           "emma", "--no-project", "--events"], cwd=where, capture_output=True, text=True, timeout=90,
                          stdin=subprocess.DEVNULL, env={**os.environ, "HOME": str(world.fake_home), "PYTHONPATH": str(REPO / "src")})
    events = [json.loads(x) for x in done.stdout.splitlines()]
    errors = [e for e in events if e["event"] == "error"]
    assert done.returncode == 1 and len(errors) == 1 and [e["event"] for e in events] == ["error"], done.stdout
    assert "Ask the owner to add you on GitHub" in errors[0]["text"] and SSH_REPO in errors[0]["text"]
    made_nothing(world)


def test_a_git_code_with_no_project_folder_joins_the_whole_way_over_a_local_remote_and_installs_no_hooks(world):
    passkey = passkeys.SoftwarePasskey()
    world.first_run(passkey)
    inv = world.invite()
    code = world.code_of(inv)
    assert code.startswith("rj2.")
    where = world.base / "not-a-repo"   # no clone and no project folder: only the code's own address
    where.mkdir()
    jn = world.join(code, "--no-project", cwd=where)
    jn.expect("Tell the owner this machine's key id: ")
    jn.expect("Started the bridge to ")
    jn.expect("Waiting for the owner to admit")
    state = json.loads((world.jh.root / "join.json").read_text())
    assert state["project"] is None and state["share"] == "git" and state["git_url"] == world.url and state["git_config"] == []
    assert "--git-config-file" not in start.command_of(start.bridge_pid(world.jh)) and not (world.jh.root / "bridge-git.conf").exists()
    request = json.loads((world.jh.shared / "joins" / f"{NEW_COPY}.json").read_text())
    inv.expect("Does it? (yes/no)", timeout=240)
    assert f"should show the key id {join.group4(request['key_id'])}." in inv.flat()
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish(timeout=120)
    assert code_ == 0, out
    jn.expect("Ready.", timeout=240)
    code_, out = jn.finish(timeout=120)
    assert code_ == 0 and "joined with no project folder" in out and "Bridge (git):" not in out and "Hooks:" not in out, out
    assert {OWNER_COPY + "-helper", NEW_COPY + "-helper"} <= slip_names(world.jh.copy)
    assert not (world.joiner_project / ".claude").exists() and not any(world.base.joinpath("not-a-repo").iterdir())
    assert "joins/maya-m2.json" in world.branch_files(NEW_COPY)
    add_agent(world.jh.copy, "joiner helper")
    wait_for(lambda: received_from(world.oh.copy, NEW_COPY), "the joiner's record to reach the owner", timeout=240, step=1.0)


def test_join_with_the_same_owner_and_repo_at_another_host_shows_both_and_goes_on_only_on_a_typed_yes(world):
    _private, public = keys.generate_keypair()
    sha = join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest()
    code = join.make_code(public, sha, NEW_COPY, "ab" * 8, "https://github.com/team/pantry-weekend.git")
    git("remote", "set-url", "origin", "git@work-alias:team/pantry-weekend.git", cwd=world.joiner_project)
    r = world.join(code)
    r.expect("Are they the same repo? Type yes to carry on:", timeout=60)
    flat = r.flat()
    assert "https://github.com/team/pantry-weekend.git" in flat and "git@work-alias:team/pantry-weekend.git" in flat
    r.send("no")
    code_, out = r.finish(timeout=60)
    assert code_ == 1 and "were not confirmed to be one repo" in " ".join(out.split()) and not world.jh.root.exists()
    r = world.join(code)   # a yes carries on to the next check (the alias host cannot be reached here: nothing is made)
    r.expect("Are they the same repo? Type yes to carry on:", timeout=60)
    r.send("yes")
    code_, out = r.finish(timeout=120)
    assert code_ == 1 and "`gh auth login`" in out and not world.jh.root.exists(), out


def test_join_shows_a_copy_name_another_home_claims_and_a_no_makes_nothing(world):
    _private, public = keys.generate_keypair()
    code = join.make_code(public, join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest(), NEW_COPY, "ab" * 8, world.url,
                          "all-nighter/records/")
    world.plant_branch(NEW_COPY, "relate-home someotherhome1234")
    r = world.join(code)
    r.expect("type yes to carry on:", timeout=90)
    assert f"The copy name {NEW_COPY} is already claimed on {world.url}" in r.flat() and "ask the owner for a new code" in r.flat()
    r.send("no")
    code_, out = r.finish(timeout=60)
    assert code_ == 1 and "by another home" in " ".join(out.split()) and "nothing was made" in out
    assert not world.jh.root.exists() and not processes_naming([world.jh.root])


# ---- the collaborator rule for a person admitted by `join invite` ---------------------------------------------

def test_join_invite_admitting_a_github_person_refuses_a_non_collaborator_before_any_key_is_read(monkeypatch):
    monkeypatch.setattr(join, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(join, "person_slip_matches", lambda copy, name, data: False)
    monkeypatch.setattr(join, "names_in_use", lambda home, copy, state: set())
    monkeypatch.setattr(copy_mod, "load_slipbook", lambda copy: (SimpleNamespace(history=lambda person: []), []))
    monkeypatch.setattr(githubkeys, "read_user", lambda login: SimpleNamespace(login=login, id=7))
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: pytest.fail("the key was read before the collaborator rule"))
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: False)
    data = {"person": "noor", "github": "noor", "person_key": "x"}
    with pytest.raises(join.StartError, match="noor is not a collaborator of team/pantry-weekend"):
        join.github_person_slip(None, SimpleNamespace(requests=Path("/x")), {"invites": {}}, NEW_COPY, data, None,
                                "https://github.com/team/pantry-weekend")
    # in folder mode (no repo address) the check is not made and the key is read next
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: [])
    monkeypatch.setattr(start, "warn_repo_access", lambda login, project: pytest.fail("warned in git mode"))
    with pytest.raises(join.JoinError, match="has no Relate key"):
        join.github_person_slip(None, SimpleNamespace(requests=Path("/x")), {"invites": {}}, NEW_COPY, data, None)


def test_join_invite_from_the_app_goes_on_when_the_collaborator_check_cannot_be_made(monkeypatch, capsys):
    monkeypatch.setattr(join, "need_terminal", lambda why: pytest.fail("the app cannot ask"))
    monkeypatch.setattr(start, "need_terminal", lambda why: pytest.fail("the app cannot ask"))
    monkeypatch.setattr(join, "person_slip_matches", lambda copy, name, data: False)
    monkeypatch.setattr(join, "names_in_use", lambda home, copy, state: set())
    monkeypatch.setattr(copy_mod, "load_slipbook", lambda copy: (SimpleNamespace(history=lambda person: []), []))
    monkeypatch.setattr(githubkeys, "read_user", lambda login: SimpleNamespace(login=login, id=7))
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: None)   # no gh, or GitHub did not answer
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: [])
    data = {"person": "noor", "github": "noor", "person_key": "x"}
    app = SimpleNamespace(fingerprint=lambda *a: True)   # the app's answers: given, so nothing is asked in a terminal
    with pytest.raises(join.JoinError, match="has no Relate key"):   # past the check, on to the key
        join.github_person_slip(None, SimpleNamespace(requests=Path("/x")), {"invites": {}}, NEW_COPY, data, None,
                                "https://github.com/team/pantry-weekend", app)
    out = capsys.readouterr().out
    assert out.count("Could not check that noor is a collaborator of team/pantry-weekend") == 1
    # a check that answers "not a collaborator" still refuses, from the app too
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: False)
    with pytest.raises(join.StartError, match="noor is not a collaborator of team/pantry-weekend"):
        join.github_person_slip(None, SimpleNamespace(requests=Path("/x")), {"invites": {}}, NEW_COPY, data, None,
                                "https://github.com/team/pantry-weekend", app)


def test_join_invite_in_a_terminal_asks_to_carry_on_when_the_collaborator_check_cannot_be_made(monkeypatch):
    monkeypatch.setattr(join, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(join, "person_slip_matches", lambda copy, name, data: False)
    monkeypatch.setattr(join, "names_in_use", lambda home, copy, state: set())
    monkeypatch.setattr(copy_mod, "load_slipbook", lambda copy: (SimpleNamespace(history=lambda person: []), []))
    monkeypatch.setattr(githubkeys, "read_user", lambda login: SimpleNamespace(login=login, id=7))
    monkeypatch.setattr(githubkeys, "check_repo_access", lambda login, repo: None)
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: pytest.fail("a no must stop before the key is read"))
    asked = []
    monkeypatch.setattr(start, "ask", lambda prompt: asked.append(prompt) or "no")
    data = {"person": "noor", "github": "noor", "person_key": "x"}
    with pytest.raises(join.StartError, match="Not admitted: noor's place on team/pantry-weekend was not checked"):
        join.github_person_slip(None, SimpleNamespace(requests=Path("/x")), {"invites": {}}, NEW_COPY, data, None,
                                "https://github.com/team/pantry-weekend")   # no answers: a terminal
    assert len(asked) == 1 and "Admit them without it?" in asked[0]
