"""The key store: the owner key and the GitHub permission, kept in the system's own store (the Keychain on a Mac,
Credential Manager on Windows, the Secret Service on Linux) through the `keyring` library.

    get(name) -> str | None      the value, or None when none is stored
    put(name, value)             store it (replacing one that is there)
    delete(name)                 remove it; no error when it is absent

`name` is one of `NAMES` (`OWNER_KEY`, `GITHUB`); any other name raises `ValueError`. An item's service name is
`f"{PRODUCT_NAME}-{name}"` and its account name is the OS user name. The service `relate-hackathon-anthropic` (another
program's item) can never be produced, and is refused outright if it ever were. Values are short text; Credential
Manager holds about 1,200 characters per item. No value is printed, logged or put in an error; errors name the item.

`keyring` is imported inside the functions, so importing this module never needs it. When it is not installed
(or the system has no store) every call raises `StoreUnavailable`, one line saying so.

A stand-in store for tests and checks: set the environment variable `RELATE_SECRETSTORE` to
`standin:<absolute path of a JSON file>` and every call reads and writes that file instead (written to a temp file
and then replaced; mode 0600 on POSIX); `keyring` is never imported. `use_standin(path)` does the same inside one
process (`use_standin(None)` ends it); it wins over the environment variable.

Command line (what the desktop app calls on Windows; the value goes only on standard input and output, never in an argument):

    python -m gatekeeper.secretstore get <name>      prints the stored value (no newline added); exit 1 and nothing printed when none
    python -m gatekeeper.secretstore put <name>      reads the value from standard input (one trailing newline dropped)
    python -m gatekeeper.secretstore delete <name>   removes it; exit 0 even when absent

`<name>` is one of `NAMES` only. Exit codes: 0 done, 1 nothing stored (`get`) or an empty value (`put`), 2 `StoreUnavailable`,
64 wrong use (an unknown name, a missing word). A failure is one line on standard error that names the item, never the value.
"""
import getpass
import json
import os
import sys
from pathlib import Path

from . import oscompat
from .name import PRODUCT_NAME

OWNER_KEY = "owner-key"
GITHUB = "github"
NAMES = (OWNER_KEY, GITHUB)

FORBIDDEN_SERVICE = "relate-hackathon-anthropic"   # the Keychain item of another program: never read or changed here
ENV = "RELATE_SECRETSTORE"

_standin: Path | None = None


class StoreUnavailable(Exception):
    """The system key store cannot be used (`keyring` missing, no store on this machine, or the store failed)."""


def service_for(name: str) -> str:
    """The service name of an item; `ValueError` for a name that is not one of `NAMES`."""
    if name not in NAMES:
        raise ValueError(f"unknown key store item (must be one of {', '.join(NAMES)})")
    service = f"{PRODUCT_NAME}-{name}"
    if service == FORBIDDEN_SERVICE:
        raise ValueError("that key store service is not this program's")
    return service


def account() -> str:
    return getpass.getuser()


def use_standin(path) -> None:
    """Use the stand-in JSON file `path` from now on in this process (None goes back to the real store)."""
    global _standin
    _standin = None if path is None else Path(path)


def _standin_path() -> Path | None:
    if _standin is not None:
        return _standin
    text = os.environ.get(ENV, "")
    if not text:
        return None
    kind, _, where = text.partition(":")
    if kind != "standin" or not os.path.isabs(where):
        raise StoreUnavailable(f"{ENV} must be standin:<absolute path of a JSON file>")  # stand-in words (picks page)
    return Path(where)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise StoreUnavailable(f"the stand-in key store file {path} cannot be read") from None  # stand-in words (picks page)
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(json.dumps(data))
        oscompat.replace(tmp, path)
    except OSError:
        raise StoreUnavailable(f"the stand-in key store file {path} cannot be written") from None  # stand-in words (picks page)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _key(service: str) -> str:
    return f"{account()}@{service}"


def _keyring():
    try:
        import keyring
        import keyring.errors
    except ImportError:
        raise StoreUnavailable("the keyring library is not installed, so the key store cannot be used") from None  # stand-in words (picks page)
    return keyring


def get(name: str) -> str | None:
    service = service_for(name)
    path = _standin_path()
    if path is not None:
        value = _read(path).get(_key(service))
        return value if isinstance(value, str) else None
    keyring = _keyring()
    try:
        return keyring.get_password(service, account())
    except keyring.errors.KeyringError:
        raise StoreUnavailable(f"the key store could not be read for item {name}") from None  # stand-in words (picks page)


def put(name: str, value: str) -> None:
    service = service_for(name)
    if not isinstance(value, str):
        raise ValueError(f"the value for key store item {name} must be text")
    path = _standin_path()
    if path is not None:
        data = _read(path)
        data[_key(service)] = value
        _write(path, data)
        return
    keyring = _keyring()
    try:
        keyring.set_password(service, account(), value)
    except keyring.errors.KeyringError:
        raise StoreUnavailable(f"the key store could not save item {name}") from None  # stand-in words (picks page)


def delete(name: str) -> None:
    service = service_for(name)
    path = _standin_path()
    if path is not None:
        data = _read(path)
        if data.pop(_key(service), None) is not None:
            _write(path, data)
        return
    keyring = _keyring()
    try:
        keyring.delete_password(service, account())
    except keyring.errors.PasswordDeleteError:
        pass   # nothing was stored
    except keyring.errors.KeyringError:
        raise StoreUnavailable(f"the key store could not remove item {name}") from None  # stand-in words (picks page)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("get", "put", "delete") or argv[1] not in NAMES:
        sys.stderr.write(f"usage: python -m gatekeeper.secretstore get|put|delete {'|'.join(NAMES)}\n")   # stand-in words (picks page)
        return 64
    action, name = argv
    try:
        if action == "get":
            value = get(name)
            if value is None:
                return 1
            sys.stdout.write(value)
            sys.stdout.flush()
            return 0
        if action == "put":
            value = sys.stdin.buffer.read().decode("utf-8", "replace")
            if value.endswith("\n"):
                value = value[:-1].removesuffix("\r")
            if not value:
                sys.stderr.write(f"no value was given for key store item {name}\n")   # stand-in words (picks page)
                return 1
            put(name, value)
            return 0
        delete(name)
        return 0
    except StoreUnavailable as e:
        sys.stderr.write(f"{str(e).splitlines()[0]}\n")
        return 2
    except ValueError as e:
        sys.stderr.write(f"{str(e).splitlines()[0]}\n")
        return 64


if __name__ == "__main__":
    sys.exit(main())
