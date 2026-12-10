"""The run's own check of a part before it counts as done: the switch, the readers of a helper's report, the merge's
hook for more checks and the first half of `overnight/checks.py`."""

import subprocess
from pathlib import Path

import pytest

from gatekeeper import switches
from gatekeeper.overnight import checks, merge

COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def git(*args, cwd, check=True):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check).stdout


def make_repo(tmp):
    repo = tmp / "integration"
    repo.mkdir()
    git("init", "-q", "-b", "merged", cwd=repo)
    (repo / "a.txt").write_text("one\n")
    git(*COMMIT, "add", ".", cwd=repo)
    git(*COMMIT, "commit", "-qm", "one", cwd=repo)
    return repo


def branch_with(repo, name, files, base="merged", remove=()):
    head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo).strip()
    git("checkout", "-q", "-b", name, base, cwd=repo)
    for rel, text in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    for rel in remove:
        (repo / rel).unlink()
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", name, cwd=repo)
    git("checkout", "-q", head, cwd=repo)


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    """No test here reads the real Keychain or the person's key folder."""
    monkeypatch.setattr(merge.safety, "stored_token", lambda: None)
    monkeypatch.setattr(merge.safety, "key_texts", lambda copy, config=None: [])


# ---- the switch ----------------------------------------------------------------------------

def test_the_switch_is_off_as_shipped(monkeypatch):
    monkeypatch.delenv(switches.ENV, raising=False)
    assert switches.is_on("done_checks") is False
    assert checks.on() is False


def test_the_switch_is_on_when_named_in_the_environment(monkeypatch):
    monkeypatch.setenv(switches.ENV, "done_checks")
    assert switches.is_on("done_checks") is True
    assert checks.on() is True


def test_the_switch_is_off_under_the_fixture(done_checks_off):
    assert checks.on() is False


# ---- changed_lines -------------------------------------------------------------------------

def test_changed_lines_reads_plain_bold_bullets_and_backticks():
    text = "\n".join([
        "all done",
        "CHANGED: src/a.py",
        "- CHANGED: `src/b.py`",
        "* **CHANGED: src/c.py**",
        "**CHANGED:** src/d.py",
        "1. changed: src/e.py",
        "`CHANGED: src/f.py`",
        "  > CHANGED: ./src/g.py.",
    ])
    assert checks.changed_lines(text) == [f"src/{c}.py" for c in "abcdefg"]


def test_changed_lines_reads_comma_lists_and_drops_junk_and_repeats():
    text = "\n".join([
        "CHANGED: a.py, `b.py`, \"c.py\", , ./d.py;",
        "CHANGED: /etc/passwd, ../up.py, x/../y.py, a.py, ok/dir/",
        "CHANGED:",
        "not a CHANGED: line",
        "changed files: nope",
    ])
    assert checks.changed_lines(text) == ["a.py", "b.py", "c.py", "d.py", "ok/dir/"]


def test_changed_lines_is_cut_to_200_paths_of_300_characters():
    many = "CHANGED: " + ", ".join(f"f{i}.py" for i in range(250))
    assert len(checks.changed_lines(many)) == 200
    assert len(checks.changed_lines("CHANGED: " + "x" * 400)[0]) == 300
    assert checks.changed_lines(None) == []


# ---- files_check ---------------------------------------------------------------------------

def start_and_tip(repo):
    return git("rev-parse", "merged", cwd=repo).strip(), git("rev-parse", "h1", cwd=repo).strip()


def test_files_check_passes_for_files_the_branch_changed(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n", "c.txt": "c\n"})
    start, tip = start_and_tip(repo)
    got = checks.files_check(repo, start, tip, ["b.txt", "c.txt"])
    assert got == {"kind": "files", "passed": True, "named": ["b.txt", "c.txt"], "not_touched": [],
                   "line": "the 2 files its report names are all in its branch's changes"}
    one = checks.files_check(repo, start, tip, ["b.txt"])
    assert one["line"] == "the 1 file its report names is in its branch's changes"


def test_files_check_fails_with_one_line_naming_the_untouched_file(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    start, tip = start_and_tip(repo)
    got = checks.files_check(repo, start, tip, ["b.txt", "ghost.txt"])
    assert got["passed"] is False and got["not_touched"] == ["ghost.txt"]
    assert got["line"] == "your report names ghost.txt, which your branch does not change"


def test_files_check_counts_a_deleted_file_and_a_folder_with_a_changed_file_under_it(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"sub/deep/x.txt": "x\n"}, remove=["a.txt"])
    start, tip = start_and_tip(repo)
    assert checks.files_check(repo, start, tip, ["a.txt"])["passed"] is True
    assert checks.files_check(repo, start, tip, ["sub/"])["passed"] is True
    assert checks.files_check(repo, start, tip, ["sub/deep"])["passed"] is True
    assert checks.files_check(repo, start, tip, ["other/"])["passed"] is False


def test_files_check_with_no_names_compares_nothing(tmp_path):
    repo = make_repo(tmp_path)
    got = checks.files_check(repo, "merged", "merged", [])
    assert got["passed"] is None and got["line"] == "its report named no files, so none were compared"


def test_files_check_cuts_more_than_five_untouched_names(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    start, tip = start_and_tip(repo)
    names = [f"n{i}.txt" for i in range(8)]
    got = checks.files_check(repo, start, tip, names)
    assert got["not_touched"] == names
    assert got["line"] == "your report names n0.txt, n1.txt, n2.txt, n3.txt, n4.txt and 3 more, which your branch does not change"


def test_files_check_with_a_diff_that_cannot_be_read_is_a_note_not_a_fail(tmp_path):
    repo = make_repo(tmp_path)
    got = checks.files_check(repo, "nope-1", "nope-2", ["a.txt"])
    assert got["kind"] == "note" and got["passed"] is None
    assert got["line"].startswith("its changes could not be read, so the files its report names were not compared (")


# ---- try_merge with more_checks ------------------------------------------------------------

def ok(line="all good"):
    return {"kind": "note", "passed": True, "line": line}


def test_every_check_passing_merges_and_the_result_holds_the_checks(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    seen = []

    def more(tree, log_path, poll):
        seen.append((tree / "b.txt").exists())
        return [ok()]

    got = merge.try_merge(repo, "h1", "test -f b.txt", 5, tmp_path / "t.log", more_checks=more)
    assert got["merged"] and got["tests_passed"] is True and got["checks"] == [ok()]
    assert seen == [True] and (repo / "b.txt").exists()
    assert git("status", "--porcelain", cwd=repo).strip() == ""


def test_a_failing_check_leaves_the_branch_as_it_was(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()
    bad = {"kind": "files", "passed": False, "named": ["z"], "not_touched": ["z"], "line": "your report names z, which your branch does not change"}
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", more_checks=lambda t, l, p: [ok(), bad])
    assert got["merged"] is False and got["commit"] is None and got["tests_passed"] is True
    assert got["reason"] == bad["line"] and got["checks_failed"] is True and got["checks"] == [ok(), bad]
    assert git("rev-parse", "HEAD", cwd=repo).strip() == before
    assert git("status", "--porcelain", cwd=repo).strip() == ""
    assert not (repo / ".git" / "MERGE_HEAD").exists() and not (repo / "b.txt").exists()


def test_with_no_test_command_the_checks_run_on_the_merged_tree_and_nothing_merges(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()
    seen = []

    def more(tree, log_path, poll):
        seen.append((tree / "b.txt").exists())
        return [ok()]

    got = merge.try_merge(repo, "h1", None, 5, tmp_path / "t.log", more_checks=more)
    assert seen == [True]
    assert got == {"merged": False, "commit": None, "tests_passed": None, "reason": merge.NO_TEST, "checks": [ok()]}
    assert git("rev-parse", "HEAD", cwd=repo).strip() == before
    assert git("status", "--porcelain", cwd=repo).strip() == "" and not (repo / "b.txt").exists()
    assert not (repo / ".git" / "MERGE_HEAD").exists()


def test_a_check_that_moves_head_or_the_index_is_refused_like_the_test_command(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()

    def moves_head(tree, log_path, poll):
        git(*COMMIT, "commit", "-q", "--allow-empty", "-m", "sneaky", cwd=tree)
        return [ok()]

    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", more_checks=moves_head)
    assert got["merged"] is False and got["reason"] == "a demo step test changed the integration branch's git state"
    assert got["card_question"] == merge.CHECKS_CHANGED_STATE_QUESTION
    assert git("rev-parse", "HEAD", cwd=repo).strip() == before and git("status", "--porcelain", cwd=repo).strip() == ""

    def adds(tree, log_path, poll):
        (tree / "extra.txt").write_text("x\n")
        git("add", "extra.txt", cwd=tree)
        return [ok()]

    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t2.log", more_checks=adds)
    assert got["merged"] is False and "git state" in got["reason"]
    assert git("rev-parse", "HEAD", cwd=repo).strip() == before and not (repo / "extra.txt").exists()
    assert git("status", "--porcelain", cwd=repo).strip() == ""


def test_a_check_that_raises_merges_nothing_and_leaves_no_half_merge(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    before = git("rev-parse", "HEAD", cwd=repo).strip()

    def boom(tree, log_path, poll):
        raise ValueError("no")

    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", more_checks=boom)
    got.pop("tests_sandboxed", None)  # present only where the computer has no `sandbox-exec` (Modal's Linux)
    assert got == {"merged": False, "commit": None, "tests_passed": True, "checks": [],
                   "reason": "the run's checks could not be made (ValueError), so nothing was merged"}
    assert git("rev-parse", "HEAD", cwd=repo).strip() == before
    assert git("status", "--porcelain", cwd=repo).strip() == "" and not (repo / ".git" / "MERGE_HEAD").exists()
    got = merge.try_merge(repo, "h1", None, 5, tmp_path / "t2.log", more_checks=boom)
    assert got["tests_passed"] is None and got["merged"] is False


def test_a_failing_test_command_never_calls_the_checks(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"b.txt": "b\n"})
    called = []
    got = merge.try_merge(repo, "h1", "false", 5, tmp_path / "t.log",
                          more_checks=lambda t, l, p: called.append(1) or [ok()])
    assert got["merged"] is False and got["tests_passed"] is False and called == []
    assert "checks" not in got


# ---- run_boxed -----------------------------------------------------------------------------

def test_run_boxed_passes_fails_and_writes_the_log(tmp_path):
    log = tmp_path / "logs" / "x.log"
    assert merge.run_boxed("echo hello-box", tmp_path, 1, log) is True
    assert merge.run_boxed("echo bad-box; exit 3", tmp_path, 1, log) is False
    text = log.read_text()
    assert "$ echo hello-box" in text and "hello-box" in text and "bad-box" in text


def test_run_boxed_stops_a_command_that_runs_past_the_limit(tmp_path):
    log = tmp_path / "x.log"
    assert merge.run_boxed("sleep 30", tmp_path, 0.05, log) is None
    assert "[stopped: ran past 0.05 minutes]" in log.read_text()


def test_run_boxed_passes_the_extra_environment_on(tmp_path):
    log = tmp_path / "x.log"
    assert merge.run_boxed('test "$BOX_PROBE" = yes && echo probe-seen', tmp_path, 1, log,
                           extra_env={"BOX_PROBE": "yes"}) is True
    assert "probe-seen" in log.read_text()
    assert merge.run_boxed('test "$BOX_PROBE" = yes', tmp_path, 1, log) is False


def test_run_boxed_does_not_raise_for_a_missing_folder(tmp_path):
    assert merge.run_boxed("true", tmp_path / "nowhere", 1, tmp_path / "x.log") is False


# ---- tests_result and the readers ----------------------------------------------------------

def test_tests_result_for_passed_failed_ran_past_and_not_run(tmp_path):
    log = tmp_path / "t.log"
    log.write_text("$ pytest\n1 failed, 3 passed\nFAILED tests/test_x.py::test_y - boom\n\n[stopped: ran past 5 minutes]\n")
    assert checks.tests_result({"tests_passed": True, "reason": "the tests passed"}, log, 5) == \
        {"kind": "tests", "passed": True, "line": "the run's test command passed"}
    assert checks.tests_result({"tests_passed": False, "reason": "the tests failed"}, log, 5) == \
        {"kind": "tests", "passed": False, "line": "the run's test command failed: FAILED tests/test_x.py::test_y - boom"}
    assert checks.tests_result({"tests_passed": None, "reason": "the tests ran past 5 minutes"}, log, 5) == \
        {"kind": "tests", "passed": False, "line": "the run's test command ran past 5 minutes"}
    for reason in (merge.NO_TEST, "it conflicts with work merged earlier tonight", "it has nothing new to merge"):
        assert checks.tests_result({"tests_passed": None, "reason": reason}, log, 5) is None


def test_tests_result_without_a_usable_log_line_says_only_that_it_failed(tmp_path):
    log = tmp_path / "t.log"
    log.write_text("$ pytest\n")
    assert checks.tests_result({"tests_passed": False}, log, 5)["line"] == "the run's test command failed"
    assert checks.tests_result({"tests_passed": False}, tmp_path / "missing.log", 5)["line"] == "the run's test command failed"


def test_last_line_starts_where_told_cuts_and_hides_the_token(tmp_path, monkeypatch):
    log = tmp_path / "t.log"
    log.write_text("old failure\n")
    start = log.stat().st_size
    with open(log, "ab") as out:
        out.write(b"$ run\nline \x01with\x07 control\nsk-test-0123456789abcdefghij leaked " + b"y" * 300 + b"\n\n")
    monkeypatch.setattr(merge.safety, "stored_token", lambda: "sk-test-0123456789abcdefghij")
    got = checks.last_line(log, start)
    assert got.startswith("[token] leaked yyy") and len(got) == 200
    assert checks.last_line(log) == got
    assert "\x01" not in checks.last_line(log) and checks.last_line(tmp_path / "none.log") == ""


def test_passed_failing_lines_and_count_passed():
    results = [{"kind": "tests", "passed": True, "line": "t"},
               {"kind": "step", "passed": True, "line": "s1"},
               {"kind": "step", "passed": None, "line": "s2"},
               {"kind": "files", "passed": True, "line": "f"},
               {"kind": "step", "passed": False, "line": "s3"},
               {"kind": "files", "passed": False, "line": "f2"}]
    assert checks.passed(results) is False and checks.passed(results[:4]) is True and checks.passed([]) is True
    assert checks.failing_lines(results) == ["s3", "f2"]
    assert checks.count_passed(results) == 2


def test_files_check_reads_non_english_and_odd_names_exactly(tmp_path):
    repo = make_repo(tmp_path)
    branch_with(repo, "h1", {"docs/café.md": "x\n", "plain.txt": "y\n", 'odd "q".txt': "z\n"})
    start, tip = git("rev-parse", "merged", cwd=repo).strip(), git("rev-parse", "h1", cwd=repo).strip()
    got = checks.files_check(repo, start, tip, ["docs/café.md", "plain.txt", 'odd "q".txt'])
    assert got["passed"] is True and got["not_touched"] == []


def test_last_line_hides_the_keys_of_the_copy_it_is_given_as_hide_in_file_does(tmp_path, monkeypatch):
    copy = tmp_path / "copy"
    monkeypatch.setattr(merge.safety, "key_texts", lambda c, config=None: ["KEY-TEXT-0123456789"] if c == copy else [])
    log = tmp_path / "t.log"
    log.write_text("failed with KEY-TEXT-0123456789 inside\n")
    same = tmp_path / "same.log"
    same.write_text(log.read_text())
    merge.safety.hide_in_file(same, copy)
    assert checks.last_line(log, 0, copy) == same.read_text().strip() == "failed with [key] inside"
    assert "KEY-TEXT" in checks.last_line(log, 0, tmp_path / "other")
    assert checks.tests_result({"tests_passed": False}, log, 5, 0, copy)["line"].endswith("failed with [key] inside")
