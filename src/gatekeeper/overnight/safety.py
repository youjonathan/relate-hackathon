"""What keeps a helper from using the person's logins, and keeps the token out of files.

Pieces: `scrub_logins` takes the ways of logging in to git, GitHub and the package registries out of an
environment, `stored_token` reads the Claude token (never printed), `files_holding` and `history_holds` find
a secret in a worktree's files or in a branch's history so the run never commits or merges it, `git_args`
and `git_env` are how the run calls git inside a helper's folder (no hook of the helper's runs, and no setting a
helper can write into the shared `.git` folder that would change what a read of history shows), and
`sandboxed_command` wraps the test command in macOS's own sandbox (`sandbox-exec`)."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# `claude_token` (the stored Claude token's reader) lives in `tools/real-session`; that folder goes on the path to import it (claude.py does the same)
_REAL_SESSION = str(Path(__file__).resolve().parents[3] / "tools" / "real-session")
if _REAL_SESSION not in sys.path:
    sys.path.insert(0, _REAL_SESSION)

import claude_token  # noqa: E402

from .. import oscompat  # noqa: E402
from ..name import PRODUCT_NAME  # noqa: E402

LOGIN_NAMES = ("SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
               "GIT_ASKPASS", "SSH_ASKPASS", "NPM_TOKEN", "NODE_AUTH_TOKEN", "YARN_NPM_AUTH_TOKEN", "TWINE_PASSWORD",
               "PYPI_TOKEN", "CARGO_REGISTRY_TOKEN")
# Where the person's logins sit on disk, as paths under the home folder: no helper and no test command reads them
SECRET_HOME_PATHS = (".ssh", ".npmrc", ".netrc", ".config/gh", ".codex", ".aws", ".config/gcloud",
                     ".docker/config.json", "Library/Keychains", ".yarnrc.yml", ".pypirc", ".bunfig.toml",
                     ".cargo/credentials.toml", ".gem/credentials")
KEYCHAIN_SERVICE = "com.apple.SecurityServer"
# Mach services the test command may not look up (the Keychain, LaunchServices) and programs it may not start
DENIED_MACH_NAMES = ("com.apple.coreservices.launchservicesd", "com.apple.SecurityServer",
                     "com.apple.coreservices.appleevents")
DENIED_MACH_PREFIXES = ("com.apple.lsd.", "com.apple.securityd")
DENIED_EXEC = ("/bin/launchctl", "/usr/bin/open", "/usr/bin/osascript")
CACHE_FOLDER_NAME = "all-nighter-caches"
# the cache folders of the usual tools, pointed into the temporary folder (the sandbox allows writes only there)
CACHE_NAMES = ("UV_CACHE_DIR", "npm_config_cache", "XDG_CACHE_HOME", "PIP_CACHE_DIR", "YARN_CACHE_FOLDER")
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
# every git command the run makes inside a helper's or the integration folder: no hook of the helper's runs
# (a helper can write `core.hooksPath` into a file of the tree) and no repository-chosen program starts;
# `--no-optional-locks`: a read (`git status`) never takes the index lock, so a helper's own `git add` or
# `commit` at that moment is not refused
# (`--no-replace-objects`: a helper can write `refs/replace/<commit>` into the shared `.git` folder, and git would
# then show a clean copy in place of the real commit)
GIT_SAFE = ("--no-optional-locks", "--no-replace-objects", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")
# what a read of history or of changes adds: the shared `.git` folder's graft file (`info/grafts`) and shallow file
# can cut commits out of the history git walks (the shallow file is the copy the run saved at its start, else
# empty: `read_env`), and a `diff.<x>.textconv` or `diff.external` setting (with a `.git/info/attributes` line to
# pick it) runs a program and shows its output instead of the content, and a partial clone (`extensions.partialClone`
# with a `remote.<x>.uploadpack` setting) would start a program to fetch a missing blob (`GIT_NO_LAZY_FETCH`)
READ_ENV = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": "/dev/null", "GIT_SHALLOW_FILE": "/dev/null",
            "GIT_NO_LAZY_FETCH": "1"}
# set only for a read of history or changes, not for the run's other git commands
READ_ONLY_ENV = ("GIT_SHALLOW_FILE", "GIT_NO_LAZY_FETCH")
READ_DIFF = ("--no-textconv", "--no-ext-diff")
# settings of the shared `.git/config` that change what a read of history shows or that start a program: they are
# pinned on the command line for the history read (a command-line `-c` beats the config file)
READ_CONFIG = ("-c", "i18n.logOutputEncoding=UTF-8", "-c", "i18n.commitEncoding=UTF-8", "-c", "log.showRoot=true",
               "-c", "log.showSignature=false", "-c", "log.diffMerges=separate", "-c", "core.quotePath=false",
               "-c", "core.pager=cat", "-c", "color.ui=false", "-c", "diff.noprefix=false",
               "-c", "diff.mnemonicPrefix=false")
# an ssh that can use no key and no agent, and never asks
NO_KEY_SSH = ("ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -o IdentityAgent=none "
              "-o IdentityFile=/dev/null")

STOP_WAIT = 3  # seconds a stopped git gets after SIGTERM before SIGKILL

_UNSET = object()
_token = _UNSET


def scrub_logins(env) -> dict:
    """A new environment with git's, GitHub's and the package registries' logins taken out: no agent, no
    token, no prompt, an ssh with no key, no npm user config, and every git credential helper cleared for
    the process (an empty `credential.helper` resets the list, so the osxkeychain helper in the system and
    global config is not asked). Any `GIT_CONFIG_*` already there is kept; the new entries follow it."""
    out = {k: v for k, v in dict(env).items() if k not in LOGIN_NAMES}
    out["NPM_CONFIG_USERCONFIG"] = "/dev/null"
    out["GIT_TERMINAL_PROMPT"] = "0"
    out["GIT_SSH_COMMAND"] = NO_KEY_SSH
    try:
        count = int(out.get("GIT_CONFIG_COUNT") or 0)
    except ValueError:
        count = 0
    count = max(count, 0)
    out[f"GIT_CONFIG_KEY_{count}"] = "credential.helper"
    out[f"GIT_CONFIG_VALUE_{count}"] = ""
    out["GIT_CONFIG_COUNT"] = str(count + 1)
    return out


def stored_token() -> str | None:
    """The stored Claude token, read from the Keychain and kept in memory once a read succeeds; None when
    there is none (a failed read is not kept: the next call reads again). Never printed or logged."""
    global _token
    if _token is _UNSET:
        found = claude_token.read_token() or None
        if found is None:
            return None
        _token = found
    return _token


def git_args(*args: str) -> list[str]:
    """`git` with the safe configuration first, then `args`."""
    return ["git", *GIT_SAFE, *args]


def git_env(env=None) -> dict:
    """The environment for the run's own git commands: the logins scrubbed, replace objects and the graft
    file switched off (they change what a commit holds or which commits there are)."""
    out = scrub_logins(os.environ if env is None else env)
    out.update({k: v for k, v in READ_ENV.items() if k not in READ_ONLY_ENV})
    return out


def read_env(env=None, shallow_file=None) -> dict:
    """`git_env` for a read of history or changes (`history_holds`, the check of the hooks' own files): the
    shallow file is `shallow_file` (the copy of the project's own, saved when the run started; a helper's later
    change to `.git/shallow` is ignored), else empty (`/dev/null`: not shallow), so a helper cannot cut commits
    out of the history."""
    out = git_env(env)
    out.update(READ_ENV)
    if shallow_file:
        out["GIT_SHALLOW_FILE"] = str(shallow_file)
    return out


def save_shallow_file(project: Path, dest: Path) -> None:
    """Saves the project's own shallow file (a `git clone --depth` project has one) at `dest`, or an empty file
    when it has none, as it is now. Made when a run starts, before any helper exists."""
    dest = Path(dest)
    content = b""
    done = subprocess.run(git_args("-C", str(project), "rev-parse", "--git-path", "shallow"),
                          capture_output=True, text=True, env=git_env())
    if done.returncode == 0 and done.stdout.strip():
        found = Path(done.stdout.strip())
        found = found if found.is_absolute() else Path(project) / found
        try:
            content = found.read_bytes()
        except OSError:
            content = b""
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)


def _stop_group(pgid: int, proc: subprocess.Popen) -> None:
    """Stops a process group by the id noted at its start: SIGTERM first (git removes its lock files when it
    gets it), a few seconds' wait, then SIGKILL, and the process is reaped."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            oscompat.kill_group(pgid, sig)
        except (ProcessLookupError, PermissionError):
            if sig == signal.SIGTERM:
                proc.kill()
            break
        try:
            proc.wait(timeout=STOP_WAIT)
            time.sleep(0.2)  # the rest of the group follows its leader
        except subprocess.TimeoutExpired:
            continue
        try:
            oscompat.kill_group(pgid, 0)
        except (ProcessLookupError, PermissionError):
            break
    proc.communicate()


def run_limited(argv: list[str], env: dict, timeout: float | None, input: bytes | str | None = None,
                text: bool = False) -> subprocess.CompletedProcess:
    """`subprocess.run` with its own process group: past `timeout` seconds (None: no limit) the whole group is
    stopped by its id (SIGTERM, `STOP_WAIT` seconds, then SIGKILL, so git removes its `index.lock`) and
    reaped, leaving no process behind, and `subprocess.TimeoutExpired` is raised. Output is captured."""
    proc = oscompat.popen_group(argv, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=text)
    try:
        out, err = proc.communicate(input, timeout=timeout)
    except BaseException:
        _stop_group(proc.pid, proc)
        raise
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _lines(folder: Path, *args: str) -> list[str]:
    done = subprocess.run(git_args("-C", str(folder), *args), capture_output=True, text=True, env=git_env())
    return [line for line in done.stdout.split("\0") if line]


def _as_list(secret) -> list[str]:
    """`secret` (one text, or a list of them) as the texts long enough to count: a shorter one matches too much."""
    found = [secret] if isinstance(secret, str) else list(secret or ())
    return [s for s in found if s and len(s) >= 8 and "\n" not in s]


def files_holding(worktree: Path, secret) -> list[str]:
    """The staged or untracked files (not ignored) in `worktree` whose content holds `secret` (one text, or a
    list of them: any one counts), as paths relative to it. With no secret, none."""
    secrets = _as_list(secret)
    if not secrets:
        return []
    worktree = Path(worktree)
    found = set()
    # the secrets go in on standard input (`-f -`), one per line, never in an argument list another program could read
    done = subprocess.run(git_args("-C", str(worktree), "grep", "--cached", "-l", "-z", "-F", "-f", "-"),
                          input="\n".join(secrets) + "\n", capture_output=True, text=True, env=git_env())
    found.update(name for name in done.stdout.split("\0") if name)
    needles = [s.encode() for s in secrets]
    for name in _lines(worktree, "ls-files", "-z", "--others", "--exclude-standard"):
        try:
            data = (worktree / name).read_bytes()
        except OSError:
            continue
        if any(n in data for n in needles):
            found.add(name)
    return sorted(found)


# ---- the kit's private keys -------------------------------------------------------------------

KEY_TAIL = 32  # characters from the end of a key's base64 text that count as the key on their own


def config_folder() -> Path:
    """The kit's config folder (`~/.config/relate-hackathon`): `owner.key` is there."""
    return Path.home() / ".config" / PRODUCT_NAME


def saved_key_path(copy) -> Path | None:
    """The owner key's path as `start` saved it (`"key"` in `<home>/start.json`, the home being the copy's parent
    folder); None when there is no such file, it cannot be read or it names no path. The path need not exist."""
    if not copy:
        return None
    try:
        saved = json.loads((Path(copy).parent / "start.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = saved.get("key") if isinstance(saved, dict) else None
    return Path(value).expanduser() if isinstance(value, str) and value.strip() else None


def signin_folders(copy, home=None) -> list[Path]:
    """The folder of every sign-in in the laptop's signins file (`<kit home>/signins.json`, the copy folder's parent
    unless `home` is given): each holds a login, so a helper's tools and the merge's test command may not read any of
    them, the one the helper itself runs under included (Claude Code's own process reads its folder; the model's
    tools do not). A file that is missing or cannot be read gives none: it names no folder."""
    from .. import signins  # late: nothing else here needs it
    if not copy:
        return []
    try:
        entries = signins.load(Path(home) if home else Path(copy).parent)
    except signins.SignInError:
        return []
    return [Path(e["folder"]) for e in entries]


def key_folders(copy, home=None) -> list[Path]:
    """The folders and files a helper may not read: the copy's `keys/`, the kit's config folder, the owner key
    where `start` saved it (it can be outside both, given with `--key`) and every sign-in's folder
    (`signin_folders`)."""
    found = [Path(copy) / "keys", config_folder()]
    saved = saved_key_path(copy)
    if saved is not None and saved not in found:
        found.append(saved)
    for folder in signin_folders(copy, home):
        if folder not in found:
            found.append(folder)
    return found


def _key_needles(text: str) -> list[str]:
    """What counts as one key's text, each a single line: the base64 body of a PEM key on one line (what a
    copy of only the body, or the whole file, holds), the last `KEY_TAIL` characters of it (the part that is the
    secret itself, not the fixed start every key of its kind shares; it still matches when the body is wrapped
    on lines at least that long), and for any other private key file (an encrypted one is JSON) each run of
    32 or more base64 characters and the last `KEY_TAIL` of it. Not the key's armor lines (`-----BEGIN ...`):
    any key has those."""
    found = []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    body = "".join(line for line in lines if not line.startswith("-----"))
    for run in [body, *re.findall(r"[A-Za-z0-9+/=_-]{32,}", text)]:
        if len(run) >= KEY_TAIL:
            found += [run, run[-KEY_TAIL:]]
    return list(dict.fromkeys(found))


def key_texts(copy, config: Path | None = None) -> list[str]:
    """The strings that stand for the kit's private keys, from each file in the copy's `keys/` folder, each
    private key file in the config folder (subfolders too: `<name>/owner.key`; not `.pub` files) and the owner
    key where `start` saved it (`saved_key_path`), read now and never kept: a key added tonight counts. A folder
    or file that is not there or cannot be read gives nothing (a run with no keys is not an error). Never
    printed."""
    config = config_folder() if config is None else Path(config)
    paths = []
    try:
        paths = sorted(p for p in (Path(copy) / "keys").iterdir() if p.is_file()) if copy else []
    except OSError:
        pass
    try:
        paths += sorted(p for p in config.rglob("*") if p.is_file() and p.suffix != ".pub")
    except OSError:
        pass
    saved = saved_key_path(copy)
    if saved is not None:
        paths.append(saved)
    found = []
    for path in dict.fromkeys(paths):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        found += _key_needles(text)
    return list(dict.fromkeys(found))


def _needles(secret: str) -> list[bytes]:
    """The secret as bytes in the encodings a commit's raw text may be stored in."""
    raw = secret.encode()
    return [raw, secret.encode("utf-16-le"), secret.encode("utf-16-be"), secret.encode("utf-32-le"),
            secret.encode("utf-32-be")]


def history_holds(folder: Path, base: str, branch: str, secret: str, timeout: float | None = None,
                  strict: bool = False, shallow_file=None) -> bool:
    """Whether any commit in `base..branch` holds `secret` (see `history_finds`: this is one text in one
    group). With no secret, False."""
    return bool(history_finds(folder, base, branch, {"secret": secret}, timeout, strict, shallow_file))


def history_finds(folder: Path, base: str, branch: str, groups: dict, timeout: float | None = None,
                  strict: bool = False, shallow_file=None) -> set:
    """The names in `groups` (name -> a text, or a list of texts) that any commit in `base..branch` holds (any
    one text of a name counts), read two ways with the safe settings above, once for all of them. (1) The
    raw commit objects (`git rev-list`, then `git cat-file --batch`): every header (author, committer, any extra
    header or signature) and the message exactly as stored, searched as UTF-8, UTF-16 and UTF-32 bytes. (2) The
    text of `git log -p` with the settings that change it pinned (`READ_CONFIG`, `--encoding=UTF-8`,
    `--no-show-signature`, `--diff-merges=separate`, root commits shown, no text conversion and no outside diff
    program): the message decoded, the author and committer names and emails, the file names and every added
    line, binary files as text, a merge commit's changes against each parent. Read here in Python: a secret
    is never in an argument. A text shorter than 8 characters (or with a line break in it) is left out; with
    nothing left, the empty set. `timeout` (seconds) is for the whole read: past it
    `subprocess.TimeoutExpired` is raised (the git process group is killed); `strict` raises `RuntimeError` when
    git fails (otherwise a failed read is an empty history). `shallow_file` is `read_env`'s."""
    groups = {name: _as_list(texts) for name, texts in groups.items()}
    groups = {name: texts for name, texts in groups.items() if texts}
    if not groups:
        return set()
    deadline = None if timeout is None else time.monotonic() + timeout

    def left() -> float | None:
        if deadline is None:
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired("git", timeout)
        return remaining

    env = read_env(shallow_file=shallow_file)
    where = ["-C", str(folder)]
    listed = run_limited(git_args(*where, "rev-list", f"{base}..{branch}"), env, left(), text=True)
    if listed.returncode != 0:
        if strict:
            raise RuntimeError("git could not read the history")
        return set()
    found: set = set()
    ids = [line for line in listed.stdout.split() if line]
    if ids:
        raw = run_limited(git_args(*where, "cat-file", "--batch"), env, left(), input=("\n".join(ids) + "\n").encode())
        if raw.returncode != 0 and strict:
            raise RuntimeError("git could not read the history")
        found |= {name for name, texts in groups.items()
                  if any(n in raw.stdout for text in texts for n in _needles(text))}
    if len(found) == len(groups):
        return found
    done = run_limited(git_args(*READ_CONFIG, *where, "log", "-p", "-a", "--diff-merges=separate", "--no-renames",
                                *READ_DIFF, "--no-show-signature", "--no-color", "--encoding=UTF-8",
                                "--format=%H%n%an%n%ae%n%cn%n%ce%n%B", f"{base}..{branch}"), env, left())
    if strict and done.returncode != 0:
        raise RuntimeError("git could not read the history")
    return found | {name for name, texts in groups.items() if any(t.encode() in done.stdout for t in texts)}


def hide_in_file(path: Path, copy=None) -> bool:
    """Rewrites the text file `path` with the stored Claude token as `[token]` and each private key of the kit
    (`key_texts` of `copy`, read now) as `[key]`, as the stream is. For a log a helper can read (the merge's
    `tests.txt`). True when it changed the file; a file that is not there or cannot be read or written is left
    alone."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return False
    token = stored_token()
    pairs = [(t, "[key]") for t in key_texts(copy)] + ([(token, "[token]")] if token else [])
    new = text
    for secret, marker in sorted(pairs, key=lambda p: -len(p[0])):
        new = new.replace(secret, marker)
    if new == text:
        return False
    try:
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(new, encoding="utf-8", errors="surrogateescape")
        tmp.replace(path)
    except OSError:
        return False
    return True


# ---- the test command's own sandbox -----------------------------------------------------------

def _quoted(path) -> str:
    return json.dumps(str(path))  # a JSON string is a valid sandbox-profile string


def _kit_copy(worktree: Path) -> Path | None:
    """The copy the project's kit file names (it is in the shared git folder, read from any folder of the
    project), None when there is no kit."""
    from .. import hooks  # late: `hooks` is a large module and nothing else here needs it
    values = hooks.read_kit(worktree) or {}
    return Path(values["RELATE_COPY"]) if values.get("RELATE_COPY") else None


def sandbox_profile(worktree: Path, home: Path | None = None, temp: Path | None = None, extra_write=(),
                    copy=None) -> str:
    """The `sandbox-exec` profile for the test command: everything allowed except what follows. The
    network is closed apart from this computer's own address and Unix sockets under `worktree` and `temp`
    (the run gives each test command a temporary folder of its own, so no other program's socket is there); the person's logins on disk (`SECRET_HOME_PATHS` under `home`) cannot be read; the
    Keychain, LaunchServices, Apple events and the security daemon cannot be looked up and no launchd job
    can be made, nor can the kit's private keys (`key_folders` of `copy`, else of the copy the project's kit file
    names; the config folder always): the test command runs helper-written code; `launchctl`, `open`, `osascript`
    and `docker` cannot be started; writes go only to `worktree`'s files, `$TMPDIR` (`temp`) and the devices
    a program needs (`extra_write` adds folders), never to the git folder (`worktree/.git`, or the git
    folder a linked worktree points to), so the test command cannot move the integration branch."""
    home = Path(home) if home else Path.home()
    temp = Path(temp) if temp else Path(tempfile.gettempdir())
    allowed = {os.path.realpath(p) for p in (worktree, temp, *extra_write)} | {str(p) for p in (worktree, temp, *extra_write)}
    sockets = {os.path.realpath(p) for p in (worktree, temp)} | {str(p) for p in (worktree, temp)}
    lines = ["(version 1)", "(allow default)",
             "(deny network*)",
             '(allow network* (remote ip "localhost:*"))',
             '(allow network-bind (local ip "localhost:*"))',
             '(allow network-inbound (local ip "localhost:*"))']
    for path in sorted(sockets):
        lines.append(f"(allow network* (remote unix-socket (subpath {_quoted(path)})))")
        lines.append(f"(allow network* (local unix-socket (subpath {_quoted(path)})))")
    for name in DENIED_MACH_NAMES:
        lines.append(f"(deny mach-lookup (global-name {_quoted(name)}))")
    for prefix in DENIED_MACH_PREFIXES:
        lines.append(f"(deny mach-lookup (global-name-prefix {_quoted(prefix)}))")
    lines.append("(deny job-creation)")  # no launchd job: nothing the test command starts outlives it
    execs = " ".join(f"(literal {_quoted(p)})" for p in DENIED_EXEC)
    lines.append(f'(deny process-exec {execs} (regex #"/docker[^/]*$"))')
    for rel in SECRET_HOME_PATHS:
        for base in {str(home / rel), os.path.realpath(home / rel)}:
            lines.append(f"(deny file-read* (subpath {_quoted(base)}))")
    copy = copy or _kit_copy(worktree)
    for key_path in key_folders(copy) if copy else [config_folder()]:
        for base in {str(key_path), os.path.realpath(key_path)}:
            lines.append(f"(deny file-read* (subpath {_quoted(base)}))")
    lines.append("(deny file-write*)")
    for path in sorted(allowed):
        lines.append(f"(allow file-write* (subpath {_quoted(path)}))")
    lines.append('(allow file-write* (literal "/dev/null") (literal "/dev/dtracehelper") (regex #"^/dev/tty") '
                 '(regex #"^/dev/fd/"))')
    guarded = {str(Path(worktree) / ".git"), os.path.realpath(Path(worktree)) + "/.git"}
    git_dir = git_dir_of(worktree)
    if git_dir:
        guarded |= {git_dir, os.path.realpath(git_dir)}
    for path in sorted(guarded):  # after the allows: the last matching rule wins
        lines.append(f"(deny file-write* (subpath {_quoted(path)}))")
    return "\n".join(lines) + "\n"


def cache_env(temp: Path | None = None) -> dict:
    """The environment names the usual tools keep their caches under, each pointed at a folder inside the
    temporary folder (made here), so `uv run`, `npm`, `pip` and `yarn` do not need a write outside it."""
    temp = Path(temp) if temp else Path(tempfile.gettempdir())
    base = temp / CACHE_FOLDER_NAME
    base.mkdir(parents=True, exist_ok=True)
    return {name: str(base / name.lower()) for name in CACHE_NAMES}


def git_dir_of(worktree: Path) -> str | None:
    """The folder git keeps a worktree's own state in (outside the worktree for a linked one), or None."""
    done = subprocess.run(git_args("-C", str(worktree), "rev-parse", "--absolute-git-dir"),
                          capture_output=True, text=True, env=git_env())
    return done.stdout.strip() or None if done.returncode == 0 else None


def sandboxed_command(command: str, worktree: Path, home: Path | None = None, temp: Path | None = None,
                      copy=None) -> list[str] | None:
    """The argument list that runs the shell command `command` under `sandbox-exec` with `sandbox_profile`, or
    None when this computer has no `sandbox-exec`."""
    if not os.access(SANDBOX_EXEC, os.X_OK):
        return None
    return [SANDBOX_EXEC, "-p", sandbox_profile(worktree, home, temp, copy=copy), "/bin/sh", "-c", command]
