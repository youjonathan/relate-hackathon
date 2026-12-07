"""The two machines of a real-session run (tools/real-session/PROTOCOL.md): the Mac, and one other machine that is
either a second folder on this Mac (`local:/abs/folder`) or a machine reached over ssh (`ssh:user@host:/abs/base`).

Every command, file read and process start in `run.py` goes through a `Machine`, so the runner does not care which
kind the other machine is. Standard library only. Nothing here stops a program by name or pattern: a process is
stopped only by its process id, and only after `ps` shows it is the program that was started.
"""

import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SWITCHES_ENV = "RELATE_SWITCHES_ON"
SSH_BASE = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]


def ssh_base(options=()) -> list:
    """The ssh command with its fixed options and the run's own `Key=Value` options (a port, an identity file, a known_hosts
    file: what a Modal tunnel needs, `tools/real-session/modal_machine.py`). Every ssh call, every rsync `-e` and the
    bridge (`--ssh-option`) take their options from here, so they are the same."""
    return [*SSH_BASE, *(a for o in options for a in ("-o", o))]


def mac_zone(localtime="/etc/localtime", environ=None):
    """The Mac's time zone name (`America/Los_Angeles`): a plain zone name in `TZ` (the Mac's own programs, hooks included,
    follow `TZ` before `/etc/localtime`), else the folder-and-name tail of what `/etc/localtime` points at, else None. The
    sentence a helper hears carries a clock time in the hook machine's own zone, so the other machine's programs are given
    this name (`TZ=...`) and both machines read the same clock."""
    name = (os.environ if environ is None else environ).get("TZ", "").lstrip(":")
    if valid_zone(name):
        return name
    try:
        target = os.path.realpath(localtime)
    except OSError:
        return None
    if "/zoneinfo/" in target:
        name = target.split("/zoneinfo/", 1)[1]
        if valid_zone(name):
            return name
    return None


def valid_zone(name) -> bool:
    """A zone name goes into a shell line and a file path: letters, digits and `_+-/` only, no `..`, no leading `/`."""
    return bool(name) and re.fullmatch(r"[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*", name) is not None


def merged_env(extra) -> dict:
    """This process's environment with `extra` laid over it; a name whose value is None is removed."""
    full = {**os.environ, **(extra or {})}
    return {k: v for k, v in full.items() if v is not None}


class MachineError(Exception):
    """A plain reason a command on a machine could not be done."""


def parse_other(spec: str):
    """`local:/abs/folder` -> ("local", None, Path); `ssh:user@host:/abs/base` -> ("ssh", "user@host", PurePosixPath)."""
    if spec.startswith("local:"):
        path = spec[len("local:"):]
        if not path.startswith("/"):
            raise MachineError("--other local: needs an absolute folder, as local:/abs/folder")
        return "local", None, Path(path)
    if spec.startswith("ssh:"):
        rest = spec[len("ssh:"):]
        target, sep, base = rest.partition(":/")
        if not sep or " " in target or "@" not in target or target.startswith("@") or target.endswith("@") or not base \
                or any(c.isspace() for c in base):   # rsync and the bridge take no spaces in a remote path
            raise MachineError("--other ssh: needs ssh:user@host:/abs/base")
        return "ssh", target, Path("/" + base)
    raise MachineError("--other must be local:/abs/folder or ssh:user@host:/abs/base")


class Machine:
    """What a run needs of one machine. `base` is the folder everything of the run lives in on that machine."""

    kind = "?"

    def __init__(self, name: str, base: Path, repo: Path):
        self.name, self.base, self.repo = name, Path(base), Path(repo)
        self.handles = {}
        self.switches = ()   # the feature switches this run turns on here (`--switches`); every process gets them, or none

    # -- where things are on this machine
    home = property(lambda s: s.base / "home")
    copy = property(lambda s: s.base / "home" / "copy")
    shared = property(lambda s: s.base / "home" / "shared")
    project = property(lambda s: s.base / "project")
    side = property(lambda s: s.base / "side")
    python = property(lambda s: s.repo / ".venv" / "bin" / "python")
    src = property(lambda s: s.repo / "src")
    tools = property(lambda s: s.repo / "tools" / "real-session")

    def worktree(self, helper: str) -> Path:
        return self.base / f"project-{helper}"

    def switch_env(self) -> dict:
        """`RELATE_SWITCHES_ON` with the run's switch names, or None (the name is removed) when the run turns none on, so a value
        inherited from the shell never turns anything on."""
        return {SWITCHES_ENV: ",".join(self.switches) or None}

    def py_env(self) -> dict:
        return {"PYTHONPATH": str(self.src), "DO_NOT_TRACK": "1", "RELATE_NO_BROWSER": "1", **self.switch_env()}

    def py(self, *argv, **kw):
        """Run `<repo python> ARGV...` here with the repo's `src` on the path."""
        return self.run([str(self.python), *argv], env={**self.py_env(), **kw.pop("env", {})}, **kw)


class LocalMachine(Machine):
    kind = "local"

    def run(self, argv, cwd=None, env=None, timeout=300, check=True, input=None):
        full = merged_env(env)
        try:
            out = subprocess.run([str(a) for a in argv], cwd=str(cwd) if cwd else None, env=full, input=input,
                                 stdin=subprocess.DEVNULL if input is None else None,
                                 capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise MachineError(f"{self.name}: `{shlex.join(map(str, argv))[:200]}` took more than {timeout} s") from None
        except OSError as e:
            raise MachineError(f"{self.name}: `{shlex.join(map(str, argv))[:200]}` could not be started ({e.strerror or e})") from None
        if check and out.returncode != 0:
            raise MachineError(f"{self.name}: `{shlex.join(map(str, argv))[:200]}` failed ({out.returncode}): "
                               f"{(out.stderr or out.stdout).strip()[-600:]}")
        return out

    def spawn(self, argv, cwd, env, log: Path) -> int:
        """Start a program that goes on after this call; its output goes to `log`. Returns its process id."""
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        with open(log, "ab") as f:
            proc = subprocess.Popen([str(a) for a in argv], cwd=str(cwd), env=merged_env(env),
                                    stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        self.handles[proc.pid] = proc
        return proc.pid

    def alive(self, pid: int) -> bool:
        proc = self.handles.get(pid)
        if proc is not None:
            return proc.poll() is None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def command_of(self, pid: int) -> str:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
        return out.stdout.strip()

    def kill(self, pid: int, must_contain: str) -> bool:
        """SIGTERM to this process id, only when `ps` shows its command holds `must_contain`."""
        if not self.alive(pid) or must_contain not in self.command_of(pid):
            return False
        try:
            os.kill(pid, 15)
        except ProcessLookupError:
            return False
        return True

    def ps(self) -> str:
        return subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=60).stdout

    def read_text(self, path):
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    def write_text(self, path, text: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")

    def mkdirs(self, *paths):
        for p in paths:
            Path(p).mkdir(parents=True, exist_ok=True)

    def exists(self, path) -> bool:
        return Path(path).exists()

    def fetch(self, remote, dest: Path, exclude=()):
        """Copy a file or a folder of this machine to `dest` on the Mac (a folder's files go into `dest`)."""
        remote, dest = Path(remote), Path(dest)
        skip = [f"--exclude={e}" for e in exclude]
        if remote.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            subprocess.run(["rsync", "-a", *skip, f"{remote}/", f"{dest}/"], check=True, capture_output=True, stdin=subprocess.DEVNULL)
        elif remote.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["rsync", "-a", str(remote), str(dest)], check=True, capture_output=True, stdin=subprocess.DEVNULL)

    def describe(self) -> str:
        u = os.uname()
        return f"{self.name}: {u.sysname} {u.release} {u.machine}, python {sys.version.split()[0]}"


class SshMachine(Machine):
    """The other machine over ssh. macOS refuses ssh to itself, so `tests/test_real_session_run.py` runs it through a
    stand-in `ssh` that runs the command here; it has also been run over real ssh to a Modal sandbox
    (`modal_machine.py`, `tools/real-session/README.md`)."""

    kind = "ssh"

    def __init__(self, name, target, root, run_name="run", local_repo=REPO, ssh_options=(), tz=None):
        """`root` holds `repo/` (copied once and reused by every run) and `runs/<run_name>/` (this run's own folder,
        which must not exist yet). `tz` is the zone name (`mac_zone()`) every command and program started here runs in
        (`TZ=...`), so the hooks there write the same clock as the Mac's."""
        super().__init__(name, Path(root) / "runs" / run_name, Path(root) / "repo")
        self.root, self.target, self.local_repo = Path(root), target, Path(local_repo)
        self.ssh_options = list(ssh_options)
        self.tz = tz
        self.ssh_argv = ssh_base(self.ssh_options)

    def ssh(self, command: str, timeout=300, check=True, input=None):
        try:
            # no input: stdin is /dev/null, so this never reads the terminal that a person types into during `join invite`
            out = subprocess.run([*self.ssh_argv, self.target, command], capture_output=True, text=True,
                                 timeout=timeout, input=input, stdin=subprocess.DEVNULL if input is None else None)
        except subprocess.TimeoutExpired:
            raise MachineError(f"{self.name}: ssh `{command[:200]}` took more than {timeout} s") from None
        if check and out.returncode != 0:
            raise MachineError(f"{self.name}: ssh `{command[:200]}` failed ({out.returncode}): "
                               f"{(out.stderr or out.stdout).strip()[-600:]}")
        return out

    @staticmethod
    def command(argv, cwd=None, env=None, replace=False) -> str:
        """One shell line. With `replace` the program takes the shell's own process id (`exec`), so the id that
        `spawn` reports is the program's."""
        for k, v in (env or {}).items():
            if v is not None and any(w in k.upper() for w in ("TOKEN", "API_KEY", "SECRET", "PASSWORD")):
                raise MachineError(f"{k} may not go into a command line over ssh (it would show in `ps` there)")
        parts = []
        if cwd:
            parts.append(f"cd {shlex.quote(str(cwd))} &&")
        if replace:
            parts.append("exec")
        if env:   # a value of None removes the name there (`env -u`)
            # every `-u NAME` first: env reads options only before the first NAME=value, so after one `-u` is taken for the program
            removed = [f"-u {k}" for k, v in env.items() if v is None]
            given = [f"{k}={shlex.quote(str(v))}" for k, v in env.items() if v is not None]
            parts.append("env " + " ".join([*removed, *given]))
        parts.append(shlex.join(str(a) for a in argv))
        return " ".join(parts)

    def zoned(self, env):
        """`env` with `TZ` in it when this machine has a zone to keep (a TZ the caller gave stays)."""
        return {"TZ": self.tz, **(env or {})} if self.tz else env

    def run(self, argv, cwd=None, env=None, timeout=300, check=True, input=None):
        return self.ssh(self.command(argv, cwd, self.zoned(env)), timeout=timeout, check=check, input=input)

    def spawn(self, argv, cwd, env, log) -> int:
        inner = self.command(argv, cwd, self.zoned(env), replace=True)
        # `;` and not `&&` before the program: `&` then backgrounds the program alone, so `$!` is its process id and
        # no pipe of this ssh call is held open by a waiting shell
        script = (f"mkdir -p {shlex.quote(str(Path(log).parent))}; "
                  f"nohup sh -c {shlex.quote(inner)} </dev/null >>{shlex.quote(str(log))} 2>&1 & echo $!")
        out = self.ssh(script, timeout=60)
        try:
            return int(out.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise MachineError(f"{self.name}: could not read the process id of a started program: {out.stdout!r}") from None

    def alive(self, pid: int) -> bool:
        return self.ssh(f"kill -0 {int(pid)}", check=False, timeout=60).returncode == 0

    def command_of(self, pid: int) -> str:
        return self.ssh(f"ps -p {int(pid)} -o command=", check=False, timeout=60).stdout.strip()

    def kill(self, pid: int, must_contain: str) -> bool:
        if not self.alive(pid) or must_contain not in self.command_of(pid):
            return False
        return self.ssh(f"kill {int(pid)}", check=False, timeout=60).returncode == 0

    def ps(self) -> str:
        return self.ssh("ps -axo pid=,command=", timeout=60, check=False).stdout

    def read_text(self, path):
        out = self.ssh(f"cat {shlex.quote(str(path))}", check=False, timeout=120)
        return out.stdout if out.returncode == 0 else None

    def write_text(self, path, text: str):
        self.ssh(f"mkdir -p {shlex.quote(str(Path(path).parent))} && cat > {shlex.quote(str(path))}", input=text)

    def mkdirs(self, *paths):
        self.ssh("mkdir -p " + " ".join(shlex.quote(str(p)) for p in paths))

    def exists(self, path) -> bool:
        return self.ssh(f"test -e {shlex.quote(str(path))}", check=False, timeout=60).returncode == 0

    def fetch(self, remote, dest: Path, exclude=()):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        is_dir = self.ssh(f"test -d {shlex.quote(str(remote))}", check=False, timeout=60).returncode == 0
        if not is_dir and not self.exists(remote):
            return
        if is_dir:
            dest.mkdir(parents=True, exist_ok=True)
        src = f"{self.target}:{remote}" + ("/" if is_dir else "")
        out = subprocess.run(["rsync", "-a", *[f"--exclude={e}" for e in exclude], "-e", shlex.join(self.ssh_argv), src, f"{dest}/" if is_dir else str(dest)],
                             capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        if out.returncode != 0:
            raise MachineError(f"{self.name}: rsync of {remote} failed: {(out.stderr or out.stdout).strip()[-400:]}")

    def prepare_repo(self, commit: str):
        """The repo's tracked files at `commit` into BASE/repo with `git archive HEAD | ssh ... tar -x`, then
        `./setup` there once (skipped when BASE/repo/.commit already holds this commit). The private repo is never
        cloned there."""
        mark = self.read_text(self.repo / ".commit")
        if mark is not None and mark.strip() == commit:
            return False
        # a fresh folder, so nothing the older commit had and this one has not stays; `.venv` and `.tools` (what
        # ./setup made) are moved across, so ./setup has little to do
        fresh = self.root / "repo.new"
        self.ssh(f"rm -rf {shlex.quote(str(fresh))}; mkdir -p {shlex.quote(str(fresh))}")
        archive = subprocess.Popen(["git", "archive", commit], cwd=str(self.local_repo), stdout=subprocess.PIPE)
        untar = subprocess.run([*self.ssh_argv, self.target, f"tar -x -C {shlex.quote(str(fresh))}"],
                               stdin=archive.stdout, capture_output=True, timeout=900)
        archive.stdout.close()
        archive.wait()
        if archive.returncode != 0 or untar.returncode != 0:
            raise MachineError(f"{self.name}: copying the repo failed: {untar.stderr.decode(errors='replace')[-400:]}")
        old, new = shlex.quote(str(self.repo)), shlex.quote(str(fresh))
        self.ssh(f"for d in .venv .tools; do if [ -e {old}/$d ]; then mv {old}/$d {new}/$d; fi; done; "
                 f"rm -rf {old} && mv {new} {old}")
        self.run(["./setup"], cwd=self.repo, timeout=1800)
        self.write_text(self.repo / ".commit", commit + "\n")
        return True

    def describe(self) -> str:
        out = self.ssh("uname -srm", check=False, timeout=60)
        return f"{self.name}: {out.stdout.strip() or 'unknown (uname failed)'} over ssh"


def wait_until(check, seconds: float, step: float = 0.5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(step)
    return None
