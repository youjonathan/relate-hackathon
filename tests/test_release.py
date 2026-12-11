"""src/gatekeeper/release.py: release tags, the kit's own release, the newest release a remote has. Local bare repos with tags; no network."""

import subprocess
from pathlib import Path

import pytest

from gatekeeper import release


def git(cwd, *args, home):
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
    r = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env)
    return r.stdout.strip()


@pytest.fixture
def world(tmp_path):
    """A work folder with two commits, a bare remote it was pushed to, and a home folder."""
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main", home=home)
    (work / "a.txt").write_text("one")
    git(work, "add", ".", home=home)
    git(work, "commit", "-q", "-m", "one", home=home)
    bare = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(bare), home=home)
    git(work, "remote", "add", "origin", str(bare), home=home)
    return work, bare, home


def test_tag_shape():
    for good in ("v1.0.0", "v0.0.1", "v10.20.30"):
        assert release.TAG_RE.match(good)
    for bad in ("1.0.0", "v1.0", "v1.0.0-rc1", "v1.0.0.1", "vx.1.2", "v1.0.0\n", "main", ""):
        assert not release.TAG_RE.match(bad)


def test_compare_orders_as_version_numbers():
    assert release.compare("v1.2.0", "v1.10.0") == -1
    assert release.compare("v2.0.0", "v1.99.99") == 1
    assert release.compare("v1.0.0", "v1.0.0") == 0
    with pytest.raises(ValueError):
        release.compare("v1.0.0", "main")


def test_words():
    assert release.words("v1.2.0") == "All-Nighter v1.2.0"
    assert release.words("abcdef1234567890abcdef1234567890abcdef12") == "a development copy (abcdef1)"


def test_current_and_ref_of_at_a_tag_and_off_it(world):
    work, _, home = world
    first = git(work, "rev-parse", "HEAD", home=home)
    assert release.current(work) is None
    assert release.ref_of(work) == first   # a development copy is named by its full commit id
    git(work, "tag", "v1.2.0", home=home)
    git(work, "tag", "v1.10.0", home=home)
    git(work, "tag", "nightly", home=home)   # not a release tag
    assert release.current(work) == "v1.10.0"
    assert release.ref_of(work) == "v1.10.0"
    (work / "a.txt").write_text("two")
    git(work, "commit", "-q", "-am", "two", home=home)
    assert release.current(work) is None   # one commit past the tag
    assert release.ref_of(work) == git(work, "rev-parse", "HEAD", home=home)


def test_ref_of_a_folder_that_is_not_a_checkout(tmp_path):
    assert release.current(tmp_path) is None
    with pytest.raises(RuntimeError):
        release.ref_of(tmp_path)


def test_newest_tag_picks_the_highest_version(world):
    work, bare, home = world
    assert release.newest_tag(str(bare)) is None   # no tags yet
    for t in ("v1.9.0", "v1.10.0", "v1.2.0", "latest"):
        git(work, "tag", t, home=home)
    git(work, "tag", "-a", "v1.10.1", "-m", "annotated", home=home)
    git(work, "push", "-q", "origin", "main", "--tags", home=home)
    assert release.newest_tag(str(bare)) == "v1.10.1"
    assert release.newest_tag(f"file://{bare}") == "v1.10.1"


def test_newest_tag_none_when_the_remote_does_not_answer(tmp_path):
    assert release.newest_tag(str(tmp_path / "nothing.git"), timeout=5) is None
