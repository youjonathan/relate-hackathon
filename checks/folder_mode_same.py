"""Folder mode is byte for byte main's (docs/sync.md, "Git mode"): the same folder-mode scenario is run with the code of this
checkout and with the code of MAIN_CHECKOUT (a checkout of the `origin/main` commit this branch merged), each in its own
temporary HOME, and every difference between the two is printed. Prints `same` (exit 0) or a unified diff (exit 1).

    .venv/bin/python checks/folder_mode_same.py MAIN_CHECKOUT 2>&1 | tee checks/output/folder-mode-same.txt

The scenario: the owner's first `start` (folder mode, the default), `join invite` for a machine and for a GitHub person
(`--github LOGIN --person NAME`), a teammate's `join CODE` up to its waiting line, and the Invite form's answers
(`invites.make` and `invites.state`, with the switch `join_paths` on and off). It records what the person sees in the
terminal and the small files each command writes. Only what must differ between two runs is changed before the two are
compared: temporary and checkout paths, process ids, ports, key ids and fingerprints, invite ids, codes, times. Nothing
here reaches the real home, ports 8770 or 8765, or the network: the project folders are local git repos with no remote,
the passkey is a software passkey, every command runs with a temporary HOME, and every process it starts is stopped by
its process id (and `start --stop` / `join --stop`)."""

import contextlib
import difflib
import hashlib
import http.client
import json
import os
import pty
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

THIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(THIS / "src"))
from gatekeeper import passkeys  # noqa: E402  (only the software passkey: the same in both checkouts)

PASSPHRASE = "folder mode same passphrase"
PERSON = "maya"
PERSON_NAME = "emma"
SAY_BACK = ("When the hooks tell you about a signed change, record in one line, with the say-back command "
            "they name, what the change means for your task.")
ENV = {**os.environ, "DO_NOT_TRACK": "1"}
STOP_AT_WAIT = "Waiting for"   # `join invite` and `join` print this line when they begin to wait for the other machine

DRIVER = r'''
import json, sys
from pathlib import Path
from gatekeeper import invites, switches
home, paths = sys.argv[1], sys.argv[2]
if paths == "off":
    switches.from_file = lambda: {"join_paths": False}
out = {}
def attempt(label, fn):
    try:
        out[label] = fn()
    except invites.InviteError as e:
        out[label] = {"refused": str(e)}
attempt("make machine", lambda: invites.make(home, "emma-claude"))
attempt("make person", lambda: invites.make(home, "emma", github="emma-gh"))
out["state"] = invites.state(home)
print(json.dumps(out, indent=2, sort_keys=True))
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert port not in (8770, 8765)
    return port


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                   capture_output=True)


class Run:
    """One run of a script (`start` or `join`) under a pseudo-terminal, with the answers a person would type."""

    def __init__(self, script, argv, cwd, home_dir):
        env = {**ENV, "HOME": str(home_dir), "RELATE_NO_BROWSER": "1"}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(script), [str(script), *argv], env)
            finally:
                os._exit(127)
        self.seen, self.eof = "", False

    def _read(self, timeout):
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            return
        try:
            chunk = os.read(self.fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            self.eof = True
            return
        self.seen += chunk.decode("utf-8", "replace").replace("\r", "")

    def drive(self, answers, until=None, timeout=300, on_text=None):
        """Read until the command ends (or `until` shows); answer each prompt in `answers` (text -> reply) the first time it shows."""
        done_prompts, end = set(), time.monotonic() + timeout
        while not self.eof and time.monotonic() < end:
            self._read(0.2)
            for text, reply in answers.items():
                at = self.seen.find(text)
                if at >= 0 and text not in done_prompts:
                    done_prompts.add(text)
                    if on_text:
                        on_text(text)
                    os.write(self.fd, (reply + "\n").encode())
            if until and until in self.seen:
                break
        else:
            if not self.eof:
                raise SystemExit(f"timed out; saw:\n{self.seen}")
        return self.seen

    def finish(self):
        end = time.monotonic() + 30
        while time.monotonic() < end:
            with contextlib.suppress(ChildProcessError):
                done, status = os.waitpid(self.pid, os.WNOHANG)
                if done:
                    break
            time.sleep(0.1)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        self.pid = None

    def abandon(self):
        """Stop the run by its process id and reap it (the terminal's master side is closed first)."""
        if self.pid is None:
            return
        with contextlib.suppress(OSError):
            os.close(self.fd)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError, OSError):
                os.kill(self.pid, sig)
            end = time.monotonic() + 10
            while time.monotonic() < end:
                try:
                    done, _status = os.waitpid(self.pid, os.WNOHANG)
                except ChildProcessError:
                    done = self.pid
                if done:
                    self.pid = None
                    return
                time.sleep(0.1)
        self.pid = None


def post(port, path, body):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    data = json.dumps(body).encode()
    c.putrequest("POST", path, skip_host=True)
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


def read_state(path):
    """The small JSON file, as text with its keys sorted (the commands write them so), or a note that it is missing."""
    try:
        return json.dumps(json.loads(path.read_text()), indent=2, sort_keys=True)
    except FileNotFoundError:
        return "(not there)"


class Scenario:
    """The scenario with the code of one checkout `root`; `record` is what it saw, as named blocks of text."""

    def __init__(self, root: Path):
        self.root = root
        self.base = Path(tempfile.mkdtemp(prefix="folder-same-", dir="/tmp")).resolve()
        self.fake_home = self.base / "fakehome"
        self.fake_home.mkdir()
        self.key = self.base / "owner" / "owner.key"
        self.home = self.base / "kit"
        self.joiner_home = self.base / "joiner-home"
        self.port = free_port()
        self.runs = []
        self.record = []
        self.passkey = passkeys.SoftwarePasskey()
        self.projects = {}
        for label in ("owner", "joiner"):
            p = self.base / f"{label}-project"
            p.mkdir()
            git("init", "-q", "-b", "main", cwd=p)
            (p / "README.txt").write_text("a project\n")
            (p / "CLAUDE.md").write_text("# Notes\n\n" + SAY_BACK + "\n")
            git("add", "README.txt", "CLAUDE.md", cwd=p)
            git("commit", "-q", "-m", "first", cwd=p)
            self.projects[label] = p

    def run(self, script, argv, cwd):
        r = Run(self.root / script, argv, cwd, self.fake_home)
        self.runs.append(r)
        return r

    def note(self, title, text):
        self.record.append((title, text))

    def start(self):
        argv = ["--person", PERSON, "--key", str(self.key), "--home", str(self.home), "--port", str(self.port), "--no-open"]
        r = self.run("start", argv, self.projects["owner"])
        answers = {"New passphrase for the owner key:": PASSPHRASE, "Same passphrase again:": PASSPHRASE,
                   "Does the page show the same fingerprint? (yes/no)": "yes", "Owner key passphrase": PASSPHRASE}

        def admit(_text):
            status, answer = post(self.port, "/api/admission", {
                "name": PERSON, "passkey": passkeys.b64u_encode(self.passkey.public_key_spki_der),
                "credential": passkeys.b64u_encode(self.passkey.credential_id), "origin": f"http://localhost:{self.port}"})
            assert status == 200, answer
        # the page is up once "Waiting for it." shows; the admission is made on it, and the run goes on
        out = r.drive({**answers, "Waiting for it.": ""}, timeout=400, on_text=lambda t: admit(t) if t == "Waiting for it." else None)
        r.finish()
        self.note("start (first run, folder mode)", out)
        self.note("start.json", read_state(self.home / "start.json"))

    def invite(self, title, *extra):
        argv = ["invite", "--home", str(self.home), "--key", str(self.key), *extra]
        r = self.run("join", argv, self.projects["owner"])
        out = r.drive({"Owner key passphrase": PASSPHRASE}, until=STOP_AT_WAIT, timeout=120)
        r.abandon()
        self.note(title, out)
        return out

    def join(self, code):
        argv = [code, "--home", str(self.joiner_home), "--person", PERSON]
        r = self.run("join", argv, self.projects["joiner"])
        out = r.drive({"New passphrase": PASSPHRASE}, until=STOP_AT_WAIT, timeout=300)
        r.abandon()
        self.note("join CODE (a teammate's, up to its waiting line)", out)
        self.note("joiner join.json", read_state(self.joiner_home / "join.json"))

    def form(self):
        for paths in ("on", "off"):
            env = {**ENV, "HOME": str(self.fake_home), "PYTHONPATH": str(self.root / "src")}
            done = subprocess.run([str(self.root / ".venv" / "bin" / "python"), "-c", DRIVER, str(self.home), paths],
                                  capture_output=True, text=True, env=env, timeout=300, cwd=self.base)
            self.note(f"the Invite form (switch join_paths {paths})", done.stdout + done.stderr)
        self.note("owner join.json", read_state(self.home / "join.json"))
        invites_dir = self.home / "shared" / "invites"
        names = sorted(p.name for p in invites_dir.iterdir()) if invites_dir.is_dir() else []
        self.note("shared/invites/ (file names)", "\n".join(names) or "(none)")

    def stop(self):
        """Stop what the scenario left running: the joiner's `up`, then the owner's `up` and page server (by the commands' own
        `--stop`), then any run still open, by its process id."""
        for script, argv, cwd in (("join", ["--stop", "--home", str(self.joiner_home)], self.projects["joiner"]),
                                  ("start", ["--stop", "--home", str(self.home)], self.projects["owner"])):
            r = self.run(script, argv, cwd)
            with contextlib.suppress(BaseException):
                r.drive({}, timeout=90)
            r.finish() if r.eof else r.abandon()
        for r in self.runs:
            r.abandon()
        left = self.processes()
        for pid, _cmd in left:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
        time.sleep(1)
        for pid, _cmd in self.processes():
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        assert not self.processes(), f"processes of {self.base} were left running"

    def processes(self):
        out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=30).stdout
        found = []
        for line in out.splitlines():
            pid, _, cmd = line.strip().partition(" ")
            if pid.isdigit() and int(pid) != os.getpid() and str(self.base) in cmd:
                found.append((int(pid), cmd.strip()))
        return found

    def go(self):
        try:
            self.start()
            machine = self.invite("join invite --name emma-m2 (a machine)", "--name", "emma-m2")
            person = self.invite("join invite --name emma-laptop --github emma-gh --person emma", "--name", "emma-laptop",
                                 "--github", "emma-gh", "--person", PERSON_NAME)
            code = re.search(r"rj1\.[A-Za-z0-9_.-]+", machine)
            assert code, f"no join code in:\n{machine}"
            self.join(code.group(0))
            self.form()
            return self.record
        finally:
            self.stop()

    def cleanup(self):
        shutil.rmtree(self.base, ignore_errors=True)


def normalise(text: str, scenario: Scenario) -> str:
    """Change only what must differ between two runs, to a fixed word."""
    roots = {scenario.base: "<BASE>", scenario.root: "<KIT>"}
    for path, word in sorted(roots.items(), key=lambda kv: -len(str(kv[0]))):
        text = text.replace(str(path), word)
        text = text.replace(str(path).replace("/private", "", 1), word) if str(path).startswith("/private") else text
    text = text.replace(str(Path.home()), "<HOME>")
    text = re.sub(r"rj1\.[A-Za-z0-9_.-]+", "<CODE>", text)
    text = re.sub(r"(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])", "<HEX64>", text)
    text = re.sub(r"(?<![0-9a-fA-F-])[0-9a-f]{16}(?![0-9a-fA-F])", "<HEX16>", text)
    text = re.sub(r"\b[0-9a-f]{4}(?: [0-9a-f]{4}){3}\b", "<KEYID>", text)                       # a key id or fingerprint, grouped
    text = re.sub(r"(?:\b[0-9A-F]{2}:){15}[0-9A-F]{2}\b", "<FINGERPRINT>", text)
    text = re.sub(r"\b20\d\d-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?Z?\b", "<TIME>", text)
    text = re.sub(r"(process id|pid\"?:?) ?\"?\d+", r"\1 <PID>", text)
    text = re.sub(r"localhost:\d{4,5}", "localhost:<PORT>", text)
    text = re.sub(r"127\.0\.0\.1:\d{4,5}", "127.0.0.1:<PORT>", text)
    text = re.sub(r"(\"port\": )\d+", r"\1<PORT>", text)
    text = re.sub(r"--port \d+", "--port <PORT>", text)
    text = re.sub(r"\b(passkey|credential|public_key|person_key|key_b64|owner_b64)\b(\W+)[A-Za-z0-9_-]{20,}", r"\1\2<B64>", text)
    text = re.sub(r"\b[A-Za-z0-9_-]{43}\b", "<B64>", text)                                      # a base64url key of 32 bytes
    text = re.sub(r"[ \t]+\n", "\n", text)
    return text


def render(record, scenario) -> str:
    return "".join(f"===== {title}\n{normalise(text, scenario).rstrip()}\n\n" for title, text in record)


def main(argv) -> int:
    if len(argv) != 2:
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    other = Path(argv[1]).resolve()
    sides = []
    for label, root in (("MAIN_CHECKOUT", other), ("this checkout", THIS)):
        if not (root / "start").is_file() or not (root / ".venv" / "bin" / "python").exists():
            print(f"{root} is not a checkout with a .venv", file=sys.stderr)
            return 2
        scenario = Scenario(root)
        try:
            sides.append((label, render(scenario.go(), scenario)))
        finally:
            scenario.cleanup()
    (_, main_text), (_, mine) = sides
    if main_text == mine:
        print("same")
        print(f"({len(main_text.splitlines())} lines of what a person sees and the small files, equal after the changes the script's docstring names)")
        return 0
    sys.stdout.writelines(difflib.unified_diff(main_text.splitlines(True), mine.splitlines(True), "MAIN_CHECKOUT", "this checkout"))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
