"""Four still pictures of the screens whose words are judged, on the saved Clipboard example, for any commit.

Run from the repo root, with a Python that has Playwright and with the repo's .venv (./setup):
    python tools/screen-stills/words.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]

It plays the saved example to its end, serves it at the research clock (stills.RESEARCH_CLOCK, 8 hours left) with the shipped
switches and takes, in headless Chromium (time zone UTC):
    event-rubric.png          #/event, the top of the scoring lines in view (each line with the crew's check or facts and a person's answer under it)
    product.png               #/product at the end of the example (the drawn Product screen when product_drawn is on, as shipped)
    product-requirements.png  #/product/requirements (a commit without that view shows the Product screen)
    settings.png              #/settings, as the gear opens it (Rights first)
It writes stills.json (what each picture is and the page's console errors) and stills.log beside them, stops everything it
started by its process id and exits 1 on any failure or page console error. The setup, plays, clock and `take` are
tools/screen-stills/stills.py's own; nothing is copied. The tool needs no model: a made-up key and an address nothing listens on.
"""
import argparse
import importlib.util
import json
import os
import shutil
import signal
import sys
import tempfile

REPO = os.getcwd()
spec = importlib.util.spec_from_file_location("stills", os.path.join(REPO, "tools", "screen-stills", "stills.py"))
stills = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stills)

SHOTS = [   # name, route, what the screen has drawn when it is ready
    ("event-rubric", "#/event", {"sel": [".ev-row[data-line]", ".ev-beside"]}),
    ("product", "#/product", {"sel": [".pd-main"]}),
    ("product-requirements", "#/product/requirements", None),   # the view may not exist on a commit: no marks to wait for, a fixed rest instead
    ("settings", "#/settings", {"sel": [".st-sec", ".rt-row"]}),
]
TOP = "() => { for (const s of ['.ev-main', '.rs-main', '.main']) { const m = document.querySelector(s); if (m) m.scrollTop = 0; } window.scrollTo(0, 0); }"


def main():
    ap = argparse.ArgumentParser(description="Four still pictures (Event rubric, Product, Product requirements, Settings) on the saved example.")
    ap.add_argument("out_dir")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    stills.add_size_args(ap)
    args = ap.parse_args()
    stills.apply_size(args)
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: stills.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: stills.interrupted.append("INT"))
    errors, report, code = [], {}, 1
    try:
        from playwright.sync_api import sync_playwright
        port = stills.free_port()
        home = tempfile.mkdtemp(prefix="words-home-", dir=os.environ.get("TMPDIR") or "/tmp")
        stills.folders.append(home)
        # a made-up key and an address nothing listens on: the assistant shows as connected; nothing is asked of it here
        play, server, folder = stills.play_and_serve("words", stills.PACE_ALL, port, clock=stills.RESEARCH_CLOCK,
                                                    extra_env={"HOME": home, "CFFIXED_USER_HOME": home, "RELATE_NO_BROWSER": "1",
                                                               "ANTHROPIC_API_KEY": stills.FAKE_KEY, "RELATE_ANTHROPIC_URL": "http://127.0.0.1:9/v1/messages"})
        stills.wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
        stills.wait_until(lambda: len(stills.get_json(port, "/api/changes")["changes"]) == 2, "version 2 in /api/changes", 120, 0.3)
        with sync_playwright() as pw:
            exe, why = stills.pick_browser(pw, args.browser)
            stills.say(why)
            browser = pw.chromium.launch(headless=True, executable_path=exe)
            stills.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (stills.WIDTH, stills.HEIGHT, stills.SCALE))
            try:
                context = browser.new_context(**stills.context_args())
                page = context.new_page()
                page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
                page.goto("http://localhost:%d/#/product" % port)
                for name, hash_, want in SHOTS:
                    if want is None:
                        page.evaluate("(h) => { location.hash = h; }", hash_)
                        stills.wait_until(lambda: page.evaluate("() => document.fonts.status === 'loaded' && !!document.querySelector('.main')"), name, 40, 0.2)
                        stills.nap(2.5)
                        stills.say("Opened %s (%s) without waiting for marks." % (name, hash_))
                    else:
                        stills.take(page, out, name, hash_, want, port, errors)
                    page.evaluate(TOP)
                    stills.nap(1.0)   # the drawing and its pictures finish after the HTML settles
                    page.screenshot(path=os.path.join(out, name + ".png"))
                    report[name] = {"route": hash_, "hash_after": page.evaluate("location.hash"), "title": page.evaluate("() => (document.querySelector('.main h1, .main h2, .crumb') || {innerText: ''}).innerText.trim().slice(0, 80)")}
                context.close()
            finally:
                browser.close()
        console = [e for e in errors if e.startswith(("console", "page error"))]
        stills.say("Page console errors: %s." % ("none" if not console else "; ".join(console)))
        missing = [n for n, _, _ in SHOTS if not os.path.isfile(os.path.join(out, n + ".png"))]
        for n in missing:
            stills.say("PROBLEM: no picture %s.png" % n)
        code = 1 if console or missing else 0
    except stills.Failure as e:
        stills.say("Failed: %s" % e)
    except KeyboardInterrupt:
        stills.say("Interrupted.")
    except Exception as e:
        stills.say("Failed: %s: %s" % (type(e).__name__, str(e)[:600]))
    finally:
        if not stills.stop_children():
            code = 1
        for d in stills.folders:
            shutil.rmtree(d, ignore_errors=True)
        stills.say("Removed the temporary folders.")
        with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
            json.dump({"pictures": report, "errors": errors, "ok": code == 0}, fh, indent=1)
        with open(os.path.join(out, "stills.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(stills.log_lines) + "\n")
    sys.exit(code)


if __name__ == "__main__":
    main()
