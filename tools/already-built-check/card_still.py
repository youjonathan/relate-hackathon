"""Browser check of the "Is this the same thing?" card in the queue: a fresh team copy holding the design's story, the real
`up`, the real page server and the app in headless Chromium.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/already-built-check/card_still.py [--out DIR] [--browser PATH]

The story: Emma's helper, on Laptop link, added `pypi:sqlalchemy` and created `src/db.py`; Matthew's helper, on History,
added `pypi:peewee`. The records are written through the gatekeeper (a software passkey makes each person's first change,
so the parts and the people exist; the helper's own records go in as a helper's hooks write them), then `up` and the
page server (`--person emma`, `RELATE_SWITCHES_ON=queue,built`) start on a port from 8970 up, and the check opens
"Your turn" and saves `same-thing-card.png` (the panel with the card) and `same-thing-open.png` (New change, after
"Same thing: make a change") into --out (default `scratch/already-built-check`). Every process runs with `HOME` a fresh
temporary folder and `RELATE_NO_BROWSER=1`; nothing touches port 8770 or the owner's own folders. Every process it
starts is stopped by its process number, also on Ctrl-C; the temporary folder is deleted.
"""
import argparse, glob, http.client, json, os, re, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(os.getcwd())
PY = str(REPO / ".venv" / "bin" / "python")
ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1")
for _k in ("ANTHROPIC_API_KEY", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG", "RELATE_SWITCHES_ON"):
    ENV.pop(_k, None)
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
children = []

SETUP = r'''
import sys
from pathlib import Path
sys.path.insert(0, "tests")
from gatekeeper import hooks, keys, passkeys
from gatekeeper.copy import Copy, install_slip, store_helper_key
import test_changes as T
from test_built_reads import Team, WA, WB, A, B
from test_research_notes import helper_slip_text
root = Path(sys.argv[1])
T.JONATHAN = "emma"   # the first person on the copy, named for the story
w = T.World(root)
data = helper_slip_text(T.L, "laptop", w.helper_keys[T.L][1], hooks.SLIP_LINES)
install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
# Matthew: a second person on this laptop, with a passkey of his own
matthew_pk = passkeys.SoftwarePasskey()
carrier, carrier_pub = keys.generate_keypair()
slip = ('helper = "matthew"\nversion = 1\nkey = "%s"\ncopy = "laptop"\npasskey = "%s"\ncredential = "%s"\norigin = "%s"\n'
        'allow = ["add Choice (text, title)"]\n' % (T.b64(carrier_pub), passkeys.b64u_encode(matthew_pk.public_key_spki_der),
                                                    passkeys.b64u_encode(matthew_pk.credential_id), T.ORIGIN)).encode()
install_slip(Copy.open(w.laptop), slip, keys.sign(w.owner, slip))
store_helper_key(Copy.open(w.laptop), "matthew", carrier)
gk = w.open(w.laptop)
P1, P2 = "choice-laptop-laptoplink", "choice-laptop-history"
one = T.first("version-laptop-v1", "idea-laptop-i1", "copies follow you to your laptop", "the first plan", "emma",
              adds=[(P1, "version-laptop-v1", "Laptop link")])
two = T.second("version-laptop-v2", "History is added to the plan.", "people want to see earlier copies", goes=(), stays=(P1,),
               adds=[(P2, "version-laptop-v2", "History")], person="matthew")
assert w.submit(gk, one, person="emma").outcome == "accepted"
assert w.submit(gk, two, person="matthew", assertion=w.sign(two, matthew_pk), credential=w.credential(matthew_pk)).outcome == "accepted"
t = Team.__new__(Team)
t.world, t.gk = w, gk
who = lambda name: t.read("MATCH (p:Person {name: $n}) RETURN p.id AS id", n=name)[0]["id"]
for agent, name, person in ((A, "shop-1a2b3c4d", "emma"), (B, "shop-5e6f7a8b", "matthew")):
    t.agent(agent, name, person=False)
    t.link("WORKS_FOR", agent, who(person))
t.work(WA, P1, A)
t.work(WB, P2, B)
t.added(WA, "pypi:sqlalchemy")
t.created(WA, "src/db.py")
t.added(WB, "pypi:peewee")
w.close_all()
'''


def say(line):
    print(line, flush=True)


def free_port():
    for port in range(8970, 8980):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise SystemExit("no free port from 8970 to 8979")


def start(args, env, **kw):
    p = subprocess.Popen(args, env=env, cwd=str(REPO), **kw)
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
        say("stopped process %d" % p.pid)


def call(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.putrequest("GET", path, skip_host=True)
    c.putheader("Host", "localhost:%d" % port)
    c.endheaders()
    r = c.getresponse()
    out = json.loads(r.read().decode())
    c.close()
    return out


def until(f, what, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        v = f()
        if v:
            return v
        time.sleep(0.3)
    raise AssertionError("timed out waiting for " + what)


def pick_browser(given):
    if given:
        return given
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    assert builds, "no headless shell in " + CACHE
    return builds[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="scratch/already-built-check")
    ap.add_argument("--browser")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="already-built-check-"))
    home = tmp / "home"
    home.mkdir()
    env = dict(ENV, HOME=str(home), RELATE_SWITCHES_ON="queue,built")
    errors, failed = [], []
    try:
        world = tmp / "world"
        world.mkdir()
        subprocess.run([PY, "-c", SETUP, str(world)], env=env, cwd=str(REPO), check=True)
        laptop, shared = world / "laptop", world / "shared"
        start([PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"],
              env, stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
        port = free_port()
        start([PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(port), "--person", "emma"], env,
              stdout=open(tmp / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (tmp / "pageserver.log").read_text(), "the page server's listening line")
        card = until(lambda: [i for i in call(port, "/api/queue").get("items", []) if i["kind"] == "same-thing"], "the card in /api/queue")[0]
        say("the card: " + card["title"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))
            page = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="UTC").new_page()
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("response", lambda r: errors.append("%d %s" % (r.status, r.url)) if r.status >= 400 else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/product" % port)
            page.wait_for_selector('[data-q="toggle"]')
            page.click('[data-q="toggle"]')
            page.wait_for_selector(".qi")
            shown = " ".join(page.locator(".qp").inner_text().split())
            for want in (card["title"], card["why"], "Same thing: make a change", "Not the same"):
                if want not in shown:
                    failed.append("the panel does not show: " + want)
            # until build/research-on (commit 278cc07, "queue panel shows every item") merges, queue.css gives `.qp`
            # max-height:40% of its auto-height wrapper, which cuts the panel to its first line; the pictures then use
            # that branch's rule, and nothing is injected once the page's own max-height is already in vh
            own = page.evaluate("getComputedStyle(document.querySelector('.qp')).maxHeight")
            if own.endswith("vh"):
                say("note: the page's own panel height is %s; nothing injected" % own)
            else:
                page.add_style_tag(content=".qp{max-height:55vh}")
                say("note: the page's own panel height is %s; injected .qp{max-height:55vh} (build/research-on's rule)" % own)
            page.wait_for_timeout(500)
            page.screenshot(path=str(out / "same-thing-card.png"))
            page.click('.qi [data-q="go"]')
            page.wait_for_selector('[data-f="sentence"]')
            if not page.url.endswith("#/new"):
                failed.append("New change did not open: " + page.url)
            page.screenshot(path=str(out / "same-thing-open.png"))
            browser.close()
        failed += errors
    finally:
        stop_all()
        shutil.rmtree(tmp, ignore_errors=True)
    for f in failed:
        say("FAIL: " + f)
    say("ok: the card shows with both buttons and 'Same thing: make a change' opens New change" if not failed else "failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
