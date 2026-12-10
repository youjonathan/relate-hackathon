"""Check one slip pair against the owner's public key (the bridge's git mode calls this; docs/sync.md, "Git mode").

    python -m gatekeeper.slipcheck --owner-pub PATH [--kinds PATH] TOML SIG

TOML is the slip file and SIG its `.sig` file, both named as `copy.install_slip` names them
(`<helper>.v<version>.<12 hex>.toml` and the same plus `.sig`). Prints `ok` and exits 0 when the name's digest is the first
12 hex characters of the SHA-256 of the file's bytes, the name's helper and version are the file's, and the signature verifies
with the owner's key; with `--kinds` the slip must also parse under that kinds file. Otherwise prints one line
`refused: <reason>` and exits 1. Reads only the two files and the key; writes nothing.
"""
import argparse
import hashlib
import re
import sys
import tomllib
from pathlib import Path

from . import keys, kinds, slips

NAME = re.compile(r"\A([a-z][a-z0-9-]{0,63})\.v([0-9]+)\.([0-9a-f]{12})\.toml\Z")
MAX_SLIP_BYTES = 64 * 1024  # as sync.MAX_SLIP_BYTES
MAX_SIG_BYTES = 1024


def _read(path: Path, limit: int) -> bytes:
    with open(path, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} is over {limit} bytes")
    return data


def check(toml_path, sig_path, owner_pub_path, kinds_path=None) -> str | None:
    """None when the pair is good, else the reason."""
    toml_path, sig_path = Path(toml_path), Path(sig_path)
    m = NAME.fullmatch(toml_path.name)
    if not m or sig_path.name != toml_path.name + ".sig":
        return "not a slip pair name"
    try:
        owner = keys.load_public_key(owner_pub_path)
        source = _read(toml_path, MAX_SLIP_BYTES)
        sig = _read(sig_path, MAX_SIG_BYTES).decode("ascii").strip()
    except (OSError, ValueError) as e:
        return f"cannot read the pair: {e}"
    if hashlib.sha256(source).hexdigest()[:12] != m.group(3):
        return "the file name's digest is not the file's"
    try:
        data = tomllib.loads(source.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return "the slip is not valid TOML"
    if data.get("helper") != m.group(1) or data.get("version") != int(m.group(2)):
        return "the file name's helper or version is not the slip's"
    if not keys.verify(owner, source, sig):
        return "the signature does not verify against the owner's key"
    if kinds_path:
        try:
            slips.parse_slip(source, keys.key_id(owner), kinds.load(kinds_path))
        except (slips.SlipError, kinds.KindsError) as e:
            return str(e)
    return None


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m gatekeeper.slipcheck")
    p.add_argument("--owner-pub", required=True)
    p.add_argument("--kinds")
    p.add_argument("toml")
    p.add_argument("sig")
    a = p.parse_args(argv)
    why = check(a.toml, a.sig, a.owner_pub, a.kinds)
    if why:
        print(f"refused: {why}"[:300])
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
