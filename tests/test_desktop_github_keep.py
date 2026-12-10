"""A second project's join needs no GitHub step: the desktop app signs her in once with the permission kept (its own
sign-in code under node, against the stand-in GitHub in desktop/test/standin/github.js on a port from 8900 up, the
stand-in Keychain program, a plain test key store, no Electron), then two different teams, two owners and two project
folders, each admit her by a real `join CODE --github LOGIN --person NAME` on "her Mac" with that same key (the owner's
stand-in of GitHub's key list, as tests/test_join_github.py). After each join a new node process (a reopen) answers what
the app would do: no sign-in, her own person at that team's copy, and the stand-in GitHub saw no request since the one
sign-in. Every process this module starts is stopped by its process id; HOME is a temporary folder; no port is 8770 or
8765; no call to the real GitHub or the real Keychain. Needs node, so it runs on the Mac."""

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from gatekeeper import githubkeys
from test_githubkeys import iso
from test_join_github import (GWorld, answer_question, github, installed, nothing_left_running_at_the_end,  # noqa: F401
                              world_of, PASSPHRASE)  # noqa: F401  (fixtures)
from test_join import home_is_a_temporary_folder  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "tests" / "js" / "desktop_keep_run.cjs"
STANDIN_GITHUB = ROOT / "desktop" / "test" / "standin" / "github.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not on the path here, so the desktop app's code does not run")

LOGIN, PERSON, UID = "emma-gh", "emma", 4242


def port_from_8900() -> int:
    for port in range(8900, 9100):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise AssertionError("no free port from 8900 up")


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@pytest.fixture
def app_github():
    """The stand-in GitHub the app signs in against (node, a child process on a port from 8900 up); its address."""
    started = []
    env = {"PATH": os.environ.get("PATH", ""), "STANDIN_GITHUB_LOGIN": LOGIN, "STANDIN_GITHUB_ID": str(UID),
           "STANDIN_GITHUB_TOKEN": "gho_keepjoinTOKEN000000000"}
    for _ in range(5):
        port = port_from_8900()
        proc = subprocess.Popen([NODE, str(STANDIN_GITHUB), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        started.append(proc.pid)
        base = f"http://127.0.0.1:{port}"
        end = time.monotonic() + 15
        up = False
        while time.monotonic() < end and proc.poll() is None and not up:
            try:
                urllib.request.urlopen(base + "/_count", timeout=2).read()
                up = True
            except OSError:
                time.sleep(0.1)
        if up:
            break
        with contextlib.suppress(OSError):
            os.kill(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
    else:
        raise AssertionError("the stand-in GitHub did not start")
    try:
        yield base
    finally:
        with contextlib.suppress(OSError):
            os.kill(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
        assert not alive(proc.pid)


def node(mode, tmp_path, base, stdin=""):
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path / "her-mac"), "RELATE_STANDIN_KEYCHAIN": str(tmp_path / "her-keychain.json")}
    run = subprocess.run([NODE, str(RUN), mode, str(tmp_path / "her-mac" / "app-data"), str(tmp_path / "her-keychain.json"), base],
                         input=stdin, cwd=ROOT, capture_output=True, text=True, timeout=120, env=env)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def people_of(copy_dir: Path) -> str:
    env = {**os.environ, "HOME": str(copy_dir.parent), "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"}
    run = subprocess.run([sys.executable, "-m", "gatekeeper.desktop", "people", str(copy_dir)], env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    return run.stdout


def joins_with(world):
    """The real join for her, from her own Mac: the owner makes the invite (`join invite --name NAME ...`), she runs
    `join CODE --home DIR --person NAME --github LOGIN`, the owner says yes to the key id and to the key's fingerprint, and
    the join finishes with her slip installed. Returns the owner's output."""
    world.make_owner()
    inv = world.invite()
    code = world.code_of(inv)
    jn = world.gjoin(code, person=PERSON, login=LOGIN)
    jn.expect("Waiting for the owner to admit")
    world.carry()
    key_id = json.loads(world.request_path(world.jh).read_text())["key_id"]
    answer_question(inv, key_id)
    inv.send("yes")
    return inv, jn


def finish_join(world, inv, jn, fingerprint):
    inv.expect("The key's fingerprint:")
    inv.expect(fingerprint)
    inv.expect("Same? (yes/no)")
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code, out = inv.finish(timeout=60)
    assert code == 0, out
    world.carry()
    jn.expect("these sentences to")   # the standing sentences are offered once per project; this run says no (as tests/test_join.py)
    jn.expect("(yes/no)")
    jn.send("no")
    jn.expect("Ready.")
    code, out = jn.finish(timeout=120)
    assert code == 0, out


def test_a_second_projects_join_needs_no_github_step_and_an_old_key_needs_only_its_fingerprint_from_the_owner(world_of, github, app_github, tmp_path):
    # her one sign-in in the app: the permission is kept, the key is registered with the (stand-in) GitHub
    signed = node("sign-in", tmp_path, app_github)
    assert (signed["login"], signed["id"], signed["phase"]) == (LOGIN, str(UID), "done")
    key, fingerprint = signed["public_key"], signed["fingerprint"]
    assert githubkeys.key_fingerprint(key) == fingerprint
    github.add_user(LOGIN, UID, relate_keys=[(key, 1)])   # what the owners' side of GitHub lists: her `Relate ` key, made a minute ago

    # right after the sign-in, a reopen: no sign-in is asked, no person yet at any team
    first = node("reopen", tmp_path, app_github, stdin="[]")
    assert first["needs_sign_in"] is False and first["person"] is None
    requests_after_sign_in = first["requests"]
    assert requests_after_sign_in > 0

    # team 1: the owner types nothing about a key (hers is new)
    team1 = world_of()
    inv, jn = joins_with(team1)
    finish_join(team1, inv, jn, fingerprint)
    slip = installed(team1.oh.copy, PERSON)
    assert slip.form == "github" and slip.is_login(LOGIN) and slip.github_key == key
    reopened = node("reopen", tmp_path, app_github, stdin=people_of(team1.jh.copy))
    assert reopened == {"needs_sign_in": False, "person": PERSON, "requests": requests_after_sign_in}

    # team 2, another owner and another project, a week later: her key is old (two hours), so the owner's plain
    # `join invite` is refused, and the owner reads the fingerprint her app shows and types `--key-fingerprint`
    github.signing[LOGIN][0]["created_at"] = iso(120)
    team2 = world_of()
    team2.make_owner()
    inv = team2.invite()
    code = team2.code_of(inv)
    jn = team2.gjoin(code, person=PERSON, login=LOGIN)
    jn.expect("Waiting for the owner to admit")
    team2.carry()
    answer_question(inv, json.loads(team2.request_path(team2.jh).read_text())["key_id"])
    inv.send("yes")
    refused, out = inv.finish(timeout=60)
    flat = " ".join(out.split())
    assert refused == 1 and "was made in the last 30 minutes" in flat and "--key-fingerprint" in flat, out
    inv = team2.invite("--key-fingerprint", fingerprint)   # exactly this, with the fingerprint her app shows
    team2.code_of(inv)
    answer_question(inv)
    inv.send("yes")
    finish_join(team2, inv, jn, fingerprint)
    slip2 = installed(team2.oh.copy, PERSON)
    assert slip2.form == "github" and slip2.github_key == key
    reopened2 = node("reopen", tmp_path, app_github, stdin=people_of(team2.jh.copy))
    assert reopened2 == {"needs_sign_in": False, "person": PERSON, "requests": requests_after_sign_in}
    # and her first project is still hers after the reopen
    assert node("reopen", tmp_path, app_github, stdin=people_of(team1.jh.copy))["person"] == PERSON
    assert team1.base != team2.base and team1.owner_project != team2.owner_project


def test_the_joins_the_app_runs_never_get_the_app_permission_and_keep_stripping_the_test_variables(tmp_path):
    """The arguments and the environment come from the app's own code (`joinArgs` and `permissionJoin` under node), with the
    switch on, a Keychain program and the item there: the join never gets `--app-permission` (it uses the person's own git
    access), the child's environment carries the test Keychain variables only for an unpackaged run with the test program and
    none of them for a packaged app, and no token is in either."""
    script = ("const { joinArgs, permissionJoin } = require(process.argv[1] + '/desktop/joinrun.js');"
              "const [root, code, home, packaged] = process.argv.slice(1);"
              "const own = { PATH: '/usr/bin', HOME: home, RELATE_STANDIN_KEYCHAIN: home + '/k.json', RELATE_GITHUB_GIT: 'http://127.0.0.1:5555' };"
              "const r = permissionJoin({ env: own, isPackaged: packaged === 'yes', keepOn: true, program: root + '/desktop/test/standin/security.js',"
              " testProgram: true, has: true, repo: root });"
              "console.log(JSON.stringify({ args: joinArgs({ code, project: null, home, person: 'emma', appPermission: r.appPermission }), env: r.env }));")

    def ask(packaged):
        asked = subprocess.run([NODE, "-e", script, str(ROOT), "rj2.example", str(tmp_path), packaged], capture_output=True, text=True, timeout=60)
        assert asked.returncode == 0, asked.stderr
        return json.loads(asked.stdout)

    loose = ask("no")
    assert loose["args"][:3] == ["-u", "-m", "gatekeeper.join"] and "--app-permission" not in loose["args"]
    assert loose["env"]["RELATE_TEST_KEYCHAIN_PROGRAM"] == str(ROOT / "tests" / "standin_security.py")
    assert loose["env"]["RELATE_GITHUB_GIT"] == "http://127.0.0.1:5555"
    shipped = ask("yes")
    assert "--app-permission" not in shipped["args"]
    assert not {"RELATE_TEST_KEYCHAIN_PROGRAM", "RELATE_STANDIN_KEYCHAIN", "RELATE_GITHUB_GIT"} & set(shipped["env"])
