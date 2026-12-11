"""Takes the pins-options stills on the Clipboard example: a pin that asks for options, a stand-in owner helper that makes four
versions of the Keyboard row as real changes to the Clipboard web app, the versions side by side in Talk, on `#/compare/<id>`
and under the pin, a mix in words sent as the helper's brief, and the built mix (switches `pins`, `pins_options` and `talk`).

Run from the repo root with a Python that has Playwright (never the .venv):
    /opt/miniconda3/bin/python tools/pins-options-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]

The relate program must be installed as in CLAUDE.md (set RELATE_PROGRAM when it is not on the usual path). It makes a scratch git
project from the Clipboard example's built web app and a demo test that shoots it at phone size, plays the saved example
(demo/sessions/example) into a temporary copy, gives the copy a helper that may record, starts `up` and the page server
(`--person jonathan`, a free port) with `RELATE_SWITCHES_ON=pins,pins_options,talk`, and runs a stand-in for `claude -p`
(tools/real-session/standin_claude.py) as the helper that takes the Keyboard row part. No real model, no real `claude`, no key.
It prints one PASS or FAIL line per step, writes stills.json and stills.log into OUT_DIR, stops every process it started by its
process id (also on Ctrl-C), removes its folders and exits 1 on any FAIL or page console error.
Pictures: options-card.png, options-talk-dock.png, options-talk-dock-lower.png, options-talk-wide.png, options-compare.png, options-pins-strip.png,
options-mixed.png, options-built.png.
"""
import argparse
import functools
import http.server
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("screen_stills", os.path.join(HERE, "..", "screen-stills", "stills.py"))
S = importlib.util.module_from_spec(spec)
sys.modules["screen_stills"] = S
spec.loader.exec_module(S)

REPO = S.REPO
ENV_ON = "pins,pins_options,talk"
STEP = "demostep-jonathan-s1"          # the example's Keyboard row demo step
PART = "choice-jonathan-keyboardrow"
SESSION = "5a5a5a5a-1111-4222-8333-444455556666"
WORDS = "ugly, show me options"
MIX = "left side of 1, right side of 3"
PICK, WHY = 2, "the row above the field is the easiest to reach with a thumb"
TITLES = ["Pills on a dark bar", "Row above the field, soft card", "Compact chips, thin divider", "High contrast, big Send"]
PHONE = (393, 852)
STANDIN = os.path.join(REPO, "tools", "real-session", "standin_claude.py")
results = []
files = []
errors = []

# One change per version, written into dist/index.html of its own folder: a <style> block that targets the app's data-testid
# elements (the Keyboard row, its chips, the message field, Send). `!important`: the app's own styles are atomic classes.
CSS = {
    1: """div:has(> [data-testid="keyboard-row"]){background:#1c1c1e !important}
[data-testid="message-field"]{background:#2c2c2e !important;color:#fff !important;border-color:#48484a !important}
[data-testid="keyboard-row"]{background:#1c1c1e !important;padding:12px 12px !important;gap:8px !important}
[data-testid^="chip-"]{border-radius:999px !important;background:#0a84ff !important;padding:12px 18px !important;border:0 !important}
[data-testid^="chip-"] *{color:#fff !important;font-size:16px !important;font-weight:600 !important}""",
    2: """div:has(> [data-testid="keyboard-row"]){background:#e8f0ff !important}
[data-testid="keyboard-row"]{order:-1;margin:10px 14px 4px !important;padding:12px !important;background:#fff !important;
border-radius:20px !important;box-shadow:0 8px 24px rgba(40,60,90,.18) !important;gap:8px !important}
[data-testid^="chip-"]{border-radius:12px !important;background:#eef3fb !important;padding:10px 14px !important}""",
    3: """[data-testid="keyboard-row"]{flex-wrap:nowrap !important;overflow:hidden !important;gap:0 !important;padding:0 !important;
border-top:1px solid #c6c6cc !important;border-bottom:1px solid #c6c6cc !important;background:#fff !important}
[data-testid^="chip-"]{flex:1 !important;border-radius:0 !important;background:transparent !important;border:0 !important;
border-right:1px solid #d6d6db !important;padding:8px 6px !important}
[data-testid^="chip-"] *{font-size:12px !important}""",
    4: """[data-testid="keyboard-row"]{background:#fff7d6 !important;padding:12px !important;gap:8px !important;border-top:3px solid #111 !important}
[data-testid^="chip-"]{background:#ffd60a !important;border:2px solid #111 !important;border-radius:6px !important;padding:10px 12px !important}
[data-testid^="chip-"] *{color:#111 !important;font-weight:800 !important;font-size:15px !important}
[data-testid="copy-list"] *{color:#000 !important;font-weight:700 !important}
[data-testid="send"]{background:#e5251d !important;padding:18px 26px !important;border-radius:10px !important}
[data-testid="send"] *{color:#fff !important;font-size:20px !important;font-weight:800 !important}""",
}
# What the helper builds for the mix "left side of 1, right side of 3": version 1's dark bar and pills with version 3's thin dividers.
MIXED_CSS = """[data-testid="keyboard-row"]{background:#1c1c1e !important;padding:10px 0 !important;gap:0 !important}
[data-testid^="chip-"]{background:transparent !important;border-radius:0 !important;border:0 !important;
border-right:1px solid #55555a !important;padding:12px 18px !important;flex:1 !important}
[data-testid^="chip-"] *{color:#fff !important;font-size:15px !important;font-weight:600 !important}"""

SHOOT = '''"""Demo step test for the Keyboard row: serves dist/ on a free port, opens it at phone size in headless Chromium, taps the
first chip of the keyboard row and saves the screen to DEMO_TEST_STILL."""
import functools
import http.server
import os
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

DIST = Path(__file__).resolve().parent.parent / "dist"
BROWSER = %(browser)r


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(DIST)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    code = 1
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=BROWSER or None)
        page = browser.new_context(viewport={"width": %(w)d, "height": %(h)d}, device_scale_factor=2, timezone_id="UTC").new_page()
        page.set_default_timeout(15000)
        try:
            page.goto("http://127.0.0.1:%%d/" %% server.server_address[1])
            page.locator('[data-testid="keyboard-row"]').wait_for()
            chips = page.locator('[data-testid^="chip-"]')
            chips.first.wait_for()
            print("the keyboard row shows %%d chips" %% chips.count())
            chips.first.click()
            assert page.locator('[data-testid="message-field"]').input_value(), "a tap on a chip pastes its text"
            print("a tap on the first chip pasted it into the message field")
            page.wait_for_timeout(400)
            code = 0
        except Exception as e:
            print("FAILED: %%s" %% str(e).splitlines()[0])
        finally:
            still = os.environ.get("DEMO_TEST_STILL")
            if still:
                try:
                    page.screenshot(path=still, type="png")
                except Exception:
                    pass
            browser.close()
            server.shutdown()
    sys.exit(code)


main()
'''


def step(ok, what):
    results.append({"step": what, "ok": bool(ok)})
    S.say("%s: %s" % ("PASS" if ok else "FAIL", what))
    return ok


def api(port, path, body=None):
    url = "http://localhost:%d%s" % (port, path)
    req = urllib.request.Request(url)
    if body is not None:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Origin": "http://localhost:%d" % port})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def jget(port, path):
    return json.loads(api(port, path))


def shot(page, out, name, scroll=None, block="center"):
    """One picture of the window. `scroll` is a selector put in the middle of the window just before it is taken (a redraw puts a
    screen back at its top, so the scroll comes last)."""
    S.nap(0.9)
    if scroll:
        page.evaluate("([s, b]) => { var c = document.querySelector(s); if (c) c.scrollIntoView({block: b}); }", [scroll, block])
        S.nap(0.3)
    page.screenshot(path=os.path.join(out, name))
    files.append(name)
    S.say("Took %s." % name)


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    if done.returncode:
        raise S.Failure("git %s failed in %s: %s" % (" ".join(args), folder, done.stderr.strip()[-200:]))
    return done.stdout.strip()


def py(code, *args, env):
    """The repo's Python running `code` with `args` (sys.argv[1:]), PYTHONPATH=src; returns the finished process."""
    return subprocess.run([os.path.join(REPO, ".venv/bin/python"), "-c", code, *args], cwd=REPO, env=env, capture_output=True,
                          text=True, timeout=300)


def browser_path(pw, given):
    """The headless shell the demo step test launches: the same one this tool uses."""
    exe, why = S.pick_browser(pw, given)
    if exe is None:
        m = re.search(r"-(\d+)/", pw.chromium.executable_path)
        exe = os.path.join(S.CACHE, "chromium_headless_shell-%s" % m.group(1), S.SHELL_PATH)
    return exe, why


def make_project(root, browser):
    """A scratch git project from the Clipboard example: its built web app (dist/) and a demo test for the Keyboard row step."""
    proj = os.path.join(root, "clipboard")
    os.makedirs(os.path.join(proj, "demo-tests"))
    subprocess.run(["cp", "-R", os.path.join(REPO, "templates", "clipboard", "dist"), os.path.join(proj, "dist")], check=True)
    with open(os.path.join(proj, "demo-tests", "shoot.py"), "w", encoding="utf-8") as f:
        f.write(SHOOT % {"browser": browser, "w": PHONE[0], "h": PHONE[1]})
    with open(os.path.join(proj, "demo-tests", "tests.toml"), "w", encoding="utf-8") as f:
        f.write('[steps."%s"]\nrun = "%s demo-tests/shoot.py"\nlimit = 60\n' % (STEP, sys.executable))
    git(proj, "init", "-q", "-b", "keyboard-row")
    git(proj, "config", "user.name", "emma-claude")
    git(proj, "config", "user.email", "emma-claude@example.invalid")
    git(proj, "add", "-A")
    git(proj, "commit", "-q", "-m", "the Clipboard web app and its Keyboard row demo test")
    return proj


def add_style(folder, css, name):
    index = os.path.join(folder, "dist", "index.html")
    with open(index, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"<style id=\"design-[^\"]*\">.*?</style>\s*", "", text, flags=re.S)
    text = text.replace("</head>", '<style id="design-%s">\n%s\n</style>\n</head>' % (name, css), 1)
    with open(index, "w", encoding="utf-8") as f:
        f.write(text)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def row_box(proj, pw_browser):
    """The Keyboard row's place on the phone screen as fractions of it (x, y, w, h), read from the base app in this browser."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=os.path.join(proj, "dist")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ctx = pw_browser.new_context(viewport={"width": PHONE[0], "height": PHONE[1]}, device_scale_factor=2)
    try:
        page = ctx.new_page()
        page.goto("http://127.0.0.1:%d/" % server.server_address[1])
        page.locator('[data-testid="keyboard-row"]').wait_for()
        S.nap(0.5)
        b = page.locator('[data-testid="keyboard-row"]').bounding_box()
    finally:
        ctx.close()
        server.shutdown()
    return b["x"] / PHONE[0], b["y"] / PHONE[1], b["width"] / PHONE[0], b["height"] / PHONE[1]


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    tmp = os.environ.get("TMPDIR") or "/tmp"
    iso_home = tempfile.mkdtemp(prefix="options-stills-home-", dir=tmp)
    shared = tempfile.mkdtemp(prefix="options-stills-shared-", dir=tmp)
    scratch = tempfile.mkdtemp(prefix="options-stills-project-", dir=tmp)
    S.folders.extend([iso_home, shared, scratch])
    scratch = os.path.realpath(scratch)
    env = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": ENV_ON}
    full_env = dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC", PYTHONUNBUFFERED="1", **env)
    full_env.pop("CLAUDE_PROJECT_DIR", None)
    port = S.free_port()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = browser_path(pw, args.browser)
        S.say(why)
        proj = make_project(scratch, exe)
        S.say("Made the scratch project %s from the Clipboard example's built web app." % proj)

        play, server, folder = S.play_and_serve("options", S.PACE_ALL, port, extra_env=env)
        copy = os.path.join(folder, "jonathan")
        S.wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
        helper = subprocess.run([os.path.join(REPO, ".venv/bin/python"), os.path.join(REPO, "tools/talk-check/make_helper.py"), copy,
                                 "options-check-helper"], cwd=REPO, env=full_env, capture_output=True, text=True)
        if helper.returncode:
            raise S.Failure("make_helper.py failed: " + helper.stderr[-300:])
        up = S.start("gatekeeper (up) on the played copy",
                     ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", "options-check-helper", "--every", "1"],
                     log_path=os.path.join(folder, "up.log"), extra_env=env)
        S.wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(copy, "gatekeeper.sock")), "the gatekeeper's socket", 30, 0.2)
        if up.poll() is not None:
            raise S.Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder, "up.log")).read()[-300:])
        S.wait_until(lambda: jget(port, "/api/pins").get("can_record"), "the pins record route to be ready", 30, 0.3)
        first = jget(port, "/api/pins")
        step(first.get("switched_on") is True and first.get("can_record") is True,
             "GET /api/pins: switched_on and can_record (%s)" % (first.get("why") or "no reason given"))
        sw = jget(port, "/api/switches")
        step(sw.get("pins") is True and sw.get("pins_options") is True, "the page server answers pins and pins_options on (/api/switches)")

        # the base picture: the step's own demo test, run by the demo check's own path, saved as the step's picture
        base = py("import sys; from pathlib import Path; from gatekeeper import demotests; t = demotests.load_tests(sys.argv[2])[sys.argv[3]];"
                  " r = demotests.run_test(t, sys.argv[2]); print(r['result'], bool(r.get('still'))); "
                  "print(demotests.record_still(sys.argv[1], sys.argv[3], r) or 'none')", copy, proj, STEP, env=full_env)
        S.say("The demo check on the base: %s" % (base.stdout + base.stderr).strip().replace("\n", " | ")[-300:])
        lines = base.stdout.strip().splitlines()
        pid = lines[-1] if base.returncode == 0 and lines and lines[-1].startswith("picture-") else None
        step(pid is not None, "the demo check shot the base commit and recorded it as the step's picture (%s)" % pid)
        if not pid:
            raise S.Failure("no base picture, so nothing to pin")

        # the stand-in owner takes the Keyboard row part
        work = os.path.join(scratch, "emma-claude")
        os.makedirs(work)
        inst = py("import sys; from pathlib import Path; from gatekeeper import hooks; print(hooks.install_one(Path(sys.argv[1]), sys.argv[2], 'jonathan', 'tell'))",
                  work, copy, env=full_env)
        if inst.returncode:
            raise S.Failure("the hooks were not installed: " + inst.stderr[-300:])
        claim = py("from gatekeeper import hooks; import sys; print(hooks.claim_command(sys.argv[1]).replace('PART_ID', sys.argv[2]).replace('task title', 'the keyboard row'))",
                   copy, PART, env=full_env).stdout.strip()
        hear(work, full_env, "You are emma-claude, the helper for the keyboard row. Record your task by running exactly this command: " + claim,
             new=True)
        helpers = jget(port, "/api/pins")["helpers"]
        S.say("Helpers now: %s" % ", ".join(h["name"] for h in helpers))

        context = None
        try:
            browser = pw.chromium.launch(headless=True, executable_path=args.browser or exe)
            S.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (S.WIDTH, S.HEIGHT, S.SCALE))
            bx, by, bw, bh = row_box(proj, browser)
            context = browser.new_context(**S.context_args())
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            try:
                flow(args, out, port, page, pid, (bx, by, bw, bh), proj, work, copy, full_env, env)
            except BaseException:
                try:
                    page.screenshot(path=os.path.join(out, "stopped.png"))
                    files.append("stopped.png")
                except Exception:
                    pass
                raise
        finally:
            if context is not None:
                context.close()
            try:
                browser.close()
            except Exception:
                pass
    return out


def hear(work, env, prompt, new=False):
    """Runs the stand-in for `claude -p` as the helper in `work`; returns what its hooks added to its context (the job lines and notes)."""
    cmd = [sys.executable, STANDIN, "-p", prompt, "--session-id" if new else "--resume", SESSION, "--output-format", "stream-json",
           "--verbose", "--include-hook-events", "--standin-pause", "0"]
    done = subprocess.run(cmd, capture_output=True, text=True, cwd=work, env=env, timeout=300)
    if done.returncode:
        raise S.Failure("the stand-in stopped: " + done.stderr[-300:])
    texts = []
    for line in done.stdout.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if item.get("subtype") == "hook_response" and (item.get("stdout") or "").strip():
            try:
                spec = json.loads(item["stdout"]).get("hookSpecificOutput") or {}
            except ValueError:
                continue
            if spec.get("additionalContext"):
                texts.append(spec["additionalContext"])
    return texts


def flow(args, out, port, page, pid, rowbox, proj, work, copy, full_env, env):
    base = "http://localhost:%d/" % port
    bx, by, bw, bh = rowbox

    # ---- the pin that asks for options ----
    page.goto(base + "#/pins/" + pid)
    S.wait_until(lambda: page.query_selector("#pn-big .pl2-img") is not None, "the big picture", 40, 0.2)
    S.wait_until(lambda: page.evaluate("() => { var i = document.querySelector('#pn-big .pl2-img'); return !!i && i.complete && i.naturalWidth > 0 && i.getBoundingClientRect().height > 0; }"),
                 "the big picture to load", 40, 0.2)   # a slow laptop loads it late
    S.nap(1.2)
    img = page.locator("#pn-big .pl2-img").bounding_box()
    # the phone picture is taller than the window: scroll whatever holds it so the Keyboard row is in the middle of the window
    page.evaluate("""([want]) => {
      let el = document.querySelector('#pn-big .pl2-img');
      while (el && el.parentElement) {
        el = el.parentElement;
        if (el.scrollHeight > el.clientHeight + 5 && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) {
          el.scrollTop += want; return true;
        }
      }
      window.scrollBy(0, want); return false;
    }""", [img["y"] + img["height"] * (by + bh * 0.5) - S.HEIGHT * 0.5])
    S.nap(0.5)
    img = page.locator("#pn-big .pl2-img").bounding_box()
    S.say("The big picture is at %s in a window %dx%d; the Keyboard row is at %s of it." % (img, S.WIDTH, S.HEIGHT, rowbox))
    page.mouse.click(img["x"] + img["width"] * (bx + bw * 0.5), img["y"] + img["height"] * (by + bh * 0.5))
    S.wait_until(lambda: page.query_selector(".pn-card textarea") is not None, "the open card", 20, 0.2)
    page.fill(".pn-card textarea", WORDS)
    page.select_option('.pn-card [data-pn-sel="card-part"]', label="Keyboard row")   # the part the stand-in owner's task serves
    ticked = page.locator('input[data-pn-chk="options"]')
    step(ticked.count() == 1 and ticked.is_checked(), "typing \"%s\" ticks Show me options on the pin card" % WORDS)
    shot(page, out, "options-card.png", scroll=".pn-card")
    page.locator('[data-pn="save-pin"]').click()
    try:
        S.wait_until(lambda: jget(port, "/api/pins")["pins"], "the pin to be recorded", 8, 0.3)
    except S.Failure:   # the card says Cmd+Enter in its words box saves too
        S.say("A press on Save pin did nothing in 8 seconds; saving with Cmd+Enter.")
        page.focus(".pn-card textarea")
        page.keyboard.press("Meta+Enter")
        S.wait_until(lambda: jget(port, "/api/pins")["pins"], "the pin to be recorded", 20, 0.3)
    pin = jget(port, "/api/pins")["pins"][0]
    S.say("The pin: %s, sent to %s, about %s." % (pin["id"], [t["name"] for t in pin["to"]], pin.get("parts")))
    rounds = S.wait_until(lambda: jget(port, "/api/design")["rounds"], "the design round", 20, 0.3)
    rid = rounds[0]["id"]
    step(rounds[0]["state"] == "waiting" and rounds[0]["owner"] is not None,
         "the pin started a design round owned by %s (%s)" % ((rounds[0]["owner"] or {}).get("name"), rid))

    # ---- the owner hears the job, makes four versions, runs design-done ----
    notes = hear(work, full_env, "Look at the team's notes now.")
    heard = [t for t in notes if "asked for options" in t]
    for t in heard:
        for line in t.splitlines():
            S.say("JOB LINE: " + line)
    step(len(heard) == 1, "the stand-in owner heard the pin note with the design job (%d notes)" % len(heard))
    if not heard:
        raise S.Failure("the owner heard no design job; notes were: %s" % notes)
    jobs = heard[0][heard[0].index("asked for options") - 40:] if "asked for options" in heard[0] else heard[0]
    start_cmd = re.search(r"First make a branch and a folder for each version: (.+)$", jobs, re.M).group(1)
    shell_env = dict(full_env)
    started = subprocess.run(start_cmd, shell=True, capture_output=True, text=True, cwd=proj, env=shell_env, timeout=300)
    S.say("design-start printed: " + started.stdout.strip().replace("\n", " | ") + started.stderr.strip())
    done_cmd = re.search(r"with a short title for each version: (.+)$", started.stdout, re.M).group(1)   # design-start prints the design-done command
    step(started.returncode == 0 and started.stdout.count("branch design/") == 4, "design-start made four branches and folders")
    hexed = rid.rsplit("-", 1)[1][:8]
    for n in range(1, 5):
        folder = os.path.join(os.path.dirname(proj), os.path.basename(proj) + "-design", hexed, "v%d" % n)
        add_style(folder, CSS[n], "v%d" % n)
        git(folder, "commit", "-q", "-am", "version %d: %s" % (n, TITLES[n - 1]))
    finish = done_cmd.replace("--pick N", "--pick %d" % PICK).replace('"one line of why"', shlex.quote(WHY))
    for n in range(1, 5):
        finish = finish.replace('--title %d "title"' % n, "--title %d %s" % (n, shlex.quote(TITLES[n - 1])))
    done = subprocess.run(finish, shell=True, capture_output=True, text=True, cwd=proj, env=shell_env, timeout=600)
    S.say("design-done printed: " + done.stdout.strip().replace("\n", " | ") + done.stderr.strip())
    step(done.returncode == 0, "design-done recorded the versions and the pick")

    # ---- the round ----
    S.wait_until(lambda: jget(port, "/api/design/" + rid)["round"]["state"] == "ready", "the round to read ready", 30, 0.3)
    rd = jget(port, "/api/design/" + rid)
    versions = rd["round"]["versions"]
    hashes = [(v.get("picture") or {}).get("hash") for v in versions]
    step(rd["round"]["state"] == "ready" and len(versions) == 4 and all(hashes) and len(set(hashes)) == 4,
         "the round is ready with 4 versions, each with a picture of a different hash (%s)" % [h[:8] if h else None for h in hashes])
    step((rd["round"]["advice"] or {}).get("n") == PICK, "the helper's pick is version %s: %s" % (PICK, (rd["round"]["advice"] or {}).get("why")))
    step(all(v["branch"] and v["files"] == ["dist/index.html"] for v in versions),
         "each version names its branch and its one changed file (%s)" % [v["branch"] for v in versions])

    # ---- the pictures ----
    page.goto(base + "#/pins")
    S.nap(2.0)
    S.talk_dock(page, True)
    page.evaluate("() => { var t = document.querySelector('[data-td=tab][data-tab=team]'); if (t) t.click(); }")
    S.wait_until(lambda: page.query_selector(".td-in-wrap .cv-item") is not None, "the versions in Talk's dock", 30, 0.3)
    shot(page, out, "options-talk-dock.png", scroll=".td-in-wrap .tc-col:has(.cv)", block="start")   # the ready line and every version in view
    shot(page, out, "options-talk-dock-lower.png", scroll=".td-in-wrap .cv-row", block="end")   # the lower two versions of the same row
    page.goto(base + "#/talk")
    S.wait_until(lambda: page.query_selector(".cv-item") is not None, "the versions on the Talk screen", 30, 0.3)
    shot(page, out, "options-talk-wide.png", scroll=".tc-col:has(.cv)", block="start")   # the ready line and the row of versions
    page.goto(base + "#/compare/" + rid)
    S.wait_until(lambda: len(page.query_selector_all(".cm-main .cv-item")) == 4, "four versions on #/compare", 30, 0.3)
    shot(page, out, "options-compare-dock-open.png")   # Talk's dock takes a third of the window: all four versions still show
    S.talk_dock(page, False)
    S.wait_until(lambda: all(page.evaluate("() => [...document.querySelectorAll('.cv-img')].every(i => i.complete && i.naturalWidth > 0)")
                             for _ in [0]), "the version pictures to load", 30, 0.3)
    shot(page, out, "options-compare.png")
    big = page.locator(".cm-main")   # the compare screen itself (Talk's dock draws the same view beside it)
    step(big.locator('.cv-item[data-cv-n="%d"] .cv-mark' % PICK).count() == 1 and big.locator(".cv-mark").count() == 1,
         "the helper's pick is marked on version %d only" % PICK)
    step(big.locator("button.cv-pick").count() == 4 and big.locator("a.cv-note").count() == 4, "each version has Pick this and Pin a note")
    page.goto(base + "#/pins/" + pid)
    S.wait_until(lambda: page.query_selector("#pn-big .cv-item") is not None or page.query_selector(".pn-opts .cv-item") is not None,
                 "the compare strip under the pinned picture", 30, 0.3)
    shot(page, out, "options-pins-strip.png", scroll=".pn-opts")

    # ---- the mix in words ----
    page.goto(base + "#/compare/" + rid)
    S.wait_until(lambda: len(page.query_selector_all(".cv-item")) == 4, "four versions on #/compare", 30, 0.3)
    page.fill("textarea.cv-mix-t", MIX)
    page.click("button.cv-send")
    S.wait_until(lambda: (jget(port, "/api/design/" + rid)["round"]["pick"] or {}).get("message"), "the brief to be sent", 30, 0.3)
    rd = jget(port, "/api/design/" + rid)
    pick = rd["round"]["pick"]
    step(pick["words"] == MIX and pick["n"] in (None, "") and bool(pick["message"]),
         "the mix \"%s\" is recorded as Jonathan's pick with its brief message %s" % (MIX, pick["message"]))
    page.goto(base + "#/talk")
    line = '[data-tc-line="acts:design:%s:picked"]' % rid   # the picked line is an action of All-Nighter: it sits under this grey line until opened
    S.wait_until(lambda: page.query_selector(line) is not None, "the grey line over the picked line", 30, 0.3)
    if page.get_attribute(line, "aria-expanded") != "true":
        page.click(line)
    S.wait_until(lambda: "as its brief" in (page.inner_text("body") or ""), "the Talk line saying the mix went to the helper", 30, 0.3)
    shot(page, out, "options-mixed.png", scroll=".cv-mixed")
    step(bool(re.search(r"mixed.*sent to .* as its brief", page.inner_text("body"), re.S | re.I)),
         "Talk says the mix went to the helper as its brief")

    # ---- the owner hears the brief and builds the mix on its real branch ----
    heard = [t for t in hear(work, full_env, "Look at the team's notes now.") if MIX in t]
    for t in heard:
        S.say("BRIEF HEARD: " + t.replace("\n", " | ")[:400])
    step(len(heard) >= 1, "the stand-in owner heard the brief (“%s”)" % MIX)
    branches = git(proj, "for-each-ref", "--format=%(refname:short)", "refs/heads/design/").split()
    step(len(branches) == 4, "the four scratch branches still exist after the pick (%s)" % ", ".join(branches))
    add_style(proj, MIXED_CSS, "mixed")
    git(proj, "commit", "-q", "-am", "the mix: version 1's dark bar with version 3's thin dividers")
    built = py("import sys; from gatekeeper import demotests; t = demotests.load_tests(sys.argv[2])[sys.argv[3]];"
               " r = demotests.run_test(t, sys.argv[2]); print(r['result']); print(demotests.record_still(sys.argv[1], sys.argv[3], r) or 'none')",
               copy, proj, STEP, env=full_env)
    S.say("The demo check on the built mix: %s" % (built.stdout + built.stderr).strip().replace("\n", " | ")[-300:])
    new = built.stdout.strip().splitlines()[-1] if built.returncode == 0 else "none"
    step(new.startswith("picture-") and new != pid, "the demo check shot the built mix and recorded a new picture of the step (%s)" % new)
    page.goto(base + "#/pins/" + new)
    S.wait_until(lambda: page.query_selector("#pn-big .pl2-img") is not None, "the built picture", 40, 0.2)
    S.nap(1.2)
    shot(page, out, "options-built.png", scroll="#pn-big .pl2-img", block="end")


def main():
    ap = argparse.ArgumentParser(description="Take the pins-options stills on the saved example.")
    ap.add_argument("out_dir")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    S.add_size_args(ap)
    args = ap.parse_args()
    S.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: S.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: S.interrupted.append("INT"))
    out = os.path.abspath(args.out_dir)
    try:
        run(args)
    except S.Failure as e:
        step(False, "stopped: %s" % e)
    except KeyboardInterrupt:
        S.say("Interrupted.")
        results.append({"step": "interrupted", "ok": False})
    except Exception as e:
        step(False, "stopped: %s: %s" % (type(e).__name__, e))
    finally:
        if not S.stop_children():
            results.append({"step": "a child is still running", "ok": False})
        for d in S.folders:
            S.shutil.rmtree(d, ignore_errors=True)
        step(not errors, "page console errors: %s" % ("none" if not errors else "; ".join(errors)))
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
            json.dump({"commit": commit, "switches": ENV_ON.split(","), "files": files, "steps": results, "page_errors": errors}, fh, indent=2)
        with open(os.path.join(out, "stills.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(S.log_lines) + "\n")
    sys.exit(1 if errors or any(not r["ok"] for r in results) else 0)


if __name__ == "__main__":
    main()
