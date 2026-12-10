#!/usr/bin/env python3
"""Keep two machines' shared folders in step (see README.md next to this file).

Standard library only, plus the system `rsync` and `ssh`. Nothing that travels is trusted: every copy
re-checks every record and slip it receives. Only file names, sizes and times are ever logged.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

COPY_NAME = re.compile(r"[a-z][a-z0-9-]{0,63}")
JSONL = re.compile(r"([a-z][a-z0-9-]{0,63})\.jsonl")
SLIP = re.compile(r"[a-z][a-z0-9-]{0,63}\.v[0-9]+\.[0-9a-f]+\.toml(?:\.sig)?")
JOIN = re.compile(r"([a-z][a-z0-9-]{0,63})\.json")
# invites/<login>.<16 hex>.json: a GitHub login (1 to 39 lowercase letters, digits, single hyphens), then the invite's own 16 hex
INVITE = re.compile(r"(?=[a-z0-9-]{1,39}\.)[a-z0-9]+(?:-[a-z0-9]+)*\.[0-9a-f]{16}\.json")
FORBIDDEN = ("copy.toml", "keys", "start.json")
HASH_LIMIT = 1_000_000  # slips and joins are small; bigger ones are not hashed (and so never compared)
CLOCK_EVERY = 30.0

# One listing routine for both sides: run here in local mode, and through `python3 -` on the remote machine.
# Prints one JSON object: whether the path is a folder, which forbidden names it holds, and the files that
# match the four patterns (regular files only, never through a link): name -> [size, mtime, sha256 or null].
LISTING = r'''
import hashlib, json, os, re, stat, sys
root = sys.argv[1]
jsonl = re.compile(%r); slip = re.compile(%r); join = re.compile(%r); invite = re.compile(%r)
out = {"isdir": os.path.isdir(root), "forbidden": [], "files": {}}
if out["isdir"]:
    out["forbidden"] = [n for n in %r if os.path.lexists(os.path.join(root, n))]
    for sub, pat in (("", jsonl), ("slips", slip), ("joins", join), ("invites", invite)):
        d = os.path.join(root, sub)
        try:
            if stat.S_ISLNK(os.lstat(d).st_mode) or not os.path.isdir(d):
                continue
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if not pat.fullmatch(n):
                continue
            p = os.path.join(d, n)
            try:
                st = os.lstat(p)
                if not stat.S_ISREG(st.st_mode):
                    continue
                sha = None
                if sub and st.st_size <= %d:
                    with open(p, "rb") as f:
                        sha = hashlib.sha256(f.read()).hexdigest()
                out["files"][(sub + "/" if sub else "") + n] = [st.st_size, st.st_mtime, sha]
            except OSError:
                continue
print(json.dumps(out))
''' % (JSONL.pattern, SLIP.pattern, JOIN.pattern, INVITE.pattern, FORBIDDEN, HASH_LIMIT)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Logger:
    def __init__(self, path):
        self.f = open(path, "a", buffering=1) if path else sys.stderr

    def line(self, **kw):
        self.f.write(json.dumps({"t": now_iso(), **kw}) + "\n")
        self.f.flush()


class Side:
    """One shared folder: a local path, or host:/path reached over ssh."""

    def __init__(self, spec, ssh_opts):
        self.spec = spec
        m = re.match(r"\A([^/:]+):(/.*)\Z", spec)
        self.remote = bool(m)
        if self.remote:
            self.host, self.path = m.group(1), m.group(2)
            if re.search(r"[\s\"'\\$`*?\[\]]", self.path):
                raise SystemExit("refused: a remote path may not hold spaces or shell characters")
        else:
            self.host, self.path = None, os.path.abspath(spec)
        self.ssh = ["ssh", *ssh_opts, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]

    def rsync_arg(self):
        return (f"{self.host}:{self.path}/" if self.remote else self.path.rstrip("/") + "/")

    def listing(self):
        if self.remote:
            r = subprocess.run([*self.ssh, self.host, "python3", "-", self.path], input=LISTING,
                               capture_output=True, text=True, timeout=60)
            if r.returncode != 0:
                raise RuntimeError(f"ssh listing failed ({r.returncode}): {r.stderr.strip().splitlines()[-1:] }")
            return json.loads(r.stdout)
        r = subprocess.run([sys.executable, "-I", "-c", LISTING, self.path], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        return json.loads(r.stdout)


def parse_args(argv):
    p = argparse.ArgumentParser(prog="bridge.py", description="Keep two shared folders in step.")
    p.add_argument("local")
    p.add_argument("remote")
    p.add_argument("--mine", required=True, help="comma-separated copies whose .jsonl lives on the local side")
    p.add_argument("--every", type=float, default=2.0)
    p.add_argument("--log")
    p.add_argument("--once", action="store_true")
    p.add_argument("--ssh-option", action="append", default=[], metavar="OPT")
    a = p.parse_args(argv)
    a.mine = [c for c in a.mine.split(",") if c]
    bad = [c for c in a.mine if not COPY_NAME.fullmatch(c)]
    if not a.mine or bad:
        p.error("--mine needs copy names (lowercase letters, digits, hyphens, starting with a letter)")
    if a.every <= 0:
        p.error("--every must be above 0")
    ssh_opts = []
    for o in a.ssh_option:
        ssh_opts += ["-o", o] if "=" in o and not o.startswith("-") else shlex.split(o)
    a.ssh_opts = ssh_opts
    return a


class Bridge:
    def __init__(self, args, log):
        self.args, self.log = args, log
        self.local = Side(args.local, [])
        self.far = Side(args.remote, args.ssh_opts)
        if self.local.remote:
            raise SystemExit("refused: LOCAL_SHARED must be a folder on this machine")
        self.mine = set(args.mine)
        self.warned = set()
        self.last_error = None
        self.offset = 0.0
        self.last_clock = None
        self.stop = threading.Event()

    def warn(self, key, msg):
        if key not in self.warned:
            self.warned.add(key)
            self.log.line(event="warning", warning=msg)

    def check_start(self):
        for side in (self.local, self.far):
            try:
                lst = side.listing()
            except Exception as e:
                raise SystemExit(f"refused: cannot read {side.spec}: {e}")
            if not lst["isdir"]:
                raise SystemExit(f"refused: {side.spec} is not a folder")
            if lst["forbidden"]:
                raise SystemExit(f"refused: {side.spec} holds {', '.join(lst['forbidden'])}: that is a copy or a home, not a shared folder")

    # ---- clocks
    def clock(self):
        if not self.far.remote:
            self.log.line(event="clock", offset_s=0.0, rtt_s=0.0, note="local folders: same clock, offset 0")
            return
        t0 = time.time()
        r = subprocess.run([*self.far.ssh, self.far.host, "python3", "-c", "'import time;print(time.time())'"],
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        t1 = time.time()
        if r.returncode != 0:
            raise RuntimeError("clock reading failed")
        remote_t = float(r.stdout.strip().splitlines()[-1])
        self.offset = remote_t - (t0 + t1) / 2
        self.log.line(event="clock", offset_s=round(self.offset, 4), rtt_s=round(t1 - t0, 4))

    # ---- one round
    @staticmethod
    def differs(name, src, dst):
        if name.startswith("joins/") and src[2] and dst[2]:
            return src[2] != dst[2]  # a request is compared by its bytes
        return src[0] != dst[0] or int(src[1]) != int(dst[1])

    def plan(self, loc, far):
        """Return (to_push, to_pull): relative names to copy local->remote and remote->local."""
        lf, rf = loc["files"], far["files"]
        push, pull = [], []
        for name in sorted(set(lf) | set(rf)):
            a, b = lf.get(name), rf.get(name)
            if "/" not in name or name.startswith("joins/"):  # <copy>.jsonl and joins/<copy>.json: only from the side the copy lives on
                m = JSONL.fullmatch(name) or JOIN.fullmatch(name.split("/", 1)[1])
                owner_local = m.group(1) in self.mine
                src, dst, out = (a, b, push) if owner_local else (b, a, pull)
                if src and (not dst or self.differs(name, src, dst)):
                    out.append(name)
            elif name.startswith(("slips/", "invites/")):  # add-only, both ways
                if a and not b:
                    push.append(name)
                elif b and not a:
                    pull.append(name)
                elif a[2] != b[2]:
                    self.warn(("add-only", name), f"{name} differs between the two sides; left as it is")
        return push, pull

    def local_copy(self, src_root, dst_root, names):
        total = 0
        for n in names:
            src, dst = os.path.join(src_root, n), os.path.join(dst_root, n)
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as fin:
                st = os.fstat(fin.fileno())
                if not os.path.isfile(src) or (st.st_mode & 0o170000) != 0o100000:
                    continue
                d = os.path.dirname(dst)
                if os.path.islink(d):
                    self.warn(("link", d), f"{os.path.relpath(d, dst_root)} is a link; not written")
                    continue
                os.makedirs(d, exist_ok=True)
                tmp = os.path.join(d, f".bridge-{os.getpid()}-{os.path.basename(dst)}.tmp")
                with open(tmp, "wb") as fout:
                    shutil.copyfileobj(fin, fout)
                os.utime(tmp, (st.st_atime, st.st_mtime))
                os.replace(tmp, dst)
                total += st.st_size
        return total

    def rsync(self, src, dst, names):
        if not shutil.which("rsync"):
            raise RuntimeError("rsync is not installed here (not found on the PATH); nothing copied")
        # the name list lives in the system temp folder, never in a shared folder
        with tempfile.NamedTemporaryFile("w", delete=False, prefix="bridge-files-") as f:
            f.write("\n".join(names) + "\n")
            listfile = f.name
        try:
            cmd = ["rsync", "-t", f"--files-from={listfile}", "-e", shlex.join(self.far.ssh), src.rsync_arg(), dst.rsync_arg()]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            if r.returncode != 0:
                raise RuntimeError(f"rsync failed ({r.returncode}): {r.stderr.strip().splitlines()[-1:]}")
        finally:
            os.unlink(listfile)

    def transfer(self, src, dst, names, sizes):
        if not names:
            return 0
        if not src.remote and not dst.remote:
            return self.local_copy(src.path, dst.path, names)
        self.rsync(src, dst, names)
        return sum(sizes[n] for n in names)

    def round(self):
        t0 = time.time()
        try:
            if self.far.remote and (self.last_clock is None or t0 - self.last_clock >= CLOCK_EVERY):
                self.last_clock = t0
                self.clock()
            elif not self.far.remote and self.last_clock is None:
                self.last_clock = t0
                self.clock()
            loc, far = self.local.listing(), self.far.listing()
            if not loc["isdir"] or not far["isdir"]:
                raise RuntimeError("a shared folder is gone; nothing copied")
            if loc["forbidden"] or far["forbidden"]:
                raise RuntimeError("a side now holds copy.toml, keys or start.json; nothing copied")
            push, pull = self.plan(loc, far)
            lsz = {n: v[0] for n, v in loc["files"].items()}
            rsz = {n: v[0] for n, v in far["files"].items()}
            # slips go first, both ways, so a copy has a newer slip before the records written under it
            is_slip = lambda n: n.startswith("slips/")
            nbytes = self.transfer(self.local, self.far, [n for n in push if is_slip(n)], lsz)
            nbytes += self.transfer(self.far, self.local, [n for n in pull if is_slip(n)], rsz)
            nbytes += self.transfer(self.local, self.far, [n for n in push if not is_slip(n)], lsz)
            nbytes += self.transfer(self.far, self.local, [n for n in pull if not is_slip(n)], rsz)
            self.log.line(event="round", pulled=len(pull), pushed=len(push), bytes=nbytes,
                          seconds=round(time.time() - t0, 3))
            return True
        except Exception as e:
            self.last_error = f"round failed: {type(e).__name__}: {str(e)[:200]}"
            self.log.line(event="warning", warning=self.last_error,
                          seconds=round(time.time() - t0, 3))
            return False


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    log = Logger(args.log)
    bridge = Bridge(args, log)
    bridge.check_start()
    print(f"pid {os.getpid()}", flush=True)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: bridge.stop.set())
    if args.once:
        if bridge.round():
            return 0
        print(f"bridge.py: {bridge.last_error}", file=sys.stderr)
        return 1
    while not bridge.stop.is_set():
        bridge.round()
        bridge.stop.wait(args.every)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
            sys.exit(1)
        raise
