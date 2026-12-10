"""Build and test the Clipboard template on Modal. No npm, node, jest or pytest runs on the laptop.

    /opt/miniconda3/bin/modal run tools/clipboard-build/modal_build.py --out DIR               # build, then run the tests
    /opt/miniconda3/bin/modal run tools/clipboard-build/modal_build.py --out DIR --tests-only  # run the tests on the committed files, build nothing

The container (Debian, Node 22, Python 3.12 with relate-db 1.3.0 and pytest 9.2.0) gets the tracked files of
`templates/clipboard/` only. It runs `npm ci` (or `npm install` when there is no `package-lock.json` yet, which makes one),
then `npx expo export --platform web` with no source maps, then `npx tsc --noEmit` (any type error fails the run), the jest tests, then `python -m pytest -q demo-tests`
(skipped, not failed, when the folder is not there yet).

Writes DIR/dist/ (not with --tests-only), DIR/package-lock.json (not with --tests-only), and DIR/output.txt. The last line
printed, and the last line of output.txt, is one of:
    clipboard PASS jest=<n passed> pytest=<n passed> tsc=ok dist=<bytes>
    clipboard FAIL <why>

Uses only the signed-in Modal client; no token is read, printed or written here.
"""
import io
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parent.parent.parent
TEMPLATE = "templates/clipboard"

NODE_VERSION = "22.23.5"   # the nodejs.org Linux x64 tarball, checked against its published SHA-256
NODE_SHA256 = "c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1"
WORK = "/work/clipboard"

app = modal.App("clipboard-build")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates")
    .run_commands(
        f"curl -fsSL https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz -o /tmp/node.tar.gz",
        f'echo "{NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c -',
        "tar -xzf /tmp/node.tar.gz -C /usr/local --strip-components=1 --no-same-owner && rm /tmp/node.tar.gz && node --version",
    )
    .pip_install("relate-db==1.3.0", "pytest==9.2.0")
)

if modal.is_local():
    # The tracked files of the template only, copied to a staging folder that the image mounts at start-up.
    STAGE = Path(tempfile.mkdtemp(prefix="clipboard-stage-"))  # removed again at the end of each run (main)
    listed = subprocess.run(["git", "ls-files", "-z", TEMPLATE], cwd=REPO, capture_output=True, text=True,
                            check=True).stdout.split("\0")
    for rel in listed:
        src = REPO / rel
        if rel and src.is_file():
            dest = STAGE / Path(rel).relative_to(TEMPLATE)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
    image = image.add_local_dir(STAGE, "/stage")


def _dir_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


@app.function(image=image, cpu=4, memory=8192, timeout=1800)
def build(tests_only: bool):
    """One container: install, build (unless tests_only), jest, pytest. Returns the log, the verdict and the files."""
    import os

    log = []

    def run(label, cmd, **kw):
        log.append(f"$ {cmd}")
        env = {**os.environ, "CI": "1", "EXPO_NO_TELEMETRY": "1", "npm_config_update_notifier": "false",
               "npm_config_fund": "false", "npm_config_audit": "false"}
        p = subprocess.run(["bash", "-lc", cmd], cwd=WORK, env=env, capture_output=True, text=True, **kw)
        out = (p.stdout + p.stderr).rstrip()
        log.append(out)
        log.append(f"[{label}: exit {p.returncode}]")
        return p.returncode, out

    def result(verdict, **extra):
        return {"log": "\n".join(log), "verdict": verdict, "dist_tar": b"", "lock": b"", "dist_bytes": 0, **extra}

    shutil.copytree("/stage", WORK, dirs_exist_ok=True)
    work = Path(WORK)
    had_lock = (work / "package-lock.json").exists()
    code, out = run("install", "npm ci" if had_lock else "npm install")
    if code != 0:
        return result("clipboard FAIL npm " + ("ci" if had_lock else "install") + " failed")

    dist_tar, lock, dist_bytes = b"", b"", 0
    if not tests_only:
        code, out = run("export", "npx expo export --platform web")
        if code != 0:
            return result("clipboard FAIL expo export failed")
        dist = work / "dist"
        for m in dist.rglob("*.map"):
            m.unlink()
        dist_bytes = _dir_bytes(dist)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            tar.add(dist, arcname="dist")
        dist_tar = buf.getvalue()
        lock = (work / "package-lock.json").read_bytes()

    code, out = run("tsc", "npx tsc --noEmit")
    if code != 0:
        return result("clipboard FAIL tsc found type errors", dist_tar=dist_tar, lock=lock, dist_bytes=dist_bytes)

    code, out = run("jest", "npx jest --ci")
    m = re.search(r"^Tests:.*?(\d+) passed", out, re.M)
    jest = f"{m.group(1)} passed" if m else "none"
    if code != 0 or not m:
        return result(f"clipboard FAIL jest failed ({jest})", dist_tar=dist_tar, lock=lock, dist_bytes=dist_bytes)

    if (work / "demo-tests").is_dir():
        code, out = run("pytest", "python -m pytest -q demo-tests")
        m = re.search(r"(\d+) passed", out)
        pytest = f"{m.group(1)} passed" if m else "none"
        if code != 0 or not m:
            return result(f"clipboard FAIL pytest failed ({pytest})", dist_tar=dist_tar, lock=lock, dist_bytes=dist_bytes)
    else:
        pytest = "skipped (no demo-tests)"

    size = str(dist_bytes) if not tests_only else "not built"
    return result(f"clipboard PASS jest={jest} pytest={pytest} tsc=ok dist={size}", dist_tar=dist_tar, lock=lock, dist_bytes=dist_bytes)


@app.local_entrypoint()
def main(out: str, tests_only: bool = False):
    try:
        res = build.remote(tests_only)
    finally:
        shutil.rmtree(STAGE, ignore_errors=True)
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "output.txt").write_text(res["log"] + "\n" + res["verdict"] + "\n")
    if res["dist_tar"]:
        shutil.rmtree(outdir / "dist", ignore_errors=True)
        with tarfile.open(fileobj=io.BytesIO(res["dist_tar"]), mode="r:gz") as tar:
            tar.extractall(outdir, filter="data")
        (outdir / "package-lock.json").write_bytes(res["lock"])
    print(res["verdict"])
