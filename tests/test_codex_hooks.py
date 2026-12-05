"""The Codex adapter of the hooks (docs/hooks.md): hook JSON fed to `run --program codex` against a
real running `up` in temporary folders, with a software passkey for the person's signed change.

The inputs have the shapes Codex 0.172.0 really sent (captured 2026-12-05, `Evidence/Codex listeners
2026-12-05/hook-inputs/` in the vault): session_id, transcript_path, cwd, hook_event_name, model,
permission_mode; turn_id and tool_use_id on turn events; an edit is `tool_name` "apply_patch" with the
patch text in `tool_input.command`; a shell call is "Bash"; `tool_response` is a plain string; Stop has
`stop_hook_active` and `last_assistant_message`. Every `up` and every hook is a real subprocess, stopped by its process id. No
real Codex runs here."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import hooks
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import MAYA, first, second
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, cli, files_of, git, make_repo, rows, sign,  # noqa: F401
                        start, world)

CS = "cdx00001-aaaa-bbbb-cccc-222222222222"  # a Codex session id
CS2 = "cdx00001-dddd-eeee-ffff-333333333333"  # another, whose first 8 characters match (same Agent name)
REPO = Path(__file__).resolve().parent.parent


def project(world):
    """A git project with a sub folder: the Codex session's cwd is the sub folder, so the working
    folder (the top of the git tree) is a different folder."""
    top = world.tmp / "proj"
    sub = top / "sub"
    sub.mkdir(parents=True, exist_ok=True)
    if not (top / ".git").exists():
        git("init", "-q", "-b", "main", cwd=top)
    return top, sub


def chook(world, event, mode="tell", session=CS, extra=None, cwd=None, program=True):
    """One Codex hook moment: the JSON on stdin, run in the session's cwd. (parsed stdout or None, exit code, stderr)."""
    cwd = cwd or project(world)[1]
    data = {"session_id": session, "transcript_path": "/x/rollout.jsonl", "cwd": str(cwd), "hook_event_name": event,
            "model": "gpt-5.5", "permission_mode": "bypassPermissions", **(extra or {})}
    if event != "SessionStart":
        data["turn_id"] = "turn-1"
    if event == "PreToolUse":
        data.pop("tool_response", None)
    argv = [sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", str(world.laptop), "--mode", mode,
            "--person", MAYA] + (["--program", "codex"] if program else [])
    done = subprocess.run(argv, input=json.dumps(data), capture_output=True, text=True, cwd=cwd, env=ENV, timeout=120)
    out = json.loads(done.stdout) if done.stdout.strip() else None
    return out, done.returncode, done.stderr


def patch(*lines):
    text = "*** Begin Patch\n" + "\n".join(lines) + "\n*** End Patch"
    names = [l.split(": ", 1)[1] for l in lines if l.startswith("*** ") and ": " in l]
    done = "Exit code: 0\nWall time: 0.1 seconds\nOutput:\nSuccess. Updated the following files:\n" + "".join(f"A {n}\n" for n in names)
    return {"tool_name": "apply_patch", "tool_use_id": "call_2f94f411c41a", "tool_input": {"command": text},
            "tool_response": done}  # (the response is only sent after the call: PreToolUse has none)


def bash(command, **more):
    return {"tool_name": "Bash", "tool_use_id": "call_41805e8f1ca6", "tool_input": {"command": command},
            "tool_response": "first line\nsecond line\n", **more}


def context(out):
    assert out is not None, "the hook said nothing"
    spec = out["hookSpecificOutput"]
    return spec["additionalContext"]


def agent(session=CS):
    return hooks.agent_item_id("laptop", session)


def heard(world, session=CS):
    return sorted(r["v"] for r in rows(
        world, "MATCH (:Agent {id: $a})-[:HEARD]->(h:Heard)-[:OF]->(v:Version) RETURN v.id AS v", a=agent(session)))


def work_of(world, session=CS):
    r = rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) "
                    "RETURN w.id AS work, w.title AS title, c.id AS choice", a=agent(session))
    assert len(r) == 1, r
    return r[0]


def claim_cmd(world, choice, title, session=CS, cwd=None, with_session=True):
    cwd = cwd or project(world)[1]
    argv = [sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.laptop), "--choice", choice]
    if with_session:
        argv += ["--session", session]
    return subprocess.run(argv + [title], capture_output=True, text=True, cwd=cwd, env=ENV, timeout=120)


def begin(world, ups, mode="tell", session=CS, claim=CHOICE_MATCH):
    """`up` running, version 1 signed, a Codex session started and a task taken."""
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", mode, session, {"source": "startup"})
    assert code == 0, err
    if claim:
        done = claim_cmd(world, claim, "the task", session)
        assert done.returncode == 0, done.stderr
    return up, out


# ---- session start and claim ---------------------------------------------------------------

def test_session_start_registers_a_codex_agent_and_names_the_claim_command_with_its_session(world, ups):
    top, sub = project(world)
    up, out = begin(world, ups, claim=None)
    me = rows(world, "MATCH (a:Agent {id: $a}) OPTIONAL MATCH (a)-[:WORKS_FOR]->(p:Person) "
                     "RETURN a.name AS name, a.tool AS tool, p.name AS person", a=agent())
    assert me == [{"name": f"proj {CS[:8]}", "tool": "codex", "person": MAYA}], me  # named for the git top, not the cwd
    text = context(out)
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    line = [l for l in text.splitlines() if "-m gatekeeper.hooks claim" in l][0]
    assert f"--session {CS} --choice PART_ID" in line
    assert f'{CHOICE_DRAG} "Drag-to-swap"' in text and "volunteers use an app" in text
    # the state is in the git top's `.codex/relate-hooks`, never in `.claude`
    assert list((top / ".codex" / "relate-hooks").glob("*.json"))
    assert not (top / ".claude").exists() and not (sub / ".codex").exists()


def test_the_claim_command_in_the_context_runs_as_written_from_the_codex_session_folder(world, ups):
    up, out = begin(world, ups, claim=None)
    command = [l for l in context(out).splitlines() if "-m gatekeeper.hooks claim" in l][0]
    command = command.split("running: ", 1)[1].replace("PART_ID", CHOICE_MATCH).replace('"task title"', '"from the context"')
    env = {k: v for k, v in ENV.items() if k != hooks.SESSION_ENV}
    done = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=project(world)[1], env=env, timeout=120)
    assert done.returncode == 0 and "3 of 3 steps accepted" in done.stdout, done.stderr
    assert work_of(world)["title"] == "from the context"
    # without --session (and no variable) the newest session of the folder is the one, Codex's too
    again = claim_cmd(world, CHOICE_DRAG, "second", with_session=False)
    assert again.returncode == 0, again.stderr
    assert rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) RETURN count(w) AS n", a=agent()) == [{"n": 2}]


def test_claim_from_a_codex_session_registers_a_codex_agent_even_if_the_session_start_was_missed(world, ups):
    top, sub = project(world)
    up = start(world, ups)
    sign(world, up, first())
    chook(world, "UserPromptSubmit", extra={"prompt": "hi"})  # the first thing Codex sends us
    assert claim_cmd(world, CHOICE_MATCH, "t").returncode == 0
    assert rows(world, "MATCH (a:Agent {id: $a}) RETURN a.tool AS t", a=agent()) == [{"t": "codex"}]


# ---- files ---------------------------------------------------------------------------------

def test_apply_patch_paths_are_recorded_once_each_and_outside_paths_are_not(world, ups):
    top, sub = project(world)
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    call = patch("*** Add File: added.py", "+x", "*** Update File: upd.py", "@@", "-a", "+b",
                 "*** Update File: old.py", "*** Move to: moved.py", "@@", "-a", "+b",
                 "*** Delete File: gone.py",
                 "*** Add File: ../up.py", "+x",
                 "*** Add File: ../../outside-the-project.py", "+x",
                 f"*** Add File: {top}/abs.py", "+x",
                 "*** Add File: /etc/hosts-not-ours", "+x")
    for _ in range(2):
        out, code, err = chook(world, "PostToolUse", extra=call)
        assert code == 0 and out is None, (out, err)
    assert files_of(world, work) == ["abs.py", "sub/added.py", "sub/gone.py", "sub/moved.py", "sub/old.py", "sub/upd.py", "up.py"]
    n = rows(world, "MATCH (:Work {id: $w})-[r:CHANGED]->(:File {path: 'sub/added.py'}) RETURN count(r) AS n", w=work)
    assert n == [{"n": 1}]
    # the hooks' own state is not part of the work
    chook(world, "PostToolUse", extra=patch("*** Add File: ../.codex/relate-hooks/x.json", "+x"))
    assert ".codex/relate-hooks/x.json" not in files_of(world, work)


def test_a_shell_call_records_no_files(world, ups):
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    extra = bash("make", tool_response="Updated the following files:\nA built.txt\nM b2.txt\n")  # a string, as Codex sends it
    assert chook(world, "PostToolUse", extra=extra)[0] is None
    assert chook(world, "PostToolUse", extra=bash("cat notes.txt"))[0] is None
    assert files_of(world, work) == []


# ---- hearing a signed change ---------------------------------------------------------------

def test_a_signed_change_is_heard_at_the_next_post_tool_use_with_the_signers_words(world, ups):
    up, _ = begin(world, ups, claim=CHOICE_DRAG)
    chook(world, "PostToolUse", extra=patch("*** Add File: drag.py", "+x"))
    sign(world, up, second())
    out, code, _ = chook(world, "PostToolUse", extra=patch("*** Add File: more.py", "+x"))
    assert code == 0
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"  # a JSON answer, never plain text
    text = context(out)
    assert text.startswith("Google sign-in was dropped by Maya at ") or "Calendar view was dropped by Maya at" in text
    assert "That was your task. Stop." in text or "your task" in text
    assert 'Signed sentence from Maya, word for word: "Volunteers sign up by text message, not in an app."' in text
    assert "This change drops:" in text and '"Calendar view"' in text and "stop:" in text and '"Drag-to-swap"' in text
    assert heard(world) == ["version-laptop-v1", "version-laptop-v2"]
    h = rows(world, "MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: 'version-laptop-v2'}) RETURN h.at AS at",
             a=agent())
    assert len(h) == 1 and h[0]["at"]
    assert chook(world, "PostToolUse", extra=patch("*** Add File: more2.py", "+x"))[0] is None  # heard once
    assert chook(world, "UserPromptSubmit", extra={"prompt": "go on"})[0] is None


def test_a_prompt_hears_a_change_too_and_the_say_back_command_names_the_session(world, ups):
    up, _ = begin(world, ups)
    sign(world, up, second())
    out, _, _ = chook(world, "UserPromptSubmit", extra={"prompt": "continue", "turn_id": "t2"})
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    text = context(out)
    assert "Volunteers sign up by text message, not in an app." in text and "nothing changes for this helper's work" in text
    assert heard(world)[-1] == "version-laptop-v2"
    command = [l for l in text.splitlines() if "-m gatekeeper.hooks say-back" in l][0]
    assert f"--session {CS}" in command
    command = command.split("running: ", 1)[1].replace('"one line"', '"it keeps my task"')
    done = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=project(world)[1], env=ENV, timeout=120)
    assert done.returncode == 0 and "3 of 3 steps accepted" in done.stdout, done.stderr
    said = rows(world, "MATCH (:Agent {id: $a})-[:SAID]->(s:SaidBack) RETURN s.line AS line", a=agent())
    assert said == [{"line": "it keeps my task"}]


def test_a_session_that_comes_back_hears_at_session_start(world, ups):
    up, _ = begin(world, ups)
    sign(world, up, second())
    out, _, _ = chook(world, "SessionStart", extra={"source": "resume"})
    text = context(out)
    assert "Volunteers sign up by text message, not in an app." in text and "volunteers use an app" not in text
    assert heard(world) == ["version-laptop-v1", "version-laptop-v2"]


# ---- Stop ----------------------------------------------------------------------------------

def test_stop_blocks_with_the_facts_once_and_then_says_nothing(world, ups):
    up, _ = begin(world, ups)
    assert chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"})[0] is None  # nothing unheard
    sign(world, up, second())
    out, code, err = chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"})
    assert code == 0, err
    assert set(out) == {"decision", "reason"} and out["decision"] == "block"
    reason = out["reason"]
    assert 'Signed sentence from Maya, word for word: "Volunteers sign up by text message, not in an app."' in reason
    assert heard(world)[-1] == "version-laptop-v2"
    # the Heard record is what stops a loop: a second Stop, active or not, finds nothing unheard
    for active in (True, False, True, True, False):
        assert chook(world, "Stop", extra={"stop_hook_active": active})[0] is None
    # exactly the text the other moments add: a second helper on the same part hears the same words in a prompt
    up.call({"op": "status"})
    assert chook(world, "SessionStart", session=CS2, extra={"source": "startup"})[0] is not None
    assert claim_cmd(world, CHOICE_MATCH, "the task", CS2).returncode == 0
    # (it heard everything at its start, so add a third version to compare the two moments)
    sign(world, up, first(version="version-laptop-w1", idea="idea-laptop-j1", sentence="Another idea.",
                          adds=[("choice-laptop-c1", "version-laptop-w1", "c1")]))
    prompt = context(chook(world, "UserPromptSubmit", session=CS2, extra={"prompt": "x"})[0])
    block = chook(world, "Stop", session=CS, extra={"stop_hook_active": True})[0]["reason"]
    assert block.replace(CS, "S") == prompt.replace(CS2, "S")


def test_stop_in_record_mode_says_nothing_and_a_stop_in_stop_mode_blocks_only_what_is_unheard(world, ups):
    up, _ = begin(world, ups, mode="record")
    sign(world, up, second())
    assert chook(world, "Stop", "record")[0] is None
    assert chook(world, "PostToolUse", "record", extra=patch("*** Add File: a.py", "+x"))[0] is None
    assert heard(world) == []  # record mode tells nothing, so nothing was heard


def test_a_stopped_helper_whose_stop_was_heard_is_not_blocked_forever(world, ups):
    up, _ = begin(world, ups, mode="stop", claim=CHOICE_DRAG)
    chook(world, "SessionStart", "stop", CS2, {"source": "startup"})  # a second helper, same stopped part
    assert claim_cmd(world, CHOICE_DRAG, "t", CS2).returncode == 0
    sign(world, up, second())
    out, _, _ = chook(world, "PreToolUse", "stop", extra=patch("*** Add File: y.py", "+x"))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"  # the refusal carried the sentence
    assert chook(world, "Stop", "stop", extra={"stop_hook_active": False})[0] is None
    # a stopped helper that did not hit a tool call first is told at Stop, with no command to run
    out, _, _ = chook(world, "Stop", "stop", session=CS2, extra={"stop_hook_active": False})
    assert out["decision"] == "block" and "Stop." in out["reason"] and "say-back" not in out["reason"]
    assert chook(world, "Stop", "stop", session=CS2, extra={"stop_hook_active": True})[0] is None


# ---- stop mode: refuse and guard -----------------------------------------------------------

def test_stop_mode_refuses_a_stopped_helper_with_the_same_reason_text_and_lets_a_kept_one_through(world, ups):
    up, _ = begin(world, ups, mode="stop", claim=CHOICE_DRAG)
    kept = "cdx00001-9999-9999-9999-999999999999"
    chook(world, "SessionStart", "stop", kept, {"source": "startup"})
    assert claim_cmd(world, CHOICE_MATCH, "kept task", kept).returncode == 0
    sign(world, up, second())
    out, code, _ = chook(world, "PreToolUse", "stop", extra=bash("ls"))
    assert code == 0
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "PreToolUse" and spec["permissionDecision"] == "deny"
    reason = spec["permissionDecisionReason"]
    assert reason.startswith("Google sign-in was dropped by Maya at ") or "was dropped by Maya at" in reason
    assert 'word for word: "Volunteers sign up by text message, not in an app."' in reason
    assert '"Calendar view"' in reason and '"Drag-to-swap"' in reason and "stops this helper" in reason
    assert heard(world)[-1] == "version-laptop-v2"
    # the Claude Code path words it the same way for the same facts
    from gatekeeper import hooks as h
    assert "signed by Maya" in reason and h.plain("x") == "x"
    # the helper whose task is kept goes through
    assert chook(world, "PreToolUse", "stop", session=kept, extra=patch("*** Add File: ok.py", "+x"))[0] is None
    # tell mode refuses nothing
    assert chook(world, "PreToolUse", "tell", extra=bash("ls"))[0] is None


def test_stop_mode_guards_the_codex_settings_the_state_and_the_copy(world, ups):
    start(world, ups)
    refused = [
        patch("*** Update File: .codex/hooks.json", "@@", "-a", "+b"),
        patch("*** Add File: ../.codex/hooks.json", "+{}"),
        patch("*** Update File: ../.codex/config.toml", "@@", "-a", "+b"),
        patch("*** Add File: ../.codex/relate-hooks/x.json", "+{}"),
        patch(f"*** Add File: {world.laptop}/changes.jsonl", "+x"),
        patch("*** Update File: a.py", "*** Move to: ../.codex/hooks.json"),
        bash(f"rm -rf {world.laptop}"),
        bash("sed -i s/stop/record/ .codex/hooks.json"),
        bash("echo x >> ~/.codex/config.toml"),
        bash("rm -r .codex/relate-hooks"),
        bash("python -m gatekeeper.hooks uninstall ."),
        bash("python -m gatekeeper.hooks install . --codex"),
        bash("codex --dangerously-bypass-hook-trust"),
        bash(f"python -m gatekeeper.hooks claim --copy {world.laptop} --choice a \"x\"; rm -rf {world.laptop}"),
    ]
    for extra in refused:
        out, code, _ = chook(world, "PreToolUse", "stop", extra=extra)
        assert code == 0 and out["hookSpecificOutput"]["permissionDecision"] == "deny", extra
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        assert "hook settings or the copy folder" in reason or "not one the hooks pass" in reason
    allowed = [
        patch("*** Add File: src/app.py", "+x"),
        bash("pytest -q"),
        bash(f"python -m gatekeeper.hooks claim --copy {world.laptop} --session {CS} --choice {CHOICE_DRAG} \"a task\""),
        bash(f"python -m gatekeeper.hooks say-back --copy {world.laptop} --version v --session {CS} \"one line\""),
    ]
    for extra in allowed:
        assert chook(world, "PreToolUse", "stop", extra=extra)[0] is None, extra
    assert chook(world, "PreToolUse", "tell", extra=refused[0])[0] is None  # tell guards nothing


# ---- the gatekeeper down and a failing hook ------------------------------------------------

def test_a_failing_codex_hook_lets_the_call_through(world, ups):
    start(world, ups)
    for raw in ("not json", "[]", json.dumps({"hook_event_name": "Stop"}), ""):
        done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", str(world.laptop), "--mode", "stop",
                               "--program", "codex"], input=raw, capture_output=True, text=True, env=ENV, timeout=60,
                              cwd=project(world)[1])
        assert done.returncode == 0 and done.stdout.strip() == ""


# ---- install, uninstall, status ------------------------------------------------------------

def install(repo, world, mode="tell", *more):
    return cli("install", str(repo), "--copy", str(world.laptop), "--person", MAYA, "--mode", mode, *more, cwd=repo)


def test_codex_install_merges_does_not_double_covers_both_folders_and_adds_excludes(world):
    repo, other = make_repo(world.tmp)
    existing = {"model": "x", "hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}],
                                         "Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]}}
    text = json.dumps(existing, indent=4) + "\n"
    (repo / ".codex").mkdir()
    (repo / ".codex" / "hooks.json").write_text(text)
    done = install(repo, world, "tell", "--codex")
    assert done.returncode == 0, done.stderr
    assert "installed in 2 of 2 working folders" in done.stdout
    assert ("Codex runs these hooks only after a person approves them: open Codex in this folder, trust the folder when "
            "asked, then type /hooks and trust each Relate hook. A reinstall that changes the mode, copy or person "
            "needs approving again.") in done.stdout
    merged = json.loads((repo / ".codex" / "hooks.json").read_text())
    assert merged["model"] == "x"
    assert merged["hooks"]["PostToolUse"][0] == existing["hooks"]["PostToolUse"][0]  # theirs, first
    assert merged["hooks"]["Stop"][0] == existing["hooks"]["Stop"][0]
    assert set(merged["hooks"]) == {"PostToolUse", "Stop", "SessionStart", "UserPromptSubmit"}  # no PreToolUse in tell
    ours = [g for event in merged["hooks"].values() for g in event if hooks.is_ours(g["hooks"][0])]
    assert len(ours) == 4 and all("matcher" not in g for g in ours)
    handler = ours[0]["hooks"][0]
    assert handler["type"] == "command" and handler["timeout"] == 30
    assert handler["command"].startswith("PYTHONPATH=") and "DO_NOT_TRACK=1" in handler["command"]
    assert handler["command"].endswith(f"-m gatekeeper.hooks run --copy {world.laptop.resolve()} --mode tell --person {MAYA} --program codex")
    assert (repo / ".codex" / "hooks.json").read_text().startswith('{\n    "model"')  # its own indentation
    # the second working folder, and the Claude Code file too
    assert json.loads((other / ".codex" / "hooks.json").read_text())["hooks"]["Stop"]
    assert (repo / ".claude" / "settings.local.json").exists()
    # excluded: git lists nothing
    assert git("status", "--porcelain", cwd=other).strip() == ""
    for p in (".codex/hooks.json", ".codex/relate-hooks/install.json"):
        assert subprocess.run(["git", "check-ignore", "-q", p], cwd=repo).returncode == 0, p
    # again: nothing doubles; a stop-mode reinstall adds the pre-tool entry
    assert install(repo, world, "tell", "--codex").returncode == 0
    assert json.loads((repo / ".codex" / "hooks.json").read_text()) == merged
    assert install(repo, world, "stop", "--codex").returncode == 0
    again = json.loads((repo / ".codex" / "hooks.json").read_text())
    assert "PreToolUse" in again["hooks"] and len(again["hooks"]["Stop"]) == 2 and "--mode stop" in again["hooks"]["Stop"][1]["hooks"][0]["command"]


def test_status_lists_codex_per_folder_and_uninstall_removes_ours_from_both_files(world):
    repo, other = make_repo(world.tmp)
    (repo / ".codex").mkdir()
    keep = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]}}
    (repo / ".codex" / "hooks.json").write_text(json.dumps(keep, indent=2) + "\n")
    assert install(repo, world, "stop", "--codex").returncode == 0
    status = cli("status", str(other), cwd=repo)
    assert "Codex: 2 of 2 working folders have the hooks" in status.stdout
    assert "\n2 of 2 working folders have the hooks" in "\n" + status.stdout and "(stop mode" in status.stdout
    row = hooks.status_of(repo)
    assert row["installed"] and row["mode"] == "stop" and row["entries"] == 4  # today's keys, unchanged
    assert row["codex"] == {"installed": True, "mode": "stop", "copy": str(world.laptop.resolve()), "person": MAYA, "entries": 5}
    gone = cli("uninstall", str(repo), cwd=repo)
    assert gone.returncode == 0, gone.stderr
    assert json.loads((repo / ".codex" / "hooks.json").read_text()) == keep  # never deleted, theirs as it was
    assert json.loads((other / ".codex" / "hooks.json").read_text()) == {}
    assert json.loads((other / ".claude" / "settings.local.json").read_text()) == {}
    after = cli("status", str(repo), cwd=repo).stdout
    assert "Codex: 0 of 2 working folders have the hooks" in after and "\n0 of 2 working folders have the hooks" in "\n" + after


def test_codex_install_refuses_a_file_that_is_not_an_object_and_writes_nothing(world):
    repo, other = make_repo(world.tmp)
    (other / ".codex").mkdir()
    (other / ".codex" / "hooks.json").write_text("[]")
    done = install(repo, world, "record", "--codex")
    assert done.returncode == 1 and "not a JSON object" in done.stderr and "nothing was changed" in done.stderr
    assert not (repo / ".codex").exists() and not (repo / ".claude").exists() and not (other / ".claude").exists()
    assert (other / ".codex" / "hooks.json").read_text() == "[]"
    done = cli("uninstall", str(repo), cwd=repo)
    assert done.returncode == 1 and (other / ".codex" / "hooks.json").read_text() == "[]"


def test_install_without_codex_never_touches_the_codex_folder_and_status_says_so(world):
    repo, other = make_repo(world.tmp)
    assert install(repo, world, "stop").returncode == 0
    assert not (repo / ".codex").exists() and not (other / ".codex").exists()
    out = cli("status", str(repo), cwd=repo).stdout
    assert "2 of 2 working folders have the hooks" in out and "Codex: 0 of 2 working folders have the hooks" in out
    assert "--program" not in (repo / ".claude" / "settings.local.json").read_text()
    assert cli("uninstall", str(repo), cwd=repo).returncode == 0
    assert not (repo / ".codex").exists()


def test_a_tracked_codex_hooks_file_is_merged_and_the_install_says_it_will_show(world):
    repo, other = make_repo(world.tmp)
    (repo / ".codex").mkdir()
    (repo / ".codex" / "hooks.json").write_text('{"hooks": {}}\n')
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "add", ".codex/hooks.json", cwd=repo)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "codex hooks", cwd=repo)
    done = install(repo, world, "tell", "--codex")
    assert done.returncode == 0, done.stderr
    assert any("tracked by git here" in l and "git status" in l and str(repo.resolve()) in l for l in done.stdout.splitlines())
    assert "hooks.json" in git("status", "--porcelain", cwd=repo)
    assert json.loads((repo / ".codex" / "hooks.json").read_text())["hooks"]["Stop"]


# ---- the Claude Code path is as it was -----------------------------------------------------

def test_the_claude_code_path_gives_the_same_output_as_before(world, ups, tmp_path):
    """The hook's output for the same input is the same as the version of `hooks.py` this build began
    from (taken out of git; the test skips where there is no git history), and Claude Code's own
    install, command and state do not mention Codex."""
    try:
        old = subprocess.run(["git", "show", "1f7e2bf:src/gatekeeper/hooks.py"], cwd=REPO, capture_output=True, text=True,
                             check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("no git history to take the earlier hooks.py from")
    src = tmp_path / "oldrepo" / "src"
    shutil.copytree(REPO / "src" / "gatekeeper", src / "gatekeeper", ignore=shutil.ignore_patterns("__pycache__", "app"))
    shutil.copytree(REPO / "kinds", tmp_path / "oldrepo" / "kinds")
    (src / "gatekeeper" / "hooks.py").write_text(old)
    up = start(world, ups)
    sign(world, up, first())
    folder = world.tmp / "work"
    folder.mkdir(exist_ok=True)

    def run(pythonpath, session, event, extra):
        data = {"session_id": session, "cwd": str(folder), "hook_event_name": event, **extra}
        done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", str(world.laptop), "--mode", "stop",
                               "--person", MAYA], input=json.dumps(data), capture_output=True, text=True, cwd=folder,
                              env={**ENV, "PYTHONPATH": str(pythonpath)}, timeout=120)
        assert done.returncode == 0, done.stderr
        return done.stdout.replace(session, "SESSION").replace(str(pythonpath), "SRC")

    mine, theirs = "55555555-aaaa-0000-0000-000000000001", "55555555-bbbb-0000-0000-000000000002"
    steps = [("SessionStart", {"source": "startup"}), ("UserPromptSubmit", {"prompt": "x"}),
             ("PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": str(folder / "a.py")}}),
             ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "rm -rf " + str(world.laptop)}}),
             ("Stop", {"stop_hook_active": False})]
    first_outputs = []
    for event, extra in steps:
        a = run(REPO / "src", mine, event, extra)
        b = run(src, theirs, event, extra)
        assert a == b, (event, a, b)
        first_outputs.append(a)
    assert "volunteers use an app" in first_outputs[0] and '"permissionDecision": "deny"' in first_outputs[3]
    assert "--session" not in first_outputs[0].split("claim")[1].split("PART_ID")[0]
    assert first_outputs[4] == ""  # Stop is Codex's moment only
    assert rows(world, "MATCH (a:Agent) RETURN a.tool AS t") == [{"t": "claude-code"}, {"t": "claude-code"}]
    assert (folder / ".claude" / "relate-hooks").is_dir() and not (folder / ".codex").exists()
    assert "--program" not in hooks.hook_command(world.laptop, "stop", MAYA)
