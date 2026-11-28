"""Checking a passkey's signature (WebAuthn) without a browser.

A person signs one exact text, the "statement", with a passkey. The passkey
signs the statement's SHA-256 as its challenge. `verify_assertion` checks the
result the way a WebAuthn relying party does (W3C WebAuthn Level 3, section
7.2), for the relying party id `localhost`, and raises `PasskeyError` with a
plain reason on any failure.
"""

import base64
import hashlib
import json
import os
import re
import struct
from collections.abc import Collection

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

RP_ID = "localhost"
FLAG_USER_PRESENT = 0x01
FLAG_USER_VERIFIED = 0x04
FLAG_BACKUP_ELIGIBLE = 0x08
FLAG_BACKUP_STATE = 0x10

_B64U = re.compile(r"[A-Za-z0-9_-]*")


class PasskeyError(Exception):
    """A passkey check failed; the message says why in plain words."""


def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(text: str, what: str = "value") -> bytes:
    """Decode unpadded base64url; anything else is a PasskeyError."""
    if not isinstance(text, str) or not _B64U.fullmatch(text) or len(text) % 4 == 1:
        raise PasskeyError(f"the {what} is not valid base64url")
    try:
        data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        raise PasskeyError(f"the {what} is not valid base64url") from None
    if b64u_encode(data) != text:  # unused trailing bits must be zero: one text per value
        raise PasskeyError(f"the {what} is not valid base64url")
    return data


def _check_plain(obj) -> None:
    try:
        _check_plain_inner(obj)
    except RecursionError:
        raise PasskeyError("a statement is nested too deeply") from None


def _check_plain_inner(obj) -> None:
    if isinstance(obj, str):
        return
    if isinstance(obj, list):
        for item in obj:
            if not isinstance(item, str):
                raise PasskeyError("a statement holds only text, lists of text and dicts of those")
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise PasskeyError("a statement's keys must be text")
            _check_plain_inner(value)
        return
    raise PasskeyError("a statement holds only text, lists of text and dicts of those")


def canonical_statement(obj) -> bytes:
    """The one canonical JSON text of a statement, as UTF-8 bytes."""
    _check_plain(obj)
    try:
        text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise PasskeyError("a statement's text is not valid Unicode") from None
    except RecursionError:
        raise PasskeyError("a statement is nested too deeply") from None


def is_canonical(text: bytes) -> bool:
    """True if the text parses and re-encodes to exactly the same bytes."""
    try:
        return canonical_statement(json.loads(text.decode("utf-8"))) == text
    except (PasskeyError, ValueError, UnicodeDecodeError, RecursionError, AttributeError):
        return False


def challenge_for(statement: bytes) -> bytes:
    """The challenge a passkey signs: SHA-256 of the statement."""
    return hashlib.sha256(statement).digest()


def key_fingerprint(public_key_spki_der: bytes) -> str:
    """Short readable fingerprint: first 16 hex characters of SHA-256 of the key, in fours."""
    h = hashlib.sha256(public_key_spki_der).hexdigest()[:16]
    return " ".join(h[i : i + 4] for i in range(0, 16, 4))


def _load_p256(public_key_spki_der: bytes) -> ec.EllipticCurvePublicKey:
    try:
        key = serialization.load_der_public_key(public_key_spki_der)
    except (ValueError, TypeError):
        raise PasskeyError("the public key is not a valid SubjectPublicKeyInfo key") from None
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
        raise PasskeyError("the public key is not a P-256 key")
    return key


def is_p256_key(public_key_spki_der: bytes) -> bool:
    """True if the bytes are a P-256 public key in SubjectPublicKeyInfo DER form."""
    try:
        _load_p256(public_key_spki_der)
    except PasskeyError:
        return False
    return True


def _parts(assertion) -> tuple[bytes, bytes, bytes]:
    if not isinstance(assertion, dict):
        raise PasskeyError("the assertion is not a dict")
    out = []
    for name in ("authenticator_data", "client_data_json", "signature"):
        if name not in assertion:
            raise PasskeyError(f"the assertion has no {name.replace('_', ' ')}")
        out.append(b64u_decode(assertion[name], name.replace("_", " ")))
    return out[0], out[1], out[2]


def verify_assertion(
    statement: bytes,
    assertion: dict,
    public_key_spki_der: bytes,
    origins: Collection[str],
) -> None:
    """Return nothing if the passkey signed exactly this statement; else raise PasskeyError."""
    if isinstance(origins, (str, bytes)):
        raise PasskeyError("origins must be a collection of origin strings, not one string")
    origins = frozenset(origins)
    if not all(isinstance(o, str) for o in origins):
        raise PasskeyError("origins must all be strings")
    if not is_canonical(statement):
        raise PasskeyError("the statement is not in canonical form")
    key = _load_p256(public_key_spki_der)
    auth, cdata, sig = _parts(assertion)
    try:
        client = json.loads(cdata.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise PasskeyError("the client data is not valid UTF-8 JSON") from None
    if not isinstance(client, dict):
        raise PasskeyError("the client data is not a JSON object")
    if client.get("type") != "webauthn.get":
        raise PasskeyError("the client data type is not webauthn.get")
    if client.get("challenge") != b64u_encode(challenge_for(statement)):
        raise PasskeyError("the challenge is not the hash of this statement")
    origin = client.get("origin")
    if not isinstance(origin, str) or origin not in origins:
        raise PasskeyError("the origin is not one of the allowed origins")
    if client.get("crossOrigin") is True or "topOrigin" in client:
        raise PasskeyError("the passkey was used from a page inside another site")
    if len(auth) < 37:
        raise PasskeyError("the authenticator data is shorter than 37 bytes")
    if auth[:32] != hashlib.sha256(RP_ID.encode("ascii")).digest():
        raise PasskeyError(f"the relying party id is not {RP_ID}")
    flags = auth[32]
    if not flags & FLAG_USER_PRESENT:
        raise PasskeyError("the user-present flag is not set")
    if not flags & FLAG_USER_VERIFIED:
        raise PasskeyError("the user-verified flag is not set")
    if flags & FLAG_BACKUP_STATE and not flags & FLAG_BACKUP_ELIGIBLE:
        raise PasskeyError("the flags say backed up but not backup-eligible")
    try:
        key.verify(sig, auth + hashlib.sha256(cdata).digest(), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise PasskeyError("the signature does not match the key") from None


def signature_counter(assertion: dict) -> int:
    """The signature counter in the assertion's authenticator data. Stored by the caller, not checked."""
    auth, _, _ = _parts(assertion)
    if len(auth) < 37:
        raise PasskeyError("the authenticator data is shorter than 37 bytes")
    return struct.unpack(">I", auth[33:37])[0]


class SoftwarePasskey:
    """A passkey kept in memory, for tests and the scripted example only.

    It gives none of the protection a real passkey gives: its private key is an
    ordinary object any program can read, and nothing asks a person for a
    fingerprint or PIN. Never use it where a person's approval matters.
    """

    def __init__(self) -> None:
        self._private = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(16)
        self.counter = 0

    @property
    def public_key_spki_der(self) -> bytes:
        return self._private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    def assertion(self, statement: bytes, origin: str, flags: int = 0x05) -> dict:
        """An assertion over the statement, with user-present and user-verified set by default."""
        self.counter += 1
        cdata = json.dumps(
            {
                "type": "webauthn.get",
                "challenge": b64u_encode(challenge_for(statement)),
                "origin": origin,
                "crossOrigin": False,
            }
        ).encode("utf-8")
        auth = hashlib.sha256(RP_ID.encode("ascii")).digest() + bytes([flags]) + struct.pack(">I", self.counter)
        sig = self._private.sign(auth + hashlib.sha256(cdata).digest(), ec.ECDSA(hashes.SHA256()))
        return {
            "authenticator_data": b64u_encode(auth),
            "client_data_json": b64u_encode(cdata),
            "signature": b64u_encode(sig),
        }
