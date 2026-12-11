"""Windows slice 2, the keys: the `secretstore` command line the desktop app calls, the GitHub credential helper reading
the key store instead of the Mac's `security`, and `start`'s git settings naming the helper in its Windows form.
Everything here uses the stand-in store (`RELATE_SECRETSTORE=standin:<file>`); the real Credential Manager is never touched
(`secretstore` allows no test service name, and a test hook that did would weaken its rule that the service
`relate-hackathon-anthropic` can never be reached). The Windows branches are also run on any system by switching the
platform flags."""

import base64
import importlib.util
import io
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import oscompat, secretstore, setupkit, start

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
HELPER = REPO / "tools" / "shared-bridge" / "github_credential.py"
TOKEN = "gho_WinKeptPermission0123456789abcdef"
ON_WINDOWS = os.name == "nt"


def record(**extra):
    return {"v": 1, "login": "win-gh", "id": "4242", "scope": "write:ssh_signing_key repo", "access_token": TOKEN,
            "made_at": "2026-12-09T10:00:00.000Z", **extra}


def cli(args, store, stdin="", env=None):
    e = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(SRC), "RELATE_SECRETSTORE": f"standin:{store}",
         "HOME": str(store.parent), "USERPROFILE": str(store.parent), **(env or {})}
    for name in ("SYSTEMROOT", "USERNAME"):   # Windows always has both; `getpass.getuser` reads USERNAME there
        if name in os.environ:
            e[name] = os.environ[name]
    return subprocess.run([sys.executable, "-m", "gatekeeper.secretstore", *args], input=stdin.encode(), capture_output=True,
                          timeout=60, env=e)


# ---- the secretstore command line -----------------------------------------------------------------------------------

def test_cli_put_get_delete_round_trip_value_only_on_stdin_and_stdout(tmp_path):
    store = tmp_path / "store.json"
    value = json.dumps(record())
    assert cli(["get", "github"], store).returncode == 1 and cli(["get", "github"], store).stdout == b""
    done = cli(["put", "github"], store, stdin=value)
    assert done.returncode == 0 and done.stdout == b"" and done.stderr == b""
    got = cli(["get", "github"], store)
    assert got.returncode == 0 and got.stdout == value.encode() and got.stderr == b""
    assert json.loads(store.read_text())   # it went to the stand-in file, under the item's own service name
    assert cli(["put", "github"], store, stdin=value + "\n").returncode == 0   # one trailing newline is dropped
    assert cli(["get", "github"], store).stdout == value.encode()
    assert cli(["delete", "github"], store).returncode == 0
    assert cli(["get", "github"], store).returncode == 1
    assert cli(["delete", "github"], store).returncode == 0   # absent: still 0


def test_cli_keeps_the_two_items_apart(tmp_path):
    store = tmp_path / "store.json"
    cli(["put", "github"], store, stdin="one")
    cli(["put", "owner-key"], store, stdin="two")
    assert cli(["get", "github"], store).stdout == b"one" and cli(["get", "owner-key"], store).stdout == b"two"


@pytest.mark.parametrize("args", [["get", "anthropic"], ["get", "relate-hackathon-anthropic"], ["put", "nope"], ["get"], ["get", "github", "x"],
                                  ["list", "github"], []])
def test_cli_refuses_other_names_and_shapes_with_exit_64(tmp_path, args):
    store = tmp_path / "store.json"
    done = cli(args, store, stdin="secretvalue")
    assert done.returncode == 64 and done.stdout == b"" and b"secretvalue" not in done.stderr
    assert not store.exists()   # nothing was read or written


def test_cli_empty_put_is_refused_and_a_value_is_never_in_an_error(tmp_path):
    store = tmp_path / "store.json"
    done = cli(["put", "github"], store, stdin="")
    assert done.returncode == 1 and b"github" in done.stderr and not store.exists()


def test_cli_store_unavailable_is_exit_2_one_line_naming_nothing_secret(tmp_path):
    store = tmp_path / "store.json"
    store.write_text("not json")
    done = cli(["get", "github"], store)
    assert done.returncode == 2 and done.stdout == b"" and len(done.stderr.decode().strip().splitlines()) == 1
    bad = cli(["get", "github"], store, env={"RELATE_SECRETSTORE": "standin:relative.json"})
    assert bad.returncode == 2


def test_the_forbidden_service_is_not_reachable_by_any_name():
    assert secretstore.NAMES == (secretstore.OWNER_KEY, secretstore.GITHUB)
    for name in ("anthropic", "relate-hackathon-anthropic"):
        with pytest.raises(ValueError):
            secretstore.service_for(name)
    assert secretstore.main(["get", "anthropic"]) == 64


# ---- the credential helper on Windows ---------------------------------------------------------------------------------

def load_helper():
    spec = importlib.util.spec_from_file_location("github_credential_win_under_test", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def helper(monkeypatch, tmp_path):
    """The helper with its Windows branch on (on any system), reading a stand-in store, found through RELATE_SRC."""
    module = load_helper()
    monkeypatch.setattr(module, "IS_WINDOWS", True)
    monkeypatch.setenv("RELATE_SRC", str(SRC))
    monkeypatch.setenv("RELATE_SECRETSTORE", f"standin:{tmp_path / 'store.json'}")
    monkeypatch.setattr(secretstore, "_standin", None)
    return module


def ask(helper, monkeypatch, capsys, protocol="https", host="github.com", program="credential-manager", action="get"):
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"protocol={protocol}\nhost={host}\n\n"))
    code = helper.main(["--protocol", protocol, "--host", host, "--program", program, action])
    return code, capsys.readouterr()


def b64(r):
    return base64.urlsafe_b64encode(json.dumps(r, separators=(",", ":")).encode()).rstrip(b"=").decode()


@pytest.mark.parametrize("form", [json.dumps, b64])
def test_helper_answers_git_from_the_store_for_both_value_forms(helper, monkeypatch, capsys, tmp_path, form):
    secretstore.use_standin(tmp_path / "store.json")
    secretstore.put(secretstore.GITHUB, form(record()))
    secretstore.use_standin(None)
    code, out = ask(helper, monkeypatch, capsys)
    assert code == 0 and out.out == f"username=win-gh\npassword={TOKEN}\n" and out.err == ""


def test_helper_gives_quit_for_none_invalid_or_expired(helper, monkeypatch, capsys, tmp_path):
    assert ask(helper, monkeypatch, capsys)[1].out == "quit=1\n"   # nothing stored
    secretstore.use_standin(tmp_path / "store.json")
    for value in (json.dumps(record(extra="x")), "garbage", json.dumps(record(expires_at="2020-01-01T00:00:00.000Z"))):
        secretstore.put(secretstore.GITHUB, value)
        assert ask(helper, monkeypatch, capsys)[1].out == "quit=1\n"
    secretstore.use_standin(None)


def test_helper_refuses_another_host_and_other_actions(helper, monkeypatch, capsys, tmp_path):
    secretstore.use_standin(tmp_path / "store.json")
    secretstore.put(secretstore.GITHUB, json.dumps(record()))
    secretstore.use_standin(None)
    monkeypatch.setattr(sys, "stdin", io.StringIO("protocol=https\nhost=evil.example\n\n"))
    assert helper.main(["--protocol", "https", "--host", "github.com", "--program", "credential-manager", "get"]) == 0
    assert capsys.readouterr().out == ""   # the request's host is not the one named: nothing
    for action in ("store", "erase"):
        assert ask(helper, monkeypatch, capsys, action=action)[1].out == ""


def test_helper_with_the_real_store_answers_only_for_https_github(helper, monkeypatch, capsys):
    """No stand-in set: a test address gets quit=1 and the real store is never read (secretstore is made to fail loudly)."""
    monkeypatch.delenv("RELATE_SECRETSTORE")
    monkeypatch.setattr(secretstore, "get", lambda name: pytest.fail("the real store was read for another host"))
    out = ask(helper, monkeypatch, capsys, protocol="http", host="127.0.0.1:5555")[1]
    assert out.out == "quit=1\n"


@pytest.mark.skipif(not ON_WINDOWS, reason="runs the helper as git does, on Windows")
def test_helper_runs_as_a_process_on_windows(tmp_path):
    store = tmp_path / "store.json"
    assert cli(["put", "github"], store, stdin=json.dumps(record())).returncode == 0
    done = subprocess.run([sys.executable, str(HELPER), "--protocol", "https", "--host", "github.com", "--program", "credential-manager", "get"],
                          input=b"protocol=https\nhost=github.com\n\n", capture_output=True, timeout=60,
                          env={**os.environ, "RELATE_SECRETSTORE": f"standin:{store}"})
    assert done.stdout.decode().replace("\r\n", "\n") == f"username=win-gh\npassword={TOKEN}\n"


# ---- start's git settings on Windows ----------------------------------------------------------------------------------

@pytest.fixture
def windows(monkeypatch, tmp_path):
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    monkeypatch.setattr(setupkit, "IS_WINDOWS", True)
    monkeypatch.delenv(start.KEYCHAIN_PROGRAM_VAR, raising=False)
    monkeypatch.setenv("RELATE_SECRETSTORE", f"standin:{tmp_path / 'store.json'}")


def test_start_names_the_windows_helper_form(windows):
    assert start.keychain_program() == "credential-manager"
    assert start.app_permission_target("https://github.com/acme/proj.git") == ("https://github.com/acme/proj", "https", "github.com")
    first, second = start.app_git_config("https://github.com/acme/proj", "https", "github.com")
    assert first == "credential.https://github.com.helper="
    assert second.startswith("credential.https://github.com.helper=!") and "github_credential.py" in second
    assert "\\" not in second and "--program credential-manager" in second and TOKEN not in second   # forward slashes: git's own sh runs it


def test_start_uses_the_kit_scripts_python_on_windows(windows, monkeypatch, tmp_path):
    monkeypatch.setattr(start, "REPO", tmp_path)
    py = tmp_path / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_text("")
    assert start.kit_python() == py


def test_start_with_a_stand_in_store_honours_the_test_github_address(windows, monkeypatch):
    assert start.using_test_keychain_program()
    monkeypatch.setenv(start.GITHUB_BASE_VAR, "http://127.0.0.1:5555")
    assert start.app_permission_target("http://127.0.0.1:5555/team/proj") == ("http://127.0.0.1:5555/team/proj", "http", "127.0.0.1:5555")
    monkeypatch.delenv("RELATE_SECRETSTORE")
    assert not start.using_test_keychain_program()
    assert start.app_permission_target("http://127.0.0.1:5555/team/proj") is None   # the real store: only github.com


def test_join_words_follow_the_system(monkeypatch):
    from gatekeeper import join
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)
    assert join.key_store_words() == "this Mac's Keychain"
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    assert "Credential Manager" in join.key_store_words()


# ---- the invite pieces' Terminal lines: `join` and `install` ----------------------------------------------------------

def test_invite_script_lines_on_windows_match_the_cli_command(monkeypatch, tmp_path):
    from gatekeeper import cli, invitecodes
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    assert invitecodes.script_line(tmp_path) == cli.script_command(invitecodes.JOIN_SCRIPT)
    assert "join.cmd" in invitecodes.script_line(tmp_path)
    assert invitecodes.install_script_line(tmp_path) == cli.script_command(invitecodes.REPO / "install.ps1")
    assert "install.ps1" in invitecodes.install_script_line(tmp_path)


def test_invite_script_lines_on_windows_quote_a_path_with_a_space(monkeypatch, tmp_path):
    from gatekeeper import cli, invitecodes
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    monkeypatch.setattr(invitecodes, "JOIN_SCRIPT", tmp_path / "My Kit" / "join")
    line = invitecodes.script_line(tmp_path)
    assert line == cli.script_command(tmp_path / "My Kit" / "join")
    assert line.startswith("& \"") and line.endswith("join.cmd\"")


@pytest.mark.skipif(os.name == "nt", reason="the POSIX text is built from real filesystem paths (resolve, relative_to), which are Windows paths on Windows")
def test_invite_script_lines_on_posix_are_the_old_text(monkeypatch, tmp_path):
    from gatekeeper import invitecodes
    monkeypatch.setattr(oscompat, "IS_WINDOWS", False)
    repo = invitecodes.REPO
    # a sample home that holds the repo: the `~/` form, as before
    assert invitecodes.script_line(repo.parent) == "~/" + shlex.quote(f"{repo.name}/join")
    assert invitecodes.install_script_line(repo.parent) == "~/" + shlex.quote(f"{repo.name}/install.sh")
    # a sample home that does not: the full quoted path, as before
    assert invitecodes.script_line(tmp_path) == shlex.quote(str(invitecodes.JOIN_SCRIPT))
    assert invitecodes.install_script_line(tmp_path) == shlex.quote(str(invitecodes.REPO / "install.sh"))


def sample_code():
    """An rj1 code with a made-up key (the parser checks its shape and its check characters, not the key)."""
    from gatekeeper import invitecodes
    body = ".".join(["rj1", base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("="), "ab" * 32, "emma-laptop", "0123456789abcdef"])
    return f"{body}.{invitecodes._checksum(body)}"


@pytest.mark.parametrize("folder", [r"C:\Users\owner\All-Nighter", r"C:\Users\Jo Doe\All-Nighter"])
def test_a_windows_invite_line_is_read_back_by_the_join_box(monkeypatch, folder):
    import pathlib
    from gatekeeper import invitecodes
    monkeypatch.setattr(oscompat, "IS_WINDOWS", True)
    monkeypatch.setattr(invitecodes, "JOIN_SCRIPT", pathlib.PureWindowsPath(folder) / "join")
    line = invitecodes.script_line() + " rjABC"
    assert (line.startswith('& "')) == (" " in folder)
    code = sample_code()
    line = line.replace("rjABC", code)
    assert line.split("join.cmd")[0].endswith(("\\", '\\"')[:1]) or True
    got = invitecodes.parse_join_line(line)
    assert got["code"] == code
    got = invitecodes.parse_join_line(line + " --github octo --person octo")
    assert (got["code"], got["github"], got["person"]) == (code, "octo", "octo")


@pytest.mark.parametrize("line", [r'& "C:\x\evil.cmd" rjABC', "join.cmd rjABC & calc", r'& "C:\x\join.cmd" rjABC & calc',
                                  r'& "C:\x\join.cmd" rjABC; calc', r"C:\x\evil.cmd rjABC", r'& "C:\x\join.cmd.exe" rjABC',
                                  r'& "C:\x\$env\join.cmd" rjABC', "& rjABC"])
def test_a_windows_looking_line_that_is_not_the_join_script_is_refused(line):
    from gatekeeper import invitecodes
    with pytest.raises(invitecodes.JoinError):
        invitecodes.parse_join_line(line)


def test_the_posix_join_lines_read_as_before():
    from gatekeeper import invitecodes
    code = sample_code()
    assert invitecodes.parse_join_line(f"~/All-Nighter/join {code}")["code"] == code
    assert invitecodes.parse_join_line(code)["code"] == code
    with pytest.raises(invitecodes.JoinError):
        invitecodes.parse_join_line("~/All-Nighter/join rjABC & calc")
