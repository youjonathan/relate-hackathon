"""The judge's path (switch `judge_path`, docs/judge-path.md): from the desktop app's first-launch page to a real
Clipboard project on this Mac, with no Terminal.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.judgepath default
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.judgepath check PROJECT
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.judgepath make PROJECT
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.judgepath make PROJECT --owner-key-stdin [--github LOGIN [--key-fingerprint FP]]

`default` prints {"folder"}: the folder the app's picker offers first (`~/All-Nighter Clipboard`).
`check` prints {"ok", "problems", "notes"} and makes nothing. `make` does the whole path:
  1. copies `templates/clipboard/` (the Expo app with its ready web build in `dist/`, the Python laptop side and its
     tests) into PROJECT, a new folder, and makes it a git repo with one commit;
  2. plays the saved example (`demo/sessions/example/`, the session `./try` plays) into a team copy in a home of its
     own, `judge-<folder>-<8 hex>` beside the homes `start` makes (`start.default_home`), so a later `./start` in the
     same folder makes its own home and never meets this one;
  3. writes the home's `start.json` (with `"judge": true`, the person `judge` and no port: the app starts the page
     server with `--person judge`, so Talk and the screens answer for a person of their own; the judge has no slip and
     no key, so nothing is signed here and none of the example people's keys is ever handed over) and `judge.json`
     (whether the tour was seen, the notes).
It prints {"ok": true, "project", "home", "copy_dir", "notes"} or {"ok": false, "problems"}; every problem and note
is {"line", "fix"}: what is wrong in plain words and the one step that fixes it. A `make` that fails part way removes
only what it made. Exit 0 either way; 2 for a bad command line.

With the switch `app_setup` on and `--owner-key-stdin` (the owner key as ONE line of JSON on stdin, `ownerkeyio`), the judge OWNS
the copy (`make_owned`): the example's story is made again at make time under the judge's owner key (`demo/sessions/make_example.py`,
its `owner`/`salt` parameters), so every slip is signed by the judge's key and the story's three people (Jonathan, Matthew, Emma) are
teammates whose private keys are made fresh and thrown away; the copy is the judge's own laptop `judge-laptop` (the story played into it,
as `session.play` does, under that name), holds the judge's person slip (GitHub form with `--github LOGIN`, the app's key; else none) and
the judge laptop's helper slip, `up` runs for it and the hooks are installed in the project (and committed). The owner key is only read
from stdin and used in memory: it is never written. judge.json then also holds `owned`, `github` and `story` (the story's copies and people).

`page_state` and `tour_seen` answer the page server's `GET /api/judge` and `POST /api/judge/tour-seen`.
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import importlib.util
import secrets
from unittest import mock

from . import githubadmit, githubkeys, keys, ownerkeyio, session, slips, switches, teamrelease
from . import copy as copy_mod
from .invitecodes import COPY_SUFFIX, HELPER_SUFFIX, Home, StartError
from .name import DISPLAY_NAME

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "templates" / "clipboard"
EXAMPLE = REPO / "demo" / "sessions" / "example"
EXAMPLE_COPY = "jonathan"           # the copy of the example the app shows, as `./try` reports on it
PERSON = "judge"                    # the judge's own name in their copy (shown as "Judge"); also their laptop's name
SWITCH = "judge_path"
OWNED_SWITCH = "app_setup"          # with it on, `make --owner-key-stdin` makes a copy the judge owns
MAKE_EXAMPLE = REPO / "demo" / "sessions" / "make_example.py"
COPY_NAME = PERSON + COPY_SUFFIX    # the judge's own laptop in an owned copy
HELPER = COPY_NAME + HELPER_SUFFIX  # the one helper identity of the judge's laptop: their own Claude Code helpers write through it
MODE = "tell"                       # what the hooks do (start.DEFAULT_MODE)
JUDGE_FILE = "judge.json"           # in the home, beside `start.json`
HOME_PREFIX = "judge-"
SKIP = shutil.ignore_patterns("node_modules", "__pycache__", ".pytest_cache", ".expo", ".venv", "*.pyc", ".DS_Store")
CLAUDE_PLACES = (".local/bin/claude", ".claude/local/claude")   # where Claude Code's own installer puts it, under HOME
CLAUDE_SYSTEM = ("/opt/homebrew/bin/claude", "/usr/local/bin/claude")
GIT_SECONDS = 30
PLAYED = "played"                   # the play folder inside the home, removed once the copy is in place

# stand-in words (picks page): each line and fix below, until the owner picks the wording
MARK = "From the example's story"   # stand-in words (picks page)
WORDS = {
    # stand-in words (picks page)
    "no_git": ("This Mac has no git yet, and the project needs it.",
               "Open Terminal, run xcode-select --install, let it finish, then press the button again."),
    # stand-in words (picks page)
    "exists": ("There is already something at {folder}.",
               "Pick a new folder name, or move that one away, then press the button again."),
    # stand-in words (picks page)
    "no_parent": ("The folder {parent} is not there.",
                  "Pick a place inside a folder that exists, then press the button again."),
    # stand-in words (picks page)
    "not_absolute": ("That is not a full folder path.",
                     "Pick the folder with the folder picker, then press the button again."),
    # stand-in words (picks page)
    "no_template": ("The Clipboard template is not in this copy of {name}.",
                    "Run the one-line install again to update {name}, then press the button again."),
    # stand-in words (picks page)
    "home_taken": ("A judge's copy for a folder at {folder} is already on this Mac.",
                   "Pick another folder name, then press the button again."),
    # stand-in words (picks page)
    "switched_off": ("The judge's path is switched off here.",
                     "Turn on judge_path in src/gatekeeper/app/switches.json, then press the button again."),
    # stand-in words (picks page)
    "copy_failed": ("The Clipboard files could not be copied into {folder}.",
                    "Check that you may write in that place (try a folder in your home folder), then press the button again."),
    # stand-in words (picks page)
    "git_failed": ("git could not make the project's first commit.",
                   "Open Terminal and run git --version; if it asks to install tools, let it, then press the button again."),
    # stand-in words (picks page)
    "play_failed": ("The example's story could not be played into the project.",
                    "Press the button again; if it says the same, run ./try in Terminal in the {name} folder to see why."),
    # stand-in words (picks page)
    "bad_owner_key": ("{why}",
                      "Sign in again in the app, then press the button again."),
    # stand-in words (picks page)
    "github_failed": ("GitHub did not give the app's key for {login}: {why}",
                      "Sign in with GitHub in the app again, then press the button again."),
    # stand-in words (picks page)
    "up_failed": ("The project's team could not be started on this Mac.",
                  "Press the button again; if it says the same, run ./start in Terminal in the {name} folder to see why."),
    # stand-in words (picks page)
    "no_claude": ("Claude Code is not installed, so no agent can build on the project yet; every screen still opens.",
                  "Open Terminal, run curl -fsSL https://claude.ai/install.sh | bash, then run claude once and sign in."),
}


class JudgeError(Exception):
    """`str(e)` is a key of WORDS; `fill` is what its words need (a plain reason, a login)."""
    def __init__(self, key: str, **fill):
        super().__init__(key)
        self.fill = fill


def item(key: str, **fill) -> dict:
    line, fix = WORDS[key]
    fill = {"name": DISPLAY_NAME, **fill}
    return {"line": line.format(**fill), "fix": fix.format(**fill)}


def default_folder(home: Path | None = None) -> Path:
    return (home or Path.home()) / f"{DISPLAY_NAME} Clipboard"


def home_for(project: Path) -> Path:
    """The judge's home for `project`: beside the homes `start` makes, under its own name."""
    from .start import default_home
    plain = default_home(project)
    return plain.with_name(HOME_PREFIX + plain.name)


def git_works() -> bool:
    """Whether `git --version` runs (the Mac's /usr/bin/git is only a stub until the Command Line Tools are in)."""
    if not shutil.which("git"):
        return False
    try:
        return subprocess.run(["git", "--version"], capture_output=True, timeout=GIT_SECONDS).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def claude_found() -> bool:
    """Whether Claude Code is installed: on the PATH or in one of its installer's places (an app started from the Dock
    has a short PATH). Only looked for; never started."""
    if shutil.which("claude"):
        return True
    home = Path.home()
    return any(os.access(p, os.X_OK) for p in [home / c for c in CLAUDE_PLACES] + [Path(c) for c in CLAUDE_SYSTEM])


def check(project) -> dict:
    """What stops `make` (problems) and what it only says (notes); makes nothing."""
    problems, notes = [], []
    project = Path(project)
    if not switches.is_on(SWITCH):
        return {"ok": False, "problems": [item("switched_off")], "notes": []}
    if not project.is_absolute():
        return {"ok": False, "problems": [item("not_absolute")], "notes": []}
    if not (TEMPLATE / "dist" / "index.html").is_file() or not (EXAMPLE / "session.toml").is_file() or not MAKE_EXAMPLE.is_file():
        problems.append(item("no_template"))
    if not git_works():
        problems.append(item("no_git"))
    if project.exists() or project.is_symlink():
        problems.append(item("exists", folder=project))
    elif not project.parent.is_dir():
        problems.append(item("no_parent", parent=project.parent))
    if home_for(project).exists():
        problems.append(item("home_taken", folder=project))
    if not claude_found():
        notes.append(item("no_claude"))
    return {"ok": not problems, "problems": problems, "notes": notes}


def _git(project: Path, *args: str) -> None:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    for var, value in (("GIT_AUTHOR_NAME", DISPLAY_NAME), ("GIT_COMMITTER_NAME", DISPLAY_NAME),
                       ("GIT_AUTHOR_EMAIL", "all-nighter@localhost"), ("GIT_COMMITTER_EMAIL", "all-nighter@localhost")):
        env.setdefault(var, value)   # only when the person has none: their own git name is kept
    name = subprocess.run(["git", "config", "user.name"], cwd=project, capture_output=True, text=True, env=env, timeout=GIT_SECONDS)
    if name.returncode == 0 and name.stdout.strip():
        for var in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            if var not in os.environ:
                env.pop(var, None)
    done = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=project, capture_output=True, env=env, timeout=GIT_SECONDS)
    if done.returncode != 0:
        raise JudgeError("git_failed")


def make_project(project: Path) -> None:
    try:
        shutil.copytree(TEMPLATE, project, ignore=SKIP, symlinks=False)
    except OSError:
        raise JudgeError("copy_failed") from None
    _git(project, "init", "-q", "-b", "main")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "Clipboard, from the example's template")


def play_example(home: Path) -> Path:
    """The saved example played into `home/copy` (the folder the app's `homes` reads)."""
    from . import session
    root = home / PLAYED
    try:
        summary = session.play(EXAMPLE, root, copy=EXAMPLE_COPY, pace="instant")
    except session.SessionError:
        raise JudgeError("play_failed") from None
    if not summary.ok:
        raise JudgeError("play_failed")
    copy = home / "copy"
    os.replace(root / EXAMPLE_COPY, copy)
    shutil.rmtree(root, ignore_errors=True)
    return copy


def story_maker():
    """`demo/sessions/make_example.py` loaded by its path (it is a script of the kit, not a package)."""
    spec = importlib.util.spec_from_file_location("relate_make_example", MAKE_EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        raise JudgeError("play_failed") from None
    return module


def play_story(home: Path, owner_key) -> tuple[Path, list[str]]:
    """The example's story made again under the judge's owner key, then played into `home/copy` as the judge's own laptop.
    Returns the copy and the story's people. The story's people keys come from a fresh random salt held in memory only."""
    maker = story_maker()
    work, saved = home / "story-work", home / "story"
    try:
        maker.build(work, saved, owner=owner_key, salt=secrets.token_hex(16),
                    note="The judge's own project: the example's story, signed under the judge's owner key. Its people's keys were made "
                         "for this one run and thrown away; no private key is saved here.")
        shutil.rmtree(work, ignore_errors=True)
        root = home / PLAYED
        with mock.patch.object(session, "replay_name", lambda c: COPY_NAME):   # the copy is the judge's laptop, not a viewer
            summary = session.play(saved, root, copy=EXAMPLE_COPY, pace="instant")
        if not summary.ok:
            raise JudgeError("play_failed")
        copy = home / "copy"
        os.replace(root / EXAMPLE_COPY, copy)
    except (session.SessionError, AssertionError, OSError):
        raise JudgeError("play_failed") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(home / PLAYED, ignore_errors=True)
        shutil.rmtree(saved, ignore_errors=True)
    return copy, list(maker.COPIES)


def github_slip_text(copy, login: str, fingerprint: str | None) -> bytes:
    """The judge's person slip in the GitHub form, from the app's own key on GitHub (as `start --github` makes it, without the
    fingerprint question: the app made the key a moment ago, or the app gives its fingerprint)."""
    try:
        user = githubkeys.read_user(login)
        found = githubkeys.read_relate_keys(user.login)
        if not found:
            raise JudgeError("github_failed", login=login, why="it has no Relate key on GitHub.")
        chosen = githubadmit.choose_relate_key(user.login, found, fingerprint)
        plan = githubadmit.plan_github_slip(copy, PERSON, user.login, user.id, chosen.key)
        githubadmit.keep_new_carrier(copy, PERSON, plan)
    except (githubkeys.GitHubError, githubadmit.AdmitError, slips.SlipError, copy_mod.CopyError, OSError) as e:
        raise JudgeError("github_failed", login=login, why=str(e).rstrip(".") + ".") from None
    return plan.text.encode("utf-8")


def make_owned(home: Path, project: Path, owner_key, github: str | None, fingerprint: str | None) -> tuple[Path, int, list[str]]:
    """The judge's own team in `home`: the story signed by the judge, the judge's slips, `up` and the hooks. Returns the copy,
    `up`'s process id and the story's copies. The owner key is only used in memory."""
    from . import start
    copy_dir, story_copies = play_story(home, owner_key)
    h = Home(home)
    h.shared.mkdir(exist_ok=True)
    h.logs.mkdir(exist_ok=True)
    os.chmod(home, 0o700)
    copy = copy_mod.Copy.open(copy_dir)
    try:
        jobs = []
        if github is not None:
            jobs.append(github_slip_text(copy, github, fingerprint))
        helper_slip = start.helper_slip_job(copy, HELPER, None)
        jobs.append(helper_slip)
        for data in jobs:
            copy_mod.install_slip(copy, data, keys.sign(owner_key, data))
        teamrelease.write_marker(copy, HELPER, h.shared)
        start.make_graph_once(copy)
    except (StartError, slips.SlipError, copy_mod.CopyError, OSError):
        raise JudgeError("play_failed") from None
    return copy_dir, story_copies


def start_team(home: Path, project: Path) -> int:
    """`up` for the judge's laptop, then the hooks in the project (committed, so a helper's own working folder has them too)."""
    from . import start
    h = Home(home)
    copy = copy_mod.Copy.open(h.copy)
    try:
        up = start.start_up(h, copy, HELPER, project)
        changed = start.install_hooks(project, copy.root, PERSON, MODE)
    except (StartError, OSError):
        raise JudgeError("up_failed") from None
    if changed:
        _git(project, "add", "-A")
        _git(project, "commit", "-q", "-m", "Hooks, so the helpers hear the team's plan")
    return up


def make(project, now=None, owner_key=None, github=None, fingerprint=None) -> dict:
    """The whole path; see the module's words. Removes what it made when a step fails. With `owner_key` (and the switch
    `app_setup` on) the judge owns the copy (`make_owned`); without, it is the played viewer of the example."""
    from .start import write_json
    project = Path(project)
    owned = owner_key is not None and switches.is_on(OWNED_SWITCH)
    looked = check(project)
    if not looked["ok"]:
        return {"ok": False, "problems": looked["problems"], "notes": looked["notes"]}
    home = home_for(project)
    made = []
    try:
        make_project(project)
        made.append(project)
        home.mkdir(parents=True)
        made.append(home)
        if owned:
            copy, story_copies = make_owned(home, project, owner_key, github, fingerprint)
        else:
            copy = play_example(home)
        at = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
        judge = {"tour_seen": False, "notes": looked["notes"], "made_at": at}
        state = {"judge": True, "project": str(project), "person": PERSON, "port": None, "example": EXAMPLE_COPY, "made_at": at}
        if owned:
            judge.update(owned=True, github=github, story={"copies": story_copies, "people": story_copies})
            state.update(version=1, copy=COPY_NAME, helper=HELPER, mode=MODE, home=str(home), copy_dir=str(copy),
                         shared=str(home / "shared"), owned=True)   # no "key": the owner key is the app's, never a file here
        write_json(home / JUDGE_FILE, judge)
        write_json(home / "start.json", state)
        if owned:
            start_team(home, project)
    except JudgeError as e:
        if owned:
            stop_team(home)
        for path in reversed(made):
            shutil.rmtree(path, ignore_errors=True)
        if project not in made and project.exists() and str(e) == "copy_failed":
            shutil.rmtree(project, ignore_errors=True)   # a copy that stopped part way left only our own files
        return {"ok": False, "problems": [item(str(e), folder=project, **e.fill)], "notes": looked["notes"]}
    return {"ok": True, "project": str(project), "home": str(home), "copy_dir": str(copy), "notes": looked["notes"],
            **({"owned": True} if owned else {})}


def stop_team(home: Path) -> None:
    """Stops the `up` a failed `make` started (by its own process id, as `start --stop` does)."""
    from . import start
    try:
        if start.up_pid(Home(home).copy) is not None:
            start.stop_up(Home(home))
    except (StartError, OSError):
        pass


# ---- what the page server answers (GET /api/judge, POST /api/judge/tour-seen) -----------------------------------

# stand-in words (picks page): the one line for a judge's own copy that has no person; the page (app.js NO_CONFIRM) says the same
NO_CONFIRM = ("To confirm changes, sign in with GitHub first (File menu). Then choose Start a project (File menu), "
              "press Try the example again and pick a new folder name.")


def no_person_words(copy_dir, usual: str) -> str:
    """What a page server with no person says: NO_CONFIRM on a judge's own copy (a judge cannot start the server with
    `--person`), `usual` on any other copy."""
    return NO_CONFIRM if is_owned_copy(copy_dir) else usual

def _judge_file(copy_dir) -> Path:
    return Path(copy_dir).parent / JUDGE_FILE


def _read(copy_dir) -> dict | None:
    """The home's judge.json when the copy is a judge's copy (its start.json says so), else None."""
    home = Path(copy_dir).parent
    try:
        state = json.loads((home / "start.json").read_text(encoding="utf-8"))
        data = json.loads((home / JUDGE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or state.get("judge") is not True or not isinstance(data, dict):
        return None
    return data


def page_state(copy_dir) -> dict:
    """{"judge": false} for any other copy; for a judge's copy whether the tour was seen, the mark and the notes."""
    data = _read(copy_dir)
    if data is None:
        return {"judge": False}
    notes = [n for n in data.get("notes") or [] if isinstance(n, dict)
             and isinstance(n.get("line"), str) and isinstance(n.get("fix"), str)][:5]
    state = {"judge": True, "tour_seen": data.get("tour_seen") is True, "mark": MARK, "notes": notes}
    story = data.get("story")
    if data.get("owned") is True and isinstance(story, dict):   # the judge owns it; the story's copies are the example's, the rest is theirs
        state.update(owned=True, story={k: [x for x in story.get(k) or [] if isinstance(x, str)] for k in ("copies", "people")})
    return state


def is_judge_copy(copy_dir) -> bool:
    return _read(copy_dir) is not None


def is_owned_copy(copy_dir) -> bool:
    """A judge's copy the judge owns (`make_owned`: judge.json says `owned`), not the played viewer copy."""
    data = _read(copy_dir)
    return data is not None and data.get("owned") is True


def owned_person(copy_dir) -> str | None:
    """The judge's person name in a copy they own and hold a GitHub person slip in (the page server runs as that person,
    so the owner signs and asks as themselves); None for a viewer's copy and for an owned copy with no person slip."""
    data = _read(copy_dir)
    if data is None or data.get("owned") is not True or not isinstance(data.get("github"), str) or not data["github"]:
        return None
    return PERSON


def tour_seen(copy_dir) -> dict:
    """Records that the tour was shown once (it opens by itself only the first time)."""
    from .start import write_json
    data = _read(copy_dir)
    if data is None:
        return {"ok": False}
    write_json(_judge_file(copy_dir), {**data, "tour_seen": True})
    return {"ok": True}


@contextlib.contextmanager
def _stdout_to_stderr():
    """Whatever is printed meanwhile (by this process or by a program it starts) goes to stderr."""
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        sys.stderr.flush()
        os.dup2(saved, 1)
        os.close(saved)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["default"]:
        print(json.dumps({"folder": str(default_folder())}))
        return 0
    if len(argv) == 2 and argv[0] in ("check", "make"):
        try:
            answer = check(argv[1]) if argv[0] == "check" else make(argv[1])
        except Exception as e:   # never a trace on the page: one plain line
            answer = {"ok": False, "problems": [item("play_failed")], "notes": [], "error": type(e).__name__}
        print(json.dumps(answer))
        return 0
    owned = owned_args(argv)
    if owned is not None and switches.is_on(OWNED_SWITCH):
        project, github, fingerprint = owned
        try:
            key = ownerkeyio.read_owner_key(sys.stdin)
        except ownerkeyio.OwnerKeyError as e:   # the key line is never echoed: the error holds only a plain reason
            print(json.dumps({"ok": False, "problems": [item("bad_owner_key", why=str(e))], "notes": []}))
            return 0
        try:
            with _stdout_to_stderr():   # stdout is for the one JSON answer; what start's pieces print goes to stderr
                answer = make(project, owner_key=key, github=github, fingerprint=fingerprint)
        except Exception as e:
            answer = {"ok": False, "problems": [item("play_failed")], "notes": [], "error": type(e).__name__}
        print(json.dumps(answer))
        return 0
    print("usage: python -m gatekeeper.judgepath default | check PROJECT | make PROJECT", file=sys.stderr)
    return 2


def owned_args(argv: list[str]):
    """(project, github, fingerprint) for `make PROJECT --owner-key-stdin [--github LOGIN [--key-fingerprint FP]]`, else None."""
    if len(argv) < 3 or argv[0] != "make" or "--owner-key-stdin" not in argv[2:]:
        return None
    rest, github, fingerprint, i = [a for a in argv[2:] if a != "--owner-key-stdin"], None, None, 0
    if len(rest) != len(argv) - 3:
        return None
    while i < len(rest):
        if rest[i] == "--github" and i + 1 < len(rest) and github is None and githubkeys.is_login(rest[i + 1]):
            github, i = rest[i + 1], i + 2
        elif rest[i] == "--key-fingerprint" and i + 1 < len(rest) and fingerprint is None:
            fingerprint, i = rest[i + 1], i + 2
        else:
            return None
    if fingerprint is not None and github is None:
        return None
    return argv[1], github, fingerprint


if __name__ == "__main__":
    sys.exit(main())
