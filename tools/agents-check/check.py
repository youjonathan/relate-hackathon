#!/usr/bin/env python3
"""Headless check of the Agents screen (`#/agents`): the real `up`, the real page server, the real screen and routes,
a stand-in Claude (no model, no login), in headless Chromium.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/agents-check/check.py [--out DIR] [--browser PATH] [--keep]

It needs Playwright in /opt/miniconda3/bin/python, `git`, and `.venv` (the repo's Python). In a new short temporary
folder it makes a throwaway world with `tools/overnight-check/world.py` (owner key, copy, `up`, one idea with two
parts signed, a git project whose tests `python3 -m unittest` runs), starts the page server on a free port from 8830
up (never 8770) with the stand-in Claude as the Claude program, and drives the screen: both parts with a Start
button, the empty line, Start on part 1 (the settings panel asks first), the three settings, the start lines, the
agent's live output, its end with the branch merged, the review beside the plan part, two running sessions on part
1 (the quiet "2 agents on this part" mark with both names), and "Pull an all-nighter"
over part 2 with no test command. One PASS or FAIL line per check and a total; exit 0 only when every line passed.
Pictures go into --out (default scratch/agents-check).

Never opens a visible browser, never reads or writes `~/.local/share/relate-hackathon/` or
`~/.config/relate-hackathon/`, never uses port 8770, never reads the real Keychain (a made-up token service).
Everything it starts is stopped by its process id (the runner of each run through `all-nighter stop`, any helper
still recorded as running after its command line is checked, the page server, `up` by its stop rule), also on
Ctrl-C. The temporary folder is removed unless --keep."""
from __future__ import annotations

import argparse
import glob
import http.client
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

PY = str(REPO / ".venv" / "bin" / "python")
PARTS = ["Add a greeting function", "Add a farewell function"]
# the notes name each part's two files in backticks, the way the stand-in `claude` reads them (world_cli.py makes them)
NOTES = {PARTS[0]: "Add a function greet(name) that returns 'Hello, <name>!' in `pantry/greeting.py`, with a "
                   "unittest in `tests/test_greeting.py`.",
         PARTS[1]: "Add a function farewell(name) that returns 'Goodbye, <name>!' in `pantry/farewell.py`, with a "
                   "unittest in `tests/test_farewell.py`."}
WORLD_CLI = HERE / "world_cli.py"
TEST_CMD = "python3 -m unittest"
STANDIN_CLAUDE = REPO / "tools" / "real-session" / "standin_claude.py"
TOKEN_SERVICE = "relate-agents-check-standin-no-such-service"
NO_TEST_LINE = "No test command"
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
FIRST_PORT = 8830

# the throwaway world has the `overnight` switch on through the environment (added to what is there), never by editing switches.json
# the check drives the Agents screen with its settings panel, so `orchestrator_decides` stays off in the world, whatever the environment says
SWITCHES_ON = ",".join([n.strip() for n in os.environ.get("RELATE_SWITCHES_ON", "").split(",") if n.strip() and n.strip() != "orchestrator_decides"] + ["overnight"])
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1", RELATE_SWITCHES_ON=SWITCHES_ON)
for _k in ("ANTHROPIC_API_KEY", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG"):
    ENV.pop(_k, None)   # a real key or the owner's folders never reach a process of this check

LINES: list[str] = []
RESULTS: list[bool] = []
PAGE = [None]
OUT = [None]
LID = [""]
STARTED: list[tuple[str, subprocess.Popen]] = []


def say(text: str = "") -> None:
    LINES.append(text)
    print(text, flush=True)


def check(ok, what) -> bool:
    """One PASS or FAIL line; a failed line also saves a picture of the page (fail-NN.png); the run goes on."""
    RESULTS.append(bool(ok))
    if ok:
        say("PASS: " + str(what)[:300])
    else:
        say("FAIL: " + str(what)[:900])
        try:
            if PAGE[0] is not None and OUT[0] is not None:
                PAGE[0].screenshot(path=str(OUT[0] / f"fail-{len(RESULTS):02d}.png"))
        except Exception:
            pass
    return bool(ok)


def norm(text) -> str:
    return " ".join(str(text).split())


def until(fn, seconds: float, every: float = 0.4):
    end = time.time() + seconds
    while time.time() < end:
        try:
            value = fn()
        except Exception:
            value = None
        if value:
            return value
        time.sleep(every)
    return None


def free_port() -> int:
    for port in range(FIRST_PORT, FIRST_PORT + 200):
        if port == 8770:
            continue
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise RuntimeError("no free port from %d up" % FIRST_PORT)


def pick_browser(given):
    if given:
        return given
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    if not builds:
        raise RuntimeError("no headless shell in " + CACHE)
    return builds[-1]


def stop_time(minutes: float) -> str:
    at = datetime.now() + timedelta(minutes=minutes)
    if at.second or at.microsecond:
        at = at.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return at.strftime("%H:%M")


def api(port: int, path: str):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    conn.putrequest("GET", path, skip_host=True)
    conn.putheader("Host", "localhost:%d" % port)
    conn.endheaders()
    resp = conn.getresponse()
    body = json.loads(resp.read().decode() or "null")
    conn.close()
    return resp.status, body


class procs:   # process ids, with the standard library only (this Python has no Relate)
    @staticmethod
    def alive(pid) -> bool:
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(state) and not state.startswith("Z")

    @staticmethod
    def command_of(pid) -> str:
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def start_process(label: str, argv: list[str], env: dict, log: Path) -> subprocess.Popen:
    proc = subprocess.Popen(argv, env=env, cwd=str(REPO), stdin=subprocess.DEVNULL, stdout=open(log, "w"),
                            stderr=subprocess.STDOUT)
    STARTED.append((label, proc))
    say(f"started {label}: process id {proc.pid}")
    return proc


# ---- stopping, by process id only -------------------------------------------------------------------------------

def run_files(home: Path) -> list[Path]:
    return sorted(p for p in (home / "overnight").glob("*") if (p / "run.json").is_file())


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stop_pid_checked(label: str, pid, must_contain: str, stopped: list[str]) -> None:
    """SIGTERM, then SIGKILL after 10 seconds, of one process id, only when its command line holds `must_contain`."""
    if not isinstance(pid, int) or pid <= 1 or not procs.alive(pid):
        return
    if must_contain not in procs.command_of(pid):
        say(f"left alone: {label} (process id {pid}) does not look like ours")
        return
    try:
        os.kill(pid, signal.SIGTERM)
        end = time.time() + 10
        while time.time() < end and procs.alive(pid):
            time.sleep(0.3)
        if procs.alive(pid):
            os.kill(pid, signal.SIGKILL)
        stopped.append(f"{label} {pid}")
    except ProcessLookupError:
        pass


def stop_runs(world: dict, stopped: list[str]) -> None:
    home, project = Path(world["home"]), Path(world["project"])
    for run in run_files(home):
        data = read_json(run / "run.json")
        if not data.get("stopped_at") and procs.alive(data.get("runner_pid")) and "gatekeeper.overnight" in procs.command_of(data.get("runner_pid")):
            try:
                subprocess.run([str(REPO / "all-nighter"), "stop", run.name, "--project", str(project), "--home", str(home)],
                               env=ENV, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
                stopped.append(f"run {run.name} (all-nighter stop)")
            except subprocess.TimeoutExpired:
                say(f"all-nighter stop of {run.name} did not answer in time")
        data = read_json(run / "run.json")
        stop_pid_checked("runner", data.get("runner_pid"), "gatekeeper.overnight", stopped)
        stop_pid_checked("caffeinate", data.get("caffeinate_pid"), "caffeinate", stopped)
        for record in sorted((run / "helpers").glob("*/record.json")):
            rec = read_json(record)
            if procs.alive(rec.get("pid")):
                stop_pid_checked("helper", rec.get("pid"), "standin_claude", stopped)


def stop_everything(world: dict | None, stopped: list[str]) -> None:
    if world is not None:
        try:
            stop_runs(world, stopped)
        except Exception as e:  # never leave the rest unstopped
            say(f"could not stop a run cleanly: {e}")
    for label, proc in reversed(STARTED):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            stopped.append(f"{label} {proc.pid}")
    if world is not None:
        try:
            path = Path(world["root"]).parent / "world.json"
            path.write_text(json.dumps(world), encoding="utf-8")
            done = subprocess.run([PY, str(WORLD_CLI), "stop", str(path)], env=ENV, capture_output=True, text=True, timeout=120)
            say((done.stdout or done.stderr).strip() or "up: stop gave no answer")
        except Exception as e:
            say(f"up: could not be stopped here: {e}")


# ---- the page --------------------------------------------------------------------------------------------------

def texts(page, selector: str) -> list[str]:
    return page.eval_on_selector_all(selector, "els => els.map(e => e.innerText)")


def part_box(title: str) -> str:
    return f'.ag-part:has(.ag-ptitle:text-is("{title}"))'


def group_box(title: str) -> str:
    return f'.ag-group:has(.ag-gt:text-is("{title}"))'


def fill_settings(page, until_text: str, cap: str, test: str | None) -> None:
    page.fill('[data-f="until"]', until_text)
    page.fill('[data-f="cap"]', cap)
    if test is not None:
        page.fill('[data-f="test"]', test)


def second_session(world: dict, session: str, part_id: str, title: str) -> str:
    """A second running session of the team on a part: the hooks' SessionStart and `claim`, through the world's
    running `up` (as tools/demo-check/demo_check.py makes its helper sessions). Returns the name the screen shows."""
    project = world["project"]
    data = {"session_id": session, "cwd": str(project), "hook_event_name": "SessionStart", "source": "startup"}
    start = subprocess.run([PY, "-m", "gatekeeper.hooks", "run", "--copy", str(world["copy"]), "--mode", "record",
                            "--person", world["person"]], input=json.dumps(data), capture_output=True, text=True,
                           cwd=str(project), env=ENV, timeout=120)
    claim = subprocess.run([PY, "-m", "gatekeeper.hooks", "claim", "--copy", str(world["copy"]), "--choice", part_id,
                            "--session", session, title], capture_output=True, text=True, cwd=str(project), env=ENV,
                           timeout=120)
    check(start.returncode == 0 and claim.returncode == 0,
          f"a second running session ({session[:8]}) claims part 1 through the hooks ({(start.stderr + claim.stdout + claim.stderr).strip()[:100]!r})")
    return f"{Path(project).name} {session[:8]}"


def drive(page, port: int, world: dict, out: Path) -> None:
    ids = world["parts"]
    base = f"http://localhost:{port}/"
    page.goto(base + "#/agents")
    seen = until(lambda: page.query_selector(".ag-part"), 30)
    titles = texts(page, ".ag-ptitle")
    buttons = texts(page, '[data-ag="start"]')
    check(seen and all(t in titles for t in PARTS) and buttons.count("Start Claude Code") == 2,
          f"both parts show, each with \"Start Claude Code\" (parts {titles}, buttons {buttons})")
    empty = norm(" ".join(texts(page, ".ag-empty")))
    check("No agents yet" in empty, f"the empty line about no agents shows ({empty!r})")
    page.screenshot(path=str(out / "agents-empty.png"))

    # Start on part 1 with no run going: the settings panel opens first
    page.click(part_box(PARTS[0]) + ' [data-ag="start"][data-program="claude"]')
    opened = until(lambda: page.query_selector(".ag-panel"), 15)
    ticked = page.eval_on_selector_all(".ag-check[data-part]", "els => els.map(e => [e.getAttribute('data-part'), e.getAttribute('aria-checked')])") if opened else []
    ticks = dict(ticked)
    button_off = bool(opened) and "off" in (page.get_attribute(".ag-panel .ag-pacts .btn.pri", "class") or "")
    check(opened and ticks.get(ids[PARTS[0]]) == "true" and ticks.get(ids[PARTS[1]]) == "false" and button_off,
          f"Start on part 1 opens the settings panel with part 1 ticked (and part 2 not) and the Start button off (ticks {ticks}, off {button_off})")

    until_text = stop_time(10)
    fill_settings(page, until_text, "1", TEST_CMD)
    time.sleep(0.5)
    button_on = "off" not in (page.get_attribute(".ag-panel .ag-pacts .btn.pri", "class") or "off")
    check(button_on, f"after the stop time {until_text}, the cap 1 and the test command, the Start button comes on")
    page.screenshot(path=str(out / "agents-settings.png"))

    page.click(".ag-panel .ag-pacts .btn.pri")
    got = until(lambda: texts(page, ".ag-lines div"), 90)
    lines = got or []
    shown = norm(" ".join(lines))
    check(bool(lines) and LID[0] in shown and any("Started" in l or "started" in l or "run" in l.lower() for l in lines),
          f"pressing it shows the start lines, the lid line among them ({lines[:4]})")
    strip = until(lambda: page.query_selector(".ag-strip"), 30)
    strip_text = norm(" ".join(texts(page, ".ag-strip"))) if strip else ""
    check(strip and "All-Nighter is running" in strip_text, f"a run strip appears ({strip_text!r})")

    card1 = group_box(PARTS[0]) + " .ag-card"
    appeared = until(lambda: page.query_selector(card1), 60)
    got_output = until(lambda: [l for l in texts(page, card1 + " .ag-l") if l.strip() and "No output yet" not in l], 90)
    check(appeared and got_output, f"the agent appears under part 1 with output lines ({(got_output or [])[:3]})")
    page.screenshot(path=str(out / "agents-running.png"))
    try:
        page.click('[data-ag="done"]')
    except Exception:
        pass

    def finished():
        status, body = api(port, "/api/agents")
        return status == 200 and body["agents"] and body["agents"][0]["state"] != "running" and not (body["run"] or {}).get("running") and body
    final = until(finished, 360, every=1.5)
    agent = final["agents"][0] if final else None
    until(lambda: "Merged" in " ".join(texts(page, card1 + " .ag-merge")), 20)
    card_state = norm(" ".join(texts(page, card1 + " .ag-ct .pill")))
    merge_text = norm(" ".join(texts(page, card1 + " .ag-merge")))
    merged = bool(agent and (agent.get("merge") or {}).get("merged") and (agent["merge"] or {}).get("tests_passed"))
    check(bool(final) and card_state and "Working" not in card_state and agent and card_state == agent["state_text"] and "Merged" in merge_text and merged,
          f"the agent ends with its state in words and its branch merged (tests passed) shown on the card (state {card_state!r}, "
          f"card {merge_text!r}, merge {agent and agent.get('merge')})")
    page.screenshot(path=str(out / "agents-done.png"))

    # the review
    review_ok = False
    if agent:
        page.click(card1 + ' [data-go^="#/agents/"]')
        until(lambda: page.query_selector(".ag-rev-l"), 15)
        until(lambda: page.query_selector(".ag-fp"), 30)
        hash_now = page.evaluate("location.hash")
        note = norm(" ".join(texts(page, ".ag-rnote")))
        files = texts(page, ".ag-fp")
        added = texts(page, ".ag-dl.ag-dp")
        review_ok = (hash_now == f"#/agents/{agent['run']}/{agent['n']}" and note == norm(NOTES[PARTS[0]])
                     and any(f.endswith("tests/test_greeting.py") for f in files) and any("unittest" in l for l in added))
        check(review_ok, f"the review ({hash_now}) shows part 1's note beside the changed files and the diff lines "
                         f"(note {note[:80]!r}, files {files}, {len(added)} added lines)")
        page.screenshot(path=str(out / "agents-review.png"))
    else:
        check(False, "the review could not be opened: no agent ended")

    # two running sessions on part 1: the quiet mark, under the part and on its group head
    page.goto(base + "#/agents")
    until(lambda: page.query_selector(".ag-part"), 20)
    names = [second_session(world, "aaaa1111-0000-4000-8000-000000000001", ids[PARTS[0]], "check the greeting"),
             second_session(world, "bbbb2222-0000-4000-8000-000000000002", ids[PARTS[0]], "polish the greeting")]
    mark = part_box(PARTS[0]) + " .ag-on"
    head = group_box(PARTS[0]) + " .ag-gh .ag-on"
    until(lambda: page.query_selector(mark) and page.query_selector(head), 40, every=1.5)
    under = norm(" ".join(texts(page, mark)))
    on_head = norm(" ".join(texts(page, head)))
    other = norm(" ".join(texts(page, part_box(PARTS[1]))))
    check("2 agents on this part" in under and all(n in under for n in names) and "2 agents on this part" in on_head
          and "agents on this part" not in other,
          f"two running sessions on part 1 show \"2 agents on this part\" with both names under the part and on its group head, "
          f"and part 2 has no mark (under {under!r}, head {on_head!r})")
    page.screenshot(path=str(out / "agents-two-on-a-part.png"))

    # Pull an all-nighter over part 2, no test command
    page.goto(base + "#/agents")
    until(lambda: page.query_selector(".ag-part"), 20)
    page.click('[data-ag="open-panel"]')
    until(lambda: page.query_selector(".ag-panel"), 15)
    can = page.query_selector(f'.ag-check[data-part="{ids[PARTS[1]]}"]')
    if can:
        can.click()
    fill_settings(page, stop_time(10), "1", None)
    time.sleep(0.5)
    panel_text = norm(" ".join(texts(page, ".ag-panel")))
    before = NO_TEST_LINE in panel_text
    on = "off" not in (page.get_attribute(".ag-panel .ag-pacts .btn.pri", "class") or "off")
    check(bool(can) and before and on, f"Pull an all-nighter over part 2 (cap 1, no test) shows the no-test line before it is pressed (line {before}, button on {on})")
    if on:
        page.click(".ag-panel .ag-pacts .btn.pri")
    after = until(lambda: texts(page, ".ag-lines div"), 90) or []
    after_text = norm(" ".join(after))
    check(bool(after) and LID[0] in after_text and NO_TEST_LINE in after_text,
          f"the start lines show after it is pressed, with the no-test line ({after[:4]})")
    card2 = group_box(PARTS[1]) + " .ag-card"
    check(until(lambda: page.query_selector(card2), 60),
          "an agent appears under part 2")
    until(lambda: [l for l in texts(page, card2 + " .ag-l") if l.strip() and "No output yet" not in l], 60)
    page.screenshot(path=str(out / "agents-overnight.png"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Headless check of the Agents screen.")
    parser.add_argument("--out", default="scratch/agents-check", help="where the pictures go (default scratch/agents-check)")
    parser.add_argument("--browser", help="a Chromium headless shell to launch instead of the newest one installed")
    parser.add_argument("--keep", action="store_true", help="keep the temporary folder")
    args = parser.parse_args()
    out = Path(args.out)
    if not out.is_absolute():
        out = REPO / out
    out.mkdir(parents=True, exist_ok=True)
    OUT[0] = out
    root = Path(tempfile.mkdtemp(prefix="agc-"))
    world = None
    stopped: list[str] = []
    old_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        say(f"temporary folder {root} ({len(str(root))} characters)")
        made = subprocess.run([PY, str(WORLD_CLI), "make", str(root / "w")], env=ENV, cwd=str(REPO), capture_output=True,
                              text=True, timeout=300, stdin=subprocess.DEVNULL)
        if made.returncode != 0:
            raise RuntimeError("the world could not be made: " + (made.stderr.strip().splitlines() or ["no reason"])[-1])
        world = json.loads(made.stdout.strip().splitlines()[-1])
        LID[0] = world["lid_line"]
        say(f"world made: up process id {world['up_pid']}, project {world['project']}")
        sock_len = max((len(str(p)) for p in Path(world["copy"]).rglob("*.sock")), default=len(str(world["copy"])))
        check(sock_len < 103, f"the world's socket path is under 103 characters ({sock_len})")
        port = free_port()
        check(port != 8770 and port >= FIRST_PORT, f"the page server uses port {port}, never 8770")
        env = dict(ENV, RELATE_AGENTS_CLAUDE_CMD=f"python3 {STANDIN_CLAUDE}", RELATE_OVERNIGHT_TICK="1",
                   RELATE_REAL_SESSION_TOKEN_SERVICE=TOKEN_SERVICE, STANDIN_PAUSE="2")
        start_process("page server", [PY, "-m", "gatekeeper.pageserver", str(world["copy"]), "--port", str(port),
                                      "--person", world["person"], "--project", str(world["project"])],
                      env, root / "pageserver.log")
        if not until(lambda: api(port, "/api/agents")[0] == 200, 60):
            raise RuntimeError("the page server did not answer /api/agents (see " + str(root / "pageserver.log") + ")")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                PAGE[0] = page
                errors: list[str] = []
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append(str(e)))
                refused: list[str] = []   # answers that Chromium itself logs as "Failed to load resource" in the console
                page.on("response", lambda r: refused.append(f"{r.status} {r.request.method} {r.url.split('/', 3)[-1]}") if r.status >= 400 else None)
                drive(page, port, world, out)
                # Chromium writes a console error for every answer of 400 or more. The one designed answer is the 409
                # `needs_settings` of a Start with no run going (the screen then opens the settings panel); any other
                # console line, or any other refused answer, counts.
                expected = [r for r in refused if r == "409 POST api/agents/start"]
                others = [r for r in refused if r not in expected]
                loads = [e for e in errors if e.startswith("Failed to load resource")]
                real = [e for e in errors if e not in loads]
                ok = not real and not others and len(loads) == len(expected)
                check(ok, "the browser console has no errors" + (f" (apart from the browser's own line for the designed 409 of a Start with no run going: {len(expected)})" if expected else "")
                      if ok else "the browser console has errors: " + "; ".join(real + loads)[:300] + " | refused answers: " + "; ".join(refused)[:300])
            finally:
                browser.close()
    except BaseException as e:   # includes Ctrl-C and SIGTERM
        import traceback
        say(f"FAIL: the check stopped early with {type(e).__name__}: {e}")
        say(traceback.format_exc()[-1500:])
        RESULTS.append(False)
        if PAGE[0] is not None:
            try:
                PAGE[0].screenshot(path=str(out / "stopped.png"))
            except Exception:
                pass
    finally:
        signal.signal(signal.SIGTERM, old_term)
        stop_everything(world, stopped)
        say("stopped by process id: " + (", ".join(stopped) or "nothing was left running"))
        if args.keep:
            say(f"kept {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
            say(f"removed {root}")
        fails = RESULTS.count(False)
        say(f"agents-check: {len(RESULTS)} checks, {len(RESULTS) - fails} PASS, {fails} FAIL; pictures in {out}")
        (out / "transcript.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")
    return 0 if RESULTS and not fails else 1


if __name__ == "__main__":
    sys.exit(main())
