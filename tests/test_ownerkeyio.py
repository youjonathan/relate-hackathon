"""`gatekeeper.ownerkeyio.read_owner_key` (switch `app_setup`): one JSON line with an owner_key_pem field on a stream."""
import io
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from gatekeeper.ownerkeyio import OwnerKeyError, read_owner_key


def pem(key) -> str:
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


def test_a_good_line_gives_the_same_key():
    key = Ed25519PrivateKey.generate()
    got = read_owner_key(io.StringIO(json.dumps({"owner_key_pem": pem(key)}) + "\n"))
    assert got.private_bytes_raw() == key.private_bytes_raw()


def test_bytes_streams_work_too():
    key = Ed25519PrivateKey.generate()
    got = read_owner_key(io.BytesIO((json.dumps({"owner_key_pem": pem(key)}) + "\n").encode()))
    assert got.private_bytes_raw() == key.private_bytes_raw()


@pytest.mark.parametrize("text", ["", "\n", "not json at all SECRET-TEXT\n", "[1, 2]\n", '{"other": "SECRET-TEXT"}\n',
                                  '{"owner_key_pem": ""}\n', '{"owner_key_pem": 5}\n', '{"owner_key_pem": "not a key SECRET-TEXT"}\n'])
def test_bad_input_is_one_plain_error_that_never_holds_the_input(text):
    with pytest.raises(OwnerKeyError) as e:
        read_owner_key(io.StringIO(text))
    assert "SECRET-TEXT" not in str(e.value) and "SECRET-TEXT" not in repr(e.value) and e.value.__cause__ is None
    assert "\n" not in str(e.value)


def test_a_key_that_is_not_ed25519_is_refused_without_its_text():
    other = pem(generate_private_key(public_exponent=65537, key_size=2048))
    with pytest.raises(OwnerKeyError) as e:
        read_owner_key(io.StringIO(json.dumps({"owner_key_pem": other}) + "\n"))
    assert other.splitlines()[1] not in str(e.value)
