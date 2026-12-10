"""The judge's path (switch `judge_path`, docs/judge-path.md): from the desktop app's first-launch page to a real
Clipboard project on this Mac, with no Terminal.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.judgepath default
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.judgepath check PROJECT
    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.judgepath make PROJECT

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

`page_state` and `tour_seen` answer the page server's `GET /api/judge` and `POST /api/judge/tour-seen`.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import switches
from .name import DISPLAY_NAME

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "templates" / "clipboard"
EXAMPLE = REPO / "demo" / "sessions" / "example"
EXAMPLE_COPY = "jonathan"           # the copy of the example the app shows, as `./try` reports on it
PERSON = "judge"                    # the judge's own name in their copy (shown as "Judge"); also their laptop's name
SWITCH = "judge_path"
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
    "no_claude": ("Claude Code is not installed, so no AI helper can build on the project yet; every screen still opens.",
                  "Open Terminal, run curl -fsSL https://claude.ai/install.sh | bash, then run claude once and sign in."),
}


class JudgeError(Exception):
    pass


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
    if not (TEMPLATE / "dist" / "index.html").is_file() or not (EXAMPLE / "session.toml").is_file():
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


def make(project, now=None) -> dict:
    """The whole path; see the module's words. Removes what it made when a step fails."""
    from .start import write_json
    project = Path(project)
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
        copy = play_example(home)
        at = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
        write_json(home / JUDGE_FILE, {"tour_seen": False, "notes": looked["notes"], "made_at": at})
        write_json(home / "start.json", {"judge": True, "project": str(project), "person": PERSON, "port": None,
                                         "example": EXAMPLE_COPY, "made_at": at})
    except JudgeError as e:
        for path in reversed(made):
            shutil.rmtree(path, ignore_errors=True)
        if project not in made and project.exists() and str(e) == "copy_failed":
            shutil.rmtree(project, ignore_errors=True)   # a copy that stopped part way left only our own files
        return {"ok": False, "problems": [item(str(e), folder=project)], "notes": looked["notes"]}
    return {"ok": True, "project": str(project), "home": str(home), "copy_dir": str(copy), "notes": looked["notes"]}


# ---- what the page server answers (GET /api/judge, POST /api/judge/tour-seen) -----------------------------------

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
    return {"judge": True, "tour_seen": data.get("tour_seen") is True, "mark": MARK, "notes": notes}


def is_judge_copy(copy_dir) -> bool:
    return _read(copy_dir) is not None


def tour_seen(copy_dir) -> dict:
    """Records that the tour was shown once (it opens by itself only the first time)."""
    from .start import write_json
    data = _read(copy_dir)
    if data is None:
        return {"ok": False}
    write_json(_judge_file(copy_dir), {**data, "tour_seen": True})
    return {"ok": True}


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
    print("usage: python -m gatekeeper.judgepath default | check PROJECT | make PROJECT", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
