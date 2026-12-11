"""`join --github` (docs/join.md, "A person who signs with GitHub"): the machine joins as itself and as a
person who signs with a GitHub-registered key. The real `join` under a pseudo-terminal, two homes on this
Mac (`tests/test_join.py`'s World), a stand-in GitHub on 127.0.0.1 (`RELATE_GITHUB_API`) and a fake `gh` first
on the PATH. No test calls GitHub or sees a real token; `HOME` is a temporary folder; no port is 8770. A key
made in a test stands for the desktop app's key (registered at the stand-in). Every process a test starts is
stopped by its process id."""

import contextlib
import json
import os
import signal
import subprocess
from pathlib import Path

import pytest

from gatekeeper import cli, client, invitecodes, copy as copy_mod, githubkeys, hooks, join, keys, launcher, passkeys, start
from gatekeeper.changes import build_statement
from gatekeeper.copy import Copy
from test_githubkeys import StandIn, fake_gh, new_ssh_key
from test_join import (CODE_RE, NEEDS_PTY, JOIN, KINDS_SHA, NEW_COPY, OWNER_COPY, PASSPHRASE, TEST_FOLDERS, ENV, Run,  # noqa: F401
                       World, answer_question, home_is_a_temporary_folder, processes_naming, received_from,  # noqa: F401
                       tree, wait_for)

LOGIN, PERSON, UID = "noor-gh", "noor", 4242


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    left = processes_naming(TEST_FOLDERS)
    for pid, _cmd in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    assert not left, f"processes of this run's test folders were left running: {left}"


class GRun(Run):
    """A `join` run whose environment also holds the stand-in GitHub's address and the fake `gh`'s folder."""

    def __init__(self, argv, cwd, home_dir, env_extra):
        env = {**ENV, "HOME": str(home_dir), **env_extra}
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


class GWorld(World):
    def __init__(self, github, access="204"):
        super().__init__()
        subprocess.run(["git", "-C", str(self.owner_project), "remote", "add", "origin",
                        "https://github.com/acme/proj.git"], check=True, capture_output=True)
        folder = self.base / "fakebin"
        folder.mkdir()
        fake_gh(folder, access=access)
        self.env = {"RELATE_GITHUB_API": github.url, "PATH": f"{folder}:{os.environ['PATH']}"}

    def run(self, argv, cwd):
        r = GRun(argv, cwd, self.fake_home, self.env)
        self.runs.append(r)
        return r

    def gjoin(self, code, *extra, person=PERSON, login=LOGIN):
        return self.run([code, "--home", str(self.jh.root), "--person", person, "--github", login, *extra],
                        self.joiner_project)

    def plant_github_request(self, invite, person_key=None, drop=(), **over):
        """A request with the GitHub part, as a program on the owner's machine could write it; returns the
        helper's key id. `over` replaces any field (a bad `github` or `person_key`, say); `drop` leaves fields
        out; `person_key="own key"` is the request's own key. The whole request is built first and written
        once: the waiting `join invite` reads the folder at any moment, so an earlier valid write could be read."""
        _private, public = keys.generate_keypair()
        data = {"copy": NEW_COPY, "helper": NEW_COPY + "-helper", "key": keys.public_key_b64(public),
                "key_id": keys.key_id(public), "kinds_sha256": KINDS_SHA, "invite": invite,
                "made_at": "2026-12-03T00:00:00Z"}
        data.update(person=PERSON, github=LOGIN,
                    person_key=person_key or keys.public_key_b64(keys.generate_keypair()[1]))
        if data["person_key"] == "own key":
            data["person_key"] = data["key"]   # the carrier key is the machine's own helper key
        data.update(over)
        if "key_id" not in over:   # a request whose id is the one its fields give (as the joining machine writes it)
            with contextlib.suppress(Exception):
                data["key_id"] = self.request_id_of(data, {f: data[f] for f in join.GITHUB_FIELDS if f in data})
        for f in drop:
            del data[f]
        join.atomic_write(self.request_path(name=NEW_COPY), json.dumps(data).encode())
        return data["key_id"]


@pytest.fixture
def github():
    g = StandIn()
    try:
        yield g
    finally:
        g.close()


@pytest.fixture
def world_of(github):
    if os.name == "nt":
        pytest.skip(NEEDS_PTY)
    made = []

    def make(access="204"):
        w = GWorld(github, access)
        made.append(w)
        return w
    yield make
    for w in made:
        w.cleanup()


def add_user(github, minutes_ago=1):
    private, text = new_ssh_key()
    github.add_user(LOGIN, UID, relate_keys=[(text, minutes_ago)])
    return private, text


def first_change(copy_name):
    version, idea = f"version-{copy_name}-a1", f"idea-{copy_name}-a"
    return build_statement(PERSON, copy_name, version, idea, "an app saves everything you copy", "the first plan", "", (), (),
                           [(f"choice-{copy_name}-aone", version, "One"), (f"choice-{copy_name}-atwo", version, "Two")],
                           "Clipboard")


def installed(copy_dir, name):
    book, errors = copy_mod.load_slipbook(Copy.open(copy_dir))
    assert errors == []
    return book.current(name)


# ---- the whole way ---------------------------------------------------------------------------------------

def test_a_github_person_joins_with_her_own_mac_signs_through_her_own_up_and_a_second_run_changes_nothing(world_of, github):
    world = world_of(access="404")
    app_private, app_key = add_user(github)
    world.make_owner(with_up=True)
    inv = world.invite()
    code = world.code_of(inv)

    jn = world.gjoin(code)
    jn.expect("Tell the owner this machine's key id: ")
    jn.expect("Waiting for the owner to admit")
    flat = jn.flat()
    assert f"sign in with GitHub as {LOGIN}" in flat and "by voice, video or in person" in flat, jn.seen
    request = json.loads(world.request_path(world.jh).read_text())
    assert (request["person"], request["github"]) == (PERSON, LOGIN)
    assert request["copy"] == NEW_COPY and request["helper"] == NEW_COPY + "-helper"
    joiner_copy = Copy.open(world.jh.copy)
    assert sorted(p.name for p in joiner_copy.keys_dir.glob("*")) == [NEW_COPY + "-helper.key", PERSON + ".key"]
    carrier = copy_mod.load_helper_key(joiner_copy, PERSON)
    assert request["person_key"] == keys.public_key_b64(carrier.public_key())
    assert request["person_key"] != request["key"]

    world.carry()
    answer_question(inv, request["key_id"])
    inv.send("yes")
    inv.expect("The key's fingerprint:")
    inv.expect(githubkeys.key_fingerprint(app_key))
    inv.expect("Same? (yes/no)")
    assert "by voice, video or in person" in inv.flat() and "never from a chat or email" in inv.flat()
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish()
    assert code_ == 0, out
    assert out.count("Owner key passphrase") == 1 and PASSPHRASE not in out
    assert f"GitHub says {LOGIN} cannot reach acme/proj" in " ".join(out.split())
    slip = installed(world.oh.copy, PERSON)
    assert slip.form == "github" and slip.is_login(LOGIN) and slip.github_id == str(UID)
    assert slip.github_key == app_key and slip.copy == NEW_COPY and slip.github_from is None
    assert keys.public_key_b64(slip.key) == request["person_key"] and slip.version == 1
    helper_slip = installed(world.oh.copy, NEW_COPY + "-helper")
    assert helper_slip is not None and not helper_slip.is_person
    published = sorted(p.name for p in (world.oh.shared / "slips").glob("*.toml"))
    assert len(published) == 4 and any(n.startswith(PERSON + ".v1.") for n in published)
    assert not (Copy.open(world.oh.copy).keys_dir / (PERSON + ".key")).exists()   # the carrier key is only on her Mac

    world.carry()
    jn.expect("these sentences to")   # the standing sentences are offered once; this run says no
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.")
    code_, out = jn.finish()
    assert code_ == 0 and f"slip for {PERSON} (GitHub account {LOGIN}) is installed" in " ".join(out.split()), out
    person_slip = installed(world.jh.copy, PERSON)
    assert person_slip.form == "github" and person_slip.github_key == app_key and person_slip.copy == NEW_COPY
    up_pid = start.up_pid(world.jh.copy)
    assert up_pid is not None

    # her own `up` takes a change the app's key signed; the owner's copy accepts it on arrival
    text = first_change(NEW_COPY)
    sig = passkeys.b64u_encode(app_private.sign(githubkeys.signed_bytes(text)))
    answer = client.call(world.jh.copy, {"op": "change", "person": PERSON, "statement": text, "github_sig": sig},
                         timeout=60)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer

    def arrived():
        world.carry()
        return received_from(world.oh.copy, NEW_COPY)
    got = wait_for(arrived, "the signed change to arrive on the owner's copy", timeout=120, step=1.0)
    assert any(e["record"]["action"].get("github_sig") == sig for e in got), got

    # each command a second time changes nothing
    settings = (world.joiner_project / hooks.SHARED_SETTINGS).read_text()   # the shared file; the kit file is this clone's own
    kit_file = hooks.common_dir(world.joiner_project) / launcher.KIT_NAME
    assert kit_file.is_file() and (world.joiner_project / hooks.LAUNCHER_PATH).is_file()
    watched = lambda: {"owner slips": tree(world.oh.copy / "slips"), "owner shared slips": tree(world.oh.shared / "slips"),
                       "join.json": (world.oh.root / "join.json").read_bytes(),
                       "joiner slips": tree(world.jh.copy / "slips"), "joiner keys": tree(world.jh.copy / "keys"),
                       "joiner request": world.request_path(world.jh).read_bytes(),
                       "joiner join.json": (world.jh.root / "join.json").read_bytes(), "settings": settings,
                       "launcher": (world.joiner_project / hooks.LAUNCHER_PATH).read_bytes(), "kit file": kit_file.read_bytes()}
    before = watched()
    again = world.invite()
    code_, out = again.finish(timeout=60)   # a prompt would hang here: nobody types
    assert code_ == 0 and "already admitted" in " ".join(out.split()) and "passphrase" not in out.lower(), out
    code_, out = world.gjoin(code).finish(timeout=120)
    assert code_ == 0 and "Ready." in out and "Started up" not in out and f"process id {up_pid}" in out, out
    assert "these sentences to" not in out and "(yes/no)" not in out   # the kept answers: no second question
    assert start.up_pid(world.jh.copy) == up_pid
    assert watched() == before


# ---- the owner's questions -------------------------------------------------------------------------------

def test_a_no_to_the_fingerprint_signs_nothing(world_of, github):
    world = world_of()
    add_user(github)
    world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    key_id = world.plant_github_request(invite)
    answer_question(inv, key_id)
    inv.send("yes")
    inv.expect("Same? (yes/no)")
    inv.send("no")
    code, out = inv.finish(timeout=60)
    assert code == 1 and "Nothing was admitted" in out and "Owner key passphrase" not in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name or PERSON in p.name]
    assert not [p for p in (world.oh.shared / "slips").glob("*") if NEW_COPY in p.name or PERSON in p.name]
    assert json.loads((world.oh.root / "join.json").read_text())["invites"][NEW_COPY]["admitted"] is False


def test_no_relate_key_in_thirty_minutes_refuses_plainly(world_of, github):
    world = world_of()
    add_user(github, minutes_ago=120)
    world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    world.plant_github_request(invite)
    answer_question(inv)
    inv.send("yes")
    code, out = inv.finish(timeout=60)
    flat = " ".join(out.split())
    assert code == 1 and "was made in the last 30 minutes" in flat and "Traceback" not in out, out
    assert "Same?" not in out and "Owner key passphrase" not in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name or PERSON in p.name]


def test_github_that_cannot_be_read_refuses_plainly(world_of, github):
    world = world_of()
    add_user(github)
    github.fail["/users"] = 503
    world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    world.plant_github_request(invite)
    answer_question(inv)
    inv.send("yes")
    code, out = inv.finish(timeout=60)
    assert code == 1 and "GitHub could not be read" in " ".join(out.split()) and "Traceback" not in out, out
    assert "Owner key passphrase" not in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name or PERSON in p.name]


def test_a_person_name_already_in_use_is_refused_before_anything_is_signed(world_of, github):
    world = world_of()
    add_user(github)
    world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    world.plant_github_request(invite, person="jonathan")   # the owner's own person
    answer_question(inv)
    inv.send("yes")
    code, out = inv.finish(timeout=60)
    flat = " ".join(out.split())
    assert code == 1 and "name jonathan is already used" in flat and "Traceback" not in out, out
    assert "Same?" not in out and "Owner key passphrase" not in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name]


@pytest.mark.parametrize("over, word", [
    ({"github": "-not a login"}, "not a GitHub login"),
    ({"github": 7}, "not all of them as text"),
    ({"person_key": "AAAA"}, "person_key that is not usable"),
    ({"person_key": " "}, "person_key that is not usable"),
    ({"person": "Jonathan M"}, "not a name a person can have"),
    ({"person": NEW_COPY}, "same as the copy or its helper"),
    ({"person_key": "same as key"}, "person_key that is not usable"),
])
def test_a_request_with_a_bad_github_or_person_key_is_refused(world_of, github, over, word):
    world = world_of()
    add_user(github)
    world.make_owner()
    inv = world.invite("--wait-seconds", "6")
    invite = world.code_of(inv).split(".")[4]
    if over.get("person_key") == "same as key":
        world.plant_github_request(invite, person_key="own key")
    else:
        world.plant_github_request(invite, **over)
    code, out = inv.finish(timeout=60)
    assert code == 1 and word in " ".join(out.split()) and "Stopped waiting" in out, out
    assert "Does it?" not in out and "Owner key passphrase" not in out and "Traceback" not in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name or PERSON in p.name]


def test_a_request_with_only_part_of_the_github_fields_is_refused(world_of, github):
    world = world_of()
    world.make_owner()
    inv = world.invite("--wait-seconds", "6")
    invite = world.code_of(inv).split(".")[4]
    world.plant_github_request(invite, drop=("person_key",))
    code, out = inv.finish(timeout=60)
    assert code == 1 and "some of person, person_key, github but not all" in " ".join(out.split()), out
    assert "Does it?" not in out


# ---- the joining side's checks ---------------------------------------------------------------------------

def test_a_bad_login_stops_join_and_without_github_the_request_is_todays(world_of, github):
    world = world_of()
    world.public = keys.generate_keypair()[1]
    code = join.make_code(world.public, KINDS_SHA, NEW_COPY, "ab" * 8)
    out_code, out = world.gjoin(code, login="bad login").finish(timeout=60)
    assert out_code == 1 and "is not a GitHub login" in " ".join(out.split()) and "Traceback" not in out
    assert not world.jh.root.exists() or not list(world.jh.root.rglob("*.key"))
    out_code, out = world.run([code, "--home", str(world.jh.root), "--person", "jonathan", "--wait-seconds", "2"],
                              world.joiner_project).finish(timeout=60)
    assert out_code == 1 and "Stopped waiting" in out
    request = json.loads(world.request_path(world.jh).read_text())
    assert not {"person", "person_key", "github"} & set(request)
    assert sorted(p.name for p in (world.jh.copy / "keys").glob("*")) == [NEW_COPY + "-helper.key"]


def test_key_fingerprint_picks_an_older_key_and_a_wrong_one_is_refused(world_of, github):
    world = world_of()
    _private, old_key = add_user(github, minutes_ago=120)
    world.make_owner()
    inv = world.invite("--key-fingerprint", "0000 0000 0000 0000")
    invite = world.code_of(inv).split(".")[4]
    world.plant_github_request(invite)
    answer_question(inv)
    inv.send("yes")
    code, out = inv.finish(timeout=60)
    assert code == 1 and "has the fingerprint 0000 0000 0000 0000" in " ".join(out.split()) and "Same?" not in out, out
    inv = world.invite("--key-fingerprint", githubkeys.key_fingerprint(old_key))
    world.code_of(inv)
    answer_question(inv)
    inv.send("yes")
    inv.expect("The key's fingerprint:")
    inv.expect(githubkeys.key_fingerprint(old_key))
    inv.expect("Same? (yes/no)")
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code, out = inv.finish(timeout=60)
    assert code == 0, out
    slip = installed(world.oh.copy, PERSON)
    assert slip.github_key == old_key


def test_a_request_whose_person_key_was_swapped_shows_another_id_and_is_refused_at_the_question(world_of, github):
    world = world_of()
    add_user(github)
    world.make_owner()
    inv = world.invite()
    code = world.code_of(inv)
    jn = world.gjoin(code, "--wait-seconds", "30")
    jn.expect("Tell the owner this machine's key id: ")
    printed = jn.seen.split("Tell the owner this machine's key id: ")[1].split("\n")[0].strip()
    jn.expect("covers the machine's key")   # the next line: wait for it, the key id line alone may have arrived
    world.carry()
    # something that writes the shared folder swaps the person's key (and states the id its fields give)
    path = world.request_path()
    data = json.loads(path.read_text())
    data["person_key"] = keys.public_key_b64(keys.generate_keypair()[1])
    data["key_id"] = world.request_id_of(data, {f: data[f] for f in join.GITHUB_FIELDS})
    join.atomic_write(path, json.dumps(data).encode())
    inv.expect("should show the key id ")
    shown = inv.seen.split("should show the key id ")[1].split(".")[0].strip()
    assert f"for the person {PERSON} with the GitHub account {LOGIN}" in inv.flat()
    assert shown != printed and printed == join.group4(json.loads(world.request_path(world.jh).read_text())["key_id"])
    inv.send("no")
    code_, out = inv.finish(timeout=60)
    assert code_ == 1 and "Nothing was admitted" in out and "Owner key passphrase" not in out and "Same?" not in out
    assert not [p for p in (world.oh.copy / "slips").glob("*") if NEW_COPY in p.name or PERSON in p.name]
    # a swapped key whose stated id was not changed is ignored outright
    data["key_id"] = json.loads(world.request_path(world.jh).read_text())["key_id"]
    with pytest.raises(join.JoinError):
        join.request_problem(json.dumps(data).encode(), NEW_COPY, code.split(".")[4], KINDS_SHA,
                             keys.public_key_b64(world.public))


def test_github_needs_person_and_a_changed_person_name_is_a_retry_not_a_block(world_of, github):
    world = world_of()
    world.public = keys.generate_keypair()[1]
    code = join.make_code(world.public, KINDS_SHA, NEW_COPY, "ab" * 8)
    out_code, out = world.run([code, "--home", str(world.jh.root), "--github", LOGIN], world.joiner_project).finish(timeout=60)
    assert out_code == 1 and "--github needs --person NAME" in " ".join(out.split()) and "Traceback" not in out
    assert not world.jh.root.exists()
    first = world.gjoin(code, "--wait-seconds", "2", person="jonathan").finish(timeout=60)
    assert first[0] == 1 and "Stopped waiting" in first[1]
    second = world.gjoin(code, "--wait-seconds", "2", person=PERSON).finish(timeout=60)   # the retry with another name
    assert second[0] == 1 and "cannot be used with it" not in second[1] and "Stopped waiting" in second[1], second
    assert json.loads(world.request_path(world.jh).read_text())["person"] == PERSON
    assert json.loads((world.jh.root / "join.json").read_text())["person"] == PERSON


def test_a_second_invite_after_a_half_finished_first_one_asks_nothing_about_the_person(world_of, github):
    world = world_of()   # the stand-in GitHub knows nobody: a read of it would fail
    copy = world.make_owner()
    inv = world.invite()
    invite = world.code_of(inv).split(".")[4]
    _priv, key_text = new_ssh_key()
    person_key = keys.public_key_b64(keys.generate_keypair()[1])
    key_id = world.plant_github_request(invite, person_key=person_key)
    slip = join.slips.github_slip_text(PERSON, person_key, NEW_COPY, LOGIN, str(UID), key_text, 1, copy.kinds).encode()
    copy_mod.install_slip(copy, slip, keys.sign(world.private, slip))   # the first run signed her slip and stopped
    answer_question(inv, key_id)
    inv.send("yes")
    inv.expect("already installed in this copy")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code, out = inv.finish(timeout=60)
    assert code == 0 and "Same?" not in out, out
    assert github.requests == []   # GitHub was never read
    assert installed(world.oh.copy, NEW_COPY + "-helper") is not None
    assert len(copy_mod.load_slipbook(Copy.open(world.oh.copy))[0].history(PERSON)) == 1


def test_a_machine_that_joined_without_github_adds_its_person_later(world_of, github):
    world = world_of()
    app_private, app_key = add_user(github)
    world.make_owner(with_up=True)
    inv = world.invite()
    code = world.code_of(inv)
    jn = world.run([code, "--home", str(world.jh.root), "--person", "jonathan"], world.joiner_project)   # today's join
    jn.expect("Waiting for the owner to admit")
    world.carry()
    answer_question(inv)
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    assert inv.finish()[0] == 0
    world.carry()
    jn.expect("these sentences to")   # the standing sentences are offered once; this run says no
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.")
    assert jn.finish()[0] == 0
    up_pid = start.up_pid(world.jh.copy)
    assert up_pid is not None and installed(world.oh.copy, PERSON) is None

    # the joiner runs join again with --github: its up keeps running; the request now asks for a person
    again = world.gjoin(code, "--wait-seconds", "4")
    again.expect("Tell the owner this machine's key id: ")
    code_, out = again.finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and "Stopped waiting for the owner's slip for the person noor" in flat, out
    assert "still running as it was" in flat and "Nothing is running yet" not in out
    request = json.loads(world.request_path(world.jh).read_text())
    assert (request["person"], request["github"]) == (PERSON, LOGIN)
    join.atomic_write(world.request_path(), world.request_path(world.jh).read_bytes())   # the bridge's copy of the new request

    inv = world.invite()
    inv.expect("already admitted as a machine")
    answer_question(inv, request["key_id"])
    assert f"for the person {PERSON} with the GitHub account {LOGIN}" in inv.flat()
    inv.send("yes")
    inv.expect("Same? (yes/no)")
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish()
    assert code_ == 0 and out.count("Owner key passphrase") == 1 and f"slip for {PERSON} (GitHub account {LOGIN})" in " ".join(out.split()), out
    slip = installed(world.oh.copy, PERSON)
    assert slip.form == "github" and slip.github_key == app_key and slip.copy == NEW_COPY
    assert len(copy_mod.load_slipbook(Copy.open(world.oh.copy))[0].history(NEW_COPY + "-helper")) == 1   # no second helper slip
    world.carry()
    code_, out = world.gjoin(code).finish(timeout=120)
    assert code_ == 0 and "Ready." in out and f"process id {up_pid}" in out, out
    assert "these sentences to" not in out and "(yes/no)" not in out   # asked once, on the first run
    assert installed(world.jh.copy, PERSON).github_key == app_key


def test_the_invite_line_is_spelled_from_the_owners_home_and_help_says_person_is_required():
    home = join.JOIN_SCRIPT.parent
    if os.name == "nt":   # PowerShell hands `~` on as it is: the whole path, to the `.cmd` twin
        assert join.script_line(home.parent) == cli.script_command(join.JOIN_SCRIPT)
    elif " " not in str(home):
        assert join.script_line(home.parent) == "~/" + home.name + "/join"
    assert join.script_line(Path("/nonexistent-home")) == cli.script_command(join.JOIN_SCRIPT)
    assert "required with --github" in " ".join(join.join_parser().format_help().split())


def test_an_owner_on_a_linked_old_install_gets_the_all_nighter_path_in_the_invite_line(tmp_path, monkeypatch):
    home = tmp_path.resolve() / "home"
    (home / "Relate").mkdir(parents=True)
    (home / "All-Nighter").symlink_to(home / "Relate")
    repo = (home / "Relate").resolve()
    monkeypatch.setattr(invitecodes, "REPO", repo)
    monkeypatch.setattr(invitecodes, "JOIN_SCRIPT", repo / "join")
    windows_line = cli.script_command(invitecodes.JOIN_SCRIPT)   # Windows: the whole path, as above
    assert invitecodes.script_line(home) == (windows_line if os.name == "nt" else "~/All-Nighter/join")
    plain = tmp_path.resolve() / "plain"          # no link: the repo's own place under the home, as before
    (plain / "Relate").mkdir(parents=True)
    monkeypatch.setattr(invitecodes, "REPO", (plain / "Relate").resolve())
    monkeypatch.setattr(invitecodes, "JOIN_SCRIPT", (plain / "Relate").resolve() / "join")
    assert invitecodes.script_line(plain) == (cli.script_command(invitecodes.JOIN_SCRIPT) if os.name == "nt" else "~/Relate/join")


# ---- an invite made in the app (docs/join.md, "Made in the app") -------------------------------------------

def test_an_invite_made_in_the_app_is_finished_with_join_invite_name_for_a_github_person(world_of, github):
    from gatekeeper import invites
    world = world_of()
    app_private, app_key = add_user(github)
    world.make_owner()
    made = invites.make(world.oh.root, NEW_COPY, github=LOGIN, person=PERSON)
    assert made["name"] == NEW_COPY and made["line"].endswith(f" --github {LOGIN} --person {PERSON}")
    code = CODE_RE.findall(made["line"])[0]
    assert code == made["code"]

    inv = world.invite()   # `join invite --name jonathan-m2`: the same invite, the request has not come yet
    inv.expect("Waiting for")
    assert code in inv.seen and f"--github {LOGIN} --person {PERSON}" in inv.flat()
    jn = world.gjoin(code)
    jn.expect("Waiting for the owner to admit")
    request = json.loads(world.request_path(world.jh).read_text())
    assert request["invite"] == code.split(".")[4]
    world.carry()
    answer_question(inv, request["key_id"])
    inv.send("yes")
    inv.expect("Same? (yes/no)")
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code_, out = inv.finish()
    assert code_ == 0 and out.count("Owner key passphrase") == 1 and PASSPHRASE not in out, out
    assert installed(world.oh.copy, PERSON).github_key == app_key
    assert installed(world.oh.copy, NEW_COPY + "-helper") is not None
    assert [(d["name"], d["status"]) for d in invites.state(world.oh.root)] == [(NEW_COPY, "admitted")]
    world.carry()
    jn.expect("these sentences to")   # the standing sentences are offered once; this run says no
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.")
    assert jn.finish()[0] == 0
    assert installed(world.jh.copy, PERSON).copy == NEW_COPY


def test_the_person_flags_are_on_the_printed_line_and_need_both_words(world_of, github):
    world = world_of()
    world.make_owner()
    inv = world.invite("--github", LOGIN, "--person", PERSON)
    inv.expect("Waiting for")
    assert f"{CODE_RE.findall(inv.seen)[0]} --github {LOGIN} --person {PERSON}" in inv.flat()
    entry = json.loads((world.oh.root / "join.json").read_text())["invites"][NEW_COPY]
    assert (entry["github"], entry["person"]) == (LOGIN, PERSON)
    inv.abandon()
    for argv, word in ((("--github", LOGIN), "--github needs --person NAME"), (("--person", PERSON), "--person goes with --github"),
                       (("--github=-bad-", "--person", PERSON), "not a GitHub login")):
        code_, out = world.invite(*argv, name="other-name").finish(timeout=60)
        assert code_ == 1 and word in out and "nothing was made" in out, out
    assert "other-name" not in json.loads((world.oh.root / "join.json").read_text())["invites"]


@pytest.mark.parametrize("login, came", [("other-gh", "names other-gh"), (None, "names no GitHub login")])
def test_a_request_from_a_different_github_login_is_refused_and_nothing_is_signed(world_of, github, login, came):
    world = world_of()
    add_user(github)
    world.make_owner()
    inv = world.invite("--github", LOGIN, "--person", PERSON)
    code = world.code_of(inv)
    jn = world.gjoin(code, login=login) if login else world.join(code)
    jn.expect("Waiting for the owner to admit")
    world.carry()
    code_, out = inv.finish(timeout=60)
    flat = " ".join(out.split())
    assert code_ == 1 and f"This invite is for the GitHub login {LOGIN}, but the request {came}. Nothing was signed." in flat, out
    assert "Does it?" not in out and "Owner key passphrase" not in out
    assert not [p for p in (world.oh.shared / "slips").glob("*") if NEW_COPY in p.name or PERSON in p.name]
    assert json.loads((world.oh.root / "join.json").read_text())["invites"][NEW_COPY]["admitted"] is False


@pytest.mark.parametrize("person, word", [("Bad Name!", "not a name this can use"), (NEW_COPY, "cannot share a name with the copy"),
                                          (NEW_COPY + "-helper", "cannot share a name with the copy")])
def test_invite_github_checks_the_person_before_it_prints_a_line(world_of, github, person, word):
    world = world_of()
    world.make_owner()
    before = (world.oh.root / "join.json").read_text() if (world.oh.root / "join.json").exists() else None
    code, out = world.invite("--github", LOGIN, "--person", person).finish(timeout=60)
    flat = " ".join(out.split())
    assert code == 1 and word in flat and "Traceback" not in out, out
    assert "Waiting for" not in out and "--github" not in out.replace(f"--github {LOGIN} --person {person}", "")
    assert ((world.oh.root / "join.json").read_text() if (world.oh.root / "join.json").exists() else None) == before
