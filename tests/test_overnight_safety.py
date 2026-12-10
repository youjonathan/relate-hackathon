"""What keeps a helper from the person's git login, and the token out of files."""

import os
import socket
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pathlib import Path

from gatekeeper.overnight import safety

COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com")
SECRET = "sk-test-0123456789abcdefghij"


def run_git(*args, cwd, env, check=False):
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60, check=check)


@pytest.fixture
def person_env(tmp_path):
    """A made-up person's Mac: a HOME whose git config uses the `store` helper over a file of passwords, an
    agent socket, and tokens."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[credential]\n\thelper = store\n")
    (home / ".git-credentials").write_text("http://jonathan:hunter2@127.0.0.1\n")
    return {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1",
            "SSH_AUTH_SOCK": "/tmp/agent.sock", "GH_TOKEN": "g1", "GITHUB_TOKEN": "g2", "GH_ENTERPRISE_TOKEN": "g3",
            "GITHUB_ENTERPRISE_TOKEN": "g4", "GIT_ASKPASS": "/bin/true", "SSH_ASKPASS": "/bin/true"}


def test_scrub_logins_removes_every_login_and_sets_the_blocks(person_env):
    env = safety.scrub_logins(person_env)
    for name in safety.LOGIN_NAMES:
        assert name not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    ssh = env["GIT_SSH_COMMAND"]
    for part in ("-F /dev/null", "BatchMode=yes", "IdentitiesOnly=yes", "IdentityAgent=none", "IdentityFile=/dev/null"):
        assert part in ssh
    assert "SSH_AUTH_SOCK" in person_env  # a new dict: the one given is not changed


def test_scrub_logins_keeps_the_git_config_already_there(person_env):
    person_env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.pager", GIT_CONFIG_VALUE_0="cat")
    env = safety.scrub_logins(person_env)
    assert env["GIT_CONFIG_COUNT"] == "2"
    assert (env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]) == ("core.pager", "cat")
    assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("credential.helper", "")
    assert run_git("config", "--get", "core.pager", cwd=None, env=env).stdout.strip() == "cat"


def test_no_credential_helper_is_left_in_the_scrubbed_environment(person_env, tmp_path):
    before = run_git("config", "--get-all", "credential.helper", cwd=tmp_path, env=person_env).stdout.split()
    assert before == ["store"]
    after = run_git("config", "--get-all", "credential.helper", cwd=tmp_path, env=safety.scrub_logins(person_env))
    values = after.stdout.splitlines()
    # git reads the list in order and an empty value empties it: what counts is what follows the last one
    usable = values[len(values) - values[::-1].index(""):] if "" in values else values
    assert "" in values and usable == []


class Remote(BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        type(self).seen.append(self.headers.get("Authorization"))
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="x"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *args):
        pass


@pytest.fixture
def web_remote():
    Remote.seen = []
    server = HTTPServer(("127.0.0.1", 0), Remote)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/repo.git", Remote.seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def make_repo(folder, env):
    folder.mkdir()
    run_git("init", "-q", "-b", "main", cwd=folder, env=env, check=True)
    (folder / "a.txt").write_text("a\n")
    run_git("add", ".", cwd=folder, env=env, check=True)
    run_git(*COMMIT, "commit", "-qm", "one", cwd=folder, env=env, check=True)


def test_a_push_over_the_web_fails_without_asking_and_sends_no_password(person_env, tmp_path, web_remote):
    url, seen = web_remote
    host = url.split("//")[1].split("/")[0]
    (tmp_path / "home" / ".git-credentials").write_text(f"http://jonathan:hunter2@{host}\n")
    make_repo(tmp_path / "repo", person_env)
    # the control: the person's own environment does send the stored password
    run_git("push", url, "main", cwd=tmp_path / "repo", env=person_env)
    assert any(h and h.startswith("Basic ") for h in seen), "the control did not use the stored login"
    seen.clear()
    done = run_git("push", url, "main", cwd=tmp_path / "repo", env=safety.scrub_logins(person_env))
    assert done.returncode != 0
    assert "terminal prompts disabled" in done.stderr or "Authentication failed" in done.stderr or "could not read" in done.stderr
    assert not any(seen), "a login was sent"


def test_a_push_to_a_local_file_remote_still_works(person_env, tmp_path):
    env = safety.scrub_logins(person_env)
    make_repo(tmp_path / "repo", env)
    bare = tmp_path / "remote.git"
    run_git("init", "-q", "--bare", str(bare), cwd=tmp_path, env=env, check=True)
    done = run_git("push", f"file://{bare}", "main", cwd=tmp_path / "repo", env=env)
    assert done.returncode == 0, done.stderr
    assert "refs/heads/main" in run_git("--git-dir", str(bare), "for-each-ref", cwd=tmp_path, env=env).stdout


def test_a_push_over_ssh_has_no_key_or_agent(person_env, tmp_path):
    env = safety.scrub_logins(person_env)
    make_repo(tmp_path / "repo", env)
    done = run_git("push", "ssh://git@127.0.0.1:9/x.git", "main", cwd=tmp_path / "repo", env=env)
    assert done.returncode != 0


def test_stored_token_is_read_once_and_kept(monkeypatch):
    calls = []
    monkeypatch.setattr(safety, "_token", safety._UNSET)
    monkeypatch.setattr(safety.claude_token, "read_token", lambda *a, **k: calls.append(1) or SECRET)
    assert safety.stored_token() == SECRET and safety.stored_token() == SECRET
    assert len(calls) == 1
    monkeypatch.setattr(safety, "_token", safety._UNSET)
    monkeypatch.setattr(safety.claude_token, "read_token", lambda *a, **k: None)
    assert safety.stored_token() is None


def test_files_holding_finds_staged_and_untracked_files_not_ignored_ones(tmp_path):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(tmp_path)}
    make_repo(tmp_path / "repo", env)
    repo = tmp_path / "repo"
    (repo / ".gitignore").write_text("*.log\n")
    (repo / "staged.txt").write_text(f"key={SECRET}\n")
    run_git("add", "staged.txt", cwd=repo, env=env, check=True)
    (repo / "untracked.env").write_text(SECRET)
    (repo / "ignored.log").write_text(SECRET)
    (repo / "clean.txt").write_text("nothing here\n")
    assert safety.files_holding(repo, SECRET) == ["staged.txt", "untracked.env"]
    assert safety.files_holding(repo, "") == []


def test_a_failed_token_read_is_not_kept(monkeypatch):
    answers = iter([None, SECRET])
    monkeypatch.setattr(safety, "_token", safety._UNSET)
    monkeypatch.setattr(safety.claude_token, "read_token", lambda *a, **k: next(answers))
    assert safety.stored_token() is None  # one failed read does not switch the check off for the night
    assert safety.stored_token() == SECRET and safety.stored_token() == SECRET


def test_scrub_logins_removes_the_registry_logins_and_the_npm_user_config():
    names = ("NPM_TOKEN", "NODE_AUTH_TOKEN", "YARN_NPM_AUTH_TOKEN", "TWINE_PASSWORD", "PYPI_TOKEN", "CARGO_REGISTRY_TOKEN")
    env = safety.scrub_logins({**{n: "x" for n in names}, "PATH": "/bin", "NPM_CONFIG_USERCONFIG": "/home/x/.npmrc"})
    assert not set(names) & set(env)
    assert env["NPM_CONFIG_USERCONFIG"] == "/dev/null" and env["PATH"] == "/bin"


def test_the_token_is_never_in_a_git_argument_list(tmp_path, monkeypatch):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(tmp_path)}
    make_repo(tmp_path / "repo", env)
    repo = tmp_path / "repo"
    (repo / "staged.txt").write_text(f"key={SECRET}\n")
    run_git("add", "staged.txt", cwd=repo, env=env, check=True)
    run_git("-c", "user.name=t", "-c", "user.email=t@e.com", "commit", "-qm", "m", cwd=repo, env=env, check=True)
    seen = []
    real = subprocess.run
    monkeypatch.setattr(safety.subprocess, "run", lambda argv, *a, **k: seen.append(list(argv)) or real(argv, *a, **k))
    assert safety.files_holding(repo, SECRET) == ["staged.txt"]  # the index holds it
    (repo / "again.txt").write_text(SECRET)
    run_git("add", "again.txt", cwd=repo, env=env, check=True)
    assert safety.files_holding(repo, SECRET) == ["again.txt", "staged.txt"]
    assert safety.history_holds(repo, "HEAD~1", "HEAD", SECRET) is True
    assert seen and not any(SECRET in part for argv in seen for part in argv)


def test_history_holds_reads_the_commits_since_the_base(tmp_path):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(tmp_path)}
    repo = tmp_path / "repo"
    make_repo(repo, env)
    base = run_git("rev-parse", "HEAD", cwd=repo, env=env).stdout.strip()
    (repo / "leak.txt").write_text(SECRET)
    run_git("add", "leak.txt", cwd=repo, env=env, check=True)
    run_git("-c", "user.name=t", "-c", "user.email=t@e.com", "commit", "-qm", "add", cwd=repo, env=env, check=True)
    run_git("rm", "-q", "leak.txt", cwd=repo, env=env, check=True)  # removed again: the history still holds it
    run_git("-c", "user.name=t", "-c", "user.email=t@e.com", "commit", "-qm", "gone", cwd=repo, env=env, check=True)
    assert safety.history_holds(repo, base, "HEAD", SECRET) is True
    assert safety.history_holds(repo, "HEAD", "HEAD", SECRET) is False
    assert safety.history_holds(repo, base, "HEAD", "") is False


# ---- the test command's own sandbox (macOS `sandbox-exec`) ---------------------------------

needs_sandbox = pytest.mark.skipif(not os.access(safety.SANDBOX_EXEC, os.X_OK), reason="no sandbox-exec on this machine")


def run_boxed(command, worktree, home, temp):
    argv = safety.sandboxed_command(command, worktree, home=home, temp=temp)
    assert argv and argv[0] == safety.SANDBOX_EXEC
    return subprocess.run(argv, cwd=worktree, capture_output=True, text=True, timeout=60)


@pytest.fixture
def boxed(tmp_path):
    home, wt, temp = tmp_path / "home", tmp_path / "wt", tmp_path / "tmp"
    for folder in (home / ".ssh", home / "other", wt, temp):
        folder.mkdir(parents=True)
    (home / ".ssh" / "id_made_up").write_text("not a real key\n")
    (home / "other" / "readable").write_text("fine\n")
    return home, wt, temp


@needs_sandbox
def test_the_sandboxed_test_command_cannot_read_a_denied_folder(boxed):
    home, wt, temp = boxed
    denied = run_boxed(f"cat {home}/.ssh/id_made_up", wt, home, temp)
    assert denied.returncode != 0 and "Operation not permitted" in denied.stderr
    assert run_boxed(f"cat {home}/other/readable", wt, home, temp).stdout == "fine\n"


@needs_sandbox
def test_the_sandboxed_test_command_cannot_reach_a_non_local_address(boxed):
    home, wt, temp = boxed
    code = ("import socket\ns = socket.socket(); s.settimeout(5)\n"
            "try:\n    s.connect(('192.0.2.1', 9))\nexcept OSError as e:\n    print(type(e).__name__)\n")
    got = run_boxed(f"{sys.executable} -c \"{code}\"", wt, home, temp)
    assert got.stdout.strip() == "PermissionError", got  # refused outright (a plain run waits or says unreachable)


@needs_sandbox
def test_the_sandboxed_test_command_can_reach_this_computer_and_write_only_in_its_folders(boxed):
    home, wt, temp = boxed
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        code = f"import socket; socket.create_connection(('127.0.0.1', {server.getsockname()[1]}), 5).close(); print('local ok')"
        assert run_boxed(f"{sys.executable} -c \"{code}\"", wt, home, temp).stdout.strip() == "local ok"
    finally:
        server.close()
    own = ("import socket\ns = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1)\n"
           "socket.create_connection(s.getsockname(), 5).close(); print('own ok')")
    assert run_boxed(f"{sys.executable} -c \"{own}\"", wt, home, temp).stdout.strip() == "own ok"  # a test's own server
    inside = run_boxed(f"echo a > inside.txt && echo b > {temp}/t.txt", wt, home, temp)
    assert inside.returncode == 0, inside
    assert (wt / "inside.txt").read_text() == "a\n" and (temp / "t.txt").read_text() == "b\n"
    outside = home / "other" / "written"
    got = run_boxed(f"echo x > {outside}", wt, home, temp)
    assert got.returncode != 0 and not outside.exists()


@needs_sandbox
def test_unittest_still_runs_under_the_sandbox(boxed):
    home, wt, temp = boxed
    (wt / "test_x.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n")
    got = run_boxed(f"{sys.executable} -m unittest -q", wt, home, temp)
    assert got.returncode == 0 and "OK" in got.stderr, got


def test_no_sandbox_exec_gives_no_command(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "SANDBOX_EXEC", str(tmp_path / "missing"))
    assert safety.sandboxed_command("true", tmp_path) is None


def test_the_profile_names_every_login_path_and_the_keychain_service(tmp_path):
    profile = safety.sandbox_profile(tmp_path / "wt", home=tmp_path / "home", temp=tmp_path / "tmp")
    for rel in safety.SECRET_HOME_PATHS:
        assert f'(deny file-read* (subpath "{tmp_path / "home" / rel}"))' in profile
    assert '(deny mach-lookup (global-name "com.apple.SecurityServer"))' in profile


# ---- the sandbox's other ways out (Unix sockets, LaunchServices, launchctl, the git folder) -------

SOCKET_PROBE = ("import socket, sys\ns = socket.socket(socket.AF_UNIX); s.settimeout(5)\n"
                "try:\n    s.connect(sys.argv[1]); print('connected')\nexcept OSError as e:\n    print(type(e).__name__)\n")


def _listening(path):
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    server.listen(4)
    return server


@needs_sandbox
def test_a_unix_socket_outside_the_worktree_and_temp_folder_is_refused_one_inside_is_not():
    short = Path(tempfile.mkdtemp(prefix="gk-", dir="/tmp"))  # a Unix socket path is short
    try:
        home, wt, temp, outside = short / "h", short / "w", short / "t", short / "o"
        for folder in (home, wt, temp, outside):
            folder.mkdir()
        servers = [_listening(outside / "s"), _listening(temp / "s"), _listening(wt / "s")]
        try:
            def probe(path):
                return run_boxed(f"{sys.executable} -c \"{SOCKET_PROBE}\" {path}", wt, home, temp).stdout.strip()
            assert probe(outside / "s") == "PermissionError"
            assert probe(temp / "s") == "connected"
            assert probe(wt / "s") == "connected"
        finally:
            for s in servers:
                s.close()
    finally:
        shutil.rmtree(short, ignore_errors=True)


@needs_sandbox
def test_launchctl_open_osascript_and_docker_cannot_be_started(boxed):
    home, wt, temp = boxed
    for program in ("/bin/launchctl print system", "/usr/bin/open -Ra Safari", "/usr/bin/osascript -e 1"):
        got = run_boxed(program, wt, home, temp)
        assert got.returncode != 0 and "not permitted" in got.stderr.lower(), (program, got)
    fake = temp / "docker"  # a harmless stand-in program named docker: never the real one
    fake.write_text("#!/bin/sh\necho started\n")
    fake.chmod(0o755)
    got = run_boxed(f"{fake} ps", wt, home, temp)
    assert got.returncode != 0 and "started" not in got.stdout, got


@needs_sandbox
def test_launchservices_and_the_security_daemon_cannot_be_looked_up(boxed):
    home, wt, temp = boxed
    code = ("import ctypes, ctypes.util\n"
            "lib = ctypes.CDLL(ctypes.util.find_library('System'))\n"
            "port = ctypes.c_uint(0)\n"
            "lib.bootstrap_look_up.argtypes = [ctypes.c_uint, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint)]\n"
            "boot = ctypes.c_uint(0)\n"
            "lib.task_get_special_port.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]\n"
            "lib.mach_task_self_ = ctypes.c_uint.in_dll(lib, 'mach_task_self_')\n"
            "lib.task_get_special_port(lib.mach_task_self_, 4, ctypes.byref(boot))\n"
            "for name in sys.argv[1:]:\n"
            "    print(name, lib.bootstrap_look_up(boot, name.encode(), ctypes.byref(port)))\n")
    names = ["com.apple.coreservices.launchservicesd", "com.apple.lsd.mapdb", "com.apple.securityd.xpc",
             "com.apple.SecurityServer", "com.apple.system.notification_center"]
    got = run_boxed(f"{sys.executable} -c \"import sys\n{code}\" {' '.join(names)}", wt, home, temp)
    results = dict(line.rsplit(" ", 1) for line in got.stdout.strip().splitlines())
    assert results, got
    assert all(results[n] != "0" for n in names[:4]), results
    assert results["com.apple.system.notification_center"] == "0", results  # an ordinary service still answers


@needs_sandbox
def test_the_test_command_cannot_write_the_git_folder_of_its_worktree(tmp_path):
    repo = tmp_path / "proj"
    repo.mkdir()
    env = safety.git_env()
    for args in (("init", "-q", "-b", "main"), ("-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "--allow-empty", "-m", "a"),
                 ("worktree", "add", "-q", "-b", "side", str(tmp_path / "wt"))):
        subprocess.run(["git", "-C", str(repo), *args], check=True, env=env, capture_output=True)
    temp = tmp_path / "tmp"
    temp.mkdir()
    for wt in (repo, tmp_path / "wt"):
        got = run_boxed("printf 'ref: refs/heads/main\\n' > \"$(git rev-parse --git-dir)/HEAD\"; "
                        "echo x > .git 2>/dev/null; echo y > f.txt", wt, tmp_path / "home", temp)
        assert "Operation not permitted" in got.stderr, got
        assert (wt / "f.txt").read_text() == "y\n"  # the worktree's own files are still writable
    assert (repo / ".git" / "HEAD").read_text() == "ref: refs/heads/main\n"
    assert (tmp_path / "wt" / ".git").read_text().startswith("gitdir:")


def test_the_cache_folders_sit_in_the_temporary_folder(tmp_path):
    env = safety.cache_env(tmp_path)
    assert set(env) == set(safety.CACHE_NAMES) >= {"UV_CACHE_DIR", "npm_config_cache", "XDG_CACHE_HOME",
                                                    "PIP_CACHE_DIR", "YARN_CACHE_FOLDER"}
    assert all(Path(v).parent.parent == tmp_path for v in env.values())


@needs_sandbox
def test_a_test_command_using_the_projects_own_virtual_environment_by_full_path_works(boxed):
    home, wt, temp = boxed
    project = home / "Projects" / "made-up"  # the project's folder is outside the worktree: readable, not writable
    (project / ".venv" / "bin").mkdir(parents=True)
    venv_python = project / ".venv" / "bin" / "python"
    venv_python.symlink_to(sys.executable)
    (project / ".venv" / "pyvenv.cfg").write_text(f"home = {Path(sys.executable).parent}\n")
    (wt / "test_a.py").write_text("def test_a():\n    assert 1 + 1 == 2\n")
    env_words = " ".join(f"{k}={v}" for k, v in safety.cache_env(temp).items())
    got = run_boxed(f"env {env_words} {venv_python} -c \"import sys; print(sys.prefix.endswith('.venv'))\"", wt, home, temp)
    assert got.returncode == 0 and got.stdout.strip() == "True", got
    cache = safety.cache_env(temp)["UV_CACHE_DIR"]
    wrote = run_boxed(f"mkdir -p {cache}/x && echo ok > {cache}/x/y", wt, home, temp)
    assert wrote.returncode == 0, wrote


@needs_sandbox
def test_the_profile_compiles_with_the_apple_events_and_job_creation_denials(boxed):
    home, wt, temp = boxed
    profile = safety.sandbox_profile(wt, home=home, temp=temp)
    assert '(deny mach-lookup (global-name "com.apple.coreservices.appleevents"))' in profile
    assert "(deny job-creation)" in profile
    assert run_boxed("echo compiled", wt, home, temp).stdout.strip() == "compiled"


def test_run_limited_kills_the_whole_group_past_its_limit_and_leaves_nothing_behind(tmp_path):
    import time
    pidfile = tmp_path / "pid"
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        safety.run_limited(["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"], dict(os.environ), 1)
    assert time.monotonic() - began < 20
    pid = int(pidfile.read_text())
    for _ in range(20):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.2)
    else:
        os.kill(pid, 9)  # do not leave it, then fail
        raise AssertionError("the child of the stopped command was left running")


def test_run_limited_returns_what_a_command_wrote(tmp_path):
    done = safety.run_limited(["sh", "-c", "cat; echo err >&2; exit 3"], dict(os.environ), 10, input="in", text=True)
    assert (done.returncode, done.stdout, done.stderr) == (3, "in", "err\n")


def test_run_limited_stops_with_sigterm_first_so_the_program_can_clean_up(tmp_path):
    lock = tmp_path / "the.lock"
    script = f"trap 'rm -f {lock}; exit 0' TERM; touch {lock}; while true; do sleep 0.1; done"
    with pytest.raises(subprocess.TimeoutExpired):
        safety.run_limited(["sh", "-c", script], dict(os.environ), 1)
    assert not lock.exists()


def test_the_history_read_environment_switches_lazy_fetching_off():
    assert safety.read_env()["GIT_NO_LAZY_FETCH"] == "1"
    assert "GIT_NO_LAZY_FETCH" not in safety.git_env()
