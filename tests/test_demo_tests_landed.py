"""`work landed` only when the result's commit is an earlier commit in the project checkout's own history."""
from conftest import store  # noqa: F401
from test_demo_state import S1, clock, scene, step, world  # noqa: F401
from test_demo_test_state import at, commit_change, git, repo, result_of, tread, tworld  # noqa: F401


def test_a_result_from_a_worktree_ahead_of_the_main_checkout_is_not_work_landed(tworld, clock, repo, tmp_path):
    laptop = scene(tworld, clock)
    c1 = git(repo, "rev-parse", "HEAD")
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "fix", str(wt))
    c2 = commit_change(wt, "watcher.swift", "fixed\n")
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "w1", S1, commit=c2)
    # the project folder is the main checkout, still at c1: the result's commit is ahead of it, nothing landed
    assert git(repo, "rev-parse", "HEAD") == c1
    assert step(tread(laptop, project=repo), S1)["test_again"] == []
    # the other way round: a result at c1 seen from the worktree (c1 is its ancestor) does say work landed
    result_of(laptop, "w2", S1, commit=c1)
    again = step(tread(laptop, project=wt), S1)["test_again"]
    assert [(r["kind"], r["commit_from"], r["commit_to"]) for r in again] == [("work landed", c1, c2)]


def test_a_result_on_another_branch_is_not_work_landed_but_a_later_commit_on_the_same_branch_is(tworld, clock, repo):
    laptop = scene(tworld, clock)
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "side")
    side = commit_change(repo, "watcher.swift", "side\n")
    git(repo, "checkout", "-q", "-")
    main = commit_change(repo, "watcher.swift", "main\n")
    at(clock, "2026-11-28T11:45:00Z")
    result_of(laptop, "s1", S1, commit=side)
    assert step(tread(laptop, project=repo), S1)["test_again"] == []     # not in HEAD's history
    result_of(laptop, "s2", S1, commit=base)
    again = step(tread(laptop, project=repo), S1)["test_again"]
    assert [(r["kind"], r["commit_from"], r["commit_to"]) for r in again] == [("work landed", base, main)]
