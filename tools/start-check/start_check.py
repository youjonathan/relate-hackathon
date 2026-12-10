"""End-to-end check of `start`: the real command under a pseudo-terminal and the real page in headless
Chromium with a virtual authenticator, from a finished `./setup` to a first version signed in the app.

Run from the repo root (a worktree is fine):
    /opt/miniconda3/bin/python tools/start-check/start_check.py [--out DIR] [--browser PATH]

It needs Playwright in /opt/miniconda3/bin/python and `.venv` (the repo's Python). In a temporary folder it
makes a project (a git repo with a second working folder), runs `start` from inside it with `--home`, `--key`,
`--person jonathan` and `--no-open` (the owner key is made with a test passphrase typed on the terminal), makes the
passkey on the page with Chromium's virtual authenticator, compares the fingerprint, signs the first version
in New change, runs `start` again, runs `start --stop`, saves the transcript and three pictures into --out,
prints one line per check and stops what it started by process id. Exit 0 only when every check passes.
"""
import argparse, glob, hashlib, http.client, json, os, pty, re, select, shlex, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(os.getcwd())
SAY_BACK_SENTENCE = ("When the hooks tell you about a signed change, record in one line, with the say-back "
                     "command they name, what the change means for your task.")
DECIDED_SENTENCE = ("When you make a choice or leave out part of what was asked, record it in one line, with the "
                    "decide command the hooks name: what you chose, why, and what over.")
START = REPO / "start"
FORBIDDEN_PORT = 8770   # Jonathan's own copy runs there: this check never binds, connects to or names it
FIRST_PORT = 8790
PASSPHRASE = "pelican walnut 4417 lantern"   # a made-up test passphrase; it must not appear in anything saved
PERSON = "jonathan"
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
ENV = dict(os.environ, DO_NOT_TRACK="1", RELATE_NO_BROWSER="1",
           RELATE_ASSISTANT_CLAUDE="/usr/bin/false")   # `./start` passes --claude-code: this stub is "not signed in", never the real claude
SETTINGS = Path(".claude") / "settings.json"   # the shared install writes the committed file at the project top
started = []   # processes this check itself started: (label, Popen or pid)


class CheckFailed(AssertionError):
    pass


def check(ok, what):
    """One line per check; a failed check stops the run."""
    what = str(what)
    if not ok:
        print("FAIL: " + what[:400], flush=True)
        raise CheckFailed(what)
    print("ok: " + what[:200], flush=True)


class Run:
    """One `start` run under a pseudo-terminal: what the person would see and type."""

    def __init__(self, argv, cwd, home_dir):
        env = dict(ENV, HOME=str(home_dir))
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(START), [str(START), *argv], env)
            finally:
                os._exit(127)
        started.append(("start run", self.pid))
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
        _, status = os.waitpid(self.pid, 0)
        os.close(self.fd)
        self.pid = None
        return os.waitstatus_to_exitcode(status), self.seen

    def abandon(self):
        if self.pid is not None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.kill(self.pid, sig)
                except ProcessLookupError:
                    break
                time.sleep(0.3)
            try:
                os.waitpid(self.pid, 0)
            except (ChildProcessError, OSError):
                pass
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.pid = None


def pick_port():
    """The first free port from FIRST_PORT up, never FORBIDDEN_PORT."""
    for port in range(FIRST_PORT, FIRST_PORT + 200):
        if port == FORBIDDEN_PORT:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise SystemExit("start_check: no free port from %d" % FIRST_PORT)


def refuse_forbidden(argv):
    """Every argument list this check passes to `start` goes through here first."""
    if any(str(FORBIDDEN_PORT) == a or a.endswith(":%d" % FORBIDDEN_PORT) for a in argv):
        print("start_check: this check never uses port %d" % FORBIDDEN_PORT, file=sys.stderr)
        sys.exit(1)
    return argv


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


def tree(root):
    """Every file under root and its bytes' hash: to show that a run changed nothing."""
    out = {}
    for p in sorted(Path(root).rglob("*")) if Path(root).exists() else []:
        if p.is_file() and not p.is_socket():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def ps_command(pid):
    try:
        return subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def recorded_pids(home):
    """The page server's and `up`'s process ids by the repo's stop rule: the file says it is up and `ps`
    shows that program with this copy folder."""
    out = {}
    copy = home / "copy"
    for label, path, needle in (("page", home / "pageserver.json", "gatekeeper.pageserver %s --port" % copy),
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


def closing(text):
    return text[text.index("Ready. The kit is running"):].rstrip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="scratch/start-check")
    ap.add_argument("--browser")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="start-check-", dir="/tmp")).resolve()   # short path: a socket name has a length limit
    home = base / "kit"
    runs, errors, transcript, decoy = [], [], [], None
    try:
        # ---- 1. the project: a git repo with one commit and a second worktree ----
        wanted = pick_port()
        project, second, fake_home, key = base / "project", base / "project-second", base / "fakehome", base / "owner" / "owner.key"
        project.mkdir()
        fake_home.mkdir()
        git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=project,
                                        check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        (project / "README.txt").write_text("a project\n")
        git("add", "README.txt")
        git("commit", "-q", "-m", "first")
        git("worktree", "add", "-q", str(second), "-b", "second")
        check(second.is_dir() and len(git("worktree", "list").stdout.splitlines()) == 2, "the project is a git repo with one commit and a second working folder")
        argv = ["--person", PERSON, "--key", str(key), "--home", str(home), "--no-open", "--port", str(wanted)]
        refuse_forbidden(argv)

        # ---- 2. the real command, first run ----
        r = Run(argv, project, fake_home)
        runs.append(r)
        r.expect("New passphrase for the owner key:")
        r.send(PASSPHRASE)
        r.expect("Same passphrase again:")
        r.send(PASSPHRASE)
        r.expect("Waiting for it.")
        address = re.search(r"Open (http://localhost:(\d+)/#/new) in your browser", r.seen)
        check(address, "the terminal gave the app's address: %s" % (address.group(1) if address else "none"))
        url, port = address.group(1), int(address.group(2))
        check(port == wanted != FORBIDDEN_PORT, "the page is on the port asked for (%d), never %d" % (port, FORBIDDEN_PORT))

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

            # ---- 3. the passkey on the page, the fingerprint on the terminal ----
            page.goto(url)
            page.wait_for_selector(".nw-pk1")
            above = page.evaluate("() => { const p = document.querySelector('.nw-pk1').getBoundingClientRect(); "
                                  "const f = document.querySelector('[data-f=\"name\"]').getBoundingClientRect(); "
                                  "return p.bottom <= f.top + 1 }")
            check(above, "the passkey panel is first on New change, above the form")
            page.click('[data-nw="pk-make"]')
            page.wait_for_selector(".nw-fp")
            page_fp = page.inner_text(".nw-fp").strip()   # worked out in the browser from the key it just made
            check(len(page_fp) >= 8, "the page shows a fingerprint: %s" % page_fp)
            page.wait_for_selector("text=Waiting to be admitted.")
            check("cannot show which key is yours" not in page.inner_text(".nw-pk1") and "Another request" not in page.inner_text(".nw-pk1"),
                  "the page labels its own key's fingerprint as the person's and sees no other request")
            team = page.evaluate("() => { const d = document.querySelector('.nw-team'); return d ? d.open : null }")
            check(team is False, "the team's three commands are folded away (a closed disclosure)")
            page.screenshot(path=str(out / "start-passkey.png"))
            r.expect("Does the page show the same fingerprint? (yes/no)")
            shown = re.search(r"has the fingerprint:\s+(.+)", r.seen)
            check(shown and shown.group(1).strip() == page_fp, "the terminal shows the same fingerprint as the page: %s" % (shown.group(1).strip() if shown else "none"))
            r.send("yes")
            r.expect("Owner key passphrase")
            r.send(PASSPHRASE)
            # the project has no CLAUDE.md: the question offers to create it; the check answers yes so the
            # sentence goes in and is checked below
            r.expect("Create the file and add these sentences to")
            r.expect("? (yes/no) ")
            r.send("yes")
            r.expect("Ready. The kit is running")
            code, first_out = r.finish()
            check(code == 0, "the command ended with exit 0 after its closing words (got %s)" % code)
            transcript.append("=== first run: start " + " ".join(argv) + " ===\n" + first_out)
            first_words = closing(first_out)
            check((project / "CLAUDE.md").read_bytes() == (SAY_BACK_SENTENCE + " " + DECIDED_SENTENCE + "\n").encode(),
                  "yes created the project's CLAUDE.md with just the two standing sentences")
            check(json.loads((home / "start.json").read_text()).get("say_back_sentence") == "added"
                  and json.loads((home / "start.json").read_text()).get("decided_sentence") == "added",
                  "start.json remembers the answer")
            pids = recorded_pids(home)
            check(set(pids) == {"page", "up"}, "page server and up are running: %s" % pids)
            started.append(("page server (stopped by start --stop)", pids["page"]))
            started.append(("up (stopped by start --stop)", pids["up"]))

            # ---- 4. the page turns to the admitted line by itself, then the first version ----
            page.wait_for_selector(".nw-adm", timeout=60000)
            check("admitted" in page.inner_text(".nw-adm"), "the page turned to the admitted line by itself, with no reload")
            check(page.locator(".nw-pk1").count() == 0, "the passkey panel is gone")
            page.screenshot(path=str(out / "start-ready.png"))
            page.fill('[data-f="name"]', "Clipboard")
            page.fill('[data-f="sentence"]', "An app saves everything you copy, so you can paste it again later")
            page.fill('[data-f="product"]', "Everything you copy on your iPhone is saved in one app. The app watches the clipboard and tells you each time it saves a copy; you sign in so your copies follow you to your laptop.")
            for i, (n, d) in enumerate([("Background saver", "The app watches the clipboard and saves each copy."), ("Account sign-in", ""), ("History", "Where copies are kept, with when and where each was copied.")], 1):
                page.click('[data-nw="add"]')
                page.fill('[data-f="at:%d"]' % i, n)
                if d:
                    page.fill('[data-f="ad:%d"]' % i, d)
            page.click('[data-nw="review"]')
            page.wait_for_selector('[data-nw="sign"]')
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after signing; the foot says: " + page.inner_text(".np-f"))
            changes = until(lambda: call(port, "GET", "/api/changes")[1]["changes"], "the first change on /api/changes")
            check(len(changes) == 1 and changes[0]["signer"] == PERSON and changes[0]["sentence"] == "An app saves everything you copy, so you can paste it again later",
                  "/api/changes shows the first version signed by %s" % changes[0]["signer"])
            time.sleep(2)
            page.screenshot(path=str(out / "start-signed.png"))
            check(errors == [], "the page console has no errors" + ("" if not errors else ": " + "; ".join(errors)))
            browser.close()

        # ---- 5. run again: nothing asked, same words, same processes, same bytes ----
        watched = [project / "CLAUDE.md", home / "start.json", home / "pageserver.json", home / "copy" / "copy.toml", project / SETTINGS, project / ".relate-hook"]
        before = {str(p): p.read_bytes() for p in watched}
        before_slips = tree(home / "copy" / "slips")
        r2 = Run(argv, project, fake_home)
        runs.append(r2)
        code, again = r2.finish(timeout=120)   # a prompt would hang here: nobody types
        transcript.append("=== second run: start " + " ".join(argv) + " ===\n" + again)
        check(code == 0, "the second run ended with exit 0 and asked nothing (got %s)" % code)
        check("passphrase" not in again.lower() and "Started" not in again and "Signed" not in again, "the second run asked and started nothing")
        first_line = "Next, in the app: write and sign the idea's first version in New change."
        next_line = "The app is ready for the next change: write and sign it in New change."
        check(first_line in first_words and next_line in again and first_line not in again
              and closing(again).replace(next_line, first_line) == first_words,
              "the second run printed the same closing words, but says the app is ready for the next change now that a version is signed")
        check(recorded_pids(home) == pids, "the second run kept the same process ids: %s" % pids)
        check({str(p): p.read_bytes() for p in watched} == before and tree(home / "copy" / "slips") == before_slips,
              "the slips, CLAUDE.md, start.json, pageserver.json, copy.toml, .claude/settings.json and .relate-hook are byte for byte the same")

        # ---- 6. start --stop, as the closing words say ----
        line = next(l for l in first_words.splitlines() if l.startswith("To stop everything this started"))
        stop_argv = shlex.split(line.split("): ", 1)[1])
        check("--home" in stop_argv, "the stop line names the home, so it works from any folder")
        check(Path(stop_argv[0]) == START and stop_argv[-1] == "--stop", "the closing words give the stop command: %s" % line.split("): ", 1)[1].strip())
        decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        started.append(("decoy", decoy))
        r3 = Run(refuse_forbidden(stop_argv[1:]), project, fake_home)
        runs.append(r3)
        code, stopped = r3.finish(timeout=120)
        transcript.append("=== stop: start " + " ".join(stop_argv[1:]) + " ===\n" + stopped)
        check(code == 0, "start --stop ended with exit 0 (got %s)" % code)
        check(gone(pids["page"]) and gone(pids["up"]), "both processes stopped (page %d, up %d)" % (pids["page"], pids["up"]))
        check(decoy.poll() is None, "only them: an unrelated process is still running")

        text = "\n".join(transcript)
        (out / "start-transcript.txt").write_text(text)
        check(PASSPHRASE not in text and PASSPHRASE not in (out / "start-transcript.txt").read_text(), "the passphrase is not in the transcript")
        check(not any(PASSPHRASE in p.read_text(errors="ignore") for p in home.rglob("*") if p.is_file() and not p.is_socket()),
              "the passphrase is not in any file the command wrote")
        print("start_check: every check passed; pictures start-passkey.png, start-ready.png and start-signed.png and start-transcript.txt in %s" % out, flush=True)
        return 0
    except (AssertionError, KeyboardInterrupt, Exception) as e:
        if not isinstance(e, CheckFailed):
            print("FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        if transcript or runs:
            try:   # keep what was seen so far, with the passphrase never in it
                seen = "\n".join(transcript) + "\n".join("=== run (unfinished) ===\n" + r.seen for r in runs if r.pid is not None)
                (out / "start-transcript.txt").write_text(seen.replace(PASSPHRASE, "<passphrase>"))
            except OSError:
                pass
        return 1
    finally:
        stopped_ids = []
        for r in runs:
            r.abandon()
        if decoy is not None and decoy.poll() is None:
            decoy.terminate()
            decoy.wait(timeout=30)
            stopped_ids.append(decoy.pid)
        # whatever `start --stop` did not stop: by the ids in the home and the repo's stop rule
        for label, pid in recorded_pids(home).items():
            os.kill(pid, signal.SIGTERM)
            stopped_ids.append(pid)
            gone(pid, 60)
        print("stopped by the check itself, by process id: %s; temporary folder removed" % (", ".join(map(str, stopped_ids)) or "nothing was left"), flush=True)
        subprocess.run(["git", "-C", str(base / "project"), "worktree", "prune"], capture_output=True)
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
