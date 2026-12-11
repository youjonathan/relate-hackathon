"""A design round from the helper's side, end to end, with stand-in model tools only: the stand-in for `claude -p`
(`tools/real-session/standin_claude.py`) runs as the helper owning a pin that asked for options and is told the pin with the
design job; the commands the note gives are then run as the helper's own Bash tool runs them: `design-start` makes four
folders and branches in a real temporary git project, each folder is changed and committed with a different colour, and
`design-done` takes each version's picture with the project's demo test, records the versions and the advice. The round
then reads `ready` with four versions, each with a picture of a different hash. Needs no browser, no node and no real Claude
Code; runs on Modal as on the laptop."""

import re
import subprocess
from pathlib import Path

import pytest

from gatekeeper import design, hooks, pins, demotests
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first
from test_demo_statements import sign as dsign, steps_text
from test_design_hooks import git, project
from test_hooks import CHOICE_MATCH, SESSION, agent_id, folder_of, hook, rows, start, world  # noqa: F401
from test_pins_hearing_e2e import hook_texts, run_standin

STEP = "demostep-laptop-s1"
HASH = "ab" * 32
COLOURS = ["0 200 0", "0 0 200", "200 200 0", "200 0 200"]   # none is the base colour, so every version changes a file


@pytest.fixture(autouse=True)
def on(monkeypatch, tmp_path_factory):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "pins,pins_options")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins,pins_options")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, str(tmp_path_factory.mktemp("locks") / "demo-tests"))


def shell(command, cwd):
    return subprocess.run(command, shell=True, capture_output=True, text=True, cwd=cwd, env=ENV, timeout=300)


def test_a_helper_that_owns_a_round_hears_the_job_makes_four_versions_and_the_round_reads_ready(world, ups, tmp_path):
    gk = world.open(world.laptop)   # version 1 and a demo with one step that shows the part, signed before `up` runs
    assert world.submit(gk, first()).outcome == "accepted"
    assert dsign(world, gk, steps_text(steps=[(STEP, [CHOICE_MATCH], "Paste a link from the row")])).outcome == "accepted"
    world.close_all()
    up = start(world, ups)
    out, code, err = hook(world, "SessionStart", extra={"source": "startup"})
    assert code == 0, err
    hooks.install_one(folder_of(world), world.laptop, JONATHAN, "tell")
    folder = world.laptop / "pictures"
    folder.mkdir(exist_ok=True)
    (folder / f"{HASH}.png").write_bytes(b"\x89PNG the picture")
    pic = pins.record_picture(world.laptop, hash=HASH, ext="png", width=800, height=600, source="pasted", by="Emma",
                              part=CHOICE_MATCH)
    pin = pins.record_pin(world.laptop, picture=pic, x=0.62, y=0.31, w=0, h=0, words="ugly, show me options", by="Emma",
                          parts=[CHOICE_MATCH], to=[], n=1)
    rnd = design.start_round(world.laptop, pin=pin, by="Emma", owner=agent_id(world))
    claim = hooks.claim_command(world.laptop).replace("PART_ID", CHOICE_MATCH).replace("task title", "the keyboard row")
    stream = run_standin(world, f"You are the helper for the keyboard row. Record your task by running exactly this command: {claim}")
    notes = [t for t in hook_texts(stream) if "pinned a note" in t]
    assert len(notes) == 1, hook_texts(stream)
    note = notes[0]
    jobs = note[note.index("Emma asked for options"):]
    print("\nTHE JOB LINES THE STAND-IN RECEIVED:\n" + jobs)
    assert "Make 4 clearly different versions" in jobs and "never a mock-up" in jobs
    assert "Your own branch stays as it is until a person picks" in jobs
    start_cmd = re.search(r"First make a branch and a folder for each version: (.+)$", jobs, re.M).group(1)
    assert len(jobs) - len(start_cmd) <= 480, len(jobs)
    print("\nUSAGE:\n" + start_cmd)

    repo = project(tmp_path, STEP)
    started_out = shell(start_cmd, repo)
    assert started_out.returncode == 0, started_out.stderr
    hexed = rnd.rsplit("-", 1)[1][:8]
    assert git(repo, "branch", "--list", "design/*").count("design/") == 4
    for n, colour in enumerate(COLOURS, 1):
        where = repo.parent / "proj-design" / hexed / f"v{n}"
        assert where.is_dir() and f"folder {where}, branch design/{hexed}-v{n}" in started_out.stdout
        (where / "colour.txt").write_text(colour, encoding="utf-8")
        git(where, "commit", "-q", "-am", f"version {n}")
    finish = re.search(r"with a short title for each version: (.+)$", started_out.stdout, re.M).group(1)   # design-start prints it
    finish = finish.replace("--pick N", "--pick 2").replace('"one line of why"', '"the clearest row"')
    for n in range(1, 5):
        finish = finish.replace(f'--title {n} "title"', f'--title {n} "Version {n} colour"')
    done = shell(finish, repo)
    assert done.returncode == 0, done.stderr
    print("\nDESIGN-DONE PRINTED:\n" + done.stdout)

    with PageData(world.laptop) as data:
        got = design.read_round(world.laptop, data, JONATHAN, rnd)
    assert got["state"] == "ready" and [v["n"] for v in got["versions"]] == [1, 2, 3, 4]
    assert [v["title"] for v in got["versions"]] == [f"Version {n} colour" for n in range(1, 5)]
    hashes = [v["picture"]["hash"] for v in got["versions"]]
    assert all(hashes) and len(set(hashes)) == 4
    assert all(v["files"] == ["colour.txt"] and v["branch"] == f"design/{hexed}-v{v['n']}" for v in got["versions"])
    assert all((world.laptop / "pictures" / f"{h}.png").is_file() for h in hashes)
    assert got["advice"]["n"] == 2 and got["advice"]["why"] == "the clearest row"
    assert [r["source"] for r in rows(world, "MATCH (p:Picture)<-[:SHOWN_AS]-(:DesignVersion) RETURN p.source AS source")] == ["design-version"] * 4
    assert git(repo, "branch", "--list", "design/*").count("design/") == 4   # the scratch branches stay
    # recorded once: a second design-done is refused
    again = shell(finish, repo)
    assert again.returncode == 1 and "already has its advice" in again.stderr
    up.stop()
