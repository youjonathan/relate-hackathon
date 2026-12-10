"""One change signed from end to end the way a GitHub person signs it: the real `start --github` admits the person
(against a stand-in GitHub on 127.0.0.1, `RELATE_GITHUB_API`; the key was made by the desktop app's own code,
desktop/github.js, under node), the real `up` and page server run on a port from 8900 up (never 8770), a draft is made
through the page server, and the desktop app's own confirm path (desktop/confirm.js, its key store and signing code, with
a fake Confirm window) signs it against that page server. No Electron, no window, no call to GitHub; HOME is a
temporary folder. Every process is stopped by its process id (`World.cleanup`). Needs node, so it runs on the Mac."""

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
from pathlib import Path

import pytest

from gatekeeper import githubkeys
from test_github_admit import LOGIN, add_user, gh_env, slip_of  # noqa: F401
from test_github_admit import github, world as _world  # noqa: F401  (fixtures)
from test_start import PASSPHRASE, PERSON, TEST_FOLDERS, World, processes_naming
from test_always_on import wait_for

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "tests" / "js" / "desktop_confirm_run.cjs"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the path here, so the desktop app's code does not run")


def port_from_8900() -> int:
    for port in range(8900, 9100):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise AssertionError("no free port from 8900 up")


@pytest.fixture
def world(_world):  # noqa: F811
    _world.port = port_from_8900()
    _world.args = list(_world.args) + ["--share", "folder"]   # the project has an origin (the GitHub repo name); this test is about signing, not git sharing
    return _world


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    left = processes_naming(TEST_FOLDERS)
    for pid, _cmd in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    assert not left, f"processes of this run's test folders were left running: {left}"


def node(*args, stdin="", env=None):
    run = subprocess.run([NODE, str(RUN), *args], input=stdin, cwd=ROOT, capture_output=True, text=True, timeout=120,
                         env={**os.environ, **(env or {})})
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture
def team(world, github, tmp_path):  # noqa: F811
    """A running team (up and page server) whose person jonathan signs with the key the app's own code made."""
    data = tmp_path / "app-data"
    made = node("make-key", str(data))
    github.add_user(LOGIN, 4242, relate_keys=[(made["public_key"], 1)])
    r = world.run(extra=["--github", LOGIN], env_extra=gh_env(world, github))
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("The key's fingerprint:")
    r.expect(made["fingerprint"])
    r.expect("Same? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    slip = slip_of(world, PERSON)
    assert slip.form == "github" and slip.github_key == made["public_key"]
    assert githubkeys.key_fingerprint(slip.github_key) == made["fingerprint"]
    assert world.port >= 8900 and world.port != 8770
    return data


def new_draft(world):
    status, answer = world.post("/api/drafts", {"idea_title": "Clipboard", "sentence": "an app saves everything you copy",
                                                "reason": "", "add": ["Background saver", "Account sign-in", "History"]})
    assert status == 201, answer
    return answer["id"], answer["statement"]


def change_ids(world):
    status, answer = world.get("/api/changes")
    assert status == 200
    return [c["id"] for c in answer["changes"]]


def test_a_change_confirmed_in_the_apps_confirm_path_is_signed_and_appears_in_changes(world, team):
    draft_id, text = new_draft(world)
    out = node("confirm", str(team), str(world.port), draft_id, PERSON, "confirm", stdin=text)
    answer = out["answer"]
    assert answer["ok"] is True and answer["outcome"] == "accepted", answer
    assert out["shown"] is not None and out["shown"]["login"] == LOGIN and out["shown"]["person"] == PERSON
    wait_for(lambda: draft_id in change_ids(world), "the signed change on /api/changes")
    change = next(c for c in world.get("/api/changes")[1]["changes"] if c["id"] == draft_id)
    assert change["signer"] == PERSON


def test_cancel_in_the_confirm_window_signs_nothing(world, team):
    draft_id, text = new_draft(world)
    out = node("confirm", str(team), str(world.port), draft_id, PERSON, "cancel", stdin=text)
    assert out["answer"]["ok"] is False and "Cancel" in out["answer"]["reason"], out
    assert out["shown"] is not None   # the window was shown, then cancelled
    assert draft_id not in change_ids(world)
    # and nothing arrives later either
    assert wait_for_no(lambda: draft_id in change_ids(world))


def wait_for_no(check, seconds=3):
    import time
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return False
        time.sleep(0.3)
    return True
