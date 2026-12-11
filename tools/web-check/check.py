"""Checks the judges' no-install page (web/index.html) in a headless browser.

Run from anywhere:
    /opt/miniconda3/bin/python tools/web-check/check.py OUT_DIR [--only-page] [--only-try] [--answers-stub FILE] [--browser PATH]

It serves the repo with Python's http.server on 127.0.0.1 (a free port from 8841 up) AT A SUB-PATH,
as GitHub Pages does (the page is at /relate-hackathon/web/), opens the page at 1440x900, waits for
the replay and prints one line per check, PASS or FAIL with why. Facts of the example (step numbers,
times, helper names) are read from its replay.json, not written here. Pictures go into OUT_DIR. It exits 1
on any failure. The browser is headless only. tools/web-check/README.md has the rest.
"""
import argparse
import glob
import json
import os
import re
import shutil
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
OUTSIDE = re.compile(r"^https://fonts\.(googleapis|gstatic)\.com/")   # the Google Fonts hosts: the typefaces ship in the repo, so a request to either is a problem
ANSWERS = "/web/answers/"
SIZES = [(1440, 900), (1440, 800), (1280, 720)]   # the windows the whole Graph must be visible in
BEFORE_S, AFTER_S = 30, 60    # the page's real-time window around a signed change (page.js)

# Added to every page before it loads: counts the 350 ms opening-light animations the Graph starts, and
# (when __rec is on) records, once per frame, whether the veil is showing and what late helpers the frame says.
INIT = """
window.__light = 0; window.__frames = []; window.__rec = false;
const _animate = Element.prototype.animate;
Element.prototype.animate = function (k, o) {
  if (o && typeof o === 'object' && o.duration === 350) window.__light++;
  return _animate.apply(this, arguments);
};
const _tick = () => {
  if (window.__rec) {
    const v = document.getElementById('rp-veil'), r = document.getElementById('root');
    const m = r ? /\\d+ not heard for \\d+ min/.exec(r.innerText) : null;
    window.__frames.push({veil: !!v && getComputedStyle(v).display !== 'none', late: m ? m[0] : null});
  }
  requestAnimationFrame(_tick);
};
requestAnimationFrame(_tick);
"""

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
        page.on("request", lambda r: self.problems.append("%s (a request to Google Fonts: the typefaces ship in the repo)" % r.url) if OUTSIDE.match(r.url) else None)
        page.on("requestfailed", lambda r: self.failed(r.url, r.failure))
        page.on("response", lambda r: self.failed(r.url, "status %d" % r.status) if r.status >= 400 else None)

    def console(self, m):
        # "Failed to load resource" lines carry no address; the failed request or answer is reported by its own event
        if m.type == "error" and not m.text.startswith("Failed to load resource"):
            self.problems.append("console error: %s" % m.text)

    def failed(self, url, why):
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
    """Moves the slider and lets go of it (a drag ends with a change event)."""
    page.evaluate("""s => { const el = document.getElementById('rp-slider'); el.value = String(s);
        el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }""", seconds)


def wait_veil_off(page, limit=20000):
    page.wait_for_function("() => document.body.dataset.rpVeil === 'off'", timeout=limit)


def jump_to(page, seconds):
    """Moves the slider and waits until the page has lifted its veil: the screens show that time."""
    set_slider(page, seconds)
    wait_veil_off(page)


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


# ---- Try it yourself (web/?try, the story in web/sessions/try/story.json) ----
TRY_LOAD_LIMIT = 15000   # ms Try mode may take to be ready to use
TRY_STORY = os.path.join("web", "sessions", "try", "story.json")
FINGERPRINT = re.compile(r"[0-9a-f]{4} [0-9a-f]{4} [0-9a-f]{4}")
# every held word on the page (visible text, placeholder, title, aria-label, a textarea's value), "Go on" and "Later", a link to #/demo or #/research
# (by prefix), and a reply button that is not one of the tap's recorded choices (`keep`: the pairs message id, button id)
TRY_SCAN = """([held, keep]) => {
  const out = [];
  const bad = (t) => held.some((h) => t.includes(h)) || /\\b(Go on|Later)\\b/.test(t);
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) { const p = n.parentNode.nodeName; if (p !== 'SCRIPT' && p !== 'STYLE' && bad(n.nodeValue)) out.push('text:' + n.nodeValue.slice(0, 50)); }
  document.querySelectorAll('*').forEach((el) => ['placeholder', 'title', 'aria-label', 'value', 'alt'].forEach((a) => { const v = el.getAttribute(a); if (v && bad(v)) out.push(a + ':' + v.slice(0, 50)); }));
  document.querySelectorAll('textarea,input').forEach((el) => { if (el.value && bad(el.value)) out.push('value:' + el.value.slice(0, 50)); });
  document.querySelectorAll('a[href^="#/demo"], a[href^="#/research"]').forEach((a) => out.push('link:' + a.getAttribute('href')));
  document.querySelectorAll('[data-tc-reply]').forEach((b) => { const pair = b.getAttribute('data-tc-msg') + '|' + b.getAttribute('data-tc-reply'); if (!keep.includes(pair)) out.push('button:' + pair.slice(0, 60)); });
  return out;
}"""
# the shared agent's replies on screen (plain text, no bubble): each carries the tag; the grey summary line of what it did is no reply and has none;
# every reply message of the feed that has words (not an act, not a sentence of a group) is found in a tagged row
TRY_TAGS = """() => {
  const ui = window.App.talkDock.state(); const conv = ui.feed[ui.tab];
  const rows = [...document.querySelectorAll('.tc > .tc-row.tc-agent')];
  const says = rows.filter((r) => r.querySelector('.tc-say'));
  const tagged = says.filter((r) => r.querySelector('.tr-tag')).map((r) => r.querySelector('.tc-say').textContent);
  const untaggedSay = says.filter((r) => !r.querySelector('.tr-tag')).map((r) => r.querySelector('.tc-say').textContent);
  const sumTagged = rows.filter((r) => r.querySelector('.tc-sum') && r.querySelector('.tr-tag')).length;
  const flat = (t) => String(t).replace(/\\s+/g, ' ').trim();
  const want = conv.messages.filter((m) => m.from === 'agent' && m.text && m.kind !== 'acts' && !m.goto).map((m) => flat(m.text));
  const have = tagged.map(flat).join(' ');
  return { want: want.filter((w) => !have.includes(w)), tagged: untaggedSay, tagTexts: [...document.querySelectorAll('.tr-tag')].map((t) => t.textContent), sumTagged };
}"""
SIGNATURE = re.compile(r"[0-9a-f]{4} [0-9a-f]{4} [0-9a-f]{4} [0-9a-f]{4}")
# typed sentences that are not the decision (the opposite, or only a mention of it): each writes nothing
OPPOSITES = ["Keep the app; no keyboard.", "No keyboard row.", "Who takes Keyboard row?", "You paste earlier copies from an app, not from the keyboard.", "What is the weather in Paris?"]


DRAFT_LINE = "() => [...document.querySelectorAll('[data-tc-conv] .tc-sum')].some(b => /drafted/i.test(b.textContent))"   # the grey line of the drafted change


def try_checks(browser, base, out):
    """Plays Try it yourself end to end on the real story: the ask three ways, the confirm card, each choice with Reset between."""
    with open(os.path.join(REPO, TRY_STORY), encoding="utf-8") as f:
        story = json.load(f)
    beats = {b["does"]: b for b in story["beats"]}
    ask, confirm, tap = beats["ask"], beats["confirm"], beats["tap"]
    held = [h["text"] for h in story["held"]]
    pick = ask["pick"]
    keep = [tap["message"] + "|" + c["button"] for c in tap["choices"]]
    host = base.split("/")[2]
    # the typed decision: other case and other punctuation
    variants = [pick.upper(), re.sub(r"[,.]", "", pick).replace(" ", "  ").title() + "!", pick]
    choice0 = tap["choices"][0]
    def flat(ms):   # each group of actions replaced by its actions (the chat feed folds a run's actions)
        return [x for m in ms for x in (m["acts"] if m.get("kind") == "acts" else [m])]
    done_line = [m["text"] for m in flat(choice0["answers"]["GET /api/talk/chat"]["body"]["team"]["messages"]) if m["from"] == "agent" and m["text"].startswith("Done:")][0]
    tap_message = [m for m in flat(beats["confirm"]["answers"]["GET /api/talk/chat"]["body"]["you"]["messages"] + beats["confirm"]["answers"]["GET /api/talk/chat"]["body"]["team"]["messages"]) if m["id"] == tap["message"]][0]
    start_texts = [m["text"] for m in flat(story["answers"]["GET /api/talk/chat"]["body"]["team"]["messages"]) if m["text"]]
    ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
    page = ctx.new_page()
    watch = Watch(page, False)
    origins = set()
    page.on("request", lambda r: origins.add(r.url.split("/")[2]) if r.url.startswith("http") else None)
    found, tagbad, fingerprints = [], [], []

    def scan(label):
        bad = page.evaluate(TRY_SCAN, [held, keep])
        if bad:
            found.append("%s: %s" % (label, "; ".join(bad[:2])))

    def tags(label):
        for tab in ("team", "you"):
            page.click('[data-td="tab"][data-tab="%s"]' % tab)
            page.wait_for_timeout(300)
            got = page.evaluate(TRY_TAGS)
            missing = got["want"]          # a reply of the feed that is on no tagged row
            extra = got["tagged"]          # a reply on screen with no tag
            if missing or extra or got["sumTagged"] or any(t != "Scripted reply" for t in got["tagTexts"]):
                tagbad.append("%s, %s tab: reply without a tag %r, reply not on a tagged row %r, tagged summary lines %d" % (label, tab, extra[:1], missing[:1], got["sumTagged"]))
        page.click('[data-td="tab"][data-tab="team"]')

    def versions():
        page.click("#rp-queries-btn")
        page.fill("#rp-d-box", "MATCH (v:Version) RETURN count(v) AS n")
        page.click("#rp-d-run")
        n = page.inner_text("#rp-d-out table tbody td")
        page.click("#rp-d-close")
        return int(n)

    def dock():
        return page.evaluate("document.querySelector('.td') ? document.querySelector('.td').innerText : ''")

    def load():
        t0 = time.time()
        page.goto(base + "?try")
        page.wait_for_function("document.body.dataset.rpState==='ready' && document.body.dataset.rpVeil==='off' && document.querySelector('[data-td=\"in\"]')", timeout=60000)
        secs = time.time() - t0
        say("   Try mode ready to use after %.2f s" % secs)
        assert page.is_visible("#tr-panel") and "Tell All-Nighter" in page.inner_text("#tr-panel"), "the Try panel does not show"
        shot(page, out, "try-ask.png")
        assert secs * 1000 <= TRY_LOAD_LIMIT, "ready after %.1f s, the limit is %d s" % (secs, TRY_LOAD_LIMIT // 1000)
        scan("at the start")
    check("Try: ?try loads, the Try panel shows, ready to use within %d s" % (TRY_LOAD_LIMIT // 1000), load)

    def off_story():
        n0, panel0 = versions(), page.inner_text("#tr-panel")
        for sentence in OPPOSITES:
            page.fill('[data-td="in"]', sentence)
            page.click('[data-td="ask"]')
            page.wait_for_selector(".td-err", timeout=10000)
            page.wait_for_timeout(400)
            assert "one scripted story" in dock() and pick in page.inner_text(".td-err") and "Pick it" in page.inner_text(".td-err"), "no plain line with the decision for %r: %r" % (sentence, dock()[-200:])
            bubbles = page.evaluate("[...document.querySelectorAll('.tc-b')].map((b) => b.textContent)")
            assert pick not in bubbles and sentence not in bubbles, "a bubble shows words he did not type for %r" % sentence
            assert versions() == n0 and not page.query_selector('a[href*="#/new/"]') and not page.evaluate(DRAFT_LINE) and page.inner_text("#tr-panel") == panel0, "%r wrote something" % sentence
        scan("after the off-story lines")
    check("Try ask: %d sentences that are not the decision (the opposite, a mention of the keyboard row) get one plain line and write nothing" % len(OPPOSITES), off_story)

    def the_start():
        page.click('[data-td="tab"][data-tab="team"]')
        text = dock()
        assert all(t in text for t in start_texts), "the start answers are not all there: %r" % [t for t in start_texts if t not in text]
    check("Try start: the story's start answers are on the chat", the_start)

    def run_path(label, how, choice, first):
        def the_ask():
            n0 = versions()
            if how == "pick":
                hide = page.query_selector('[data-td="hide"]')
                if hide:   # the Talk panel hidden: "Pick it" opens it again
                    hide.click()
                    page.wait_for_function("!document.querySelector('[data-td=\"in\"]')", timeout=10000)
                page.click('[data-tr="pick"]')
            else:
                page.fill('[data-td="in"]', how)
                page.click('[data-td="ask"]')
            page.wait_for_function(DRAFT_LINE, timeout=20000)   # the drafted change is one grey line that opens to a row and its link
            scan("after the ask")
            tags("after the ask")
            state["n0"] = n0
        check("Try ask (%s): the decision is sent and the drafted change appears" % label, the_ask)

        def card():
            line = page.locator('[data-tc-conv] .tc-sum', has_text="rafted").last
            if line.get_attribute("aria-expanded") != "true":
                line.click()
            row = page.locator('[data-tc-conv] .tc-col:has(.tc-sum:has-text("rafted")) .tc-step').last
            if row.get_attribute("aria-expanded") != "true":   # a line or row opened in an earlier run stays open while the page lives
                row.click()
            page.click('a.tc-link[href*="#/new/"]')
            page.wait_for_selector("#tr-card", timeout=10000)
            text = page.inner_text("#tr-card")
            assert confirm["statement"] in page.inner_text("#tr-card .tr-statement"), "the exact statement is not on the card"
            miss = [l for l in confirm["shows"] if l not in text]
            assert not miss, "the card lacks %r" % miss[0]
            also = confirm.get("also") or []
            assert not also or "This click also confirms:" in text, "no 'This click also confirms:' block"
            miss = [l for a in also for l in a["shows"] if l not in text]
            assert not miss, "the also block lacks %r" % miss[0]
            statements = page.evaluate("[...document.querySelectorAll('#tr-card .tr-statement')].map((b) => b.textContent)")
            assert statements == [confirm["statement"]] + [a["statement"] for a in also], "the card's exact statements are %r" % [t[:40] for t in statements]
            if first:
                shot(page, out, "try-confirm.png")
            page.click("#tr-confirm")
            page.wait_for_function("document.getElementById('tr-proof') && !document.getElementById('tr-proof').hidden && document.getElementById('tr-proof').textContent.length>0", timeout=10000)
            proof = page.inner_text("#tr-proof")
            fp = FINGERPRINT.search(proof)
            assert "stand-in key made in this page" in proof and fp, "the key line is %r" % proof[:140]
            sigs = page.evaluate("[...document.querySelectorAll('#tr-sigs li')].map((li) => li.textContent)")
            assert len(sigs) == 1 + len(also) and all(SIGNATURE.search(t) for t in sigs), "the signature lines are %r" % sigs
            assert len({SIGNATURE.search(t).group(0) for t in sigs}) == len(sigs), "two signatures read the same: %r" % sigs
            fingerprints.append(fp.group(0))
        check("Try confirm card (%s): the exact statement, every shows line, the also block with each exact text, the stand-in key's label and fingerprint, each signature" % label, card)

        def play():
            page.wait_for_selector('[data-tr="skip"]', timeout=20000)
            page.click('[data-tr="skip"]')
            page.wait_for_function("(t) => { const b = document.querySelector('[data-td=in]'); return !!b && b.value === t; }", arg=choice["said"], timeout=60000)
            page.wait_for_timeout(500)
            step = page.inner_text("#rp-step")
            assert step.startswith("Step %d of" % confirm["play"]), "Skip to the end stopped at %r, the beat's play is step %d" % (step, confirm["play"])
            held_line = any(h in tap_message["text"] for h in held)   # a hand-out line that is still a stand-in is left out of the page
            assert (tap_message["text"] in dock()) != held_line, "the hand-out line %r %s" % (tap_message["text"], "shows though it is held" if held_line else "is not said")
            assert not page.query_selector('.tc-pill[data-tc-msg="%s"]' % tap["message"]), "the hand-out line has a button"
            assert page.input_value('[data-td="in"]') == choice["said"], "the Talk box holds %r, the story's overrule sentence is %r" % (page.input_value('[data-td="in"]'), choice["said"])
            now = page.inner_text("#tr-panel li[aria-current=step]")
            assert "Change who takes Keyboard row" in now and choice["said"] in now and page.query_selector('[data-tr="fill"]'), "the Try panel's step 4 reads %r" % now
            assert versions() == state["n0"] + 1, "the confirm did not write one new version"
            scan("after the confirm play")
            tags("after the confirm play")
        check("Try play (%s): Confirm runs the play, Skip to the end reaches its step, the Talk box holds \"%s\"" % (label, choice["said"]), play)

        def overruled():
            panel1 = page.inner_text("#tr-panel")   # (not versions(): opening the Queries drawer would make step 5 done)
            bubbles1 = page.evaluate("document.querySelectorAll('.tc-b').length")
            wrong = "give Keyboard row to nobody-at-all"
            page.fill('[data-td="in"]', wrong)
            page.click('[data-td="ask"]')
            page.wait_for_selector(".td-err", timeout=10000)
            page.wait_for_timeout(400)
            err = page.inner_text(".td-err")
            assert "one scripted story" in err and choice["said"] in err, "no plain line naming the sentence for %r: %r" % (wrong, err)
            bubbles = page.evaluate("[...document.querySelectorAll('.tc-b')].map((b) => b.textContent)")
            assert wrong not in bubbles and "Done: " not in dock(), "the wrong sentence was played or shown as words he sent"
            assert page.inner_text("#tr-panel") == panel1 and "heard the hand-off" not in panel1 and page.evaluate("document.querySelectorAll('.tc-b').length") == bubbles1, "the wrong sentence changed the panel or the chat"
            page.click('[data-tr="fill"]')
            page.wait_for_timeout(300)
            assert page.input_value('[data-td="in"]') == choice["said"], "Fill it in left %r in the box" % page.input_value('[data-td="in"]')
            if how == "pick":
                page.press('[data-td="in"]', "Enter")
            else:
                page.click('[data-td="ask"]')
            page.wait_for_function("(t) => document.querySelector('.td') && document.querySelector('.td').innerText.includes(t)", arg=done_line, timeout=20000)
            assert not page.query_selector(".td-err"), "an error line shows after the right sentence"
            page.wait_for_function("(() => { const li = document.querySelectorAll('#tr-panel .tr-steps li'); return li.length === 5 && li[3].className === 'tr-done' && li[4].innerText.includes('Open Queries') && li[4].className !== 'tr-next'; })()", timeout=20000)   # step 4 done, step 5 now (done if the check opened the Queries drawer already)
            if choice.get("heard"):
                page.wait_for_function("document.querySelector('#tr-panel .tr-lines') && /heard the hand-off at \\S+/.test(document.querySelector('#tr-panel .tr-lines').innerText)", timeout=60000)
                lines = page.inner_text("#tr-panel .tr-lines")
                assert "%s heard the hand-off at " % choice["heard"]["helper"] in lines, "the lines are %r" % lines[:140]
            page.wait_for_timeout(1500)
            if first:
                shot(page, out, "try-after-overrule.png")
            scan("after the overrule to %s" % choice["label"])
            tags("after the overrule to %s" % choice["label"])
            page.click("#rp-queries-btn")
            for i in range(len(story["queries"])):
                page.click('[data-q="%d"]' % i)
                page.wait_for_timeout(300)
                scan("Queries drawer after query %d" % (i + 1))
            page.click("#rp-d-close")
            for h in ("#/graph", "#/product", "#/helpers"):
                go(page, h)
                page.wait_for_timeout(1500)
                scan("screen " + h)
            ch = page.evaluate("(async () => { const r = await fetch('/api/changes'); const j = await r.json(); return j.changes.map(c => c.id); })()")
            assert ch, "no change page to open"
            go(page, "#/change/" + ch[0])
            page.wait_for_timeout(1500)
            scan("the change page")
            go(page, "#/graph")
        check("Try overrule (%s): a wrong sentence is refused, the right one plays \"%s\", the line that %s heard the hand-off with a time, and Open Queries is next" % (label, done_line, choice["heard"]["helper"]), overruled)

        def reset():
            hide = page.query_selector('[data-td="hide"]')
            if hide:
                hide.click()
            page.click('[data-tr="reset"]')
            page.wait_for_function("document.querySelector('#tr-panel') && document.querySelector('#tr-panel').innerText.includes('Tell All-Nighter') && ![...document.querySelectorAll('[data-tc-conv] .tc-sum')].some((b) => /drafted/i.test(b.textContent))", timeout=20000)
            page.wait_for_timeout(1500)
            assert not page.query_selector('.tc-pill[data-tc-msg="%s"]' % tap["message"]), "the tap's buttons are still there"
            assert page.query_selector('[data-td="in"]'), "the Talk panel is still hidden after Reset"
            assert not page.query_selector(".tc-err"), "an error line survives Reset"
            page.click('[data-td="tab"][data-tab="team"]')
            assert all(t in dock() for t in start_texts), "the start answers are not back"
            assert versions() == state["n0"], "Reset left the written version in the store"
            scan("after Reset")
        check("Try Reset (%s): back to the first beat, the start answers, the store as at the start" % label, reset)

    def none_found(why):
        def fn():
            assert not why, " | ".join(why[:3])
        return fn

    state = {}
    for label, how, choice in (("Pick it", "pick", choice0), ("typed, other case", variants[0], choice0), ("typed, other case and punctuation", variants[1], choice0)):
        found.clear(), tagbad.clear()
        run_path(label + " / " + choice["label"], how, choice, not fingerprints)
        check("Try held words (%s / %s): no held text, no \"Go on\" or \"Later\", no link under #/demo or #/research, no reply button but the recorded choices, after every beat and on Graph, Product, the change page, AI helpers and the Queries drawer" % (label, choice["label"]), none_found(list(found)))
        check("Try tag (%s / %s): every shared-agent message carries the Scripted reply tag" % (label, choice["label"]), none_found(list(tagbad)))

    def distinct_keys():
        assert len(fingerprints) == 3 and len(set(fingerprints)) == 3, "the fingerprints are %r" % fingerprints
    check("Try Reset: each run's stand-in key has a new fingerprint", distinct_keys)

    def own_origin():
        assert origins <= {host}, "requests went to %r" % sorted(origins - {host})
    check("Try: no request to any origin but the page's own", own_origin)

    def quiet():
        assert not watch.problems, "; ".join(watch.problems[:5])
    check("Try: no console error, page error or 4xx/5xx answer on any path", quiet)
    ctx.close()


def only_try(args, out):
    """--only-try: serves the repo at a sub-path, opens the browser and runs the Try checks alone."""
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp(prefix="web-check-")
    link = os.path.join(tmp, "relate-hackathon")
    os.symlink(REPO, link)
    browser = None
    try:
        port, _ = serve(tmp)
        base = "http://127.0.0.1:%d/relate-hackathon/web/" % port
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=pick_browser(pw, args.browser), headless=True)
            say("Page at %s?try" % base)
            try_checks(browser, base, out)
            browser.close()
            browser = None
    finally:
        if browser:
            browser.close()
        for p in servers:
            p.terminate()
            p.wait(timeout=10)
        os.unlink(link)
        os.rmdir(tmp)
    bad = [r for r in results if not r[1]]
    say("%d of %d checks passed. Pictures in %s." % (len(results) - len(bad), len(results), out))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", help="the folder the pictures go into")
    ap.add_argument("--only-page", action="store_true", help="only the checks that do not need the app's answers (web/answers/*.js)")
    ap.add_argument("--only-try", action="store_true", help="only the checks of Try it yourself (web/?try)")
    ap.add_argument("--answers-stub", help="a script to load in place of web/answers/labels.js, to try the screen checks before the answers exist")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    args = ap.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    if args.only_try:
        return only_try(args, out)
    from playwright.sync_api import sync_playwright

    replay, index = load_replay()
    first = int(round(time_ms(replay["first_at"]) / 1000))
    last = int(round(time_ms(replay["last_at"]) / 1000))
    signs = [s["at"] for s in replay["steps"] if s["at"] and s["entry"] and s["entry"]["record"]["action"]["action"] == "change_of_mind"]
    distinct = sorted({s["at"] for s in replay["steps"] if s["at"]})
    sign_at = signs[-1]
    sign_rel = int(round(time_ms(sign_at) / 1000)) - first          # the newest signing, in slider seconds
    last_n = len(replay["steps"]) - 1
    n_at = lambda sec: max(s["n"] for s in replay["steps"] if s["at"] and int(round(time_ms(s["at"]) / 1000)) - first <= sec)
    all_agents = [m.group(1) for s in replay["steps"] for m in [re.match(r'add Agent "([^"]+)"', s["what"])] if m]
    # a helper a person lists (`list-helper`: one with no hooks, like the example's jonathan-opencode) is an Agent in the
    # database too, added by that person's signed statement and not by an add step
    all_agents += [st["name"] for s in replay["steps"]
                   if s.get("entry") and s["entry"]["record"]["action"].get("action") == "person_statement"
                   for st in [json.loads(s["entry"]["record"]["action"]["statement"])] if st.get("what") == "list-helper"]
    # the crew's and the talk box's Agents (tools "crew", "talk box") are in the database but are no helpers: the page leaves them out of every helper list, count and the Graph
    crew_agents = [s["entry"]["record"]["action"]["fields"]["name"] for s in replay["steps"]
                   if s.get("entry") and s["entry"]["record"]["action"].get("action") == "add_item"
                   and s["entry"]["record"]["action"].get("kind") == "Agent"
                   and s["entry"]["record"]["action"]["fields"].get("tool") in ("crew", "talk box")]
    agents = [a for a in all_agents if a not in crew_agents]
    # the first quiet stretch after a signing's real-time window, in slider seconds
    win_ends = [int(round(time_ms(t) / 1000)) - first + AFTER_S for t in signs]
    win_starts = [int(round(time_ms(t) / 1000)) - first - BEFORE_S for t in signs]
    quiet_from = win_ends[0] + 1
    quiet_to = min([w for w in win_starts if w > quiet_from] + [last - first])
    # the first helpers to hear the newest change, after it was signed
    heard = [int(round(time_ms(s["at"]) / 1000)) - first - sign_rel for s in replay["steps"]
             if s["at"] and s["at"] > sign_at and s["what"] == "add Heard"]
    first_heard = min(heard)
    watches = []

    tmp = tempfile.mkdtemp(prefix="web-check-")
    link = os.path.join(tmp, "relate-hackathon")
    os.symlink(REPO, link)    # the page is at /relate-hackathon/web/, as on GitHub Pages
    browser = None
    try:
        sub_port, _ = serve(tmp)
        top_port, _ = serve(REPO)
        base = "http://127.0.0.1:%d/relate-hackathon/web/" % sub_port
        ex = base + "?session=%s" % SESSION    # every check that reads the example's facts opens it by name, whichever session is the default
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=pick_browser(pw, args.browser), headless=True)
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
            page.add_init_script(INIT)
            watch = Watch(page, args.only_page)
            watches.append(watch)
            if args.answers_stub:
                page.route("**/web/answers/labels.js", lambda r: r.fulfill(path=args.answers_stub, content_type="text/javascript"))
            say("Page at %s" % ex)

            def load():
                page.goto(ex)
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
                wait_veil_off(page)
                title = [s for s in index["sessions"] if s["name"] == SESSION][0]
                assert page.inner_text("#rp-title") == title["title"], "title is %r" % page.inner_text("#rp-title")
                assert page.text_content("#rp-note").strip() == title["note"].strip(), "the note is not the session's note"
                assert page.inner_text("#rp-about summary") == "About this example", "no 'About this example' click"
                assert not page.evaluate("document.getElementById('rp-about').open"), "the details are open by default"
                assert not page.is_visible("#rp-note"), "the note shows in the top bar"
                status = page.inner_text("#rp-status")
                assert "Relate is running in this page" in status, "no one-line statement of what is happening"
                assert "Play is running" in status, "the line does not say Play is running: %r" % status
                assert page.get_attribute("body", "data-rp-state") == "ready"
                assert page.inner_text("#rp-time").strip(), "no current time"
                m = re.match(r"Step (\d+) of %d\." % last_n, page.inner_text("#rp-step"))
                assert m, "the step line is %r" % page.inner_text("#rp-step")
                who = replay["steps"][int(m.group(1))]["origin"]
                assert not who or who.lower() in page.inner_text("#rp-step").lower(), "the step line does not say who"
                # the page opens on the Graph
                assert page.evaluate("location.hash") == "#/graph", "the page does not open on the Graph"
                shot(page, out, "control-bar.png", clip={"x": 0, "y": 0, "width": WIDTH, "height": 100})
            check("control bar: title, note, one-line status, time, step line; opens on the Graph with Play running", need(bar))

            def opening():
                # it opens a few seconds before the newest signed change and plays on by itself
                v = int(page.input_value("#rp-slider"))
                assert page.inner_text("#rp-play") == "Pause", "Play is not running by itself"
                assert sign_rel - 5 <= v <= sign_rel + 10, "the slider opened at %d s, the newest signing is at %d s" % (v, sign_rel)
                page.wait_for_function("() => window.__light >= 1", timeout=25000)
                shot(page, out, "graph-opening-light.png")
                assert page.evaluate("document.body.dataset.rpVeil") == "off"
            check("opening: stands just before the newest signing, plays through it by itself and the opening light runs", need(opening))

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
                want = "Step %d of" % n_at(0)
                assert page.inner_text("#rp-step").startswith(want), "%r, expected %r" % (page.inner_text("#rp-step"), want)
                t0 = page.inner_text("#rp-time")
                set_slider(page, last - first)
                want = "Step %d of" % last_n
                assert page.inner_text("#rp-step").startswith(want), "%r, expected %r" % (page.inner_text("#rp-step"), want)
                assert page.inner_text("#rp-time") != t0, "the time did not move"
            check("slider: spans the session, ticks at the steps, moving it moves the step and the time", need(slider))

            def buttons():
                set_slider(page, last - first)
                page.click("#rp-back")
                want = "Step %d of" % (last_n - 1)
                assert page.inner_text("#rp-step").startswith(want), "%r, expected %r" % (page.inner_text("#rp-step"), want)
                page.click("#rp-fwd")
                want = "Step %d of" % last_n
                assert page.inner_text("#rp-step").startswith(want), "%r, expected %r" % (page.inner_text("#rp-step"), want)
                assert page.is_disabled("#rp-fwd"), "step forward is open at the end"
                set_slider(page, 0)
                assert page.is_disabled("#rp-back"), "step back is open at the start"
            check("step back and step forward", need(buttons))

            def play():
                at = lambda: int(page.input_value("#rp-slider"))
                # real time inside the 30 s before to 60 s after a signed change of mind
                set_slider(page, max(0, win_starts[0] + 5))
                page.click("#rp-play")
                assert page.inner_text("#rp-play") == "Pause"
                v0 = at()
                page.wait_for_timeout(2000)
                moved = at() - v0
                page.click("#rp-play")
                assert page.inner_text("#rp-play") == "Play", "Play does not come back after Pause"
                assert 1 <= moved <= 4, "inside the window the clock moved %d s in 2 s, expected about 2" % moved
                # fast in a quiet stretch (just after the first signing's real-time window)
                set_slider(page, quiet_from)
                v0 = at()
                page.click("#rp-play")
                page.wait_for_timeout(1500)
                page.click("#rp-play")
                moved = at() - v0
                need_s = min(20, quiet_to - quiet_from - 2)
                assert moved >= need_s, "in a quiet stretch the clock moved only %d s in 1.5 s, expected %d or more" % (moved, need_s)
                # at the end it stops by itself
                set_slider(page, last - first - 3)
                page.click("#rp-play")
                page.wait_for_function("() => document.getElementById('rp-play').innerText.trim() === 'Play'", timeout=8000)
                assert at() == last - first, "Play stopped before the end"
            check("Play: real time around a signed change, fast through quiet stretches, stops at the end", need(play))

            # ---- the query drawer ----
            def drawer():
                jump_to(page, last - first)
                page.click("#rp-queries-btn")
                assert page.is_visible("#rp-drawer")
                n = page.eval_on_selector_all("#rp-d-list [data-q]", "bs => bs.length")
                assert n == 6, "%d queries listed, expected the six of docs/look-at-the-graph.md" % n
                shown = page.inner_text("#rp-d-id")
                # the drawer says in words which change the queries use; a version id is never shown
                assert not re.search(r"version-[\w-]+", shown), "a version id is shown: %r" % shown
                assert "newest change that replaces another" in shown, "the drawer does not say which change the queries use: %r" % shown
                cols, rows, err = run_query(page, button=1)
                assert not err, err
                assert cols == ["helper", "work"], "columns %r" % cols
                # the helpers the app's own answer says would stop (agent ids)
                stopped = page.evaluate("""async () => {
                    const c = await (await fetch('/api/changes')).json();
                    const d = await (await fetch('/api/changes/' + c.changes[0].id)).json();
                    return d.helpers.filter(h => h.answer === 'stop').map(h => h.id).sort();
                }""")
                assert stopped, "the change page names no stopped helper"
                assert sorted({r[0] for r in rows}) == stopped, "rows %r, the change page says %r stop" % (rows, stopped)
                shot(page, out, "drawer-query.png")
                for i in (0, 2, 3, 4, 5):
                    cols, rows, err = run_query(page, button=i)
                    assert not err and cols and rows, "query %d: %s" % (i + 1, err or "no rows")
            check("drawer: the six queries from the docs, the change named in words, one click runs one, a plain table", need(drawer))

            def typed():
                cols, rows, err = run_query(page, text="MATCH (a:Agent) RETURN count(a) AS agents")
                assert not err and cols == ["agents"] and rows == [[str(len(all_agents))]], "got %r %r %r" % (cols, rows, err)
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
                assert rows == [[str(len(all_agents))]], "after Reset the session's agents are not all there: %r" % rows
                shot(page, out, "drawer-reset.png")
                page.click("#rp-d-close")
            check("Reset: undoes what a judge wrote and replays the session to the shown time", need(reset))

            def shim():
                got = page.evaluate("""async () => {
                    const post = await fetch('/api/drafts', {method: 'POST', body: '{}'});
                    const passkey = await fetch('/api/passkey');
                    const other = await fetch('/api/nothing-here');
                    const own = await fetch('page.css');
                    return [post.status, await post.json(), passkey.status, await passkey.json(), other.status, own.status];
                }""")
                assert got[0] == 501 and got[1]["ok"] is False and "saved session" in got[1]["reason"], "POST answered %r" % got[:2]
                assert got[2] == 503 and got[3]["ok"] is False and "--person" in got[3]["reason"], "/api/passkey answered %r" % got[2:4]
                assert got[4] == 501, "an unknown /api/ route answered %r" % got[4]
                assert got[5] == 200, "an address outside /api/ did not reach the real fetch: %r" % got[5]
            check("shim: POSTs and unknown /api/ routes answer 501, /api/passkey as with no person, other addresses untouched", need(shim))

            def edges():
                set_slider(page, last - first)
                got = page.evaluate("""async () => {
                    const j = async (u, init) => { const r = await fetch(u, init); let b = null; try { b = await r.clone().json(); } catch (e) {}
                        return {status: r.status, body: JSON.stringify(b)}; };
                    const c = await (await fetch('/api/changes')).json();
                    const id = c.changes[0].id;
                    const out = {id};
                    for (const [name, u] of [['graph', '/api/graph'], ['graph-blank', '/api/graph?version='], ['graph-id', '/api/graph?version=' + id],
                        ['graph-blank-id', '/api/graph?version=&version=' + id], ['event', '/api/event'], ['event-blank', '/api/event?idea='],
                        ['changes', '/api/changes'], ['changes-slash', '/api/changes/'], ['helpers', '/api/helpers'], ['helpers-slash', '/api/helpers/'],
                        ['change', '/api/changes/' + id], ['change-slash', '/api/changes/' + id + '/']]) out[name] = await j(u);
                    out.head = await j('/api/changes', {method: 'HEAD'});
                    out.headCopies = await j('/api/copies', {method: 'HEAD'});
                    out.headPasskey = await j('/api/passkey', {method: 'HEAD'});
                    return out;
                }""")
                same = [("graph", "graph-blank"), ("graph-id", "graph-blank-id"), ("event", "event-blank"), ("changes", "changes-slash"),
                        ("helpers", "helpers-slash"), ("change", "change-slash")]
                for a, b in same:
                    assert got[a] == got[b], "%s and %s answer differently: %r / %r" % (a, b, got[a]["status"], got[b]["status"])
                    assert got[a]["status"] in (200, 404, 503), "%s answered %d" % (a, got[a]["status"])
                assert got["changes"]["status"] == 200 and got["helpers"]["status"] == 200 and got["change"]["status"] == 200, "a plain address did not answer 200"
                for name in ("head", "headCopies", "headPasskey"):
                    assert got[name]["status"] == 405, "HEAD answered %d (%s), as the page server answers 405" % (got[name]["status"], name)
                    assert "only GET" in got[name]["body"], "HEAD's reason is %r" % got[name]["body"]
            check("shim: a blank ?idea= or ?version= is absent, a trailing slash is ignored, HEAD answers 405, as the page server does", need(edges))

            def empty_session():
                # a session with no records, in a temporary copy of web/sessions/ (the repo is not touched)
                copy = tempfile.mkdtemp(prefix="web-check-sessions-")
                try:
                    shutil.copytree(os.path.join(REPO, "web", "sessions"), os.path.join(copy, "sessions"))
                    emptied = dict(replay, session="empty", steps=replay["steps"][:1], first_at=None, last_at=None)
                    os.makedirs(os.path.join(copy, "sessions", "empty"))
                    with open(os.path.join(copy, "sessions", "empty", "replay.json"), "w", encoding="utf-8") as f:
                        json.dump(emptied, f)
                    idx = dict(index, sessions=index["sessions"] + [{"name": "empty", "copy": replay["copy"], "title": "A session with nothing in it", "note": ""}])
                    with open(os.path.join(copy, "sessions", "index.json"), "w", encoding="utf-8") as f:
                        json.dump(idx, f)

                    def serve_copy(route):
                        rel = route.request.url.split("/web/sessions/", 1)[1].split("?")[0]
                        route.fulfill(path=os.path.join(copy, "sessions", rel), content_type="application/json")
                    ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
                    try:
                        p2 = ctx.new_page()
                        p2.route("**/web/sessions/**", serve_copy)
                        p2.goto(base + "?session=empty")
                        p2.wait_for_selector("body[data-rp-state=failed]", timeout=30000)
                        line = p2.inner_text("#rp-status")
                        assert "no records" in line and "Loading" not in line and "\n" not in line.strip(), "the line is %r" % line
                        assert p2.is_hidden("#rp-veil"), "the veil covers the page"
                    finally:
                        ctx.close()
                finally:
                    shutil.rmtree(copy, ignore_errors=True)
            check("a session with no records: one plain line says so instead of waiting", empty_session)

            def failure():
                ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    p2 = ctx.new_page()
                    p2.route("**/relate_bg.wasm", lambda r: r.abort())
                    p2.goto(ex)
                    p2.wait_for_selector("body[data-rp-state=failed]", timeout=30000)
                    line = p2.inner_text("#rp-status")
                    assert "WebAssembly" in line and "http.server" in line, "the line is %r" % line
                finally:
                    ctx.close()
            check("a build that will not load: one line says what failed and the command to run locally", failure)

            # ---- the page's own behaviour ----
            def default_session():
                # with no ?session= the page opens whichever session web/sessions/index.json names as default
                ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    p2 = ctx.new_page()
                    watches.append(Watch(p2, args.only_page))
                    p2.goto(base)
                    wait_ready(p2)
                    want = [x for x in index["sessions"] if x["name"] == index["default"]][0]
                    assert p2.inner_text("#rp-title") == want["title"], "opened %r, the default is %r" % (p2.inner_text("#rp-title"), want["title"])
                    assert p2.inner_text("#rp-switch a.on") == index["default"], "the switch does not mark the default"
                finally:
                    ctx.close()
            check("the page with no ?session= opens the session index.json names as default", default_session)

            def narrow():
                # the slider keeps at least 240 px wherever the window is 800 px or wider
                for (w, h) in [(1366, 768), (1024, 700), (800, 600)]:
                    ctx = browser.new_context(viewport={"width": w, "height": h})
                    try:
                        p2 = ctx.new_page()
                        watches.append(Watch(p2, args.only_page))
                        p2.goto(ex)
                        wait_ready(p2)
                        wait_veil_off(p2)
                        width = p2.evaluate("document.getElementById('rp-slider').getBoundingClientRect().width")
                        assert width >= 240, "the slider's track is %d px wide at %dx%d" % (width, w, h)
                        assert p2.is_visible("#rp-slider") and p2.is_visible("#rp-step") and p2.is_visible("#rp-time"), "a control is hidden at %dx%d" % (w, h)
                        shot(p2, out, "control-bar-%dx%d.png" % (w, h), clip={"x": 0, "y": 0, "width": w, "height": 100})
                    finally:
                        ctx.close()
            check("the control bar keeps a time slider of at least 240 px at 1366x768, 1024x700 and 800x600", narrow)

            def loading():
                # while the WebAssembly file downloads the app is covered, so no empty Graph shows
                ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    p2 = ctx.new_page()
                    watches.append(Watch(p2, args.only_page))
                    held = []
                    p2.route("**/relate_bg.wasm", lambda r: held.append(r))
                    p2.goto(ex, wait_until="commit")
                    for _ in range(100):
                        if held:
                            break
                        p2.wait_for_timeout(100)
                    assert held, "the page never asked for the WebAssembly file"
                    seen = []
                    for _ in range(30):    # three seconds in tenths
                        p2.wait_for_timeout(100)
                        seen.append(p2.evaluate("""() => {
                            const v = document.getElementById('rp-veil');
                            const shown = !!v && !v.hidden && getComputedStyle(v).display !== 'none';
                            const solid = shown && !/rgba\\(/.test(getComputedStyle(v).backgroundColor);
                            const empty = document.getElementById('root').innerText.includes('No change signed yet');
                            return {shown, solid, empty, line: shown ? v.innerText.trim() : ''};
                        }"""))
                    bad = [x for x in seen if x["empty"] and not (x["shown"] and x["solid"])]
                    assert not bad, "'No change signed yet' shows while the WebAssembly file loads (%d of %d looks)" % (len(bad), len(seen))
                    assert all(x["shown"] and x["line"] for x in seen), "the loading line is not showing all the while"
                    shot(p2, out, "loading.png")
                    held[0].continue_()
                    wait_ready(p2)
                    wait_veil_off(p2)
                finally:
                    ctx.close()
            check("while the WebAssembly file loads the app is covered with the loading line (no empty Graph)", loading)

            def background_tab():
                # the opening play waits for the tab to be visible
                ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    p2 = ctx.new_page()
                    watches.append(Watch(p2, args.only_page))
                    p2.add_init_script("window.__vis = 'hidden'; Object.defineProperty(document, 'visibilityState', {get: () => window.__vis});")
                    p2.goto(ex)
                    wait_ready(p2)
                    wait_veil_off(p2)
                    p2.wait_for_timeout(1500)
                    assert p2.inner_text("#rp-play") == "Play", "the opening play started in a background tab"
                    p2.evaluate("window.__vis = 'visible'; document.dispatchEvent(new Event('visibilitychange'))")
                    p2.wait_for_function("() => document.getElementById('rp-play').innerText.trim() === 'Pause'", timeout=5000)
                finally:
                    ctx.close()
            check("the opening play starts only once the tab is visible", background_tab)

            def back_leaves():
                # opening sets #/graph without a history entry of its own: the first Back leaves the page
                ctx = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    p2 = ctx.new_page()
                    watches.append(Watch(p2, args.only_page))
                    p2.goto(ex)
                    wait_ready(p2)
                    assert p2.evaluate("location.hash") == "#/graph"
                    p2.go_back()
                    assert "/web/" not in p2.url, "the first Back stays on the page (%s)" % p2.url
                finally:
                    ctx.close()
            check("opening on the Graph adds no history entry", back_leaves)

            def step_name_once():
                same = [x for x in replay["steps"] if x["origin"] and x["at"] and x["what"].lower().startswith(x["origin"].lower() + " ")]
                assert same, "the example has no step whose line starts with the person's name"
                x = same[0]
                set_slider(page, int(round(time_ms(x["at"]) / 1000)) - first)
                line = page.inner_text("#rp-step")
                assert line.startswith("Step %d of" % x["n"]), "the step line is %r" % line
                assert x["origin"] + ": " not in line, "the name is said twice: %r" % line
            check("the step line says the person's name once", need(step_name_once))

            def before_note():
                # a query that names a change the clock has not reached says why it has no rows
                set_slider(page, 0)
                wait_veil_off(page)
                if page.is_hidden("#rp-drawer"):
                    page.click("#rp-queries-btn")
                page.click('[data-q="0"]')
                page.wait_for_function("() => /0 rows/.test(document.getElementById('rp-d-out').innerText)", timeout=10000)
                text = page.inner_text("#rp-d-out")
                assert "slider stands before this change is confirmed" in text, "the note is %r" % text
                page.click("#rp-d-close")
            check("a query with no rows because the slider stands before its change says so", need(before_note))

            def person_null():
                body = page.evaluate("async () => await (await fetch('/api/copies')).json()")
                assert "person" in body and body["person"] is None, "/api/copies has person %r" % body.get("person", "(missing)")
            if not args.only_page:
                check("/api/copies carries \"person\": null as the page server does for a visitor", need(person_null))

            # ---- the screens (they need web/answers/*.js) ----
            if not args.only_page:
                def graph_end():
                    jump_to(page, last - first)
                    go(page, "#/graph")
                    page.wait_for_function("(n) => document.querySelectorAll('.bh').length >= n", arg=len(agents), timeout=SCREEN_LIMIT)
                    for word in ("Heard it, stopped after", "Heard it, warned after", "Heard it, carried on after"):
                        wait_text(page, word)
                    shot(page, out, "graph-end.png")
                check("Graph at the end: every helper, stopped, warned and carried on", need(graph_end))

                def product():
                    go(page, "#/product")
                    for word in ("In it now", "How it got here"):
                        wait_text(page, word)
                    shot(page, out, "product.png")
                    # the sentence about the write-up has no link on this page, so its whole line is gone
                    assert "The full write-up is in" not in page.inner_text("#root"), "Product shows the unfinished sentence"
                    line = page.query_selector('.ov-as:has([data-go="#/notes"])')
                    assert line is None or not line.is_visible(), "the line about the write-up is visible"
                check("Product reads as complete (no sentence that ends in a hidden link)", need(product))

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
                    names = page.evaluate("async () => (await (await fetch('/api/helpers')).json()).helpers.map(h => h.name)")
                    assert len(names) >= len(agents), "%d helpers answered, the replay adds %d" % (len(names), len(agents))
                    for name in names:
                        wait_text(page, name)
                    shot(page, out, "helpers.png")
                check("AI helpers", need(helpers))

                def mid_light():
                    go(page, "#/graph")
                    jump_to(page, sign_rel + 1)    # one second after the signing: nobody has heard
                    wait_text(page, "Heard it, stopped after", absent=True)
                    wait_text(page, "Not heard yet")
                    t = sign_rel + first_heard + 3   # three seconds after the first helpers heard; a late one has not
                    jump_to(page, t)
                    wait_text(page, "Heard it, stopped after %d s" % first_heard)
                    wait_text(page, "Not heard yet")
                    shot(page, out, "graph-mid-light.png")
                    jump_to(page, last - first)
                check("slider just after the newest change is signed: the Graph mid-light", need(mid_light))

                def light_again():
                    # the opening light plays when the clock moves to the signing, whichever way it got there
                    go(page, "#/graph")
                    jump_to(page, last - first)
                    page.wait_for_timeout(2500)
                    jump_to(page, sign_rel - 10)             # before the signing
                    page.wait_for_timeout(1500)
                    page.evaluate("window.__light = 0")
                    jump_to(page, sign_rel + 1)              # forward across it
                    page.wait_for_timeout(800)
                    forward = page.evaluate("window.__light")
                    assert forward >= 1, "no opening light after dragging back before the signing and forward again"
                    page.wait_for_timeout(4000)
                    jump_to(page, last - first)              # from the end back onto the signing
                    page.wait_for_timeout(2500)
                    page.evaluate("window.__light = 0")
                    jump_to(page, sign_rel + 2)
                    page.wait_for_timeout(800)
                    assert page.evaluate("window.__light") >= 1, "no opening light after dragging from the end to just after the signing"
                    jump_to(page, sign_rel - 3)              # Play from just before the signing
                    page.wait_for_timeout(1500)
                    page.evaluate("window.__light = 0")
                    page.click("#rp-play")
                    page.wait_for_function("() => window.__light >= 1", timeout=12000)
                    page.click("#rp-play")
                    jump_to(page, last - first)
                check("the opening light plays at the signing: after a drag back and forward, a drag from the end, and Play", need(light_again))

                def no_impossible():
                    # right after a jump no frame the judge sees says a helper is late by minutes
                    go(page, "#/graph")
                    jump_to(page, last - first)
                    page.wait_for_timeout(3000)
                    page.evaluate("window.__frames = []; window.__rec = true")
                    set_slider(page, sign_rel + 1)
                    wait_veil_off(page)
                    page.wait_for_timeout(3500)
                    frames = page.evaluate("window.__rec = false, window.__frames")
                    veiled = [f for f in frames if f["veil"]]
                    shown = [f for f in frames if not f["veil"]]
                    assert veiled, "the veil never showed after the jump"
                    assert len(shown) >= 30, "only %d frames were shown after the veil lifted" % len(shown)
                    bad = [f["late"] for f in shown if f["late"]]
                    assert not bad, "%d frames shown to the judge say %r" % (len(bad), bad[0])
                    jump_to(page, last - first)
                check("after a jump no frame shown says a helper is late by minutes", need(no_impossible))

                # ---- the whole Graph, in each window size ----
                def fit_one(w, h):
                    ctx = browser.new_context(viewport={"width": w, "height": h})
                    try:
                        p2 = ctx.new_page()
                        p2.add_init_script(INIT)
                        wf = Watch(p2, args.only_page)
                        watches.append(wf)
                        p2.goto(ex)
                        wait_ready(p2)
                        wait_veil_off(p2)
                        jump_to(p2, last - first)
                        go(p2, "#/graph")
                        p2.wait_for_function("(n) => document.querySelectorAll('.bh').length >= n", arg=len(agents), timeout=SCREEN_LIMIT)
                        for word in ("Heard it, stopped after", "Heard it, warned after", "Heard it, carried on after"):
                            wait_text(p2, word)
                        p2.wait_for_timeout(2500)    # the app's labels settle
                        names = p2.evaluate("async () => (await (await fetch('/api/helpers')).json()).helpers.map(h => h.name)")
                        got = p2.evaluate("""(names) => {
                            const R = (b) => ({x: b.left, y: b.top, r: b.right, b: b.bottom});
                            const rect = (e) => R(e.getBoundingClientRect());
                            const wrap = document.getElementById('gwrap');
                            const labels = [];
                            const walk = document.createTreeWalker(wrap, NodeFilter.SHOW_TEXT);
                            while (walk.nextNode()) {
                                const t = walk.currentNode;
                                const name = names.find((n) => t.textContent.trim() === n);
                                if (!name) continue;
                                const range = document.createRange(); range.selectNodeContents(t);
                                labels.push({name, box: R(range.getBoundingClientRect())});
                            }
                            return {stage: rect(document.getElementById('rp-stage')), frame: rect(document.querySelector('#root .screen')),
                                canvas: rect(document.getElementById('canvas')), legend: rect(wrap.parentElement.querySelector('.glegend')),
                                marks: [...document.querySelectorAll('.bh')].map(rect), labels};
                        }""", names)
                        inside = lambda a, b: a["x"] >= b["x"] - 1 and a["y"] >= b["y"] - 1 and a["r"] <= b["r"] + 1 and a["b"] <= b["b"] + 1
                        meets = lambda a, b: a["x"] < b["r"] and b["x"] < a["r"] and a["y"] < b["b"] and b["y"] < a["b"]
                        assert inside(got["frame"], got["stage"]), "the app's frame goes outside the room under the bar at %dx%d" % (w, h)
                        fw = got["frame"]["r"] - got["frame"]["x"]
                        assert fw <= 1440 + 1 and abs(fw / (got["frame"]["b"] - got["frame"]["y"]) - 1440 / 900) < 0.01, "the frame is not the app's 1440 x 900 scaled whole (%.0f wide)" % fw
                        assert len(got["marks"]) == len(agents), "%d helper marks, expected %d" % (len(got["marks"]), len(agents))
                        assert sorted(l["name"] for l in got["labels"]) == sorted(names), "labels %r for helpers %r" % ([l["name"] for l in got["labels"]], names)
                        for what, box in [("a helper's mark", m) for m in got["marks"]] + [("the label of " + l["name"], l["box"]) for l in got["labels"]]:
                            assert inside(box, got["canvas"]), "%s is outside the visible Graph at %dx%d" % (what, w, h)
                            assert inside(box, got["stage"]), "%s is outside the window at %dx%d" % (what, w, h)
                            assert not meets(box, got["legend"]), "%s lies over the legend at %dx%d" % (what, w, h)
                        shot(p2, out, "graph-%dx%d.png" % (w, h))
                        if (w, h) == (1440, 800):
                            for name, route, words in (("product", "#/product", ("In it now", "How it got here")),
                                                      ("change", "#/change/" + newest["id"], ("Stopped", "Warned", "Carried on")),
                                                      ("helpers", "#/helpers", names)):
                                go(p2, route)
                                for word in words:
                                    wait_text(p2, word)
                                shot(p2, out, "%s-1440x800.png" % name)
                            p2.set_viewport_size({"width": 900, "height": 700})   # a narrow, short window still shows the frame whole
                            go(p2, "#/graph")
                            p2.wait_for_timeout(1500)
                            f = p2.evaluate("(() => { const b = document.querySelector('#root .screen').getBoundingClientRect(), s = document.getElementById('rp-stage').getBoundingClientRect(); return [b.left >= s.left - 1, b.right <= s.right + 1, b.top >= s.top - 1, b.bottom <= s.bottom + 1]; })()")
                            assert all(f), "in a 900 x 700 window the frame goes outside the room under the bar: %r" % f
                    finally:
                        ctx.close()
                for (w, h) in SIZES:
                    check("the whole Graph is visible, clear of the legend, at %dx%d" % (w, h), need(lambda w=w, h=h: fit_one(w, h)))

            # ---- the switch demo_tests (read once from src/gatekeeper/app/switches.json) ----
            def switch_read():
                switches = json.load(open(os.path.join(REPO, "src", "gatekeeper", "app", "switches.json")))
                p4 = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    reads = []
                    p4.on("request", lambda r: reads.append(r.url) if r.url.endswith("/switches.json") else None)
                    p4.goto(ex)
                    wait_ready(p4)
                    jump_to(p4, last - first)   # at the end, where the results are in
                    for h in ("#/product", "#/graph", "#/helpers", "#/product"):
                        go(p4, h)
                        time.sleep(0.5)
                    ev = p4.evaluate("async () => await (await fetch('/api/event')).json()")
                    assert len(reads) == 1, "the page asked for switches.json %d times: %s" % (len(reads), reads)
                    assert (ev.get("tests") or {}).get("on") is (switches.get("demo_tests") is True), \
                        "/api/event's tests part is %s with demo_tests %s in switches.json" % ((ev.get("tests") or {}).get("on"), switches.get("demo_tests"))
                    if switches.get("demo_tests") is True:
                        lines = [(st.get("test") or {}).get("line") for st in ev["steps"]]
                        assert all(re.match(r"Test (passed|failed|timed out) at \d\d:\d\d ", l or "") for l in lines) and lines, "the steps' test lines are %s" % lines
                        # this page has no Event or Demo screen (docs/web-page.md), so no screen draws a test line: Product, the home, is the one a judge sees
                        text = p4.inner_text("#root")
                        assert not re.search(r"Test (passed|failed) at", text), "Product shows a test line: the page has no screen for them"
                    shot(p4, out, "product-switch-on.png")
                finally:
                    p4.close()
            if not args.only_page:
                check("demo_tests: switches.json read once, and the event answer carries the example's test results", need(switch_read))

            # ---- no errors ----
            def errors():
                problems = [p for w in watches for p in w.problems]
                assert not problems, "; ".join(problems[:5])
            check("no console error or failed request", errors)

            # ---- the repo's top folder ----
            def top():
                p3 = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
                try:
                    w3 = Watch(p3, args.only_page)
                    p3.goto("http://127.0.0.1:%d/web/?session=%s" % (top_port, SESSION))
                    wait_ready(p3)
                    set_slider(p3, last - first)
                    cols, rows, err = run_query(p3, button=1)
                    assert not err and rows, "a query from the top folder: %s" % (err or "no rows")
                    assert not w3.problems, "; ".join(w3.problems[:5])
                finally:
                    p3.close()
            check("served from the repo's top folder: loads, a query runs, no errors", top)

            try_checks(browser, base, out)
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
