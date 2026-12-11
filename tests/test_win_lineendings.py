"""Signed and hashed files keep their bytes through a Windows checkout (Git for Windows sets core.autocrlf=true).

A slip's signature covers its exact bytes; a checkout that turned each LF into CRLF made `play` of the committed example
fail with "slip signature does not verify against the owner's key". The repo's `.gitattributes` keeps those bytes."""

import shutil
import subprocess
from pathlib import Path

import pytest

from gatekeeper.session import SessionError, play

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "demo" / "sessions" / "example"
KEPT = ("demo/sessions/example", "demo/slips", "demo/scenes", "kinds")
COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(folder).parts}


def crlf_copy(src: Path, dest: Path) -> None:
    """What a checkout with core.autocrlf=true makes of the example's text files."""
    shutil.copytree(src, dest)
    for p in dest.rglob("*"):
        if p.is_file() and p.suffix in (".toml", ".sig", ".jsonl", ".pub"):
            p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))


def repo_with(tmp: Path, attributes: str | None) -> Path:
    """A repo holding the signed example, committed with LF; `attributes` is its .gitattributes (None: no file)."""
    repo = tmp / "origin"
    for rel in KEPT:
        shutil.copytree(ROOT / rel, repo / rel)
    if attributes is not None:
        (repo / ".gitattributes").write_text(attributes, encoding="utf-8", newline="\n")
    git("init", "-q", "-b", "main", cwd=repo)
    git("-c", "core.autocrlf=false", "add", ".", cwd=repo)
    git("-c", "core.autocrlf=false", *COMMIT, "commit", "-q", "-m", "x", cwd=repo)
    return repo


def checkout_with_autocrlf(repo: Path, dest: Path) -> Path:
    git("-c", "core.autocrlf=true", "clone", "-q", str(repo), str(dest), cwd=dest.parent)
    return dest


def test_a_crlf_copy_of_the_example_fails_to_play_and_the_committed_bytes_play(tmp_path):
    assert b"\r" not in b"".join(files(EXAMPLE).values())   # the committed example is LF
    play(EXAMPLE, tmp_path / "ok", out=lambda line: None)
    crlf_copy(EXAMPLE, tmp_path / "crlf")
    with pytest.raises(SessionError, match="slip signature does not verify against the owner's key"):
        play(tmp_path / "crlf", tmp_path / "bad", out=lambda line: None)


def test_a_checkout_with_autocrlf_true_without_the_rules_changes_the_signed_bytes(tmp_path):
    repo = repo_with(tmp_path, None)
    got = checkout_with_autocrlf(repo, tmp_path / "win")
    assert b"\r\n" in (got / "demo/sessions/example/slips").glob("*.toml").__next__().read_bytes()


def test_the_repos_gitattributes_keep_every_signed_byte_through_autocrlf_true(tmp_path):
    repo = repo_with(tmp_path, (ROOT / ".gitattributes").read_text(encoding="utf-8"))
    got = checkout_with_autocrlf(repo, tmp_path / "win")
    assert files(got / "demo") == files(repo / "demo") and files(got / "kinds") == files(repo / "kinds")
    play(got / "demo/sessions/example", tmp_path / "root", out=lambda line: None)   # the failing step on Windows CI


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout (the files were copied without a .git folder)")
def test_every_tracked_signed_or_hashed_file_is_covered_by_a_no_conversion_rule():
    listed = git("ls-files", "--eol", "--", "demo", "kinds", "templates", cwd=ROOT).splitlines()
    assert listed and all("attr/-text" in line for line in listed), [l for l in listed if "attr/-text" not in l][:5]


def test_the_cmd_launchers_still_get_crlf_and_shell_scripts_lf():
    text = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.cmd text eol=crlf" in text and "*.sh text eol=lf" in text
