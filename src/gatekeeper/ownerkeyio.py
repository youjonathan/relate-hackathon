"""Reads the owner key for `start --owner-key-stdin` and `join invite --owner-key-stdin` (switch `app_setup`): ONE line of JSON,
`{"owner_key_pem": "<PEM text>"}`, on the stream (stdin). The key is never printed or logged, and no error carries the input."""
import json

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

FIELD = "owner_key_pem"
MAX_LINE = 65536   # a PEM key is a few hundred bytes


class OwnerKeyError(ValueError):
    """One plain line for a person; it never contains what was read."""


def read_owner_key(stream) -> Ed25519PrivateKey:
    line = stream.readline(MAX_LINE + 1)
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    if not line.strip() or len(line) > MAX_LINE:
        # stand-in words (picks page)
        raise OwnerKeyError("The owner key was not given: expected one line of JSON with an owner_key_pem field.")
    try:
        found = json.loads(line)
    except ValueError:
        # stand-in words (picks page)
        raise OwnerKeyError("The owner key line is not JSON.") from None
    pem = found.get(FIELD) if isinstance(found, dict) else None
    if not isinstance(pem, str) or not pem:
        # stand-in words (picks page)
        raise OwnerKeyError("The owner key line has no owner_key_pem field.")
    try:
        key = load_pem_private_key(pem.encode("utf-8"), password=None)
    except (ValueError, TypeError):
        # stand-in words (picks page)
        raise OwnerKeyError("The owner key is not an unencrypted private key.") from None
    if not isinstance(key, Ed25519PrivateKey):
        # stand-in words (picks page)
        raise OwnerKeyError("The owner key is not an Ed25519 key.")
    return key
