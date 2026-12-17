"""Committing a helper's work and merging it into the integration branch when the tests pass."""
from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .. import oscompat
from . import layout, prompt, safety

# What a helper's branch may not change: the hooks' own files. A change makes a card, never a merge.
HOOK_FILES = (".relate-hook", ".claude/settings.json", ".claude/settings.local.json")
HOOK_FOLDERS = (".codex/",)
NOT_A_HELPER_CALL = "a call the run does not let a helper make"
NO_TEST = "no test command was given, so nothing merges"
CHANGED_STATE_QUESTION = "The test command changed the integration branch's git state, so nothing was merged."
CHECKS_CHANGED_STATE_QUESTION = "A demo step test changed the integration branch's git state, so nothing was merged."  # stand-in words (picks page)
REFUSED_MARKS = ("Operation not permitted", "deny(1)")  # what the sandbox's refusal looks like in a test log
FALLBACK_IDENTITY = {"user.name": layout.DISPLAY, "user.email": "all-nighter@localhost"}


COMMITTING = ("commit", "merge", "revert", "cherry-pick", "rebase", "am", "pull", "stash")


GIT_TIMEOUT = 120  # seconds any one read of the safety check may take
STOP_WAIT_SECONDS = 3  # seconds a stopped test command's group leader gets to exit after each signal
POLL_EVERY = 1.0  # seconds between the runner's checks while a merge's test command runs
HISTORY_TIMEOUT = 300  # seconds the history read of the safety check may take


def _timed_out(folder: Path, args, seconds) -> subprocess.CompletedProcess:
    done = subprocess.CompletedProcess(["git", "-C", str(folder), *args], 124, "",
                                       f"fatal: git took too long (more than {seconds:g} seconds) and was stopped")
    done.timed_out = True
    return done


def _slow(done: subprocess.CompletedProcess) -> None:
    """Raises `CouldNotCheck` for a git call `_git` stopped for taking too long."""
    if getattr(done, "timed_out", False):
        raise CouldNotCheck("git took too long")


def _git(folder: Path, *args: str, identity: bool = False, read: bool = False, timeout: float | None = None,
         shallow_file=None) -> subprocess.CompletedProcess:
    """A git command in `folder`, with no hook of the folder's running (`core.hooksPath=/dev/null`: a
    helper can write its own) and no login in the environment. A command that makes a commit (a merge, even
    with `--no-commit`, a revert and the like) uses the run's fallback name and email when git has none.
    With `read=True` (a read of history or of changes the safety check relies on) the shallow file is the one
    the run saved (`shallow_file`), else empty, and lazy fetching is off (`safety.read_env`), and the read has
    a time limit (`timeout` seconds, else `GIT_TIMEOUT`): one that runs past it is stopped with its whole
    process group (SIGTERM, then SIGKILL, so git removes its lock) and returns exit code 124 with `.timed_out`
    true and a plain line in `stderr`, which callers treat as any failure. A call that is not a read has no
    time limit (the commit of a helper's work and the merge itself may take as long as they take) unless
    `timeout` is given."""
    seconds = (GIT_TIMEOUT if read else None) if timeout is None else timeout
    env = safety.read_env(shallow_file=shallow_file) if read else safety.git_env()
    pre = ()
    verbs = [a for a in args if not a.startswith("-") and "=" not in a][:1]
    try:
        if identity or (verbs and verbs[0] in COMMITTING):
            # git's own `EMAIL` is a fallback below `user.email`, but a `-c user.email=` would beat it: so an
            # email in git's config is kept, and a non-empty `EMAIL` is passed on as `-c user.email=` (git ignores
            # `EMAIL` under `user.useConfigOnly`, and `-c` is accepted there; `GIT_AUTHOR_*` and `GIT_COMMITTER_*`
            # beat `-c`, so they still win)
            fallback = dict(FALLBACK_IDENTITY)
            if env.get("EMAIL", "").strip():
                fallback["user.email"] = env["EMAIL"].strip()
            missing = [key for key in fallback if not safety.run_limited(
                safety.git_args("-C", str(folder), "config", key), env, seconds, text=True).stdout.strip()]
            pre = tuple(part for key in missing for part in ("-c", f"{key}={fallback[key]}"))
        return safety.run_limited(["git", *safety.GIT_SAFE, *pre, "-C", str(folder), *args], env, seconds, text=True)
    except subprocess.TimeoutExpired:
        return _timed_out(folder, args, seconds)


def _head(folder: Path) -> str | None:
    done = _git(folder, "rev-parse", "HEAD")
    return done.stdout.strip() if done.returncode == 0 else None


def _reason_line(done: subprocess.CompletedProcess, none: str) -> str:
    """The line that says why a git command failed: its first line starting `fatal:` or `error:` (it names a
    leftover lock file; the words after it differ between git versions), else its last line."""
    lines = (done.stderr or done.stdout).strip().splitlines()
    fatal = [line for line in lines if line.startswith(("fatal:", "error:"))]
    return fatal[0] if fatal else lines[-1] if lines else none


def _key_texts(folder: Path) -> list[str]:
    """The texts that stand for the kit's private keys (`safety.key_texts`), the copy being the one the project's
    kit file names (it is in the shared git folder, read from any folder of the project). Nothing when the
    kit or the keys are not there."""
    values = layout.hooks.read_kit(folder) or {}
    return safety.key_texts(values.get("RELATE_COPY") or None)


def commit_wip(worktree: Path, message: str, secret_files: list | None = None,
               problems: list | None = None, key_files: list | None = None) -> str | None:
    """Commits everything in the worktree (`git add -A` follows `.gitignore` and `.git/info/exclude`, where
    the hooks' state folders are), except any file holding the stored Claude token: those are unstaged
    (`git reset -q -- <file>`), left in the folder uncommitted, and their names are appended to
    `secret_files` (the out-parameter the runner reads to make a card). The same for a file holding the text of
    a private key the kit stores (each key in the copy's `keys/` folder, `owner.key` in the config folder: see
    `safety.key_texts`), named in `key_files` when that out-parameter is given, else in `secret_files`. With no
    stored token the token check is skipped. Uses the project's name and email, else All-Nighter's for that one commit. Returns the commit
    id, None when there was nothing to commit or the commit failed; a failed `git add`, `git diff` or commit also appends git's reason (its first `fatal:` or `error:` line, else its last) to
    `problems` (the out-parameter), so a caller can tell the two apart."""
    worktree = Path(worktree)
    added = _git(worktree, "add", "-A")
    if added.returncode != 0:
        if problems is not None:
            problems.append(_reason_line(added, "git add gave no reason"))
        return None
    token = safety.stored_token()
    if token:
        held = safety.files_holding(worktree, token)
        for name in held:
            _git(worktree, "reset", "-q", "--", name)
        if held and secret_files is not None:
            secret_files.extend(held)
    texts = _key_texts(worktree)
    if texts:
        keyed = safety.files_holding(worktree, texts)
        for name in keyed:
            _git(worktree, "reset", "-q", "--", name)
        out = key_files if key_files is not None else secret_files
        if keyed and out is not None:
            out.extend(keyed)
    staged = _git(worktree, "diff", "--cached", "--quiet")
    if staged.returncode == 0:
        return None
    if staged.returncode > 1:
        if problems is not None:
            problems.append(_reason_line(staged, "git diff gave no reason"))
        return None
    done = _git(worktree, "-c", "commit.gpgsign=false", "commit", "--no-verify", "-q", "-m", message, identity=True)
    if done.returncode != 0:
        if problems is not None:
            problems.append(_reason_line(done, "git gave no reason"))
        return None
    return _head(worktree)


def branch_state(worktree: Path) -> dict:
    """Returns {"last_commit","last_commit_at" (UTC ISO),"uncommitted": int} for the worktree: the number
    of changed or untracked files."""
    worktree = Path(worktree)
    at = None
    stamp = _git(worktree, "log", "-1", "--format=%cI").stdout.strip()
    if stamp:
        at = datetime.fromisoformat(stamp).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    status = _git(worktree, "status", "--porcelain=v1", "-uall").stdout
    return {"last_commit": _head(worktree), "last_commit_at": at,
            "uncommitted": len([line for line in status.splitlines() if line.strip()])}


def _abort(folder: Path) -> None:
    if _git(folder, "merge", "--abort").returncode != 0:
        _git(folder, "reset", "--hard", "HEAD")  # the run's own worktree: nothing of anyone's is in it


def _clean(folder: Path) -> None:
    """After a failed or timed-out run: what the tests changed or made in the integration worktree goes
    (it is the run's own, so nothing of anyone's is in it)."""
    _git(folder, "reset", "--hard", "HEAD")
    _git(folder, "clean", "-fdq")


def _stop_group(pgid: int, proc: subprocess.Popen) -> None:
    """Stops a process group by the id noted at its start: a polite stop, then a hard one."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            oscompat.kill_group(pgid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=STOP_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            continue
        time.sleep(0.2)  # the rest of the group follows its leader
        try:
            oscompat.kill_group(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return


def temp_folder_for(log_path: Path) -> Path:
    """The temporary folder of one test command: a short one (`an-` and random letters) under the system's
    temporary folder, made here and removed after the command ends. Short because a Unix socket's path may not
    pass 103 characters on macOS, and one under the kit home does. The sandbox allows writes and Unix sockets
    only there and in the worktree, so none of the person's other programs' sockets (Chrome, VS Code,
    Discord) are in reach. `log_path` is unused: the folder is not beside the log."""
    return Path(tempfile.mkdtemp(prefix="an-"))


def command_env(temp: Path, boxed: bool) -> dict:
    """The environment of the test command: no login, no `PYTHONSAFEPATH` and no `PYTHONPATH` (the run's own,
    which the root script and the runner set for themselves: a test must import the project's code the way
    the project's own command does), `TMPDIR` the command's own folder, and under the sandbox the caches too."""
    env = {**safety.scrub_logins(os.environ), "DO_NOT_TRACK": "1", "TMPDIR": str(temp)}
    for name in ("PYTHONSAFEPATH", "PYTHONPATH"):
        env.pop(name, None)
    if boxed:  # the sandbox allows writes only in the worktree and the temporary folder: caches go there
        env.update(safety.cache_env(temp))
    return env


def _run_tests(test_cmd: str, cwd: Path, timeout_min, log_path: Path, argv: list | None = None,
               temp: Path | None = None, poll=None, extra_env: dict | None = None) -> bool | None:
    """True passed, False failed, None ran past the limit. Its own process group; the output goes to the log.
    With `argv` (`safety.sandboxed_command`) that list runs instead of the bare shell command. `poll` is called
    about once a second while the command runs: the runner's stop-time and cap checks, which must not wait for it.
    `extra_env` (a dict) is added to the command's environment after `command_env`, so it wins."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    own = temp is None
    temp = temp or temp_folder_for(log_path)
    try:
        return _run_in(test_cmd, cwd, timeout_min, log_path, argv, temp, poll, extra_env)
    finally:
        if own:
            shutil.rmtree(temp, ignore_errors=True)


def run_boxed(command: str, tree: Path, timeout_min, log_path: Path, poll=None, copy=None,
              extra_env: dict | None = None) -> bool | None:
    """Runs `command` in `tree` the way the merge runs the test command: its own temporary folder (removed after),
    under `sandbox-exec` when this computer has it (bare when not), its own process group, the time limit, its
    output appended to `log_path` after a `$ command` line. True when it exits 0, False when it fails, None when
    it ran past `timeout_min`. `extra_env` is added to its environment. It never raises for a command that fails."""
    temp = temp_folder_for(log_path)
    try:
        argv = safety.sandboxed_command(str(command), Path(tree), temp=temp, copy=copy)
        return _run_tests(str(command), Path(tree), timeout_min, log_path, argv, temp, poll, extra_env)
    except OSError:
        return False
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _run_in(test_cmd: str, cwd: Path, timeout_min, log_path: Path, argv: list | None, temp: Path,
            poll=None, extra_env: dict | None = None) -> bool | None:
    with open(log_path, "ab") as log:
        log.write(f"$ {test_cmd}\n".encode())
        log.flush()
        # the helpers' code runs here: with no git or GitHub login, as for the helpers themselves
        env = command_env(temp, bool(argv))
        if extra_env:
            env.update(extra_env)
        proc = oscompat.popen_group(argv or test_cmd, shell=argv is None, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=env)
        pgid = proc.pid
        end = time.monotonic() + float(timeout_min) * 60
        while True:
            try:
                code = proc.wait(timeout=max(0.0, min(POLL_EVERY if poll else end - time.monotonic(),
                                                      end - time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() >= end:
                    _stop_group(pgid, proc)
                    log.write(f"\n[stopped: ran past {timeout_min} minutes]\n".encode())
                    return None
                try:
                    poll()
                except Exception:  # the runner's checks are a help here; a failure must not end the tests
                    pass
        _stop_group(pgid, proc)  # anything the tests left running in the group
        return code == 0


def _refused_in_log(log_path: Path, start: int) -> bool:
    """Whether the part of the test log written since byte `start` shows the sandbox refusing something."""
    try:
        with open(log_path, "rb") as log:
            log.seek(start)
            text = log.read().decode("utf-8", errors="replace")
    except OSError:
        return False
    return any(mark in text for mark in REFUSED_MARKS)


def _tree_id(tree: Path) -> str | None:
    """The id of what the index holds now (`git write-tree`): what the merge commit would hold."""
    done = _git(tree, "write-tree")
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def _git_state_kept(tree: Path, branch_ref: str | None, before: str | None, merge_head: str | None, tip: str | None,
                    staged: str | None = None) -> bool:
    """Whether, after the tests, the integration worktree is still on its branch, at the commit it had before
    the merge, with the merge still pending for the helper's branch's tip, and the index holding what it
    held before (`staged`, from `_tree_id`: a `git add` by the test command changes what is merged)."""
    now_ref = _git(tree, "symbolic-ref", "-q", "HEAD").stdout.strip() or None
    pending = _git(tree, "rev-parse", "-q", "--verify", "MERGE_HEAD")
    return (now_ref == branch_ref and _head(tree) == before and pending.returncode == 0
            and pending.stdout.strip() == merge_head == tip and _tree_id(tree) == staged)


def _restore(tree: Path, branch_ref: str | None, before: str | None) -> None:
    """Puts the integration worktree back on its branch at its old commit, then drops the merge and what
    the tests changed. The branch comes first: a reset made while HEAD names another branch would move that one."""
    if branch_ref:
        _git(tree, "symbolic-ref", "HEAD", branch_ref)
    if before:
        _git(tree, "reset", "--hard", before)
    _git(tree, "clean", "-fdq")


HOOKS_REASON = "it changes the hooks' own files: "
TOKEN_REASON = "a commit of it holds the stored Claude token"
KEYS_REASON = "a commit of it holds a private key of the kit"
NO_TOKEN_READ = ("the stored Claude token could not be read from the Keychain, so its history could not be "
                 "checked for it")
NOT_CHECKED = "it could not be checked for the stored Claude token or for changes to the hooks' own files"


class CouldNotCheck(Exception):
    """The branch could not be checked for the token and the hooks' own files: git failed, took too long, the
    branch or its start commit is not there, or the stored token could not be read though this run's helpers
    ran under it. The text is plain words, never a token."""


def _resolve(folder: Path, name: str, shallow_file=None) -> str | None:
    """The id of the commit `name` stands for, else None. Raises `CouldNotCheck` when git takes too long."""
    done = _git(folder, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}", read=True, shallow_file=shallow_file)
    _slow(done)
    return done.stdout.strip() or None if done.returncode == 0 else None


def _commit_exists(folder: Path, name: str, shallow_file=None) -> bool:
    return _resolve(folder, name, shallow_file) is not None


def branch_tip(folder: Path, branch: str) -> str | None:
    """The commit id `branch` points at now, else None (also when git cannot say or takes too long)."""
    try:
        return _resolve(Path(folder), branch)
    except CouldNotCheck:
        return None


def token_expected(settings) -> bool:
    """Whether Claude helpers ran under the stored token in a run with these settings (`settings.claude`
    true and the command not a stand-in): then a token that cannot be read now is a check that could not be
    made, never a clean one."""
    from . import claude  # not at the top: claude.py does not import this file, but keep the two apart
    if not isinstance(settings, dict) or not settings.get("claude"):
        return False
    return not claude.is_standin(str(settings.get("claude_cmd") or ""))


def saved_start(log_path: Path | None) -> tuple[str | None, bool]:
    """(where a helper's branch started, whether the run's helpers used the stored token), from what the run
    saved and a helper cannot write: `start_commit` in the helper's record (the commit its branch was made
    from; for an older record, the run's `base_commit`), found from the helper's test log
    (`<run folder>/helpers/<nn>/tests.txt`). (None, False) when no record is found."""
    if not log_path:
        return None, False
    folder = Path(log_path).parent
    record = layout.read_json(folder / "record.json")
    run_json = layout.read_json(folder.parent.parent / "run.json")
    record = record if isinstance(record, dict) else {}
    run_json = run_json if isinstance(run_json, dict) else {}
    start = record.get("start_commit") or run_json.get("base_commit")
    return (start if isinstance(start, str) and start else None), token_expected(run_json.get("settings"))


def saved_shallow(log_path: Path | None) -> str | None:
    """The copy of the project's shallow file the run saved when it started (`layout.SHALLOW_AT_START` in the run
    folder), found from a helper's test log (`<run folder>/helpers/<nn>/tests.txt`); None when there is none
    (then the reads treat the project as not shallow)."""
    if not log_path:
        return None
    found = Path(log_path).parent.parent.parent / layout.SHALLOW_AT_START
    return str(found) if found.is_file() else None


LINK_MODES = ("120000", "160000")  # a symbolic link, a submodule: both can stand for another folder
HOOK_ROOTS = (".claude", ".codex", ".relate-hook")


def _folded(path: str) -> str:
    """`path` as this Mac's disk compares names: decomposed, with case folded (`ſ`, the long s, counts as `s`)."""
    return unicodedata.normalize("NFD", path).casefold()


HOOK_FILES_FOLDED = tuple(_folded(name) for name in HOOK_FILES)
HOOK_FOLDERS_FOLDED = tuple(_folded(name) for name in HOOK_FOLDERS)


def _is_hook_path(path: str) -> bool:
    """Whether `path` is one of the hooks' own files, compared without regard to case or accents (this Mac's disk
    does not tell `.CLAUDE/Settings.json` or `.claude/ſettings.json` from `.claude/settings.json`)."""
    low = _folded(path)
    return low in HOOK_FILES_FOLDED or low.startswith(HOOK_FOLDERS_FOLDED) or low.startswith(".relate-hook/")


def _is_hook_link(path: str, old_mode: str, new_mode: str) -> bool:
    """Whether the change adds, changes or removes a link (or submodule) at or under `.claude`, `.codex` or
    `.relate-hook`: a link there can stand for another folder, so what lands in it lands in the hooks' own place."""
    low = _folded(path)
    return (old_mode in LINK_MODES or new_mode in LINK_MODES) and any(
        low == root or low.startswith(root + "/") for root in HOOK_ROOTS)


def _hook_files_changed(tree: Path, branch: str, base: str = "HEAD", shallow_file=None) -> list[str]:
    """The hooks' own files the branch changes since `base` (the commit it started from; `HEAD` of the folder
    unless one is given): the files named in `HOOK_FILES` and under `HOOK_FOLDERS`, compared without regard to
    case, and any link or submodule added, changed or removed at or under `.claude`, `.codex` or
    `.relate-hook`. Read with the safe settings (no replace objects, no graft file, no text conversion, no
    outside diff program). Raises `CouldNotCheck` when git cannot list them or takes too long."""
    done = _git(tree, "diff", "--raw", "--no-abbrev", "--no-renames", "--ignore-submodules=none", *safety.READ_DIFF,
                "-z", f"{base}...{branch}", read=True, shallow_file=shallow_file)
    _slow(done)
    if done.returncode != 0:
        raise CouldNotCheck("git could not list what the branch changes")
    parts = [p for p in done.stdout.split("\0")]
    found = set()
    i = 0
    while i + 1 < len(parts):  # `:old new oldsha newsha status` NUL `path` NUL
        meta, path = parts[i], parts[i + 1]
        i += 2
        fields = meta.lstrip(":").split()
        if len(fields) < 5:
            continue
        if _is_hook_path(path) or _is_hook_link(path, fields[0], fields[1]):
            found.add(path)
    return sorted(found)


def _history_holds(folder: Path, start: str, branch: str, expected: bool, shallow_file=None) -> str | None:
    """`TOKEN_REASON` when a commit in `start..branch` holds the stored token, else `KEYS_REASON` when one holds
    the text of a private key the kit stores (`safety.key_texts`), else None; one read of the history for both
    (within `HISTORY_TIMEOUT`). With no token readable: the token is not looked for when this run's helpers
    did not use one, `CouldNotCheck` when they did. No keys to find (no kit keys) is not an error. Raises
    `CouldNotCheck` for a git failure or a read past `HISTORY_TIMEOUT`."""
    token = safety.stored_token()
    if not token and expected:
        raise CouldNotCheck(NO_TOKEN_READ)
    try:
        found = safety.history_finds(folder, start, branch, {"token": token, "keys": _key_texts(folder)},
                                     timeout=HISTORY_TIMEOUT, strict=True, shallow_file=shallow_file)
    except subprocess.TimeoutExpired:
        raise CouldNotCheck("reading its history took too long") from None
    except RuntimeError:
        raise CouldNotCheck("git could not read its history") from None
    return TOKEN_REASON if "token" in found else KEYS_REASON if "keys" in found else None


def unsafe_check(folder: Path, branch: str, integration: str, fallback_start: str | None = None,
                 start: str | None = None, expected_token: bool = False,
                 shallow_file=None) -> tuple[str | None, str]:
    """`(reason, tip)`: why `branch` must not be merged as it is (else None), and the commit id the branch
    pointed at when it was read. The branch is looked up by name once; both checks read that commit, so the
    answer is for exactly that commit. See `unsafe_reason` for the rest."""
    folder = Path(folder)
    if not folder.is_dir():
        raise CouldNotCheck("the project's folder is not there")
    tip = _resolve(folder, branch, shallow_file) if branch else None
    if not tip:
        raise CouldNotCheck("the branch is not in the project's repository")
    start = start or fallback_start or ""
    found = _resolve(folder, start, shallow_file) if start else None
    if not found:
        raise CouldNotCheck("where the branch started cannot be found")
    names = _hook_files_changed(folder, tip, found, shallow_file)
    if names:
        return HOOKS_REASON + ", ".join(names), tip
    return _history_holds(folder, found, tip, expected_token, shallow_file), tip


def unsafe_reason(folder: Path, branch: str, integration: str, fallback_start: str | None = None,
                  start: str | None = None, expected_token: bool = False, shallow_file=None) -> str | None:
    """Why `branch` must not be merged as it is, else None: the two checks `try_merge` runs, read-only
    (through the run's safe git settings), for a branch no merge was tried on. It changes the hooks' own
    files, or a commit since it started holds the stored Claude token. `folder` is the project's own folder,
    never a helper's (a helper controls its own: with its `.git` link gone every git call there fails). The
    branch started at `start` (the commit the helper's branch was made from, saved in its record), else
    `fallback_start` (the run's `base_commit`): never a merge base with a branch (`integration` is not read:
    a helper can move any branch, and a moved one leaves nothing to check). None means checked and clean.
    `expected_token` is whether this run's Claude helpers used the stored token (`token_expected`).
    `shallow_file` is the copy of the project's shallow file saved at the run's start (`saved_shallow`), else
    the project counts as not shallow. Each read of the check has a time limit (`GIT_TIMEOUT`, 120 seconds; the
    history read `HISTORY_TIMEOUT`, 300); a read past it is stopped with SIGTERM, then SIGKILL. Raises `CouldNotCheck` when any of it cannot be done: a git command fails or takes too
    long, the branch or its start is not found, or the token cannot be read though `expected_token`. The
    commit the answer is for is `unsafe_check`'s second part."""
    return unsafe_check(folder, branch, integration, fallback_start, start, expected_token, shallow_file)[0]


def _person_line(key: str) -> str:
    """The starter's words for the Rights line `key`; the run puts the words of its own Rights record in
    place of them from the result's "card_line"."""
    return prompt.line_words(None, key)


def _refused(reason: str, question: str, why: str, line: str | None = None) -> dict:
    out = {"merged": False, "commit": None, "tests_passed": None, "reason": reason,
           "card_question": question, "card_why": why}
    if line:
        out["card_line"] = line
    return out


@contextlib.contextmanager
def merge_lock(integration_worktree: Path):
    """The exclusive, blocking lock on `<integration worktree>.lock` that every merge into one run's branch
    holds: the runner's merges, its removal of the worktree at the end of the run, and the app's Merge click.
    A caller that holds it passes `locked=True` to `try_merge`."""
    tree = Path(integration_worktree)
    lock = tree.with_name(tree.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as held:
        oscompat.flock(held, oscompat.LOCK_EX)
        try:
            yield
        finally:
            oscompat.flock(held, oscompat.LOCK_UN)


MERGED_AT = "merged-at.json"  # in the run folder: where the run's merged branch must be ({"commit"}; the run alone writes it)
MOVED = "merged-moved.json"  # in the run folder: written once when something else moved the merged branch ({"expected","found"})


def _short(commit: str | None) -> str:
    return (commit or "nothing")[:7]


def _moved_check(tree: Path, log_path: Path | None) -> dict | None:
    """Whether something other than the run moved the run's merged branch or the integration worktree's HEAD.
    The run keeps where they must be in its own folder (`MERGED_AT`: the commit of its last merge; before any
    merge, the run's `base_commit`), found from a helper's test log (`<run folder>/helpers/<nn>/tests.txt`).
    Returns None when they are there (or the run folder says nothing to compare), else a refused result: from
    the first find on `MOVED` is kept, so no later merge is tried either, and only that first result carries
    the card's question. A branch that cannot be read counts as moved."""
    if not log_path:
        return None
    root = Path(log_path).parent.parent.parent
    run_json = layout.read_json(root / "run.json")
    if not isinstance(run_json, dict) or not run_json.get("integration_branch"):
        return None
    branch = run_json["integration_branch"]
    kept = layout.read_json(root / MOVED)
    first = not isinstance(kept, dict)
    if first:
        saved = layout.read_json(root / MERGED_AT)
        expected = saved.get("commit") if isinstance(saved, dict) else None
        expected = expected or run_json.get("base_commit")
        if not isinstance(expected, str) or not expected:
            return None
        found = branch_tip(tree, f"refs/heads/{branch}")
        head = _head(tree)
        if found == expected and head == expected:
            return None
        found = found if found != expected else head
        kept = {"expected": expected, "found": found}
        try:
            layout.write_json(root / MOVED, kept)
        except OSError:
            pass
    expected, found = kept.get("expected"), kept.get("found")
    result = {"merged": False, "commit": None, "tests_passed": None,
              "reason": f"{branch} was moved by something other than the run, so nothing was merged"}
    if first:
        result.update(card_question=f"{branch} was moved by something other than the run (from {_short(expected)} to "
                                    f"{_short(found)}); nothing more was merged tonight. Who looks at it?",
                      card_why=_person_line("signin"), card_line="signin")
    return result


def _recover_half_merge(tree: Path) -> str | None:
    """When the integration worktree is in the middle of a merge (its `MERGE_HEAD` exists: the process that
    began it died), undoes it with `git merge --abort` and cleans the worktree. Returns a plain line about it, else None."""
    if _git(tree, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode != 0:
        return None
    _abort(tree)
    _clean(tree)  # what the dead process's test run left (edited tracked files, new files) goes too
    return "an unfinished merge was undone first"


def try_merge(integration_worktree: Path, branch: str, test_cmd: str | None, timeout_min: int, log_path: Path,
              locked: bool = False, start: str | None = None, expected_token: bool | None = None,
              shallow_file: str | None = None, poll=None, copy=None, test_slot=None, more_checks=None) -> dict:
    """`_try_merge` under `merge_lock` (blocking, held for the whole merge), so two merges into one run's
    branch (the runner's and the app's Merge click) never overlap. With `locked=True` the caller already
    holds `merge_lock` for that worktree and it is not taken again. Once the lock is held, a merge left half
    done in the worktree is undone first and the result says so (`"recovered"`). `start` (where the branch
    began) and `expected_token` (whether the run's Claude helpers used the stored token) are what the safety
    checks use; when not given they are read from what the run saved next to `log_path` (`saved_start`).
    `shallow_file` (the project's shallow file as the run saved it at its start) is read from there too
    (`saved_shallow`) when not given. `poll` is called about once a second while the test command runs. `copy` (the run's kit copy) is where the
    sandbox and the log scrub find the kit's keys; when not given the project's kit file names it. When the
    test command has ended, `log_path` is rewritten with key text as `[key]` and the token as `[token]`.
    `more_checks` (see `_try_merge`) is passed through."""
    tree = Path(integration_worktree)
    saved = saved_start(log_path)
    start = start or saved[0]
    expected_token = saved[1] if expected_token is None else expected_token
    shallow_file = shallow_file or saved_shallow(log_path)

    def go() -> dict:
        recovered = _recover_half_merge(tree)
        moved = _moved_check(tree, log_path)
        if moved:
            return moved
        try:
            result = _try_merge(tree, branch, test_cmd, timeout_min, log_path, start, bool(expected_token), shallow_file,
                                poll, copy, test_slot, more_checks)
        finally:  # the test log is a file a helper can read
            if log_path:
                safety.hide_in_file(log_path, copy or safety._kit_copy(tree))
        if result.get("merged") and result.get("commit") and log_path:
            try:  # where the merged branch must be from now on: the run's own merge commit
                layout.write_json(Path(log_path).parent.parent.parent / MERGED_AT, {"commit": result["commit"]})
            except OSError:
                pass
        return {**result, "recovered": recovered} if recovered else result

    if locked:
        return go()
    with merge_lock(tree):
        return go()


def _try_merge(integration_worktree: Path, branch: str, test_cmd: str | None, timeout_min: int, log_path: Path,
               start: str | None = None, expected_token: bool = False, shallow_file: str | None = None, poll=None, copy=None,
               test_slot=None, more_checks=None) -> dict:
    """Merges `branch` (the commit it points at when the checks begin: it is looked up by name once, that commit
    is checked, and that same commit, never the name again, is merged) with --no-ff --no-commit, runs `test_cmd` (through the shell, in its own process
    group, with the time limit, under macOS's `sandbox-exec` when this computer has it; output to `log_path`),
    commits only if it passes, else aborts. The test command gets a temporary folder of its own (a short one
    under the system's temporary folder, removed after it ends) and an environment with no `PYTHONSAFEPATH` and no `PYTHONPATH`; if it moves HEAD or the branch,
    or changes what the index holds (`git write-tree` before and after), nothing merges. With no test command nothing merges. The integration branch is
    as it was whenever nothing merges.

    Before anything is merged the branch is refused (no merge, no tests) when it changes the hooks' own
    files (`.relate-hook`, `.claude/settings.json`, `.claude/settings.local.json`, anything under `.codex/`)
    or when a commit since the branch started holds the stored Claude token or the text of a private key the kit
    stores (`KEYS_REASON`; the start is `start`: the commit
    the helper's branch was made from, else the run's first commit, both saved by the run; with neither, the
    integration branch's head). A check that cannot be made (git fails, the history read takes too long, the
    stored token cannot be read though the run's helpers used it) merges nothing and says so in the reason.
    Returns {"merged","commit","tests_passed","reason"}, plus "tests_sandboxed": False when the test
    command ran without `sandbox-exec` (then the reason says so), plus "card_question" and "card_why" when
    the refusal is one a person must look at: "card_why" is the words of the team's Rights line that applies
    (the token or a key in the history: the line `signin`, named in "card_line" so the run can use its own record's words) or "a call the run does not let a helper make" (the hooks' own
    files changed), and "card_question" is one plain question. `test_slot` (switch `laptop_slots`), when given, is called
    before the merge begins and returns a held full-test-run slot (`slots.take`), or None when none came free within the
    test time limit: then nothing is merged; the slot is held while the test command and `more_checks` run, and freed after.

    `more_checks(tree, log_path, poll) -> list[dict]` runs only while the merge is pending, after the test
    command passed (when there is one), so it sees the merged code. The merge's own git state is checked again
    after it. A result with `passed` False aborts the merge (`checks_failed` True, the reason the first failed
    result's line); a check that raises aborts it too. Every return then carries `"checks"`. With no test
    command the checks still run, and the merge is always aborted (the reason stays `NO_TEST`)."""
    tree = Path(integration_worktree)
    have_test = bool(test_cmd and str(test_cmd).strip())
    if not have_test and more_checks is None:
        return {"merged": False, "commit": None, "tests_passed": None, "reason": NO_TEST}
    start = start or "HEAD"
    try:
        tip = _resolve(tree, branch, shallow_file)
        if not tip:
            raise CouldNotCheck("the branch is not in the project's repository")
        if not _commit_exists(tree, start, shallow_file):
            raise CouldNotCheck("where the branch started cannot be found")
        changed = _hook_files_changed(tree, tip, start, shallow_file)
        held = None if changed else _history_holds(tree, start, tip, expected_token, shallow_file)
    except CouldNotCheck as error:
        return {"merged": False, "commit": None, "tests_passed": None,
                "reason": f"{NOT_CHECKED} ({error}), so nothing was merged"}
    if changed:
        return _refused(HOOKS_REASON + ", ".join(changed),
                        f"{branch} changes {', '.join(changed)}; may that stay out of the merge?", NOT_A_HELPER_CALL)
    if held == KEYS_REASON:
        return _refused(KEYS_REASON,
                        f"{branch} holds a private key of the kit in its history; it is not merged. Who removes it?",
                        _person_line("signin"), "signin")
    if held:
        return _refused(TOKEN_REASON,
                        f"{branch} holds the stored Claude token in its history; it is not merged. Who removes it?",
                        _person_line("signin"), "signin")
    slot = None
    if test_slot is not None:
        slot = test_slot()   # waits, with one blocking wait, while this laptop's full test runs are all going
        if slot is None:
            return {"merged": False, "commit": None, "tests_passed": None,
                    "reason": SLOT_STOPPED}
    try:
        return _merge_and_test(tree, branch, tip, test_cmd, timeout_min, log_path, poll, copy, more_checks)
    finally:
        if slot is not None:
            slot.release()


SLOT_STOPPED = ("no full-test-run slot came free within the test time limit, so nothing was merged")  # stand-in words (picks page)


def _merge_and_test(tree: Path, branch: str, tip: str, test_cmd, timeout_min, log_path, poll, copy, more_checks=None) -> dict:
    have_test = bool(test_cmd and str(test_cmd).strip())
    branch_ref = _git(tree, "symbolic-ref", "-q", "HEAD").stdout.strip() or None
    before = _head(tree)
    done = _git(tree, "merge", "--no-ff", "--no-commit", tip)
    if done.returncode != 0:
        text = done.stdout + done.stderr
        _abort(tree)
        if "CONFLICT" in text or "conflict" in text:
            reason = "it conflicts with work merged earlier tonight"
        else:
            lines = text.strip().splitlines()
            reason = "git could not merge it: " + (lines[-1] if lines else "no reason given")
        return {"merged": False, "commit": None, "tests_passed": None, "reason": reason}
    if _git(tree, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode != 0:
        return {"merged": False, "commit": None, "tests_passed": None, "reason": "it has nothing new to merge"}
    merge_head = _git(tree, "rev-parse", "-q", "--verify", "MERGE_HEAD").stdout.strip()
    if merge_head != tip:  # what is pending is not the commit that was checked
        _abort(tree)
        return {"merged": False, "commit": None, "tests_passed": None,
                "reason": "git began a merge of another commit than the one checked, so nothing was merged"}
    staged = _tree_id(tree)
    argv = None
    unboxed: dict = {}
    note = ""
    if have_test:
        temp = temp_folder_for(log_path)
        argv = safety.sandboxed_command(str(test_cmd), tree, temp=temp, copy=copy)
        unboxed = {} if argv else {"tests_sandboxed": False}
        note = "" if argv else " (the test command ran without sandbox-exec, which this computer does not have)"
        try:
            log_start = Path(log_path).stat().st_size
        except OSError:
            log_start = 0
        try:
            result = _run_tests(test_cmd, tree, timeout_min, log_path, argv, temp, poll)
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        if not _git_state_kept(tree, branch_ref, before, merge_head, tip, staged):
            _restore(tree, branch_ref, before)
            return {**_refused("the test command changed the integration branch's git state", CHANGED_STATE_QUESTION,
                               NOT_A_HELPER_CALL), "tests_passed": result, **unboxed}
        if result is None:
            _abort(tree)
            _clean(tree)
            return {"merged": False, "commit": None, "tests_passed": None,
                    "reason": f"the tests ran past {timeout_min} minutes" + note, **unboxed}
        if not result:
            _abort(tree)
            _clean(tree)
            why = "the tests failed"
            if argv and _refused_in_log(log_path, log_start):
                why += f"; the sandbox refused a write or a network call (see {log_path})"
            return {"merged": False, "commit": None, "tests_passed": False, "reason": why + note, **unboxed}
    tests_passed = True if have_test else None
    results = None
    if more_checks is not None:
        try:
            results = list(more_checks(tree, log_path, poll))
        except Exception as error:  # a check that could not be made: nothing merges, and the worktree is not left mid-merge
            _restore(tree, branch_ref, before)
            return {"merged": False, "commit": None, "tests_passed": tests_passed, "checks": [], **unboxed,
                    "reason": f"the run's checks could not be made ({type(error).__name__}), so nothing was merged"}  # stand-in words (picks page)
        if not _git_state_kept(tree, branch_ref, before, merge_head, tip, staged):
            _restore(tree, branch_ref, before)
            return {**_refused("a demo step test changed the integration branch's git state",  # stand-in words (picks page)
                               CHECKS_CHANGED_STATE_QUESTION, NOT_A_HELPER_CALL),
                    "tests_passed": tests_passed, "checks": results, **unboxed}
        if not have_test:  # a check-only try: nothing merges without a test command
            _abort(tree)
            _clean(tree)
            return {"merged": False, "commit": None, "tests_passed": None, "reason": NO_TEST, "checks": results}
        failed = [r for r in results if r.get("passed") is False]
        if failed:
            _abort(tree)
            _clean(tree)
            return {"merged": False, "commit": None, "tests_passed": True, "reason": failed[0].get("line", ""),
                    "checks": results, "checks_failed": True, **unboxed}
    made = _git(tree, "-c", "commit.gpgsign=false", "commit", "--no-verify", "-q", "-m",
                f"{layout.DISPLAY}: merge {branch} (tests passed)", identity=True)
    if made.returncode != 0:
        _abort(tree)
        lines = (made.stderr or made.stdout).strip().splitlines()
        return {"merged": False, "commit": None, "tests_passed": True, **unboxed,
                "reason": "the tests passed but the merge could not be saved: " + (lines[-1] if lines else "git failed"),
                **({} if results is None else {"checks": results})}
    commit = _head(tree)
    _git(tree, "reset", "-q", "--hard", "HEAD")  # drop anything the tests changed in tracked files
    _git(tree, "clean", "-fdq")  # and the files they left: the next merge's tests start from the committed tree
    return {"merged": True, "commit": commit, "tests_passed": True, "reason": "the tests passed" + note, **unboxed,
            **({} if results is None else {"checks": results})}


def undo_line(integration_branch: str, merge_commit: str) -> str:
    """The one line that undoes the part: `git revert -m 1 <merge commit>` on the integration branch."""
    return f"undo this part: git revert -m 1 {merge_commit} on {integration_branch}"
