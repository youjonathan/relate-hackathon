"""`start --github` and `add-person --github` (docs/start.md, docs/add-person.md): the real scripts under
a pseudo-terminal, in temporary folders (`tests/test_start.py`'s World), against a stand-in GitHub on
127.0.0.1 (`RELATE_GITHUB_API`) and a fake `gh` first on the PATH. No test calls GitHub or sees a real
token; `HOME` is a temporary folder. Every process a test starts is stopped by its process id."""

import contextlib
import os
import pty
import signal
import subprocess

import pytest

from gatekeeper import copy as copy_mod, githubkeys, passkeys
from gatekeeper.copy import Copy
from test_github_slips import ANN  # noqa: F401  (keeps the helper tests' names in one place)
from test_githubkeys import StandIn, fake_gh, new_ssh_key
from test_start import (ENV, PASSPHRASE, PERSON, TEST_FOLDERS, Run, World, first_run, processes_naming, tree)

from test_add_person import ADD, NAME

LOGIN = "maya-gh"
NOOR_LOGIN = "noor-gh"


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
    w = World()
    subprocess.run(["git", "-C", str(w.project), "remote", "add", "origin", "https://github.com/acme/proj.git"],
                   check=True, capture_output=True)
    try:
        yield w
    finally:
        w.cleanup()


@pytest.fixture
def github():
    g = StandIn()
    try:
        yield g
    finally:
        g.close()


def gh_env(world, github, access="204"):
    """The environment of a run: the stand-in GitHub, and a fake `gh` ahead of any real one."""
    folder = world.base / "fakebin"
    folder.mkdir(exist_ok=True)
    fake_gh(folder, access=access)
    return {"RELATE_GITHUB_API": github.url, "PATH": f"{folder}:{os.environ['PATH']}"}


def add_user(github, login, uid, minutes_ago=1):
    private, text = new_ssh_key()
    github.add_user(login, uid, relate_keys=[(text, minutes_ago)])
    return private, text


class AddRun(Run):
    def __init__(self, argv, cwd, home_dir, env_extra=None):
        env = {**ENV, "HOME": str(home_dir), **(env_extra or {})}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(ADD), [str(ADD), *argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof, self.code = "", 0, False, None


def add(world, *extra, env, name=NAME):
    r = AddRun(["--home", str(world.home), "--no-open", *extra, name], world.project, world.fake_home, env)
    world.runs.append(r)
    return r


def slip_of(world, name):
    book, errors = copy_mod.load_slipbook(Copy.open(world.copy_dir))
    assert errors == []
    return book.current(name)


def first_github_run(world, env, answer="yes"):
    r = world.run(extra=["--github", LOGIN], env_extra=env)
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("Same? (yes/no)")
    r.send(answer)
    return r


# ---- start --github ------------------------------------------------------------------------------------------

def test_start_github_admits_the_owner_by_login_without_a_passkey_and_a_second_run_changes_nothing(world, github):
    _private, text = add_user(github, LOGIN, 4242)
    env = gh_env(world, github)
    r = world.run(extra=["--github", LOGIN], env_extra=env)
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("The key's fingerprint:")
    r.expect(githubkeys.key_fingerprint(text))
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    assert "Waiting for it" not in out and "Make a passkey" not in out
    slip = slip_of(world, PERSON)
    assert slip.form == "github" and slip.github == LOGIN and slip.github_id == "4242"
    assert slip.github_key == text and slip.passkey is None and slip.copy == "maya-laptop"
    assert set(world.pids()) == {"page", "up"}
    assert world.get("/api/passkey")[1]["state"] == "github"

    before_requests = list(github.requests)
    before = tree(world.copy_dir / "slips")
    code, again = world.run(extra=["--github", LOGIN], env_extra=env).finish(timeout=90)  # a prompt would hang
    assert code == 0, again
    assert "passphrase" not in again.lower() and "Signed" not in again
    assert tree(world.copy_dir / "slips") == before and github.requests == before_requests
    code, plain = world.run(env_extra=env).finish(timeout=90)   # without --github the run is as before
    assert code == 0 and tree(world.copy_dir / "slips") == before


def test_start_github_no_to_the_fingerprint_admits_nothing(world, github):
    add_user(github, LOGIN, 4242)
    r = first_github_run(world, gh_env(world, github), answer="no")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in out
    assert slip_of(world, PERSON) is None


def test_start_github_with_no_recent_key_stops_with_a_plain_line(world, github):
    add_user(github, LOGIN, 4242, minutes_ago=90)
    r = world.run(extra=["--github", LOGIN], env_extra=gh_env(world, github))
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 1 and "30 minutes" in " ".join(out.split()) and "Nothing was changed" in out
    assert "Traceback" not in out and out.strip().splitlines()[-1].startswith("none of maya-gh")   # one plain line
    assert slip_of(world, PERSON) is None


def test_start_github_that_is_not_a_login_stops_before_anything_is_made(world, github):
    code, out = world.run(extra=["--github", "bad--login"], env_extra=gh_env(world, github)).finish(timeout=60)
    assert code == 1 and "not a GitHub login" in out and not world.home.exists()


def test_start_github_offers_a_person_with_a_passkey_a_switch_and_keeps_the_key_and_copy(world, github):
    passkey = passkeys.SoftwarePasskey()
    first_run(world, passkey)
    before = slip_of(world, PERSON)
    assert before.form == "passkey" and before.version == 1
    _private, text = add_user(github, LOGIN, 4242)
    env = gh_env(world, github)
    # one passkey change is signed first: the copy's last own record is number 1, so the cut-off is 2
    origin = f"http://localhost:{world.port}"
    status, draft = world.post("/api/drafts", {"idea_title": "Shift Match", "sentence": "Volunteers sign up in an app",
                                                "reason": "", "add": ["Calendar view", "Google sign-in"]})
    assert status == 201, draft
    status, shown = world.post(f"/api/drafts/{draft['id']}/challenge", {})
    assert status == 200, shown
    status, signed = world.post(f"/api/drafts/{draft['id']}/sign", {
        "statement": shown["statement"], "assertion": passkey.assertion(shown["statement"].encode("utf-8"), origin)})
    assert status == 200 and signed["outcome"] == "accepted", signed
    # a "no" changes nothing
    r = world.run(extra=["--github", LOGIN], env_extra=env)
    r.expect("Switch maya to GitHub?")
    r.expect("last passkey change")
    r.send("no")
    code, out = r.finish()
    assert code == 1 and "Not switched" in out and slip_of(world, PERSON).version == 1
    # a "yes" switches
    r = world.run(extra=["--github", LOGIN], env_extra=env)
    r.expect("Switch maya to GitHub?")
    r.send("yes")
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    after = slip_of(world, PERSON)
    assert after.form == "github" and after.version == 2 and after.github_key == text
    assert after.github_from == 2   # the copy's last own record (1) + 1
    assert "numbered 2 and later" in " ".join(out.split())
    assert after.key == before.key and after.copy == before.copy
    assert world.get("/api/passkey")[1]["state"] == "github"


# ---- add-person --github -------------------------------------------------------------------------------------

def test_add_person_github_admits_by_login_with_no_page_and_no_passkey_wait_for_a_github_owner(world, github):
    add_user(github, LOGIN, 4242)
    _noor, noor_text = add_user(github, NOOR_LOGIN, 777)
    env = gh_env(world, github, access="404")
    r = first_github_run(world, env)
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    assert r.finish()[0] == 0
    pids = world.pids()

    r = add(world, "--github", NOOR_LOGIN, env=env)
    r.expect("The key's fingerprint:")
    r.expect(githubkeys.key_fingerprint(noor_text))
    r.expect("by voice, video or in person")
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    assert "cannot reach acme/proj" in out
    assert "`up` takes the slip in" in out and "Waiting" not in out and "Started" not in out
    slip = slip_of(world, NAME)
    assert slip.form == "github" and slip.github == NOOR_LOGIN and slip.github_key == noor_text
    assert world.pids() == pids and not (world.home / "people").exists()
    # a second run, and the same name with another login, change nothing
    before = tree(world.copy_dir / "slips")
    code, again = add(world, "--github", NOOR_LOGIN, env=env).finish(timeout=90)
    assert code == 0 and "already admitted" in again and tree(world.copy_dir / "slips") == before
    code, other = add(world, "--github", LOGIN, env=env).finish(timeout=90)
    assert code == 1 and "already admitted with the GitHub account" in other
    # without --github, the name that is a GitHub person is not given a page
    code, plain = add(world, env=env).finish(timeout=90)
    assert code == 0 and "already admitted with the GitHub account" in plain and not (world.home / "people").exists()


def test_add_person_github_for_a_passkey_owner_a_no_and_a_missing_key(world, github):
    owner = passkeys.SoftwarePasskey()
    first_run(world, owner)
    add_user(github, NOOR_LOGIN, 777)
    github.add_user("empty-gh", 5)
    env = gh_env(world, github)
    r = add(world, "--github", NOOR_LOGIN, env=env)
    r.expect("Same? (yes/no)")
    r.send("no")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in out and slip_of(world, NAME) is None
    code, out = add(world, "--github", "empty-gh", env=env).finish(timeout=60)
    assert code == 1 and "no Relate key on GitHub" in out and slip_of(world, NAME) is None
    add_user(github, "old-gh", 9, minutes_ago=90)
    code, out = add(world, "--github", "old-gh", env=env).finish(timeout=60)
    assert code == 1 and "30 minutes" in " ".join(out.split()) and "Traceback" not in out and slip_of(world, NAME) is None
    code, out = add(world, "--github", "nobody-gh", env=env).finish(timeout=60)
    assert code == 1 and "GitHub" in out and slip_of(world, NAME) is None
    r = add(world, "--github", NOOR_LOGIN, env=env)
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    assert slip_of(world, NAME).form == "github" and slip_of(world, PERSON).form == "passkey"


# ---- a stopped admission is carried on; a broken log is one plain line ---------------------------------------

def test_start_github_stopped_after_the_key_was_kept_is_carried_on_by_the_next_run_with_the_same_key(world, github):
    add_user(github, LOGIN, 4242)
    env = gh_env(world, github)
    r = first_github_run(world, env)
    r.expect("Owner key passphrase")   # the carrier key is kept by now; the run is stopped here
    r.abandon()
    key_file = world.copy_dir / "keys" / f"{PERSON}.key"
    assert key_file.exists() and slip_of(world, PERSON) is None
    kept = key_file.read_bytes()
    world.stop_all_naming_the_folder()
    r = world.run(extra=["--github", LOGIN], env_extra=env)
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    slip = slip_of(world, PERSON)
    assert slip.form == "github" and slip.version == 1 and key_file.read_bytes() == kept


def test_add_person_github_stopped_after_the_key_was_kept_is_carried_on_with_the_same_key(world, github):
    first_run(world, passkeys.SoftwarePasskey())
    add_user(github, NOOR_LOGIN, 777)
    env = gh_env(world, github)
    r = add(world, "--github", NOOR_LOGIN, env=env)
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.abandon()
    key_file = world.copy_dir / "keys" / f"{NAME}.key"
    assert key_file.exists() and slip_of(world, NAME) is None
    kept = key_file.read_bytes()
    r = add(world, "--github", NOOR_LOGIN, env=env)
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    assert slip_of(world, NAME).form == "github" and key_file.read_bytes() == kept


def test_a_change_log_that_cannot_be_read_is_one_plain_line_not_a_traceback(world, github):
    first_run(world, passkeys.SoftwarePasskey())
    add_user(github, LOGIN, 4242)
    env = gh_env(world, github)
    code, out = world.run(args=["--stop", "--home", str(world.home)]).finish(timeout=120)
    assert code == 0, out
    with open(world.copy_dir / "changes.jsonl", "a", encoding="utf-8") as f:
        f.write("this is not a record\n")
    r = world.run(extra=["--github", LOGIN], env_extra=env)
    r.expect("Switch maya to GitHub?")
    r.send("yes")
    r.expect("Same? (yes/no)")
    r.send("yes")
    code, out = r.finish()
    assert code == 1 and "Traceback" not in out and "Nothing was changed" in out, out
    assert slip_of(world, PERSON).form == "passkey"
