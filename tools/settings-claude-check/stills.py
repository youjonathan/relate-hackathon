"""The Settings screen's Claude section, in a real browser: two pictures of `#/settings`, one per state.

    python tools/settings-claude-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]

Plays the saved example into a temporary copy (as tools/screen-stills/stills.py does) and serves it twice, with an isolated HOME
and no key: once with `--claude-code` against the test stand-in for `claude` (tests/claude_standin.py, signed in), so the
screen says "Answering now: your Claude Code." (`settings-claude.png`), and once without it, so it says "None connected."
(`settings-none.png`). No real model, no real `claude`, no key. Checks the words on the screen and writes `stills.json` and
`stills.log`. Exit 1 on a FAIL or a page console error. Run it from the repo root with a Python that has Playwright
(`modal_check.py` runs it on Modal).
"""
import argparse
import importlib.util
import json
import os
import shutil
import signal
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("screen_stills", os.path.join(HERE, "..", "screen-stills", "stills.py"))
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

STANDIN = os.path.join(ss.REPO, "tests", "claude_standin.py")
# the page server of ss.play_and_serve, with `--claude-code` added for the "claude" state only (its first check runs `claude auth status`)
PLAIN = ss.SERVE_AT_CLOCK
WITH_CLAUDE = PLAIN.replace("pageserver.main(sys.argv[1:])", "pageserver.main(sys.argv[1:] + ['--claude-code'])")
STATES = (("claude", "Answering now: your Claude Code."), ("none", "None connected."))


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors, results = [], []
    tmp = os.environ.get("TMPDIR") or "/tmp"
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = ss.pick_browser(pw, args.browser)
        ss.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        try:
            for name, words in STATES:
                home = tempfile.mkdtemp(prefix="settings-claude-home-", dir=tmp)
                ss.folders.append(home)
                env = {"HOME": home, "CFFIXED_USER_HOME": home, "RELATE_NO_BROWSER": "1"}
                if name == "claude":
                    env["RELATE_ASSISTANT_CLAUDE"] = "%s %s" % (os.path.join(ss.REPO, ".venv/bin/python"), STANDIN)
                else:
                    env["RELATE_ASSISTANT_CLAUDE"] = "/nonexistent/claude"   # nothing to find, whatever the container holds
                ss.SERVE_AT_CLOCK = WITH_CLAUDE if name == "claude" else PLAIN
                port = ss.free_port()
                play, server, folder = ss.play_and_serve("settings-" + name, "instant", port, extra_env=env)
                api = ss.get_json(port, "/api/assistant")
                ss.say("GET /api/assistant in the %s state answers source=%s." % (name, api.get("source")))
                context = browser.new_context(**ss.context_args())
                page = context.new_page()
                page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
                page.goto("http://localhost:%d/#/settings" % port)
                ss.wait_until(lambda: page.evaluate("() => document.fonts && document.fonts.status === 'loaded' && !!document.querySelector('.st-h1')"), "Settings to draw", 60, 0.2)
                if args.expect_section:   # the "before" run of origin/main has no Claude section to wait for
                    ss.wait_until(lambda: page.evaluate("() => !!document.querySelector('.st-now') && !/Checking/.test(document.querySelector('.st-now').innerText)"), "the Claude section to answer", 30, 0.2)
                # the Claude section sits below the Rights lines: scroll the page's own scroller to it (to its end, where the section is not there)
                page.evaluate("() => { var c = document.querySelector('#st-claude'), w = document.querySelector('.st-wrap'); if (c) c.scrollIntoView({block: 'end'}); else if (w) w.scrollTop = w.scrollHeight; }")
                ss.nap(1.0)
                text = page.evaluate("() => document.querySelector('.main').innerText")
                path = os.path.join(out, "settings-%s.png" % name)
                page.screenshot(path=path)
                ss.say("Took %s." % path)
                results.append({"state": name, "still": os.path.basename(path), "source": api.get("source"), "words": words, "has_words": words in text, "text": text[:1500]})
                context.close()
                ss.stop_children()
        finally:
            browser.close()
    with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
        json.dump({"size": "%dx%d" % (ss.WIDTH, ss.HEIGHT), "states": results}, fh, indent=2)
        fh.write("\n")
    for r in results:
        if args.expect_section:
            ss.say("%s settings-%s (source %s): %s" % ("PASS" if r["has_words"] else "FAIL", r["state"], r["source"], r["words"] if r["has_words"] else "words not on the screen"))
        else:
            ss.say("SHOT settings-%s (source %s): taken without checking the Claude words" % (r["state"], r["source"]))
    return errors, [r for r in results if args.expect_section and not r["has_words"]]


def main():
    ap = argparse.ArgumentParser(description="Pictures of the Settings screen's Claude section, with Claude Code signed in and with nothing connected.")
    ap.add_argument("out_dir")
    ap.add_argument("--no-section", dest="expect_section", action="store_false", help="take the pictures without waiting for or checking the Claude section (the screen of origin/main)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    ss.add_size_args(ap)
    args = ap.parse_args()
    ss.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: ss.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: ss.interrupted.append("INT"))
    code = 0
    try:
        errors, bad = run(args)
        console = [e for e in errors if e.startswith(("console", "page error"))]
        ss.say("Page console errors: %s." % ("none" if not console else "; ".join(console)))
        code = 1 if errors or bad else 0
    except ss.Failure as e:
        ss.say("Failed: %s" % e)
        code = 1
    except Exception as e:
        ss.say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not ss.stop_children():
            code = 1
        for d in ss.folders:
            shutil.rmtree(d, ignore_errors=True)
        try:
            with open(os.path.join(os.path.abspath(args.out_dir), "stills.log"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(ss.log_lines) + "\n")
        except OSError:
            pass
    sys.exit(code)


if __name__ == "__main__":
    main()
