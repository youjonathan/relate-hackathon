"""The All-Nighter's tests never read the real Keychain item (the guard is the autouse fixture in conftest.py)."""
import os

import pytest

from gatekeeper.overnight import safety

from conftest import never_asked_for_the_default, reads_the_real_keychain_item


def test_the_guard_covers_every_all_nighter_test_module_and_only_those():
    assert reads_the_real_keychain_item("test_overnight_summary")
    assert reads_the_real_keychain_item("test_overnight_keychain_guard")
    assert reads_the_real_keychain_item("test_agentroutes")
    assert not reads_the_real_keychain_item("test_store")


def test_a_read_in_an_all_nighter_test_asks_for_the_made_up_name_never_the_default(monkeypatch):
    asked = []
    monkeypatch.setattr(safety.claude_token.subprocess, "run",
                        lambda argv, **k: asked.append(argv[argv.index("-s") + 1]) or type("R", (), {"returncode": 1, "stdout": ""})())
    monkeypatch.setattr(safety.claude_token, "security_path", lambda: "/usr/bin/security")
    assert safety.stored_token() is None
    assert asked == [os.environ[safety.claude_token.SERVICE_ENV]]
    assert asked != [safety.claude_token.SERVICE]


def test_a_read_of_the_default_service_fails_the_test_that_made_it():
    never_asked_for_the_default(["somewhere-else"])
    with pytest.raises(AssertionError, match="real Keychain item"):
        never_asked_for_the_default(["somewhere-else", safety.claude_token.SERVICE])


def test_a_read_of_the_default_service_is_stopped_before_security_runs(monkeypatch, all_nighter_tests_never_read_the_real_keychain):
    ran = []
    monkeypatch.setattr(safety.claude_token.subprocess, "run", lambda *a, **k: ran.append(a) or None)
    monkeypatch.setattr(safety.claude_token, "security_path", lambda: "/usr/bin/security")
    with pytest.raises(AssertionError, match="about to read the real Keychain item"):
        safety.claude_token.read_token(safety.claude_token.SERVICE)
    monkeypatch.delenv(safety.claude_token.SERVICE_ENV)  # no made-up name either: the default would be read
    with pytest.raises(AssertionError, match="about to read the real Keychain item"):
        safety.stored_token()
    assert ran == []  # `security find-generic-password` was never started
    all_nighter_tests_never_read_the_real_keychain.clear()  # this test made those asks on purpose
    monkeypatch.setenv(safety.claude_token.SERVICE_ENV, "relate-all-nighter-test-holds-nothing")
