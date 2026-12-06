"""Gives a played copy of the saved example a helper that can record, so `up` can run on it (run by check.py with the repo's Python).

    PYTHONPATH=src .venv/bin/python tools/talk-check/make_helper.py COPY_DIR HELPER_NAME

A played copy holds the example's owner's public key and no private key. The example's keys are made from fixed
words (demo/sessions/make_example.py: they protect nothing), so the owner key is made from the same words here,
signs one helper slip for HELPER_NAME with every line the hooks list, and the helper's own new key is kept in the
copy's keys/ folder. Nothing outside COPY_DIR is written.
"""
import hashlib
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from gatekeeper import hooks, keys
from gatekeeper.copy import Copy, install_slip, store_helper_key


def main(copy_dir, helper):
    copy = Copy.open(Path(copy_dir))
    fixed = lambda label: Ed25519PrivateKey.from_private_bytes(
        hashlib.sha256(f"relate example, made for the example only: {label}".encode()).digest())
    owner = fixed("owner")
    if not keys.verify(copy.owner_public_key, b"x", keys.sign(owner, b"x")):
        raise SystemExit("The copy's owner key is not the example's fixed one.")
    private, public = keys.generate_keypair()
    store_helper_key(copy, helper, private)
    key = keys.public_key_b64(public)
    body = "".join(f'  "{line}",\n' for line in hooks.SLIP_LINES)
    data = (f'helper = "{helper}"\nversion = 1\nkey = "{key}"\ncopy = "{copy.name}"\nallow = [\n{body}]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    print(f"Made {helper} for {copy.name}.")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
