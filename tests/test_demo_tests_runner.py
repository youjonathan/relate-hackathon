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
STEP = "demostep-jonathan-s1"


@pytest.fixture(autouse=True)
def lock_folder(tmp_path_factory, monkeypatch):
    """The lock files go in a folder of the test's own, never in the real home."""
    folder = tmp_path_factory.mktemp("locks") / "demo-tests"
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, str(folder))
    return folder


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
    assert names <= allowed | {"DEMO_TEST_STILL"} | {n for n in names if n.startswith("LC_")}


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
    write_tests(tmp_path, '[steps."demostep-jonathan-s1"]\nrun = "pytest -q"\n\n[steps."demostep-jonathan-s2"]\nrun = "true"\nlimit = 900\n')
    tests = load_tests(tmp_path)
    assert tests["demostep-jonathan-s1"] == Test("demostep-jonathan-s1", "pytest -q", 120)
    assert tests["demostep-jonathan-s2"].limit == 900


BAD = [
    ('[x]\ny = 1\n', "top-level key 'x'"),
    ('x = =', "not valid TOML"),
    ('[steps."jonathan-s1"]\nrun = "true"\n', "'jonathan-s1' is not a demo step id"),
    ('[steps."demostep-"]\nrun = "true"\n', "is not a demo step id"),
    ('[steps."demostep-Jonathan"]\nrun = "true"\n', "is not a demo step id"),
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


# ---- an interrupt stops the whole group ------------------------------------------------------

def wait_for(path, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip().count(" ") >= 1:
            return
        time.sleep(0.05)
    raise AssertionError(f"{path} never filled")


GROUP_BODY = ("import subprocess, time, os\nc = subprocess.Popen(['sleep', '60'])\n"
              "open({pidfile!r}, 'w').write(f'{{os.getpid()}} {{c.pid}}')\ntime.sleep(60)\n")


def test_an_interrupt_while_a_test_runs_stops_its_whole_group_and_is_raised_again(tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(demotests, "GRACE", 1)
    pidfile = tmp_path / "pids"
    test = Test(STEP, sh(script(tmp_path, GROUP_BODY.format(pidfile=str(pidfile)))), 60)
    main_thread = threading.main_thread()
    real_wait = subprocess.Popen.wait
    state = {"raised": False}

    def wait(self, timeout=None):  # Ctrl-C arrives in the middle of the runner's wait, once the test is up
        if not state["raised"] and pidfile.exists() and pidfile.read_text().count(" "):
            state["raised"] = True
            raise KeyboardInterrupt
        return real_wait(self, timeout=timeout)
    monkeypatch.setattr(subprocess.Popen, "wait", wait)
    with pytest.raises(KeyboardInterrupt):
        run_test(test, tmp_path)
    assert state["raised"] and main_thread is threading.current_thread()
    for pid in map(int, pidfile.read_text().split()):
        deadline = time.monotonic() + 5
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(pid)


def test_a_real_sigint_to_a_command_running_a_test_leaves_nothing_alive(tmp_path):
    pidfile = tmp_path / "pids"
    # A child inherits an ignored SIGINT (a shell's background job, `nohup`) and Python then installs no
    # KeyboardInterrupt handler: the child puts the default back, as a command run from a terminal has it.
    code = ("import signal, sys\nsignal.signal(signal.SIGINT, signal.default_int_handler)\n"
            "from gatekeeper import demotests\n"
            f"t = demotests.Test('demostep-x-s1', {sh(script(tmp_path, GROUP_BODY.format(pidfile=str(pidfile))))!r}, 60)\n"
            f"demotests.run_test(t, {str(tmp_path)!r})\n")
    p = subprocess.Popen([PY, "-c", code], env={**os.environ, "PYTHONPATH": str(Path(demotests.__file__).parent.parent)})
    try:
        wait_for(pidfile)
        os.kill(p.pid, signal.SIGINT)
        p.wait(timeout=30)
        assert p.returncode != 0
        for pid in map(int, pidfile.read_text().split()):
            deadline = time.monotonic() + 5
            while alive(pid) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert not alive(pid)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        if pidfile.exists():
            for pid in map(int, pidfile.read_text().split()):
                if alive(pid):
                    os.kill(pid, signal.SIGKILL)


def test_a_test_leaves_nothing_in_its_group_when_it_ends(tmp_path):
    pidfile = tmp_path / "bg"
    r = run(tmp_path, ("import subprocess, sys\n"
                       "c = subprocess.Popen(['sleep', '60'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                       f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n"))
    assert r["result"] == "passed"
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 5
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not alive(pid)


# ---- more secret shapes, and the checkout's own .env values -----------------------------------

def test_more_secret_shapes_are_hidden(tmp_path):
    key_block = ("-----BEGIN RSA PRIVATE KEY-----\\nMIIEowIBAAKCAQEAmadeupmadeup\\nline2madeup\\n"
                 "-----END RSA PRIVATE KEY-----")
    body = ("print('proj sk-proj-AbCdEfGhIjKlMnOpQrSt12_-xyz end')\n"
            "print('plain sk-abcdefghijklmnopqrstuvwx end')\n"
            "print('short sk-abc end')\n"
            f"print('google AIza{'a1B2c3D4e5' * 3}x_-yz end')\n"
            "print('stripe sk_live_AbCdEf123456 sk_test_abc123 rk_live_zzz999 rk_test_qq11 end')\n"
            f"print('{key_block}')\n"
            "print('after the block')\n"
            "print('open -----BEGIN PRIVATE KEY-----\\nsecretbody\\nmore secretbody')")
    out = run(tmp_path, body)["output"]
    for leaked in ("sk-proj", "AbCdEfGhIj", "abcdefghijklmnopqrstuvwx", "AIza", "sk_live", "sk_test", "rk_live",
                   "rk_test", "MIIEow", "line2madeup", "BEGIN", "END RSA", "secretbody"):
        assert leaked not in out, leaked
    assert "short sk-abc end" in out and "after the block" in out and "stripe [hidden] [hidden]" in out


def test_a_private_key_whose_start_was_cut_off_is_hidden_to_its_end():
    out = demotests.clean_output(b"cutmadeupbody\nmore\n-----END PRIVATE KEY-----\nfine line\n")
    assert out == "[hidden]\nfine line"


def test_values_in_the_checkouts_own_env_files_are_hidden_and_never_kept(tmp_path):
    (tmp_path / ".env").write_text("# a comment\nPLAIN=plainvalue123\nexport EXPORTED=exportedvalue1\n"
                                   'QUOTED="quoted value 99"\nSINGLE=\'singlequote77\'\nSHORT=abc\nEMPTY=\n'
                                   "INLINE=inlinevalue55 # note\nnot a line\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("OTHER=otherlocalvalue1\n", encoding="utf-8")
    (tmp_path / ".envrc").write_text("NOPE=notanenvfile123\n", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / ".env").write_text("DEEP=deepfolderval12\n", encoding="utf-8")
    values = demotests.env_file_values(tmp_path)
    assert set(values) == {"plainvalue123", "exportedvalue1", "quoted value 99", "singlequote77", "inlinevalue55",
                           "otherlocalvalue1"}
    assert [len(v) for v in values] == sorted((len(v) for v in values), reverse=True)  # longest first
    body = ("print('a plainvalue123 b exportedvalue1 c quoted value 99 d singlequote77 e inlinevalue55')\n"
            "print('f otherlocalvalue1 g abc h notanenvfile123 i deepfolderval12 j')")
    r = run(tmp_path, body)
    out = r["output"]
    for leaked in ("plainvalue123", "exportedvalue1", "quoted value 99", "singlequote77", "inlinevalue55",
                   "otherlocalvalue1"):
        assert leaked not in out
    assert "g abc h notanenvfile123 i deepfolderval12 j" in out and out.count("[hidden]") == 6
    assert "plainvalue123" not in repr(r)


def test_a_missing_or_unreadable_env_file_changes_nothing(tmp_path):
    (tmp_path / ".env").mkdir()  # a folder, not a file
    assert demotests.env_file_values(tmp_path) == []
    assert demotests.env_file_values(tmp_path / "nope") == []


# ---- git never takes an optional lock ---------------------------------------------------------

def test_every_git_command_the_runner_runs_sets_optional_locks_off(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "git.log"
    fake = bin_dir / "git"
    fake.write_text(f'#!/bin/sh\necho "$GIT_OPTIONAL_LOCKS $*" >> {log}\n'
                    'case "$*" in *--show-toplevel*) pwd;; *HEAD*) echo abc123;; esac\nexit 0\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("GIT_OPTIONAL_LOCKS", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    demotests.checkout_of(work)
    assert demotests.commit_of(work)[0] == "abc123"
    lines = log.read_text().splitlines()
    assert len(lines) == 3 and any("status" in l for l in lines)
    assert all(l.startswith("0 ") for l in lines)


# ---- one test at a time per checkout ---------------------------------------------------------

def test_two_tests_on_one_checkout_never_overlap_and_both_finish(tmp_path):
    import threading
    mark = tmp_path / "marks"
    body = ("import time\nf = open({m!r}, 'a')\nf.write('start\\n'); f.flush()\ntime.sleep(0.8)\n"
            "f.write('end\\n'); f.flush()\n").format(m=str(mark))
    path = script(tmp_path, body)
    results = []
    threads = [threading.Thread(target=lambda: results.append(run_test(Test(STEP, sh(path), 30), tmp_path)))
               for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert [r["result"] for r in results] == ["passed", "passed"]
    assert mark.read_text().split() == ["start", "end", "start", "end"]


def test_the_lock_is_by_checkout_and_kept_outside_it(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert demotests._lock_path(a) != demotests._lock_path(b)
    assert demotests._lock_path(a) == demotests._lock_path(a / ".." / "a")
    assert tmp_path not in demotests._lock_path(a).parents
    assert demotests._lock_path(a).parent == demotests._lock_folder()
    held = demotests._take_lock(a, None)
    try:
        assert demotests.checkout_busy(a) and not demotests.checkout_busy(b)
        r = run_test(Test(STEP, "true", 10), b)  # another checkout is not held up
        assert r["result"] == "passed"
    finally:
        os.close(held)
    assert not demotests.checkout_busy(a)
    assert list(a.iterdir()) == []


def test_a_caller_waiting_for_the_lock_honours_stop_and_runs_nothing(tmp_path):
    import threading
    marker = tmp_path / "ran"
    held = demotests._take_lock(tmp_path, None)
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    started = time.monotonic()
    try:
        with pytest.raises(demotests.TestStopped):
            run_test(Test(STEP, f"touch {marker}", 10), tmp_path, stop)
        assert time.monotonic() - started < 10 and not marker.exists()
    finally:
        os.close(held)


def test_a_waiting_caller_goes_on_when_the_holder_lets_go(tmp_path):
    import threading
    held = demotests._take_lock(tmp_path, None)
    threading.Timer(0.5, lambda: os.close(held)).start()
    r = run_test(Test(STEP, "echo fine", 10), tmp_path, threading.Event())
    assert (r["result"], r["output"]) == ("passed", "fine")


def test_the_lock_is_let_go_after_a_timeout_a_stop_and_an_interrupt(tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(demotests, "GRACE", 1)
    run_test(Test(STEP, "sleep 30", 1), tmp_path)
    assert not demotests.checkout_busy(tmp_path)
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    with pytest.raises(demotests.TestStopped):
        run_test(Test(STEP, "sleep 30", 30), tmp_path, stop)
    assert not demotests.checkout_busy(tmp_path)
    monkeypatch.setattr(demotests, "commit_of", lambda c: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        run_test(Test(STEP, "true", 5), tmp_path)
    assert not demotests.checkout_busy(tmp_path)


# ---- the lock: one fixed folder of the user's own, opened without following a symlink -----------

def test_the_lock_folder_does_not_depend_on_tmpdir_and_is_the_users_own(monkeypatch, tmp_path):
    import pwd
    monkeypatch.delenv(demotests.LOCK_DIR_ENV)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    monkeypatch.setenv("TMPDIR", str(tmp_path / "one"))
    first = demotests._lock_path(tmp_path)
    monkeypatch.setenv("TMPDIR", str(tmp_path / "two"))
    monkeypatch.setenv("HOME", str(tmp_path / "otherhome"))
    assert demotests._lock_path(tmp_path) == first and home in first.parents
    assert first.parent.name == "demo-tests" and demotests.PRODUCT_NAME in first.parent.parts
    monkeypatch.setattr(sys, "platform", "linux")
    assert demotests._lock_path(tmp_path).parent == home / ".cache" / demotests.PRODUCT_NAME / "demo-tests"
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert demotests._lock_path(tmp_path).parent == tmp_path / "xdg" / demotests.PRODUCT_NAME / "demo-tests"


def test_two_tmpdirs_take_the_same_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path / "one"))
    held = demotests._take_lock(tmp_path, None)
    try:
        monkeypatch.setenv("TMPDIR", str(tmp_path / "two"))
        assert demotests.checkout_busy(tmp_path)
    finally:
        os.close(held)


def test_the_lock_folder_is_made_private_and_the_file_has_mode_0600(tmp_path, lock_folder):
    held = demotests._take_lock(tmp_path, None)
    try:
        assert lock_folder.stat().st_mode & 0o777 == 0o700
        assert demotests._lock_path(tmp_path).stat().st_mode & 0o777 == 0o600
    finally:
        os.close(held)


def test_a_symlink_at_the_lock_path_is_refused_and_its_target_never_made(tmp_path, lock_folder):
    lock_folder.mkdir(mode=0o700)
    target = tmp_path / "victim"
    demotests._lock_path(tmp_path).symlink_to(target)
    with pytest.raises(DemoTestsError, match="symlink"):
        demotests._take_lock(tmp_path, None)
    assert not target.exists()
    assert demotests.checkout_busy(tmp_path) is False


def test_a_symlinked_lock_folder_is_refused(tmp_path, lock_folder):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    lock_folder.symlink_to(real)
    with pytest.raises(DemoTestsError, match="symlink"):
        demotests._take_lock(tmp_path, None)
    assert list(real.iterdir()) == []


def test_a_lock_folder_open_to_others_or_not_ours_is_refused(tmp_path, lock_folder, monkeypatch):
    lock_folder.mkdir(mode=0o700)
    lock_folder.chmod(0o770)
    with pytest.raises(DemoTestsError, match="private folder"):
        demotests._take_lock(tmp_path, None)
    lock_folder.chmod(0o700)
    monkeypatch.setattr(os, "getuid", lambda: os.stat(lock_folder).st_uid + 1)  # another user is "us"
    with pytest.raises(DemoTestsError, match="private folder"):
        demotests._take_lock(tmp_path, None)
    with pytest.raises(DemoTestsError):
        run_test(Test(STEP, "true", 5), tmp_path)


# ---- more of what is hidden ----------------------------------------------------------------------

def test_env_values_are_read_as_dotenv_reads_them(tmp_path):
    (tmp_path / ".env").write_text(
        'DB_PASSWORD="pa\\"ssw0rd123"\n'
        'MULTI="firstlineofkey\\nsecondlineofkey\\nshort"\n'
        'SLASH="back\\\\slashvalue1"\n'
        "LITERAL='no\\nescape here'\n"
        'REAL="realbreakone1\nrealbreaktwo2"\n'
        "BARE=barevalue123 # comment here\n", encoding="utf-8")
    values = set(demotests.env_file_values(tmp_path))
    assert values == {'pa"ssw0rd123', "firstlineofkey\nsecondlineofkey\nshort", "firstlineofkey", "secondlineofkey",
                      "back\\slashvalue1", "no\\nescape here", "realbreakone1\nrealbreaktwo2", "realbreakone1",
                      "realbreaktwo2", "barevalue123"}
    body = ("print('x pa\\\"ssw0rd123 y')\nprint('firstlineofkey')\nprint('mid')\nprint('secondlineofkey')\n"
            "print('z barevalue123 w')")
    out = run(tmp_path, body)["output"]
    assert "ssw0rd123" not in out and "lineofkey" not in out and out.count("[hidden]") >= 3
    assert "mid" in out


def test_placeholder_env_files_are_not_read(tmp_path):
    for name in (".env.example", ".env.sample", ".env.template", ".env.dist", ".env.production.example"):
        (tmp_path / name).write_text("MODE=production\nHOST=localhost-name\n", encoding="utf-8")
    (tmp_path / ".env").write_text("REAL=realsecretvalue1\n", encoding="utf-8")
    assert demotests.env_file_values(tmp_path) == ["realsecretvalue1"]
    out = run(tmp_path, "print('production localhost-name')")["output"]
    assert out == "production localhost-name"


def test_pgp_keys_hf_tokens_and_url_passwords_are_hidden():
    pgp = "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\nmadeupbodyline\nmore\n-----END PGP " + "PRIVATE KEY BLOCK-----"
    hf = "hf_" + "aB3dE5gH7jK9" * 3
    raw = (f"before\n{pgp}\nafter\ntoken {hf} end\nshort hf_abc end\n"
           "db postgres://admin:s3cr3t-pw!@db.example.com:5432/app and https://plain.example.com/x "
           "and user@host.example.com\n")
    out = demotests.clean_output(raw.encode())
    for leaked in ("madeupbodyline", "BEGIN", "aB3dE5", "s3cr3t"):
        assert leaked not in out, leaked
    assert "short hf_abc end" in out and "after" in out
    assert "postgres://admin:[hidden]@db.example.com:5432/app" in out
    assert "https://plain.example.com/x and user@host.example.com" in out


def test_values_under_8_characters_stay_shown(tmp_path):
    (tmp_path / ".env").write_text("PORT=5432\nNAME=abcdefg\n", encoding="utf-8")
    assert demotests.env_file_values(tmp_path) == []
    assert run(tmp_path, "print('5432 abcdefg')")["output"] == "5432 abcdefg"
