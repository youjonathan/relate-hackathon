"""Takes the stills of the Product screen's live frame (switches product_drawn and product_live on), from the real page server and the played example.

Run from the repo root:
    /opt/miniconda3/bin/python tools/product-live/stills.py OUT_DIR [--only web,cli,fallback] [--at 11:09] [--port N] [--browser PATH]

Each scene plays demo/sessions/example into its own new folder under $TMPDIR up to --at (the moment the product-drawn tool's `main`
scene uses: version 2 signed), makes a temp git repo as the team's project, serves the played copy with the page server
(--person jonathan, --project <that repo>, RELATE_SWITCHES_ON=product_drawn,product_live, RELATE_PRODUCT_LIVE_DIR a temp folder, never the
real cache) and takes 1440 x 900 pictures of #/product in headless Chromium (time zone UTC, Talk's chat hidden). The scenes:
  web       the project holds the tracked files of templates/clipboard (its dist/ web build included): the static build starts by itself;
            web-live-phone.png, then web-live-pins-selected.png with the Pins part picked in the left list
  cli       the project is tools/product-live/fixtures/cli (a tiny Python tool, `clip`): cli-before-run.png, press Run, type `list`,
            cli-live.png
  fallback  the project holds only a README.md: fallback-drawn.png
It calls no model (no key; the model's address is a closed port). It writes OUT_DIR/index.json and prints one line per scene. Every program it
starts is stopped by the process id it noted, also on Ctrl-C. Exit 0 only when all scenes got their expected line.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.getcwd(), "tools", "product-lead"))
import stills as base   # the product-lead tool: browser finding, play, waits, stopping by process id

REPO = base.REPO
WIDTH, HEIGHT = 1440, 900
SCENES = ("web", "cli", "fallback")
FIXTURES = os.path.join(REPO, "tools", "product-live", "fixtures")
LINE_OF = {"web": "Live: phone app's web build", "cli": "Live: command-line tool", "fallback": "Drawn from the plan"}
ENV_DROP = ("ANTHROPIC_API_KEY",)


def tmp(prefix):
    d = tempfile.mkdtemp(prefix=prefix, dir=os.environ.get("TMPDIR") or "/tmp")
    base.folders.append(d)
    return d


def git(repo, *args):
    done = subprocess.run(["git", "-c", "user.name=stills", "-c", "user.email=stills@example.invalid", "-c", "commit.gpgsign=false",
                           "-c", "core.hooksPath=/dev/null"] + list(args), cwd=repo, capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise base.Failure("git %s failed: %s" % (" ".join(args[:2]), " ".join(done.stderr.strip().splitlines()[-1:])))
    return done.stdout.strip()


def make_repo(files):
    """A temp git repo (branch main, one commit) holding `files`, a list of (relative path, source path)."""
    repo = tmp("product-live-project-")
    for rel, src in files:
        dst = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "The project")
    return repo


def tracked(subdir):
    out = subprocess.run(["git", "ls-files", subdir], cwd=REPO, capture_output=True, text=True, timeout=30).stdout.split("\n")
    return [(os.path.relpath(p, subdir), os.path.join(REPO, p)) for p in out if p]


def tree(folder):
    return [(os.path.relpath(os.path.join(d, f), folder), os.path.join(d, f))
            for d, ds, fs in os.walk(folder) for f in fs if "__pycache__" not in d and not f.endswith(".pyc")]


def play_to(at):
    folder = tmp("product-live-")
    play = base.start("play to %s" % at, ["-m", "gatekeeper.session", "play", base.SESSION, "--into", folder, "--pace", base.pace_for(at)])
    base.PlayLog(play)
    base.wait_until(lambda: os.path.isdir(os.path.join(folder, "jonathan", "graph")) or play.poll() is not None, "the played copy's graph folder", 40)
    return play, folder


def serve(folder, port, project, live_dir):
    iso_home = tmp("product-live-home-")
    server = base.start("product live page server on port %d" % port,
                        ["-c", "import sys; from datetime import datetime, timezone; from gatekeeper import demostate, pageserver; "
                               "demostate.utcnow = lambda: %s; sys.exit(pageserver.main(sys.argv[1:]))" % base.CLOCK,
                         os.path.join(folder, "jonathan"), "--port", str(port), "--person", "jonathan", "--project", project],
                        log_path=os.path.join(folder, "pageserver-%d.log" % port),
                        extra_env={"RELATE_SWITCHES_ON": "product_drawn,product_live", "RELATE_PRODUCT_LIVE_DIR": live_dir,
                                   "HOME": iso_home, "RELATE_NO_BROWSER": "1", "PLAYWRIGHT_BROWSERS_PATH": base.CACHE})   # the isolated HOME hides Playwright's cache from the part measure

    def answers():
        if server.poll() is not None:
            raise base.Failure("The page server stopped early.")
        try:
            base.get_json(port, "/api/changes")
            return True
        except Exception:
            return False
    base.wait_until(answers, "the page server to answer /api/changes", 40, 0.2)
    return server


def wait_for_time(port, at):
    def at_time():
        got = base.newest_record(port)
        if got is None:
            return False
        target = got.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
        return got >= target - base.datetime.timedelta(seconds=90)
    base.wait_until(at_time, "the played copy to hold the records up to %s" % at, 150, 0.3)


def line_of(page):
    return page.evaluate("() => { const e = document.querySelector('.pd-foot .pd-shows .pd-shows-t'); return e ? e.textContent.trim() : ''; }")


def settled(page, ready, what):
    """Waits for `ready` (a JS expression), the fonts and 0.8 s of an unchanged screen."""
    state = {"last": None, "since": 0.0}

    def test():
        if not page.evaluate("() => !!document.querySelector('.pd .pd-pr') && document.fonts.status === 'loaded' && !!(%s)" % ready):
            state["last"] = None
            return False
        html = page.evaluate("() => document.querySelector('.pd').innerHTML")
        now = time.monotonic()
        if html != state["last"]:
            state["last"], state["since"] = html, now
            return False
        return now - state["since"] >= 0.8
    base.wait_until(test, what, 60)


def shoot(page, out, name, files):
    path = os.path.join(out, name)
    page.screenshot(path=path)
    files.append(name)
    base.say("Took %s." % path)


def version_id(port):
    return [c for c in base.get_json(port, "/api/changes")["changes"] if c.get("current")][0]["id"]


def open_product(ctx, folder, project, at, hash_="#/product/requirements"):
    play, folder = play_to(at) if folder is None else (None, folder)
    port = ctx["port"]()
    live_dir = tmp("product-live-cache-")
    server = serve(folder, port, project, live_dir)
    wait_for_time(port, at)
    if play:
        base.stop_one(play)
    page = ctx["page"]()
    page.goto("http://localhost:%d/%s" % (port, hash_))
    return port, server, page


def scene_web(ctx, at, out):
    project = make_repo(tracked("templates/clipboard"))
    play, folder = play_to(at)
    port, server, page = open_product(ctx, folder, project, at)
    base.stop_one(play)
    ver = version_id(port)
    def clipboard():   # the live page is another origin (127.0.0.1), so it is read through Playwright's frame, not from the page's script
        try:
            f = page.query_selector("iframe.pl-iframe").content_frame()
            return bool(f and f.evaluate("() => /Clipboard/.test(document.body ? document.body.innerText : '')"))
        except Exception:
            return False
    base.wait_until(clipboard, "the iframe to show Clipboard's page", 60)
    settled(page, "document.querySelector('iframe.pl-iframe')", "the screen to settle")
    base.wait_until(lambda: line_of(page) == LINE_OF["web"], "the line under the frame to read %r (it reads %r)" % (LINE_OF["web"], line_of(page)), 60)
    base.wait_until(lambda: base.get_json(port, "/api/product/live?version=" + ver).get("measure") in ("done", "failed"), "the part overlay's measure to finish", 90, 0.5)
    answer = base.get_json(port, "/api/product/live?version=" + ver)
    settled(page, "true", "the screen to settle after the measure")
    time.sleep(1.0)
    settled(page, "true", "the screen to settle after the measure")
    files = []
    shoot(page, out, "web-live-phone.png", files)
    graph = base.get_json(port, "/api/graph?version=" + ver)
    pins = [i["id"] for i in graph["items"] if i["kind"] == "Choice" and i.get("name") == "Pins"]
    if not pins:
        raise base.Failure("The played copy has no part named Pins.")
    page.click(".pd .pd-pr[data-part=\"%s\"]" % pins[0])
    base.wait_until(lambda: page.evaluate("() => !!document.querySelector('.pd .pd-pr.pd-on')"), "the Pins row to light", 20)
    settled(page, "document.querySelector('.pd .pd-pr.pd-on')", "the screen to settle with Pins picked")
    shoot(page, out, "web-live-pins-selected.png", files)
    line = line_of(page)
    base.stop_one(server)
    return {"line": line, "files": files, "detail": "measure %s, %d parts placed, %d not placed" % (
        answer.get("measure"), len(answer.get("regions") or []), len(answer.get("not_placed") or []))}


def scene_cli(ctx, at, out):
    project = make_repo(tree(os.path.join(FIXTURES, "cli")))
    play, folder = play_to(at)
    port, server, page = open_product(ctx, folder, project, at)
    base.stop_one(play)
    settled(page, "[...document.querySelectorAll('.pd-foot button')].some(b => b.textContent.trim() === 'Run')", "the Run button")
    files = []
    shoot(page, out, "cli-before-run.png", files)
    page.click(".pd-foot button:has-text('Run')")
    screen = "() => document.querySelector('.pl-term') ? document.querySelector('.pl-term').innerText : ''"
    base.wait_until(lambda: "$ clip" in page.evaluate(screen), "the prompt `$ clip `", 40)
    page.click(".pl-term")
    page.keyboard.type("list", delay=40)
    page.keyboard.press("Enter")
    base.wait_until(lambda: "Flight BA 286" in page.evaluate(screen) and page.evaluate(screen).count("$ clip") >= 2, "the output of `list` and a new prompt", 40)
    settled(page, "true", "the terminal to settle")
    shoot(page, out, "cli-live.png", files)
    line = line_of(page)
    base.stop_one(server)
    return {"line": line, "files": files, "detail": "terminal text: %s" % " | ".join(l.strip() for l in page.evaluate(screen).splitlines() if l.strip())[:300]}


def scene_fallback(ctx, at, out):
    project = make_repo([("README.md", os.path.join(FIXTURES, "fallback", "README.md"))])
    play, folder = play_to(at)
    port, server, page = open_product(ctx, folder, project, at)
    base.stop_one(play)
    settled(page, "document.querySelector('.pd .pk-root') && !!document.querySelector('.pd-foot .pd-shows-t')", "the drawing")
    files = []
    shoot(page, out, "fallback-drawn.png", files)
    line = line_of(page)
    base.stop_one(server)
    return {"line": line, "files": files, "detail": ""}


SCENE_FUNCS = {"web": scene_web, "cli": scene_cli, "fallback": scene_fallback}


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    scenes = [n for n in args.only.split(",") if n] if args.only else list(SCENES)
    for n in scenes:
        if n not in SCENES:
            raise base.Failure("--only names %s; got %r." % (", ".join(SCENES), n))
    if not re.fullmatch(r"\d\d:\d\d", args.at):
        raise base.Failure("--at takes an HH:MM time; got %r." % args.at)
    results, errors = {}, []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = base.pick_browser(pw, args.browser)
        base.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        base.say("Started headless Chromium at %dx%d, time zone UTC." % (WIDTH, HEIGHT))
        try:
            for n in scenes:
                base.say("Scene %s." % n)
                context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, timezone_id="UTC")
                context.add_init_script("try { localStorage.setItem('%s', '0'); } catch (e) {}" % base.DOCK_KEY)
                page = context.new_page()
                page.on("console", lambda m, n=n: errors.append("%s: console: %s" % (n, m.text)) if m.type == "error" else None)
                page.on("pageerror", lambda e, n=n: errors.append("%s: page error: %s" % (n, e)))
                ctx = {"page": lambda page=page: page, "port": lambda: args.port or base.free_port()}
                try:
                    got = SCENE_FUNCS[n](ctx, args.at, out)
                    ok = got["line"] == LINE_OF[n]
                    results[n] = dict(got, expected=LINE_OF[n], passed=ok,
                                      reason="" if ok else "the line reads %r, not %r" % (got["line"], LINE_OF[n]))
                except base.Failure as e:
                    results[n] = {"line": "", "files": [], "expected": LINE_OF[n], "passed": False, "reason": str(e), "detail": ""}
                finally:
                    context.close()
                    for _, p in reversed(base.children):   # one page server at a time: this scene's is stopped before the next starts
                        base.stop_one(p)
                r = results[n]
                base.say("%s: %s - line %r - %s%s" % (n, "PASS" if r["passed"] else "FAIL", r["line"], ", ".join(r["files"]) or "no pictures",
                                                      "" if r["passed"] else " - " + r["reason"]))
        finally:
            browser.close()
    with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as fh:
        json.dump({"commit": base.commit(), "clock": "page server clock 2026-12-11T18:00Z; time zone UTC; example played to %s" % args.at,
                   "scenes": results, "page_errors": errors}, fh, indent=2)
        fh.write("\n")
    return errors, results


def main():
    ap = argparse.ArgumentParser(description="Product live stills: the running web build, the terminal, the plain fallback.")
    ap.add_argument("out_dir")
    ap.add_argument("--only", help="some scenes, comma-separated: %s (default all)" % ", ".join(SCENES))
    ap.add_argument("--at", default="11:09", help="a UTC clock time on the example's day (default 11:09, version 2 signed)")
    ap.add_argument("--port", type=int, default=0, help="the page server's port (a free one by default; never 8770 or 8765)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    args = ap.parse_args()
    if args.port in (8770, 8765):
        sys.exit("Ports 8770 and 8765 are never used.")
    for k in ENV_DROP:
        os.environ.pop(k, None)   # no model is called: no key, and any address it asked would be a closed port here
    os.environ["RELATE_ANTHROPIC_URL"] = "http://127.0.0.1:9/v1/messages"
    signal.signal(signal.SIGTERM, lambda *_: base.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: base.interrupted.append("INT"))
    code = 0
    try:
        errors, results = run(args)
        for e in errors:
            base.say("PROBLEM: " + e)
        code = 0 if results and all(r["passed"] for r in results.values()) else 1
    except base.Failure as e:
        base.say("Failed: %s" % e)
        code = 1
    except KeyboardInterrupt:
        base.say("Interrupted.")
        code = 1
    except Exception as e:
        base.say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not base.stop_children():
            code = 1
        for d in base.folders:
            shutil.rmtree(d, ignore_errors=True)
        base.say("Removed the temporary folders.")
    sys.exit(code)


if __name__ == "__main__":
    main()
