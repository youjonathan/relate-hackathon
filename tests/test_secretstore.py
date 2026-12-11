"""`secretstore`: the stand-in store, the refused names and the service guard, `StoreUnavailable`, and (where
`keyring` is installed) the calls to keyring, against an in-memory backend, never the real store."""

import importlib.util
import json
import os
import sys
import uuid

import pytest

from gatekeeper import secretstore
from gatekeeper.name import PRODUCT_NAME

HAS_KEYRING = importlib.util.find_spec("keyring") is not None


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(secretstore.ENV, raising=False)
    secretstore.use_standin(None)
    yield
    secretstore.use_standin(None)


def test_standin_round_trip(tmp_path):
    path = tmp_path / "store.json"
    secretstore.use_standin(path)
    assert secretstore.get(secretstore.OWNER_KEY) is None
    secretstore.put(secretstore.OWNER_KEY, "value-one")
    secretstore.put(secretstore.GITHUB, "value-two")
    assert secretstore.get(secretstore.OWNER_KEY) == "value-one"
    assert secretstore.get(secretstore.GITHUB) == "value-two"
    secretstore.put(secretstore.OWNER_KEY, "value-three")
    assert secretstore.get(secretstore.OWNER_KEY) == "value-three"
    secretstore.delete(secretstore.OWNER_KEY)
    assert secretstore.get(secretstore.OWNER_KEY) is None
    assert secretstore.get(secretstore.GITHUB) == "value-two"
    secretstore.delete(secretstore.OWNER_KEY)   # absent: no error
    assert json.loads(path.read_text())
    assert not list(tmp_path.glob("*.tmp"))
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600


def test_standin_by_environment_never_imports_keyring(tmp_path, monkeypatch):
    monkeypatch.setenv(secretstore.ENV, f"standin:{tmp_path / 'env.json'}")
    monkeypatch.setitem(sys.modules, "keyring", None)   # an import of it would fail
    secretstore.put(secretstore.GITHUB, "v")
    assert secretstore.get(secretstore.GITHUB) == "v"
    secretstore.delete(secretstore.GITHUB)
    assert secretstore.get(secretstore.GITHUB) is None


def test_environment_must_be_absolute_standin(monkeypatch):
    for bad in ("standin:relative.json", "other:/x.json", "garbage"):
        monkeypatch.setenv(secretstore.ENV, bad)
        with pytest.raises(secretstore.StoreUnavailable):
            secretstore.get(secretstore.OWNER_KEY)


def test_refused_names(tmp_path):
    secretstore.use_standin(tmp_path / "s.json")
    for bad in ("anthropic", "owner_key", "", "OWNER-KEY", "../x"):
        for call in (lambda n: secretstore.get(n), lambda n: secretstore.put(n, "v"), lambda n: secretstore.delete(n)):
            with pytest.raises(ValueError):
                call(bad)


def test_service_names_and_the_guard():
    assert secretstore.service_for(secretstore.OWNER_KEY) == f"{PRODUCT_NAME}-owner-key"
    assert secretstore.service_for(secretstore.GITHUB) == f"{PRODUCT_NAME}-github"
    produced = {secretstore.service_for(n) for n in secretstore.NAMES}
    assert secretstore.FORBIDDEN_SERVICE == "relate-hackathon-anthropic"
    assert secretstore.FORBIDDEN_SERVICE not in produced
    with pytest.raises(ValueError):
        secretstore.service_for("anthropic")


def test_guard_refuses_the_forbidden_service_outright(monkeypatch):
    monkeypatch.setattr(secretstore, "NAMES", ("anthropic",))
    monkeypatch.setattr(secretstore, "PRODUCT_NAME", "relate-hackathon")
    with pytest.raises(ValueError):
        secretstore.service_for("anthropic")


def test_no_value_in_errors(tmp_path, monkeypatch):
    secret = "s3cret-" + uuid.uuid4().hex
    texts = []
    secretstore.use_standin(tmp_path / "s.json")
    for call in (lambda: secretstore.put("nope", secret), lambda: secretstore.put(secretstore.GITHUB, 5)):
        with pytest.raises(ValueError) as e:
            call()
        texts.append(str(e.value))
    bad = tmp_path / "bad.json"
    bad.write_text("{not json " + secret)
    secretstore.use_standin(bad)
    with pytest.raises(secretstore.StoreUnavailable) as e:
        secretstore.get(secretstore.GITHUB)
    texts.append(str(e.value))
    secretstore.use_standin(None)
    monkeypatch.setitem(sys.modules, "keyring", None)
    with pytest.raises(secretstore.StoreUnavailable) as e:
        secretstore.put(secretstore.GITHUB, secret)
    texts.append(str(e.value))
    assert all(secret not in t for t in texts)


def test_store_unavailable_when_keyring_cannot_be_imported(monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", None)
    for call in (lambda: secretstore.get(secretstore.OWNER_KEY), lambda: secretstore.put(secretstore.OWNER_KEY, "v"),
                 lambda: secretstore.delete(secretstore.OWNER_KEY)):
        with pytest.raises(secretstore.StoreUnavailable) as e:
            call()
        assert "keyring" in str(e.value) and "\n" not in str(e.value)


def test_importing_the_module_does_not_import_keyring():
    import subprocess
    code = "import sys; sys.path.insert(0, %r); import gatekeeper.secretstore; print('keyring' in sys.modules)" % (
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "False"


@pytest.mark.skipif(not HAS_KEYRING, reason="keyring is not installed here")
def test_default_path_calls_keyring_with_service_and_account(monkeypatch):
    import keyring
    import keyring.backend
    import keyring.errors

    class Memory(keyring.backend.KeyringBackend):
        priority = 1
        def __init__(self):
            self.items = {}
        def get_password(self, service, username):
            return self.items.get((service, username))
        def set_password(self, service, username, password):
            self.items[(service, username)] = password
        def delete_password(self, service, username):
            if (service, username) not in self.items:
                raise keyring.errors.PasswordDeleteError("absent")
            del self.items[(service, username)]

    before = keyring.get_keyring()
    memory = Memory()
    keyring.set_keyring(memory)
    try:
        assert secretstore.get(secretstore.OWNER_KEY) is None
        secretstore.put(secretstore.OWNER_KEY, "v1")
        user = secretstore.account()
        assert memory.items == {(f"{PRODUCT_NAME}-owner-key", user): "v1"}
        assert secretstore.get(secretstore.OWNER_KEY) == "v1"
        secretstore.delete(secretstore.OWNER_KEY)
        secretstore.delete(secretstore.OWNER_KEY)   # absent: no error
        assert memory.items == {}
        assert not any(s == secretstore.FORBIDDEN_SERVICE for s, _ in memory.items)
    finally:
        keyring.set_keyring(before)


@pytest.mark.skipif(os.name != "nt" or not HAS_KEYRING, reason="Windows with keyring only")
def test_windows_credential_manager_round_trip(monkeypatch):
    service_suffix = uuid.uuid4().hex[:12]
    monkeypatch.setattr(secretstore, "PRODUCT_NAME", f"relate-check-{service_suffix}")   # a made-up service
    value = "v-" + uuid.uuid4().hex
    try:
        assert secretstore.get(secretstore.GITHUB) is None
        secretstore.put(secretstore.GITHUB, value)
        assert secretstore.get(secretstore.GITHUB) == value
    finally:
        secretstore.delete(secretstore.GITHUB)
    assert secretstore.get(secretstore.GITHUB) is None
