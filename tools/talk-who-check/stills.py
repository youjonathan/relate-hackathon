"""Pictures of the Talk dock's foot, with Claude Code connected ("claude") and with nothing connected ("none").

    /opt/miniconda3/bin/python tools/talk-who-check/stills.py OUT_DIR [--expect answer|none-yet] [--browser PATH] [--size WxH] [--scale N]

Plays the saved example (as tools/screen-stills/stills.py does) and serves it twice: once with `--claude-code` and
RELATE_ASSISTANT_CLAUDE set to the test stand-in (tests/claude_standin.py: `auth status` says signed in), once with no
`--claude-code` and no key. In each, the dock open on `#/product` (`<state>-panel.png`) and wide on `#/talk`
(`<state>-wide.png`) are taken, with the dock's foot text read from the page.

`--expect answer` (a build with the line): FAIL unless the claude state says "Answering: your Claude Code" and the none state (where Talk
cannot ask, so the feed's own cannot_ask line stands) draws that line and no second none line. `--expect none-yet` (origin/main, before the line): FAIL if either appears.
Prints PASS or FAIL per picture, writes `stills.json` and `stills.log`. Exit 1 on a FAIL, a page console error or any failure.
No real model, no real `claude`, no key. Run it from the repo root with a Python that has Playwright and a `.venv` from `./setup`
(`modal_check.py` runs it on Modal).
"""
import argparse
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("screen_stills", os.path.join(HERE, "..", "screen-stills", "stills.py"))
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

CLAUDE_STANDIN = os.path.join(ss.REPO, "tests", "claude_standin.py")
CLAUDE_WORDS = "Answering: your Claude Code"
NONE_WORDS = "None connected. Settings shows how to connect."
PLAIN_SERVE = ss.SERVE_AT_CLOCK
CLAUDE_SERVE = ss.SERVE_AT_CLOCK.replace("pageserver.main(sys.argv[1:])", "pageserver.main(sys.argv[1:] + ['--claude-code'])")

# Runs in the page: the dock's foot text and the box of the foot.
FOOT = """() => {
  const f = document.querySelector('#td-foot') || document.querySelector('.td-foot');
  const who = f ? [...f.querySelectorAll('.td-who')].map(e => e.innerText.trim()) : [];
  const r = f ? f.getBoundingClientRect() : null;
  return {who, cant: f ? [...f.querySelectorAll('.td-cant')].map(e => e.innerText.trim()) : [], text: f ? f.innerText : '', box: r ? {x: r.left, y: r.top, w: r.width, h: r.height} : null};
}"""


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors, results = [], []
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ss.REPO, capture_output=True, text=True).stdout.strip() or "unknown"
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = ss.pick_browser(pw, args.browser)
        ss.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        try:
            for state in ("claude", "none"):
                env = {"RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": "talk"}
                if state == "claude":
                    env["RELATE_ASSISTANT_CLAUDE"] = "%s %s" % (os.path.join(ss.REPO, ".venv/bin/python"), CLAUDE_STANDIN)
                    env["CLAUDE_STANDIN_FAIL"] = "exit1"
                    ss.SERVE_AT_CLOCK = CLAUDE_SERVE
                else:
                    ss.SERVE_AT_CLOCK = PLAIN_SERVE
                port = ss.free_port()
                play, server, folder = ss.play_and_serve(state, ss.PACE_ALL, port, extra_env=env)
                context = browser.new_context(**ss.context_args())
                page = context.new_page()
                page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
                for kind, hash_ in (("panel", "#/product"), ("wide", "#/talk")):
                    page.goto("http://localhost:%d/%s" % (port, hash_))
                    ss.wait_until(lambda: page.evaluate("() => !!document.querySelector('.td-who')"), "the dock's who line (%s %s)" % (state, kind), 60, 0.3)
                    if args.expect == "answer" and state == "claude":
                        ss.wait_until(lambda: page.evaluate("() => !!document.querySelector('.td-answer')"), "the answer line (%s %s)" % (state, kind), 30, 0.3)
                    ss.nap(1.5)   # a line that should not come has time to
                    got = page.evaluate(FOOT)
                    name = "%s-%s" % (state, kind)
                    path = os.path.join(out, name + ".png")
                    page.screenshot(path=path)
                    box = got["box"]
                    if box:
                        page.screenshot(path=os.path.join(out, name + "-foot.png"),
                                        clip={"x": max(0, box["x"] - 10), "y": max(0, box["y"] - 10), "width": min(box["w"] + 20, ss.WIDTH), "height": box["h"] + 20})
                    ss.say("Took %s (%s, state %s). Foot says: %s" % (path, hash_, state, " | ".join(got["who"])))
                    results.append({"state": name, "still": name + ".png", "who": got["who"], "cant": got["cant"], "commit": sha})
                context.close()
                for n, p in list(ss.children):
                    if p.poll() is None:
                        p.terminate()
                        p.wait(timeout=20)
        finally:
            browser.close()
    with open(os.path.join(out, "stills.json"), "w", encoding="utf-8") as fh:
        json.dump({"commit": sha, "size": "%dx%d" % (ss.WIDTH, ss.HEIGHT), "states": results}, fh, indent=2)
        fh.write("\n")
    bad = []
    for r in results:
        said = " | ".join(r["who"] + r["cant"])
        if args.expect == "none-yet":
            ok = CLAUDE_WORDS not in said and NONE_WORDS not in said
        elif r["state"].startswith("claude"):
            ok = CLAUDE_WORDS in said
        else:   # nothing connected: Talk cannot ask, so the feed's own cannot_ask line stands and no second none line is drawn
            ok = bool(r["cant"]) and CLAUDE_WORDS not in said and NONE_WORDS not in said
        ss.say("%s %s foot: %s" % ("PASS" if ok else "FAIL", r["state"], said))
        if not ok:
            bad.append(r)
    return errors, bad


def main():
    ap = argparse.ArgumentParser(description="Pictures of the Talk dock's foot, Claude Code connected and nothing connected.")
    ap.add_argument("out_dir")
    ap.add_argument("--expect", choices=("answer", "none-yet"), default="answer")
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
    except KeyboardInterrupt:
        ss.say("Interrupted.")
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
