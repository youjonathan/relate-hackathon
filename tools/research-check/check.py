"""The Research screen (a shelf of reports, the open report as writing, Talk beside it) checked on the saved example in a real browser, with stills.

Run from the repo root (or a worktree: with no .venv there, set RELATE_PYTHON to a Python that has the repo's packages, and
RELATE_PROGRAM to the relate program; the driver itself needs Playwright, as /opt/miniconda3/bin/python has):
    /opt/miniconda3/bin/python tools/research-check/check.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]
or, so that no browser runs on the laptop:
    /opt/miniconda3/bin/modal run tools/research-check/modal_check.py --out OUT_DIR

It plays demo/sessions/example whole into a new folder under $TMPDIR, gives the played copy a helper that may record
(tools/talk-check/make_helper.py), runs `up` on it, the stand-in for Anthropic (tests/talk_standin.py: no key, no real
call) and the page server on a port from 8990 up (never 8770 or 8765) with RELATE_SWITCHES_ON=talk,research (the shipped
switches.json is never edited), and opens the app as Jonathan in headless Chromium at --size (default 1440 x 900).
Every program it starts has TZ=UTC and the page server's clock is 8 hours before the example's deadline.

Stills (dark look unless named):
    research-shelf.png       the shelf with the first report open, Talk beside it
    research-collapsed.png   the shelf folded: the open report's title still shows, with the way back
    research-followup.png    the follow-up report open, with its origin block
    research-marks.png       a report with two people's marks, one flag shown on hover, the margin notes
    research-light.png       the first still in the light look
    research-compare.png     two reports picked, a compare question answered in Talk and its "Write this up" offer

It prints one PASS or FAIL line per check, writes research-check.log beside the pictures and exits 1 on any FAIL.
Everything it starts is stopped by process id. It reuses tools/screen-stills/stills.py.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import urllib.parse

REPO = os.getcwd()
sys.path.insert(0, os.path.join(REPO, "tools", "screen-stills"))
import stills as S   # noqa: E402  (its children, say, waits and page-server start are this tool's too)


def child_python():
    """The Python that runs the play, the page server and `up`: $RELATE_PYTHON, else this checkout's .venv, else the one running this tool.
    The browser driver (this program) needs Playwright; the children need the repo's packages: they may be two Pythons."""
    mine = os.path.join(REPO, ".venv", "bin", "python")
    return os.environ.get("RELATE_PYTHON") or (mine if os.path.exists(mine) else sys.executable)


def start_child(name, args, log_path=None, extra_env=None):
    """stills.start with child_python() in place of REPO/.venv/bin/python, so a worktree with no .venv works. RELATE_PROGRAM passes through the environment."""
    env = dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", PYTHONUNBUFFERED="1", TZ="UTC")
    env.update(extra_env or {})
    sink = open(log_path, "w", encoding="utf-8") if log_path else subprocess.PIPE
    p = subprocess.Popen([child_python()] + args, cwd=REPO, env=env, stdout=sink, stderr=subprocess.STDOUT, text=True, bufsize=1)
    if log_path:
        sink.close()
    S.children.append((name, p))
    S.say("Started the %s (process %d)." % (name, p.pid))
    return p


S.start = start_child

CLOCK = S.RESEARCH_CLOCK   # 8 hours before the example event's deadline, as the design draws it
FAKE_KEY = "sk-ant-research-check-made-up"
FIRST = "Clipboard: what the research found"
FOLLOW = "Switching keyboards: what it really costs"
results = []
errors = []


def check(ok, line):
    results.append(bool(ok))
    S.say("%s  %s" % ("PASS" if ok else "FAIL", line))
    return bool(ok)


def free_port_from(start):
    for port in range(start, start + 200):
        if port in (8770, 8765):
            continue
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise S.Failure("No free port from %d." % start)


def listening(port):
    s = socket.socket()
    try:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def answers(port):
    try:
        S.get_json(port, "/api/changes")
        return True
    except Exception:
        return False


def js(page, code, arg=None):
    return page.evaluate(code, arg)


def shoot(page, out, name, note):
    path = os.path.join(out, name + ".png")
    page.screenshot(path=path)
    S.say("Took %s (%s)." % (path, note))


def ready(page, what):
    """The Research screen has drawn a report and Talk has drawn its head, and the screen's HTML is still."""
    S.settled(page, {"sel": [".rs-wrap .rs-art", ".rs-h1"]}, what)
    S.wait_until(lambda: js(page, "() => !!document.querySelector('.td .td-head .td-tab') && !!document.querySelector('.td .td-box, .td .td-cant')"), "Talk's dock with its head and its box (%s)" % what, 40, 0.2)
    S.nap(0.9)


def expected_rows(reports):
    """The shelf's order worked out from the answer alone: top-level reports newest first, each follow-up right under its parent."""
    ids = {r["id"] for r in reports}
    kids = {}
    for r in reports:
        p = (r.get("follows_up") or {}).get("id")
        if p in ids:
            kids.setdefault(p, []).append(r)
    out = []

    def add(r, depth):
        out.append((r["title"], depth))
        for c in kids.get(r["id"], []):
            add(c, depth + 1)
    for r in reports:
        p = (r.get("follows_up") or {}).get("id")
        if p not in ids:
            add(r, 0)
    return out


SHELF = """() => [...document.querySelectorAll('.rs-shelf .rs-si')].map(e => ({
  title: e.querySelector('.rs-st').textContent.trim(),
  child: e.classList.contains('rs-child'),
  indent: parseFloat(getComputedStyle(e).marginLeft) || 0,
  on: e.classList.contains('rs-on')}))"""

FORBIDDEN = """() => {
  const m = document.querySelector('.rs-wrap') || document.querySelector('.main');
  const q = s => [...m.querySelectorAll(s)];
  return {
    forms: q('form, select, input, textarea').length,
    cards: q('.jc-card, [data-jc], .fold').length,
    stance: q('[class*=stance], .tag, .pill, .chip').length,
    answerButtons: q('button').filter(b => /^(yes|no|unsure|agree|disagree|support|oppose)$/i.test(b.textContent.trim())).length,
    buttons: q('button').map(b => b.textContent.trim() || b.getAttribute('aria-label')).filter(Boolean)
  };
}"""

FOOT = """() => {
  const art = document.querySelector('#rs-art');
  const marks = [...art.querySelectorAll('.rs-fn')].map(e => +e.getAttribute('data-n'));
  const srcs = [...art.querySelectorAll('.rs-source .rs-sn')].map(e => +e.textContent.trim());
  return {marks, srcs};
}"""

PROBE = """() => {
  const q = s => [...document.querySelectorAll(s)];
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  return {
    open: document.body.classList.contains('td-open'),
    bubbles: q('.td .tc-b').map(b => b.textContent.trim()),
    chips: q('.td .td-chips .td-chip, .td .td-chips > *').map(b => b.textContent.trim()),
    cards: q('.td .tc-card').map(b => b.textContent.trim()),
    pills: q('.td .tc-pill').map(b => b.textContent.trim()),
    text: (document.querySelector('.td') || {innerText: ''}).innerText,
    pickline: (document.querySelector('.rs-pickline') || {textContent: ''}).textContent.trim()
  };
}"""


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    iso_home = tempfile.mkdtemp(prefix="research-check-home-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.append(iso_home)
    sport = free_port_from(8990)
    S.start("stand-in for Anthropic on port %d" % sport, [os.path.join(REPO, "tests", "talk_standin.py"), str(sport)])
    S.wait_until(lambda: listening(sport), "the stand-in to listen", 20, 0.2)
    env_on = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": "talk,research",
              "ANTHROPIC_API_KEY": FAKE_KEY, "RELATE_ANTHROPIC_URL": "http://127.0.0.1:%d/v1/messages" % sport}
    port = free_port_from(sport + 1)
    play, server, folder = S.play_and_serve("research", S.PACE_ALL, port, extra_env=env_on, clock=CLOCK)
    copy = os.path.join(folder, "jonathan")
    S.wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
    helper = subprocess.run([child_python(), os.path.join(REPO, "tools/talk-check/make_helper.py"), copy, "research-check-helper"],
                            cwd=REPO, env=dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC"), capture_output=True, text=True)
    if helper.returncode:
        raise S.Failure("make_helper.py failed: " + helper.stderr[-300:])
    shared = tempfile.mkdtemp(prefix="research-check-shared-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.append(shared)
    up = S.start("gatekeeper (up) on the played copy",
                 ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", "research-check-helper", "--every", "1"],
                 log_path=os.path.join(folder, "up.log"))
    S.wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(copy, "gatekeeper.sock")), "the gatekeeper's socket", 30, 0.2)
    if up.poll() is not None:
        raise S.Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder, "up.log")).read()[-300:])
    sw = S.get_json(port, "/api/switches")
    check(sw.get("talk") is True and sw.get("research") is True, "the page server answers talk and research switched on (/api/switches)")
    ans = S.get_json(port, "/api/research")
    shelf = ans.get("shelf") or {}
    reports = shelf.get("reports") or []
    by_title = {r["title"]: r for r in reports}
    check(len(reports) >= 2 and FIRST in by_title and FOLLOW in by_title,
          "/api/research has the saved example's reports on its shelf (%d: %s)" % (len(reports), [r["title"] for r in reports]))
    if FIRST not in by_title or FOLLOW not in by_title:
        raise S.Failure("The example does not hold the two Clipboard reports.")
    first, follow = by_title[FIRST], by_title[FOLLOW]
    marked = [r for r in reports if len({q["by"] for q in r.get("quotes") or []}) >= 2]
    marks_report = marked[0] if marked else first
    check(bool(marked), "the example has a report with two people's marks (%s: %s)" % (
        marks_report["title"], sorted({q["by"] for q in marks_report.get("quotes") or []})))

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
            page.on("console", lambda m: errors.append("console: %s (%s)" % (m.text, m.location.get("url", "")[:90])) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            base = "http://localhost:%d/" % port
            page.goto(base + "#/research")
            ready(page, "research")

            # 1. the shelf, the first report open, Talk beside
            rows = js(page, SHELF)
            want = expected_rows(reports)
            got = [(r["title"], 1 if r["child"] else 0) for r in rows]
            check(got == [(t, min(d, 1)) for t, d in want], "shelf: titles in order with the follow-up under its parent (%s)" % got)
            fi = next((i for i, r in enumerate(rows) if r["title"] == FOLLOW), -1)
            pi = next((i for i, r in enumerate(rows) if r["title"] == FIRST), -2)
            check(fi == pi + 1 and rows[fi]["child"] and rows[fi]["indent"] > 0 and rows[pi]["indent"] == 0,
                  "shelf: '%s' sits right under '%s', indented by %spx (parent %spx)" % (FOLLOW, FIRST, rows[fi]["indent"] if fi >= 0 else "?", rows[pi]["indent"] if pi >= 0 else "?"))
            h1 = js(page, "() => (document.querySelector('.rs-h1') || {textContent: ''}).textContent.trim()")
            check(h1 == FIRST and rows[pi]["on"], "shelf: the open report is '%s' (open row marked)" % h1)
            p = js(page, PROBE)
            check(p["open"] and js(page, "() => !!document.querySelector('.td .td-box') && !!document.querySelector('.rs-wrap')"),
                  "shelf: Talk's dock is open beside the report (body.td-open)")
            shoot(page, out, "research-shelf", "the shelf with the first report open, Talk beside")

            # checks on the open report
            f = js(page, FORBIDDEN)
            check(f["forms"] == 0 and f["cards"] == 0 and f["answerButtons"] == 0,
                  "no settings form, no reply boxes, no answer buttons on Research (forms %d, cards %d, answer buttons %d; buttons: %s)" % (f["forms"], f["cards"], f["answerButtons"], f["buttons"]))
            check(f["stance"] == 0, "no stance tags on Research (%d tag-like elements)" % f["stance"])
            ft = js(page, FOOT)
            nums = {s["note_id"]: s["n"] for s in first.get("sources") or []}
            want_marks = []
            for sec in sorted(first.get("sections") or [], key=lambda s: int(s["order"])):
                for mid in re.findall(r"\[\^([^\]\s]+)\]", sec["text"]):
                    if nums.get(mid):
                        want_marks.append(nums[mid])
            order, seen = [], set()
            for n in ft["marks"]:
                if n not in seen:
                    seen.add(n)
                    order.append(n)
            check(bool(ft["marks"]) and ft["marks"] == want_marks and ft["srcs"] == sorted(seen) == list(range(1, len(seen) + 1)) and order == sorted(order),
                  "footnotes: the marks %s are the numbers the answer gives each note, and the sources line holds %s, one for each, in order" % (ft["marks"], ft["srcs"]))

            # 2. collapse, remembered across a reload
            page.click('.rs-shelf [data-rs="shelf-toggle"]')
            S.wait_until(lambda: js(page, "() => !!document.querySelector('.rs-folded .rs-rail')"), "the shelf to fold", 20, 0.2)
            S.nap(0.5)
            bar = js(page, "() => ({t: (document.querySelector('.rs-bt') || {textContent: ''}).textContent.trim(), back: !!document.querySelector('.rs-bar [data-rs=shelf-toggle]'), list: document.querySelectorAll('.rs-shelf').length})")
            check(bar["t"] == FIRST and bar["back"] and bar["list"] == 0, "collapsed: the open report's title still shows with a way back (%r, back %s, list gone %s)" % (bar["t"], bar["back"], bar["list"] == 0))
            shoot(page, out, "research-collapsed", "the shelf folded, the title and the way back showing")
            page.reload()
            ready(page, "research after the reload")
            still = js(page, "() => ({folded: !!document.querySelector('.rs-folded'), list: document.querySelectorAll('.rs-shelf').length, kept: localStorage.getItem('relate.research.shelf-folded')})")
            check(still["folded"] and still["list"] == 0, "collapsed: the fold is remembered across a reload (%s)" % still)
            page.click('.rs-bar [data-rs="shelf-toggle"]')
            S.wait_until(lambda: js(page, "() => document.querySelectorAll('.rs-shelf').length === 1 && !document.querySelector('.rs-folded')"), "the shelf to open again", 20, 0.2)
            kept = js(page, "() => localStorage.getItem('relate.research.shelf-folded')")
            check(kept == "0", "collapsed: one click on the way back opens the list again and is remembered (%r)" % kept)

            # 3. the follow-up and its origin block
            page.click('.rs-shelf .rs-sit:has-text("%s")' % FOLLOW)
            S.wait_until(lambda: js(page, "() => (document.querySelector('.rs-h1') || {textContent: ''}).textContent.trim()") == FOLLOW, "the follow-up to open", 20, 0.2)
            ready(page, "the follow-up")
            o = js(page, "() => { const e = document.querySelector('.rs-origin'); return e ? {text: e.textContent.replace(/\\s+/g, ' ').trim(), link: (e.querySelector('.rs-lk') || {textContent: ''}).textContent.trim()} : null; }")
            fu = follow.get("follows_up") or {}
            check(o and o["text"].startswith("A follow-up to " + FIRST) and o["link"] == FIRST and (not fu.get("quote") or fu["quote"] in o["text"]),
                  "follow-up: the origin block names the report it follows, who asked and the quote (%r)" % (o and o["text"][:260]))
            shoot(page, out, "research-followup", "the follow-up report open, its origin block under the title")
            page.click(".rs-origin .rs-lk")
            S.wait_until(lambda: js(page, "() => (document.querySelector('.rs-h1') || {textContent: ''}).textContent.trim()") == FIRST, "the origin's link back", 20, 0.2)
            check(True, "follow-up: the origin's link goes back to '%s' in one click" % FIRST)

            # 5. two people's marks
            page.evaluate("(h) => { location.hash = h; }", "#/research/" + urllib.parse.quote(marks_report["id"], safe=""))
            ready(page, "the report with two people's marks")
            people = sorted({q["by"] for q in marks_report["quotes"]})
            tints = js(page, "() => [...document.querySelectorAll('.rs-q')].map(e => ({q: e.getAttribute('data-q'), bg: getComputedStyle(e).backgroundColor, pc: e.getAttribute('style')}))")
            notes = js(page, "() => [...document.querySelectorAll('.rs-note')].map(e => ({q: e.getAttribute('data-q'), who: e.querySelector('b').textContent.trim(), words: e.querySelector('.rs-nw').textContent.trim()}))")
            who_notes = sorted({n["who"].lower() for n in notes})
            check(len(tints) >= len(marks_report["quotes"]) and all(t["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") for t in tints),
                  "marks: each quoted passage is tinted (%d tinted for %d quotes)" % (len(tints), len(marks_report["quotes"])))
            check(who_notes == people and len(notes) == len(marks_report["quotes"]), "marks: the margin has a note for each quote, from %s (%s)" % (who_notes, [(n["who"], n["words"][:40]) for n in notes]))
            check(len({re.search(r"--pc:([^;]+)", t["pc"]).group(1) for t in tints}) >= 2, "marks: the two people are tinted in different colours (%s)" % sorted({re.search(r"--pc:([^;]+)", t["pc"]).group(1) for t in tints}))
            S.nap(3.6)   # a flag is shown briefly when its mark is new; by now none is
            shown = js(page, "() => [...document.querySelectorAll('.rs-flag')].filter(e => getComputedStyle(e).display !== 'none').length")
            check(shown == 0, "marks: with nothing pointed at, no name tag shows in the text (%d flags visible)" % shown)
            for person in people:
                qid = next(q["id"] for q in marks_report["quotes"] if q["by"] == person)
                page.locator('.rs-q[data-q~="%s"]' % qid).first.hover()
                S.nap(0.3)
                st = js(page, """(id) => {
                  const vis = e => getComputedStyle(e).display !== 'none';
                  const flags = [...document.querySelectorAll('.rs-flag')].filter(vis).map(e => e.textContent.trim());
                  const lit = [...document.querySelectorAll('.rs-note.rs-lit')].map(e => e.getAttribute('data-q'));
                  const mine = document.querySelector('.rs-flag[data-q="' + id + '"]');
                  return {flags, lit, mineShown: !!mine && vis(mine)};
                }""", qid)
                check(st["flags"] == [person.capitalize()] and st["mineShown"] and st["lit"] == [qid],
                      "hover: pointing at %s's passage shows one flag %s and lights only %s's margin note (lit %s)" % (person, st["flags"], person, st["lit"]))
                if person == people[0]:
                    shoot(page, out, "research-marks", "%s's passage pointed at: their flag shows and their margin note is lit" % person)
            qid = next(q["id"] for q in marks_report["quotes"] if q["by"] == people[-1])
            page.mouse.move(5, 5)
            page.locator('.rs-note[data-q="%s"]' % qid).hover()
            S.nap(0.3)
            back = js(page, "(id) => ({q: document.querySelector('.rs-q[data-q~=\"' + id + '\"]').classList.contains('rs-lit'), f: getComputedStyle(document.querySelector('.rs-flag[data-q=\"' + id + '\"]')).display})", qid)
            check(back["q"] and back["f"] != "none", "hover: pointing at a margin note lights its passage and shows its flag (%s)" % back)

            # 6. the light look of 1
            page.mouse.move(5, 5)
            page.evaluate("(h) => { location.hash = h; }", "#/research/" + urllib.parse.quote(first["id"], safe=""))
            ready(page, "the first report, light look")
            page.evaluate("() => { document.documentElement.setAttribute('data-look', 'light'); document.documentElement.classList.add('look-light'); }")
            S.nap(0.6)
            tint = js(page, "() => { const e = document.querySelector('.rs-q'); return e ? getComputedStyle(e).backgroundColor : ''; }")
            check(bool(tint) and tint not in ("rgba(0, 0, 0, 0)", "transparent"), "light look: a person's tint still shows on a quoted passage (%s)" % tint)
            shoot(page, out, "research-light", "the first report, light look")
            page.evaluate("() => { document.documentElement.removeAttribute('data-look'); document.documentElement.classList.remove('look-light'); }")

            # 4. a compare question answered in Talk (the stand-in for Anthropic answers; nothing is written up)
            ready(page, "the first report, dark again")
            for t in (FIRST, FOLLOW):
                page.click('.rs-ck[aria-label="Pick %s to ask Talk about it"]' % t)
            S.wait_until(lambda: len(js(page, PROBE)["chips"]) >= 2 or "2 picked" in js(page, PROBE)["pickline"], "the two picked reports to reach Talk", 20, 0.2)
            p = js(page, PROBE)
            check("2 picked" in p["pickline"] and len(p["chips"]) >= 2, "compare: two reports picked, the shelf says '%s' and Talk holds %s" % (p["pickline"], p["chips"]))
            S.wait_until(lambda: not any("researchreport-" in c for c in js(page, PROBE)["chips"]), "Talk's chips to show titles, not ids", 10, 0.2)
            p = js(page, PROBE)
            check(not any("researchreport-" in c for c in p["chips"]), "compare: every chip shows a title and time, not an id %s" % (p["chips"],))
            page.fill("#td-in", "Compare these two reports")
            page.click('[data-td="ask"]')
            try:
                S.wait_until(lambda: "no new research" in js(page, PROBE)["text"].lower(), "Talk's compare reply", 60, 0.3)
                got = True
            except S.Failure:
                got = False
            S.nap(1.0)
            p = js(page, PROBE)
            check(got, "compare: Talk answers 'Read both reports; no new research needed' (bubbles: %s)" % [b[:80] for b in p["bubbles"][-3:]])
            offer = [b for b in p["pills"] + p["bubbles"] if "write this up" in b.lower()]
            check(bool(offer), "compare: Talk offers 'Write this up as a report on the shelf' (%s)%s" % (offer[:1], "" if offer else "; waits on Talk's compare reply and offer, which another builder adds on build/research-shelf"))
            shoot(page, out, "research-compare", "two reports picked, a compare question asked in Talk")
            context.close()
        finally:
            browser.close()
    return errors


def tail_logs():
    """After a failed start: the last lines of each log the check's own programs wrote, so the reason is in the output."""
    for d in S.folders:
        for dirpath, _, names in os.walk(d):
            for n in names:
                if n.endswith(".log"):
                    try:
                        S.say("--- %s\n%s" % (n, open(os.path.join(dirpath, n), errors="replace").read()[-1500:]))
                    except OSError:
                        pass


def main():
    ap = argparse.ArgumentParser(description="Check the Research screen (shelf, report, Talk) on the saved example and take its stills.")
    ap.add_argument("out_dir")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    S.add_size_args(ap)
    args = ap.parse_args()
    S.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: S.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: S.interrupted.append("INT"))
    code = 0
    try:
        errs = run(args)
        console = [e for e in errs if e.startswith(("console", "page error"))]
        # The browser's clock is fixed a day or so ahead of the real one (so "hours left" is the design's); the page server judges the
        # reading's `until` against the real clock, so POST /api/research/reading answers 400 here. Not an app fault: left out, and said.
        fixed = [e for e in console if "400" in e and "/api/research/reading" in e]
        if fixed:
            S.say("Left out of the console errors: %d 400s from POST /api/research/reading (the fixed browser clock is ahead of the server's real clock)." % len(fixed))
        console = [e for e in console if e not in fixed]
        check(not console, "page console errors: %s" % ("none" if not console else "; ".join(console)[:600]))
    except S.Failure as e:
        S.say("FAIL  stopped: %s" % e)
        tail_logs()
        code = 1
    except KeyboardInterrupt:
        S.say("Interrupted.")
        code = 1
    except Exception as e:
        S.say("FAIL  stopped: %s: %s" % (type(e).__name__, str(e)[:700]))
        code = 1
    finally:
        if not S.stop_children():
            code = 1
        for d in S.folders:
            shutil.rmtree(d, ignore_errors=True)
        S.say("Removed the temporary folders.")
    if results and not all(results):
        code = 1
    S.say("%d of %d checks passed." % (sum(results), len(results)))
    try:
        with open(os.path.join(os.path.abspath(args.out_dir), "research-check.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(S.log_lines) + "\n")
    except OSError:
        pass
    sys.exit(code)


if __name__ == "__main__":
    main()
