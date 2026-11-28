"""./setup: the platform-to-file mapping, and the SHA256 check against a local copy of the release (no network)."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def asset(os_name: str, arch: str):
    r = subprocess.run([str(ROOT / "setup"), "--print-asset", os_name, arch], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


@pytest.mark.parametrize(
    "os_name, arch, name",
    [
        ("Darwin", "arm64", "relate-darwin-arm64"),
        ("Darwin", "x86_64", "relate-darwin-amd64"),
        ("Linux", "x86_64", "relate-linux-amd64"),
        ("Linux", "aarch64", "relate-linux-arm64"),
        ("Linux", "arm64", "relate-linux-arm64"),
    ],
)
def test_platform_maps_to_release_file(os_name, arch, name):
    assert asset(os_name, arch) == (0, name)


def test_unsupported_platform_is_refused():
    assert asset("Linux", "riscv64")[0] == 1


def _clone_with_fake_release(tmp_path, listed_hash):
    """A folder holding setup, a requirements.txt, a stand-in .venv that setup treats as done, and a local 'release'."""
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(ROOT / "setup", work / "setup")
    (work / "requirements.txt").write_text("pytest==9.2.0\n")
    venv_bin = work / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").write_text("#!/bin/sh\nexit 0\n")
    (venv_bin / "python").chmod(0o755)
    (work / ".venv" / ".requirements-sha256").write_text(hashlib.sha256(b"pytest==9.2.0\n").hexdigest() + "\n")
    release = tmp_path / "release"
    release.mkdir()
    program = b"a stand-in program\n"
    uname = subprocess.run(["uname", "-sm"], capture_output=True, text=True).stdout.split()
    name = subprocess.run([str(work / "setup"), "--print-asset", *uname], capture_output=True, text=True).stdout.strip()
    (release / name).write_bytes(program)
    real = hashlib.sha256(program).hexdigest()
    (release / "SHA256SUMS").write_text(f"{listed_hash or real}  {name}\n")
    return work, release


def _run(work, release):
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "RELATE_SETUP_RELEASE_URL": f"file://{release}"}
    return subprocess.run([str(work / "setup")], capture_output=True, text=True, env=env)


def test_wrong_sha256_stops_with_one_line_and_leaves_no_file(tmp_path):
    work, release = _clone_with_fake_release(tmp_path, "0" * 64)
    r = _run(work, release)
    assert r.returncode == 1
    assert len(r.stderr.strip().splitlines()) == 1
    assert "does not match SHA256SUMS" in r.stderr
    assert list((work / ".tools").iterdir()) == []


def test_wrong_old_file_and_failed_download_leaves_no_relate(tmp_path):
    work, release = _clone_with_fake_release(tmp_path, None)
    (work / ".tools").mkdir()
    (work / ".tools" / "relate").write_bytes(b"an old program that does not match\n")
    for f in release.iterdir():
        if f.name != "SHA256SUMS":
            f.unlink()
    r = _run(work, release)
    assert r.returncode == 1
    assert list((work / ".tools").iterdir()) == []


def test_wrong_old_file_and_mismatched_download_leaves_no_relate(tmp_path):
    work, release = _clone_with_fake_release(tmp_path, "0" * 64)
    (work / ".tools").mkdir()
    (work / ".tools" / "relate").write_bytes(b"an old program that does not match\n")
    r = _run(work, release)
    assert r.returncode == 1
    assert "does not match SHA256SUMS" in r.stderr
    assert list((work / ".tools").iterdir()) == []


def test_right_sha256_installs_and_second_run_skips(tmp_path):
    work, release = _clone_with_fake_release(tmp_path, None)
    first = _run(work, release)
    assert first.returncode == 0, first.stderr
    program = work / ".tools" / "relate"
    assert program.read_bytes() == b"a stand-in program\n"
    stamp = program.stat().st_mtime_ns
    second = _run(work, release)
    assert second.returncode == 0
    assert "skipped" in second.stdout and "downloading" not in second.stdout
    assert program.stat().st_mtime_ns == stamp
