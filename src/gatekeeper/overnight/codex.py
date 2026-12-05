"""Codex helpers: `codex exec` in a worktree, in Codex's workspace-write sandbox with no network.

The claim. The Codex pre-tool hook performs a helper's exact `claim` command itself, and records the
Agent as `codex` under the session it runs for; a claim made by the run would record `claude-code`
and records are add-only, so the run never claims for Codex. The command in the prompt names no
`--session` (the option is optional, and the hook fills in the session it runs for), so the exact
command is known before Codex starts, in every mode, and the hook needs to say nothing at the start."""
from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

from gatekeeper import hooks
from gatekeeper.launcher import LAUNCHER, LAUNCHER_PATH

from . import procs, prompt, safety
from .cards import _unwrap as cards_unwrap
from .layout import HelperContext, HelperPaths, Kit, log, read_json, utc_now, write_json

EXTRA_ENV = {"DO_NOT_TRACK": "1", "RELATE_NO_BROWSER": "1"}
DROPPED_ENV = ("OPENAI_API_KEY", "OPENAI_BASE_URL")
EVENTS_DONE = ("turn.completed", "turn.failed")


# ---- the hooks ----------------------------------------------------------------------------

def _local_command_ok(command, kit: Kit) -> bool:
    """A local entry's command line: only our usual assignments, one python, then exactly
    `-m gatekeeper.hooks run --copy <copy> --mode <mode> --person <person> --program codex`."""
    if not isinstance(command, str):
        return False
    try:
        words = shlex.split(command)
        at = words.index("-m")
    except ValueError:
        return False
    head, tail = words[:at], words[at:]
    if not head or "python" not in head[-1]:
        return False
    for word in head[:-1]:
        name, eq, _ = word.partition("=")
        if not eq or name not in ("PYTHONPATH", "DO_NOT_TRACK", "RELATE_PROGRAM"):
            return False
    want = ["-m", hooks.MODULE, "run", "--copy", str(kit.copy), "--mode", kit.mode, "--person", kit.person,
            "--program", hooks.CODEX_TOOL]
    return tail == want


def _kit_copy_same(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


def verify_hooks(kit: Kit, worktree: Path) -> tuple[bool, str]:
    """True only when the worktree's `.codex/hooks.json` holds exactly the kit's entries and
    `.relate-hook` exactly the launcher's text, and `.git` neither a link nor anything but a git folder or a `gitdir:` pointer file. Returns (ok, one plain line).

    Two forms are accepted. Shared: the six entries `install --shared --codex` writes, `.relate-hook`
    byte for byte the launcher's text, and a kit file for this clone naming this kit's copy. Local: the
    six entries `install --codex` writes, whose command lines name this kit's copy, mode and person.
    Anything else in the file, a changed entry, a missing one, or a project Codex config of its own
    means no Codex helper: the hook-trust bypass would run it too."""
    worktree = Path(worktree)
    pointer = worktree / ".git"  # a linked worktree's `.git` is a file naming its git folder; a link could name any
    try:
        sound = (pointer.is_dir() or pointer.read_text(encoding="utf-8").startswith("gitdir: ")) and not pointer.is_symlink()
    except (OSError, ValueError):
        sound = False
    if not sound:
        return False, ".git in the worktree is a link or not a git pointer, so no Codex helper"
    path = worktree / hooks.CODEX_SETTINGS
    if not path.is_file():
        return False, "no .codex/hooks.json in the worktree, so no Codex helper"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, ".codex/hooks.json cannot be read, so no Codex helper"
    if not isinstance(data, dict) or set(data) != {"hooks"} or not isinstance(data["hooks"], dict):
        return False, ".codex/hooks.json holds more than the kit's hooks, so no Codex helper"
    entries = data["hooks"]
    if set(entries) != set(hooks.CODEX_EVENTS):
        return False, ".codex/hooks.json does not hold exactly the kit's six hook moments, so no Codex helper"
    shared = {event: [group] for event, group in hooks.shared_groups(True)}
    if all(entries[e] == shared[e] for e in hooks.CODEX_EVENTS):
        try:
            launcher = (worktree / LAUNCHER_PATH).read_bytes()
        except OSError:
            return False, ".relate-hook is missing from the worktree, so no Codex helper"
        if launcher != LAUNCHER.encode("utf-8"):
            return False, ".relate-hook is not the launcher's own text, so no Codex helper"
        values = hooks.read_kit(worktree)
        if not values or not values.get("RELATE_COPY"):
            return False, "this clone has no kit file, so no Codex helper"
        if not _kit_copy_same(values["RELATE_COPY"], kit.copy):
            return False, "this clone's kit file names another copy than this run's, so no Codex helper"
        form = "shared"
    else:
        for event in hooks.CODEX_EVENTS:
            groups = entries[event]
            if not (isinstance(groups, list) and len(groups) == 1 and isinstance(groups[0], dict)
                    and set(groups[0]) == {"hooks"} and isinstance(groups[0]["hooks"], list)
                    and len(groups[0]["hooks"]) == 1 and isinstance(groups[0]["hooks"][0], dict)):
                return False, f".codex/hooks.json holds an entry that is not the kit's ({event}), so no Codex helper"
            handler = groups[0]["hooks"][0]
            if (set(handler) != {"type", "command", "timeout"} or handler["type"] != "command"
                    or handler["timeout"] != hooks.event_timeout(event)
                    or not _local_command_ok(handler["command"], kit)):
                return False, f".codex/hooks.json holds an entry that is not the kit's ({event}), so no Codex helper"
        form = "local"
    if (worktree / ".codex" / "config.toml").exists():  # the folder is trusted inline: it could undo the sandbox
        return False, "this project has its own .codex/config.toml, which the run does not trust overnight"
    return True, f"the worktree's Codex hooks are exactly the kit's ({form} form)"


# ---- the command --------------------------------------------------------------------------

def helper_env(environ: dict) -> dict:
    """The environment for a Codex helper, with git's, GitHub's and the registries' logins taken out
    (`safety.scrub_logins`). Returns a new dict."""
    env = safety.scrub_logins({k: v for k, v in dict(environ).items() if k not in DROPPED_ENV})
    env.update(EXTRA_ENV)
    for name in ("PYTHONSAFEPATH", "PYTHONPATH"):  # the run's own, never the helper's: its tests import its own code
        env.pop(name, None)
    return env


def _toml_string(text: str) -> str:
    return json.dumps(text)  # a JSON string is a valid TOML basic string


def build_argv(codex_cmd: str, prompt: str, worktree: Path, model: str | None,
               extra: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The helper's command line (exec, JSON output, the worktree, the sandbox, the hook trust).
    `extra` holds more flags, placed before the prompt (a check passes its stand-in model's here)."""
    here = str(Path(worktree).resolve())
    if Path(codex_cmd).exists():
        argv = [codex_cmd]
    else:
        argv = shlex.split(codex_cmd) or ["codex"]
    argv += ["exec", "--json", "-s", "workspace-write", "-C", here,
             "--ignore-user-config", "-c", "check_for_update_on_startup=false",
             "-c", "sandbox_workspace_write.network_access=false",
             "-c", "projects={" + _toml_string(here) + "={trust_level=\"trusted\"}}",
             "--dangerously-bypass-hook-trust", "--disable", "plugins"]  # no plugin: its hooks would be trusted too
    if model:
        argv += ["-m", model]
    argv += list(extra)
    argv.append(prompt)
    return argv


# ---- the claim ----------------------------------------------------------------------------

def claim_text(kit: Kit, part: dict) -> str | None:
    """The exact claim command for the prompt, in the form the Codex pre-tool hook performs; None when
    the part's id or title cannot be written in that form."""
    part_id = str(part.get("id") or "")
    title = re.sub(r'[\"$`\\\r\n]+', " ", str(part.get("title") or part_id))
    title = " ".join(title.split())[:120]
    if not part_id or not title:
        return None
    command = hooks.claim_command(kit.copy).replace(
        ' --choice PART_ID "task title"', f' --choice {shlex.quote(part_id)} "{title}"')
    if len(command) > hooks.FORM_MAX or not hooks.helper_form(command):
        return None
    return command


def _events(path) -> list[dict]:
    """The stream's JSON events, in order (a line that is not a JSON object is skipped)."""
    out = []
    for _, line in procs.read_stamped(path):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def thread_id(paths: HelperPaths) -> str | None:
    for event in _events(paths.stream):
        if event.get("type") == "thread.started" and isinstance(event.get("thread_id"), str) and event["thread_id"]:
            return event["thread_id"]
    return None


def start(ctx: HelperContext) -> dict:
    """Starts the helper under the stamping wrapper and returns its record (the `record.json` shape
    in layout), also written to record.json."""
    return start_with(ctx)


def start_with(ctx: HelperContext, model: str | None = None, extra: list[str] | tuple[str, ...] = (),
               env_extra: dict | None = None) -> dict:
    """`start` with a model, more flags and more environment (a check's stand-in model uses all three).
    The session is null in the record until `claim_seen` reads it from the stream."""
    paths = ctx.run.helper(ctx.n)
    part = {"id": ctx.part.get("id"), "title": ctx.part.get("title")}
    record = {"n": ctx.n, "part": part, "program": "codex", "session": None, "branch": ctx.branch,
              "worktree": str(ctx.worktree), "pid": None, "started_at": utc_now(), "ended_at": None,
              "end_reason": None, "exit_code": None, "argv": [], "wip_commit": None, "merge": None}

    def refuse(line: str) -> dict:
        # `claim_line` carries the reason the summary shows as "did not start: <why>"
        record.update(end_reason="claim-missing", ended_at=utc_now(), claim_line=f"did not start: {line}")
        write_json(paths.record, record)
        log(ctx.run, f"helper {ctx.n:02d} ({part['title']}): not started: {line}")
        return record

    ok, line = verify_hooks(ctx.kit, ctx.worktree)
    if not ok:
        return refuse(line)
    claim = claim_text(ctx.kit, ctx.part)
    if claim is None:
        return refuse("the part's id or title cannot be written as a claim command the hook performs, so no Codex helper")
    text = prompt.helper_prompt(ctx.part, ctx.version, "codex", claim, ctx.settings.get("test"))
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.prompt.write_text(text, encoding="utf-8")
    argv = build_argv(ctx.settings.get("codex_cmd") or "codex", text, ctx.worktree, model, extra)
    env = helper_env(ctx.environ)
    env.update(env_extra or {})
    record["pid"] = procs.spawn_stamped(argv, ctx.worktree, env, paths)
    record["argv"] = [("(the prompt: prompt.md)" if a == text else a) for a in argv]
    write_json(paths.record, record)
    log(ctx.run, f"helper {ctx.n:02d} ({part['title']}): started codex, process {record['pid']}")
    return record


def _agent_took(copy: Path, session: str, part_id: str) -> bool:
    """Read-only, through Relate's read-only server: whether the session's Agent TOOK a Work that
    SERVES the part."""
    from gatekeeper import client, sorting
    from gatekeeper.pagedata import ReadOnlyConnection
    name = client.copy_name(copy)
    if name is None:
        raise ValueError(f"{copy} is not a copy folder")
    agent = hooks.agent_item_id(name, session)
    conn = ReadOnlyConnection(Path(copy) / "graph")
    try:
        found = sorting.run(conn, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice {id: $c}) "
                                  "RETURN w.id AS work", {"a": agent, "c": part_id})
    finally:
        conn.close()
    return bool(found)


def _worked_unclaimed(paths: HelperPaths, ctx: HelperContext, record: dict) -> bool:
    """Whether an `item.completed` of a command execution (other than the claim command itself) or a
    file change has finished in the stream."""
    claim = claim_text(ctx.kit, record.get("part") or ctx.part)
    for event in _events(paths.stream):
        item = event.get("item")
        if event.get("type") != "item.completed" or not isinstance(item, dict):
            continue
        if item.get("type") == "file_change":
            return True
        if item.get("type") == "command_execution":
            command = cards_unwrap(item.get("command"))
            if (claim and claim in command) or hooks.helper_form(command):
                continue
            return True
    return False


def claim_seen(ctx: HelperContext, record: dict) -> tuple[bool | None, str]:
    """Whether a Work for the helper's thread serves the part: (True, line), (False, line), or
    (None, line) while it is not yet known. Reads the thread id from the stream's `thread.started`
    event and writes it into the record's `session`."""
    paths = ctx.run.helper(ctx.n)
    session = record.get("session") or thread_id(paths)
    if not session:
        return None, "the Codex thread has not started yet"
    if record.get("session") != session:
        record["session"] = session
        write_json(paths.record, record)
    part_id = str((record.get("part") or ctx.part).get("id") or "")
    try:
        taken = _agent_took(ctx.kit.copy, session, part_id)
    except Exception as e:  # a graph that cannot be read is "not known", never a verdict
        return None, f"the graph could not be read yet: {e}"
    if taken:
        return True, "the helper recorded a task that serves its part"
    if _worked_unclaimed(paths, ctx, record):
        return False, "the helper ran a command or changed a file with no task recorded for its part"
    done = any(e.get("type") in EVENTS_DONE for e in _events(paths.stream)) or paths.exit.is_file()
    if done:
        return False, "the helper's first turn ended with no task recorded for its part"
    return None, "the helper has not recorded its task yet"


# ---- the end ------------------------------------------------------------------------------

def last_message(paths: HelperPaths) -> str:
    """The text of the stream's last agent message ("" when there is none)."""
    text = ""
    for event in _events(paths.stream):
        item = event.get("item")
        if event.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
            text = str(item.get("text") or "")
    return text


def end_reason(paths: HelperPaths) -> str | None:
    """Why the helper ended, None while it runs (no `exit.json` yet). "finished": the exit code is 0
    and the last turn completed. "needs-person": the same, but the last agent message has a
    `NEEDS A PERSON:` line. "error": anything else. Never "stopped": the run sets that."""
    done = read_json(paths.exit)
    if done is None:
        return None
    turns = [e["type"] for e in _events(paths.stream) if e.get("type") in EVENTS_DONE]
    if done.get("code") != 0 or not turns or turns[-1] != "turn.completed":
        return "error"
    if prompt.needs_person_lines(last_message(paths)):
        return "needs-person"
    return "finished"
