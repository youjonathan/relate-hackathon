"""Ed25519 keys for signing permission slips and change notes.

The owner's private key signs slips; copies keep only public keys. Private key
files end in `.key` and never go into the repo.
"""

import base64
import binascii
import hashlib
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def generate_keypair() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    private = Ed25519PrivateKey.generate()
    return private, private.public_key()


def save_private_key(key: Ed25519PrivateKey, path: str | Path) -> None:
    """Write PEM PKCS8, unencrypted, mode 0600. Refuses to overwrite a file."""
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pem)


def load_private_key(path: str | Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 private key")
    return key


def _raw(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def save_public_key(key: Ed25519PublicKey, path: str | Path) -> None:
    """Write the base64 of the raw 32 bytes, plus a newline."""
    Path(path).write_text(base64.b64encode(_raw(key)).decode("ascii") + "\n")


def load_public_key(path: str | Path) -> Ed25519PublicKey:
    raw = base64.b64decode(Path(path).read_text().strip(), validate=True)
    return Ed25519PublicKey.from_public_bytes(raw)


def key_id(key: Ed25519PublicKey) -> str:
    """Short fingerprint for display: first 16 hex characters of sha256 of the raw key."""
    return hashlib.sha256(_raw(key)).hexdigest()[:16]


def sign(key: Ed25519PrivateKey, data: bytes) -> str:
    return base64.b64encode(key.sign(data)).decode("ascii")


def verify(key: Ed25519PublicKey, data: bytes, signature_b64: str) -> bool:
    """True only for a good signature; False (never an error) for anything else."""
    try:
        sig = base64.b64decode(signature_b64, validate=True)
        key.verify(sig, data)
    except (InvalidSignature, binascii.Error, ValueError, TypeError):
        return False
    return True
