"""SSH Ed25519 key text and the offline check of a GitHub-registered key's signature.

Everything here is offline: no network, no `gh`. The gatekeeper and the slips import this module
and never `githubkeys` (which reads GitHub). See `docs/github-signin.md`.
"""

import base64
import binascii
import hashlib
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import passkeys

_TYPE = b"ssh-ed25519"
_B64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_LOGIN = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")


class SshKeyError(Exception):
    """A key text that cannot be used; the message says why."""


# ---- the key text ------------------------------------------------------------------------

def is_login(text: object) -> bool:
    """A GitHub login: 1 to 39 letters, digits and single hyphens, none at either end."""
    return isinstance(text, str) and len(text) <= 39 and _LOGIN.fullmatch(text) is not None


def parse_openssh_ed25519(text: object) -> bytes:
    """The 32 raw key bytes of `ssh-ed25519 <base64>` (one space, no comment, no other text).
    Strict: any other form raises SshKeyError."""
    bad = SshKeyError("not an SSH Ed25519 public key: it must be exactly `ssh-ed25519 ` and the "
                      "key's base64, with no comment")
    if not isinstance(text, str):
        raise bad
    kind, space, b64 = text.partition(" ")
    if kind != "ssh-ed25519" or not space or not _B64.fullmatch(b64):
        raise bad
    try:
        wire = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise bad from None
    if base64.b64encode(wire).decode("ascii") != b64:
        raise bad
    prefix = len(_TYPE).to_bytes(4, "big") + _TYPE + (32).to_bytes(4, "big")
    if len(wire) != len(prefix) + 32 or not wire.startswith(prefix):
        raise bad
    return wire[len(prefix):]


def key_fingerprint(text: str) -> str:
    """The first 16 hex characters of the SHA-256 of the raw 32-byte key, in four groups of four
    (the look of `passkeys.key_fingerprint`; the app works out the same)."""
    h = hashlib.sha256(parse_openssh_ed25519(text)).hexdigest()[:16]
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


def normal_fingerprint(text: str) -> str | None:
    """A typed fingerprint (any spacing or case) as `1a2b 3c4d 5e6f 7a8b`, or None."""
    h = re.sub(r"[\s-]", "", text).lower() if isinstance(text, str) else ""
    if not re.fullmatch(r"[0-9a-f]{16}", h):
        return None
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


# ---- the signature (offline: every copy checks it, nothing here calls GitHub) ---------------

SIGNED_PREFIX = b"relate-statement-v1\n"  # the key signs nothing else a copy would accept
SIG_BYTES = 64


def signed_bytes(statement: str) -> bytes:
    """The exact bytes a person's GitHub-registered key signs for a statement."""
    return SIGNED_PREFIX + statement.encode("utf-8")


def signature_problem(github_key: str, github_sig: str, statement: str) -> str | None:
    """None if `github_sig` (64 bytes, unpadded base64url) is the Ed25519 signature of
    `signed_bytes(statement)` by `github_key`; else why not, in plain words."""
    try:
        sig = passkeys.b64u_decode(github_sig, "GitHub signature")
    except passkeys.PasskeyError as e:
        return str(e)
    if len(sig) != SIG_BYTES:
        return "the GitHub signature is not 64 bytes"
    try:
        key = Ed25519PublicKey.from_public_bytes(parse_openssh_ed25519(github_key))
        key.verify(sig, signed_bytes(statement))
    except (SshKeyError, ValueError):
        return "the GitHub key in the slip cannot be read"
    except InvalidSignature:
        return "the GitHub key's signature does not verify over this statement"
    return None


