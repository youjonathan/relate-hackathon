"""Checks the judges' no-install page (web/index.html) in a headless browser.

Run from anywhere:
    /opt/miniconda3/bin/python tools/web-check/check.py OUT_DIR [--only-page] [--answers-stub FILE] [--browser PATH]

It serves the repo with Python's http.server on 127.0.0.1 (a free port from 8841 up) AT A SUB-PATH,
as GitHub Pages does (the page is at /relate-hackathon/web/), opens the page at 1440x900, waits for
the replay and prints one line per check, PASS or FAIL with why. Pictures go into OUT_DIR. It exits 1
on any failure. The browser is headless only. tools/web-check/README.md has the rest.
"""
import argparse
import glob
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SESSION = "example"
WIDTH, HEIGHT = 1440, 900
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL_PATH = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
LOAD_LIMIT = 60000       # ms the replay may take to be ready
SCREEN_LIMIT = 15000     # ms a screen may take to show what it should (the app polls every 1 to 2 s)
OUTSIDE = re.compile(r"^https://fonts\.(googleapis|gstatic)\.com/")   # the app's Google Fonts link; fails when offline
ANSWERS = "/web/answers/"

results = []             # (name, ok, why)
servers = []             # (Popen, folder or None), stopped in the end


def say(line):
    print(line, flush=True)


def record(name, ok, why=""):
    results.append((name, ok, why))
    say(("PASS  " if ok else "FAIL  ") + name + ("" if ok else ": " + why))


def free_port(start=8841, stop=8849):
    for port in range(start, stop + 1):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise SystemExit("No free port from %d to %d." % (start, stop))


def serve(folder):
    """Starts http.server on a free port over `folder`; returns (port, process)."""
    port = free_port()
    p = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", folder],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    servers.append(p)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return port, p
        except OSError:
            time.sleep(0.1)
    raise SystemExit("The static server did not start on port %d." % port)


def pick_browser(pw, given):
    """Returns the Chromium headless shell to launch (None for Playwright's own)."""
    if given:
        if not os.path.isfile(given):
            raise SystemExit("The browser given with --browser does not exist: %s" % given)
        return given
    own = re.search(r"-(\d+)/", pw.chromium.executable_path)
    mine = os.path.join(CACHE, "chromium_headless_shell-%s" % own.group(1), SHELL_PATH) if own else ""
    if os.path.isfile(mine):
        return None
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL_PATH)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    if not builds:
        raise SystemExit("No Chromium headless shell found in %s; install one with Playwright or give one with --browser PATH." % CACHE)
    return builds[-1]


def load_replay():
    with open(os.path.join(REPO, "web", "sessions", SESSION, "replay.json"), encoding="utf-8") as f:
        replay = json.load(f)
    with open(os.path.join(REPO, "web", "sessions", "index.json"), encoding="utf-8") as f:
        index = json.load(f)
    return replay, index


class Watch:
    """The console errors, page errors, failed requests and 4xx/5xx answers of one page."""

    def __init__(self, page, only_page):
        self.problems = []
        self.only_page = only_page
        page.on("console", self.console)
        page.on("pageerror", lambda e: self.problems.append("page error: %s" % e))
        page.on("requestfailed", lambda r: self.failed(r.url, r.failure))
        page.on("response", lambda r: self.failed(r.url, "status %d" % r.status) if r.status >= 400 else None)

    def console(self, m):
        # "Failed to load resource" lines carry no address; the failed request or answer is reported by its own event
        if m.type == "error" and not m.text.startswith("Failed to load resource"):
            self.problems.append("console error: %s" % m.text)

    def failed(self, url, why):
        if OUTSIDE.match(url):
            return
        if self.only_page and ANSWERS in url:
            return    # the answers (web/answers/*.js) are other pieces of the build
        self.problems.append("%s (%s)" % (url, why))


def wait_ready(page, limit=LOAD_LIMIT):
    page.wait_for_selector("body[data-rp-state]:not([data-rp-state=loading])", timeout=limit, state="attached")
    state = page.get_attribute("body", "data-rp-state")
    if state != "ready":
        raise AssertionError("the page says: %s" % page.inner_text("#rp-status"))


def wait_text(page, needle, limit=SCREEN_LIMIT, absent=False):
    page.wait_for_function("([n, absent]) => document.body.innerText.includes(n) !== absent", arg=[needle, absent], timeout=limit)


def go(page, hash_):
    page.evaluate("h => { location.hash = h; }", hash_)


def set_slider(page, seconds):
    page.evaluate("""s => { const el = document.getElementById('rp-slider'); el.value = String(s);
        el.dispatchEvent(new Event('input', {bubbles: true})); }""", seconds)


def shot(page, out, name, clip=None):
    path = os.path.join(out, name)
    page.screenshot(path=path, clip=clip)
    return path


def run_query(page, text=None, button=None):
    """Runs a query from the drawer (by its button number, or typed); returns (columns, rows, error text)."""
    if page.is_hidden("#rp-drawer"):
        page.click("#rp-queries-btn")
    if button is not None:
        page.click('[data-q="%d"]' % button)
    else:
        page.fill("#rp-d-box", text)
        page.click("#rp-d-run")
    page.wait_for_function("() => document.querySelector('#rp-d-out table') || document.querySelector('#rp-d-err, .rp-d-err') || /Done|Reset/.test(document.getElementById('rp-d-out').innerText)", timeout=10000)
    err = page.query_selector(".rp-d-err")
    if err:
        return [], [], err.inner_text()
    cols = page.eval_on_selector_all("#rp-d-out th", "els => els.map(e => e.innerText)")
    rows = page.eval_on_selector_all("#rp-d-out tbody tr", "trs => trs.map(t => [...t.children].map(c => c.innerText))")
    return cols, rows, ""


def check(name, fn):
    try:
        fn()
        record(name, True)
    except Exception as e:   # a failed assertion or a Playwright timeout: one line with the reason
        why = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        record(name, False, why[:300])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", help="the folder the pictures go into")
    ap.add_argument("--only-page", action="store_true", help="only the checks that do not need the app's answers (web/answers/*.js)")
    ap.add_argument("--answers-stub", help="a script to load in place of web/answers/labels.js, to try the screen checks before the answers exist")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright

    replay, index = load_replay()
    first = int(round(time_ms(replay["first_at"]) / 1000))
    last = int(round(time_ms(replay["last_at"]) / 1000))
    signs = [s["at"] for s in replay["steps"] if s["at"] and s["entry"] and s["entry"]["record"]["action"]["action"] == "change_of_mind"]
    distinct = sorted({s["at"] for s in replay["steps"] if s["at"]})
    sign_at = signs[-1]

    tmp = tempfile.mkdtemp(prefix="web-check-")
    link = os.path.join(tmp, "relate-hackathon")
    os.symlink(REPO, link)    # the page is at /relate-hackathon/web/, as on GitHub Pages
    browser = None
    try:
        sub_port, _ = serve(tmp)
        top_port, _ = serve(REPO)
        base = "http://127.0.0.1:%d/relate-hackathon/web/" % sub_port
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=pick_browser(pw, args.browser), headless=True)
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
            watch = Watch(page, args.only_page)
            if args.answers_stub:
                page.route("**/web/answers/labels.js", lambda r: r.fulfill(path=args.answers_stub, content_type="text/javascript"))
            say("Page at %s" % base)

            def load():
                page.goto(base)
                wait_ready(page)
            check("load: the page opens at a sub-path and the replay is ready", load)
            ready = page.get_attribute("body", "data-rp-state") == "ready"
            if not ready:
                say("The page did not load, so the checks that need it are marked failed.")

            def need(fn):
                def wrapped():
                    if not ready:
                        raise AssertionError("the page did not load")
                    fn()
                return wrapped

            # ---- the control bar ----
            def bar():
                title = [s for s in index["sessions"] if s["name"] == SESSION][0]
                assert page.inner_text("#rp-title") == title["title"], "title is %r" % page.inner_text("#rp-title")
                assert page.inner_text("#rp-note").strip() == title["note"].strip(), "the note is not the session's note"
                assert "Relate is running in this page" in page.inner_text("#rp-status"), "no one-line statement of what is happening"
                assert page.get_attribute("body", "data-rp-state") == "ready"
                assert page.inner_text("#rp-time").strip(), "no current time"
                assert page.inner_text("#rp-step").startswith("Step %d of %d" % (len(replay["steps"]) - 1, len(replay["steps"]) - 1)), \
                    "the step line is %r" % page.inner_text("#rp-step")
                assert "maya" in page.inner_text("#rp-step"), "the step line does not say who"
                # the page opens at the end of the session on the Graph
                assert page.evaluate("location.hash") == "#/graph", "the page does not open on the Graph"
                assert int(page.input_value("#rp-slider")) == last - first, "the slider is not at the end"
                shot(page, out, "control-bar.png", clip={"x": 0, "y": 0, "width": WIDTH, "height": 100})
            check("control bar: title, note, one-line status, time, step line; opens at the end on the Graph", need(bar))

            def switch():
                links = page.eval_on_selector_all("#rp-switch a", "as => as.map(a => a.getAttribute('href'))")
                assert links == ["?session=%s" % s["name"] for s in index["sessions"]], "switch links are %r" % links
                page.click('#rp-switch a[href="?session=%s"]' % SESSION)
                wait_ready(page)
                assert "session=%s" % SESSION in page.evaluate("location.search")
            check("session switch: a link per session in index.json; choosing one reloads it", need(switch))

            # ---- the slider, the steps, Play ----
            def slider():
                assert int(page.get_attribute("#rp-slider", "max")) == last - first, "the slider does not span first_at to last_at"
                ticks = page.eval_on_selector_all("#rp-ticks .rp-tick", "ts => ts.length")
                assert ticks == len(distinct), "%d ticks for %d step times" % (ticks, len(distinct))
                sign = page.eval_on_selector_all("#rp-ticks .rp-tick.sign", "ts => ts.length")
                assert sign == len(signs), "%d marked signed changes, expected %d" % (sign, len(signs))
                set_slider(page, 0)
                assert page.inner_text("#rp-step").startswith("Step 1 of"), page.inner_text("#rp-step")
                t0 = page.inner_text("#rp-time")
                set_slider(page, last - first)
                assert page.inner_text("#rp-step").startswith("Step 89 of"), page.inner_text("#rp-step")
                assert page.inner_text("#rp-time") != t0, "the time did not move"
            check("slider: spans the session, ticks at the steps, moving it moves the step and the time", need(slider))

            def buttons():
                set_slider(page, last - first)
                page.click("#rp-back")
                assert page.inner_text("#rp-step").startswith("Step 88 of"), page.inner_text("#rp-step")
                page.click("#rp-fwd")
                assert page.inner_text("#rp-step").startswith("Step 89 of"), page.inner_text("#rp-step")
                assert page.is_disabled("#rp-fwd"), "step forward is open at the end"
                set_slider(page, 0)
                assert page.is_disabled("#rp-back"), "step back is open at the start"
            check("step back and step forward", need(buttons))

            def play():
                at = lambda: int(page.input_value("#rp-slider"))
                # real time inside the 30 s before to 40 s after a signed change of mind
                set_slider(page, 0)
                page.click("#rp-play")
                assert page.inner_text("#rp-play") == "Pause"
                v0 = at()
                page.wait_for_timeout(2000)
                moved = at() - v0
                page.click("#rp-play")
                assert page.inner_text("#rp-play") == "Play", "Play does not come back after Pause"
                assert 1 <= moved <= 4, "inside the window the clock moved %d s in 2 s, expected about 2" % moved
                # fast in a quiet stretch (just after the first signing's 40 s)
                set_slider(page, 45)
                v0 = at()
                page.click("#rp-play")
                page.wait_for_timeout(1500)
                page.click("#rp-play")
                moved = at() - v0
                assert moved >= 20, "in a quiet stretch the clock moved only %d s in 1.5 s" % moved
                # at the end it stops by itself
                set_slider(page, last - first - 3)
                page.click("#rp-play")
                page.wait_for_function("() => document.getElementById('rp-play').innerText.trim() === 'Play'", timeout=8000)
                assert at() == last - first, "Play stopped before the end"
            check("Play: real time around a signed change, fast through quiet stretches, stops at the end", need(play))

            # ---- the query drawer ----
            def drawer():
                page.click("#rp-queries-btn")
                assert page.is_visible("#rp-drawer")
                n = page.eval_on_selector_all("#rp-d-list [data-q]", "bs => bs.length")
                assert n == 5, "%d queries listed, expected the five of docs/look-at-the-graph.md" % n
                shown = page.inner_text("#rp-d-id")
                m = re.search(r"version-[\w-]+", shown)
                assert m, "no version id shown: %r" % shown
                newest = [s for s in replay["steps"] if s["entry"] and s["entry"]["record"]["action"]["action"] == "change_of_mind"][-1]
                assert m.group(0) in newest["entry"]["record"]["action"]["statement"], "%s is not the newest signed version" % m.group(0)
                cols, rows, err = run_query(page, button=1)
                assert not err, err
                assert cols == ["helper", "work"], "columns %r" % cols
                assert sorted(r[0] for r in rows) == ["agent-priya-claude1", "agent-theo-codex1"], "rows %r" % rows
                shot(page, out, "drawer-query.png")
                for i in (0, 2, 3, 4):
                    cols, rows, err = run_query(page, button=i)
                    assert not err and cols and rows, "query %d: %s" % (i + 1, err or "no rows")
            check("drawer: the five queries from the docs, the version id shown, one click runs one, a plain table", need(drawer))

            def typed():
                cols, rows, err = run_query(page, text="MATCH (a:Agent) RETURN count(a) AS agents")
                assert not err and cols == ["agents"] and rows == [["5"]], "got %r %r %r" % (cols, rows, err)
                cols, rows, err = run_query(page, text="MATCH (")
                assert err.strip(), "an engine error shows no text"
                shot(page, out, "drawer-typed.png")
            check("drawer: a typed query runs; an engine error is shown as text", need(typed))

            def reset():
                _, _, err = run_query(page, text="CREATE (:Zzz {id: 'z1'})")
                assert not err, "the write was refused: %s" % err
                cols, rows, err = run_query(page, text="MATCH (z:Zzz) RETURN count(z) AS n")
                assert rows == [["1"]], "the written item is not there: %r %r" % (rows, err)
                page.click("#rp-d-reset")
                page.wait_for_function("() => /Reset/.test(document.getElementById('rp-d-out').innerText)", timeout=20000)
                cols, rows, err = run_query(page, text="MATCH (z:Zzz) RETURN count(z) AS n")
                assert rows == [["0"]], "Reset left the written item: %r %r" % (rows, err)
                cols, rows, err = run_query(page, text="MATCH (a:Agent) RETURN count(a) AS agents")
                assert rows == [["5"]], "after Reset the session's agents are not all there: %r" % rows
                shot(page, out, "drawer-reset.png")
                page.click("#rp-d-close")
            check("Reset: undoes what a judge wrote and replays the session to the shown time", need(reset))

            def shim():
                got = page.evaluate("""async () => {
                    const post = await fetch('/api/drafts', {method: 'POST', body: '{}'});
                    const passkey = await fetch('/api/passkey');
                    const other = await fetch('/api/demo');
                    const own = await fetch('page.css');
                    return [post.status, await post.json(), passkey.status, await passkey.json(), other.status, own.status];
                }""")
                assert got[0] == 501 and got[1]["ok"] is False and "saved session" in got[1]["reason"], "POST answered %r" % got[:2]
                assert got[2] == 503 and got[3]["ok"] is False and "--person" in got[3]["reason"], "/api/passkey answered %r" % got[2:4]
                assert got[4] == 501, "an unknown /api/ route answered %r" % got[4]
                assert got[5] == 200, "an address outside /api/ did not reach the real fetch: %r" % got[5]
            check("shim: POSTs and unknown /api/ routes answer 501, /api/passkey as with no person, other addresses untouched", need(shim))

            def failure():
                ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    p2 = ctx.new_page()
                    p2.route("**/relate_bg.wasm", lambda r: r.abort())
                    p2.goto(base)
                    p2.wait_for_selector("body[data-rp-state=failed]", timeout=30000)
                    line = p2.inner_text("#rp-status")
                    assert "WebAssembly" in line and "http.server" in line, "the line is %r" % line
                finally:
                    ctx.close()
            check("a build that will not load: one line says what failed and the command to run locally", failure)

            # ---- the screens (they need web/answers/*.js) ----
            if not args.only_page:
                def screens_ready():
                    set_slider(page, last - first)

                def graph_end():
                    screens_ready()
                    go(page, "#/graph")
                    page.wait_for_function("() => document.querySelectorAll('.bh').length >= 5", timeout=SCREEN_LIMIT)
                    for word in ("Stopped after", "Warned after", "Carried on after"):
                        wait_text(page, word)
                    shot(page, out, "graph-end.png")
                check("Graph at the end: five helpers, stopped, warned and carried on", need(graph_end))

                def product():
                    go(page, "#/product")
                    for word in ("In it now", "How it got here"):
                        wait_text(page, word)
                    shot(page, out, "product.png")
                check("Product", need(product))

                newest = {}

                def change():
                    newest["id"] = page.evaluate("async () => (await (await fetch('/api/changes')).json()).changes[0].id")
                    go(page, "#/change/" + newest["id"])
                    for word in ("Stopped", "Warned", "Carried on"):
                        wait_text(page, word)
                    shot(page, out, "change.png")
                check("the page for the newest change: helpers sorted into Stopped, Warned and Carried on", need(change))

                def helpers():
                    go(page, "#/helpers")
                    for name in ("maya-opencode", "priya-claude", "theo-codex-1", "theo-codex-2"):
                        wait_text(page, name)
                    shot(page, out, "helpers.png")
                check("AI helpers", need(helpers))

                def mid_light():
                    s = int(round(time_ms(sign_at) / 1000)) - first
                    go(page, "#/graph")
                    set_slider(page, s + 1)    # one second after the signing: nobody has heard
                    wait_text(page, "Stopped after", absent=True)
                    wait_text(page, "Not heard yet")
                    set_slider(page, s + 10)   # three seconds after the four helpers heard; the fifth has not
                    wait_text(page, "Stopped after 7 s")
                    wait_text(page, "Not heard yet")
                    shot(page, out, "graph-mid-light.png")
                    set_slider(page, last - first)
                check("slider just after the newest change is signed: the Graph mid-light", need(mid_light))

            # ---- no errors ----
            def errors():
                assert not watch.problems, "; ".join(watch.problems[:5])
            check("no console error or failed request", errors)

            # ---- the repo's top folder ----
            def top():
                p3 = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    w3 = Watch(p3, args.only_page)
                    p3.goto("http://127.0.0.1:%d/web/" % top_port)
                    wait_ready(p3)
                    cols, rows, err = run_query(p3, button=1)
                    assert not err and rows, "a query from the top folder: %s" % (err or "no rows")
                    assert not w3.problems, "; ".join(w3.problems[:5])
                finally:
                    p3.close()
            check("served from the repo's top folder: loads, a query runs, no errors", top)
            browser.close()
            browser = None
    finally:
        if browser:
            browser.close()
        for p in servers:
            p.terminate()
            p.wait(timeout=10)
        os.unlink(link)    # the link only, never the repo behind it
        os.rmdir(tmp)

    bad = [r for r in results if not r[1]]
    say("%d of %d checks passed. Pictures in %s." % (len(results) - len(bad), len(results), out))
    return 1 if bad else 0


def time_ms(text):
    import datetime
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000


if __name__ == "__main__":
    sys.exit(main())
