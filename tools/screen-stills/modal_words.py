"""Run tools/screen-stills/words.py on Modal, so no browser runs on the laptop.

    /opt/miniconda3/bin/modal run tools/screen-stills/modal_words.py --out DIR [--commit REV] [--size 1440x900] [--scale 1]

The container (Debian, Python 3.12, the repo's requirements, Playwright's Chromium) holds the tracked files of REV (default
HEAD; a branch, tag or sha; commit first), runs `./setup` there (the repo's .venv and the relate program) and runs words.py with
the image's Python (which holds Playwright). words.py itself always comes from the working tree, so an older commit can be shot with
today's tool. The four pictures (`event-rubric.png`, `product.png`, `product-requirements.png`, `settings.png`), `stills.json` and
`stills.log` come back into DIR; the exit code follows the run.

The image is built before the entrypoint's flags are read, so REV is also read from the command line here (`--commit`); the remote
function gets every value as an argument and never reads the laptop's environment. Uses only the signed-in Modal client; no token is
read, printed or written here.
"""
import glob
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parent.parent.parent
BOX = "/home/work/repo"

app = modal.App("screen-stills-words")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof")
    .add_local_file(REPO / "requirements.txt", "/tmp/requirements.txt", copy=True)
    .run_commands("pip install --no-cache-dir -r /tmp/requirements.txt playwright==1.52.0", "playwright install --with-deps chromium")
)


def stage_commit(commit):
    """A folder holding the tracked files of `commit` (git archive keeps modes and links)."""
    stage = Path(tempfile.mkdtemp(prefix="words-stage-"))
    archive = subprocess.run(["git", "archive", "--format=tar", commit], cwd=REPO, capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(stage)], input=archive.stdout, check=True)
    return stage


def commit_from_argv(argv):
    for i, a in enumerate(argv):
        if a == "--commit" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--commit="):
            return a.split("=", 1)[1]
    return "HEAD"


if modal.is_local():
    STAGE = stage_commit(commit_from_argv(sys.argv))
    image = image.add_local_dir(STAGE, "/stage").add_local_file(REPO / "tools/screen-stills/words.py", "/words.py")


@app.function(image=image, cpu=2, memory=4096, timeout=1200, retries=0)
def run_words(size: str, scale: str):
    import os

    shutil.copytree("/stage", BOX, symlinks=True, dirs_exist_ok=True)
    os.chdir(BOX)
    shutil.copyfile("/words.py", "tools/screen-stills/words.py")   # always the working tree's tool, whatever the commit holds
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
    cmd = [sys.executable, "tools/screen-stills/words.py", "/tmp/out", "--browser", shells[-1], "--size", size, "--scale", scale]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    files = {p.name: p.read_bytes() for p in Path("/tmp/out").glob("*") if p.is_file()}
    return r.returncode, r.stdout, r.stderr[-3000:], files


@app.local_entrypoint()
def main(out: str, commit: str = "HEAD", size: str = "1440x900", scale: str = "1"):
    print("Shooting commit %s." % commit)
    code, stdout, stderr, files = run_words.remote(size, scale)
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (outdir / name).write_bytes(data)
    print("\n".join(stdout.splitlines()[-12:]))
    if stderr.strip():
        print("stderr (tail):\n" + stderr)
    for name in sorted(files):
        if name.endswith(".png"):
            print(outdir / name)
    raise SystemExit(code)
