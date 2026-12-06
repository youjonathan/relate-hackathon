"""Someone already built that, the hook side (docs/hooks.md): helpers record the libraries they add and the
files they create, and hear what the team's other helpers set up. Hook JSON is fed to `hooks.run_hook`
against a real running `up` in temporary folders (a software passkey signs the person's change); the Codex
cases run the hook command, as `tests/test_codex_hooks.py` does. The switch `built` is turned on with
`RELATE_SWITCHES_ON` and left off in the switched-off test. No real model runs here."""

import json
import zlib

import pytest

from gatekeeper import alreadybuilt, client, hooks
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_changes import MAYA, first
from test_codex_hooks import CS, begin as codex_begin, chook, patch, project
from test_hooks import git, rows, sign, start, world  # noqa: F401

REMINDERS, SHIFTS, CALENDAR = "choice-laptop-reminders", "choice-laptop-matching", "choice-laptop-calendar"
V1 = "version-laptop-v1"
PARTS = [(REMINDERS, V1, "Reminders"), (SHIFTS, V1, "Shift tables"), (CALENDAR, V1, "Calendar view")]
APP = "def main():\n    pass\n"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")


def repo(world, name, files=None):
    """A git working folder with `src/app.py`, `requirements.txt` (flask) and any more files, committed."""
    top = world.tmp / name
    (top / "src").mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=top)
    for rel, text in {"src/app.py": APP, "requirements.txt": "flask\n", **(files or {})}.items():
        (top / rel).parent.mkdir(parents=True, exist_ok=True)
        (top / rel).write_text(text)
    git("add", ".", cwd=top)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "one", cwd=top)
    return top


class Helper:
    """One Claude Code session in its own working folder, driven with hook JSON."""

    def __init__(self, world, name, part, mode="tell"):
        self.world, self.name, self.part, self.mode = world, name, part, mode
        self.folder = repo(world, name)
        self.session = f"{zlib.crc32(name.encode()):08x}-aaaa-bbbb-cccc-222222222222"
        self.agent_name = f"{name} {self.session[:8]}"

    def run(self, event, extra=None):
        data = {"session_id": self.session, "cwd": str(self.folder), "hook_event_name": event, **(extra or {})}
        return hooks.run_hook(self.world.laptop, self.mode, MAYA, json.dumps(data))

    def begin(self, title="the task"):
        self.run("SessionStart", {"source": "startup"})
        done = hooks.claim(self.world.laptop, self.part, title, folder=self.folder, session=self.session)
        assert done and "accepted" in done[0], done
        return self

    def prompt(self):
        return self.run("UserPromptSubmit", {"prompt": "go on"})

    def post(self, tool, tin, response=None):
        return self.run("PostToolUse", {"tool_name": tool, "tool_input": tin, "tool_response": response or {}})

    def edit(self, rel, old, new):
        path = self.folder / rel
        path.write_text(path.read_text().replace(old, new, 1))
        return self.post("Edit", {"file_path": str(path), "old_string": old, "new_string": new})

    def create(self, rel, text):
        path = self.folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return self.post("Write", {"file_path": str(path), "content": text}, {"type": "create", "originalFile": None})

    def work(self):
        return work_id(self.world, self.session)


def work_id(world, session):
    r = rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) RETURN w.id AS work",
             a=hooks.agent_item_id("laptop", session))
    assert len(r) == 1, r
    return r[0]["work"]


def text_of(out):
    assert out is not None, "the hook said nothing"
    return out["hookSpecificOutput"]["additionalContext"]


def team(world, ups, *helpers):
    """`up` running with version 1 (the parts) signed, and each helper started with a task taken."""
    up = start(world, ups)
    sign(world, up, first(adds=PARTS))
    for h in helpers:
        h.begin()
    return up


def graph_names(world, query):
    return sorted(r["n"] for r in rows(world, query))


def test_a_file_both_change_is_heard_once_by_each_with_the_other_named(world, ups):
    a, b = Helper(world, "proja", REMINDERS), Helper(world, "projb", SHIFTS)
    team(world, ups, a, b)
    assert a.edit("src/app.py", "pass", "return 1") is None  # nobody else has touched it yet
    heard_b = text_of(b.edit("src/app.py", "pass", "return 2"))
    print("\nB HEARD:\n" + heard_b)
    assert heard_b.startswith(alreadybuilt.HEADING)
    assert '"src/app.py"' in heard_b and f'"{a.agent_name}"' in heard_b and "Reminders" in heard_b
    heard_a = text_of(a.prompt())
    print("A HEARD:\n" + heard_a)
    assert '"src/app.py"' in heard_a and f'"{b.agent_name}"' in heard_a and "Shift tables" in heard_a
    assert b.prompt() is None and a.prompt() is None  # each hears it once
    assert b.edit("src/app.py", "return 2", "return 3") is None


def test_a_library_and_a_new_file_are_recorded_and_heard(world, ups):
    a, b = Helper(world, "proja", REMINDERS), Helper(world, "projb", SHIFTS)
    team(world, ups, a, b)
    assert a.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n") is None
    assert a.create("src/db.py", "import sqlalchemy\n") is None
    heard = text_of(b.prompt())
    assert '"sqlalchemy", a database library, was added by' in heard and f'"{a.agent_name}"' in heard
    assert '"src/db.py" was created by' in heard
    assert graph_names(world, "MATCH (d:Dependency) RETURN d.name AS n") == ["pypi:sqlalchemy"]
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:ADDED]->(d:Dependency) RETURN d.name AS n" % a.work()) \
        == ["pypi:sqlalchemy"]
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:CREATED]->(f:File) RETURN f.path AS n" % a.work()) \
        == ["src/db.py"]
    assert b.prompt() is None


def test_two_libraries_of_one_kind_are_heard_by_both_once(world, ups):
    a, b = Helper(world, "proja", REMINDERS), Helper(world, "projb", SHIFTS)
    team(world, ups, a, b)
    a.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n")
    a.create("src/db.py", "import sqlalchemy\n")
    b.prompt()
    heard_b = text_of(b.edit("requirements.txt", "flask\n", "flask\npeewee\n"))
    print("\nB HEARD:\n" + heard_b)
    heard_a = text_of(a.prompt())
    print("A HEARD:\n" + heard_a)
    assert "both are about the database" in heard_b and "both are about the database" in heard_a
    assert '"peewee"' in heard_a and '"sqlalchemy"' in heard_b
    assert f'"{a.agent_name}"' in heard_b and f'"{b.agent_name}"' in heard_a
    assert a.prompt() is None and b.prompt() is None


def test_two_helpers_on_different_parts_with_no_overlap_hear_nothing_new(world, ups, monkeypatch):
    def scenario(tag):
        c, d = Helper(world, f"c{tag}", REMINDERS), Helper(world, f"d{tag}", SHIFTS)
        answers = [c.run("SessionStart", {"source": "startup"}), d.run("SessionStart", {"source": "startup"})]
        for h in (c, d):
            hooks.claim(world.laptop, h.part, "the task", folder=h.folder, session=h.session)
        answers += [c.create("src/reminders.py", "x = 1\n"), d.create("src/calendar_view.py", "y = 2\n"),
                    c.prompt(), d.prompt(), c.create("src/more.py", "z\n"), d.prompt()]
        return c, d, answers
    team(world, ups)
    monkeypatch.delenv("RELATE_SWITCHES_ON")
    *_, off = scenario("off")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    c, d, on = scenario("on")
    assert on[2:] == off[2:] and not any(on[2:])  # the steps after the starts: the same, and nothing at all
    assert on[0] is not None and "From the team's other helpers" not in json.dumps(on[:2])
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:CREATED]->(f:File) RETURN f.path AS n" % c.work()) \
        == ["src/more.py", "src/reminders.py"]  # recorded all the same
    assert not any("From the team's other helpers" in json.dumps(x) for x in on)


def test_a_cap_of_four_lines_and_one_more_line_then_nothing(world, ups):
    x, listener = Helper(world, "projx", SHIFTS), Helper(world, "projl", REMINDERS)
    team(world, ups, x, listener)
    x.create("requirements.txt", "".join(f"zeta{n}\n" for n in range(1, 10)))
    heard = text_of(listener.prompt())
    print("\nLISTENER HEARD:\n" + heard)
    lines = heard.splitlines()
    assert lines[0] == alreadybuilt.HEADING and len(lines) == 6 and lines[-1].startswith("- And 5 more")
    assert sum(1 for line in lines if line.startswith("- ") and "was added by" in line) == 4
    assert listener.prompt() is None and listener.prompt() is None


def test_switched_off_the_answers_equal_those_with_the_hook_side_doing_nothing(world, ups, monkeypatch):
    asked = []
    real = client.call

    def counting(copy, request, *args, **kw):
        asked.append(request.get("op"))
        return real(copy, request, *args, **kw)

    def scenario(tag):
        a, b = Helper(world, f"a{tag}", REMINDERS), Helper(world, f"b{tag}", SHIFTS)
        out = [a.run("SessionStart", {"source": "startup"}), b.run("SessionStart", {"source": "startup"})]
        for h in (a, b):
            hooks.claim(world.laptop, h.part, "the task", folder=h.folder, session=h.session)
        out += [a.edit("src/app.py", "pass", "return 1"), b.edit("src/app.py", "pass", "return 2"), a.prompt(),
                a.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n"), a.create("src/db.py", "x\n"),
                b.prompt(), b.edit("requirements.txt", "flask\n", "flask\npeewee\n"), a.prompt(), b.prompt()]
        return [json.dumps(o).replace(a.agent_name, "A").replace(b.agent_name, "B")
                .replace(a.session, "SA").replace(b.session, "SB") for o in out]
    team(world, ups)
    monkeypatch.delenv("RELATE_SWITCHES_ON")
    monkeypatch.setattr(client, "call", counting)
    real_record, real_hear = alreadybuilt.record, alreadybuilt.hear
    monkeypatch.setattr(alreadybuilt, "record", lambda run: None)
    monkeypatch.setattr(alreadybuilt, "hear", lambda *a, **k: None)
    nothing = scenario("n")
    monkeypatch.setattr(alreadybuilt, "record", real_record)
    monkeypatch.setattr(alreadybuilt, "hear", real_hear)
    asked.clear()
    switched_off = scenario("s")
    assert switched_off == nothing
    assert "built" not in asked and asked  # `up` was asked other things, never the new question
    assert graph_names(world, "MATCH (d:Dependency) RETURN d.name AS n") == []
    assert rows(world, "MATCH ()-[r:ADDED]->() RETURN count(r) AS n") == [{"n": 0}]
    assert rows(world, "MATCH ()-[r:CREATED]->() RETURN count(r) AS n") == [{"n": 0}]


def test_codex_records_an_added_file_and_a_built_fact_waits_for_the_next_step_not_the_stop(world, ups):
    env = {"RELATE_SWITCHES_ON": "built"}
    up, _ = codex_begin(world, ups, claim=None)
    sign_parts = first(version="version-laptop-w1", idea="idea-laptop-w", sentence="Parts.",
                       adds=[(REMINDERS, "version-laptop-w1", "Reminders"), (SHIFTS, "version-laptop-w1", "Shift tables")])
    sign(world, up, sign_parts)
    from test_codex_hooks import claim_cmd
    assert claim_cmd(world, REMINDERS, "the task").returncode == 0
    top, _ = project(world)
    post = patch("*** Add File: src/auth/login.py")
    out, code, err = chook(world, "PostToolUse", extra=post, env=env)
    assert code == 0, err
    work = work_id(world, CS)
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:CREATED]->(f:File) RETURN f.path AS n" % work) \
        == ["src/auth/login.py"]
    # another helper adds a library: at Codex's Stop nothing blocks, the next prompt hears it
    other = Helper(world, "claude-side", SHIFTS)
    other.begin()
    other.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n")
    stop = chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"}, env=env)[0]
    assert stop is None
    heard = text_of(chook(world, "UserPromptSubmit", extra={"prompt": "x"}, env=env)[0])
    assert '"sqlalchemy"' in heard and alreadybuilt.HEADING in heard
    assert chook(world, "UserPromptSubmit", extra={"prompt": "x"}, env=env)[0] is None


def test_with_the_gatekeeper_down_a_file_and_a_library_are_noted_and_taken_in_once(world, ups):
    a = Helper(world, "proja", REMINDERS)
    up = team(world, ups, a)
    a.prompt()  # learns that this copy and slip allow recording
    up.stop()
    assert a.create("src/new_mod.py", "x = 1\n") is None
    assert a.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n") is None
    assert a.prompt() is None  # nothing is heard while down
    assert a.create("src/new_mod.py", "x = 2\n") is None  # the same file again: nothing noted twice
    up2 = start(world, ups)
    up2.ready()
    work = a.work()
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:CREATED]->(f:File) RETURN f.path AS n" % work) == ["src/new_mod.py"]
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:ADDED]->(d:Dependency) RETURN d.name AS n" % work) \
        == ["pypi:sqlalchemy"]
    assert rows(world, "MATCH ()-[r:CREATED]->() RETURN count(r) AS n") == [{"n": 1}]
    assert rows(world, "MATCH ()-[r:ADDED]->() RETURN count(r) AS n") == [{"n": 1}]
    assert rows(world, "MATCH (:Work)-[r:CHANGED]->(:File {path: 'src/new_mod.py'}) RETURN count(r) AS n") == [{"n": 1}]


def test_an_older_gatekeeper_gives_no_block_records_nothing_and_says_so_once(world, ups, monkeypatch, capsys):
    a, b = Helper(world, "proja", REMINDERS), Helper(world, "projb", SHIFTS)
    team(world, ups, a, b)
    real = client.call

    def older(copy, request, *args, **kw):
        if request.get("op") == "built":
            return {"ok": False, "error": "unknown op 'built'"}
        return real(copy, request, *args, **kw)
    monkeypatch.setattr(client, "call", older)
    capsys.readouterr()
    assert a.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n") is None
    err = capsys.readouterr().err
    assert err.count("older than this code") == 1, err  # one line for the run, though two questions went out
    assert b.edit("src/app.py", "pass", "return 1") is None and b.prompt() is None
    assert graph_names(world, "MATCH (d:Dependency) RETURN d.name AS n") == []
    assert rows(world, "MATCH ()-[r:ADDED]->() RETURN count(r) AS n") == [{"n": 0}]


def test_record_mode_records_but_says_nothing_and_a_stopped_helper_hears_no_block(world, ups):
    a, b = Helper(world, "proja", REMINDERS, mode="record"), Helper(world, "projb", SHIFTS)
    team(world, ups, a, b)
    assert a.edit("requirements.txt", "flask\n", "flask\nsqlalchemy\n") is None
    assert graph_names(world, "MATCH (d:Dependency) RETURN d.name AS n") == ["pypi:sqlalchemy"]
    assert a.prompt() is None
    assert '"sqlalchemy"' in text_of(b.prompt())


def test_a_manifest_edited_by_a_shell_call_is_read_against_git_and_what_the_session_saw(world, ups):
    a = Helper(world, "proja", REMINDERS)
    team(world, ups, a)
    path = a.folder / "requirements.txt"
    path.write_text("flask\nsqlalchemy\n")  # a shell call (sed, pip-compile...) changed it
    a.post("Bash", {"command": "make"}, {"bashEditDiff": {"changedFiles": [str(path)]}})
    assert graph_names(world, "MATCH (d:Dependency) RETURN d.name AS n") == ["pypi:sqlalchemy"]
    path.write_text("flask\nsqlalchemy\npeewee\n")
    a.post("Bash", {"command": "make"}, {"bashEditDiff": {"changedFiles": [str(path)]}})
    assert graph_names(world, "MATCH (d:Dependency) RETURN d.name AS n") == ["pypi:peewee", "pypi:sqlalchemy"]
    new = a.folder / "src" / "fresh.py"
    new.write_text("x\n")
    a.post("Bash", {"command": "make"}, {"bashEditDiff": {"changedFiles": [str(new)]}})
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:CREATED]->(f:File) RETURN f.path AS n" % a.work()) \
        == ["src/fresh.py"]
    # a tracked file a shell call changed is not a new file
    (a.folder / "src" / "app.py").write_text("changed\n")
    a.post("Bash", {"command": "make"}, {"bashEditDiff": {"changedFiles": [str(a.folder / "src" / "app.py")]}})
    assert graph_names(world, "MATCH (:Work {id: '%s'})-[:CREATED]->(f:File) RETURN f.path AS n" % a.work()) \
        == ["src/fresh.py"]
