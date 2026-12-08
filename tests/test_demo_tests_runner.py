"""The demo tests' runner (docs/demo-tests.md): the tests file, running one test, the output kept, the
environment, the git facts and the record. Tiny scripts in temporary folders: no network, no model, no browser."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import demotests
from gatekeeper.demotests import DemoTestsError, Test, load_tests, run_test

PY = sys.executable
STEP = "demostep-maya-s1"


def sh(script_path) -> str:
    return f"'{PY}' '{script_path}'"


def write_tests(checkout: Path, text: str) -> None:
    (checkout / "demo-tests").mkdir(exist_ok=True)
    (checkout / "demo-tests" / "tests.toml").write_text(text, encoding="utf-8")


def script(tmp_path, body: str, name="t.py") -> Path:
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return p


def run(tmp_path, body, limit=30, step=STEP):
    return run_test(Test(step, sh(script(tmp_path, body)), limit), tmp_path)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        return "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    except OSError:
        return True


# ---- the results -----------------------------------------------------------------------------

def test_passed_and_failed_and_the_exit_code(tmp_path):
    ok = run(tmp_path, "print('fine')")
    assert (ok["result"], ok["exit_code"], ok["output"]) == ("passed", "0", "fine")
    assert float(ok["seconds"]) >= 0 and "." in ok["seconds"]
    bad = run(tmp_path, "import sys\nprint('nope', file=sys.stderr)\nsys.exit(3)")
    assert (bad["result"], bad["exit_code"], bad["output"]) == ("failed", "3", "nope")


def test_a_test_that_runs_past_its_limit_times_out_and_its_whole_group_is_gone(tmp_path):
    pidfile = tmp_path / "pids"
    body = (f"import subprocess, sys, time, os\n"
            f"c = subprocess.Popen(['sleep', '60'])\n"
            f"open({str(pidfile)!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}')\n"
            f"time.sleep(60)\n")
    started = time.monotonic()
    r = run(tmp_path, body, limit=1)
    assert r["result"] == "timed out" and r["exit_code"] == ""
    assert time.monotonic() - started < 20
    for pid in map(int, pidfile.read_text().split()):
        deadline = time.monotonic() + 5
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(pid)


def test_a_test_that_ignores_the_stop_signal_is_killed(tmp_path, monkeypatch):
    monkeypatch.setattr(demotests, "GRACE", 1)
    r = run(tmp_path, "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)", limit=1)
    assert r["result"] == "timed out"


def test_a_stop_signal_stops_the_whole_group_and_leaves_no_result(tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(demotests, "GRACE", 1)
    pidfile = tmp_path / "pids"
    body = (f"import subprocess, time, os\n"
            f"c = subprocess.Popen(['sleep', '60'])\n"
            f"open({str(pidfile)!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}')\n"
            f"time.sleep(60)\n")
    stop = threading.Event()
    threading.Timer(1.0, stop.set).start()
    started = time.monotonic()
    with pytest.raises(demotests.TestStopped):
        run_test(Test(STEP, sh(script(tmp_path, body)), 60), tmp_path, stop)
    assert time.monotonic() - started < 15
    for pid in map(int, pidfile.read_text().split()):
        deadline = time.monotonic() + 5
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(pid)


def test_a_stop_signal_that_never_comes_changes_nothing(tmp_path):
    import threading
    stop = threading.Event()
    ok = run_test(Test(STEP, sh(script(tmp_path, "print('fine')")), 30), tmp_path, stop)
    assert (ok["result"], ok["output"]) == ("passed", "fine")
    slow = run_test(Test(STEP, sh(script(tmp_path, "import time\ntime.sleep(30)", "s.py")), 1), tmp_path, stop)
    assert slow["result"] == "timed out"


# ---- the output ------------------------------------------------------------------------------

def test_a_chatty_test_keeps_only_the_last_whole_lines_within_the_cap(tmp_path):
    r = run(tmp_path, "for i in range(20000):\n    print('line number', i)")
    out = r["output"]
    assert len(out) <= demotests.OUTPUT_MAX
    lines = out.split("\n")
    assert lines[-1] == "line number 19999"
    assert all(l.startswith("line number ") and l.split()[-1].isdigit() for l in lines)  # no cut line
    nums = [int(l.split()[-1]) for l in lines]
    assert nums == list(range(nums[0], 20000))
    assert len(out) > demotests.OUTPUT_MAX - 40  # as many lines as fit


def test_control_characters_go_and_newlines_and_tabs_stay(tmp_path):
    r = run(tmp_path, "import sys\nsys.stdout.buffer.write(b'a\\x00b\\x07\\tc\\r\\n\\x1b[31mred\\x1b[0m\\nend\\xff\\n')")
    assert r["output"] == "ab\tc\nred\nend�"


def test_secret_shapes_and_secret_named_variables_are_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_SERVICE_TOKEN", "hunter2hunter2")
    monkeypatch.setenv("SHORT_KEY", "abc")
    body = ("print('key sk-ant-api03-AbC_dEf-123 end')\nprint('gh ghp_abcdef123456 end')\n"
            "print('pat github_pat_11AAA_bbb end')\nprint('slack xoxb-123-abc end')\nprint('aws AKIAABCDEFGHIJKLMNOP end')\n"
            "import os\nprint('value', os.environ.get('MY_SERVICE_TOKEN', 'x'))\nprint('short abc')")
    # the test itself does not get the variable (allowlist), so print the parent's value straight
    body += "\nprint('hunter2hunter2 printed')"
    out = run(tmp_path, body)["output"]
    for secret in ("sk-ant-", "ghp_", "github_pat_", "xoxb-", "AKIAABC", "hunter2"):
        assert secret not in out
    assert out.count("[hidden]") == 6 and "short abc" in out


# ---- the environment -------------------------------------------------------------------------

def test_the_test_gets_an_allowlist_and_no_secrets(tmp_path, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "GITHUB_TOKEN", "CLAUDE_CODE_ENTRYPOINT", "RELATE_SWITCHES_ON"):
        monkeypatch.setenv(name, "made-up-value-12345")
    r = run(tmp_path, "import os\nfor k in sorted(os.environ):\n    print(k)")
    names = set(r["output"].split("\n"))
    assert {"DEMO_TEST_STEP", "DEMO_TEST_CHECKOUT", "CI", "RELATE_NO_BROWSER", "PATH"} <= names
    assert not names & {"ANTHROPIC_API_KEY", "GITHUB_TOKEN", "CLAUDE_CODE_ENTRYPOINT", "RELATE_SWITCHES_ON"}
    allowed = set(demotests.ENV_ALLOWED) | {"DEMO_TEST_STEP", "DEMO_TEST_CHECKOUT", "CI", "RELATE_NO_BROWSER",
                                            "PWD", "SHLVL", "_", "OLDPWD", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
    assert names <= allowed | {n for n in names if n.startswith("LC_")}


def test_the_step_and_checkout_are_passed_and_the_test_runs_in_the_checkout(tmp_path):
    r = run(tmp_path, "import os\nprint(os.environ['DEMO_TEST_STEP'], os.getcwd() == os.environ['DEMO_TEST_CHECKOUT'])",
            step="demostep-x-s9")
    assert r["output"] == "demostep-x-s9 True"


# ---- commit and dirty ------------------------------------------------------------------------

def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


def test_commit_and_dirty_in_a_repo_and_outside_one(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    assert demotests.commit_of(outside) == ("", "no")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    assert demotests.commit_of(repo) == ("", "no")   # no commit yet
    (repo / "a.txt").write_text("a")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-qm", "one")
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert demotests.commit_of(repo) == (head, "no")
    (repo / "untracked.txt").write_text("x")
    assert demotests.commit_of(repo) == (head, "no")  # untracked files do not count
    (repo / "a.txt").write_text("changed")
    assert demotests.commit_of(repo) == (head, "yes")
    r = run_test(Test(STEP, "true", 10), repo)
    assert (r["commit"], r["dirty"]) == (head, "yes")


def test_commit_is_read_before_the_test_runs(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a.txt").write_text("a")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-qm", "one")
    r = run_test(Test(STEP, "echo more >> a.txt", 10), repo)
    assert r["dirty"] == "no"
    assert demotests.commit_of(repo)[1] == "yes"


def test_checkout_of_is_the_git_top_folder_or_the_folder(tmp_path):
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    git(repo, "init", "-q")
    assert demotests.checkout_of(repo / "sub") == repo.resolve()
    assert demotests.checkout_of(tmp_path / "repo" / "sub").is_dir()
    plain = tmp_path / "plain"
    plain.mkdir()
    assert demotests.checkout_of(plain) == plain.resolve()


# ---- the tests file --------------------------------------------------------------------------

def test_a_good_file_loads_with_defaults(tmp_path):
    write_tests(tmp_path, '[steps."demostep-maya-s1"]\nrun = "pytest -q"\n\n[steps."demostep-maya-s2"]\nrun = "true"\nlimit = 900\n')
    tests = load_tests(tmp_path)
    assert tests["demostep-maya-s1"] == Test("demostep-maya-s1", "pytest -q", 120)
    assert tests["demostep-maya-s2"].limit == 900


BAD = [
    ('[x]\ny = 1\n', "top-level key 'x'"),
    ('x = =', "not valid TOML"),
    ('[steps."maya-s1"]\nrun = "true"\n', "'maya-s1' is not a demo step id"),
    ('[steps."demostep-"]\nrun = "true"\n', "is not a demo step id"),
    ('[steps."demostep-Maya"]\nrun = "true"\n', "is not a demo step id"),
    ('[steps."demostep-a"]\nlimit = 5\n', "step demostep-a needs run"),
    ('[steps."demostep-a"]\nrun = 5\n', "step demostep-a needs run"),
    ('[steps."demostep-a"]\nrun = "  "\n', "step demostep-a has an empty run"),
    ('[steps."demostep-a"]\nrun = "a\\nb"\n', "run must be one line"),
    (f'[steps."demostep-a"]\nrun = "{"x" * 2001}"\n', "over 2000 characters"),
    ('[steps."demostep-a"]\nrun = "true"\nlimit = 0\n', "limit must be"),
    ('[steps."demostep-a"]\nrun = "true"\nlimit = 901\n', "limit must be"),
    ('[steps."demostep-a"]\nrun = "true"\nlimit = "5"\n', "limit must be"),
    ('[steps."demostep-a"]\nrun = "true"\nlimit = true\n', "limit must be"),
    ('[steps."demostep-a"]\nrun = "true"\nenv = "x"\n', "step demostep-a has the key 'env'"),
    ('[steps]\n"demostep-a" = 3\n', "must be a table"),
    ('steps = 3\n', "steps must be a table"),
]


@pytest.mark.parametrize("text,reason", BAD)
def test_every_refusal_of_the_tests_file(tmp_path, text, reason):
    write_tests(tmp_path, text)
    with pytest.raises(DemoTestsError) as e:
        load_tests(tmp_path)
    assert reason in str(e.value) and "\n" not in str(e.value)


def test_a_missing_file_is_refused_in_plain_words(tmp_path):
    with pytest.raises(DemoTestsError) as e:
        load_tests(tmp_path)
    assert str(e.value) == "no demo tests in this checkout: demo-tests/tests.toml is missing"


# ---- the record ------------------------------------------------------------------------------

def test_the_record_holds_the_result_and_never_the_command_or_at(tmp_path):
    r = {"result": "failed", "exit_code": "1", "seconds": "0.4", "output": "boom", "commit": "abc", "dirty": "no"}
    add, link = demotests.testrun_actions("laptop", STEP, r)
    assert add["action"] == "add_item" and add["kind"] == "TestRun"
    assert add["item_id"].startswith("testrun-laptop-") and len(add["item_id"]) == len("testrun-laptop-") + 8
    assert set(add["fields"]) == {"result", "commit", "dirty", "seconds", "exit_code", "output"}
    assert "at" not in add["fields"]
    assert link == {"action": "add_link", "link": "OF", "from_id": add["item_id"], "to_id": STEP}
    again = demotests.testrun_actions("laptop", STEP, r)
    assert again[0]["item_id"] != add["item_id"]


def test_the_seam_constants_are_unchanged():
    assert demotests.KIND == "TestRun" and demotests.OUTPUT_MAX == 2000 and demotests.SWITCH == "demo_tests"
