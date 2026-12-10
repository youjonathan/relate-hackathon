"""Browser check of the "AI decided" feed, its Overturn and the Talk chat's "See the choice log" link (switches `talk`
and `decided`): the real `up`, the real page server and Product in headless Chromium with a virtual authenticator,
and a helper session that writes its choices with `python -m gatekeeper.hooks decide`, as a helper does.

Run from the repo root:
    /opt/miniconda3/bin/python tools/decided-check/check.py OUT_DIR [--browser PATH] [--size WxH] [--scale N] [--until N]

It needs Playwright in /opt/miniconda3/bin/python, `.venv` (the repo's Python) and `src/`. Everything lives in a
temporary folder (a fresh HOME, a fresh team copy, an owner key with no passphrase); `RELATE_SWITCHES_ON=talk,decided`
and `RELATE_NO_BROWSER=1` reach every process it starts. It prints one `PASS:` or `FAIL:` line per check, saves the
pictures, `heard-overturn.txt` and `decided-check.log` into OUT_DIR, stops every process it started by its process id
(also on Ctrl-C) and deletes its temporary folder. Exit 0 only when every check passes and the page console is clean.
"""
import argparse, glob, http.client, json, os, re, shlex, shutil, signal, socket, subprocess, sys, tempfile, time, uuid
from pathlib import Path

REPO = Path(os.getcwd())
sys.path.insert(0, str(REPO / "tools" / "screen-stills"))
import stills as S   # noqa: E402  (the one place for the size: --size, --scale and the context's arguments)
PY = str(REPO / ".venv" / "bin" / "python")
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1", RELATE_SWITCHES_ON="talk,decided", TZ="UTC")
for _k in ("ANTHROPIC_API_KEY", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG", "RELATE_HOOKS_SESSION", "CODEX_COMPANION_SESSION_ID"):
    ENV.pop(_k, None)   # a real key, the owner's folders or this app's own session never reach a process of this check
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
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

LEFT = {"chose": "Images; only text and links are saved", "why": "Images made the keyboard row slow to open", "over": "Saving every kind of copy"}
CHOICE = {"chose": "Copies clear after 8 hours unless pinned", "why": "The Mac's own clipboard history kept copies for up to 8 hours", "over": "Keeping every copy forever"}
WORDS = "Add images back"
HELPER_FOLDER, HELPER_SESSION, HELPER_TASK = "emma-claude", "1", "Copy history"   # the helper session as the saved example shows its helpers


def say(line):
    transcript.append(str(line))
    print(line, flush=True)


def free_port():
    for p in range(9010, 9040):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("no free port from 9010 to 9039")


def start(args, cwd=None, **kw):
    p = subprocess.Popen(args, env=ENV, cwd=str(cwd or REPO), **kw)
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
    """One PASS or FAIL line per check. A failed check is counted, a picture is saved, and the run goes on."""
    what = str(what)
    if ok:
        NOK[0] += 1
        say("PASS: " + what[:300])
        return True
    say("FAIL: " + what[:700])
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


def hooks_cmd(*args, cwd=None, inp=None, timeout=120):
    return subprocess.run([PY, "-m", "gatekeeper.hooks", *args], capture_output=True, text=True, cwd=str(cwd or REPO), env=ENV, input=inp, timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--browser")
    S.add_size_args(ap)
    ap.add_argument("--until", type=int, default=99, help="stop after this step (a debugging aid)")
    args = ap.parse_args()
    S.apply_size(args)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    OUT[0] = out
    tmp = Path(tempfile.mkdtemp(prefix="decided-check-")).resolve()
    ENV["HOME"] = str(tmp / "home")
    ENV["CFFIXED_USER_HOME"] = str(tmp / "home")
    (tmp / "home").mkdir()
    errors = []
    try:
        subprocess.run([PY, "-c", SETUP, str(tmp)], env=ENV, cwd=str(REPO), check=True)
        laptop, shared, key = tmp / "laptop", tmp / "shared", tmp / "owner" / "owner.key"
        up_args = [PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"]
        up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
        port = free_port()
        start([PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(port), "--person", "jonathan"],
              stdout=open(tmp / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (tmp / "pageserver.log").read_text(), "the page server's listening line")
        until(lambda: (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
        api = lambda path: call(port, "GET", path)

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))
            ctx = browser.new_context(**S.context_args())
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
            try:
                # ---- 1. setup: the passkey, a first version with parts ----
                say("== 1. a fresh team copy, the passkey, a first version with parts")
                page.goto(base + "#/new")
                page.wait_for_selector('[data-f="name"]')
                page.fill('[data-f="name"]', "Clipboard")
                page.fill('[data-f="sentence"]', "An app saves everything you copy, so you can paste it again later")
                page.fill('[data-f="product"]', "Everything you copy on your iPhone is saved in one app. The app watches the clipboard and tells you each time it saves a copy; you sign in so your copies follow you to your laptop.")
                for i, n in enumerate(["History", "Laptop link"], 1):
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
                parts = sorted(it["name"] for it in graph["items"] if it["kind"] == "Choice")
                sw = api("/api/switches")[1]
                check(first["signer"] == "jonathan" and "History" in parts and sw.get("talk") is True and sw.get("decided") is True,
                      "1: a fresh team copy with a first version confirmed by jonathan, parts %s; /api/switches says talk %s and decided %s" % (parts, sw.get("talk"), sw.get("decided")))
                if args.until < 2:
                    return finish(errors, out)

                # ---- 2. the choices, written the way a helper writes them ----
                say("== 2. a helper session writes two choices with `hooks decide`")
                folder = tmp / HELPER_FOLDER   # the hooks name a session "<folder> <first 8 characters of its id>": "emma-claude 1", like the saved example's helpers
                folder.mkdir()
                session = HELPER_SESSION
                start_in = {"session_id": session, "cwd": str(folder), "hook_event_name": "SessionStart", "source": "startup"}
                d = hooks_cmd("run", "--copy", str(laptop), "--mode", "tell", "--person", "jonathan", cwd=folder, inp=json.dumps(start_in))
                check(d.returncode == 0, "2: the hooks recorded the helper's session (SessionStart, exit %d) %s" % (d.returncode, d.stderr.strip()[:200]))
                part = next(it["id"] for it in graph["items"] if it["kind"] == "Choice" and it["name"] == "History")
                d = hooks_cmd("claim", "--copy", str(laptop), "--session", session, "--folder", str(folder), "--choice", part, HELPER_TASK, cwd=folder)
                check(d.returncode == 0 and "Recorded the task" in d.stdout, "2: `hooks claim` takes the task %r under History %s" % (HELPER_TASK, (d.stdout + d.stderr).strip()[:160]))
                for spec, extra in ((CHOICE, []), (LEFT, ["--left-out"])):
                    cmd = ["decide", "--copy", str(laptop), "--session", session, "--folder", str(folder), "--chose", spec["chose"], "--why", spec["why"], "--over", spec["over"]] + extra
                    d = hooks_cmd(*cmd, cwd=folder)
                    say("note: decide%s: %s" % (" --left-out" if extra else "", (d.stdout + d.stderr).strip()[:200]))
                    check(d.returncode == 0 and "Recorded" in d.stdout, "2: `hooks decide%s` is accepted" % (" --left-out" if extra else ""))
                dj = until(lambda: (lambda j: j if j.get("count") == 2 else None)(api("/api/decided")[1]), "two lines on /api/decided")
                lines = dj["decided"]
                check(len(lines) == 2 and lines[0]["type"] == "left out" and lines[1]["type"] == "choice" and lines[0]["chose"] == LEFT["chose"] and lines[1]["chose"] == CHOICE["chose"],
                      "2: GET /api/decided lists the left out line first, then the choice: %s" % [(x["type"], x["chose"]) for x in lines])
                left_id, choice_id = lines[0]["id"], lines[1]["id"]
                if args.until < 3:
                    return finish(errors, out)

                # ---- 3. the feed on Product ----
                say("== 3. Product draws the AI decided feed")
                page.goto(base + "#/product")
                page.wait_for_selector(".pr-dec", timeout=30000)
                until(lambda: page.locator(".pr-dl").count() == 2, "two lines in the feed", 30)
                time.sleep(1)
                ftxt = " ".join(page.inner_text(".pr-dec").split())
                words_ok = all(s in ftxt for s in (LEFT["chose"], LEFT["why"], LEFT["over"], CHOICE["chose"], CHOICE["why"], CHOICE["over"]))
                check("AI decided" in ftxt and words_ok, "3: the AI decided feed draws each line's words: %s" % ftxt[:300])
                tag = page.locator(".pr-dleft .tag")
                check(page.locator(".pr-dleft").count() == 1 and tag.count() == 1 and tag.inner_text().strip() == "Left out" and LEFT["chose"] in page.inner_text(".pr-dleft"),
                      "3: the 'Left out' tag is on the left out line only")
                ov = page.locator('.pr-dec [data-ov="open"]')
                check(ov.count() == 2 and ov.first.inner_text().strip() == "Overturn" and page.locator(".pr-dl").evaluate_all("els => els.every(e => e.querySelector('[data-ov=open]'))"),
                      "3: each of the two lines has an Overturn control (%d)" % ov.count())
                # the dock's count is read on the page server's own connection, which follows `up` a moment late: the picture waits for it to match the feed
                until(lambda: page.locator(".td .tc-decided").count() == 1 and "decided 2 things" in page.locator(".td .tc-decided").inner_text(), "the dock's decided line to count both choices before the picture", 60)
                page.locator(".pr-dec").scroll_into_view_if_needed()
                page.screenshot(path=str(out / "decided-feed.png"))
                if args.until < 4:
                    return finish(errors, out)

                # ---- 4. the Talk dock and its link ----
                say("== 4. the Talk dock counts the choices and links to the feed")
                page.goto(base + "#/graph")
                until(lambda: page.evaluate("location.hash") == "#/graph" and page.locator(".pr-dec").count() == 0, "the page to leave Product for the Graph", 30)
                # the dock's count is read on the page server's own connection, which follows `up` a moment late: wait for both lines
                until(lambda: page.locator(".td .tc-decided").count() == 1 and "decided 2 things" in page.locator(".td .tc-decided").inner_text(), "the dock's decided line on the Graph to count both choices", 60)
                dec = page.locator(".td .tc-decided")
                dtxt = " ".join(dec.inner_text().split())
                link = dec.locator("a.tc-lk")
                check("AI helpers decided 2 things without a person." in dtxt and dj["count"] == 2, "4: the Talk dock says: %s (record count %d)" % (dtxt, dj["count"]))
                check(link.count() == 1 and link.inner_text().strip() == "See the choice log" and link.get_attribute("href") == "#/product",
                      "4: the dock has a 'See the choice log' link whose target is %s" % (link.get_attribute("href") if link.count() else "missing"))
                page.evaluate("window.scrollTo(0, 0); document.querySelectorAll('.scr').forEach(e => e.scrollTop = 0)")
                link.click()
                until(lambda: page.evaluate("location.hash") == "#/product" and page.locator(".pr-dec").count() == 1, "Product to draw the feed after the link", 30)   # the feed is drawn after the page asks /api/decided
                time.sleep(1.2)
                box = page.locator(".pr-dec").bounding_box() if page.locator(".pr-dec").count() else None
                inview = bool(box) and box["y"] < S.HEIGHT and box["y"] + box["height"] > 0
                check(page.evaluate("location.hash") == "#/product" and page.locator(".pr-dec").is_visible() and inview,
                      "4: clicking the link on the Graph moves to Product with the feed in view (hash %s, feed box %s)" % (page.evaluate("location.hash"), box))
                page.screenshot(path=str(out / "decided-talk-link.png"))
                if args.until < 5:
                    return finish(errors, out)

                # ---- 5. Overturn the left out line, through the page's own sign step ----
                say("== 5. Jonathan overturns the left out line")
                line = page.locator(".pr-dleft")
                line.locator('[data-ov="open"]').click()
                page.wait_for_selector(".pr-dleft .ovt-in")
                page.fill(".pr-dleft .ovt-in", WORDS)
                until(lambda: "off" not in (page.locator('.pr-dleft [data-ov="confirm"]').get_attribute("class") or ""), "Confirm to be ready")
                page.click('.pr-dleft [data-ov="confirm"]')
                try:
                    until(lambda: page.locator(".pr-dleft .ovt-done").count() == 1, "the overturned line to draw; its foot says: " + " ".join(page.locator(".pr-dleft").inner_text().split())[-200:], 40)
                except AssertionError as e:
                    check(False, "5: the Overturn was confirmed through the page: %s" % e)
                oj = until(lambda: (lambda j: j if next((x for x in j["decided"] if x["id"] == left_id), {}).get("overturned") else None)(api("/api/decided")[1]),
                           "the overturn on /api/decided", 20) if not FAILS else api("/api/decided")[1]
                byid = {x["id"]: x for x in oj["decided"]}
                o = byid[left_id].get("overturned")
                check(bool(o) and o.get("words") == WORDS and o.get("by") == "jonathan",
                      "5: GET /api/decided shows the left out line overturned with the words %r by jonathan: %s" % (WORDS, o))
                check(byid[choice_id].get("overturned") is None, "5: the other line is not overturned")
                time.sleep(1)
                dl = " ".join(page.locator(".pr-dleft").inner_text().split())
                check(page.locator(".pr-dleft .ovt-done").count() == 1 and WORDS in dl and "Overturned" in dl and page.locator(".pr-dl:not(.pr-dleft) .ovt-done").count() == 0
                      and page.locator('.pr-dl:not(.pr-dleft) [data-ov="open"]').count() == 1,
                      "5: the feed draws the left out line as overturned and the other with its Overturn control: %s" % dl)
                page.locator(".pr-dec").scroll_into_view_if_needed()
                page.screenshot(path=str(out / "decided-overturned.png"))
                if args.until < 6:
                    return finish(errors, out)

                # ---- 6. the helper hears it ----
                say("== 6. the helper's next step is told the overturn")
                nxt = {"session_id": session, "cwd": str(folder), "hook_event_name": "UserPromptSubmit", "prompt": "carry on"}
                d = hooks_cmd("run", "--copy", str(laptop), "--mode", "tell", "--person", "jonathan", cwd=folder, inp=json.dumps(nxt))
                try:
                    heard = (json.loads(d.stdout or "{}").get("hookSpecificOutput") or {}).get("additionalContext") or ""
                except ValueError:
                    heard = ""
                (out / "heard-overturn.txt").write_text(heard)
                check(d.returncode == 0 and WORDS in heard and "Jonathan overturned a choice you logged" in heard,
                      "6: the helper's next step is told the overturn, with Jonathan's words (heard-overturn.txt): %s" % " ".join(heard.split())[:260])
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
        return finish(errors, out)
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        import traceback
        say("FAIL: %s: %s" % (type(e).__name__, e))
        traceback.print_exc()
        FAILS.append(str(e))
        return finish(errors, out)
    finally:
        stop_all()
        say("stopped every process it started (%s); temporary folder removed" % ", ".join(str(p.pid) for p in children))
        for name in ("up.log", "up2.log", "pageserver.log"):
            if (tmp / name).exists():
                shutil.copy(tmp / name, out / name)
        shutil.rmtree(tmp, ignore_errors=True)
        (out / "decided-check.log").write_text("\n".join(transcript) + "\n")


def finish(errors, out):
    ok = not errors
    check(ok, "the page console has no errors" + ("" if ok else ": " + "; ".join(errors)))
    say("decided_check: %d PASS, %d FAIL; pictures in %s" % (NOK[0], len(FAILS), out))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
