"""Run the Claude Code wake check on Modal (never on the laptop), with a stand-in model and no key.

    /opt/miniconda3/bin/modal run tools/claude-wake-check/modal_app.py --case all --out EVIDENCE_DIR
    /opt/miniconda3/bin/modal run tools/claude-wake-check/modal_app.py --cmd 'claude --version'

`--case` is prompt-idle, start-idle, stop-mode, wake-off or all (the four), or worktree, cc-worktree,
cc-worktree-unpushed or cc-worktree-branch (the session runs in a working folder made after the shared install; `check.py`); `--cmd` runs one shell line in the same
container as the plain user `tester` (for a look at the real thing). The container (Debian, Python 3.12, Node 22, git,
Claude Code from npm at CLAUDE_CODE_VERSION, the repo's tracked files with `./setup` run: the pinned packages in
`.venv` and the Linux `relate` 1.3.0 program checked against its SHA256SUMS, and `pyte` in /opt/pyte for the terminal driver) ends by itself when the
check ends (a Modal function: no sandbox is left running). Everything under /out comes back into --out. No key and no
token goes in: Claude Code gets a made-up key and talks to `standin_anthropic.py` on 127.0.0.1.
"""
import base64
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CLAUDE_CODE_VERSION = "2.1.314"   # the laptop's `claude --version`
NODE_VERSION = "22.23.5"          # as checks/modal_tests.py
NODE_SHA256 = "c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1"
REPO_IN_BOX = "/home/tester/repo"
OWN = "tools/claude-wake-check/"  # this folder is added last, so a change to it does not rebuild the layers below

app = modal.App("relate-claude-wake-check")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof", "python3", "xz-utils", "ripgrep")
    .run_commands(
        f"curl -fsSL https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz -o /tmp/node.tar.gz",
        f'echo "{NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c -',
        "tar -xzf /tmp/node.tar.gz -C /usr/local --strip-components=1 --no-same-owner && rm /tmp/node.tar.gz && node --version",
        f"npm install -g @anthropic-ai/claude-code@{CLAUDE_CODE_VERSION} && claude --version",
        "useradd -m tester && mkdir -p /out && chown tester /out",
    )
)
if modal.is_local():
    STAGE = Path(tempfile.mkdtemp(prefix="relate-claude-wake-stage-"))
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\0")
    for rel in tracked:
        src = REPO / rel
        if rel and not rel.startswith(OWN) and src.is_file():
            (STAGE / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, STAGE / rel)
    image = (
        image.add_local_dir(STAGE, REPO_IN_BOX, copy=True)
        .run_commands(
            f"chown -R tester:tester {REPO_IN_BOX}",
            f"cd {REPO_IN_BOX} && chmod 755 setup && su tester -c 'DO_NOT_TRACK=1 ./setup' "
            "&& test -x .tools/relate",
            "pip install --no-cache-dir --target /opt/pyte pyte && chmod -R a+rX /opt/pyte",
        )
        .add_local_dir(HERE, "/work/check")
    )


@app.function(image=image, timeout=2700, cpu=2, memory=4096)
def run(case: str, cmd: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(HOME="/home/tester", USER="tester", DO_NOT_TRACK="1", LANG="C.UTF-8", COLUMNS="2000")
    import pwd
    u = pwd.getpwnam("tester")
    os.chmod("/tmp", 0o1777)
    line = cmd or f"{REPO_IN_BOX}/.venv/bin/python /work/check/check.py {case} /out"
    t0 = time.time()
    p = subprocess.Popen(["bash", "-c", line], env=env, cwd=REPO_IN_BOX, user=u.pw_uid, group=u.pw_gid,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    for ln in p.stdout:
        print(ln, end="", flush=True)
        lines.append(ln)
    code = p.wait()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        t.add("/out", arcname="out")
    return {"output": "".join(lines), "code": code, "seconds": round(time.time() - t0, 1),
            "out_tgz": base64.b64encode(buf.getvalue()).decode()}


@app.local_entrypoint()
def main(case: str = "all", cmd: str = "", out: str = ""):
    started = time.time()
    r = run.remote(case, cmd)
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(r["out_tgz"])), mode="r:gz") as t:
            t.extractall(out, members=[m for m in t if m.isfile() or m.isdir()], filter="data")  # a link (the debug log's `latest`) is left out
        (Path(out) / "run-output.txt").write_text(r["output"])
    print(f"exit code {r['code']}; container ran {r['seconds']} s; wall {round(time.time() - started)} s")
