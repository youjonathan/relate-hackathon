"""Two machines, no shared folder (docs/sync.md, "Git mode is the default"): the owner runs the real `start` with no
`--share` in a project whose `origin` is a local bare git repository (never GitHub), makes an invite for a teammate who
signs in with GitHub, the teammate's side finds that invite on the repo's records branches
(`gatekeeper.desktop invites LOGIN --project CLONE`), joins with the code, and a record made on each side arrives on the
other. The two homes share no folder: everything travels on `all-nighter/records/<copy>` branches of the remote.

    .venv/bin/python checks/share_default_two_machines.py 2>&1 | tee checks/output/share-default-two-machines.txt

Prints one PASS or FAIL line per step (exit 0 when every step passed). `tests/test_share_default_two_machines.py` runs the
same steps as a pytest test. The stand-ins are the tests': a GitHub on 127.0.0.1 (`RELATE_GITHUB_API`), a fake `gh`, a
software passkey, two temporary HOME folders, a free port (never 8770); every process it starts is stopped by its process id."""

import contextlib
import http.client
import json
import os
import pty
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

THIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(THIS / "src"))
sys.path.insert(0, str(THIS / "tests"))
from gatekeeper import client, githubkeys, invitecodes, join, passkeys, share, start  # noqa: E402
from test_githubkeys import StandIn, fake_gh, new_ssh_key  # noqa: E402
from test_start_git import ENV, PASSPHRASE, START, Run, World, git, processes_naming, wait_for  # noqa: E402

JOIN = THIS / "join"
OWNER, OWNER_COPY = "jonathan", "jonathan-laptop"
LOGIN, PERSON, UID, TEAMMATE_COPY = "emma-gh", "emma", 4343, "emma-laptop"
CODE_RE = re.compile(r"rj[12]\.[A-Za-z0-9_.:-]+")
PREFIX = invitecodes.DEFAULT_PREFIX


class ERun(Run):
    """A `start` or `join` run under a pseudo-terminal whose environment also holds the stand-in GitHub, the fake `gh` and the switch."""

    def __init__(self, script, argv, cwd, home_dir, env_extra):
        env = {**ENV, "HOME": str(home_dir), "RELATE_NO_BROWSER": "1", **env_extra}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(script), [str(script), *argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof = "", 0, False


class Machines(World):
    """The owner's project (origin: a local bare repo) with its own HOME, and a teammate's clone of it with a HOME of its own."""

    def __init__(self, github):
        super().__init__()
        self.joiner_home_dir = self.base / "joiner-fakehome"
        self.joiner_home_dir.mkdir()
        self.clone = self.base / "joiner-project"
        git("clone", "-q", self.url, str(self.clone))
        (self.clone / "CLAUDE.md").write_text("# Notes\n")
        self.oh, self.jh = start.Home(self.home), start.Home(self.base / "joiner-kit")
        fakebin = self.base / "fakebin"
        fakebin.mkdir()
        fake_gh(fakebin)
        self.env = {"RELATE_GITHUB_API": github.url, "PATH": f"{fakebin}:{os.environ['PATH']}",
                    "RELATE_SWITCHES_ON": "join_paths"}

    @property
    def args(self):   # no --share: the default decides
        return ["--person", OWNER, "--key", str(self.key), "--home", str(self.home), "--port", str(self.port), "--no-open"]

    def run(self, extra=(), args=None, cwd=None, script=START, home=None):
        r = ERun(script, (args if args is not None else self.args) + list(extra), cwd or self.project,
                 home or self.fake_home, self.env)
        self.runs.append(r)
        return r

    def admit(self, passkey):
        status, answer = self.post("/api/admission", {
            "name": OWNER, "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
            "credential": passkeys.b64u_encode(passkey.credential_id),
            "origin": f"http://localhost:{self.port}"})
        assert status == 200, answer

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        c.putrequest("GET", path, skip_host=True)
        c.putheader("Host", f"localhost:{self.port}")
        c.putheader("Origin", f"http://localhost:{self.port}")
        c.endheaders()
        r = c.getresponse()
        out = r.status, json.loads(r.read().decode())
        c.close()
        return out

    def heads(self):
        out = git("for-each-ref", "--format=%(refname:strip=2)", "refs/heads/", git_dir=self.remote).stdout
        return sorted(out.split())

    def branch_files(self, branch):
        return git("ls-tree", "-r", "--name-only", f"refs/heads/{branch}", git_dir=self.remote).stdout.split()

    def desktop(self, *argv):
        env = {"PATH": self.env["PATH"], "HOME": str(self.joiner_home_dir), "PYTHONPATH": str(THIS / "src"),
               "DO_NOT_TRACK": "1", "RELATE_SWITCHES_ON": "join_paths"}
        done = subprocess.run([sys.executable, "-m", "gatekeeper.desktop", *argv], capture_output=True, text=True,
                              timeout=120, env=env, cwd=str(self.joiner_home_dir))
        assert done.returncode == 0, (argv, done.stdout, done.stderr)
        return json.loads(done.stdout)


def add_agent(copy_dir, name):
    answer = client.call(copy_dir, {"op": "submit", "request": {
        "action": "add_item", "kind": "Agent", "fields": {"name": name, "tool": "claude-code"}}}, timeout=60)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer


def received_from(copy_dir, origin):
    found = []
    for line in (Path(copy_dir) / "changes.jsonl").read_text().splitlines():
        with contextlib.suppress(ValueError, KeyError):
            e = json.loads(line)
            if e["kind"] == "received" and e["record"]["copy"] == origin:
                found.append(e)
    return found


class Steps:
    """One PASS or FAIL line per step, printed as it ends; a failed step stops the run (the next ones depend on it)."""

    def __init__(self, out=print):
        self.out, self.lines = out, []

    @contextlib.contextmanager
    def __call__(self, name):
        try:
            yield
        except BaseException as e:
            self.lines.append(f"FAIL {name}: {type(e).__name__}: {str(e)[:1500]}")
            self.out(self.lines[-1])
            raise
        self.lines.append(f"PASS {name}")
        self.out(self.lines[-1])


def run(out=print) -> list[str]:
    """Every step; the lines printed. Raises at the first failed step (after printing its FAIL line)."""
    step = Steps(out)
    github = StandIn()
    w = Machines(github)
    try:
        private, app_key = new_ssh_key()
        github.add_user(LOGIN, UID, relate_keys=[(app_key, 1)])
        git("config", "user.name", "t", cwd=w.project)

        with step("the owner's `start` with no --share runs git mode on all-nighter/records/"):
            text = w.first_run(passkeys.SoftwarePasskey())
            saved = json.loads(w.oh.state.read_text())
            assert saved["share"] == "git" and saved["git_url"] == w.url and saved["branch_prefix"] == PREFIX, saved
            assert f"branches named {PREFIX}<copy>" in " ".join(text.split()) and "a folder on this laptop" not in text, text
            assert "Bridge" in text or start.bridge_pid(w.oh) is not None

        with step("the owner's records reach the remote on all-nighter/records/jonathan-laptop (and no relate/ branch)"):
            wait_for(lambda: PREFIX + OWNER_COPY in w.heads(), "the owner's branch on the remote", timeout=240, step=1.0)
            assert not [h for h in w.heads() if h.startswith("relate/")], w.heads()

        with step("`join invite --github` makes an rj2 code that carries the prefix"):
            inv = w.run(args=["invite", "--home", str(w.oh.root), "--key", str(w.key), "--name", TEAMMATE_COPY,
                              "--github", LOGIN, "--person", PERSON], script=JOIN)
            inv.expect("Waiting for")
            found = set(CODE_RE.findall(inv.seen))
            assert len(found) == 1, inv.seen
            code = found.pop()
            parsed = join.parse_code(code)
            assert code.startswith("rj2.") and parsed["transport"] == "git" and parsed["prefix"] == PREFIX, parsed
            assert parsed["repo"] == w.url and parsed["copy"] == TEAMMATE_COPY

        with step("the invite file reaches the owner's records branch through the bridge"):
            wait_for(lambda: any(f.startswith(f"invites/{LOGIN}.") for f in w.branch_files(PREFIX + OWNER_COPY)),
                     "the invite file on the owner's branch", timeout=240, step=1.0)

        with step("the teammate's side finds the invite from the clone's origin (GitHub sign-in alone), no shared folder"):
            shown = w.desktop("invites", LOGIN, "--project", str(w.clone))
            assert shown["on"] is True and shown["shared"] is None and "reason" not in shown, shown
            assert len(shown["invites"]) == 1 and shown["invites"][0]["code"] == code, shown
            assert shown["invites"][0]["github"] == LOGIN and shown["invites"][0]["person"] == PERSON, shown
            assert w.desktop("invites", "noor-gh", "--project", str(w.clone))["invites"] == []
            other = w.desktop("invites", LOGIN, "--repo", w.url)
            assert [i["code"] for i in other["invites"]] == [code], other
            nowhere = w.desktop("invites", LOGIN, "--repo", f"file://{w.base}/missing.git")
            assert nowhere["invites"] == [] and nowhere.get("reason"), nowhere

        with step("the teammate joins with the code, the owner admits, and the slips come back by the branches"):
            jn = w.run(args=[code, "--home", str(w.jh.root), "--person", PERSON, "--github", LOGIN], script=JOIN,
                       cwd=w.clone, home=w.joiner_home_dir)
            jn.expect("Tell the owner this machine's key id: ")
            jn.expect("Started the bridge to ")
            jn.expect("Waiting for the owner to admit")
            joined = json.loads((w.jh.root / "join.json").read_text())
            assert joined["share"] == "git" and joined["branch_prefix"] == PREFIX, joined
            inv.expect("Does it? (yes/no)", timeout=240)
            inv.send("yes")
            inv.expect("Same? (yes/no)")
            inv.send("yes")
            inv.expect("Owner key passphrase")
            inv.send(PASSPHRASE)
            code_, text = inv.finish(timeout=120)
            assert code_ == 0, text
            jn.expect("these sentences to", timeout=240)
            jn.expect("(yes/no)")
            jn.send("no")
            jn.expect("Ready.", timeout=240)
            code_, text = jn.finish(timeout=120)
            assert code_ == 0, text

        with step("the two homes share no folder, and the remote holds one records branch per laptop"):
            roots = [w.oh.root.resolve(), w.jh.root.resolve()]
            assert not any(a == b or a in b.parents or b in a.parents for a in roots for b in roots if a is not b), roots
            assert w.oh.shared.resolve() != w.jh.shared.resolve() and not w.jh.shared.is_symlink() and not w.oh.shared.is_symlink()
            assert w.heads() == sorted(["main", PREFIX + OWNER_COPY, PREFIX + TEAMMATE_COPY]), w.heads()

        with step("a record made on each side arrives on the other"):
            add_agent(w.oh.copy, "owner helper")
            add_agent(w.jh.copy, "teammate helper")
            wait_for(lambda: received_from(w.jh.copy, OWNER_COPY) and received_from(w.oh.copy, TEAMMATE_COPY),
                     "both records to cross the branches", timeout=240, step=1.0)
            assert "owner helper" in json.dumps(received_from(w.jh.copy, OWNER_COPY))
            assert "teammate helper" in json.dumps(received_from(w.oh.copy, TEAMMATE_COPY))

        with step("the connection (share.connection, GET /api/connection) names the repo and both laptops' swaps"):
            mine = share.connection(w.oh.root)
            assert mine["how"] == "git" and mine["where"] == w.url and "Through your repo" in mine["words"], mine
            assert [x["copy"] for x in mine["laptops"]] == [OWNER_COPY, TEAMMATE_COPY], mine
            assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", x["last_swap"] or "") for x in mine["laptops"]), mine
            theirs = share.connection(w.jh.root)
            assert theirs["how"] == "git" and [x["copy"] for x in theirs["laptops"]] == [TEAMMATE_COPY, OWNER_COPY], theirs
            status, answer = w.get("/api/connection")
            assert status == 200 and answer["how"] == "git" and answer["where"] == w.url, (status, answer)
            assert "ghp_" not in json.dumps(answer) and "token" not in json.dumps(answer).lower()

        with step("everything this check started is stopped by its process id"):
            for home, script in ((w.jh, JOIN), (w.oh, START)):
                args = ["--stop", "--home", str(home.root)]
                done = w.run(args=args, script=script, cwd=w.clone if home is w.jh else w.project,
                             home=w.joiner_home_dir if home is w.jh else w.fake_home)
                code_, text = done.finish(timeout=180)
                assert code_ == 0, text
            assert start.up_pid(w.oh.copy) is None and start.up_pid(w.jh.copy) is None
            assert start.bridge_pid(w.oh) is None and start.bridge_pid(w.jh) is None
    finally:
        w.cleanup()
        github.close()
        assert not processes_naming([w.base]), processes_naming([w.base])
    return step.lines


def main() -> int:
    try:
        lines = run()
    except BaseException:
        return 1
    return 0 if lines and all(x.startswith("PASS") for x in lines) else 1


if __name__ == "__main__":
    sys.exit(main())
