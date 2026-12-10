#!/usr/bin/env python3
"""How long a signed change takes to reach a teammate's laptop (docs/sync.md, "Speed"): the real `up` and the real git-mode bridge
on two laptops, through one git remote, 20 signed changes made on this side and timed until the other side has taken each in.

    .venv/bin/python tools/records-speed/measure.py --remote URL --other local:/abs/folder|ssh:user@host:/abs/folder [--changes 20]

`--remote` is a git repository both machines can push to with their own git access (an empty repo made for this; the two
records branches `all-nighter/records/speed-a` and `speed-b` are made in it and deleted at the end, `--keep-branches` keeps them).
`--other` is where the other laptop's home goes: a folder on this machine (`local:`) or on another one over ssh (`ssh:`), which needs
a checkout of this repo with its `.venv` at the same path as here (or at `--other-checkout PATH`) and `git` access to the remote.
The team is made here (a throwaway owner key, two copies, one person with a software passkey); this laptop's copy and the other's
run `up` and the bridge; the other's `changes.jsonl` is watched for each change; the time is the other side's clock minus this
side's, with the clock difference measured over ssh first (zero for `local:`). Prints each time, then the median and the slowest;
exit 0 when every change arrived. Nothing is read from or written to the person's real homes; every process started is stopped
by its process id at the end."""

import argparse
import json
import os
import re
import shlex
import signal
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

THIS = Path(__file__).resolve().parent.parent.parent
PREFIX = "all-nighter/records/"
A_COPY, B_COPY = "speed-a", "speed-b"
A_HELPER, B_HELPER, PERSON = "speed-a-helper", "speed-b-helper", "jonathan"
ORIGIN = "http://localhost:8765"
HELPER_ALLOW = [
    "add Work (title)", "add File (path)", "add Heard (at)", "add Agent (name, tool)",
    "link Work SERVES Choice", "link Work CHANGED File", "link Heard OF Version",
    "link Agent HEARD Heard", "link Agent TOOK Work", "link Choice NEEDS Choice",
]
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15"]


def say(text):
    print(text, flush=True)


def token(i):
    return f"speed-change-{i}"


class Side:
    """One laptop: this one (`local`), or another over ssh. Runs shell text on it and keeps its processes by process id."""

    def __init__(self, spec, checkout):
        self.ssh = None
        if spec.startswith("local:"):
            self.folder = Path(spec[6:])
        elif spec.startswith("ssh:"):
            m = re.fullmatch(r"ssh:([^:]+):(/.*)", spec)
            if not m:
                raise SystemExit("--other ssh: needs ssh:user@host:/absolute/folder")
            self.ssh, self.folder = m.group(1), Path(m.group(2))
        else:
            raise SystemExit("--other is local:/abs/folder or ssh:user@host:/abs/folder")
        if not self.folder.is_absolute():
            raise SystemExit("--other's folder must be an absolute path")
        self.checkout = checkout
        self.home = self.folder / f"records-speed-{uuid.uuid4().hex[:8]}"

    def popen(self, script, **kw):
        cmd = SSH + [self.ssh, script] if self.ssh else ["sh", "-c", script]
        return subprocess.Popen(cmd, **kw)

    def run(self, script, timeout=120, input=None):
        p = self.popen(script, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out, err = p.communicate(input, timeout=timeout)
        if p.returncode:
            raise RuntimeError(f"{script[:200]}: exit {p.returncode}: {err.strip()[-500:]}")
        return out

    def start(self, name, command):
        """Run `command` (a list) in the background here; its process id goes in <home>/<name>.pid. Output goes to <home>/<name>.log."""
        q = shlex.join(command)
        h = shlex.quote(str(self.home))
        self.run(f"cd {shlex.quote(str(self.checkout))} && {{ nohup sh -c 'echo $$ > \"$1\"; shift; exec \"$@\"' sh {h}/{name}.pid {q} "
                 f"> {h}/{name}.log 2>&1 < /dev/null & }}; sleep 0.5; test -s {h}/{name}.pid", timeout=60)

    def stop_all(self):
        h = shlex.quote(str(self.home))
        with_ = f'for f in {h}/*.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null; done; sleep 1; true'
        try:
            self.run(with_, timeout=60)
        except Exception as e:   # the pid files tell the story; say so, do not hide it
            say(f"warning: could not stop the processes on {self.ssh or 'this machine'}: {e}")

    def clock_offset(self):
        """(other clock - this clock, uncertainty) in seconds: five round trips, the quickest one counts."""
        if not self.ssh:
            return 0.0, 0.0
        best = None
        for _ in range(5):
            t0 = time.time()
            remote = float(self.run("python3 -c 'import time; print(time.time())'", timeout=30))
            t1 = time.time()
            if best is None or t1 - t0 < best[0]:
                best = (t1 - t0, remote - (t0 + t1) / 2)
        return best[1], best[0] / 2


def seed_team(work, checkout):
    """The team, made here: an owner key, two copies (speed-a with a person who signs changes, speed-b), their slips. Returns
    (the passkey, the two copy folders, the owner's public key file)."""
    sys.path.insert(0, str(checkout / "src"))
    from gatekeeper import keys, passkeys
    from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key

    owner, owner_pub = keys.generate_keypair()
    pub = work / "owner.pub"
    keys.save_public_key(owner_pub, pub)
    team = checkout / "kinds" / "team.toml"
    dirs = {c: init_copy(work / c / "copy", c, pub, team) for c in (A_COPY, B_COPY)}
    passkey = passkeys.SoftwarePasskey()
    carrier, carrier_pub = keys.generate_keypair()
    helper_keys = {h: keys.generate_keypair() for h in (A_HELPER, B_HELPER)}

    def helper_slip(name, copy, public):
        lines = "".join(f'  "{a}",\n' for a in HELPER_ALLOW)
        return (f'helper = "{name}"\nversion = 1\nkey = "{keys.public_key_b64(public)}"\ncopy = "{copy}"\n'
                f"allow = [\n{lines}]\n").encode()

    person = (f'helper = "{PERSON}"\nversion = 1\nkey = "{keys.public_key_b64(carrier_pub)}"\ncopy = "{A_COPY}"\n'
              f'passkey = "{passkeys.b64u_encode(passkey.public_key_spki_der)}"\n'
              f'credential = "{passkeys.b64u_encode(passkey.credential_id)}"\n'
              f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()
    slips_for = [person, helper_slip(A_HELPER, A_COPY, helper_keys[A_HELPER][1]), helper_slip(B_HELPER, B_COPY, helper_keys[B_HELPER][1])]
    for copy_name, held in ((A_COPY, (A_HELPER,)), (B_COPY, (B_HELPER,))):
        copy = Copy.open(dirs[copy_name])
        for data in slips_for:
            install_slip(copy, data, keys.sign(owner, data))
        for h in held:
            store_helper_key(copy, h, helper_keys[h][0])
    store_helper_key(Copy.open(dirs[A_COPY]), PERSON, carrier)
    return passkey, dirs, pub


def statement(i):
    from gatekeeper.changes import build_statement
    version, idea = f"version-{A_COPY}-v{i}", f"idea-{A_COPY}-i{i}"
    adds = [(f"choice-{A_COPY}-one{i}", version, "First part"), (f"choice-{A_COPY}-two{i}", version, "Second part")]
    return build_statement(PERSON, A_COPY, version, idea, f"{token(i)} reaches the other laptop", "timing the sharing", "", (), (), adds,
                           f"Speed {i}")


def watch(copy_dir, count, timeout):
    """On the other laptop: print `i seconds-since-epoch` as each change's token shows in the copy's change log as a received record."""
    log = Path(copy_dir) / "changes.jsonl"
    seen = set()
    end = time.time() + timeout
    while time.time() < end and len(seen) < count + 1:
        try:
            lines = log.read_text().splitlines()
        except OSError:
            lines = []
        now = time.time()
        for line in lines:
            if '"received"' not in line or "speed-change-" not in line:
                continue
            try:
                kind = json.loads(line).get("kind")
            except ValueError:
                continue
            for i in range(count + 1):
                if kind == "received" and i not in seen and token(i) + " " in line:
                    seen.add(i)
                    print(f"{i} {now:.6f}", flush=True)
        time.sleep(0.05)
    return 0 if len(seen) >= count + 1 else 1


def python_of(checkout, local=False):
    """The kit's Python in a checkout (`.venv`); on this machine, this Python when the checkout has no `.venv`."""
    venv = checkout / ".venv" / "bin" / "python"
    return str(venv) if venv.exists() or not local else sys.executable


def start_laptop(side, copy_dir, copy, helper, remote, owner_pub):
    """`up` and the bridge for one laptop, started by process id in its home."""
    py = python_of(side.checkout, local=side.ssh is None)
    home = side.home
    side.start("up", ["env", f"PYTHONPATH={side.checkout / 'src'}", py, "-m", "gatekeeper", "up", str(copy_dir), "--shared", str(home / "shared"), "--helper", helper,
                      "--push-marker", str(home / "push-now")])
    side.start("bridge", [py, str(side.checkout / "tools" / "shared-bridge" / "bridge.py"), str(home / "shared"), f"git:{remote}",
                          "--mine", copy, "--git-store", str(home / "plan.git"), "--home-id", f"speed-{copy}-{home.name[-8:]}",
                          "--owner-pub", str(owner_pub), "--python", py, "--branch-prefix", PREFIX,
                          "--push-marker", str(home / "push-now"), "--log", str(home / "bridge-log")])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="measure.py", description="Time a signed change from this laptop to another through a git remote.")
    ap.add_argument("--remote", help="the git repository both machines push to")
    ap.add_argument("--other", help="local:/abs/folder or ssh:user@host:/abs/folder")
    ap.add_argument("--changes", type=int, default=20)
    ap.add_argument("--other-checkout", help="this repo's checkout on the other machine (default: the same path as here)")
    ap.add_argument("--keep-branches", action="store_true")
    ap.add_argument("--watch", metavar="COPY_DIR", help="internal: run on the other laptop")
    ap.add_argument("--count", type=int, default=20, help="internal, with --watch")
    ap.add_argument("--timeout", type=float, default=300, help="seconds to wait for each change")
    a = ap.parse_args(argv)
    if a.watch:
        return watch(a.watch, a.count, a.timeout)
    if not a.remote or not a.other or a.changes < 1:
        ap.error("--remote and --other are needed, and --changes at least 1")
    if a.remote.startswith("-") or re.search(r"[\s\x00-\x1f]", a.remote):
        ap.error("--remote is an address with no spaces and no leading dash")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # a stop still removes what was made
    other = Side(a.other, Path(a.other_checkout) if a.other_checkout else THIS)
    mine = Side(f"local:{tempfile.mkdtemp(prefix='records-speed-')}", THIS)
    work = Path(tempfile.mkdtemp(prefix="records-speed-team-"))
    started, ok, watcher = [], False, None
    try:
        say(f"Making a team of two laptops (this one, and the other at {other.ssh or 'this machine'}:{other.folder}) ...")
        passkey, dirs, owner_pub = seed_team(work, THIS)
        for side, copy in ((mine, A_COPY), (other, B_COPY)):
            side.run(f"mkdir -p {shlex.quote(str(side.home))}/shared")
        shutil.copytree(dirs[A_COPY], mine.home / "copy", symlinks=True)
        shutil.copy(owner_pub, mine.home / "owner.pub")
        if other.ssh:   # the copy folder (throwaway keys) and the owner's public key go over ssh
            tar = subprocess.run(["tar", "-C", str(dirs[B_COPY].parent), "-cf", "-", "copy"], capture_output=True, check=True).stdout
            q = shlex.quote(str(other.home))
            for cmd, data in ((f"tar -xf - -C {q}", tar), (f"cat > {q}/owner.pub", owner_pub.read_bytes())):
                p = other.popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                _, err = p.communicate(data, timeout=120)
                if p.returncode:
                    raise RuntimeError(f"copying the team over ssh failed: {err.decode()[-300:]}")
        else:
            shutil.copytree(dirs[B_COPY], other.home / "copy", symlinks=True)
            shutil.copy(owner_pub, other.home / "owner.pub")
        offset, plus_minus = other.clock_offset()
        say(f"Clock of the other laptop minus this one: {offset:+.3f} s (give or take {plus_minus:.3f} s)")
        started += [mine, other]   # stopped at the end whatever happens
        start_laptop(mine, mine.home / "copy", A_COPY, A_HELPER, a.remote, mine.home / "owner.pub")
        start_laptop(other, other.home / "copy", B_COPY, B_HELPER, a.remote, other.home / "owner.pub")
        sys.path.insert(0, str(THIS / "src"))
        from gatekeeper import client, passkeys
        end = time.time() + 120
        while True:   # this laptop's `up` answers on its socket
            try:
                if client.call(mine.home / "copy", {"op": "ping"}, timeout=3).get("ok"):
                    break
            except Exception:
                pass
            if time.time() > end:
                raise RuntimeError("this laptop's `up` did not start (see " + str(mine.home / "up.log") + ")")
            time.sleep(0.5)
        watcher = other.popen(f"cd {shlex.quote(str(other.checkout))} && exec {shlex.quote(python_of(other.checkout, local=other.ssh is None))} "
                              f"{shlex.quote(str(other.checkout / 'tools/records-speed/measure.py'))} --watch "
                              f"{shlex.quote(str(other.home / 'copy'))} --count {a.changes} --timeout {int(a.timeout)}",
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        arrivals = {}

        def arrived(i):
            while i not in arrivals:
                line = watcher.stdout.readline()
                if not line:
                    return False
                n, _, t = line.partition(" ")
                arrivals[int(n)] = float(t)
            return True

        times = []
        for i in range(0, a.changes + 1):   # change 0 is a warm-up (both bridges have made their branches); it is not counted
            time.sleep(1.5)
            text = statement(i)
            t_send = time.time()
            answer = client.call(mine.home / "copy", {"op": "change", "person": PERSON, "statement": text,
                                                       "assertion": passkey.assertion(text.encode("utf-8"), ORIGIN),
                                                       "credential": passkeys.b64u_encode(passkey.credential_id)}, timeout=60)
            if not (answer.get("ok") and answer["outcome"]["outcome"] == "accepted"):
                raise RuntimeError(f"this laptop refused change {i}: {answer}")
            if not arrived(i):
                raise RuntimeError(f"change {i} never reached the other laptop within {a.timeout:g} s")
            seconds = arrivals[i] - offset - t_send
            if i:
                times.append(seconds)
                say(f"change {i:>2}: {seconds:6.2f} s")
            else:
                say(f"warm-up : {seconds:6.2f} s (not counted)")
        say(f"median  : {statistics.median(times):.2f} s")
        say(f"slowest : {max(times):.2f} s   (fastest {min(times):.2f} s, {len(times)} changes, clock difference known to {plus_minus:.3f} s)")
        ok = True
        watcher.wait(timeout=30)
    finally:
        if watcher is not None and watcher.poll() is None:
            watcher.terminate()   # over ssh the remote one ends when its pipe closes
        for side in started:
            side.stop_all()
        if not a.keep_branches:
            work.mkdir(exist_ok=True)   # git push needs a repository to run in
            subprocess.run(["git", "init", "-q", str(work)], capture_output=True)
            for c in (A_COPY, B_COPY):
                subprocess.run(["git", "push", "-q", a.remote, f":refs/heads/{PREFIX}{c}"], capture_output=True, timeout=120, cwd=work)
        for side in (mine, other):
            with_ = f"rm -rf {shlex.quote(str(side.home))}"
            try:
                side.run(with_, timeout=60)
            except Exception as e:
                say(f"warning: could not remove {side.home}: {e}")
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(mine.folder, ignore_errors=True)   # this side's folder was made for the run
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
