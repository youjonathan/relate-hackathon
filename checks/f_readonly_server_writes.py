"""Check (i): does Relate's live read-only server write the store?

The page server reads the graph only through `relate serve --mcp stdio --read-only=live`, started the way
`pagedata.py` starts it. On Linux that server holds `graph/wal/.cypherlite.lock` and `graph/wal/00000001.log` open
with write access. Opening a file for writing is not writing to it, so this check measures:

  1. a store made by the gatekeeper and left with no writer running: sha256 and size of every file under
     `graph/`, and the folder listing, before the read-only server starts;
  2. the read-only server started as `pagedata.py` starts it, a few hundred reads through every `PageData`
     function, what it holds open and with which flags, and the bytes it wrote to storage
     (`/proc/PID/io` `write_bytes`, and `wchar` for comparison; Linux only);
  3. closed the normal way (`PageData.close()`), and in a second run the hard way (SIGKILL of the server);
     the same sums, sizes and listing after each;
  4. once with the gatekeeper (`up`) writing at the same time, which is the page's real situation: what the
     read-only server's own `write_bytes` is then.

On the Mac `lsof -p PID` gives the access modes and there is no `/proc`. A control on the Linux counters
(this process writes 1 MB and syncs it) shows `/proc/PID/io` counts real writes in the machine it runs on.

Run: `.venv/bin/python checks/f_readonly_server_writes.py 2>&1 | tee checks/output/f_readonly_server_writes-mac.txt`
(on Linux, in Modal: `modal run checks/modal_readonly_check.py`).
"""
import hashlib
import json
import os
import platform
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
sys.path.insert(0, str(SRC))
os.environ["DO_NOT_TRACK"] = "1"

from gatekeeper import client, pagedata  # noqa: E402
from gatekeeper.pagedata import PageData, PageDataError  # noqa: E402

LINUX = platform.system() == "Linux"
ROUNDS = 60   # each round asks every PageData function once; a function asks Relate several times
SCENE = HERE.parent / "demo" / "scenes" / "cloud-one-copy.jsonl"
ENV = dict(os.environ, PYTHONPATH=str(SRC), DO_NOT_TRACK="1")
FLAGS = {"O_APPEND": 0o2000, "O_CREAT": 0o100, "O_TRUNC": 0o1000, "O_SYNC": 0o4010000, "O_DSYNC": 0o10000}


def say(text=""):
    print(text, flush=True)


def snapshot(graph: Path) -> dict:
    """{relative path: (size, sha256)} for every file under graph/, plus every folder, as one dict."""
    out = {}
    for dirpath, dirs, names in os.walk(graph):
        for d in dirs:
            out[os.path.relpath(os.path.join(dirpath, d), graph) + "/"] = ("folder", "")
        for n in names:
            p = os.path.join(dirpath, n)
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            out[os.path.relpath(p, graph)] = (os.path.getsize(p), h.hexdigest())
    return dict(sorted(out.items()))


def mtimes(graph: Path) -> dict:
    return {os.path.relpath(os.path.join(d, n), graph): os.stat(os.path.join(d, n)).st_mtime_ns
            for d, _, ns in os.walk(graph) for n in ns}


def show(snap: dict, label: str):
    say(f"  {label}: {sum(1 for v in snap.values() if v[0] != 'folder')} files, "
        f"{sum(1 for v in snap.values() if v[0] == 'folder')} folders")
    for name, (size, digest) in snap.items():
        say(f"    {name:<28} {str(size):>9}  {digest[:16]}")


def compare(before: dict, after: dict, mt_before: dict, mt_after: dict) -> bool:
    same = before == after
    say(f"  RESULT: sha256, size and listing {'IDENTICAL' if same else 'DIFFER'} before and after")
    if not same:
        for name in sorted(set(before) | set(after)):
            if before.get(name) != after.get(name):
                say(f"    differs: {name}: {before.get(name)} -> {after.get(name)}")
    changed = [n for n in mt_before if mt_after.get(n) != mt_before[n]]
    say(f"  modification times changed on {len(changed)} of {len(mt_before)} files" + (f": {changed}" if changed else ""))
    return same


def children_of(pid: int) -> list[int]:
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    return [int(p) for p in out]


def relate_pid() -> int:
    for pid in children_of(os.getpid()):
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
        if "serve" in cmd and "--read-only=live" in cmd:
            return pid
    raise SystemExit("the read-only server was not found among this process's children")


def decode(flags_octal: str) -> str:
    n = int(flags_octal, 8)
    mode = {0: "O_RDONLY", 1: "O_WRONLY", 2: "O_RDWR"}[n & 3]
    return "+".join([mode] + [k for k, v in FLAGS.items() if n & v == v and k != "O_SYNC"])


def lsof_modes(pid: int, under: str) -> list[tuple[str, str]]:
    """(lsof's access letter word, path) for every file under `under` the process holds open, from `lsof -p PID`."""
    out = subprocess.run(["lsof", "-nP", "-F", "an", "-p", str(pid)], capture_output=True, text=True).stdout
    found, mode = [], None
    for line in out.splitlines():
        if line.startswith("a"):
            mode = line[1:]
        elif line.startswith("n") and line[1:].startswith(under):
            found.append(({"r": "read only", "w": "write only", "u": "read and write"}.get(mode, mode), line[1:]))
    return found


def open_files(pid: int, graph: Path) -> list[tuple[str, str]]:
    """(access, path) of every file the process holds open under graph/. On Linux three readings side by side:
    the kernel's open flags (`/proc/PID/fdinfo/FD`), the permission bits of the `/proc/PID/fd/FD` link, and lsof's letter."""
    found = []
    if LINUX:
        lsof = dict((p, m) for m, p in lsof_modes(pid, str(graph)))
        for fd in sorted(os.listdir(f"/proc/{pid}/fd"), key=int):
            try:
                target = os.readlink(f"/proc/{pid}/fd/{fd}")
                info = Path(f"/proc/{pid}/fdinfo/{fd}").read_text()
                link = stat.filemode(os.lstat(f"/proc/{pid}/fd/{fd}").st_mode)
            except OSError:
                continue
            if target.startswith(str(graph)):
                flags = next(l.split()[1] for l in info.splitlines() if l.startswith("flags:"))
                found.append((f"fdinfo flags 0{flags} = {decode(flags)}; link permissions {link}; lsof says {lsof.get(target, 'nothing')}",
                              os.path.relpath(target, graph)))
    else:
        for mode, path in lsof_modes(pid, str(graph)):
            found.append((mode, os.path.relpath(path, graph)))
    return found


def io_counters(pid: int) -> dict | None:
    if not LINUX:
        return None
    try:
        return {k: int(v) for k, v in (l.split(": ") for l in Path(f"/proc/{pid}/io").read_text().splitlines())}
    except OSError:
        return None


def show_open(pid: int, graph: Path, label: str):
    files = open_files(pid, graph)
    say(f"  open under graph/ {label}: {len(files)} files")
    for access, name in files:
        say(f"    {name:<28} {access}")
    return files


def show_io(pid: int, label: str):
    io = io_counters(pid)
    if io is None:
        say(f"  /proc io {label}: not read on this machine")
    else:
        say(f"  /proc/{pid}/io {label}: write_bytes={io['write_bytes']}  wchar={io['wchar']}  syscw={io['syscw']}  "
            f"rchar={io['rchar']}  read_bytes={io['read_bytes']}")
    return io


def control():
    """Does this machine's /proc tell the truth? Open one file read-write and one read-only here, and read them the
    three ways; and write 1 MB and sync it, then read this process's own /proc/PID/io."""
    if not LINUX:
        return
    say("CONTROL 1: this process opens one file read-write and one file read-only; the three readings of each")
    with tempfile.TemporaryDirectory() as d:
        d = str(Path(d).resolve())
        rw, ro = open(os.path.join(d, "opened_read_write"), "w+"), open(os.path.join(d, "opened_read_only"), "w+")
        ro.close()
        ro = open(os.path.join(d, "opened_read_only"), "rb")
        for access, name in open_files(os.getpid(), Path(d)):
            say(f"    {name:<26} {access}")
        rw.close(), ro.close()
    say("CONTROL 2: this process writes 1 MB to a file and syncs it, then reads its own /proc counters")
    before = io_counters(os.getpid())
    with tempfile.NamedTemporaryFile() as f:
        f.write(b"x" * (1 << 20))
        f.flush()
        os.fsync(f.fileno())
        time.sleep(0.2)
        after = io_counters(os.getpid())
    say(f"  write_bytes {before['write_bytes']} -> {after['write_bytes']}   wchar {before['wchar']} -> {after['wchar']}")
    say(f"  wchar {'rises' if after['wchar'] - before['wchar'] >= (1 << 20) else 'DOES NOT rise'} with real writes (and with every other write, pipes too)"
        f"; write_bytes {'rises' if after['write_bytes'] - before['write_bytes'] >= (1 << 20) else 'did not rise by 1 MB on this machine, so it cannot show storage writes here'}")
    say()


class Reads:
    """Every PageData function, many times; counts the queries sent to Relate."""

    def __init__(self, data: PageData):
        self.data, self.queries = data, 0
        real = data.conn.execute

        def counting(*a, **kw):
            self.queries += 1
            return real(*a, **kw)
        data.conn.execute = counting

    def round(self):
        d = self.data
        d.copies(), d.changes(), d.helpers(), d.graph()
        try:
            d.change("version-nothing-here")
        except pagedata.NotFound:
            pass


def make_store(root: Path) -> Path:
    """A copy made by the gatekeeper (demo-setup, then the cloud scene through `serve`); no writer left running."""
    key = root / "owner" / "owner.key"
    base = root / "base"
    for args in (["demo-setup", str(base), "--key", str(key)],):
        subprocess.run([sys.executable, "-m", "gatekeeper", *args], env=ENV, check=True, capture_output=True)
    with open(SCENE) as scene:
        subprocess.run([sys.executable, "-m", "gatekeeper", "serve", str(base / "cloud"), "--helper", "cloud-helper"],
                       env=ENV, stdin=scene, check=True, capture_output=True)
    return base


def read_run(label: str, base: Path, root: Path, hard: bool) -> tuple[bool, dict]:
    say(f"===== RUN {label}: no gatekeeper running; read-only server closed {'by SIGKILL of the server' if hard else 'the normal way, PageData.close()'}")
    work = root / label.replace(" ", "-")
    shutil.copytree(base, work, symlinks=True)
    copy = work / "cloud"
    graph = copy / "graph"
    before, mt_before = snapshot(graph), mtimes(graph)
    show(before, "BEFORE the read-only server starts")
    data = PageData(copy)
    pid = relate_pid()
    say(f"  read-only server started as: {pagedata.relate_program()} serve --mcp stdio --database <copy>/graph --read-only=live  (pid {pid})")
    show_open(pid, graph, "just after start, before any read")
    io0 = show_io(pid, "before any read")
    reads = Reads(data)
    for _ in range(ROUNDS):
        reads.round()
    say(f"  reads: {ROUNDS} rounds of copies(), changes(), helpers(), graph(), change() = {reads.queries} queries to Relate")
    open_after = show_open(pid, graph, f"after the {reads.queries} queries")
    io1 = show_io(pid, "after the reads")
    during = snapshot(graph)
    say(f"  while the server is still running: sha256, size and listing {'IDENTICAL' if during == before else 'DIFFER'} to before")
    summary = {"open": open_after, "io0": io0, "io1": io1, "queries": reads.queries}
    if hard:
        os.kill(pid, signal.SIGKILL)   # the server's own process id, found above
        time.sleep(0.5)
        say(f"  SIGKILL sent to the read-only server (pid {pid})")
        try:
            data.close()
        except PageDataError:
            pass
    else:
        data.close()
        time.sleep(0.5)
        say("  PageData.close() returned")
    gone = subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode != 0
    say(f"  read-only server process {'is gone' if gone else 'IS STILL RUNNING'}")
    after, mt_after = snapshot(graph), mtimes(graph)
    show(after, "AFTER")
    same = compare(before, after, mt_before, mt_after)
    say()
    return same, summary


def writer_run(base: Path, root: Path) -> dict:
    say("===== RUN with the gatekeeper writing at the same time (the page's real situation)")
    work = root / "with-writer"
    shutil.copytree(base, work, symlinks=True)
    copy = work / "cloud"
    graph = copy / "graph"
    up = subprocess.Popen([sys.executable, "-m", "gatekeeper", "up", str(copy), "--shared", str(work / "shared"),
                           "--helper", "cloud-helper", "--every", "0.3"], env=ENV,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    summary = {}
    try:
        for _ in range(200):
            try:
                if client.call(copy, {"op": "ping"}, timeout=1)["ok"]:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise SystemExit("up did not answer")
        say(f"  gatekeeper up running (pid {up.pid})")
        accepted = {"n": 0, "refused": 0}
        stop = threading.Event()

        def writer():
            i = 0
            while not stop.is_set():
                i += 1
                request = {"action": "add_item", "kind": "Task", "item_id": f"task-w{i}",
                           "fields": {"title": f"written during the reads {i}", "status": "todo"}}
                answer = client.call(copy, {"op": "submit", "request": request}, timeout=30)
                accepted["n" if answer.get("outcome", {}).get("outcome") == "accepted" or answer.get("outcome") == "accepted" else "refused"] += 1
                time.sleep(0.05)

        thread = threading.Thread(target=writer)
        thread.start()
        data = PageData(copy)
        pid = relate_pid()
        say(f"  read-only server pid {pid}")
        reads = Reads(data)
        t = time.time()
        for _ in range(ROUNDS):
            reads.round()
        say(f"  reads: {reads.queries} queries in {time.time() - t:.1f} s while the writer added items")
        summary["open"] = show_open(pid, graph, "during writes and reads")
        summary["io_readonly"] = show_io(pid, "read-only server, after the reads")
        summary["io_up"] = show_io(up.pid, "gatekeeper up (the writer), for comparison")
        stop.set()
        thread.join()
        say(f"  the writer's requests: {accepted['n']} accepted, {accepted['refused']} refused or other")
        data.close()
        time.sleep(0.5)
        show_io(pid, "read-only server after close (may be gone)")
    finally:
        up.send_signal(signal.SIGTERM)   # the gatekeeper's own process id; it closes cleanly
        try:
            up.wait(timeout=60)
        except subprocess.TimeoutExpired:
            up.kill()
            up.wait()
        say(f"  gatekeeper up stopped (exit {up.returncode})")
    say()
    return summary


def main() -> int:
    say(f"Check (i): does the live read-only server write the store? {platform.platform()}, Python {platform.python_version()}")
    say(f"relate program: {pagedata.relate_program()}")
    say(subprocess.run([pagedata.relate_program(), "--version"], capture_output=True, text=True, env=ENV).stdout.strip())
    say()
    control()
    root = Path(tempfile.mkdtemp(prefix="readonly-check-")).resolve()   # lsof names the real path (/private/var on a Mac)
    try:
        base = make_store(root)
        say(f"store made by the gatekeeper (demo-setup, then {sum(1 for _ in open(SCENE))} scene requests through `serve`); "
            f"nothing runs on it now")
        say()
        same_a, _ = read_run("normal close", base, root, hard=False)
        same_b, _ = read_run("hard stop", base, root, hard=True)
        writer_run(base, root)
        ok = same_a and same_b
        say(f"VERDICT: with no writer, the store's bytes are {'UNCHANGED' if ok else 'CHANGED'} after "
            f"{'both' if ok else 'at least one of'} the runs (normal close and SIGKILL)")
        return 0 if ok else 1
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
