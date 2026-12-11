"""Takes the pins stills on the Clipboard example: the Design screen, a pinned picture, the drawn copy, a helper's reply, the Graph's
count and Talk's Team line (switches `pins` and `talk`).

Run from the repo root with a Python that has Playwright (never the .venv):
    /opt/miniconda3/bin/python tools/pins-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]

It plays the saved example (demo/sessions/example) into a temporary copy, gives the copy a helper that may record
(`tools/talk-check/make_helper.py`), starts `up` on it and the page server with `--person jonathan` and
`RELATE_SWITCHES_ON=pins,talk`, draws a small Clipboard screenshot in headless Chromium and uploads it through the page
(`App.pins.upload`), pins the Paste button and a second spot in `#/pins/<picture id>`, records a helper's reply with
`pins.record_reply`, and takes the pictures. The page server allows one person, so both pins are Jonathan's. No real model, no
real `claude`, no key. It prints one PASS or FAIL line per step, writes stills.json and stills.log into OUT_DIR, stops every
process it started by its process id (also on Ctrl-C), removes its folders and exits 1 on any FAIL or page console error.
Pictures: pins-screen.png, pins-drop.png, pins-picture.png, pins-drawn-copy.png, pins-reply.png, pins-graph.png, pins-talk.png.
"""
import argparse
import base64
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("screen_stills", os.path.join(HERE, "..", "screen-stills", "stills.py"))
S = importlib.util.module_from_spec(spec)
sys.modules["screen_stills"] = S
spec.loader.exec_module(S)

REPO = S.REPO
ENV_ON = "pins,talk"
WORDS_ONE = "move this above the keyboard row"
WORDS_TWO = "the clips list needs more room here"
REPLY = "Moved the Paste button above the keyboard row."
results = []
files = []
errors = []

CLIPBOARD = """<!doctype html><meta charset=utf-8><style>
body{margin:0;width:720px;height:460px;background:#f2f2f7;font:15px -apple-system,Helvetica,Arial,sans-serif;color:#111;position:relative;overflow:hidden}
.bar{padding:14px 20px;font-size:22px;font-weight:700;background:#fff;border-bottom:1px solid #d8d8de}
.clip{margin:8px 20px 0;padding:10px 14px;background:#fff;border-radius:10px;box-shadow:0 1px 2px #0002}
.clip small{display:block;color:#777;margin-top:3px;font-size:12px}
.keys{position:absolute;left:20px;right:20px;top:302px;height:44px;display:flex;gap:6px}
.keys i{flex:1;background:#fff;border-radius:6px;box-shadow:0 1px 1px #0003;font-style:normal;display:flex;align-items:center;justify-content:center;font-size:13px;color:#444}
.paste{position:absolute;left:20px;right:20px;top:366px;height:48px;border-radius:12px;background:#0a84ff;color:#fff;font-weight:600;font-size:18px;display:flex;align-items:center;justify-content:center}
</style><div class=bar>Clipboard</div>
<div class=clip>Meeting moved to 3pm<small>Copied 2 minutes ago</small></div>
<div class=clip>https://example.com/team-plan<small>Copied 11 minutes ago</small></div>
<div class=clip>Emma: bring the keys<small>Copied an hour ago</small></div>
<div class=keys><i>Copy</i><i>Cut</i><i>Undo</i><i>Redo</i><i>Clips</i><i>Search</i></div><div class=paste>Paste</div>"""


def step(ok, what):
    results.append({"step": what, "ok": bool(ok)})
    S.say("%s: %s" % ("PASS" if ok else "FAIL", what))
    return ok


def api(port, path, body=None):
    req = urllib.request.Request("http://localhost:%d%s" % (port, path))
    if body is not None:
        req = urllib.request.Request("http://localhost:%d%s" % (port, path), data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Origin": "http://localhost:%d" % port})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def pins_of(port):
    return json.loads(api(port, "/api/pins"))


def shot(page, out, name):
    S.nap(0.8)
    page.screenshot(path=os.path.join(out, name))
    files.append(name)


def save(page, port, count):
    """Presses Save pin where the button is drawn, as a person does; returns True when the pin was recorded. When the press
    does nothing within 8 seconds the pin is saved with Cmd+Enter in the words box (the card says it saves) and False is returned."""
    b = box_of(page, '[data-pn="save-pin"]')
    page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    try:
        S.wait_until(lambda: len(pins_of(port)["pins"]) >= count, "the pin after a press on Save pin", 8, 0.3)
        return True
    except S.Failure:
        page.focus(".pn-card textarea")
        page.keyboard.press("Meta+Enter")
        return False


def box_of(page, sel):
    b = page.locator(sel).bounding_box()
    return b


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    iso_home = tempfile.mkdtemp(prefix="pins-stills-home-", dir=os.environ.get("TMPDIR") or "/tmp")
    shared = tempfile.mkdtemp(prefix="pins-stills-shared-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.extend([iso_home, shared])
    env = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": ENV_ON}
    port = S.free_port()
    play, server, folder = S.play_and_serve("pins", S.PACE_ALL, port, extra_env=env)
    copy = os.path.join(folder, "jonathan")
    S.wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
    helper = subprocess.run([os.path.join(REPO, ".venv/bin/python"), os.path.join(REPO, "tools/talk-check/make_helper.py"), copy, "pins-check-helper"],
                            cwd=REPO, env=dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC"), capture_output=True, text=True)
    if helper.returncode:
        raise S.Failure("make_helper.py failed: " + helper.stderr[-300:])
    up = S.start("gatekeeper (up) on the played copy",
                 ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", "pins-check-helper", "--every", "1"],
                 log_path=os.path.join(folder, "up.log"), extra_env=env)
    S.wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(copy, "gatekeeper.sock")), "the gatekeeper's socket", 30, 0.2)
    if up.poll() is not None:
        raise S.Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder, "up.log")).read()[-300:])
    sw = json.loads(api(port, "/api/switches"))
    step(sw.get("pins") is True, "the page server answers the pins switch on (/api/switches)")
    first = pins_of(port)
    step(first.get("switched_on") is True and first.get("can_record") is True,
         "GET /api/pins: switched_on and can_record (%s)" % (first.get("why") or "no reason given"))

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = S.pick_browser(pw, args.browser)
        S.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        S.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (S.WIDTH, S.HEIGHT, S.SCALE))
        try:
            # the Clipboard screenshot, drawn from a tiny local page
            shot_ctx = browser.new_context(viewport={"width": 720, "height": 460}, device_scale_factor=1, timezone_id="UTC")
            sp = shot_ctx.new_page()
            sp.set_content(CLIPBOARD)
            png = sp.screenshot(type="png")
            shot_ctx.close()
            step(png[:4] == b"\x89PNG", "the Clipboard screenshot is drawn (%d bytes)" % len(png))

            context = browser.new_context(**S.context_args())
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/pins" % port)
            S.wait_until(lambda: page.query_selector(".pn-wrap") is not None, "the Design screen", 40, 0.2)
            S.nap(1.0)

            # upload through the page, then record it as a picture of the Keyboard row part
            info = page.evaluate("""async (b64) => {
              const bin = atob(b64); const a = new Uint8Array(bin.length);
              for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i);
              return await App.pins.upload(new Blob([a], {type: 'image/png'}));
            }""", base64.b64encode(png).decode())
            step(len(info.get("hash", "")) == 64 and info.get("width") == 720 and info.get("height") == 460,
                 "App.pins.upload stores the screenshot (%s x %s, %s)" % (info.get("width"), info.get("height"), info.get("ext")))
            parts = first.get("parts") or []
            part = next((p["id"] for p in parts if "keyboard" in p["title"].lower()), parts[0]["id"] if parts else None)
            rec = page.evaluate("""async (a) => {
              const r = await App.post('/api/pictures/record', {hash: a.hash, ext: a.ext, source: 'pasted', part: a.part});
              return {status: r.status, body: r.body};
            }""", {"hash": info["hash"], "ext": info["ext"], "part": part})
            pid = (rec.get("body") or {}).get("picture")
            step(rec.get("status") == 200 and bool(pid), "POST /api/pictures/record makes the picture (%s)" % (pid or rec))
            if not pid:
                raise S.Failure("no picture, so no pins")

            page.goto("http://localhost:%d/#/pins/%s" % (port, pid))
            S.wait_until(lambda: page.query_selector("#pn-big .pl2-img") is not None, "the big picture", 40, 0.2)
            S.nap(1.2)
            img = box_of(page, "#pn-big .pl2-img")
            S.say("The big picture is at %s in a window %dx%d." % (img, S.WIDTH, S.HEIGHT))

            def at(fx, fy):
                return img["x"] + img["width"] * fx, img["y"] + img["height"] * fy

            # pin 1: a click on the Paste button
            x, y = at(0.5, 0.90)
            page.mouse.click(x, y)
            S.wait_until(lambda: page.query_selector(".pn-card textarea") is not None, "the open card", 20, 0.2)
            page.fill(".pn-card textarea", WORDS_ONE)
            page.select_option('.pn-card [data-pn-sel="helper"]', label=next(h["name"] for h in first["helpers"] if h["name"].startswith("emma-claude")))
            S.nap(0.5)
            shot(page, out, "pins-drop.png")
            S.say("Save buttons on the page: %s" % page.evaluate("() => [...document.querySelectorAll('[data-pn=save-pin]')].map(e => { const r = e.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]; })"))
            by_click = save(page, port, 1)
            step(by_click, "a press on Save pin records the pin (if FAIL: the press did nothing and Cmd+Enter was used)")
            S.wait_until(lambda: len(pins_of(port)["pins"]) >= 1, "the first pin to be recorded", 40, 0.3)
            S.nap(1.0)

            # pin 2: a box over the clips list
            x0, y0 = at(0.40, 0.15)
            x1, y1 = at(0.96, 0.52)
            page.mouse.move(x0, y0)
            page.mouse.down()
            page.mouse.move((x0 + x1) / 2, (y0 + y1) / 2, steps=6)
            page.mouse.move(x1, y1, steps=6)
            page.mouse.up()
            S.wait_until(lambda: page.query_selector(".pn-card textarea") is not None, "the second open card", 20, 0.2)
            page.fill(".pn-card textarea", WORDS_TWO)
            S.say("Save button for the box: %s" % box_of(page, '[data-pn="save-pin"]'))
            save(page, port, 2)
            S.wait_until(lambda: len(pins_of(port)["pins"]) >= 2, "the second pin to be recorded", 40, 0.3)
            S.nap(1.2)
            got = pins_of(port)
            mine = [p for p in got["pins"] if p["picture"] == pid]
            step(len(mine) == 2 and {p["n"] for p in mine} == {"1", "2"} or {str(p["n"]) for p in mine} == {"1", "2"},
                 "two pins on the picture, numbered %s; words %s" % ([p["n"] for p in mine], [p["words"] for p in mine]))
            p1 = next(p for p in mine if p["words"] == WORDS_ONE)
            p2 = next(p for p in mine if p["words"] == WORDS_TWO)
            step(float(p1["w"]) == 0 and float(p2["w"]) > 0, "pin 1 is a point and pin 2 is a box (w %s and %s); both are Jonathan's, the page server allows one person"
                 % (p1["w"], p2["w"]))
            step(len(p1["to"]) == 1, "pin 1 is sent to the helper chosen on its card: %s (pin 2 to %s: no helper's task serves the part)"
                 % ([t["name"] for t in p1["to"]], [t["name"] for t in p2["to"]]))

            # the drawn copy
            if p1.get("drawn_url"):
                data = api(port, p1["drawn_url"])
                with open(os.path.join(out, "pins-drawn-copy.png"), "wb") as f:
                    f.write(data)
                files.append("pins-drawn-copy.png")
                step(data[:4] == b"\x89PNG", "the first pin's drawn copy is served (%d bytes)" % len(data))
            else:
                step(False, "the first pin has a drawn copy (drawn_url is empty: the browser's drawCopy did not make or upload one)")

            # a helper's reply
            agent = (p1["to"] or [{}])[0].get("agent")
            rr = subprocess.run([os.path.join(REPO, ".venv/bin/python"), "-c",
                                 "import sys; from gatekeeper import pins; pins.record_heard(sys.argv[1], agent=sys.argv[4], pin=sys.argv[2]); print(pins.record_reply(sys.argv[1], pin=sys.argv[2], words=sys.argv[3], by=sys.argv[5], agent=sys.argv[4]))",
                                 copy, p1["id"], REPLY, agent or "", p1["to"][0]["name"]],
                                cwd=REPO, env=dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC", HOME=iso_home, RELATE_SWITCHES_ON=ENV_ON),
                                capture_output=True, text=True)
            step(rr.returncode == 0, "pins.record_heard and pins.record_reply for %s against the running up %s" % (agent, (rr.stdout + rr.stderr).strip()[-160:]))
            S.wait_until(lambda: any(r["words"] == REPLY for p in pins_of(port)["pins"] for r in p["replies"]), "the reply to show on /api/pins", 40, 0.3)

            # the pictures
            page.goto("http://localhost:%d/#/pins" % port)
            S.wait_until(lambda: page.query_selector(".pn-row .pn-reply") is not None, "the reply on the Design screen", 40, 0.3)
            S.nap(1.2)
            shot(page, out, "pins-screen.png")
            row = page.locator('.pn-row[data-pin="%s"]' % p1["id"])
            row.scroll_into_view_if_needed()
            row.screenshot(path=os.path.join(out, "pins-reply.png"))
            files.append("pins-reply.png")
            step(REPLY in row.inner_text(), "pins-reply.png shows the pin row with the reply thread")
            page.goto("http://localhost:%d/#/pins/%s" % (port, pid))
            S.wait_until(lambda: page.query_selector("#pn-big .pl2-mark") is not None, "the marks on the big picture", 40, 0.2)
            S.nap(1.0)
            shot(page, out, "pins-picture.png")
            step(page.locator("#pn-big .pl2-mark").count() == 2, "pins-picture.png shows both marks")
            page.goto("http://localhost:%d/#/graph" % port)
            S.wait_until(lambda: page.query_selector(".main svg, .main canvas") is not None, "the Graph", 40, 0.2)
            S.nap(3.5)
            shot(page, out, "pins-graph.png")
            step(True, "pins-graph.png taken (the count tag is read by eye)")
            page.goto("http://localhost:%d/#/talk" % port)
            S.nap(3.0)
            shot(page, out, "pins-talk.png")
            step(True, "pins-talk.png taken (Talk's Team line is read by eye)")
            context.close()
        finally:
            browser.close()
    return out


def main():
    ap = argparse.ArgumentParser(description="Take the pins stills on the saved example.")
    ap.add_argument("out_dir")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    S.add_size_args(ap)
    args = ap.parse_args()
    S.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: S.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: S.interrupted.append("INT"))
    code = 0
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
        console = [e for e in errors]
        S.say("Page console errors: %s." % ("none" if not console else "; ".join(console)))
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
            json.dump({"commit": commit, "switches": ENV_ON.split(","), "files": files, "steps": results, "page_errors": console}, fh, indent=2)
        with open(os.path.join(out, "stills.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(S.log_lines) + "\n")
    code = 1 if errors or any(not r["ok"] for r in results) else 0
    sys.exit(code)


if __name__ == "__main__":
    main()
