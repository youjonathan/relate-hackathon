"""One copy's folder: its name, the owner's public key, the graph, slips and logs.

Layout of a copy folder:
  copy.toml        name = "<copy name>"
  owner.pub        the owner's public key (keys.save_public_key format)
  graph/           the Relate directory store (only the gatekeeper opens it)
  slips/           installed slips, content-addressed, never overwritten or deleted
  changes.jsonl    the change log (the truth; the graph can be rebuilt from it)
  refusals.jsonl   every request that was not accepted
  .gatekeeper.lock held (flock) for the whole life of a gatekeeper or a rebuild
"""

import hashlib
import os
import re
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import keys, slips
from .slips import SlipBook, SlipError

COPY_NAME = re.compile(r"\A[a-z][a-z0-9-]{0,63}\Z")


class CopyError(Exception):
    """A copy folder that cannot be made or used; the message says why."""


@dataclass(frozen=True)
class Copy:
    root: Path
    name: str
    owner_public_key: object

    @property
    def graph_dir(self) -> Path:
        return self.root / "graph"

    @property
    def slips_dir(self) -> Path:
        return self.root / "slips"

    @property
    def changes_path(self) -> Path:
        return self.root / "changes.jsonl"

    @property
    def refusals_path(self) -> Path:
        return self.root / "refusals.jsonl"

    @property
    def lock_path(self) -> Path:
        return self.root / ".gatekeeper.lock"

    @classmethod
    def open(cls, copy_dir: str | os.PathLike) -> "Copy":
        root = Path(copy_dir)
        try:
            data = tomllib.loads((root / "copy.toml").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            raise CopyError(f"{root} is not a copy folder (no readable copy.toml)") from None
        name = data.get("name")
        if data.keys() != {"name"} or not isinstance(name, str) or not COPY_NAME.fullmatch(name):
            raise CopyError(f"{root}/copy.toml must hold only a valid name")
        try:
            owner = keys.load_public_key(root / "owner.pub")
        except Exception:
            raise CopyError(f"{root} has no readable owner.pub") from None
        return cls(root, name, owner)


def init_copy(copy_dir: str | os.PathLike, name: str,
              owner_public_key_path: str | os.PathLike) -> Path:
    """Create a new copy folder; refuses if one is already there or the name is bad."""
    if not isinstance(name, str) or not COPY_NAME.fullmatch(name):
        raise CopyError(f"bad copy name {name!r}: lowercase letters, digits and hyphens, "
                        "starting with a letter, at most 64 characters")
    root = Path(copy_dir)
    if (root / "copy.toml").exists():
        raise CopyError(f"{root} is already a copy")
    try:
        keys.load_public_key(owner_public_key_path)
    except Exception:
        raise CopyError(f"{owner_public_key_path} is not a readable public key") from None
    root.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(owner_public_key_path, root / "owner.pub")
    (root / "slips").mkdir(exist_ok=True)
    (root / "graph").mkdir(exist_ok=True)
    for log in ("changes.jsonl", "refusals.jsonl"):
        (root / log).touch()
    (root / "copy.toml").write_text(f'name = "{name}"\n', encoding="utf-8")
    return root


def install_slip(copy: Copy, toml_bytes: bytes, signature_b64: str) -> Path:
    """Verify and parse first (SlipError, nothing written), then store the signed pair.

    The file name holds the helper, version and a fingerprint of the bytes, so two
    different slips never overwrite each other. Identical bytes again is a no-op.
    """
    if not isinstance(toml_bytes, bytes) or not isinstance(signature_b64, str):
        raise SlipError("a slip is bytes and its signature is text")
    if not keys.verify(copy.owner_public_key, toml_bytes, signature_b64.strip()):
        raise SlipError("slip signature does not verify against the owner's key")
    slip = slips.parse_slip(toml_bytes, keys.key_id(copy.owner_public_key))
    digest = hashlib.sha256(toml_bytes).hexdigest()[:12]
    copy.slips_dir.mkdir(exist_ok=True)
    path = copy.slips_dir / f"{slip.helper}.v{slip.version}.{digest}.toml"
    if path.exists():
        return path
    sig_path = path.with_name(path.name + ".sig")
    # signature first: load_dir only looks at *.toml, so the pair appears when the toml lands
    sig_path.write_text(signature_b64.strip() + "\n", encoding="utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(toml_bytes)
    os.replace(tmp, path)
    return path


def load_slipbook(copy: Copy) -> tuple[SlipBook, list[str]]:
    book = SlipBook(copy.owner_public_key)
    if not copy.slips_dir.is_dir():
        return book, []
    return book, book.load_dir(copy.slips_dir)
