import hashlib
import json
import struct

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.hazmat.primitives.asymmetric.utils import (
    decode_dss_signature,
    encode_dss_signature,
)

from gatekeeper.passkeys import (
    PasskeyError,
    SoftwarePasskey,
    b64u_decode,
    b64u_encode,
    canonical_statement,
    challenge_for,
    is_canonical,
    key_fingerprint,
    signature_counter,
    verify_assertion,
)

ORIGIN = "http://localhost:8765"
ORIGINS = {ORIGIN}
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


@pytest.fixture
def pk():
    return SoftwarePasskey()


@pytest.fixture
def statement():
    return canonical_statement({"person": "maya", "sentence": "Drop email login", "goes": ["a", "b"]})


def hand_made(pk, statement, *, client=None, auth=None, flags=0x05, rp="localhost"):
    """An assertion built by hand so one field can be wrong; signed correctly over what it holds."""
    fields = {
        "type": "webauthn.get",
        "challenge": b64u_encode(challenge_for(statement)),
        "origin": ORIGIN,
        "crossOrigin": False,
    }
    fields.update(client or {})
    cdata = json.dumps(fields).encode()
    if auth is None:
        auth = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack(">I", 1)
    sig = pk._private.sign(auth + hashlib.sha256(cdata).digest(), ec.ECDSA(hashes.SHA256()))
    return {
        "authenticator_data": b64u_encode(auth),
        "client_data_json": b64u_encode(cdata),
        "signature": b64u_encode(sig),
    }


def refused(statement, assertion, pk, reason, key=None, origins=ORIGINS):
    with pytest.raises(PasskeyError, match=reason):
        verify_assertion(statement, assertion, key or pk.public_key_spki_der, origins)


def test_good_assertion_passes(pk, statement):
    a = pk.assertion(statement, ORIGIN)
    assert verify_assertion(statement, a, pk.public_key_spki_der, ORIGINS) is None


def test_another_statement_refused(pk, statement):
    a = pk.assertion(statement, ORIGIN)
    other = canonical_statement({"person": "maya", "sentence": "Keep email login", "goes": ["a", "b"]})
    refused(other, a, pk, "challenge")


def test_statement_not_canonical_refused(pk):
    loose = b'{"b": "1", "a": "2"}'
    a = pk.assertion(loose, ORIGIN)
    refused(loose, a, pk, "canonical")


def test_number_in_statement_refused(pk):
    with pytest.raises(PasskeyError, match="only text"):
        canonical_statement({"count": 3})
    raw = b'{"count":3}'
    refused(raw, pk.assertion(raw, ORIGIN), pk, "canonical")


@pytest.mark.parametrize("bad", [True, None, 1.5, {"a": [1]}, {"a": [["x"]]}, ("a",), {1: "a"}])
def test_other_values_not_allowed_in_statement(bad):
    with pytest.raises(PasskeyError):
        canonical_statement(bad)


def test_canonical_form_and_is_canonical():
    assert canonical_statement({"b": "é", "a": ["x"]}) == '{"a":["x"],"b":"é"}'.encode()
    assert is_canonical(b'{"a":["x"],"b":"\xc3\xa9"}')
    assert not is_canonical(b'{"b":"1","a":"2"}')
    assert not is_canonical(b'{"a": "1"}')
    assert not is_canonical(b'{"a":"\\u00e9"}')
    assert not is_canonical(b'{"a":"1","a":"2"}')
    assert not is_canonical(b'{"a":1}')
    assert not is_canonical(b"\xff")
    assert not is_canonical(b"not json")


def test_challenge_is_sha256(statement):
    assert challenge_for(statement) == hashlib.sha256(statement).digest()


def test_wrong_type_refused(pk, statement):
    refused(statement, hand_made(pk, statement, client={"type": "webauthn.create"}), pk, "type")


def test_wrong_challenge_refused(pk, statement):
    a = hand_made(pk, statement, client={"challenge": b64u_encode(b"x" * 32)})
    refused(statement, a, pk, "challenge")


def test_origin_not_listed_refused(pk, statement):
    refused(statement, pk.assertion(statement, "http://evil.example"), pk, "origin")


def test_another_port_refused(pk, statement):
    refused(statement, pk.assertion(statement, "http://localhost:3000"), pk, "origin")


def test_cross_origin_true_refused(pk, statement):
    refused(statement, hand_made(pk, statement, client={"crossOrigin": True}), pk, "another site")


def test_top_origin_refused(pk, statement):
    refused(statement, hand_made(pk, statement, client={"topOrigin": ORIGIN}), pk, "another site")


def test_short_authenticator_data_refused(pk, statement):
    a = hand_made(pk, statement, auth=b"x" * 36)
    refused(statement, a, pk, "shorter than 37")


def test_another_relying_party_refused(pk, statement):
    refused(statement, hand_made(pk, statement, rp="example.com"), pk, "relying party")


def test_user_present_missing_refused(pk, statement):
    refused(statement, hand_made(pk, statement, flags=0x04), pk, "user-present")


def test_user_verified_missing_refused(pk, statement):
    refused(statement, hand_made(pk, statement, flags=0x01), pk, "user-verified")


def test_backed_up_without_eligible_refused(pk, statement):
    refused(statement, hand_made(pk, statement, flags=0x15), pk, "backup")


def test_backup_flags_set_properly_pass(pk, statement):
    a = hand_made(pk, statement, flags=0x1D)
    verify_assertion(statement, a, pk.public_key_spki_der, ORIGINS)


def test_bad_signature_refused(pk, statement):
    a = pk.assertion(statement, ORIGIN)
    sig = bytearray(b64u_decode(a["signature"]))
    sig[-1] ^= 1
    a["signature"] = b64u_encode(bytes(sig))
    refused(statement, a, pk, "signature does not match")


def test_signature_by_another_key_refused(pk, statement):
    a = SoftwarePasskey().assertion(statement, ORIGIN)
    refused(statement, a, pk, "signature does not match")


def test_non_p256_key_refused(pk, statement):
    a = pk.assertion(statement, ORIGIN)
    p384 = ec.generate_private_key(ec.SECP384R1()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    refused(statement, a, pk, "P-256", key=p384)
    ed = ed25519.Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    refused(statement, a, pk, "P-256", key=ed)
    refused(statement, a, pk, "valid SubjectPublicKeyInfo", key=b"junk")


@pytest.mark.parametrize("field", ["authenticator_data", "client_data_json", "signature"])
@pytest.mark.parametrize("junk", ["abc$", "ab=c", "a"])
def test_broken_base64url_refused(pk, statement, field, junk):
    a = pk.assertion(statement, ORIGIN)
    a[field] = junk
    refused(statement, a, pk, "base64url")


def test_missing_field_refused(pk, statement):
    a = pk.assertion(statement, ORIGIN)
    del a["signature"]
    refused(statement, a, pk, "no signature")


def test_broken_json_refused(pk, statement):
    a = pk.assertion(statement, ORIGIN)
    a["client_data_json"] = b64u_encode(b"{not json")
    refused(statement, a, pk, "UTF-8 JSON")
    a["client_data_json"] = b64u_encode(b"\xff\xfe")
    refused(statement, a, pk, "UTF-8 JSON")
    a["client_data_json"] = b64u_encode(b"[1]")
    refused(statement, a, pk, "JSON object")


def test_second_valid_signature_form_also_verifies(pk, statement):
    """ECDSA (r, s) and (r, n - s) both verify, so no record may be named by a hash that includes its signature."""
    a = pk.assertion(statement, ORIGIN)
    r, s = decode_dss_signature(b64u_decode(a["signature"]))
    other = dict(a, signature=b64u_encode(encode_dss_signature(r, P256_ORDER - s)))
    assert other != a
    verify_assertion(statement, a, pk.public_key_spki_der, ORIGINS)
    verify_assertion(statement, other, pk.public_key_spki_der, ORIGINS)


def test_signature_counter_is_read_not_checked(pk, statement):
    first = pk.assertion(statement, ORIGIN)
    second = pk.assertion(statement, ORIGIN)
    assert (signature_counter(first), signature_counter(second)) == (1, 2)
    verify_assertion(statement, first, pk.public_key_spki_der, ORIGINS)


def test_fingerprint_is_four_groups_of_four_and_stable(pk):
    fp = key_fingerprint(pk.public_key_spki_der)
    assert fp == key_fingerprint(pk.public_key_spki_der)
    groups = fp.split(" ")
    assert len(groups) == 4 and all(len(g) == 4 for g in groups)
    assert fp.replace(" ", "") == hashlib.sha256(pk.public_key_spki_der).hexdigest()[:16]
    assert fp != key_fingerprint(SoftwarePasskey().public_key_spki_der)


def test_origins_as_one_string_refused(pk, statement):
    a = pk.assertion(statement, "http://localhost:876")
    refused(statement, a, pk, "not one string", origins="http://localhost:8765")
    refused(statement, a, pk, "not one string", origins=b"http://localhost:8765")


def test_origins_as_a_list_or_tuple_work(pk, statement):
    a = pk.assertion(statement, ORIGIN)
    verify_assertion(statement, a, pk.public_key_spki_der, [ORIGIN])
    verify_assertion(statement, a, pk.public_key_spki_der, (ORIGIN,))


def test_origins_with_a_non_string_refused(pk, statement):
    refused(statement, pk.assertion(statement, ORIGIN), pk, "strings", origins=[ORIGIN, 5])


@pytest.mark.parametrize("field", ["authenticator_data", "signature", "client_data_json"])
def test_base64url_with_nonzero_unused_bits_refused(pk, statement, field):
    a = pk.assertion(statement, ORIGIN)
    while field == "signature" and len(a[field]) % 4 == 0:  # a signature's length varies; try again until it has unused bits
        a = pk.assertion(statement, ORIGIN)
    assert len(a[field]) % 4 != 0, "this field always has unused bits"
    text = a[field]
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    # the last letter's lowest bit is unused here, so flipping it must not give a second valid text
    other = alphabet[alphabet.index(text[-1]) ^ 1]
    a[field] = text[:-1] + other
    refused(statement, a, pk, "base64url")


def test_base64url_rejects_standard_alphabet_characters():
    with pytest.raises(PasskeyError, match="base64url"):
        b64u_decode("AA+A")
    with pytest.raises(PasskeyError, match="base64url"):
        b64u_decode("AA/A")
    assert b64u_decode("AA-A") == b"\x00\x0f\x80"


def test_deeply_nested_statement_is_a_passkey_error():
    deep = {}
    cur = deep
    for _ in range(100000):
        cur["a"] = {}
        cur = cur["a"]
    with pytest.raises(PasskeyError, match="nested"):
        canonical_statement(deep)
