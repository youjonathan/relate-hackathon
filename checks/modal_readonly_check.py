"""Run checks/f_readonly_server_writes.py on Linux in Modal and save what it prints.

    /opt/miniconda3/bin/modal run checks/modal_readonly_check.py

One container built the way checks/modal_tests.py builds its own (Debian, Python 3.12, tracked files only, `./setup`
for the real Linux `relate` program, a plain user). The output goes to
`checks/output/f_readonly_server_writes-linux.txt`. Uses only the signed-in Modal client.
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parent.parent
REPO_IN_BOX = "/home/tester/repo"

app = modal.App("relate-readonly-check")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof")
    .add_local_file(REPO / "requirements.txt", "/tmp/requirements.txt", copy=True)
    .run_commands("pip install --no-cache-dir -r /tmp/requirements.txt", "useradd -m tester")
)

if modal.is_local():
    STAGE = Path(tempfile.mkdtemp(prefix="relate-stage-"))
    for rel in subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True,
                              check=True).stdout.split("\0"):
        src = REPO / rel
        if rel and src.is_file():
            (STAGE / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, STAGE / rel)
    image = image.add_local_dir(STAGE, "/stage")


@app.function(image=image, cpu=2, memory=2048, timeout=1800)
def run_check():
    import os
    import pwd

    shutil.copytree("/stage", REPO_IN_BOX, symlinks=True, dirs_exist_ok=True)
    os.chdir(REPO_IN_BOX)
    os.chmod("/tmp", 0o1777)
    user = pwd.getpwnam("tester")
    for dirpath, dirs, names in os.walk(REPO_IN_BOX):
        for name in dirs + names:
            os.chown(os.path.join(dirpath, name), user.pw_uid, user.pw_gid, follow_symlinks=False)
    os.chown(REPO_IN_BOX, user.pw_uid, user.pw_gid)
    env = dict(os.environ, DO_NOT_TRACK="1", HOME=user.pw_dir, USER="tester", COLUMNS="2000")
    as_user = {"user": user.pw_uid, "group": user.pw_gid}
    for exe in ("setup", "try"):
        os.chmod(exe, 0o755)
    setup = subprocess.run(["./setup"], env=env, capture_output=True, text=True, **as_user)
    if setup.returncode != 0:
        return "setup failed:\n" + setup.stdout + setup.stderr
    run = subprocess.run([".venv/bin/python", "checks/f_readonly_server_writes.py"], env=env,
                         capture_output=True, text=True, **as_user)
    return run.stdout + run.stderr + f"\n(exit code {run.returncode})\n"


@app.local_entrypoint()
def main():
    text = run_check.remote()
    out = REPO / "checks" / "output" / "f_readonly_server_writes-linux.txt"
    out.write_text(text)
    print(text)
    print(f"saved {out.relative_to(REPO)}")
