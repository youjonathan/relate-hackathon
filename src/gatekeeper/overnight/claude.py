"""Claude Code helpers: `claude -p` under the stored token, in a worktree."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from gatekeeper import hooks

from . import procs, prompt, safety, usage
from .layout import HelperContext, OvernightError, read_json, utc_now, write_json

# `tools/real-session` is Monday's; it is imported, never changed (run.py puts it on the path the same way)
_REAL_SESSION = str(Path(__file__).resolve().parents[3] / "tools" / "real-session")
if _REAL_SESSION not in sys.path:
    sys.path.insert(0, _REAL_SESSION)

import claude_token  # noqa: E402
import helper  # noqa: E402

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TURNS = 200
CLAIM_OK = "3 of 3 steps accepted"
NO_TOKEN = "no Claude token is stored, so no Claude helper can start (python3 tools/real-session/claude_token.py store)"

# No bare `Write`, `Edit` or `MultiEdit`: a bare name pre-approves paths outside the working folder
# (https://code.claude.com/docs/en/permissions, "Allow a file tool outside the working directories"). File
# edits are allowed by a path rule for the worktree only (`sandbox_settings`).
ALLOWED_TOOLS = ("Read", "Glob", "Grep", "Bash", "TodoWrite", "WebFetch", "WebSearch")

# What a helper may never run: each is a person's action, refused by code. (rule, one-line reason)
# These patterns match only the start of a command, so a reworded one (`sh -c 'git push'`, a python script)
# is not caught by them: they turn the plain forms into cards. What stops the rest is Claude Code's sandbox
# (SANDBOX below: writes only in the worktree, network only to package registries) and the removed git
# login (`safety.scrub_logins`): with no key, no agent and no credential helper, a push has no way in.
DENIED = (
    ("Bash(git push:*)", "pushing is a person's act"),
    ("Bash(git push --force:*)", "force-pushing is a person's act"),
    ("Bash(command git push:*)", "pushing is a person's act"),
    ("Bash(env git push:*)", "pushing is a person's act"),
    ("Bash(/usr/bin/git push:*)", "pushing is a person's act"),
    ("Bash(rm -rf /:*)", "deleting outside the folder loses work"),
    ("Bash(rm -rf ~:*)", "deleting outside the folder loses work"),
    ("Bash(curl -X POST:*)", "sending data to another machine is a person's act"),
    ("Bash(curl --data:*)", "sending data to another machine is a person's act"),
    ("Bash(git remote:*)", "changing where the work goes is a person's act"),
    ("Bash(git branch -D:*)", "deleting a branch loses work"),
    ("Bash(gh:*)", "GitHub is public and sends things to people"),
    ("Bash(vercel:*)", "deploying is a person's act"),
    ("Bash(netlify:*)", "deploying is a person's act"),
    ("Bash(railway:*)", "deploying is a person's act"),
    ("Bash(fly:*)", "deploying is a person's act"),
    ("Bash(flyctl:*)", "deploying is a person's act"),
    ("Bash(wrangler:*)", "deploying is a person's act"),
    ("Bash(modal:*)", "cloud machines cost money"),
    ("Bash(aws:*)", "cloud commands cost money or change accounts"),
    ("Bash(gcloud:*)", "cloud commands cost money or change accounts"),
    ("Bash(az:*)", "cloud commands cost money or change accounts"),
    ("Bash(heroku:*)", "deploying is a person's act"),
    ("Bash(firebase:*)", "deploying is a person's act"),
    ("Bash(supabase:*)", "it changes a live service"),
    ("Bash(docker push:*)", "publishing an image is public"),
    ("Bash(stripe:*)", "payments are money"),
    ("Bash(npm publish:*)", "publishing a package is public"),
    ("Bash(pnpm publish:*)", "publishing a package is public"),
    ("Bash(yarn publish:*)", "publishing a package is public"),
    ("Bash(yarn npm publish:*)", "publishing a package is public"),
    ("Bash(bun publish:*)", "publishing a package is public"),
    ("Bash(gem push:*)", "publishing a package is public"),
    ("Bash(npm pub:*)", "publishing a package is public"),
    ("Bash(twine:*)", "publishing a package is public"),
    ("Bash(cargo publish:*)", "publishing a package is public"),
    ("Bash(mail:*)", "sending mail goes to people"),
    ("Bash(sendmail:*)", "sending mail goes to people"),
    ("Bash(ssh:*)", "reaching another machine is a person's act"),
    ("Bash(scp:*)", "copying to another machine is a person's act"),
    ("Bash(rsync:*)", "copying to another machine is a person's act"),
    ("Bash(sudo:*)", "it changes the whole computer"),
    ("Bash(security:*)", "it reads or changes the Keychain"),
    ("Bash(open:*)", "it opens apps and pages in front of the person"),
    ("Bash(osascript:*)", "it drives other apps"),
)
DENIED_TOOLS = tuple(rule for rule, _ in DENIED)

# Claude Code's own sandbox and permission settings, passed with `--settings` (keys on
# https://code.claude.com/docs/en/sandboxing, https://code.claude.com/docs/en/settings-reference#sandbox-settings
# and https://code.claude.com/docs/en/permissions, read for Claude Code 2.1.314): the sandbox is on, Bash runs
# without a prompt only inside it, no retry outside it, shell writes only in the worktree and $TMPDIR (the
# default scope), network only to package registries, the gatekeeper's Unix socket so the helper's own
# `decide` and `say-back` work, and the person's logins on disk cannot be read. The sandbox covers shell
# commands only; the file tools are held to the worktree by `permissions.blockWritesOutsideWorkingDirectories`
# (v2.1.314 and later) and one `Edit(//<worktree>/**)` allow rule (Edit rules cover Write and MultiEdit too).
# The hooks' own files in the worktree are denied to both. The copy's `keys/` folder and the kit's config
# folder (`owner.key`) are denied to the sandbox (`denyRead`) and, as `Read` rules (which Claude Code also
# applies to Grep and Glob), to the file tools: the hooks run outside the sandbox and the gatekeeper holds the
# keys itself, so neither needs a helper's read.
REGISTRIES = ("registry.npmjs.org", "pypi.org", "files.pythonhosted.org")
HOOK_PATHS = (".relate-hook", ".claude/settings.json", ".claude/settings.local.json", ".codex",
              ".git")  # not `.claude/relate-hooks/`; `.git` is the worktree's pointer to its git folder
LOCAL_SETTINGS = Path(".claude") / "settings.local.json"
SETTING_SOURCES = "local"  # the only source read from disk: the worktree's `.claude/settings.local.json`, which must not exist
LOCAL_SETTINGS_EXIST = (".claude/settings.local.json is in this working folder, so no Claude helper starts here "
                        "(its hooks come from the run, not from a file the helper could have written)")


def hook_entries(kit) -> dict:
    """The `hooks` object of the kit's per-folder install (`hooks.install_one` builds it the same way: the
    same moments, groups and limits), each command built from the kit's own Python, source folder and relate
    program, with `-P` after the python path, so a module the helper writes in its worktree is never imported
    by a hook."""
    env = [f"PYTHONPATH={shlex.quote(kit.src)}", "DO_NOT_TRACK=1"] if kit.src else ["DO_NOT_TRACK=1"]
    if kit.relate:
        env.append(f"RELATE_PROGRAM={shlex.quote(kit.relate)}")
    launcher = (env, f"{shlex.quote(kit.python or sys.executable)} -P")
    return hooks.claude_hooks(kit.copy, kit.mode, kit.person, launcher)


def _rule_paths(path) -> list[str]:
    """The absolute path of a folder as a permission rule writes it (`//` + the path), as it is and with its
    links resolved when they differ, each with the folder's contents."""
    given, real = str(Path(path).absolute()), str(Path(path).resolve())
    return [f"/{p}{suffix}" for p in dict.fromkeys((given, real)) for suffix in ("", "/**")]


def sandbox_settings(socket: str | None, worktree: Path | None = None, hook_groups: dict | None = None,
                     keep_out: tuple | list = ()) -> dict:
    """The `--settings` object: the sandbox and the permission limits, with the gatekeeper's socket and the
    helper's `worktree` when given, and the hooks (`hook_entries`) when given. `keep_out` is the folders no
    shell command and no file tool may read (`safety.key_folders`). Holds no token."""
    unix = [socket] if socket else []
    allow_write: list[str] = []
    box: dict = {
        "enabled": True,
        "autoAllowBashIfSandboxed": True,
        "allowUnsandboxedCommands": False,
        "failIfUnavailable": True,
        "network": {"allowedDomains": list(REGISTRIES), "allowUnixSockets": unix},
        "filesystem": {"denyRead": [f"~/{rel}" for rel in safety.SECRET_HOME_PATHS], "allowWrite": allow_write,
                       "denyWrite": []},
    }
    settings: dict = {"sandbox": box, "permissions": {"blockWritesOutsideWorkingDirectories": True}}
    if keep_out:
        box["filesystem"]["denyRead"] += [str(Path(p).absolute()) for p in keep_out]
        settings["permissions"]["deny"] = [f"{tool}({rule})" for p in keep_out for rule in _rule_paths(p)
                                           for tool in ("Read", "Grep", "Glob")]
    if hook_groups:
        settings["hooks"] = hook_groups
    if worktree is not None:
        root = str(Path(worktree).resolve())
        guarded = [f"{root}/{rel}" for rel in HOOK_PATHS]
        box["filesystem"]["denyWrite"] = guarded
        settings["permissions"]["allow"] = [f"Edit(/{root}/**)"]  # `//` + the absolute path, as an Edit rule writes it
        settings["permissions"]["deny"] = settings["permissions"].get("deny", []) + [
            f"Edit(/{path}{'/**' if path.endswith('.codex') else ''})" for path in guarded]
    return settings


def is_standin(claude_cmd: str) -> bool:
    """True only when the command's script file is `standin_claude.py` or a test wrapper named `standin_*`:
    the first word, or the second when the first is an interpreter (`python3 .../standin_claude.py`)."""
    try:
        words = shlex.split(str(claude_cmd))
    except ValueError:
        return False
    if not words:
        return False
    script = words[1] if len(words) > 1 and os.path.basename(words[0]).startswith("python") else words[0]
    name = os.path.basename(script)
    return name == "standin_claude.py" or (name.startswith("standin_") and name.endswith(".py"))


def helper_env(environ: dict, claude_cmd: str, signin: dict | None = None) -> dict:
    """The scrubbed environment for a Claude helper, with the stored token. Returns a new dict.

    A helper started under one of the laptop's Claude sign-ins (`signin`, an entry of its signins file) gets no stored
    token: `CLAUDE_CODE_OAUTH_TOKEN` beats `CLAUDE_CONFIG_DIR`, so with it the helper would spend the stored token's
    account whatever the sign-in. It gets `CLAUDE_CONFIG_DIR` set to the sign-in's folder instead, and Claude Code uses
    that folder's own login (docs/work-list.md, "Sign-ins in the overnight run").

    Every way of logging in is removed (`helper.child_env`), git's and GitHub's logins too
    (`safety.scrub_logins`), the token from the Keychain is put in, and no browser opens. A stand-in
    `claude` needs no token. The Mac's own login is never used."""
    env = safety.scrub_logins(helper.child_env(dict(environ), scrub_auth=True))
    env["DO_NOT_TRACK"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for name in ("PYTHONSAFEPATH", "PYTHONPATH"):  # the run's own, never the helper's: its tests import its own code
        env.pop(name, None)
    env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] = "1"  # Claude Code takes the token out of its commands' and hooks' environment
    env["RELATE_NO_BROWSER"] = "1"
    if signin:
        env.pop(helper.KEEP, None)   # kept by `dropped_names`; a sign-in's helper must not carry the stored token's account
        env["CLAUDE_CONFIG_DIR"] = str(signin["folder"])
        return env
    if is_standin(claude_cmd):
        return env
    token = safety.stored_token()  # read once and kept for the run, so the safety checks have it too
    if not token:
        raise OvernightError(NO_TOKEN)
    env[helper.KEEP] = token
    return env


def preflight(claude_cmd: str, environ: dict) -> tuple[bool, str]:
    """Checks `claude auth status` says a stored token on the first-party service. Returns
    (ok, one plain line)."""
    if is_standin(claude_cmd):
        return True, "the stand-in claude is used, so no login is checked"
    try:
        cmd = shlex.split(claude_cmd)
        env = helper_env(environ, claude_cmd)
    except OvernightError as error:
        return False, str(error)
    except ValueError:
        return False, f"the claude command {claude_cmd!r} cannot be read"
    try:
        version = subprocess.run([*cmd, "--version"], capture_output=True, text=True, timeout=120, env=env)
    except (OSError, subprocess.SubprocessError):
        return False, f"`{claude_cmd} --version` could not be run; is claude installed?"
    if version.returncode != 0:
        return False, f"`{claude_cmd} --version` fails; is claude installed?"
    try:
        status = subprocess.run([*cmd, "auth", "status"], capture_output=True, text=True, timeout=120, env=env)
        data = json.loads(status.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False, "`claude auth status` gave no answer that can be read"
    if not isinstance(data, dict) or data.get("loggedIn") is not True:
        return False, "claude is not logged in with the stored token"
    method, provider = data.get("authMethod"), data.get("apiProvider")
    if method != "oauth_token" or provider != "firstParty":
        return False, (f"claude's way in is {method or 'not shown'} on {provider or 'not shown'}, "
                       "not the stored token on the first-party service")
    return True, "claude is logged in with the stored token on the first-party service"


NO_WEEK = "Claude gave no weekly reading under this sign-in, so this run is capped in helper-hours"


def probe_argv(cmd: list[str]) -> list[str]:
    """The probe's command line, isolated like the real-session smoke call (tools/real-session/run.py): no user
    settings, hooks, plugins, tool servers, skills or tools, and no saved session; it runs in an empty folder."""
    return [*cmd, "-p", "ok", "--model", DEFAULT_MODEL, "--max-turns", "1", "--no-session-persistence",
            "--output-format", "stream-json", "--verbose", "--setting-sources", "local,project", "--strict-mcp-config",
            "--disable-slash-commands", "--tools", ""]


def weekly_reading(claude_cmd: str, environ: dict) -> float | None:
    """The percent of Claude's week as Claude reports it under the stored token right now, or None when it gives
    no weekly number (the 5-hour window is never a stand-in). One tiny call is made; a stand-in `claude` and any
    failure give None."""
    if is_standin(claude_cmd):
        return None
    try:
        cmd = shlex.split(claude_cmd)
        env = helper_env(environ, claude_cmd)
        with tempfile.TemporaryDirectory() as empty:
            done = subprocess.run(probe_argv(cmd), capture_output=True, text=True, timeout=90, env=env,
                                  cwd=empty, stdin=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError, OvernightError):
        return None
    pairs = [("", line) for line in (done.stdout or "").splitlines()]
    weeks = [r["percent"] for r in usage._readings_of(usage._json_pairs(pairs))
             if r["window"] == usage.WEEK and r["percent"] is not None]
    return weeks[-1] if weeks else None


def claim(ctx: HelperContext, session: str) -> tuple[bool, str]:
    """Runs `hooks claim` for the session in the helper's worktree. Returns (ok, one plain line)."""
    kit = ctx.kit
    part = ctx.part
    title = str(part.get("title") or part.get("id") or "")[:200]
    argv = [kit.python or sys.executable, "-P", "-m", "gatekeeper.hooks", "claim", "--copy", str(kit.copy),
            "--choice", str(part["id"]), "--session", session, "--folder", str(ctx.worktree), title]
    env = dict(ctx.environ)
    if kit.src:
        env["PYTHONPATH"] = kit.src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    if kit.relate:
        env["RELATE_PROGRAM"] = kit.relate
    env["DO_NOT_TRACK"] = "1"
    env["PYTHONSAFEPATH"] = "1"
    try:
        done = subprocess.run(argv, capture_output=True, text=True, cwd=str(ctx.worktree), env=env, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"the claim for {part.get('id')} could not run: {error}"
    text = (done.stdout + done.stderr).strip()
    if done.returncode == 0 and CLAIM_OK in done.stdout:
        return True, f"claimed {part.get('id')} for session {session[:8]}"
    last = text.splitlines()[-1] if text else "no answer"
    return False, f"the claim for {part.get('id')} was not recorded: {last}"[:300]


def build_argv(claude_cmd: str, prompt: str, session: str, model: str, socket: str | None = None,
               worktree: Path | None = None, hook_groups: dict | None = None,
               keep_out: tuple | list = ()) -> list[str]:
    """The helper's command line (stream-json output, hook events, the session id, the model, the
    deny-list, the sandbox with the gatekeeper's `socket`, file writes held to `worktree`, the folders of the kit's keys kept unread, the hooks the run
    gives it in `--settings` and no settings file loaded but the worktree's `local` one). Holds no token."""
    return [*shlex.split(claude_cmd), "-p", prompt, "--model", model, "--session-id", session,
            "--output-format", "stream-json", "--verbose", "--include-hook-events",
            "--setting-sources", SETTING_SOURCES, "--disable-slash-commands", "--max-turns", str(MAX_TURNS),
            "--allowedTools", ",".join(ALLOWED_TOOLS), "--disallowedTools", ",".join(DENIED_TOOLS),
            "--settings", json.dumps(sandbox_settings(socket, worktree, hook_groups, keep_out), separators=(",", ":"))]


def exclude_local_settings(worktree: Path) -> None:
    """Adds `/.claude/settings.local.json` to the repository's shared exclude file, so the run's `git add -A`
    never commits the stand-in's hook file, whatever the machine's global git ignore says."""
    hooks.add_excludes(worktree, ("/" + LOCAL_SETTINGS.as_posix(),))

def start(ctx: HelperContext) -> dict:
    """Claims the part, starts the helper under the stamping wrapper and returns its record (the
    `record.json` shape in layout), also written to record.json."""
    paths = ctx.run.helper(ctx.n)
    settings = ctx.settings or {}
    claude_cmd = settings.get("claude_cmd") or "claude"
    model = settings.get("model") or DEFAULT_MODEL
    session = str(uuid.uuid4())
    record = {"n": ctx.n, "part": {"id": ctx.part.get("id"), "title": ctx.part.get("title")}, "program": "claude",
              "session": session, "branch": ctx.branch, "worktree": str(ctx.worktree), "pid": None,
              "started_at": utc_now(), "ended_at": None, "end_reason": None, "exit_code": None, "argv": [],
              "wip_commit": None, "merge": None}
    paths.root.mkdir(parents=True, exist_ok=True)
    try:  # the token is read first: nothing is claimed when no helper can start
        env = helper_env(ctx.environ, claude_cmd, ctx.signin if ctx.signin and ctx.signin.get("tool") == "claude" else None)
    except OvernightError as error:
        record.update(ended_at=utc_now(), end_reason="error", claim_line=str(error))
        write_json(paths.record, record)
        return record
    standin = is_standin(claude_cmd)
    groups = hook_entries(ctx.kit)
    local = Path(ctx.worktree) / LOCAL_SETTINGS
    if standin:  # the stand-in reads no `--settings`, only this file: it gets the same entries there
        local.parent.mkdir(parents=True, exist_ok=True)
        write_json(local, {"hooks": groups})
        exclude_local_settings(Path(ctx.worktree))
    elif local.exists() or local.is_symlink():
        record.update(ended_at=utc_now(), end_reason="error", claim_line=LOCAL_SETTINGS_EXIST)
        write_json(paths.record, record)
        return record
    ok, line = claim(ctx, session)
    if not ok:
        record.update(ended_at=utc_now(), end_reason="claim-missing", claim_line=line)
        write_json(paths.record, record)
        return record
    text = prompt.helper_prompt(ctx.part, ctx.version, "claude", None, settings.get("test"))
    paths.prompt.write_text(text, encoding="utf-8")
    argv = build_argv(claude_cmd, text, session, model, str(ctx.kit.copy / "gatekeeper.sock"), ctx.worktree,
                      groups, safety.key_folders(ctx.kit.copy, ctx.kit.home))
    record["pid"] = procs.spawn_stamped(argv, ctx.worktree, env, paths)
    record["argv"] = argv
    write_json(paths.record, record)
    return record


def end_reason(paths) -> str | None:
    """Why the helper ended; None while it runs (no `exit.json` yet).

    Read from `exit.json` and the last `result` line of the stamped stream (`helper.end_reason_of`):
    "finished", "max-turns" or "error". A helper that ended "finished" with a `NEEDS A PERSON:` line in
    its result text is "needs-person". This never returns "stopped", "cap", "stop-time" or "dropped":
    a stop is the run's own act, so the run sets that reason itself when it stops the helper (its
    `exit.json` then holds the signal's code, which this function would call "error")."""
    done = read_json(paths.exit)
    if done is None:
        return None
    result = None
    for _, text in procs.read_stamped(paths.stream):
        try:
            item = json.loads(text)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("type") == "result":
            result = item
    reason = helper.end_reason_of(False, done.get("code"), result)
    if reason == "finished" and prompt.needs_person_lines(str(result.get("result") or "")):
        return "needs-person"
    return reason
