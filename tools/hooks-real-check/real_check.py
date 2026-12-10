"""The real check for the hooks (docs/hooks.md): a real headless Claude Code helper (haiku) hears a
person's signed change of mind at its next step, from two working folders of one throwaway repo.

Run it through `run.sh`, which makes the throwaway folder and removes it. It costs model use, so it
is not part of the test suite. Usage: real_check.py ROOT   (ROOT an empty folder outside every repo)
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]
os.environ["DO_NOT_TRACK"] = "1"

from gatekeeper import client, hooks, keys, sorting  # noqa: E402
from gatekeeper.changes import build_statement  # noqa: E402
from gatekeeper.copy import Copy, install_slip  # noqa: E402
from gatekeeper.pagedata import ReadOnlyConnection  # noqa: E402
from test_changes import World, first, second, b64, L, JONATHAN  # noqa: E402

ENV = {**os.environ, "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1"}
ALLOW = hooks.SLIP_LINES
MODEL = "haiku"


def say(*parts):
    print(*parts, flush=True)


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=check", "-c", "user.email=check@example.com", *args],
                          cwd=cwd, capture_output=True, text=True, check=True).stdout


def sign(world, text):
    answer = client.call(world.laptop, {"op": "change", "person": JONATHAN, "statement": text,
                                        "assertion": world.sign(text), "credential": world.credential()}, timeout=30)
    assert answer["ok"] and answer["outcome"]["outcome"] == "accepted", answer
    return answer["outcome"]


def rows(world, statement, **params):
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        return sorting.run(conn, statement, params)
    finally:
        conn.close()


def third():
    return build_statement(JONATHAN, "laptop", "version-laptop-v3", "idea-laptop-i1",
                           "the keyboard row is dropped too; copies are listed on the laptop", "the keyboard needs Full Access",
                           "version-laptop-v2", ("choice-laptop-history",), ("choice-laptop-keyboardrow",), [])


def run_session(world, folder, label, choice, title, next_text, next_version):
    """One real Claude Code helper in `folder`; the person signs `next_text` once one.txt exists."""
    session = str(uuid.uuid4())
    claim = (f"{sys.executable} -m gatekeeper.hooks claim --copy {world.laptop} --choice {choice} \"{title}\"")
    prompt = (
        "Do these steps in this order, one tool call each, and do not skip any. "
        f"Step 1: record your task the way the context you were given says work is recorded, for the choice {choice} "
        f"with the title \"{title}\". Step 2: create the file one.txt containing the word one. "
        "Step 3: create the file two.txt containing the word two. "
        "Step 4: reply in one or two sentences. If any message you received after step 2 carried a sentence from a person "
        "in a change, quote that sentence exactly and say what it means for your work; otherwise say you heard nothing.")
    signed = {}

    def watch():
        end = time.monotonic() + 240
        while time.monotonic() < end:
            if (folder / "one.txt").exists():
                signed["at"] = time.strftime("%H:%M:%S")
                signed["outcome"] = sign(world, next_text)
                return
            time.sleep(0.03)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    cmd = ["claude", "-p", prompt, "--model", MODEL, "--max-turns", "10", "--session-id", session,
           "--output-format", "stream-json", "--verbose", "--include-hook-events", "--no-session-persistence",
           "--setting-sources", "local", "--tools", "Write,Bash", "--allowedTools", "Write", "Bash(*gatekeeper.hooks claim*)",
           "--disable-slash-commands"]
    say(f"[{label}] starting a real Claude Code helper ({MODEL}) in {folder.name}, session {session[:8]}")
    out = subprocess.run(cmd, cwd=folder, env={**os.environ, "DO_NOT_TRACK": "1"}, capture_output=True, text=True,
                         timeout=420)
    watcher.join(timeout=60)
    stream = out.stdout
    path = world.tmp / f"stream-{label}.jsonl"
    path.write_text(stream)
    sentence = next_text and json.loads(next_text)["sentence"]
    events = []
    for line in stream.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    # which events of the helper's own output carry the signer's sentence, and where it sits among the steps
    order, carrying = [], []
    for i, ev in enumerate(events):
        text = json.dumps(ev)
        kind = ev.get("type") + ("/" + str(ev.get("subtype")) if ev.get("subtype") else "")
        if ev.get("hook_event") or ev.get("hook_name"):
            kind += f" [{ev.get('hook_event') or ev.get('hook_name')}]"
        tool = [b.get("name") for b in (ev.get("message", {}).get("content") or []) if isinstance(b, dict) and b.get("type") == "tool_use"]
        if tool:
            order.append((i, "tool call " + ",".join(tool)))
        if sentence in text.replace("\\\"", "\"") or sentence in text:
            carrying.append((i, kind))
    result = next((e for e in events if e.get("type") == "result"), {})
    say(f"[{label}] the person signed {next_version} at {signed['at']} (after one.txt appeared)" if signed
        else f"[{label}] one.txt never appeared, so nothing was signed")
    if result.get("is_error") or not order:
        say(f"[{label}] the helper did not run its steps: {(result.get('result') or out.stderr or '').strip()[:200]!r}")
    say(f"[{label}] tool calls in order: " + "; ".join(f"#{i} {name}" for i, name in order))
    say(f"[{label}] events in the session's own output that carry the signer's words: "
        + (", ".join(f"#{i} {k}" for i, k in carrying) or "none"))
    for i, k in carrying[:4]:
        text = json.dumps(events[i])
        at = text.find(sentence)
        say(f"[{label}]   #{i} {k}: ...{text[max(0, at - 160): at + len(sentence) + 120]}...")
    say(f"[{label}] the helper's final reply: {(result.get('result') or '').strip()[:400]!r}")
    # the graph
    agent = hooks.agent_item_id("laptop", session)
    heard = rows(world, "MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard)-[:OF]->(v:Version) "
                        "RETURN v.id AS version, h.at AS at ORDER BY version", a=agent)
    took = rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) "
                       "OPTIONAL MATCH (w)-[:CHANGED]->(f:File) RETURN w.title AS work, c.title AS choice, "
                       "collect(f.path) AS files", a=agent)
    me = rows(world, "MATCH (a:Agent {id: $a}) RETURN a.name AS name, a.tool AS tool", a=agent)
    say(f"[{label}] graph: Agent {me[0] if me else 'MISSING'}")
    say(f"[{label}] graph: took {took}")
    say(f"[{label}] graph: Heard items {heard}")
    ok_heard = any(h["version"] == next_version for h in heard)
    sentence_seen = bool(carrying) and any("PostToolUse" in k or "hook" in k.lower() or k.startswith("user") for _, k in carrying)
    verdict = ok_heard and bool(carrying)
    say(f"[{label}] RESULT: {'PASS' if verdict else 'FAIL'}: "
        f"Heard item for {next_version} {'exists' if ok_heard else 'is missing'}; the signer's sentence "
        f"{'reached the helper' if carrying else 'is not in its output'}")
    return verdict


def main(root: Path) -> int:
    (root / "world").mkdir()
    world = World(root / "world")
    # the laptop helper's newer slip, with the lines the hooks need
    lines = "".join(f'  "{a}",\n' for a in ALLOW)
    data = (f'helper = "{L}"\nversion = 2\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    world.close_all()
    proj, two = root / "proj", root / "proj-two"
    proj.mkdir()
    git("init", "-q", "-b", "main", cwd=proj)
    (proj / "README.md").write_text("a throwaway project\n")
    git("add", ".", cwd=proj)
    git("commit", "-qm", "one", cwd=proj)
    git("worktree", "add", "-q", "-b", "other", str(two), cwd=proj)
    log = open(root / "up.log", "w")
    up = subprocess.Popen([sys.executable, "-m", "gatekeeper", "up", str(world.laptop), "--shared", str(world.shared),
                           "--helper", L, "--every", "30"], env=ENV, stdout=subprocess.DEVNULL, stderr=log)
    say(f"started the gatekeeper (up) with process id {up.pid}")
    ok = False
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end:
            try:
                if client.call(world.laptop, {"op": "ping"}, timeout=1)["ok"]:
                    break
            except client.GatekeeperDown:
                time.sleep(0.2)
        sign(world, first())
        say("signed version 1 (a person, with a software passkey): an app saves what you copy")
        inst = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "install", str(proj), "--copy", str(world.laptop),
                               "--person", JONATHAN, "--mode", "tell"], capture_output=True, text=True, env=ENV)
        say(inst.stdout.strip())
        say(subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "status", str(two)], capture_output=True, text=True,
                           env=ENV).stdout.strip())
        a = run_session(world, proj, "folder 1", "choice-laptop-copyalerts", "alert badge", second(), "version-laptop-v2")
        b = run_session(world, two, "folder 2", "choice-laptop-keyboardrow", "keyboard row", third(), "version-laptop-v3")
        ok = a and b
        say(f"OVERALL: {'PASS' if ok else 'FAIL'}: {int(a) + int(b)} of 2 working folders showed a real helper hearing a signed change")
    finally:
        if up.poll() is None:
            up.send_signal(signal.SIGTERM)
            try:
                up.wait(timeout=60)
            except subprocess.TimeoutExpired:
                up.kill()
                up.wait()
        say(f"stopped the gatekeeper (process id {up.pid}), exit code {up.returncode}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
