"""Gets a played copy of the saved example ready for Talk and Notes to record (run by stills.py with the repo's Python).

    PYTHONPATH=src .venv/bin/python tools/screen-stills/prepare_copy.py COPY_DIR HELPER_NAME

A copy whose kinds lack Notes edits (`NotesEdit`) takes the team's kinds file as an upgrade first, signed with the
owner's key; then the helper gets a slip with every line the hooks list (the work of tools/talk-check/make_helper.py).
The example's keys are made from fixed words (demo/sessions/make_example.py: they protect nothing), so the owner key is
made from the same words here. Nothing outside COPY_DIR is written.
"""
import hashlib
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from gatekeeper import cli, hooks, keys, kindsupgrade
from gatekeeper.copy import Copy, install_slip, store_helper_key

KINDS = Path("kinds") / "team.toml"


def main(copy_dir, helper):
    copy = Copy.open(Path(copy_dir))
    owner = Ed25519PrivateKey.from_private_bytes(
        hashlib.sha256("relate example, made for the example only: owner".encode()).digest())
    if not keys.verify(copy.owner_public_key, b"x", keys.sign(owner, b"x")):
        raise SystemExit("The copy's owner key is not the example's fixed one.")
    if "NotesEdit" not in copy.kinds.fields:
        found = cli.read_newer_kinds(copy, str(KINDS))
        if found is None:
            raise SystemExit("The team's kinds file adds nothing to this copy, and the copy has no Notes edits.")
        with cli._open_gatekeeper(str(copy.root), lock_attempts=4) as gk:
            out = gk.upgrade_kinds(found[0], owner)
        if out.outcome != "accepted":
            raise SystemExit(f"kinds not upgraded: {out.headline}: {out.reason}")
        print(f"Put {KINDS.name} in force for {copy.name}.")
        copy = Copy.open(Path(copy_dir))
    private, public = keys.generate_keypair()
    store_helper_key(copy, helper, private)
    body = "".join(f'  "{line}",\n' for line in hooks.SLIP_LINES)
    data = (f'helper = "{helper}"\nversion = 1\nkey = "{keys.public_key_b64(public)}"\ncopy = "{copy.name}"\nallow = [\n{body}]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    print(f"Made {helper} for {copy.name}.")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
