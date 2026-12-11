"""Takes the Design screen stills on the Clipboard example: a pin on the product picture that asks for options, a stand-in owner
helper that makes four versions of the Keyboard row as real changes to the Clipboard web app, the four versions on the stage and
the use of the advised one (switches `pins`, `pins_options` and `talk`).

Run from the repo root with a Python that has Playwright (never the .venv):
    /opt/miniconda3/bin/python tools/design-check/stills.py OUT_DIR [--film] [--video] [--browser PATH] [--size WxH] [--scale N]

The setup is the one of tools/pins-options-check/stills.py (this tool imports its helpers): a scratch git project from the Clipboard
example with a demo test that shoots its web app, the saved example played into a temporary copy, `up` and the page server
(`--person jonathan`, a free port) and a stand-in for `claude -p` (tools/real-session/standin_claude.py) as the helper emma-claude.
No real model, no real `claude`, no key. Then, on `#/design`: the product picture (`.dz-pic`, the base Clipboard shot) is clicked at
the Keyboard row, the card (`.dz-card`) opens naming emma-claude, "the row is ugly, show me options" is typed and `Show me options`
(`button.dz-options`) pressed, the marker (`.dz-marker`) sits on the spot, the owner hears the pin note, runs design-start, makes the
four versions, commits and runs design-done with pick 2; the screen turns into the stage (`.dz-stage`) with four `.cv-item` tiles
and the advised one outlined; a click on version 2 opens it large (`.dz-zoom`), ArrowRight steps to 3, Escape closes; `Use this` (`button.cv-pick[data-cv-pick="2"]`) is pressed; round 2 follows: a note typed into `textarea.dz-next-t` and sent
(`button[data-dz="next"]`) records a new pin on the picked version's picture and a second round, the screen shows the marker and the working
line, the stand-in owner makes round 2's four versions and the stage shows them.
Pictures: design-point.png, design-card.png, design-working.png, design-options.png, design-zoom.png, design-zoom-next.png, design-used.png,
design-round2.png, design-round2-options.png.
It prints one PASS or FAIL line per step, writes stills.json and stills.log into OUT_DIR, stops every process it started by its
process id (also on Ctrl-C), removes its folders and exits 1 on any FAIL or page console error.

The page server runs with `--claude-code` against the test stand-in for `claude` (tests/claude_standin.py: `auth status` says
signed in, a `-p` run exits 1), so the Talk dock reads as signed in as it does with a real signed-in `claude`.
`--video` records the flow from the click on the spot to after `Use this` as design-flow.webm (see `flow`).

`--film` stops after design-options.png and leaves `up` and the page server running (with their folders), so a person can film the
live screen: it prints the URL to open, the process numbers and how to stop them.
"""
import argparse
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("pins_options_stills", os.path.join(HERE, "..", "pins-options-check", "stills.py"))
P = importlib.util.module_from_spec(spec)
sys.modules["pins_options_stills"] = P
spec.loader.exec_module(P)
S = P.S

ENV_ON = "pins,pins_options,talk"
CLAUDE_STANDIN = os.path.join(P.REPO, "tests", "claude_standin.py")
# the page server of S.play_and_serve, started with `--claude-code` (its first check runs `claude auth status`, answered by the stand-in)
S.SERVE_AT_CLOCK = S.SERVE_AT_CLOCK.replace("pageserver.main(sys.argv[1:])", "pageserver.main(sys.argv[1:] + ['--claude-code'])")
WORDS = "the row is ugly, show me options"
NEXT_WORDS = "make the keys bigger"
OWNER = "emma-claude"
results, files, errors = P.results, P.files, P.errors
step, shot, jget = P.step, P.shot, P.jget
film = {}   # set with --film: the URL, the processes left running and their folders


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    tmp = os.environ.get("TMPDIR") or "/tmp"
    iso_home = tempfile.mkdtemp(prefix="design-stills-home-", dir=tmp)
    shared = tempfile.mkdtemp(prefix="design-stills-shared-", dir=tmp)
    scratch = tempfile.mkdtemp(prefix="design-stills-project-", dir=tmp)
    S.folders.extend([iso_home, shared, scratch])
    scratch = os.path.realpath(scratch)
    env = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": ENV_ON,
           "RELATE_ASSISTANT_CLAUDE": "%s %s" % (os.path.join(P.REPO, ".venv/bin/python"), CLAUDE_STANDIN), "CLAUDE_STANDIN_FAIL": "exit1"}
    full_env = dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC", PYTHONUNBUFFERED="1", **env)
    full_env.pop("CLAUDE_PROJECT_DIR", None)
    port = S.free_port()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = P.browser_path(pw, args.browser)
        S.say(why)
        proj = P.make_project(scratch, exe)
        S.say("Made the scratch project %s from the Clipboard example's built web app." % proj)

        play, server, folder = S.play_and_serve("design", S.PACE_ALL, port, extra_env=env)
        copy = os.path.join(folder, "jonathan")
        S.wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
        helper = subprocess.run([os.path.join(P.REPO, ".venv/bin/python"), os.path.join(P.REPO, "tools/talk-check/make_helper.py"), copy,
                                 "design-check-helper"], cwd=P.REPO, env=full_env, capture_output=True, text=True)
        if helper.returncode:
            raise S.Failure("make_helper.py failed: " + helper.stderr[-300:])
        up = S.start("gatekeeper (up) on the played copy",
                     ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", "design-check-helper", "--every", "1"],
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
        base = P.py("import sys; from pathlib import Path; from gatekeeper import demotests; t = demotests.load_tests(sys.argv[2])[sys.argv[3]];"
                    " r = demotests.run_test(t, sys.argv[2]); print(r['result'], bool(r.get('still'))); "
                    "print(demotests.record_still(sys.argv[1], sys.argv[3], r) or 'none')", copy, proj, P.STEP, env=full_env)
        S.say("The demo check on the base: %s" % (base.stdout + base.stderr).strip().replace("\n", " | ")[-300:])
        lines = base.stdout.strip().splitlines()
        pid = lines[-1] if base.returncode == 0 and lines and lines[-1].startswith("picture-") else None
        step(pid is not None, "the demo check shot the base commit and recorded it as the step's picture (%s)" % pid)
        if not pid:
            raise S.Failure("no base picture, so nothing to pin")

        # the base picture is the signed version's product drawing, boxed by part, so a click on the row names the Keyboard row's owner
        drawn = False
        try:
            bx, by, bw, bh = P.row_box(proj, pw.chromium.launch(headless=True, executable_path=args.browser or exe))
        except Exception as e:
            raise S.Failure("the Keyboard row could not be placed: %s" % e)
        changes = jget(port, "/api/changes")["changes"]
        replaced = {r for c in changes for r in c.get("replaces", [])}
        version = [c["id"] for c in changes if c["id"] not in replaced][-1]
        under = round(by + bh + 0.01, 4)
        regions = [{"part": "choice-jonathan-keyboardrow", "x": round(bx, 4), "y": round(by, 4), "w": round(bw, 4), "h": round(bh, 4)},
                   {"part": "choice-jonathan-history", "x": 0, "y": 0.08, "w": 1, "h": round(by - 0.09, 4)},
                   {"part": "choice-jonathan-pins", "x": 0, "y": under, "w": 0.3, "h": 0.04},
                   {"part": "choice-jonathan-laptoplink", "x": 0.35, "y": under, "w": 0.3, "h": 0.04}]
        try:
            P.api(port, "/api/product/drawing/picture", {"version": version, "picture": pid, "regions": regions})
            drawn = True
        except Exception as e:
            why = e.read().decode()[:300] if hasattr(e, "read") else str(e)
            S.say("The product drawing was refused (%s); the card's part choice will name Keyboard row instead." % why)
        step(drawn, "the base picture is recorded as %s's product drawing with a box for each part" % version)

        # the stand-in owner takes the Keyboard row part
        work = os.path.join(scratch, OWNER)
        os.makedirs(work)
        inst = P.py("import sys; from pathlib import Path; from gatekeeper import hooks; print(hooks.install_one(Path(sys.argv[1]), sys.argv[2], 'jonathan', 'tell'))",
                    work, copy, env=full_env)
        if inst.returncode:
            raise S.Failure("the hooks were not installed: " + inst.stderr[-300:])
        claim = P.py("from gatekeeper import hooks; import sys; print(hooks.claim_command(sys.argv[1]).replace('PART_ID', sys.argv[2]).replace('task title', 'the keyboard row'))",
                     copy, P.PART, env=full_env).stdout.strip()
        P.hear(work, full_env, "You are %s, the helper for the keyboard row. Record your task by running exactly this command: %s" % (OWNER, claim),
               new=True)
        S.say("Helpers now: %s" % ", ".join(h["name"] for h in jget(port, "/api/pins")["helpers"]))

        context = None
        try:
            browser = pw.chromium.launch(headless=True, executable_path=args.browser or exe)
            S.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (S.WIDTH, S.HEIGHT, S.SCALE))
            rowbox = P.row_box(proj, browser)
            context = browser.new_context(**S.context_args())
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            try:
                flow(args, out, port, page, pid, rowbox, proj, work, copy, full_env, context, tmp)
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
    if args.film:
        film.update({"url": "http://localhost:%d/#/design" % port, "folders": [iso_home, shared, scratch, folder],
                     "processes": {n: p.pid for n, p in S.children if p.poll() is None}})
    return out


def flow(args, out, port, page, pid, rowbox, proj, work, copy, full_env, context, tmp):
    base = "http://localhost:%d/" % port
    main_page = page
    bx, by, bw, bh = rowbox
    pause = 0.8 if args.video else 0   # the natural pauses of the film (after the click, after typing, before Use this)

    def load(pg):
        pg.goto(base + "#/design")
        S.wait_until(lambda: pg.query_selector(".dz-pic") is not None, "the product picture on #/design", 40, 0.2)
        S.wait_until(lambda: pg.evaluate("() => { var p = document.querySelector('.dz-pic'); var i = p && (p.matches('img') ? p : p.querySelector('img'));"
                                         " return !i || (i.complete && i.naturalWidth > 0); }"), "the product picture to load", 40, 0.2)

    # ---- the product picture, clicked at the Keyboard row ----
    load(page)
    S.nap(1.2)
    pic = page.locator(".dz-pic").first
    pic.scroll_into_view_if_needed()
    S.say("The product picture is at %s in a window %dx%d; the Keyboard row is at %s of it." % (pic.bounding_box(), S.WIDTH, S.HEIGHT, rowbox))
    step(page.locator(".dz-pic").count() == 1, "#/design shows the product picture")
    S.wait_until(lambda: page.query_selector("#td-foot .td-box, #td-foot .td-cant") is not None, "the Talk dock's ask box or its reason", 20, 0.3)
    step(page.locator("#td-foot .td-cant").count() == 0 and "Talk needs Claude Code" not in page.inner_text("body"),
         "the Talk dock offers its ask box and does not say Talk needs Claude Code (the setup reads as signed in)")
    shot(page, out, "design-point.png")
    phone_h = page.evaluate("() => { var d = document.querySelector('.pk-device'); return d ? d.getBoundingClientRect().height : 0; }")
    S.say("The single product phone (.pk-device) is %s px high." % phone_h)
    box = pic.bounding_box()
    if args.video:
        # the recording starts here: a context of its own, the page loaded again, the setup above is not on it
        vdir = tempfile.mkdtemp(prefix="design-video-", dir=tmp)
        S.folders.append(vdir)
        rec = {"ctx": page.context.browser.new_context(**S.context_args(), record_video_dir=vdir,
                                                       record_video_size={"width": S.WIDTH, "height": S.HEIGHT}), "parts": [], "trim": 0}
        started = time.monotonic()
        page = recorded_page(rec, load)
        S.nap(0.5)
        pic = page.locator(".dz-pic").first
        pic.scroll_into_view_if_needed()
        box = pic.bounding_box()
        rec["trim"] = max(0.0, time.monotonic() - started - 0.3)   # the film begins just before the click
    pic.click(position={"x": box["width"] * (bx + bw * 0.5), "y": box["height"] * (by + bh * 0.5)})   # scrolls the spot into view
    S.wait_until(lambda: page.query_selector(".dz-card") is not None, "the open card", 20, 0.2)
    if OWNER not in page.inner_text(".dz-card") and page.locator(".dz-card select").count():
        S.say("The click named another part; choosing Keyboard row in the card.")
        page.select_option(".dz-card select", label="Keyboard row")
        S.nap(0.5)
    step(OWNER in page.inner_text(".dz-card"), "the card opens naming %s" % OWNER)
    S.nap(pause)
    if args.video:
        page.locator("textarea.dz-words").press_sequentially(WORDS, delay=45)
    else:
        page.fill("textarea.dz-words", WORDS)
    S.nap(pause)
    shot(page, out, "design-card.png", scroll=".dz-card")
    page.locator("button.dz-options").click()
    S.wait_until(lambda: page.query_selector(".dz-marker") is not None, "the marker on the spot", 20, 0.2)
    step(page.locator(".dz-marker").count() >= 1, "the marker sits on the spot after Show me options")
    if args.video:
        S.nap(1.1)   # the waiting state shows for about 2 s with the shot's own 0.9 s; the making of the versions is off camera
    shot(page, out, "design-working.png")
    if args.video:
        close_part(rec, page)

    # ---- the pin and the round ----
    pins = S.wait_until(lambda: jget(port, "/api/pins")["pins"], "the pin to be recorded", 20, 0.3)
    pin = pins[0]
    S.say("The pin: %s, sent to %s, about %s." % (pin["id"], [t["name"] for t in pin["to"]], pin.get("parts")))
    rounds = S.wait_until(lambda: jget(port, "/api/design")["rounds"], "the design round", 20, 0.3)
    rid = rounds[0]["id"]
    step(rounds[0]["state"] == "waiting" and rounds[0]["owner"] is not None,
         "the pin started a design round owned by %s (%s)" % ((rounds[0]["owner"] or {}).get("name"), rid))

    # ---- the owner hears the job, makes four versions, runs design-done ----
    make_versions(rid, "round 1", work, full_env, proj, port)

    # ---- the stage ----
    if args.video:
        page = recorded_page(rec, load)   # the second part of the film: the screen as it stands, the versions on the stage
    S.wait_until(lambda: page.query_selector(".dz-stage") is not None, "the screen to turn into the stage", 40, 0.3)
    S.wait_until(lambda: len(page.query_selector_all(".dz-stage .cv-item")) == 4, "four versions on the stage", 30, 0.3)
    S.wait_until(lambda: page.evaluate("() => [...document.querySelectorAll('.dz-stage .cv-img')].every(i => i.complete && i.naturalWidth > 0)"),
                 "the version pictures to load", 30, 0.3)
    stage = page.locator(".dz-stage")
    step(stage.locator(".cv-item").count() == 4, "the stage shows four versions")
    step(stage.locator('.cv-item[data-cv-n="%d"] .cv-mark' % P.PICK).count() == 1 and stage.locator(".cv-mark").count() == 1,
         "the advised version %d is the only one outlined" % P.PICK)
    step(stage.locator("button.cv-pick").count() >= 1, "the stage offers Use this")
    shot(page, out, "design-options.png")
    if args.film:
        return

    # ---- the Talk dock holds the round's versions message, its top in view ----
    if page.locator("button.td-opener").count() and not page.locator("#td-body").count():
        page.locator("button.td-opener").first.click()
        S.wait_until(lambda: page.query_selector("#td-body") is not None, "the Talk dock to open", 20, 0.2)
    was_tab = page.evaluate("() => { var t = document.querySelector('.td-tab.act'); return t ? t.getAttribute('data-tab') : ''; }")
    page.locator('.td-tab[data-tab="team"]').click()   # the design round's lines are in the Team conversation
    S.wait_until(lambda: page.query_selector("#td-body [data-tc-cmp]") is not None, "the versions message in the dock's list", 20, 0.2)
    S.wait_until(lambda: page.evaluate("() => { var a = [...document.querySelectorAll('#td-body img.cv-img')]; return a.length > 0 && a.every(i => i.complete && i.naturalWidth > 0); }"),
                 "the dock's version pictures to load", 40, 0.3)   # the page server is slow on a loaded machine: the shot waits for them
    S.nap(0.5)
    shot(page, out, "design-dock.png")
    inside = page.evaluate("""() => {
        var row = document.querySelector('#td-body [data-tc-cmp]'), list = document.querySelector('#td-body');
        if (!row || !list) return null;
        var r = row.getBoundingClientRect(), l = list.getBoundingClientRect();
        return {top: r.top, listTop: l.top, listBottom: l.bottom, text: (row.innerText || '').slice(0, 80)};
    }""")
    S.say("Dock list: %s" % inside)
    step(bool(inside) and inside["top"] >= inside["listTop"] - 1 and inside["top"] < inside["listBottom"],
         "the versions message's top is inside the dock list's visible box, not cut at its top (%s)" % inside)
    page.locator('.td-tab[data-tab="you"]').click()   # the You tab: the news lines and the helpers' names
    S.wait_until(lambda: page.evaluate("() => { var b = document.querySelector('#td-body'); return !!b && b.innerText.trim().length > 0; }"),
                 "the You list to draw in the dock", 20, 0.2)
    page.evaluate("() => { var b = document.querySelector('#td-body'); if (b) b.scrollTop = 0; }")
    S.nap(1.0)
    shot(page, out, "design-dock-you.png")
    step(page.locator('.td-tab[data-tab="you"].act').count() == 1, "the dock shows its You tab")
    if was_tab:
        page.locator('.td-tab[data-tab="%s"]' % was_tab).click()
        S.nap(0.5)

    # ---- a version large in the phone: open, step on, close ----
    S.nap(pause)
    tile = page.locator('.cv-stage .cv-item[data-cv-n="2"]').first
    inner = tile.locator("img").first
    (inner if inner.count() else tile).click()
    S.wait_until(lambda: page.query_selector('.dz-zoom[data-dz-zoom-n="2"]') is not None, "the large view of version 2 (.dz-zoom)", 20, 0.2)
    S.wait_until(lambda: page.evaluate("() => { var i = document.querySelector('.dz-zoom img.dz-zoom-img'); return !!i && i.complete && i.naturalWidth > 0; }"),
                 "the large picture to load", 30, 0.2)
    S.nap(0.5)
    step(page.locator('.dz-zoom[role="dialog"][data-dz-zoom-n="2"]').count() == 1 and page.locator(".dz-zoom .dz-zoom-phone img.dz-zoom-img").count() == 1,
         "a click on version 2 opens it large in the drawn phone (.dz-zoom, dialog)")
    zoom = page.evaluate("""() => {
        var d = document.querySelector('.dz-zoom .pk-device'), a = document.activeElement;
        return {h: d ? d.getBoundingClientRect().height : 0, focus: !!a && a.matches('button[data-dz="zoom-close"]'),
                title: ((document.querySelector('.dz-zoom-title') || {}).innerText || '').slice(0, 60)};
    }""")
    S.say("Large view: %s; the single product phone was %s px high." % (zoom, phone_h))
    step(zoom["h"] > 0 and bool(phone_h) and zoom["h"] >= phone_h,
         "the large view's phone (.pk-device) is at least as high as the single product phone (%.0f px against %.0f px)" % (zoom["h"], phone_h or 0))
    step(zoom["focus"], "focus is on the large view's close button")
    shot(page, out, "design-zoom.png")
    S.nap(pause)
    page.keyboard.press("ArrowRight")
    S.wait_until(lambda: page.query_selector('.dz-zoom[data-dz-zoom-n="3"]') is not None, "the large view of version 3 after ArrowRight", 20, 0.2)
    S.wait_until(lambda: page.evaluate("() => { var i = document.querySelector('.dz-zoom img.dz-zoom-img'); return !!i && i.complete && i.naturalWidth > 0; }"),
                 "the next large picture to load", 30, 0.2)
    S.nap(0.5)
    step(page.locator('.dz-zoom[data-dz-zoom-n="3"]').count() == 1, "ArrowRight steps to version 3 in the large view")
    shot(page, out, "design-zoom-next.png")
    S.nap(pause)
    page.keyboard.press("Escape")
    S.wait_until(lambda: page.query_selector(".dz-zoom") is None and page.query_selector(".cv-stage") is not None,
                 "the large view to close and the stage to come back", 20, 0.2)
    S.nap(0.3)
    back = page.evaluate("() => { var a = document.activeElement; return !!a && a.matches('.cv-item[data-cv-n=\"3\"]'); }")
    step(page.locator(".dz-zoom").count() == 0 and page.locator(".cv-stage").count() == 1 and back,
         "Escape closes the large view, the stage is back and focus is on version 3's tile (%s)" % back)

    # ---- use the advised one ----
    S.nap(pause)
    page.locator('.dz-stage button.cv-pick[data-cv-pick="%d"]' % P.PICK).click()
    S.wait_until(lambda: str((jget(port, "/api/design/" + rid)["round"]["pick"] or {}).get("n") or "") == str(P.PICK),
                 "the pick to be recorded", 30, 0.3)
    step(True, "Use this on version %d is recorded as Jonathan's pick" % P.PICK)
    S.wait_until(lambda: page.query_selector(".dz-stage .cv-item.cv-picked") is not None and page.query_selector(".dz-stage .cv-state-kept") is not None,
                 "the stage to show the picked version and Kept on the others", 30, 0.3)
    step(True, "the stage marks version %d Picked and the others Kept" % P.PICK)
    shot(page, out, "design-used.png")
    if args.video:
        close_part(rec, page)
        rec["ctx"].close()
        make_video(out, rec)
        page = main_page
        load(page)

    # ---- round 2: a note under the versions, sent as a new options pin on the picked version's picture ----
    first = jget(port, "/api/design/" + rid)["round"]
    picked = [v for v in first["versions"] if v["n"] == P.PICK][0]
    S.wait_until(lambda: page.query_selector(".dz-stage textarea.dz-next-t") is not None, "the round 2 note box under the versions", 30, 0.3)
    page.locator("textarea.dz-next-t").fill(NEXT_WORDS)
    page.locator('.dz-stage button[data-dz="next"]').click()
    S.wait_until(lambda: len(jget(port, "/api/design")["rounds"]) == 2, "the second round to be recorded", 30, 0.3)
    rounds = jget(port, "/api/design")["rounds"]
    second = [r for r in rounds if r["id"] != rid][0]
    S.say("Round 2: %s, after %s, state %s, pin %s" % (second["id"], second["after"], second["state"], second["pin"]))
    step(second["pin"]["picture"] == picked["picture"]["id"] and second["pin"]["words"] == NEXT_WORDS,
         "a new pin with the note was recorded on version %d's picture (%s)" % (P.PICK, second["pin"]["id"]))
    newest = [p for p in jget(port, "/api/pins")["pins"] if p["id"] == second["pin"]["id"]]
    step(len(newest) == 1 and newest[0]["picture"] == picked["picture"]["id"] and second["pin"]["id"] != pin["id"],
         "GET /api/pins lists the new pin on version %d's picture; options were asked, as round %s was started from it" % (P.PICK, second["id"]))
    step(second["after"] == picked["id"] and second["state"] == "waiting" and second["owner"] is not None,
         "round 2 follows version %d (ROUND_AFTER) and is waiting, owned by %s" % (P.PICK, (second["owner"] or {}).get("name")))
    S.wait_until(lambda: page.query_selector(".dz-marker") is not None and page.query_selector(".dz-hint-work") is not None,
                 "the marker and the working line of round 2", 30, 0.3)
    working = page.inner_text(".dz-hint-work")
    step(page.locator(".dz-marker").count() >= 1 and OWNER in working and "making" in working,
         "the screen shows the marker on the spot and the working line while round 2 is made (%r)" % working)
    shot(page, out, "design-round2.png")
    S.say("The note box after sending: %r" % page.locator("textarea.dz-next-t").count())

    # ---- the stand-in owner makes round 2's versions the same way ----
    make_versions(second["id"], "round 2", work, full_env, proj, port)
    S.wait_until(lambda: page.query_selector(".dz-stage") is not None and len(page.query_selector_all(".dz-stage .cv-item")) == 4,
                 "four versions of round 2 on the stage", 40, 0.3)
    S.wait_until(lambda: page.evaluate("() => [...document.querySelectorAll('.dz-stage .cv-img')].every(i => i.complete && i.naturalWidth > 0)"),
                 "the round 2 pictures to load", 30, 0.3)
    r2 = jget(port, "/api/design/" + second["id"])["round"]
    want = (r2["versions"][0].get("picture") or {}).get("hash") or "?"
    step(want[:8] in (page.locator('.dz-stage .cv-item[data-cv-n="1"] img').first.get_attribute("src") or ""),
         "the stage shows round 2's versions (version 1's picture is round 2's)")
    shot(page, out, "design-round2-options.png")


def make_versions(rid, label, work, full_env, proj, port):
    """The stand-in owner hears the round's job, runs design-start, changes the Clipboard web app four ways in the four folders, commits
    and runs design-done with the pick; the round reads ready. `label` names the round in the PASS lines."""
    notes = P.hear(work, full_env, "Look at the team's notes now.")
    heard = [t for t in notes if "asked for options" in t]
    for t in heard:
        for line in t.splitlines():
            S.say("JOB LINE: " + line)
    step(len(heard) == 1, "the stand-in owner heard the pin note with the design job of %s (%d notes)" % (label, len(heard)))
    if not heard:
        raise S.Failure("the owner heard no design job; notes were: %s" % notes)
    jobs = heard[0][heard[0].index("asked for options") - 40:]
    start_cmd = re.search(r"First make a branch and a folder for each version: (.+)$", jobs, re.M).group(1)
    started = subprocess.run(start_cmd, shell=True, capture_output=True, text=True, cwd=proj, env=full_env, timeout=300)
    S.say("design-start printed: " + started.stdout.strip().replace("\n", " | ") + started.stderr.strip())
    done_cmd = re.search(r"with a short title for each version: (.+)$", started.stdout, re.M).group(1)
    step(started.returncode == 0 and started.stdout.count("branch design/") == 4, "design-start made four branches and folders (%s)" % label)
    hexed = rid.rsplit("-", 1)[1][:8]
    for n in range(1, 5):
        folder = os.path.join(os.path.dirname(proj), os.path.basename(proj) + "-design", hexed, "v%d" % n)
        P.add_style(folder, P.CSS[n], "v%d" % n)
        P.git(folder, "commit", "-q", "-am", "version %d: %s" % (n, P.TITLES[n - 1]))
    finish = done_cmd.replace("--pick N", "--pick %d" % P.PICK).replace('"one line of why"', shlex.quote(P.WHY))
    for n in range(1, 5):
        finish = finish.replace('--title %d "title"' % n, "--title %d %s" % (n, shlex.quote(P.TITLES[n - 1])))
    done = subprocess.run(finish, shell=True, capture_output=True, text=True, cwd=proj, env=full_env, timeout=600)
    S.say("design-done printed: " + done.stdout.strip().replace("\n", " | ") + done.stderr.strip())
    step(done.returncode == 0, "design-done recorded the versions and the pick (%s)" % label)
    S.wait_until(lambda: jget(port, "/api/design/" + rid)["round"]["state"] == "ready", "the round to read ready", 30, 0.3)
    rd = jget(port, "/api/design/" + rid)
    hashes = [(v.get("picture") or {}).get("hash") for v in rd["round"]["versions"]]
    step(len(hashes) == 4 and all(hashes) and len(set(hashes)) == 4,
         "the round is ready with 4 versions, each with a picture of a different hash (%s: %s)" % (label, [h[:8] if h else None for h in hashes]))


def recorded_page(rec, load):
    """A new page of the recording context, its console watched like the first page's, the design screen loaded."""
    pg = rec["ctx"].new_page()
    pg.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errors.append("page error: " + str(e)))
    load(pg)
    return pg


def close_part(rec, page):
    """Ends one part of the film (closing its page saves its file)."""
    video = page.video
    page.close()
    rec["parts"].append(video.path())


def make_video(out, rec):
    """The two parts, the first from the click on, joined into design-flow.webm."""
    target = os.path.join(out, "design-flow.webm")
    first, second = rec["parts"]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.2f" % rec["trim"], "-i", first, "-i", second,
           "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-c:v", "libvpx", "-b:v", "2M", "-an", target]
    try:
        made = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        ok, why = made.returncode == 0 and os.path.getsize(target) > 0, made.stderr[-300:]
    except (OSError, subprocess.SubprocessError) as e:
        ok, why = False, str(e)
    seconds = ""
    if ok:
        files.append("design-flow.webm")
        try:
            seconds = ", %s s" % subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", target],
                                                capture_output=True, text=True, timeout=60).stdout.strip()[:6]
        except (OSError, subprocess.SubprocessError):
            pass
    step(ok, "design-flow.webm made from the two parts of the recording (%s%s)" % ("%d bytes" % os.path.getsize(target) if ok else why, seconds))


def main():
    ap = argparse.ArgumentParser(description="Take the Design screen stills on the saved example.")
    ap.add_argument("out_dir")
    ap.add_argument("--film", action="store_true",
                    help="stop after design-options.png and leave `up` and the page server running, to film the live screen")
    ap.add_argument("--video", action="store_true",
                    help="record the flow from the click on the spot to after Use this as design-flow.webm in OUT_DIR (needs ffmpeg)")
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
        failed = any(not r["ok"] for r in results) or bool(errors)
        if film and not failed:
            # the person films the live screen: `up` and the page server keep running, with their folders
            pass
        else:
            if not S.stop_children():
                results.append({"step": "a child is still running", "ok": False})
            for d in S.folders:
                S.shutil.rmtree(d, ignore_errors=True)
        step(not errors, "page console errors: %s" % ("none" if not errors else "; ".join(errors)))
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=P.REPO, capture_output=True, text=True).stdout.strip()
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
            json.dump({"commit": commit, "switches": ENV_ON.split(","), "files": files, "steps": results, "page_errors": errors,
                       "film": film or None}, fh, indent=2)
        with open(os.path.join(out, "stills.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(S.log_lines) + "\n")
    bad = bool(errors) or any(not r["ok"] for r in results)
    if film and not bad:
        pids = " ".join(str(p) for p in film["processes"].values())
        print("\nThe live screen is running. Open: %s" % film["url"])
        for n, p in film["processes"].items():
            print("  process %d: %s" % (p, n))
        print("Stop it with: kill %s" % pids)
        print("Then remove its folders: rm -rf %s" % " ".join(shlex.quote(d) for d in film["folders"]))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
