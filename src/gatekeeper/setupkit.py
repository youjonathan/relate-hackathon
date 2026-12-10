"""`setup`'s work as a Python program, for Windows (`setup.cmd` runs it) and for tests on any system.

    PYTHONPATH=src python -m gatekeeper.setupkit

It makes `.venv` with the Python that runs it, installs `requirements.txt` into it, and downloads the `relate`
program into `.tools/` (`relate.exe` on Windows), checked against the release's SHA256SUMS. Nothing outside the clone.
It runs before `.venv` exists, so it imports only the standard library (`truststore` too, when it happens to be there).

The Mac and Linux keep the shell script `./setup`: it is the tested path there, and swapping its `curl` for Python's
`urllib` could break on the certificates some Mac Pythons carry. This module follows that script's steps and words.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from gatekeeper import oscompat

RELATE_VERSION = "1.3.0"
ROOT = Path(__file__).resolve().parents[2]
IS_WINDOWS = os.name == "nt"
RETRIES = 3
RETRY_DELAY = 2.0   # seconds between tries; tests set it to 0

# The release file for each machine (kept in step with `setup` and docs/install.md); the keys are platform.system(), platform.machine().
ASSETS = {
    ("Darwin", "arm64"): "relate-darwin-arm64",
    ("Darwin", "x86_64"): "relate-darwin-amd64",
    ("Linux", "x86_64"): "relate-linux-amd64",
    ("Linux", "aarch64"): "relate-linux-arm64",
    ("Linux", "arm64"): "relate-linux-arm64",
    ("Windows", "AMD64"): "relate-windows-amd64.exe",
}


class SetupStop(Exception):
    """A step that cannot go on; the message is the one line printed after "setup stopped:"."""


def say(text: str) -> None:
    print(f"setup: {text}", flush=True)


def asset_for(system: str, machine: str) -> str | None:
    return ASSETS.get((system, machine))


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def venv_python(root: Path) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def program_path(root: Path) -> Path:
    return root / ".tools" / ("relate.exe" if IS_WINDOWS else "relate")


def _ssl_context() -> ssl.SSLContext:
    try:
        import truststore   # only there once .venv has it; not before
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return ssl.create_default_context()


def fetch(url: str, timeout: int) -> bytes:
    """The bytes at url (https or file://), tried three times."""
    last: Exception | None = None
    for attempt in range(RETRIES):
        if attempt:
            time.sleep(RETRY_DELAY)
        try:
            with urllib.request.urlopen(url, timeout=timeout, context=_ssl_context()) as r:
                return r.read()
        except Exception as e:   # URLError, HTTPError, timeouts, a missing file:// path
            last = e
    raise OSError(str(last))


def _run(cmd: list[str], quiet: bool = False) -> int:
    return subprocess.run(cmd, stdout=subprocess.DEVNULL if quiet else None,
                          stderr=subprocess.DEVNULL if quiet else None, stdin=subprocess.DEVNULL).returncode


def _python_ok(version: tuple[int, int]) -> bool:
    return (3, 11) <= version <= (3, 13)


def ensure_venv(root: Path, python: str | None = None, version: tuple[int, int] | None = None) -> None:
    python = python or sys.executable
    version = version or sys.version_info[:2]
    requirements = root / "requirements.txt"
    req_hash = sha256_of(requirements)
    stamp = root / ".venv" / ".requirements-sha256"
    vpy = venv_python(root)
    if (vpy.exists() and stamp.is_file() and stamp.read_text().strip() == req_hash
            and _run([str(vpy), "-c", "import relate"], quiet=True) == 0):
        say(".venv is already there with the pinned packages; skipped")   # stand-in words (picks page)
        return
    # Python 3.11, 3.12 and 3.13 are the versions the pinned packages were checked on (docs/install.md).
    if not _python_ok(version):
        raise SetupStop(f"this Python is {version[0]}.{version[1]}, and setup needs Python 3.11, 3.12 or 3.13. Install Python 3.12 (python.org), then run setup again.")   # stand-in words (picks page)
    say(f"making .venv with {python}")   # stand-in words (picks page)
    shutil.rmtree(root / ".venv", ignore_errors=True)
    if _run([python, "-m", "venv", str(root / ".venv")]) != 0:
        raise SetupStop(f"{python} could not make a virtual environment.")   # stand-in words (picks page)
    cmd = [str(vpy), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(requirements)]
    if _run(cmd) != 0:
        raise SetupStop("pip could not install requirements.txt into .venv; the lines above say why.")   # stand-in words (picks page)
    stamp.write_text(req_hash + "\n")
    say("installed requirements.txt into .venv")   # stand-in words (picks page)


def ensure_program(root: Path, asset: str, release_url: str) -> None:
    tools = root / ".tools"
    tools.mkdir(exist_ok=True)
    final = program_path(root)
    part = final.with_name(final.name + ".part")
    rel = f".tools/{final.name}"
    try:
        sums = fetch(f"{release_url}/SHA256SUMS", 60).decode("utf-8", "replace")
    except OSError:
        raise SetupStop(f"could not download SHA256SUMS from {release_url}.")   # stand-in words (picks page)
    expected = ""
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].lstrip("*") == asset:
            expected = parts[0]
            break
    if not expected:
        raise SetupStop(f"SHA256SUMS has no line for {asset}.")   # stand-in words (picks page)
    if final.is_file() and sha256_of(final) == expected:
        say(f"{rel} is already there and matches SHA256SUMS; skipped")   # stand-in words (picks page)
        return
    say(f"downloading {asset}")   # stand-in words (picks page)
    try:
        for p in (final, part):
            p.unlink(missing_ok=True)
    except OSError as e:   # a running relate.exe on Windows
        raise SetupStop(f"could not remove the old {rel} ({e.strerror or e}); close any program that is using it, then run setup again.")   # stand-in words (picks page)
    try:
        part.write_bytes(fetch(f"{release_url}/{asset}", 900))
    except OSError:
        part.unlink(missing_ok=True)
        raise SetupStop(f"could not download {asset} from {release_url}.")   # stand-in words (picks page)
    got = sha256_of(part)
    if got != expected:
        part.unlink(missing_ok=True)
        raise SetupStop(f"the downloaded {asset} does not match SHA256SUMS (expected {expected}, got {got}); the download and any older {rel} were deleted.")   # stand-in words (picks page)
    try:
        if not IS_WINDOWS:
            part.chmod(0o755)
        oscompat.replace(part, final)   # on Windows it tries again for a few seconds, for a program that is still running
    except OSError as e:   # PermissionError too: a running relate.exe cannot be replaced or deleted on Windows
        part.unlink(missing_ok=True)
        raise SetupStop(f"could not put the new {rel} in place ({e.strerror or e}); close any program that is using it, then run setup again. Nothing half-written was left.")   # stand-in words (picks page)
    say(f"checked the SHA256 and saved {rel}")   # stand-in words (picks page)


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    argv = argv or []   # __main__ passes the real arguments
    if argv[:1] == ["--print-asset"]:   # for tests, as in `setup`: setup --print-asset Linux aarch64
        asset = asset_for(*argv[1:3]) if len(argv) == 3 else None
        print(asset or "unsupported")
        return 0 if asset else 1
    if argv:
        print(f"setup stopped: unknown argument {argv[0]!r}; setup takes no arguments.", file=sys.stderr)   # stand-in words (picks page)
        return 1
    root = root or ROOT
    os.environ["DO_NOT_TRACK"] = "1"
    release_url = os.environ.get("RELATE_SETUP_RELEASE_URL") or f"https://github.com/relatedb/relate/releases/download/v{RELATE_VERSION}"
    release_url = release_url.rstrip("/")
    start = time.time()
    system, machine = platform.system(), platform.machine()
    try:
        asset = asset_for(system, machine)
        if asset is None:
            raise SetupStop(f"no relate {RELATE_VERSION} program exists for {system} {machine} (it exists for macOS arm64 and x86_64, Linux x86_64 and arm64, Windows x64).")   # stand-in words (picks page)
        say(f"platform {system} {machine}, relate file {asset}")   # stand-in words (picks page)
        ensure_venv(root)
        ensure_program(root, asset, release_url)
    except SetupStop as e:
        print(f"setup stopped: {e}", file=sys.stderr)   # stand-in words (picks page)
        return 1
    if IS_WINDOWS:
        print(f"setup done in {int(time.time() - start)} s. The rest of the Windows version is still being built, so there is nothing more to run yet.")   # stand-in words (picks page)
    else:
        print(f"setup done in {int(time.time() - start)} s. Run ./try")   # stand-in words (picks page)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
