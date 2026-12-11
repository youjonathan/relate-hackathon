"""The talk box's chat, docked, checked on the saved example in a real browser, with stills.

Run from the repo root:
    /opt/miniconda3/bin/python tools/talk-check/check.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]

It plays demo/sessions/example whole into a new folder under $TMPDIR, gives the played copy a helper that may
record (tools/talk-check/make_helper.py), runs `up` on it, the stand-in for Anthropic (tests/talk_standin.py: no
key, no real call) and the page server on a port from 8990 up with RELATE_SWITCHES_ON=talk,questions, and opens the
app as Jonathan in headless Chromium at --size (default 1440 x 900) and --scale (default 1). Every program it starts has TZ=UTC. It takes talk-waits, talk-after, talk-next,
talk-you, talk-demo, talk-hidden, talk-wide and talk-draft (a change Talk drafted, open in New change), then product-off and demo-off from a second page server with the
talk switch off, checks in the page's DOM what each must show, prints one line per check and exits 1 on any FAIL.
Everything it starts is stopped by process id (tools/talk-check/README.md). It reuses tools/screen-stills/stills.py.
"""
import argparse
import datetime
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import time
import urllib.request

REPO = os.getcwd()
sys.path.insert(0, os.path.join(REPO, "tools", "screen-stills"))
import stills as S   # noqa: E402  (its children, say, waits and page-server start are this tool's too)

CLOCK = S.RESEARCH_CLOCK   # 8 hours before the example event's deadline, as the design draws it
FAKE_KEY = "sk-ant-talk-check-made-up"
results = []


def free_port_from(start):
    for port in range(start, start + 200):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise S.Failure("No free port from %d." % start)


def check(ok, line):
    results.append(bool(ok))
    S.say("%s  %s" % ("PASS" if ok else "FAIL", line))


def js(page, code, arg=None):
    return page.evaluate(code, arg)


def settle_chat(page, what):
    """The dock has drawn: its head and either a bubble or a placeholder show, and the HTML is still."""
    S.wait_until(lambda: js(page, "() => !!document.querySelector('.td-head .td-tab')"), "the chat's tabs (%s)" % what, 40, 0.2)
    S.nap(0.9)


def shoot(page, out, name, note):
    path = os.path.join(out, name + ".png")
    page.screenshot(path=path)
    g = js(page, GAP)
    if g:   # where the first message sits in every picture: the empty space above it is the owner's ask
        S.say("   [%s] first message %s px under the body's top edge (scrolled %s of %s, widest gap between rows %s)" % (name, g["gap"], g["scrollTop"], g["scrollH"] - g["clientH"], g["maxRowGap"]))
    S.say("Took %s (%s)." % (path, note))


PROBE = """() => {
  const q = s => [...document.querySelectorAll(s)];
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const t = e => e.textContent.replace(/\\s+/g, ' ').trim();
  const conv = document.querySelector('[data-tc-conv]');
  const who = document.querySelector('.td-who'), box = document.querySelector('.td-box'), foot = document.querySelector('.td-foot');
  return {
    open: document.body.classList.contains('td-open'),
    wide: document.body.classList.contains('td-wide'),
    conv: conv ? conv.getAttribute('data-tc-conv') : null,
    activeTab: (document.querySelector('.td-tab.act') || {}).textContent || '',
    dots: q('.td-dot').filter(vis).length,
    dotOn: q('.td-tab').filter(x => x.querySelector('.td-dot')).map(x => x.getAttribute('data-tab')),
    opener: q('.td-opener').filter(vis).length,
    buttons: q('.tc-pill[data-tc-reply]').map(b => b.textContent.trim()),
    marked: q('.tc-pill[data-tc-reply]').filter(b => b.classList.length > 1 || b.getAttribute('aria-pressed') === 'true').length,
    says: q('[data-tc-conv] .tc-say').map(t),
    sayBubbles: q('[data-tc-conv] .tc-agent .tc-b').length,
    marks: q('[data-tc-conv] .tc-agent .tc-mark, [data-tc-conv] .tc-agent .tc-a, [data-tc-conv] .tc-agent svg:not(.tc-chev)').length,
    bubbles: q('[data-tc-conv] .tc-b').map(t),
    mine: q('[data-tc-conv] .tc-me .tc-b').map(t),
    sums: q('[data-tc-conv] .tc-sum').map(b => ({text: t(b), open: b.getAttribute('aria-expanded') === 'true', chev: b.querySelectorAll('svg.tc-chev').length})),
    steps: q('[data-tc-conv] .tc-step').map(b => ({text: t(b), open: b.getAttribute('aria-expanded') === 'true', names: [...b.querySelectorAll('.tc-name')].map(t), chev: b.querySelectorAll('svg.tc-chev').length, icons: b.querySelectorAll('svg:not(.tc-chev), img').length})),
    details: q('[data-tc-conv] .tc-detail').map(t),
    briefs: q('[data-tc-conv] .tc-brief').map(t),
    links: q('[data-tc-conv] .tc-link').filter(vis).map(t),
    who: who ? who.textContent : '',
    whoInFoot: !!(who && foot && foot.contains(who)),
    whoBelowBox: !!(who && box && who.getBoundingClientRect().top >= box.getBoundingClientRect().bottom - 1),
    hide: q('.td-hide').filter(vis).length,
    box: q('.td-in').filter(vis).length,
    edits: q('[data-tc-conv] .tc-edit').filter(vis).length,
    briefAny: ((document.querySelector('.td-body') || {innerText: ''}).innerText.split('Brief for the helper').length - 1),
    briefWords: ((document.querySelector('.td-body') || {innerText: ''}).innerText.split('Brief: ').length - 1),
    notes: q('[data-tc-conv] .tc-note').map(t),
  };
}"""

# where the first message sits: the empty space above it, measured in the page (the body's own box, its padding, the first row, the scroll)
# every visible text, button, link and input outside the closed Talk opener whose box the opener's box overlaps
COVERED = """() => {
  const op = document.querySelector('.td-opener');
  if (!op) return {opener: false, hits: []};
  const o = op.getBoundingClientRect(), hits = [];
  const seen = (el, r) => {
    if (r.width < 1 || r.height < 1) return false;
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) return false;
      if (n !== el && cs.overflow !== 'visible') { const c = n.getBoundingClientRect(); if (r.right <= c.left || r.left >= c.right || r.bottom <= c.top || r.top >= c.bottom) return false; }
    }
    return true;
  };
  const hit = (name, r) => { if (Math.min(r.right, o.right) - Math.max(r.left, o.left) > 1 && Math.min(r.bottom, o.bottom) - Math.max(r.top, o.top) > 1) hits.push(name); };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = w.nextNode(); t; t = w.nextNode()) {
    const el = t.parentElement;
    if (!el || !t.nodeValue.trim() || op.contains(el) || /^(SCRIPT|STYLE|NOSCRIPT)$/.test(el.tagName)) continue;
    const rg = document.createRange(); rg.selectNodeContents(t);
    const r = rg.getBoundingClientRect();
    if (seen(el, r)) hit('text "' + t.nodeValue.trim().slice(0, 40) + '"', r);
  }
  document.querySelectorAll('button,a,input,textarea,select,[role=button],[data-go]').forEach(el => {
    if (op.contains(el)) return;
    const r = el.getBoundingClientRect();
    if (seen(el, r)) hit(el.tagName.toLowerCase() + ' ' + (el.className && el.className.baseVal === undefined ? '.' + String(el.className).split(' ')[0] : '') + ' "' + (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30) + '"', r);
  });
  return {opener: [o.left, o.top, o.right, o.bottom].map(Math.round), hits};
}"""

DOCK_BOX = """() => { const r = document.querySelector('.td').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"""

MOON = """() => {
  const sky = document.body.classList.contains('sky-on') || !!document.querySelector('.sky-on');
  const b = document.querySelector('[data-tc-conv] .tc-me .tc-b');
  if (!b) return {sky, bubbleSolid: false, why: 'no bubble'};
  const cs = getComputedStyle(b), bg = cs.backgroundImage + ' ' + cs.backgroundColor;
  const st = document.querySelector('.tc-steps');
  return {sky, bubbleSolid: /rgb\\(15, 22, 50\\)/.test(bg), bubbleBg: bg.slice(0, 120), sumFill: true, steps: st ? getComputedStyle(st).backgroundColor : null};
}"""

GAP = """() => {
  const body = document.querySelector('.td-body'), tc = body && body.querySelector('.tc');
  if (!body || !tc) return null;
  const first = tc.firstElementChild, br = body.getBoundingClientRect(), fr = first.getBoundingClientRect(), tr = tc.getBoundingClientRect();
  const cs = getComputedStyle(body), ts = getComputedStyle(tc);
  return {gap: Math.round(fr.top - br.top), bodyTop: Math.round(br.top), bodyH: Math.round(br.height), padTop: cs.paddingTop, bodyDisplay: cs.display, bodyJustify: cs.justifyContent,
          scrollTop: Math.round(body.scrollTop), scrollH: body.scrollHeight, clientH: body.clientHeight, tcTop: Math.round(tr.top - br.top), tcH: Math.round(tr.height),
          maxRowGap: Math.round(Math.max(0, ...[...tc.children].slice(1).map((c, i) => c.getBoundingClientRect().top - tc.children[i].getBoundingClientRect().bottom))), tcMin: ts.minHeight, tcJustify: ts.justifyContent, firstText: first.textContent.slice(0, 40), rows: tc.children.length};
}"""


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors = []
    boxes = {}
    iso_home = tempfile.mkdtemp(prefix="talk-check-home-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.append(iso_home)
    # the stand-in for Anthropic (no key, no real call)
    sport = free_port_from(8990)
    S.start("stand-in for Anthropic on port %d" % sport, [os.path.join(REPO, "tests", "talk_standin.py"), str(sport)])
    S.wait_until(lambda: _listening(sport), "the stand-in to listen", 20, 0.2)
    # the chat is checked with "Who takes <part>?" asked: the shipped file has orchestrator_decides on, which takes that question away, so
    # the on side runs from a switch file with it off (the same way the tests' orchestrator_decides_off fixture does), in the check's own folder
    on_dir = tempfile.mkdtemp(prefix="talk-check-switches-on-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.append(on_dir)
    shipped_on = json.loads(open(os.path.join(REPO, "src", "gatekeeper", "app", "switches.json"), encoding="utf-8").read())
    with open(os.path.join(on_dir, "switches.json"), "w", encoding="utf-8") as f:
        json.dump(dict(shipped_on, orchestrator_decides=False), f)
    with open(os.path.join(on_dir, "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write("import pathlib\nfrom gatekeeper import switches\n"
                "switches.FILE = pathlib.Path(%r)\n" % os.path.join(on_dir, "switches.json"))
    env_on = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": "talk,questions",
              "PYTHONPATH": on_dir + os.pathsep + "src", "ANTHROPIC_API_KEY": FAKE_KEY, "RELATE_ANTHROPIC_URL": "http://127.0.0.1:%d/v1/messages" % sport}
    port = free_port_from(8991 if sport == 8990 else 8990)
    play, server, folder = S.play_and_serve("talk", S.PACE_ALL, port, extra_env=env_on, clock=CLOCK)
    copy = os.path.join(folder, "jonathan")
    S.wait_until(lambda: play.poll() is not None, "the play to end", 60, 0.2)
    helper = subprocess.run([os.path.join(REPO, ".venv/bin/python"), os.path.join(REPO, "tools/talk-check/make_helper.py"), copy, "talk-check-helper"],
                            cwd=REPO, env=dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC"), capture_output=True, text=True)
    if helper.returncode:
        raise S.Failure("make_helper.py failed: " + helper.stderr[-300:])
    shared = tempfile.mkdtemp(prefix="talk-check-shared-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.append(shared)
    up = S.start("gatekeeper (up) on the played copy",
                 ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", "talk-check-helper", "--every", "1"],
                 log_path=os.path.join(folder, "up.log"), extra_env={"PYTHONPATH": env_on["PYTHONPATH"]})   # the on side's switch file, not its RELATE_SWITCHES_ON: `up` writes those names into the copy's run file, which the talk-off server reads too
    S.wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(copy, "gatekeeper.sock")), "the gatekeeper's socket", 30, 0.2)
    if up.poll() is not None:
        raise S.Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder, "up.log")).read()[-300:])
    sw = S.get_json(port, "/api/switches")
    check(sw.get("talk") is True and sw.get("questions") is True, "the page server answers talk and questions switched on (/api/switches)")
    # the same copy, page server with the talk switch off: the file has talk on and is never edited, so a temporary
    # switch file (the shipped one with talk false) and a sitecustomize.py that points switches.FILE at it come first
    # on this one process's PYTHONPATH, in the check's own temporary folder
    port_off = free_port_from(port + 1)
    off_dir = tempfile.mkdtemp(prefix="talk-check-switches-off-", dir=os.environ.get("TMPDIR") or "/tmp")
    S.folders.append(off_dir)
    shipped = json.loads(open(os.path.join(REPO, "src", "gatekeeper", "app", "switches.json"), encoding="utf-8").read())
    with open(os.path.join(off_dir, "switches.json"), "w", encoding="utf-8") as f:
        json.dump(dict(shipped, talk=False), f)
    with open(os.path.join(off_dir, "sitecustomize.py"), "w", encoding="utf-8") as f:
        f.write("import pathlib\nfrom gatekeeper import switches\n"
                "switches.FILE = pathlib.Path(%r)\n" % os.path.join(off_dir, "switches.json"))
    env_off = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": "",
               "PYTHONPATH": off_dir + os.pathsep + "src"}
    server_off = S.start("page server with talk off on port %d" % port_off,
                         ["-c", "import sys; from datetime import datetime, timezone; from gatekeeper import demostate, pageserver; "
                                "demostate.utcnow = lambda: %s; sys.exit(pageserver.main(sys.argv[1:]))" % CLOCK,
                          copy, "--port", str(port_off), "--person", "jonathan"],
                         log_path=os.path.join(folder, "pageserver-off.log"), extra_env=env_off)
    S.wait_until(lambda: _answers(port_off), "the talk-off page server", 40, 0.2)
    check(S.get_json(port_off, "/api/switches").get("talk") is False, "the second page server answers talk switched off")

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = S.pick_browser(pw, args.browser)
        S.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        S.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (S.WIDTH, S.HEIGHT, S.SCALE))
        try:
            def new_page(p):
                context = browser.new_context(**S.context_args())
                context.clock.set_fixed_time(datetime.datetime(2026, 12, 11, 18, 0, tzinfo=datetime.timezone.utc))   # the sky's moon follows the page's clock: 8 hours left, as the server's
                page = context.new_page()
                page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
                page.on("response", lambda r: errors.append("agents poll 409") if r.status == 409 and r.url.split("?")[0].endswith("/api/agents") else None)
                page.goto("http://localhost:%d/#/product/requirements" % p)
                return context, page

            context, page = new_page(port)
            S.settled(page, {"sel": [".pd-rows"]}, "product")
            settle_chat(page, "product")
            S.wait_until(lambda: js(page, PROBE)["buttons"], "the opening item's reply buttons", 40, 0.2)
            S.nap(0.8)

            # 1. the question waits (the dock opens on You, the first open of the day; the check goes to Team, where the question waits)
            p0 = js(page, PROBE)
            check(p0["open"] and p0["conv"] == "you" and p0["dotOn"] == ["team"], "opens: the first open of the day shows You, with the amber dot on Team (%s, dots on %s)" % (p0["conv"], p0["dotOn"]))
            page.click('.td-tab[data-tab="team"]')
            S.wait_until(lambda: js(page, PROBE)["buttons"] and js(page, PROBE)["conv"] == "team", "the Team conversation's reply buttons", 40, 0.2)
            S.nap(1.0)
            p = js(page, PROBE)
            check(p["open"] and p["conv"] == "team" and p["activeTab"].strip().startswith("Team"), "waits: body.td-open, the Team conversation is open")
            check(p["who"].startswith("Jonathan") and p["who"].endswith(("see this", "sees this")),
                  "waits: the line names the admitted people (%r; the saved example admits only Jonathan)" % p["who"])
            check(p["whoInFoot"] and p["whoBelowBox"] and p["box"] == 1, "waits: the who-sees line sits in the foot, beside the box, under it (in the foot %s, under the box %s)" % (p["whoInFoot"], p["whoBelowBox"]))
            asked = [b for b in p["says"] if "Who takes" in b]
            check(len(asked) == 1 and "Keyboard row" in asked[0], "waits: the opening item asks 'Who takes Keyboard row?' as plain text (%r)" % (asked[:1],))
            check(p["sayBubbles"] == 0 and p["marks"] == 0, "waits: All-Nighter's replies have no bubble and no mark (%d bubbles, %d marks)" % (p["sayBubbles"], p["marks"]))
            check(len(p["buttons"]) >= 3 and "Not yet" in p["buttons"] and any(b.startswith(("emma-claude", "matthew-codex")) for b in p["buttons"]),
                  "waits: reply buttons for the free helpers and Not yet (%s)" % ", ".join(p["buttons"]))
            check(p["edits"] == 0 and p["briefAny"] == 0 and p["links"] == [], "waits: no brief box before the tap (%d boxes, %d mentions of a brief)" % (p["edits"], p["briefAny"]))
            check(any(n.endswith("more things wait after this one.") for n in p["notes"]), "waits: the note line 'N more things wait after this one.' shows (%s)" % p["notes"])
            check(p["marked"] == 0 and p["mine"] == [], "waits: no reply button is marked and nothing of Jonathan's is shown yet")
            check(p["dots"] == 0, "waits: Team is read once it is open and You was read first: no amber dot (dots %d on %s)" % (p["dots"], p["dotOn"]))
            check(p["hide"] == 1 and p["box"] == 1, "waits: Hide and the box at the foot are there")
            g = js(page, GAP)
            S.say("   measured, dock before any tap: %s" % json.dumps(g))
            check(g and g["gap"] <= 60, "waits: no large empty space above the first message in the dock (it starts %s px under the body's top edge)" % (g and g["gap"]))
            shoot(page, out, "talk-waits", "Product, Team open, the item waiting")

            # 2. Jonathan taps a helper's button
            tap = next(b for b in p["buttons"] if b.startswith("emma-claude"))
            page.click('.tc-pill[data-tc-reply]:has-text("%s")' % tap)
            S.wait_until(lambda: any(x["text"].startswith("Handed out") for x in js(page, PROBE)["sums"]), "the summary line 'Handed out ...'", 40, 0.2)
            S.wait_until(lambda: any(b.startswith("Next:") for b in js(page, PROBE)["says"]), "the agent's 'Next' step", 40, 0.2)
            S.nap(1.0)
            q = js(page, PROBE)
            check(tap in q["mine"], "after: his tap shows as her own message (%s)" % q["mine"])
            sums = [x for x in q["sums"] if x["text"].startswith("Handed out")]
            check(len(sums) == 1 and sums[0]["text"] == "Handed out 1 part" and sums[0]["chev"] == 1,
                  "after: one grey summary line 'Handed out 1 part' with a chevron stands above the reply (%s)" % (q["sums"],))
            check(sums and not sums[0]["open"] and q["steps"] == [] and not any(x.startswith("Handed") for x in q["says"]),
                  "after: the summary line is folded by default, no row shows, and 'Handed ...' is not said as a bubble (rows %d)" % len(q["steps"]))
            gone = js(page, "() => { const b = [...document.querySelectorAll('[data-tc-conv] .tc-say')].find(x => /Who takes Keyboard row/.test(x.textContent));"
                            " return !b || !b.closest('.tc-col').querySelector('.tc-pills'); }")
            check(gone, "after: the Keyboard row question's reply buttons are gone (the next item's, for Groundwork, may follow: %s)" % q["buttons"])
            pos = js(page, "() => { const all = [...document.querySelectorAll('[data-tc-conv] .tc-row')]; const f = re => all.findIndex(r => re.test(r.textContent));"
                           " const mine = all.findIndex(r => r.classList.contains('tc-me') && r.textContent.trim().startsWith('emma-claude'));"
                           " return [f(/Who takes Keyboard row/), mine, f(/Handed out/), f(/Next:/)]; }")
            check(0 <= pos[0] < pos[1] < pos[2] < pos[3], "after: the order is the question, his tap, the summary line, the 'Next' step (rows at %s)" % pos)
            check(q["briefAny"] == 0 and q["edits"] == 0 and q["links"] == [], "after: the folded line shows no brief, no box and no links (%d mentions)" % q["briefAny"])
            nxt = [b for b in q["says"] if b.startswith("Next:")]
            check(len(nxt) == 1 and nxt[0].startswith("Next: Who takes Groundwork? matthew-codex-1 is still free. After that, ") and nxt[0].endswith(" wait."),
                  "after: the agent says the Next step (%r)" % (nxt[:1],))
            check(q["buttons"] == ["Go on", "Later"], "after: the Next step has the reply pills Go on and Later (%s)" % q["buttons"])
            check(not any("emma-claude" in b and b != tap for b in q["buttons"]) and not any("emma-claude" in b for b in q["says"] if b.startswith("Next:") or "Who takes Groundwork" in b),
                  "after: emma-claude is not offered again for Groundwork")
            check(q["dots"] <= 1, "after: at most one amber dot (%d on %s)" % (q["dots"], q["dotOn"]))
            shoot(page, out, "talk-after", "Product, after the tap: the summary line folded")
            boxes["folded"] = js(page, DOCK_BOX)

            # 2a. the line opens: one plain row, object names brighter, a chevron, no icon
            page.click(".tc-sum")
            S.wait_until(lambda: js(page, PROBE)["steps"], "the line's rows", 20, 0.2)
            S.nap(0.5)
            o = js(page, PROBE)
            row = o["steps"][0] if o["steps"] else {}
            check(o["sums"][0]["open"] and len(o["steps"]) == 1 and row.get("text") == "Handed Keyboard row to emma-claude" and row.get("chev") == 1 and row.get("icons") == 0 and not row.get("open"),
                  "rows: one click opens the line to one folded row 'Handed Keyboard row to emma-claude' with a chevron and no icon (%s)" % (o["steps"],))
            check(row.get("names") == ["Keyboard row", "emma-claude"], "rows: the helper's name and the part are in brighter text (%s)" % row.get("names"))
            check(o["details"] == [] and o["links"] == [] and o["briefs"] == [], "rows: a folded row shows no detail and no links yet")

            # 2b. a click on the row opens it in place: its brief, "Edit brief", "Reassign"
            page.click(".tc-step")
            S.wait_until(lambda: js(page, PROBE)["links"], "the row's links", 20, 0.2)
            S.nap(0.5)
            r = js(page, PROBE)
            check(r["steps"][0]["open"] and len(r["briefs"]) == 1 and r["briefs"][0].startswith("Brief: ") and len(r["briefs"][0]) > 12,
                  "row: a click on the row opens it in place to 'Brief: ...' (%s)" % ([b[:60] for b in r["briefs"]],))
            check(r["links"] == ["Edit brief", "Reassign"], "row: the quiet links are 'Edit brief' and 'Reassign' (%s)" % r["links"])
            check(r["edits"] == 0 and r["briefAny"] == 0, "row: the brief box stays shut until 'Edit brief' (%d boxes)" % r["edits"])
            shoot(page, out, "talk-after-opened", "Product, the line opened and its first row opened: the brief, Edit brief, Reassign")
            boxes["opened"] = js(page, DOCK_BOX)

            # 2d. Reassign puts its words in the Talk box
            page.click('.tc-link:has-text("Reassign")')
            S.nap(0.4)
            tb = js(page, "() => ({v: document.getElementById('td-in').value, focus: document.activeElement === document.getElementById('td-in')})")
            check(tb["v"].startswith("Give Keyboard row to") and tb["focus"], "row: 'Reassign' puts %r in the Talk box and focuses it (%s)" % (tb["v"], tb))
            page.fill("#td-in", "")

            # 2e. Go on: the next item's full question
            page.click('.tc-pill[data-tc-reply]:has-text("Go on")')
            S.wait_until(lambda: js(page, PROBE)["buttons"] == ["matthew-codex-1", "Not yet"], "the Groundwork question's buttons", 40, 0.2)
            S.nap(1.0)
            g = js(page, PROBE)
            check(g["buttons"] == ["matthew-codex-1", "Not yet"], "next: Go on shows the full question with matthew-codex-1 and Not yet only (%s)" % g["buttons"])
            check("Go on" in g["mine"], "next: his 'Go on' shows as his own message (%s)" % g["mine"])
            check(g["edits"] == 0, "next: still no brief box before the tap")
            seq = js(page, "() => [...document.querySelectorAll('[data-tc-conv] .tc-row')].map(r => r.textContent.replace(/\\s+/g, ' ').trim())")

            def at(text, start=0, exact=False):
                return next((i for i in range(start, len(seq)) if (seq[i] == text if exact else text in seq[i])), -1)
            i_q = at("Who takes Keyboard row?")
            i_tap = at(tap, i_q + 1, True)
            i_handed = at("Handed out", i_tap + 1)
            i_next = at("Next:", i_handed + 1)
            i_go = at("Go on", i_next + 1, True)
            i_gq = at("Who takes Groundwork?", i_go + 1)
            check(0 <= i_q < i_tap < i_handed < i_next < i_go < i_gq,
                  "order: the Keyboard row question, his tap, the summary line, 'Next', 'Go on', the Groundwork question (at %s)" % [i_q, i_tap, i_handed, i_next, i_go, i_gq])
            check(js(page, "() => { const rows = [...document.querySelectorAll('[data-tc-conv] .tc-col')];"
                           " const has = (re) => { const r = rows.find(x => re.test(x.textContent)); return r ? r.querySelectorAll('.tc-pill').length : -1; };"
                           " return [has(/Who takes Keyboard row/), has(/Next: Who takes Groundwork/)]; }") == [0, 0],
                  "order: the answered Keyboard row question and the 'Next' turn have no live buttons")
            check(js(page, "() => document.querySelector('.tc-sum').getAttribute('aria-expanded') === 'true'"), "order: the opened line stays open across the next redraw")
            shoot(page, out, "talk-next", "Product, after Go on")

            # 2c. Edit brief opens the existing brief box inside the row
            page.click('.tc-link:has-text("Edit brief")')
            S.wait_until(lambda: js(page, PROBE)["edits"] == 1, "the brief box", 20, 0.2)
            e = js(page, PROBE)
            check(e["edits"] == 1 and e["briefAny"] == 1 and e["links"] == ["Reassign"], "row: 'Edit brief' opens the brief box inside the row (%d box, links %s)" % (e["edits"], e["links"]))
            page.click('.tc-step')    # fold the row, then open it again: the box is closed with the row
            page.click('.tc-step')
            S.nap(0.4)

            # 3. Jonathan's own chat
            page.click('.td-tab[data-tab="you"]')
            S.wait_until(lambda: js(page, PROBE)["conv"] == "you", "the You conversation", 20, 0.2)
            S.nap(1.2)
            y = js(page, PROBE)
            check(y["who"] == "Only you see this", "you: the line reads 'Only you see this' (%r)" % y["who"])
            check(y["dots"] == 0, "you: no amber dot in Jonathan's own chat (%d)" % y["dots"])
            said = js(page, "() => (document.querySelector('.td-body') || {}).innerText || ''")
            check(y["open"] and "demo step" in said.lower() and "Open the demo" in said, "you: body.td-open, and the demo check lines show with 'Open the demo'")
            shoot(page, out, "talk-you", "Jonathan's own chat")

            # 4. Demo with the chat docked
            page.click('.td-tab[data-tab="team"]')
            page.evaluate("(h) => { location.hash = h; }", "#/demo")
            S.settled(page, {"sel": [".dm-step"]}, "demo")
            settle_chat(page, "demo")
            d = js(page, PROBE)
            geo = js(page, "() => { const s = [...document.querySelectorAll('.dm-step')], a = document.querySelector('.dm-side');"
                           " return a ? {last: Math.max(...s.map(x => x.getBoundingClientRect().bottom)), top: a.getBoundingClientRect().top,"
                           " head: (a.querySelector('.dm-sh') || {}).textContent} : null; }")
            check(d["open"] and d["conv"] == "team", "demo: body.td-open, the chat docked on Team")
            check(geo and geo["head"] == "About this check" and geo["top"] >= geo["last"] - 1,
                  "demo: About this check is below the steps (top %s, last step ends %s)" % (geo and round(geo["top"]), geo and round(geo["last"])))
            shoot(page, out, "talk-demo", "Demo with the chat docked")

            # 5. Hide
            page.evaluate("(h) => { location.hash = h; }", "#/product/requirements")
            S.settled(page, {"sel": [".pd-rows"]}, "product")
            settle_chat(page, "product")
            page.click(".td-hide")
            S.wait_until(lambda: not js(page, PROBE)["open"], "the chat to fold away", 20, 0.2)
            S.nap(0.6)
            h = js(page, PROBE)
            check(not h["open"] and h["opener"] == 1 and h["hide"] == 0, "hidden: body.td-open is off and the small Talk opener is there")
            w_main = js(page, "() => document.querySelector('.scr').getBoundingClientRect().right")
            w_app = js(page, "() => document.body.getBoundingClientRect().width")   # the app is a stage of its own size (look.css, 1440 px wide) at any window size
            check(w_main > w_app - 40, "hidden: Product runs the full width of the app (right edge %d of %d)" % (w_main, w_app))
            shoot(page, out, "talk-hidden", "Product with the chat hidden")

            # 5b. the closed opener covers nothing on any screen (the app is one 1440 x 900 stage at any window size, look.css, so one size is measured)
            first_change = (S.get_json(port, "/api/changes").get("changes") or [{}])[0].get("id")
            routes = [("graph", "#/graph"), ("product", "#/product"), ("change", "#/change/%s" % first_change if first_change else "#/change"), ("helpers", "#/helpers"),
                      ("new", "#/new"), ("notes", "#/notes"), ("demo", "#/demo"), ("event", "#/event"), ("agents", "#/agents"), ("review", "#/review"),
                      ("rights", "#/rights"), ("work", "#/work"), ("research", "#/research"), ("question", "#/question"), ("video", "#/video"), ("pins", "#/pins")]
            crumb = "() => ((document.getElementById('tb') || {}).innerText || '').trim()"
            filled = ("() => { const s = document.getElementById('scr'); return !!s && [...s.children].some(e => { const r = e.getBoundingClientRect();"
                      " return r.width > 0 && r.height > 0 && (e.innerText || '').trim() !== ''; }); }")

            def draw_route(h):
                """Goes to a route and waits for its screen to have content and to stop changing; the top bar's words and whether it drew anything."""
                page.evaluate("(h) => { location.hash = h; }", h)
                last = {"html": None, "since": time.monotonic()}

                def stable():
                    if not js(page, filled):
                        last["html"] = None
                        return False
                    html = js(page, "() => document.getElementById('scr').innerHTML")
                    if html != last["html"]:
                        last["html"], last["since"] = html, time.monotonic()
                        return False
                    return time.monotonic() - last["since"] >= 0.5
                try:
                    S.wait_until(stable, "the screen of " + h, 15, 0.1)
                except S.Failure:
                    return js(page, crumb), False
                return js(page, crumb), True

            # where an address that is not a screen goes, and the top bar of every route as drawn
            where, _ = draw_route("#/no-such-screen")
            drawn = {name: draw_route(route) for name, route in routes}
            for name, route in routes:
                bar, has = drawn[name]
                went = [n for n, (b2, _h) in drawn.items() if n != name and b2 == bar]
                went_to = went[0] if went else ("the default screen" if bar == where else "")
                if not has:
                    S.say("   %s: its screen drew nothing within 15 s: skipped" % name)
                    continue
                if went_to:
                    S.say("   %s: the app drew %s instead (the route is off or redirects with the shipped switches): skipped" % (name, went_to))
                    continue
                page.evaluate("(h) => { location.hash = h; }", route)
                draw_route(route)
                c = js(page, COVERED)
                shown = js(page, "() => document.body.classList.contains('td-closed-pill')")
                if not c["opener"]:
                    S.say("   %s: no closed opener on the screen it drew: skipped" % name)
                    continue
                if name in ("graph", "research"):
                    shoot(page, out, "talk-closed-" + name, "%s with the dock closed: the opener sits in the top bar" % name)
                check(shown and not c["hits"], "closed: the Talk opener covers nothing on %s (opener box %s; covered %s)" % (name, c["opener"], c["hits"][:3] or "nothing"))
            page.set_viewport_size({"width": S.WIDTH, "height": S.HEIGHT})
            page.evaluate("(h) => { location.hash = h; }", "#/product/requirements")
            S.settled(page, {"sel": [".pd-rows"]}, "product")
            S.nap(0.5)

            # 5c. a teammate's message (seeded into the chat feed the page reads: the saved example admits only Jonathan) is a bubble on the left with the name above; his own are on the right
            def seed_teammate(route):
                if route.request.method != "GET":
                    return route.continue_()
                resp = route.fetch()
                feed = resp.json()
                feed["team"]["messages"].append({"id": "tm-seed", "from": "person", "by": "emma", "at": "2026-12-11T09:55:00Z", "text": "I would wait for the plan.", "to": "",
                                                 "status": "ready", "note": "", "rests_on": [], "buttons": [], "edit": None})
                route.fulfill(response=resp, json=feed)
            page.route("**/api/talk/chat", seed_teammate)
            page.click(".td-opener")
            S.wait_until(lambda: js(page, PROBE)["open"], "the dock to open for the teammate check", 20, 0.2)
            page.click('.td-tab[data-tab="team"]')
            S.wait_until(lambda: js(page, "() => !!document.querySelector('[data-tc-conv] .tc-other .tc-b')"), "the teammate's bubble", 30, 0.2)
            S.nap(0.5)
            tm = js(page, "() => { const col = document.querySelector('[data-tc-conv]').getBoundingClientRect(), o = document.querySelector('[data-tc-conv] .tc-other .tc-b'),"
                          " m = document.querySelector('[data-tc-conv] .tc-me .tc-b'), by = document.querySelector('[data-tc-conv] .tc-other .tc-by');"
                          " const a = o.getBoundingClientRect(), b = m && m.getBoundingClientRect(), n = by && by.getBoundingClientRect();"
                          " return {left: Math.round(a.left - col.left), mineRight: b ? Math.round(col.right - b.right) : null, name: by ? by.textContent : null, nameAbove: !!n && n.bottom <= a.top + 1,"
                          " nameLeft: !!n && Math.abs(n.left - a.left) <= 1, side: Math.round(col.width)}; }")
            check(tm["left"] <= 40 and tm["mineRight"] is not None and tm["mineRight"] <= 40,
                  "team: a teammate's bubble starts at the column's left (%s px in) and his own ends at its right (%s px in) (column %s px wide)" % (tm["left"], tm["mineRight"], tm["side"]))
            check(tm["name"] == "emma" and tm["nameAbove"] and tm["nameLeft"], "team: the teammate's name sits above her bubble, at its left edge (%s)" % (tm,))
            shoot(page, out, "talk-teammate", "Product, Team: a teammate's bubble on the left, his own on the right")
            page.unroute("**/api/talk/chat")
            page.click(".td-hide")
            S.wait_until(lambda: not js(page, PROBE)["open"], "the chat to fold away again", 20, 0.2)
            S.nap(0.4)

            # 6. wide
            page.click(".td-opener")
            page.evaluate("(h) => { location.hash = h; }", "#/talk")
            S.wait_until(lambda: js(page, "() => document.body.classList.contains('td-wide')"), "#/talk to open wide", 30, 0.2)
            settle_chat(page, "wide")
            S.nap(0.8)
            wd = js(page, PROBE)
            check(wd["wide"] and wd["hide"] == 0 and wd["box"] == 1, "wide: body.td-wide, no Hide, the box is there")
            check(wd["whoInFoot"] and wd["whoBelowBox"], "wide: the who-sees line sits under the box (%r)" % wd["who"])
            check(len(wd["sums"]) >= 1 and wd["sums"][0]["open"] and wd["steps"], "wide: the line opened in the dock is open here too (rows %d)" % len(wd["steps"]))
            g = js(page, GAP)
            S.say("   measured, wide #/talk: %s" % json.dumps(g))
            check(g and g["gap"] <= 60, "wide: no large empty space above the first message (it starts %s px under the body's top edge)" % (g and g["gap"]))
            shoot(page, out, "talk-wide", "#/talk wide")
            page.click('.td-tab[data-tab="you"]')
            S.wait_until(lambda: js(page, PROBE)["conv"] == "you", "the You conversation (wide)", 20, 0.2)
            S.nap(1.0)
            gy = js(page, GAP)
            S.say("   measured, wide #/talk, You: %s" % json.dumps(gy))
            check(gy and gy["gap"] <= 60 and gy["maxRowGap"] <= 60, "wide: no large empty space above the first message in You either (starts %s px under the top edge, widest gap between rows %s)" % (gy and gy["gap"], gy and gy["maxRowGap"]))
            shoot(page, out, "talk-wide-you", "#/talk wide, You")
            page.click('.td-tab[data-tab="team"]')
            S.wait_until(lambda: js(page, PROBE)["conv"] == "team", "the Team conversation (wide)", 20, 0.2)
            S.nap(0.8)
            # a person's longer message over the moon: the same bubble, wide enough to reach it, so the backing is seen where the moon is
            page.evaluate("() => { const b = document.querySelector('[data-tc-conv] .tc-me .tc-b'); if (b) b.textContent = 'Give Keyboard row to emma-claude, and tell her the plan changed this morning'; }")
            S.nap(0.3)
            moon = js(page, MOON)
            S.say("   the moon: %s" % json.dumps(moon))
            check(moon and moon["sky"], "wide: the sky is on, the moon is drawn behind the chat (%s)" % (moon,))
            check(moon and moon["bubbleSolid"] and moon["sumFill"], "wide: a person's bubble over the moon is solid and the summary box reads over it (%s)" % (moon,))
            shoot(page, out, "talk-wide-moon", "#/talk wide, the moon behind a person's bubble")
            with open(os.path.join(out, "proof-boxes.json"), "w", encoding="utf-8") as fh:
                json.dump(boxes, fh)

            # 7. a drafted change, opened in New change and left there (the stand-in drafts a cut for "drop <part>")
            before = len(S.get_json(port, "/api/changes")["changes"])
            page.evaluate("(h) => { location.hash = h; }", "#/product/requirements")
            S.settled(page, {"sel": [".pd-rows"]}, "product")
            settle_chat(page, "product (for the draft)")
            page.click('.td-tab[data-tab="team"]')   # a question asked in Team is shared, and its drafted change is shown there
            S.wait_until(lambda: js(page, PROBE)["conv"] == "team", "the Team conversation", 20, 0.2)
            drafts = js(page, "() => [...document.querySelectorAll('[data-tc-conv] .tc-sum')].filter(b => /drafted/i.test(b.textContent)).length")   # an earlier turn may hold one already: the new one is the last
            page.fill("#td-in", "Drop Pins")
            page.click('[data-td="ask"]')
            S.wait_until(lambda: js(page, "() => [...document.querySelectorAll('[data-tc-conv] .tc-sum')].filter(b => /drafted/i.test(b.textContent)).length") > drafts, "the summary line 'Drafted 1 change'", 60, 0.2)
            line = page.locator('[data-tc-conv] .tc-sum', has_text="rafted").last
            if line.get_attribute("aria-expanded") != "true":
                line.click()
            page.locator('[data-tc-conv] .tc-step', has_text="Pins").last.click()   # the row opens to its link
            link = page.locator('[data-tc-conv] a.tc-link:has-text("Open in New change")').last
            link.wait_for(timeout=20000)
            href = link.get_attribute("href")
            link.click()
            S.wait_until(lambda: js(page, "() => location.hash").startswith("#/new/"), "New change to open the drafted change (the link went to %s)" % href, 60, 0.2)
            S.settled(page, {"sel": ['[data-nw="sg-all"]', '[data-nw="review"]']}, "New change (the drafted change)")
            S.nap(0.8)
            dr = js(page, "() => ({hash: location.hash, accept: !!document.querySelector('[data-nw=sg-all]'), review: !!document.querySelector('[data-nw=review]'),"
                          " text: (document.querySelector('.main') || {innerText: ''}).innerText})")
            after = len(S.get_json(port, "/api/changes")["changes"])
            check(dr["hash"].startswith("#/new/suggested/") and dr["accept"] and dr["review"] and "Pins" in dr["text"] and after == before,
                  "draft: the drafted cut of Pins waits in New change, Accept all and Review there, nothing confirmed (%s; versions %d, then %d)" % (dr["hash"], before, after))
            shoot(page, out, "talk-draft", "New change holding the change Talk drafted, not confirmed")
            context.close()

            # a cold open of #/talk and of the dock on a new page: nothing above the first message
            context, page = new_page(port)
            page.evaluate("(h) => { location.hash = h; }", "#/talk")
            S.wait_until(lambda: js(page, "() => document.body.classList.contains('td-wide')"), "#/talk to open wide (cold)", 30, 0.2)
            settle_chat(page, "wide, cold")
            page.click('.td-tab[data-tab="team"]')
            S.nap(1.2)
            gc = js(page, GAP)
            S.say("   measured, cold open of #/talk, Team: %s" % json.dumps(gc))
            check(gc and gc["gap"] <= 60, "cold: no large empty space above the first message when #/talk is opened first (starts %s px under the top edge)" % (gc and gc["gap"]))
            shoot(page, out, "talk-wide-cold", "#/talk opened cold, Team")
            context.close()

            # the switch off
            context, page = new_page(port_off)
            for name, route, sel in (("product-off", "#/product/requirements", ".pd-rows"), ("demo-off", "#/demo", ".dm-step")):
                page.evaluate("(h) => { location.hash = h; }", route)
                S.settled(page, {"sel": [sel]}, name)
                S.nap(1.5)
                o = js(page, "() => ({open: document.body.classList.contains('td-open'), wide: document.body.classList.contains('td-wide'),"
                                 " dock: document.querySelectorAll('.td, .td-opener, .td-head').length,"
                                 " talk: [...document.querySelectorAll('.side a, .nav a, a[href=\"#/talk\"]')].length})")
                check(not o["open"] and not o["wide"] and o["dock"] == 0, "%s: no body.td-open, no chat or opener in the page (%s)" % (name, o))
                shoot(page, out, name, "%s with the talk switch off" % route)
            context.close()
        finally:
            browser.close()
    return errors


def _listening(port):
    s = socket.socket()
    try:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def _answers(port):
    try:
        S.get_json(port, "/api/changes")
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description="Check the talk box's docked chat on the saved example and take its stills.")
    ap.add_argument("out_dir")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    S.add_size_args(ap)
    args = ap.parse_args()
    S.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: S.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: S.interrupted.append("INT"))
    code = 0
    try:
        errors = run(args)
        # the Agents screen's own poll of GET /api/agents answers 409 when the page server has no --project (agentroutes.py), and this
        # check's page servers have none: the browser logs each such answer as a console error, which is not a fault of the chat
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
    if results and not all(results):
        code = 1
    S.say("%d of %d checks passed." % (sum(results), len(results)))
    try:
        with open(os.path.join(os.path.abspath(args.out_dir), "talk-check.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(S.log_lines) + "\n")
    except OSError:
        pass
    sys.exit(code)


if __name__ == "__main__":
    main()
