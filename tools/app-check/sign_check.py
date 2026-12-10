"""Browser check of the New change screen: make a passkey through the page, write and sign a first
version and then a second one (drops a part, adds one, gives a reason), and check /api/changes.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/app-check/sign_check.py [--out DIR] [--browser PATH]

It needs Playwright in /opt/miniconda3/bin/python and `.venv` (the repo's Python). It makes a fresh team
copy and an owner key (--no-passphrase) in a temporary folder, starts `up` and the page server
(`--person jonathan`), uses Chromium's virtual authenticator for the passkey, runs the three commands the
page shows, saves new-step1.png and new-step2.png (the second change's two steps) into --out, prints one line
per check, and stops every process it started by its process id (also on Ctrl-C), deleting its temporary folder. Exit 0 only when every check passes and the console has no errors.
"""
import argparse, signal, glob, http.client, json, os, re, shlex, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(os.getcwd())
PY = str(REPO / ".venv" / "bin" / "python")
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1")
# the spec's words for Clipboard's first and second version
V1_PRODUCT = ("Everything you copy on your iPhone is saved in one app. The app watches the clipboard and tells you each time it saves a copy; "
              "you sign in so your copies follow you to your laptop.")
V2_PRODUCT = ("Everything you copied today is one tap away, in a row above the keyboard. Copies you pin stay at the top, and what you copy on your laptop "
              "shows up on your phone, with no account to sign in to.")
V2_REASON = "iOS doesn't let an app read the clipboard in the background, so the app missed most copies; people paste from the keyboard"
SAVER_NOTE = "The app watches the clipboard and saves each copy."
HISTORY_NOTE = "Where copies are kept, with when and where each was copied."
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
children = []

SETUP = r'''
import sys
from pathlib import Path
sys.path.insert(0, "tests")
from gatekeeper import keys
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
data = T.helper_slip(T.L, "laptop", hk[1])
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


def check(ok, what):
    """One line per check; a failed check stops the run."""
    what = str(what)
    if not ok:
        print("FAIL: " + what[:300], flush=True)
        raise CheckFailed(what)
    print("ok: " + what[:160], flush=True)


def pick_browser(given):
    if given:
        return given
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    assert builds, "no headless shell in " + CACHE
    return builds[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="scratch/app-check")
    ap.add_argument("--browser")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="sign-check-"))
    errors, result = [], {}
    try:
        subprocess.run([PY, "-c", SETUP, str(tmp)], env=ENV, cwd=str(REPO), check=True)
        laptop, shared, key = tmp / "laptop", tmp / "shared", tmp / "owner" / "owner.key"
        up_args = [PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"]
        up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
        port = free_port()
        page_proc = start([PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(port), "--person", "jonathan"],
                          stdout=open(tmp / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (tmp / "pageserver.log").read_text(), "the page server's listening line")
        until(lambda: (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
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
            page.goto(base + "#/new")

            # ---- the first version: sign is refused until the person has a passkey here ----
            page.wait_for_selector('[data-f="name"]')
            page.fill('[data-f="name"]', "Clipboard")
            page.fill('[data-f="sentence"]', "An app saves everything you copy, so you can paste it again later")
            page.fill('[data-f="product"]', V1_PRODUCT)
            for i, (n, d) in enumerate([("Background saver", SAVER_NOTE), ("Account sign-in", ""), ("History", HISTORY_NOTE)] +
                                     [("Filler %02d" % k, "Filler description %02d" % k) for k in range(1, 23)], 1):
                page.click('[data-nw="add"]')
                page.fill('[data-f="at:%d"]' % i, n)
                if d:
                    page.fill('[data-f="ad:%d"]' % i, d)
            page.click('[data-nw="review"]')
            page.wait_for_selector('[data-nw="sign"]')
            sum_html = page.inner_html(".sum")
            check(" ," not in page.inner_text(".sum") and "&nbsp;," not in sum_html, "no stray space before a comma")
            result["first_step2_new_row"] = page.inner_text(".sum")[:120]
            check(page.evaluate("() => { const n = document.querySelector('.sum .nw-cut'); return n.scrollWidth <= n.clientWidth }"), "a short name is not cut")
            page.click('[data-nw="pk-open"]')   # the link is always there; signing first would only make the server's 409 (a console line)
            page.wait_for_selector('[data-nw="pk-make"]')
            page.click('[data-nw="pk-make"]')
            page.wait_for_selector(".nw-code")
            page.locator(".nw-code").last.scroll_into_view_if_needed()
            box, foot = page.locator(".nw-pk").bounding_box(), page.locator(".np-f").bounding_box()
            result["panel_box"], result["foot_top"] = box, foot["y"]
            check(box["height"] > 100 and box["y"] + box["height"] <= foot["y"] + 1, "the passkey panel is whole and clear of the foot")
            page.screenshot(path=str(out / "first-step2-panel.png"))
            commands = page.locator(".nw-code").all_inner_texts()
            result["fingerprint_line"] = page.locator(".nw-pkbody .s12").first.inner_text()
            check(len(commands) == 3, "the passkey panel shows the owner's three commands")
            owner = [str(key)]
            for c in commands:
                c = re.sub(r"\s+\(on every copy\)\s*$", "", c)
                argv = shlex.split(c)
                check(argv[:3] == ["python", "-m", "gatekeeper"], "command %s is a gatekeeper command" % argv[3])
                argv[0] = PY
                if argv[3] == "slip-sign":
                    argv += ["--key", str(key)]
                subprocess.run(argv, env=ENV, cwd=str(REPO), check=True)
            # `up` reads the slips when it starts, so it is stopped (SIGTERM, by its process id) and started again
            up.terminate()
            up.wait(timeout=60)
            up = start(up_args, stdout=subprocess.DEVNULL, stderr=open(tmp / "up2.log", "w"))
            until(lambda: up.poll() is None and (tmp / "laptop" / "gatekeeper.sock").exists(), "up's socket")
            time.sleep(3)
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after signing; the foot says: " + page.inner_text(".np-f"))
            result["first_signed_hash"] = page.evaluate("location.hash")
            check(True, "the first version signed in the app; the page went to the Graph")
            first = until(lambda: [c for c in call(port, "GET", "/api/changes")[1]["changes"]], "the first change on /api/changes")[0]

            # ---- the second version: drops a part, adds one, gives a reason ----
            until(lambda: call(port, "GET", "/api/graph?version=" + first["id"])[1].get("parts"), "the graph of the first version")
            time.sleep(2)
            page.evaluate("location.hash = '#/product'")
            page.evaluate("location.hash = '#/new'")
            page.wait_for_selector('[data-f="sentence"]')
            page.wait_for_selector('[data-nw="drop"]')
            page.fill('[data-f="sentence"]', "You paste earlier copies from the keyboard, not from an app")
            page.fill('[data-f="reason"]', V2_REASON)
            page.locator(".srow", has_text="Account sign-in").locator('[data-nw="drop"]').click()
            page.fill('[data-f^="dw:"]', "Copies go only between your own phone and laptop now, so there is no account.")
            page.click('[data-nw="add"]')
            page.fill('[data-f="at:1"]', "Keyboard row")
            page.fill('[data-f="ad:1"]', "A row above the keyboard shows your latest copies; tap one to paste it.")
            page.fill('[data-f="product"]', V2_PRODUCT)
            page.screenshot(path=str(out / "new-step1.png"))
            page.click('[data-nw="review"]')
            page.wait_for_selector("text=You are about to confirm")
            page.screenshot(path=str(out / "new-step2.png"))
            result["second_step2_text"] = page.inner_text(".nw-r")
            check("Why" in result["second_step2_text"] and V2_REASON in result["second_step2_text"], "step 2 shows the signed reason")
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after signing; the foot says: " + page.inner_text(".np-f"))
            check(True, "the second version signed in the app; the page went to the Graph")

            # ---- the third version: every part of the second must still be in the Keep/Drop list ----
            until(lambda: len(call(port, "GET", "/api/changes")[1]["changes"]) == 2, "the second change")
            time.sleep(3)
            page.evaluate("location.hash = '#/product'")
            page.evaluate("location.hash = '#/new'")
            page.wait_for_selector('[data-nw="drop"]')
            rows = page.locator('[data-nw="drop"]').count()
            result["third_top_level_rows"] = rows
            check(rows == 25, "the third version lists all 25 parts (22 fillers, Background saver, History, Keyboard row), found %d" % rows)
            page.fill('[data-f="sentence"]', "You paste earlier copies from the keyboard, and passwords and codes are never kept")
            page.fill('[data-f="reason"]', "The saver missed most copies")
            page.locator(".srow", has_text="Background saver").locator('[data-nw="drop"]').click()
            page.screenshot(path=str(out / "third-step1.png"))
            page.click('[data-nw="review"]')
            page.wait_for_selector("text=You are about to confirm")
            page.screenshot(path=str(out / "third-step2.png"))
            result["third_step2_text"] = page.inner_text(".nw-r")
            check("The saver missed most copies" in result["third_step2_text"], "step 2 of the third change shows its reason")
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after the third signing; the foot says: " + page.inner_text(".np-f"))
            check(True, "the third version signed in the app; the page went to the Graph")
            browser.close()

        changes = until(lambda: (lambda c: c if len(c) == 3 else None)(call(port, "GET", "/api/changes")[1]["changes"]), "all three changes on /api/changes")
        result["changes"] = [{k: c.get(k) for k in ("sentence", "reason", "signer", "product", "part_notes", "drop_reasons", "replaces")} for c in changes]
        third, new, old = changes[0], changes[1], changes[2]
        check(old["signer"] == new["signer"] == "jonathan", "the first two versions are signed by jonathan")
        check(old["product"] == V1_PRODUCT, "the first version\'s product line is as written")
        named = ("Background saver", "History", "Keyboard row")
        check({n["name"]: n["text"] for n in old["part_notes"] if n["name"] in named} == {"Background saver": SAVER_NOTE, "History": HISTORY_NOTE}, "the first version\'s part notes read as written")
        check(len(old["part_notes"]) == 24, "the first version holds its 24 parts")
        check(new["product"] == V2_PRODUCT, "the second version\'s product line is as written")
        notes = {n["name"]: n["text"] for n in new["part_notes"] if n["name"] in named}
        check(notes == {"Background saver": SAVER_NOTE, "History": HISTORY_NOTE, "Keyboard row": "A row above the keyboard shows your latest copies; tap one to paste it."}, "the second version carries the part notes, including Keyboard row")
        check([(d["name"], d["reason"], d["words"]) for d in new["drop_reasons"]] == [("Account sign-in", "Copies go only between your own phone and laptop now, so there is no account.", "")], "the second version drops Account sign-in with its reason")
        check(new["reason"] == V2_REASON and new["replaces"] == [old["id"]], "the second version has its reason and replaces the first")
        # noise the page's own fonts can make when the Mac is offline is reported, not hidden
        result["console_errors"] = errors
        check(third["reason"] == "The saver missed most copies" and third["replaces"] == [new["id"]] and third["signer"] == "jonathan", "the third version has its reason, replaces the second, signed by jonathan")
        check([d["name"] for d in third["drop_reasons"]] == [] and third["product"] == new["product"], "the third version drops no part and keeps the product line")
        check(errors == [], "the page console has no errors" + ("" if not errors else ": " + "; ".join(errors)))
        print("sign_check: every check passed; pictures new-step1.png and new-step2.png in %s" % out, flush=True)
        return 0
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        if not isinstance(e, CheckFailed):
            print("FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        return 1
    finally:
        stop_all()
        print("stopped every process it started (%s); temporary folder removed" % ", ".join(str(p.pid) for p in children), flush=True)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
