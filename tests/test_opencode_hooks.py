"""The OpenCode adapter of the hooks (docs/hooks.md): hook JSON fed to `run --program opencode` and `wait --program
opencode` against a real running `up` in temporary folders, with a software passkey for the person's signed change.

The inputs have the shapes the plugin sends (captured from OpenCode 1.19.6, `Evidence/OpenCode listener 2026-12-06/`
in the vault: `fake-hook-logs/`, `review-fake-hook-logs/`): `session_id` `ses_...`, `cwd` the project folder, Claude
Code's tool names, `tool_input` OpenCode's own arguments plus an absolute `file_path`, `tool_response`
`{title, output, metadata}`, `stop_hook_active` on `Stop`, `parent_session_id` on a task-tool child. The helper's own
commands (`claim`, `say-back`, `decide`) get only `RELATE_HOOKS_SESSION`. Every `up` and every hook is a real
subprocess, stopped by its process id. No real OpenCode runs and no model is called here."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import hooks
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first, second
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, cli, files_of, rows, sign, start, world)  # noqa: F401
from test_hooks import git

OS = "ses_db4916551ffewMSfxUbeXF2gkc"  # an OpenCode session id, as captured
OS2 = "ses_db47d9e48ffesV9JsEn377Amn3"
CHILD = "ses_db47ce137ffeZ8fmhC2XFj4mVI"  # a task-tool child of OS
REPO = Path(__file__).resolve().parent.parent
V2 = "version-laptop-v2"


@pytest.fixture(autouse=True)
def _kit(monkeypatch, tmp_path):
    """The plugin names the kit file in every call's environment: the waiter re-reads its mode there."""
    kit = tmp_path / "relate-kit.env"
    kit.write_text("RELATE_MODE='tell'\n", encoding="utf-8")
    monkeypatch.setitem(ENV, hooks.KIT_ENV, str(kit))
    monkeypatch.setitem(ENV, "DO_NOT_TRACK", "1")
    for name in ("RELATE_SWITCHES_ON", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE", hooks.SESSION_ENV):
        monkeypatch.delitem(ENV, name, raising=False)


def project(world):
    top = world.tmp / "proj"
    top.mkdir(parents=True, exist_ok=True)
    if not (top / ".git").exists():
        git("init", "-q", "-b", "main", cwd=top)
    return top


def ohook(world, event, mode="tell", session=OS, extra=None, cwd=None, env=None, program="opencode"):
    """One OpenCode hook moment: the JSON on stdin, run in the project directory. (parsed stdout or None, exit code, stderr)."""
    cwd = cwd or project(world)
    data = {"hook_event_name": event, "session_id": session, "cwd": str(cwd), **(extra or {})}
    argv = [sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", str(world.laptop), "--mode", mode,
            "--person", JONATHAN, "--program", program]
    done = subprocess.run(argv, input=json.dumps(data), capture_output=True, text=True, cwd=cwd,
                          env={**ENV, **(env or {})}, timeout=120)
    out = json.loads(done.stdout) if done.stdout.strip() else None
    return out, done.returncode, done.stderr


def tool(name, tool_input, response=None, call="call_b3356e161fd2_0"):
    data = {"tool_name": name, "tool_input": tool_input, "tool_use_id": call}
    if response is not None:
        data["tool_response"] = {"title": name, "output": response, "metadata": {}}
    return data


def write_call(path, name="Write", response=None):
    return tool(name, {"filePath": os.path.basename(str(path)), "content": "x\n", "file_path": str(path)}, response)


def bash(command, response=None, **more):
    return tool("Bash", {"command": command, "description": "a command", **more}, response, call="call_95953766a0e1_0")


def context(out):
    assert out is not None, "the hook said nothing"
    return out["hookSpecificOutput"]["additionalContext"]


def agent(session=OS, inner=""):
    return hooks.agent_item_id("laptop", session, inner)


def heard(world, session=OS, inner=""):
    return sorted(r["v"] for r in rows(
        world, "MATCH (:Agent {id: $a})-[:HEARD]->(h:Heard)-[:OF]->(v:Version) RETURN v.id AS v", a=agent(session, inner)))


def work_of(world, session=OS):
    r = rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) "
                    "RETURN w.id AS work, w.title AS title, c.id AS choice", a=agent(session))
    assert len(r) == 1, r
    return r[0]


def helper_env(session=OS):
    """What the plugin gives the helper's own shell: only the session variable."""
    return {**{k: v for k, v in ENV.items() if k != hooks.SESSION_ENV}, hooks.SESSION_ENV: session}


def helper_cmd(world, *args, session=OS, cwd=None, env=None):
    return subprocess.run([sys.executable, "-m", "gatekeeper.hooks", *args], capture_output=True, text=True,
                          cwd=cwd or project(world), env=env or helper_env(session), timeout=120)


def claim_cmd(world, choice=CHOICE_MATCH, title="the task", session=OS, cwd=None):
    return helper_cmd(world, "claim", "--copy", str(world.laptop), "--choice", choice, title, session=session, cwd=cwd)


def begin(world, ups, mode="tell", session=OS, claim=CHOICE_MATCH, env=None):
    """`up` running, version 1 signed, an OpenCode session started and (by `claim`) a task taken."""
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = ohook(world, "SessionStart", mode, session, {"source": "startup"}, env=env)
    assert code == 0, err
    if claim:
        done = claim_cmd(world, claim, "the task", session)
        assert done.returncode == 0, done.stderr
    return up, out


def state_of(world, session=OS):
    return json.loads((project(world) / ".opencode" / "relate-hooks" / f"{hooks.sha16(session)}.json").read_text())


# ---- the program, its folder and its names -------------------------------------------------

def test_opencode_is_a_run_program_and_one_that_can_hear():
    assert hooks.OPENCODE_TOOL == "opencode" and "opencode" in hooks.PROGRAMS  # the screens' lists are pinned to it
    assert hooks.RUN_PROGRAMS == hooks.PROGRAMS
    assert hooks.short_session(OS, True) == OS[-8:]


def test_session_start_registers_an_opencode_agent_and_tells_the_facts_with_no_session_option(world, ups):
    top = project(world)
    (top / "sub").mkdir()
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = ohook(world, "SessionStart", extra={"source": "startup"}, cwd=top / "sub")
    assert code == 0, err
    me = rows(world, "MATCH (a:Agent {id: $a}) OPTIONAL MATCH (a)-[:WORKS_FOR]->(p:Person) "
                     "RETURN a.name AS name, a.tool AS tool, p.name AS person", a=agent())
    assert me == [{"name": f"proj {OS[-8:]}", "tool": "opencode", "person": JONATHAN}], me  # the git top's name, the last 8 characters
    text = context(out)
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    line = [l for l in text.splitlines() if "-m gatekeeper.hooks claim" in l][0]
    assert "--session" not in line and "--choice PART_ID" in line  # the helper's shell has the variable instead
    assert f'{CHOICE_DRAG} "Copy alerts"' in text and "an app saves everything you copy" in text
    assert list((top / ".opencode" / "relate-hooks").glob("*.json"))
    assert not (top / ".claude").exists() and not (top / ".codex").exists() and not (top / "sub" / ".opencode").exists()
    reach = rows(world, "MATCH (:Agent {id: $a})-[:REGISTERED]->(s:Session) RETURN s.reach AS reach, s.session AS session",
                 a=agent())
    assert reach == [{"reach": f"opencode-plugin:{OS}", "session": OS}], reach


def test_the_session_start_does_not_write_into_a_claude_env_file(world, ups, tmp_path):
    env_file = tmp_path / "claude-env.sh"
    begin(world, ups, claim=None, env={"CLAUDE_ENV_FILE": str(env_file)})
    assert not env_file.exists()  # OpenCode's plugin sets RELATE_HOOKS_SESSION in the helper's shell itself


def test_claim_say_back_and_decide_find_the_session_from_the_variable_alone(world, ups):
    top = project(world)
    (top / "sub").mkdir()
    up, _ = begin(world, ups, claim=None)
    done = claim_cmd(world, CHOICE_DRAG, "make the alert sounds", cwd=top / "sub")  # from a sub folder: found upward
    assert done.returncode == 0 and "3 of 3 steps accepted" in done.stdout, done.stderr
    assert work_of(world)["title"] == "make the alert sounds"
    assert rows(world, "MATCH (a:Agent {id: $a}) RETURN a.tool AS t", a=agent()) == [{"t": "opencode"}]
    assert hooks.program_of(top, OS) == "opencode"
    sign(world, up, second())
    context(ohook(world, "UserPromptSubmit", extra={"prompt": "go"})[0])
    said = helper_cmd(world, "say-back", "--copy", str(world.laptop), "--version", V2, "it keeps my task")
    assert said.returncode == 0 and 'Recorded for version-laptop-v2: "it keeps my task"' in said.stdout, said.stderr
    assert rows(world, "MATCH (:Agent {id: $a})-[:SAID]->(s:SaidBack) RETURN s.line AS l", a=agent()) == [{"l": "it keeps my task"}]
    chose = helper_cmd(world, "decide", "--copy", str(world.laptop), "--chose", "plain buttons", "--why", "they read easily")
    assert chose.returncode == 0 and "Recorded the choice" in chose.stdout, chose.stderr
    assert rows(world, "MATCH (:Agent {id: $a})-[:DECIDED]->(d:Decided) RETURN count(d) AS n", a=agent()) == [{"n": 1}]
    # the lines were written under the OpenCode state, and it is the only state in the folder
    assert hooks.said_path(top, OS).parent == top / ".opencode" / "relate-hooks"
    assert hooks.said_path(top, OS).read_text().strip() == V2
    assert not (top / ".claude").exists() and not (top / ".codex").exists()


def test_claim_finds_an_opencode_session_among_others_and_with_no_variable(world, ups):
    top = project(world)
    up, _ = begin(world, ups, claim=None)
    plain = {k: v for k, v in ENV.items() if k != hooks.SESSION_ENV}
    done = helper_cmd(world, "claim", "--copy", str(world.laptop), "--choice", CHOICE_MATCH, "t", env=plain)
    assert done.returncode == 0, done.stderr  # the newest session of the folder, as for the others
    assert hooks.find_folder(top / "sub") == top and hooks.find_folder(world.tmp) is None


# ---- hearing a signed change ---------------------------------------------------------------

def test_a_signed_change_is_told_to_a_prompt_with_the_signers_words(world, ups):
    up, _ = begin(world, ups, claim=CHOICE_DRAG)
    sign(world, up, second())
    out, code, _ = ohook(world, "UserPromptSubmit", extra={"prompt": "\"Please make hello.txt\""})
    assert code == 0 and out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    text = context(out)
    assert f'Sentence from {hooks.person_name(JONATHAN)}, word for word: "You paste earlier copies from the keyboard, not from an app."' in text
    assert "This change drops:" in text and '"Background saver"' in text and '"Copy alerts"' in text
    assert "say-back --copy" in text
    assert heard(world)[-1] == V2
    assert ohook(world, "UserPromptSubmit", extra={"prompt": "again"})[0] is None  # given once


def test_a_change_after_a_tool_call_is_given_once(world, ups):
    up, _ = begin(world, ups, claim=CHOICE_DRAG)
    ohook(world, "PostToolUse", extra=write_call(project(world) / "notify.swift", response="Wrote file successfully."))
    sign(world, up, second())
    out, code, _ = ohook(world, "PostToolUse", extra=write_call(project(world) / "more.py", response="Wrote file successfully."))
    assert code == 0 and out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "You paste earlier copies from the keyboard" in context(out)
    for event, extra in (("PostToolUse", write_call(project(world) / "more2.py", response="ok")),
                         ("UserPromptSubmit", {"prompt": "go on"}),
                         ("PreToolUse", write_call(project(world) / "more3.py")), ("Stop", {"stop_hook_active": False})):
        assert ohook(world, event, extra=extra)[0] is None, event


def test_record_mode_records_and_tells_nothing(world, ups):
    up, out = begin(world, ups, mode="record")
    assert out is None
    sign(world, up, second())
    for event, extra in (("UserPromptSubmit", {"prompt": "go"}),
                         ("PostToolUse", write_call(project(world) / "a.py", response="ok")),
                         ("Stop", {"stop_hook_active": False})):
        assert ohook(world, event, "record", extra=extra)[0] is None, event
    assert heard(world) == []
    assert files_of(world, work_of(world)["work"]) == ["a.py"]  # still recorded


# ---- files ---------------------------------------------------------------------------------

def test_a_write_edit_and_multiedit_file_is_recorded_once(world, ups):
    top = project(world)
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    for name, path in (("Write", top / "hello.txt"), ("Edit", top / "hello.txt"), ("MultiEdit", top / "sub" / "m.py"),
                       ("Write", world.tmp / "outside.txt"), ("Write", top / ".opencode" / "relate-hooks" / "x.json")):
        out, code, err = ohook(world, "PostToolUse", extra=write_call(path, name, "ok"))
        assert code == 0 and out is None, (out, err)
    ohook(world, "PostToolUse", extra=write_call(top / "hello.txt", "Write", "ok"))
    assert files_of(world, work) == ["hello.txt", "sub/m.py"]
    n = rows(world, "MATCH (:Work {id: $w})-[r:CHANGED]->(:File {path: 'hello.txt'}) RETURN count(r) AS n", w=work)
    assert n == [{"n": 1}]


def test_a_file_a_shell_call_made_is_recorded_through_git_status_and_a_read_only_call_records_none(world, ups):
    top = project(world)
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    ohook(world, "PreToolUse", extra=bash("make"))
    (top / "built.txt").write_text("x")
    out, _, err = ohook(world, "PostToolUse", extra=bash("make", "(no output)"))
    assert out is None, err
    ohook(world, "PreToolUse", extra=bash("cat built.txt"))
    assert ohook(world, "PostToolUse", extra=bash("cat built.txt", "x"))[0] is None
    assert files_of(world, work) == ["built.txt"]  # the second call changed nothing new: the file's time is older than its start
    assert state_of(world).get("shell") == {}


def test_a_shell_calls_workdir_is_where_git_status_and_the_other_checks_look(world, ups):
    top = project(world)
    other = world.tmp / "other-repo"
    other.mkdir()
    git("init", "-q", "-b", "main", cwd=other)
    inner = top / "pkg"
    inner.mkdir()
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    ohook(world, "PreToolUse", extra=bash("touch f", workdir=str(other)))
    (other / "f").write_text("x")  # made in another repo, outside the working folder
    assert ohook(world, "PostToolUse", extra=bash("touch f", "(no output)", workdir=str(other)))[0] is None
    assert files_of(world, work) == []
    ohook(world, "PreToolUse", extra=bash("touch g", workdir="pkg"))  # a relative workdir is read against the cwd
    (inner / "g").write_text("x")
    ohook(world, "PostToolUse", extra=bash("touch g", "(no output)", workdir="pkg"))
    assert files_of(world, work) == ["pkg/g"]
    run = hooks.Run(world.laptop, "tell", JONATHAN, {"session_id": OS, "cwd": str(top), "tool_name": "Bash",
                                                 "tool_input": {"command": "ls", "workdir": str(other)}}, "opencode")
    assert run.cwd == other.resolve() and run.folder == top.resolve()


def test_an_apply_patch_call_is_recorded_from_its_patch_text(world, ups):
    top = project(world)
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    text = "*** Begin Patch\n*** Add File: added.py\n+x\n*** Update File: upd.py\n@@\n-a\n+b\n*** End Patch"
    call = tool("apply_patch", {"patchText": text}, "Success. Updated the following files:\nA added.py\n")
    for _ in range(2):
        assert ohook(world, "PostToolUse", extra=call)[0] is None
    assert files_of(world, work) == ["added.py", "upd.py"]


# ---- stop mode -----------------------------------------------------------------------------

def stopped_helper(world, ups, mode="stop"):
    up, _ = begin(world, ups, mode=mode, claim=CHOICE_DRAG)
    ohook(world, "PostToolUse", mode, extra=write_call(project(world) / "notify.swift", response="ok"))
    sign(world, up, second())
    return up


def test_stop_mode_refuses_every_tool_call_of_a_helper_a_current_version_stops(world, ups):
    stopped_helper(world, ups)
    top = project(world)
    out, code, _ = ohook(world, "PreToolUse", "stop", extra=write_call(top / "y.py"))
    assert code == 0
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "PreToolUse" and spec["permissionDecision"] == "deny"
    reason = spec["permissionDecisionReason"]
    assert 'word for word: "You paste earlier copies from the keyboard, not from an app."' in reason and "stops this helper" in reason
    for call in (tool("Read", {"filePath": "x", "file_path": str(top / "x")}), bash("ls"), tool("Glob", {"pattern": "*"}),
                 tool("todowrite", {"todos": []}), tool("Task", {"prompt": "p"}), tool("mcp__srv__lookup", {"q": 1}),
                 tool("apply_patch", {"patchText": "*** Begin Patch\n*** Add File: z.py\n+x\n*** End Patch"})):
        spec = ohook(world, "PreToolUse", "stop", extra=call)[0]["hookSpecificOutput"]
        assert spec["permissionDecision"] == "deny", call
    assert heard(world)[-1] == V2  # the refusal carried the sentence: heard
    assert ohook(world, "PostToolUse", "stop", extra=write_call(top / "x.py", response="ok"))[0] is None
    # a helper command is refused too, and the hook never rewrites one for OpenCode
    cmd = f"python -m gatekeeper.hooks claim --copy {world.laptop} --choice {CHOICE_MATCH} \"new task\""
    assert ohook(world, "PreToolUse", "stop", extra=bash(cmd))[0]["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_helper_the_changes_keep_is_not_refused_and_a_helper_command_is_never_rewritten(world, ups):
    up, _ = begin(world, ups, mode="stop")
    sign(world, up, second())
    top = project(world)
    assert ohook(world, "PreToolUse", "stop", extra=write_call(top / "ok.py"))[0] is None
    cmd = f"{sys.executable} -m gatekeeper.hooks claim --copy {world.laptop} --choice {CHOICE_DRAG} \"a task\""
    for mode in ("record", "tell", "stop"):
        assert ohook(world, "PreToolUse", mode, extra=bash(cmd))[0] is None, mode  # no allow, no updatedInput


def test_stop_mode_guards_the_plugin_the_config_the_state_and_the_copy(world, ups):
    up, _ = begin(world, ups, mode="stop")
    top = project(world)
    refused = [
        write_call(top / ".opencode" / "plugins" / "relate.ts", "Edit"),
        write_call(top / ".opencode" / "plugins" / "relate.ts", "Write"),
        write_call(top / "opencode.json", "Edit"),
        write_call(top / "opencode.jsonc", "Write"),
        write_call(top / "sub" / "OpenCode.json", "Write"),
        write_call(top / ".opencode" / "relate-hooks" / "x.json", "MultiEdit"),
        write_call(top / ".OpenCode" / "plugins" / "relate.ts", "Edit"),
        write_call(world.laptop / "changes.jsonl", "Write"),
        write_call(top / ".claude" / "settings.local.json", "Edit"),
        tool("apply_patch", {"patchText": "*** Begin Patch\n*** Update File: .opencode/plugins/relate.ts\n@@\n-a\n+b\n*** End Patch"}),
        tool("apply_patch", {"patchText": "*** Begin Patch\n*** Update File: opencode.json\n@@\n-a\n+b\n*** End Patch"}),
        bash("sed -i s/stop/record/ .opencode/plugins/relate.ts"),
        bash("echo {} > opencode.json"),
        bash("rm opencode.jsonc"),
        bash(f"rm -rf {world.laptop}"),
        bash("python -m gatekeeper.hooks uninstall ."),
    ]
    for extra in refused:
        out, code, _ = ohook(world, "PreToolUse", "stop", extra=extra)
        assert code == 0 and out["hookSpecificOutput"]["permissionDecision"] == "deny", extra
        assert "hook settings or the copy folder" in out["hookSpecificOutput"]["permissionDecisionReason"], extra
    allowed = [write_call(top / "src" / "clipboard.py"), write_call(top / "opencode-notes.md"), bash("pytest -q"), bash("opencode run hi"),
               tool("apply_patch", {"patchText": "*** Begin Patch\n*** Add File: ok.py\n+x\n*** End Patch"}),
               bash(f"{sys.executable} -m gatekeeper.hooks claim --copy {world.laptop} --choice {CHOICE_DRAG} \"a task\"")]
    for extra in allowed:
        assert ohook(world, "PreToolUse", "stop", extra=extra)[0] is None, extra
    assert ohook(world, "PreToolUse", "tell", extra=refused[0])[0] is None  # tell mode guards nothing
    assert ohook(world, "PreToolUse", "record", extra=refused[2])[0] is None


# ---- Stop ----------------------------------------------------------------------------------

def test_stop_blocks_with_the_facts_once_and_a_clean_stop_answers_nothing(world, ups, no_double_take_off):
    up, _ = begin(world, ups)
    assert ohook(world, "Stop", extra={"stop_hook_active": False})[0] is None  # nothing unheard
    sign(world, up, second())
    out, code, err = ohook(world, "Stop", extra={"stop_hook_active": False})
    assert code == 0, err
    assert set(out) == {"decision", "reason"} and out["decision"] == "block"
    assert f'Sentence from {hooks.person_name(JONATHAN)}, word for word: "You paste earlier copies from the keyboard, not from an app."' in out["reason"]
    assert heard(world)[-1] == V2
    for active in (True, False, True):  # the Heard record stops a loop
        assert ohook(world, "Stop", extra={"stop_hook_active": active})[0] is None
    # the same words a prompt gives
    ohook(world, "SessionStart", session=OS2, extra={"source": "startup"})
    assert claim_cmd(world, CHOICE_MATCH, "t", OS2).returncode == 0
    sign(world, up, first(version="version-laptop-w1", idea="idea-laptop-j1", sentence="Another idea.",
                          adds=[("choice-laptop-c1", "version-laptop-w1", "c1")]))
    prompt = context(ohook(world, "UserPromptSubmit", session=OS2, extra={"prompt": "x"})[0])
    block = ohook(world, "Stop", session=OS, extra={"stop_hook_active": True})[0]["reason"]
    same = lambda t, sid: t.replace(sid, "S").replace(sid[-8:], "S")  # (the session id and the name's short form)
    assert same(block, OS) == same(prompt, OS2)


def test_stop_asks_for_a_line_back_when_the_sayback_ask_switch_is_on(world, ups, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "sayback_ask")
    up, _ = begin(world, ups)
    sign(world, up, second())
    context(ohook(world, "UserPromptSubmit", extra={"prompt": "go"})[0])  # heard, no line said back
    out = ohook(world, "Stop", extra={"stop_hook_active": False})[0]
    assert out["decision"] == "block" and "Before you stop, the team's setup asks one thing" in out["reason"]
    assert V2 in out["reason"] and "say-back" in out["reason"]
    assert ohook(world, "Stop", extra={"stop_hook_active": True})[0] is None  # asked once


def test_a_stopped_helper_told_at_stop_gets_no_command(world, ups):
    stopped_helper(world, ups)
    out, _, _ = ohook(world, "Stop", "stop", extra={"stop_hook_active": False})
    assert out["decision"] == "block" and "Stop." in out["reason"] and "say-back" not in out["reason"]
    assert ohook(world, "Stop", "stop", extra={"stop_hook_active": True})[0] is None


# ---- a task-tool child ---------------------------------------------------------------------

def test_a_task_child_is_an_inner_helper_of_its_parent_session(world, ups):
    top = project(world)
    up, _ = begin(world, ups, claim=CHOICE_DRAG)
    out, code, err = ohook(world, "SessionStart", session=CHILD, extra={"parent_session_id": OS, "source": "startup"})
    assert code == 0, err
    names = rows(world, "MATCH (a:Agent) RETURN a.id AS id, a.name AS name, a.tool AS tool ORDER BY id")
    assert {r["id"] for r in names} == {agent(), agent(OS, CHILD)}, names
    child = [r for r in names if r["id"] == agent(OS, CHILD)][0]
    assert child["tool"] == "opencode" and child["name"] == f"proj {OS[-8:]} ({CHILD[-6:]})"
    # it takes the session's task, and gets no Session record of its own
    assert rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) RETURN w.id AS w", a=agent(OS, CHILD)) == [{"w": work_of(world)["work"]}]
    assert rows(world, "MATCH (a:Agent {id: $a})-[:REGISTERED]->(s:Session) RETURN s.id AS id", a=agent(OS, CHILD)) == []
    assert len(rows(world, "MATCH (:Agent)-[:REGISTERED]->(s:Session) RETURN s.id AS id")) == 1
    # its state is its parent's state file, one file only
    assert len(list((top / ".opencode" / "relate-hooks").glob("*.json"))) == 1
    assert OS in json.dumps(state_of(world)) and "main" in state_of(world)["agents"] and CHILD in state_of(world)["agents"]
    # its files hang from the task, and a signed change is heard by the inner helper on its own
    ohook(world, "PostToolUse", session=CHILD, extra={"parent_session_id": OS, **write_call(top / "child.py", response="ok")})
    assert files_of(world, work_of(world)["work"]) == ["child.py"]
    sign(world, up, second())
    out, _, _ = ohook(world, "PostToolUse", session=CHILD, extra={"parent_session_id": OS, **write_call(top / "c2.py", response="ok")})
    assert "You paste earlier copies from the keyboard" in context(out)
    assert heard(world, OS, CHILD)[-1] == V2 and V2 not in heard(world)
    # a child going idle is not answered, but its task is done: its inner Agent gets an end record (no Session);
    # its deleted session writes none; the parent's own Stop still tells
    assert ohook(world, "Stop", session=CHILD, extra={"parent_session_id": OS, "stop_hook_active": False})[0] is None
    assert [r["a"] for r in rows(world, "MATCH (a:Agent)-[:ENDED]->(:Ended) RETURN a.id AS a")] == [agent(OS, CHILD)]
    ohook(world, "SessionEnd", session=CHILD, extra={"parent_session_id": OS})
    assert len(rows(world, "MATCH (e:Ended) RETURN e.id AS id")) == 1
    out, _, _ = ohook(world, "Stop", extra={"stop_hook_active": False})
    assert out["decision"] == "block"


# ---- the waiter ----------------------------------------------------------------------------

def owait(world, session=OS, event="Stop", mode="tell", extra=None, env=None, timeout=60, cwd=None):
    """The plugin's waiter as a real process. (stdout, stderr, exit code)."""
    cwd = cwd or project(world)
    data = {"hook_event_name": event, "session_id": session, "cwd": str(cwd), **(extra or {})}
    kit = Path(ENV[hooks.KIT_ENV])
    kit.write_text(f"RELATE_MODE='{mode}'\n", encoding="utf-8")
    argv = [sys.executable, "-m", "gatekeeper.hooks", "wait", "--copy", str(world.laptop), "--mode", mode,
            "--person", JONATHAN, "--program", "opencode"]
    done = subprocess.run(argv, input=json.dumps(data), capture_output=True, text=True, cwd=cwd,
                          env={**ENV, **(env or {})}, timeout=timeout)
    return done.stdout, done.stderr, done.returncode


def test_the_waiter_wakes_an_idle_session_with_the_facts_and_the_next_prompt_writes_heard(world, ups, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")
    up, _ = begin(world, ups)
    assert ohook(world, "Stop", extra={"stop_hook_active": False})[0] is None  # idle
    st = state_of(world)
    assert "busy" not in st and st["start_done"] > 0 and st["wake_hooks"]  # the marks the waiter reads, written as Claude Code's
    sign(world, up, second())
    out, err, code = owait(world)
    assert code == 2 and out == ""
    assert f'Sentence from {hooks.person_name(JONATHAN)}, word for word: "You paste earlier copies from the keyboard, not from an app."' in err
    assert err.rstrip().endswith(hooks.WAKE_READ) and f"--version {V2}" in err
    assert V2 not in heard(world)  # printed, not yet confirmed: the waiter writes no Heard
    assert ohook(world, "UserPromptSubmit", extra={"prompt": "\"go on\""})[0] is None  # confirms, tells nothing again
    assert V2 in heard(world)
    assert "waiter" not in state_of(world)  # it gave up its place


def inproc(world, monkeypatch, session=OS, event="Stop", mode="tell", timeout=1.5, **more):
    """The waiter run in this process with a short limit and look interval. Returns its text or None."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    monkeypatch.setenv(hooks.KIT_ENV, ENV[hooks.KIT_ENV])
    monkeypatch.setattr(hooks, "WAKE_POLL", 0.2)
    monkeypatch.setattr(hooks, "WAKE_START_GRACE", 0.5)
    Path(ENV[hooks.KIT_ENV]).write_text(f"RELATE_MODE='{mode}'\n", encoding="utf-8")
    data = {"hook_event_name": event, "session_id": session, "cwd": str(project(world)), **more}
    return hooks.wait_for(world.laptop, mode, JONATHAN, data, timeout=timeout, program="opencode")


def test_the_waiter_waits_while_the_session_is_busy_and_never_for_a_child_or_in_record_mode(world, ups, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")
    up, _ = begin(world, ups)
    ohook(world, "PreToolUse", extra=bash("ls"))  # busy until its Stop
    assert state_of(world)["busy"] > 0
    sign(world, up, second())
    assert inproc(world, monkeypatch) is None  # busy: the record waits
    assert V2 not in heard(world)
    with hooks.State(project(world), OS, hooks.OPENCODE_STATE_DIR) as st_:
        st_.data.pop("busy", None)  # the turn ends (its `Stop` would tell the record itself, so only the mark is taken off)
    st = state_of(world)
    assert "busy" not in st
    assert inproc(world, monkeypatch, session=CHILD, parent_session_id=OS) is None
    assert inproc(world, monkeypatch, mode="record") is None
    assert inproc(world, monkeypatch, event="PostToolUse") is None  # armed at SessionStart and Stop only
    assert V2 not in heard(world)


def test_a_waiter_ends_when_the_mode_in_the_kit_file_is_no_longer_its_own(world, ups, monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")
    up, _ = begin(world, ups)
    ohook(world, "Stop", extra={"stop_hook_active": False})
    sign(world, up, second())
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    monkeypatch.setenv(hooks.KIT_ENV, ENV[hooks.KIT_ENV])
    Path(ENV[hooks.KIT_ENV]).write_text("RELATE_MODE='stop'\n", encoding="utf-8")  # the person switched the mode after this waiter began
    data = {"hook_event_name": "Stop", "session_id": OS, "cwd": str(project(world))}
    assert hooks.wait_for(world.laptop, "tell", JONATHAN, data, timeout=1.5, program="opencode") is None
    assert V2 not in heard(world)


def test_the_waiter_ignores_the_claude_code_attended_variable_and_ends_with_the_switch_off(world, ups, monkeypatch, wake_off):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")
    up, _ = begin(world, ups)
    ohook(world, "Stop", extra={"stop_hook_active": False})
    sign(world, up, second())
    out, err, code = owait(world, env={"CLAUDE_CODE_SESSION_ATTENDED": "0"})  # an OpenCode started from a Claude Code helper
    assert code == 2 and "You paste earlier copies from the keyboard" in err
    ohook(world, "UserPromptSubmit", extra={"prompt": "go"})
    sign(world, up, first(version="version-laptop-w1", idea="idea-laptop-j1", sentence="Another idea.",
                          adds=[("choice-laptop-c1", "version-laptop-w1", "c1")]))
    ohook(world, "Stop", extra={"stop_hook_active": False})  # (the Stop tells it: heard)
    (world.laptop / "switches-on.json").unlink(missing_ok=True)  # the run `up` holds also names the switches on
    t0 = time.monotonic()
    assert owait(world, env={"RELATE_SWITCHES_ON": "sayback_ask"}) == ("", "", 0) and time.monotonic() - t0 < 10  # wake off: at once


def test_with_the_wake_switch_off_no_waiter_marks_are_written(world, ups, wake_off):
    up, _ = begin(world, ups)
    for event, extra in (("UserPromptSubmit", {"prompt": "go"}), ("PreToolUse", bash("ls")),
                         ("PostToolUse", write_call(project(world) / "a.py", response="ok")), ("Stop", {"stop_hook_active": False}),
                         ("SessionEnd", {})):
        ohook(world, event, extra=extra)
    st = state_of(world)
    assert not {"busy", "start_done", "ended_at", "wake_hooks", "mode", "moment", "waiter"} & set(st), st
    # and a waiter ends at once
    t0 = time.monotonic()
    assert owait(world) == ("", "", 0) and time.monotonic() - t0 < 10


def test_the_session_end_writes_an_end_record_and_marks_the_state_only_with_the_switch_on(world, ups, monkeypatch):
    up, _ = begin(world, ups)
    assert ohook(world, "SessionEnd")[0] is None
    assert len(rows(world, "MATCH (:Agent {id: $a})-[:ENDED]->(e:Ended) RETURN e.id AS id", a=agent())) == 1


# ---- the other programs are as they were --------------------------------------------------

def test_claude_code_and_codex_state_lookups_still_work_beside_opencode(world, ups):
    top = project(world)
    for d in (".claude", ".codex", ".opencode"):
        (top / d / "relate-hooks").mkdir(parents=True)
    for d, name in ((".claude", "a"), (".codex", "b"), (".opencode", "c")):
        (top / d / "relate-hooks" / f"{hooks.sha16(name)}.json").write_text("{}")
    assert hooks.program_of(top, "a") == "claude-code" and hooks.program_of(top, "b") == "codex" \
        and hooks.program_of(top, "c") == "opencode" and hooks.program_of(top, "none") == "claude-code"
    assert len(hooks.session_files(top)) == 3
    assert hooks.reach_of("codex", "x").startswith("codex-thread:") and hooks.reach_of("opencode", "") == ""
