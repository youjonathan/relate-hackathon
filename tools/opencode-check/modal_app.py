"""Run OpenCode on Modal (never on the laptop), with a stand-in model and no key.

    /opt/miniconda3/bin/modal run tools/opencode-check/modal_app.py --cmd 'opencode --version'
    /opt/miniconda3/bin/modal run tools/opencode-check/modal_app.py --script tools/opencode-check/some.sh --out EVIDENCE_DIR

`--cmd` runs one shell line, `--script` runs a script file, in a container (Debian, Python 3.12, Node 22, git, OpenCode
at OPENCODE_VERSION, V2 by default), as the plain user `tester`, with this folder at /work/check, the plugin folder at /work/plugin
and the repo's `src/` at /work/src. The container ends by itself when the command ends (a Modal function, so no sandbox
is left running). Everything under /out in the container comes back into --out. No key goes in: the model is the
stand-in server (standin_chat.py), which the scripts start.
"""
import base64
import io
import os
import shlex
import sys
import tarfile
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
# OpenCode V2 is npm `@opencode/cli` (2.5.0 is "latest" on 2026-12-09); the old V1 line is npm `opencode-ai` (1.19.6, 2026-11-17).
# `OC_VERSION=1.19.6 modal run ...` runs the old one; the default is the pinned V2 release.
OPENCODE_VERSION = os.environ.get("OC_VERSION", "2.5.0")
OPENCODE_PKG = "@opencode/cli" if OPENCODE_VERSION.startswith("2.") else "opencode-ai"
NODE_VERSION = "22.23.5"      # as checks/modal_tests.py
NODE_SHA256 = "c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1"

app = modal.App("relate-opencode-check")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof", "unzip")
    .run_commands(
        f"curl -fsSL https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz -o /tmp/node.tar.gz",
        f'echo "{NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c -',
        "tar -xzf /tmp/node.tar.gz -C /usr/local --strip-components=1 --no-same-owner && rm /tmp/node.tar.gz",
        f"npm install -g {OPENCODE_PKG}@{OPENCODE_VERSION}",
        "useradd -m tester && mkdir -p /out /work && chown tester /out /work",
    )
)
if modal.is_local():
    image = (image.add_local_dir(HERE, "/work/check", copy=True)
             .add_local_dir(REPO / "src", "/work/src", copy=True, ignore=["**/__pycache__"]))
    plugin_dir = REPO / "src" / "gatekeeper" / "opencode"
    if plugin_dir.is_dir():
        image = image.add_local_dir(plugin_dir, "/work/plugin", copy=True)


@app.function(image=image, timeout=1000, cpu=2, memory=2048)
def run(script: str) -> dict:
    import subprocess
    try:
        p = subprocess.run(["su", "tester", "-c", "bash -lc " + shlex.quote(script)],
                           capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired as e:  # keep what was written to /out so far
        def txt(x):
            return x.decode() if isinstance(x, bytes) else (x or "")
        p = subprocess.CompletedProcess(e.cmd, 124, txt(e.stdout), txt(e.stderr) + "\n[script timed out]")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        t.add("/out", arcname="out")
    return {"stdout": p.stdout, "stderr": p.stderr, "code": p.returncode,
            "out_tgz": base64.b64encode(buf.getvalue()).decode()}


@app.local_entrypoint()
def main(cmd: str = "", script: str = "", out: str = ""):
    text = cmd or Path(script).read_text()
    r = run.remote(text)
    sys.stdout.write(r["stdout"])
    if r["stderr"]:
        sys.stderr.write(r["stderr"])
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(r["out_tgz"])), mode="r:gz") as t:
            t.extractall(out, filter="data")
    print("exit code", r["code"])
