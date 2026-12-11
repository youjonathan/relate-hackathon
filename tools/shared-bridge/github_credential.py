#!/usr/bin/env python3
"""A git credential helper that hands git the GitHub permission the All-Nighter app keeps in the Mac's Keychain.

Git runs it as `<helper> --protocol https --host github.com --program /usr/bin/security get` (and `store` or `erase`),
the request on its standard input as `key=value` lines. On `get`, and only when the request's protocol and host are
the ones named in this helper's own arguments, it runs the Keychain program for the one item (service
`relate-hackathon-github`, account `repo-permission`), checks the record the way `desktop/keep.js` `validRecord` does and
prints `username=<login>` and `password=<access token>` to git on standard output. On anything else (another host, no
item, a record that is not valid or has expired, `store`, `erase`) it prints nothing and exits 0; for its own protocol and
host with no usable item it prints `quit=1`, so git asks no askpass program and no prompt after it. When the program is the
Mac's own `/usr/bin/security` (its real path or its contents, so a link to it and a copy of it count), it answers only for protocol `https` and host
`github.com`: for any other address named in its own arguments it runs nothing and prints `quit=1` (git asks nobody else), so the
real Keychain item never goes to a test or another address. It never writes or
deletes the Keychain item, never writes a file, and says nothing on standard error: what it reads goes only to git.
Standard library only, Python 3.11 or later, like bridge.py.

On Windows there is no Keychain program: the record is read from the key store (Credential Manager) through
`gatekeeper.secretstore`, item `github`, found under `RELATE_SRC` when that is set, else the repo's own `src` folder (this
file is run with the kit's Python, so `keyring` is there). The value is the record as JSON or, as on the Mac, its base64url.
The `--program` argument must still be given (the kit passes `credential-manager`); it is not run. Everything else is as
above, and with the real store (no `RELATE_SECRETSTORE` stand-in) it answers only for protocol `https` and host `github.com`.
"""
import base64
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SERVICE = "relate-hackathon-github"
ACCOUNT = "repo-permission"
REAL_PROGRAM = os.path.realpath("/usr/bin/security")   # the Mac's own Keychain program
LOGIN = re.compile(r"(?=.{1,39}$)[A-Za-z0-9]+(-[A-Za-z0-9]+)*")
TOKEN = re.compile(r"[A-Za-z0-9_.-]{8,2000}")
TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
REQUIRED = ("v", "login", "id", "scope", "access_token", "made_at")
IS_WINDOWS = os.name == "nt"
OPTIONAL = ("refresh_token", "expires_at", "refresh_token_expires_at")


def moment(text):
    """The time a record's field names, or None when it is not the form `toISOString` writes."""
    if not isinstance(text, str) or not TIME.fullmatch(text):
        return None
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        return None


def valid_record(r):
    """The same rule as `validRecord` in desktop/keep.js."""
    if not isinstance(r, dict) or not all(k in r for k in REQUIRED) or not all(k in REQUIRED or k in OPTIONAL for k in r):
        return False
    if r["v"] != 1 or isinstance(r["v"], bool):
        return False
    if not isinstance(r["login"], str) or not LOGIN.fullmatch(r["login"]):
        return False
    if not isinstance(r["id"], str) or not re.fullmatch(r"[1-9][0-9]*", r["id"]):
        return False
    if not isinstance(r["scope"], str) or len(r["scope"]) > 500:
        return False
    for k in ("access_token", "refresh_token"):
        if k in r and (not isinstance(r[k], str) or not TOKEN.fullmatch(r[k])):
            return False
    return all(moment(r[k]) is not None for k in ("made_at", "expires_at", "refresh_token_expires_at") if k in r)


def decode(value):
    """The record in the Keychain item's value (base64url of JSON), or None."""
    value = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        return None
    try:
        record = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return record if valid_record(record) else None


def read_item(program, service):
    """The Keychain item's value, or None. The program runs with PATH, HOME and (for a stand-in) its data file's name
    only; its standard error is dropped unread."""
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/")}
    if os.environ.get("RELATE_STANDIN_KEYCHAIN"):
        env["RELATE_STANDIN_KEYCHAIN"] = os.environ["RELATE_STANDIN_KEYCHAIN"]
    try:
        done = subprocess.run([program, "find-generic-password", "-s", service, "-a", ACCOUNT, "-w"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0 or len(done.stdout) > 65536:
        return None
    return done.stdout.decode("utf-8", "replace")


def is_real_program(path):
    """Whether this file is the Mac's own Keychain program: its real path is the real program's, or its contents are the same
    bytes (a copy at another path; the size is compared first). The real program is only read as a file, never run."""
    try:
        if os.path.realpath(path) == REAL_PROGRAM:
            return True
        if os.path.getsize(path) != os.path.getsize(REAL_PROGRAM):
            return False
        with open(path, "rb") as ours, open(REAL_PROGRAM, "rb") as real:
            while True:
                a, b = ours.read(65536), real.read(65536)
                if a != b:
                    return False
                if not a:
                    return True
    except OSError:
        return False


def read_store_value():
    """Windows: the `github` item's value from the key store, or None (nothing is raised, nothing printed)."""
    src = os.environ.get("RELATE_SRC") or str(Path(__file__).resolve().parents[2] / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    try:
        from gatekeeper import secretstore
        return secretstore.get(secretstore.GITHUB)
    except Exception:
        return None


def decode_stored(value):
    """The record in a key store value: JSON, or base64url of JSON like the Mac's item; None when it is not a valid record."""
    value = value.strip()
    if value.startswith("{"):
        try:
            record = json.loads(value)
        except ValueError:
            return None
        return record if valid_record(record) else None
    return decode(value)


def using_standin_store():
    return os.environ.get("RELATE_SECRETSTORE", "").startswith("standin:")


def main(argv):
    protocol = host = program = None
    service = SERVICE
    action = None
    it = iter(argv)
    for a in it:
        if a == "--protocol":
            protocol = next(it, None)
        elif a == "--host":
            host = next(it, None)
        elif a == "--program":
            program = next(it, None)
        elif a == "--service":
            service = next(it, None)
        else:
            action = a
    request = {}
    for line in sys.stdin.read().splitlines():
        key, eq, value = line.partition("=")
        if eq:
            request[key] = value
    if action != "get" or not protocol or not host or not program or not service:
        return 0
    if request.get("protocol") != protocol or request.get("host") != host:
        return 0
    real = (not using_standin_store()) if IS_WINDOWS else is_real_program(program)
    if real and (protocol, host) != ("https", "github.com"):
        sys.stdout.write("quit=1\n")   # the Mac's own Keychain program answers only for https and github.com: nothing is run, git asks nobody else
        sys.stdout.flush()
        return 0
    if IS_WINDOWS:
        value = read_store_value()
        record = decode_stored(value) if value else None
    else:
        value = read_item(program, service)
        record = decode(value) if value else None
    if record is not None and "expires_at" in record and moment(record["expires_at"]) <= datetime.datetime.now(datetime.timezone.utc):
        record = None
    if record is None:   # nothing to give for this host: tell git to ask nobody else (no askpass program, no prompt)
        sys.stdout.write("quit=1\n")
        sys.stdout.flush()
        return 0
    sys.stdout.write(f"username={record['login']}\npassword={record['access_token']}\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except Exception:   # nothing it read may reach a log or a trace
        code = 0
    sys.exit(code)
