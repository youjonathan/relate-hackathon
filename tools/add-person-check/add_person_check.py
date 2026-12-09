"""End-to-end check of `add-person`: the real `start` and then the real `add-person` under a pseudo-terminal,
and the new person's page in headless Chromium with a virtual authenticator, up to the new person signing one
change in New change.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/add-person-check/add_person_check.py [--out DIR] [--browser PATH]

It needs Playwright in /opt/miniconda3/bin/python and `.venv` (the repo's Python). In a temporary folder it makes
a project (a git repo), runs `start` with `--person theo` (the owner), admits theo's passkey on theo's page, runs
`add-person maya`, makes maya's passkey on maya's own page, compares the fingerprint on the terminal, answers yes,
types the owner key's test passphrase, has maya sign one change in New change, saves a still of maya's page into
--out, prints one line per check and stops what it started by process id. Exit 0 only when every check passes.
The browser is headless only; the virtual authenticator is not a real fingerprint reader.
"""
import argparse, contextlib, glob, http.client, json, os, pty, re, select, shlex, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(os.getcwd())
START, ADD = REPO / "start", REPO / "add-person"
PASSPHRASE = "pelican walnut 4417 lantern"   # a made-up test passphrase; it must not appear in anything saved
OWNER, NAME = "theo", "maya"
FORBIDDEN_PORT = 8770   # Jonathan's own copy runs there: this check never binds, connects to or names it
FIRST_PORT = 8790
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
ENV = dict(os.environ, DO_NOT_TRACK="1", RELATE_NO_BROWSER="1",
           RELATE_ASSISTANT_CLAUDE="/usr/bin/false")   # `./start` passes --claude-code: this stub is "not signed in", never the real claude
SAY_BACK = ("When the hooks tell you about a signed change, record in one line, with the say-back "
            "command they name, what the change means for your task.")
DECIDED = ("When you make a choice or leave out part of what was asked, record it in one line, with the "
           "decide command the hooks name: what you chose, why, and what over.")


def port_is_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def pick_ports(count):
    """`count` free ports from FIRST_PORT up, never FORBIDDEN_PORT."""
    found, port = [], FIRST_PORT
    while len(found) < count and port < FIRST_PORT + 200:
        if port != FORBIDDEN_PORT and port_is_free(port):
            found.append(port)
        port += 1
    assert len(found) == count, "no free ports from %d" % FIRST_PORT
    assert FORBIDDEN_PORT not in found
    return found


def refuse_forbidden(argv):
    """Every argument list this check passes to a command goes through here first."""
    assert not any(str(FORBIDDEN_PORT) == a or a.endswith(":%d" % FORBIDDEN_PORT) for a in argv), \
        "this check never uses port %d" % FORBIDDEN_PORT
    return argv


class CheckFailed(AssertionError):
    pass


def check(ok, what):
    what = str(what)
    if not ok:
        print("FAIL: " + what[:400], flush=True)
        raise CheckFailed(what)
    print("ok: " + what[:200], flush=True)


class Run:
    """One command run under a pseudo-terminal: what the person would see and type."""

    def __init__(self, script, argv, cwd, home_dir):
        env = dict(ENV, HOME=str(home_dir))
        refuse_forbidden(argv)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(script), [str(script), *argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof = "", 0, False

    def _read(self, timeout):
        if self.eof:
            return
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            return
        try:
            chunk = os.read(self.fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            self.eof = True
            return
        self.seen += chunk.decode("utf-8", "replace").replace("\r", "")

    def expect(self, text, timeout=180):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            at = self.seen.find(text, self.mark)
            if at >= 0:
                self.mark = at + len(text)
                return
            if self.eof:
                break
            self._read(0.2)
        raise AssertionError("waited for %r on the terminal; saw:\n%s" % (text, self.seen[self.mark:][-1500:]))

    def send(self, line):
        os.write(self.fd, (line + "\n").encode())

    def finish(self, timeout=180):
        end = time.monotonic() + timeout
        while not self.eof and time.monotonic() < end:
            self._read(0.2)
        assert self.eof, "the command did not end; saw:\n" + self.seen[self.mark:][-1500:]
        end = time.monotonic() + 30
        while True:
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                break
            assert time.monotonic() < end, "the command closed its output but did not exit"
            time.sleep(0.1)
        os.close(self.fd)
        self.pid = None
        return os.waitstatus_to_exitcode(status), self.seen

    def abandon(self):
        """Stop the run by its process id and reap it, with an upper bound on every step. The terminal's
        master side is closed first: on macOS a child whose output nobody reads cannot finish exiting
        until the master side is read or closed."""
        if self.pid is None:
            return
        with contextlib.suppress(OSError):
            os.close(self.fd)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError, OSError):
                os.kill(self.pid, sig)
            end = time.monotonic() + 10
            while time.monotonic() < end:
                try:
                    done, _status = os.waitpid(self.pid, os.WNOHANG)
                except ChildProcessError:
                    done = self.pid
                if done:
                    self.pid = None
                    return
                time.sleep(0.1)
        self.pid = None


def call(port, method, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.putrequest(method, path, skip_host=True)
    c.putheader("Host", "localhost:%d" % port)
    c.putheader("Origin", "http://localhost:%d" % port)
    c.putheader("Content-Type", "application/json")
    c.putheader("Content-Length", "0")
    c.endheaders()
    r = c.getresponse()
    out = json.loads(r.read().decode())
    c.close()
    return r.status, out


def until(f, what, seconds=60):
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


def ps_command(pid):
    try:
        return subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def recorded_pids(home):
    """Every process this kit started that is still running, by the repo's stop rule: the file says it is up
    and `ps` shows that program with this copy folder (and, for maya's page, her name)."""
    out, copy = {}, home / "copy"
    for label, path, needle in (("owner page", home / "pageserver.json", "gatekeeper.pageserver %s --port" % copy),
                                ("%s page" % NAME, home / "people" / ("%s.json" % NAME), "gatekeeper.pageserver %s --port" % copy),
                                ("up", copy / "state.json", "gatekeeper up %s --shared" % copy)):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if data.get("up") is True and isinstance(data.get("pid"), int) and needle in ps_command(data["pid"]):
            out[label] = data["pid"]
    return out


def gone(pid, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.2)
    return False


def make_passkey(page, run, who):
    """The page's "Make a passkey" with the virtual authenticator; the terminal's fingerprint must be the page's."""
    page.wait_for_selector(".nw-pk1")
    page.click('[data-nw="pk-make"]')
    page.wait_for_selector(".nw-fp")
    page_fp = page.inner_text(".nw-fp").strip()   # worked out in the browser from the key it just made
    check(len(page_fp) >= 8, "%s's page shows a fingerprint: %s" % (who, page_fp))
    return page_fp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="scratch/add-person-check")
    ap.add_argument("--browser")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="add-person-check-", dir="/tmp")).resolve()   # short path: a socket name has a length limit
    home = base / "kit"
    runs, errors, transcript = [], [], []
    try:
        project, fake_home, key = base / "project", base / "fakehome", base / "owner" / "owner.key"
        project.mkdir()
        fake_home.mkdir()
        git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=project,
                                        check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        (project / "README.txt").write_text("a project\n")
        (project / "CLAUDE.md").write_text("# Notes\n\n" + SAY_BACK + " " + DECIDED + "\n")
        git("add", "README.txt", "CLAUDE.md")
        git("commit", "-q", "-m", "first")
        owner_wanted, maya_wanted = pick_ports(2)
        start_argv = ["--person", OWNER, "--key", str(key), "--home", str(home), "--no-open", "--port", str(owner_wanted)]
        add_argv = ["--home", str(home), "--no-open", "--port", str(maya_wanted)]

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))   # headless only

            def new_page():
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="UTC")
                page = ctx.new_page()
                page.on("console", lambda m: errors.append("console: " + m.text + " " + str(m.location)) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
                cdp = ctx.new_cdp_session(page)
                cdp.send("WebAuthn.enable")
                cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                    "protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                    "isUserVerified": True, "automaticPresenceSimulation": True}})
                return ctx, page

            # ---- 1. the owner: the real `start`, the owner's own passkey ----
            r = Run(START, start_argv, project, fake_home)
            runs.append(r)
            r.expect("New passphrase for the owner key:")
            r.send(PASSPHRASE)
            r.expect("Same passphrase again:")
            r.send(PASSPHRASE)
            r.expect("Waiting for it.")
            owner_url = re.search(r"Open (http://localhost:\d+/#/new) in your browser", r.seen).group(1)
            owner_port = int(re.search(r":(\d+)/", owner_url).group(1))
            check(owner_port == owner_wanted != FORBIDDEN_PORT, "the owner's page is on the port asked for (%d), never %d" % (owner_port, FORBIDDEN_PORT))
            octx, opage = new_page()
            opage.goto(owner_url)
            fp = make_passkey(opage, r, OWNER)
            r.expect("Does the page show the same fingerprint? (yes/no)")
            r.send("yes")
            r.expect("Owner key passphrase")
            r.send(PASSPHRASE)
            r.expect("Ready. The kit is running")
            code, first_out = r.finish()
            transcript.append("=== start " + " ".join(start_argv) + " ===\n" + first_out)
            check(code == 0, "start ended with exit 0 for the owner %s (got %s)" % (OWNER, code))
            octx.close()

            # ---- 2. the real `add-person maya` ----
            a = Run(ADD, add_argv + [NAME], project, fake_home)
            runs.append(a)
            a.expect("Waiting for it.")
            seen = " ".join(a.seen.split())
            address = re.search(r"%s: open this address on this laptop and make your passkey: (http://localhost:(\d+)/#/new)" % NAME, seen)
            check(address, "the terminal gave %s's address: %s" % (NAME, address.group(1) if address else "none"))
            url, port = address.group(1), int(address.group(2))
            check(port == maya_wanted != owner_port, "%s's page is on its own port (%d), the one asked for, not the owner's (%d)" % (NAME, port, owner_port))
            check("stop every AI coding helper" in seen, "the stop-the-helpers paragraph was printed before the request was waited for")
            ctx, page = new_page()
            page.goto(url)
            page_fp = make_passkey(page, a, NAME)
            page.wait_for_selector("text=Waiting to be admitted.")
            a.expect("Is %s beside you, and does %s's page show this fingerprint? (yes/no)" % (NAME, NAME))
            shown = re.search(r"has the fingerprint:\s+(.+)", a.seen)
            check(shown and shown.group(1).strip() == page_fp, "the terminal shows the same fingerprint as %s's page: %s" % (NAME, shown.group(1).strip() if shown else "none"))
            page.screenshot(path=str(out / "add-person-passkey.png"))
            a.send("yes")
            a.expect("Owner key passphrase")
            a.send(PASSPHRASE)
            a.expect("Ready. %s is admitted" % NAME)
            code, add_out = a.finish()
            transcript.append("=== add-person " + " ".join(add_argv + [NAME]) + " ===\n" + add_out)
            check(code == 0, "add-person ended with exit 0 (got %s)" % code)
            check("`up` takes the slip in" in " ".join(add_out.split()), "the closing words say up takes the slip in")
            pids = recorded_pids(home)
            check(set(pids) == {"owner page", "%s page" % NAME, "up"}, "the owner's page, %s's page and up are running: %s" % (NAME, pids))

            # a running `up` takes the new slip in by itself (no restart): its state.json shows the slip read
            up_before = pids["up"]
            state_path, slips_dir = home / "copy" / "state.json", home / "copy" / "slips"
            wanted = len([f for f in os.listdir(slips_dir) if f.endswith(".toml")])

            def slips_read():
                try:
                    state = json.loads(state_path.read_text())
                except (OSError, ValueError):
                    return None
                return state if state.get("up") is True and state.get("slips_held", 0) >= wanted else None

            state = until(slips_read, "up's state.json to show %d slips held" % wanted, 90)
            check(state["pid"] == up_before and recorded_pids(home).get("up") == up_before,
                  "the same up (process id %d) took in %s's slip by itself: slips_held reached %d, no restart" % (up_before, NAME, state["slips_held"]))

            # ---- 3. maya's page turns to admitted by itself, and she signs one change ----
            page.wait_for_selector(".nw-adm", timeout=60000)
            check("admitted" in page.inner_text(".nw-adm"), "%s's page turned to the admitted line by itself, with no reload" % NAME)
            page.fill('[data-f="name"]', "Shift Match")
            page.fill('[data-f="sentence"]', "Volunteers sign up for shifts in an app")
            page.fill('[data-f="product"]', "A food bank fills its volunteer shifts in an app.")
            for i, (n, d) in enumerate([("Calendar view", "Pick a day on a calendar"), ("Google sign-in", "")], 1):
                page.click('[data-nw="add"]')
                page.fill('[data-f="at:%d"]' % i, n)
                if d:
                    page.fill('[data-f="ad:%d"]' % i, d)
            page.click('[data-nw="review"]')
            page.wait_for_selector('[data-nw="sign"]')
            page.screenshot(path=str(out / "add-person-review.png"))
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after signing; the foot says: " + page.inner_text(".np-f"))
            changes = until(lambda: call(port, "GET", "/api/changes")[1]["changes"], "the change on /api/changes")
            check(len(changes) == 1 and changes[0]["signer"] == NAME and changes[0]["sentence"] == "Volunteers sign up for shifts in an app",
                  "/api/changes shows the change signed by %s" % changes[0]["signer"])
            time.sleep(2)
            page.screenshot(path=str(out / "add-person-signed.png"))
            check(errors == [], "the page consoles have no errors" + ("" if not errors else ": " + "; ".join(errors)))
            browser.close()

        # ---- 4. add-person --stop maya stops only her page ----
        decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        runs.append(None)
        line = next(l for l in " ".join(add_out.split()).split("To stop %s's page: " % NAME)[1:2])
        stop_argv = shlex.split(line.split(" (`start --stop`")[0])
        check(Path(stop_argv[0]) == ADD and "--home" in stop_argv and stop_argv[-2:] == ["--stop", NAME], "the closing words give the stop line: %s" % " ".join(stop_argv))
        r3 = Run(ADD, stop_argv[1:], project, fake_home)
        runs[-1] = r3
        code, stopped = r3.finish(timeout=120)
        transcript.append("=== add-person --stop ===\n" + stopped)
        check(code == 0 and gone(pids["%s page" % NAME]), "add-person --stop ended with exit 0 and %s's page stopped (%d)" % (NAME, pids["%s page" % NAME]))
        check(gone(pids["owner page"], 1) is False and gone(pids["up"], 1) is False and decoy.poll() is None,
              "only her page: the owner's page, up and an unrelated process are still running")
        decoy.terminate()
        decoy.wait(timeout=30)

        text = "\n".join(transcript)
        (out / "add-person-transcript.txt").write_text(text)
        check(PASSPHRASE not in text, "the passphrase is not in the transcript")
        check(not any(PASSPHRASE in p.read_text(errors="ignore") for p in home.rglob("*") if p.is_file() and not p.is_socket()),
              "the passphrase is not in any file the commands wrote")
        print("add_person_check: every check passed; stills add-person-passkey.png, add-person-review.png and add-person-signed.png and add-person-transcript.txt in %s" % out, flush=True)
        return 0
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        if not isinstance(e, CheckFailed):
            print("FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        try:   # keep what was seen so far, with the passphrase never in it
            seen = "\n".join(transcript) + "\n".join("=== run (unfinished) ===\n" + r.seen for r in runs if r is not None and r.pid is not None)
            (out / "add-person-transcript.txt").write_text(seen.replace(PASSPHRASE, "<passphrase>"))
        except OSError:
            pass
        return 1
    finally:
        stopped_ids = []
        for r in runs:
            if r is not None:
                r.abandon()
        # whatever is still running: by the ids in the home and the repo's stop rule
        for label, pid in recorded_pids(home).items():
            os.kill(pid, signal.SIGTERM)
            stopped_ids.append("%s %d" % (label, pid))
            gone(pid, 60)
        print("stopped by the check itself, by process id: %s; temporary folder removed" % (", ".join(stopped_ids) or "nothing was left"), flush=True)
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
