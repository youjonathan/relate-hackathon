#!/usr/bin/env python3
"""The other machine of a real-session run, as a Sandbox in Jonathan's own Modal workspace.

  modal_machine.py up [--state FILE] [--hours H] [--cpu N] [--memory MiB] [--max-rtt SECONDS] [--tries N]
                                                                          make the machine, print the run.py arguments; measures the ssh round trip (as the bridge's clock does) and
                                                                          makes a fresh sandbox (up to --tries in all) when the median is --max-rtt or more
  modal_machine.py status [--state FILE] [--max-rtt SECONDS]              asks Modal: running or not, and until when; measures the ssh round trip
  modal_machine.py install-claude [--state FILE] [--no-token | --token-from-keychain]
                                                                          Claude Code in it (Anthropic's installer); asks for a token (hidden), or takes the one claude_token.py keeps, or none
  modal_machine.py down [--state FILE | --id SANDBOX_ID]                  end that one sandbox (then delete the key files)
  modal_machine.py list                                                   every sandbox this tool made that is still running

Run it with `/opt/miniconda3/bin/python` (the Python that has the `modal` client, already signed in; no new account, no
secret, no browser). One Debian Sandbox runs `sshd` as its main program and opens its port 22 as a raw TCP tunnel; the
tunnel accepts connections from any address, so sshd takes only key login with a key made for this one machine
(`PasswordAuthentication no`, `KbdInteractiveAuthentication no`, root by key only). The key pair and a known_hosts file
(already holding the sandbox's own host key) sit beside FILE, outside the repo; the private key is never printed.
`down` ends the sandbox and deletes them. Standard library plus `modal`; no model call, no login.
"""

import argparse
import getpass
import json
import os
import shlex
import signal
import statistics
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

APP_NAME = "relate-real-session-machine"
USER = "root"
BASE = "/root/relate"          # the `--other` base folder: BASE/repo and BASE/runs/<run>
MAX_HOURS = 23                 # Modal ends a Sandbox after at most 24 hours
APT = ["openssh-server", "rsync", "git", "curl", "ca-certificates", "procps", "bash", "tar", "xz-utils", "tzdata"]   # tzdata: without it TZ=America/Los_Angeles silently means UTC
ZONEINFO_DIRS = ["/usr/share/zoneinfo", "/var/db/timezone/zoneinfo"]
TOKEN_FILE = "/root/.relate-claude-token"
DEFAULT_STATE = "~/.relate-real-session/machine.json"   # outside the repo and /tmp, so it survives a reboot
REPO = Path(__file__).resolve().parents[2]
LIVE_FOLDERS = ("~/.local/share/relate-hackathon", "~/.config/relate-hackathon")
SSH_FIXED = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
RTT_CALLS = 5                  # ssh calls timed for the round trip
DEFAULT_MAX_RTT = 1.8          # seconds; a median at or above this is a slow sandbox


def read_keychain_token():
    """The token `claude_claude_token.py store` keeps, or None."""
    sys.path[:0] = [str(Path(__file__).resolve().parent)]
    try:
        from claude_token import read_token
    finally:
        del sys.path[0]
    return read_token()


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


def machines_module():
    sys.path[:0] = [str(Path(__file__).resolve().parent)]
    try:
        import machines
    finally:
        del sys.path[0]
    return machines


def sshd_command(public_key: str, zone=None) -> list:
    """The Sandbox's main program: set the machine's time zone (`/etc/localtime`, `/etc/timezone`, and `TZ` for every ssh
    login), authorize the one public key, make host keys, run sshd in the foreground, key login only."""
    if zone is not None and not machines_module().valid_zone(zone):
        raise MachineToolError(f"{zone!r} is not a time zone name (America/Los_Angeles)")
    tz = (f"test -f /usr/share/zoneinfo/{zone} || {{ echo 'no such time zone: {zone}' >&2; exit 1; }}; "
          f"ln -sf /usr/share/zoneinfo/{zone} /etc/localtime; echo {zone} > /etc/timezone; ") if zone else ""
    setenv = f" -o SetEnv=TZ={zone}" if zone else ""
    script = (
        "set -e; " + tz + "umask 077; mkdir -p /run/sshd /root/.ssh; "
        "printf '%s\\n' \"$1\" > /root/.ssh/authorized_keys; chmod 700 /root/.ssh; chmod 600 /root/.ssh/authorized_keys; "
        "ssh-keygen -A >/dev/null; mkdir -p " + shlex.quote(BASE) + "; "
        "exec /usr/sbin/sshd -D -e -p 22 -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no "
        "-o PermitRootLogin=prohibit-password -o PubkeyAuthentication=yes -o UsePAM=no -o AllowUsers=root "
        "-o PermitEmptyPasswords=no -o AuthenticationMethods=publickey -o X11Forwarding=no" + setenv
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


def check_state_path(raw) -> Path:
    """The state file's full path, or a refusal: no whitespace (ssh would need quotes), not inside the repo, not under
    Jonathan's live copy's folders."""
    if any(c.isspace() for c in str(raw)):
        raise MachineToolError(f"--state {raw!r} has whitespace; ssh options cannot carry it. Pick a path without spaces.")
    path = Path(os.path.expanduser(str(raw))).resolve()
    for folder in [REPO, *(Path(os.path.expanduser(f)).resolve() for f in LIVE_FOLDERS)]:
        if path == folder or folder in path.parents:
            raise MachineToolError(f"--state {path} is under {folder}; the key files must live outside the repo and "
                                   "outside Jonathan's live copy's folders.")
    return path


def wait_for_login(state, tries=40):
    for _ in range(tries):
        if subprocess.run(ssh_argv(state, "true"), capture_output=True, timeout=60).returncode == 0:
            return True
        time.sleep(2)
    return False


class Stopped(KeyboardInterrupt):
    """SIGTERM or SIGHUP, handled like Ctrl-C."""


def _raise_stopped(signum, frame):
    raise Stopped(f"signal {signum}")


def cmd_up(a):
    state_path = check_state_path(a.state)
    if state_path.exists():
        try:
            ended = json.loads(state_path.read_text()).get("ended_at")
        except (OSError, ValueError):
            ended = None
        if not ended:
            raise MachineToolError(f"{state_path} exists already and is not an ended machine; `down` it first or pick another --state")
        aside = state_path.with_name(f"{state_path.stem}.{ended.replace(':', '').replace('-', '')}{state_path.suffix}")
        state_path.rename(aside)                 # an ended machine's record is kept beside it, so `up` can use the name again
        print(f"the ended machine's record is now {aside}")
    if not 0 < a.hours <= MAX_HOURS:
        raise MachineToolError(f"--hours must be above 0 and at most {MAX_HOURS}")
    if a.tries < 1:
        raise MachineToolError("--tries must be at least 1")
    zone = a.tz or machines_module().mac_zone() or "UTC"      # the Mac's own zone unless --tz says another
    sshd_command("x", zone)                      # a bad zone name stops here, before anything is made
    if not any(Path(d, zone).is_file() for d in ZONEINFO_DIRS):
        raise MachineToolError(f"the time zone {zone} is not known on this Mac (no {ZONEINFO_DIRS[0]}/{zone}); pick another --tz")
    m = modal()                                  # first: a wrong Python must leave nothing behind
    key = Path(str(state_path) + ".key")
    known = Path(str(state_path) + ".known_hosts")
    for f in (key, Path(str(key) + ".pub"), known):      # files that are already there are not ours: touch none of them
        if f.exists():
            raise MachineToolError(f"{f} exists already; run `down` for the machine it belongs to, or pick another --state")
    state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    old = {s: signal.signal(s, _raise_stopped) for s in (signal.SIGTERM, signal.SIGHUP)}
    attempts = []                                # every sandbox this `up` made, ended or not
    ended_log = []
    try:
        make_key(key)
        public = Path(str(key) + ".pub").read_text().strip()
        kept = None                              # the best sandbox so far; it is the only one left running between tries
        for n in range(a.tries):
            before = len(attempts)
            try:
                att = start_sandbox(m, a, public, zone, state_path, known if n == 0 else Path(f"{known}.try{n + 1}"), attempts, ended_log)
                values = measure_rtt(att["state"])
            except Exception as e:
                if kept is None:
                    raise
                for failed in attempts[before:]:         # a retry that did not come up is ended; the working one stays
                    if not failed["ended"]:
                        end_attempt(m, failed, state_path, attempts, ended_log)
                print(f"try {n + 1} failed ({e}); keeping {kept['sb'].object_id}, ssh round trip median {kept['median']:.2f} s")
                break
            state = att["state"]
            att["median"] = statistics.median(values)
            state.update(ssh_rtt_median_s=round(att["median"], 3), ssh_rtt_s=values)
            save_state(state_path, attempts, ended_log)
            print(rtt_line(att["median"], a.max_rtt, len(values)))
            if att["median"] < a.max_rtt:
                if kept is not None:
                    end_attempt(m, kept, state_path, attempts, ended_log)
                kept = att
                break
            if kept is None:
                kept = att
            else:
                worse, kept = (kept, att) if att["median"] < kept["median"] else (att, kept)
                end_attempt(m, worse, state_path, attempts, ended_log)
            if n < a.tries - 1:
                print(f"that sandbox is slow ({att['median']:.2f} s, the limit is {a.max_rtt:g} s): making a fresh one, try {n + 2} of {a.tries}")
            elif a.tries == 1:
                print(f"that sandbox is slow ({att['median']:.2f} s, the limit is {a.max_rtt:g} s), but --tries 1: kept; its travel numbers will be slower")
            else:
                print(f"all {a.tries} sandboxes were slow; kept the fastest (median {kept['median']:.2f} s); its travel numbers will be slower")
        state = kept["state"]
        if kept["known"] != known:
            os.replace(kept["known"], known)
            kept["known"] = known
            state["known_hosts"] = str(known)
        state["ready"] = True
        save_state(state_path, attempts, ended_log)
        kept["sb"].detach()
        host, port = state["host"], state["port"]
    except BaseException:
        for att in attempts:
            if not att["ended"]:
                try:
                    att["sb"].terminate()
                    att["ended"] = True
                    print(f"sandbox {att['sb'].object_id} ended because `up` failed or was stopped")
                except Exception as e:     # say it, never hide a machine that may still be running
                    print(f"WARNING: could not end sandbox {att['sb'].object_id}: {e}. Run `down --id {att['sb'].object_id}`.", file=sys.stderr)
        if all(att["ended"] for att in attempts):
            for f in (key, Path(str(key) + ".pub"), known, state_path, *(att["known"] for att in attempts)):
                f.unlink(missing_ok=True)
        else:
            save_state(state_path, attempts, ended_log)
        raise
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    print(f"up: sandbox {state['sandbox_id']} on {host}:{port}, until {state['ends_at']} (state in {state_path}), time zone {zone}")
    print_arguments(state)
    return 0


def start_sandbox(m, a, public, zone, state_path, known, attempts, ended_log):
    """Make one sandbox and wait until the key login works. It is in `attempts` and in the state file as soon as it exists."""
    key = Path(str(state_path) + ".key")
    image = m.Image.debian_slim(python_version="3.12").apt_install(*APT)
    app = m.App.lookup(APP_NAME, create_if_missing=True)
    made = now()
    ends = iso(made + timedelta(hours=a.hours))
    sb = m.Sandbox.create(*sshd_command(public, zone), app=app, image=image, timeout=int(a.hours * 3600),
                          unencrypted_ports=[22], cpu=a.cpu, memory=a.memory,
                          tags={"tool": APP_NAME, "made_at": iso(made), "ends_at": ends})
    # written at once, so a sandbox is never unrecorded; `down` can end it from this file whatever happens next
    state = {"sandbox_id": sb.object_id, "app": APP_NAME, "host": None, "port": None, "user": USER, "base": BASE,
             "key": str(key), "known_hosts": str(known), "made_at": iso(made),
             "ends_at": ends, "tz": zone, "cpu": a.cpu, "memory_mib": a.memory, "ready": False}
    att = {"sb": sb, "state": state, "known": known, "ended": False, "median": None}
    attempts.append(att)
    save_state(state_path, attempts, ended_log)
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
    state.update(host=host, port=port)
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
    if not wait_for_login(state):
        raise MachineToolError("sshd did not accept the key login in 80 seconds")
    state["ready"] = True
    save_state(state_path, attempts, ended_log)
    return att


def save_state(state_path, attempts, ended_log):
    """The state file is the newest sandbox that is still running; the others still running are named in `also_running`."""
    live = [att for att in attempts if not att["ended"]]
    if not live:
        return
    state = dict(live[-1]["state"])
    if len(live) > 1:
        state["also_running"] = [att["sb"].object_id for att in live[:-1]]
    if ended_log:
        state["ended_sandboxes"] = list(ended_log)
    state_path.write_text(json.dumps(state, indent=2) + "\n")
    os.chmod(state_path, 0o600)


def end_attempt(m, att, state_path, attempts, ended_log):
    """End a sandbox `up` made, by the code `down` uses; it counts as ended only after terminate succeeded."""
    how = terminate(m, att["sb"].object_id)
    att["ended"] = True
    att["known"].unlink(missing_ok=True)
    median = att["median"]
    ended_log.append({"sandbox_id": att["sb"].object_id, "ssh_rtt_median_s": None if median is None else round(median, 3), "ended_at": iso(now())})
    save_state(state_path, attempts, ended_log)
    print(f"sandbox {att['sb'].object_id} " + ("" if median is None else f"(median {median:.2f} s) ") + ("ended" if how == "ended" else "is gone"))


CLOCK_COMMAND = ["python3", "-c", "'import time;print(time.time())'"]     # the remote command of the bridge's clock reading


def bridge_ssh_argv(state) -> list:
    """The ssh command as the bridge builds it (`bridge.py` `self.ssh`): the run's `--ssh-option`s, then BatchMode=yes and
    ConnectTimeout=10, then the host."""
    return ["ssh", *(a for o in ssh_options(state) for a in ("-o", o)), "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            f"{state['user']}@{state['host']}"]


def time_ssh(state) -> float:
    """Wall time (`time.time()` before and after) of one ssh call that runs `python3 -c 'import time;print(time.time())'` on
    the sandbox, with the ssh options of the bridge: exactly what the bridge's `clock` event times as `rtt_s`, so it
    includes starting python3 there and the figures compare."""
    t0 = time.time()
    r = subprocess.run([*bridge_ssh_argv(state), *CLOCK_COMMAND], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    t1 = time.time()
    if r.returncode != 0:
        raise MachineToolError("an ssh call to the sandbox failed while measuring the round trip")
    return t1 - t0


def measure_rtt(state, calls=RTT_CALLS) -> list:
    return [round(time_ssh(state), 3) for _ in range(calls)]


def rtt_line(median, max_rtt, calls) -> str:
    return f"ssh round trip: median {median:.2f} s of {calls} (normal is under {max_rtt:g} s)"


def print_arguments(state):
    opts = ssh_options(state)
    print("run.py:   --other " + shlex.quote(other_arg(state)) + " " + " ".join("--ssh-option " + shlex.quote(o) for o in opts))
    print("bridge:   " + " ".join("--ssh-option " + shlex.quote(o) for o in opts) + "   (run.py passes these to the bridge itself)")


def cmd_status(a):
    state = load_state(a.state)
    m = modal()
    try:
        code = m.Sandbox.from_id(state["sandbox_id"]).poll()
    except Exception as e:
        print(f"not found or not reachable ({type(e).__name__}): {str(e)[:200]}")
        return 1
    if code is None:
        left = (datetime.strptime(state["ends_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) - now()).total_seconds()
        extra = f"; the state file says it ended at {state['ended_at']}, but Modal shows it running: run `down`" if state.get("ended_at") else ""
        print(f"running: sandbox {state['sandbox_id']} on {state['host']}:{state['port']}, until {state['ends_at']} ({max(0, int(left // 60))} minutes left){extra}")
        for sid in state.get("also_running") or []:
            print(f"also running: sandbox {sid} (`up` was stopped while it held a second one); `down` ends it too")
        try:
            print(rtt_line(statistics.median(values := measure_rtt(state)), a.max_rtt, len(values)))
        except (MachineToolError, subprocess.TimeoutExpired, KeyError) as e:
            print(f"ssh round trip: could not be measured ({e})")
        return 2 if extra else 0
    print(f"stopped (exit code {code})")
    return 1


def not_found(m, e) -> bool:
    cls = getattr(getattr(m, "exception", None), "NotFoundError", None)
    return cls is not None and isinstance(e, cls)


def terminate(m, sandbox_id, only_ours=False):
    """End one sandbox. Returns the word "ended", or "gone" when Modal no longer knows the id (nothing to end); raises
    MachineToolError when it could not be ended, or (`only_ours`) when it was not made by this tool."""
    try:
        sb = m.Sandbox.from_id(sandbox_id)
        if only_ours:
            tags = sb.get_tags()
            if tags.get("tool") != APP_NAME:
                raise MachineToolError(f"sandbox {sandbox_id} was not made by this tool (its tags: {sorted(tags) or 'none'}); nothing ended")
        sb.terminate()
        return "ended"
    except MachineToolError:
        raise
    except Exception as e:
        if not_found(m, e):
            return "gone"
        first = f"{type(e).__name__}: {str(e)[:200]}"
    try:
        if m.Sandbox.from_id(sandbox_id).poll() is not None:
            return "ended"
    except Exception as e:
        if not_found(m, e):
            return "gone"
    raise MachineToolError(f"sandbox {sandbox_id} could not be ended ({first}); it may still be running and billing. Try `down` again.")


def cmd_down(a):
    if a.id:
        how = terminate(modal(), a.id, only_ours=True)
        print(f"down: sandbox {a.id} " + ("terminated" if how == "ended" else "is not known to Modal any more (nothing to end)"))
        return 0
    state = load_state(a.state)
    m = modal()
    also = list(state.get("also_running") or [])        # `up` was stopped while it held a second sandbox: end it too
    hows, failed = {}, []
    for sid in [state["sandbox_id"], *also]:
        try:
            hows[sid] = terminate(m, sid)
        except MachineToolError as e:
            failed.append(str(e))
    if failed:
        raise MachineToolError(" ".join(failed) + (f" Ended: {', '.join(sorted(hows))}." if hows else ""))
    canonical = Path(str(Path(a.state)) + ".known_hosts")      # `up` names a second sandbox's known_hosts `.try2`, `.try3`
    for f in (state["key"], state["key"] + ".pub", state["known_hosts"], canonical, *canonical.parent.glob(canonical.name + ".try*")):
        Path(f).unlink(missing_ok=True)
    state.pop("also_running", None)
    state["ended_at"] = iso(now())
    Path(a.state).write_text(json.dumps(state, indent=2) + "\n")
    for sid, how in hows.items():
        print(f"down: sandbox {sid} " + ("terminated" if how == "ended" else "is not known to Modal any more (finished and gone)")
              + ("" if sid == state["sandbox_id"] else " (it was also running)"))
    print("down: the throwaway key files are deleted")
    return 0


def cmd_list(a):
    m = modal()
    found = 0
    try:                                         # which running ones the state file names (a held second one is `also_running`)
        recorded = json.loads(Path(a.state).read_text())
    except (OSError, ValueError):
        recorded = {}
    for sb in m.Sandbox.list(tags={"tool": APP_NAME}):
        if sb.poll() is not None:
            continue
        found += 1
        tags = sb.get_tags()
        try:
            age = int((now() - datetime.strptime(tags["made_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() // 60)
            age = f"{age} minutes old, ends {tags.get('ends_at', '?')}"
        except (KeyError, ValueError):
            age = "age unknown"
        note = ("  (the state file's sandbox)" if sb.object_id == recorded.get("sandbox_id")
                else "  (also running, named in the state file: `down` ends it)" if sb.object_id in (recorded.get("also_running") or []) else "")
        print(f"{sb.object_id}  {age}{note}")
    if not found:
        print("no running sandbox of this tool")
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


WRAPPER = ("#!/bin/sh\n"
           "# the token is the only way in: no other login, no provider switch, no CLAUDE_CODE_* name a caller set\n"
           "for v in $(env | sed -n 's/^\\(CLAUDE_CODE_[A-Za-z0-9_]*\\)=.*/\\1/p'); do unset \"$v\"; done\n"
           "unset CLAUDECODE ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL ANTHROPIC_FOUNDRY_API_KEY\n"
           "CLAUDE_CODE_OAUTH_TOKEN=$(cat " + TOKEN_FILE + ") && export CLAUDE_CODE_OAUTH_TOKEN\n"
           "exec /root/.local/bin/claude \"$@\"\n")


def cmd_install_claude(a):
    state = load_state(a.state)
    if a.no_token:
        token = ""
    elif a.token_from_keychain:
        token = read_keychain_token()
        if not token:
            raise MachineToolError("no Claude token is stored in the Keychain; run `claude_token.py store` first")
    else:
        token = getpass.getpass("Claude token (from `claude setup-token`; typed hidden; Enter for none): ").strip()
    m = modal()
    sb = m.Sandbox.from_id(state["sandbox_id"])
    if sb.poll() is not None:
        raise MachineToolError("the sandbox is not running")
    # the earlier /usr/local/bin/claude (a link or a wrapper) goes first, so nothing is ever written through a link
    rc, out, err = sb_run(sb, "rm -f /usr/local/bin/claude && curl -fsSL https://claude.ai/install.sh | bash")
    if rc != 0:
        raise MachineToolError(f"Anthropic's installer failed ({rc}): {(err or out).strip()[-400:]}")
    if token:
        rc, _, err = sb_run(sb, f"umask 077; cat > {TOKEN_FILE}", stdin=token.encode())
        # the wrapper is made beside its place and moved in, so it replaces whatever was there (never writes through it)
        rc2, _, err2 = sb_run(sb, "umask 022; cat > /usr/local/bin/.claude.new <<'WRAPPER_END'\n" + WRAPPER +
                              "WRAPPER_END\nchmod 755 /usr/local/bin/.claude.new && mv -f /usr/local/bin/.claude.new /usr/local/bin/claude")
        if rc or rc2:
            raise MachineToolError(f"could not put the token in place: {(err or err2).strip()[-300:]}")
        print(f"claude installed; the token ({len(token)} characters) is in {TOKEN_FILE} (mode 600) and a wrapper uses it")
    else:
        rc, _, err = sb_run(sb, f"rm -f {TOKEN_FILE} && ln -sfn /root/.local/bin/claude /usr/local/bin/claude")
        if rc:
            raise MachineToolError(f"could not link claude: {err.strip()[-300:]}")
        print("claude installed with no token (not logged in); any earlier token file and wrapper are gone")
    rc, out, err = sb_run(sb, "claude --version")
    print("claude --version:", out.strip() or err.strip()[-200:])
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="modal_machine.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("up")
    up.add_argument("--hours", type=float, default=6)
    up.add_argument("--cpu", type=float, default=2)
    up.add_argument("--tz", metavar="ZONE", help="the machine's time zone (default: the Mac's, so the clock times the hooks write read the same on both)")
    up.add_argument("--memory", type=int, default=4096, metavar="MiB")
    up.add_argument("--tries", type=int, default=3, metavar="N", help="sandboxes to make at most when the ssh round trip is too slow (default 3, at least 1)")
    for name in ("up", "status", "down", "install-claude", "list"):
        sp = up if name == "up" else sub.add_parser(name)
        sp.add_argument("--state", default=DEFAULT_STATE, metavar="FILE", help=f"default {DEFAULT_STATE}")
    for name in ("up", "status"):
        sub.choices[name].add_argument("--max-rtt", type=float, default=DEFAULT_MAX_RTT, metavar="SECONDS",
                                       help=f"a median ssh round trip at or above this is slow (default {DEFAULT_MAX_RTT})")
    sub.choices["down"].add_argument("--id", metavar="SANDBOX_ID", help="end a sandbox by its id, without a state file (see `list`)")
    both = sub.choices["install-claude"].add_mutually_exclusive_group()
    both.add_argument("--no-token", action="store_true", help="install without a login (the stand-in)")
    both.add_argument("--token-from-keychain", action="store_true", help="use the token `claude_token.py store` keeps in the Keychain (no prompt)")
    return p


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    if hasattr(a, "state"):
        a.state = os.path.expanduser(a.state)
    try:
        return {"up": cmd_up, "status": cmd_status, "down": cmd_down, "install-claude": cmd_install_claude, "list": cmd_list}[a.cmd](a)
    except MachineToolError as e:
        print(f"modal_machine.py stopped: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("modal_machine.py stopped (interrupted); what `up` had made was cleaned up where it could be.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
