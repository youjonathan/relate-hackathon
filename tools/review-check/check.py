#!/usr/bin/env python3
"""Headless check of the review of a part (`#/review/<run>/<n>`): a real All-Nighter run with a stand-in Claude on a part
that has a "done when" list, then the review screen photographed closed and opened, in headless Chromium.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/review-check/check.py [--out DIR] [--browser PATH] [--design PATH] [--keep]

It needs Playwright in /opt/miniconda3/bin/python, `git`, and `.venv` (the repo's Python). In a new short temporary
folder it makes a throwaway world (owner key, copy, `up`, one idea with two parts, "Pins" and "History", a git project
whose tests `python3 -m unittest` runs), gives "Pins" an accepted done-when list of three items through
`./all-nighter done-when`, starts a run on "Pins" with `./all-nighter start` (the stand-in Claude is the helper), waits for
the helper to finish and merge with its tests passed, then opens the review screen. One PASS or FAIL line per check and a
total; exit 0 only when every line passed. Pictures go into --out (default scratch/review-check). With --design PATH (a designer's HTML file, never copied into the
repo) it also photographs the two screens of option 1 (`#w1 .screen`) and saves each beside the built screen.

Never opens a visible browser, never reads or writes `~/.local/share/relate-hackathon/` or `~/.config/relate-hackathon/`,
never uses port 8770 or 8765, never reads the real Keychain (a made-up token service). Everything it starts is stopped by its
process id, also on Ctrl-C or TERM. The temporary folder is removed unless --keep.

Internal: `check.py world make ROOT` and `check.py world stop JSON` make and stop the world under `.venv` (Relate is there)."""
from __future__ import annotations

import argparse
import glob
import http.client
import json
import os
import re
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
ALL_NIGHTER = str(REPO / "all-nighter")
PART = "Pins"
OTHER = "History"
NOTES = {PART: "Add a function pins(name) that returns the name in `pantry/pins.py`, with a unittest in `tests/test_pins.py`.",
         OTHER: "Add a function history(name) that returns the name in `pantry/history.py`, with a unittest in `tests/test_history.py`."}
PROMISES = ["Pinned copies don’t get cleared after 8 hours.", "A copy you pin goes to the top of the row.",
            "Unpinning a copy takes it off the top."]
TESTS = ["test_name", "test_describe", "test_describe_is_text"]
TEST_CMD = "python3 -m unittest"
STANDIN_CLAUDE = REPO / "tools" / "real-session" / "standin_claude.py"
TOKEN_SERVICE = "relate-review-check-standin-no-such-service"
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
FIRST_PORT = 8830
NEVER_PORTS = (8770, 8765)
SEE_CODE = "See the code changes"   # stand-in words (review of a part)
BACK = "Back to the summary"   # stand-in words (review of a part)
HIDE_TALK = ".td-hide"   # the Talk dock's "Hide" button (talk-dock.js); the design shows Talk closed

SWITCHES_ON = ",".join([n for n in os.environ.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()] + ["overnight"])
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1", RELATE_SWITCHES_ON=SWITCHES_ON)
for _k in ("ANTHROPIC_API_KEY", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG"):
    ENV.pop(_k, None)   # a real key or the owner's folders never reach a process of this check

LINES: list[str] = []
RESULTS: list[bool] = []
PAGE = [None]
OUT = [None]
STARTED: list[tuple[str, subprocess.Popen]] = []


# ---- the world, made and stopped under .venv ---------------------------------------------------------------------

def world_main(argv: list[str]) -> int:
    sys.path[:0] = [str(REPO / "tools" / "overnight-check"), str(REPO / "src"), str(REPO / "tools" / "real-session")]
    import world as world_mod  # noqa: E402
    if len(argv) == 2 and argv[0] == "make":
        made = world_mod.make_world(Path(argv[1]), [PART, OTHER], notes=NOTES)
        print(json.dumps({k: (str(v) if isinstance(v, Path) else v) for k, v in made.items() if k != "remote"}))
        return 0
    if len(argv) == 2 and argv[0] == "stop":
        print(world_mod.stop_world(json.loads(Path(argv[1]).read_text(encoding="utf-8"))))
        return 0
    print(__doc__)
    return 2


if len(sys.argv) > 1 and sys.argv[1] == "world":
    sys.exit(world_main(sys.argv[2:]))


# ---- small helpers (as tools/agents-check/check.py) --------------------------------------------------------------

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
        if port in NEVER_PORTS:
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


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def run_files(home: Path) -> list[Path]:
    return sorted(p for p in (home / "overnight").glob("*") if (p / "run.json").is_file())


# ---- stopping, by process id only --------------------------------------------------------------------------------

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
                subprocess.run([ALL_NIGHTER, "stop", run.name, "--project", str(project), "--home", str(home)],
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
            done = subprocess.run([PY, str(HERE / "check.py"), "world", "stop", str(path)], env=ENV, capture_output=True,
                                  text=True, timeout=120)
            say((done.stdout or done.stderr).strip() or "up: stop gave no answer")
        except Exception as e:
            say(f"up: could not be stopped here: {e}")


# ---- the run -----------------------------------------------------------------------------------------------------

def nighter(world: dict, *args: str, env: dict | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run([ALL_NIGHTER, *args, "--project", str(world["project"]), "--home", str(world["home"])],
                          env=env or ENV, cwd=str(REPO), capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def make_the_run(world: dict, env: dict) -> str:
    """The done-when list through the real command, then the run through the real CLI. Returns the start words."""
    listed = nighter(world, "done-when", PART, "--add", *PROMISES)
    check(listed.returncode == 0 and "Saved 3 items" in listed.stdout,
          f"`all-nighter done-when Pins --add` saves the three promises ({(listed.stdout + listed.stderr).strip()[:160]!r})")
    # the throwaway laptop takes helpers whatever this Mac's load is (the load line of laptop slots would hold them)
    lined = nighter(world, "laptop", "--load-line", "1000")
    check(lined.returncode == 0, f"`all-nighter laptop --load-line 1000` for the throwaway world ({(lined.stdout + lined.stderr).strip()[-120:]!r})")
    started = nighter(world, "start", "--parts", PART, "--until", stop_time(15), "--cap", "1", "--test", TEST_CMD,
                      "--helpers", "1", "--claude", f"python3 {STANDIN_CLAUDE}", env=env)
    check(started.returncode == 0, f"`all-nighter start` on Pins (stop time 15 minutes ahead, cap 1, `{TEST_CMD}`) "
                                   f"({(started.stdout + started.stderr).strip()[-200:]!r})")
    return started.stdout


def helper_record(world: dict, run: str, n) -> dict:
    for path in sorted((Path(world["home"]) / "overnight" / run / "helpers").glob("*/record.json")):
        rec = read_json(path)
        if str(rec.get("n")) == str(n):
            return rec
    return {}


def wait_for_the_helper(port: int):
    def finished():
        status, body = api(port, "/api/agents")
        return (status == 200 and body["agents"] and body["agents"][0]["state"] != "running"
                and not (body["run"] or {}).get("running") and body)
    return until(finished, 420, every=1.5)


# ---- the page ----------------------------------------------------------------------------------------------------

def body_text(page) -> str:
    return page.evaluate("document.body.innerText")


def close_talk(page) -> None:
    """The design shows Talk closed: fold the dock, when it is open, so the screen gets the full width."""
    try:
        hide = page.locator(HIDE_TALK)
        if hide.count() and hide.first.is_visible():
            hide.first.click(timeout=3000)
            page.wait_for_timeout(400)
    except Exception:
        pass


def beside(left: Path, right: Path, to: Path) -> None:
    """Design on the left, the built screen on the right, scaled to the same height, a small label over each."""
    from PIL import Image, ImageDraw
    a, b = Image.open(left).convert("RGB"), Image.open(right).convert("RGB")
    h = min(a.height, b.height)
    a, b = (im.resize((round(im.width * h / im.height), h), Image.LANCZOS) for im in (a, b))
    gap, bar = 16, 28
    sheet = Image.new("RGB", (a.width + gap + b.width, h + bar), (255, 255, 255))
    sheet.paste(a, (0, bar))
    sheet.paste(b, (a.width + gap, bar))
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 8), "Design", fill=(0, 0, 0))
    draw.text((a.width + gap + 8, 8), "Built", fill=(0, 0, 0))
    sheet.save(to)


def design_pictures(browser, design: Path, out: Path) -> None:
    """The two screens of option 1 in the design file (#w1 .screen: first closed, second opened), at 1440 wide."""
    page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
    try:
        page.goto(design.resolve().as_uri())
        page.wait_for_timeout(800)
        screens = page.locator("#w1 .screen")
        check(screens.count() >= 2, f"the design's option 1 (#w1 .screen) has a closed and an opened screen ({screens.count()})")
        for i, name in enumerate(("closed", "opened")):
            if screens.count() > i:
                screens.nth(i).screenshot(path=str(out / f"design-{name}.png"))
                beside(out / f"design-{name}.png", out / f"review-{name}.png", out / f"review-{name}-beside-design.png")
                check((out / f"review-{name}-beside-design.png").is_file(), f"review-{name}-beside-design.png is saved")
    finally:
        page.close()


def drive(page, port: int, world: dict, out: Path, run: str, n) -> None:
    base = f"http://localhost:{port}/"
    key = f"{run}/{n}"
    status, diff = api(port, f"/api/agents/{key}/diff")
    check(status == 200 and diff.get("ok"), f"GET /api/agents/{key}/diff answers ({status}, files {[f['path'] for f in (diff or {}).get('files', [])]})")
    review = (diff or {}).get("review")
    say(f"review data in the diff answer: {json.dumps(review)[:400] if review else 'none (the server does not send it yet)'}")
    paths = [f["path"] for f in (diff or {}).get("files", [])]

    page.goto(base + f"#/review/{key}")
    drawn = until(lambda: "finished Pins." in body_text(page), 25)
    close_talk(page)
    closed = norm(body_text(page))
    page.screenshot(path=str(out / "review-closed.png"))
    check(drawn and "finished Pins." in closed, f"the closed review says \"finished Pins.\" ({closed[:140]!r})")
    check("It promised three things, and all three are checked and passing." in closed,
          "the closed review says \"It promised three things, and all three are checked and passing.\"")
    count = closed.count("Checked and passing")
    check(count == 3, f"exactly three \"Checked and passing\" ({count})")
    lines = body_text(page).splitlines()
    path_like = [l for l in lines if re.search(r"[\w.-]+/[\w.-]+", l)]
    banned = [w for w in ("Tested by", "Hide code") if w in closed]
    check(bool(drawn) and "test_" not in closed and not path_like and not banned,
          f"the closed review holds no test_ name, no /-path and none of \"Tested by\", \"Hide code\" (paths {path_like[:2]}, words {banned}, test_ {'test_' in closed})")
    check("What it changed" in closed, "\"What it changed\" is on the closed review")
    button = page.get_by_text(SEE_CODE, exact=True)
    check(button.count() >= 1, f"a \"{SEE_CODE}\" button is there ({button.count()})")

    try:
        button.first.click(timeout=5000)
    except Exception:
        pass
    opened_ok = until(lambda: BACK in body_text(page), 10)
    close_talk(page)
    opened = body_text(page)
    page.screenshot(path=str(out / "review-opened.png"))
    names = [t for t in TESTS if t in opened]
    check(len(names) == 3, f"the opened review shows the three test names ({names})")
    check(bool(opened_ok) and BACK in opened, f"the opened review has \"{BACK}\"")
    missing = [p for p in paths if os.path.basename(p) not in opened]
    check(bool(paths) and not missing, f"the opened review shows the file names (missing {missing}, of {[os.path.basename(p) for p in paths]})")
    headers = [l for l in opened.splitlines() if l.startswith(("diff --git", "index ", "+++ ", "--- "))]
    check(bool(opened_ok) and not headers, f"the opened review has no line starting diff --git, index, +++ or --- ({headers[:2]})")
    try:
        page.get_by_text(BACK, exact=True).first.click(timeout=5000)
    except Exception:
        pass
    back = until(lambda: BACK not in body_text(page) and page.get_by_text(SEE_CODE, exact=True).count() >= 1, 10)
    check(bool(opened_ok) and bool(back), f"\"{BACK}\" returns to the closed view")

    page.goto(base + "#/agents")
    page.goto(base + f"#/agents/{key}")
    landed = until(lambda: page.evaluate("location.hash") == f"#/review/{key}", 10)
    check(bool(landed), f"#/agents/{key} lands on #/review/{key} (now {page.evaluate('location.hash')})")


def main() -> int:
    parser = argparse.ArgumentParser(description="Headless check of the review of a part.")
    parser.add_argument("--out", default="scratch/review-check", help="where the pictures go (default scratch/review-check)")
    parser.add_argument("--browser", help="a Chromium headless shell to launch instead of the newest one installed")
    parser.add_argument("--design", help="a designer's HTML file: also save each screen beside option 1's (#w1 .screen)")
    parser.add_argument("--keep", action="store_true", help="keep the temporary folder")
    args = parser.parse_args()
    out = Path(args.out)
    if not out.is_absolute():
        out = REPO / out
    out.mkdir(parents=True, exist_ok=True)
    OUT[0] = out
    root = Path(tempfile.mkdtemp(prefix="rvc-"))
    world = None
    stopped: list[str] = []
    old_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        say(f"temporary folder {root}")
        made = subprocess.run([PY, str(HERE / "check.py"), "world", "make", str(root / "w")], env=ENV, cwd=str(REPO),
                              capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        if made.returncode != 0:
            raise RuntimeError("the world could not be made: " + (made.stderr.strip().splitlines() or ["no reason"])[-1])
        world = json.loads(made.stdout.strip().splitlines()[-1])
        say(f"world made: up process id {world['up_pid']}, project {world['project']}")
        port = free_port()
        check(port not in NEVER_PORTS and port >= FIRST_PORT, f"the page server uses port {port}, never 8770")
        env = dict(ENV, RELATE_AGENTS_CLAUDE_CMD=f"python3 {STANDIN_CLAUDE}", RELATE_OVERNIGHT_TICK="1",
                   RELATE_REAL_SESSION_TOKEN_SERVICE=TOKEN_SERVICE, STANDIN_PAUSE="1")
        make_the_run(world, env)
        start_process("page server", [PY, "-m", "gatekeeper.pageserver", str(world["copy"]), "--port", str(port),
                                      "--person", world["person"], "--project", str(world["project"])],
                      env, root / "pageserver.log")
        if not until(lambda: api(port, "/api/agents")[0] == 200, 60):
            raise RuntimeError("the page server did not answer /api/agents (see " + str(root / "pageserver.log") + ")")
        final = wait_for_the_helper(port)
        agent = final["agents"][0] if final else None
        merged = bool(agent and (agent.get("merge") or {}).get("merged") and (agent["merge"] or {}).get("tests_passed"))
        check(bool(final) and merged, f"the helper finished and its branch merged with the tests passed ({agent and agent.get('state_text')!r}, merge {agent and agent.get('merge')})")
        if not agent:
            raise RuntimeError("no helper to review")
        record = helper_record(world, agent["run"], agent["n"])
        verdict = record.get("done_when") or {}
        say("the helper's record done_when: " + json.dumps(verdict))
        check(verdict.get("all_passed") is True and len(verdict.get("items") or []) == 3,
              f"the helper's record carries done_when.all_passed true with three items ({verdict.get('all_passed')}, {len(verdict.get('items') or [])})")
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
                try:
                    drive(page, port, world, out, agent["run"], agent["n"])
                except Exception as e:   # a missing screen fails the lines, it does not stop the check
                    check(False, f"the screen could not be driven ({type(e).__name__}: {str(e)[:200]})")
                if args.design:
                    try:
                        design_pictures(browser, Path(args.design), out)
                    except Exception as e:
                        check(False, f"the pictures beside the design could not be made ({type(e).__name__}: {str(e)[:200]})")
                check(not errors, "the browser console has no errors" if not errors else "the browser console has errors: " + "; ".join(errors)[:300])
            finally:
                browser.close()
    except BaseException as e:   # includes Ctrl-C and SIGTERM
        import traceback
        say(f"FAIL: the check stopped early with {type(e).__name__}: {e}")
        say(traceback.format_exc()[-1500:])
        RESULTS.append(False)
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
        say(f"review-check: {len(RESULTS)} checks, {len(RESULTS) - fails} PASS, {fails} FAIL; pictures in {out}")
        (out / "transcript.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")
    return 0 if RESULTS and not fails else 1


if __name__ == "__main__":
    sys.exit(main())
