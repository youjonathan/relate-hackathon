"""Design rounds, the helper's side (src/gatekeeper/designhooks.py, hooks.py): the job lines only for the helper that owns a
round and only with `pins_options` on (with it off the note is what it was), the round field of the pins view, and the
refusals of `design-start` and `design-done`, each one plain line on stderr with exit 1 and nothing recorded. Real copies
with `up` running, real git in temporary folders; no model, no browser."""

import subprocess
import sys

import pytest

from gatekeeper import design, designhooks, hooks
from gatekeeper.pagedata import ReadOnlyConnection
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_hooks import CHOICE_MATCH, SESSION, agent_id, claim, folder_of, rows, started, world  # noqa: F401
from test_pins_hooks import a_picture, a_pin

OTHER_SESSION = "22222222-aaaa-bbbb-cccc-333333333333"
PY = sys.executable
GIT = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "pins,pins_options")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


# a demo step's own test, a script of its own (the runner gives it no PYTHONPATH): it saves a picture coloured as the
# folder's `colour.txt` says ("r g b")
SHOW = """import os, struct, zlib
def chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))
rgb = bytes(int(x) for x in open('colour.txt').read().split())
raw = b''.join(b'\\x00' + rgb * 4 for _ in range(4))
data = (b'\\x89PNG\\r\\n\\x1a\\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 4, 4, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
open(os.environ['DEMO_TEST_STILL'], 'wb').write(data)
"""


def git(folder, *args):
    done = subprocess.run([*GIT, "-C", str(folder), *args], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def project(tmp_path, step=None, name="proj", colour="200 0 0"):
    """A git project with one commit: a colour file, the step's script and (with `step`) the demo tests file."""
    repo = tmp_path / "work" / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "colour.txt").write_text(colour, encoding="utf-8")
    (repo / "show.py").write_text(SHOW, encoding="utf-8")
    if step:
        (repo / "demo-tests").mkdir()
        (repo / "demo-tests" / "tests.toml").write_text(f'[steps."{step}"]\nrun = "\'{PY}\' show.py"\nlimit = 60\n', encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "start")
    return repo


def ready(world, ups, to_owner=True):
    """`up` running, the session's helper holding the keyboard row part, a pin that asked for options and its round."""
    up, _ = started(world, ups)
    assert claim(world, CHOICE_MATCH, "the keyboard row").returncode == 0
    pic = a_picture(world)
    pin = a_pin(world, pic, words="ugly, show me options")
    rnd = design.start_round(world.laptop, pin=pin, by="Emma", owner=agent_id(world) if to_owner else None)
    return up, pin, rnd


def run(world, sub, *args, cwd=None, session=SESSION):
    return subprocess.run([PY, "-m", "gatekeeper.hooks", sub, "--copy", str(world.laptop), "--session", session, *args],
                          capture_output=True, text=True, cwd=cwd or folder_of(world), env=ENV, timeout=120)


def refused(done, *words):
    assert done.returncode == 1 and done.stdout == "", (done.stdout, done.stderr)
    err = done.stderr.strip()
    assert err.startswith("error: ") and "\n" not in err and "Traceback" not in err, err
    for w in words:
        assert w in err, err
    return err


def switch_off(world, monkeypatch, options_off_later):
    """`pins_options` off for the commands: `up` wrote the run's names into the copy folder, the file has it off and the environment gives none."""
    options_off_later()
    (world.laptop / "switches-on.json").write_text('{"on": ["pins"]}', encoding="utf-8")


def nothing_recorded(world):
    assert not rows(world, "MATCH (v:DesignVersion) RETURN v.id AS id")
    assert not rows(world, "MATCH (v:DesignAdvice) RETURN v.id AS id")


# ---- the pins view and the note ------------------------------------------------------------------------

def test_the_pins_view_carries_the_round_a_pin_started_and_none_for_other_pins(world, ups):
    up, pin, rnd = ready(world, ups)
    plain = a_pin(world, a_picture(world, hash="12" * 32), words="move it")
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        got = {p["id"]: p for p in hooks.pins_to(conn, agent_id(world), world.laptop)}
    finally:
        conn.close()
    assert got[pin]["round"] == {"id": rnd, "count": "4", "owner": agent_id(world)}
    assert got[plain]["round"] is None


def group_of(pin_id, agent, words="ugly, show me options", by="Emma", count="4"):
    return [{"id": pin_id, "at": "2026-12-10T10:00:00Z", "by": by, "n": "1", "x": "0.5", "y": "0.5", "w": "0", "h": "0",
             "words": words, "drawn": "", "picture": "picture-laptop-1", "hash": "", "ext": "", "step": "Paste a link",
             "parts": [{"id": CHOICE_MATCH, "title": "Keyboard row"}],
             "round": {"id": "designround-laptop-0123456789abcdef", "count": count, "owner": agent}}]


def test_the_note_carries_the_job_only_for_the_owner_and_only_with_the_switch_on(world, tmp_path, options_off_later):
    agent = hooks.agent_item_id("laptop", SESSION)
    group = group_of("pin-laptop-aaaaaaaaaaaaaaaa", agent)
    base = hooks.pin_note(group, world.laptop, SESSION)
    note = hooks.pin_note(group, world.laptop, SESSION, agent)
    assert note.startswith(base + "\n") and note != base
    extra = note[len(base) + 1:]
    print("\nTHE JOB LINES:\n" + extra)
    assert "Emma asked for options on this picture: “ugly, show me options”. Make 4 clearly different versions" in extra
    assert "real change to the team's own code, never a mock-up" in extra
    assert "design-start --copy" in extra and "--round designround-laptop-0123456789abcdef" in extra
    assert f"--session {SESSION}" in extra and "design-done" not in extra   # design-start prints the design-done command
    assert "run it in each version's folder before committing" in extra and "npm run build:web" in extra
    assert "Your own branch stays as it is until a person picks" in extra
    # another helper, or no agent given: the note is the note it was
    assert hooks.pin_note(group, world.laptop, SESSION, hooks.agent_item_id("laptop", OTHER_SESSION)) == base
    assert hooks.pin_note(group, world.laptop, SESSION, None) == base
    three = hooks.pin_note(group_of("pin-laptop-aaaaaaaaaaaaaaaa", agent, count="3"), world.laptop, SESSION, agent)
    assert "Make 3 clearly" in three
    # a pin with no round
    plain = group_of("pin-laptop-bbbbbbbbbbbbbbbb", agent)
    plain[0]["round"] = None
    assert hooks.pin_note(plain, world.laptop, SESSION, agent) == hooks.pin_note(plain, world.laptop, SESSION)
    # the switch off: byte for byte the note it was
    options_off_later()
    assert hooks.pin_note(group, world.laptop, SESSION, agent) == base


# ---- design-start -------------------------------------------------------------------------------------

def test_design_start_makes_the_folders_and_branches_and_running_it_twice_is_once(world, ups, tmp_path):
    up, pin, rnd = ready(world, ups)
    repo = project(tmp_path)
    first = run(world, "design-start", "--round", rnd, "--repo", str(repo))
    assert first.returncode == 0, first.stderr
    hexed = rnd.rsplit("-", 1)[1][:8]
    for n in range(1, 5):
        folder = repo.parent / "proj-design" / hexed / f"v{n}"
        assert folder.is_dir() and git(folder, "rev-parse", "--abbrev-ref", "HEAD") == f"design/{hexed}-v{n}"
        assert f"version {n}: folder {folder}, branch design/{hexed}-v{n}" in first.stdout
    second = run(world, "design-start", "--round", rnd, "--repo", str(repo))
    assert second.returncode == 0 and second.stdout == first.stdout
    finish = first.stdout.strip().splitlines()[-1]   # the last line gives the design-done command, filled in
    assert "design-done --copy" in finish and f"--round {rnd}" in finish and f"--session {SESSION}" in finish
    assert finish.count("--title ") == 4 and hooks.DESIGN_DONE_FORM.match(finish[finish.index("PYTHONPATH="):])
    assert git(repo, "branch", "--list", "design/*").count("\n") == 3


def test_design_start_refuses_in_one_plain_line(world, ups, tmp_path, monkeypatch, options_off_later):
    up, pin, rnd = ready(world, ups)
    repo = project(tmp_path)
    args = ("--repo", str(repo))
    refused(run(world, "design-start", "--round", "designround-laptop-0000000000000000", *args), "there is no such round")
    refused(run(world, "design-start", "--round", rnd, *args, session=OTHER_SESSION), "belongs to", "not to this helper")
    lonely = tmp_path / "nogit"
    lonely.mkdir()
    refused(run(world, "design-start", "--round", rnd, "--repo", str(lonely), cwd=lonely), "not a git checkout")
    assert not (repo.parent / "proj-design").exists()
    switch_off(world, monkeypatch, options_off_later)
    refused(run(world, "design-start", "--round", rnd, *args), designhooks.SWITCH_OFF)
    assert not (repo.parent / "proj-design").exists()


def test_a_round_with_no_owner_is_refused_by_design_done_only(world, ups, tmp_path):
    up, pin, rnd = ready(world, ups, to_owner=False)
    refused(run(world, "design-done", "--round", rnd, "--repo", str(project(tmp_path)), *done_args()), "no helper owns")


# ---- design-done --------------------------------------------------------------------------------------

def done_args(count=4, pick="2", **skip):
    out = ["--pick", pick, "--why", "the clearest row"]
    for n in range(1, count + 1):
        if n != skip.get("skip"):
            out += ["--title", str(n), f"Version {n}"]
    return out


def test_design_done_refuses_before_recording_anything(world, ups, tmp_path, monkeypatch, options_off_later):
    up, pin, rnd = ready(world, ups)
    repo = project(tmp_path)
    go = ("--round", rnd, "--repo", str(repo))
    refused(run(world, "design-done", *go, *done_args()), "no branch or folder yet")
    assert run(world, "design-start", *go).returncode == 0
    refused(run(world, "design-done", *go, *done_args()), "no commit beyond", "design/")
    hexed = rnd.rsplit("-", 1)[1][:8]
    for n in range(1, 5):   # every version gets a commit
        folder = repo.parent / "proj-design" / hexed / f"v{n}"
        (folder / "colour.txt").write_text(f"{n}0 0 0", encoding="utf-8")
        git(folder, "commit", "-q", "-am", f"v{n}")
    refused(run(world, "design-done", *go, *done_args(skip=3)), "version 3 has no title")
    refused(run(world, "design-done", *go, *done_args(pick="7")), "the pick is version 7")
    refused(run(world, "design-done", *go, "--pick", "1", "--why", "x" * 400, *done_args()[4:]), "line of why")
    refused(run(world, "design-done", *go, *done_args(), session=OTHER_SESSION), "belongs to")
    refused(run(world, "design-done", "--round", "designround-laptop-0000000000000000", *done_args()), "no such round")
    nothing_recorded(world)
    switch_off(world, monkeypatch, options_off_later)
    refused(run(world, "design-done", *go, *done_args()), designhooks.SWITCH_OFF)
    nothing_recorded(world)


def test_the_two_commands_are_listed_in_the_usage(tmp_path):
    done = subprocess.run([PY, "-m", "gatekeeper.hooks", "--help"], capture_output=True, text=True, env=ENV, timeout=60)
    assert "design-start" in done.stdout and "design-done" in done.stdout
