"""The real check for research notes and the research crew (docs/research.md, docs/crew.md): does a real Claude
Code helper, told only what the hooks state, save a research note with the `note` command and link it to a part;
does a person's change cite it in the app; and does a small real crew run (real `claude -p` calls with Claude Code's
own web tools) keep to its limits? It costs model use, so it is not part of the test suite.

Run from anywhere (Playwright lives in /opt/miniconda3/bin/python, the repo's Python is `.venv`):
    /opt/miniconda3/bin/python tools/hooks-real-check/research_check.py ROOT --model sonnet [--part 1|2|both]
        [--crew-minutes 10] [--crew-cap-usd 2] [--crew-rounds 2] [--stand-in-note] [--skip-crew] [--browser PATH]
ROOT is an empty folder outside every repo; everything the run makes goes under it (the evidence is ROOT/evidence,
with `summary.md`, the transcripts, the JSON answers and the pictures). Never commit ROOT.

What it does, in one throwaway team copy and one throwaway git project:
  setup    a fresh team copy with the team's kinds, `up`, the page server (RELATE_SWITCHES_ON=research, a person
           named jonathan), headless Chromium with a virtual authenticator; the passkey is made through New change and a
           first version (an idea with three parts: Pins, Keyboard row, Background saver) is signed through the page.
  part 1   the hooks are installed in `tell` mode in the project; one real helper (`claude -p`) is asked, the way a
           person would, to save a pasted thread as a research note linked to whichever part it supports or argues
           against, and the prompt never names the command (only the hooks' session-start statement does). The graph is
           read back (a ResearchNote NOTED by the helper's own Agent, its stance links, its pasted text saved), then a
           person's change citing the note is made in New change (tick the note under "Based on", confirm) and
           `/api/changes/<id>` and the version's BASED_ON link are read.
  part 2   the event is signed from the saved example's two pages with `line_kinds`, and one small real crew run
           (`python -m gatekeeper crew`) with the limits given; afterwards the run's files, the notes, checks and cards are read.
`--stand-in-note` replaces the helper with the `note` command run by a person (no model use) to try part 1's page
steps; `--skip-crew` stops part 2 after the event is signed. Neither is a real check.

Processes: `up` and the page server get a fresh temporary HOME and RELATE_NO_BROWSER=1; `claude` gets this
account's own environment (its login), with no sign-in variable of a terminal (the same names the crew removes).
Every process is stopped by its own process id, also on Ctrl-C. No visible window, never port 8770, never the
owner's own folders. Ports from 8800 up.
"""
import argparse, glob, http.client, json, os, re, shlex, signal, socket, subprocess, sys, time, uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PY = str(REPO / ".venv" / "bin" / "python")
sys.path[:0] = [str(REPO / "src")]
BASE_ENV = dict(os.environ, PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1")
for _k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG"):
    BASE_ENV.pop(_k, None)
for _k in [k for k in BASE_ENV if k.startswith("CLAUDE_CODE_") and k != "CLAUDE_CODE_OAUTH_TOKEN"] + ["CLAUDECODE"]:
    BASE_ENV.pop(_k, None)
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
TRANSCRIPT = []
CHILDREN = []   # (process, what)
RESULTS = []    # (part, ok, what)
OUT = [None]
PAGE = [None]
PART = ["setup"]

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

THREAD = ("Saturday's clipboard test (a weekend team of eleven) tried saving copies in the background. Out of 40 copies, "
          "31 were missed because iOS does not let an app read the clipboard when it is closed, and only 9 were saved, all while the app was open; "
          "most testers said they were not going to open one more app to save a copy. One tester wrote: "
          "\"I just want to tap the row above the keyboard and paste, like I do with my own typing.\" Two people asked for a list of earlier copies "
          "on the laptop, but both said they would look at it on a web page, not in an app.")


def say(line):
    TRANSCRIPT.append(line)
    print(line, flush=True)


def check(ok, what):
    RESULTS.append((PART[0], bool(ok), str(what)))
    say(("ok: " if ok else "FAIL: ") + str(what)[:400])
    if not ok:
        shot("fail-%02d" % len(RESULTS))
    return bool(ok)


def shot(name, full=False, locator=None):
    if PAGE[0] is None or OUT[0] is None:
        return
    try:
        path = str(OUT[0] / (name + ".png"))
        if locator:
            PAGE[0].locator(locator).first.screenshot(path=path)
        else:
            PAGE[0].screenshot(path=path, full_page=full)
        say("      picture: %s.png" % name)
    except Exception as e:
        say("      (picture %s not taken: %s)" % (name, str(e)[:120]))


def free_port(start=8800):
    port = start
    while port < 8900:
        with socket.socket() as s:
            if port != 8770 and s.connect_ex(("127.0.0.1", port)) != 0:
                return port
        port += 1
    raise RuntimeError("no free port from 8800")


def start(args, env, what, **kw):
    p = subprocess.Popen(args, env=env, cwd=str(REPO), **kw)
    CHILDREN.append((p, what))
    say("started process %d: %s" % (p.pid, what))
    return p


def stop(p, what=""):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    say("stopped process %d %s (exit code %s)" % (p.pid, what, p.returncode))


def stop_all():
    for p, what in reversed(CHILDREN):
        if p.poll() is None:
            stop(p, what)


def call(port, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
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


def pick_browser(given):
    if given:
        return given
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    assert builds, "no headless shell in " + CACHE
    return builds[-1]


def norm(t):
    return " ".join(str(t).split())


def jdump(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, default=str, ensure_ascii=False) + "\n")


def events_of(stdout):
    out = []
    for line in stdout.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def tool_calls(events):
    """[(tool name, input dict, tool_use id)] in order, from stream-json events."""
    out = []
    for ev in events:
        for b in (ev.get("message", {}).get("content") or []):
            if isinstance(b, dict) and b.get("type") == "tool_use":
                out.append((b.get("name"), b.get("input") or {}, b.get("id")))
    return out


def tool_results(events):
    res = {}
    for ev in events:
        for b in (ev.get("message", {}).get("content") or []):
            if isinstance(b, dict) and b.get("type") == "tool_result":
                c = b.get("content")
                res[b.get("tool_use_id")] = c if isinstance(c, str) else json.dumps(c)
    return res


def hook_texts(ev):
    if not (ev.get("hook_event") or ev.get("hook_name")):
        return []
    found = []
    for key in ("output", "stdout"):
        val = ev.get(key)
        if not isinstance(val, str) or not val.strip():
            continue
        try:
            obj = json.loads(val)
        except ValueError:
            found.append(val)
            continue
        spec = obj.get("hookSpecificOutput") if isinstance(obj, dict) else None
        if isinstance(spec, dict) and spec.get("additionalContext"):
            found.append(spec["additionalContext"])
        elif isinstance(obj, dict) and obj.get("systemMessage"):
            found.append(obj["systemMessage"])
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--part", default="both", choices=["1", "2", "both"])
    ap.add_argument("--crew-minutes", type=float, default=10)
    ap.add_argument("--crew-cap-usd", type=float, default=2)
    ap.add_argument("--crew-rounds", type=int, default=2)
    ap.add_argument("--stand-in-note", action="store_true")
    ap.add_argument("--skip-crew", action="store_true")
    ap.add_argument("--browser")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    root = Path(args.root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    assert not any(root.iterdir()), "ROOT must be an empty folder"
    out = root / "evidence"
    out.mkdir()
    OUT[0] = out
    gk_home = root / "home-gatekeeper"
    gk_home.mkdir()
    ENV = dict(BASE_ENV, HOME=str(gk_home))   # the gatekeeper's own processes: a fresh HOME
    facts = {"model": args.model, "started": time.strftime("%Y-%m-%d %H:%M:%S %Z")}
    errors = []
    code = 1
    try:
        subprocess.run([PY, "-c", SETUP, str(root)], env=ENV, cwd=str(REPO), check=True)
        laptop, shared, key = root / "laptop", root / "shared", root / "owner" / "owner.key"
        project = root / "project"
        (project / "src").mkdir(parents=True)
        (project / "README.md").write_text("# Clipboard\n\nA weekend team's app that saves what you copy.\n")
        (project / "src" / "clipboard.py").write_text("print('clipboard')\n")
        gitenv = dict(ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        for a in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
            subprocess.run(["git", "-C", str(project)] + a, check=True, capture_output=True, env=gitenv)
        up_args = [PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", "laptop-helper", "--every", "1"]
        up = start(up_args, ENV, "gatekeeper up", stdout=subprocess.DEVNULL, stderr=open(root / "up.log", "w"))
        port = free_port()
        server_env = dict(ENV, RELATE_SWITCHES_ON="research")
        server = start([PY, "-u", "-m", "gatekeeper.pageserver", str(laptop), "--port", str(port), "--person", "jonathan", "--project", str(project)],
                       server_env, "page server on port %d" % port, stdout=open(root / "pageserver.log", "w"), stderr=subprocess.STDOUT)
        until(lambda: "listening on" in (root / "pageserver.log").read_text(), "the page server's listening line")
        until(lambda: (laptop / "gatekeeper.sock").exists(), "up's socket")
        check(port != 8770, "the page server is on port %d (never 8770), research switched on by RELATE_SWITCHES_ON" % port)
        api = lambda path: call(port, "GET", path)[1]
        check(api("/api/switches").get("research") is True, "/api/switches: research is on for this page server")

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=pick_browser(args.browser))
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, timezone_id="America/Los_Angeles")
            page = ctx.new_page()
            PAGE[0] = page
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            cdp = ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                "protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True,
                "isUserVerified": True, "automaticPresenceSimulation": True}})
            base = "http://localhost:%d/" % port
            go = lambda h: page.goto(base + h)

            def fill_first_version():
                go("#/new")
                page.wait_for_selector('[data-f="name"]')
                page.fill('[data-f="name"]', "Clipboard")
                page.fill('[data-f="sentence"]', "An app saves everything you copy, so you can paste it again later")
                page.fill('[data-f="product"]', "Everything you copy on your iPhone is saved in one app. The app watches the clipboard and tells you each time it saves a copy; you sign in so your copies follow you to your laptop.")
                for i, n in enumerate(["Pins", "Keyboard row", "Background saver"], 1):
                    page.click('[data-nw="add"]')
                    page.fill('[data-f="at:%d"]' % i, n)
                page.click('[data-nw="review"]')
                page.wait_for_selector('[data-nw="sign"]')

            # ---- setup: the passkey through the page, then a first version ----
            say("-- setup: the passkey and a first version, through the page")
            fill_first_version()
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
            stop(up, "(up reads slips when it starts; started again)")
            up = start(up_args, ENV, "gatekeeper up", stdout=subprocess.DEVNULL, stderr=open(root / "up2.log", "w"))
            until(lambda: up.poll() is None and (laptop / "gatekeeper.sock").exists(), "up's socket")
            time.sleep(3)
            go("#/event")
            page.wait_for_selector('[data-ev="start-edit"]')
            fill_first_version()
            page.click('[data-nw="sign"]')
            until(lambda: page.evaluate("location.hash") == "#/graph", "the Graph after signing; the foot says: " + page.inner_text(".np-f"))
            v1 = until(lambda: api("/api/changes")["changes"], "the first change on /api/changes")[0]
            check(v1["signer"] == "jonathan", "version 1 (Clipboard; Pins, Keyboard row, Background saver) is signed by jonathan through the page: %s" % v1["id"])
            parts = {p["title"]: p["id"] for p in (api("/api/event") or {}).get("parts", [])}
            facts["version_1"] = v1["id"]
            facts["parts"] = parts
            say("parts of version 1: %s" % parts)

            # ---- part 1 ----
            if args.part in ("1", "both"):
                PART[0] = "part 1"
                note = part1(args, root, out, laptop, project, ENV, port, api, page, go, facts, v1, parts)
            # ---- part 2 ----
            if args.part in ("2", "both"):
                PART[0] = "part 2"
                part2(args, root, out, laptop, project, ENV, port, api, page, go, facts)
            browser.close()
        say("console errors on the page: %d" % len(errors))
        for e in errors[:8]:
            say("   " + e[:200])
        facts["console_errors"] = errors
        code = 0 if all(ok for _, ok, _ in RESULTS) else 1
    except BaseException as e:
        say("FAIL: the run stopped: %s: %s" % (type(e).__name__, str(e)[:400]))
        RESULTS.append((PART[0], False, "the run stopped: %s" % str(e)[:200]))
        shot("fail-stopped")
        code = 1
    finally:
        stop_all()
        facts["finished"] = time.strftime("%Y-%m-%d %H:%M:%S %Z")
        jdump(out / "facts.json", facts)
        write_summary(out, args, facts)
        (out / "transcript.txt").write_text("\n".join(TRANSCRIPT) + "\n")
    return code


# --------------------------------------------------------------------------------------------- part 1

def graph_rows(laptop, cypher, **params):
    """Rows of a read-only Cypher query on the copy's graph, in the repo's Python (so it needs no lock)."""
    code = ("import sys, json\nfrom gatekeeper import sorting\nfrom gatekeeper.pagedata import ReadOnlyConnection\n"
            "c = ReadOnlyConnection(sys.argv[1] + '/graph')\n"
            "try:\n    print(json.dumps(sorting.run(c, sys.argv[2], json.loads(sys.argv[3])), default=str))\nfinally:\n    c.close()\n")
    r = subprocess.run([PY, "-c", code, str(laptop), cypher, json.dumps(params)], env=dict(BASE_ENV, HOME=str(laptop.parent / "home-gatekeeper")),
                       cwd=str(REPO), capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {"error": r.stderr[-400:]}


def part1(args, root, out, laptop, project, ENV, port, api, page, go, facts, v1, parts):
    from gatekeeper import hooks
    say("-- part 1: the note and the citation")
    p1 = facts["part1"] = {}
    inst = subprocess.run([PY, "-m", "gatekeeper.hooks", "install", str(project), "--copy", str(laptop), "--person", "jonathan", "--mode", "tell"],
                          capture_output=True, text=True, env=ENV, cwd=str(REPO))
    say("hooks install: " + norm(inst.stdout)[:200].replace(str(root), "ROOT"))
    check(inst.returncode == 0, "the hooks are installed in tell mode in the project folder")
    prompt = ("Save this for the team as a research note, linked to whichever part of our plan it supports or argues against: "
              + THREAD)
    p1["prompt"] = prompt
    (out / "helper-prompt.txt").write_text(prompt + "\n")
    session = str(uuid.uuid4())
    agent = hooks.agent_item_id("laptop", session)
    p1["session"], p1["agent"] = session, agent
    if args.stand_in_note:
        say("(stand-in: a person runs the note command; no model use)")
        r = subprocess.run([PY, "-m", "gatekeeper.hooks", "note", "--copy", str(laptop), "--person", "jonathan", "--title", "Background copies are missed",
                            "--summary", "31 of 40 copies were missed; 9 were saved.", "--address", "https://example.org/thread-1",
                            "--supports", parts["Keyboard row"], "--contradicts", parts["Background saver"]],
                           capture_output=True, text=True, env=ENV, cwd=str(REPO))
        say(norm(r.stdout + r.stderr)[:300])
        stdout, p1["cost_usd"] = "", None
    else:
        cmd = ["claude", "-p", prompt, "--model", args.model, "--max-turns", "20", "--session-id", session,
               "--output-format", "stream-json", "--verbose", "--include-hook-events", "--no-session-persistence",
               "--setting-sources", "local", "--tools", "Write,Bash",
               "--allowedTools", "Write", "Bash(*gatekeeper.hooks note*)", "Bash(*gatekeeper.hooks claim*)",
               "--disable-slash-commands"]
        t0 = time.time()
        say("starting one real Claude Code helper (%s) in the project folder, session %s" % (args.model, session))
        try:
            run = subprocess.run(cmd, cwd=str(project), env=dict(BASE_ENV), capture_output=True, text=True, timeout=600)
            stdout, stderr, rc = run.stdout, run.stderr, run.returncode
        except subprocess.TimeoutExpired as e:
            stdout, stderr, rc = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), "timed out after 600 seconds", -1
        p1["seconds"] = round(time.time() - t0, 1)
        p1["exit_code"] = rc
        (out / "helper-transcript.jsonl").write_text(stdout)
        if stderr.strip():
            (out / "helper-stderr.txt").write_text(stderr)
        events = events_of(stdout)
        result = next((e for e in events if e.get("type") == "result"), {})
        p1["cost_usd"] = result.get("total_cost_usd")
        p1["final_reply"] = (result.get("result") or "").strip()
        calls = tool_calls(events)
        res = tool_results(events)
        p1["tool_calls"] = [{"tool": n, "input": (i.get("command") or i.get("file_path") or json.dumps(i))[:600], "result": (res.get(t) or "")[:500]} for n, i, t in calls]
        notes_cmds = [c for c in p1["tool_calls"] if c["tool"] == "Bash" and "gatekeeper.hooks note" in c["input"]]
        p1["note_commands"] = notes_cmds
        texts = [t for ev in events for t in hook_texts(ev)]
        statement = sorted({ln.strip() for t in texts for ln in t.splitlines() if "research note" in ln})
        p1["statement_lines"] = statement
        # the command must come from the hooks' statement alone: the prompt never names it, and the project folder
        # holds no file that does (README.md and src/clipboard.py only)
        reads = [c for c in p1["tool_calls"] if c["tool"] in ("Read", "Grep", "Glob")]
        p1["searched_files"] = reads
        check("note" not in prompt.split("research note")[-1].lower().replace("noted", "") or "gatekeeper" not in prompt, "the prompt never names the command (it says 'research note' once, as a person would)")
        check(bool(statement), "the hooks' session-start statement about research notes reached the helper's context: %s" % (statement[0][:160] if statement else "none"))
        check(bool(notes_cmds), "the helper ran the note command (%d call(s)); it found it from the statement alone (no file in the folder names it, searches/reads: %d)" % (len(notes_cmds), len(reads)))
        facts["part1"]["result_event_cost"] = p1["cost_usd"]
        (out / "helper-tool-calls.json").write_text(json.dumps(p1["tool_calls"], indent=2, ensure_ascii=False))
        (out / "helper-hook-texts.json").write_text(json.dumps(texts, indent=2, ensure_ascii=False))
        say("helper exit code %s in %ss; cost reported %s; final reply: %s" % (rc, p1["seconds"], p1["cost_usd"], norm(p1["final_reply"])[:300]))
    # ---- read the graph ----
    st, research = call(port, "GET", "/api/research")
    jdump(out / "api-research-after-note.json", research)
    notes = research.get("notes", [])
    note = notes[0] if notes else None
    p1["notes_count"] = len(notes)
    shot("research-screen") if False else None
    shown = subprocess.run([PY, "-m", "gatekeeper", "research", str(laptop), "--show-query"], env=ENV, cwd=str(REPO), capture_output=True, text=True)
    (out / "research-show-query-part1.txt").write_text(shown.stdout + shown.stderr)
    if not check(note is not None, "GET /api/research lists a research note (%d)" % len(notes)):
        return None
    p1["note"] = note
    by = note.get("added_by") or {}
    if args.stand_in_note:
        check(by.get("kind") == "person", "stand-in: the note is NOTED by a person: %s" % by)
    else:
        check(by.get("kind") == "helper" and by.get("id") == agent and by.get("person") == "jonathan" and by.get("tool") == "claude-code",
              "the note is NOTED by the helper's own Agent %s (answer says: %s), working for jonathan" % (agent, by))
    links = note.get("links") or []
    part_ids = set(parts.values())
    on_parts = [l for l in links if l.get("id") in part_ids]
    check(bool(on_parts), "the note has a stance link to a part of the plan: %s" % [(l["name"], l["stance"]) for l in links])
    sha = note.get("sha256") or ""
    saved_file = laptop / "sources" / (sha + ".txt")
    check(bool(sha) and note.get("saved") is True and saved_file.exists(),
          "its pasted text is saved on this laptop (sha256 %s, saved=%s, file there: %s)" % (sha[:12], note.get("saved"), saved_file.exists()))
    if sha and saved_file.exists():
        body = saved_file.read_text()
        p1["saved_text_has_thread"] = "31" in body and "app" in body
        say("saved text starts: " + norm(body)[:200])
    # the Research screen
    go("#/research")
    page.wait_for_selector(".rs-card, .rs-note, [class*=rs-]", timeout=20000)
    time.sleep(1.5)
    shot("research-screen-part1", full=True)
    # ---- the person's change citing it ----
    say("-- part 1, step 4: a person's change citing the note, in New change")
    try:
        go("#/new")
        page.wait_for_selector('[data-nw="based"]', timeout=20000)
        shot("new-change-based-on", full=True)
        picker = norm(page.inner_text(".main"))
        say("New change shows: " + picker[:500])
        # the change: drop Background saver, tick the note, confirm
        drop_saver = page.locator('[data-nw="drop"][data-id]')
        n_drop = drop_saver.count()
        say("drop buttons on the screen: %d" % n_drop)
        target = parts.get("Background saver")
        page.locator('[data-nw="drop"][data-id="%s"]' % target).click()
        page.fill('[data-f="sentence"]', "Drop the Background saver: copies are missed, so paste from the keyboard")
        page.fill('[data-f="reason"]', "A research note says 31 of 40 copies were missed and only 9 were saved.")
        page.fill('[data-f="dw:%s"]' % target, "Nobody asked for a saver; the thread asked for the keyboard row and a list on the laptop.")
        page.click('[data-nw="based"][data-id="%s"]' % note["id"])
        check(page.locator('[data-nw="based"][data-id="%s"]' % note["id"]).get_attribute("aria-checked") == "true", "the note is ticked under Based on in New change")
        page.click('[data-nw="review"]')
        page.wait_for_selector('[data-nw="sign"]')
        review = norm(page.inner_text(".main"))
        p1["review_text"] = review[:900]
        statement = None
        try:
            statement = json.loads(page.inner_text(".nw-code, .ev-code"))
        except Exception:
            pass
        check(note["title"] in review and "Based on" in review, "the review shows the cited note's title under Based on")
        shot("new-change-review", full=True)
        page.click('[data-nw="sign"]')
        until(lambda: len(api("/api/changes")["changes"]) >= 2, "the second change on /api/changes", 40)
        changes = api("/api/changes")["changes"]
        jdump(out / "api-changes.json", changes)
        v2 = [c for c in changes if c["id"] != v1["id"]][0] if len(changes) == 2 else sorted(changes, key=lambda c: c.get("at", ""))[-1]
        p1["change_id"] = v2["id"]
        st, detail = call(port, "GET", "/api/changes/" + v2["id"])
        jdump(out / "api-change-detail.json", detail)
        based = detail.get("based_on") or []
        check(any(b.get("id") == note["id"] for b in based), "/api/changes/<id> carries based_on with the note: %s" % [b.get("title") for b in based])
        rows = graph_rows(laptop, "MATCH (v:Version {id: $v})-[:BASED_ON]->(n:ResearchNote) RETURN v.id AS version, n.id AS note, n.title AS title", v=v2["id"])
        jdump(out / "graph-based-on.json", rows)
        check(isinstance(rows, list) and any(r.get("note") == note["id"] for r in rows), "the new version has the BASED_ON link to the note in the graph: %s" % json.dumps(rows)[:200])
        go("#/change/" + v2["id"])
        page.wait_for_selector(".ch-based", timeout=20000)
        page.evaluate("() => document.querySelector('.ch-based').scrollIntoView({block: 'center'})")
        time.sleep(0.5)
        shot("change-based-on")
        say("change page 'Based on': " + norm(page.locator(".ch-based").first.inner_text())[:300])
        st, research2 = call(port, "GET", "/api/research")
        jdump(out / "api-research-after-change.json", research2)
        again = [n for n in research2.get("notes", []) if n["id"] == note["id"]]
        check(bool(again and again[0].get("cited_by")), "/api/research now shows the note cited by the signed change: %s" % (again[0].get("cited_by") if again else None))
        flags = again[0].get("flags") if again else None
        say("flags on the note: %s" % flags)
        go("#/research")
        time.sleep(1.5)
        shot("research-screen-after-change", full=True)
    except Exception as e:
        check(False, "part 1 step 4 stopped: %s: %s" % (type(e).__name__, str(e)[:300]))
    return note


# --------------------------------------------------------------------------------------------- part 2

LINES = [("Relate and connected context", "30", "mixed"), ("Functionality and completeness", "25", "checkable"),
         ("Usefulness", "20", "judgment"), ("Documentation and reproducibility", "15", "checkable"), ("Creativity", "10", "judgment")]


def part2(args, root, out, laptop, project, ENV, port, api, page, go, facts):
    say("-- part 2: the event with line kinds, then one small real crew run")
    p2 = facts["part2"] = {}
    ev_dir = REPO / "demo" / "event"
    rules_name, over_name = "relate-rules-2026-11-27.txt", "relate-overview-2026-11-27.txt"
    rules, overview = (ev_dir / rules_name).read_text(encoding="utf-8"), (ev_dir / over_name).read_text(encoding="utf-8")
    readme = (ev_dir / "README.md").read_text(encoding="utf-8")
    date = re.search(r"read on (\d{4}-\d\d-\d\d)", readme).group(1)
    addr = {}
    for name in (rules_name, over_name):
        row = [l for l in readme.splitlines() if l.startswith("| `%s`" % name)][0]
        addr[name] = re.search(r"\| (https://[^ |]+) \|", row).group(1)
    line_of = lambda start: next(l.strip() for l in rules.splitlines() if l.strip().startswith(start))
    texts = [line_of(n) for n, _, _ in LINES]
    boxes = [l.strip() for l in overview.splitlines() if l.strip().startswith("☐")]
    try:
        go("#/event")
        page.wait_for_selector('[data-ev="start-edit"]')
        page.click('[data-ev="start-edit"]')
        page.wait_for_selector('[data-f="paste:a"]')
        page.fill('[data-f="paste:a"]', rules)
        page.fill('[data-f="address:a"]', addr[rules_name])
        page.fill('[data-f="read:a"]', date)
        page.fill('[data-f="name"]', "Relate by Neo4j Hackathon")
        page.fill('[data-f="words"]', "Dec 11, 2026 @ 6:00pm PST")
        page.click('[data-ev="src-add"]')
        page.wait_for_selector('[data-f="paste:b"]')
        page.fill('[data-f="paste:b"]', overview)
        page.fill('[data-f="address:b"]', addr[over_name])
        page.fill('[data-f="read:b"]', date)
        for _ in LINES:
            page.click('[data-ev="ln-add"]')
        for i, ((n, pts, kind), words) in enumerate(zip(LINES, texts)):
            page.locator('[data-f^="lwords:"]').nth(i).fill(words)
            page.locator('[data-f^="lname:"]').nth(i).fill(n)
            page.locator('[data-f^="lpoints:"]').nth(i).fill(pts)
            page.locator('.ev-ed').nth(i).locator('[data-ev="ln-kind"][data-kind="%s"]' % kind).click()
        for _ in boxes:
            page.click('[data-ev="it-add"]')
        for i, raw in enumerate(boxes):
            page.locator('[data-f^="iwords:"]').nth(i).fill(raw)
            page.locator('[data-f^="isource:"]').nth(i).select_option("b")
        check(page.locator(".ev-ed .ev-warn").count() == 0, "five scoring lines and %d required items copied from the two pages show no warning" % len(boxes))
        shot("event-editor-kinds", full=True)
        page.click('[data-ev="ed-review"]')
        page.wait_for_selector('[data-ev="ed-sign"]')
        statement = json.loads(page.inner_text(".ev-code"))
        p2["event_statement_line_kinds"] = statement.get("line_kinds")
        page.click('[data-ev="ed-sign"]')
        e = until(lambda: (lambda x: x if x["event"] and len(x["lines"]) == 5 else None)(api("/api/event")), "the signed event on /api/event", 40)
        jdump(out / "api-event.json", e)
        got = e.get("line_kinds") or {}
        by_name = {l["name"]: got.get(l["id"]) for l in e["lines"]}
        want = {n: k for n, _, k in LINES}
        check(by_name == want, "the signed event carries the line kinds: %s" % by_name)
        p2["lines"] = {l["name"]: l["id"] for l in e["lines"]}
    except Exception as ex:
        check(False, "part 2 step 'sign the event' stopped: %s: %s" % (type(ex).__name__, str(ex)[:300]))
        return
    if args.skip_crew:
        say("(--skip-crew: the crew run is skipped)")
        return
    # ---- the crew run ----
    cmd = [PY, "-m", "gatekeeper", "crew", str(laptop), "--person", "jonathan", "--minutes", str(args.crew_minutes), "--cap-usd", str(args.crew_cap_usd),
           "--rounds", str(args.crew_rounds), "--model", args.model, "--project", str(project)]
    say("crew: " + " ".join(c.replace(str(root), "ROOT") for c in cmd[2:]))
    p2["command"] = " ".join(c.replace(str(root), "ROOT") for c in cmd[2:])
    log = open(out / "crew-runner-output.txt", "w")
    t0 = time.time()
    crew_env = dict(BASE_ENV)   # the runner starts `claude` calls, which need this account's own login (the real HOME)
    crew = start(cmd, crew_env, "crew runner", stdout=log, stderr=subprocess.STDOUT)
    limit = args.crew_minutes * 60 + 300 + 240   # the time box, the editor's own limit and some slack
    try:
        crew.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        say("FAIL: the crew runner did not end by itself in %d seconds; stopping it by its process id" % limit)
        check(False, "the crew runner ended within its time box plus the editor's limit (%ds)" % limit)
        stop(crew, "(crew runner)")
    log.close()
    p2["seconds"] = round(time.time() - t0, 1)
    p2["exit_code"] = crew.returncode
    say("crew runner ended with exit code %s after %ss" % (crew.returncode, p2["seconds"]))
    status = subprocess.run([PY, "-m", "gatekeeper", "crew", str(laptop), "--status"], env=ENV, cwd=str(REPO), capture_output=True, text=True)
    (out / "crew-status.txt").write_text(status.stdout + status.stderr)
    runs = sorted(glob.glob(str(root / "crew" / "*" / "state.json")), key=os.path.getmtime)
    check(bool(runs), "the crew wrote a run folder with state.json")
    if not runs:
        return
    rdir = Path(runs[-1]).parent
    p2["run_dir"] = rdir.name
    copy_run_files(rdir, out / "crew-run", root)
    state = json.loads((rdir / "state.json").read_text())
    p2["state"] = state
    st, research = call(port, "GET", "/api/research")
    jdump(out / "api-research-after-crew.json", research)
    shown = subprocess.run([PY, "-m", "gatekeeper", "research", str(laptop), "--show-query"], env=ENV, cwd=str(REPO), capture_output=True, text=True)
    (out / "research-show-query-after-crew.txt").write_text(shown.stdout + shown.stderr)
    for s in glob.glob(str(root / "crew" / "runner-*.log")):
        (out / "crew-run" / os.path.basename(s)).write_text(Path(s).read_text())
    go("#/research")
    time.sleep(3)
    shot("research-screen-after-crew", full=True)
    try:
        page.locator(".rs-crew").first.scroll_into_view_if_needed()
    except Exception:
        pass


def copy_run_files(rdir, dest, root):
    """The run's state, report, each job's transcripts, prompts and hooks state, the editor's input, copied for the evidence."""
    import shutil
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("state.json", "report.json"):
        if (rdir / name).exists():
            shutil.copy(rdir / name, dest / name)
    for job in sorted(p for p in rdir.iterdir() if p.is_dir()):
        d = dest / job.name
        d.mkdir(exist_ok=True)
        for sub in ("transcripts", "prompts", "arguments"):
            if (job / sub).is_dir():
                shutil.copytree(job / sub, d / sub, dirs_exist_ok=True)
        for f in ("input.json", "report.json"):
            if (job / f).exists():
                shutil.copy(job / f, d / f)
        hs = job / ".claude" / "relate-hooks"
        listing = sorted(str(p.relative_to(job)) for p in (job / ".claude").rglob("*")) if (job / ".claude").is_dir() else []
        (d / "hooks-state-listing.txt").write_text("\n".join(listing) + "\n")
        if hs.is_dir():
            shutil.copytree(hs, d / "relate-hooks", dirs_exist_ok=True)
        if (job / ".claude" / "settings.local.json").exists():
            shutil.copy(job / ".claude" / "settings.local.json", d / "settings.local.json")


# --------------------------------------------------------------------------------------------- summary

def write_summary(out, args, facts):
    lines = ["# Research notes and crew: real check", "",
             f"Model: {args.model}. Started {facts.get('started')}, finished {facts.get('finished')}.",
             f"Commit tested: {subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO, capture_output=True, text=True).stdout.strip()}.", "",
             "## Steps (pass or fail)", ""]
    part = None
    for p, ok, what in RESULTS:
        if p != part:
            lines += ["", f"### {p}", ""]
            part = p
        lines.append(f"- {'PASS' if ok else 'FAIL'}: {what}")
    p1 = facts.get("part1") or {}
    if p1:
        lines += ["", "## Part 1 facts", "", f"- Prompt, word for word: {p1.get('prompt')!r}",
                  f"- Helper: exit code {p1.get('exit_code')}, {p1.get('seconds')} seconds, cost reported by Claude Code {p1.get('cost_usd')}.",
                  f"- Final reply: {norm(p1.get('final_reply') or '')[:400]!r}"]
        for c in p1.get("tool_calls", []):
            lines.append(f"- tool call {c['tool']}: {c['input'][:260]!r} -> {norm(c['result'])[:200]!r}")
    p2 = facts.get("part2") or {}
    if p2:
        lines += ["", "## Part 2 facts", "", f"- Command: {p2.get('command')}", f"- Runner exit code {p2.get('exit_code')} after {p2.get('seconds')} seconds; run folder {p2.get('run_dir')}."]
    (out / "summary.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
