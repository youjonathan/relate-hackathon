#!/usr/bin/env python3
"""Keep two machines' shared folders in step (see README.md next to this file).

Standard library only, plus the system `rsync` and `ssh` (or `git`, in git mode). Nothing that travels is trusted: every copy
re-checks every record and slip it receives. Only file names, sizes and times are ever logged.
"""
import argparse
import contextlib
import datetime
import errno
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

COPY_NAME = re.compile(r"[a-z][a-z0-9-]{0,63}")
JSONL = re.compile(r"([a-z][a-z0-9-]{0,63})\.jsonl")
SLIP = re.compile(r"[a-z][a-z0-9-]{0,63}\.v[0-9]+\.[0-9a-f]+\.toml(?:\.sig)?")
JOIN = re.compile(r"([a-z][a-z0-9-]{0,63})\.json")
# invites/<login>.<16 hex>.json: a GitHub login (1 to 39 lowercase letters, digits, single hyphens), then the invite's own 16 hex
INVITE = re.compile(r"(?=[a-z0-9-]{1,39}\.)[a-z0-9]+(?:-[a-z0-9]+)*\.[0-9a-f]{16}\.json")
# pictures/<sha256 hex of the file's bytes>.<png|jpg>: the name is the check, so a file whose bytes do not hash to its name is not carried
PICTURE = re.compile(r"[0-9a-f]{64}\.(?:png|jpg)")
MAX_PICTURE = 5 * 1024 * 1024  # a picture over this is not carried
FORBIDDEN = ("copy.toml", "keys", "start.json")
HASH_LIMIT = 1_000_000  # slips and joins are small; bigger ones are not hashed (and so never compared)
CLOCK_EVERY = 30.0
HOME_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
try:
    from gatekeeper.name import DISPLAY_NAME   # the kit's own name (start and join put the kit's src/ on the path)
except ImportError:
    DISPLAY_NAME = "All-Nighter"
# git's answer when it was given no credential (the app's kept GitHub permission is gone: the helper answered nothing)
NO_CREDENTIAL = re.compile(r"could not read (?:username|password)|terminal prompts disabled|authentication failed|told us to quit", re.I)
# Windows differences, kept here because this file runs outside the package and imports only the standard library
# (the same rules as `gatekeeper/oscompat.py`): no O_NONBLOCK or O_NOFOLLOW there (a link is refused before the open), files
# opened by `os.open` are text unless O_BINARY is given, and a rename onto a file another program has open fails for a moment.
_IS_WINDOWS = os.name == "nt"
_OPEN_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)


def _refuse_link(path):
    if _IS_WINDOWS and (os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path))):
        raise OSError(errno.ELOOP, "refusing to follow a link", str(path))


def _replace(src, dst):
    """`os.replace`; on Windows tried again for about 2 seconds while it raises PermissionError."""
    if not _IS_WINDOWS:
        os.replace(src, dst)
        return
    end = time.monotonic() + 2.0
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.05)


def _kit_python(root):
    """The kit's own Python inside `root`/.venv."""
    return os.path.join(root, ".venv", "Scripts" if _IS_WINDOWS else "bin", "python.exe" if _IS_WINDOWS else "python")


def strip_login(text):
    """An address or a setting's name without any login part (`//user:token@` becomes `//`), for every line the bridge writes. The login runs to the LAST `@` before the first `/`
    after `//`. The same rule as `strip_login` in `gatekeeper/start.py` (this file does not import it; keep the two the same)."""
    return re.sub(r"//[^/]*@", "//", text)


# stand-in words (picks page)
PERMISSION_GONE = (f"this laptop's GitHub permission is gone (signed out of {DISPLAY_NAME}?): sign in again in {DISPLAY_NAME}; "
                   "nothing was deleted, and work stays local and catches up once you have")
# stand-in words (picks page)
REWRITE_STOPPED = ("a git setting on this laptop ({setting}) would send {url} somewhere else, but the GitHub permission kept by "
                   f"{DISPLAY_NAME} works only with the https address: nothing is pushed or fetched until that rewrite is removed; "
                   "nothing was deleted, and work stays local and catches up once it is")
# stand-in words (picks page)
REWRITE_UNCHECKED = (f"this laptop's git settings could not be checked for an address rewrite, and the GitHub permission kept by "
                     f"{DISPLAY_NAME} works only with the https address: nothing is pushed or fetched until the check can run; "
                     "nothing was deleted, and work stays local and catches up once it can")
GIT_CONFIG_KEY = re.compile(r"(?i)core\.sshcommand|url\..+\.(?:push)?insteadof|credential\..+|http\..+")

# One listing routine for both sides: run here in local mode, and through `python3 -` on the remote machine.
# Prints one JSON object: whether the path is a folder, which forbidden names it holds, and the files that
# match the five patterns (regular files only, never through a link): name -> [size, mtime, sha256 or null].
# A pictures/ name that is not a regular file, is over the size cap or does not hash to its name is listed in "bad", not in "files".
LISTING = r'''
import hashlib, json, os, re, stat, sys
root = sys.argv[1]
jsonl = re.compile(%r); slip = re.compile(%r); join = re.compile(%r); invite = re.compile(%r)
picture = re.compile(%r)
out = {"isdir": os.path.isdir(root), "forbidden": [], "files": {}, "bad": []}
if out["isdir"]:
    out["forbidden"] = [n for n in %r if os.path.lexists(os.path.join(root, n))]
    for sub, pat in (("", jsonl), ("slips", slip), ("joins", join), ("invites", invite), ("pictures", picture)):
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
                if sub == "pictures":
                    if not stat.S_ISREG(st.st_mode) or st.st_size > %d:
                        out["bad"].append(sub + "/" + n)
                        continue
                    with open(p, "rb") as f:
                        sha = hashlib.sha256(f.read(%d + 1)).hexdigest()
                    if sha != n.split(".")[0]:
                        out["bad"].append(sub + "/" + n)
                        continue
                    out["files"][sub + "/" + n] = [st.st_size, st.st_mtime, sha]
                    continue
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
''' % (JSONL.pattern, SLIP.pattern, JOIN.pattern, INVITE.pattern, PICTURE.pattern, FORBIDDEN, MAX_PICTURE, MAX_PICTURE, HASH_LIMIT)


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
    p.add_argument("--every", type=float, default=None, help="seconds between rounds (default 2; 5 in git mode)")
    p.add_argument("--git-store", metavar="DIR", help="git mode: the bare repository this bridge keeps (no working folder)")
    p.add_argument("--home-id", metavar="ID", help="git mode: this home's random id, kept by the caller")
    p.add_argument("--owner-pub", metavar="PATH", help="git mode: the team's owner public key, to check slips with")
    p.add_argument("--git-config", action="append", default=[], metavar="KEY=VALUE",
                   help="git mode: a git setting applied to every git command (core.sshCommand, url.<base>.insteadOf, credential.*, http.*)")
    p.add_argument("--git-config-file", metavar="PATH",
                   help="git mode: the same settings as --git-config, one KEY=VALUE per line, in a file of mode 0600 (nothing shows on the command line)")
    p.add_argument("--python", metavar="PATH", help="git mode: the Python that runs the slip check (default: the kit's .venv)")
    p.add_argument("--publish-file", metavar="PATH",
                   help="git mode: the kept answer to \"may the plan be pushed to a public repo\" (a plain file of yours, mode 0600, "
                        "read every round); with it, a repo seen public without that answer is never pushed to")
    p.add_argument("--github-repo", metavar="OWNER/REPO",
                   help="git mode: the github.com repo this address stands for, when the caller already worked it out (an ssh alias)")
    p.add_argument("--push-marker", metavar="PATH",
                   help="git mode: a file outside the shared folder that `up` writes after a person's change is shared; "
                        "when it is there, the next round pushes at once, whatever the wait, and removes it")
    p.add_argument("--idle-every", type=float, default=IDLE_EVERY, metavar="SECONDS",
                   help="git mode: seconds between looks at the remote while the team is idle (default 30; --every is the wait "
                        "while it is active, default 5)")
    p.add_argument("--active-window", type=float, default=ACTIVE_WINDOW, metavar="SECONDS",
                   help="git mode: the team is active for this many seconds after a record was sent or received (default 600)")
    p.add_argument("--push-pace", type=float, default=PUSH_PACE, metavar="SECONDS",
                   help="git mode, for tests: seconds per laptop between two pushes of this laptop's branch (default 10; "
                        "a team of N laptops waits this times N)")
    p.add_argument("--visibility-every", type=float, default=600.0, metavar="SECONDS",
                   help="git mode: seconds between looks at whether a github.com repo is public (default 600)")
    p.add_argument("--branch-prefix", default="relate/", metavar="PREFIX",
                   help="git mode: the branches are PREFIX<copy> (default relate/; a new team's start gives all-nighter/records/)")
    p.add_argument("--log")
    p.add_argument("--once", action="store_true")
    p.add_argument("--ssh-option", action="append", default=[], metavar="OPT")
    a = p.parse_args(argv)
    a.mine = [c for c in a.mine.split(",") if c]
    bad = [c for c in a.mine if not COPY_NAME.fullmatch(c)]
    if not a.mine or bad:
        p.error("--mine needs copy names (lowercase letters, digits, hyphens, starting with a letter)")
    if not BRANCH_PREFIX.fullmatch(a.branch_prefix):
        p.error("--branch-prefix needs lowercase words joined by hyphens, each ending in a slash (relate/, all-nighter/records/)")
    a.git = a.remote.startswith("git:")
    if a.every is None:
        a.every = 5.0 if a.git else 2.0
    if a.every <= 0:
        p.error("--every must be above 0")
    if a.git:
        if not (a.git_store and a.home_id and a.owner_pub):
            p.error("git mode needs --git-store, --home-id and --owner-pub")
        if not HOME_ID.fullmatch(a.home_id):
            p.error("--home-id must be 8 to 64 letters, digits, hyphens or underscores")
        if a.visibility_every <= 0:
            p.error("--visibility-every must be above 0")
        if a.idle_every <= 0 or a.active_window < 0:
            # stand-in words (picks page)
            p.error("--idle-every must be above 0 and --active-window 0 or more")
        if a.push_pace < 0:
            # stand-in words (picks page)
            p.error("--push-pace must be 0 or more")
        if a.push_marker:
            a.push_marker = os.path.abspath(a.push_marker)
            shared = os.path.abspath(a.local)
            if a.push_marker == shared or a.push_marker.startswith(shared + os.sep):
                # stand-in words (picks page)
                p.error("--push-marker must be outside the shared folder (a marker in it would travel)")
    elif (a.git_store or a.home_id or a.owner_pub or a.python or a.git_config or a.git_config_file or a.publish_file or a.github_repo
          or a.push_marker or a.push_pace != PUSH_PACE or a.idle_every != IDLE_EVERY or a.active_window != ACTIVE_WINDOW):
        # stand-in words (picks page)
        p.error("--git-store, --home-id, --owner-pub, --python, --git-config, --git-config-file, --publish-file, --github-repo, "
                "--push-marker, --push-pace, --idle-every and --active-window go only with a git: REMOTE_SHARED")
    if a.git_config_file:
        try:
            st = os.stat(a.git_config_file)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
                p.error(f"--git-config-file {a.git_config_file}: must be a plain file of yours with mode 0600 (chmod 600)")
            with open(a.git_config_file) as f:
                a.git_config += [x.strip() for x in f.read().splitlines() if x.strip() and not x.lstrip().startswith("#")]
        except (OSError, UnicodeDecodeError) as e:
            p.error(f"--git-config-file {a.git_config_file}: cannot read it ({type(e).__name__})")
    for kv in a.git_config:
        key, eq, val = kv.partition("=")
        if not eq or not GIT_CONFIG_KEY.fullmatch(key) or re.search(r"[\x00\r\n]", kv):
            p.error(f"--git-config {strip_login(key) or 'a setting'!r}: only core.sshCommand, url.<base>.insteadOf (or pushInsteadOf), credential.* and "
                    "http.* settings are allowed, as KEY=VALUE")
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
        self.stop = StopFlag()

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
            elif name.startswith(("slips/", "invites/", "pictures/")):  # add-only, both ways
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
            _refuse_link(src)
            fd = os.open(src, os.O_RDONLY | _OPEN_FLAGS)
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
                if PICTURE.fullmatch(os.path.basename(dst)) and os.path.basename(d) == "pictures":
                    with open(tmp, "rb") as chk:
                        data = chk.read(MAX_PICTURE + 1)
                    if len(data) > MAX_PICTURE or hashlib.sha256(data).hexdigest() != os.path.basename(dst).split(".")[0]:
                        os.unlink(tmp)
                        # stand-in words (picks page)
                        self.warn(("picture", src_root, n), f"{n} is not carried: its bytes do not match its name")
                        continue
                os.utime(tmp, (st.st_atime, st.st_mtime))
                _replace(tmp, dst)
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
            for side, lst in ((self.local, loc), (self.far, far)):
                for n in lst.get("bad", []):
                    # stand-in words (picks page)
                    self.warn(("picture", side.spec, n), f"{n} on {side.spec} is not carried: it is not a plain file, is over 5 MB, or its bytes do not match its name")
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


# ---- git mode (one branch per copy, `relate/<copy>`, in a repo the team already shares; README.md, "Git mode")

GIT_SLIP = SLIP  # slips/<helper>.v<n>.<hex>.toml and .toml.sig
MAX_JSONL = 64 * 1024 * 1024
MAX_JOIN = 64 * 1024
MAX_RELEASE = 4 * 1024  # release/<copy>.json: a signed marker of a few hundred bytes
MAX_SLIP = 64 * 1024  # as sync.MAX_SLIP_BYTES
MAX_SIG = 1024
MAX_SLIP_PAIRS = 200  # slip pairs read from one branch
MAX_INVITE = HASH_LIMIT  # an invites/ file over this is not carried (the folder bridge does not compare one either)
MAX_INVITES = 400  # invite files read from one branch, and carried from the local folder
IDLE_EVERY = 30.0  # git mode: seconds between looks at the remote when no record was sent or received for ACTIVE_WINDOW
ACTIVE_WINDOW = 600.0  # git mode: the team is active for this many seconds after a record was sent or received (10 minutes)
KILL_AFTER = 3.0  # seconds from a stop request to the SIGKILL of a child that is still there
MARKER_POLL = 0.25  # git mode: how often the wait between rounds looks for a new push marker
MAX_PICTURES = 1000  # picture files read from one branch, and put into one of this home's branches
PUSH_PACE = 10.0  # seconds a laptop waits between its pushes, times the number of laptops (GitHub recommends at most 6 pushes a minute)
MAX_BRANCHES = 64  # other copies' branches read in one round (copies named in installed slips first)
MAX_FETCHES = 16  # branches fetched in one round (the rest wait for the next round)
RESERVED_BRANCHES = 16  # of the 64 reading slots, a quarter always go to the branches looked at longest ago
RESERVED_FETCHES = 4  # of the 16 fetch slots, a quarter likewise
MAX_SLIP_CHECKS = 20  # new slip checks run in one round (results are kept on disk, so a pair is checked once)
MAX_TREE_CACHE = 512
MAX_SLIP_CACHE = 4000
SLOW_SECONDS = 30.0  # a round slower than this is reported in the state
BRANCH_PREFIX = re.compile(r"[a-z][a-z0-9-]{0,30}/(?:[a-z][a-z0-9-]{0,30}/){0,2}")  # a branch prefix: `relate/`, `all-nighter/records/`
REMOTE_REFS = "refs/relate-remote/"  # where the fetched relate/* branches land in the store
OWN_REFS = "refs/relate-own/"  # the last commit this home pushed for each of its copies
PENDING_REFS = "refs/relate-pending/"  # the commit being pushed (so a lost reply is not taken for an overwrite)
HOME_LINE = re.compile(r"relate-home ([A-Za-z0-9_-]{8,64})")
SRC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src")
SLIPCHECK = "import sys; sys.path.insert(0, sys.argv.pop(1)); from gatekeeper.slipcheck import main; sys.exit(main(sys.argv[1:]))"
_GIT_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_NAMESPACE", "GIT_COMMON_DIR", "GIT_PREFIX", "GIT_CEILING_DIRECTORIES")


GITHUB_HOSTS = ("github.com", "www.github.com", "ssh.github.com")
GITHUB_PATH = re.compile(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?")
URL_FORM = re.compile(r"(?i)(https?|ssh|git\+ssh|ssh\+git|git)://(?:[^/@]*@)?([^/:@]+)(?::\d+)?/(.*)")
SCP_FORM = re.compile(r"(?:[^/@:\s]+@)?([^/:@\s]+):(?!//)(.*)")
SSH_SCHEMES = ("ssh", "git+ssh", "ssh+git")
GIT_LOOK_ENV = "RELATE_GITHUB_GIT"  # tests only: replaces https://github.com in the anonymous look (a local repo or a stand-in server)
PRIVATE_SIGNS = ("terminal prompts disabled", "authentication failed", "repository not found", "could not read username",
                 "returned error: 404", "returned error: 401", "does not appear to be a git repository")


def ssh_hostname(host):
    """The real host name ssh would connect to for `host` (`ssh -G`, which only reads the ssh configuration and connects to nothing)."""
    try:
        r = subprocess.run(["ssh", "-G", "--", host], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in r.stdout.splitlines():
        key, _, value = line.partition(" ")
        if key.lower() == "hostname":
            return value.strip().lower()
    return None


def github_repo(url, resolve=True):
    """OWNER/REPO when the address is on github.com, else None (nothing else is ever looked up). The host is matched without case,
    with a port, `http://`, `git+ssh://`, `www.github.com` and the scp form `github.com:owner/repo`; an ssh or scp host that is
    not github.com is resolved through `ssh -G` (offline) and counts when its `HostName` is github.com."""
    text = (url or "").strip()
    m = URL_FORM.fullmatch(text)
    if m:
        host, path, by_ssh = m[2].lower(), m[3], m[1].lower() in SSH_SCHEMES
    else:
        m = SCP_FORM.fullmatch(text)
        if not m:
            return None
        host, path, by_ssh = m[1].lower(), m[2].lstrip("/"), True
    p = GITHUB_PATH.fullmatch(path)
    if not p:
        return None
    if host not in GITHUB_HOSTS and not (by_ssh and resolve and ssh_hostname(host) in GITHUB_HOSTS):
        return None
    return f"{p[1]}/{p[2]}"


def look_env():
    """What the anonymous look runs with: no git settings of the person's (an `insteadOf` or a header there would change what is looked at),
    no token, no prompt, no helper."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("SSH_ASKPASS", "SSH_AUTH_SOCK")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_ASKPASS="true",
               GIT_ALLOW_PROTOCOL="https:http:file" if os.environ.get(GIT_LOOK_ENV) else "https")
    return env


def _group_kwargs():
    """What `Popen` needs to start a child that can be ended with what it starts: its own session on POSIX, its own process group on Windows."""
    if _IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
    return {"start_new_session": True}


def _kill_tree(p, hard=True):
    """End the child and what it started. POSIX: SIGKILL (SIGTERM when not `hard`) to its group. Windows has no groups to signal: `taskkill /T /F`
    ends the child's whole tree (with a time limit of its own), then the child itself."""
    if _IS_WINDOWS:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)
        with contextlib.suppress(OSError):
            p.kill()
        return
    with contextlib.suppress(OSError):
        os.killpg(p.pid, signal.SIGKILL if hard else signal.SIGTERM)


def run_group(cmd, env, timeout, cwd):
    """Run a child in its own process group and end the whole group at the time limit (git starts a helper program of its own)."""
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd,
                         **_group_kwargs())
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        p.communicate()
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def repo_visibility(owner_repo, run=None, timeout=20):
    """The anonymous look at whether a github.com repo is public: `git ls-remote https://github.com/OWNER/REPO` with no token, no prompt,
    no ssh, a time limit. `public` (it answered), `private` (not found, or it asked for a login) or `unknown` (a network failure, a
    time-out, anything else). It does not use GitHub's API, so GitHub's 60-an-hour limit never applies."""
    base = (os.environ.get(GIT_LOOK_ENV) or "https://github.com").rstrip("/")
    cmd = ["git", "-c", "credential.helper=", "-c", "core.askPass=", "ls-remote", "--", f"{base}/{owner_repo}", "HEAD"]
    try:
        r = (run or run_group)(cmd, look_env(), timeout, "/")
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if r.returncode == 0:
        return "public"
    said = r.stderr.decode("utf-8", "replace").lower()
    return "private" if any(x in said for x in PRIVATE_SIGNS) else "unknown"


def blob_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read_regular(path, cap):
    """The bytes of a plain file (never through a link, never blocking), or None when it is not one or is over `cap`."""
    try:
        _refuse_link(path)
        fd = os.open(path, os.O_RDONLY | _OPEN_FLAGS)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if (st.st_mode & 0o170000) != 0o100000 or st.st_size > cap:
            return None
        data = f.read(cap + 1)
    return data if len(data) <= cap else None


SLIP_HELPER = re.compile(r"([a-z][a-z0-9-]{0,63})\.v[0-9]+\.")
COPY_LINE = re.compile(r'^copy[ \t]*=[ \t]*"([a-z][a-z0-9-]{0,63})"', re.M)


def trim_slip_cache(cache, protected, limit):
    """Drop the oldest results beyond `limit`, never one for a slip file on this disk or a helper named in an installed slip
    (`protected(key)` says so). Returns how many were dropped."""
    dropped = 0
    for k in list(cache):
        if len(cache) <= limit:
            break
        if not protected(k):
            del cache[k]
            dropped += 1
    return dropped


def shown(name):
    return json.dumps(name)[:90]


class StopFlag:
    """The stop request, safe to set from a signal handler. `threading.Event.set` takes the Event's own lock; a handler that runs
    while the main thread is inside `Event.wait` (holding that lock) waits for it forever, and the process never ends. This takes
    no lock: `set` is one assignment, and `wait` sleeps in short slices, so a stop is seen within `SLICE` seconds."""
    SLICE = 0.05

    def __init__(self):
        self.flag = False

    def set(self):
        self.flag = True

    def is_set(self):
        return self.flag

    def wait(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        while not self.flag:
            left = self.SLICE if end is None else end - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(self.SLICE, left))
        return self.flag


class Stopped(Exception):
    """A stop request (SIGTERM or SIGINT) arrived while a step was running."""


class GitBridge:
    """Keeps a shared folder in step with the records branches (`<prefix>*`, `relate/*` by default) of one git repository."""

    def __init__(self, args, log):
        self.args, self.log = args, log
        self.url = args.remote[4:]
        self.root = os.path.abspath(args.local)
        self.store = os.path.abspath(args.git_store)
        self.mine = list(dict.fromkeys(args.mine))
        self.home = args.home_id
        self.pre = args.branch_prefix  # every copy's branch is `<pre><copy>`
        self.owner_pub = os.path.abspath(args.owner_pub)
        venv = _kit_python(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
        self.python = args.python or (venv if os.path.exists(venv) else sys.executable)
        self.state_path = os.path.join(self.store, "relate-state.json")
        self.state = {"home_id": self.home, "rounds": 0, "pushes": 0, "unchanged_skips": 0, "overwritten_rounds": 0,
                      "overwritten_by_copy": {}, "deleted_rounds": 0, "other_home_rounds": 0, "slow_rounds": 0,
                      "last_round_seconds": 0.0, "skipped_last_round": {}, "last_slow_round": None,
                      "own_files_skipped": [], "fetch_backoff": {}, "last_error": None, "push_problem": None,
                      "repo_visibility": None, "repo_last_good_look": None, "publish_blocked": None, "publish_blocked_rounds": 0}
        self.warned, self.said, self.idcache = set(), {}, {}
        self.tree_cache, self.copy_cache, self.skipped, self.checks_left = {}, {}, {}, 0
        self.read_commit, self.last_attempt, self.pending, self.backoff = {}, {}, set(), {}
        self.digest_cache, self.round_no = {}, 0
        self.slip_cache_path = os.path.join(self.store, "relate-slipcache.json")
        self.slip_cache, self.slip_cache_dirty, self.pub_tag = {}, False, ""
        self.looked_path = os.path.join(self.store, "relate-looked.json")  # the round each branch was last looked at (kept across restarts)
        self.last_error = None
        self.publish_path = args.publish_file
        self.github = args.github_repo or github_repo(self.url)
        self.visibility, self.visibility_at, self.good_look = None, 0.0, None
        self.fetched = False
        self.pace = args.push_pace
        self.marker = args.push_marker
        self.now = time.monotonic  # tests replace it
        self.last_active = self.now()  # a record sent or received (a start counts): the team is active for --active-window after it
        self.marker_woke = None  # the marker the wait last woke for (one that stays, as the remote is down, wakes nothing again)
        self.last_push = {}  # copy -> time.monotonic() when its last push ended (kept in memory only: a new bridge pushes at once)
        self.paced = 0  # pushes held back by the wait in this round
        self.tried = False  # a push of our own was tried in this round
        self.laptop_cache = {}  # slip blob id -> the copy a machine slip names (or None)
        self.stop = StopFlag()
        self.stop_at = None   # when the stop request came (monotonic)
        self.child = None
        self.env = {k: v for k, v in os.environ.items() if k not in _GIT_DROP}
        # a home that uses the app's kept GitHub permission has the credential helper in its settings (paths only)
        self.app_permission = any(k.lower().startswith("credential.") and k.lower().endswith(".helper") and "github_credential.py" in v
                                  for k, _, v in (kv.partition("=") for kv in args.git_config))
        n0 = int(self.env.get("GIT_CONFIG_COUNT", "0")) if self.env.get("GIT_CONFIG_COUNT", "0").isdigit() else 0
        for i, kv in enumerate(args.git_config):  # settings reach git through its environment, never its command line
            k, _, v = kv.partition("=")
            self.env[f"GIT_CONFIG_KEY_{n0 + i}"], self.env[f"GIT_CONFIG_VALUE_{n0 + i}"] = k, v
        if args.git_config:
            self.env["GIT_CONFIG_COUNT"] = str(n0 + len(args.git_config))
        if self.app_permission:   # git asks no askpass program (GIT_ASKPASS, SSH_ASKPASS, core.askPass) once the helper has nothing: an empty one wins over all three
            self.env["GIT_ASKPASS"] = ""
            self.env.pop("SSH_ASKPASS", None)
        self.env.update(GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file:https:http:ssh:git", GIT_NO_REPLACE_OBJECTS="1",
                        GIT_OPTIONAL_LOCKS="0", GIT_AUTHOR_NAME="relate-bridge", GIT_AUTHOR_EMAIL="noreply@relate.invalid",
                        GIT_COMMITTER_NAME="relate-bridge", GIT_COMMITTER_EMAIL="noreply@relate.invalid")

    # ---- small helpers
    def warn(self, key, msg):
        if key not in self.warned:
            self.warned.add(key)
            self.log.line(event="warning", warning=msg)

    def say(self, key, msg):
        """A problem that may last: said when it first appears or changes; 'recovered' when it ends."""
        if msg is None:
            if self.said.pop(key, None):
                self.log.line(event="recovered", what=key)
        elif self.said.get(key) != msg:
            self.said[key] = msg
            self.log.line(event="warning", warning=msg)

    def run(self, cmd, input=None, timeout=60, env=None, cwd=None):
        """Run a child in its own process group, so a stop request can end it (and what it started) at once."""
        if self.stop.is_set():
            raise Stopped()
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=env or self.env, cwd=cwd, **_group_kwargs())
        self.child = p
        if self.stop.is_set():   # the stop request came while Popen ran, when the handler found no child yet: end it now, not at its end
            self.end_child(p)
        end = time.monotonic() + timeout
        try:
            while True:
                try:   # in short turns, so the hard kill after a stop request needs no timer thread (a thread cannot be started safely in a handler)
                    out, err = p.communicate(input, timeout=max(0.01, min(0.5, end - time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= end:
                        self.end_child(p, kill=True)
                        p.communicate()
                        raise
                    if self.stop_at is not None and time.monotonic() - self.stop_at >= KILL_AFTER:
                        self.end_child(p, kill=True)
                input = None
        finally:
            self.child = None
            if self.stop.is_set():   # whatever of the group ignored the SIGTERM and kept no pipe open does not outlive the stop
                self.end_child(p, kill=True)
        if self.stop.is_set():
            raise Stopped()
        return subprocess.CompletedProcess(cmd, p.returncode, out, err)

    @staticmethod
    def end_child(p, kill=False):
        """SIGTERM to the child's group (git then removes its own lock files); with `kill`, SIGKILL to it. On Windows there is no SIGTERM
        to a group, so the whole tree is ended at once."""
        if _IS_WINDOWS:
            _kill_tree(p)
            return
        _kill_tree(p, hard=kill)

    def request_stop(self):
        """On SIGTERM or SIGINT: stop between steps, and end any running child now (`run` kills it for good KILL_AFTER seconds on, if it is still
        there). Runs inside a signal handler: it takes no lock and starts no thread."""
        self.stop.set()
        if self.stop_at is None:
            self.stop_at = time.monotonic()
        p = self.child
        if p is not None and p.poll() is None:
            self.end_child(p)

    def git(self, *a, input=None, timeout=60, env=None):
        cmd = ["git", "--git-dir", self.store, "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
               "-c", "commit.gpgsign=false", *a]
        return self.run(cmd, input=input, timeout=timeout, env=env)

    @staticmethod
    def err(r):
        lines = [x.strip() for x in r.stderr.decode("utf-8", "replace").splitlines() if x.strip()]
        keep = [x for x in lines if x.startswith(("remote:", "!", "error:", "fatal:"))] or lines
        return (keep[-1] if keep else f"exit {r.returncode}")[:200]

    # ---- start
    def check_start(self):
        if not shutil.which("git"):
            raise SystemExit("refused: git is not installed here (not found on the PATH)")
        url = self.url
        if not url or url.startswith("-") or re.search(r"[\s\x00-\x1f]", url):
            raise SystemExit("refused: the repo address after git: is not usable")
        if re.match(r"(?i)(https?|git|ftp)://[^/]*@", url) or re.match(r"(?i)ssh://[^/@]*:[^/@]*@", url):
            raise SystemExit("refused: the repo address holds a login or password; the bridge uses your own git login")
        if not os.path.isdir(self.root):
            raise SystemExit(f"refused: {self.args.local} is not a folder")
        bad = [n for n in FORBIDDEN if os.path.lexists(os.path.join(self.root, n))]
        if bad:
            raise SystemExit(f"refused: {self.args.local} holds {', '.join(bad)}: that is a copy or a home, not a shared folder")
        try:
            ok311 = subprocess.run([self.python, "-I", "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"],
                                   capture_output=True, stdin=subprocess.DEVNULL, timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok311 = False
        if not ok311:
            raise SystemExit("refused: git mode needs the kit's Python (3.11 or later, its .venv/bin/python) to check slips; "
                             "give it with --python PATH")
        if not os.path.isfile(self.owner_pub):
            raise SystemExit(f"refused: cannot read the owner key {self.args.owner_pub}")
        if not os.path.isdir(os.path.join(self.store, "objects")):
            os.makedirs(self.store, exist_ok=True)
            r = subprocess.run(["git", "init", "--bare", "-q", "--template=", "--object-format=sha1", self.store],
                               capture_output=True, env=self.env, stdin=subprocess.DEVNULL)
            if r.returncode != 0:
                raise SystemExit(f"refused: cannot make the git store {self.args.git_store}: {self.err(r)}")
        self.clear_locks()
        r = self.git("rev-parse", "--is-bare-repository")
        if r.returncode != 0 or r.stdout.strip() != b"true":
            raise SystemExit(f"refused: {self.args.git_store} is not a bare git repository")
        for k, v in (("core.hooksPath", "/dev/null"), ("core.fsmonitor", "false")):
            self.git("config", k, v)
        if "GIT_SSH_COMMAND" not in self.env and self.git("config", "--get", "core.sshCommand").returncode != 0:
            self.env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o ConnectTimeout=10"  # the person's own ssh command is kept when set
        with open(self.owner_pub, "rb") as f:
            self.pub_tag = hashlib.sha256(f.read()).hexdigest()[:16]
        try:
            with open(self.looked_path) as f:
                self.last_attempt = {k: v for k, v in json.load(f).items() if isinstance(v, int)}
        except (OSError, ValueError, AttributeError):
            self.last_attempt = {}
        try:
            with open(self.slip_cache_path) as f:
                self.slip_cache = {k: v for k, v in json.load(f).items() if isinstance(v, bool)}
        except (OSError, ValueError, AttributeError):
            self.slip_cache = {}
        try:
            with open(self.state_path) as f:
                old = json.load(f)
            if isinstance(old, dict) and old.get("home_id") == self.home:
                for k in ("rounds", "pushes", "unchanged_skips", "overwritten_rounds", "deleted_rounds", "other_home_rounds",
                          "slow_rounds", "check_rotor"):
                    if k in old:
                        v = old[k]
                        if type(v) is int and v >= 0:
                            self.state[k] = v
                        else:
                            self.state[k] = 0
                            self.log.line(event="warning", warning=f"relate-state.json: {k} was not a whole number; reset to zero")
                if isinstance(old.get("last_push_at"), str) and len(old["last_push_at"]) <= 30:
                    self.state["last_push_at"] = old["last_push_at"]
                if "overwritten_by_copy" in old:
                    v = old["overwritten_by_copy"]
                    if isinstance(v, dict) and all(isinstance(a, str) and type(b) is int and b >= 0 for a, b in v.items()):
                        self.state["overwritten_by_copy"] = v
                    else:
                        self.log.line(event="warning", warning="relate-state.json: overwritten_by_copy was not counts by copy name; reset")
        except (OSError, ValueError):
            pass
        if self.state["rounds"] == 0:
            self.last_attempt = {}  # a new home counts rounds from 0 again

    def clear_locks(self):
        """Only this bridge uses its store, so any lock file in it was left by a git that was killed or crashed; none can be
        in use while no git child is running (the start of a round). Cleared here so a stale one can never stop the bridge for good."""
        for top, recurse in (("", False), ("refs", True), (os.path.join("objects", "info"), False)):
            start = os.path.join(self.store, top)
            walker = os.walk(start) if recurse else [(start, [], os.listdir(start) if os.path.isdir(start) else [])]
            for root_, _, files_ in walker:
                for f_ in files_:
                    if f_.endswith(".lock"):
                        try:
                            os.unlink(os.path.join(root_, f_))
                            self.log.line(event="warning", warning=f"removed a stale lock file {f_} from the git store")
                        except OSError:
                            pass

    def save_state(self):
        self.state["last_error"] = self.last_error
        try:
            keep = dict(sorted(self.last_attempt.items(), key=lambda kv: -kv[1])[:2000])
            with open(self.looked_path + ".tmp", "w") as f:
                json.dump(keep, f)
            _replace(self.looked_path + ".tmp", self.looked_path)
        except OSError:
            pass
        self.state["fetch_backoff"] = {n: v[0] - self.round_no for n, v in self.backoff.items() if v[0] > self.round_no}
        self.state["own_files_skipped"] = sorted(k[4:] for k in self.said if k.startswith("big "))
        if self.slip_cache_dirty:
            keep = self.slip_keys_on_disk()
            trim_slip_cache(self.slip_cache, lambda k: k in keep, MAX_SLIP_CACHE)
            try:
                with open(self.slip_cache_path + ".tmp", "w") as f:
                    json.dump(self.slip_cache, f)
                _replace(self.slip_cache_path + ".tmp", self.slip_cache_path)
                self.slip_cache_dirty = False
            except OSError:
                pass
        tmp = self.state_path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(self.state, f, indent=1)
            _replace(tmp, self.state_path)
        except OSError:
            pass

    # ---- reading the store
    def refs(self, prefix):
        r = self.git("for-each-ref", "--format=%(refname)%00%(objectname)%00%(objecttype)%00%(tree)%00%(contents:subject)", prefix)
        out = {}
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            f = line.split("\0")
            if len(f) == 5:
                out[f[0][len(prefix):]] = {"commit": f[1], "type": f[2], "tree": f[3], "subject": f[4]}
        return out

    def ls(self, treeish):
        """The entries of one tree level: (mode, type, id, size, name)."""
        r = self.git("ls-tree", "-z", "--long", treeish)
        if r.returncode != 0:
            return []
        out = []
        for rec in r.stdout.split(b"\0"):
            if not rec or b"\t" not in rec:
                continue
            head, name = rec.split(b"\t", 1)
            f = head.decode("ascii", "replace").split()
            if len(f) != 4:
                continue
            try:
                name = name.decode("utf-8")
            except UnicodeDecodeError:
                name = None
            out.append((f[0], f[1], f[2], int(f[3]) if f[3].isdigit() else -1, name))
        return out

    def blob(self, oid, cap):
        r = self.git("cat-file", "blob", oid)
        return r.stdout if r.returncode == 0 and len(r.stdout) <= cap and blob_id(r.stdout) == oid else None

    def tree_of(self, name, info):
        """What is read from a fetched branch: only the three exact name patterns, plain files (100644), under the size caps."""
        tag = f"{self.pre}{name}"
        if info["commit"] in self.tree_cache:
            return self.tree_cache[info["commit"]]
        found = {"jsonl": None, "join": None, "release": None, "slips": {}, "invites": {}, "pictures": {}}
        for mode, typ, oid, size, n in self.ls(info["commit"]):
            if n == f"{name}.jsonl":
                if mode == "100644" and typ == "blob" and size <= MAX_JSONL:
                    found["jsonl"] = oid
                else:
                    self.warn((tag, n, oid), f"{tag}: {n} is not a plain file under {MAX_JSONL // 1048576} MB; not taken")
            elif n in ("joins", "release", "slips", "invites", "pictures") and mode == "040000" and typ == "tree":
                for m2, t2, o2, s2, n2 in self.ls(oid)[: MAX_PICTURES * 2 if n == "pictures" else MAX_INVITES * 2 if n == "invites" else MAX_SLIP_PAIRS * 2]:
                    ok = m2 == "100644" and t2 == "blob"
                    if n == "joins" and n2 == f"{name}.json":
                        if ok and 0 <= s2 <= MAX_JOIN:
                            found["join"] = o2
                        else:
                            self.warn((tag, n2, o2), f"{tag}: joins/{n2} is not a plain small file; not taken")
                    elif n == "release" and n2 == f"{name}.json":
                        if ok and 0 <= s2 <= MAX_RELEASE:
                            found["release"] = o2
                        else:
                            self.warn((tag, n, n2, o2), f"{tag}: release/{n2} is not a plain file under {MAX_RELEASE // 1024} KB; not taken")
                    elif n == "invites" and n2 and INVITE.fullmatch(n2):
                        if ok and 0 <= s2 <= MAX_INVITE and len(found["invites"]) < MAX_INVITES:
                            found["invites"][n2] = o2
                        else:
                            # stand-in words (picks page)
                            self.warn((tag, n2, o2), f"{tag}: invites/{n2} is not a plain file under {MAX_INVITE // 1000} KB; not taken")
                    elif n == "pictures" and n2 and PICTURE.fullmatch(n2):
                        # stand-in words (picks page)
                        if not (ok and 0 <= s2 <= MAX_PICTURE):
                            self.warn((tag, n2, o2), f"{tag}: pictures/{n2} is not a plain file under 5 MB; not taken")
                        elif len(found["pictures"]) >= MAX_PICTURES:
                            self.warn((tag, "picture-cap"), f"{tag}: more than {MAX_PICTURES} pictures; the rest are not taken")
                        else:
                            found["pictures"][n2] = o2
                    elif n == "slips" and n2 and GIT_SLIP.fullmatch(n2):
                        if ok and 0 <= s2 <= (MAX_SIG if n2.endswith(".sig") else MAX_SLIP):
                            found["slips"][n2] = o2
                        else:
                            self.warn((tag, n2, o2), f"{tag}: slips/{n2} is not a plain small file; not taken")
                    else:
                        self.warn((tag, n, n2, o2), f"{tag}: {n}/{shown(n2)} is not a name the bridge reads; not taken")
            else:
                self.warn((tag, n, oid), f"{tag}: {shown(n)} is not a name the bridge reads; not taken")
        if len(self.tree_cache) >= MAX_TREE_CACHE:
            self.tree_cache.clear()
        self.tree_cache[info["commit"]] = found
        return found

    # ---- writing the local folder
    def local_id(self, path, cap):
        try:
            st = os.lstat(path)
        except OSError:
            return None
        sig = (st.st_size, st.st_mtime_ns, st.st_ino)
        hit = self.idcache.get(path)
        if hit and hit[0] == sig:
            return hit[1]
        data = read_regular(path, cap)
        oid = blob_id(data) if data is not None else None
        self.idcache[path] = (sig, oid)
        return oid

    def picture_id(self, path, name):
        """The git blob id of a picture file whose bytes hash to its name (and are at most 5 MB), else None (said once)."""
        try:
            st = os.lstat(path)
        except OSError:
            return None
        sig = ("pic", st.st_size, st.st_mtime_ns, st.st_ino)
        hit = self.idcache.get(path)
        if hit and hit[0] == sig:
            return hit[1]
        data = read_regular(path, MAX_PICTURE)
        oid = None
        if data is not None and hashlib.sha256(data).hexdigest() == name.split(".")[0]:
            oid = blob_id(data)
        else:
            # stand-in words (picks page)
            self.warn(("picture", path), f"pictures/{name} is not shared: it is not a plain file under 5 MB, or its bytes do not match its name")
        self.idcache[path] = (sig, oid)
        return oid

    def write_local(self, rel, data):
        d = os.path.dirname(os.path.join(self.root, rel))
        if os.path.islink(d) or (os.path.lexists(d) and not os.path.isdir(d)):
            self.warn(("dir", d), f"{os.path.relpath(d, self.root)} is a link or not a folder here; {rel} not written")
            return False
        target = os.path.join(d, os.path.basename(rel))
        if os.path.isdir(target) and not os.path.islink(target):
            self.warn(("isdir", rel), f"{rel} here is a folder; not replaced")
            return False
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, f".bridge-{os.getpid()}-{os.path.basename(rel)}.tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        _replace(tmp, target)
        return True

    def slipcheck(self, name, toml, sig):
        with tempfile.TemporaryDirectory(prefix="bridge-slip-") as d:
            tp, sp = os.path.join(d, name), os.path.join(d, name + ".sig")
            with open(tp, "wb") as f:
                f.write(toml)
            with open(sp, "wb") as f:
                f.write(sig)
            try:
                r = self.run([self.python, "-I", "-c", SLIPCHECK, SRC_DIR, "--owner-pub", self.owner_pub, tp, sp], timeout=60, cwd=d,
                         env={k: v for k, v in self.env.items() if not k.startswith("GIT_CONFIG_")})
                r.stdout, r.stderr = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
            except (OSError, subprocess.TimeoutExpired) as e:
                return None, f"the slip check could not run ({type(e).__name__}); slips are not taken in"
            out = r.stdout.strip().splitlines()
            if r.returncode == 0 and out == ["ok"]:
                return True, None
            if r.returncode == 1 and out and out[-1].startswith("refused: "):
                return False, out[-1][9:]
            return None, "the slip check did not answer: " + (r.stderr.strip().splitlines() or ["no output"])[-1][:120]

    def local_slip_whole(self, n):
        """True when the slip file here exists and its bytes match the digest in its own name (one that does not is replaceable)."""
        p = os.path.join(self.root, "slips", n)
        try:
            st = os.lstat(p)
        except OSError:
            return False
        sig = (st.st_size, st.st_mtime_ns, st.st_ino)
        hit = self.digest_cache.get(p)
        if hit and hit[0] == sig:
            return hit[1]
        data = read_regular(p, MAX_SLIP)
        m = re.fullmatch(r"[a-z][a-z0-9-]{0,63}\.v[0-9]+\.([0-9a-f]+)\.toml", n)
        ok = data is not None and bool(m) and hashlib.sha256(data).hexdigest().startswith(m.group(1))
        self.digest_cache[p] = (sig, ok)
        return ok

    def slip_keys_on_disk(self):
        """The cache keys (file name, bytes of the pair here, owner key) of the slip pairs now in this folder's slips/: the only
        results that are never dropped, so the kept results cannot outgrow the pairs on disk plus the cap."""
        d = os.path.join(self.root, "slips")
        keys = set()
        try:
            names = [] if os.path.islink(d) else sorted(os.listdir(d))
        except OSError:
            return keys
        for n in [n for n in names if GIT_SLIP.fullmatch(n) and not n.endswith(".sig")][:MAX_SLIP_PAIRS * 2]:
            toml, sig = read_regular(os.path.join(d, n), MAX_SLIP), read_regular(os.path.join(d, n + ".sig"), MAX_SIG)
            if toml is not None and sig is not None:
                keys.add(f"{n}|{hashlib.sha256(toml).hexdigest()}|{hashlib.sha256(sig).hexdigest()}|{self.pub_tag}")
        return keys

    def take_slips(self, branches, inuse=frozenset()):
        """Write the slip pairs this folder lacks, each only after the owner-key check. At most MAX_SLIP_CHECKS new checks a round,
        spent one branch at a time in turn (the turn moves on every round), pairs whose helper or branch is named in installed
        slips or join requests first; a result is kept by file name and contents, so a pair is checked once."""
        queues, done, taken = {}, set(), 0
        for x, f in sorted(branches.items()):
            q = []
            for n, oid in sorted(f["slips"].items()):
                if n.endswith(".sig") or n + ".sig" not in f["slips"]:
                    continue
                if os.path.lexists(os.path.join(self.root, "slips", n)) and self.local_slip_whole(n):
                    have = self.local_id(os.path.join(self.root, "slips", n), MAX_SLIP)
                    if have is not None and oid != have:
                        self.warn(("slipdiff", n, oid), f"slips/{n} differs between this folder and a branch; left as it is")
                    continue
                m = SLIP_HELPER.match(n)
                q.append((not (x in inuse or (m and m.group(1) in inuse)), n, oid, f["slips"][n + ".sig"]))
            if q:
                queues[x] = sorted(q)
        rotor = self.state.get("check_rotor", 0)
        had_work = bool(queues)

        def turn(names):
            names = sorted(names)
            r = rotor % len(names) if names else 0
            return names[r:] + names[:r]

        # copies named in installed slips are always checked first; both groups take turns round by round
        order = turn([x for x in queues if x in inuse]) + turn([x for x in queues if x not in inuse])
        spent = 0
        while any(queues.values()):
            progressed = False
            for x in order:
                if not queues[x]:
                    continue
                _, n, toid, soid = queues[x].pop(0)
                progressed = True
                if n in done:
                    continue
                toml, sig = self.blob(toid, MAX_SLIP), self.blob(soid, MAX_SIG)
                if toml is None or sig is None:
                    continue
                key = f"{n}|{hashlib.sha256(toml).hexdigest()}|{hashlib.sha256(sig).hexdigest()}|{self.pub_tag}"
                ok = self.slip_cache.get(key)
                if ok is None and not hashlib.sha256(toml).hexdigest().startswith(n.split(".")[2]):
                    ok, why = False, "the file name's digest is not the file's"  # no check needed: costs nothing
                    self.warn(("badslip", key), f"{self.pre}{x}: slips/{n} not taken: {why}")
                elif ok is None:
                    if self.checks_left <= 0:
                        self.skipped["slip_checks"] = self.skipped.get("slip_checks", 0) + 1 + sum(len(v) for v in queues.values())
                        self.pending.add(x)
                        queues = {k: [] for k in queues}
                        break
                    self.checks_left -= 1
                    spent += 1
                    ok, why = self.slipcheck(n, toml, sig)
                    if ok is None:
                        self.say("slipcheck", why)
                        continue
                    self.say("slipcheck", None)
                    self.slip_cache[key] = ok  # kept on disk: by file name and contents
                    self.slip_cache_dirty = True
                    if not ok:
                        self.warn(("badslip", key), f"{self.pre}{x}: slips/{n} not taken: {why}")
                if ok and self.write_local(f"slips/{n}.sig", sig) and self.write_local(f"slips/{n}", toml):
                    taken += 1
                    done.add(n)
            if not progressed:
                break
        if had_work:  # the turn moves on only when there was something to check; kept across restarts
            self.state["check_rotor"] = self.state.get("check_rotor", 0) + max(spent, 1)
        return taken

    def take_invites(self, branches):
        """invites/ files: add-only, as slips are. A file this folder holds is never replaced (different bytes are warned of once)."""
        taken = 0
        for x, f in sorted(branches.items()):
            for n, oid in sorted(f["invites"].items()):
                p = os.path.join(self.root, "invites", n)
                if os.path.lexists(p):
                    have = self.local_id(p, MAX_INVITE)
                    if have != oid:
                        # stand-in words (picks page)
                        self.warn(("invitediff", n, oid), f"invites/{n} differs between this folder and a branch; left as it is")
                    continue
                data = self.blob(oid, MAX_INVITE)
                if data is not None and self.write_local(f"invites/{n}", data):
                    taken += 1
        return taken

    def take_pictures(self, branches):
        """pictures/ files: add-only. A file is written only when its bytes hash to its name and it is at most 5 MB."""
        taken = 0
        for x, f in sorted(branches.items()):
            for n, oid in sorted(f["pictures"].items()):
                p = os.path.join(self.root, "pictures", n)
                if os.path.lexists(p):
                    continue
                data = self.blob(oid, MAX_PICTURE)
                if data is None:
                    continue
                if hashlib.sha256(data).hexdigest() != n.split(".")[0]:
                    # stand-in words (picks page)
                    self.warn(("picturebad", x, n, oid), f"relate/{x}: pictures/{n} does not match its name; not taken")
                    continue
                if self.write_local(f"pictures/{n}", data):
                    taken += 1
        return taken

    def take_files(self, branches):
        taken = 0
        for x, f in sorted(branches.items()):
            for rel, oid, cap in ((f"{x}.jsonl", f["jsonl"], MAX_JSONL), (f"joins/{x}.json", f["join"], MAX_JOIN),
                             (f"release/{x}.json", f["release"], MAX_RELEASE)):
                if oid is None or self.local_id(os.path.join(self.root, rel), cap) == oid:
                    continue
                data = self.blob(oid, cap)
                if data is not None and self.write_local(rel, data):
                    taken += 1
        return taken

    # ---- building and pushing our own branches
    def own_files(self, copy):
        """rel path -> (blob id, local path, size cap): this copy's records and request, and every whole slip pair."""
        files = {}
        for rel, cap in ((f"{copy}.jsonl", MAX_JSONL), (f"joins/{copy}.json", MAX_JOIN), (f"release/{copy}.json", MAX_RELEASE)):
            p = os.path.join(self.root, rel)
            oid = self.local_id(p, cap)
            if oid:
                files[rel] = (oid, p, cap)
                self.say(f"big {rel}", None)
            elif os.path.lexists(p):
                try:
                    size = os.lstat(p).st_size
                except OSError:
                    size = 0
                self.say(f"big {rel}", f"{rel} is not shared: " + (f"it is over {cap // 1048576} MB" if size > cap and cap >= 1048576
                                                                    else f"it is over {cap // 1024} KB" if size > cap
                                                                    else "it is not a plain file"))
            else:
                self.say(f"big {rel}", None)
        d = os.path.join(self.root, "slips")
        try:
            names = [] if os.path.islink(d) else sorted(os.listdir(d))
        except OSError:
            names = []
        names = [n for n in names if GIT_SLIP.fullmatch(n)]
        for n in names[: MAX_SLIP_PAIRS * 2]:
            if n.endswith(".sig") or n + ".sig" not in names:
                continue
            pair = {}
            for m, cap in ((n, MAX_SLIP), (n + ".sig", MAX_SIG)):
                oid = self.local_id(os.path.join(d, m), cap)
                if oid:
                    pair[f"slips/{m}"] = (oid, os.path.join(d, m), cap)
            if len(pair) == 2:
                files.update(pair)
        d = os.path.join(self.root, "invites")
        try:
            names = [] if os.path.islink(d) else sorted(os.listdir(d))
        except OSError:
            names = []
        for n in [n for n in names if INVITE.fullmatch(n)][:MAX_INVITES]:
            p = os.path.join(d, n)
            oid = self.local_id(p, MAX_INVITE)
            if oid:
                files[f"invites/{n}"] = (oid, p, MAX_INVITE)
        if copy == min(self.mine):
            # every valid picture here goes into one branch only (the first of this home's copies by name), so a home's
            # branches never hold the same file twice
            d = os.path.join(self.root, "pictures")
            try:
                names = [] if os.path.islink(d) else sorted(os.listdir(d))
            except OSError:
                names = []
            names = [n for n in names if PICTURE.fullmatch(n)]
            if len(names) > MAX_PICTURES:
                # stand-in words (picks page)
                self.say("pictures cap", f"more than {MAX_PICTURES} pictures here; only the first {MAX_PICTURES} are shared")
            else:
                self.say("pictures cap", None)
            for n in names[:MAX_PICTURES]:
                p = os.path.join(d, n)
                oid = self.picture_id(p, n)
                if oid:
                    files[f"pictures/{n}"] = (oid, p, MAX_PICTURE)
        return files

    def make_tree(self, files):
        r = self.git("cat-file", "--batch-check", input=("\n".join(v[0] for v in files.values()) + "\n").encode())
        missing = {ln.split()[0] for ln in r.stdout.decode().splitlines() if ln.endswith(" missing")}
        for rel, (oid, p, cap) in list(files.items()):
            if oid in missing:
                data = read_regular(p, cap)
                if data is None or (rel.startswith("pictures/") and hashlib.sha256(data).hexdigest() != rel[9:].split(".")[0]):
                    files.pop(rel)
                    continue
                w = self.git("hash-object", "-w", "--stdin", "--no-filters", input=data)
                files[rel] = (w.stdout.decode().strip(), p, cap)
        idx = os.path.join(self.store, f"relate-index-{os.getpid()}")
        env = dict(self.env, GIT_INDEX_FILE=idx)
        try:
            lines = "".join(f"100644 {oid}\t{rel}\n" for rel, (oid, _, _) in sorted(files.items()))
            r = self.git("update-index", "--add", "--index-info", input=lines.encode(), env=env)
            if r.returncode != 0:
                raise RuntimeError(f"could not build the tree: {self.err(r)}")
            r = self.git("write-tree", env=env)
            if r.returncode != 0:
                raise RuntimeError(f"could not build the tree: {self.err(r)}")
            return r.stdout.decode().strip()
        finally:
            for x in (idx, idx + ".lock"):
                try:
                    os.unlink(x)
                except OSError:
                    pass

    def push_failure(self, copy, r):
        why = GitBridge.err(r)
        text = r.stderr.decode("utf-8", "replace")
        if re.search(r"cannot lock ref|exists; cannot create|directory/file|file exists", text, re.I):
            return (f"a branch named under {self.pre}{copy}/ is in the way of {self.pre}{copy} and could not be removed ({why}); "
                    "the next round tries again")
        if re.search(r"protected|rule|force|forbid|denied|declined|non-fast|rejected|hook|archived|read-only", text, re.I):
            return (f"the remote refused the push of {self.pre}{copy} ({why}); a branch rule, an organisation rule against "
                    "force-pushes, or a repo frozen as read-only can do this; the next round tries again")
        if re.search(r"Could not resolve|unable to access|Connection|Could not read from remote|unreachable|early EOF|"
                     r"timed out|No route|does not appear to be a git repository", text, re.I):
            return f"cannot reach the remote ({why}); work stays local and catches up when it is back"
        return f"push of {self.pre}{copy} failed ({why}); the next round tries again"

    # ---- the remote's branches
    def list_remote(self):
        """(copy name -> commit id, every relate/ branch name) from `git ls-remote`; None when the remote did not answer.
        Only lowercase copy names are ever fetched, so two branches whose names differ only in case, or a name that is
        a folder of branches, can never collide in the store's ref files."""
        try:
            r = self.git("ls-remote", "--heads", "--", self.url, f"refs/heads/{self.pre}*", timeout=60)
        except subprocess.TimeoutExpired:
            self.say("fetch", "cannot reach the remote (the listing timed out); work stays local and catches up when it is back")
            return None
        if r.returncode != 0:
            if self.permission_gone(r):
                return None
            self.say("fetch", f"cannot reach the remote ({self.err(r)}); work stays local and catches up when it is back")
            return None
        self.say("fetch", None)
        self.say("permission", None)
        valid, names = {}, []
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            sha, _, ref = line.partition("\t")
            if not ref.startswith("refs/heads/" + self.pre) or not re.fullmatch(r"[0-9a-f]{40}", sha):
                continue
            name = ref[len("refs/heads/" + self.pre):]
            names.append(name)
            if COPY_NAME.fullmatch(name):
                valid[name] = sha
            else:
                self.warn(("odd", name, sha), f"{self.pre}{shown(name)} is not a copy name (lowercase letters, digits, hyphens); skipped")
        return valid, names

    def permission_gone(self, r):
        """True, with one line in the log (said once while it lasts), when git was given no credential and this home uses the
        app's kept GitHub permission: the Keychain item is gone, so the helper answered nothing."""
        if not self.app_permission or not NO_CREDENTIAL.search(r.stderr.decode("utf-8", "replace")):
            return False
        self.say("permission", PERMISSION_GONE)
        return True

    def rewrite_in_force(self):
        """The line for the log (None when nothing is in the way): a setting (`url.<address>.insteadOf` or `.pushInsteadOf`, or a
        saved remote named by the repo's address with `remote.<address>.url` or `.pushurl`) that would send the repo's address
        somewhere else, or the check itself could not run (a check that could not run counts as a rewrite in force: it fails
        closed). Only for a home that uses the app's kept permission, whose permission is an https one: git applies all of
        them in the very next call, so this is looked at every round, at every level git reads in this environment (system,
        global, the settings kept for the project, this store). A login in an address is never written. Offline; the same
        rule as `find_rewrite` in `gatekeeper/join.py`."""
        if not self.app_permission:
            return None
        try:
            r = self.git("config", "-z", "--get-regexp", r"^(url\..*\.(push)?insteadof|remote\..*\.(push)?url)$", timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            return REWRITE_UNCHECKED
        if r.returncode not in (0, 1):   # 1: no setting of this kind at all
            return REWRITE_UNCHECKED
        best = None
        for entry in r.stdout.decode("utf-8", "replace").split("\0"):
            key, sep, value = entry.partition("\n")
            if not sep:
                continue
            if key.lower().startswith("remote."):
                name, _dot, variable = key[7:].rpartition(".")
                if name == self.url and value.rstrip("/") != self.url.rstrip("/"):   # a remote set to the address itself changes nothing
                    best = (1 << 30, f"remote.{strip_login(name)}.{'pushurl' if variable.lower() == 'pushurl' else 'url'}")
                continue
            if not key.lower().startswith("url.") or not self.url.startswith(value):
                continue
            base, _dot, variable = key[4:].rpartition(".")
            if base + self.url[len(value):] == self.url:
                continue   # a rewrite to the same address changes nothing
            if best is None or len(value) > best[0]:
                best = (len(value), f"url.{strip_login(base)}.{'pushInsteadOf' if variable.lower() == 'pushinsteadof' else 'insteadOf'}")
        if best is None:
            return None
        return REWRITE_STOPPED.format(setting=best[1], url=strip_login(self.url))

    def is_backed_off(self, name):
        return name in self.backoff and self.round_no <= self.backoff[name][0]

    def back_off(self, name, why):
        """Skip a branch whose fetch failed or timed out for a growing number of rounds (1, 2, 4 ... 32); said in the state."""
        if name in self.mine:
            return
        step = min(self.backoff.get(name, [0, 0])[1] * 2 or 1, 32)
        self.backoff[name] = [self.round_no + step, step]  # skipped in the next `step` rounds
        self.warn(("backoff", name, step), f"{self.pre}{name} could not be fetched ({why}); skipped for the next {step} round(s)")

    def fetch(self, names, single=False):
        """Fetch these branches by exact name into the store; returns the ones that arrived. One that fails or times out
        is backed off from. `single`: one at a time, 30 seconds each, 60 in all (branches that failed before)."""
        got = set()
        if not names:
            return got

        def one(batch, timeout):
            specs = [f"+refs/heads/{self.pre}{n}:{REMOTE_REFS}{n}" for n in batch]
            try:
                return self.git("fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", "-q", "--",
                                self.url, *specs, timeout=timeout)
            except subprocess.TimeoutExpired:
                return None

        r = None
        if not single:
            r = one(names, 120)
            if r is not None and r.returncode == 0:
                for n in names:
                    self.backoff.pop(n, None)
                return set(names)
        end = time.time() + 60  # one by one, within a total time: a slow branch must not hold the round up
        for n in names:
            if time.time() > end:
                break
            r = one([n], 30)
            if r is not None and r.returncode == 0:
                got.add(n)
                self.backoff.pop(n, None)
            else:
                self.back_off(n, self.err(r) if r else "timed out")
            self.last_attempt[n] = self.round_no  # a try counts as a look, so a branch that cannot be fetched goes to the back of the line
        return got

    def names_in_use(self):
        """Copy names that installed (owner-checked) slips name (`copy = ...`) and the helpers of installed slips: those branches,
        and slips under those helpers, are looked at first. Join requests and everything else a branch holds earn no place."""
        d = os.path.join(self.root, "slips")
        out = set()
        try:
            names = [] if os.path.islink(d) else sorted(os.listdir(d))
        except OSError:
            names = []
        for n in [n for n in names if GIT_SLIP.fullmatch(n) and not n.endswith(".sig")][:MAX_SLIP_PAIRS * 2]:
            m = SLIP_HELPER.match(n)
            if m:
                out.add(m.group(1))
            oid = self.local_id(os.path.join(d, n), MAX_SLIP)
            if oid and oid not in self.copy_cache:
                data = read_regular(os.path.join(d, n), MAX_SLIP)
                c = COPY_LINE.search(data.decode("utf-8", "replace")) if data else None
                self.copy_cache[oid] = c.group(1) if c else None
            if oid and self.copy_cache.get(oid):
                out.add(self.copy_cache[oid])
        return out


    # ---- whether the plan may be pushed (a public repo publishes it; a person agrees once, in `start` or `join`)
    def kept_answer(self):
        """The kept answer (`--publish-file`, mode 0600, written by `start`/`join`), or None when there is none or it cannot be trusted."""
        try:
            st = os.stat(self.publish_path)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
                self.warn("publish-mode", f"{self.publish_path} is not a plain file of yours with mode 0600; its answer is ignored")
                return None
            with open(self.publish_path) as f:
                a = json.load(f)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            self.warn("publish-read", f"{self.publish_path} cannot be read; its answer is ignored")
            return None
        return a if isinstance(a, dict) and a.get("repo") == self.url and a.get("agreed_public") is True else None

    def publish_check(self):
        """Look at the repo anonymously (at start, then every `--visibility-every` seconds; every 30 seconds while no look has ever
        succeeded) and return why pushing must wait, or None. Cannot tell keeps the last good look; with none yet it holds."""
        if not self.publish_path or self.github is None:
            return None
        now = time.monotonic()
        gap = self.args.visibility_every if self.good_look else min(30.0, self.args.visibility_every)
        if self.visibility is None or now - self.visibility_at >= gap:
            self.visibility = repo_visibility(self.github, run=lambda cmd, env, timeout, cwd: self.run(cmd, timeout=timeout, env=env, cwd=cwd))
            self.visibility_at = now
            if self.visibility != "unknown":
                self.good_look = self.visibility
            self.state["repo_visibility"], self.state["repo_last_good_look"] = self.visibility, self.good_look
        if self.kept_answer() is not None or self.good_look == "private":
            self.state["publish_blocked"] = None
            return None
        if self.good_look == "public":
            why = (f"{self.url} is now public, so this bridge is not pushing the team's plan (it still fetches and reads). "
                   "A person must run ~/All-Nighter/start (or the join line used here) in the project to confirm that the plan may be public")
        else:
            why = (f"this bridge cannot yet tell whether {self.url} is public, so it is not pushing the team's plan (it still fetches and "
                   "reads); it tries again every 30 seconds. A person can run ~/All-Nighter/start (or the join line used here) in the project "
                   "and agree that the plan may be public")
        self.state["publish_blocked"] = why
        self.state["publish_blocked_rounds"] += 1
        self.log.line(event="warning", warning=why)  # said every round, not once
        return why

    # ---- how long this laptop waits between its pushes
    def laptops(self):
        """The number of laptops: the copies that installed machine slips (a `key` line and a `copy` line, no passkey) name; at least 1.
        Read from the slips folder every round, so it follows the slips."""
        d = os.path.join(self.root, "slips")
        try:
            names = [] if os.path.islink(d) else sorted(os.listdir(d))
        except OSError:
            names = []
        copies = set()
        for n in [n for n in names if GIT_SLIP.fullmatch(n) and not n.endswith(".sig")][:MAX_SLIP_PAIRS * 2]:
            oid = self.local_id(os.path.join(d, n), MAX_SLIP)
            if not oid:
                continue
            if oid not in self.laptop_cache:
                data = read_regular(os.path.join(d, n), MAX_SLIP)
                text = data.decode("utf-8", "replace") if data else ""
                c = COPY_LINE.search(text)
                machine = c and re.search(r"^key[ \t]*=", text, re.M) and not re.search(r"^passkey[ \t]*=", text, re.M)
                if len(self.laptop_cache) >= MAX_SLIP_CACHE:
                    self.laptop_cache.clear()
                self.laptop_cache[oid] = c.group(1) if machine else None
            if self.laptop_cache[oid]:
                copies.add(self.laptop_cache[oid])
        return max(1, len(copies))

    def marker_seen(self):
        """The marker's identity (time, size, inode) when `up` has left one, else None."""
        if not self.marker:
            return None
        try:
            st = os.lstat(self.marker)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino) if stat.S_ISREG(st.st_mode) else None

    def next_wait(self):
        """Seconds to wait before the next look at the remote: --every (5) while the team is active, --idle-every (30) when not."""
        if self.now() - self.last_active < self.args.active_window:
            return self.args.every
        return max(self.args.idle_every, self.args.every)

    def wait_next(self):
        """Wait out `next_wait()`, but end the wait the moment `up` leaves a new push marker (a signed record is waiting to go)."""
        end = self.now() + self.next_wait()
        while not self.stop.is_set():
            left = end - self.now()
            if left <= 0:
                return
            seen = self.marker_seen()
            if seen is not None and seen != self.marker_woke:
                self.marker_woke = seen
                self.last_active = self.now()
                return
            self.stop.wait(min(MARKER_POLL, left))

    def paced_out(self, copy, urgent):
        """True when this copy's last push was less than pace x laptops ago (a person's change, `urgent`, never waits)."""
        if urgent or copy not in self.last_push:
            return False
        return time.monotonic() - self.last_push[copy] < self.pace * self.laptops()

    # ---- our own branches (pushed first in every round)
    def sync_own(self, remote, names, urgent=False):
        pushed, overwritten = 0, False
        own, pend = self.refs(OWN_REFS), self.refs(PENDING_REFS)
        for copy in self.mine:
            files = self.own_files(copy)
            if not any(k in files for k in (f"{copy}.jsonl", f"joins/{copy}.json", f"release/{copy}.json")):
                continue  # nothing of this copy to share yet
            tree = self.make_tree(files)
            if remote is None:
                continue  # the remote did not answer: nothing to compare with; the next round catches up
            rsha = remote.get(copy)
            mine_ref, pend_ref = own.get(copy), pend.get(copy)
            ours = {x["commit"]: x for x in (pend_ref, mine_ref) if x}
            if rsha is None:
                if mine_ref:
                    self.state["deleted_rounds"] += 1
                    self.log.line(event="warning", warning=f"{self.pre}{copy} was deleted on the remote; this laptop pushes it again")
            elif rsha in ours:
                if ours[rsha]["tree"] == tree:
                    self.state["unchanged_skips"] += 1
                    if not mine_ref or mine_ref["commit"] != rsha:
                        self.git("update-ref", OWN_REFS + copy, rsha)
                    self.say(f"push {copy}", None)
                    continue
            else:
                got = self.fetch([copy])  # to read its tree and last message; the push below does not depend on this
                info = self.refs(REMOTE_REFS).get(copy) if got else None
                if info and info["commit"] == rsha and info["tree"] == tree:
                    self.state["unchanged_skips"] += 1
                    self.git("update-ref", OWN_REFS + copy, rsha)  # our push whose reply was lost, or the same files
                    self.say(f"push {copy}", None)
                    continue
                if mine_ref or pend_ref:
                    overwritten = True
                    self.state["overwritten_by_copy"][copy] = self.state["overwritten_by_copy"].get(copy, 0) + 1
                    self.log.line(event="warning", warning=f"{self.pre}{copy} was overwritten by someone else; this laptop puts its own files back")
                m = HOME_LINE.fullmatch(info["subject"]) if info and info["commit"] == rsha else None
                if m and m.group(1) != self.home:
                    self.state["other_home_rounds"] += 1
                    self.log.line(event="warning", warning=f"{self.pre}{copy}'s last commit names another home ({m.group(1)}): "
                                  "two homes use this copy name; this laptop pushes its own files anyway")
            if self.paced_out(copy, urgent):
                self.paced += 1  # something new to push, but the wait is not over: the next round looks again
                continue
            blockers = [f":refs/heads/{self.pre}{n}" for n in names if n.startswith(copy + "/")]
            if blockers:  # a branch under relate/<copy>/ stops relate/<copy> from existing: removed in its own push
                self.tried = True   # a deletion push is a push tried: the marker's once-only rule and the wait count it, failed or not
                try:
                    r = self.git("push", "-q", "--no-verify", "--", self.url, *blockers[:20], timeout=120)
                except subprocess.TimeoutExpired:
                    r = None
                self.last_push[copy] = time.monotonic()
                if r is None or r.returncode != 0:
                    self.say(f"push {copy}", f"branches under {self.pre}{copy}/ are in the way of {self.pre}{copy} and could not be removed "
                                             f"({self.err(r) if r else 'timed out'}); the next round tries again")
                    continue
            c = self.git("commit-tree", tree, "-m", f"relate-home {self.home}\n\n{self.pre}{copy}\n")
            if c.returncode != 0:
                raise RuntimeError(f"could not make the commit: {self.err(c)}")
            commit = c.stdout.decode().strip()
            self.git("update-ref", PENDING_REFS + copy, commit)
            self.tried = True
            try:
                r = self.git("push", "--force", "-q", "--no-verify", "--", self.url, f"{commit}:refs/heads/{self.pre}{copy}", timeout=120)
            except subprocess.TimeoutExpired:
                self.last_push[copy] = time.monotonic()
                self.say(f"push {copy}", "cannot reach the remote (the push timed out); work stays local and catches up when it is back")
                continue
            self.last_push[copy] = time.monotonic()  # the wait counts from the end of the push, so two pushes are never closer than the wait
            if r.returncode != 0:
                if not self.permission_gone(r):
                    said = self.push_failure(copy, r)
                    self.say(f"push {copy}", said)
                    # the app's connection line shows a refusal (no right to push here, a branch rule) in words; an outage is not one
                    self.state["push_problem"] = strip_login(GitBridge.err(r)) if said.startswith("the remote refused") else None
                continue
            self.say(f"push {copy}", None)
            self.state["push_problem"] = None
            self.git("update-ref", OWN_REFS + copy, commit)
            self.state["pushes"] += 1
            self.state["last_push_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())  # the app's "last sent" time
            pushed += 1
        if overwritten:
            self.state["overwritten_rounds"] += 1
        return pushed

    # ---- one round
    def round(self):
        t0 = time.time()
        self.fetched = False
        self.skipped = {}
        self.paced = 0
        self.tried = False  # a push of our own was tried in this round
        self.checks_left = MAX_SLIP_CHECKS
        try:
            self.state["rounds"] += 1
            self.round_no = self.state["rounds"]
            if os.path.islink(self.root) or not os.path.isdir(self.root):
                raise RuntimeError("the shared folder is gone; nothing copied")
            if any(os.path.lexists(os.path.join(self.root, n)) for n in FORBIDDEN):
                raise RuntimeError("the folder now holds copy.toml, keys or start.json; nothing copied")
            self.clear_locks()
            rewrite = self.rewrite_in_force()   # a rewrite added after join: no git network call this round
            self.say("rewrite", rewrite)
            listing = None if rewrite else self.list_remote()
            self.fetched = listing is not None
            valid, names = listing or ({}, [])
            paused = self.publish_check()
            marked = self.marker_seen()  # a signed record is waiting to go: this round pushes whatever the wait
            pushed = 0 if paused else self.sync_own(valid if listing else None, names, marked is not None)  # our own push comes first and never waits on the reading below
            # a person's change skips the wait once: the marker goes after the push was tried, even a failed one (the change itself
            # goes out at the next paced push, as the folder's content differs from the last push); with no push tried it stays
            if marked is not None and not paused and (self.tried or (listing and not any(k.startswith("push ") and v for k, v in self.said.items()))):
                if self.marker_seen() == marked:  # one left meanwhile is for the next round
                    with contextlib.suppress(OSError):
                        os.unlink(self.marker)
            local = self.refs(REMOTE_REFS)
            if listing:
                for n in [n for n in local if n not in valid]:
                    self.git("update-ref", "-d", REMOTE_REFS + n)  # a branch that is gone from the remote
                    local.pop(n)
            inuse = self.names_in_use()
            cur = {n: (valid[n] if n in valid else local.get(n, {}).get("commit")) for n in set(local) | set(valid)}
            cands = [n for n in cur if n not in self.mine and COPY_NAME.fullmatch(n)]
            held = [n for n in cands if self.is_backed_off(n)]  # kept out of every slot, the reserved ones too, until their turn
            if held:
                self.skipped["backed_off"] = len(held)
                cands = [n for n in cands if n not in held]

            def stale(n):  # changed since it was last read, or left with slip work undone
                return cur[n] != self.read_commit.get(n) or n in self.pending

            # copies named in installed slips first, then branches that changed, then the one looked at longest ago; but a
            # quarter of the reading slots (16 of 64) and of the fetch slots (4 of 16) always go to the branches looked at
            # longest ago, so no mass of branches can keep another out: every branch is read within ceil(N / 4) rounds
            main_n = MAX_BRANCHES - RESERVED_BRANCHES
            order = sorted(cands, key=lambda n: (n not in inuse, not stale(n), self.last_attempt.get(n, 0), n))
            main, rest = order[:main_n], order[main_n:]
            reserved = sorted(rest, key=lambda n: (self.last_attempt.get(n, 0), n))[:RESERVED_BRANCHES]
            if len(rest) > len(reserved):
                self.skipped["branches"] = len(rest) - len(reserved)
            order = main + reserved

            def needs(names):
                return [n for n in names if n in valid and local.get(n, {}).get("commit") != valid[n]]

            nm, nr = needs(main), needs(reserved)
            need = nm[:MAX_FETCHES - RESERVED_FETCHES] + nr[:RESERVED_FETCHES]
            spare = MAX_FETCHES - len(need)
            need += (nm[MAX_FETCHES - RESERVED_FETCHES:] + nr[RESERVED_FETCHES:])[:spare]
            if len(nm) + len(nr) > len(need):
                self.skipped["fetches"] = len(nm) + len(nr) - len(need)
            self.pending = set()
            taken = 0

            def phase(group, fetch_groups):
                """Fetch these branches (each group in its own call), then read and take in what arrived. The installed copies'
                branches go first, in a phase of their own, so slow or failing junk fetched later can never delay them."""
                nonlocal local, taken
                fetched = set()
                for names_, single in fetch_groups:
                    if names_:
                        fetched |= self.fetch(names_, single=single)
                if any(fetch_groups[i][0] for i in range(len(fetch_groups))):
                    local = self.refs(REMOTE_REFS)
                branches = {}
                for name in group:
                    info = local.get(name)
                    if not info or (cur.get(name) != info["commit"] and name not in fetched):
                        continue  # not here yet (not fetched this round): it keeps its place at the front of the line
                    self.last_attempt[name] = self.round_no
                    self.read_commit[name] = info["commit"]
                    if info["type"] != "commit" or not info["tree"]:
                        self.warn(("notcommit", name, info["commit"]), f"{self.pre}{name} is not a commit; skipped")
                        continue
                    branches[name] = self.tree_of(name, info)
                taken += self.take_slips(branches, inuse) + self.take_invites(branches) + self.take_pictures(branches) + self.take_files(branches)  # slips before records

            first = [n for n in order if n in inuse]
            others = [n for n in order if n not in inuse]
            phase(first, [([n for n in need if n in inuse], False)])
            phase(others, [([n for n in need if n not in inuse and n not in self.backoff], False),
                           ([n for n in need if n not in inuse and n in self.backoff], True)])  # ones that failed before: one at a time, last
            if taken or pushed or marked is not None:
                self.last_active = self.now()
            secs = round(time.time() - t0, 3)
            self.log.line(event="round", pulled=taken, pushed=pushed, paced=self.paced, fetched=self.fetched, seconds=secs)
            self.state["last_round_seconds"], self.state["skipped_last_round"] = secs, dict(self.skipped)
            if secs > SLOW_SECONDS or self.skipped:
                if secs > SLOW_SECONDS:
                    self.state["slow_rounds"] += 1
                self.state["last_slow_round"] = {"seconds": secs, "skipped": dict(self.skipped)}
                self.log.line(event="warning", warning=f"slow or capped round ({secs} s); left for later rounds: {dict(self.skipped) or 'nothing'}")
            problems = ([paused] if paused else []) + [v for k, v in self.said.items() if k == "fetch" or k.startswith("push ")]
            self.last_error = problems[0] if problems else None
            return not problems
        except Stopped:
            return False
        except Exception as e:
            self.last_error = f"round failed: {type(e).__name__}: {str(e)[:200]}"
            self.log.line(event="warning", warning=self.last_error, seconds=round(time.time() - t0, 3))
            return False
        finally:
            self.save_state()


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    log = Logger(args.log)
    bridge = (GitBridge if args.git else Bridge)(args, log)
    bridge.check_start()
    print(f"pid {os.getpid()}", flush=True)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: bridge.request_stop() if args.git else bridge.stop.set())
    if args.once:
        if bridge.round() or bridge.stop.is_set():
            return 0
        print(f"bridge.py: {bridge.last_error}", file=sys.stderr)
        return 1
    while not bridge.stop.is_set():
        bridge.round()
        if args.git:
            bridge.wait_next()
        else:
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
