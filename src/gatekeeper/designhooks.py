"""The helper's side of a design round (docs/pins.md, "Design rounds"): the job a helper hears with a pin that asked for
options, and the two commands it runs. `design-start` makes one scratch branch and one working folder (a git worktree) for
each version in the helper's own project checkout; `design-done` takes each version's picture (`designshot.shoot`), records
the versions and then the helper's advice. Every refusal is one plain line on stderr, exit 1, with nothing recorded.

This module imports nothing heavy at load: `hooks` builds its argument parser from `add_arguments`."""

import shlex
import subprocess
import sys
from pathlib import Path

MODULE = "gatekeeper.hooks"
BRANCH = "design/{hex}-v{n}"
SWITCH_OFF = "design options are switched off on this laptop: switches.json"  # stand-in words (picks page)
# stand-in words (picks page): what a helper hears with the pin
JOB_ASK = "{who} asked for options on this picture: “{words}”. Make {count} clearly different versions of it."
JOB_REAL = ("Each version is a real change to the team's own code, never a mock-up: the picture of it is taken from the "
            "running change.")
JOB_START = "First make a branch and a folder for each version: {command}"
JOB_WORK = "Change each folder to be its version and commit there. Then record them, with a short title for each version: {command}"
JOB_KEEP = ("Your own branch stays as it is until a person picks one; the person's pick comes to you as a message to build "
            "on your branch.")
# stand-in words (picks page): what the commands print and refuse with
MADE = "version {n}: folder {folder}, branch {branch}"
MADE_NEXT = "Change each folder, commit in it, then run design-done."
SAVED = "version {n} “{title}” on {branch}: {files} changed {file_word}; {shown}"
SHOWN, NOT_SHOWN = "picture taken", "no picture could be taken, so it shows its changed files only"
PICKED = "Your pick is version {n}: {why}"
NO_ROUND = "there is no such round"
NOT_OWNER = "that round belongs to {owner}, not to this helper"
NO_OWNER = "no helper owns that round yet"
NOT_GIT = "{path} is not a git checkout with a commit, so no version folders were made"


class Refused(Exception):
    """One plain line: nothing was recorded."""


def _command(sub: str, copy_dir, tail: str) -> str:
    src = Path(__file__).resolve().parents[1]
    return f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} {sub} --copy {shlex.quote(str(copy_dir))} {tail}"


def start_command(copy_dir, round_id: str, session: str = "SESSION_ID") -> str:
    return _command("design-start", copy_dir, f"--round {shlex.quote(round_id)} --session {shlex.quote(session)}")


def done_command(copy_dir, round_id: str, count: int, session: str = "SESSION_ID") -> str:
    titles = " ".join(f'--title {n} "title"' for n in range(1, count + 1))
    return _command("design-done", copy_dir, f"--round {shlex.quote(round_id)} --session {shlex.quote(session)} "
                                              f'--pick N --why "one line of why" {titles}')


def job_lines(copy_dir, round: dict, agent: str, session: str, pin: dict | None = None) -> list[str]:
    """What the owner of a design round hears with its pin: the person's words, how many versions, that they are real
    changes, and the two commands, filled in. `round` is the pins view's `{"id", "count", "owner"}`; `pin` the pin it
    started from."""
    from . import hooks
    pin = pin or {}
    try:
        count = max(1, min(4, int(round.get("count") or 4)))
    except (TypeError, ValueError):
        count = 4
    who = hooks.person_name(pin["by"]) if hooks.plain(pin.get("by")) else "Someone"
    words = hooks.plain(pin.get("words"), hooks.MESSAGE_TEXT_MAX).replace("“", "‘").replace("”", "’")
    return [JOB_ASK.format(who=who, words=words, count=count), JOB_REAL,
            JOB_START.format(command=start_command(copy_dir, round["id"], session)),
            JOB_WORK.format(command=done_command(copy_dir, round["id"], count, session)), JOB_KEEP]


# ---- the commands -------------------------------------------------------------------------------

def add_arguments(sub) -> None:
    s = sub.add_parser("design-start", help="make a branch and a folder for each version of a design round")
    d = sub.add_parser("design-done", help="take each version's picture and record the versions and the pick")
    for p in (s, d):
        p.add_argument("--copy", required=True)
        p.add_argument("--round", required=True)
        p.add_argument("--session")
        p.add_argument("--folder")
        p.add_argument("--repo", help="the helper's project checkout (default: the git top folder of the current folder)")
    d.add_argument("--pick", required=True, type=int, help="the version the helper picks")
    d.add_argument("--why", required=True, help="one line of why")
    d.add_argument("--title", nargs=2, action="append", metavar=("N", "TITLE"), default=[], help="a title for version N")


def _git(repo, *args):
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None


def _out(repo, *args) -> str | None:
    done = _git(repo, *args)
    return done.stdout.strip() if done is not None and done.returncode == 0 else None


def _checkout(path) -> Path:
    top = _out(Path(path or "."), "rev-parse", "--show-toplevel")
    if top is None or _out(top, "rev-parse", "--verify", "HEAD") is None:
        raise Refused(NOT_GIT.format(path=Path(path or ".").resolve()))
    return Path(top).resolve()


def _round_of(copy: Path, round_id: str, session) -> tuple[dict, str, str]:
    """(the round, this session's agent, the copy's name) after the checks both commands make."""
    from . import client, design, hooks
    from .pagedata import PageData
    if not design.switched_on(copy):
        raise Refused(SWITCH_OFF)
    name = client.copy_name(copy)
    if name is None:
        raise Refused(f"{copy} is not a copy folder")
    try:
        session = session or hooks.find_session(None, None, "the versions")[1]
        with PageData(copy) as data:
            rnd = design.read_round(copy, data, "", round_id)
    except Exception as e:
        raise Refused(str(e).splitlines()[0] if str(e) else "the round could not be read") from None
    if rnd is None:
        raise Refused(NO_ROUND)
    agent = hooks.agent_item_id(name, session)
    owner = rnd["owner"]
    if owner is None:
        raise Refused(NO_OWNER)
    if owner["id"] != agent:
        raise Refused(NOT_OWNER.format(owner=hooks.plain(owner["name"], 60)))
    return rnd, agent, name


def _hex(round_id: str) -> str:
    return round_id.rsplit("-", 1)[-1][:8]


def _folder(repo: Path, round_id: str, n: int) -> Path:
    return repo.parent / f"{repo.name}-design" / _hex(round_id) / f"v{n}"


def start(copy_dir, round_id: str, session=None, repo=None) -> list[str]:
    """Make the round's branches and folders (running again reuses them); the lines to print."""
    copy = Path(copy_dir)
    rnd, agent, name = _round_of(copy, round_id, session)
    top = _checkout(repo)
    head = _out(top, "rev-parse", "HEAD")
    lines = []
    for n in range(1, (rnd["count"] or 4) + 1):
        branch, folder = BRANCH.format(hex=_hex(round_id), n=n), _folder(top, round_id, n)
        if folder.exists():
            if _out(folder, "rev-parse", "--abbrev-ref", "HEAD") != branch:
                raise Refused(f"{folder} is already there and is not the folder of branch {branch}")
        else:
            have = _out(top, "rev-parse", "--verify", f"refs/heads/{branch}") is not None
            args = ["worktree", "add", str(folder), branch] if have else ["worktree", "add", "-b", branch, str(folder), head]
            done = _git(top, *args)
            if done is None or done.returncode != 0:
                raise Refused(f"the folder for version {n} could not be made: "
                              + ((done.stderr.strip().splitlines() or ["git failed"])[-1] if done else "git did not run"))
        if _out(top, "config", f"branch.{branch}.designbase") is None:
            _git(top, "config", f"branch.{branch}.designbase", head)
        lines.append(MADE.format(n=n, folder=folder, branch=branch))
    return [*lines, MADE_NEXT]


def done(copy_dir, round_id: str, pick: int, why: str, titles: list, session=None, repo=None) -> list[str]:
    """Take each version's picture and record the versions, then the advice; the lines to print. Everything that can be
    refused is checked before anything is recorded."""
    from . import design, designshot, pins
    copy = Path(copy_dir)
    rnd, agent, name = _round_of(copy, round_id, session)
    count = rnd["count"] or 4
    if rnd["versions"]:
        raise Refused("that round already has its versions recorded")
    top = _checkout(repo)
    named = {}
    for n, title in titles:
        try:
            n = int(n)
        except ValueError:
            raise Refused(f"--title {n}: the version's number is not a whole number") from None
        named[n] = title
    for n in range(1, count + 1):
        if not (named.get(n) or "").strip():
            raise Refused(f"version {n} has no title: give one with --title {n} \"…\"")
    if set(named) - set(range(1, count + 1)):
        raise Refused(f"this round has versions 1 to {count}, and a title was given for another")
    if pick not in range(1, count + 1):
        raise Refused(f"the pick is version {pick}, but this round has versions 1 to {count}")
    try:
        pins._text(why, "line of why", design.WHY_MAX)
        for n in named:
            pins._text(named[n], "title", design.TITLE_MAX)
    except pins.PinsError as e:
        raise Refused(str(e)) from None
    made = []
    for n in range(1, count + 1):
        branch, folder = BRANCH.format(hex=_hex(round_id), n=n), _folder(top, round_id, n)
        tip = _out(top, "rev-parse", "--verify", f"refs/heads/{branch}")
        if tip is None or not folder.is_dir():
            raise Refused(f"version {n} has no branch or folder yet: run design-start first")
        base = _out(top, "config", f"branch.{branch}.designbase") or _out(top, "merge-base", branch, "HEAD")
        if base is None or _out(top, "rev-list", "--count", f"{base}..{branch}") in (None, "0"):
            raise Refused(f"branch {branch} has no commit beyond where it started: commit version {n}'s changes in {folder}")
        listed = _out(top, "diff", "--name-only", f"{base}..{branch}") or ""
        made.append((n, branch, folder, base, tip, [f for f in listed.splitlines() if f][:design.FILES_MAX]))
    lines = []
    try:
        for n, branch, folder, base, tip, files in made:
            picture = designshot.shoot(copy, rnd, folder, agent)
            design.record_version(copy, round=round_id, agent=agent, n=n, title=named[n], branch=branch, base=base, commit=tip,
                                  files=files, picture=picture)
            lines.append(SAVED.format(n=n, title=named[n], branch=branch, files=len(files),
                                      file_word="file" if len(files) == 1 else "files", shown=SHOWN if picture else NOT_SHOWN))
        design.record_advice(copy, round=round_id, agent=agent, n=pick, why=why)
    except design.DesignError as e:
        raise Refused(str(e)) from None
    return [*lines, PICKED.format(n=pick, why=why)]


def cli(sub: str, args) -> int:
    """Run `design-start` or `design-done` for the parsed arguments: prints the lines, or one error line on stderr."""
    try:
        if sub == "design-start":
            lines = start(args.copy, args.round, args.session, args.repo)
        else:
            lines = done(args.copy, args.round, args.pick, args.why, args.title, args.session, args.repo)
    except Refused as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0
