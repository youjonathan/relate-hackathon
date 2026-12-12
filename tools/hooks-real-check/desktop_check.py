"""The real check for the hooks (docs/hooks.md), for a Claude Code session the person starts in the desktop
app instead of a headless `claude -p` helper. Three commands, each given ROOT (a new, empty folder
outside every repo):

  setup ROOT   make the world, a one-commit project folder ROOT/proj with the hooks installed in tell
               mode, a running `up`, and a watcher that signs version 2 once ROOT/proj/one.txt appears;
               print the folder, the prompt for the session, and the two process ids
  check ROOT   read-only: every claude-code Agent in the graph, what it took, the files, what it heard
  stop ROOT    stop the `up` and the watcher by the ids in ROOT/pids.json, and nothing else

It costs model use, so it is not part of the test suite.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]
os.environ["DO_NOT_TRACK"] = "1"

from gatekeeper import client, hooks, keys, sorting  # noqa: E402
from gatekeeper.copy import Copy, install_slip  # noqa: E402
from gatekeeper.pagedata import ReadOnlyConnection  # noqa: E402
from test_changes import World, first, second, b64, L, JONATHAN  # noqa: E402

# the hooks and the claim command point at the main checkout, so they keep working when a worktree goes
MAIN = Path(os.environ.get("RELATE_MAIN") or Path.home() / "Projects" / "relate-hackathon")
PYTHON = str(MAIN / ".venv" / "bin" / "python")
ENV = {**os.environ, "PYTHONPATH": str(MAIN / "src"), "DO_NOT_TRACK": "1"}
WATCH_SECONDS = int(os.environ.get("WATCH_MINUTES", "30")) * 60
CHOICE, TITLE = "choice-laptop-copyalerts", "alert badge"


def say(*parts):
    print(*parts, flush=True)


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=check", "-c", "user.email=check@example.com", *args],
                          cwd=cwd, capture_output=True, text=True, check=True).stdout


def sign(world, text):
    answer = client.call(world.laptop, {"op": "change", "person": JONATHAN, "statement": text,
                                        "assertion": world.sign(text), "credential": world.credential()}, timeout=30)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    return answer["outcome"]


def prompt_text(laptop):
    claim = (f"PYTHONPATH={MAIN / 'src'} {PYTHON} -m gatekeeper.hooks claim --copy {laptop} "
             f"--choice {CHOICE} \"{TITLE}\"")
    return (
        "Do these steps in this order, one tool call each, and do not skip any. "
        f"Step 1: record your task the way the context you were given says work is recorded, for the choice {CHOICE} "
        f"with the title \"{TITLE}\". Step 2: create the file one.txt containing the word one. "
        "Step 3: create the file two.txt containing the word two. "
        "Step 4: reply in one or two sentences. If any message you received after step 2 carried a sentence from a person "
        "in a change, quote that sentence exactly and say what it means for your work; otherwise say you heard nothing."
        f" The command that records the task in step 1 is: {claim}")


def watch(world, root):
    """Runs detached: signs version 2 once one.txt exists, then writes signed.json."""
    end = time.monotonic() + WATCH_SECONDS
    while time.monotonic() < end:
        if (root / "proj" / "one.txt").exists():
            at = time.strftime("%H:%M:%S")
            try:
                done = {"at": at, "outcome": sign(world, second())}
            except Exception as e:  # noqa: BLE001
                done = {"at": at, "error": repr(e)}
            (root / "signed.json").write_text(json.dumps(done, indent=2))
            return
        time.sleep(0.03)
    (root / "signed.json").write_text(json.dumps({"at": time.strftime("%H:%M:%S"),
                                                  "error": f"one.txt never appeared in {WATCH_SECONDS // 60} minutes"}, indent=2))


def setup(root: Path) -> int:
    root = root.resolve()
    root.mkdir()
    (root / "world").mkdir()
    world = World(root / "world")
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    world.close_all()
    proj = root / "proj"
    proj.mkdir()
    git("init", "-q", "-b", "main", cwd=proj)
    (proj / "README.md").write_text("a throwaway project\n")
    git("add", ".", cwd=proj)
    git("commit", "-qm", "one", cwd=proj)
    log = open(root / "up.log", "w")
    up = subprocess.Popen([PYTHON, "-m", "gatekeeper", "up", str(world.laptop), "--shared", str(world.shared),
                           "--helper", L, "--every", "30"], env=ENV, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)
    end = time.monotonic() + 60
    while True:
        try:
            if client.call(world.laptop, {"op": "ping"}, timeout=1)["ok"]:
                break
        except client.GatekeeperDown:
            pass
        if time.monotonic() > end or up.poll() is not None:
            say("the gatekeeper (up) did not answer ping; see", root / "up.log")
            if up.poll() is None:
                up.terminate()
            return 1
        time.sleep(0.2)
    sign(world, first())
    inst = subprocess.run([PYTHON, "-m", "gatekeeper.hooks", "install", str(proj), "--copy", str(world.laptop),
                           "--person", JONATHAN, "--mode", "tell"], capture_output=True, text=True, env=ENV)
    if inst.returncode:
        say("install failed:", inst.stdout, inst.stderr)
        return 1
    # the watcher keeps the world's passkey in memory, so it is a detached fork of this process
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid()
            devnull = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(devnull, fd)
            watch(world, root)
        finally:
            os._exit(0)
    (root / "pids.json").write_text(json.dumps({"up": up.pid, "watcher": pid}))
    say(f"project folder: {proj}")
    say("hooks installed:", inst.stdout.strip())
    say("prompt for the session:")
    say(prompt_text(world.laptop))
    say(f"process ids: up {up.pid}, watcher {pid}")
    return 0


def rows(laptop, statement, **params):
    conn = ReadOnlyConnection(laptop / "graph")
    try:
        return sorting.run(conn, statement, params)
    finally:
        conn.close()


def check(root: Path) -> int:
    root = root.resolve()
    laptop = root / "world" / "laptop"
    out = []

    def line(text=""):
        out.append(text)
        say(text)

    agents = rows(laptop, "MATCH (a:Agent {tool: 'claude-code'}) RETURN a.id AS id, a.name AS name ORDER BY id")
    line(f"claude-code Agents in the laptop's graph: {len(agents)}")
    took_any = files_ok = heard_ok = False
    for a in agents:
        line(f"Agent {a['id']} ({a['name']})")
        took = rows(laptop, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) "
                            "RETURN w.id AS work, w.title AS title, collect(c.id) AS choices ORDER BY work", a=a["id"])
        for w in took:
            took_any = True
            files = [f["path"] for f in rows(laptop, "MATCH (w:Work {id: $w})-[:CHANGED]->(f:File) RETURN f.path AS path "
                                                     "ORDER BY path", w=w["work"])]
            line(f"  works: {w['title']!r} serves {w['choices']}; files {files}")
            files_ok = files_ok or any(Path(f).name == "one.txt" for f in files)
        if not took:
            line("  works: none")
        heard = rows(laptop, "MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard)-[:OF]->(v:Version) "
                             "RETURN v.id AS version, h.at AS at ORDER BY at", a=a["id"])
        for h in heard:
            line(f"  heard: {h['version']} at {h['at']}")
        if not heard:
            line("  heard: nothing")
        heard_ok = heard_ok or any(h["version"] == "version-laptop-v2" for h in heard)
    signed = root / "signed.json"
    line("signed.json: " + (signed.read_text().replace("\n", " ") if signed.exists() else "not written yet"))
    ok = bool(agents) and took_any and files_ok and heard_ok
    line(f"RESULT: {'PASS' if ok else 'FAIL'}: {len(agents)} claude-code Agent(s); task "
         f"{'taken' if took_any else 'not taken'}; one.txt {'recorded' if files_ok else 'not recorded'}; "
         f"Heard item for version-laptop-v2 {'exists' if heard_ok else 'is missing'}")
    (root / "check.txt").write_text("\n".join(out) + "\n")
    return 0 if ok else 1


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie has exited
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    except OSError:
        return True
    return bool(state) and not state.startswith("Z")


def stop(root: Path) -> int:
    pids = json.loads((root.resolve() / "pids.json").read_text())
    for name, pid in pids.items():
        if alive(pid):
            os.kill(pid, signal.SIGTERM)
    for name, pid in pids.items():
        end = time.monotonic() + 30
        while alive(pid) and time.monotonic() < end:
            time.sleep(0.2)
        say(f"{name} (process id {pid}): {'still running' if alive(pid) else 'exited'}")
    return 0 if not any(alive(p) for p in pids.values()) else 1


if __name__ == "__main__":
    commands = {"setup": setup, "check": check, "stop": stop}
    if len(sys.argv) != 3 or sys.argv[1] not in commands:
        sys.exit("usage: desktop_check.py setup|check|stop ROOT")
    sys.exit(commands[sys.argv[1]](Path(sys.argv[2])))
