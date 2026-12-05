"""`add-person` (docs/add-person.md): a teammate who never opens a terminal joins on the owner's laptop.

Every run here is the real `start` or `add-person` script under a pseudo-terminal, in temporary folders
(`tests/test_start.py`'s World: a temporary git repo, --home and --key, --no-open). The test types the
owner key's passphrase on the terminal. The passkeys are software passkeys (`passkeys.SoftwarePasskey`)
posted to each page server the way the page posts them, so these tests show the command's steps work, not
that a real passkey protects anyone. Every process a test starts is stopped by its process id."""

import contextlib
import http.client
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import pytest

from gatekeeper import addperson, copy as copy_mod, passkeys, start
from gatekeeper.copy import Copy
from test_start import (PASSPHRASE, PERSON, TEST_FOLDERS, ENV, Run, World, first_group, first_run,
                        processes_naming, tree, two_keys)

REPO = Path(__file__).resolve().parent.parent
ADD = REPO / "add-person"
NAME = "noor"


class AddRun(Run):
    """One `add-person` run under a pseudo-terminal (what the owner sees and types)."""

    def __init__(self, argv, cwd, home_dir):
        import pty
        env = {**ENV, "HOME": str(home_dir)}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(ADD), [str(ADD), *argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof, self.code = "", 0, False, None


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
    w = World()
    try:
        yield w
    finally:
        # NAME's page servers are named in people/*.json; their command names the copy folder too, so
        # World.cleanup's last sweep (by the test's own folder) finds any left
        w.cleanup()


def add(world, *extra, name=NAME):
    r = AddRun(["--home", str(world.home), "--no-open", *extra, *([name] if name else [])],
               world.project, world.fake_home)
    world.runs.append(r)
    return r


def kit(world):
    """`start` run through for the owner (maya); returns the owner's passkey."""
    owner = passkeys.SoftwarePasskey()
    first_run(world, owner)
    return owner


def post(port, path, body, method="POST"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    data = b"" if body is None else json.dumps(body).encode()
    c.putrequest(method, path, skip_host=True)
    c.putheader("Host", f"localhost:{port}")
    c.putheader("Origin", f"http://localhost:{port}")
    c.putheader("Content-Type", "application/json")
    c.putheader("Content-Length", str(len(data)))
    c.endheaders()
    c.send(data)
    r = c.getresponse()
    out = json.loads(r.read().decode())
    c.close()
    return r.status, out


def request_for(port, passkey, name=NAME):
    """What NAME's page does when NAME makes a passkey."""
    status, answer = post(port, "/api/admission", {
        "name": name, "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
        "credential": passkeys.b64u_encode(passkey.credential_id), "origin": f"http://localhost:{port}"})
    assert status == 200, answer
    return answer


def page_up_without_a_passkey(world):
    """A run that ends because no passkey was made in time: NAME's page stays up. Returns its port."""
    code, out = add(world, "--wait-seconds", "3").finish(timeout=180)
    assert code == 1 and "No passkey arrived" in out, out
    return json.loads((world.home / "people" / f"{NAME}.json").read_text())["port"]



def admit_noor(world, noor=None):
    """add-person typed through to the end: NAME's passkey posted, the owner says yes, the passphrase typed.
    Returns (port, output)."""
    noor = noor or passkeys.SoftwarePasskey()
    r = add(world)
    r.expect("Waiting for it.")
    port = int(re.search(r"http://localhost:(\d+)/#/new", r.seen).group(1))
    request_for(port, noor)
    r.expect(f"Is {NAME} beside you, and does {NAME}'s page show this fingerprint? (yes/no)")
    assert passkeys.key_fingerprint(noor.public_key_spki_der) in r.seen
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    return port, out


def slip_of(world, name=NAME):
    return copy_mod.load_slipbook(Copy.open(world.copy_dir))[0].current(name)


def wait_for_slip_taken_in(world, seconds=90):
    """Wait, bounded, until `up`'s state.json shows every slip pair in the copy's slips/ folder read
    (`slips_held` has reached the number of pairs there); return `up`'s process id."""
    state_path = world.copy_dir / "state.json"
    slips_dir = Copy.open(world.copy_dir).slips_dir
    wanted = len([f for f in os.listdir(slips_dir) if f.endswith(".toml")])

    def taken_in():
        try:
            state = json.loads(state_path.read_text())
        except (OSError, ValueError):
            return None
        return state["pid"] if state.get("up") is True and state.get("slips_held", 0) >= wanted else None

    pid = start.wait_until(taken_in, seconds)
    assert pid, f"`up` did not take in the {wanted} slips within {seconds} seconds: {state_path.read_text()}"
    return pid


def test_noor_is_admitted_end_to_end_and_up_accepts_noors_change(world):
    kit(world)
    owner_pids = world.pids()
    noor = passkeys.SoftwarePasskey()
    port, out = admit_noor(world, noor)
    assert port != world.port and port > world.port
    origin = f"http://localhost:{port}"
    flat = " ".join(out.split())
    assert f"{NAME}: open this address on this laptop and make your passkey: {origin}/#/new" in flat
    assert "Stop them first" in flat or "stop every AI coding helper" in flat
    assert PASSPHRASE not in out and "restart" not in out.lower()
    for part in ("can now sign in New change", f"{origin}/", "`up` takes the slip in", f"--stop {NAME}",
                 "`start --stop` stops the owner's page and `up`"):
        assert part in flat, part
    slip = slip_of(world)
    assert slip.is_person and slip.copy == "maya-laptop" and slip.origin == origin
    assert slip.passkey == passkeys.b64u_encode(noor.public_key_spki_der)
    assert (Copy.open(world.copy_dir).keys_dir / f"{NAME}.key").exists()
    kept = json.loads((world.home / "people" / f"{NAME}.json").read_text())
    assert kept["port"] == port and kept["person"] == NAME and kept["up"] is True
    assert addperson.person_page_pid(start.Home(world.home), NAME) == kept["pid"]
    assert world.pids() == owner_pids   # the owner's page and `up` were not touched
    assert PERSON not in json.dumps(kept)

    assert wait_for_slip_taken_in(world) == owner_pids["up"]   # the same `up`: no restart
    status, draft = post(port, "/api/drafts", {"idea_title": "Shift Match", "sentence": "Volunteers sign up in an app",
                                                "reason": "", "add": ["Calendar view", "Google sign-in"]})
    assert status == 201, draft
    status, shown = post(port, f"/api/drafts/{draft['id']}/challenge", {})
    assert status == 200, shown
    status, signed = post(port, f"/api/drafts/{draft['id']}/sign", {
        "statement": shown["statement"], "assertion": noor.assertion(shown["statement"].encode("utf-8"), origin)})
    assert status == 200 and signed["outcome"] == "accepted", signed
    changes = start.wait_until(lambda: post(port, "/api/changes", None, "GET")[1]["changes"], 60)
    assert [c["signer"] for c in changes] == [NAME] and changes[0]["id"] == draft["id"]
    assert world.pids()["up"] == owner_pids["up"]   # still the `up` that was running before noor was admitted


def test_running_it_again_for_an_admitted_name_makes_no_slip_and_starts_a_page_that_is_down(world):
    kit(world)
    port, _ = admit_noor(world)
    home = start.Home(world.home)
    pid = addperson.person_page_pid(home, NAME)
    slips_before = tree(world.copy_dir / "slips")
    keys_before = tree(Copy.open(world.copy_dir).keys_dir)
    code, out = add(world).finish(timeout=120)   # page up: nothing asked, nothing started
    assert code == 0, out
    assert "already admitted" in out and "Started" not in out and "passphrase" not in out.lower()
    assert addperson.person_page_pid(home, NAME) == pid
    # stop NAME's page (and only it), then run again: it starts again, on the same port, no new slip
    code, stopped = add(world, "--stop").finish(timeout=120)
    assert code == 0 and f"stopped (process id {pid})" in stopped, stopped
    assert start.pid_gone(pid) and addperson.person_page_pid(home, NAME) is None
    assert world.pids().keys() == {"page", "up"}   # the owner's page and `up` still run
    code, again = add(world).finish(timeout=120)
    assert code == 0 and "already admitted" in again and f"Started {NAME}'s page server at http://localhost:{port}/" in again
    assert addperson.person_page_pid(home, NAME) not in (None, pid)
    assert tree(world.copy_dir / "slips") == slips_before and tree(Copy.open(world.copy_dir).keys_dir) == keys_before


def test_stop_stops_only_noors_page(world):
    kit(world)
    port, _ = admit_noor(world)
    home = start.Home(world.home)
    pid = addperson.person_page_pid(home, NAME)
    owner = world.pids()
    decoy = subprocess.Popen(["/bin/sleep", "600"])
    world.decoys.append(decoy)
    code, out = add(world, "--stop").finish(timeout=120)
    assert code == 0 and f"{NAME}'s page server: stopped (process id {pid})" in out and "`start --stop`" in out, out
    assert start.pid_gone(pid) and decoy.poll() is None
    assert world.pids() == owner   # the owner's page server and `up` run on, same process ids
    assert world.get("/api/changes")[0] == 200
    with pytest.raises(OSError):
        post(port, "/api/changes", None, "GET")
    assert json.loads((world.home / "people" / f"{NAME}.json").read_text())["up"] is False
    # stopping again says there is nothing to stop
    code, again = add(world, "--stop").finish(timeout=60)
    assert code == 0 and "not running" in again
    # a file naming a process that is not NAME's page stops nothing
    (world.home / "people" / f"{NAME}.json").write_text(json.dumps(
        {"up": True, "pid": decoy.pid, "port": port, "copy": str(world.copy_dir), "person": NAME}))
    code, refused = add(world, "--stop").finish(timeout=60)
    assert code == 1 and "stopped nothing" in refused and decoy.poll() is None


def test_a_no_admits_nothing(world):
    kit(world)
    before = tree(world.copy_dir / "slips")
    r = add(world)
    r.expect("Waiting for it.")
    port = int(re.search(r"http://localhost:(\d+)/#/new", r.seen).group(1))
    request_for(port, passkeys.SoftwarePasskey())
    r.expect("does %s's page show this fingerprint? (yes/no)" % NAME)
    r.send("no")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in " ".join(out.split()), out
    assert "Owner key passphrase" not in out
    assert slip_of(world) is None and tree(world.copy_dir / "slips") == before
    assert not (Copy.open(world.copy_dir).keys_dir / f"{NAME}.key").exists()


def test_anything_but_yes_admits_nothing(world):
    kit(world)
    r = add(world)
    r.expect("Waiting for it.")
    port = int(re.search(r"http://localhost:(\d+)/#/new", r.seen).group(1))
    request_for(port, passkeys.SoftwarePasskey())
    r.expect("(yes/no)")
    for _ in range(3):
        r.send("maybe")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in " ".join(out.split()) and slip_of(world) is None


def two_requests(world, mine, other):
    """NAME's page is up and both requests are in the folder before add-person looks."""
    kit(world)
    port = page_up_without_a_passkey(world)
    request_for(port, other)
    request_for(port, mine)
    r = add(world)
    r.expect("Type the first four characters of the fingerprint %s's page shows:" % NAME)
    return r, port


def test_two_requests_sharing_a_first_four_characters_admit_nothing(world):
    mine, other = two_keys(same_first_group=True)
    r, _port = two_requests(world, mine, other)
    r.send(first_group(mine))
    code, out = r.finish()
    flat = " ".join(out.split())
    assert code == 1 and "more than one request for this name starts with" in flat and "Nothing was admitted" in flat
    assert "another program on this laptop" in flat and "run the same command again" in flat
    for f in (world.copy_dir / "admission").glob(f"{NAME}-*.json"):
        assert str(f) in out   # the files are named
    assert "Owner key passphrase" not in out and slip_of(world) is None


def test_two_requests_the_group_typed_admits_only_that_one_after_a_last_yes(world):
    mine, other = two_keys()
    r, _port = two_requests(world, mine, other)
    r.send(first_group(mine))
    r.expect("(yes/no)")
    assert r.seen.count(passkeys.key_fingerprint(mine.public_key_spki_der)) >= 2   # the whole one is shown again
    assert f"Is {NAME} beside you" in r.seen
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    assert slip_of(world).passkey == passkeys.b64u_encode(mine.public_key_spki_der)


def test_two_requests_a_no_to_the_last_question_admits_nothing(world):
    mine, other = two_keys()
    r, _port = two_requests(world, mine, other)
    r.send(first_group(mine))
    r.expect("(yes/no)")
    r.send("no")
    code, out = r.finish()
    assert code == 1 and "Nothing was admitted" in " ".join(out.split()) and slip_of(world) is None


def test_a_request_made_on_another_page_is_not_used(world):
    kit(world)
    port = page_up_without_a_passkey(world)
    mine = passkeys.SoftwarePasskey()
    planted = passkeys.SoftwarePasskey()
    request_for(port, mine)
    fp = passkeys.key_fingerprint(planted.public_key_spki_der).replace(" ", "")[:16]
    existing = next((world.copy_dir / "admission").glob(f"{NAME}-*.json")).name
    assert re.fullmatch(rf"{NAME}-[0-9a-f]{{16}}\.json", existing)
    other = world.copy_dir / "admission" / f"{NAME}-{fp}.json"
    other.write_text(json.dumps({"passkey": passkeys.b64u_encode(planted.public_key_spki_der),
                                 "credential": passkeys.b64u_encode(planted.credential_id),
                                 "origin": f"http://localhost:{port + 1}"}))
    r = add(world)
    r.expect("(yes/no)")
    assert str(other) in r.seen and f"not on http://localhost:{port}" in " ".join(r.seen.split())
    assert passkeys.key_fingerprint(planted.public_key_spki_der) not in r.seen
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    code, out = r.finish()
    assert code == 0, out
    assert slip_of(world).passkey == passkeys.b64u_encode(mine.public_key_spki_der)   # never the planted one


def test_a_name_that_is_the_owners_is_refused_and_nothing_is_started(world):
    kit(world)
    before = tree(world.copy_dir / "slips")
    code, out = add(world, name=PERSON).finish(timeout=60)
    assert code == 1 and "owner's own name" in out and "Nothing was made" in out
    assert not (world.home / "people").exists() and tree(world.copy_dir / "slips") == before
    for bad in ("owner", "Noor", "no or", "x" * 40):
        code, out = add(world, name=bad).finish(timeout=60)
        assert code == 1 and "is not a name this can use" in out
    assert not (world.home / "people").exists()


def test_a_slip_that_is_not_a_persons_is_refused(world):
    kit(world)
    code, out = add(world, name="maya-laptop-helper").finish(timeout=60)
    assert code == 1 and "not a person's" in out and not (world.home / "people").exists()


def test_without_a_started_kit_it_stops_and_makes_nothing(world):
    r = add(world)
    code, out = r.finish(timeout=60)
    assert code == 1 and "run the start command first" in " ".join(out.split())
    assert not world.home.exists()


def test_a_port_the_owner_or_another_page_uses_is_refused(world):
    kit(world)
    code, out = add(world, "--port", str(world.port)).finish(timeout=60)
    assert code == 1 and "already used" in out and not (world.home / "people").exists()
    code, out = add(world, "--port", "0").finish(timeout=60)
    assert code == 1 and "not a port number" in out


def test_a_wait_that_is_not_a_positive_number_is_one_plain_line(world):
    kit(world)
    code, out = add(world, "--wait-seconds", "0").finish(timeout=60)
    assert code == 1 and "not a number of seconds" in out and not (world.home / "people").exists()


def test_the_script_runs_from_any_folder(tmp_path):
    out = subprocess.run([str(ADD), "--help"], cwd=tmp_path, env=ENV, capture_output=True, text=True)
    assert out.returncode == 0 and "--no-open" in out.stdout and "--stop" in out.stdout
