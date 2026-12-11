"""Takes the stills of a change made in Talk (docs/talk.md "A change, made in Talk") on the saved example, in a real browser,
with stand-ins only (the stand-in for Anthropic of tests/talk_standin.py answers "drop <part>" with a drafted change).

Run from the repo root with a Python that has Playwright (never the .venv):
    /opt/miniconda3/bin/python tools/change-check/stills.py OUT_DIR [--only bars] [--browser PATH] [--size WxH] [--scale N]

The setup is the one of tools/talk-check/check.py (this tool imports its helpers): the example played into a temporary copy, a
helper that may record, `up`, the stand-in for Anthropic and the page server with RELATE_SWITCHES_ON=talk,questions. Then, as Jonathan:
  change-product-bar.png   #/product's top bar (no New change button)
  change-talk-bar.png      #/talk's top bar
  change-empty.png         key C on #/talk: the empty block, opened by hand
  change-dock.png          "Drop Pins" asked in the narrow dock on #/product: the drafted change block under its message
  change-dock-end.png      the same, scrolled to the block's end
  change-talk.png          the same, on #/talk wide (the block under its message), and change-talk-end.png its end
`--only bars` takes the two bars only (what `origin/main` can show: the before pictures).
The Confirm step is not shot: signing needs a passkey made on the page and the owner's commands (tools/app-check/sign_check.py).
It prints one PASS or FAIL line per check and exits 1 on any FAIL or page console error; it stops every process it started by its
process id and removes its folders.
"""
import argparse
import datetime
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("talk_check", os.path.join(HERE, "..", "talk-check", "check.py"))
T = importlib.util.module_from_spec(spec)
sys.modules["talk_check"] = T
spec.loader.exec_module(T)
S = T.S
REPO = T.REPO
check, js, settle_chat, shoot = T.check, T.js, T.settle_chat, T.shoot


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors = []
    tmp = os.environ.get("TMPDIR") or "/tmp"
    iso_home = tempfile.mkdtemp(prefix="change-check-home-", dir=tmp)
    S.folders.append(iso_home)
    sport = T.free_port_from(8990)
    S.start("stand-in for Anthropic on port %d" % sport, [os.path.join(REPO, "tests", "talk_standin.py"), str(sport)])
    S.wait_until(lambda: T._listening(sport), "the stand-in to listen", 20, 0.2)
    on_dir = tempfile.mkdtemp(prefix="change-check-switches-", dir=tmp)
    S.folders.append(on_dir)
    shipped = json.loads(open(os.path.join(REPO, "src", "gatekeeper", "app", "switches.json"), encoding="utf-8").read())
    with open(os.path.join(on_dir, "switches.json"), "w", encoding="utf-8") as f:
        json.dump(dict(shipped, orchestrator_decides=False), f)
    with open(os.path.join(on_dir, "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write("import pathlib\nfrom gatekeeper import switches\nswitches.FILE = pathlib.Path(%r)\n" % os.path.join(on_dir, "switches.json"))
    env_on = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": "talk,questions",
              "PYTHONPATH": on_dir + os.pathsep + "src", "ANTHROPIC_API_KEY": T.FAKE_KEY, "RELATE_ANTHROPIC_URL": "http://127.0.0.1:%d/v1/messages" % sport}
    port = T.free_port_from(8991 if sport == 8990 else 8990)
    play, server, folder = S.play_and_serve("change", S.PACE_ALL, port, extra_env=env_on, clock=T.CLOCK)
    copy = os.path.join(folder, "jonathan")
    S.wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
    helper = subprocess.run([os.path.join(REPO, ".venv/bin/python"), os.path.join(REPO, "tools/talk-check/make_helper.py"), copy, "change-check-helper"],
                            cwd=REPO, env=dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC"), capture_output=True, text=True)
    if helper.returncode:
        raise S.Failure("make_helper.py failed: " + helper.stderr[-300:])
    shared = tempfile.mkdtemp(prefix="change-check-shared-", dir=tmp)
    S.folders.append(shared)
    up = S.start("gatekeeper (up) on the played copy",
                 ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", "change-check-helper", "--every", "1"],
                 log_path=os.path.join(folder, "up.log"), extra_env={"PYTHONPATH": env_on["PYTHONPATH"]})
    S.wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(copy, "gatekeeper.sock")), "the gatekeeper's socket", 30, 0.2)
    if up.poll() is not None:
        raise S.Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder, "up.log")).read()[-300:])
    sw = S.get_json(port, "/api/switches")
    check(sw.get("talk") is True, "the page server answers talk switched on (/api/switches)")

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = S.pick_browser(pw, args.browser)
        S.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        S.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (S.WIDTH, S.HEIGHT, S.SCALE))
        try:
            context = browser.new_context(**S.context_args())
            context.clock.set_fixed_time(datetime.datetime(2026, 12, 11, 18, 0, tzinfo=datetime.timezone.utc))
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.on("response", lambda r: errors.append("agents poll 409") if r.status == 409 and r.url.split("?")[0].endswith("/api/agents") else None)
            base = "http://localhost:%d/" % port
            # the played copy has no passkey made for this address, so the block would show its "Make a passkey" panel where Confirm sits; the pictures show Confirm
            page.route("**/api/passkey", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"person": "jonathan", "state": "admitted"})))

            def stopped():   # what the page showed when a step failed
                try:
                    page.screenshot(path=os.path.join(out, "stopped.png"))
                    S.say("Page text at the stop: " + js(page, "() => document.body.innerText").replace("\n", " | ")[-1500:])
                except Exception:
                    pass

            def at(hash_, sel):
                page.evaluate("(h) => { location.hash = h; }", hash_)
                S.settled(page, {"sel": [sel]}, hash_)
                settle_chat(page, hash_)

            try:
                return flow(page, base, out, port, args, at, errors, context)
            except BaseException:
                stopped()
                raise
        finally:
            browser.close()
    return errors


def show(page, where):
    """Scrolls the chat so the newest drafted message (its row, with the block under it) starts at the top, or the block's end shows."""
    js(page, "(w) => { const c = [...document.querySelectorAll('.tc-change')].pop(); if (!c) return;"
             " (w === 'start' ? c.closest('.tc-row') : c.querySelector('.cb')).scrollIntoView({block: w}); }", where)
    S.nap(0.6)


def flow(page, base, out, port, args, at, errors, context):
    # (a) the top bars
    page.goto(base + "#/product")
    S.settled(page, {"sel": [".pd-rows"]}, "product")
    settle_chat(page, "product")
    bar = js(page, "() => document.querySelector('.tb').innerText")
    check("New change" not in bar, "the Product top bar has no New change button (%r)" % bar.replace("\n", " | "))
    shoot(page, out, "change-product-bar", "#/product, top bar")
    at("#/talk", ".td-wide-wrap, .td-wide")
    bar = js(page, "() => document.querySelector('.tb').innerText")
    check("New change" not in bar, "the Talk top bar has no New change button (%r)" % bar.replace("\n", " | "))
    shoot(page, out, "change-talk-bar", "#/talk, top bar")
    if args.only == "bars":
        context.close()
        return errors

    # (d) key C on Talk: the empty block, opened by hand
    page.click('.td-tab[data-tab="team"]')
    S.nap(1.0)
    page.locator("body").press("c")
    S.wait_until(lambda: js(page, "() => location.hash") == "#/talk/change", "key C to open #/talk/change", 20, 0.2)
    S.wait_until(lambda: js(page, "() => !!document.querySelector('.cb')"), "the change block", 20, 0.2)
    S.nap(1.2)
    page.locator(".cb").first.scroll_into_view_if_needed()
    check(js(page, "() => document.querySelectorAll('.cb').length") == 1, "key C opens one empty block in Talk")
    shoot(page, out, "change-empty", "#/talk/change, the empty block")
    page.evaluate("(h) => { location.hash = h; }", "#/product")
    S.nap(1.0)

    # (c) the narrow dock: ask for a change, the block shows under its message
    settle_chat(page, "product (for the draft)")
    page.click('.td-tab[data-tab="team"]')
    before = len(S.get_json(port, "/api/changes")["changes"])
    page.fill("#td-in", "Drop Pins")
    page.click('[data-td="ask"]')
    S.wait_until(lambda: js(page, "() => document.querySelectorAll('.td .cb .cb-s, .td .cb .cb-parts').length") > 0, "the drafted change block in the dock", 90, 0.3)
    S.wait_until(lambda: js(page, "() => document.querySelectorAll('.td .cb .cb-cut').length") > 0, "the block's Before the cut", 90, 0.3)
    S.nap(1.0)
    show(page, "start")
    check(js(page, "() => document.querySelectorAll('.td .cb [data-nw=cb-confirm]').length") == 1, "the dock's block has one Confirm")
    shoot(page, out, "change-dock", "#/product, the narrow dock: the drafted message and the top of its change block")
    show(page, "end")
    shoot(page, out, "change-dock-end", "#/product, the narrow dock: the end of the block, Before the cut and Confirm")

    # (b) the same on Talk wide
    at("#/talk", ".td-wide-wrap, .td-wide")
    page.click('.td-tab[data-tab="team"]')
    S.wait_until(lambda: js(page, "() => document.querySelectorAll('.cb .cb-parts').length") > 0, "the drafted change block on Talk", 60, 0.3)
    S.wait_until(lambda: js(page, "() => document.querySelectorAll('.cb .cb-cut').length") > 0, "the block's Before the cut", 90, 0.3)
    S.nap(1.0)
    show(page, "start")
    check(js(page, "() => document.querySelectorAll('.cb [data-nw=cb-confirm]').length") == 1, "Talk's block has one Confirm")
    shoot(page, out, "change-talk", "#/talk wide: the drafted message and the top of its change block")
    show(page, "end")
    shoot(page, out, "change-talk-end", "#/talk wide: the end of the block, Before the cut and Confirm")
    after = len(S.get_json(port, "/api/changes")["changes"])
    check(after == before, "nothing was confirmed (versions %d, then %d)" % (before, after))
    context.close()
    return errors


def main():
    ap = argparse.ArgumentParser(description="Take the stills of a change made in Talk.")
    ap.add_argument("out_dir")
    ap.add_argument("--only", choices=["bars"], help="take the two top bars only (what origin/main can show)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    S.add_size_args(ap)
    args = ap.parse_args()
    S.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: S.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: S.interrupted.append("INT"))
    code = 0
    try:
        errors = run(args)
        console = [e for e in errors if e.startswith(("console", "page error"))]
        for _ in [e for e in errors if e == "agents poll 409"]:
            for e in console:
                if e.endswith("409 (Conflict)"):
                    console.remove(e)
                    break
        check(not console, "page console errors: %s" % ("none" if not console else "; ".join(console)))
    except S.Failure as e:
        S.say("Failed: %s" % e)
        code = 1
    except KeyboardInterrupt:
        S.say("Interrupted.")
        code = 1
    except Exception as e:
        S.say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not S.stop_children():
            code = 1
        for d in S.folders:
            shutil.rmtree(d, ignore_errors=True)
        S.say("Removed the temporary folders.")
    if T.results and not all(T.results):
        code = 1
    S.say("%d of %d checks passed." % (sum(T.results), len(T.results)))
    try:
        with open(os.path.join(os.path.abspath(args.out_dir), "stills.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(S.log_lines) + "\n")
    except OSError:
        pass
    sys.exit(code)


if __name__ == "__main__":
    main()
