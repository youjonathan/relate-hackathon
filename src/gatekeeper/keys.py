"""Ed25519 keys for signing permission slips and change notes.

The owner's private key signs slips; copies keep only public keys. Private key
files end in `.key` and never go into the repo.
"""

import base64
import binascii
import hashlib
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def generate_keypair() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    private = Ed25519PrivateKey.generate()
    return private, private.public_key()


ENCRYPTED_FORMAT = "relate-encrypted-key-v1"
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1
SALT_BYTES, NONCE_BYTES = 16, 12


class KeyFileError(Exception):
    """A private key file that cannot be used; the message says why in plain words."""


class PassphraseNeeded(KeyFileError):
    """The key file is encrypted and no passphrase was given."""


class WrongPassphrase(KeyFileError):
    """The passphrase does not open the key file."""


def _passphrase_bytes(passphrase: str) -> bytes:
    if not isinstance(passphrase, str) or not passphrase:
        raise KeyFileError("a passphrase must be some text, not empty")
    return passphrase.encode("utf-8")


def _derive(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(_passphrase_bytes(passphrase))


def _aad(n: int, r: int, p: int) -> bytes:
    return f"{ENCRYPTED_FORMAT} n={n} r={r} p={p}".encode("ascii")


def _write_new(path: str | Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def save_private_key(key: Ed25519PrivateKey, path: str | Path,
                     passphrase: str | None = None) -> None:
    """Write the private key, mode 0600; refuses to overwrite a file.

    With no passphrase: PEM PKCS8, unencrypted. With one: a JSON file holding the format
    name, the scrypt settings, a random salt and nonce and the AES-GCM ciphertext of the
    PEM; the key is derived from the passphrase with scrypt (not the library's own PEM
    encryption, which uses only 2,048 rounds of PBKDF2)."""
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    if passphrase is None:
        _write_new(path, pem)
        return
    salt, nonce = os.urandom(SALT_BYTES), os.urandom(NONCE_BYTES)
    box = AESGCM(_derive(passphrase, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)).encrypt(
        nonce, pem, _aad(SCRYPT_N, SCRYPT_R, SCRYPT_P))
    doc = {"format": ENCRYPTED_FORMAT, "kdf": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R,
           "p": SCRYPT_P, "salt": base64.b64encode(salt).decode("ascii"),
           "nonce": base64.b64encode(nonce).decode("ascii"),
           "ciphertext": base64.b64encode(box).decode("ascii")}
    _write_new(path, (json.dumps(doc, indent=1) + "\n").encode("ascii"))


def _encrypted_doc(data: bytes) -> dict | None:
    """The parsed encrypted-key file, or None if the bytes are not one (a plain PEM)."""
    if not data.lstrip().startswith(b"{"):
        return None
    try:
        doc = json.loads(data)
    except ValueError:
        raise KeyFileError("the key file is damaged") from None
    if not isinstance(doc, dict) or doc.get("format") != ENCRYPTED_FORMAT:
        raise KeyFileError("the key file is in a format this program does not know")
    return doc


def is_encrypted(path: str | Path) -> bool:
    """True if the private key file at `path` needs a passphrase."""
    return _encrypted_doc(Path(path).read_bytes()) is not None


def load_private_key(path: str | Path, passphrase: str | None = None) -> Ed25519PrivateKey:
    """Load a private key. An encrypted file needs the passphrase (PassphraseNeeded without
    one, WrongPassphrase for a wrong one); an unencrypted file loads as it always did."""
    data = Path(path).read_bytes()
    doc = _encrypted_doc(data)
    if doc is None:
        pem = data
    else:
        if passphrase is None:
            raise PassphraseNeeded("the key is protected by a passphrase")
        try:
            n, r, p = doc["n"], doc["r"], doc["p"]
            if (doc.get("kdf") != "scrypt" or any(type(v) is not int for v in (n, r, p))
                    or n < 2 ** 14 or n > 2 ** 16 or n & (n - 1) or not 1 <= r <= 8
                    or not 1 <= p <= 4):
                raise ValueError
            salt = base64.b64decode(doc["salt"], validate=True)
            nonce = base64.b64decode(doc["nonce"], validate=True)
            box = base64.b64decode(doc["ciphertext"], validate=True)
            if len(salt) != SALT_BYTES or len(nonce) != NONCE_BYTES:
                raise ValueError
        except (KeyError, ValueError, TypeError, binascii.Error):
            raise KeyFileError("the key file is damaged") from None
        try:
            pem = AESGCM(_derive(passphrase, salt, n, r, p)).decrypt(nonce, box, _aad(n, r, p))
        except InvalidTag:
            raise WrongPassphrase("wrong passphrase") from None
    key = serialization.load_pem_private_key(pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 private key")
    return key


def _raw(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def public_key_b64(key: Ed25519PublicKey) -> str:
    """The base64 of the key's raw 32 bytes, as a slip's `key` line holds it."""
    return base64.b64encode(_raw(key)).decode("ascii")


def save_public_key(key: Ed25519PublicKey, path: str | Path) -> None:
    """Write the base64 of the raw 32 bytes, plus a newline."""
    Path(path).write_text(base64.b64encode(_raw(key)).decode("ascii") + "\n", newline="\n")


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
        # one spelling only: the last character of a signature has unused bits, so other
        # texts decode to the same bytes; a signature is exactly what `sign` writes
        if base64.b64encode(sig).decode("ascii") != signature_b64:
            return False
        key.verify(sig, data)
    except (InvalidSignature, binascii.Error, ValueError, TypeError):
        return False
    return True
