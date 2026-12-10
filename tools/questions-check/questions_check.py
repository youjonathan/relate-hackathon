"""Browser check of open questions with options (switch `questions`): the real `up`, the real page server, the real
question page, Product, the queue, the Graph and the AI helpers screen in headless Chromium with a virtual
authenticator, and two stand-in helpers (no model) building one option each on their own git branch.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/questions-check/questions_check.py [--out DIR] [--browser PATH]

It needs Playwright in /opt/miniconda3/bin/python, `git`, and `.venv` (the repo's Python). Everything lives in a
temporary folder (a fresh HOME, a fresh team copy, an owner key with no passphrase, a small git project and two
worktrees of it). `RELATE_SWITCHES_ON=questions,queue` and `RELATE_NO_BROWSER=1` reach every process it starts.
It prints one line per check, saves the pictures and `checks.txt` into --out, stops every process it started by
its process id (also on Ctrl-C) and deletes its temporary folder. Exit 0 only when every check passes.
"""
import argparse, glob, http.client, json, os, re, shlex, shutil, signal, socket, subprocess, sys, tempfile, time, uuid
from pathlib import Path

REPO = Path(os.getcwd())
PY = str(REPO / ".venv" / "bin" / "python")
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1", RELATE_SWITCHES_ON="questions,queue", TZ="UTC")   # TZ=UTC: every process and the browser show one clock
for _k in ("ANTHROPIC_API_KEY", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG", "RELATE_HOOKS_SESSION", "CODEX_COMPANION_SESSION_ID"):
    ENV.pop(_k, None)   # a real key, the owner's folders or this app's own session never reach a process of this check
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
STANDIN = REPO / "tools" / "real-session" / "standin_claude.py"
children = []
transcript = []
PAGE = [None]
OUT = [None]
FAILS = []
NOK = [0]

SETUP = r'''
import sys
from pathlib import Path
sys.path.insert(0, "tests")
from gatekeeper import hooks, keys, research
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
    transcript.append(str(line))
    print(line, flush=True)


def free_port():
    for p in range(8840, 8860):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("no free port from 8840 to 8859")


def start(args, cwd=None, env=None, **kw):
    p = subprocess.Popen(args, env=env or ENV, cwd=str(cwd or REPO), **kw)
    children.append(p)
    say("started process %d: %s" % (p.pid, " ".join(str(a) for a in args[1:4])))
    return p


def stop_all():
    for p in reversed(children):
        if p.poll() is None:
            try:
                os.kill(p.pid, signal.SIGCONT)   # one held by the check must be able to take the signal
            except OSError:
                pass
            p.terminate()
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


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


def check(ok, what):
    """One line per check. A failed check is counted, a picture is saved, and the run goes on."""
    what = str(what)
    if ok:
        NOK[0] += 1
        say("ok: " + what[:260])
        return True
    say("FAIL: " + what[:600])
    FAILS.append(what)
    page = PAGE[0]
    if page is not None and OUT[0] is not None:
        try:
            page.screenshot(path=str(OUT[0] / ("fail-%02d.png" % len(FAILS))))
        except Exception:
            pass
    return False


class keep_evidence:
    """Around the browser's work: when it stops early, save `fail-stop.png` of the page and say the page console's errors
    while the browser is still open (the logs are copied in the last step)."""
    def __init__(self, errors):
        self.errors = errors

    def __enter__(self):
        return self

    def __exit__(self, kind, value, tb):
        if kind is not None and PAGE[0] is not None and OUT[0] is not None:
            try:
                PAGE[0].screenshot(path=str(OUT[0] / "fail-stop.png"))
            except Exception:
                pass
            say("stopped early: the page console shows %s" % (("; ".join(self.errors))[:1500] if self.errors else "no errors"))
        return False


def head_version(api):
    """The id of the one current version. Not `changes[0]`: /api/changes lists the newest first by the second a change was made
    and then by id, so two changes made in the same second can list the older one first, and a change built on it would fork the idea."""
    def one():
        cur = [c["id"] for c in api("/api/changes")[1]["changes"] if c.get("current")]
        return cur[0] if len(cur) == 1 else None
    return until(one, "exactly one current version on /api/changes")


def pick_browser(given):
    if given:
        return given
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    assert builds, "no headless shell in " + CACHE
    return builds[-1]


def gk(copy, *args, cwd=None, timeout=120):
    return subprocess.run([PY, "-m", "gatekeeper.hooks", *args], capture_output=True, text=True, cwd=str(cwd or REPO), env=ENV, timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="scratch/questions-check")
    ap.add_argument("--browser")
    ap.add_argument("--no-extra", action="store_true", help="make no second change after the pick (a debugging aid: the plain case)")
    ap.add_argument("--until", type=int, default=99, help="stop after this step (a debugging aid)")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    OUT[0] = out
    tmp = Path(tempfile.mkdtemp(prefix="questions-check-")).resolve()
    ENV["HOME"] = str(tmp / "home")
    ENV["CFFIXED_USER_HOME"] = str(tmp / "home")
    (tmp / "home").mkdir()
    errors = []
    try:
        subprocess.run([PY, "-c", SETUP, str(tmp)], env=ENV, cwd=str(REPO), check=True)
        laptop, shared, key = tmp / "laptop", tmp / "shared", tmp / "owner" / "owner.key"
        project = tmp / "project"
        # the package folder is named `pantry` because the stand-in helper (tools/real-session/standin_claude.py) only writes files under `pantry/` or `tests/`
        (project / "pantry").mkdir(parents=True)
        (project / "pantry" / "__init__.py").write_text("# Clipboard\n")
        (project / "README.md").write_text("Clipboard: an app that saves what you copy.\n")
        genv = dict(ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        git = lambda *a, cwd=project: subprocess.run(["git", "-C", str(cwd)] + list(a), check=True, capture_output=True, text=True, env=genv)
        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-q", "-m", "start")
        up_args = [PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"]
        up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
        port = free_port()
        start([PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(port), "--person", "jonathan",
               "--project", str(project)], stdout=open(tmp / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (tmp / "pageserver.log").read_text(), "the page server's listening line")
        until(lambda: (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
        api = lambda path: call(port, "GET", path)
        questions = lambda: api("/api/questions")[1]

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw, keep_evidence(errors):
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="UTC")
            page = ctx.new_page()
            PAGE[0] = page
            page.on("console", lambda m: errors.append("console: " + m.text + " " + str(m.location)) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            cdp = ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                "protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                "isUserVerified": True, "automaticPresenceSimulation": True}})
            base = "http://localhost:%d/" % port

            # ---- 1. a first version with the part "History"; the passkey is made on the way ----
            say("== 1. a fresh team copy, the passkey, a first version with a part History")
            page.goto(base + "#/new")
            page.wait_for_selector('[data-f="name"]')
            page.fill('[data-f="name"]', "Clipboard")
            page.fill('[data-f="sentence"]', "An app saves everything you copy, so you can paste it again later")
            page.fill('[data-f="product"]', "Everything you copy on your iPhone is saved in one app. The app watches the clipboard and tells you each time it saves a copy; you sign in so your copies follow you to your laptop.")
            for i, n in enumerate(["History", "Background saver"], 1):
                page.click('[data-nw="add"]')
                page.fill('[data-f="at:%d"]' % i, n)
            page.click('[data-nw="review"]')
            page.wait_for_selector('[data-nw="sign"]')
            page.click('[data-nw="pk-open"]')
            page.wait_for_selector('[data-nw="pk-make"]')
            page.click('[data-nw="pk-make"]')
            page.wait_for_selector(".nw-code")
            for c in page.locator(".nw-code").all_inner_texts():
                argv = shlex.split(re.sub(r"\s+\(on every copy\)\s*$", "", c))
                argv[0] = PY
                if argv[3] == "slip-sign":
                    argv += ["--key", str(key)]
                subprocess.run(argv, env=ENV, cwd=str(REPO), check=True, capture_output=True)
            up.terminate()   # `up` reads slips when it starts: stopped by its process id, started again
            up.wait(timeout=60)
            up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up2.log", "w"))
            until(lambda: up.poll() is None and (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
            time.sleep(3)
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after confirming; the foot says: " + page.inner_text(".np-f"))
            first = until(lambda: api("/api/changes")[1]["changes"], "the first change on /api/changes")[0]
            graph = until(lambda: (lambda g: g if g.get("parts") else None)(api("/api/graph?version=" + first["id"])[1]), "the graph of the first version")
            parts = {it["name"]: it["id"] for it in graph["items"] if it["kind"] == "Choice"}
            check(first["signer"] == "jonathan" and {"History", "Background saver"} <= set(parts),
                  "1: the first version is confirmed by jonathan in the app and holds the part History: %s" % sorted(parts))
            history_id = parts["History"]
            sw = api("/api/switches")[1]
            check(questions().get("switched_on") is True, "1: the questions switch is on for this run (GET /api/questions switched_on)")
            if args.until < 2:
                return 0

            # ---- 2. asking ----
            say("== 2. Jonathan asks 'How long to keep?' under History")
            page.goto(base + "#/question/new")
            page.wait_for_selector('[data-jf="qu:ask-title"]')
            page.fill('[data-jf="qu:ask-title"]', "How long to keep?")
            page.select_option('[data-jf="qu:ask-under"]', label="History")
            page.fill('[data-jf="qu:ask-opt-0"]', "Clear each day")
            page.fill('[data-jf="qu:ask-opt-1"]', "Keep every copy")
            page.fill('[data-jf="qu:ask-reason"]', "Copies pile up in the keyboard row and we have not heard how long to keep them")
            page.screenshot(path=str(out / "question-new.png"))
            page.click('[data-qu="ask-go"]')
            q = until(lambda: (questions().get("questions") or [None])[0], "the question on GET /api/questions", 40)
            qid = q["id"]
            until(lambda: page.evaluate("location.hash") == "#/question/" + qid, "the page to open the new question's page")
            opts = {o["title"]: o for o in q["options"]}
            check(q["title"] == "How long to keep?" and q["state"] == "open" and len(q["options"]) == 2 and set(opts) == {"Clear each day", "Keep every copy"}
                  and q["asked_by"] == "jonathan" and (q.get("under") or {}).get("title") == "History",
                  "2: GET /api/questions shows the question open, asked by jonathan under History, with two options: %s" % sorted(opts))
            check(questions().get("open") == 1, "2: GET /api/questions counts one open question")
            clear, keep = opts["Clear each day"], opts["Keep every copy"]
            qb = api("/api/queue")[1]
            items = [it for it in json.dumps(qb).split("}") if qid in it]
            check(qid in json.dumps(qb) and "How long to keep?" in json.dumps(qb), "2: GET /api/queue has an item for the question: %s" % (items[0][:200] if items else "none"))
            say("note: queue answer: " + json.dumps(qb)[:600])
            page.goto(base + "#/product")
            page.wait_for_selector(".pr-qh")
            until(lambda: "How long to keep?" in page.inner_text("body"), "Product to list the question")
            ptxt = page.inner_text("body")
            check("Questions" in ptxt and "How long to keep?" in ptxt and "2 options" in ptxt,
                  "2: Product's Questions list shows the question with 2 options")
            check("1 open question" in page.inner_text(".pr-qmark"), "2: Product marks the part History with '1 open question'")
            if args.until < 3:
                return 0

            # ---- 3. two worktrees on option branches, hooks in each, one stand-in helper in each ----
            say("== 3. two stand-in helpers, one per option, each on its own branch")
            qslug = "how-long-to-keep-" + qid.split("-")[-1][:4]
            helpers = {}
            for key_, opt, slug, code in (("clear", clear, "clear-each-day", "clear_copies"), ("keep", keep, "keep-every-copy", "keep_copies")):
                folder = tmp / "options" / slug
                branch = "option/%s/%s" % (qslug, slug)
                git("worktree", "add", "-q", "-b", branch, str(folder))
                done = gk(laptop, "install", str(folder), "--copy", str(laptop), "--person", "jonathan", "--mode", "tell")
                check(done.returncode == 0, "3: hooks installed (tell) in the worktree of %s on branch %s" % (opt["title"], branch))
                helpers[key_] = {"opt": opt, "folder": folder, "branch": branch, "code": code, "session": str(uuid.uuid4()),
                                 "log": tmp / ("helper-%s.log" % key_)}
            fresh = {o["title"]: o for o in questions()["questions"][0]["options"]}
            for key_, h in helpers.items():
                claim = fresh[h["opt"]["title"]]["claim"]
                check(bool(claim) and "--option %s" % h["opt"]["id"] in claim, "3: GET /api/questions gives %s its claim line: %s" % (h["opt"]["title"], (claim or "")[-110:]))
                h["prompt"] = ("Build the option %s of the question How long to keep? in `pantry/%s.py` and `tests/test_%s.py`.\n"
                               "Another helper builds the other option on its own branch. Nothing is settled until a person picks.\n"
                               "Record your task by running exactly this command: %s\n" % (h["opt"]["title"], h["code"], h["code"], claim))
            files_of = lambda h: [p.relative_to(h["folder"]).as_posix() for p in (h["folder"] / "pantry").glob("*_copies.py")]
            for key_, h in helpers.items():
                h["proc"] = start([PY, str(STANDIN), "-p", h["prompt"], "--session-id", h["session"], "--output-format", "stream-json", "--verbose",
                                   "--include-hook-events", "--standin-pause", "15"], cwd=h["folder"], stdout=open(h["log"], "w"), stderr=subprocess.STDOUT)
            work_of = lambda title: next(o for o in questions()["questions"][0]["options"] if o["title"] == title)["work"]
            until(lambda: all(work_of(h["opt"]["title"]) for h in helpers.values()), "both helpers to record their task", 90)
            for key_, h in helpers.items():
                w = work_of(h["opt"]["title"])
                check(len(w) == 1 and w[0]["title"].startswith("Build") and w[0].get("agent"), "3: the option %s shows its helper's work: %s" % (h["opt"]["title"], json.dumps(w)[:200]))
            check(questions().get("can_build") is False, "3: can_build is false in step 1 of the build (the claim line stands in for the button)")

            # ---- 4. a research note that supports Clear each day ----
            say("== 4. Emma's interview note supports Clear each day")
            (tmp / "interview.txt").write_text("Interview with a tester, Saturday: he never scrolls past the first few copies, so older ones only get in the way.\n")
            done = gk(laptop, "note", "--copy", str(laptop), "--title", "Tester interview: never scrolls past the first few copies",
                      "--summary", "One tester never scrolls past the first few copies and wants old ones cleared.",
                      "--text-file", str(tmp / "interview.txt"), "--supports", clear["id"], "--person", "jonathan")
            say("note command: exit %d: %s" % (done.returncode, (done.stdout + done.stderr).strip()[:300]))
            check(done.returncode == 0, "4: the note command is accepted (a person who has confirmed something on this team must save it: Emma has not, so Jonathan saves Emma's interview)")
            q = until(lambda: (lambda x: x if next(o for o in x["options"] if o["id"] == clear["id"])["evidence"] else None)(questions()["questions"][0]), "the note on the option's evidence")
            ev = next(o for o in q["options"] if o["id"] == clear["id"])["evidence"]
            note_id = ev[0]["note"]
            check(len(ev) == 1 and ev[0]["stance"] == "supports" and ev[0]["added_by"] == "jonathan" and "never scrolls past" in ev[0]["title"]
                  and not next(o for o in q["options"] if o["id"] == keep["id"])["evidence"],
                  "4: Clear each day's evidence is the note (supports, added by %s), Keep every copy has none" % ev[0].get("added_by"))
            page.goto(base + "#/question/" + qid)
            page.wait_for_selector(".qu-opt")
            until(lambda: "never scrolls past" in page.inner_text(".qu-opt[data-option='%s']" % clear["id"]), "the question page to show the note under the option")
            otxt = page.inner_text(".qu-opt[data-option='%s']" % clear["id"])
            check("supports" in otxt and "Tester interview" in otxt and "never scrolls past" not in page.inner_text(".qu-opt[data-option='%s']" % keep["id"]),
                  "4: the question page shows the note as Clear each day's evidence only: %s" % " ".join(otxt.split())[:160])
            side = page.inner_text(".qu-side")
            check("--option %s" % clear["id"] in side and "--option %s" % keep["id"] in side, "3: the page shows each option's claim line in the right column (no button yet)")
            check("Jonathan asked at" in page.inner_text(".qu-main"), "2: the question page says who asked and when")
            for h in helpers.values():
                t = page.inner_text(".qu-opt[data-option='%s']" % h["opt"]["id"]).lower()
                check("laptop" in t and "claude" in t, "3: the question page shows the helper under %s: %s" % (h["opt"]["title"], " ".join(t.split())[:140]))
            time.sleep(1)
            page.screenshot(path=str(out / "question-open.png"))
            page.goto(base + "#/product")
            page.wait_for_selector(".pr-qh")
            until(lambda: "1 note" in page.inner_text("body"), "Product's list to count the note", 20)
            page.screenshot(path=str(out / "product-question.png"))
            page.click('[data-q="toggle"]')
            page.wait_for_selector(".qp .qi")
            # the queue is read again with the page's slow read, so the card may count the note a few seconds late
            until(lambda: "1 note" in page.inner_text(".qp"), "the queue card to count the note", 60)
            qi = page.inner_text(".qp")
            check("How long to keep?" in qi and "waits for a pick" in qi and "1 note" in qi, "2: the queue card says the question waits for a pick, 2 options, 1 note: %s" % " ".join(qi.split())[:160])
            time.sleep(1.5)   # the panel slides down: the picture is taken when it has stopped
            page.screenshot(path=str(out / "queue-question.png"))
            page.click('[data-q="close"]')
            page.goto(base + "#/graph")
            page.wait_for_selector('[data-bloom="questions"]', state="attached", timeout=20000)
            time.sleep(2)
            gtxt = " | ".join(page.evaluate("Array.from(document.querySelectorAll('div[data-bloom-q]')).map(function(e){return e.getAttribute('title')||e.textContent})"))
            check("How long to keep?" in gtxt and "Clear each" in gtxt and "Keep every" in gtxt, "5: the Graph draws the question and its options: %s" % " ".join(gtxt.split())[:140])
            page.screenshot(path=str(out / "graph-question.png"))
            if args.until < 5:
                return 0

            # ---- 5. the pick ----
            say("== 5. Jonathan picks Clear each day, resting on the note")
            page.goto(base + "#/question/" + qid)
            page.wait_for_selector('[data-qu="pick-open"]')
            page.click('[data-qu="pick-open"][data-option="%s"]' % clear["id"])
            page.wait_for_selector('[data-qu="pick-go"]')
            check(page.locator('[data-qu="tick"][data-note="%s"]' % note_id).is_checked(), "5: the pick panel has the supporting note ticked")
            until(lambda: all(files_of(h) for h in helpers.values()), "both helpers to write their first file", 120)
            pre = {k: {f: (h["folder"] / f).read_text() for f in files_of(h)} for k, h in helpers.items()}
            # Hold both stand-ins so neither takes a step between the pick and the later change (a helper
            # that steps there is told its sentence on the pick's own change, and its row then says only that).
            for h in helpers.values():
                os.kill(h["proc"].pid, signal.SIGSTOP)
            say("note: both stand-in helpers held (SIGSTOP) until the later change is confirmed")
            time.sleep(1)
            page.click('[data-qu="pick-go"]')
            until(lambda: questions()["questions"][0]["state"] == "picked", "the question to read picked", 60)
            q = questions()["questions"][0]
            say("note: pick: " + json.dumps(q["pick"]))
            if args.until < 6:
                return 0

            # ---- 6. the plan after the pick; then one more change before either helper has stepped ----
            say("== 5/6. the plan after the pick, then one more small change")
            pick = q["pick"]
            pick_ver = pick["version"]
            changes = api("/api/changes")[1]["changes"]
            if not args.no_extra:
                st, made = call(port, "POST", "/api/drafts", {"replaces": head_version(api), "sentence": "Copy alerts under the saver",
                                                              "reason": "People want a notice each time a copy is saved", "add_under": [[parts["Background saver"], "Copy alerts"]]})
                check(st == 201, "6: one more small change drafted (Copy alerts under Background saver): %s" % (made.get("reason") or st))
                res = page.evaluate("(a) => App.signDraft(a[0], a[1])", [made["id"], made["statement"]])
                check(res.get("ok") is True, "6: the small change is confirmed through the page: %s" % json.dumps(res)[:120])
            def screen_rows(txt):   # each helper's row text, cut at the next helper's name
                at = sorted((txt.find(n), n) for n in ("keep-every-copy", "clear-each-day") if txt.find(n) >= 0)
                return {n: txt[i:(at[k + 1][0] if k + 1 < len(at) else len(txt))] for k, (i, n) in enumerate(at)}

            def helpers_screen(tag, png, settled=None):
                page.goto(base + "#/helpers")
                time.sleep(2.5)
                t0 = time.time()
                while settled and not settled(" ".join(page.inner_text("body").split())) and time.time() - t0 < 40:
                    time.sleep(1)
                txt = " ".join(page.inner_text("body").split())
                page.screenshot(path=str(out / png))
                hj = api("/api/helpers")[1]
                say("note: /api/helpers (%s): %s" % (tag, json.dumps(hj)[:1800]))
                newest_id = api("/api/changes")[1]["changes"][0]["id"]
                cj = api("/api/changes/" + newest_id)[1]
                say("note: /api/changes/<newest> helpers (%s): coverage=%s opening=%s helpers=%s" % (tag, json.dumps(cj.get("coverage"))[:200], json.dumps(cj.get("opening"))[:300], json.dumps(cj.get("helpers"))[:1500]))
                say("note: AI helpers screen (%s, after %.0f s more than the first look): %s" % (tag, time.time() - t0, txt[txt.find("AI helpers Mine"):][:900]))
                return txt, hj
            before_txt, before_hj = helpers_screen("before the helpers step", "helpers-before-step.png")
            rows = screen_rows(before_txt)
            cov_v = lambda hj: hj.get("coverage", "").split("heard ")[-1].split(";")[0]
            check("0 of 2 have heard" in before_hj.get("coverage", "") and all(not any(e["heard"] for e in x["heard"] if e["version"] == cov_v(before_hj)) for x in before_hj["helpers"]),
                  "6: before either helper steps, /api/helpers says: %s" % before_hj.get("coverage"))
            check("0 of 2 AI helpers have heard it" in before_txt and all("Not heard yet" in r for r in rows.values()) and len(rows) == 2,
                  "6: before either helper steps, the screen says '0 of 2 AI helpers have heard it', each row Not heard yet")
            check("Keep every copy" in rows.get("keep-every-copy", "") and "set aside by Jonathan" in rows.get("keep-every-copy", "") and "Stop." in rows.get("keep-every-copy", "")
                  and "picked by Jonathan" in rows.get("clear-each-day", ""),
                  "6: before it steps, each option helper's row says what it will hear first: set aside and Stop for Keep every copy, picked for Clear each day")
            for h in helpers.values():
                os.kill(h["proc"].pid, signal.SIGCONT)
            say("note: both stand-in helpers released (SIGCONT)")
            say("note: the pick and the small change were confirmed while helper files were: %s" % {k: len(files_of(h)) for k, h in helpers.items()})
            g = until(lambda: (lambda r: r if r.get("items") else (say("note: /api/graph?version= answered %s" % json.dumps(r)[:200]) and None))(api("/api/graph?version=" + pick_ver)[1]), "the graph of the pick's change", 30)
            names = {it["id"]: it["name"] for it in g["items"] if it["kind"] == "Choice"}
            became = pick["became"]["id"]
            check(names.get(became) == "Clear each day" and "Keep every copy" not in names.values(),
                  "5: the plan (/api/graph of the pick's change) holds Clear each day as a new part and not Keep every copy: %s" % sorted(names.values()))
            q = questions()["questions"][0]
            so = {o["title"]: o for o in q["options"]}
            check(so["Clear each day"]["state"] == "picked" and so["Keep every copy"]["state"] == "set aside" and len(so["Keep every copy"]["work"]) == 1
                  and q["pick"]["by"] == "jonathan",
                  "5: Clear each day is picked, Keep every copy is set aside and still lists its helper's work")
            check(q["pick"]["rested"] == "evidence" and [n["note"] for n in q["pick"]["rested_on"]] == [note_id],
                  "5: the pick says it rested on the note: %s" % json.dumps(q["pick"]["rested_on"]))
            page.goto(base + "#/question/" + qid)
            until(lambda: "Picked:" in page.inner_text(".qu-main"), "the question page to say Picked")
            mt = " ".join(page.inner_text(".qu-main").split())
            check("Picked: Clear each day" in mt and "Rested on" in mt and "Tester interview" in mt and "Set aside" in mt and "Keep every copy" in mt,
                  "5: the question page says picked, rested on the note, set aside and kept: %s" % mt[:230])
            page.goto(base + "#/product")
            page.wait_for_selector(".pr-qh")
            until(lambda: "Picked" in page.inner_text("body"), "Product's list to show the pick")
            ptxt = " ".join(page.inner_text("body").split())
            check("Clear each day" in ptxt and "Tester interview" in ptxt and "1 open question" not in ptxt, "5: Product's Questions list shows the pick, rested on the note, and no open mark: %s" % ptxt[ptxt.find("Questions"):][:200])
            page.screenshot(path=str(out / "product-picked.png"))
            page.goto(base + "#/change/" + pick_ver)
            page.wait_for_selector(".ch-ql", timeout=20000)
            cl = " ".join(page.inner_text(".ch-ql").split()) if page.locator(".ch-ql").count() else ""
            check("Picked" in cl and "Clear each day" in cl and "Tester interview" in cl and "Set aside" in page.inner_text("body"),
                  "5: the change page of the pick shows its line: %s" % cl[:220])
            page.screenshot(path=str(out / "change-picked.png"))
            page.goto(base + "#/graph")
            page.wait_for_selector('[data-bloom="questions"]', state="attached", timeout=20000)
            time.sleep(2)
            gj = "(function(){return Array.from(document.querySelectorAll('div[data-bloom-q]')).map(function(e){return (e.getAttribute('title')||e.textContent)})})()"
            gl = page.evaluate(gj)
            check("How long to keep?" in gl and "Clear each day" in gl and "Keep every copy" in gl and "Tester interview: never scrolls past the first few copies" in gl
                  and page.locator("div.gq-aside").count() >= 1 and page.locator('path[data-bloom-q^="pick"]').count() >= 1,
                  "5: the Graph draws the question, its options and the note, the set-aside option dimmed and a line to the new part: %s" % gl)
            page.screenshot(path=str(out / "graph-question-picked.png"))
            if args.until < 7:
                return 0

            # ---- 6. what each helper heard ----
            say("== 6. what each helper heard")
            until(lambda: all(h["proc"].poll() is not None for h in helpers.values()), "both stand-in helpers to end", 180)

            def heard(h):
                texts = []
                for line in h["log"].read_text().splitlines():
                    try:
                        o = json.loads(line)
                    except ValueError:
                        continue
                    if o.get("subtype") == "hook_response":
                        try:
                            spec = json.loads(o.get("output") or o.get("stdout") or "{}").get("hookSpecificOutput") or {}
                        except ValueError:
                            continue
                        if spec.get("additionalContext"):
                            texts.append(spec["additionalContext"])
                        if spec.get("permissionDecisionReason"):
                            texts.append(spec["permissionDecisionReason"])
                return "\n\n".join(texts)

            def result(h):
                for line in reversed(h["log"].read_text().splitlines()):
                    try:
                        o = json.loads(line)
                    except ValueError:
                        continue
                    if o.get("type") == "result":
                        return o.get("result") or ""
                return ""
            hs, he = heard(helpers["clear"]), heard(helpers["keep"])
            (out / "heard-clear-each-day.txt").write_text(hs)
            (out / "heard-keep-every-copy.txt").write_text(he)
            m = re.search(r"Your option .{0,3}Clear each day.{0,3} was picked by Jonathan at [^.]*\.[^\n]*", hs)
            check(m is not None and "Carry on." in hs, "6: the picked helper heard: %s" % (m.group(0)[:230] if m else "nothing like it (see heard-clear-each-day.txt)"))
            check("Stopped" not in result(helpers["clear"]) and "def main" in (helpers["clear"]["folder"] / "pantry" / "clear_copies.py").read_text(),
                  "6: the picked helper carried on and finished its file: %s" % result(helpers["clear"]))
            m = re.search(r"Your option .{0,3}Keep every copy.{0,3} was set aside by Jonathan at [^,]*, who picked .{0,3}Clear each day.{0,3}\. Leave your files and your branch as they are\. Stop\.", he)
            check(m is not None, "6: the set-aside helper heard: %s" % (m.group(0)[:260] if m else "nothing like it (see heard-keep-every-copy.txt)"))
            post = {f: (helpers["keep"]["folder"] / f).read_text() for f in files_of(helpers["keep"])}
            check(result(helpers["keep"]).startswith("Stopped") and "def main" not in "".join(post.values()),
                  "6: the stand-in of the set-aside helper stopped before its last step: %s" % result(helpers["keep"]))
            time.sleep(2)
            again = {f: (helpers["keep"]["folder"] / f).read_text() for f in files_of(helpers["keep"])}
            check(again == post and post and all('NAME = "keep_copies"' in post[f] for f in pre["keep"]) and "def main" not in "".join(post.values()),
                  "6: its files stay as they were after it heard (it stopped one step short: no final edit), and still hold what it wrote before the pick")
            br = git("branch", "--list", helpers["keep"]["branch"]).stdout
            check(helpers["keep"]["branch"] in br and helpers["keep"]["folder"].exists(), "6: the set-aside option's branch and folder are kept: %s" % br.strip())
            check(args.no_extra or ("Copy alerts" in he and "Copy alerts" in hs),
                  "6: with one more change after the pick, each helper that had not yet stepped still heard its own sentence and the later change (Copy alerts)")

            def stop_run(h):
                data = {"session_id": h["session"], "cwd": str(h["folder"]), "hook_event_name": "PreToolUse", "tool_name": "Write",
                        "tool_input": {"file_path": str(h["folder"] / "pantry" / "late.py"), "content": "x = 1\n"}}
                return subprocess.run([PY, "-m", "gatekeeper.hooks", "run", "--copy", str(laptop), "--mode", "stop", "--person", "jonathan"],
                                      input=json.dumps(data), capture_output=True, text=True, cwd=str(h["folder"]), env=ENV, timeout=120)
            d = stop_run(helpers["keep"])
            refused = d.returncode == 2 or '"deny"' in d.stdout
            say("note: stop-mode run for the set-aside helper: exit %d, %s" % (d.returncode, (d.stdout + d.stderr).strip()[:700]))
            check(refused and "set aside" in (d.stdout + d.stderr), "6: in stop mode the set-aside helper's next tool call is refused, with the set-aside sentence")
            d = stop_run(helpers["clear"])
            check(d.returncode == 0 and '"deny"' not in d.stdout, "6: in stop mode the picked helper's next tool call is not refused")
            hp = until(lambda: (lambda w: w if all(x["heard_pick"] is True for o in w for x in o["work"]) else None)(questions()["questions"][0]["options"]),
                       "heard_pick to read true on both options' work", 60)
            check(all(x["heard_pick"] is True and x.get("heard_at") for o in hp for x in o["work"]), "6: heard_pick is true, with a time, for the work under both options")
            page.goto(base + "#/question/" + qid)
            until(lambda: page.inner_text(".qu-main").count("heard the pick") >= 2, "the question page to say both helpers heard the pick", 30)
            check(True, "6: the question page says each helper heard the pick")
            page.screenshot(path=str(out / "question-picked.png"))
            time.sleep(3)
            ht, after_hj = helpers_screen("after both helpers stepped past the pick and the later change", "helpers-heard.png",
                                          lambda t: "0 of 2 AI helpers have heard it" not in t)
            if "0 of 2 AI helpers have heard it" in ht:   # stale, or wrong? a reload tells the two apart
                page.reload()
                time.sleep(4)
                rt = " ".join(page.inner_text("body").split())
                say("note: after a reload of the page the AI helpers screen says: %s" % rt[rt.find("AI helpers Mine"):][:500])
                page.screenshot(path=str(out / "helpers-heard-after-reload.png"))
                check("0 of 2 AI helpers have heard it" not in rt, "6: after a reload the AI helpers screen counts the helpers that heard (the first look was stale)")
            rows = screen_rows(ht)
            newest = cov_v(after_hj)
            say("note: newest change by /api/changes %s; /api/helpers coverage names %s" % (api("/api/changes")[1]["changes"][0]["id"], newest))
            check("2 of 2 have heard " + newest in after_hj.get("coverage", "") and all(any(e["heard"] and e["version"] == newest for e in x["heard"]) for x in after_hj["helpers"]),
                  "6: after both helpers stepped, /api/helpers says: %s" % after_hj.get("coverage"))
            check("Every AI helper has heard it" in ht and len(rows) == 2 and all("Not heard yet" not in r for r in rows.values()),
                  "6: the AI helpers screen agrees with /api/helpers: %s" % ht[ht.find("AI helpers Mine"):][:330])
            if args.until < 8:
                return 0

            # ---- 7. a raised clash: a later change, the helper says it clashes, Jonathan asks the team ----
            say("== 7. a later change clashes with the clear-each-day helper's work; it raises it; Jonathan asks the team")
            st, made = call(port, "POST", "/api/drafts", {"replaces": head_version(api), "sentence": "Pinned copies never clear",
                                                          "reason": "People pin addresses they need the next morning",
                                                          "add_under": [[parts["Background saver"], "Pin rule"]]})
            check(st == 201, "7: Jonathan's later change 'Pinned copies never clear' is drafted: %s" % (made.get("reason") or st))
            res = page.evaluate("(a) => App.signDraft(a[0], a[1])", [made["id"], made["statement"]])
            check(res.get("ok") is True, "7: the later change is confirmed through the page: %s" % json.dumps(res)[:120])
            late_ver = until(lambda: next((c["id"] for c in api("/api/changes")[1]["changes"] if c.get("sentence") == "Pinned copies never clear"), None), "the later change on /api/changes")
            h = helpers["clear"]
            hook_in = {"session_id": h["session"], "cwd": str(h["folder"]), "hook_event_name": "UserPromptSubmit", "prompt": "carry on"}

            def hear_again():   # the helper's next step: the hook runs as Claude Code runs it and hands back what the helper is told
                d = subprocess.run([PY, "-m", "gatekeeper.hooks", "run", "--copy", str(laptop), "--mode", "tell", "--person", "jonathan"],
                                   input=json.dumps(hook_in), capture_output=True, text=True, cwd=str(h["folder"]), env=ENV, timeout=120)
                try:
                    return (json.loads(d.stdout or "{}").get("hookSpecificOutput") or {}).get("additionalContext") or ""
                except ValueError:
                    return ""

            def say_back_clash(text, ways, said):   # the helper runs the told say-back command with --clash and its ways, as its Bash tool does
                m = re.search(r"is recorded by running: (.+)$", text, re.M)
                if not m:
                    return None
                flags = " ".join('--option "%s"' % w for w in ways)
                cmd = re.sub(r'"one line"\s*$', '--clash %s "%s"' % (flags, said), m.group(1).strip())
                cmd = re.sub(r"^(\s*)python(\s)", lambda x: x.group(1) + PY + x.group(2), cmd)
                say("note: the helper runs: " + cmd[:420])
                return subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=str(h["folder"]), env=ENV, timeout=300)
            heard_late = hear_again()
            (out / "heard-raise.txt").write_text(heard_late)
            check(late_ver in heard_late and "Pinned copies never clear" in heard_late and "--clash" in heard_late and "a way the team could go" in heard_late
                  and "is recorded by running:" in heard_late,
                  "7: the clear-each-day helper hears the later change and, after the say-back command, the sentence about --clash and --option: %s" % heard_late[-300:].replace("\n", " "))
            line = "Pins that never clear mean a second clearing rule; mine assumes one"
            ways = ["Clear everything each day", "Clear each day except pins"]
            done = say_back_clash(heard_late, ways, line)
            check(done is not None and done.returncode == 0 and "Raised a clash" in done.stdout,
                  "7: the helper's say-back with --clash and two --option is accepted: %s" % ((done.stdout + done.stderr).strip()[:300] if done else "no command told"))
            raise_ = until(lambda: next((r for r in (questions().get("raised") or []) if r["version"] == late_ver), None), "the raise on GET /api/questions")
            check(raise_["line"] == line and raise_["options"] == ways and raise_["question"] is None and raise_.get("work"),
                  "7: GET /api/questions holds the raise with its line, its two ways, its work and no question yet: %s" % json.dumps(raise_)[:300])
            check(questions().get("open") == 0, "7: the raise asked nobody anything: GET /api/questions still counts no open question")
            page.goto(base + "#/helpers")
            until(lambda: "Raised a clash" in page.inner_text("body"), "the AI helpers screen to show 'Raised a clash'", 60)
            time.sleep(1.5)
            ht = " ".join(page.inner_text("body").split())
            check(ways[0] in ht and ways[1] in ht and "Ask the team" in ht,
                  "7: the AI helpers screen shows 'Raised a clash', the two ways and 'Ask the team': %s" % ht[ht.find("Raised a clash"):][:260])
            page.screenshot(path=str(out / "helpers-raised.png"))
            page.click(".hp-ask")
            until(lambda: "question/new?raised=" in page.evaluate("location.hash"), "the form to open from the raise")
            page.wait_for_selector('[data-jf="qu:ask-title"]')
            until(lambda: page.input_value('[data-jf="qu:ask-opt-0"]') != "", "the form to fill the ways", 20)
            opt0, opt1 = page.input_value('[data-jf="qu:ask-opt-0"]'), page.input_value('[data-jf="qu:ask-opt-1"]')
            ft = " ".join(page.inner_text("body").split())
            check([opt0, opt1] == ways and page.input_value('[data-jf="qu:ask-title"]') == "" and line in ft and "A helper raised a clash" in ft,
                  "7: 'Ask the team' opens the form with the helper's line above, the two ways filled in and the title empty: %s | %s" % (opt0, opt1))
            page.fill('[data-jf="qu:ask-title"]', "Do pins ever clear?")
            page.fill('[data-jf="qu:ask-reason"]', "A helper says pins that never clear clash with its one clearing rule")
            time.sleep(0.5)
            page.screenshot(path=str(out / "question-from-raised.png"))
            page.click('[data-qu="ask-go"]')
            nq = until(lambda: next((x for x in questions()["questions"] if x["title"] == "Do pins ever clear?"), None), "the new question on GET /api/questions", 40)
            until(lambda: page.evaluate("location.hash") == "#/question/" + nq["id"], "the page to open the new question")
            until(lambda: "Asked from" in page.inner_text(".qu-main"), "the question page to say where it came from", 30)
            qt = " ".join(page.inner_text(".qu-main").split())
            check(line in qt and nq["state"] == "open" and {o["title"] for o in nq["options"]} == set(ways),
                  "7: the question is an ordinary open question with the two ways, and its page says: %s" % qt[qt.find("Asked from"):][:200])
            time.sleep(1)
            page.screenshot(path=str(out / "question-asked-from.png"))
            r2 = next(r for r in questions()["raised"] if r["id"] == raise_["id"])
            check(r2["question"] == nq["id"] and (nq.get("raised_from") or {}).get("id") == raise_["id"],
                  "7: GET /api/questions shows the raise's question set to the new question: %s" % r2["question"])
            page.goto(base + "#/helpers")
            time.sleep(4)
            ht2 = " ".join(page.inner_text("body").split())
            # The row reads the newest change; Jonathan's asking change is now the newest, so the raise (on the earlier change) is no longer on the row.
            say("note: after the question was asked the AI helpers screen says (row for the newest change): %s" % ht2[ht2.find("AI helpers Mine"):][:420])
            page.screenshot(path=str(out / "helpers-after-asked.png"))
            # a second raise, with no question asked from it, for the queue card
            st, made = call(port, "POST", "/api/drafts", {"replaces": head_version(api), "sentence": "Alerts go quiet at night",
                                                          "reason": "People asked for fewer notices", "add_under": [[parts["Background saver"], "Quiet hours"]]})
            res = page.evaluate("(a) => App.signDraft(a[0], a[1])", [made["id"], made["statement"]])
            check(st == 201 and res.get("ok") is True, "7: a second later change 'Alerts go quiet at night' is confirmed")
            done = say_back_clash(hear_again(), ["Quiet alerts only", "Alerts always on"], "Quiet alerts leave out the copies my rule clears")
            check(done is not None and done.returncode == 0, "7: the helper raises a second clash, which no question has been asked from: %s" % ((done.stdout + done.stderr).strip()[:160] if done else "no command told"))
            until(lambda: any(r["question"] is None for r in questions().get("raised") or []), "the second raise on GET /api/questions")
            page.goto(base + "#/product")
            page.wait_for_selector(".pr-qh")
            page.click('[data-q="toggle"]')
            page.wait_for_selector(".qp .qi")
            end = time.time() + 45
            while time.time() < end and " says a change clashes with its work" not in page.inner_text(".qp"):
                time.sleep(0.3)
            qi = " ".join(page.inner_text(".qp").split())
            check(" says a change clashes with its work" in qi and "Ask the team" in qi and "Not now" in qi and "Quiet alerts leave out" in qi,
                  "7: the queue's Your turn panel holds the raise's card with 'Ask the team' and 'Not now': %s" % qi[:260])
            time.sleep(1.5)
            page.screenshot(path=str(out / "queue-raised.png"))
            page.click('[data-q="close"]')
            browser.close()
        check(errors == [], "the page console has no errors" + ("" if not errors else ": " + "; ".join(errors)))
        say("questions_check: %d ok, %d failed; pictures in %s" % (NOK[0], len(FAILS), out))
        return 1 if FAILS else 0
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        import traceback
        say("FAIL: %s: %s" % (type(e).__name__, e))
        traceback.print_exc()
        return 1
    finally:
        stop_all()
        say("stopped every process it started (%s); temporary folder removed" % ", ".join(str(p.pid) for p in children))
        for name in ("up.log", "up2.log", "pageserver.log"):
            if (tmp / name).exists():
                shutil.copy(tmp / name, out / name)
        shutil.rmtree(tmp, ignore_errors=True)
        (out / "checks.txt").write_text("\n".join(transcript) + "\n")


if __name__ == "__main__":
    sys.exit(main())
