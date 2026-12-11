"""Browser check of "the event at the top": the real `up`, the real page server, the Event screen, Product's top
lines, New change and the Demo screen in headless Chromium with a virtual authenticator.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/event-check/event_check.py [--out DIR] [--browser PATH]

It needs Playwright in /opt/miniconda3/bin/python, `git`, and `.venv` (the repo's Python). In a temporary
folder it makes a fresh team copy and an owner key (--no-passphrase), a small git project, starts `up` and the
page server (`--person jonathan --project <the project>`), makes the passkey through the page, signs the event from
the saved example's two pages through the Event screen's own controls, a first version and three demo steps, corrects the
event, tries the suggestion path against a stand-in for Anthropic (a made-up key), signs marks, reads Product and
the `event` command, saves pictures into --out, prints one line per check, and stops every process it started by its
process id (also on Ctrl-C), deleting its temporary folder. A failed check does not stop the run (it is counted and
the run goes on); exit 0 only when every check passes and the console has no errors. It never opens a visible
browser (RELATE_NO_BROWSER=1 for every process) and never touches port 8770 or the owner's own folders.
"""
import argparse, glob, http.client, json, os, re, shlex, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(os.getcwd())
PY = str(REPO / ".venv" / "bin" / "python")
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1")
for _k in ("ANTHROPIC_API_KEY", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG"):
    ENV.pop(_k, None)   # a real key or the owner's folders never reach a process of this check
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
FAKE_KEY = "sk-ant-stand-in-not-a-real-key"   # made up; the stand-in never checks it
children = []
transcript = []
PAGE = [None]
OUT = [None]

SETUP = r'''
import sys
from pathlib import Path
sys.path.insert(0, "tests")
from gatekeeper import hooks, keys
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
import test_changes as T
root = Path(sys.argv[1]); owner_key = root / "owner" / "owner.key"
owner_key.parent.mkdir()
owner, pub = keys.generate_keypair()
keys.save_public_key(pub, root / "owner" / "owner.pub")
keys.save_private_key(owner, owner_key)
(root / "shared").mkdir()
laptop = init_copy(root / "laptop", "laptop", root / "owner" / "owner.pub", T.TEAM_FILE)
hk = keys.generate_keypair()
copy = Copy.open(laptop)
lines = "".join('  "%s",\n' % a for a in dict.fromkeys(list(T.HELPER_ALLOW) + list(hooks.SLIP_LINES)))
data = ('helper = "%s"\nversion = 1\nkey = "%s"\ncopy = "laptop"\nallow = [\n%s]\n' % (T.L, T.b64(hk[1]), lines)).encode()
install_slip(copy, data, keys.sign(owner, data))
store_helper_key(copy, T.L, hk[0])
'''


def say(line):
    transcript.append(line)
    print(line, flush=True)


def free_port():
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port != 8770:
            return port


def start(args, env=None, **kw):
    p = subprocess.Popen(args, env=env or ENV, cwd=str(REPO), **kw)
    children.append(p)
    say("started process %d: %s" % (p.pid, " ".join(str(a) for a in args[1:4])))
    return p


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def stop_all():
    for p in reversed(children):
        stop(p)


def call(port, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    data = b"" if body is None else json.dumps(body).encode()
    c.putrequest(method, path, skip_host=True)
    c.putheader("Host", "localhost:%d" % port)
    c.putheader("Origin", "http://localhost:%d" % port)
    c.putheader("Content-Type", "application/json")
    c.putheader("Content-Length", str(len(data)))
    c.endheaders()
    c.send(data)
    r = c.getresponse()
    out = json.loads(r.read().decode())
    c.close()
    return r.status, out


def until(f, what, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        v = f()
        if v:
            return v
        time.sleep(0.3)
    raise AssertionError("timed out waiting for " + what)


RESULTS = []   # (ok, what)


def check(ok, what):
    """One line per check. A failed check is counted, shown with a picture of the page, and the run goes on."""
    what = str(what)
    RESULTS.append(bool(ok))
    if ok:
        say("ok: " + what[:260])
    else:
        say("FAIL: " + what[:600])
        try:
            if PAGE[0] is not None and OUT[0] is not None:
                PAGE[0].screenshot(path=str(OUT[0] / ("fail-%02d.png" % len(RESULTS))))
                say("      picture of the page at the failure: fail-%02d.png" % len(RESULTS))
        except Exception:
            pass


def pick_browser(given):
    if given:
        return given
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    assert builds, "no headless shell in " + CACHE
    return builds[-1]


def norm(t):
    return " ".join(str(t).split())


def sources_from_readme():
    """(address, date read) of each saved page, read from demo/event/README.md."""
    text = (REPO / "demo" / "event" / "README.md").read_text(encoding="utf-8")
    date = re.search(r"read on (\d{4}-\d\d-\d\d)", text).group(1)
    out = {}
    for name in ("relate-rules-2026-11-27.txt", "relate-overview-2026-11-27.txt"):
        row = [l for l in text.splitlines() if l.startswith("| `%s`" % name)][0]
        out[name] = (re.search(r"\| (https://[^ |]+) \|", row).group(1), date)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="scratch/event-check")
    ap.add_argument("--browser")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    OUT[0] = out
    tmp = Path(tempfile.mkdtemp(prefix="event-check-"))
    errors = []
    code = 1
    try:
        rules_name, over_name = "relate-rules-2026-11-27.txt", "relate-overview-2026-11-27.txt"
        rules = (REPO / "demo" / "event" / rules_name).read_text(encoding="utf-8")
        overview = (REPO / "demo" / "event" / over_name).read_text(encoding="utf-8")
        where = sources_from_readme()
        rules_addr, rules_read = where[rules_name]
        over_addr, over_read = where[over_name]
        say("the pages: %s read %s; %s read %s (from demo/event/README.md)" % (rules_addr, rules_read, over_addr, over_read))
        line_of = lambda start: next(l.strip() for l in rules.splitlines() if l.strip().startswith(start))
        L1 = line_of("Relate and connected context (30 points):")
        L2 = line_of("Functionality and completeness (25 points):")
        N1, N2 = "Relate and connected context", "Functionality and completeness"
        box_lines = [l.strip() for l in overview.splitlines() if l.strip().startswith("☐")]
        I1_RAW, I2_RAW = box_lines[0], box_lines[1]
        I1, I2 = norm(I1_RAW.lstrip("☐")), norm(I2_RAW.lstrip("☐"))
        DEADLINE = "Dec 11, 2026 @ 6:00pm PST"
        NAME = "Relate by Neo4j Hackathon"

        subprocess.run([PY, "-c", SETUP, str(tmp)], env=ENV, cwd=str(REPO), check=True)
        laptop, shared, key = tmp / "laptop", tmp / "shared", tmp / "owner" / "owner.key"
        project = tmp / "project"
        (project / "src").mkdir(parents=True)
        (project / "src" / "auth.py").write_text("# sign-in\n")
        (project / "README.md").write_text("A small project.\n")
        git = lambda *a: subprocess.run(["git", "-C", str(project)] + list(a), check=True, capture_output=True,
                                        env=dict(ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
        git("init", "-q")
        git("add", "-A")
        git("commit", "-q", "-m", "start")
        up_args = [PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"]
        up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
        port = free_port()
        serve_args = lambda p: [PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(p), "--person", "jonathan", "--project", str(project)]
        server = start(serve_args(port), stdout=open(tmp / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (tmp / "pageserver.log").read_text(), "the page server's listening line")
        until(lambda: (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
        check(port != 8770, "the page server is on port %d, never 8770" % port)

        api = lambda path: call(port, "GET", path)[1]
        event_now = lambda: api("/api/event")
        demo_answer = lambda: (api("/api/demo") or {}).get("demo")
        posts = []

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="America/Los_Angeles")
            page = ctx.new_page()
            PAGE[0] = page
            page.on("console", lambda m: errors.append("console: " + m.text + " " + str(m.location)) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.on("request", lambda r: posts.append(r.url.split("/", 3)[3]) if r.method == "POST" else None)
            cdp = ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                "protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                "isUserVerified": True, "automaticPresenceSimulation": True}})
            base = "http://localhost:%d/" % port

            def go(h):
                page.goto(base + h)

            def fill_new_change():
                go("#/new")
                page.wait_for_selector('[data-f="name"]')
                page.fill('[data-f="name"]', "Clipboard")
                page.fill('[data-f="sentence"]', "An app saves everything you copy, so you can paste it again later")
                page.fill('[data-f="product"]', "A phone app for iPhone users who miss clipboard history. It saves everything you copy so you can find it again on any of your devices.")
                for i, n in enumerate(["Background saver", "Account sign-in", "Laptop link"], 1):
                    page.click('[data-nw="add"]')
                    page.fill('[data-f="at:%d"]' % i, n)
                page.click('[data-nw="review"]')
                page.wait_for_selector('[data-nw="sign"]')

            # ---- 1. the passkey, made through the page (New change's review step), before any version ----
            say("-- 1. the passkey, made through the page")
            fill_new_change()
            page.click('[data-nw="pk-open"]')
            page.wait_for_selector('[data-nw="pk-make"]')
            page.click('[data-nw="pk-make"]')
            page.wait_for_selector(".nw-code")
            commands = page.locator(".nw-code").all_inner_texts()
            check(len(commands) == 3, "the passkey panel shows the owner's three commands")
            for c in commands:
                argv = shlex.split(re.sub(r"\s+\(on every copy\)\s*$", "", c))
                argv[0] = PY
                if argv[3] == "slip-sign":
                    argv += ["--key", str(key)]
                subprocess.run(argv, env=ENV, cwd=str(REPO), check=True, capture_output=True)
            stop(up)   # `up` reads slips when it starts: stopped by its process id, started again
            up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up2.log", "w"))
            until(lambda: up.poll() is None and (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
            time.sleep(3)
            check(len(api("/api/changes")["changes"]) == 0, "no version is signed yet: the passkey was made and nothing else")

            # ---- 2. the event first, before any version ----
            say("-- 2. the event, before any version")
            go("#/event")
            page.wait_for_selector('[data-ev="start-edit"]')
            side = [t.strip() for t in page.locator(".ni").all_inner_texts()]
            names = [t.split("\n")[0].strip() for t in side]
            check("Event" in names and "Product" in names and names.index("Event") < names.index("Product"),
                  "the side bar lists Event above Product: %s" % names[:4])
            check("No event is set yet" in page.inner_text(".ev-empty") and event_now()["event"] is None, "with no event the screen says so and /api/event has none")
            page.screenshot(path=str(out / "event-empty.png"))
            page.click('[data-ev="start-edit"]')
            page.wait_for_selector('[data-f="paste:a"]')
            page.fill('[data-f="paste:a"]', rules)
            page.fill('[data-f="address:a"]', rules_addr)
            page.fill('[data-f="read:a"]', rules_read)
            page.fill('[data-f="name"]', NAME)
            page.fill('[data-f="words"]', DEADLINE)
            for _ in range(2):
                page.click('[data-ev="ln-add"]')
            for i, (w, n, p) in enumerate([(L1, N1, "30"), (L2, N2, "25")]):
                page.locator('[data-f^="lwords:"]').nth(i).fill(w)
                page.locator('[data-f^="lname:"]').nth(i).fill(n)
                page.locator('[data-f^="lpoints:"]').nth(i).fill(p)
            check(page.locator(".ev-ed .ev-warn").count() == 0, "two scoring lines copied from section 5 show no warning on the screen")
            # one retyped line: the screen warns, refuses to review, and the server refuses it too
            retyped = "Relate and connected context (30 points): How well the project uses Relate's graph."
            page.click('[data-ev="ln-add"]')
            page.locator('[data-f^="lwords:"]').nth(2).fill(retyped)
            page.locator('[data-f^="lname:"]').nth(2).fill(N1)
            page.locator('[data-f^="lpoints:"]').nth(2).fill("30")
            check("Not in the page." in page.locator(".ev-ed").nth(2).inner_text(), "the screen marks the retyped line: Not in the page.")
            posts.clear()
            page.click('[data-ev="ed-review"]')
            until(lambda: page.locator(".ev-foot").count() == 1, "the screen's own refusal")
            foot = page.inner_text(".ev-foot")
            check("Scoring line 3" in foot and "Not in the page" in foot and not any("api/event/drafts" in p for p in posts),
                  "Review and sign refuses on the screen before anything is sent: %s" % foot)
            st, body = call(port, "POST", "/api/event/drafts", {
                "name": NAME, "deadline_words": DEADLINE, "deadline": "",
                "sources": [{"key": "a", "address": rules_addr, "read": rules_read, "paste": rules}],
                "lines": [{"source": "a", "name": N1, "points": "30", "words": retyped}], "items": []})
            check(st == 422 and "not in the page" in (body.get("reason") or "").lower(),
                  "the server refuses the same retyped line (%s): %s" % (st, (body.get("reason") or "")[:120]))
            page.locator(".ev-ed").nth(2).locator('[data-ev="ln-rm"]').click()
            check(page.locator(".ev-ed").count() == 2, "the retyped row is removed; two scoring lines remain")
            page.screenshot(path=str(out / "event-editor.png"))
            page.click('[data-ev="ed-review"]')
            page.wait_for_selector('[data-ev="ed-sign"]')
            review = page.inner_text(".ev-col")
            check("Dec 11, 2026 @ 6:00pm PST" in review and "in your time zone" in review and "2026-12-12T02:00:00Z" not in review.replace(page.inner_text(".ev-code"), ""),
                  "the review shows the deadline as Dec 11, 2026 @ 6:00pm PST in the browser's time zone, and no raw UTC time outside the exact statement")
            statement = json.loads(page.inner_text(".ev-code"))
            check(statement["what"] == "event" and statement["deadline_words"] == DEADLINE and len(statement["lines"]) == 2 and statement["deadline"] == "2026-12-12T02:00:00Z",
                  "the exact statement is the event with the page's deadline words, the UTC time the server read and two lines")
            page.click('[data-ev="ed-sign"]')
            e1 = until(lambda: event_now()["event"] and event_now(), "the signed event on /api/event", 40)
            ev1 = e1["event"]
            check(ev1["name"] == NAME and ev1["deadline_words"] == DEADLINE and ev1["deadline"] == "2026-12-12T02:00:00Z" and ev1["signed_by"] == "jonathan",
                  "GET /api/event holds the event: %s, words %r, %s, signed by %s" % (ev1["name"], ev1["deadline_words"], ev1["deadline"], ev1["signed_by"]))
            check([l["words"] for l in e1["lines"]] == [L1, L2] and [l["points"] for l in e1["lines"]] == [30, 25] and [l["name"] for l in e1["lines"]] == [N1, N2],
                  "both scoring lines are held with the page's exact words, names and points")
            check(ev1["sources"][0]["address"] == rules_addr and ev1["sources"][0]["read"] == rules_read, "the source keeps its address and date read")
            page.wait_for_selector(".ev-dl")
            until(lambda: "Deadline" in page.inner_text(".ev-dl"), "the read view's deadline line")
            rv = page.inner_text(".ev-row2")   # the main column and the right column
            check(re.sub(r" \(\d{4}-\d\d-\d\dT[^)]*\)", "", event_now()["clock"]["line"]) in page.inner_text(".ev-dl") and "Dec 11, 2026 @ 6:00pm PST" in rv and "2026-12-12T02:00:00Z" not in rv,
                  "the read view shows the server's deadline line and the page's words, and no raw UTC time: %s" % page.inner_text(".ev-dl"))
            check("Dec 11, 2026 @ 6:00pm PST" in page.inner_text(".ev-dl"), "the read view writes the deadline in this browser's time zone, as Dec 11, 2026 @ 6:00pm PST")
            first_line_ids = [l["id"] for l in e1["lines"]]

            # Product with an event and no version
            go("#/")
            time.sleep(2.5)
            ptext = page.inner_text(".main")
            say("note: Product with an event and no version shows: %s" % norm(ptext)[:300])
            check(page.locator(".pr-ev").count() == 1 and "No changes yet" in ptext and (lambda m: m is not None and m.start() < ptext.index("No changes yet"))(re.search(r"\d+ (?:minutes?|hours?|days?) left\.", ptext))
                  and "0 of 2 scoring lines answered." in norm(ptext) and page.locator('.pr-ev [data-go="#/event"]').count() == 1,
                  "Product with an event and no version shows the event's hours-left line, how many of its two scoring lines are answered and the link to the Event screen above 'No changes yet'")
            page.screenshot(path=str(out / "product-event-noversion.png"))

            # ---- 3. the first version, its parts, and three demo steps ----
            say("-- 3. a first version, then three demo steps")
            fill_new_change()
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after signing; the foot says: " + page.inner_text(".np-f"))
            first = until(lambda: api("/api/changes")["changes"], "the first change on /api/changes")[0]
            check(first["signer"] == "jonathan", "the first version is signed by jonathan in the app")
            go("#/demo")
            page.wait_for_selector('[data-dm="start-write"]')
            check(event_now()["clock"]["line"] in page.inner_text(".dm-dl"), "the empty Demo screen shows the event's deadline line")
            page.click('[data-dm="start-write"]')
            page.wait_for_selector('[data-f="text:1"]')
            words = ["Copy a link and see the app save it", "Sign in so your copies follow you", "Something copied on the laptop shows up on the phone within five seconds."]
            picks = ["Background saver", "Account sign-in", "Laptop link"]
            for i, (w, p) in enumerate(zip(words, picks), 1):
                if i > 1:
                    page.click('[data-dm="ed-add"]')
                    page.wait_for_selector('[data-f="text:%d"]' % i)
                page.fill('[data-f="text:%d"]' % i, w)
                page.select_option('[data-f="addpart:%d"]' % i, label=p)
                page.wait_for_selector('.dm-ed:nth-child(%d) .dm-part' % i)
            if page.locator(".dm-evdl").count() == 1:
                check(True, "the first step editor does not ask for a deadline: %s" % norm(page.inner_text(".dm-evdl"))[:80])
            else:
                check(False, "with an event signed and no demo yet, the first step editor must not ask for a deadline (#dm-deadline shown: %d; no 'The deadline is the event's' line)" % page.locator("#dm-deadline").count())
                page.fill("#dm-deadline", "2026-12-10T10:00")
            page.click('[data-dm="ed-review"]')
            page.wait_for_selector('[data-dm="ed-sign"]')
            page.click('[data-dm="ed-sign"]')
            page.wait_for_selector(".dm-step[data-step]")
            d = until(lambda: (lambda x: x if x and len(x.get("steps", [])) == 3 else None)(demo_answer()), "GET /api/demo with three steps")
            check([s["text"] for s in d["steps"]] == words, "GET /api/demo shows the three steps in order")
            ev_line = event_now()["clock"]["line"]
            dm_line = d["deadline"]["line"]
            check(d["deadline"]["source"] == "event" and d["deadline"]["words"] == DEADLINE and dm_line[:40] == ev_line[:40],
                  "the Demo screen's deadline is the event's (source %s): %s" % (d["deadline"]["source"], dm_line))
            check(re.sub(r" \(\d{4}-\d\d-\d\dT[^)]*\)", "", dm_line) in page.inner_text(".dm-dl"),   # the screen leaves the UTC text off
                   "the Demo screen shows that line: %s" % page.inner_text(".dm-dl"))
            page.wait_for_selector('[data-dm="edit"]')
            page.click('[data-dm="edit"]')
            page.wait_for_selector('[data-f^="text:"]')
            check(page.locator("#dm-deadline").count() == 0 and "The deadline is the event's" in page.inner_text(".dm-evdl"),
                  "with a demo signed, the step editor does not ask for a deadline: %s" % norm(page.inner_text(".dm-evdl"))[:80])
            page.click('[data-dm="ed-cancel"]')

            # ---- 4. correct the event: a second page and two required items ----
            say("-- 4. correct the event")
            go("#/event")
            page.wait_for_selector('[data-ev="edit"]')
            page.click('[data-ev="edit"]')
            page.wait_for_selector('[data-ev="src-add"]')
            check("saved on this laptop" in page.inner_text('[data-source="a"]'), "the correction opens with the rules page saved on this laptop")
            page.click('[data-ev="src-add"]')
            page.wait_for_selector('[data-f="paste:b"]')
            page.fill('[data-f="paste:b"]', overview)
            page.fill('[data-f="address:b"]', over_addr)
            page.fill('[data-f="read:b"]', over_read)
            for _ in range(2):
                page.click('[data-ev="it-add"]')
            for i, raw in enumerate([I1_RAW, I2_RAW]):
                page.locator('[data-f^="iwords:"]').nth(i).fill(raw)
                page.locator('[data-f^="isource:"]').nth(i).select_option("b")
            unchanged = page.locator(".ev-ed", has_text="Unchanged: keeps its marks.").count()
            check(unchanged == 2, "the two scoring lines show 'Unchanged: keeps its marks.' (found %d)" % unchanged)
            check(page.locator(".ev-ed .ev-warn").count() == 0, "the checklist lines with their leading box show no warning on the screen")
            page.click('[data-ev="ed-review"]')
            page.wait_for_selector('[data-ev="ed-sign"]')
            st2 = json.loads(page.inner_text(".ev-code"))
            check(st2["lines"][0].split("|")[0] == first_line_ids[0] and st2["lines"][1].split("|")[0] == first_line_ids[1] and "☐" not in page.inner_text(".ev-code"),
                  "the statement keeps the two lines' ids and no box character is in it")
            page.click('[data-ev="ed-sign"]')
            e2 = until(lambda: (lambda x: x if x["event"] and len(x["items"]) == 2 else None)(event_now()), "the corrected event on /api/event", 40)
            check([l["id"] for l in e2["lines"]] == first_line_ids, "the corrected event's lines kept their ids")
            check([i["words"] for i in e2["items"]] == [I1, I2] and all("☐" not in i["words"] for i in e2["items"]),
                  "the two required items are held without the leading box: %s" % [i["words"][:30] for i in e2["items"]])
            check([s["key"] for s in e2["event"]["sources"]] == ["a", "b"] and e2["event"]["sources"][1]["address"] == over_addr,
                  "the event now has two sources, a and b, with the overview's address")
            check(e2["event"]["id"] != ev1["id"], "the correction is a new event that replaces the first")

            # ---- 5. the suggestion path, against a stand-in for Anthropic ----
            say("-- 5. suggest from this page, against a stand-in")
            standin_port = free_port()
            standin = start([PY, str(REPO / "tools" / "screen-stills" / "standin_anthropic.py"), str(standin_port)])

            def listening():
                s = socket.socket()
                try:
                    return s.connect_ex(("127.0.0.1", standin_port)) == 0
                finally:
                    s.close()
            until(listening, "the stand-in to listen", 20)
            stop(server)
            server_env = dict(ENV, RELATE_ANTHROPIC_URL="http://127.0.0.1:%d/v1/messages" % standin_port, ANTHROPIC_API_KEY=FAKE_KEY)
            server = start(serve_args(port), env=server_env, stdout=open(tmp / "pageserver2.log", "w"), stderr=subprocess.STDOUT)
            until(lambda: "listening on" in (tmp / "pageserver2.log").read_text(), "the restarted page server's listening line")
            go("#/event")
            errors.clear()   # the page polled the page server while it was stopped for the restart: refused connections, expected
            page.reload()   # a new page load asks /api/assistant again, now of the server that holds the key
            page.wait_for_selector('[data-ev="edit"]')
            page.click('[data-ev="edit"]')
            page.wait_for_selector('[data-ev="src-repaste"]')
            check(page.locator('[data-ev="suggest"]').count() == 0, "no Suggest button while the rules page is only saved (nothing pasted)")
            page.locator('[data-ev="src-repaste"][data-key="a"]').click()
            page.wait_for_selector('[data-f="paste:a"]')
            page.fill('[data-f="paste:a"]', rules)
            check(page.locator('[data-ev="suggest"][data-key="a"]').count() == 1, "the Suggest from this page button shows with the made-up key")
            before = (page.locator('[data-f^="lwords:"]').count(), page.locator('[data-f^="iwords:"]').count())
            page.click('[data-ev="suggest"][data-key="a"]')   # the server answers at once or with 202 and the screen polls; either ends in the filled rows
            until(lambda: "filled in" in (page.inner_text(".ev-foot") if page.locator(".ev-foot").count() else ""), "the suggestion's fill")
            after = (page.locator('[data-f^="lwords:"]').count(), page.locator('[data-f^="iwords:"]').count())
            lw = [page.locator('[data-f^="lwords:"]').nth(i).input_value() for i in range(after[0])]
            iw = [page.locator('[data-f^="iwords:"]').nth(i).input_value() for i in range(after[1])]
            check(before == (2, 2) and after == (5, 7) and L1 in lw and any("Creativity (10 points)" in w for w in lw),
                  "Suggest fills the rows from the rules page: lines %s -> %s, items %s -> %s (the two existing lines are not doubled)" % (before[0], after[0], before[1], after[1]))
            check(any(w.startswith("Project description") or "demo video" in w.lower() for w in iw) and page.locator(".ev-ed .ev-warn").count() == 0,
                  "the suggested rows are all found in the page: no row warns")
            page.screenshot(path=str(out / "event-suggested.png"))
            page.click('[data-ev="ed-cancel"]')
            page.wait_for_selector('[data-ev="marks"]')
            check(len(event_now()["items"]) == 2, "the suggestion is not signed: the event still has two items")
            stop(standin)

            # ---- 6. marks: one part for one scoring line, one demo step for one required item ----
            say("-- 6. marks")
            e3 = event_now()
            part_titles = {p["id"]: p["title"] for p in e3["parts"]}
            saver = [p["id"] for p in e3["parts"] if p["title"] == "Background saver"][0]
            step1 = [s["id"] for s in e3["steps"] if s["title"] == words[0]][0]
            line1, line2 = e3["lines"][0], e3["lines"][1]
            item1, item2 = e3["items"][0], e3["items"][1]
            page.click('[data-ev="marks"]')
            page.wait_for_selector('[data-ev="mk-toggle"]')
            page.click('[data-ev="mk-toggle"][data-thing="%s"][data-target="%s"]' % (saver, line1["id"]))
            page.click('[data-ev="mk-toggle"][data-thing="%s"][data-target="%s"]' % (step1, item1["id"]))
            check("2 marks ticked" in page.inner_text(".ev-bar"), "two marks are ticked: %s" % norm(page.inner_text(".ev-bar")))
            page.screenshot(path=str(out / "event-marks.png"))
            page.click('[data-ev="mk-review"]')
            page.wait_for_selector('[data-ev="mk-sign"]')
            check(json.loads(page.inner_text(".ev-code"))["what"] == "answers", "the exact text to sign is an answers list")
            page.click('[data-ev="mk-sign"]')
            e4 = until(lambda: (lambda x: x if x["answers"] and len(x["answers"]["marks"]) == 2 else None)(event_now()), "the answers list on /api/event", 40)
            l1, l2 = e4["lines"][0], e4["lines"][1]
            i1, i2 = e4["items"][0], e4["items"][1]
            check([p["title"] for p in l1["answered_by"]] == ["Background saver"] and l2["answered_by"] == [],
                  "/api/event: line 1 is answered by Background saver, line 2 by nothing")
            check([s["title"] for s in i1["shown_by"]] == [words[0]] and i1["shown_by"][0]["state"] == "never run" and i2["shown_by"] == [],
                  "/api/event: item 1 is shown by step 1 (state %s), item 2 by nothing" % i1["shown_by"][0]["state"] if i1["shown_by"] else "/api/event: item 1 has no step")
            check([l["id"] for l in e4["lines"]] == first_line_ids, "the marks kept the lines' ids")
            until(lambda: page.locator('[data-line="%s"]' % l1["id"]).count() == 1, "the read view after signing the marks")
            until(lambda: "Background saver" in page.inner_text('[data-line="%s"]' % l1["id"]), "line 1's row to show its part")
            r1 = page.inner_text('[data-line="%s"]' % l1["id"])
            r2 = page.inner_text('[data-line="%s"]' % l2["id"])
            c1 = page.inner_text('[data-item="%s"]' % i1["id"])
            c2 = page.inner_text('[data-item="%s"]' % i2["id"])
            c1all = page.text_content('[data-item="%s"]' % i1["id"])   # the step's name sits behind the item's fold
            check("Background saver answers it." in r1 and "Nothing in the plan answers it yet." in r2 and "Nothing in the plan answers it yet." not in r1,
                  "the read view: the marked line shows its part, the other says Nothing in the plan answers it yet.")
            check("Shown by" in c1all and words[0] in c1all and "never run" in c1.lower() and "Not shown yet" in c2 and I2 in c2,
                  "the read view: the shown item names its step with its state, the other says Not shown yet.")
            page.screenshot(path=str(out / "event-signed.png"))

            # ---- 7. Product ----
            say("-- 7. Product")
            go("#/")
            page.wait_for_selector(".pr-evb .pr-evd")   # the event block, top of Product's right column
            until(lambda: "1 of 2 scoring lines answered." in page.inner_text(".pr-evb"), "Product's event block to count the answered scoring lines", 20)

            def strip_utc(t):   # the block shows the server's line with its UTC text left off
                return re.sub(r" \(\d{4}-\d\d-\d\dT[^)]*\)", "", t)

            def lines_equal():
                a, b, c = page.inner_text(".pr-evb .pr-evd").strip(), strip_utc(event_now()["clock"]["line"]), strip_utc((demo_answer() or {})["deadline"]["line"])
                return (a, b, c) if a == b == c else None
            same = None
            try:
                same = until(lines_equal, "Product's, /api/event's and /api/demo's lines to agree", 12)
            except AssertionError:
                pass
            check(same is not None, "Product's deadline line equals /api/demo's and /api/event's clock.line: %s" % (same[0] if same else
                  (page.inner_text(".pr-evb .pr-evd"), event_now()["clock"]["line"], (demo_answer() or {})["deadline"]["line"])))
            pe = page.inner_text(".pr-evb")
            check(NAME in pe and "hours left" in pe and "1 of 2 scoring lines answered." in norm(pe) and page.locator(".pr-evb .pr-evt").inner_text().strip() == NAME,
                  "Product's event block shows the event's name, the hours left and how many of its two scoring lines are answered: %s" % norm(pe))
            check(page.locator(".pr-evl").count() == 0 and N1 not in page.inner_text(".main"), "the scoring lines themselves stay on the Event screen")
            check(page.locator('.pr-evb [data-go="#/event"]').count() == 1, "Product links to the Event screen from the event block")
            page.screenshot(path=str(out / "product-event.png"))
            browser.close()
            PAGE[0] = None

        # ---- 8. the command on the check's own copy ----
        say("-- 8. python -m gatekeeper event COPY --show-query")
        done = subprocess.run([PY, "-m", "gatekeeper", "event", str(laptop), "--show-query"], capture_output=True, text=True, env=ENV, cwd=str(REPO), timeout=120)
        say("      the command printed %d lines (exit %d)" % (len(done.stdout.splitlines()), done.returncode))
        (out / "event-command.txt").write_text(done.stdout + done.stderr, encoding="utf-8")
        o = norm(done.stdout)
        fin = event_now()
        check(done.returncode == 0 and fin["clock"]["line"] in o and fin["event"]["name"] in o,
              "the command prints the event's name and the same deadline line: %s" % fin["clock"]["line"])
        check(all(l["name"] in o and ("%d points" % l["points"]) in o for l in fin["lines"]) and "Background saver" in o and "nothing answers it" in o,
              "the command prints each scoring line with its points and what answers it (Background saver; nothing answers it)")
        def item_line(i):   # the command's own line for a required item: its words, then each step that shows it with its state, or the plain "nothing" words
            by = ", ".join("step %r (%s) [%s]" % (s["title"], s["id"], s["state"] or "no demo state") for s in i["shown_by"])
            return "%s: %s" % (i["words"], by or "nothing in the record shows it yet")
        item_lines = [norm(l) for l in done.stdout.splitlines()]
        check(all(norm(item_line(i)) in item_lines for i in fin["items"]) and any(i["shown_by"] for i in fin["items"]) and any(not i["shown_by"] for i in fin["items"]),
              "the command prints each required item on its own line, followed by the steps that show it with their ids and states, or by \"nothing in the record shows it yet\" (one item of each kind here)")
        check("MATCH" in done.stdout, "--show-query prints the Cypher queries")

        check(errors == [], "the page console has no errors" + ("" if not errors else ": " + "; ".join(errors)))
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        import traceback
        say("FAIL: the run stopped early with %s: %s" % (type(e).__name__, e))
        say(traceback.format_exc()[-1500:])
        RESULTS.append(False)
        if errors:
            say("console so far: " + "; ".join(errors)[:400])
        if PAGE[0] is not None:
            try:
                PAGE[0].screenshot(path=str(out / "stopped.png"))
            except Exception:
                pass
    finally:
        stop_all()
        say("stopped every process it started (%s); temporary folder removed" % ", ".join(str(p.pid) for p in children))
        shutil.rmtree(tmp, ignore_errors=True)
        fails = RESULTS.count(False)
        say("event_check: %d checks, %d ok, %d FAIL; pictures in %s" % (len(RESULTS), len(RESULTS) - fails, fails, out))
        code = 0 if RESULTS and not fails else 1
        (out / "transcript.txt").write_text("\n".join(transcript) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
