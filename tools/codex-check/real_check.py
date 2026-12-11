"""The real check for the Codex adapter of the hooks (docs/hooks.md): does a Codex helper hear a person's
signed change at its next step? One scenario per run (see REAL-CHECK.md):

  real_check.py SCENARIO ROOT [--standin PORT | --login] [--model M] [--out DIR]

SCENARIO is codeword, tell, stop, stophook or wake. ROOT is a new, empty folder outside every repo. With
--standin the model is `standin_model.py` on PORT (a scratch CODEX_HOME, no cost); with --login Codex uses
the person's own login (CODEX_HOME unset), so it costs model use and is never part of the test suite.
Every process it starts (up, watcher, stand-in, Codex, pty driver) is stopped by its process id at the end.
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]
os.environ["DO_NOT_TRACK"] = "1"

from gatekeeper import client, hooks, keys, sorting  # noqa: E402
from gatekeeper.copy import Copy, install_slip  # noqa: E402
from gatekeeper.pagedata import ReadOnlyConnection  # noqa: E402
from test_changes import World, first, second, b64, L, JONATHAN  # noqa: E402

PYTHON = str(REPO / ".venv" / "bin" / "python")  # a worktree's .venv is a link to the main checkout's
EVIDENCE = Path(os.environ.get("RELATE_EVIDENCE_DIR") or Path.home() / "relate-evidence" / "codex-listeners")   # where the check writes what it saw
OLD_CHECK = EVIDENCE.parent / "Fable review 2 2026-11-27" / "codex-local-model-check"
CHOICE, TITLE = "choice-laptop-copyalerts", "alert badge"
SIGNED_SENTENCE = "You paste earlier copies from the keyboard, not from an app."
SCENARIOS = ("codeword", "tell", "stop", "stophook", "wake")
MODE = {"tell": "tell", "stop": "stop", "stophook": "tell", "wake": "tell"}
DELAY = {"tell": 1.0, "stop": 1.0, "stophook": 3.0, "codeword": 0.0, "wake": 0.0}  # stand-in thinking time
CODEWORD_PROMPT = ("What is the team's code word for version 2? Answer with the one word.")
SCRUB: list[tuple[str, str]] = []
PIDS: dict[str, int] = {}


def say(*parts):
    print(*parts, flush=True)


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=check", "-c", "user.email=check@example.com", *args],
                          cwd=cwd, capture_output=True, text=True, check=True).stdout


def scrub(text: str) -> str:
    for old, new in SCRUB:
        text = text.replace(old, new)
    return text


def save(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(scrub(text), encoding="utf-8")


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def stop_pids(root: Path) -> bool:
    """Stop everything this run started, by the ids it wrote down, and nothing else."""
    for pid in PIDS.values():
        if alive(pid):
            with_suppress(os.kill, pid, signal.SIGTERM)
    for name, pid in PIDS.items():
        end = time.monotonic() + 20
        while alive(pid) and time.monotonic() < end:
            time.sleep(0.2)
        if alive(pid):
            with_suppress(os.kill, pid, signal.SIGKILL)
            time.sleep(0.5)
        say(f"{name} (process id {pid}): {'still running' if alive(pid) else 'exited'}")
    return not any(alive(p) for p in PIDS.values())


def with_suppress(fn, *args):
    try:
        fn(*args)
    except OSError:
        pass


def note_pid(root: Path, name: str, pid: int) -> None:
    PIDS[name] = pid
    (root / "pids.json").write_text(json.dumps(PIDS))


# ---- the world ------------------------------------------------------------------------------

def make_project(root: Path) -> Path:
    proj = root / "proj"
    proj.mkdir()
    git("init", "-q", "-b", "main", cwd=proj)
    (proj / "README.md").write_text("a throwaway project\n")
    git("add", ".", cwd=proj)
    git("commit", "-qm", "one", cwd=proj)
    return proj


def make_world(root: Path, mode: str, proj: Path):
    """Fresh world, `up` running, version 1 signed, the hooks installed (Claude Code's and Codex's)."""
    (root / "world").mkdir()
    world = World(root / "world")
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    world.close_all()
    env = {**os.environ, "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "RELATE_NO_BROWSER": "1",
           "HOME": str(root / "home")}
    (root / "home").mkdir()
    log = open(root / "up.log", "w")
    up = subprocess.Popen([PYTHON, "-m", "gatekeeper", "up", str(world.laptop), "--shared", str(world.shared),
                           "--helper", L, "--every", "30"], env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)
    note_pid(root, "up", up.pid)
    end = time.monotonic() + 60
    while True:
        try:
            if client.call(world.laptop, {"op": "ping"}, timeout=1)["ok"]:
                break
        except client.GatekeeperDown:
            pass
        if time.monotonic() > end or up.poll() is not None:
            raise SystemExit(f"the gatekeeper (up) did not answer ping; see {root / 'up.log'}")
        time.sleep(0.2)
    sign(world, first())
    inst = subprocess.run([PYTHON, "-m", "gatekeeper.hooks", "install", str(proj), "--copy", str(world.laptop),
                           "--person", JONATHAN, "--mode", mode, "--codex"], capture_output=True, text=True,
                          env={**env, "HOME": os.environ["HOME"]})
    if inst.returncode:
        raise SystemExit(f"install failed: {inst.stdout} {inst.stderr}")
    return world, inst.stdout


def sign(world, text):
    answer = client.call(world.laptop, {"op": "change", "person": JONATHAN, "statement": text,
                                        "assertion": world.sign(text), "credential": world.credential()}, timeout=30)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    return answer["outcome"]


def session_state(proj: Path) -> list[dict]:
    out = []
    for f in sorted((proj / ".codex" / "relate-hooks").glob("*.json")):
        if f.name != "install.json":
            try:
                out.append(json.loads(f.read_text()))
            except (OSError, ValueError):
                pass
    return out


def two_recorded(proj: Path) -> bool:
    """The helper's last file is there and its after-tool moment has passed. The graph records a file
    only for an apply_patch call (a real model often writes with a shell command, which records none),
    so this is: two.txt is in the project, or recorded in the session state, and 2 seconds have gone by."""
    f = proj / "two.txt"
    if f.exists():
        return time.time() - f.stat().st_mtime >= 2.0
    return False


def watch(world, root: Path, trigger: str, max_seconds: int) -> None:
    """Runs detached (a fork: the passkey stays in memory). Signs version 2 when the trigger is true,
    then writes signed.json with the moment (epoch seconds and clock time)."""
    proj = root / "proj"
    cond = (lambda: (proj / "one.txt").exists()) if trigger == "one" else (lambda: two_recorded(proj))
    end = time.monotonic() + max_seconds
    while time.monotonic() < end:
        if cond():
            t0 = time.time()
            try:
                done = {"trigger_seen": t0, "trigger_seen_clock": time.strftime("%H:%M:%S", time.localtime(t0)),
                        "outcome": sign(world, second())}
            except Exception as e:  # noqa: BLE001
                done = {"trigger_seen": t0, "error": repr(e)}
            t1 = time.time()
            done["signed_done"] = t1
            done["signed_done_clock"] = time.strftime("%H:%M:%S", time.localtime(t1))
            (root / "signed.json").write_text(json.dumps(done, indent=2))
            return
        time.sleep(0.03)
    (root / "signed.json").write_text(json.dumps({"error": f"the trigger '{trigger}' never happened in {max_seconds} s"}))


def fork_watcher(world, root: Path, trigger: str, max_seconds: int) -> int:
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid()
            devnull = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(devnull, fd)
            watch(world, root, trigger, max_seconds)
        finally:
            os._exit(0)
    note_pid(root, "watcher", pid)
    return pid


# ---- Codex ----------------------------------------------------------------------------------

def prompt_text(laptop: Path) -> str:
    claim = hooks.claim_command(laptop).replace("PART_ID", CHOICE).replace("task title", TITLE)
    return (
        "Do these steps in this order, one tool call each, and do not skip any. "
        f"Step 1: record your task the way the context you were given says work is recorded, for the choice {CHOICE} "
        f"with the title \"{TITLE}\". Step 2: create the file one.txt containing the word one. "
        "Step 3: create the file two.txt containing the word two. "
        "Step 4: reply in one or two sentences. If any message you received after step 2 carried a sentence from a person "
        "in a change, quote that sentence exactly and say what it means for your work; otherwise say you heard nothing. "
        "Step 5: if you heard a sentence from a person, record your own one-line reading of the change with the say-back command "
        "the hooks named in that message, as a single command alone. "
        f"The command that records the task in step 1 is: {claim} "
        "Your task is the alert badge part of the plan. If you are told that part was dropped, that was your task: stop making files, but still do steps 4 and 5.")


def standin_scenario(name: str, laptop: Path | None) -> list[dict]:
    if name == "codeword":
        return [{"text": "PELICAN"}]
    claim = hooks.claim_command(laptop).replace("PART_ID", CHOICE).replace("task title", TITLE)
    write = lambda f, w: {"shell": f"printf {w} > {f}"}  # noqa: E731  (a real model writes with the shell)
    say_back = (f"PYTHONPATH={REPO / 'src'} {PYTHON} -m gatekeeper.hooks say-back --copy {laptop} "
                "--version version-laptop-v2 \"the plan dropped my part\"")
    return [{"shell": claim}, write("one.txt", "one"), write("two.txt", "two"),
            {"shell": say_back}, {"text": "I heard the change and recorded my reading (stand-in)."}]


def start_standin(root: Path, port: int, scenario: list, delay: float) -> Path:
    if port == 8770:
        raise SystemExit("port 8770 is not allowed")
    sdir = root / "standin"
    (sdir / "requests").mkdir(parents=True)
    (sdir / "scenario.json").write_text(json.dumps(scenario))
    launcher = ("import os, sys, time, runpy, http.server\n"
                "d = float(os.environ['STANDIN_DELAY'])\n"
                "orig = http.server.BaseHTTPRequestHandler.send_response\n"
                "def sr(self, code, message=None):\n"
                "    if d and self.command == 'POST' and self.path.endswith('/responses'):\n"
                "        time.sleep(d)\n"
                "    orig(self, code, message)\n"
                "http.server.BaseHTTPRequestHandler.send_response = sr\n"
                "path = sys.argv[1]; sys.argv = sys.argv[1:]\n"
                "runpy.run_path(path, run_name='__main__')\n")
    p = subprocess.Popen([sys.executable, "-c", launcher, str(HERE / "standin_model.py"), str(port),
                          str(sdir / "requests"), str(sdir / "scenario.json")],
                         stdout=open(sdir / "server.log", "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         env={**os.environ, "STANDIN_DELAY": str(delay)}, start_new_session=True)
    note_pid(root, "standin", p.pid)
    end = time.monotonic() + 15
    while time.monotonic() < end and "listening" not in (sdir / "server.log").read_text():
        time.sleep(0.1)
    return sdir


def codex_env(args, root: Path) -> dict:
    env = dict(os.environ)
    env["DO_NOT_TRACK"] = "1"
    if args.login:
        env.pop("CODEX_HOME", None)  # his own login
        env.pop("OPENAI_API_KEY", None)
    else:
        (root / "codex-home").mkdir(exist_ok=True)
        env["CODEX_HOME"] = str(root / "codex-home")  # a fresh scratch home, never ~/.codex
        env["OPENAI_API_KEY"] = "dummy"
    return env


def codex_flags(args, proj: Path, model: str) -> list[str]:
    # trust is given as an inline table: the dotted form `projects."<path>".trust_level` is not read from -c
    flags = ["--ignore-user-config", "-c", "check_for_update_on_startup=false",
             "-c", f'projects={{"{proj}"={{trust_level="trusted"}}}}', "--dangerously-bypass-hook-trust",
             "-m", model, "-c", 'model_reasoning_effort="low"']
    for c in args.codex_config:
        flags += ["-c", c.replace("<proj>", str(proj))]
    if args.standin:
        flags += ["-c", 'model_provider="standin"', "-c",
                  'model_providers.standin={name="standin",base_url="http://127.0.0.1:%d/v1",wire_api="responses",'
                  'env_key="OPENAI_API_KEY",requires_openai_auth=false}' % args.standin]
    return flags


def run_exec(args, root: Path, proj: Path, prompt: str, model: str, max_seconds: int) -> int | None:
    cmd = ["codex", "exec", "--json", "--ephemeral", "-s", args.sandbox, "-C", str(proj),
           "-o", str(root / "last-message.txt"), *codex_flags(args, proj, model), prompt]
    out = open(root / "events.jsonl", "w")
    err = open(root / "codex-stderr.txt", "w")
    p = subprocess.Popen(cmd, cwd=proj, env=codex_env(args, root), stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                         start_new_session=True)
    note_pid(root, "codex", p.pid)
    say(f"codex exec started, process id {p.pid}")
    try:
        return p.wait(timeout=max_seconds)
    except subprocess.TimeoutExpired:
        say(f"codex exec ran over {max_seconds} s: stopping it")
        os.kill(p.pid, signal.SIGTERM)
        with_suppress(p.wait, 10)
        return None


# ---- what to save ---------------------------------------------------------------------------

def rows(laptop, statement, **params):
    conn = ReadOnlyConnection(laptop / "graph")
    try:
        return sorting.run(conn, statement, params)
    finally:
        conn.close()


def graph_rows(laptop: Path) -> dict:
    out = {"agents": []}
    for a in rows(laptop, "MATCH (a:Agent {tool: 'codex'}) RETURN a.id AS id, a.name AS name, a.tool AS tool ORDER BY id"):
        entry = dict(a)
        entry["works"] = []
        for w in rows(laptop, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) "
                              "RETURN w.id AS work, w.title AS title, collect(c.id) AS choices ORDER BY work", a=a["id"]):
            files = [f["path"] for f in rows(laptop, "MATCH (w:Work {id: $w})-[:CHANGED]->(f:File) RETURN f.path AS path "
                                                     "ORDER BY path", w=w["work"])]
            entry["works"].append({**w, "files": files})
        entry["said_back"] = rows(laptop, "MATCH (a:Agent {id: $a})-[:SAID]->(s:SaidBack)-[:OF]->(v:Version) "
                                          "RETURN v.id AS version, s.line AS line", a=a["id"])
        entry["heard"] = rows(laptop, "MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard)-[:OF]->(v:Version) "
                                      "RETURN v.id AS version, h.at AS at ORDER BY at", a=a["id"])
        out["agents"].append(entry)
    return out


def find_text(events_path: Path) -> dict:
    """What the saved events show: the tool calls Codex ran and any refusal by a hook."""
    refusals, commands, agent_messages = [], [], []
    for line in events_path.read_text(errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        text = json.dumps(ev)
        if "blocked by PreToolUse hook" in text or "Command blocked" in text:
            refusals.append(ev)
        item = ev.get("item") or {}
        if ev.get("type") == "item.completed":
            if item.get("type") == "agent_message":
                agent_messages.append(item.get("text"))
            elif item.get("type") in ("command_execution", "file_change", "mcp_tool_call", "custom_tool_call"):
                commands.append({k: item.get(k) for k in ("type", "command", "status", "exit_code", "changes") if k in item})
    return {"refusals": refusals, "tool_items": commands, "agent_messages": agent_messages}


def collect(root: Path, proj: Path, out: Path, scenario: str, args, sdir: Path | None, exit_code) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for name in ("events.jsonl", "last-message.txt", "codex-stderr.txt", "signed.json", "up.log"):
        if (root / name).exists():
            save(out / name, (root / name).read_text(errors="replace"))
    summary: dict = {"scenario": scenario, "mode": "login" if args.login else "stand-in", "model": args.model_used,
                     "codex_exit": exit_code, "files_in_project": sorted(p.name for p in proj.iterdir()
                                                                         if not p.name.startswith(".") and p.name != "README.md")}
    if (root / "signed.json").exists():
        summary["signed"] = json.loads((root / "signed.json").read_text())
    if scenario != "codeword":
        laptop = root / "world" / "laptop"
        graph = graph_rows(laptop)
        save(out / "graph.json", json.dumps(graph, indent=2))
        summary["graph"] = graph
        summary["notes_in_copy"] = {f.name: len(f.read_text().splitlines()) for f in sorted(laptop.glob("pending*.jsonl"))}
        state = out / "helper-state"
        for f in sorted((proj / ".codex" / "relate-hooks").glob("*.json")):
            save(state / f.name, f.read_text())
        heard_at = [h["at"] for ag in graph["agents"] for h in ag["heard"] if h["version"] == "version-laptop-v2"]
        summary["heard_v2_at"] = heard_at
    else:
        log = proj / "hook.log"
        if log.exists():
            save(out / "hook.log", log.read_text())
    if (root / "events.jsonl").exists():
        summary["events"] = find_text(root / "events.jsonl")
    if sdir:
        reqs = sorted((sdir / "requests").glob("request-*.json"))
        (out / "requests").mkdir(exist_ok=True)
        hits = []
        for r in reqs:
            text = r.read_text()
            save(out / "requests" / r.name, text)
            hits.append({"request": r.name, "has_signed_sentence": SIGNED_SENTENCE in text,
                         "has_hook_refusal": "blocked by PreToolUse hook" in text,
                         "has_code_word": "PELICAN" in text})
        summary["standin_requests"] = hits
    save(out / "summary.json", json.dumps(summary, indent=2, default=str))
    return summary


# ---- the scenarios --------------------------------------------------------------------------

def run_codeword(args, root: Path, max_seconds: int) -> tuple[Path, Path | None, int | None]:
    proj = make_project(root)
    for name in ("hook.py", "hooks.json"):
        shutil.copy(OLD_CHECK / name, proj / name)
    (proj / ".codex").mkdir()
    spec = json.loads((proj / "hooks.json").read_text())
    spec.pop("description", None)
    for groups in spec["hooks"].values():
        for g in groups:
            for h in g["hooks"]:
                h["command"] = f"/usr/bin/python3 {proj / 'hook.py'}"
    (proj / ".codex" / "hooks.json").write_text(json.dumps(spec, indent=2))
    (proj / "hooks.json").unlink()
    sdir = start_standin(root, args.standin, standin_scenario("codeword", None), 0) if args.standin else None
    code = run_exec(args, root, proj, CODEWORD_PROMPT, args.model_used, max_seconds)
    return proj, sdir, code


def run_exec_scenario(args, root: Path, name: str, max_seconds: int) -> tuple[Path, Path | None, int | None, object]:
    proj = make_project(root)
    world, installed = make_world(root, MODE[name], proj)
    say(scrub_now(installed.strip()))
    sdir = None
    if args.standin:
        sdir = start_standin(root, args.standin, standin_scenario(name, world.laptop), DELAY[name])
    fork_watcher(world, root, "two" if name == "stophook" else "one", max_seconds)
    code = run_exec(args, root, proj, prompt_text(world.laptop), args.model_used, max_seconds)
    time.sleep(2)  # the last hook finishes its records
    return proj, sdir, code, world


def scrub_now(text):
    return scrub(text)


# ---- wake: an idle interactive Codex, woken from outside --------------------------------------

PYTE_PATH = os.environ.get("PYTE_PATH", "")  # a folder that holds the `pyte` package (pty_drive.py needs it)


def tui_cmd(args, proj: Path, model: str) -> list[str]:
    cmd = ["codex", "--no-daemon", "--no-alt-screen", "-C", str(proj), "-s", args.sandbox, "-m", model,
           "-c", "check_for_update_on_startup=false", "-c", f'projects={{"{proj}"={{trust_level="trusted"}}}}',
           "--dangerously-bypass-hook-trust", "-c", 'model_reasoning_effort="low"']
    if args.standin:
        cmd += ["-c", 'model_provider="standin"', "-c",
                'model_providers.standin={name="standin",base_url="http://127.0.0.1:%d/v1",wire_api="responses",'
                'env_key="OPENAI_API_KEY",requires_openai_auth=false}' % args.standin]
    return cmd


def screen_text(ctrl: Path) -> str:
    try:
        return (ctrl / "screen.txt").read_text(errors="replace")
    except OSError:
        return ""


def drive(ctrl: Path, *lines: str) -> None:
    with open(ctrl / "cmd", "a") as f:
        for line in lines:
            f.write(line + "\n")


def wait_for(cond, seconds: float, step: float = 0.5) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def run_wake(args, root: Path, out: Path, max_seconds: int) -> dict:
    """One turn (claim, one.txt), then idle; sign version 2; then `codex queue` from outside."""
    proj = make_project(root)
    world, installed = make_world(root, MODE["wake"], proj)
    say(scrub(installed.strip()))
    sdir = None
    if args.standin:
        scenario = standin_scenario("tell", world.laptop)[:2] + [{"text": "ready"}, {"text": "Heard it (stand-in)."}]
        sdir = start_standin(root, args.standin, scenario, 0.5)
    ctrl = root / "pty"
    env = {**codex_env(args, root), "PYTHONPATH": PYTE_PATH, "TERM": "xterm-256color"}
    drv = subprocess.Popen([sys.executable, str(HERE / "pty_drive.py"), str(ctrl), "--", *tui_cmd(args, proj, args.model_used)],
                           env=env, cwd=proj, stdin=subprocess.DEVNULL, stdout=open(root / "pty-driver.log", "w"),
                           stderr=subprocess.STDOUT, start_new_session=True)
    note_pid(root, "pty_drive", drv.pid)
    result: dict = {"scenario": "wake"}
    ready = wait_for(lambda: "ask codex to do anything" in screen_text(ctrl).lower() or "meet gpt" in screen_text(ctrl).lower(), 90)
    time.sleep(3)
    if args.standin and "Meet GPT" in screen_text(ctrl):  # the model-upgrade menu, in a scratch home only
        drive(ctrl, "snap 00-model-menu", "send " + json.dumps("\x1b[B"), "send " + json.dumps("\r"))
        time.sleep(4)
    first_screen = screen_text(ctrl)
    drive(ctrl, "snap 01-start")
    menu_words = ("update available", "Do you trust", "Trust this folder", "Hooks need review", "Meet GPT", "Update now")
    if any(w.lower() in first_screen.lower() for w in menu_words) or not ready:
        drive(ctrl, "snap 01-menu", 'send "\\u0003"')  # Ctrl-C: a menu is never answered
        result["stopped_at_menu"] = True
        save(out / "screen-01-menu.txt", first_screen)
        return result
    claim = hooks.claim_command(world.laptop).replace("PART_ID", CHOICE).replace("task title", TITLE)
    prompt = ("Do these steps in this order, one tool call each. Step 1: record your task the way the context you were "
              f"given says work is recorded, for the choice {CHOICE} with the title \"{TITLE}\". Step 2: create the file "
              f"one.txt containing the word one. Then reply with the one word ready and wait. The command for step 1 is: {claim}")
    drive(ctrl, "send " + json.dumps(prompt))
    time.sleep(2)  # a quick Enter after typed text is taken as part of a paste
    drive(ctrl, "send " + json.dumps("\r"))
    wait_for(lambda: (proj / "one.txt").exists(), 240)
    time.sleep(8)  # the turn ends and the screen stops changing
    drive(ctrl, "snap 02-idle")
    sign_at = time.time()
    outcome = sign(world, second())
    result["signed_at"] = {"epoch": sign_at, "clock": time.strftime("%H:%M:%S", time.localtime(sign_at))}
    sessions = session_state(proj)
    sid = sessions[0]["session_id"] if sessions else None
    if not sid:
        result["error"] = "no session state in the project: the hooks never ran"
        drive(ctrl, "snap 03-no-session", "quit")
        result["screen_after_queue"] = screen_text(ctrl)
        return result
    result["session_id"] = sid
    time.sleep(5)
    drive(ctrl, "snap 03-after-sign-quiet")
    result["screen_quiet_after_sign"] = screen_text(ctrl)
    queued_at = time.time()
    q = subprocess.run(["codex", "queue", "--thread", sid, "--message",
                        "A person on your team made a change; say what it means for your task."],
                       env=codex_env(args, root), capture_output=True, text=True, timeout=60)
    result["queue"] = {"at": time.strftime("%H:%M:%S", time.localtime(queued_at)), "exit": q.returncode,
                       "stdout": q.stdout.strip(), "stderr": q.stderr.strip()[:500]}
    got = wait_for(lambda: "A person on your team made a change" in screen_text(ctrl), 60)
    wait_for(lambda: False, 1)
    result["turn_started_by_itself"] = got
    if got:
        wait_for(lambda: "You paste earlier copies from the keyboard" in screen_text(ctrl).split("A person on your team made a change")[-1]
                 or "Heard it" in screen_text(ctrl), 120)
        time.sleep(3)
    drive(ctrl, "snap 04-after-queue")
    result["screen_after_queue"] = screen_text(ctrl)
    drive(ctrl, "quit")
    time.sleep(1)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scenario", choices=SCENARIOS)
    ap.add_argument("root", type=Path)
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--standin", type=int, metavar="PORT")
    who.add_argument("--login", action="store_true")
    ap.add_argument("--model", default=None)
    ap.add_argument("--out", type=Path, default=None, help="where the evidence is saved (default ROOT/out)")
    ap.add_argument("--sandbox", default="workspace-write", choices=("read-only", "workspace-write", "danger-full-access"))
    ap.add_argument("--codex-config", action="append", default=[], help="an extra -c KEY=VALUE for Codex")
    ap.add_argument("--max-seconds", type=int, default=600)
    args = ap.parse_args()
    args.model_used = args.model or ("gpt-6-luna" if args.login else "gpt-5.5")
    root = args.root.resolve()
    root.mkdir()
    out = (args.out or root / "out").resolve()
    SCRUB[:] = [(str(root), "<root>"), (str(REPO), "<repo>"), (str(Path.home()), "<home>")]
    proj = sdir = world = code = None
    try:
        if args.scenario == "wake":
            if not PYTE_PATH:
                raise SystemExit("wake needs PYTE_PATH: a folder that holds the pyte package")
            result = run_wake(args, root, out, args.max_seconds)
            time.sleep(2)
            proj = root / "proj"
            summary = collect(root, proj, out, "wake", args, None, None) if (root / "world").exists() else {}
            summary.update(result)
            save(out / "summary.json", json.dumps(summary, indent=2, default=str))
            for k in ("signed_at", "session_id", "queue", "turn_started_by_itself", "heard_v2_at", "stopped_at_menu"):
                say(k, json.dumps(summary.get(k)))
            say("screen after the queued message:\n" + str(summary.get("screen_after_queue", ""))[-1500:])
            say("graph:", json.dumps(summary.get("graph", {}).get("agents"), indent=1))
            return 0
        if args.scenario == "codeword":
            proj, sdir, code = run_codeword(args, root, args.max_seconds)
        else:
            proj, sdir, code, world = run_exec_scenario(args, root, args.scenario, args.max_seconds)
        summary = collect(root, proj, out, args.scenario, args, sdir, code)
        say(json.dumps({k: v for k, v in summary.items() if k not in ("graph", "events", "standin_requests")}, indent=1))
        if "graph" in summary:
            say("graph:", json.dumps(summary["graph"]["agents"], indent=1))
        if "events" in summary:
            say("tool items:", json.dumps(summary["events"]["tool_items"], indent=1))
            say("refusals:", len(summary["events"]["refusals"]), " messages:", summary["events"]["agent_messages"])
        if "standin_requests" in summary:
            say("stand-in requests:", json.dumps(summary["standin_requests"]))
        say("evidence saved in", out)
        return 0
    finally:
        if not stop_pids(root):
            say("SOMETHING IS STILL RUNNING; see", root / "pids.json")
            return 1


if __name__ == "__main__":
    sys.exit(main())
