"""Claude Code helpers: `claude -p` under the stored token, in a worktree."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import uuid
from pathlib import Path

from . import procs, prompt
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

ALLOWED_TOOLS = ("Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "Bash", "TodoWrite", "WebFetch", "WebSearch")

# What a helper may never run: each is a person's action, refused by code. (rule, one-line reason)
DENIED = (
    ("Bash(git push:*)", "pushing is a person's act"),
    ("Bash(git push --force:*)", "force-pushing is a person's act"),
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


def is_standin(claude_cmd: str) -> bool:
    return "standin_claude" in str(claude_cmd)


def helper_env(environ: dict, claude_cmd: str) -> dict:
    """The scrubbed environment for a Claude helper, with the stored token. Returns a new dict.

    Every way of logging in is removed (`helper.child_env`), the token from the Keychain is put in, and
    no browser opens. A stand-in `claude` needs no token. The Mac's own login is never used."""
    env = helper.child_env(dict(environ), scrub_auth=True)
    env["DO_NOT_TRACK"] = "1"
    env["RELATE_NO_BROWSER"] = "1"
    if is_standin(claude_cmd):
        return env
    token = claude_token.read_token()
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


def claim(ctx: HelperContext, session: str) -> tuple[bool, str]:
    """Runs `hooks claim` for the session in the helper's worktree. Returns (ok, one plain line)."""
    kit = ctx.kit
    part = ctx.part
    title = str(part.get("title") or part.get("id") or "")[:200]
    argv = [kit.python or sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(kit.copy),
            "--choice", str(part["id"]), "--session", session, "--folder", str(ctx.worktree), title]
    env = dict(ctx.environ)
    if kit.src:
        env["PYTHONPATH"] = kit.src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    if kit.relate:
        env["RELATE_PROGRAM"] = kit.relate
    env["DO_NOT_TRACK"] = "1"
    try:
        done = subprocess.run(argv, capture_output=True, text=True, cwd=str(ctx.worktree), env=env, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"the claim for {part.get('id')} could not run: {error}"
    text = (done.stdout + done.stderr).strip()
    if done.returncode == 0 and CLAIM_OK in done.stdout:
        return True, f"claimed {part.get('id')} for session {session[:8]}"
    last = text.splitlines()[-1] if text else "no answer"
    return False, f"the claim for {part.get('id')} was not recorded: {last}"[:300]


def build_argv(claude_cmd: str, prompt: str, session: str, model: str) -> list[str]:
    """The helper's command line (stream-json output, hook events, the session id, the model, the
    deny-list). Holds no token."""
    return [*shlex.split(claude_cmd), "-p", prompt, "--model", model, "--session-id", session,
            "--output-format", "stream-json", "--verbose", "--include-hook-events",
            "--setting-sources", "local,project", "--disable-slash-commands", "--max-turns", str(MAX_TURNS),
            "--allowedTools", ",".join(ALLOWED_TOOLS), "--disallowedTools", ",".join(DENIED_TOOLS)]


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
    ok, line = claim(ctx, session)
    if not ok:
        record.update(ended_at=utc_now(), end_reason="claim-missing", claim_line=line)
        write_json(paths.record, record)
        return record
    text = prompt.helper_prompt(ctx.part, ctx.version, "claude", None, settings.get("test"))
    paths.prompt.write_text(text, encoding="utf-8")
    argv = build_argv(claude_cmd, text, session, model)
    try:
        env = helper_env(ctx.environ, claude_cmd)
    except OvernightError as error:
        record.update(ended_at=utc_now(), end_reason="error", claim_line=str(error))
        write_json(paths.record, record)
        return record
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
