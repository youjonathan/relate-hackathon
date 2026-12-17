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
# stand-in words (picks page): what a helper hears with the pin (at most about 750 characters a round, the command included;
# `design-start` prints the `design-done` command, so the pin carries one command only)
JOB_ASK = ("{who} asked for options on this picture: “{words}”. Make {count} clearly different versions, each a real change "
           "to the team's own code, never a mock-up.")
JOB_START = "First make a branch and a folder for each version: {command}"
JOB_BUILD = "Run the project's build step, if any (Clipboard: `npm run build:web`), in each folder before committing."   # stand-in words (picks page)
JOB_KEEP = "Your own branch stays as it is until a person picks."
JOB_WORDS_MAX = 80
# stand-in words (picks page): what the commands print and refuse with
MADE = "version {n}: folder {folder}, branch {branch}"
MADE_NEXT = "Change each folder and commit in it. Then record them, with a short title for each version: {command}"
SAVED = "version {n} “{title}” on {branch}: {files} changed {file_word}; {shown}"
SHOWN, NOT_SHOWN = "picture taken", "no picture could be taken, so it shows its changed files only"
PICKED = "Your pick is version {n}: {why}"
NO_ROUND = "there is no such round"
NOT_OWNER = "that round belongs to {owner}, not to this helper"
NO_OWNER = "no helper owns that round yet"
HAS_ADVICE = "that round already has its advice recorded"
CHANGED = "version {n} of that round is already recorded on a different commit or branch"
SAVED_BEFORE = "version {n} “{title}” on {branch} was already recorded"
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
    """What the helper that owns a design round, or the helper of a round that has no owner yet, hears with its pin: the
    person's words, how many versions, that they are real changes, and the `design-start` command, filled in. `round` is the
    pins view's `{"id", "count", "owner"}`; `pin` the pin it started from."""
    from . import design, hooks
    pin = pin or {}
    try:
        count = max(1, min(design.COUNT_MAX, int(round.get("count") or design.COUNT_DEFAULT)))
    except (TypeError, ValueError):
        count = design.COUNT_DEFAULT
    who = hooks.person_name(pin["by"]) if hooks.plain(pin.get("by")) else "Someone"
    words = hooks.plain(pin.get("words"), JOB_WORDS_MAX).replace("“", "‘").replace("”", "’")
    return [JOB_ASK.format(who=who, words=words, count=count),
            JOB_START.format(command=start_command(copy_dir, round["id"], session)), JOB_BUILD, JOB_KEEP]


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
    """The project's main checkout: from a version's folder (a linked worktree) it is still the checkout the folder was made
    from, found by the git folder every worktree shares."""
    where = Path(path or ".")
    common = _out(where, "rev-parse", "--path-format=absolute", "--git-common-dir")
    top = str(Path(common).parent) if common and Path(common).name == ".git" else _out(where, "rev-parse", "--show-toplevel")
    if top is None or _out(top, "rev-parse", "--verify", "HEAD") is None:
        raise Refused(NOT_GIT.format(path=where.resolve()))
    return Path(top).resolve()


def _round_of(copy: Path, round_id: str, session, claimable: bool = False) -> tuple[dict, str, str, str]:
    """(the round, this session's agent, the copy's name, the session) after the checks both commands make. A round with no owner is
    refused unless `claimable` (`design-start` gives it its owner)."""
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
    if owner is None and not claimable:
        raise Refused(NO_OWNER)
    if owner is not None and owner["id"] != agent:
        raise Refused(NOT_OWNER.format(owner=hooks.plain(owner["name"], 60)))
    return rnd, agent, name, session


def _hex(round_id: str) -> str:
    return round_id.rsplit("-", 1)[-1][:8]


def _folder(repo: Path, round_id: str, n: int) -> Path:
    return repo.parent / f"{repo.name}-design" / _hex(round_id) / f"v{n}"


def _claim(copy: Path, round_id: str, agent: str, name_of) -> None:
    """Record `agent` as the owner of a round that has none (`ROUND_FOR`), written through the running gatekeeper the way
    `design.start_round` writes its links. Refuses when another helper owns the round by now."""
    from . import design
    try:
        _, ctx = design._ready(copy)
        design._kinds_of(copy, [(round_id, design.ROUND), (agent, "Agent")])
        owners = design._ask(copy, "MATCH (r:DesignRound {id: $id})-[:ROUND_FOR]->(a:Agent) RETURN a.id AS id, a.name AS name",
                             {"id": round_id})
        if owners:
            if owners[0]["id"] == agent:
                return
            raise Refused(NOT_OWNER.format(owner=name_of(owners[0].get("name") or owners[0]["id"])))
        design._write(copy, ctx, [design._link("ROUND_FOR", round_id, agent)], "design round owner")
    except design.DesignError as e:
        raise Refused(str(e)) from None


def start(copy_dir, round_id: str, session=None, repo=None) -> list[str]:
    """Make the round's branches and folders (running again reuses them); the lines to print. A helper that starts a round
    that has no owner becomes its owner first."""
    from . import design, hooks
    copy = Path(copy_dir)
    rnd, agent, name, session = _round_of(copy, round_id, session, claimable=True)
    top = _checkout(repo)
    head = _out(top, "rev-parse", "HEAD")
    if rnd["owner"] is None:
        _claim(copy, round_id, agent, lambda text: hooks.plain(text, 60))
    lines = []
    for n in range(1, (rnd["count"] or design.COUNT_DEFAULT) + 1):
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
    return [*lines, MADE_NEXT.format(command=done_command(copy, round_id, rnd["count"] or design.COUNT_DEFAULT, session))]


def done(copy_dir, round_id: str, pick: int, why: str, titles: list, session=None, repo=None) -> list[str]:
    """Take each version's picture and record the versions, then the advice; the lines to print. Every check the records
    make is run before anything is recorded, and running it again after a stop records what is missing: a version already
    recorded with the same number, branch and commit is skipped. A round that has its advice is refused."""
    from . import design, designshot, pins
    copy = Path(copy_dir)
    rnd, agent, name, session = _round_of(copy, round_id, session)
    count = rnd["count"] or design.COUNT_DEFAULT
    if rnd["advice"]:
        raise Refused(HAS_ADVICE)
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
        for text, what, limit in [(why, "line of why", design.WHY_MAX), *((named[n], "title", design.TITLE_MAX) for n in named)]:
            if "\n" in text:
                raise Refused(f"the {what} is more than one line")
            pins._text(text, what, limit)
    except pins.PinsError as e:
        raise Refused(str(e)) from None
    recorded = {v["n"]: v for v in rnd["versions"]}
    made = []
    for n in range(1, count + 1):
        branch, folder = BRANCH.format(hex=_hex(round_id), n=n), _folder(top, round_id, n)
        tip = _out(top, "rev-parse", "--verify", f"refs/heads/{branch}")
        if tip is None or not folder.is_dir():
            raise Refused(f"version {n} has no branch or folder yet: run design-start first")
        base = _out(top, "config", f"branch.{branch}.designbase") or _out(top, "merge-base", branch, "HEAD")
        if base is None or _out(top, "rev-list", "--count", f"{base}..{branch}") in (None, "0"):
            raise Refused(f"branch {branch} has no commit beyond where it started: commit version {n}'s changes in {folder}")
        listed = _out(top, "-c", "core.quotePath=false", "diff", "--name-only", f"{base}..{branch}") or ""
        files = [f for f in listed.splitlines() if f][:design.FILES_MAX]
        have = recorded.get(n)
        if have and (have["branch"], have["commit"]) != (branch, tip):
            raise Refused(CHANGED.format(n=n))
        try:
            design._git_id(base, "base")
            design._git_id(tip, "commit")
            design._files(files)
        except design.DesignError as e:
            raise Refused(f"version {n}: {e}") from None
        made.append((n, branch, folder, base, tip, files, have is not None))
    try:
        design._ready(copy)
        design._kinds_of(copy, [(round_id, design.ROUND), (agent, "Agent")])
    except design.DesignError as e:
        raise Refused(str(e)) from None
    lines = []
    try:
        for n, branch, folder, base, tip, files, again in made:
            if again:
                lines.append(SAVED_BEFORE.format(n=n, title=named[n], branch=branch))
                continue
            picture = designshot.shoot(copy, rnd, folder, agent)
            design.record_version(copy, round=round_id, agent=agent, n=n, title=named[n], branch=branch, base=base, commit=tip,
                                  files=files, picture=picture)
            lines.append(SAVED.format(n=n, title=named[n], branch=branch, files=len(files),
                                      file_word="file" if len(files) == 1 else "files", shown=SHOWN if picture else NOT_SHOWN))
        design.record_advice(copy, round=round_id, agent=agent, n=pick, why=why)
    except design.DesignError as e:
        raise Refused(f"{e}; run the same command again to record what is missing") from None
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
