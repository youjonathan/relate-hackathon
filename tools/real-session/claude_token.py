#!/usr/bin/env python3
"""The Claude token the real-session helpers run under, kept in the macOS login Keychain.

  claude_token.py store    asks for the token with a hidden prompt (from `CLAUDE_CONFIG_DIR=$(mktemp -d) claude setup-token`)
  claude_token.py check    says whether one is stored and how many characters it has; never the token
  claude_token.py forget   deletes it

The token is never an argument, never an environment variable he types, never echoed and never logged. `store` feeds
`add-generic-password` to `security -i` through its standard input, so the token is in no process's argument list (`ps`
would show a `-w VALUE`). `read_token()` is for the other tools (run.py, modal_machine.py): it reads with
`security find-generic-password -w`, output captured, and returns the token or None. Standard library; macOS only
(elsewhere `read_token()` is None).
"""

import argparse
import getpass
import os
import re
import shutil
import subprocess
import sys

SERVICE = "relate-real-session-claude-token"
ACCOUNT = "claude-code-oauth-token"
SERVICE_ENV = "RELATE_REAL_SESSION_TOKEN_SERVICE"   # tests only: a service name (not a secret) so a test keeps its fake token apart from the real one
SHAPE = re.compile(r"[A-Za-z0-9._~+/=:-]{20,4000}")   # what a token from `claude setup-token` looks like; quotes and spaces cannot be in it


class TokenError(Exception):
    """A plain reason the token could not be stored, read or deleted. Never holds the token."""


def service_name(service=None) -> str:
    return service or os.environ.get(SERVICE_ENV) or SERVICE


def security_path():
    return shutil.which("security") if sys.platform == "darwin" else None


def store_commands(token: str, service: str) -> tuple[list, str]:
    """(argv, stdin text) of the one `security` call that stores the token. The token is in the stdin text only."""
    return ["security", "-i"], f'add-generic-password -U -s "{service}" -a "{ACCOUNT}" -w "{token}"\n'


def store_token(token: str, service=None) -> int:
    """Save the token (replacing an earlier one); returns its length. Raises TokenError, with no token in the message."""
    token = (token or "").strip()
    if not SHAPE.fullmatch(token):
        raise TokenError("that does not look like a token from `claude setup-token` (letters, digits and - _ . only, no spaces); nothing was stored")
    if security_path() is None:
        raise TokenError("the macOS `security` command is not here; the token can only be kept in a Mac's Keychain")
    service = service_name(service)
    argv, text = store_commands(token, service)
    try:
        subprocess.run(argv, input=text, capture_output=True, text=True, timeout=60)   # its output is dropped: an error line may echo the command
    except (OSError, subprocess.TimeoutExpired):
        raise TokenError("the `security` command did not run; nothing was stored") from None
    if read_token(service) != token:   # `security -i` exits 0 even when a command failed, so look
        raise TokenError("the Keychain did not keep the token (it may be locked); nothing was stored")
    return len(token)


def read_token(service=None):
    """The stored token, or None when there is none or this is not a Mac. Never printed by this module."""
    if security_path() is None:
        return None
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", service_name(service), "-a", ACCOUNT, "-w"],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = out.stdout.strip() if out.returncode == 0 else ""
    return value or None


def forget_token(service=None) -> bool:
    """Delete the stored token; True if there was one."""
    if security_path() is None:
        raise TokenError("the macOS `security` command is not here")
    out = subprocess.run(["security", "delete-generic-password", "-s", service_name(service), "-a", ACCOUNT],
                         capture_output=True, text=True, timeout=60)
    return out.returncode == 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="claude_token.py", description=__doc__.split("\n")[0])
    p.add_argument("cmd", choices=("store", "check", "forget"))
    a = p.parse_args(argv)
    try:
        if a.cmd == "store":
            token = getpass.getpass("Claude token (from `claude setup-token`; typed hidden, nothing shows): ")
            print(f"stored a token of {store_token(token)} characters in the login Keychain (service {service_name()}); it was not shown.")
        elif a.cmd == "check":
            token = read_token()
            print(f"a token is stored ({len(token)} characters)" if token else "no token is stored")
            return 0 if token else 1
        else:
            print("the stored token was deleted" if forget_token() else "no token was stored")
    except TokenError as e:
        print(f"claude_token.py stopped: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
