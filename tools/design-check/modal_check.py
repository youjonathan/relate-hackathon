"""Run tools/design-check/stills.py (or, with `--tool pins-options`, tools/pins-options-check/stills.py) on Modal, so no browser runs on the laptop.

    /opt/miniconda3/bin/modal run tools/design-check/modal_check.py --out DIR [--tool design|pins-options] [--size 1440x900] [--scale 1] [--video]

The container (Debian, Python 3.12, the repo's requirements, Playwright's Chromium, ffmpeg) holds the tracked files of the
commit only (HEAD, or the one in the environment name DESIGN_CHECK_COMMIT; commit first), runs `./setup` (the repo's .venv and the relate program) and runs the stills there with
the image's Python (which holds Playwright). Every picture, `stills.log`, `stills.json` and, with `--video`, `design-flow.webm`
come back into DIR; the PASS and FAIL lines are printed and the exit code follows the run.

Uses only the signed-in Modal client; no token is read, printed or written here.
"""
import glob
import shutil
import subprocess
import tempfile
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parent.parent.parent
BOX = "/home/work/repo"

app = modal.App("design-check")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof", "ffmpeg")
    .add_local_file(REPO / "requirements.txt", "/tmp/requirements.txt", copy=True)
    .run_commands("pip install --no-cache-dir -r /tmp/requirements.txt playwright==1.52.0", "playwright install --with-deps chromium")
)


def stage_commit(commit):
    """A folder holding the tracked files of `commit` (git archive keeps modes and links)."""
    stage = Path(tempfile.mkdtemp(prefix="design-check-stage-"))
    archive = subprocess.run(["git", "archive", "--format=tar", commit], cwd=REPO, capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(stage)], input=archive.stdout, check=True)
    return stage


if modal.is_local():
    import os
    STAGE = stage_commit(os.environ.get("DESIGN_CHECK_COMMIT", "HEAD"))
    image = image.add_local_dir(STAGE, "/stage")


@app.function(image=image, cpu=2, memory=4096, timeout=1200, retries=0)
def run_check(tool: str, size: str, scale: str, video: bool):
    import os
    import sys

    shutil.copytree("/stage", BOX, symlinks=True, dirs_exist_ok=True)
    os.chdir(BOX)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(DO_NOT_TRACK="1", HOME="/root", TMPDIR="/tmp")
    os.chmod("setup", 0o755)
    setup = subprocess.run(["./setup"], env=env, capture_output=True, text=True)   # the repo's .venv and the real relate program, as the test run does
    if setup.returncode:
        return 1, "setup failed:\n" + (setup.stdout + setup.stderr)[-2500:], "", {}
    # The tool looks for the browser in the Mac's cache folder; on Linux Playwright keeps it in ~/.cache/ms-playwright, so hand it the path.
    shells = sorted(glob.glob("/root/.cache/ms-playwright/chromium_headless_shell-*/*/headless_shell"))
    if not shells:
        return 1, "no Chromium headless shell under /root/.cache/ms-playwright in the image", "", {}
    script = {"design": "tools/design-check/stills.py", "pins-options": "tools/pins-options-check/stills.py"}.get(tool)
    if not script:
        return 1, "unknown tool %r (design or pins-options)" % tool, "", {}
    cmd = [sys.executable, script, "/tmp/out", "--browser", shells[-1], "--size", size, "--scale", scale]
    if video and tool == "design":
        cmd.append("--video")
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    files = {p.name: p.read_bytes() for p in Path("/tmp/out").glob("*") if p.is_file()}
    return r.returncode, r.stdout, r.stderr[-3000:], files


@app.local_entrypoint()
def main(out: str, tool: str = "design", size: str = "1440x900", scale: str = "1", video: bool = False):
    code, stdout, stderr, files = run_check.remote(tool, size, scale, video)
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (outdir / name).write_bytes(data)
    print("\n".join(line for line in stdout.splitlines() if line.startswith(("PASS", "FAIL"))) or stdout)
    if stderr.strip():
        print("stderr (tail):\n" + stderr)
    for name in sorted(files):
        if name.endswith((".png", ".webm")):
            print(outdir / name)
    raise SystemExit(code)
