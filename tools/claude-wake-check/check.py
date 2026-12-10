"""The Claude Code wake check, run inside the Modal container (modal_app.py), never on the laptop.

    check.py CASE OUT_DIR        CASE: prompt-idle | start-idle | stop-mode | wake-off | all
                                       | worktree | cc-worktree | cc-worktree-unpushed
                                       | cc-worktree-branch

Does an idle, interactive Claude Code hear a signed change without a keystroke, through the waiting hook of the switch
`wake` (`python -m gatekeeper.hooks wait`, `asyncRewake`)? The model is `standin_anthropic.py`; no key, no model use.
Each case: a throwaway git project, a fresh world (owner key without a passphrase, slips, `up`, version 1 signed), the
shared hooks installed (`hooks install --shared`), Claude Code in a pseudo-terminal (`tools/codex-check/pty_drive.py`),
then version 2 signed while the session sits idle. Saved to OUT_DIR/CASE/: the stand-in's request bodies, the timeline,
the session's hook state, screen dumps at each step, the installed settings, `up`'s log, and result.json.

The four worktree cases (`all` does not run them) start Claude Code in a working folder made AFTER the shared install:
`worktree` (`git worktree add` on a new branch), `cc-worktree` (Claude Code's own `claude --worktree NAME`, project with a
local bare `origin` that has the shared-files commit) and `cc-worktree-unpushed` (the same with the shared-files commit
only local: a finding, printed as INFO) and `cc-worktree-branch` (the person is on branch `clipboard-feature`, whose
shared-files commit is pushed to `origin/clipboard-feature`, while `origin/main` has no shared files: a finding, INFO).
The session in the new folder must hear version 2 (the graph's `Heard` for that
session's Agent, and the text in the request the stand-in got).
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
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests"), str(HERE)]
os.environ["DO_NOT_TRACK"] = "1"

from gatekeeper import client, hooks, sorting  # noqa: E402
from gatekeeper import keys  # noqa: E402
from gatekeeper.copy import Copy, install_slip  # noqa: E402
from gatekeeper.pagedata import ReadOnlyConnection  # noqa: E402
from test_changes import World, first, second, b64, L, JONATHAN  # noqa: E402
import standin_anthropic as sa  # noqa: E402

PYTHON = sys.executable
CHOICE, TITLE = "choice-laptop-copyalerts", "alert sounds"
V2 = "version-laptop-v2"
FAKE_KEY = "sk-ant-api03-standin-0000000000000000000000000000000000000000000000-FAKEFAKE"
CASES = ("prompt-idle", "start-idle", "stop-mode", "wake-off")
WORKTREE_CASES = ("worktree", "cc-worktree", "cc-worktree-unpushed", "cc-worktree-branch")
SHORT_WAIT_CASES = ("cc-worktree-unpushed", "cc-worktree-branch")   # hooks may be absent: wait less
FEATURE_BRANCH = "clipboard-feature"
WT_NAME = "later-helper"
SETTLE = 8            # seconds an idle session sits before version 2 is signed
WAKE_WAIT = 150       # seconds to wait for a request that no keystroke caused
NO_WAKE_WAIT = 45     # the same wait when nothing should wake (more than 8 looks of the waiter)


class Case:
    def __init__(self, name, out_root):
        self.name = name
        self.out = out_root / name
        self.out.mkdir(parents=True, exist_ok=True)
        self.root = Path(f"/tmp/wake-{name}")
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True)
        self.timeline = []
        self.pids = {}
        self.keys_sent = []   # (epoch, label): every keystroke the driver sent
        self.t0 = time.time()

    def mark(self, what, **more):
        t = time.time()
        row = {"t": t, "clock": time.strftime("%H:%M:%S", time.localtime(t)), "plus": round(t - self.t0, 1), "what": what, **more}
        self.timeline.append(row)
        print(f"[{self.name} +{row['plus']}s] {what} {more or ''}", flush=True)
        (self.out / "timeline.json").write_text(json.dumps(self.timeline, indent=1))
        return t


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


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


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


def heard(laptop):
    return sorted((r["a"], r["v"]) for r in rows(
        laptop, "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(v:Version) RETURN a.id AS a, v.id AS v"))


def build_world(c: Case, mode: str, switches: str):
    proj = c.root / "proj"
    proj.mkdir()
    git("init", "-q", "-b", "main", cwd=proj)
    (proj / "README.md").write_text("a throwaway project\n")
    git("add", ".", cwd=proj)
    git("commit", "-qm", "one", cwd=proj)
    (c.root / "world").mkdir()
    world = World(c.root / "world")
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    world.close_all()
    home = c.root / "home"
    home.mkdir()
    env = {**os.environ, "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "RELATE_NO_BROWSER": "1", "HOME": str(home)}
    env.pop("RELATE_SWITCHES_ON", None)
    if switches:
        env["RELATE_SWITCHES_ON"] = switches
    c.env = env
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
    inst = subprocess.run([PYTHON, "-m", "gatekeeper.hooks", "install", str(proj), "--copy", str(world.laptop),
                           "--person", JONATHAN, "--mode", mode, "--shared"], capture_output=True, text=True, env=env)
    (c.out / "install.txt").write_text(inst.stdout + inst.stderr)
    if inst.returncode:
        raise SystemExit(f"install failed: {inst.stdout} {inst.stderr}")
    c.mark("world made, up running, version 1 signed, hooks installed", mode=mode, switches=switches)
    return world, proj


def settings_report(c: Case, proj: Path, wake_on: bool) -> dict:
    path = proj / ".claude" / "settings.json"
    shutil.copy(path, c.out / "installed-settings.json")
    data = json.loads(path.read_text())
    events = sorted(data.get("hooks", {}))
    waits = []
    for ev, groups in data.get("hooks", {}).items():
        for g in groups:
            for h in g.get("hooks", []):
                if hooks.is_wait(h) or str(h.get("command", "")).endswith(" wait"):
                    waits.append({"event": ev, "asyncRewake": h.get("asyncRewake"), "timeout": h.get("timeout"), "command": h.get("command")})
    for extra in (".claude/settings.local.json",):
        if (proj / extra).exists():
            shutil.copy(proj / extra, c.out / "installed-settings.local.json")
    kit = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=proj, capture_output=True, text=True).stdout.strip()
    kit_file = (proj / kit / "relate-kit.env")
    if kit_file.exists():
        shutil.copy(kit_file, c.out / "relate-kit.env")
    rep = {"events": events, "has_Stop": "Stop" in events, "waiting_entries": waits}
    if wake_on:
        rep["ok"] = ("Stop" in events and sorted(w["event"] for w in waits) == ["SessionStart", "Stop"]
                     and all(w["asyncRewake"] is True and w["timeout"] == 21600 for w in waits))
    else:
        rep["ok"] = "Stop" not in events and not waits
    sw = c.root / "world" / "laptop" / "switches-on.json"
    rep["switches_on_file"] = sw.read_text() if sw.exists() else None
    c.mark("installed settings checked", **{k: rep[k] for k in ("events", "ok")})
    return rep


def claude_files(c: Case, proj: Path, also=()) -> dict:
    cfg = c.root / "claude-config"
    cfg.mkdir()
    (cfg / ".claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "lastOnboardingVersion": "2.1.314", "theme": "dark", "numStartups": 20,
        "autoUpdates": False, "hasSeenTasksHint": True, "shiftEnterKeyBindingInstalled": True,
        "customApiKeyResponses": {"approved": [FAKE_KEY[-20:]], "rejected": []},
        "projects": {str(p): {"allowedTools": [], "hasTrustDialogAccepted": True,
                              "hasCompletedProjectOnboarding": True, "projectOnboardingSeenCount": 5} for p in (proj, *also)}}))
    (cfg / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash"]}}))
    return {**c.env, "CLAUDE_CONFIG_DIR": str(cfg), "ANTHROPIC_API_KEY": FAKE_KEY,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1", "TERM": "xterm-256color",
            "PYTHONPATH": "/opt/pyte"}


def screen(ctrl: Path) -> str:
    try:
        return (ctrl / "screen.txt").read_text(errors="replace")
    except OSError:
        return ""


def drive(c: Case, ctrl: Path, *lines: str):
    with open(ctrl / "cmd", "a") as f:
        for line in lines:
            f.write(line + "\n")
            if line.startswith("send "):
                c.keys_sent.append({"t": time.time(), "send": line[:80]})


def snap(c: Case, ctrl: Path, name: str):
    drive(c, ctrl, "snap " + name)
    time.sleep(1.0)
    src = ctrl / "snaps" / f"{name}.txt"
    if src.exists():
        shutil.copy(src, c.out / f"screen-{name}.txt")


def wait_for(cond, seconds, step=0.5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def state_files(proj: Path):
    d = proj / ".claude" / "relate-hooks"
    return sorted(f for f in d.glob("*.json")) if d.is_dir() else []


def dump_state(c: Case, proj: Path, label: str):
    for f in state_files(proj):
        shutil.copy(f, c.out / f"state-{label}-{f.name}")


def session_state(proj: Path) -> dict:
    for f in state_files(proj):
        try:
            d = json.loads(f.read_text())
            if "session_id" in d:
                return d
        except (OSError, ValueError):
            pass
    return {}


def main_requests(si):
    return [e for e in list(si.events) if e["main"]]


def run_case(name: str, out_root: Path) -> dict:
    c = Case(name, out_root)
    mode = "stop" if name == "stop-mode" else "tell"
    wake_on = name != "wake-off"
    result = {"case": name, "mode": mode, "wake_switch": "on" if wake_on else "off"}
    si = drv = None
    try:
        world, proj = build_world(c, mode, "wake" if wake_on else "")
        result["settings"] = settings_report(c, proj, wake_on)
        claim = hooks.claim_command(world.laptop).replace("PART_ID", CHOICE).replace("task title", TITLE)
        si = sa.StandIn(0, c.out / "standin", claim)
        env = claude_files(c, proj)
        env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{si.port}"
        ctrl = c.root / "pty"
        cmd = ["claude", "--permission-mode", "default", "--debug-file", str(c.out / "claude-debug.log")]
        drv = subprocess.Popen([PYTHON, str(REPO / "tools" / "codex-check" / "pty_drive.py"), str(ctrl), "--", *cmd],
                               env=env, cwd=proj, stdin=subprocess.DEVNULL, stdout=open(c.out / "pty-driver.log", "w"),
                               stderr=subprocess.STDOUT, start_new_session=True)
        c.pids["pty_drive"] = drv.pid
        c.mark("claude started in the pseudo-terminal", stand_in_port=si.port)
        ready = wait_for(lambda: any(w in screen(ctrl) for w in ("? for shortcuts", "Try \"", "❯")), 90)
        time.sleep(3)
        snap(c, ctrl, "01-start")
        result["input_ready"] = ready
        if not ready:
            result["stopped"] = "Claude Code never showed its input line (see screen-01-start.txt)"
            return result
        if name != "start-idle":
            prompt = f"{sa.TASK_MARK}: record your task with the command you were given, then reply ready."
            drive(c, ctrl, "send " + json.dumps(prompt))
            time.sleep(2)
            drive(c, ctrl, "send " + json.dumps("\r"))
            c.mark("prompt sent")
            wait_for(lambda: any(e["answered"] == "text after tool result" for e in si.events), 90)
            result["claimed"] = bool(rows(world.laptop, "MATCH (w:Work) RETURN w.id AS id"))
        # idle: the waiter is armed
        armed = wait_for(lambda: bool(waiters()), 60)
        result["waiter_armed"] = armed
        before = waiters()
        result["waiters_before"] = before
        c.mark("waiter armed" if armed else "NO waiter process", waiters=before)
        time.sleep(SETTLE)
        snap(c, ctrl, "02-idle")
        dump_state(c, proj, "idle")
        main_before = len(main_requests(si))
        sign_start = c.mark("signing version 2")
        outcome = sign(world, second())
        sign_done = c.mark("version 2 accepted", outcome=outcome.get("outcome"))
        keys_before = len(c.keys_sent)
        patience = WAKE_WAIT if wake_on else NO_WAKE_WAIT
        woke = wait_for(lambda: len(main_requests(si)) > main_before, patience, 0.25)
        result["woke_without_keystroke"] = woke
        result["keystrokes_between_sign_and_request"] = len(c.keys_sent) - keys_before
        if woke:
            req = main_requests(si)[main_before]
            result["seconds_from_accepted_signature_to_request"] = round(req["t"] - sign_done, 2)
            result["seconds_from_signing_start_to_request"] = round(req["t"] - sign_start, 2)
            result["request"] = {k: req[k] for k in ("n", "clock", "wake", "wake_ending", "answered", "last_user_text")}
            c.mark("stand-in got a new request", **{k: req[k] for k in ("n", "wake", "wake_ending")})
            body = json.loads((c.out / "standin" / "requests" / f"{req['n']:03d}.json").read_text())["body"]
            whole = json.dumps(body)
            result["request_carries"] = {
                "version_2_sentence": "You paste earlier copies from the keyboard" in whole,
                "WAKE_READ": sa.WAKE_READ in whole, "WAKE_QUIET": sa.WAKE_QUIET in whole,
                "say_back_command": "say-back" in whole and V2 in whole}
        else:
            c.mark("no new request from the stand-in", waited=patience)
        snap(c, ctrl, "03-after-sign")
        time.sleep(12 if woke else 3)  # the woken turn ends; its Stop is the next hook
        snap(c, ctrl, "04-settled")
        dump_state(c, proj, "after")
        result["heard_after"] = heard(world.laptop)
        result["heard_version_2"] = any(v == V2 for _, v in result["heard_after"])
        after = waiters()
        result["waiters_after"] = after
        result["first_waiter_gone"] = all(not alive(w["pid"]) for w in before) if before else None
        result["state_after"] = {k: v for k, v in session_state(proj).items() if k in ("waiter", "woken", "told", "busy", "start_done", "agents")}
        if woke:  # a quiet spell after the wake: no second wake for the same version
            n = len(main_requests(si))
            time.sleep(20)
            result["extra_requests_in_20s_after"] = len(main_requests(si)) - n
        if name == "wake-off":  # the control: a keystroke is the helper's next moment, and it hears version 2 then
            drive(c, ctrl, "send " + json.dumps("go on"))
            time.sleep(2)
            drive(c, ctrl, "send " + json.dumps("\r"))
            c.mark("control: 'go on' typed")
            n = len(main_requests(si))
            got = wait_for(lambda: len(main_requests(si)) > n, 60)
            time.sleep(5)
            result["control_request_seen"] = got
            if got:
                req = main_requests(si)[n]
                body = json.loads((c.out / "standin" / "requests" / f"{req['n']:03d}.json").read_text())["body"]
                result["control_request_carries_version_2"] = "You paste earlier copies from the keyboard" in json.dumps(body)
            snap(c, ctrl, "05-control")
            result["heard_after_control"] = heard(world.laptop)
        return result
    finally:
        result["keystrokes"] = c.keys_sent
        result["requests_total"] = len(si.events) if si else 0
        result["requests"] = list(si.events) if si else []
        try:
            if drv:
                drive(c, ctrl, "quit")
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
        if si:
            si.close()
        for nm, pid in c.pids.items():
            if alive(pid):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        time.sleep(1)
        for pid in c.pids.values():
            if alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        (c.out / "result.json").write_text(json.dumps(result, indent=1, default=str))
        for src, dst in ((c.root / "up.log", None),):
            pass


def session_agent_heard(laptop, folder: Path):
    """The Agent of the session that ran in FOLDER (its name ends with the first 8 letters of the session id) and what it heard."""
    sid = session_state(folder).get("session_id", "")
    found = rows(laptop, "MATCH (a:Agent) RETURN a.id AS id, a.name AS name")
    mine = [r for r in found if sid and r["name"].endswith(sid[:8])]
    got = rows(laptop, "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(v:Version) RETURN a.id AS a, v.id AS v")
    return {"session_id": sid, "agents": found, "session_agents": mine,
            "heard": sorted(r["v"] for r in got if any(r["a"] == m["id"] for m in mine))}


def worktrees_of(proj: Path):
    out = git("worktree", "list", "--porcelain", cwd=proj)
    found, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                found.append(cur)
            cur = {}
        else:
            k, _, v = line.partition(" ")
            cur[k] = v
    return [w for w in found if Path(w["worktree"]).resolve() != proj.resolve()]


def run_worktree_case(name: str, out_root: Path) -> dict:
    """worktree | cc-worktree | cc-worktree-unpushed | cc-worktree-branch: the session runs in a working folder made after the shared install."""
    c = Case(name, out_root)
    result = {"case": name, "mode": "tell", "wake_switch": "on"}
    si = drv = None
    try:
        world, proj = build_world(c, "tell", "wake")
        result["settings"] = settings_report(c, proj, True)
        shared = [".relate-hook", ".claude/settings.json"]
        facts = result["git"] = {}
        if name == "worktree":
            git("add", *shared, cwd=proj)
            git("commit", "-qm", "the shared hook files", cwd=proj)
            wt = c.root / WT_NAME
            git("worktree", "add", "-q", "-b", WT_NAME, str(wt), cwd=proj)
            c.mark("shared files committed, git worktree add made the new folder", path=str(wt))
        else:
            origin = c.root / "origin.git"
            git("init", "-q", "--bare", "-b", "main", str(origin), cwd=c.root)
            git("remote", "add", "origin", str(origin), cwd=proj)
            git("push", "-q", "-u", "origin", "main", cwd=proj)  # commit one only: the shared files are not committed yet
            git("remote", "set-head", "origin", "main", cwd=proj)
            if name == "cc-worktree-branch":   # origin/main stays without the shared files; the feature branch is pushed
                git("checkout", "-q", "-b", FEATURE_BRANCH, cwd=proj)
            git("add", *shared, cwd=proj)
            git("commit", "-qm", "the shared hook files", cwd=proj)
            if name == "cc-worktree":
                git("push", "-q", "origin", "main", cwd=proj)
            elif name == "cc-worktree-branch":
                git("push", "-q", "-u", "origin", FEATURE_BRANCH, cwd=proj)
                facts["origin_feature_branch"] = git("rev-parse", f"origin/{FEATURE_BRANCH}", cwd=proj).strip()
                facts["upstream"] = git("rev-parse", "--abbrev-ref", "@{upstream}", cwd=proj).strip()
            facts["local_head"] = git("rev-parse", "HEAD", cwd=proj).strip()
            facts["origin_head"] = git("rev-parse", "origin/HEAD", cwd=proj).strip()
            facts["origin_head_names"] = git("symbolic-ref", "refs/remotes/origin/HEAD", cwd=proj).strip()
            facts["bare_origin_main"] = git("rev-parse", "main", cwd=origin).strip()
            wt = proj / ".claude" / "worktrees" / WT_NAME  # where Claude Code puts it (checked below)
            c.mark("origin made; shared-files commit " + {"cc-worktree": "pushed", "cc-worktree-branch": f"pushed to origin/{FEATURE_BRANCH}"}.get(name, "kept local"), **facts)
        claim = hooks.claim_command(world.laptop).replace("PART_ID", CHOICE).replace("task title", TITLE)
        si = sa.StandIn(0, c.out / "standin", claim)
        env = claude_files(c, proj, also=(wt,))
        env["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{si.port}"
        ctrl = c.root / "pty"
        cmd = ["claude", "--permission-mode", "default", "--debug-file", str(c.out / "claude-debug.log")]
        if name != "worktree":
            cmd += ["--worktree", WT_NAME]
        drv = subprocess.Popen([PYTHON, str(REPO / "tools" / "codex-check" / "pty_drive.py"), str(ctrl), "--", *cmd],
                               env=env, cwd=proj if name != "worktree" else wt, stdin=subprocess.DEVNULL,
                               stdout=open(c.out / "pty-driver.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        c.pids["pty_drive"] = drv.pid
        c.mark("claude started", stand_in_port=si.port, args=cmd[1:])
        dialogs, answered = [], []

        def ready_or_dialog():
            text = screen(ctrl)
            if any(w in text for w in ("? for shortcuts", "Try \"", "❯ ")) and "trust" not in text.lower():
                return True
            if "trust" in text.lower() and len(answered) < 3:  # a trust dialog: record it, take its first (yes) choice
                dialogs.append(text)
                (c.out / f"screen-dialog-{len(dialogs)}.txt").write_text(text)
                answered.append(time.time())
                drive(c, ctrl, "send " + json.dumps("\r"))
                time.sleep(2)
            return False
        ready = wait_for(ready_or_dialog, 90)
        time.sleep(3)
        snap(c, ctrl, "01-start")
        result["trust_dialogs_shown"] = len(dialogs)
        result["input_ready"] = ready
        if name != "worktree":
            wait_for(lambda: bool(worktrees_of(proj)), 30)
            lst = worktrees_of(proj)
            result["claude_made_worktrees"] = lst
            if lst:
                wt = Path(lst[0]["worktree"])
                facts["worktree_path"] = str(wt)
                facts["worktree_branch"] = lst[0].get("branch")
                facts["worktree_head"] = lst[0].get("HEAD") or git("rev-parse", "HEAD", cwd=wt).strip()
                facts["based_on_local_head"] = facts["worktree_head"] == facts["local_head"]
                facts["based_on_origin_head"] = facts["worktree_head"] == facts["origin_head"]
                if "origin_feature_branch" in facts:
                    facts["based_on_origin_feature_branch"] = facts["worktree_head"] == facts["origin_feature_branch"]
                facts["commits_behind_local_head"] = git("rev-list", "--count", f"{facts['worktree_head']}..{facts['local_head']}", cwd=proj).strip()
                c.mark("Claude Code made the worktree", **facts)
        facts["has_relate_hook"] = (wt / ".relate-hook").is_file()
        facts["has_shared_settings"] = (wt / ".claude" / "settings.json").is_file()
        local = wt / ".claude" / "settings.local.json"
        facts["settings_local_exists"] = local.exists()
        facts["settings_local_hook_entries"] = (len(json.loads(local.read_text() or "{}").get("hooks", {})) if local.exists() else 0)
        if not ready:
            result["stopped"] = "Claude Code never showed its input line (see screen-01-start.txt)"
            return result
        prompt = f"{sa.TASK_MARK}: record your task with the command you were given, then reply ready."
        drive(c, ctrl, "send " + json.dumps(prompt))
        time.sleep(2)
        drive(c, ctrl, "send " + json.dumps("\r"))
        c.mark("prompt sent")
        wait_for(lambda: any(e["answered"] == "text after tool result" for e in si.events), 90 if name not in SHORT_WAIT_CASES else 45)
        result["claimed"] = bool(rows(world.laptop, "MATCH (w:Work) RETURN w.id AS id"))
        armed = wait_for(lambda: bool(waiters()), 60 if name not in SHORT_WAIT_CASES else 20)
        result["waiter_armed"] = armed
        before = waiters()
        c.mark("waiter armed" if armed else "NO waiter process", waiters=before)
        time.sleep(SETTLE)
        snap(c, ctrl, "02-idle")
        dump_state(c, wt, "idle")
        result["state_dir_in_new_folder"] = bool(state_files(wt))
        main_before = len(main_requests(si))
        c.mark("signing version 2")
        outcome = sign(world, second())
        sign_done = c.mark("version 2 accepted", outcome=outcome.get("outcome"))
        woke = wait_for(lambda: len(main_requests(si)) > main_before, WAKE_WAIT if armed else 20, 0.25)
        result["woke_without_keystroke"] = woke
        if woke:
            req = main_requests(si)[main_before]
            result["seconds_from_accepted_signature_to_request"] = round(req["t"] - sign_done, 2)
            body = json.loads((c.out / "standin" / "requests" / f"{req['n']:03d}.json").read_text())["body"]
            whole = json.dumps(body)
            result["request_carries"] = {"version_2_sentence": "You paste earlier copies from the keyboard" in whole,
                                         "WAKE_READ": sa.WAKE_READ in whole, "say_back_command": "say-back" in whole and V2 in whole}
        snap(c, ctrl, "03-after-sign")
        time.sleep(12 if woke else 3)
        snap(c, ctrl, "04-settled")
        dump_state(c, wt, "after")
        result["session"] = session_agent_heard(world.laptop, wt)
        result["heard_version_2"] = V2 in result["session"]["heard"]
        result["new_folder_facts"] = facts
        reqs = sorted((c.out / "standin" / "requests").glob("*.json"))   # the session's own folder is named in what it sent
        result["session_folder_is_the_new_worktree"] = any(str(wt.resolve()) in f.read_text() or str(wt) in f.read_text() for f in reqs)
        carries = result.get("request_carries", {}).get("version_2_sentence", False)
        ok = bool(result["heard_version_2"] and carries and woke)
        if name == "worktree":
            ok = ok and facts["settings_local_hook_entries"] == 0 and facts["has_relate_hook"]
        if name == "cc-worktree":
            ok = ok and result["session_folder_is_the_new_worktree"]
        result["verdict"] = "INFO" if name in SHORT_WAIT_CASES else ("PASS" if ok else "FAIL")
        return result
    finally:
        result["requests_total"] = len(si.events) if si else 0
        result["requests"] = list(si.events) if si else []
        try:
            if drv:
                drive(c, ctrl, "quit")
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
        if si:
            si.close()
        for pid in c.pids.values():
            if alive(pid):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        time.sleep(1)
        for pid in c.pids.values():
            if alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        (c.out / "result.json").write_text(json.dumps(result, indent=1, default=str))


def main():
    case, out = sys.argv[1], Path(sys.argv[2])
    names = CASES if case == "all" else (case,)
    allr = {}
    for n in names:
        try:
            allr[n] = (run_worktree_case if n in WORKTREE_CASES else run_case)(n, out)
        except BaseException as e:  # noqa: BLE001
            allr[n] = {"case": n, "error": repr(e)}
            print(f"[{n}] FAILED: {e!r}", flush=True)
    (out / "summary.json").write_text(json.dumps(allr, indent=1, default=str))
    for n, r in allr.items():
        if n in WORKTREE_CASES:
            brief = {k: r[k] for k in ("verdict", "woke_without_keystroke", "heard_version_2", "request_carries", "trust_dialogs_shown",
                                       "session_folder_is_the_new_worktree", "new_folder_facts", "error", "stopped") if k in r}
            print(n, r.get("verdict", "FAIL"), json.dumps(brief, default=str), flush=True)
            continue
        keep = ("settings", "waiter_armed", "woke_without_keystroke", "seconds_from_accepted_signature_to_request",
                "request_carries", "heard_version_2", "first_waiter_gone", "extra_requests_in_20s_after", "error", "stopped")
        brief = {k: (r[k]["ok"] if k == "settings" and k in r else r[k]) for k in keep if k in r}
        print(n, json.dumps(brief), flush=True)


if __name__ == "__main__":
    main()
