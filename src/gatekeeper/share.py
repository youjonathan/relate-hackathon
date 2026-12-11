"""How this team's records travel, for the setup screens: which way to start with, the invites waiting on the
team's repo, how this laptop is connected now, and adding the repo.

Records travel through the project's own git remote (`origin`) on one branch per laptop, with each person's own git
sign-in (docs/sync.md); the shared folder is the way for a project with no remote. Nothing here holds, reads or prints a
token: git is given only this laptop's own settings, never the app's kept GitHub permission."""

import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import invitecodes, start
from .invitecodes import DEFAULT_PREFIX, LEGACY_PREFIX, StartError

PREFIXES = (DEFAULT_PREFIX, LEGACY_PREFIX)   # the branch prefixes a team's records can be on
MAX_FILE = 1 << 16     # the most bytes read of one invite file
MAX_FILES = 200        # invite files read in all
INVITE_NAME = re.compile(r"(?=[a-z0-9-]{1,39}\.)[a-z0-9]+(?:-[a-z0-9]+)*\.[0-9a-f]{16}\.json")

# The figure the real measurement gave (docs/sync.md "Speed", tools/records-speed/measure.py, run 2026-12-10): `(median, slowest)`
# in seconds for a signed change to reach a teammate through GitHub, from 20 changes. The app's connection line and the
# README sentence carry the same two numbers. Set to None, nothing about speed is shown in the app.
MEASURED_SECONDS = (5.57, 12.68)

# stand-in words (picks page)
WORDS = {
    "no_repo": "There is no repo to look in: pick the project's folder or type the repo's address.",
    "no_sign_in": "Git on this Mac cannot reach {where}: it has no GitHub sign-in, or the owner has not added you to the repo yet. Ask the owner to add you on GitHub (the repo's Settings, then Collaborators). Then sign in to git on this Mac once, with GitHub Desktop (https://desktop.github.com) or GitHub's `gh` tool (https://cli.github.com, then run `gh auth login`), and try again.",
    "not_found": "{where} was not found, or this Mac's git sign-in is not allowed to read it. Ask the owner to add you on GitHub (the repo's Settings, then Collaborators), then try again.",
    "offline": "Could not reach {where}. Check this laptop's internet connection, then try again.",
    "bad_address": "{where} is not a repo address this can use.",
    "cannot_send": "Records can't be sent to {where}: {why}",
    "speed": "A signed change reaches a teammate in about {median} seconds (the slowest took {slowest}).",
    "has_other": "This project already has a different remote ({now}), so {new} was not added.",
    "git_missing": "Git did not run on this laptop, so the remote was not added.",
    "not_a_project": "{project} is not a folder in a git repo, so a remote cannot be added to it.",
    "words_git": "Through your repo on GitHub ({repo})",
    "words_git_other": "Through your repo ({repo})",
    "words_folder": "Through a shared folder",
}


class ShareError(Exception):
    """A plain reason, in one line a person can read as it is."""


def default_share(project) -> str:
    """"git" when the project folder has an `origin` remote this can use, else "folder": the way a new team starts
    when `--share` is not given."""
    try:
        start.project_origin(Path(project))
    except StartError:
        return "folder"
    return "git"


def _env():
    return start.git_env(())   # this laptop's own git settings and sign-in; never the app's kept permission


def _repo_address(project, repo_url) -> str:
    if repo_url:
        try:
            return invitecodes.check_git_address(repo_url.strip())
        except StartError:
            raise ShareError(WORDS["bad_address"].format(where=repo_url)) from None
    if project:
        try:
            return start.project_origin(Path(project))
        except StartError:
            raise ShareError(WORDS["no_repo"]) from None
    raise ShareError(WORDS["no_repo"])


def _plain_failure(said: str, where: str) -> ShareError:
    said = said.lower()
    from . import join   # the same word lists `join` reads a failed git call with
    if any(x in said for x in join.NOT_SIGNED_IN):
        return ShareError(WORDS["no_sign_in"].format(where=where))
    if any(x in said for x in join.NOT_ADDED):
        return ShareError(WORDS["not_found"].format(where=where))
    return ShareError(WORDS["offline"].format(where=where))


def _git(base, *args, timeout=120):
    return subprocess.run([*base, *args], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, env=_env())


def find_invites(login: str, *, project=None, repo_url=None) -> list[dict]:
    """The good invites for GitHub `login` on the records branches of one repo, newest first, in the shape
    `invitecodes.find_invites` answers ({code, github, person, owner, made_at, copy, invite, file}; `file` is
    "<branch>:invites/<name>", not a path). The repo is the `origin` of `project` or the address `repo_url`.
    Only the records branches are fetched (`all-nighter/records/*` and `relate/*`, one commit deep) into a bare repo
    that is thrown away, with this laptop's own git and settings; no token is read and the app's kept permission is
    never used. A ShareError, one plain line, for no repo, no sign-in that reaches the host, a repo not found, or
    no network."""
    url = _repo_address(project, repo_url)
    if not isinstance(login, str) or not login:
        return []
    import hashlib
    kinds_sha = hashlib.sha256(start.TEAM_KINDS.read_bytes()).hexdigest()
    folder = tempfile.mkdtemp(prefix="all-nighter-invites-")
    try:
        store, out = Path(folder) / "store.git", Path(folder) / "out"
        base = ["git", "--git-dir", str(store), "-c", "core.hooksPath=/dev/null"]
        try:
            subprocess.run(["git", "init", "--bare", "-q", "--template=", str(store)], capture_output=True,
                           timeout=30, stdin=subprocess.DEVNULL, env=_env(), check=True)
            listed = _git(base, "ls-remote", "--heads", "--", url, *(f"refs/heads/{p}*" for p in PREFIXES))
            if listed.returncode != 0:
                raise _plain_failure(listed.stderr.decode("utf-8", "replace"), url)
            if not listed.stdout.strip():
                return []  # no records branches yet: nothing to find, and nothing wrong
            got = _git(base, "fetch", "-q", "--no-tags", "--depth=1", "--", url,
                       *(f"+refs/heads/{p}*:refs/records/{i}/*" for i, p in enumerate(PREFIXES)))
        except subprocess.TimeoutExpired:
            raise ShareError(WORDS["offline"].format(where=url)) from None
        except (OSError, subprocess.SubprocessError):
            raise ShareError(WORDS["git_missing"].replace("the remote was not added", "the repo could not be looked in")) from None
        if got.returncode != 0:
            raise _plain_failure(got.stderr.decode("utf-8", "replace"), url)
        refs = _git(base, "for-each-ref", "--format=%(refname)", "refs/records/").stdout.decode("utf-8", "replace").split()
        (out / "invites").mkdir(parents=True)
        seen: set[str] = set()   # an invite name found on two branches is taken once
        taken = 0
        for ref in sorted(refs):
            tree = _git(base, "ls-tree", "-l", f"{ref}:invites")
            if tree.returncode != 0:
                continue
            for line in tree.stdout.decode("utf-8", "replace").splitlines():
                meta, _tab, name = line.partition("\t")
                parts = meta.split()
                if len(parts) < 4 or parts[0] != "100644" or parts[1] != "blob" or not INVITE_NAME.fullmatch(name):
                    continue
                if not parts[3].isdigit() or int(parts[3]) > MAX_FILE or name in seen or taken >= MAX_FILES:
                    continue
                blob = _git(base, "cat-file", "blob", parts[2])
                if blob.returncode == 0:
                    (out / "invites" / name).write_bytes(blob.stdout)
                    seen.add(name)
                    taken += 1
        found = invitecodes.find_invites(out, login, kinds_sha)
        for item in found:
            item["file"] = f"invites/{item['file'].name}"
        return found
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _iso(timestamp) -> str | None:
    try:
        return datetime.fromtimestamp(float(timestamp), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def connection(home_root) -> dict:
    """How this laptop's home shares its records: `{"how": "git"|"folder", "where": OWNER/REPO or the address (git) or
    the shared folder's path, "words": "Through your repo on GitHub (OWNER/REPO)" or "Through a shared folder",
    "laptops": [{"copy": NAME, "last_swap": ISO time or null}]}`, and in git mode `"speed": "<sentence>"` only when
    `MEASURED_SECONDS` holds the measured figure (no key if it is None). `last_swap` is when this laptop last took in that
    laptop's records (the time its file in the shared folder last changed); for this laptop's own entry, when it last
    sent its own (git: the bridge's last push; folder: its file's last change). No credential value is read; the
    answer holds an address and names only. In git mode `"problem": "Records can't be sent to OWNER/REPO: <why>"` when
    the bridge's last push was refused by the remote (a repo this person cannot push to), from the bridge's state file;
    no key otherwise."""
    root = Path(home_root)
    saved = None
    for name in ("start.json", "join.json"):
        try:
            saved = invitecodes.read_json(root / name)
        except StartError:
            saved = None
        if saved:
            break
    saved = saved or {}
    shared = Path(saved.get("shared") or root / "shared")
    git = saved.get("share") == "git" and isinstance(saved.get("git_url"), str)
    mine = saved.get("copy") if isinstance(saved.get("copy"), str) else None
    if git:
        url = start.strip_login(saved["git_url"])
        repo = start.repo_of_url(url)
        where = repo or url
        words = WORDS["words_git"].format(repo=repo) if repo else WORDS["words_git_other"].format(repo=url)
    else:
        where, words = str(shared), WORDS["words_folder"]
    problem = None
    if git:
        try:
            held = json.loads((Path(saved.get("git_store") or root / "plan.git") / "relate-state.json").read_text(encoding="utf-8"))
            why = held.get("push_problem") if isinstance(held, dict) else None
        except (OSError, ValueError):
            why = None
        if isinstance(why, str) and why.strip():
            problem = WORDS["cannot_send"].format(where=where, why=start.strip_login(why.strip())[:200])
    swaps: dict[str, str | None] = {}
    try:
        for path in sorted(shared.glob("*.jsonl")):
            if re.fullmatch(r"[a-z][a-z0-9-]{0,63}\.jsonl", path.name) and path.is_file() and not path.is_symlink():
                swaps[path.stem] = _iso(path.stat().st_mtime)
    except OSError:
        pass
    if mine:
        if git:
            try:
                state = json.loads((Path(saved.get("git_store") or root / "plan.git") / "relate-state.json").read_text(encoding="utf-8"))
                sent = state.get("last_push_at") if isinstance(state, dict) else None
            except (OSError, ValueError):
                sent = None
            swaps[mine] = sent if isinstance(sent, str) else None
        else:
            swaps.setdefault(mine, None)
    order = ([mine] if mine else []) + sorted(c for c in swaps if c != mine)
    out = {"how": "git" if git else "folder", "where": where, "words": words,
           "laptops": [{"copy": c, "last_swap": swaps[c]} for c in order]}
    if problem:
        out["problem"] = problem
    if git and MEASURED_SECONDS is not None:   # the measured figure
        median, slowest = MEASURED_SECONDS
        out["speed"] = WORDS["speed"].format(median=f"{median:g}", slowest=f"{slowest:g}")
    return out


def attach_remote(project, url: str) -> dict:
    """Set `origin` of the project's repo to `url` when it has none, for the app's "make a private repo" path.
    Answers `{"ok": true, "origin": url}` (also when `origin` is already this same repo); refuses, a ShareError in
    plain words, when a different `origin` is set, when `url` is not an address this can use, or the project is not
    in a git repo. The address is stored as given, so it must carry no secret (no password or token in it)."""
    try:
        url = invitecodes.check_git_address((url or "").strip())
    except StartError:
        raise ShareError(WORDS["bad_address"].format(where=url)) from None
    project = Path(project)
    try:
        inside = project.is_dir() and subprocess.run(["git", "-C", str(project), "rev-parse", "--git-dir"], capture_output=True,
                                                     timeout=30, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        raise ShareError(WORDS["git_missing"]) from None
    if not inside:
        raise ShareError(WORDS["not_a_project"].format(project=project))
    try:
        now = start.project_origin(project)
    except StartError:
        now = None
    if now is not None:
        if start.same_repo(now, url):
            return {"ok": True, "origin": now}
        raise ShareError(WORDS["has_other"].format(now=start.strip_login(now), new=start.strip_login(url)))
    try:
        done = subprocess.run(["git", "-C", str(project), "remote", "add", "origin", "--", url], capture_output=True,
                              timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        raise ShareError(WORDS["git_missing"]) from None
    if done.returncode != 0:
        raise ShareError(WORDS["not_a_project"].format(project=project))
    return {"ok": True, "origin": url}
