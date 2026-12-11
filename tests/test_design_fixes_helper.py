"""Design rounds, the helper side's fixes (src/gatekeeper/designhooks.py, hooks.py pin_note): `design-done` checks everything
the records will check before it records anything and a run again finishes the job; the commands find the project's main
checkout from inside a version's folder and read file names that are not plain ASCII; a round with no owner gets the job
lines and its owner from the helper that runs `design-start`; the job lines stay short. Real copies with `up` running, real
git in temporary folders; no model, no browser."""

from pathlib import Path

from gatekeeper import design, designhooks, hooks
from gatekeeper.pagedata import PageData, ReadOnlyConnection
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_design_hooks import (OTHER_SESSION, done_args, git, group_of, nothing_recorded, on, project, ready, refused,  # noqa: F401
                               run)
from test_hooks import SESSION, agent_id, rows, world  # noqa: F401


def made(world, ups, tmp_path, to_owner=True, odd=None):
    """A round, its four folders (design-start run) and a commit in each; `odd` is {n: (path, text)} for an extra file."""
    up, pin, rnd = ready(world, ups, to_owner=to_owner)
    repo = project(tmp_path)
    go = ("--round", rnd, "--repo", str(repo))
    assert run(world, "design-start", *go).returncode == 0
    hexed = rnd.rsplit("-", 1)[1][:8]
    folders = {}
    for n in range(1, 5):
        folder = folders[n] = repo.parent / "proj-design" / hexed / f"v{n}"
        (folder / "colour.txt").write_text(f"{n}0 0 0", encoding="utf-8")
        if odd and n in odd:
            path, text = odd[n]
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text, encoding="utf-8")
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "-m", f"v{n}")
    return rnd, repo, go, folders, hexed


def round_now(world, rnd):
    with PageData(world.laptop) as data:
        return design.read_round(world.laptop, data, "", rnd)


# ---- A: everything is checked before anything is recorded; a run again finishes the job ---------------

def test_a_title_with_a_new_line_is_refused_before_any_version_is_recorded(world, ups, tmp_path):
    rnd, repo, go, folders, hexed = made(world, ups, tmp_path)
    args = done_args()
    args[args.index("Version 4") if "Version 4" in args else -1] = "Version 4\nsecond line"
    refused(run(world, "design-done", *go, *args), "title", "more than one line")
    refused(run(world, "design-done", *go, "--pick", "2", "--why", "one\nthree", *done_args()[4:]), "line of why")
    nothing_recorded(world)


def test_a_path_the_records_would_refuse_stops_design_done_before_the_first_version(world, ups, tmp_path):
    deep = "/".join(["d" * 100] * 3 + ["file.txt"])   # a path of more than 300 characters
    rnd, repo, go, folders, hexed = made(world, ups, tmp_path, odd={4: (deep, "x")})
    refused(run(world, "design-done", *go, *done_args()), "version 4", "longer than")
    nothing_recorded(world)


def record_first(world, rnd, repo, folders, hexed, n=1, commit=None):
    branch = f"design/{hexed}-v{n}"
    tip = git(repo, "rev-parse", branch)
    return design.record_version(world.laptop, round=rnd, agent=agent_id(world), n=n, title=f"Version {n}", branch=branch,
                                 base=git(repo, "rev-parse", "HEAD"), commit=commit or tip, files=["colour.txt"])


def test_a_run_again_records_what_is_missing_and_a_round_with_its_advice_is_refused(world, ups, tmp_path):
    rnd, repo, go, folders, hexed = made(world, ups, tmp_path)
    record_first(world, rnd, repo, folders, hexed, 1)
    record_first(world, rnd, repo, folders, hexed, 2)   # a first run that stopped after two versions
    assert [v["n"] for v in round_now(world, rnd)["versions"]] == [1, 2]
    again = run(world, "design-done", *go, *done_args())
    assert again.returncode == 0, again.stderr
    assert "version 1 “Version 1” on" in again.stdout and "was already recorded" in again.stdout
    got = round_now(world, rnd)
    assert [v["n"] for v in got["versions"]] == [1, 2, 3, 4] and got["advice"]["n"] == 2 and got["state"] == "ready"
    assert len(rows(world, "MATCH (v:DesignVersion) RETURN v.id AS id")) == 4
    refused(run(world, "design-done", *go, *done_args()), "already has its advice")


def test_a_version_recorded_on_another_commit_is_refused_with_nothing_more_recorded(world, ups, tmp_path):
    rnd, repo, go, folders, hexed = made(world, ups, tmp_path)
    record_first(world, rnd, repo, folders, hexed, 1, commit=git(repo, "rev-parse", "HEAD"))
    refused(run(world, "design-done", *go, *done_args()), "version 1", "different commit or branch")
    assert [v["n"] for v in round_now(world, rnd)["versions"]] == [1]
    assert not rows(world, "MATCH (v:DesignAdvice) RETURN v.id AS id")


# ---- B: from inside a version's folder the commands find the same project --------------------------------

def test_the_commands_run_from_a_version_folder_find_the_main_checkout(world, ups, tmp_path):
    rnd, repo, go, folders, hexed = made(world, ups, tmp_path, odd={1: ("café/ünï.txt", "x")})
    inside = folders[1]
    again = run(world, "design-start", "--round", rnd, cwd=inside)
    assert again.returncode == 0, again.stderr
    assert not (inside.parent / "v1-design").exists() and not list(repo.parent.glob("v*-design"))
    assert sorted(p.name for p in (repo.parent / "proj-design" / hexed).iterdir()) == ["v1", "v2", "v3", "v4"]
    done = run(world, "design-done", "--round", rnd, *done_args(), cwd=inside)
    assert done.returncode == 0, done.stderr
    first = round_now(world, rnd)["versions"][0]
    assert first["files"] == ["café/ünï.txt", "colour.txt"], first["files"]   # the names as they are, not as git quotes them


# ---- C: a round with no owner gets the job lines and an owner --------------------------------------------

def test_an_agent_that_hears_the_pin_of_a_round_with_no_owner_hears_the_job_and_design_start_makes_it_the_owner(world, ups, tmp_path):
    up, pin, rnd = ready(world, ups, to_owner=False)
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        got = {p["id"]: p for p in hooks.pins_to(conn, agent_id(world), world.laptop)}
    finally:
        conn.close()
    assert got[pin]["round"] == {"id": rnd, "count": "4", "owner": None}
    note = hooks.pin_note([got[pin]], world.laptop, SESSION, agent_id(world))
    assert "Make 4 clearly different versions" in note and f"--round {rnd}" in note and "design-start --copy" in note
    assert round_now(world, rnd)["state"] == "unowned"
    repo = project(tmp_path)
    first = run(world, "design-start", "--round", rnd, "--repo", str(repo))
    assert first.returncode == 0, first.stderr
    owner = round_now(world, rnd)["owner"]
    assert owner and owner["id"] == agent_id(world) and round_now(world, rnd)["state"] == "waiting"
    assert len(rows(world, "MATCH (r:DesignRound)-[:ROUND_FOR]->(a:Agent) RETURN a.id AS id")) == 1
    assert run(world, "design-start", "--round", rnd, "--repo", str(repo)).returncode == 0   # again: still one owner
    assert len(rows(world, "MATCH (r:DesignRound)-[:ROUND_FOR]->(a:Agent) RETURN a.id AS id")) == 1
    # another helper now meets an owned round
    refused(run(world, "design-start", "--round", rnd, "--repo", str(repo), session=OTHER_SESSION), "belongs to")


def test_a_round_owned_by_another_helper_gives_this_one_no_job_lines(world, tmp_path):
    other = hooks.agent_item_id("laptop", OTHER_SESSION)
    group = group_of("pin-laptop-aaaaaaaaaaaaaaaa", other)
    assert hooks.pin_note(group, world.laptop, SESSION, agent_id(world)) == hooks.pin_note(group, world.laptop, SESSION)
    group[0]["round"]["owner"] = None
    assert "Make 4 clearly" in hooks.pin_note(group, world.laptop, SESSION, agent_id(world))


# ---- D: the job lines are short ---------------------------------------------------------------------------

def test_the_job_lines_stay_short_the_command_included(world):
    words = "ugly, show me options, and then make the whole row of keys a lot bigger and rounder than it is now please " * 3
    rnd = {"id": "designround-laptop-0123456789abcdef", "count": "4", "owner": None}
    lines = designhooks.job_lines(world.laptop, rnd, agent_id(world), SESSION, {"by": "Emma", "words": words})
    command = [l for l in lines if "design-start" in l][0].split(": ", 1)[1]
    assert len("\n".join(lines)) - len(command) <= 440, lines   # the words: with a ~270-character command, under 750
    assert len(lines) == 4 and "design-done" not in "\n".join(lines)
