"""Which release the team's owner laptop is on (docs/releases.md, "The team's release").

Each laptop's `start`, `join` and `up` write `release/<copy>.json` in the shared folder: `{"copy", "release", "at",
"helper", "sig"}`, where `sig` is the copy's own helper key's signature over the canonical text of `copy`, `release` and
`at`. In git mode the file travels on that copy's records branch with the rest of the copy's files. A reader takes a
laptop's marker only when its signature checks against the key in that laptop's helper slip, which the owner signed
and the reader's copy holds; anything else is ignored. A release is only ever a tag or a full commit id
(`release.is_ref`); nothing else is read from a marker or passed on."""

import json
import os
import secrets
import stat
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from . import copy as copy_mod, keys, release
from . import oscompat
from .copy import COPY_NAME, Copy, CopyError

DIR = "release"       # in the shared folder
MAX_BYTES = 4096      # a marker is a few hundred bytes; a bigger file is not one
QUIET_SECONDS = 600   # a session whose hooks ran in the last ten minutes is mid-step
SEEN = "release-seen.json"   # in the home, beside its copy folder: the newest marker time taken from each laptop


def _signed_text(name: str, ref: str, at: str) -> bytes:
    return json.dumps({"at": at, "copy": name, "release": ref}, sort_keys=True, separators=(",", ":")).encode("utf-8")


def marker_path(shared_dir, name: str) -> Path:
    return Path(shared_dir) / DIR / f"{name}.json"


def _read_marker_file(path: Path) -> dict | None:
    try:
        oscompat.refuse_link(path)
        fd = os.open(path, os.O_RDONLY | oscompat.O_NONBLOCK | oscompat.O_NOFOLLOW | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = os.read(fd, MAX_BYTES + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def write_marker(copy: Copy, helper: str, shared_dir, ref: str | None = None) -> Path | None:
    """Write this copy's marker for the release `ref` (default: this kit's own, `release.ref_of`), signed with the helper's
    key. A marker that already says that release is left as it is (so nothing new is pushed). Never raises: a laptop that
    cannot write it (no key, not a git checkout, a folder it cannot write) just has none. Returns the file, else None."""
    try:
        ref = ref if ref is not None else release.ref_of()
        if not release.is_ref(ref):
            return None
        path = marker_path(shared_dir, copy.name)
        old = _read_marker_file(path)
        if old and old.get("release") == ref and old.get("copy") == copy.name and _verifies(copy, old, copy.name):
            return path
        private = copy_mod.load_helper_key(copy, helper)
        if private is None:
            return None
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        body = {"copy": copy.name, "release": ref, "at": at, "helper": helper,
                "sig": keys.sign(private, _signed_text(copy.name, ref, at))}
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.parent.is_symlink() or path.is_symlink():
            return None
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            tmp.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.chmod(tmp, 0o644)
            oscompat.replace(tmp, path)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        return path
    except (OSError, RuntimeError, CopyError):
        return None


def _verifies(copy: Copy, data: dict, name: str) -> bool:
    """Whether `data` is `name`'s marker: right fields, a release name, and a signature that checks against the key in a
    helper slip of this copy's slipbook bound to the copy `name` (the owner's signature on the slip is what the book
    checked)."""
    ref, at, sig = data.get("release"), data.get("at"), data.get("sig")
    if data.get("copy") != name or not release.is_ref(ref) or not isinstance(at, str) or not isinstance(sig, str) \
            or len(at) > 40 or len(sig) > 200:
        return False
    book, _errors = copy_mod.load_slipbook(copy)
    text = _signed_text(name, ref, at)
    for helper_name in book.helpers():
        slip = book.current(helper_name)
        if slip is None or slip.is_person or slip.key is None or slip.copy != name:
            continue
        if keys.verify(slip.key, text, sig):
            return True
    return False


def _seen_path(copy: Copy) -> Path:
    return Path(copy.root).parent / SEEN


def _seen(copy: Copy) -> dict:
    try:
        data = json.loads(_seen_path(copy).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _remember(copy: Copy, name: str, at: str) -> None:
    """Keep `at` as the newest marker time taken from `name` (best effort: a home that cannot be written keeps none)."""
    try:
        seen = _seen(copy)
        seen[f"{copy.name}:{name}"] = at
        path = _seen_path(copy)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(seen, sort_keys=True) + "\n", encoding="utf-8")
        oscompat.replace(tmp, path)
    except OSError:
        pass


def read_marker(copy: Copy, shared_dir, name: str) -> str | None:
    """The release the laptop `name` says it is on, or None when it has no marker, the marker is not in the shape
    `write_marker` makes, its signature does not check against `name`'s helper slip in this copy, or it is older
    than the newest marker this home has already taken from `name` (an old signed marker put back cannot roll the
    team back)."""
    if not isinstance(name, str) or not COPY_NAME.fullmatch(name):
        return None
    data = _read_marker_file(marker_path(shared_dir, name))
    if data is None or not _verifies(copy, data, name):
        return None
    newest = _seen(copy).get(f"{copy.name}:{name}")
    if isinstance(newest, str) and data["at"] < newest:
        return None
    if data["at"] != newest:
        _remember(copy, name, data["at"])
    return data["release"]


def is_owner_home(home_root: Path) -> bool:
    """Whether this home is the owner's own (it has `start.json` naming its copy), not a joiner's."""
    try:
        data = json.loads((Path(home_root) / "start.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get("copy"), str) and bool(COPY_NAME.fullmatch(data["copy"]))


def owner_copy_name(home_root: Path) -> str | None:
    """The owner laptop's copy name as this home knows it: its own copy in an owner's home (`start.json`), the copy the
    invite's code named in a joiner's (`join.json`'s `owner_copy`); None for a home made from an older code."""
    for file in ("start.json", "join.json"):
        try:
            data = json.loads((Path(home_root) / file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        name = data.get("copy") if file == "start.json" else data.get("owner_copy")
        if isinstance(name, str) and COPY_NAME.fullmatch(name):
            return name
    return None


def project_of(home_root: Path) -> str | None:
    for file in ("start.json", "join.json"):
        try:
            data = json.loads((Path(home_root) / file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("project"), str):
            return data["project"]
    return None


def _worktrees(project: str) -> list[str]:
    """The project's folder and every other worktree of its repository."""
    folders = [project]
    try:
        r = subprocess.run(["git", "-C", project, "worktree", "list", "--porcelain"], capture_output=True, text=True,
                           timeout=10)
    except (OSError, subprocess.SubprocessError):
        return folders
    if r.returncode == 0:
        for line in r.stdout.splitlines():
            if line.startswith("worktree ") and line[9:] not in folders:
                folders.append(line[9:])
    return folders


def quiet(project: str | None, now: float | None = None) -> bool:
    """True when no AI helper is mid-step on this laptop: none of the hook session files in the project's working folder,
    or in any other worktree of the project (`git worktree list`), changed in the last `QUIET_SECONDS` (ten minutes).
    Every hook run (each tool call a helper makes) saves its session's file, so a recent change means a step is going
    on. A laptop with no project folder, or no session file, is quiet."""
    if not project:
        return True
    from . import hooks
    now = time.time() if now is None else now
    try:
        for f in [f for folder in _worktrees(project) for f in hooks.session_files(folder)]:
            try:
                if now - f.stat().st_mtime < QUIET_SECONDS:
                    return False
            except OSError:
                continue
    except OSError:
        return True
    return True


def status(home_root) -> dict:
    """`{"team", "have", "owner", "behind", "quiet", "words"}` for a home (docs/releases.md): `team` is the owner laptop's
    release marker (None when there is none that checks), `have` this kit's release, `owner` whether this is the owner's
    own home, `behind` is team set, not the same release as `have`, and not `owner` (the owner's laptop is never behind;
    it is where the team's release comes from), `quiet`
    whether no helper is mid-step, `words` what the app shows beside Update (empty when not behind)."""
    root = Path(home_root)
    try:
        have = release.ref_of()
    except RuntimeError:
        have = None
    team = None
    name = owner_copy_name(root)
    copy_dir = root / "copy"
    if name:
        try:
            team = read_marker(Copy.open(copy_dir), root / "shared", name)
        except (CopyError, OSError):
            team = None
    owner = is_owner_home(root)
    behind = (not owner) and team is not None and have is not None and not release.same(team, have)
    return {"team": team, "have": have, "owner": owner, "behind": behind, "quiet": quiet(project_of(root)),
            "words": f"Your team is on {release.words(team)}: Update" if behind else ""}
