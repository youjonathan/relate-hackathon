"""Pictures of the "orchestrator decides" build, taken in a real browser on a throwaway team copy, each checked in the page's DOM.

Run from the repo root:
    /opt/miniconda3/bin/python tools/orchestrator-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]

It plays demo/sessions/example whole into a new folder under $TMPDIR, gives the played copy a helper that may record, a small
git project and an All-Nighter kit (tools/orchestrator-check/world.py), runs `up` on it, a stand-in for Anthropic
(tests/talk_standin.py) and the page server on a port from 8970 up (never 8770 or 8765) with
RELATE_SWITCHES_ON=orchestrator_decides,talk,overnight,runner_next (switches.json is never edited), and opens the app as
Jonathan in headless Chromium. It takes talk-pull, talk-handed, talk-overruled, helpers-no-agents, side-bar, research-no-form and talk-words (the words "pull an all-nighter" typed in Team, started by the stand-in Claude),
prints one PASS or FAIL line per picture (and the checks behind it) and exits 1 on any FAIL. Everything it starts is stopped
by process id (tools/orchestrator-check/README.md). It reuses tools/screen-stills/stills.py."""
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

REPO = os.getcwd()
sys.path.insert(0, os.path.join(REPO, "tools", "screen-stills"))
import stills as S   # noqa: E402  (the play, the page server clock, the waits, the browser choice and the stop are this tool's too)

FAKE_KEY = "sk-ant-orchestrator-check-made-up"
HELPER = "orchestrator-check-helper"
LAPTOP = "emma"            # the laptop whose All-Nighter does the hand-out round: emma-claude (free in the example) is on it
OVERRULE_TO = "matthew-codex-1"
SIDE_BOX = """() => { let e = document.querySelector('.ni'); if (!e) return null;
  while (e.parentElement && e.parentElement.getBoundingClientRect().width < innerWidth * 0.4) e = e.parentElement;
  const r = e.getBoundingClientRect(); return {x: Math.max(0, r.x), y: Math.max(0, r.y), width: r.width, height: Math.min(r.height, innerHeight)}; }"""
SWITCHES = "orchestrator_decides,talk,overnight,runner_next"
HANDED_RE = re.compile(r"^Handed (.+) to (\S+): it answers (\d+) of the (\d+) scoring lines")
results = []     # one entry per picture: True when every check behind it passed
verdict = {}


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


def listening(port):
    s = socket.socket()
    try:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


class Pic:
    """The checks behind one picture: each prints a line, and the picture passes only when all of them do."""

    def __init__(self, name):
        self.name, self.ok = name, True

    def check(self, ok, line):
        self.ok = self.ok and bool(ok)
        S.say("  %s  %s" % ("ok  " if ok else "BAD ", line))

    def end(self, what):
        results.append(self.ok)
        S.say("%s  %s.png: %s" % ("PASS" if self.ok else "FAIL", self.name, what))


def js(page, code, arg=None):
    return page.evaluate(code, arg)


PROBE = """() => {
  const q = s => [...document.querySelectorAll(s)];
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const col = b => b.closest('.tc-col');
  return {
    open: document.body.classList.contains('td-open'),
    conv: ((document.querySelector('.td [data-tc-conv]') || {getAttribute: () => null}).getAttribute('data-tc-conv')),
    bubbles: q('.td .tc-b').map(b => ({text: b.textContent.trim(), me: !!b.closest('.tc-me') || b.classList.contains('tc-me'),
                                       pills: col(b) ? [...col(b).querySelectorAll('.tc-pill')].map(p => p.innerText.trim()) : []})),
    pills: q('.td .tc-pill').filter(vis).map(p => p.innerText.trim()),
    dock: (document.querySelector('.td') || {innerText: ''}).innerText,
  };
}"""

SIDE = """() => ({
  items: [...document.querySelectorAll('.ni')].map(n => n.textContent.replace(/\\s+/g, ' ').trim()),
  act: [...document.querySelectorAll('.ni.act')].map(n => n.textContent.replace(/\\s+/g, ' ').trim()),
  hash: location.hash,
  main: (() => { const m = document.querySelector('.main'); if (!m) return ''; const c = m.cloneNode(true); c.querySelectorAll('.td').forEach(d => d.remove()); return c.innerText || c.textContent; })(),   // the screen, not the Talk dock beside it
})"""

RESEARCH = """() => {
  const m = document.querySelector('.main');
  const cp = m.querySelector('.rs-cp');
  const btn = m.querySelector('[data-rs="crew-ask"]');
  const chosen = m.querySelector('.rs-chosen');
  return {
    cp: !!cp, button: btn ? btn.textContent.trim() : null, chosen: chosen ? chosen.textContent.trim() : null,
    chosenAfterButton: !!(btn && chosen && (btn.closest('.rs-cb').compareDocumentPosition(chosen) & Node.DOCUMENT_POSITION_FOLLOWING)),
    inputs: m.querySelectorAll('.rs-cp input, .rs-cp select, .rs-cp textarea, [data-rf]').length,
    rules: m.querySelectorAll('.rs-rules').length,
    cpText: cp ? cp.innerText : '',
    why: (m.querySelector('.rs-cwarn') || {innerText: ''}).innerText,
  };
}"""


def shoot(page, out, name):
    path = os.path.join(out, name + ".png")
    page.screenshot(path=path)
    S.say("Took %s." % path)


def world_py(*args, env):
    done = subprocess.run([os.path.join(REPO, ".venv/bin/python"), os.path.join(REPO, "tools/orchestrator-check/world.py"), *args],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=120)
    if done.returncode:
        raise S.Failure("world.py %s failed: %s" % (args[0], (done.stderr or done.stdout)[-400:]))
    return done.stdout.strip()


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    errors = []
    now = datetime.datetime.now(datetime.timezone.utc).replace(second=0, microsecond=0)   # the page server's and the browser's clock: what the gatekeeper signs later is stamped after it
    clock = "datetime(%d, %d, %d, %d, %d, tzinfo=timezone.utc)" % (now.year, now.month, now.day, now.hour, now.minute)
    tmp = os.environ.get("TMPDIR") or "/tmp"
    iso_home = tempfile.mkdtemp(prefix="od-check-home-", dir=tmp)
    shared = tempfile.mkdtemp(prefix="od-check-shared-", dir=tmp)
    project_root = tempfile.mkdtemp(prefix="od-check-project-", dir=tmp)
    S.folders.extend([iso_home, shared, project_root])
    project = os.path.join(project_root, "project")
    sport = free_port_from(8970)
    S.start("stand-in for Anthropic on port %d" % sport, [os.path.join(REPO, "tests", "talk_standin.py"), str(sport)])
    S.wait_until(lambda: listening(sport), "the stand-in to listen", 20, 0.2)
    env_page = {"HOME": iso_home, "CFFIXED_USER_HOME": iso_home, "RELATE_NO_BROWSER": "1", "RELATE_SWITCHES_ON": SWITCHES,
                "ANTHROPIC_API_KEY": FAKE_KEY, "RELATE_ANTHROPIC_URL": "http://127.0.0.1:%d/v1/messages" % sport,
                "RELATE_ASSISTANT_CLAUDE": "/usr/bin/false",
                "RELATE_CREW_CLAUDE": os.path.join(REPO, "tests", "crew_standin.py"),
                # a night started in Talk runs the stand-in Claude (no model, no login, no cost), with a token service that does not exist
                "RELATE_AGENTS_CLAUDE_CMD": "python3 " + os.path.join(REPO, "tools", "real-session", "standin_claude.py"),
                "RELATE_REAL_SESSION_TOKEN_SERVICE": "relate-orchestrator-check-standin-no-such-service", "STANDIN_PAUSE": "2"}   # the research crew's `claude` is its stand-in (no model, no login)
    env_tool = dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", TZ="UTC", **env_page)

    # the played copy, its helper and project, `up` (without the hand-out round: the check runs the round itself, once), the page server
    folder = tempfile.mkdtemp(prefix="od-check-copy-", dir=tmp)
    S.folders.append(folder)
    play = S.start("play of the saved example", ["-m", "gatekeeper.session", "play", S.SESSION, "--into", folder, "--pace", S.PACE_ALL])
    S.PlayLog(play)
    S.wait_until(lambda: play.poll() is not None, "the play to end", 90, 0.2)
    if play.returncode:
        raise S.Failure("The play stopped early.")
    copy = os.path.join(folder, "jonathan")
    S.say(world_py("prepare", copy, HELPER, project, env=env_tool))
    up = S.start("gatekeeper (up) on the played copy",
                 ["-m", "gatekeeper", "up", copy, "--shared", shared, "--helper", HELPER, "--every", "1"],
                 log_path=os.path.join(folder, "up.log"), extra_env={"RELATE_SWITCHES_ON": "talk", "HOME": iso_home})
    S.wait_until(lambda: up.poll() is not None or os.path.exists(os.path.join(copy, "gatekeeper.sock")), "the gatekeeper's socket", 30, 0.2)
    if up.poll() is not None:
        raise S.Failure("The gatekeeper (up) stopped early: " + open(os.path.join(folder, "up.log")).read()[-300:])
    port = free_port_from(sport + 1)
    server = S.start("page server on port %d" % port,
                     ["-c", S.SERVE_AT_CLOCK % clock, copy, "--port", str(port), "--person", "jonathan", "--project", project],
                     log_path=os.path.join(folder, "pageserver.log"), extra_env=env_page)
    S.wait_until(lambda: server.poll() is not None or listening(port), "the page server to listen", 40, 0.2)
    S.wait_until(lambda: _answers(port), "the page server to answer /api/changes", 40, 0.2)
    sw = S.get_json(port, "/api/switches")
    S.say("Switches the page server answers: orchestrator_decides=%s talk=%s overnight=%s." % (sw.get("orchestrator_decides"), sw.get("talk"), sw.get("overnight")))
    if not (sw.get("orchestrator_decides") and sw.get("talk") and sw.get("overnight")):
        raise S.Failure("The page server does not answer the three switches on.")

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = S.pick_browser(pw, args.browser)
        S.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        S.say("Started headless Chromium at %dx%d, scale %s, time zone UTC." % (S.WIDTH, S.HEIGHT, S.SCALE))
        try:
            context = browser.new_context(**S.context_args())
            context.clock.set_fixed_time(now)
            page = context.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/product" % port)
            S.settled(page, {"sel": [".pr-lists"]}, "product")
            S.wait_until(lambda: js(page, "() => !!document.querySelector('.td-head .td-tab')"), "the chat's tabs", 40, 0.2)
            pull_label = "Pull an all-nighter"

            # 4. the standing message and its button (before any hand-out)
            S.wait_until(lambda: pull_label in js(page, PROBE)["pills"], "the standing 'Pull an all-nighter' button", 40, 0.2)
            S.nap(1.0)
            p = js(page, PROBE)
            pic = Pic("talk-pull")
            pic.check(p["open"] and p["conv"] == "team", "Team is open in the dock (conv %r)" % p["conv"])
            msg = [b for b in p["bubbles"] if b["pills"] == [pull_label]]
            pic.check(len(msg) == 1 and msg[0]["text"].startswith("All-Nighter can work through the plan") and "choosing the stop time, spending, tests and helpers itself" in msg[0]["text"],
                      "one standing message from All-Nighter with the one button 'Pull an all-nighter' (%r)" % [b["text"][:60] for b in msg])
            pic.check(p["bubbles"][-1] is not None and p["bubbles"][-1]["pills"] == [pull_label], "it is the last message of Team, and has no 'Not yet'")
            pic.check("Who takes" not in p["dock"], "no 'Who takes ...?' question in Team")
            S.say("  note  the button's text, as the page holds it: %r" % js(page, "() => { const b = [...document.querySelectorAll('.tc-pill')].find(x => /all-nighter/.test(x.textContent)); const c = getComputedStyle(b); return [b.textContent, b.innerHTML, c.wordSpacing, c.letterSpacing, c.fontFamily.slice(0, 40)]; }"))
            shoot(page, out, "talk-pull")
            pic.end("Team with the standing message and its button")

            # 1. All-Nighter's own hand-out: the real round, run once
            ids = json.loads(world_py("tick", copy, LAPTOP, env=dict(env_tool, RELATE_SWITCHES_ON=SWITCHES)).splitlines()[-1])
            S.say("The hand-out round made %d hand-off(s): %s." % (len(ids), ", ".join(ids)))
            S.wait_until(lambda: any(b["text"].startswith("Handed ") for b in js(page, PROBE)["bubbles"]), "the 'Handed' line in Team", 60, 0.3)
            S.nap(1.2)
            p = js(page, PROBE)
            handed = [b for b in p["bubbles"] if b["text"].startswith("Handed ")]
            pic = Pic("talk-handed")
            pic.check(len(ids) == 1, "the round recorded one hand-off (%d)" % len(ids))
            m = HANDED_RE.match(handed[0]["text"]) if handed else None
            pic.check(len(handed) == 1 and m is not None, "one 'Handed <part> to <helper>: it answers N of the M scoring lines ...' line (%r)" % [h["text"] for h in handed])
            part, helper = (m.group(1), m.group(2)) if m else ("?", "?")
            pic.check(helper == "emma-claude", "it names the free helper on the laptop whose round ran: emma-claude (%s)" % helper)
            pic.check(handed and handed[0]["pills"] == [] and not handed[0]["me"], "that line is All-Nighter's, with no button")
            pic.check("Who takes" not in p["dock"] and not any(b["text"].endswith("?") and "takes" in b["text"] for b in p["bubbles"]), "no 'Who takes ...?' question and no no-one-is-building line anywhere in Team")
            pic.check(not any(b["me"] and b["text"].startswith("emma-claude") for b in p["bubbles"]), "no tap of a person's is shown (nobody chose)")
            pic.check(pull_label in p["pills"], "the standing 'Pull an all-nighter' button is still the last thing")
            shoot(page, out, "talk-handed")
            pic.end("Team after All-Nighter handed %s to %s itself, as a done thing" % (part, helper))

            # 2. the person overrules it in words, through the real Talk box
            said = "give %s to %s" % (part, OVERRULE_TO)
            page.fill("#td-in", said)
            page.click('[data-td="ask"]')
            done_line = "Done: %s goes to %s." % (part, OVERRULE_TO)
            S.wait_until(lambda: any(b["text"] == done_line for b in js(page, PROBE)["bubbles"]), "the program's answer %r" % done_line, 60, 0.3)
            S.nap(1.2)
            p = js(page, PROBE)
            texts = [b["text"] for b in p["bubbles"]]
            pic = Pic("talk-overruled")
            pic.check(texts.count(said) == 1 and [b["me"] for b in p["bubbles"] if b["text"] == said] == [True], "the person's line %r shows as theirs, once" % said)
            pic.check(texts.count(done_line) == 1, "the program's answer %r shows once" % done_line)
            i_s, i_d = (texts.index(said) if said in texts else -1), (texts.index(done_line) if done_line in texts else -1)
            pic.check(0 <= i_s < i_d, "the person's line comes before the answer (at %s)" % [i_s, i_d])
            now_line = [b for b in p["bubbles"] if b["text"].startswith("Handed %s to %s" % (part, OVERRULE_TO))]
            pic.check(len(now_line) == 1 and "on matthew's laptop" in now_line[0]["text"],
                      "the hand-out in force now reads as the person's: %r" % [b["text"] for b in now_line])
            pic.check(not any("it answers" in t and t.startswith("Handed ") for t in texts), "All-Nighter's own line for the part is replaced by it, not shown twice")
            pic.check(not any(b["pills"] and b["text"].startswith(("Done:", "give ")) for b in p["bubbles"]), "no button on the person's line or the answer")
            pic.check("Who takes" not in p["dock"], "no 'Who takes ...?' question")
            shoot(page, out, "talk-overruled")
            pic.end("Team with the person's overrule in words, the program's 'Done' answer and the hand-out now in force")

            # 3. the side bar and the helpers screen
            row = "Agents" if js(page, "() => !!(window.App && App.switchOn && App.switchOn('tabs_seven'))") else "AI helpers"   # the screen's name follows the switch `tabs_seven`
            page.evaluate("(h) => { location.hash = h; }", "#/agents")
            S.wait_until(lambda: [a[:10] for a in js(page, SIDE)["act"]] == [row[:10]], "#/agents to open " + row, 20, 0.2)
            page.evaluate("(h) => { location.hash = h; }", "#/helpers")
            S.settled(page, {"sel": [".hp-name"]}, row)
            S.nap(1.5)
            s = js(page, SIDE)
            pic = Pic("helpers-no-agents")
            pic.check(row == "Agents" or not any(i.startswith("Agents") for i in s["items"]), "the side bar has no overnight Agents row (%s)" % " | ".join(i[:14] for i in s["items"]))
            pic.check(any(i.startswith(row) for i in s["items"]) and [a[:10] for a in s["act"]] == [row[:10]], row + " is the lit row")
            pic.check("Pull an all-nighter" not in s["main"] and "Start Claude Code" not in s["main"] and "Usage cap" not in s["main"], row + " has no settings, no Start and no Pull an all-nighter")
            tonight = js(page, "() => document.querySelectorAll('.hp-tonight').length")
            S.say("  note  Tonight's run: %s" % ("shown" if tonight else "not shown (no run has been started in this throwaway world; the section appears once a run exists)"))
            shoot(page, out, "helpers-no-agents")
            pic.end("side bar without the overnight Agents row, and the " + row + " screen")

            # 3b. the side bar alone
            box = js(page, SIDE_BOX)
            pic = Pic("side-bar")
            pic.check(box is not None and box["width"] > 100 and box["x"] == 0, "the side bar is found at the left edge (%s)" % box)
            pic.check(len(s["items"]) >= 5 and not any(i.startswith("Agents") for i in s["items"]), "its rows: %s; none is Agents" % " | ".join(i[:14] for i in s["items"]))
            if box:
                path = os.path.join(out, "side-bar.png")
                page.screenshot(path=path, clip=box)
                S.say("Took %s." % path)
            pic.end("the side bar with its rows and no Agents row")

            # 5. Research
            page.evaluate("(h) => { location.hash = h; }", "#/research")
            S.settled(page, {"sel": [".rs-cp"]}, "research")
            S.wait_until(lambda: js(page, RESEARCH)["button"] or js(page, RESEARCH)["why"], "the crew panel's button or its reason", 40, 0.3)
            S.nap(1.0)
            r = js(page, RESEARCH)
            pic = Pic("research-no-form")
            pic.check(r["button"] is not None, "the button is there (%r)%s" % (r["button"], "" if r["button"] else "; the panel says: " + r["why"]))
            pic.check(r["inputs"] == 0 and r["rules"] == 0, "no settings field and no settings form in the crew panel (%d fields, %d forms)" % (r["inputs"], r["rules"]))
            pic.check(not re.search(r"Minutes|Usage cap|Rounds", r["cpText"]), "the panel has no 'Minutes', 'Usage cap' or 'Rounds' field label")
            pic.check(bool(r["chosen"]) and r["chosen"].startswith("It stops") and r["chosenAfterButton"], "the chosen line stands under the button (%r)" % (r["chosen"],))
            page.evaluate("() => document.querySelector('.rs-chosen').scrollIntoView({block: 'center'})")   # the crew panel is below the judgment cards
            S.nap(0.8)
            vis = js(page, "() => { const r = document.querySelector('.rs-chosen').getBoundingClientRect(), b = document.querySelector('[data-rs=crew-ask]').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && b.top >= 0 && b.bottom <= innerHeight; }")
            pic.check(vis, "the button and the line are in view in the picture")
            shoot(page, out, "research-no-form")
            pic.end("Research with one button and the line saying what the run is given")

            # 6. the words that start a night, typed in Team: the same start as the button (the stand-in Claude runs it)
            page.evaluate("(h) => { location.hash = h; }", "#/product")
            S.settled(page, {"sel": [".pr-lists"]}, "product")
            S.wait_until(lambda: pull_label in js(page, PROBE)["pills"], "the standing 'Pull an all-nighter' button", 40, 0.2)
            typed = "pull an all-nighter"
            before = len(js(page, PROBE)["bubbles"])
            page.fill("#td-in", typed)
            page.click('[data-td="ask"]')
            S.wait_until(lambda: len(js(page, PROBE)["bubbles"]) >= before + 2, "the answer to %r" % typed, 90, 0.3)
            S.nap(1.5)
            p = js(page, PROBE)
            texts = [b["text"] for b in p["bubbles"]]
            i_s = texts.index(typed) if typed in texts else -1
            answer = texts[i_s + 1] if 0 <= i_s < len(texts) - 1 else ""
            run = S.get_json(port, "/api/agents").get("run") or {}
            pic = Pic("talk-words")
            pic.check(texts.count(typed) == 1 and [b["me"] for b in p["bubbles"] if b["text"] == typed] == [True], "the person's words %r show as theirs, once" % typed)
            pic.check(bool(answer) and not [b for b in p["bubbles"] if b["text"] == answer][0]["me"], "All-Nighter's answer follows them: %r" % answer[:200])
            pic.check(bool(re.search(r"\b(until|stop)", answer)) and "helpers" in answer and "test" in answer.lower(),
                      "the answer is the one line of what it chose: the stop time, the helpers and the test command")
            pic.check(bool(run.get("running")) or bool(run.get("id")) or bool(run.get("run")), "a night was started through the real start (the run: %s)" % sorted(run)[:6])
            pic.check(pull_label not in p["pills"], "the standing 'Pull an all-nighter' button is gone: a run is going")
            shoot(page, out, "talk-words")
            pic.end("Team after the words 'pull an all-nighter': the person's message and the one-line answer of what All-Nighter chose")
            context.close()
        finally:
            browser.close()
    return errors


def stop_runs(folders):
    """Stops a night the words started: the runner's process id is in the run's own run.json under one of this tool's folders;
    it is stopped by that id (SIGTERM), never by name."""
    for top in folders:
        for here, _, names in os.walk(top):
            if "run.json" not in names:
                continue
            try:
                pid = json.load(open(os.path.join(here, "run.json"))).get("runner_pid")
            except (OSError, ValueError):
                continue
            if isinstance(pid, int) and pid > 1:
                try:
                    os.kill(pid, signal.SIGTERM)
                    S.say("Stopped the night's runner (process %d)." % pid)
                except OSError:
                    pass
    S.nap(3)


def _answers(port):
    try:
        S.get_json(port, "/api/changes")
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description="Take the orchestrator-decides pictures on a throwaway team copy and check each in the page.")
    ap.add_argument("out_dir")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    S.add_size_args(ap)
    args = ap.parse_args()
    S.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: S.interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: S.interrupted.append("INT"))
    os.makedirs(os.path.abspath(args.out_dir), exist_ok=True)
    code = 0
    try:
        errors = run(args)
        for e in errors:
            S.say("PROBLEM: " + e)
        if errors:
            code = 1
        else:
            S.say("Page console errors: none.")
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
        stop_runs(S.folders)
        if not S.stop_children():
            code = 1
        for d in S.folders:
            shutil.rmtree(d, ignore_errors=True)
        S.say("Removed the temporary folders.")
    if len(results) < 7 or not all(results):
        code = 1
    S.say("%d of 7 pictures passed." % sum(results))
    try:
        with open(os.path.join(os.path.abspath(args.out_dir), "orchestrator-check.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(S.log_lines) + "\n")
    except OSError:
        pass
    sys.exit(code)


if __name__ == "__main__":
    main()
