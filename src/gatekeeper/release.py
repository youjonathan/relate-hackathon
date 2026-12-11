"""Release names: which release a kit folder is at, which release a remote has newest, and how to say either in words.

A release is a git tag `vMAJOR.MINOR.PATCH` (for example `v1.2.0`), ordered as version numbers. A kit at a commit with no such tag is "a development copy" and is named by its full commit id. Local git reads, except `newest_tag`, which asks a remote with `git ls-remote --tags`, and `resolve`, which fetches one release tag from `origin` when the kit does not have it; there is no GitHub API and no token. `docs/releases.md` is the guide."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TAG_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)\Z", re.ASCII)   # a release tag; use .match()
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z", re.ASCII)   # a full commit id, the name of a development copy; use .match()


def is_ref(ref) -> bool:
    """Whether `ref` can be the name of a release: a release tag or a full commit id, nothing else. Only such a name is ever
    passed to git or to an installer."""
    return isinstance(ref, str) and bool(TAG_RE.match(ref) or COMMIT_RE.match(ref))


def _git(kit: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(kit), *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _key(tag: str) -> tuple[int, int, int]:
    m = TAG_RE.match(tag)
    if not m:
        raise ValueError(f"not a release tag: {tag!r}")
    return int(m[1]), int(m[2]), int(m[3])


def compare(a: str, b: str) -> int:
    """Orders two release tags as version numbers: -1 when a is older than b, 0 when equal, 1 when a is newer. Raises ValueError for a name that is not a release tag."""
    ka, kb = _key(a), _key(b)
    return (ka > kb) - (ka < kb)


def _highest(tags) -> str | None:
    found = [t for t in tags if TAG_RE.match(t)]
    return max(found, key=_key) if found else None


def current(kit: Path = REPO) -> str | None:
    """The release tag exactly at the kit's checkout (the highest, when several point there), else None: a development copy, or not a git folder."""
    out = _git(kit, "tag", "--points-at", "HEAD")
    return _highest(out.split()) if out else None


def ref_of(kit: Path = REPO) -> str:
    """What an invite names for this kit: the release tag at its checkout, else the full commit id. Raises RuntimeError when the folder is not a git checkout."""
    tag = current(kit)
    if tag:
        return tag
    out = _git(kit, "rev-parse", "HEAD")
    if not out or not out.strip():
        raise RuntimeError(f"{kit} is not a git checkout, so its version cannot be named.")
    return out.strip()


def resolve(name: str, kit: Path = REPO) -> str | None:
    """The full commit id a release name (tag or commit id) points at in the kit, or None when the name is not a release name
    or cannot be resolved. A tag the kit does not know is fetched from `origin` first (that one tag, nothing else)."""
    if not is_ref(name):
        return None
    ref = f"{name}^{{commit}}"
    out = _git(kit, "rev-parse", "--verify", "--quiet", ref)
    if out is None and TAG_RE.match(name):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            subprocess.run(["git", "-C", str(kit), "fetch", "--quiet", "origin", "tag", name], capture_output=True,
                           timeout=15, env=env)
        except (OSError, subprocess.SubprocessError):
            return None
        out = _git(kit, "rev-parse", "--verify", "--quiet", ref)
    return out.strip() if out and out.strip() else None


def same(a: str, b: str, kit: Path = REPO) -> bool:
    """Whether two release names are the same release: the same text, or both resolve to the same commit (a tag and the
    commit id it points at are one release). A name that cannot be resolved is different."""
    if a == b:
        return True
    ra = resolve(a, kit)
    return ra is not None and ra == resolve(b, kit)


def newest_tag(remote_url: str, timeout: int = 20) -> str | None:
    """The highest release tag on the remote (`git ls-remote --tags`), or None when it has none or does not answer in `timeout` seconds."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", "ls-remote", "--tags", "--refs", remote_url], capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    names = [line.split("\trefs/tags/", 1)[1].strip() for line in r.stdout.splitlines() if "\trefs/tags/" in line]
    return _highest(names)


def words(ref: str) -> str:
    """A ref in plain words: "All-Nighter v1.2.0" for a release tag, else "a development copy (abc1234)" with the first seven characters of the commit id."""
    if TAG_RE.match(ref):
        return f"All-Nighter {ref}"
    return f"a development copy ({ref[:7]})"
