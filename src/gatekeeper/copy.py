"""One copy's folder: its name, the owner's public key, the graph, slips and logs.

Layout of a copy folder:
  copy.toml        name = "<copy name>" and kinds_sha256 = "<sha256 of kinds.toml>"
  kinds.toml       the kinds file this copy was made with (docs/kinds.md), never edited; a copy
                   folder made before kinds files has none and uses the shop's kinds. The kinds
                   in force are these plus each owner-signed upgrade_kinds record in the change log
  owner.pub        the owner's public key (keys.save_public_key format)
  graph/           the Relate directory store (only the gatekeeper opens it)
  keys/            (mode 0700) private keys of the helpers this copy signs for,
                   one file each, keys/<helper>.key (mode 0600). Copy folders live
                   outside the repo, so these never get committed.
  slips/           installed slips, content-addressed, never overwritten or deleted
  changes.jsonl    the change log (the truth; the graph can be rebuilt from it)
  refusals.jsonl   every request that was not accepted
  .gatekeeper.lock held (flock) for the whole life of a gatekeeper or a rebuild
  .gatekeeper.running  the marker: written when a gatekeeper has started, removed when it
                   closes cleanly; found at the next start, it means the last run was killed
  gatekeeper.sock  (mode 0600) the local command channel of a running `up`
  state.json       what a running (or last) `up` is doing, written atomically
  pending.jsonl    requests noted while `up` was down, one JSON line each
  pending.done-<UTC time>.jsonl  a pending file after `up` took it in (never deleted)
"""

import hashlib
import json
import os
import re
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import keys, kinds as kinds_mod, kindsupgrade, records as records_mod, slips
from .kinds import Kinds, KindsError
from .schema import COPY_NAME_MAX, SHOP
from .slips import SlipBook, SlipError

COPY_NAME = re.compile(r"\A[a-z][a-z0-9-]{0,63}\Z")


class CopyError(Exception):
    """A copy folder that cannot be made or used; the message says why."""


@dataclass(frozen=True)
class Copy:
    root: Path
    name: str
    owner_public_key: object
    kinds: Kinds = SHOP  # the kinds in force: the born kinds plus every upgrade in the log
    born_kinds: Kinds | None = None  # the kinds file the copy was made with (None: `kinds`)
    kinds_history: tuple[str, ...] = ()  # sha256 of each kinds in force so far, born first

    @property
    def kinds_path(self) -> Path:
        return self.root / "kinds.toml"

    @property
    def graph_dir(self) -> Path:
        return self.root / "graph"

    @property
    def slips_dir(self) -> Path:
        return self.root / "slips"

    @property
    def keys_dir(self) -> Path:
        return self.root / "keys"

    @property
    def changes_path(self) -> Path:
        return self.root / "changes.jsonl"

    @property
    def refusals_path(self) -> Path:
        return self.root / "refusals.jsonl"

    @property
    def lock_path(self) -> Path:
        return self.root / ".gatekeeper.lock"

    @property
    def marker_path(self) -> Path:
        return self.root / ".gatekeeper.running"

    @property
    def socket_path(self) -> Path:
        return self.root / "gatekeeper.sock"

    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    @property
    def pending_path(self) -> Path:
        return self.root / "pending.jsonl"

    @classmethod
    def open(cls, copy_dir: str | os.PathLike) -> "Copy":
        root = Path(copy_dir)
        try:
            data = tomllib.loads((root / "copy.toml").read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
            raise CopyError(f"{root} is not a copy folder (no readable copy.toml)") from None
        name = data.get("name")
        recorded = data.get("kinds_sha256")
        if (not data.keys() <= {"name", "kinds_sha256"} or not isinstance(name, str)
                or not COPY_NAME.fullmatch(name)
                or (recorded is not None and not isinstance(recorded, str))):
            raise CopyError(f"{root}/copy.toml must hold only a valid name and kinds_sha256")
        try:
            owner = keys.load_public_key(root / "owner.pub")
        except Exception:
            raise CopyError(f"{root} has no readable owner.pub") from None
        born = _open_kinds(root, recorded)
        force, history = kinds_in_force(root, owner, born)
        return cls(root, name, owner, force, born, history)

    @property
    def born(self) -> Kinds:
        """The kinds the copy was made with; a replay starts from these."""
        return self.born_kinds if self.born_kinds is not None else self.kinds

    @property
    def upgrades(self) -> int:
        """How many kinds upgrades are in force."""
        return max(0, len(self.kinds_history) - 1)


def _open_kinds(root: Path, recorded: str | None) -> Kinds:
    """The copy's kinds: `kinds.toml`, which must match the sha256 `copy.toml` recorded; the
    shop's kinds for a copy folder made before kinds files (neither is there)."""
    path = root / "kinds.toml"
    if recorded is None and not path.exists():
        return SHOP
    changed = CopyError(f"{path} changed after this copy was made (its sha256 no longer "
                        "matches copy.toml); not starting")
    try:
        source = path.read_bytes()
    except OSError:
        raise changed from None
    if recorded is None or hashlib.sha256(source).hexdigest() != recorded:
        raise changed
    try:
        return kinds_mod.loads(source, str(path))
    except KindsError as e:
        raise CopyError(str(e)) from None


def kinds_in_force(root: Path, owner, born: Kinds) -> tuple[Kinds, tuple[str, ...]]:
    """The born kinds with each owner-signed upgrade_kinds record of the change log applied in log
    order (an `own` or `received` entry; a refused one never counts); with the sha256 of each kinds
    in force. An upgrade that does not verify with the owner's key or does not fit is a CopyError:
    the gatekeeper never accepted it, so the log was changed. With `owner` None the signature is not
    checked (a read-only look, such as the page data, which needs no owner key)."""
    history = [born.sha256]
    kinds = born
    try:
        # split on "\n" only, as every log reader does: str.splitlines would also split on U+2028,
        # U+2029 and U+0085, which the log writes raw
        lines = (root / "changes.jsonl").read_bytes().decode("utf-8").split("\n")
    except (OSError, UnicodeDecodeError):
        return kinds, tuple(history)
    for number, line in enumerate(lines, 1):
        if kindsupgrade.ACTION not in line:
            continue
        try:
            entry = json.loads(line)
            record = entry["record"]
            wanted = (entry["kind"] in ("own", "received")
                      and record["action"]["action"] == kindsupgrade.ACTION)
        except (ValueError, KeyError, TypeError):
            continue
        if not wanted:
            continue
        where = f"{root / 'changes.jsonl'} line {number}"
        if owner is not None and not records_mod.verify_record(record, owner):
            raise CopyError(f"{where}: the kinds upgrade's signature does not verify with the "
                            "owner's key; not starting")
        if (why := kindsupgrade.shape_problem(record["action"])) is not None:
            raise CopyError(f"{where}: {why}; not starting")
        try:
            new = kindsupgrade.step(history, kinds, record["action"])
        except kindsupgrade.UpgradeError as e:
            raise CopyError(f"{where}: {e}; not starting") from None
        if new is not None:
            kinds = new
            history.append(new.sha256)
    return kinds, tuple(history)


def init_copy(copy_dir: str | os.PathLike, name: str,
              owner_public_key_path: str | os.PathLike,
              kinds_path: str | os.PathLike | None = None) -> Path:
    """Create a new copy folder; refuses if one is already there or the name is bad.

    The kinds file (the shop's by default) is checked, copied in as `kinds.toml` and its
    sha256 written to `copy.toml`."""
    if not isinstance(name, str) or not COPY_NAME.fullmatch(name):
        raise CopyError(f"bad copy name {name!r}: lowercase letters, digits and hyphens, "
                        "starting with a letter, at most 64 characters")
    if len(name) > COPY_NAME_MAX:
        raise CopyError(f"bad copy name {name!r}: at most {COPY_NAME_MAX} characters, so ids "
                        "made on the copy fit")
    root = Path(copy_dir)
    if (root / "copy.toml").exists():
        raise CopyError(f"{root} is already a copy")
    try:
        keys.load_public_key(owner_public_key_path)
    except Exception:
        raise CopyError(f"{owner_public_key_path} is not a readable public key") from None
    source_path = Path(kinds_path if kinds_path is not None else kinds_mod.SHOP_PATH)
    try:
        kinds_bytes = source_path.read_bytes()
    except OSError as e:
        raise CopyError(f"{source_path}: cannot read the kinds file ({e.strerror})") from None
    try:
        kinds_file = kinds_mod.loads(kinds_bytes, str(source_path))
    except KindsError as e:
        raise CopyError(str(e)) from None
    root.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(owner_public_key_path, root / "owner.pub")
    (root / "kinds.toml").write_bytes(kinds_bytes)
    (root / "slips").mkdir(exist_ok=True)
    (root / "keys").mkdir(exist_ok=True)
    os.chmod(root / "keys", 0o700)
    (root / "graph").mkdir(exist_ok=True)
    for log in ("changes.jsonl", "refusals.jsonl"):
        (root / log).touch()
    (root / "copy.toml").write_text(
        f'name = "{name}"\nkinds_sha256 = "{kinds_file.sha256}"\n', encoding="utf-8")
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
    slip = slips.parse_slip(toml_bytes, keys.key_id(copy.owner_public_key), copy.kinds)
    digest = hashlib.sha256(toml_bytes).hexdigest()[:12]
    copy.slips_dir.mkdir(exist_ok=True)
    path = copy.slips_dir / f"{slip.helper}.v{slip.version}.{digest}.toml"
    if path.exists():
        return path
    sig_path = path.with_name(path.name + ".sig")
    # signature first: load_dir only looks at *.toml, so the pair appears when the toml lands
    sig_path.write_text(signature_b64.strip() + "\n", encoding="utf-8", newline="\n")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(toml_bytes)
    os.replace(tmp, path)
    return path


def load_slipbook(copy: Copy) -> tuple[SlipBook, list[str]]:
    book = SlipBook(copy.owner_public_key, copy.kinds)
    if not copy.slips_dir.is_dir():
        return book, []
    return book, book.load_dir(copy.slips_dir)


def create_helper_key(copy: Copy, helper: str):
    """Make a key pair for a helper, keep the private key in keys/, return the public key."""
    private, public = keys.generate_keypair()
    store_helper_key(copy, helper, private)
    return public


def store_helper_key(copy: Copy, helper: str, private) -> None:
    """Keep a helper's private key in keys/<helper>.key (mode 0600); refuses to overwrite."""
    if not isinstance(helper, str) or not slips.HELPER_NAME.fullmatch(helper):
        raise CopyError(f"bad helper name {helper!r}")
    copy.keys_dir.mkdir(exist_ok=True)
    os.chmod(copy.keys_dir, 0o700)
    path = copy.keys_dir / f"{helper}.key"
    try:
        keys.save_private_key(private, path)
    except FileExistsError:
        raise CopyError(f"{helper} already has a key in this copy") from None


def load_helper_key(copy: Copy, helper: str):
    """The private key in keys/<helper>.key, or None if there is no such file. Only that
    one file is read; an unreadable one is a CopyError naming it."""
    if not isinstance(helper, str) or not slips.HELPER_NAME.fullmatch(helper):
        return None
    path = copy.keys_dir / f"{helper}.key"
    if not path.exists():
        return None
    try:
        return keys.load_private_key(path)
    except Exception:
        raise CopyError(f"{path} is not a readable private key") from None
