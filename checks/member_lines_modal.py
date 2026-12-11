"""Prove the three Terminal lines in docs/try-as-member.md on Modal, in one container, as a plain user with a throwaway HOME.

    /opt/miniconda3/bin/modal run checks/member_lines_modal.py --out PATH

The container is Linux, so it cannot be a Mac: install.sh stops at its Mac check, and osascript and open are stubs that print
their arguments. What it does show, for real: line (a) reads the build record and the newest main sha and takes the right branch
(the checkout, or the curl install when no app is there); with `uname` and `sw_vers` stubbed as a Mac, the same install.sh
moves the old checkout to that sha and does a clean clone for the no-app case (stopped after step 3, before the build);
line (b) run under a pseudo-terminal through every prompt, with a software passkey posted to the page server; line (c) with a
landing that touches only src/ (quit, checkout, stop, start) and one that touches desktop/ (the "paste line (a) again" line).
The remote GitHub repo is read only; for (c) the clone's origin is pointed at a local bare repo so a commit can land.

Nothing at module top level depends on the local machine beyond this file's own location (as in modal_tests.py); the shas
are resolved in `main` and passed in.
"""
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parent.parent
NODE_VERSION = "22.23.5"
NODE_SHA256 = "c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1"
REPO_IN_BOX = "/home/tester/repo"

app = modal.App("relate-member-lines")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof", "python3", "zsh")
    .run_commands(
        f"curl -fsSL https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz -o /tmp/node.tar.gz",
        f'echo "{NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c -',
        "tar -xzf /tmp/node.tar.gz -C /usr/local --strip-components=1 --no-same-owner && rm /tmp/node.tar.gz && node --version",
    )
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

GITHUB = "https://github.com/youjonathan/relate-hackathon.git"
PASSPHRASE = "throwaway-test-passphrase"   # a test value for a key that only exists in this container
PORT = 8780

# the three lines, exactly as docs/try-as-member.md gives them
LINE_A = (
    """S=$(git ls-remote https://github.com/youjonathan/relate-hackathon.git refs/heads/main | cut -f1); """
    """A=$(ls -d /Applications/All-Nighter.app ~/Applications/All-Nighter.app 2>/dev/null | head -1); """
    """R=$(sed -n 's/.*"repo": *"\\([^"]*\\)".*/\\1/p' "$A/Contents/Resources/build-info.json" 2>/dev/null); """
    """osascript -e 'quit app "All-Nighter"' 2>/dev/null; """
    """if [ -n "$R" ]; then bash "$R/install.sh" --release "$S"; """
    """else curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash -s -- --release "$S"; fi"""
)
READ_R = (
    """A=$(ls -d /Applications/All-Nighter.app ~/Applications/All-Nighter.app 2>/dev/null | head -1); """
    """R=$(sed -n 's/.*"repo": *"\\([^"]*\\)".*/\\1/p' "$A/Contents/Resources/build-info.json" 2>/dev/null); """
)
GUARD = """[ -n "$R" ] || { echo "No All-Nighter app found: paste line (a) first."; false; } && """
START_ARGS = """--port 8780 --key ~/.config/all-nighter-member-test/owner.key --person jonathan"""
LINE_B = READ_R + GUARD + """cd ~/"All-Nighter Clipboard" && "$R/start" """ + START_ARGS
LINE_C = (
    READ_R
    + """O=$(sed -n 's/.*"commit": *"\\([^"]*\\)".*/\\1/p' "$A/Contents/Resources/build-info.json" 2>/dev/null); """
    + GUARD
    + """git -C "$R" fetch -q origin && """
    """if git -C "$R" diff --quiet "$O" origin/main -- desktop setup requirements.txt pyproject.toml install.sh src/gatekeeper/name.py; then """
    """osascript -e 'quit app "All-Nighter"' 2>/dev/null; git -C "$R" checkout -q --detach origin/main && """
    """cd ~/"All-Nighter Clipboard" && { "$R/start" --stop; "$R/start" """ + START_ARGS + """ --no-open && open -a All-Nighter; }; """
    """else echo "The app itself changed: paste line (a) again."; fi"""
)


class Out:
    def __init__(self):
        self.parts = []

    def __call__(self, text=""):
        self.parts.append(text)
        print(text, flush=True)


def run_pty(out, line, env, cwd, replies, label, timeout=420):
    """`zsh -c LINE` under a pseudo-terminal, as a person's Terminal (zsh is the Mac's shell). `replies` is a list of
    (text to wait for, what to do: a string to type, or a function to call). Whatever the run prints is shown; typed
    passphrases are not echoed by the program."""
    import pty
    out(f"\n$ {line}\n   [{label}; run under a pseudo-terminal in zsh]")
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.chdir(cwd)
            os.execve("/usr/bin/zsh", ["zsh", "-c", line], env)
        finally:
            os._exit(127)
    seen, mark, eof, end = "", 0, False, time.monotonic() + timeout
    while time.monotonic() < end and not eof:
        ready, _, _ = select.select([fd], [], [], 0.3)
        if ready:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                chunk = b""
            if not chunk:
                eof = True
            else:
                seen += chunk.decode("utf-8", "replace").replace("\r", "")
        hits = [(seen.find(t, mark), t, act) for t, act in replies if seen.find(t, mark) >= 0]
        if hits:
            at, t, act = min(hits, key=lambda h: h[0])
            mark = at + len(t)
            if callable(act):
                out(f"   [driver: {act.__doc__ or act.__name__}]")
                act()
            else:
                os.write(fd, (act + "\n").encode())
    code = None
    if eof:
        for _ in range(100):
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                code = os.waitstatus_to_exitcode(status)
                break
            time.sleep(0.1)
    else:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
        out("   [driver: timed out, killed the line's own process]")
    try:
        os.close(fd)
    except OSError:
        pass
    shown = seen.replace(PASSPHRASE, "<test passphrase>")
    out(shown.rstrip())
    out(f"   [exit status {code}]")
    return code, seen


def sh(out, line, env, cwd="/", show_cmd=None, timeout=900):
    out(f"\n$ {show_cmd or line}")
    r = subprocess.run(["zsh", "-c", line], env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    text = (r.stdout + r.stderr).rstrip()
    out(text if text else "(no output)")
    out(f"   [exit status {r.returncode}]")
    return r.returncode, r.stdout + r.stderr


def work(out, s_sha, old_sha):
    home = Path("/home/tester/fakehome")
    home.mkdir(exist_ok=True)
    bin_dir = home / "bin"
    mac_bin = home / "macbin"
    bin_dir.mkdir()
    mac_bin.mkdir()
    for name, body in (("osascript", 'echo "[stub osascript] $*"'), ("open", 'echo "[stub open] $*"')):
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o755)
    # a pretend Mac, only for the variants that stop after step 3: uname says Darwin, sw_vers says 14.0
    (mac_bin / "uname").write_text('#!/bin/sh\ncase "$1" in -s) echo Darwin;; *) exec /usr/bin/uname "$@";; esac\n')
    (mac_bin / "sw_vers").write_text('#!/bin/sh\necho 14.0\n')
    (mac_bin / "xcode-select").write_text('#!/bin/sh\nexit 0\n')
    for p in mac_bin.iterdir():
        p.chmod(0o755)
    base_path = f"{bin_dir}:/usr/local/bin:/usr/bin:/bin"
    env = {"HOME": str(home), "USER": "tester", "PATH": base_path, "DO_NOT_TRACK": "1", "TERM": "xterm",
           "LANG": "C.UTF-8", "GIT_TERMINAL_PROMPT": "0"}
    mac_env = {**env, "PATH": f"{mac_bin}:{base_path}"}
    sh(out, "git config --global user.name tester; git config --global user.email tester@example.com; uname -srm; zsh --version", env)

    out(f"\n===== inputs: newest main sha S = {s_sha}\n=====         older commit (origin/main~5) = {old_sha}")

    # ---------------- (a) with an app present, its checkout at an older commit
    out("\n\n########## LINE (a), part 1: an app is installed, its checkout is at an older commit ##########")
    old = home / "oldclone"
    sh(out, f"git clone -q {GITHUB} {old} && git -C {old} checkout -q --detach {old_sha} && git -C {old} rev-parse HEAD", env)
    res = home / "Applications" / "All-Nighter.app" / "Contents" / "Resources"
    res.mkdir(parents=True)
    (res / "build-info.json").write_text(json.dumps(
        {"name": "all-nighter", "displayName": "All-Nighter", "version": "0.0.0", "repo": str(old), "commit": old_sha}, indent=2) + "\n")
    sh(out, f"cat {res / 'build-info.json'}", env)
    out("\n-- reading the record, as the line does:")
    sh(out, READ_R + 'echo "A=$A"; echo "R=$R"', env)
    out("\n-- line (a) verbatim. On Linux install.sh stops at its Mac check (step 1); the line must still have chosen the checkout's install.sh and passed the newest sha:")
    sh(out, LINE_A, env, show_cmd=LINE_A)
    sh(out, f"git -C {old} rev-parse HEAD; echo 'S (newest main) = {s_sha}'", env)
    out("   (the checkout has not moved: step 1 is the Mac check, step 3 moves it. The next command shows step 3.)")
    out("\n-- install.sh from that checkout, --dry, as the line would call it:")
    sh(out, f'{READ_R} bash "$R/install.sh" --release {s_sha} --dry', env)
    out("\n-- the same install.sh from that checkout on a pretend Mac (uname and sw_vers stubbed), stopped after step 3 (before uv, setup and the build):")
    sh(out, f'{READ_R} bash "$R/install.sh" --release {s_sha} --stop-after 3', mac_env)
    sh(out, f"git -C {old} rev-parse HEAD; test \"$(git -C {old} rev-parse HEAD)\" = {s_sha} && echo 'HEAD == newest main: yes'", env)
    out("\n-- a checkout with a change of the person's own is refused, as the docs say:")
    sh(out, f"git -C {old} checkout -q --detach {old_sha} && echo x >> {old}/README.md && cd /tmp && bash {old}/install.sh --release {s_sha} --stop-after 3; git -C {old} checkout -q -- README.md", mac_env)

    # ---------------- (a) with no app
    out("\n\n########## LINE (a), part 2: no app installed, RELATE_DIR unset ##########")
    shutil.rmtree(home / "Applications")
    sh(out, "ls -d /Applications/All-Nighter.app ~/Applications/All-Nighter.app; echo RELATE_DIR=${RELATE_DIR-unset}", env)
    out("\n-- line (a) verbatim, no app: R is empty, so it takes the curl branch (stops at the Mac check on Linux):")
    sh(out, LINE_A, env, show_cmd=LINE_A)
    out("\n-- the same curl branch on a pretend Mac, with --stop-after 3 added (clones into ~/All-Nighter, detaches at S):")
    sh(out, f'curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash -s -- --release {s_sha} --stop-after 3', mac_env)
    kit = home / "All-Nighter"
    sh(out, f"git -C {kit} rev-parse HEAD; test \"$(git -C {kit} rev-parse HEAD)\" = {s_sha} && echo 'HEAD == newest main: yes'", env)

    # ---------------- (b)
    out("\n\n########## LINE (b) ##########")
    # the kit the app would run from: this clone (the app's build record points at it)
    res.mkdir(parents=True)
    (res / "build-info.json").write_text(json.dumps(
        {"name": "all-nighter", "displayName": "All-Nighter", "version": "0.0.0", "repo": str(kit), "commit": s_sha}, indent=2) + "\n")
    sh(out, "./setup </dev/null 2>&1 | tail -8", env, cwd=str(kit), timeout=1200)
    clip = home / "All-Nighter Clipboard"
    sh(out, f'cd {kit} && PYTHONPATH=src .venv/bin/python -m gatekeeper.judgepath make "{clip}" | head -c 700', env)
    sh(out, f'cd "{clip}" && git log --oneline | head -3; git remote -v | wc -l; ls -a; ls ~/.local/share/relate-hackathon/', env)
    sys.path.insert(0, str(kit / "src"))
    from gatekeeper import passkeys
    import http.client
    passkey = passkeys.SoftwarePasskey()

    def admit():
        """posts a software passkey to the page server, as the page does when you press Make a passkey"""
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60)
        body = json.dumps({"name": "jonathan", "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
                           "credential": passkeys.b64u_encode(passkey.credential_id),
                           "origin": f"http://localhost:{PORT}"}).encode()
        c.putrequest("POST", "/api/admission", skip_host=True)
        c.putheader("Host", f"localhost:{PORT}")
        c.putheader("Origin", f"http://localhost:{PORT}")
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(body)))
        c.endheaders()
        c.send(body)
        r = c.getresponse()
        r.read()
        c.close()

    replies = [("New passphrase for the owner key:", PASSPHRASE), ("Same passphrase again:", PASSPHRASE),
               ("Carry on anyway? (yes/no)", "yes"), ("Waiting for it.", admit),
               ("Does the page show the same fingerprint? (yes/no)", "yes"),
               ("Owner key passphrase", PASSPHRASE),
               ("Install the hooks for Codex too", "no"), ("Install the plugin for OpenCode too", "no"),
               ("sentences to", "yes")]
    out("\n-- before: nothing in the key folder, no home for the Clipboard folder yet")
    sh(out, "ls -la ~/.config/all-nighter-member-test 2>&1 | head -3; ls ~/.local/share/relate-hackathon/", env)
    run_pty(out, LINE_B, env, str(home), replies, "first run, answers: passphrase x2, passkey posted, yes, passphrase, no/no, yes to the sentences")
    out("\n-- what was written (names only, no key contents):")
    sh(out, "find ~/.config/all-nighter-member-test -ls | sed 's/^ *[0-9]* *[0-9]* *//'", env)
    sh(out, "cd ~/.local/share/relate-hackathon && find . -maxdepth 3 -not -path '*/copy/*/*' | sort | head -60", env)
    sh(out, f'cd "{clip}" && git status --short | head -20; echo "--- .git/info/exclude:"; cat .git/info/exclude; echo "--- .git/relate-kit.env:"; sed "s/=.*/=<...>/" .git/relate-kit.env; echo "--- .claude:"; find .claude -type f | sort; echo "--- CLAUDE.md:"; cat CLAUDE.md', env)
    sh(out, "cat ~/.local/share/relate-hackathon/All-Nighter-Clipboard-*/start.json", env)
    sh(out, "curl -s -o /dev/null -w 'page server on localhost:8780 answers: %{http_code}\\n' --max-time 10 http://localhost:8780/", env)

    # ---------------- (c)
    out("\n\n########## LINE (c) ##########")
    bare = home / "remote.git"
    work_clone = home / "workclone"
    sh(out, f"git clone -q --bare {kit} {bare} && git -C {kit} remote set-url origin file://{bare} && git -C {kit} fetch -q origin && git clone -q file://{bare} {work_clone} && git -C {work_clone} rev-parse --abbrev-ref HEAD", env)
    sh(out, f"git -C {kit} rev-parse HEAD; git -C {kit} rev-parse origin/main", env)

    def land(subdir, name, message):
        sh(out, f"cd {work_clone} && mkdir -p {subdir} && echo probe > {subdir}/{name} && git add {subdir}/{name} && git commit -q -m '{message}' && git push -q origin HEAD:main && git rev-parse HEAD", env)

    cc_replies = [("Put these kinds in force in this copy? (yes/no)", "yes"), ("Owner key passphrase", PASSPHRASE),
                  ("Carry on anyway? (yes/no)", "yes")]
    out("\n-- landing 1: a commit that touches only src/")
    land("src/gatekeeper", "member_lines_probe.txt", "probe: src only")
    code, _ = run_pty(out, LINE_C, env, str(home), cc_replies, "line (c), src-only landing")
    sh(out, f"git -C {kit} rev-parse HEAD; git -C {kit} rev-parse origin/main; git -C {kit} diff --stat HEAD origin/main | tail -1; curl -s -o /dev/null -w 'page server answers: %{{http_code}}\\n' --max-time 10 http://localhost:8780/; ps -eo pid,etime,args | grep -E 'gatekeeper|relate' | grep -v grep | cut -c1-150", env)
    out("\n-- landing 2: a commit that touches desktop/")
    land("desktop", "member_lines_probe.txt", "probe: desktop")
    run_pty(out, LINE_C, env, str(home), cc_replies, "line (c), desktop landing")
    sh(out, f"git -C {kit} rev-parse HEAD; git -C {kit} rev-parse origin/main", env)
    out("\n-- landing 3: a commit that touches requirements.txt")
    sh(out, f"cd {work_clone} && git pull -q origin main && echo '# probe' >> requirements.txt && git commit -q -am 'probe: requirements' && git push -q origin HEAD:main", env)
    run_pty(out, LINE_C, env, str(home), cc_replies, "line (c), requirements landing")
    out("\n-- stop what the lines started, by their own stop command")
    sh(out, f'cd "{clip}" && {kit}/start --stop', env)


def work_c(out, s_sha, old_sha):
    """The second round: only lines (b) and (c), with the guard, the killed-server case and the no-app case."""
    home = Path("/home/tester/fakehome")
    home.mkdir(exist_ok=True)
    bin_dir, mac_bin = home / "bin", home / "macbin"
    bin_dir.mkdir()
    mac_bin.mkdir()
    for name, body in (("osascript", 'echo "[stub osascript] $*"'), ("open", 'echo "[stub open] $*"')):
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o755)
    (mac_bin / "uname").write_text('#!/bin/sh\ncase "$1" in -s) echo Darwin;; *) exec /usr/bin/uname "$@";; esac\n')
    (mac_bin / "sw_vers").write_text('#!/bin/sh\necho 14.0\n')
    (mac_bin / "xcode-select").write_text('#!/bin/sh\nexit 0\n')
    for p in mac_bin.iterdir():
        p.chmod(0o755)
    base_path = f"{bin_dir}:/usr/local/bin:/usr/bin:/bin"
    env = {"HOME": str(home), "USER": "tester", "PATH": base_path, "DO_NOT_TRACK": "1", "TERM": "xterm",
           "LANG": "C.UTF-8", "GIT_TERMINAL_PROMPT": "0"}
    mac_env = {**env, "PATH": f"{mac_bin}:{base_path}"}
    sh(out, "git config --global user.name tester; git config --global user.email tester@example.com", env)
    out("\n\n########## ROUND 2 (after review): lines (b) and (c) with the guard, the killed-server case and the no-app case ##########")
    kit = home / "All-Nighter"
    sh(out, f"curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash -s -- --release {s_sha} --stop-after 3", mac_env)
    out("\n-- NO APP on the Mac: lines (b) and (c) run from a folder that is a git repo (the kit), to show nothing acts on it")
    for line in (LINE_B, LINE_C):
        sh(out, line, env, cwd=str(kit), show_cmd=line)
    sh(out, f"git -C {kit} status --short | wc -l; git -C {kit} rev-parse HEAD", env)
    res = home / "Applications" / "All-Nighter.app" / "Contents" / "Resources"
    res.mkdir(parents=True)
    (res / "build-info.json").write_text(json.dumps(
        {"name": "all-nighter", "displayName": "All-Nighter", "version": "0.0.0", "repo": str(kit), "commit": s_sha}, indent=2) + "\n")
    sh(out, "./setup </dev/null 2>&1 | tail -3", env, cwd=str(kit), timeout=1200)
    clip = home / "All-Nighter Clipboard"
    sh(out, f'cd {kit} && PYTHONPATH=src .venv/bin/python -m gatekeeper.judgepath make "{clip}" | head -c 80', env)
    sys.path.insert(0, str(kit / "src"))
    from gatekeeper import passkeys
    import http.client
    passkey = passkeys.SoftwarePasskey()

    def admit():
        """posts a software passkey to the page server"""
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60)
        body = json.dumps({"name": "jonathan", "passkey": passkeys.b64u_encode(passkey.public_key_spki_der),
                           "credential": passkeys.b64u_encode(passkey.credential_id),
                           "origin": f"http://localhost:{PORT}"}).encode()
        c.putrequest("POST", "/api/admission", skip_host=True)
        c.putheader("Host", f"localhost:{PORT}")
        c.putheader("Origin", f"http://localhost:{PORT}")
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", str(len(body)))
        c.endheaders()
        c.send(body)
        c.getresponse().read()
        c.close()

    replies = [("New passphrase for the owner key:", PASSPHRASE), ("Same passphrase again:", PASSPHRASE),
               ("Waiting for it.", admit), ("Does the page show the same fingerprint? (yes/no)", "yes"),
               ("Owner key passphrase", PASSPHRASE), ("sentences to /", "yes")]
    out("\n-- line (b), first run, with the guard in place")
    run_pty(out, LINE_B, env, str(home), replies, "line (b)")
    bare, work_clone = home / "remote.git", home / "workclone"
    sh(out, f"git clone -q --bare {kit} {bare} && git -C {kit} remote set-url origin file://{bare} && git -C {kit} fetch -q origin && git clone -q file://{bare} {work_clone}", env)
    cc_replies = [("Put these kinds in force in this copy? (yes/no)", "yes"), ("Owner key passphrase", PASSPHRASE)]

    def land(subdir, name, message):
        sh(out, f"cd {work_clone} && mkdir -p {subdir} && echo probe > {subdir}/{name} && git add {subdir}/{name} && git commit -q -m '{message}' && git push -q origin HEAD:main && git rev-parse HEAD", env)

    def kill_servers():
        ps = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout
        pids = [int(l.split()[0]) for l in ps.splitlines()[1:] if "All-Nighter-Clipboard-" in l and "ps -eo" not in l and "run_pty" not in l]
        for pid in pids:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
        time.sleep(1)
        return pids

    out("\n-- landing 1: src only; line (c) as the review wants it (commit read from the build record)")
    land("src/gatekeeper", "member_lines_probe.txt", "probe: src only")
    run_pty(out, LINE_C, env, str(home), cc_replies, "line (c), src-only landing")
    sh(out, f"git -C {kit} rev-parse HEAD; git -C {kit} rev-parse origin/main; curl -s -o /dev/null -w 'page server answers: %{{http_code}}\\n' --max-time 10 http://localhost:8780/", env)
    out("\n-- SIMULATED MAC RESTART: the page server, up and relate are killed (by process id); their files still say 'up'")
    pids = kill_servers()
    out(f"   [driver: killed process ids {pids}]")
    sh(out, "curl -s -o /dev/null -w 'page server answers: %{http_code}\\n' --max-time 5 http://localhost:8780/; cd ~/'All-Nighter Clipboard' && " + f"{kit}/start --stop; echo 'start --stop exit status:' $?", env)
    land("src/gatekeeper", "member_lines_probe2.txt", "probe: src only again")
    run_pty(out, LINE_C, env, str(home), cc_replies, "line (c) after the restart, src-only landing")
    sh(out, "curl -s -o /dev/null -w 'page server answers: %{http_code}\\n' --max-time 10 http://localhost:8780/", env)
    out("\n-- HALF-FINISHED LINE (a): the checkout has moved (here: installed record says S, checkout is at the newest main) and a landing touches desktop/; the record's commit is the old one, so line (c) says to paste (a)")
    land("desktop", "member_lines_probe.txt", "probe: desktop")
    run_pty(out, LINE_C, env, str(home), cc_replies, "line (c), desktop landing")
    land("src/gatekeeper", "name.py", "probe: name.py")
    out("-- (the install.sh and name.py paths are in the list the line checks)")
    sh(out, f"cd {kit} && git diff --quiet {s_sha} origin/main -- install.sh src/gatekeeper/name.py; echo 'diff --quiet exit (1 means: paste line (a) again):' $?", env)
    out("\n-- stop what the lines started")
    sh(out, f'cd "{clip}" && {kit}/start --stop', env)


@app.function(image=image, cpu=2, memory=4096, timeout=2400, retries=0)
def run(s_sha, old_sha, round2=False):
    import pwd
    out = Out()
    shutil.copytree("/stage", REPO_IN_BOX, symlinks=True, dirs_exist_ok=True)
    os.chmod("/tmp", 0o1777)
    user = pwd.getpwnam("tester")
    os.makedirs("/home/tester/fakehome", exist_ok=True)
    for root_dir in ("/home/tester/fakehome", REPO_IN_BOX):
        for dirpath, dirs, names in os.walk(root_dir):
            for n in dirs + names:
                os.chown(os.path.join(dirpath, n), user.pw_uid, user.pw_gid, follow_symlinks=False)
        os.chown(root_dir, user.pw_uid, user.pw_gid)
    rfd, wfd = os.pipe()
    pid = os.fork()
    if pid == 0:   # the child is the plain user from here on
        os.close(rfd)
        try:
            os.setgid(user.pw_gid)
            os.setuid(user.pw_uid)
            sys.path[:] = [p for p in sys.path if not p.startswith("/pkg")]
            os.environ.pop("PYTHONPATH", None)
            w = os.fdopen(wfd, "w")

            class Tee(Out):
                def __call__(self, text=""):
                    super().__call__(text)
                    w.write(text + "\n")
                    w.flush()

            try:
                (work_c if round2 else work)(Tee(), s_sha, old_sha)
            except BaseException as e:   # shown, never hidden
                import traceback
                w.write("\nDRIVER FAILED:\n" + traceback.format_exc() + "\n")
                w.flush()
        finally:
            os._exit(0)
    os.close(wfd)
    chunks = []
    with os.fdopen(rfd) as r:
        for line in r:
            chunks.append(line)
    os.waitpid(pid, 0)
    return "".join(chunks)


@app.local_entrypoint()
def main(out: str, round2: bool = False):
    def git(*a):
        return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()
    s_sha = git("rev-parse", "origin/main")
    old_sha = git("rev-parse", "origin/main~5")
    text = run.remote(s_sha, old_sha, round2)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a" if round2 else "w") as f:
        f.write("\n\n=========== ROUND 2 (after review) ===========\n" + text if round2 else text)
    print(f"\nFULL OUTPUT SAVED: {out} ({len(text.splitlines())} lines)")
