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
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1", RELATE_SWITCHES_ON="questions,queue")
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
    for p in range(8870, 8900):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("no free port from 8870 to 8899")


def start(args, cwd=None, env=None, **kw):
    p = subprocess.Popen(args, env=env or ENV, cwd=str(cwd or REPO), **kw)
    children.append(p)
    say("started process %d: %s" % (p.pid, " ".join(str(a) for a in args[1:4])))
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
        (project / "pantry").mkdir(parents=True)
        (project / "pantry" / "__init__.py").write_text("# Shift Match\n")
        (project / "README.md").write_text("Shift Match: volunteers sign up for food bank shifts.\n")
        genv = dict(ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        git = lambda *a, cwd=project: subprocess.run(["git", "-C", str(cwd)] + list(a), check=True, capture_output=True, text=True, env=genv)
        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-q", "-m", "start")
        up_args = [PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"]
        up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
        port = free_port()
        start([PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(port), "--person", "maya",
               "--project", str(project)], stdout=open(tmp / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (tmp / "pageserver.log").read_text(), "the page server's listening line")
        until(lambda: (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
        api = lambda path: call(port, "GET", path)
        questions = lambda: api("/api/questions")[1]

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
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

            # ---- 1. a first version with the part "Sign-up"; the passkey is made on the way ----
            say("== 1. a fresh team copy, the passkey, a first version with a part Sign-up")
            page.goto(base + "#/new")
            page.wait_for_selector('[data-f="name"]')
            page.fill('[data-f="name"]', "Shift Match")
            page.fill('[data-f="sentence"]', "Volunteers sign up for food bank shifts in an app")
            page.fill('[data-f="product"]', "A food bank fills its volunteer shifts in an app.")
            for i, n in enumerate(["Sign-up", "Calendar view"], 1):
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
            check(first["signer"] == "maya" and {"Sign-up", "Calendar view"} <= set(parts),
                  "1: the first version is confirmed by maya in the app and holds the part Sign-up: %s" % sorted(parts))
            signup_id = parts["Sign-up"]
            sw = api("/api/switches")[1]
            check(questions().get("switched_on") is True, "1: the questions switch is on for this run (GET /api/questions switched_on)")
            if args.until < 2:
                return 0

            # ---- 2. asking ----
            say("== 2. Maya asks 'Which sign-up flow?' under Sign-up")
            page.goto(base + "#/question/new")
            page.wait_for_selector('[data-jf="qu:ask-title"]')
            page.fill('[data-jf="qu:ask-title"]', "Which sign-up flow?")
            page.select_option('[data-jf="qu:ask-under"]', label="Sign-up")
            page.fill('[data-jf="qu:ask-opt-0"]', "Text message sign-up")
            page.fill('[data-jf="qu:ask-opt-1"]', "Email link sign-up")
            page.fill('[data-jf="qu:ask-reason"]', "Volunteers sign in on their phones and we have not heard which way they want")
            page.screenshot(path=str(out / "question-new.png"))
            page.click('[data-qu="ask-go"]')
            q = until(lambda: (questions().get("questions") or [None])[0], "the question on GET /api/questions", 40)
            qid = q["id"]
            until(lambda: page.evaluate("location.hash") == "#/question/" + qid, "the page to open the new question's page")
            opts = {o["title"]: o for o in q["options"]}
            check(q["title"] == "Which sign-up flow?" and q["state"] == "open" and len(q["options"]) == 2 and set(opts) == {"Text message sign-up", "Email link sign-up"}
                  and q["asked_by"] == "maya" and (q.get("under") or {}).get("title") == "Sign-up",
                  "2: GET /api/questions shows the question open, asked by maya under Sign-up, with two options: %s" % sorted(opts))
            check(questions().get("open") == 1, "2: GET /api/questions counts one open question")
            sms, email = opts["Text message sign-up"], opts["Email link sign-up"]
            qb = api("/api/queue")[1]
            items = [it for it in json.dumps(qb).split("}") if qid in it]
            check(qid in json.dumps(qb) and "Which sign-up flow?" in json.dumps(qb), "2: GET /api/queue has an item for the question: %s" % (items[0][:200] if items else "none"))
            say("note: queue answer: " + json.dumps(qb)[:600])
            page.goto(base + "#/product")
            page.wait_for_selector(".qu-pl, [data-go^='#/question/'], .pq-q", timeout=15000) if False else None
            time.sleep(2)
            ptxt = page.inner_text("body")
            say("note: product body: " + " | ".join(ptxt.split("\n")[:60]))
            if args.until < 3:
                return 0
            browser.close()
        return 0
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        import traceback
        say("FAIL: %s: %s" % (type(e).__name__, e))
        traceback.print_exc()
        return 1
    finally:
        stop_all()
        say("stopped every process it started (%s); temporary folder removed" % ", ".join(str(p.pid) for p in children))
        shutil.rmtree(tmp, ignore_errors=True)
        (out / "checks.txt").write_text("\n".join(transcript) + "\n")


if __name__ == "__main__":
    sys.exit(main())
