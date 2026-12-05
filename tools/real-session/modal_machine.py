#!/usr/bin/env python3
"""The other machine of a real-session run, as a Sandbox in Jonathan's own Modal workspace.

  modal_machine.py up --state FILE [--hours H] [--cpu N] [--memory MiB]   make the machine, print the run.py arguments
  modal_machine.py status --state FILE                                    running or not, and until when
  modal_machine.py install-claude --state FILE                            Claude Code in it (Anthropic's installer, no login)
  modal_machine.py down --state FILE                                      end that one sandbox and delete the key files

Run it with `/opt/miniconda3/bin/python` (the Python that has the `modal` client, already signed in; no new account, no
secret, no browser). One Debian Sandbox runs `sshd` as its main program and opens its port 22 as a raw TCP tunnel; the
tunnel accepts connections from any address, so sshd takes only key login with a key made for this one machine
(`PasswordAuthentication no`, `KbdInteractiveAuthentication no`, root by key only). The key pair and a known_hosts file
(already holding the sandbox's own host key) sit beside FILE, outside the repo; the private key is never printed.
`down` ends the sandbox and deletes them. Standard library plus `modal`; no model call, no login.
"""

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP_NAME = "relate-real-session-machine"
USER = "root"
BASE = "/root/relate"          # the `--other` base folder: BASE/repo and BASE/runs/<run>
MAX_HOURS = 23                 # Modal ends a Sandbox after at most 24 hours
APT = ["openssh-server", "rsync", "git", "curl", "ca-certificates", "procps", "bash", "tar", "xz-utils"]
TOKEN_FILE = "/root/.relate-claude-token"
SSH_FIXED = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]


class MachineToolError(Exception):
    """A plain reason a step could not be done."""


def now():
    return datetime.now(timezone.utc)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def load_state(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        raise MachineToolError(f"no readable state file at {path}; run `up` first") from None


def ssh_options(state) -> list:
    """The `Key=Value` options for run.py `--ssh-option` and the bridge `--ssh-option`."""
    return [f"Port={state['port']}", f"IdentityFile={state['key']}", "IdentitiesOnly=yes",
            f"UserKnownHostsFile={state['known_hosts']}", "StrictHostKeyChecking=accept-new"]


def ssh_argv(state, *remote) -> list:
    return ["ssh", *SSH_FIXED, *(a for o in ssh_options(state) for a in ("-o", o)), f"{state['user']}@{state['host']}", *remote]


def other_arg(state) -> str:
    return f"ssh:{state['user']}@{state['host']}:{state['base']}"


def sshd_command(public_key: str) -> list:
    """The Sandbox's main program: authorize the one public key, make host keys, run sshd in the foreground, key login only."""
    script = (
        "set -e; umask 077; mkdir -p /run/sshd /root/.ssh; "
        "printf '%s\\n' \"$1\" > /root/.ssh/authorized_keys; chmod 700 /root/.ssh; chmod 600 /root/.ssh/authorized_keys; "
        "ssh-keygen -A >/dev/null; mkdir -p " + shlex.quote(BASE) + "; "
        "exec /usr/sbin/sshd -D -e -p 22 -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no "
        "-o PermitRootLogin=prohibit-password -o PubkeyAuthentication=yes -o UsePAM=no -o AllowUsers=root "
        "-o PermitEmptyPasswords=no -o AuthenticationMethods=publickey -o X11Forwarding=no"
    )
    return ["bash", "-c", script, "sshd", public_key]


def make_key(key: Path):
    for f in (key, Path(str(key) + ".pub")):
        if f.exists():
            raise MachineToolError(f"{f} exists already; run `down` for the machine it belongs to, or pick another --state")
    out = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "relate-modal-machine", "-f", str(key)],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise MachineToolError(f"ssh-keygen failed: {out.stderr.strip()[-300:]}")
    os.chmod(key, 0o600)


def modal():
    try:
        import modal as m
    except ImportError:
        raise MachineToolError("the `modal` client is missing; run this with /opt/miniconda3/bin/python") from None
    return m


def cmd_up(a):
    state_path = Path(a.state).resolve()
    if state_path.exists():
        raise MachineToolError(f"{state_path} exists already; `down` it first or pick another --state")
    if not 0 < a.hours <= MAX_HOURS:
        raise MachineToolError(f"--hours must be above 0 and at most {MAX_HOURS}")
    key = Path(str(state_path) + ".key")
    known = Path(str(state_path) + ".known_hosts")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    make_key(key)
    m = modal()
    sb = None
    try:
        public = Path(str(key) + ".pub").read_text().strip()
        image = m.Image.debian_slim(python_version="3.12").apt_install(*APT)
        app = m.App.lookup(APP_NAME, create_if_missing=True)
        made = now()
        sb = m.Sandbox.create(*sshd_command(public), app=app, image=image, timeout=int(a.hours * 3600),
                              unencrypted_ports=[22], cpu=a.cpu, memory=a.memory)
        print(f"sandbox {sb.object_id} created; waiting for its tunnel")
        host = port = None
        for _ in range(60):
            try:
                host, port = sb.tunnels(timeout=10)[22].tcp_socket
                break
            except Exception:
                time.sleep(2)
        if host is None:
            raise MachineToolError("the tunnel for port 22 did not come up in 2 minutes")
        state = {"sandbox_id": sb.object_id, "app": APP_NAME, "host": host, "port": port, "user": USER, "base": BASE,
                 "key": str(key), "known_hosts": str(known), "made_at": iso(made),
                 "ends_at": iso(made + timedelta(hours=a.hours)), "cpu": a.cpu, "memory_mib": a.memory}
        # the host key straight from the sandbox, so the first ssh checks it instead of trusting whoever answers
        hk = None
        for _ in range(60):
            p = sb.exec("cat", "/etc/ssh/ssh_host_ed25519_key.pub")
            text = p.stdout.read().strip()
            p.wait()
            if p.returncode == 0 and text.startswith("ssh-ed25519"):
                hk = " ".join(text.split()[:2])
                break
            time.sleep(2)
        if hk is None:
            raise MachineToolError("could not read the sandbox's host key (sshd not started?)")
        known.write_text(f"[{host}]:{port} {hk}\n")
        os.chmod(known, 0o600)
        # wait until sshd answers a real key login
        for _ in range(40):
            if subprocess.run(ssh_argv(state, "true"), capture_output=True, timeout=60).returncode == 0:
                break
            time.sleep(2)
        else:
            raise MachineToolError("sshd did not accept the key login in 80 seconds")
        state_path.write_text(json.dumps(state, indent=2) + "\n")
        os.chmod(state_path, 0o600)
        sb.detach()
    except BaseException:
        if sb is not None:
            try:
                sb.terminate()
                print(f"sandbox {sb.object_id} ended because `up` failed")
            except Exception as e:     # say it, never hide a machine that may still be running
                print(f"WARNING: could not end sandbox {sb.object_id}: {e}", file=sys.stderr)
        for f in (key, Path(str(key) + ".pub"), known):
            f.unlink(missing_ok=True)
        raise
    print(f"up: sandbox {state['sandbox_id']} on {host}:{port}, until {state['ends_at']} (state in {state_path})")
    print_arguments(state)
    return 0


def print_arguments(state):
    opts = ssh_options(state)
    print("run.py:   --other " + shlex.quote(other_arg(state)) + " " + " ".join("--ssh-option " + shlex.quote(o) for o in opts))
    print("bridge:   " + " ".join("--ssh-option " + shlex.quote(o) for o in opts) + "   (run.py passes these to the bridge itself)")


def cmd_status(a):
    state = load_state(a.state)
    if state.get("ended_at"):
        print(f"ended at {state['ended_at']}")
        return 1
    m = modal()
    try:
        sb = m.Sandbox.from_id(state["sandbox_id"])
        code = sb.poll()
    except Exception as e:
        print(f"not found or not reachable ({type(e).__name__}): {str(e)[:200]}")
        return 1
    if code is None:
        left = (datetime.strptime(state["ends_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) - now()).total_seconds()
        print(f"running: sandbox {state['sandbox_id']} on {state['host']}:{state['port']}, until {state['ends_at']} ({max(0, int(left // 60))} minutes left)")
        return 0
    print(f"stopped (exit code {code})")
    return 1


def cmd_down(a):
    state = load_state(a.state)
    m = modal()
    note = ""
    if not state.get("ended_at"):
        try:
            m.Sandbox.from_id(state["sandbox_id"]).terminate()
            note = f"sandbox {state['sandbox_id']} terminated"
        except Exception as e:
            note = f"sandbox {state['sandbox_id']} could not be terminated ({type(e).__name__}: {str(e)[:200]}); it may already be gone"
    else:
        note = f"sandbox {state['sandbox_id']} was already ended"
    for f in (state["key"], state["key"] + ".pub", state["known_hosts"]):
        Path(f).unlink(missing_ok=True)
    state["ended_at"] = iso(now())
    Path(a.state).write_text(json.dumps(state, indent=2) + "\n")
    print(f"down: {note}; the throwaway key files are deleted")
    return 0


def sb_run(sb, script, timeout=1500, stdin=None):
    p = sb.exec("bash", "-lc", script, timeout=timeout)
    if stdin is not None:
        p.stdin.write(stdin)
        p.stdin.write_eof()
        p.stdin.drain()
    out, err = p.stdout.read(), p.stderr.read()
    p.wait()
    return p.returncode, out, err


def cmd_install_claude(a):
    state = load_state(a.state)
    m = modal()
    sb = m.Sandbox.from_id(state["sandbox_id"])
    if sb.poll() is not None:
        raise MachineToolError("the sandbox is not running")
    rc, out, err = sb_run(sb, "curl -fsSL https://claude.ai/install.sh | bash")
    if rc != 0:
        raise MachineToolError(f"Anthropic's installer failed ({rc}): {(err or out).strip()[-400:]}")
    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")
    if token:
        # `claude` becomes a small wrapper that reads the token from a file (mode 600) the sandbox alone holds, so
        # every way of starting it (ssh, bash -lc, the runner's `command -v claude`) finds it logged in
        rc, _, err = sb_run(sb, f"umask 077; cat > {TOKEN_FILE}", stdin=token.encode())
        wrapper = ("#!/bin/sh\\nCLAUDE_CODE_OAUTH_TOKEN=$(cat " + TOKEN_FILE + ") && export CLAUDE_CODE_OAUTH_TOKEN\\n"
                   "exec /root/.local/bin/claude \"$@\"\\n")
        rc2, _, err2 = sb_run(sb, f"printf '{wrapper}' > /usr/local/bin/claude && chmod 755 /usr/local/bin/claude")
        if rc or rc2:
            raise MachineToolError(f"could not put the token in place: {(err or err2).strip()[-300:]}")
        print(f"claude installed; CLAUDE_CODE_OAUTH_TOKEN from this Mac's environment ({len(token)} characters) stored in {TOKEN_FILE}")
    else:
        rc, _, err = sb_run(sb, "ln -sf /root/.local/bin/claude /usr/local/bin/claude")
        print("claude installed; no CLAUDE_CODE_OAUTH_TOKEN in this Mac's environment, so it is not logged in")
    rc, out, err = sb_run(sb, "claude --version")
    print("claude --version:", out.strip() or err.strip()[-200:])
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="modal_machine.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("up")
    up.add_argument("--state", required=True, metavar="FILE")
    up.add_argument("--hours", type=float, default=4)
    up.add_argument("--cpu", type=float, default=2)
    up.add_argument("--memory", type=int, default=4096, metavar="MiB")
    for name in ("status", "down", "install-claude"):
        sub.add_parser(name).add_argument("--state", required=True, metavar="FILE")
    return p


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return {"up": cmd_up, "status": cmd_status, "down": cmd_down, "install-claude": cmd_install_claude}[a.cmd](a)
    except MachineToolError as e:
        print(f"modal_machine.py stopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
