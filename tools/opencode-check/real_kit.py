"""The real-kit OpenCode check, run inside the Modal container (modal_real.py), never on the laptop.

    real_kit.py CASE OUT_DIR        CASE: tell | stop | wake | sayback | files | record | child | oldkit | worktree | all

Real OpenCode (`@opencode/cli`), the real plugin (`src/gatekeeper/opencode/relate.ts`), the real hook program
(`python -m gatekeeper.hooks run|wait --program opencode`), a real `up` and real signed versions; only the model is a
stand-in (`standin_chat.py`, scripted per case). Each case: a fresh world (owner key without a passphrase, slips, `up`,
version 1 signed), a throwaway git project with the plugin at `.opencode/plugins/relate.ts` and the kit file written by
`hooks.write_kit` (the only change to it: its python line names a logging wrapper that saves each hook call's input and
output, then runs the very same python), OpenCode run against the stand-in. Saved to OUT_DIR/CASE/: the stand-in's
request bodies and arrival lines (`standin/`), each hook call's stdin, stdout, stderr and times (`hook-calls/`), the graph
reads (`graph.json`), the timeline, `up`'s log, OpenCode's output and logs, and `result.json` (the checks).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(os.environ.get("RELATE_REPO", "/home/tester/repo"))
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]
os.environ["DO_NOT_TRACK"] = "1"

from gatekeeper import client, hooks, keys, sorting  # noqa: E402
from gatekeeper.changes import build_statement  # noqa: E402
from gatekeeper.copy import Copy, install_slip  # noqa: E402
from gatekeeper.pagedata import ReadOnlyConnection  # noqa: E402
from test_changes import World, first, second, b64, L, JONATHAN  # noqa: E402

PYTHON = sys.executable
CHOICE, TITLE = "choice-laptop-copyalerts", "alert sounds"
ROW_CHOICE = "choice-laptop-keyboardrow"
V2, V3 = "version-laptop-v2", "version-laptop-v3"
V2_WORDS, V3_WORDS = "You paste earlier copies from the keyboard", "You paste from the menu bar"
PORT = 19001
CASES = ("tell", "stop", "wake", "sayback", "files", "record", "child", "oldkit", "worktree")
SETTLE = 8            # seconds an idle session sits before a version is signed
WAKE_WAIT = 150       # seconds to wait for a request that no keystroke caused
WAKE_MARKS = (hooks.WAKE_READ, hooks.WAKE_QUIET)


def third():
    # stand-in words (picks page): the two sentences a helper hears below ("You paste from the menu bar, not from the keyboard." and
    # "the keyboard row is missed")
    return build_statement(JONATHAN, "laptop", V3, "idea-laptop-i1", "You paste from the menu bar, not from the keyboard.",
                           "the keyboard row is missed", V2, ("choice-laptop-history",), (ROW_CHOICE,),
                           [("choice-laptop-menubar", V3, "Menu bar")])


class Case:
    def __init__(self, name, out_root):
        self.name = name
        self.out = out_root / name
        self.out.mkdir(parents=True, exist_ok=True)
        self.root = Path(f"/tmp/real-{name}")
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True)
        self.timeline = []
        self.pids = {}
        self.t0 = time.time()
        self.checks = {}

    def mark(self, what, **more):
        t = time.time()
        row = {"t": t, "clock": time.strftime("%H:%M:%S", time.localtime(t)), "plus": round(t - self.t0, 1), "what": what, **more}
        self.timeline.append(row)
        print(f"[{self.name} +{row['plus']}s] {what} {more or ''}", flush=True)
        (self.out / "timeline.json").write_text(json.dumps(self.timeline, indent=1, default=str))
        return t


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def ps_rows():
    out = subprocess.run(["ps", "-ww", "-eo", "pid=,ppid=,args="], capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+(.*)", line)
        if m:
            rows.append({"pid": int(m.group(1)), "ppid": int(m.group(2)), "args": m.group(3)})
    return rows


def waiters():
    return [r for r in ps_rows() if "gatekeeper.hooks wait" in r["args"] and "ps -ww" not in r["args"]]


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=check", "-c", "user.email=check@example.com", *args],
                          cwd=cwd, capture_output=True, text=True, check=True).stdout


def sign(world, text):
    answer = client.call(world.laptop, {"op": "change", "person": JONATHAN, "statement": text,
                                        "assertion": world.sign(text), "credential": world.credential()}, timeout=30)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    return answer["outcome"]


def rows(laptop, statement, **params):
    conn = ReadOnlyConnection(laptop / "graph")
    try:
        return sorting.run(conn, statement, params)
    finally:
        conn.close()


GRAPH_READS = {
    "agents": "MATCH (a:Agent) RETURN a.id AS id, a.name AS name, a.tool AS tool",
    "took": "MATCH (a:Agent)-[:TOOK]->(w:Work) RETURN a.id AS agent, w.id AS work, w.title AS title",
    "serves": "MATCH (w:Work)-[:SERVES]->(c:Choice) RETURN w.id AS work, c.id AS choice",
    "changed": "MATCH (w:Work)-[:CHANGED]->(f:File) RETURN w.id AS work, f.path AS path",
    "heard": "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(v:Version) RETURN a.id AS agent, h.id AS heard, v.id AS version",
    "said_back": "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(v:Version) RETURN a.id AS agent, s.id AS said, s.line AS line, v.id AS version",
    "decided": "MATCH (a:Agent)-[:DECIDED]->(d:Decided) RETURN a.id AS agent, d.id AS decided, d.chose AS chose, d.why AS why, d.over AS over",
    "decided_about": "MATCH (d:Decided)-[:ABOUT]->(w:Work) RETURN d.id AS decided, w.id AS work",
    "sessions": "MATCH (a:Agent)-[:REGISTERED]->(s:Session) RETURN a.id AS agent, s.session AS session",
}


def graph(laptop):
    out = {}
    for k, q in GRAPH_READS.items():
        try:
            out[k] = sorted(rows(laptop, q), key=lambda r: json.dumps(r, sort_keys=True, default=str))
        except Exception as e:  # noqa: BLE001
            out[k] = {"error": repr(e)}
    return out


def build_world(c: Case, switches: str):
    (c.root / "world").mkdir()
    world = World(c.root / "world")
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    world.close_all()
    home = c.root / "uphome"
    home.mkdir()
    env = {**os.environ, "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "RELATE_NO_BROWSER": "1", "HOME": str(home)}
    env.pop("RELATE_SWITCHES_ON", None)
    if switches:
        env["RELATE_SWITCHES_ON"] = switches
    log = open(c.out / "up.log", "w")
    up = subprocess.Popen([PYTHON, "-m", "gatekeeper", "up", str(world.laptop), "--shared", str(world.shared),
                           "--helper", L, "--every", "30"], env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=log, start_new_session=True)
    c.pids["up"] = up.pid
    end = time.monotonic() + 60
    while True:
        try:
            if client.call(world.laptop, {"op": "ping"}, timeout=1)["ok"]:
                break
        except client.GatekeeperDown:
            pass
        if time.monotonic() > end or up.poll() is not None:
            raise SystemExit("the gatekeeper (up) did not answer ping")
        time.sleep(0.2)
    sign(world, first())
    sw = world.laptop / "switches-on.json"
    c.switches_file = sw.read_text() if sw.exists() else None
    c.mark("world made, up running, version 1 signed", switches=switches, switches_on_file=c.switches_file)
    return world


WRAPPER = r"""#!/bin/bash
# Saves each hook call (stdin, argv, stdout, stderr, start and end time, exit code), then runs the real python.
D="__DIR__"; mkdir -p "$D"
N="$(date +%s.%N)-$$"
cat > "$D/$N.stdin"
printf '%s\n' "$*" > "$D/$N.argv"
date +%s.%N > "$D/$N.start"
if [ "__REJECT__" = 1 ]; then   # a checkout from before the waiting hook: `wait` (and `wait --help`) is not a command
  case " $* " in *" wait "*) echo "python -m gatekeeper.hooks: error: argument cmd: invalid choice: 'wait'" >&2; echo 2 > "$D/$N.exit"; exit 2 ;; esac
fi
case " $* " in
  *" wait "*) exec "__PY__" "$@" < "$D/$N.stdin" 2> >(tee "$D/$N.stderr" >&2) ;;
esac
"__PY__" "$@" < "$D/$N.stdin" > "$D/$N.stdout" 2> "$D/$N.stderr"
code=$?
date +%s.%N > "$D/$N.end"; echo $code > "$D/$N.exit"
cat "$D/$N.stdout"; cat "$D/$N.stderr" >&2
exit $code
"""


def make_project(c: Case, world, mode: str, reject_wait: bool = False, shared: bool = False):
    """`shared`: the project is the main folder of a shared install (`hooks install --shared --opencode`), its files committed;
    the folder OpenCode runs in is then a new `git worktree add` folder made after that commit."""
    main = c.root / "project"
    proj = c.root / "later" if shared else main
    (main / ".opencode" / "plugins").mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=main)
    (main / "README.md").write_text("a throwaway project\n")
    if shared:
        git("add", ".", cwd=main)
        git("commit", "-qm", "one", cwd=main)
        done = subprocess.run([PYTHON, "-m", "gatekeeper.hooks", "install", str(main), "--copy", str(world.laptop), "--person", JONATHAN,
                               "--mode", mode, "--shared", "--opencode"], capture_output=True, text=True,
                              env={**os.environ, "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1"}, cwd=main)
        (c.out / "install-shared.txt").write_text(done.stdout + done.stderr)
        assert done.returncode == 0, done.stderr
        kit_file = Path(hooks.common_dir(main)) / hooks.KIT_NAME
        git("add", "-A", cwd=main)
        git("commit", "-qm", "relate shared hook files", cwd=main)
        c.mark("shared install done and committed in the main folder", files=git("show", "--stat", "--format=", "HEAD", cwd=main).split("\n"))
        git("worktree", "add", "-q", "-b", "later", str(proj), cwd=main)
        c.mark("worktree made after the commit", folder=str(proj), plugin_there=(proj / hooks.OPENCODE_PLUGIN_PATH).is_file(),
               plugin_same=(proj / hooks.OPENCODE_PLUGIN_PATH).read_bytes() == (REPO / "src" / "gatekeeper" / "opencode" / "relate.ts").read_bytes(),
               kit_file=str(kit_file), kit_in_common_folder=str(hooks.common_dir(proj)))
    else:
        shutil.copy(REPO / "src" / "gatekeeper" / "opencode" / "relate.ts", main / ".opencode" / "plugins" / "relate.ts")
        git("add", ".", cwd=main)
        git("commit", "-qm", "one", cwd=main)
        kit_file = Path(hooks.write_kit(proj, world.laptop, JONATHAN, mode))
    wrapper = c.root / "relatepy.sh"
    calls = c.out / "hook-calls"
    wrapper.write_text(WRAPPER.replace("__DIR__", str(calls)).replace("__PY__", PYTHON).replace("__REJECT__", "1" if reject_wait else "0"))
    wrapper.chmod(0o755)
    text = kit_file.read_text()
    patched = re.sub(r"^RELATE_PY=.*$", f"RELATE_PY='{wrapper}'", text, flags=re.M)
    assert patched != text
    kit_file.write_text(patched)
    shutil.copy(kit_file, c.out / "relate-kit.env")
    (proj / "opencode.json").write_text(json.dumps({
        "$schema": "https://opencode.ai/config.json", "autoupdate": False, "model": "standin/standin",
        "provider": {"standin": {"npm": "@ai-sdk/openai-compatible", "name": "standin",
                                 "options": {"baseURL": f"http://127.0.0.1:{PORT}/v1", "apiKey": "none"},
                                 "models": {"standin": {"name": "standin", "tool_call": True,
                                                        "limit": {"context": 100000, "output": 4000}}}}}}, indent=1))
    c.mark("project made", kit_file=str(kit_file), mode=mode)
    return proj


# ---- the stand-in's scripts -------------------------------------------------------------------

def sh(command, **more):
    return {"tool": "shell", "args": {"command": command}, **more}


def claim_of(world, choice=CHOICE, title=TITLE):
    return hooks.claim_command(world.laptop).replace("PART_ID", choice).replace("task title", title)


def said_command(world):
    return (hooks.say_back_command(world.laptop, V2, "SESSION_ID").replace("--session SESSION_ID", '--session "$RELATE_HOOKS_SESSION"')
            .replace('"one line"', '"The keyboard row means the alert sounds are dropped, so I stop that task."'))


def decide_command(world):
    cmd = hooks.decide_command(world.laptop, "SESSION_ID").replace("--session SESSION_ID", '--session "$RELATE_HOOKS_SESSION"')
    tail = '--chose "what it chose" --why "why" --over "what it chose over"'
    assert tail in cmd
    return cmd.replace(tail, '--chose "stop the alert-sound work" --why "version 2 dropped it" --over "finishing the alert sounds"')


def scenario(name, c, world):
    hold = str(c.root / "hold-v2")
    claim = sh(claim_of(world))
    if name in ("tell", "worktree"):
        return [claim, sh("echo working > work.txt", hold_until=hold), {"text": "Done with the step (stand-in)."}]
    if name == "stop":
        return [claim, sh("echo ran > ran.txt", hold_until=hold), {"text": "Understood (stand-in)."}]
    if name == "sayback":
        return [claim, sh("echo working > work.txt", hold_until=hold), sh(said_command(world)), sh(decide_command(world)),
                {"text": "Recorded my line and my choice (stand-in)."}]
    if name == "files":
        return [claim, {"tool": "write", "args": {"path": "made-by-write.txt", "content": "from the write tool\n"}},
                sh("echo from a bash command > made-by-bash.txt"), {"text": "Files made (stand-in)."}]
    if name == "record":
        return [claim, sh("echo working > work.txt", hold_until=hold),
                {"tool": "write", "args": {"path": "made-after-v2.txt", "content": "written after version 2\n"}},
                {"text": "Done (stand-in)."}]
    if name in ("wake", "oldkit"):
        return [sh(claim_of(world, ROW_CHOICE, "keyboard row")), {"text": "Task recorded. Ready (stand-in)."},
                {"text": "Heard it (stand-in): the plan changed; I will not start new work."}]
    if name == "child":  # replies go out in request order: the parent runs the task tool, the child claims, then plain texts (the child
        # ends, the parent ends, OpenCode tells the parent the child went idle), then the wake
        return [{"tool": "subagent", "args": {"agent": "general", "description": "child job", "prompt": "take the task"}},
                sh(claim_of(world)), {"text": "Done (stand-in)."}, {"text": "Done (stand-in)."}, {"text": "Done (stand-in)."},
                {"text": "Heard it (stand-in): the plan changed; I will not start new work."}]
    raise ValueError(name)


SPECS = {
    "tell": {"mode": "tell", "switches": "", "service": False, "mid": True},
    "stop": {"mode": "stop", "switches": "", "service": False, "mid": True},
    "sayback": {"mode": "tell", "switches": "", "service": False, "mid": True},
    "files": {"mode": "tell", "switches": "", "service": False, "mid": False},
    "record": {"mode": "record", "switches": "", "service": False, "mid": True},
    "wake": {"mode": "tell", "switches": "wake", "service": True, "mid": False},
    "child": {"mode": "tell", "switches": "wake", "service": True, "mid": False},
    "oldkit": {"mode": "tell", "switches": "wake", "service": True, "mid": False, "reject_wait": True},
    "worktree": {"mode": "tell", "switches": "", "service": False, "mid": True, "shared": True},
}

# ---- reading what the model was sent ----------------------------------------------------------


def texts(content):
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in (content or []) if isinstance(p, dict) and p.get("type") == "text")


def requests_of(c: Case):
    d = c.out / "standin" / "requests"
    out = []
    for f in sorted(d.glob("request-*.json")):
        if f.name.endswith(".headers.json"):
            continue
        n = int(f.stem.split("-")[1])
        out.append((n, json.loads(f.read_text())))
    return out


def arrivals(c: Case):
    f = c.out / "standin" / "requests" / "requests.jsonl"
    if not f.exists():
        return []
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()]


def model_requests(c: Case):
    """The requests that offer tools: reply number -> (request number, body)."""
    arr = {a["n"]: a for a in arrivals(c)}
    out = {}
    for n, body in requests_of(c):
        if arr.get(n, {}).get("reply"):
            out[arr[n]["reply"]] = (n, body, arr[n])
    return out


def whole(body):
    return json.dumps(body, ensure_ascii=False)


def first_user_text(body):
    for m in body.get("messages", []):
        if m.get("role") == "user":
            return texts(m.get("content"))
    return ""


def last_tool_text(body):
    for m in reversed(body.get("messages", [])):
        if m.get("role") == "tool":
            return texts(m.get("content"))
    return ""


def hook_calls(c: Case):
    d = c.out / "hook-calls"
    out = []
    for f in sorted(d.glob("*.stdin")) if d.is_dir() else []:
        base = f.with_suffix("")
        def rd(ext):
            p = Path(str(base) + ext)
            return p.read_text(errors="replace") if p.exists() else None
        try:
            data = json.loads(f.read_text() or "{}")
        except ValueError:
            data = {}
        argv = (rd(".argv") or "").strip()
        out.append({"file": base.name, "argv": argv, "session": data.get("session_id"), "parent": data.get("parent_session_id"), "kind": "wait" if " wait " in f" {argv} " else "run", "event": data.get("hook_event_name"),
                    "tool": data.get("tool_name"), "start": float(rd(".start") or 0), "end": float(rd(".end") or 0) or None,
                    "exit": (rd(".exit") or "").strip() or None, "stdout": (rd(".stdout") or "")[:1500], "stderr": (rd(".stderr") or "")[:1500]})
    out.sort(key=lambda r: r["start"])
    return out


# ---- running OpenCode -------------------------------------------------------------------------

def opencode_env(c: Case):
    home = c.root / "home"
    home.mkdir(exist_ok=True)
    env = {**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
           "XDG_CACHE_HOME": str(home / ".cache"), "XDG_STATE_HOME": str(home / ".local/state"),
           "OPENCODE_DISABLE_AUTOUPDATE": "true", "OPENCODE_DISABLE_LSP_DOWNLOAD": "true", "DO_NOT_TRACK": "1"}
    for k in ("RELATE_SWITCHES_ON", "PYTHONPATH"):
        env.pop(k, None)
    return env


def wait_for(cond, seconds, step=0.25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def run_case(name: str, out_root: Path) -> dict:
    spec = SPECS[name]
    c = Case(name, out_root)
    result = {"case": name, "mode": spec["mode"]}
    standin = oc = None
    env = None
    proj = None
    try:
        world = build_world(c, spec["switches"])
        result["switches_on_file"] = c.switches_file
        if name in ("wake", "oldkit"):
            sign(world, second())  # version 2 is there before the session; version 3 comes while it sits idle
            c.mark("version 2 signed before the session")
        proj = make_project(c, world, spec["mode"], spec.get("reject_wait", False), spec.get("shared", False))
        scen = scenario(name, c, world)
        scen_file = c.root / "scenario.json"
        scen_file.write_text(json.dumps(scen, indent=1))
        shutil.copy(scen_file, c.out / "scenario.json")
        (c.out / "standin").mkdir()
        standin = subprocess.Popen([PYTHON, str(HERE / "standin_chat.py"), str(PORT), str(c.out / "standin" / "requests"), str(scen_file)],
                                   stdout=open(c.out / "standin.out", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        c.pids["standin"] = standin.pid
        time.sleep(1.0)
        env = opencode_env(c)
        prompt = "Please take the task you were given, then carry on."
        log = (c.out / "run.stderr").open("w")
        if spec["service"]:
            subprocess.run(["opencode", "service", "start"], cwd=proj, env=env, stdout=open(c.out / "service-start.txt", "w"),
                           stderr=subprocess.STDOUT, timeout=120)
            for _ in range(40):
                st = subprocess.run(["opencode", "service", "status"], cwd=proj, env=env, capture_output=True, text=True)
                (c.out / "service-status.txt").write_text(st.stdout + st.stderr)
                if st.returncode == 0 and "running" in (st.stdout + st.stderr).lower():
                    break
                time.sleep(1)
            cmd = ["opencode", "run", "--format", "json", "--auto", "-m", "standin/standin", prompt]
        else:
            cmd = ["opencode", "run", "--standalone", "--format", "json", "--print-logs", "--log-level", "debug", "--auto",
                   "-m", "standin/standin", prompt]
        oc = subprocess.Popen(cmd, cwd=proj, env=env, stdin=subprocess.DEVNULL, stdout=open(c.out / "run.jsonl", "w"), stderr=log,
                              start_new_session=True)
        c.pids["opencode_run"] = oc.pid
        c.mark("opencode run started", service=spec["service"])
        t_sign = None
        if spec["mid"]:  # the helper is between two steps (the stand-in holds its second reply): sign version 2 now
            held = wait_for(lambda: any(a.get("holding") for a in arrivals(c)), 180)
            result["held"] = held
            if held:
                time.sleep(0.5)
                c.mark("helper is mid-task (second reply held); signing version 2")
                outcome = sign(world, second())
                t_sign = c.mark("version 2 accepted", outcome=outcome.get("outcome"))
                (c.root / "hold-v2").write_text("go")
                result["signed_at"] = t_sign
        try:
            oc.wait(timeout=300)
        except subprocess.TimeoutExpired:
            result["opencode_run_timeout"] = True
        c.mark("opencode run ended", code=oc.returncode)
        if name == "oldkit":  # a checkout with no `wait`: no waiter starts and nothing reaches the model
            time.sleep(SETTLE)
            n_before = len([a for a in arrivals(c) if a.get("reply")])
            result["requests_before_signing"] = n_before
            result["waiters_before"] = waiters()
            sign(world, third())
            c.mark("version 3 accepted; looking for any request for 30 s")
            result["woke_without_keystroke"] = wait_for(lambda: len([a for a in arrivals(c) if a.get("reply")]) > n_before, 30)
            result["waiters_after"] = waiters()
            result["requests_after"] = len([a for a in arrivals(c) if a.get("reply")])
            time.sleep(3)
        elif name in ("wake", "child"):
            armed = wait_for(lambda: bool(waiters()), 60)
            result["waiter_armed"] = armed
            result["waiters_before"] = waiters()
            c.mark("waiter armed" if armed else "NO waiter process", waiters=result["waiters_before"])
            time.sleep(SETTLE)
            n_before = len([a for a in arrivals(c) if a.get("reply")])
            result["requests_before_signing"] = n_before
            sign_start = c.mark("signing version 3" if name == "wake" else "signing version 2")
            outcome = sign(world, third() if name == "wake" else second())
            t_sign = c.mark("version accepted", outcome=outcome.get("outcome"))
            woke = wait_for(lambda: len([a for a in arrivals(c) if a.get("reply")]) > n_before, WAKE_WAIT)
            result["woke_without_keystroke"] = woke
            if woke:
                req = [a for a in arrivals(c) if a.get("reply")][n_before]
                result["seconds_from_accepted_signature_to_request"] = round(req["t"] - t_sign, 2)
                result["seconds_from_signing_start_to_request"] = round(req["t"] - sign_start, 2)
                c.mark("stand-in got a new request", n=req["n"])
            time.sleep(12)
        else:
            time.sleep(3)
        result["graph"] = graph(world.laptop)
        (c.out / "graph.json").write_text(json.dumps(result["graph"], indent=1, default=str))
        judge(name, c, world, proj, result, t_sign)
        return result
    except BaseException as e:  # noqa: BLE001
        result["error"] = repr(e)
        raise
    finally:
        try:
            if spec["service"] and env is not None:
                subprocess.run(["opencode", "service", "stop"], cwd=proj, env=env, capture_output=True, timeout=60)
        except Exception:  # noqa: BLE001
            pass
        for nm in ("opencode_run", "standin", "up"):
            pid = c.pids.get(nm)
            if pid and alive(pid):
                try:
                    os.killpg(pid, signal.SIGTERM)
                except OSError:
                    pass
        time.sleep(1)
        for pid in c.pids.values():
            if alive(pid):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except OSError:
                    pass
        if proj:
            (c.out / "project-files.txt").write_text(subprocess.run(
                "find . -path ./.git -prune -o -type f -print | grep -v node_modules | sort; echo; git status --short",
                shell=True, cwd=proj, capture_output=True, text=True).stdout)
            for f in (proj / ".git").glob("relate-kit.env"):
                shutil.copy(f, c.out / "relate-kit-after.env")
        home = c.root / "home"
        for f in home.glob(".local/share/opencode/log/*"):
            if f.is_file():
                shutil.copy(f, c.out / f"opencode-{f.name}")
        result["hook_calls"] = hook_calls(c)
        (c.out / "result.json").write_text(json.dumps(result, indent=1, default=str))


def judge(name, c: Case, world, proj, result, t_sign):
    g = result["graph"]
    reqs = model_requests(c)
    calls = hook_calls(c)
    mr = {k: v[0] for k, v in reqs.items()}
    result["model_requests"] = mr
    ok = {}
    first_req = reqs.get(1)
    if first_req:
        user = first_user_text(first_req[1])
        parts = user.split("\n\n", 1)
        facts = parts[1] if len(parts) > 1 else ""
        result["session_start_facts_first_line"] = facts.splitlines()[0] if facts else None
        result["session_start_facts_names_claim"] = "gatekeeper.hooks claim" in facts
    ok["agent_recorded"] = bool(g["agents"]) and not isinstance(g["agents"], dict)
    ok["claim_made_a_work"] = bool(g["took"]) and not isinstance(g["took"], dict)
    if name in ("tell", "sayback", "worktree"):
        r3 = reqs.get(3)
        if r3:
            body = whole(r3[1])
            result["request_after_next_tool_call"] = {"n": r3[0], "carries_version_2": V2_WORDS in body,
                                                      "last_tool_result": last_tool_text(r3[1])[:3000]}
            earlier = [whole(reqs[k][1]) for k in (1, 2) if k in reqs]
            ok["version_2_not_before"] = all(V2_WORDS not in e for e in earlier)
            ok["version_2_facts_in_next_request"] = V2_WORDS in body
        ok["claim_command_in_start_facts"] = bool(result.get("session_start_facts_names_claim"))
        ok["heard_version_2"] = any(r["version"] == V2 for r in g["heard"])
    if name == "worktree":
        # the plugin was found through the new folder's own committed file, and the kit through the git common folder
        calls_run = [x for x in calls if x["kind"] == "run"]
        main = c.root / "project"
        ok["plugin_committed_in_the_new_folder"] = bool(git("ls-files", ".opencode/plugins/relate.ts", cwd=proj).strip())
        ok["kit_file_in_the_git_common_folder"] = (main / ".git" / "relate-kit.env").is_file() and not (proj / "relate-kit.env").exists()
        ok["new_folder_is_a_worktree_not_the_main_folder"] = (proj / ".git").is_file() and proj != main
        starts = [x for x in calls_run if x["event"] == "SessionStart"]
        ok["hook_calls_ran_in_the_new_folder"] = bool(starts) and all(str(proj) in (rd_in(c, x) or "") for x in starts)
        ok["session_registered_in_the_new_folder"] = bool(g["sessions"]) and not isinstance(g["sessions"], dict)
        ok["no_state_folder_in_main_status"] = "relate-hooks" not in git("status", "--porcelain", "--untracked-files=all", cwd=main)
        result["found_via"] = {"plugin": str(proj / ".opencode/plugins/relate.ts"), "kit": str(main / ".git" / "relate-kit.env"),
                               "agent_names": [a["name"] for a in g["agents"]] if not isinstance(g["agents"], dict) else None}
    if name == "sayback":
        ok["say_back_command_in_facts"] = "gatekeeper.hooks say-back" in whole(reqs[3][1]) if 3 in reqs else False
        ok["said_back_in_graph"] = any(r["version"] == V2 for r in g["said_back"])
        agents = {r["id"] for r in g["agents"]}
        ok["said_back_linked_from_agent"] = bool(g["said_back"]) and all(r["agent"] in agents for r in g["said_back"])
        ok["decided_in_graph"] = bool(g["decided"])
        ok["decided_linked_from_agent"] = bool(g["decided"]) and all(r["agent"] in agents for r in g["decided"])
        ok["decided_about_work"] = bool(g["decided_about"])
    if name == "stop":
        denies = [x for x in calls if x["kind"] == "run" and x["event"] == "PreToolUse" and '"deny"' in (x["stdout"] or "")]
        result["pre_tool_denials"] = [{"tool": x["tool"], "stdout": x["stdout"]} for x in denies]
        ok["a_pre_tool_call_was_denied"] = bool(denies)
        ok["tool_did_not_run"] = not (proj / "ran.txt").exists()
        reason = None
        if denies:
            try:
                reason = json.loads(denies[-1]["stdout"])["hookSpecificOutput"]["permissionDecisionReason"]
            except Exception:  # noqa: BLE001
                m = re.search(r'"permissionDecisionReason"\s*:\s*("(?:[^"\\]|\\.)*")', denies[-1]["stdout"])
                reason = json.loads(m.group(1)) if m else None
        result["denial_reason"] = reason
        r3 = reqs.get(3)
        result["request_after_refusal"] = {"n": r3[0], "last_tool_result": last_tool_text(r3[1])[:3000]} if r3 else None
        # the tool result is OpenCode's error wrapper (JSON) holding the reason, so compare the decoded message
        # (a raw substring test of the request body fails on any quote mark in the reason)
        seen = last_tool_text(r3[1]) if r3 else ""
        try:
            seen = json.loads(seen)["error"]["message"]
        except Exception:  # noqa: BLE001
            pass
        ok["reason_reached_the_model"] = bool(reason and r3 and reason in seen)
        ok["no_post_tool_for_refused_call"] = not any(x["event"] == "PostToolUse" and x["tool"] == "Bash" and x["start"] > (t_sign or 0)
                                                    for x in calls if x["kind"] == "run")
    if name == "wake":
        ok["waiter_armed"] = bool(result.get("waiter_armed"))
        ok["woke_without_keystroke"] = bool(result.get("woke_without_keystroke"))
        waits = [x for x in calls if x["kind"] == "wait"]
        result["wait_calls"] = [{k: x[k] for k in ("file", "start", "end", "exit", "stderr")} for x in waits]
        ok["a_waiter_exited_2"] = any(x["exit"] == "2" for x in waits) or any(WAKE_READ_WORDS in (x["stderr"] or "") for x in waits)
        r3 = reqs.get(3)
        if r3:
            body = whole(r3[1])
            result["wake_request"] = {"n": r3[0], "carries_version_3": V3_WORDS in body, "ending_WAKE_READ": hooks.WAKE_READ in body,
                                      "ending_WAKE_QUIET": hooks.WAKE_QUIET in body, "last_user_text_end": last_user_text(r3[1])[-700:]}
            ok["version_3_facts_in_wake_request"] = V3_WORDS in body
            ok["wake_request_ends_WAKE_READ"] = hooks.WAKE_READ in body
        ok["heard_version_3"] = any(r["version"] == V3 for r in g["heard"])
        ok["heard_version_2"] = any(r["version"] == V2 for r in g["heard"])
    if name == "child":
        ids = {x["session"] for x in calls if x["kind"] == "run" and x.get("parent")}
        parents = {x["parent"] for x in calls if x["kind"] == "run" and x.get("parent")}
        result["child_sessions"], result["parent_sessions"] = sorted(ids), sorted(parents)
        ok["a_child_was_seen"] = len(ids) == 1 and len(parents) == 1
        child, parent = (sorted(ids) or [""])[0], (sorted(parents) or [""])[0]
        waits = [x for x in calls if x["kind"] == "wait" and "--help" not in x["argv"]]  # the plugin's own `wait --help` question is not a waiter
        result["wait_calls"] = [{k: x[k] for k in ("file", "session", "parent", "start", "end", "exit")} for x in waits]
        ok["no_waiter_for_the_child"] = bool(child) and not any(x["session"] == child for x in waits)
        ok["waiters_only_for_the_parent"] = bool(waits) and all(x["session"] == parent for x in waits)
        agents = g["agents"] if not isinstance(g["agents"], dict) else []
        result["agents"] = agents
        # a child's own start gives the hook program a helper of its own under the parent (`project PARENT (CHILD6)`, by design in
        # `hooks.py`); what must not exist is a top-level Agent named after the child (what a waiter made) or a claude-code one
        result["child_inner_helper_agents"] = [a["name"] for a in agents if "(" in (a["name"] or "")]
        ok["no_top_level_agent_named_after_the_child"] = bool(child) and not any(child[-8:] in (a["name"] or "") and "(" not in a["name"] for a in agents)
        ok["no_claude_code_agent"] = bool(agents) and all(a["tool"] == hooks.OPENCODE_TOOL for a in agents)
        sess = g["sessions"] if not isinstance(g["sessions"], dict) else []
        parent_agent = sess[0]["agent"] if len(sess) == 1 else None
        ok["claim_under_the_parents_helper"] = bool(parent) and parent_agent is not None and sess[0]["session"] == parent
        ok["work_taken_by_the_parents_helper"] = (bool(g["took"]) and not isinstance(g["took"], dict) and any(r["agent"] == parent_agent for r in g["took"])
                                                  and len({r["work"] for r in g["took"]}) == 1)  # the child's helper takes the same work (`hooks.py`: an inner helper shares its parent's)
        ok["child_claim_ran"] = any(x["session"] == child and x["tool"] == "Bash" and "gatekeeper.hooks claim" in (rd_in(c, x) or "") for x in calls if x["kind"] == "run")
        n_pre = result.get("requests_before_signing") or 0
        pre = [whole(reqs[k][1]) for k in sorted(reqs) if k <= n_pre]
        ok["child_never_prompted_before_version_2"] = bool(pre) and not any(m in body for body in pre for m in WAKE_MARKS + (WAKE_READ_WORDS,))
        ok["parent_woken_without_keystroke"] = bool(result.get("woke_without_keystroke"))
        rw = reqs.get(n_pre + 1)
        ok["wake_request_carries_version_2"] = bool(rw) and V2_WORDS in whole(rw[1]) and hooks.WAKE_READ in whole(rw[1])
        ok["heard_version_2"] = any(r["version"] == V2 for r in g["heard"])
    if name == "oldkit":
        probes = [x for x in calls if x["kind"] == "wait"]
        result["wait_calls"] = [{k: x[k] for k in ("file", "argv", "session", "exit", "stderr")} for x in probes]
        ok["checkout_asked_about_wait"] = bool(probes) and all("--help" in x["argv"] for x in probes)
        ok["no_waiter_started"] = not result.get("waiters_before") and not result.get("waiters_after") and all("--help" in x["argv"] for x in probes)
        ok["nothing_sent_to_the_model"] = not result.get("woke_without_keystroke") and result.get("requests_after") == result.get("requests_before_signing") == 2
        ok["no_usage_text_sent"] = not any("invalid choice" in whole(b) for _, b in requests_of(c))
    if name == "files":
        paths = {r["path"] for r in g["changed"]} if not isinstance(g["changed"], dict) else set()
        result["files_recorded"] = sorted(paths)
        ok["write_tool_file_recorded"] = "made-by-write.txt" in paths
        ok["bash_file_recorded"] = "made-by-bash.txt" in paths
        ok["both_under_the_work"] = bool(g["took"]) and {r["work"] for r in g["changed"]} <= {r["work"] for r in g["took"]}
    if name == "record":
        # only what the model was told (system, user and tool-result messages), not its own tool-call arguments:
        # the stand-in's own `claim` command appears in the requests that follow it
        allbodies = " ".join(texts(m.get("content")) for v in reqs.values() for m in v[1].get("messages", [])
                             if m.get("role") in ("system", "user", "tool"))
        ok["nothing_told"] = V2_WORDS not in allbodies and "gatekeeper.hooks claim" not in allbodies and "All-Nighter" not in allbodies
        denies = [x for x in calls if x["kind"] == "run" and '"deny"' in (x["stdout"] or "")]
        ok["nothing_refused"] = not denies and (proj / "made-after-v2.txt").exists()
        outs = [x for x in calls if x["kind"] == "run" and (x["stdout"] or "").strip()]
        result["hook_calls_with_output"] = [{"event": x["event"], "tool": x["tool"], "stdout": x["stdout"][:300]} for x in outs]
        ok["hook_programs_said_nothing"] = not outs
        paths = {r["path"] for r in g["changed"]} if not isinstance(g["changed"], dict) else set()
        result["files_recorded"] = sorted(paths)
        ok["file_recorded"] = "made-after-v2.txt" in paths
        ok["no_heard_in_record_mode"] = not g["heard"]
    result["checks"] = ok
    result["pass"] = all(ok.values())
    c.mark("checks", **{k: v for k, v in ok.items()})


WAKE_READ_WORDS = "This came while you were idle"


def rd_in(c: Case, call):
    f = c.out / "hook-calls" / (call["file"] + ".stdin")
    return f.read_text(errors="replace") if f.exists() else None


def last_user_text(body):
    for m in reversed(body.get("messages", [])):
        if m.get("role") == "user":
            return texts(m.get("content"))
    return ""


def main():
    case, out = sys.argv[1], Path(sys.argv[2])
    names = CASES if case == "all" else (case,)
    allr = {}
    for n in names:
        try:
            allr[n] = run_case(n, out)
        except BaseException as e:  # noqa: BLE001
            allr[n] = {"case": n, "error": repr(e)}
            print(f"[{n}] FAILED: {e!r}", flush=True)
    (out / "summary.json").write_text(json.dumps(allr, indent=1, default=str))
    for n, r in allr.items():
        print(n, "PASS" if r.get("pass") else "FAIL", json.dumps(r.get("checks", r.get("error")), default=str), flush=True)


if __name__ == "__main__":
    main()
