"""Browser check of "Can we demo right now?": the real `up`, the real page server, the real Demo screen and
New change in headless Chromium with a virtual authenticator.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/demo-check/demo_check.py [--out DIR] [--browser PATH]

It needs Playwright in /opt/miniconda3/bin/python, `git`, and `.venv` (the repo's Python). In a temporary
folder it makes a fresh team copy and an owner key (--no-passphrase), a small git project, starts `up` and
the page server (`--person jonathan --project <the project>`), makes the passkey through the page and signs
two versions, three demo steps and two runs in the app, changes work under the steps as a helper's hooks do,
drafts a cut in New change, saves five pictures into --out, prints one line per check, and stops every process
it started by its process id (also on Ctrl-C), deleting its temporary folder. Exit 0 only when every check passes
and the console has no errors. It never opens a visible browser (RELATE_NO_BROWSER=1 for every process).
"""
import argparse, signal, glob, http.client, json, os, re, shlex, shutil, socket, subprocess, sys, tempfile, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(os.getcwd())
PY = str(REPO / ".venv" / "bin" / "python")
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1")
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
SESSION = "11111111-aaaa-bbbb-cccc-222222222222"
children = []

SETUP = r'''
import sys
from pathlib import Path
sys.path.insert(0, "tests")
from gatekeeper import demotests, hooks, keys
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
lines = "".join('  "%s",\n' % a for a in dict.fromkeys(list(T.HELPER_ALLOW) + list(hooks.SLIP_LINES) + list(demotests.SLIP_LINES)))
data = ('helper = "%s"\nversion = 1\nkey = "%s"\ncopy = "laptop"\nallow = [\n%s]\n' % (T.L, T.b64(hk[1]), lines)).encode()
install_slip(copy, data, keys.sign(owner, data))
store_helper_key(copy, T.L, hk[0])
'''


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(args, **kw):
    p = subprocess.Popen(args, env=ENV, cwd=str(REPO), **kw)
    children.append(p)
    print("started process %d: %s" % (p.pid, " ".join(str(a) for a in args[1:4])), flush=True)
    return p


def stop_all():
    for p in reversed(children):
        if p.poll() is None:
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


class CheckFailed(AssertionError):
    pass


NOK = [0]


def check(ok, what):
    """One line per check; a failed check stops the run."""
    what = str(what)
    if not ok:
        print("FAIL: " + what[:400], flush=True)
        raise CheckFailed(what)
    NOK[0] += 1
    print("ok: " + what[:200], flush=True)


def pick_browser(given):
    if given:
        return given
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    assert builds, "no headless shell in " + CACHE
    return builds[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="scratch/demo-check")
    ap.add_argument("--browser")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="demo-check-"))
    errors = []
    try:
        subprocess.run([PY, "-c", SETUP, str(tmp)], env=ENV, cwd=str(REPO), check=True)
        laptop, shared, key = tmp / "laptop", tmp / "shared", tmp / "owner" / "owner.key"
        project = tmp / "project"
        (project / "src").mkdir(parents=True)
        (project / "src" / "account.py").write_text("# account sign-in\n")
        (project / "README.md").write_text("A small project.\n")
        git = lambda *a: subprocess.run(["git", "-C", str(project)] + list(a), check=True, capture_output=True,
                                        env=dict(ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
        git("init", "-q")
        git("add", "-A")
        git("commit", "-q", "-m", "start")
        up_args = [PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"]
        up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
        port = free_port()
        start([PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(port), "--person", "jonathan",
               "--project", str(project)], stdout=open(tmp / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (tmp / "pageserver.log").read_text(), "the page server's listening line")
        until(lambda: (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")

        def hook(event, extra=None):
            data = {"session_id": SESSION, "cwd": str(project), "hook_event_name": event, **(extra or {})}
            done = subprocess.run([PY, "-m", "gatekeeper.hooks", "run", "--copy", str(laptop), "--mode", "record", "--person", "jonathan"],
                                  input=json.dumps(data), capture_output=True, text=True, cwd=str(project), env=ENV, timeout=120)
            assert done.returncode == 0, done.stderr
            return done

        def claim(part, title):
            done = subprocess.run([PY, "-m", "gatekeeper.hooks", "claim", "--copy", str(laptop), "--choice", part,
                                   "--session", SESSION, title], capture_output=True, text=True, cwd=str(project), env=ENV, timeout=120)
            check(done.returncode == 0 and "3 of 3 steps accepted" in done.stdout, "claim %r: %s" % (title, (done.stdout + done.stderr).strip()[:100]))

        def demo_answer():
            status, body = call(port, "GET", "/api/demo")
            return body.get("demo") if status == 200 else None

        def step(n):
            return [x for x in demo_answer()["steps"] if x["number"] == n][0]   # broken steps come first in the list, so by number

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="UTC")
            page = ctx.new_page()
            page.on("console", lambda m: errors.append("console: " + m.text + " " + str(m.location)) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            cdp = ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                "protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                "isUserVerified": True, "automaticPresenceSimulation": True}})
            base = "http://localhost:%d/" % port

            # ---- 2. New change: the first version, with a need; the passkey is made on the way ----
            page.goto(base + "#/new")
            page.wait_for_selector('[data-f="name"]')
            page.fill('[data-f="name"]', "Clipboard")
            page.fill('[data-f="sentence"]', "An app saves everything you copy, so you can paste it again later")
            page.fill('[data-f="product"]', "Everything you copy on your iPhone is saved in one app. The app watches the clipboard and tells you each time it saves a copy; you sign in so your copies follow you to your laptop.")
            for i, n in enumerate(["Background saver", "Account sign-in", "Laptop link"], 1):
                page.click('[data-nw="add"]')
                page.fill('[data-f="at:%d"]' % i, n)
            page.click('[data-nw="need-open"][data-id="n:3"]')
            page.click('[data-nw="need"][data-id="n:3"][data-to="n:2"]')
            check(page.locator('[data-nw="need"][data-id="n:3"][data-to="n:2"].on').count() == 1, "the needs control: Laptop link is set to need Account sign-in")
            page.click('[data-nw="need-open"][data-id="n:3"]')   # closed, the part's row says what it needs
            check("Needs Account sign-in" in page.inner_text(".nw-need"), "the closed row says: Needs Account sign-in")
            page.click('[data-nw="review"]')
            page.wait_for_selector('[data-nw="sign"]')
            check("Laptop link needs Account sign-in" in page.inner_text(".nw-notes"), "the review step shows the need: Laptop link needs Account sign-in")
            page.click('[data-nw="pk-open"]')
            page.wait_for_selector('[data-nw="pk-make"]')
            page.click('[data-nw="pk-make"]')
            page.wait_for_selector(".nw-code")
            commands = page.locator(".nw-code").all_inner_texts()
            check(len(commands) == 3, "the passkey panel shows the owner's three commands")
            for c in commands:
                argv = shlex.split(re.sub(r"\s+\(on every copy\)\s*$", "", c))
                check(argv[:3] == ["python", "-m", "gatekeeper"], "command %s is a gatekeeper command" % argv[3])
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
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after signing; the foot says: " + page.inner_text(".np-f"))
            first = until(lambda: call(port, "GET", "/api/changes")[1]["changes"], "the first change on /api/changes")[0]
            check(first["signer"] == "jonathan", "the first version is signed by jonathan in the app")
            graph = until(lambda: call(port, "GET", "/api/graph?version=" + first["id"])[1].get("parts") and call(port, "GET", "/api/graph?version=" + first["id"])[1],
                          "the graph of the first version")
            titles = {it["name"]: it["id"] for it in graph["items"] if it["kind"] == "Choice"}
            check({"Background saver", "Account sign-in", "Laptop link"} <= set(titles), "the first version holds its three parts: %s" % sorted(titles))
            saver_id, signin_id = titles["Background saver"], titles["Account sign-in"]

            # ---- the second version nests a part (the New change screen has no way to nest one: a route draft, signed by the page's own App.signDraft) ----
            st, made = call(port, "POST", "/api/drafts", {"replaces": first["id"], "sentence": "Copy alerts go under the background saver",
                                                          "reason": "People want a notice each time a copy is saved",
                                                          "add_under": [[saver_id, "Copy alerts"]]})
            check(st == 201, "the second version drafted with Copy alerts nested under Background saver: %s" % (made.get("reason") or st))
            page.goto(base + "#/demo")
            page.wait_for_selector('[data-dm="start-write"]')
            res = page.evaluate("(a) => App.signDraft(a[0], a[1])", [made["id"], made["statement"]])
            check(res.get("ok") is True, "the second version signed through the page's own signing: %s" % json.dumps(res)[:150])
            changes = until(lambda: (lambda c: c if len(c) == 2 else None)(call(port, "GET", "/api/changes")[1]["changes"]), "the second change")
            g2 = call(port, "GET", "/api/graph?version=" + changes[0]["id"])[1]
            alerts = [it for it in g2["items"] if it["kind"] == "Choice" and it["name"] == "Copy alerts"]
            check(len(alerts) == 1 and any(l["link"] == "PART_OF" and l["from"] == alerts[0]["id"] and l["to"] == saver_id for l in g2["links"]),
                  "four parts live, Copy alerts nested under Background saver (PART_OF)")

            # ---- 3. the Demo screen ----
            page.reload()
            page.wait_for_selector('[data-dm="start-write"]')
            check("No demo steps yet" in page.inner_text(".dm-empty"), "the Demo screen's empty state says No demo steps yet")
            check(demo_answer() is None or demo_answer().get("steps") in (None, []), "GET /api/demo has no steps yet")
            page.screenshot(path=str(out / "demo-empty.png"))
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
            deadline = (datetime.now(timezone.utc) + timedelta(hours=40)).replace(second=0, microsecond=0)
            page.fill("#dm-deadline", deadline.strftime("%Y-%m-%dT%H:%M"))
            check(page.locator(".dm-ed").count() == 3, "the editor holds three steps with their parts picked")
            page.screenshot(path=str(out / "demo-editor.png"))
            page.click('[data-dm="ed-review"]')
            page.wait_for_selector('[data-dm="ed-sign"]')
            review = page.inner_text(".dm-col")
            check(all(w in review for w in words) and review.count("New step, starts as Never run") == 3 and "Deadline:" in review,
                  "the review shows the exact statement: three new steps and the deadline")
            statement = page.inner_text(".dm-code")
            check(json.loads(statement)["what"] == "demo steps", "the exact text to sign is the demo steps statement")
            page.click('[data-dm="ed-sign"]')
            page.wait_for_selector(".dm-step[data-step]")
            d = until(lambda: (lambda x: x if x and len(x.get("steps", [])) == 3 else None)(demo_answer()), "GET /api/demo with three steps")
            check([s["text"] for s in d["steps"]] == words, "GET /api/demo shows the three steps in order")
            check(all(s["state"] == "never run" for s in d["steps"]), "all three steps read never run")
            dl = d["deadline"]
            check(dl["at"] == deadline.strftime("%Y-%m-%dT%H:%M:00Z") and 38 <= dl["hours_left"] <= 41, "the deadline line: %s (hours left %s)" % (dl.get("line"), dl.get("hours_left")))
            until(lambda: "hours left" in page.inner_text(".dm-dl"), "the page to say the hours left")
            check(page.inner_text(".dm-dl").strip() == dl["line"], "the page says the server's deadline line: %s" % page.inner_text(".dm-dl"))
            s1, s2, s3 = d["steps"]
            part = lambda s: s["parts"][0]["id"]

            def open_step(sid):   # a step's details and its "I ran it" button are behind its row: open the fold once
                row = page.locator('.dm-step[data-step="%s"] .dm-row' % sid)
                if row.get_attribute("aria-expanded") != "true":
                    row.click()
                page.wait_for_selector('.dm-step[data-step="%s"] .dm-more' % sid)

            # ---- helper's hooks: a task under Account sign-in with an existing file, before the runs ----
            hook("SessionStart", {"source": "startup"})
            claim(part(s2), "make the sign-in work")
            hook("PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": str(project / "src" / "account.py")}})

            # ---- 4. "I ran it and it worked" on step 1 ----
            open_step(s1["id"])
            page.click('[data-dm="ran"][data-id="%s"]' % s1["id"])
            page.wait_for_selector('[data-dm="run-sign"]')
            run_text = page.inner_text(".dm-run")
            run_json = json.loads(page.inner_text(".dm-run .dm-code"))
            check(run_json["what"] == "demo run" and run_json["step"] == s1["id"] and "Jonathan says" in run_text and words[0] in run_text,
                  "the exact statement is shown: Jonathan says step 1 was run and it worked")
            page.click('[data-dm="run-sign"]')
            until(lambda: step(1)["state"] == "worked", "step 1 to read worked")
            until(lambda: page.inner_text('.dm-step[data-step="%s"] .dm-st' % s1["id"]).strip() == "Worked", "the page to show step 1's pill as Worked")
            open_step(s1["id"])
            det = page.inner_text('.dm-step[data-step="%s"] .dm-det' % s1["id"])
            check(re.search(r"Confirmed as worked by Jonathan at \d+ \w+, \d\d:\d\d", det) is not None, "step 1 reads Worked, signed by Jonathan with a time: %s" % det)
            check(step(1)["run"]["who"] == "jonathan", "/api/demo names jonathan on step 1's run")
            page.screenshot(path=str(out / "demo-worked.png"))

            # ---- 5. work changes under step 1: a task under its part and a new file ----
            claim(part(s1), "build the saver")
            hook("PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": str(project / "src" / "watcher.py")}})
            (project / "src" / "watcher.py").write_text("# watcher\n")
            until(lambda: step(1)["state"] == "run it again", "step 1 to read run it again")
            kinds = {c["kind"]: c for c in step(1)["changes"]}
            if kinds.get("new file", {}).get("file") != "src/watcher.py":   # a known race: the log shows the file before the graph read does (a finding, README)
                print("note: step 1 named the new file by its id first (%s); waiting for its path" % kinds.get("new file", {}).get("file"), flush=True)
                until(lambda: [c for c in step(1)["changes"] if c["kind"] == "new file" and c["file"] == "src/watcher.py"], "the new file's path to be read", 15)
                kinds = {c["kind"]: c for c in step(1)["changes"]}
            check({"new work", "new file"} <= set(kinds), "step 1's changes name new work and a new file: %s" % sorted(kinds))
            check(kinds["new file"]["file"] == "src/watcher.py" and kinds["new work"]["source"] == "the change log" and kinds["new file"]["source"] == "the change log",
                  "new file src/watcher.py and the new work each carry their source: the change log (got %s)" % json.dumps(kinds)[:300])
            open_step(s1["id"])
            until(lambda: page.inner_text('.dm-step[data-step="%s"] .dm-st' % s1["id"]).strip() == "Run it again" and "watcher.py" in page.inner_text('.dm-step[data-step="%s"]' % s1["id"]), "the page to show step 1 as Run it again")
            t1 = page.inner_text('.dm-step[data-step="%s"]' % s1["id"])
            check("New work \u201cbuild the saver\u201d on \u201c" in t1 and "src/watcher.py" in t1 and t1.count("from the change log") >= 2,
                  "the page lists the new work and src/watcher.py, each marked from the change log")
            # step 2: run it (account.py was recorded before), then move account.py's file time
            open_step(s2["id"])
            page.click('[data-dm="ran"][data-id="%s"]' % s2["id"])
            page.wait_for_selector('[data-dm="run-sign"]')
            page.click('[data-dm="run-sign"]')
            until(lambda: step(2)["state"] == "worked", "step 2 to read worked")
            check(step(2)["state"] == "worked", "step 2 reads worked after its run (account.py is older than the run)")
            later = time.time() + 600
            os.utime(project / "src" / "account.py", (later, later))
            until(lambda: step(2)["state"] == "run it again", "step 2 to read run it again from the file time")
            ch2 = step(2)["changes"]
            check(len(ch2) == 1 and ch2[0]["kind"] == "file changed on this laptop" and ch2[0]["file"] == "src/account.py"
                  and ch2[0]["source"] == "on this laptop, by the file's modification time",
                  "step 2 reads run it again from src/account.py's modification time only: %s" % json.dumps(ch2)[:120])
            open_step(s2["id"])
            until(lambda: "modification time" in page.inner_text('.dm-step[data-step="%s"]' % s2["id"]), "the page to show step 2's file-time source")
            t2 = page.inner_text('.dm-step[data-step="%s"]' % s2["id"])
            check("src/account.py was changed on this laptop in " in t2 and ", after the run at " in t2,
                  "the page says where the file was changed, at what time, and the run's own time")
            page.screenshot(path=str(out / "demo-run-again.png"))

            # ---- 6. a cut that breaks step 3 (it shows Laptop link, which needs Account sign-in) ----
            page.evaluate("location.hash = '#/product'")
            page.evaluate("location.hash = '#/new'")
            page.wait_for_selector('[data-nw="drop"]')
            page.fill('[data-f="sentence"]', "Drop the account sign-in")
            page.fill('[data-f="reason"]', "Copies go only between your own phone and laptop now, so there is no account.")
            page.locator(".srow", has_text="Account sign-in").locator('[data-nw="drop"]').click()
            page.click('[data-nw="review"]')
            page.wait_for_selector("text=This cut breaks")
            brk = page.inner_text(".nw-r")
            bk = page.locator(".nw-bk", has_text=words[2])
            check(bk.count() == 1, "This cut breaks names step 3: %s" % words[2])
            why = bk.inner_text()
            check("Laptop link" in why and "needs" in why and "Account sign-in" in why and "dropped" in why,
                  "and says why: Laptop link needs Account sign-in, which is dropped (%s)" % " ".join(why.split())[:140])
            s2broken = page.locator(".nw-bk", has_text=words[1]).count() == 1
            check(s2broken, "it also names step 2, whose own part is dropped")
            page.screenshot(path=str(out / "newchange-breaks.png"))
            page.click('[data-nw="back"]')
            page.wait_for_selector('[data-nw="discard"]')
            page.click('[data-nw="discard"]')
            until(lambda: page.evaluate("location.hash") != "#/new", "the page to leave New change after Discard")
            check(len(call(port, "GET", "/api/changes")[1]["changes"]) == 2, "the cut was not signed: still two versions")

            # ---- 7. the demo tests (switch demo_tests, on in switches.json): one passing and one failing step test, run by the command ----
            (project / "demo-tests").mkdir()
            (project / "demo-tests" / "tests.toml").write_text(
                '[steps."%s"]\nrun = "echo checked the background saver; true"\nlimit = 30\n\n'
                '[steps."%s"]\nrun = \'echo opened the laptop link; echo "laptop link shows no copies <b>bold</b>"; exit 1\'\nlimit = 30\n' % (s1["id"], s3["id"]))
            done = subprocess.run([PY, "-m", "gatekeeper", "demo", "test", str(laptop), "--project", str(project)],
                                  capture_output=True, text=True, cwd=str(REPO), env=ENV, timeout=180)
            print(done.stdout.strip(), flush=True)
            check(done.returncode == 1 and "step 1: passed" in done.stdout and "step 2: no test" in done.stdout and "step 3: failed (exit 1)" in done.stdout
                  and "2 tests: 1 passed, 1 failed, 0 timed out; 1 steps have no test." in done.stdout,
                  "`demo test` ran the two tests and recorded them: %s" % (done.stdout.strip().splitlines() or [""])[-1])
            until(lambda: step(3)["state"] == "broken (test failed)", "step 3 to read broken (test failed) on /api/demo; it reads %s" % json.dumps({k: step(3).get(k) for k in ("state", "test")})[:300])
            check(step(1)["test"]["result"] == "passed" and step(3)["test"]["result"] == "failed" and step(2)["test"] is None
                  and "laptop link shows no copies" in step(3)["test"]["output"], "/api/demo carries each step's newest test: passed, none, failed with its output")
            page.goto(base + "#/demo")
            page.wait_for_selector(".dm-step[data-step]")
            until(lambda: "Broken (test failed)" in page.inner_text('.dm-step[data-step="%s"] .dm-st' % s3["id"]), "the page to show step 3's pill as Broken (test failed)")
            check(page.inner_text('.dm-step[data-step="%s"] .dm-st' % s3["id"]).strip() == "Broken (test failed)", "the Demo screen's pill for the failing step reads: Broken (test failed)")
            check(page.locator('.dm-step[data-step="%s"] .dm-st.dm-tf' % s3["id"]).count() == 1 and page.locator('.dm-step[data-step="%s"] .dm-st.dm-tf' % s1["id"]).count() == 0,
                  "only the failing step's pill has the failed-test look")
            answer = page.inner_text(".dm-answer").strip()
            check(answer.startswith("Not yet:") and "1 step broken by a failed test" in answer and "2 to run again" in answer, "the header counts the failed step with the broken ones: %s" % answer)
            open_step(s3["id"])
            open_step(s1["id"])
            sel3, sel1 = '.dm-step[data-step="%s"]' % s3["id"], '.dm-step[data-step="%s"]' % s1["id"]
            check(page.inner_text(sel3 + " .dm-tl").strip() == step(3)["test"]["line"] and re.match(r"Test failed at \d\d:\d\d on commit \w{7}( with uncommitted changes)? on .+ \(exit 1\)\.$", step(3)["test"]["line"]),
                  "the failing step shows its test line: %s" % page.inner_text(sel3 + " .dm-tl").strip())
            check(page.inner_text(sel1 + " .dm-tl").strip() == step(1)["test"]["line"] and step(1)["test"]["line"].startswith("Test passed at "),
                  "the passing step shows its test line: %s" % page.inner_text(sel1 + " .dm-tl").strip())
            check("did not pass" in page.inner_text(sel3), "the failing step says its newest test did not pass")
            for sel in (sel1, sel3):
                if page.locator(sel + " .dm-ta").count():
                    print("note: %s shows %d To test again line(s): %s" % (sel, page.locator(sel + " .dm-ta").count(), " | ".join(page.locator(sel + " .dm-ta").all_inner_texts())[:300]), flush=True)
            tog = page.locator(sel3 + ' [data-dm="out-toggle"]')
            check(tog.inner_text().strip() == "Show the test\u2019s output" and page.locator(sel3 + " .dm-out").count() == 0, "the output is closed at first: Show the test's output")
            tog.click()
            page.wait_for_selector(sel3 + " .dm-out")
            shown = page.inner_text(sel3 + " .dm-out")
            check("opened the laptop link" in shown and "<b>bold</b>" in shown and page.locator(sel3 + " .dm-out b").count() == 0,
                  "one click opens the output, set as text (the made-up <b> tag is not drawn): %s" % shown.strip().replace("\n", " / "))
            check(page.locator(sel3 + ' [data-dm="out-toggle"]').inner_text().strip() == "Hide the test\u2019s output", "the link now says Hide the test's output")
            page.screenshot(path=str(out / "demo-tests.png"))   # the failing step's output open
            page.locator(sel3 + ' [data-dm="out-toggle"]').click()
            until(lambda: page.locator(sel3 + " .dm-out").count() == 0, "the output to close on a second click")
            check(page.locator(sel3 + ' [data-dm="out-toggle"]').inner_text().strip() == "Show the test\u2019s output", "a second click closes the output")
            print("note: no event with a required item marked to a step in this run, so no home-screen still here (tools/event-check/ covers the home screen's Shown by)", flush=True)
            browser.close()

        check(errors == [], "the page console has no errors" + ("" if not errors else ": " + "; ".join(errors)))
        print("demo_check: every check passed (%d ok); pictures in %s" % (NOK[0], out), flush=True)
        return 0
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        if not isinstance(e, CheckFailed):
            print("FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        if errors:
            print("console so far: " + "; ".join(errors)[:400], flush=True)
        return 1
    finally:
        stop_all()
        print("stopped every process it started (%s); temporary folder removed" % ", ".join(str(p.pid) for p in children), flush=True)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
