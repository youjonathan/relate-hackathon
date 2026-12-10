"""`gatekeeper.setupkit` (setup for Windows): the platform table, the SHA256 check against a local `file://` copy of the
release (no network), the skip on a second run, and the .venv step (patched, plus one real venv). Runs on Linux, macOS and Windows."""

import hashlib
import os
import sys
from pathlib import Path

import pytest

from gatekeeper import setupkit


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(setupkit, "RETRY_DELAY", 0)


@pytest.mark.parametrize(
    "system, machine, name",
    [
        ("Darwin", "arm64", "relate-darwin-arm64"),
        ("Darwin", "x86_64", "relate-darwin-amd64"),
        ("Linux", "x86_64", "relate-linux-amd64"),
        ("Linux", "aarch64", "relate-linux-arm64"),
        ("Linux", "arm64", "relate-linux-arm64"),
        ("Windows", "AMD64", "relate-windows-amd64.exe"),
    ],
)
def test_platform_maps_to_release_file(system, machine, name):
    assert setupkit.asset_for(system, machine) == name


@pytest.mark.parametrize("system, machine", [("Linux", "riscv64"), ("Windows", "x86"), ("FreeBSD", "amd64")])
def test_unsupported_platform_is_refused(system, machine):
    assert setupkit.asset_for(system, machine) is None


def test_unsupported_platform_stops_with_one_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setupkit.platform, "system", lambda: "Linux")
    monkeypatch.setattr(setupkit.platform, "machine", lambda: "riscv64")
    assert setupkit.main(root=tmp_path) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert err.startswith("setup stopped: no relate 1.3.0 program exists for Linux riscv64")
    assert "Windows x64" in err


def test_program_path_is_exe_only_on_windows():
    assert setupkit.program_path(Path("r")) == Path("r") / ".tools" / ("relate.exe" if os.name == "nt" else "relate")
    assert setupkit.venv_python(Path("r")) == Path("r") / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _release(tmp_path, asset="relate-test", listed_hash=None, program=b"a stand-in program\n"):
    release = tmp_path / "release"
    release.mkdir(exist_ok=True)
    (release / asset).write_bytes(program)
    (release / "SHA256SUMS").write_text(f"{listed_hash or hashlib.sha256(program).hexdigest()}  {asset}\n")
    return release.as_uri()


def _work(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    return work


def _tools_files(work):
    return sorted(p.name for p in (work / ".tools").iterdir())


def test_wrong_sha256_stops_with_the_shell_line_and_leaves_no_file(tmp_path):
    work = _work(tmp_path)
    url = _release(tmp_path, listed_hash="0" * 64)
    with pytest.raises(setupkit.SetupStop) as e:
        setupkit.ensure_program(work, "relate-test", url)
    assert "the downloaded relate-test does not match SHA256SUMS (expected " + "0" * 64 in str(e.value)
    assert "the download and any older .tools/" in str(e.value)
    assert _tools_files(work) == []


def test_wrong_old_file_and_mismatched_download_leaves_no_program(tmp_path):
    work = _work(tmp_path)
    (work / ".tools").mkdir()
    setupkit.program_path(work).write_bytes(b"an old program that does not match\n")
    with pytest.raises(setupkit.SetupStop):
        setupkit.ensure_program(work, "relate-test", _release(tmp_path, listed_hash="0" * 64))
    assert _tools_files(work) == []


def test_wrong_old_file_and_failed_download_leaves_no_program(tmp_path):
    work = _work(tmp_path)
    (work / ".tools").mkdir()
    setupkit.program_path(work).write_bytes(b"an old program that does not match\n")
    url = _release(tmp_path)
    (tmp_path / "release" / "relate-test").unlink()
    with pytest.raises(setupkit.SetupStop) as e:
        setupkit.ensure_program(work, "relate-test", url)
    assert str(e.value) == f"could not download relate-test from {url}."
    assert _tools_files(work) == []


def test_missing_sha256sums_and_missing_line_stop(tmp_path):
    work = _work(tmp_path)
    url = _release(tmp_path)
    with pytest.raises(setupkit.SetupStop) as e:
        setupkit.ensure_program(work, "relate-other", url)
    assert str(e.value) == "SHA256SUMS has no line for relate-other."
    (tmp_path / "release" / "SHA256SUMS").unlink()
    with pytest.raises(setupkit.SetupStop) as e:
        setupkit.ensure_program(work, "relate-test", url)
    assert str(e.value) == f"could not download SHA256SUMS from {url}."


def test_right_sha256_installs_and_second_run_skips(tmp_path, capsys):
    work = _work(tmp_path)
    url = _release(tmp_path)
    setupkit.ensure_program(work, "relate-test", url)
    program = setupkit.program_path(work)
    assert program.read_bytes() == b"a stand-in program\n"
    if os.name != "nt":
        assert os.access(program, os.X_OK)
    assert _tools_files(work) == [program.name]
    stamp = program.stat().st_mtime_ns
    capsys.readouterr()
    setupkit.ensure_program(work, "relate-test", url)
    out = capsys.readouterr().out
    assert "skipped" in out and "downloading" not in out
    assert program.stat().st_mtime_ns == stamp


def test_main_end_to_end_with_a_local_release(tmp_path, monkeypatch, capsys):
    asset = setupkit.asset_for(setupkit.platform.system(), setupkit.platform.machine())
    if asset is None:
        pytest.skip("no release file for this machine")
    work = _work(tmp_path)
    monkeypatch.setenv("RELATE_SETUP_RELEASE_URL", _release(tmp_path, asset=asset) + "/")
    monkeypatch.setattr(setupkit, "ensure_venv", lambda root: None)
    assert setupkit.main(root=work) == 0
    out = capsys.readouterr().out
    assert out.startswith("setup: platform ") and f"relate file {asset}" in out
    assert out.strip().splitlines()[-1].startswith("setup done in ") and out.strip().endswith("Run " + ("try.cmd" if os.name == "nt" else "./try"))
    assert os.environ["DO_NOT_TRACK"] == "1"
    assert setupkit.main(root=work) == 0
    assert "skipped" in capsys.readouterr().out


def test_main_wrong_sha256_is_one_stderr_line_and_exit_1(tmp_path, monkeypatch, capsys):
    asset = setupkit.asset_for(setupkit.platform.system(), setupkit.platform.machine())
    if asset is None:
        pytest.skip("no release file for this machine")
    work = _work(tmp_path)
    monkeypatch.setenv("RELATE_SETUP_RELEASE_URL", _release(tmp_path, asset=asset, listed_hash="0" * 64))
    monkeypatch.setattr(setupkit, "ensure_venv", lambda root: None)
    assert setupkit.main(root=work) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "does not match SHA256SUMS" in err
    assert _tools_files(work) == []


# --- the .venv step ------------------------------------------------------------------------------------

def _clone(tmp_path, requirements="pytest==9.2.0\n"):
    work = _work(tmp_path)
    (work / "requirements.txt").write_bytes(requirements.encode())   # bytes: write_text makes CRLF on Windows and changes the hash
    return work


def _stamp(work):
    return work / ".venv" / ".requirements-sha256"


def test_venv_skipped_when_stamp_matches_and_relate_imports(tmp_path, monkeypatch, capsys):
    work = _clone(tmp_path)
    vpy = setupkit.venv_python(work)
    vpy.parent.mkdir(parents=True)
    vpy.write_text("")
    _stamp(work).write_text(hashlib.sha256(b"pytest==9.2.0\n").hexdigest() + "\n")
    calls = []
    monkeypatch.setattr(setupkit, "_run", lambda cmd, quiet=False: calls.append(cmd) or 0)
    setupkit.ensure_venv(work)
    assert calls == [[str(vpy), "-c", "import relate"]]
    assert ".venv is already there with the pinned packages; skipped" in capsys.readouterr().out


def test_venv_rebuilt_when_relate_does_not_import(tmp_path, monkeypatch):
    work = _clone(tmp_path)
    vpy = setupkit.venv_python(work)
    vpy.parent.mkdir(parents=True)
    vpy.write_text("")
    _stamp(work).write_text(hashlib.sha256(b"pytest==9.2.0\n").hexdigest() + "\n")
    calls = []

    def fake(cmd, quiet=False):
        calls.append(cmd)
        if cmd[1:3] == ["-m", "venv"]:
            vpy.parent.mkdir(parents=True, exist_ok=True)
            vpy.write_text("")
            return 0
        return 1 if cmd[-1] == "import relate" else 0

    monkeypatch.setattr(setupkit, "_run", fake)
    setupkit.ensure_venv(work, python="py-under-test", version=(3, 12))
    assert [c[1:3] for c in calls if c[0] == "py-under-test"] == [["-m", "venv"]]
    assert any(c[:4] == [str(vpy), "-m", "pip", "install"] and c[-2:] == ["-r", str(work / "requirements.txt")] for c in calls)
    assert _stamp(work).read_text() == hashlib.sha256(b"pytest==9.2.0\n").hexdigest() + "\n"


@pytest.mark.parametrize("version", [(3, 10), (3, 14)])
def test_venv_refuses_a_python_outside_3_11_to_3_13(tmp_path, version):
    work = _clone(tmp_path)
    with pytest.raises(setupkit.SetupStop) as e:
        setupkit.ensure_venv(work, version=version)
    assert "needs Python 3.11, 3.12 or 3.13" in str(e.value)
    assert not (work / ".venv").exists()


def test_venv_failure_messages(tmp_path, monkeypatch):
    work = _clone(tmp_path)
    monkeypatch.setattr(setupkit, "_run", lambda cmd, quiet=False: 1)
    with pytest.raises(setupkit.SetupStop, match="could not make a virtual environment"):
        setupkit.ensure_venv(work, python="py-under-test", version=(3, 12))

    def venv_then_pip_fails(cmd, quiet=False):
        if cmd[1:3] == ["-m", "venv"]:
            return 0
        return 1

    monkeypatch.setattr(setupkit, "_run", venv_then_pip_fails)
    with pytest.raises(setupkit.SetupStop, match="pip could not install requirements.txt"):
        setupkit.ensure_venv(work, python="py-under-test", version=(3, 12))
    assert not _stamp(work).exists()


def test_one_real_venv_is_made_and_stamped(tmp_path, monkeypatch):
    work = _clone(tmp_path, requirements="# nothing to install\n")
    real_run = setupkit._run

    def run(cmd, quiet=False):   # the real venv; pip only has to start (nothing is downloaded)
        if "install" in cmd:
            cmd = cmd[:3] + ["--version"]
        return real_run(cmd, quiet)

    monkeypatch.setattr(setupkit, "_run", run)
    setupkit.ensure_venv(work, python=sys.executable, version=(3, 12))
    assert setupkit.venv_python(work).exists()
    assert _stamp(work).read_text().strip() == hashlib.sha256(b"# nothing to install\n").hexdigest()
