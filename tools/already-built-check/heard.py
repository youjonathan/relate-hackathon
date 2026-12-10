"""What helpers hear from "Someone already built that": the design's story played with a real `up` and the real hooks,
and the text each hook adds saved as `heard.txt`.

Run from the repo root (a worktree is fine):
    .venv/bin/python tools/already-built-check/heard.py OUT_DIR

Emma's helper (on Laptop link) and Matthew's helper (on History) each work in a git folder of their own:
  (a) Emma's helper adds `sqlalchemy` to `requirements.txt` and creates `src/db.py`; Matthew's helper's next step;
  (b) Emma's helper edits `src/clipboard.py`, then Matthew's helper edits it; both next steps;
  (c) Matthew's helper adds `peewee`; both next steps;
  (d) two other helpers, on Background saver and Billing, write `src/background_saver.py` and `src/laptop_link.py`: both next steps.
Then the same story again on a second fresh copy with the switch `built` off. Each story gets a team copy in a temporary
folder (the parts and the two people written through the gatekeeper, a software passkey for each person), a real `up`
and the hooks (`hooks.run_hook`, the hook JSON as Claude Code sends it), with `HOME` a temporary folder,
`RELATE_NO_BROWSER=1`, `RELATE_HOOKS_SESSION` removed, and nothing under `~/.local/share/relate-hackathon/`,
`~/.config/relate-hackathon/` or port 8770 touched. Every `up` is stopped by its process number.

`OUT_DIR/heard.txt` holds each step as a heading line and then exactly the text the hook added (or "(nothing new)").
One line is printed for each check; the exit code is 1 when any check is false.
"""
import json, os, shutil, signal, subprocess, sys, tempfile, time, zlib
from pathlib import Path

REPO = Path(os.getcwd())
PY = str(REPO / ".venv" / "bin" / "python")
for _k in ("ANTHROPIC_API_KEY", "RELATE_ANTHROPIC_URL", "RELATE_HOME", "RELATE_CONFIG", "RELATE_HOOKS_SESSION",
           "CLAUDE_PROJECT_DIR", "RELATE_SWITCHES_ON"):
    os.environ.pop(_k, None)
os.environ.update(PYTHONPATH=str(REPO / "src"), DO_NOT_TRACK="1", RELATE_NO_BROWSER="1")
sys.path.insert(0, str(REPO / "src"))
children = []

PARTS = {"laptoplink": "Laptop link", "saver": "Background saver", "billing": "Billing", "history": "History"}
APP = "def main():\n    pass\n"

SETUP = r'''
import sys
from pathlib import Path
sys.path.insert(0, "tests")
from gatekeeper import hooks, keys, passkeys
from gatekeeper.copy import Copy, install_slip, store_helper_key
import test_changes as T
from test_research_notes import helper_slip_text
root = Path(sys.argv[1])
T.JONATHAN = "emma"
w = T.World(root)
data = helper_slip_text(T.L, "laptop", w.helper_keys[T.L][1], hooks.SLIP_LINES)
install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
matthew_pk = passkeys.SoftwarePasskey()
carrier, carrier_pub = keys.generate_keypair()
slip = ('helper = "matthew"\nversion = 1\nkey = "%s"\ncopy = "laptop"\npasskey = "%s"\ncredential = "%s"\norigin = "%s"\n'
        'allow = ["add Choice (text, title)"]\n' % (T.b64(carrier_pub), passkeys.b64u_encode(matthew_pk.public_key_spki_der),
                                                    passkeys.b64u_encode(matthew_pk.credential_id), T.ORIGIN)).encode()
install_slip(Copy.open(w.laptop), slip, keys.sign(w.owner, slip))
store_helper_key(Copy.open(w.laptop), "matthew", carrier)
gk = w.open(w.laptop)
V1 = "version-laptop-v1"
ids = {k: "choice-laptop-" + k for k in PARTS_LIST}
one = T.first(V1, "idea-laptop-i1", "copies follow you to your laptop", "the first plan", "emma",
              adds=[(ids["laptoplink"], V1, "Laptop link"), (ids["saver"], V1, "Background saver"), (ids["billing"], V1, "Billing")])
two = T.second("version-laptop-v2", "History is added to the plan.", "people want to see earlier copies", goes=(),
               stays=(ids["laptoplink"], ids["saver"], ids["billing"]),
               adds=[(ids["history"], "version-laptop-v2", "History")], person="matthew")
assert w.submit(gk, one, person="emma").outcome == "accepted"
assert w.submit(gk, two, person="matthew", assertion=w.sign(two, matthew_pk), credential=w.credential(matthew_pk)).outcome == "accepted"
w.close_all()
print(T.L)
'''.replace("PARTS_LIST", repr(list(PARTS)))


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def graph(copy, statement):
    from gatekeeper import sorting
    from gatekeeper.pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy) / "graph")
    try:
        return sorting.run(conn, statement, {})
    finally:
        conn.close()


class Helper:
    """One Claude Code session in its own git folder, driven with hook JSON the way Claude Code sends it."""

    def __init__(self, laptop, top, name, person, part):
        from gatekeeper import hooks
        self.hooks, self.laptop, self.person, self.part, self.name = hooks, laptop, person, part, name
        self.folder = top / name
        (self.folder / "src").mkdir(parents=True)
        git("init", "-q", "-b", "main", cwd=self.folder)
        for rel, text in {"src/clipboard.py": APP, "requirements.txt": "flask\n"}.items():
            (self.folder / rel).write_text(text)
        git("add", ".", cwd=self.folder)
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "one", cwd=self.folder)
        self.session = f"{zlib.crc32(name.encode()):08x}-aaaa-bbbb-cccc-222222222222"
        self.agent_name = f"{name} {self.session[:8]}"

    def run(self, event, extra=None):
        data = {"session_id": self.session, "cwd": str(self.folder), "hook_event_name": event, **(extra or {})}
        out = self.hooks.run_hook(self.laptop, "tell", self.person, json.dumps(data))
        return None if out is None else out["hookSpecificOutput"]["additionalContext"]

    def begin(self):
        text = self.run("SessionStart", {"source": "startup"})
        done = self.hooks.claim(self.laptop, "choice-laptop-" + self.part, "the task", folder=self.folder, session=self.session)
        assert done and "accepted" in done[0], done
        return text

    def prompt(self):
        return self.run("UserPromptSubmit", {"prompt": "go on"})

    def edit(self, rel, old, new):
        path = self.folder / rel
        path.write_text(path.read_text().replace(old, new, 1))
        return self.run("PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": str(path), "old_string": old,
                                                                                "new_string": new}, "tool_response": {}})

    def create(self, rel, text):
        path = self.folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return self.run("PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": text},
                                        "tool_response": {"type": "create", "originalFile": None}})


def story(tmp, switch_on):
    """Plays the story on a fresh copy; returns the steps `[(heading, text or None)]` and the names of the
    Dependency items in the graph at the end."""
    from gatekeeper import client
    world = tmp / "world"
    world.mkdir()
    helper = subprocess.run([PY, "-c", SETUP, str(world)], cwd=str(REPO), check=True, capture_output=True,
                            text=True).stdout.split()[-1]
    laptop, shared = world / "laptop", world / "shared"
    if switch_on:
        os.environ["RELATE_SWITCHES_ON"] = "built"
    else:
        os.environ.pop("RELATE_SWITCHES_ON", None)
    up = subprocess.Popen([PY, "-m", "gatekeeper", "up", str(laptop), "--shared", str(shared), "--helper", helper,
                           "--every", "30"], stdout=subprocess.DEVNULL, stderr=open(tmp / "up.log", "w"))
    children.append(up)
    print(f"started up, process {up.pid}", flush=True)
    end = time.time() + 60
    while True:
        assert up.poll() is None, "up exited: " + (tmp / "up.log").read_text()
        try:
            if client.call(laptop, {"op": "ping"}, timeout=1)["ok"]:
                break
        except Exception:
            pass
        assert time.time() < end, "up did not answer"
        time.sleep(0.2)
    steps = []

    def note(heading, text):
        steps.append((heading, text))

    top = tmp / "folders"
    p = Helper(laptop, top, "emma-helper", "emma", "laptoplink")
    t = Helper(laptop, top, "matthew-helper", "matthew", "history")
    P, T = "Emma's helper", "Matthew's helper"
    note(f"{P}, at its start:", p.begin())
    note(f"{T}, at its start:", t.begin())
    note(f"{P}, its next step:", p.prompt())
    note(f"{T}, its next step:", t.prompt())
    # (a)
    note(f"{P}, after it added sqlalchemy:", p.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n"))
    note(f"{P}, after it created src/db.py:", p.create("src/db.py", "import sqlalchemy\n"))
    note(f"{T}, after {P} added sqlalchemy and created src/db.py:", t.prompt())
    note(f"{T}, its step after that:", t.prompt())
    # (b)
    note(f"{P}, after it edited src/clipboard.py:", p.edit("src/clipboard.py", "pass", "return 1"))
    note(f"{T}, after it edited src/clipboard.py, which {P} edited first:", t.edit("src/clipboard.py", "pass", "return 2"))
    note(f"{P}, its next step after {T} edited src/clipboard.py:", p.prompt())
    note(f"{T}, its next step after that:", t.prompt())
    # (c)
    note(f"{T}, after it added peewee:", t.edit("requirements.txt", "flask\n", "flask\npeewee\n"))
    note(f"{P}, after {T} added peewee:", p.prompt())
    note(f"{T}, its next step after adding peewee:", t.prompt())
    note(f"{P}, its step after that:", p.prompt())
    # (d)
    c = Helper(laptop, top, "saver-helper", "emma", "saver")
    d = Helper(laptop, top, "billing-helper", "matthew", "billing")
    C, D = "Emma's second helper (Background saver)", "Matthew's second helper (Billing)"
    note(f"{C}, at its start (new to the team):", c.begin())
    note(f"{D}, at its start (new to the team):", d.begin())
    note(f"{C}, after it created src/background_saver.py:", c.create("src/background_saver.py", "x = 1\n"))
    note(f"{D}, after it created src/laptop_link.py:", d.create("src/laptop_link.py", "y = 2\n"))
    note(f"{C}, its next step:", c.prompt())
    note(f"{D}, its next step:", d.prompt())
    deps = sorted(r["n"] for r in graph(laptop, "MATCH (d:Dependency) RETURN d.name AS n"))
    return steps, deps


def stop_all():
    for p in reversed(children):
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        print(f"stopped process {p.pid}", flush=True)
    children.clear()


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: heard.py OUT_DIR")
    out = Path(sys.argv[1]).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="already-built-heard-"))
    home = tmp / "home"
    home.mkdir()
    os.environ["HOME"], os.environ["CFFIXED_USER_HOME"] = str(home), str(home)
    sys.stdout.reconfigure(line_buffering=True)
    results, written = {}, []
    try:
        for label, on in (("switch on", True), ("switch off", False)):
            sub = tmp / label.replace(" ", "-")
            sub.mkdir()
            try:
                results[label] = story(sub, on)
            finally:
                stop_all()
            written.append(f"==== {label} ====\n")
            for heading, text in results[label][0]:
                written.append(f"{heading}\n{text if text else '(nothing new)'}\n\n")
        (out / "heard.txt").write_text("".join(written))
    finally:
        stop_all()
        shutil.rmtree(tmp, ignore_errors=True)

    on_steps = {h: t or "" for h, t in results["switch on"][0]}
    off_steps = results["switch off"][0]
    from gatekeeper import alreadybuilt
    P, T = "Emma's helper", "Matthew's helper"
    ok = []

    def check(what, value):
        print(("true:  " if value else "FALSE: ") + what)
        ok.append(bool(value))

    def at(start):
        [text] = [t for h, t in on_steps.items() if h.startswith(start)]
        return text
    a = at(f"{T}, after {P} added sqlalchemy")
    check("(a) Matthew's helper hears the heading", a.startswith(alreadybuilt.HEADING))
    check("(a) it hears sqlalchemy, a database library, added by Emma's helper for Laptop link",
          '"sqlalchemy", a database library, was added by Emma\'s helper "emma-helper' in a and "for Laptop link." in a)
    check("(a) it hears src/db.py was created by Emma's helper", '"src/db.py" was created by Emma\'s helper "emma-helper' in a)
    check("(a) it hears it once", at(f"{T}, its step after that") == "")
    check("(a) Emma's own edits told her nothing new", at(f"{P}, after it added") == "" and at(f"{P}, after it created") == "")
    b_t = at(f"{T}, after it edited src/clipboard.py")
    b_p = at(f"{P}, its next step after {T} edited")
    check("(b) Matthew's helper hears at once that Emma's helper changes src/clipboard.py too",
          'Your task, History, changes "src/clipboard.py", which Emma\'s helper "emma-helper' in b_t and "(for Laptop link) also changes" in b_t)
    check("(b) Emma's helper hears that Matthew's helper changes src/clipboard.py too",
          'Your task, Laptop link, changes "src/clipboard.py", which Matthew\'s helper "matthew-helper' in b_p and "(for History) also changes" in b_p)
    check("(b) Matthew's next step after that hears nothing new", at(f"{T}, its next step after that") == "")
    check("(b) Emma's own edit of src/clipboard.py told her nothing (nobody else had touched it)", at(f"{P}, after it edited") == "")
    c_t = at(f"{T}, after it added peewee")
    c_p = at(f"{P}, after {T} added peewee")
    for who, text, other in (("Matthew's helper", c_t, "Emma's helper"), ("Emma's helper", c_p, "Matthew's helper")):
        check(f"(c) {who} hears both added database things, names {other}, and that a person is asked",
              "both are about the database" in text and f'{other} "' in text
              and "A person on the team is asked whether they are the same thing." in text)
    check("(c) the two helpers are told it in one line each, with peewee and sqlalchemy named",
          '"peewee"' in c_p and '"sqlalchemy"' in c_t and c_p.count("same thing") == 1 and c_t.count("same thing") == 1)
    check("(c) neither hears it twice",
          at(f"{T}, its next step after adding peewee") == "" and at(f"{P}, its step after that") == "")
    every = "\n".join(t for _, t in results["switch on"][0] if t)
    check("(manifests) no line says requirements.txt is a file both changed",
          'changes "requirements.txt"' not in every)
    d_steps = [(h, t) for h, t in results["switch on"][0] if h.startswith(("Emma's second", "Matthew's second"))]
    check("(d) the two helpers on other parts hear nothing of each other's files",
          all("background_saver" not in (t or "") and "laptop_link.py" not in (t or "") for _, t in d_steps))
    check("(d) their steps after creating the files hear nothing new",
          all(not t for h, t in d_steps if "after it created" in h or "next step" in h))
    check("the graph holds both libraries with the switch on", results["switch on"][1] == ["pypi:peewee", "pypi:sqlalchemy"])
    check("switch off: no hook says anything about what others built",
          all(alreadybuilt.HEADING not in (t or "") for _, t in off_steps))
    check("switch off: no step after the starts says anything at all",
          all(not t for h, t in off_steps if "at its start" not in h))
    check("switch off: no Dependency is recorded", results["switch off"][1] == [])
    print(f"wrote {out / 'heard.txt'}")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    def _term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _term)
    try:
        sys.exit(main())
    finally:
        stop_all()
