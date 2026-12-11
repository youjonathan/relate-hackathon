import base64
import os
import stat

import pytest

from gatekeeper import keys


def test_private_key_round_trip_and_mode(tmp_path):
    priv, pub = keys.generate_keypair()
    p = tmp_path / "owner.key"
    keys.save_private_key(priv, p)
    if os.name != "nt":   # Windows has no owner-only file mode to read back
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
    again = keys.load_private_key(p)
    sig = keys.sign(again, b"hello")
    assert keys.verify(pub, b"hello", sig)


def test_private_key_refuses_overwrite(tmp_path):
    priv, _ = keys.generate_keypair()
    p = tmp_path / "owner.key"
    keys.save_private_key(priv, p)
    other, _ = keys.generate_keypair()
    with pytest.raises(FileExistsError):
        keys.save_private_key(other, p)
    assert keys.key_id(keys.load_private_key(p).public_key()) == keys.key_id(priv.public_key())


def test_public_key_round_trip_format(tmp_path):
    _, pub = keys.generate_keypair()
    p = tmp_path / "owner.pub"
    keys.save_public_key(pub, p)
    text = p.read_text()
    assert text.endswith("\n")
    assert len(base64.b64decode(text.strip())) == 32
    assert keys.key_id(keys.load_public_key(p)) == keys.key_id(pub)


def test_key_id_is_16_hex():
    _, pub = keys.generate_keypair()
    kid = keys.key_id(pub)
    assert len(kid) == 16
    int(kid, 16)


def test_verify_false_for_wrong_key_data_and_garbage():
    priv, pub = keys.generate_keypair()
    _, other_pub = keys.generate_keypair()
    sig = keys.sign(priv, b"data")
    assert keys.verify(pub, b"data", sig)
    assert not keys.verify(other_pub, b"data", sig)
    assert not keys.verify(pub, b"other data", sig)
    assert not keys.verify(pub, b"data", "!!!not base64!!!")
    assert not keys.verify(pub, b"data", "")
    assert not keys.verify(pub, b"data", base64.b64encode(b"short").decode())


def test_a_signature_with_another_spelling_of_the_same_bytes_is_refused():
    priv, pub = keys.generate_keypair()
    sig = keys.sign(priv, b"data")
    assert sig.endswith("==") and keys.verify(pub, b"data", sig)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    same = [sig[:-3] + c + "==" for c in alphabet
            if c != sig[-3] and base64.b64decode(sig[:-3] + c + "==") == base64.b64decode(sig)]
    assert len(same) == 15
    for other in same:
        assert not keys.verify(pub, b"data", other)
