"""Git mode with the GitHub permission the desktop app keeps in the Mac's Keychain (docs/github-signin.md "Keeping the
GitHub permission", docs/join.md "Git mode"): `join CODE --app-permission` reads the permission at each push or fetch
through the git credential helper `tools/shared-bridge/github_credential.py`, never writes it anywhere, and a second
project needs no new GitHub step.

Nothing here reaches GitHub or the real Keychain: the repos are on the stand-in git server `tests/standin_git_http.py`
(127.0.0.1, a port the system picks) and the Keychain program is the stand-in `tests/standin_security.py`, named by
RELATE_TEST_KEYCHAIN_PROGRAM. Emma's laptop has no git sign-in: an empty global git config (but for a credential helper
that logs every call it gets), no ssh key. Every process a test starts is stopped by its process id."""

import base64
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import standin_git_http as hub
from gatekeeper import join, keys, passkeys, start
from test_join_git import CODE_RE, add_agent, received_from
from test_start_git import PASSPHRASE, Run, World, git, processes_naming, wait_for

REPO = Path(__file__).resolve().parent.parent
JOIN = REPO / "join"
HELPER = REPO / "tools" / "shared-bridge" / "github_credential.py"
STANDIN = REPO / "tests" / "standin_security.py"
SERVICE = "relate-hackathon-github"
ACCOUNT = "repo-permission"
EMMA_TOKEN = "gho_EmmaKeptPermission0123456789abcdef"
JONATHAN_TOKEN = "gho_JonathanOwnToken9876543210fedcba"
MATTHEW_TOKEN = "gho_MatthewOwnToken5555aaaa6666bbbb7777"
TEST_FOLDERS = []

# the tests that use the stand-in Keychain fail loudly, never fall back to the real program, if it is not executable
assert STANDIN.is_file() and os.access(STANDIN, os.X_OK), f"{STANDIN} must be an executable file"

try:
    hub.backend_program()
except hub.Unavailable as e:
    pytest.skip(f"the stand-in git server needs git http-backend: {e}", allow_module_level=True)


def record(login="emma-gh", token=EMMA_TOKEN, **extra):
    r = {"v": 1, "login": login, "id": "4242", "scope": "write:ssh_signing_key repo", "access_token": token,
         "made_at": "2026-12-09T10:00:00.000Z", **extra}
    return r


def encode(r):
    return base64.urlsafe_b64encode(json.dumps(r, separators=(",", ":")).encode()).rstrip(b"=").decode()


def keep(keychain, r):
    """What the app's `save` does: one item, the record encoded."""
    items = json.loads(keychain.read_text()) if keychain.exists() else {}
    items[json.dumps([SERVICE, ACCOUNT], separators=(",", ":"))] = encode(r) if isinstance(r, dict) else r
    keychain.write_text(json.dumps(items, separators=(",", ":")))


def forget(keychain):
    keychain.write_text("{}")


def keychain_calls(keychain):
    try:
        return [json.loads(x) for x in Path(str(keychain) + ".log").read_text().splitlines()]
    except OSError:
        return []


def helper_run(args, request, keychain, program=None, env=None):
    done = subprocess.run([sys.executable, str(HELPER), "--program", program or str(STANDIN), *args], input=request.encode(),
                          capture_output=True, timeout=60, env={"PATH": os.environ["PATH"], "HOME": str(keychain.parent),
                                                                  "RELATE_STANDIN_KEYCHAIN": str(keychain), **(env or {})})
    return done


GET = ["--protocol", "https", "--host", "github.com", "get"]
ASK = "protocol=https\nhost=github.com\n\n"


# ---- the credential helper on its own ------------------------------------------------------------------------------

def test_the_helper_gives_git_the_kept_permission_and_nothing_else(tmp_path):
    kc = tmp_path / "keychain.json"
    keep(kc, record())
    done = helper_run(GET, ASK, kc)
    assert done.returncode == 0 and done.stdout.decode() == f"username=emma-gh\npassword={EMMA_TOKEN}\n" and done.stderr == b""
    assert keychain_calls(kc) == [["find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"]]   # one read, nothing written
    # a record with a refresh token and a time to come is good
    keep(kc, record(refresh_token="ghr_RefreshTokenForTests01", expires_at="2999-01-01T00:00:00.000Z",
                    refresh_token_expires_at="2999-06-01T00:00:00.000Z"))
    assert helper_run(GET, ASK, kc).stdout.decode().startswith("username=emma-gh\npassword=")


@pytest.mark.parametrize("why,args,request_text", [
    ("another host", GET, "protocol=https\nhost=example.com\n\n"),
    ("another protocol", GET, "protocol=http\nhost=github.com\n\n"),
    ("no host in the request", GET, "protocol=https\n\n"),
    ("store", ["--protocol", "https", "--host", "github.com", "store"], ASK + "username=emma-gh\npassword=whatever\n"),
    ("erase", ["--protocol", "https", "--host", "github.com", "erase"], ASK),
    ("no action", ["--protocol", "https", "--host", "github.com"], ASK),
])
def test_the_helper_answers_nothing_and_never_reads_the_keychain_for_what_is_not_a_get_for_its_host(tmp_path, why, args, request_text):
    kc = tmp_path / "keychain.json"
    keep(kc, record())
    done = helper_run(args, request_text, kc)
    assert done.returncode == 0 and done.stdout == b"" and done.stderr == b"", why
    assert keychain_calls(kc) == []   # not even a read; and the item is untouched
    assert json.loads(kc.read_text()) == {json.dumps([SERVICE, ACCOUNT], separators=(",", ":")): encode(record())}


@pytest.mark.parametrize("why,item", [
    ("no item", None),
    ("not base64url", "not a record!"),
    ("not json", base64.urlsafe_b64encode(b"hello world").decode()),
    ("version 2", encode({**record(), "v": 2})),
    ("a missing field", encode({k: v for k, v in record().items() if k != "scope"})),
    ("an extra field", encode({**record(), "password": "x"})),
    ("a token of the wrong shape", encode(record(token="short"))),
    ("a login of the wrong shape", encode(record(login="-bad-"))),
    ("an id of the wrong shape", encode({**record(), "id": "0"})),
    ("a time of the wrong shape", encode({**record(), "made_at": "yesterday"})),
    ("expired", encode(record(expires_at="2020-01-01T00:00:00.000Z"))),
])
def test_the_helper_tells_git_to_quit_for_no_item_a_bad_record_or_an_expired_one(tmp_path, why, item):
    kc = tmp_path / "keychain.json"
    kc.write_text("{}")
    if item is not None:
        keep(kc, item)
    done = helper_run(GET, ASK, kc)
    assert done.returncode == 0 and done.stdout == b"quit=1\n" and done.stderr == b"", why   # git is told to ask nobody else
    assert all(c[0] == "find-generic-password" for c in keychain_calls(kc))   # only ever a read


def test_the_helper_runs_the_keychain_program_with_a_minimal_environment_and_says_nothing_on_stderr(tmp_path):
    kc, seen = tmp_path / "keychain.json", tmp_path / "env-names"
    keep(kc, record())
    program = tmp_path / "program.sh"
    program.write_text(f"#!/bin/sh\nenv | cut -d= -f1 | sort > {seen}\necho 'chatter about {EMMA_TOKEN}' >&2\n"
                       f"exec {sys.executable} {STANDIN} \"$@\"\n")
    program.chmod(0o755)
    done = helper_run(GET, ASK, kc, program=str(program), env={"SECRET_THING": "x", "ANTHROPIC_API_KEY": "k"})
    assert done.stdout.decode().startswith("username=emma-gh") and done.stderr == b""
    names = set(seen.read_text().split()) - {"PWD", "SHLVL", "_", "OLDPWD", "__CF_USER_TEXT_ENCODING"}
    assert names == {"PATH", "HOME", "RELATE_STANDIN_KEYCHAIN"}, names


def test_a_program_that_is_missing_or_fails_is_no_item(tmp_path):
    kc = tmp_path / "keychain.json"
    keep(kc, record())
    assert helper_run(GET, ASK, kc, program=str(tmp_path / "not-there")).stdout == b"quit=1\n"
    failing = tmp_path / "fails.sh"
    failing.write_text("#!/bin/sh\necho " + encode(record()) + "\nexit 44\n")
    failing.chmod(0o755)
    assert helper_run(GET, ASK, kc, program=str(failing)).stdout == b"quit=1\n"


# ---- what join gives git ---------------------------------------------------------------------------------------------

def test_the_settings_hold_paths_only_and_the_target_is_the_https_address_of_a_github_repo(monkeypatch):
    monkeypatch.delenv("RELATE_TEST_KEYCHAIN_PROGRAM", raising=False)
    monkeypatch.delenv("RELATE_GITHUB_GIT", raising=False)
    for url in ("https://github.com/team/clipboard.git", "git@github.com:team/clipboard.git", "ssh://git@github.com/team/clipboard",
                "http://github.com/Team/clipboard"):
        assert start.app_permission_target(url)[1:] == ("https", "github.com"), url
        assert start.app_permission_target(url)[0].lower() == "https://github.com/team/clipboard"
    assert start.app_permission_target("https://example.com/team/clipboard.git") is None
    assert start.app_permission_target("file:///tmp/remote.git") is None
    assert start.keychain_program() == "/usr/bin/security"
    config = start.app_git_config("https://github.com/team/clipboard", "https", "github.com")
    assert config[0] == "credential.https://github.com.helper=" and config[1].startswith("credential.https://github.com.helper=!")
    assert str(HELPER) in config[1] and "--protocol https --host github.com --program /usr/bin/security" in config[1]
    assert "gho_" not in " ".join(config)
    # the test overrides count only with the stand-in Keychain set, and are for the address they name
    monkeypatch.setenv("RELATE_GITHUB_GIT", "http://127.0.0.1:5555")
    assert start.app_permission_target("http://127.0.0.1:5555/team/clipboard.git") is None
    monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", str(STANDIN))
    assert start.keychain_program() == str(STANDIN)
    assert start.app_permission_target("http://127.0.0.1:5555/team/clipboard.git") == (
        "http://127.0.0.1:5555/team/clipboard.git", "http", "127.0.0.1:5555")
    assert start.app_permission_target("http://127.0.0.1:6666/team/clipboard.git") is None
    # set but unusable: no Keychain at all, never the real program, and the test address does not count
    for bad in ("relative/program", str(STANDIN) + "-not-there", "/tmp", " "):
        monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", bad)
        assert start.keychain_program() is None, bad
        assert start.app_permission_target("http://127.0.0.1:5555/team/clipboard.git") is None, bad
        assert start.app_permission_target("https://github.com/team/clipboard.git") is None, bad
    monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", "")   # empty is unset
    assert start.keychain_program() == "/usr/bin/security"


def test_a_mistyped_keychain_variable_gives_no_helper_settings_with_the_real_program_and_a_test_address(tmp_path, monkeypatch):
    """The real token never goes over plain http to a test address: with a bad RELATE_TEST_KEYCHAIN_PROGRAM and a test address
    there is no target, so no helper settings are made (only strings are looked at; the real `security` is never run)."""
    monkeypatch.setenv("RELATE_GITHUB_GIT", "http://127.0.0.1:5555")
    monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", "relative/program")
    assert start.app_permission_target("http://127.0.0.1:5555/team/clipboard.git") is None
    made = []
    for url in ("http://127.0.0.1:5555/team/clipboard.git", "https://github.com/team/clipboard"):
        target = start.app_permission_target(url)
        made += start.app_git_config(*target) if target else []
    assert made == []
    assert "/usr/bin/security" not in " ".join(made)
    # the join line: no Keychain, so the no-permission stop line, before anything is made and without asking git or the server
    code = join.make_code(keys.generate_keypair()[1], join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest(), "emma-claude",
                          "ab" * 8, "http://127.0.0.1:5555/team/clipboard.git")
    home = tmp_path / "emma-home"
    env = {**os.environ, "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "RELATE_NO_BROWSER": "1",
           "RELATE_GITHUB_GIT": "http://127.0.0.1:5555", "RELATE_TEST_KEYCHAIN_PROGRAM": "relative/program"}
    done = subprocess.run([str(JOIN), code, "--home", str(home), "--person", "emma", "--no-project", "--app-permission"],
                          capture_output=True, text=True, timeout=90, env=env, stdin=subprocess.DEVNULL)
    assert done.returncode == 1 and "has no GitHub permission kept on this Mac" in done.stdout + done.stderr, done.stdout + done.stderr
    assert not home.exists()


def test_the_real_keychain_program_or_a_link_to_it_in_the_test_variable_is_no_program_and_the_test_address_does_not_count(tmp_path, monkeypatch):
    """`RELATE_TEST_KEYCHAIN_PROGRAM=/usr/bin/security` (or a link to it) with a test address would give the real token to the test
    address. Only strings are looked at; the real program is never run."""
    link = tmp_path / "security-link"
    link.symlink_to("/usr/bin/security")
    twice = tmp_path / "second-link"
    twice.symlink_to(link)
    monkeypatch.setenv("RELATE_GITHUB_GIT", "http://127.0.0.1:5555")
    for value in ("/usr/bin/security", str(link), str(twice)):
        monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", value)
        assert start.keychain_program() is None, value
        assert start.app_permission_target("http://127.0.0.1:5555/team/clipboard.git") is None, value
        assert start.app_permission_target("https://github.com/team/clipboard.git") is None, value
    # the stand-in (a real file that is not the Mac's own program) still counts, with its address
    monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", str(STANDIN))
    assert start.keychain_program() == str(STANDIN)
    assert start.app_permission_target("http://127.0.0.1:5555/team/clipboard.git") is not None
    # a link to the stand-in is a stand-in
    standin_link = tmp_path / "standin-link"
    standin_link.symlink_to(STANDIN)
    monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", str(standin_link))
    assert start.keychain_program() == str(standin_link)


def test_a_copy_of_the_real_keychain_program_is_no_program_in_the_test_variable_either(tmp_path, monkeypatch):
    """The real program is stood in for by a file of the test's own (the constant the code compares against is patched), so
    nothing here reads or runs `/usr/bin/security`. A link to it or a copy of it (same size, same bytes) is the real program; a
    file of another size or other bytes is not."""
    fake_real = tmp_path / "real-security"
    fake_real.write_text("#!/bin/sh\necho real\n")
    fake_real.chmod(0o755)
    monkeypatch.setattr(start, "REAL_KEYCHAIN_PROGRAM", str(fake_real))
    monkeypatch.setenv("RELATE_GITHUB_GIT", "http://127.0.0.1:5555")
    copy = tmp_path / "elsewhere" / "security"
    copy.parent.mkdir()
    shutil.copy2(fake_real, copy)
    link = tmp_path / "security-link"
    link.symlink_to(fake_real)
    same_size = tmp_path / "same-size"
    same_size.write_text("#!/bin/sh\necho fake\n")
    same_size.chmod(0o755)
    other_size = tmp_path / "other-size"
    other_size.write_text("#!/bin/sh\necho a different program\n")
    other_size.chmod(0o755)
    for value in (fake_real, link, copy):
        monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", str(value))
        assert start.keychain_program() is None, value
        assert start.app_permission_target("http://127.0.0.1:5555/team/clipboard.git") is None, value
    for value in (same_size, other_size, STANDIN):
        monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", str(value))
        assert start.keychain_program() == str(value), value
    assert len(same_size.read_bytes()) == len(fake_real.read_bytes())


def test_the_helper_treats_a_copy_of_the_real_keychain_program_as_the_real_one(tmp_path, monkeypatch, capsys):
    """Given a copy of the real program (its contents the same) under another name and a test address, it runs nothing and says
    `quit=1`: the copy would have been the stand-in recording every run."""
    kc = tmp_path / "keychain.json"
    keep(kc, record())
    copy = tmp_path / "somewhere-else"
    copy.mkdir()
    program = copy / "security"
    shutil.copy2(STANDIN, program)
    helper = load_helper_module()
    monkeypatch.setattr(helper, "REAL_PROGRAM", os.path.realpath(STANDIN))   # the stand-in plays the real program
    monkeypatch.setenv("RELATE_STANDIN_KEYCHAIN", str(kc))
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO("protocol=http\nhost=127.0.0.1:5555\n\n"))
    code = helper.main(["--protocol", "http", "--host", "127.0.0.1:5555", "--program", str(program), "get"])
    assert code == 0 and capsys.readouterr().out == "quit=1\n" and keychain_calls(kc) == []
    # a file of other contents is no copy: it answers for the address it is given
    other = copy / "other"
    other.write_text(STANDIN.read_text() + "\n# not the same bytes\n")
    other.chmod(0o755)
    monkeypatch.setattr(sys, "stdin", io.StringIO("protocol=http\nhost=127.0.0.1:5555\n\n"))
    code = helper.main(["--protocol", "http", "--host", "127.0.0.1:5555", "--program", str(other), "get"])
    assert code == 0 and capsys.readouterr().out.startswith("username=emma-gh\n") and len(keychain_calls(kc)) == 1


def load_helper_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("github_credential_under_test", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_helper_given_the_real_keychain_program_answers_only_for_https_and_github_and_runs_nothing_else(tmp_path, monkeypatch, capsys):
    """The lock is on the program's real path. The real program is never run: the module's notion of the real program is pointed at
    a stand-in that records every run (a link to it, so the real path is what is compared)."""
    kc = tmp_path / "keychain.json"
    keep(kc, record())
    link = tmp_path / "security"
    link.symlink_to(STANDIN)
    helper = load_helper_module()
    assert helper.REAL_PROGRAM == os.path.realpath("/usr/bin/security")
    monkeypatch.setattr(helper, "REAL_PROGRAM", os.path.realpath(STANDIN))
    monkeypatch.setenv("RELATE_STANDIN_KEYCHAIN", str(kc))

    def run(protocol, host, request):
        import io
        monkeypatch.setattr(sys, "stdin", io.StringIO(request))
        code = helper.main(["--protocol", protocol, "--host", host, "--program", str(link), "get"])
        return code, capsys.readouterr().out

    # for another protocol or host (the test address) it runs no program and asks git to ask nobody else
    code, out = run("http", "127.0.0.1:5555", "protocol=http\nhost=127.0.0.1:5555\n\n")
    assert code == 0 and out == "quit=1\n" and keychain_calls(kc) == []
    code, out = run("https", "example.com", "protocol=https\nhost=example.com\n\n")
    assert code == 0 and out == "quit=1\n" and keychain_calls(kc) == []
    # for https and github.com it answers as before
    code, out = run("https", "github.com", ASK)
    assert code == 0 and out == f"username=emma-gh\npassword={EMMA_TOKEN}\n" and len(keychain_calls(kc)) == 1
    # a program that is not the real one answers for any address it is given (the stand-in with a test address)
    monkeypatch.setattr(helper, "REAL_PROGRAM", "/nowhere/security")
    code, out = run("http", "127.0.0.1:5555", "protocol=http\nhost=127.0.0.1:5555\n\n")
    assert out.startswith("username=emma-gh\n") and len(keychain_calls(kc)) == 2


def test_git_reaches_a_private_repo_through_the_helper_and_the_laptops_own_helpers_are_never_asked(tmp_path, monkeypatch):
    """Real git and the real settings `join` builds, against the stand-in server: the global helper's log shows no call."""
    server = hub.StandinGitServer(tmp_path / "github")
    bare = tmp_path / "github" / "jonathan" / "clipboard.git"
    bare.parent.mkdir(parents=True)
    git("init", "--bare", "-q", str(bare))
    server.allow("jonathan/clipboard", {EMMA_TOKEN})
    server.start()
    try:
        logger = tmp_path / "global-helper.sh"
        calls = tmp_path / "global-helper.log"
        logger.write_text(f"#!/bin/sh\ncat > {tmp_path}/in.$$\nif grep -q '^password=' {tmp_path}/in.$$; then w=password; else w=none; fi\n"
                          f"echo \"$1 $w\" >> {calls}\nrm -f {tmp_path}/in.$$\n")
        logger.chmod(0o755)
        gconf = tmp_path / "global.gitconfig"
        gconf.write_text(f"[credential]\n\thelper = {logger}\n")
        kc = tmp_path / "keychain.json"
        keep(kc, record())
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_GLOBAL": str(gconf), "GIT_CONFIG_NOSYSTEM": "1",
               "RELATE_STANDIN_KEYCHAIN": str(kc), "RELATE_TEST_KEYCHAIN_PROGRAM": str(STANDIN), "RELATE_GITHUB_GIT": server.url,
               "GIT_TERMINAL_PROMPT": "0"}
        url = f"{server.url}/jonathan/clipboard.git"
        plain = subprocess.run(["git", "ls-remote", "--heads", "--", url], capture_output=True, env=env, timeout=60)
        assert plain.returncode != 0 and b"terminal prompts disabled" in plain.stderr   # no sign-in of its own
        assert calls.read_text().split("\n")[0] == "get none"   # its own helper was asked, and had nothing
        calls.unlink()
        monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", str(STANDIN))   # the settings name the stand-in, never the real program
        config = start.app_git_config(url, "http", server.url.split("//")[1])
        assert f"--program {STANDIN}" in config[1]
        with_app = subprocess.run(["git", "ls-remote", "--heads", "--", url], capture_output=True, env=start.git_env(config) | env,
                                  timeout=60)
        assert with_app.returncode == 0, with_app.stderr
        assert not calls.exists()   # the laptop's own helper was never called: not for get, not for store
        keep(kc, record(token="gho_NotOnTheRepoListAtAll000000"))
        refused = subprocess.run(["git", "ls-remote", "--heads", "--", url], capture_output=True,
                                 env=start.git_env(config) | env, timeout=60)
        assert refused.returncode != 0 and b"not found" in refused.stderr.lower()
        forget(kc)
        gone = subprocess.run(["git", "ls-remote", "--heads", "--", url], capture_output=True, env=start.git_env(config) | env, timeout=60)
        assert gone.returncode != 0 and b"told us to quit" in gone.stderr
        assert not calls.exists()
    finally:
        server.stop()


def askpass_standin(tmp_path, token):
    """An askpass program that would answer any credential question with `token`, and logs each question's first word."""
    calls = tmp_path / "askpass.log"
    script = tmp_path / "askpass.sh"
    script.write_text(f"#!/bin/sh\necho \"$1\" | cut -d' ' -f1 >> {calls}\ncase \"$1\" in Username*) echo someone;; *) echo {token};; esac\n")
    script.chmod(0o755)
    return script, calls


def test_signing_out_cuts_access_even_when_git_has_an_askpass_program(tmp_path, monkeypatch):
    """GIT_ASKPASS, SSH_ASKPASS and core.askPass stand-ins that would answer a credential (a token that is on the repo's list):
    with the kept permission in use, git is told to quit once the Keychain item is gone and asks none of them."""
    server = hub.StandinGitServer(tmp_path / "github")
    bare = tmp_path / "github" / "jonathan" / "clipboard.git"
    bare.parent.mkdir(parents=True)
    git("init", "--bare", "-q", str(bare))
    server.allow("jonathan/clipboard", {EMMA_TOKEN, JONATHAN_TOKEN})
    server.start()
    try:
        script, calls = askpass_standin(tmp_path, JONATHAN_TOKEN)
        gconf = tmp_path / "global.gitconfig"
        gconf.write_text(f"[core]\n\taskPass = {script}\n")
        kc = tmp_path / "keychain.json"
        keep(kc, record())
        for k, v in {"HOME": str(tmp_path), "GIT_CONFIG_GLOBAL": str(gconf), "GIT_CONFIG_NOSYSTEM": "1", "RELATE_STANDIN_KEYCHAIN": str(kc),
                     "RELATE_TEST_KEYCHAIN_PROGRAM": str(STANDIN), "RELATE_GITHUB_GIT": server.url, "GIT_ASKPASS": str(script),
                     "SSH_ASKPASS": str(script)}.items():
            monkeypatch.setenv(k, v)
        url = f"{server.url}/jonathan/clipboard.git"
        ls = ["git", "ls-remote", "--heads", "--", url]
        plain = subprocess.run(ls, capture_output=True, env=start.git_env(), timeout=60)
        assert plain.returncode == 0 and calls.exists()   # the stand-ins do answer a credential when nothing stops them
        calls.unlink()
        config = start.app_git_config(url, "http", server.url.split("//")[1])
        env = start.git_env(config)
        assert env["GIT_ASKPASS"] == "" and "SSH_ASKPASS" not in env
        assert subprocess.run(ls, capture_output=True, env=env, timeout=60).returncode == 0 and not calls.exists()
        forget(kc)
        gone = subprocess.run(ls, capture_output=True, env=env, timeout=60)
        assert gone.returncode != 0 and b"told us to quit" in gone.stderr
        assert not calls.exists(), calls.read_text()   # no askpass program was asked
    finally:
        server.stop()


# ---- the whole way, over the stand-in server -------------------------------------------------------------------------

class EmmaRun(Run):
    """`Run` with the environment of a laptop that has no git sign-in and the stand-in Keychain."""

    def __init__(self, script, argv, cwd, env):
        import pty
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(cwd)
                os.execve(str(script), [str(script), *argv], env)
            finally:
                os._exit(127)
        self.seen, self.mark, self.eof = "", 0, False


# One reader of the bridge's own process tree, for the looker (run by another Python, so it is a string) and for the test body.
# macOS: `ps -axwwE` (BSD ps; E adds the environment). Linux: procps ps does not take that line (nothing on stdout), so the
# folder /proc is read: stat for the parent, cmdline and environ (NUL-separated) for argv and environment, and only for the
# bridge's own tree. Nothing of any process is written anywhere by it.
PROC_READER = r"""
import os, subprocess, sys

def look(start, root=None, proc=None):
    # -> (status, bridge pid, texts of the bridge and what it started); status: ok, nobridge, unreadable
    if proc is None and not sys.platform.startswith("linux"):
        rows = []
        for line in subprocess.run(["ps", "-axwwE", "-o", "pid=,ppid=,command="], capture_output=True, text=True).stdout.splitlines():
            parts = line.split(None, 2)
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                rows.append((int(parts[0]), int(parts[1]), parts[2] if len(parts) > 2 else ""))
        table = {p: (pp, c) for p, pp, c in rows}
        env = None
    else:
        proc, table, env = proc or "/proc", {}, True
        for name in os.listdir(proc):
            if not name.isdigit():
                continue
            try:
                stat = open(f"{proc}/{name}/stat", "rb").read().decode("utf-8", "replace")
                argv = open(f"{proc}/{name}/cmdline", "rb").read().decode("utf-8", "replace")
            except OSError:
                continue   # gone, or not readable
            table[int(name)] = (int(stat[stat.rindex(")") + 2:].split()[1]), argv.replace("\0", " ").strip())
    if start not in table and root not in table:
        return "unreadable", None, []
    bridge, p = root, start
    while bridge is None and p in table:
        if "bridge.py" in table[p][1]:
            bridge = p
        p = table[p][0]
    if bridge is None:
        return "nobridge", None, []
    tree, grew = {bridge}, True
    while grew:
        grew = False
        for p, (pp, _c) in table.items():
            if pp in tree and p not in tree:
                tree.add(p)
                grew = True
    texts = []
    for p in sorted(tree):
        text = table[p][1]
        if env:
            try:
                text += " " + open(f"{proc}/{p}/environ", "rb").read().decode("utf-8", "replace").replace("\0", " ")
            except OSError:
                if p == bridge:
                    return "unreadable", bridge, []   # the bridge's own environment cannot be read: nothing can be said
        texts.append(text)
    if not table[bridge][1]:
        return "unreadable", bridge, []
    return "ok", bridge, texts
"""
_reader = {}
exec(PROC_READER, _reader)
look_at_bridge = _reader["look"]

LOOKER = PROC_READER + r"""
import base64, json
pid, keychain, out = int(sys.argv[1]), sys.argv[2], sys.argv[3]
status, bridge, text = look(pid)
if status != "ok":
    open(out, "w").write(f"bridge={'unreadable' if status == 'unreadable' else 'false'}\n")
    sys.exit(0)
token = ""
for value in json.load(open(keychain)).values():
    try:
        token = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))["access_token"]
    except Exception:
        pass
raw = token.encode()
forms = {raw}
for pad in range(3):
    for enc in (base64.b64encode, base64.urlsafe_b64encode):
        forms.add(enc(b"\0" * pad + raw).rstrip(b"=")[4:-4])
forms = {f.decode() for f in forms if len(f) >= 8}
open(out, "w").write(f"bridge=true processes={len(text)} token_known={bool(forms)} holds_token={any(f in t for t in text for f in forms)}\n")
"""


class Hub(World):
    """An owner's project whose origin is a repo on the stand-in git server; the owner's own sign-in is a credential
    setting of the project (kept by `git_settings_step`)."""

    def __init__(self, person, repo, token):
        super().__init__()
        self.person = person
        self.server = hub.StandinGitServer(self.base / "github")
        self.repo_name = f"{person}/{repo}"
        bare = self.base / "github" / person / f"{repo}.git"
        bare.parent.mkdir(parents=True)
        git("clone", "--bare", "-q", str(self.remote), str(bare))
        self.remote = bare
        self.server.start()
        self.url = f"{self.server.url}/{person}/{repo}.git"
        self.server.allow(self.repo_name, {token})
        git("remote", "set-url", "origin", self.url, cwd=self.project)
        git("config", f"credential.{self.server.url}.helper", f"!f() {{ cat >/dev/null; test \"$1\" = get && {{ echo username={person}; echo password={token}; }}; true; }}; f", cwd=self.project)
        self.keychain = self.base / "keychain.json"
        self.emma_home = self.base / "emma-fakehome"
        self.emma_home.mkdir()
        self.global_calls = self.base / "emma-global-helper.log"
        logger = self.base / "emma-global-helper.sh"
        logger.write_text(f"#!/bin/sh\ncat > {self.base}/in.$$\nif grep -q '^password=' {self.base}/in.$$; then w=password; else w=none; fi\n"
                          f"echo \"$1 $w\" >> {self.global_calls}\nrm -f {self.base}/in.$$\n")
        logger.chmod(0o755)
        self.global_config = self.base / "emma-global.gitconfig"
        # Emma's laptop also has askpass programs (GIT_ASKPASS, SSH_ASKPASS, core.askPass) that would answer a credential with
        # Jonathan's token (it is on the repo's list; the stops of a laptop with no sign-in leave them out): signing out must still cut access, so none may ever be asked
        self.askpass, self.askpass_calls = askpass_standin(self.base, token)
        self.global_config.write_text(f"[credential]\n\thelper = {logger}\n")
        self.snapshots = self.base / "snapshots"
        self.snapshots.mkdir()
        self.program = self.base / "keychain-program.sh"
        self.looker = self.base / "look.py"
        self.looker.write_text(LOOKER)
        # answers as the stand-in does, then looks, in memory, at the argv and environment of the bridge it runs under and what
        # that started: the one file it leaves holds only true or false per process (nothing of any other process is written)
        self.program.write_text(f"#!/bin/sh\nout=$({sys.executable} {STANDIN} \"$@\")\nrc=$?\n"
                                f"{sys.executable} {self.looker} $$ {self.keychain} {self.snapshots}/$$.txt 2>/dev/null\n"
                                f"printf '%s\\n' \"$out\"\nexit $rc\n")
        self.program.chmod(0o755)
        self.emma_runs = []
        self.oh = start.Home(self.home)

    def run(self, extra=(), args=None, cwd=None, script=None):
        """The owner's runs: like `World.run`, but git reads no system or global settings (Apple's git names the macOS
        Keychain as a credential helper there, and no test may touch the real Keychain)."""
        env = {**os.environ, "DO_NOT_TRACK": "1", "HOME": str(self.fake_home), "RELATE_NO_BROWSER": "1", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": "/dev/null"}
        from test_start_git import START
        r = EmmaRun(script or START, (args if args is not None else self.args) + list(extra), cwd or self.project, env)
        self.runs.append(r)
        return r

    def admit(self, passkey):
        status, answer = self.post("/api/admission", {
            "name": self.person, "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
            "credential": passkeys.b64u_encode(passkey.credential_id), "origin": f"http://localhost:{self.port}"})
        assert status == 200, answer

    @property
    def args(self):
        return ["--person", self.person, "--key", str(self.key), "--home", str(self.home), "--port", str(self.port),
                "--no-open", "--share", "git"]

    def emma_env(self, keychain_program=None, askpass=True):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("GIT_", "SSH_", "RELATE_STANDIN", "RELATE_TEST_KEYCHAIN", "RELATE_GITHUB"))}
        env.update(HOME=str(self.emma_home), GIT_CONFIG_GLOBAL=str(self.global_config), GIT_CONFIG_NOSYSTEM="1", RELATE_NO_BROWSER="1",
                   DO_NOT_TRACK="1", RELATE_STANDIN_KEYCHAIN=str(self.keychain), RELATE_GITHUB_GIT=self.server.url,
                   RELATE_TEST_KEYCHAIN_PROGRAM=str(keychain_program or self.program),
                   **({"GIT_ASKPASS": str(self.askpass), "SSH_ASKPASS": str(self.askpass), "GIT_CONFIG_COUNT": "1",
                      "GIT_CONFIG_KEY_0": "core.askPass", "GIT_CONFIG_VALUE_0": str(self.askpass)} if askpass else {}))
        return env

    def invite_for(self, name):
        return self.run(args=["invite", "--home", str(self.home), "--key", str(self.key), "--name", name], script=JOIN)

    def emma(self, code, home, *extra, program=None, askpass=True):
        r = EmmaRun(JOIN, [code, "--home", str(home), "--person", "emma", "--no-project", *extra], self.base, self.emma_env(program, askpass))
        self.runs.append(r)
        self.emma_runs.append(r)
        return r

    def cleanup(self):
        super().cleanup()
        self.server.stop()


@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    left = processes_naming(TEST_FOLDERS)
    for pid, _cmd in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    assert not left, f"processes of this run's test folders were left running: {left}"


@pytest.fixture
def clipboard():
    w = Hub("jonathan", "clipboard", JONATHAN_TOKEN)
    TEST_FOLDERS.append(w.base)
    keep(w.keychain, record())
    w.server.allow(w.repo_name, {JONATHAN_TOKEN, EMMA_TOKEN})   # Emma is a collaborator of the repo
    try:
        yield w
    finally:
        w.cleanup()


def forms_of(token):
    """The token as the bytes of a file would hold it: itself, base64 and base64url at each of the three alignments (the
    middle of the encoding, which does not depend on what is around it)."""
    raw = token.encode()
    out = {raw}
    for pad in range(3):
        for enc in (base64.b64encode, base64.urlsafe_b64encode):
            text = enc(b"\0" * pad + raw)
            out.add(text.rstrip(b"=")[4:-4])
    return {x for x in out if len(x) >= 8}


def files_holding(root, forms, skip=()):
    found = []
    for p in sorted(Path(root).rglob("*")):
        if p.is_file() and not p.is_socket() and p not in skip:
            with contextlib.suppress(OSError):
                data = p.read_bytes()
                if any(f in data for f in forms):
                    found.append(str(p))
    return found


def owner_admits(w, inv, key_id_file):
    inv.expect("Does it? (yes/no)", timeout=240)
    request = json.loads(Path(key_id_file).read_text())
    assert f"should show the key id {join.group4(request['key_id'])}." in inv.flat()
    inv.send("yes")
    inv.expect("Owner key passphrase")
    inv.send(PASSPHRASE)
    code, out = inv.finish(timeout=120)
    assert code == 0, out


def fake_proc(root, pid, ppid, comm, argv, environ=None):
    d = root / str(pid)
    d.mkdir(parents=True)
    (d / "stat").write_text(f"{pid} ({comm}) S {ppid} {pid} {pid} 0 -1 4194560 100 0 0 0 1 1 0 0 20 0 1 0 5 1000 10 0\n")
    (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
    if environ is not None:
        (d / "environ").write_bytes(b"\0".join(e.encode() for e in environ) + b"\0")


def test_the_linux_process_reader_follows_the_bridges_tree_through_a_proc_folder(tmp_path):
    proc = tmp_path / "proc"
    fake_proc(proc, 1, 0, "init", ["/sbin/init"], ["A=1"])
    fake_proc(proc, 50, 1, "bridge.py (x) y", ["python3", "/k/bridge.py", "--home", "/h"], ["BRIDGE_ENV=one", "TOKEN=abcdefgh12345"])
    fake_proc(proc, 51, 50, "git", ["git", "fetch"], ["CHILD=two"])
    fake_proc(proc, 52, 51, "sh", ["sh", "-c", "look"], ["GRAND=three"])
    fake_proc(proc, 60, 1, "other", ["python3", "other.py"], ["SECRET=nottobeseen"])
    (proc / "self").mkdir()
    status, bridge, texts = look_at_bridge(52, proc=str(proc))
    assert (status, bridge) == ("ok", 50) and len(texts) == 3
    assert "TOKEN=abcdefgh12345" in texts[0] and "/k/bridge.py --home /h" in texts[0] and "CHILD=two" in texts[1] and "GRAND=three" in texts[2]
    assert not any("nottobeseen" in t for t in texts)       # only the bridge's own tree is read for its environment
    assert look_at_bridge(60, proc=str(proc))[0] == "nobridge"
    assert look_at_bridge(52, root=50, proc=str(proc))[:2] == ("ok", 50)


def test_the_linux_process_reader_fails_loudly_when_it_can_read_nothing_of_the_bridge(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert look_at_bridge(99, proc=str(empty)) == ("unreadable", None, [])
    proc = tmp_path / "proc"
    fake_proc(proc, 50, 1, "bridge", ["python3", "/k/bridge.py"])        # no environ file: the bridge's environment is unreadable
    fake_proc(proc, 51, 50, "sh", ["sh"], ["A=1"])
    assert look_at_bridge(51, proc=str(proc))[0] == "unreadable"


def test_emma_joins_with_the_line_alone_and_the_token_is_nowhere_but_the_keychain(clipboard):
    w = clipboard
    passkey = passkeys.SoftwarePasskey()
    out = w.first_run(passkey)
    assert "Started the bridge" in out
    inv = w.invite_for("emma-claude")
    inv.expect("Waiting for")
    code = sorted(set(CODE_RE.findall(inv.seen)))
    assert len(code) == 1 and code[0].startswith("rj2."), inv.seen
    code = code[0]

    # Emma: no project folder, no git sign-in, the app's permission; the line and --app-permission, nothing else
    home = w.base / "emma-home"
    jn = w.emma(code, home, "--app-permission")
    jn.expect("Tell the owner this machine's key id: ")
    jn.expect("Started the bridge to ")
    jn.expect("Waiting for the owner to admit")
    state = json.loads((home / "join.json").read_text())
    assert state["git_permission"] == "app" and state["git_url"] == w.url and state["share"] == "git" and state["project"] is None
    assert [k.partition("=")[2] for k in state["git_config"]] == []   # her own settings: none; the helper's are not kept there
    conf = (home / "bridge-git.conf").read_text().splitlines()
    key = f"credential.{w.server.url}.helper"
    assert conf[0] == f"{key}=" and conf[1].startswith(f"{key}=!") and str(HELPER) in conf[1] and len(conf) == 2
    assert (home / "bridge-git.conf").stat().st_mode & 0o777 == 0o600
    bridge = start.bridge_pid(start.Home(home))
    assert bridge is not None and f"--git-config-file {home / 'bridge-git.conf'}" in start.command_of(bridge)

    owner_admits(w, inv, home / "shared" / "joins" / "emma-claude.json")
    jn.expect("Ready.", timeout=240)
    code_, out = jn.finish(timeout=120)
    assert code_ == 0 and "joined with no project folder" in out, out
    emma_home = start.Home(home)
    assert "joins/emma-claude.json" in w.branch_files("emma-claude")   # her bridge pushed her branch, with the token

    # her change reaches Jonathan, and his reaches her
    add_agent(emma_home.copy, "emma helper")
    wait_for(lambda: received_from(w.oh.copy, "emma-claude"), "Emma's record to reach Jonathan", timeout=240, step=1.0)
    add_agent(w.oh.copy, "jonathan helper")
    wait_for(lambda: received_from(emma_home.copy, "jonathan-laptop"), "Jonathan's record to reach Emma", timeout=240, step=1.0)

    # the laptop's own helper was asked, had nothing, and was never handed the token (never a store)
    assert not w.global_calls.exists(), w.global_calls.read_text()   # not asked for a get, not handed a store
    assert w.server.by_user.get("emma-gh", 0) > 3 and w.server.by_user.get("jonathan", 0) > 3

    # a rerun without the option keeps the permission and changes nothing; a new bridge gets the helper too
    before = (home / "join.json").read_bytes()
    code_, out = w.emma(code, home).finish(timeout=180)
    assert code_ == 0 and "Ready." in out and "Started" not in out and (home / "join.json").read_bytes() == before, out
    os.kill(bridge, signal.SIGKILL)
    wait_for(lambda: start.pid_gone(bridge), "the bridge to be gone", timeout=30)
    code_, out = w.emma(code, home).finish(timeout=180)
    assert code_ == 0 and "Started the bridge" in out, out
    new_bridge = start.bridge_pid(start.Home(home))
    assert new_bridge not in (None, bridge) and (home / "bridge-git.conf").read_text().splitlines() == conf
    add_agent(emma_home.copy, "emma second helper")
    wait_for(lambda: len(received_from(w.oh.copy, "emma-claude")) >= 2 and "emma second helper" in json.dumps(received_from(w.oh.copy, "emma-claude")),
             "Emma's second record to reach Jonathan through the new bridge", timeout=240, step=1.0)

    # the keychain was only ever read
    assert keychain_calls(w.keychain) and all(c[0] == "find-generic-password" for c in keychain_calls(w.keychain))

    # the token is in no file, argv or environment of the bridge and what it started, nor in the helpers' own snapshots
    snaps = sorted(w.snapshots.glob("*.txt"))
    assert snaps, "the keychain program was never run while a bridge was working"
    forms = forms_of(EMMA_TOKEN)
    seen = [snap.read_text().strip() for snap in snaps]
    assert not any(x.startswith("bridge=unreadable") for x in seen), f"a look could read no process (or not the bridge's own argv and environment) on this system: {seen}"
    assert any(x.startswith("bridge=true") and "token_known=True" in x for x in seen), seen   # the look found a bridge and knew the token
    assert not any("holds_token=True" in x for x in seen), seen
    assert all(re.fullmatch(r"bridge=(false|true processes=[0-9]+ token_known=(True|False) holds_token=(True|False))", x) for x in seen), seen
    status, _b, mine = look_at_bridge(os.getpid(), root=new_bridge)
    assert status == "ok" and mine, f"the process listing is empty or unreadable on this system ({status}), so the bridge's tree could not be looked at"
    assert any("bridge.py" in t for t in mine) and not any(f.decode() in t for t in mine for f in forms), "the bridge's tree holds the token"
    assert files_holding(w.base, forms, skip=(w.keychain,)) == [], "the token is in a file"
    assert encode(record()) in w.keychain.read_text()   # and the Keychain's own data does hold it, so the search can find it

    # signing out removes the item: Emma's next push is refused and her bridge's log says so once
    forget(w.keychain)
    add_agent(emma_home.copy, "emma third helper")
    log = home / "logs" / "bridge.log"
    said = lambda: [x for x in log.read_text().splitlines() if "GitHub permission is gone" in x]
    wait_for(said, "the bridge to say the permission is gone", timeout=120, step=1.0)
    time.sleep(12)   # two or more further rounds
    assert len(said()) == 1, said()
    assert "sign in again in All-Nighter" in said()[0]
    assert (emma_home.copy / "changes.jsonl").exists() and start.bridge_pid(start.Home(home)) == new_bridge   # nothing deleted, the bridge goes on
    assert len(received_from(w.oh.copy, "emma-claude")) >= 2 and "emma third helper" not in json.dumps(received_from(w.oh.copy, "emma-claude"))
    assert not w.askpass_calls.exists(), w.askpass_calls.read_text()   # no askpass program was ever asked, before or after signing out
    # signing in again (the item back) puts it right
    keep(w.keychain, record())
    wait_for(lambda: "emma third helper" in json.dumps(received_from(w.oh.copy, "emma-claude")), "the push to catch up", timeout=240, step=1.0)
    code_, out = w.run(args=["--stop", "--home", str(home)], script=JOIN, cwd=w.base).finish(timeout=180)
    assert code_ == 0, out


def test_a_second_project_needs_no_new_github_step_only_its_line(tmp_path):
    second = Hub("matthew", "second", MATTHEW_TOKEN)
    TEST_FOLDERS.append(second.base)
    try:
        keep(second.keychain, record())
        second.server.allow("matthew/second", {MATTHEW_TOKEN, EMMA_TOKEN})
        second.first_run(passkeys.SoftwarePasskey())
        inv = second.invite_for("emma-claude-2")
        inv.expect("Waiting for")
        code = sorted(set(CODE_RE.findall(inv.seen)))[0]
        home = second.base / "emma-home-2"
        before = Path(second.keychain).read_bytes()
        jn = second.emma(code, home, "--app-permission")
        jn.expect("Waiting for the owner to admit")
        owner_admits(second, inv, home / "shared" / "joins" / "emma-claude-2.json")
        jn.expect("Ready.", timeout=240)
        code_, out = jn.finish(timeout=120)
        assert code_ == 0, out
        assert "emma-claude-2" in " ".join(second.branches()) and "joins/emma-claude-2.json" in second.branch_files("emma-claude-2")
        assert second.keychain.read_bytes() == before   # no new item, nothing written
        assert keychain_calls(second.keychain) and all(c[0] == "find-generic-password" for c in keychain_calls(second.keychain))
        assert second.server.by_user.get("emma-gh", 0) > 0 and not second.global_calls.exists()
        assert files_holding(second.base, forms_of(EMMA_TOKEN), skip=(second.keychain,)) == []
        second.run(args=["--stop", "--home", str(home)], script=JOIN, cwd=second.base).finish(timeout=180)
    finally:
        second.cleanup()


# ---- the stops ---------------------------------------------------------------------------------------------------------

def code_for(w):
    _private, public = keys.generate_keypair()
    return join.make_code(public, join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest(), "emma-claude", "ab" * 8, w.url)


def made_nothing(w, home):
    assert not Path(home).exists() and not processes_naming([home, w.emma_home]) and w.emma_home.exists()
    assert sorted(p.name for p in w.emma_home.iterdir()) == []


def test_no_keychain_item_stops_join_before_anything_is_made_with_one_line_and_never_reaches_the_server(clipboard):
    w = clipboard
    forget(w.keychain)
    home = w.base / "emma-home"
    code_, out = w.emma(code_for(w), home, "--app-permission").finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and out.strip().count("\n") == 0, out
    assert flat == "All-Nighter has no GitHub permission kept on this Mac. Open All-Nighter and sign in with GitHub there, then run the same join line again. Nothing was made"
    made_nothing(w, home)
    assert w.server.count == 0   # it never asked the repo's server
    assert not w.global_calls.exists()   # nor the laptop's own helper
    assert all(c[0] == "find-generic-password" for c in keychain_calls(w.keychain))


def test_a_bad_or_expired_record_is_the_same_line(clipboard):
    w = clipboard
    for item in (record(expires_at="2020-01-01T00:00:00.000Z"), "not a record!"):
        keep(w.keychain, item)
        code_, out = w.emma(code_for(w), w.base / "emma-home", "--app-permission").finish(timeout=90)
        assert code_ == 1 and "has no GitHub permission kept on this Mac" in out, out
        made_nothing(w, w.base / "emma-home")
    assert w.server.count == 0


def test_a_permission_that_cannot_reach_the_repo_is_the_ask_the_owner_line(clipboard):
    w = clipboard
    keep(w.keychain, record(token="gho_NotOnTheRepoListAtAll000000"))
    home = w.base / "emma-home"
    code_, out = w.emma(code_for(w), home, "--app-permission").finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and out.strip().count("\n") == 0 and "is signed in, but" in flat, out
    assert ("Ask the owner to add you to the repo, then run the same join line again. If the repo belongs to an organisation, the "
            "organisation may also need to approve All-Nighter for it. Nothing was made") in flat and "gh auth login" not in flat
    made_nothing(w, home)
    assert w.server.refused["404"] >= 1 and w.server.by_user == {}


def test_without_the_option_the_ask_the_owner_line_has_no_organisation_clause(clipboard):
    w = clipboard
    code_, out = w.emma(code_for(w), w.base / "emma-home", askpass=False).finish(timeout=90)
    assert "organisation" not in out, out   # only the kept permission's line carries it


def test_a_global_address_rewrite_stops_join_with_a_line_naming_it(clipboard):
    w = clipboard
    with w.global_config.open("a") as f:
        f.write(f'[url "git@127.0.0.1:"]\n\tinsteadOf = {w.server.url}/\n')
    home = w.base / "emma-home"
    code_, out = w.emma(code_for(w), home, "--app-permission").finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and out.strip().count("\n") == 0, out
    assert "an address rewrite, `url.<address>.insteadOf`" in flat and "git@127.0.0.1:jonathan/clipboard.git" in flat
    assert "works only with the https address" in flat and flat.endswith("Nothing was made"), flat
    assert "no GitHub permission" not in flat
    made_nothing(w, home)
    assert w.server.count == 0 and not w.global_calls.exists()


def test_a_global_push_only_rewrite_stops_join_with_a_line_naming_its_kind(clipboard):
    """`url.<x>.pushInsteadOf` is applied by `git push` (how the bridge pushes) and not by `git ls-remote --get-url`."""
    w = clipboard
    with w.global_config.open("a") as f:
        f.write(f'[url "git@127.0.0.1:"]\n\tpushInsteadOf = {w.server.url}/\n')
    home = w.base / "emma-home"
    code_, out = w.emma(code_for(w), home, "--app-permission").finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and out.strip().count("\n") == 0, out
    assert ("(an address rewrite for pushes, `url.<address>.pushInsteadOf`) sends pushes for "
            f"{w.url} to git@127.0.0.1:jonathan/clipboard.git, but the GitHub permission kept by All-Nighter works only with the https address") in flat, flat
    assert flat.endswith("Nothing was made"), flat
    made_nothing(w, home)
    assert w.server.count == 0 and not w.global_calls.exists()
    # one that does not match the repo's address is no stop
    assert join.find_rewrite(w.url, ["url.git@elsewhere:.pushinsteadof=https://example.org/"]) is None


def test_a_rewrite_that_only_adds_a_login_stops_join_saying_so_and_never_shows_the_login(clipboard):
    w = clipboard
    fake = "ghp_FakeJoinLoginToken9988776655443322"
    host = w.server.url.split("//")[1]
    with w.global_config.open("a") as f:
        f.write(f'[url "http://x-access-token:{fake}@{host}/"]\n\tinsteadOf = {w.server.url}/\n')
    home = w.base / "emma-home"
    code_, out = w.emma(code_for(w), home, "--app-permission").finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and out.strip().count("\n") == 0, out
    assert f"(an address rewrite, `url.<address>.insteadOf`) adds a login to {w.url}, but the GitHub permission kept by All-Nighter" in flat, flat
    assert " into " not in flat and flat.endswith("Nothing was made"), flat
    assert fake not in out and "x-access-token" not in out and fake[:10] not in out
    made_nothing(w, home)


@pytest.mark.parametrize("variable, words", [
    ("pushurl", "(a saved remote named by that address for pushes, `remote.<address>.pushurl`) sends pushes for {url} to "
                "git@127.0.0.1:jonathan/clipboard.git"),
    ("url", "(a saved remote named by that address, `remote.<address>.url`) turns {url} into git@127.0.0.1:jonathan/clipboard.git"),
])
def test_a_saved_remote_named_by_the_address_stops_join_and_only_the_exact_name_counts(clipboard, variable, words):
    """git takes an address on the command line as the name of a saved remote, by exact text: the same address with a trailing
    slash or `.git` is another name and changes nothing."""
    w = clipboard
    with w.global_config.open("a") as f:
        f.write(f'[remote "{w.url}/"]\n\t{variable} = git@127.0.0.1:other/place.git\n[remote "{w.url}.git"]\n\t{variable} = git@127.0.0.1:other/place.git\n')
    assert join.find_rewrite(w.url) is None   # another name: no stop
    with w.global_config.open("a") as f:
        f.write(f'[remote "{w.url}"]\n\t{variable} = git@127.0.0.1:jonathan/clipboard.git\n')
    home = w.base / "emma-home"
    code_, out = w.emma(code_for(w), home, "--app-permission").finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1 and out.strip().count("\n") == 0, out
    assert words.format(url=w.url) + ", but the GitHub permission kept by All-Nighter works only with the https address" in flat, flat
    assert flat.endswith("Nothing was made"), flat
    made_nothing(w, home)
    assert w.server.count == 0 and not w.global_calls.exists()


def test_a_project_push_only_rewrite_stops_join_before_anything_is_made(clipboard):
    """With a project folder, the project's own `url.*.pushinsteadof` is read by the settings step and goes into the bridge's
    settings; join stops on it first."""
    w = clipboard
    project = w.base / "emma-project"
    project.mkdir()
    git("init", "-q", cwd=project)
    git("remote", "add", "origin", w.url, cwd=project)
    git("config", "url.git@127.0.0.1:.pushInsteadOf", f"{w.server.url}/", cwd=project)
    home = w.base / "emma-home"
    r = EmmaRun(JOIN, [code_for(w), "--home", str(home), "--person", "emma", "--app-permission"], project, w.emma_env())
    w.runs.append(r)
    w.emma_runs.append(r)
    code_, out = r.finish(timeout=90)
    flat = " ".join(out.split())
    assert code_ == 1, out
    assert "`url.<address>.pushInsteadOf`) sends pushes for" in flat and flat.endswith("Nothing was made"), flat
    assert not home.exists() and not processes_naming([home]) and w.server.count == 0 and not w.global_calls.exists()


@contextlib.contextmanager
def running_bridge(tmp_path, monkeypatch, global_config="", git_dir_first=None):
    """A bridge that uses the kept permission against the stand-in server, with a global git config of its own (and, when given,
    a folder of stand-in programs put first on its PATH). Yields (server, bare repo, shared folder, global config path, the
    bridge's log file, its process, ssh log). The bridge and the server are stopped by process id at the end."""
    server = hub.StandinGitServer(tmp_path / "github")
    bare = tmp_path / "github" / "jonathan" / "clipboard.git"
    bare.parent.mkdir(parents=True)
    git("init", "--bare", "-q", str(bare))
    server.allow("jonathan/clipboard", {EMMA_TOKEN})
    server.start()
    proc = None
    try:
        kc = tmp_path / "keychain.json"
        keep(kc, record())
        gconf = tmp_path / "global.gitconfig"
        gconf.write_text(global_config.replace("@SERVER@", server.url))
        ssh_log = tmp_path / "ssh.log"
        ssh = tmp_path / "ssh.sh"
        ssh.write_text(f"#!/bin/sh\necho run >> {ssh_log}\nexit 255\n")
        ssh.chmod(0o755)
        monkeypatch.setenv("RELATE_TEST_KEYCHAIN_PROGRAM", str(STANDIN))
        url = f"{server.url}/jonathan/clipboard.git"
        config = start.app_git_config(url, "http", server.url.split("//")[1])
        shared = tmp_path / "shared"
        shared.mkdir()
        pub = tmp_path / "owner.pub"
        keys.save_public_key(keys.generate_keypair()[1], pub)
        path = os.environ["PATH"] if git_dir_first is None else f"{git_dir_first}{os.pathsep}{os.environ['PATH']}"
        env = {"PATH": path, "HOME": str(tmp_path), "GIT_CONFIG_GLOBAL": str(gconf), "GIT_CONFIG_NOSYSTEM": "1",
               "RELATE_STANDIN_KEYCHAIN": str(kc), "GIT_SSH_COMMAND": str(ssh)}
        log = tmp_path / "bridge.log"
        proc = subprocess.Popen([sys.executable, str(REPO / "tools" / "shared-bridge" / "bridge.py"), str(shared), f"git:{url}",
                                 "--mine", "emma-claude", "--git-store", str(tmp_path / "plan.git"), "--home-id", "home-emma-0001",
                                 "--owner-pub", str(pub), "--python", sys.executable, "--log", str(log), "--every", "0.2",
                                 "--push-pace", "0", *[x for kv in config for x in ("--git-config", kv)]],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        yield server, bare, shared, gconf, log, proc, ssh_log, url
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        server.stop()


def bridge_log_lines(log):
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


@pytest.mark.parametrize("kind", ["pushInsteadOf", "remote pushurl", "remote url"])
def test_a_rewrite_added_after_join_stops_the_bridges_git_calls_with_one_log_line_until_it_is_gone(tmp_path, monkeypatch, kind):
    """A running bridge that uses the kept permission: a `pushInsteadOf`, or a saved remote named by the repo's address with its own
    `pushurl` or `url`, added to the global git settings afterwards stops its pushes and fetches (the stand-in server sees nothing,
    no ssh program is run), one line in its log; removed, the push catches up."""
    with running_bridge(tmp_path, monkeypatch) as (server, bare, shared, gconf, log, proc, ssh_log, url):
        remote_branch = lambda: subprocess.run(["git", "rev-parse", "--verify", "-q", "refs/heads/relate/emma-claude"], cwd=bare, capture_output=True, text=True).stdout.strip()
        said = lambda: [x for x in bridge_log_lines(log) if x.get("event") == "warning" and "would send" in x["warning"]]
        (shared / "emma-claude.jsonl").write_text("one\n")
        wait_for(remote_branch, "the first push", timeout=60, step=0.2)
        first = remote_branch()
        text, name = {
            "pushInsteadOf": (f'[url "git@127.0.0.1:"]\n\tpushInsteadOf = {server.url}/\n', "url.git@127.0.0.1:.pushInsteadOf"),
            "remote pushurl": (f'[remote "{url}"]\n\tpushurl = git@127.0.0.1:jonathan/clipboard.git\n', f"remote.{url}.pushurl"),
            "remote url": (f'[remote "{url}"]\n\turl = git@127.0.0.1:jonathan/clipboard.git\n', f"remote.{url}.url"),
        }[kind]
        with gconf.open("a") as f:
            f.write(text)
        wait_for(said, "the bridge to say a rewrite is in the way", timeout=60, step=0.2)
        before = server.count
        (shared / "emma-claude.jsonl").write_text("one\ntwo\n")
        time.sleep(3)   # fifteen rounds
        assert server.count == before, "the bridge reached the server while the rewrite was in force"
        assert remote_branch() == first and not ssh_log.exists(), "the bridge pushed (over ssh) while the rewrite was in force"
        assert len(said()) == 1, said()
        line = said()[0]["warning"]
        assert name in line and "works only with the https address" in line and "nothing was deleted" in line, line
        assert proc.poll() is None
        gconf.write_text("")
        wait_for(lambda: remote_branch() != first, "the push to catch up", timeout=60, step=0.2)
        assert len(said()) == 1 and not ssh_log.exists()
        assert any(x.get("event") == "recovered" and x.get("what") == "rewrite" for x in bridge_log_lines(log))


FAKE_LOGIN_TOKEN = "ghp_FakeRewriteLoginToken1122334455667788"


def test_a_token_in_a_rewrite_setting_is_never_written_to_the_bridges_log(tmp_path, monkeypatch):
    """`url."https://x-access-token:<token>@host/".insteadOf = https://host/` names the token in the setting's name; the line
    the bridge writes names the setting without its login part, and nothing else it writes holds any part of the token."""
    rewrite = f'[url "http://x-access-token:{FAKE_LOGIN_TOKEN}@127.0.0.1:@PORT@/"]\n\tinsteadOf = @SERVER@/\n'
    with running_bridge(tmp_path, monkeypatch) as (server, bare, shared, gconf, log, proc, ssh_log, url):
        port = server.url.rsplit(":", 1)[1]
        gconf.write_text(rewrite.replace("@PORT@", port).replace("@SERVER@", server.url))
        said = lambda: [x for x in bridge_log_lines(log) if x.get("event") == "warning" and "would send" in x["warning"]]
        wait_for(said, "the bridge to say a rewrite is in the way", timeout=60, step=0.2)
        time.sleep(1)
        text = log.read_text()
        assert FAKE_LOGIN_TOKEN not in text and "x-access-token" not in text and FAKE_LOGIN_TOKEN[:10] not in text, text
        line = said()[0]["warning"]
        assert f"url.http://127.0.0.1:{port}/.insteadOf" in line, line
        assert not ssh_log.exists()


def test_a_check_that_could_not_run_counts_as_a_rewrite_in_force_for_that_round(tmp_path, monkeypatch):
    """The bridge's git is a stand-in that fails for `config`: the round makes no network call and says in one log line that the
    check could not run; with the check working again, the push goes through."""
    real_git = subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    flag = tmp_path / "config-fails"
    flag.write_text("")
    wrapper = bindir / "git"
    wrapper.write_text(f'#!/bin/sh\nfor a in "$@"; do\n  if [ "$a" = config ] && [ -e {flag} ]; then echo "fatal: bad config" >&2; exit 3; fi\ndone\n'
                       f'exec {real_git} "$@"\n')
    wrapper.chmod(0o755)
    with running_bridge(tmp_path, monkeypatch, git_dir_first=bindir) as (server, bare, shared, gconf, log, proc, ssh_log, url):
        remote_branch = lambda: subprocess.run(["git", "rev-parse", "--verify", "-q", "refs/heads/relate/emma-claude"], cwd=bare, capture_output=True, text=True).stdout.strip()
        said = lambda: [x for x in bridge_log_lines(log) if x.get("event") == "warning" and "could not be checked" in x["warning"]]
        (shared / "emma-claude.jsonl").write_text("one\n")
        wait_for(said, "the bridge to say the check could not run", timeout=60, step=0.2)
        time.sleep(2)
        assert server.count == 0 and remote_branch() == "", "the bridge reached the server while its check could not run"
        assert len(said()) == 1, said()
        assert "works only with the https address" in said()[0]["warning"] and "nothing was deleted" in said()[0]["warning"]
        flag.unlink()
        wait_for(remote_branch, "the push to catch up", timeout=60, step=0.2)
        assert any(x.get("event") == "recovered" and x.get("what") == "rewrite" for x in bridge_log_lines(log))


def test_without_the_option_the_laptops_own_sign_in_is_used_and_it_has_none(clipboard):
    w = clipboard
    home = w.base / "emma-home"
    code_, out = w.emma(code_for(w), home, askpass=False).finish(timeout=90)
    assert code_ == 1 and "has no sign-in that reaches" in out and "`gh auth login`" in out, out
    made_nothing(w, home)
    assert keychain_calls(w.keychain) == [] and w.server.by_user == {}   # the app's permission is not read unless asked for


def test_a_saved_remote_set_to_the_address_itself_is_no_rewrite_and_an_empty_one_says_nothing_is_set(monkeypatch):
    url = "https://github.com/o/r"
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        conf = Path(d) / "g.gitconfig"
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(conf))
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        for variable in ("url", "pushurl"):
            for value in (url, url + "/"):
                conf.write_text(f'[remote "{url}"]\n\t{variable} = {value}\n')
                assert join.find_rewrite(url) is None, (variable, value)
        conf.write_text(f'[remote "{url}"]\n\turl = https://u:tok@github.com/o/r\n')   # an added login is still a stop
        assert join.find_rewrite(url) == ("url", "https://u:tok@github.com/o/r", url)
        for variable, words in (("url", f"sets {url} to nothing"), ("pushurl", f"sends pushes for {url} to nothing")):
            conf.write_text(f'[remote "{url}"]\n\t{variable} =\n')
            with pytest.raises(join.JoinError) as e:
                join.check_no_rewrite(url)
            line = str(e.value)
            assert words in line and "into " not in line.split("Remove")[0].split(url)[-1] and line.endswith("Nothing was made"), line


def test_a_saved_remote_set_to_the_address_itself_does_not_stop_the_bridge(tmp_path, monkeypatch):
    with running_bridge(tmp_path, monkeypatch) as (server, bare, shared, gconf, log, proc, ssh_log, url):
        gconf.write_text(f'[remote "{url}"]\n\turl = {url}\n\tpushurl = {url}/\n')
        remote_branch = lambda: subprocess.run(["git", "rev-parse", "--verify", "-q", "refs/heads/relate/emma-claude"], cwd=bare, capture_output=True, text=True).stdout.strip()
        (shared / "emma-claude.jsonl").write_text("one\n")
        wait_for(remote_branch, "the push to go through", timeout=60, step=0.2)
        assert not [x for x in bridge_log_lines(log) if x.get("event") == "warning" and "would send" in x["warning"]]
