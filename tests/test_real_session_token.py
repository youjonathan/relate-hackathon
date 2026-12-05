"""tools/real-session/token.py: the Claude token in the macOS login Keychain, never in an argument list, a message or a file.

The Keychain tests keep a FAKE token under a service name of their own (never the real one) and delete it at the end;
they are skipped where there is no macOS `security` command. No model call, no real token."""

import importlib.util
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools" / "real-session"
FAKE = "sk-ant-oat01-FAKEFAKEFAKEFAKE_abc-123"


def load():
    spec = importlib.util.spec_from_file_location("relate_token_under_test", TOOLS / "token.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tk = load()
on_mac = pytest.mark.skipif(tk.security_path() is None, reason="needs the macOS `security` command")


@pytest.fixture
def service():
    name = f"relate-test-token-{uuid.uuid4().hex[:12]}"
    yield name
    if tk.security_path():
        subprocess.run(["security", "delete-generic-password", "-s", name, "-a", tk.ACCOUNT], capture_output=True)


def test_the_real_service_name_is_the_one_the_brief_names():
    assert tk.SERVICE == "relate-real-session-claude-token"


def test_the_store_command_has_the_token_only_on_stdin():
    argv, text = tk.store_commands(FAKE, "some-service")
    assert argv == ["security", "-i"] and FAKE in text and not any(FAKE in a for a in argv)
    assert "-w" not in argv


def test_storing_never_puts_the_token_in_any_argument_list(monkeypatch):
    calls = []

    def fake_run(argv, **kw):
        calls.append((list(argv), kw))
        return subprocess.CompletedProcess(argv, 0, FAKE if "find-generic-password" in argv else "", "")
    monkeypatch.setattr(tk, "security_path", lambda: "/usr/bin/security")
    monkeypatch.setattr(tk.subprocess, "run", fake_run)
    assert tk.store_token(FAKE, "svc") == len(FAKE)
    assert calls and all(FAKE not in " ".join(argv) for argv, _ in calls)
    add = [kw for argv, kw in calls if argv == ["security", "-i"]]
    assert len(add) == 1 and FAKE in add[0]["input"]
    assert all(kw.get("capture_output") for _, kw in calls)            # what `security` prints is never shown


@pytest.mark.parametrize("bad", ["", "short", "has a space in it 12345678901234567890", 'quote"inside-12345678901234567890',
                                 "new\nline-12345678901234567890", "semi;colon-12345678901234567890"])
def test_a_value_that_is_not_a_token_is_refused_before_anything_runs(monkeypatch, bad):
    monkeypatch.setattr(tk.subprocess, "run", lambda *a, **k: pytest.fail("nothing may run"))
    monkeypatch.setattr(tk, "security_path", lambda: "/usr/bin/security")
    with pytest.raises(tk.TokenError) as e:
        tk.store_token(bad, "svc")
    assert bad.strip() == "" or bad.strip() not in str(e.value)


def test_a_keychain_that_did_not_keep_it_is_an_error_without_the_token(monkeypatch):
    monkeypatch.setattr(tk, "security_path", lambda: "/usr/bin/security")
    monkeypatch.setattr(tk.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1 if "find-generic-password" in argv else 0, "", f"echo {FAKE}"))
    with pytest.raises(tk.TokenError) as e:
        tk.store_token(FAKE, "svc")
    assert FAKE not in str(e.value)


def test_main_store_asks_with_getpass_and_prints_only_a_length(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(tk.getpass, "getpass", lambda prompt="": asked.append(prompt) or FAKE)
    monkeypatch.setattr(tk, "store_token", lambda token, service=None: len(token))
    assert tk.main(["store"]) == 0
    out = capsys.readouterr()
    assert asked and str(len(FAKE)) in out.out and FAKE not in out.out + out.err


def test_the_token_cannot_be_given_as_an_argument(capsys):
    with pytest.raises(SystemExit):
        tk.main(["store", FAKE])


@on_mac
def test_store_check_read_and_forget_in_the_real_keychain_under_a_test_service(service, monkeypatch, capsys):
    monkeypatch.setenv(tk.SERVICE_ENV, service)
    assert tk.read_token() is None and tk.main(["check"]) == 1
    assert "no token is stored" in capsys.readouterr().out
    monkeypatch.setattr(tk.getpass, "getpass", lambda prompt="": FAKE)
    assert tk.main(["store"]) == 0
    assert tk.read_token() == FAKE and tk.read_token(service) == FAKE
    out = capsys.readouterr().out
    assert FAKE not in out
    assert tk.main(["check"]) == 0
    out = capsys.readouterr().out
    assert f"{len(FAKE)} characters" in out and FAKE not in out
    assert tk.main(["store"]) == 0 and tk.read_token() == FAKE          # storing again replaces
    assert tk.main(["forget"]) == 0 and tk.read_token() is None
    assert "deleted" in capsys.readouterr().out
    assert tk.main(["forget"]) == 0 and "no token was stored" in capsys.readouterr().out


@on_mac
def test_the_real_service_is_never_touched_by_these_tests(service):
    assert service != tk.SERVICE and tk.service_name(service) == service


@on_mac
def test_the_token_is_not_in_any_process_argument_list_while_it_is_stored(service):
    """`ps` during the store shows only `security -i`: checked by running the same command with a stand-in `security`."""
    fake_bin = Path(os.environ.get("TMPDIR", "/tmp")) / f"fake-security-{uuid.uuid4().hex[:8]}"
    fake_bin.mkdir()
    try:
        record = fake_bin / "record.txt"
        script = fake_bin / "security"
        script.write_text(f'#!/bin/sh\nps -p $$ -o command= >> "{record}"\ncat >> "{record}.stdin"\n')
        script.chmod(0o755)
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
        subprocess.run([sys.executable, "-c",
                        f"import importlib.util as u;s=u.spec_from_file_location('t','{TOOLS / 'token.py'}');m=u.module_from_spec(s);s.loader.exec_module(m);"
                        f"m.security_path=lambda:'/x';m.read_token=lambda service=None:'{FAKE}';m.store_token('{FAKE}','{service}')"],
                       env=env, capture_output=True, text=True, timeout=30)
        assert record.exists() and FAKE not in record.read_text() and "security -i" in record.read_text()
        assert FAKE in (fake_bin / "record.txt.stdin").read_text()
    finally:
        for f in fake_bin.iterdir():
            f.unlink()
        fake_bin.rmdir()


def test_this_folder_holding_a_token_py_does_not_break_the_standard_library():
    code = (f"import sys; sys.path.insert(0, {str(TOOLS)!r}); import tokenize, inspect, traceback, token, io; "
            "assert token.NAME == 1 and token.tok_name[1] == 'NAME' and hasattr(token, 'read_token'); "
            "list(tokenize.generate_tokens(io.StringIO('x = 1\\n').readline)); traceback.format_stack()")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr


def test_run_as_a_script_it_does_not_shadow_the_real_token_module():
    out = subprocess.run([sys.executable, str(TOOLS / "token.py"), "--help"], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0 and "store" in out.stdout and "check" in out.stdout and "forget" in out.stdout


def test_without_a_mac_there_is_no_token_and_no_crash(monkeypatch):
    monkeypatch.setattr(tk, "security_path", lambda: None)
    assert tk.read_token() is None
    with pytest.raises(tk.TokenError):
        tk.store_token(FAKE, "svc")
