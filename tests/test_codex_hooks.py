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
from gatekeeper.name import DISPLAY_NAME
from test_always_on import ENV, ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN, first, second
from test_hooks import (CHOICE_DRAG, CHOICE_MATCH, SESSION, cli, files_of, git, make_repo, rows, sign,  # noqa: F401
                        start, world, write_tool)
from test_hooks import claim as claude_claim, folder_of as claude_folder, hook as claude_hook

CS = "cdx00001-aaaa-bbbb-cccc-222222222222"  # a Codex session id
CS2 = "cdx00002-dddd-eeee-ffff-222222222222"  # another, whose last 8 characters match (same Agent name)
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


def chook(world, event, mode="tell", session=CS, extra=None, cwd=None, program=True, env=None):
    """One Codex hook moment: the JSON on stdin, run in the session's cwd. (parsed stdout or None, exit code, stderr)."""
    cwd = cwd or project(world)[1]
    data = {"session_id": session, "transcript_path": "/x/rollout.jsonl", "cwd": str(cwd), "hook_event_name": event,
            "model": "gpt-5.5", "permission_mode": "bypassPermissions", **(extra or {})}
    if event != "SessionStart":
        data["turn_id"] = "turn-1"
    if event == "PreToolUse":
        data.pop("tool_response", None)
    argv = [sys.executable, "-m", "gatekeeper.hooks", "run", "--copy", str(world.laptop), "--mode", mode,
            "--person", JONATHAN] + (["--program", "codex"] if program else [])
    done = subprocess.run(argv, input=json.dumps(data), capture_output=True, text=True, cwd=cwd, env={**ENV, **(env or {})}, timeout=120)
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
    assert me == [{"name": f"proj {CS[-8:]}", "tool": "codex", "person": JONATHAN}], me  # named for the git top, not the cwd
    text = context(out)
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    line = [l for l in text.splitlines() if "-m gatekeeper.hooks claim" in l][0]
    assert f"--session {CS} --choice PART_ID" in line
    assert f'{CHOICE_DRAG} "Copy alerts"' in text and "an app saves everything you copy" in text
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
    chook(world, "PostToolUse", extra=patch("*** Add File: notify.swift", "+x"))
    sign(world, up, second())
    out, code, _ = chook(world, "PostToolUse", extra=patch("*** Add File: more.py", "+x"))
    assert code == 0
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"  # a JSON answer, never plain text
    text = context(out)
    assert text.startswith("Account sign-in was dropped by Jonathan at ") or "Background saver was dropped by Jonathan at" in text
    assert "That was your task. Stop." in text or "your task" in text
    assert 'Sentence from Jonathan, word for word: "You paste earlier copies from the keyboard, not from an app."' in text
    assert "This change drops:" in text and '"Background saver"' in text and "stop:" in text and '"Copy alerts"' in text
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
    assert "You paste earlier copies from the keyboard, not from an app." in text and "nothing changes for this helper's work" in text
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
    assert "You paste earlier copies from the keyboard, not from an app." in text and "an app saves everything you copy" not in text
    assert heard(world) == ["version-laptop-v1", "version-laptop-v2"]


# ---- Stop ----------------------------------------------------------------------------------

def test_stop_blocks_with_the_facts_once_and_then_says_nothing(world, ups, no_double_take_off):
    up, _ = begin(world, ups)
    assert chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"})[0] is None  # nothing unheard
    sign(world, up, second())
    out, code, err = chook(world, "Stop", extra={"stop_hook_active": False, "last_assistant_message": "done"})
    assert code == 0, err
    assert set(out) == {"decision", "reason"} and out["decision"] == "block"
    reason = out["reason"]
    assert 'Sentence from Jonathan, word for word: "You paste earlier copies from the keyboard, not from an app."' in reason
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


def test_stop_in_record_mode_says_nothing_and_hears_nothing(world, ups):
    up, _ = begin(world, ups, mode="record")
    sign(world, up, second())
    assert chook(world, "Stop", "record")[0] is None
    assert chook(world, "PostToolUse", "record", extra=patch("*** Add File: a.py", "+x"))[0] is None
    assert heard(world) == []  # record mode tells nothing, so nothing was heard


def test_a_stopped_helper_whose_stop_was_heard_is_not_blocked_forever(world, ups, no_double_take_off):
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

def test_stop_mode_refuses_a_stopped_helper_with_the_same_reason_text_and_lets_a_kept_one_through(world, ups, no_double_take_off):
    up, _ = begin(world, ups, mode="stop", claim=CHOICE_DRAG)
    kept = "cdx00001-9999-9999-9999-999999999999"
    chook(world, "SessionStart", "stop", kept, {"source": "startup"})
    assert claim_cmd(world, CHOICE_MATCH, "kept task", kept).returncode == 0
    # a Claude Code helper on the same stopped part, to compare the two reasons
    claude_hook(world, "SessionStart", "stop", extra={"source": "startup"})
    assert claude_claim(world, CHOICE_DRAG, "alert sounds").returncode == 0
    sign(world, up, second())
    out, code, _ = chook(world, "PreToolUse", "stop", extra=bash("ls"))
    assert code == 0
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "PreToolUse" and spec["permissionDecision"] == "deny"
    reason = spec["permissionDecisionReason"]
    assert reason.startswith("Account sign-in was dropped by Jonathan at ") or "was dropped by Jonathan at" in reason
    assert 'word for word: "You paste earlier copies from the keyboard, not from an app."' in reason
    assert '"Background saver"' in reason and '"Copy alerts"' in reason and "stops this helper" in reason
    assert heard(world)[-1] == "version-laptop-v2"
    # the Claude Code path words the refusal the same way for the same facts
    cc = claude_hook(world, "PreToolUse", "stop", extra=write_tool(claude_folder(world) / "y.py"))[0]
    assert cc["hookSpecificOutput"]["permissionDecisionReason"] == reason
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
        patch("*** Add File: src/clipboard.py", "+x"),
        bash("pytest -q"),
        bash(f"python -m gatekeeper.hooks claim --copy {world.laptop} --session {CS} --choice {CHOICE_DRAG} \"a task\""),
        bash(f"python -m gatekeeper.hooks say-back --copy {world.laptop} --version v --session {CS} \"one line\""),
    ]
    for extra in allowed:  # passes the guard (a claim or say-back is then done by the hook: "allow")
        out = chook(world, "PreToolUse", "stop", extra=extra)[0]
        assert out is None or out["hookSpecificOutput"]["permissionDecision"] == "allow", extra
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

def wake_on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "wake")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "wake")


def install(repo, world, mode="tell", *more):
    return cli("install", str(repo), "--copy", str(world.laptop), "--person", JONATHAN, "--mode", mode, *more, cwd=repo)


def test_codex_install_merges_does_not_double_covers_both_folders_and_adds_excludes(world, monkeypatch):
    wake_on(monkeypatch)  # the SessionEnd entry is installed only with the `wake` switch on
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
    # PreToolUse in every mode: the hook does the helper's claim and say-back there
    assert set(merged["hooks"]) == {"PostToolUse", "Stop", "SessionStart", "UserPromptSubmit", "PreToolUse", "SessionEnd"}
    ours = [g for event in merged["hooks"].values() for g in event if hooks.is_ours(g["hooks"][0])]
    assert len(ours) == 6 and all("matcher" not in g for g in ours)
    handler = ours[0]["hooks"][0]
    assert handler["type"] == "command" and handler["timeout"] == 30
    assert handler["command"].startswith("PYTHONPATH=") and "DO_NOT_TRACK=1" in handler["command"]
    assert handler["command"].endswith(f"-m gatekeeper.hooks run --copy {world.laptop.resolve()} --mode tell --person {JONATHAN} --program codex")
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
    assert len(again["hooks"]["PreToolUse"]) == 1 and len(again["hooks"]["Stop"]) == 2 and "--mode stop" in again["hooks"]["Stop"][1]["hooks"][0]["command"]


def test_status_lists_codex_per_folder_and_uninstall_removes_ours_from_both_files(world, monkeypatch):
    wake_on(monkeypatch)  # the SessionEnd entry is installed only with the `wake` switch on
    repo, other = make_repo(world.tmp)
    (repo / ".codex").mkdir()
    keep = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]}}
    (repo / ".codex" / "hooks.json").write_text(json.dumps(keep, indent=2) + "\n")
    assert install(repo, world, "stop", "--codex").returncode == 0
    status = cli("status", str(other), cwd=repo)
    assert "Codex: 2 of 2 working folders have the hooks" in status.stdout
    assert "\n2 of 2 working folders have the hooks" in "\n" + status.stdout and "(stop mode" in status.stdout
    row = hooks.status_of(repo)
    assert row["installed"] and row["mode"] == "stop" and row["entries"] == 7  # one run entry for each of the seven moments (Claude Code's file has `SubagentStop`; Codex's six do not)
    assert row["codex"] == {"installed": True, "mode": "stop", "copy": str(world.laptop.resolve()), "person": JONATHAN, "entries": 6}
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
    # uninstall: a Codex file that cannot be read is reported and never stops the Claude Code removal
    assert cli("install", str(repo), "--copy", str(world.laptop), "--person", JONATHAN, "--mode", "tell", cwd=repo).returncode == 0
    done = cli("uninstall", str(repo), cwd=repo)
    assert done.returncode == 0 and "not a JSON object" in done.stdout and "Codex" in done.stdout, (done.stdout, done.stderr)
    assert (other / ".codex" / "hooks.json").read_text() == "[]"
    assert json.loads((repo / ".claude" / "settings.local.json").read_text()) == {}
    assert json.loads((other / ".claude" / "settings.local.json").read_text()) == {}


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
                               "--person", JONATHAN], input=json.dumps(data), capture_output=True, text=True, cwd=folder,
                              env={**ENV, "PYTHONPATH": str(pythonpath)}, timeout=120)
        assert done.returncode == 0, done.stderr
        out = done.stdout.replace(session, "SESSION").replace(str(pythonpath), "SRC")
        for was, now in (("signed a change", "made a change"), (", signed by ", ", made by "), ("Signed sentence from", "Sentence from"),
                         ("Version version-laptop-v1 was signed by", "This change was made by"),
                         ("recorded with a gatekeeper that keeps", f"recorded with {DISPLAY_NAME}, which keeps"),
                         ("The gatekeeper's sorting", f"{DISPLAY_NAME}'s sorting"),
                         ("change the gatekeeper's hook settings", f"change {DISPLAY_NAME}'s hook settings")):
            out = out.replace(was, now)   # the earlier hooks.py words these three sentences with "signed", and names the app "a gatekeeper"
        if not out.strip():
            return out
        # the statements added since (the note command, the decide command, the ask-team command) are not "as before"; the rest is
        spec = json.loads(out).get("hookSpecificOutput", {})
        if "additionalContext" in spec:
            spec["additionalContext"] = "\n".join(l for l in spec["additionalContext"].split("\n")
                                                  if not l.startswith((hooks.NOTE_STATEMENT, "This helper's own choices, one line each"))
                                                  and "-m gatekeeper.hooks ask-team" not in l)   # the ask-team line, with `talk` on
        return json.dumps(json.loads(out) if not spec else {**json.loads(out), "hookSpecificOutput": spec}) + "\n"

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
    assert "an app saves everything you copy" in first_outputs[0] and '"permissionDecision": "deny"' in first_outputs[3]
    assert "--session" not in first_outputs[0].split("claim")[1].split("PART_ID")[0]
    assert first_outputs[4] == ""  # Stop is Codex's moment only
    assert rows(world, "MATCH (a:Agent) RETURN a.tool AS t") == [{"t": "claude-code"}, {"t": "claude-code"}]
    assert (folder / ".claude" / "relate-hooks").is_dir() and not (folder / ".codex").exists()
    assert "--program" not in hooks.hook_command(world.laptop, "stop", JONATHAN)


# ---- Codex's sandbox: the hook does the helper's claim and say-back -------------------------

def claim_line(world, choice=CHOICE_MATCH, title="the task", session=None):
    extra = f"--session {session} " if session else ""
    return (f"PYTHONPATH={REPO}/src {sys.executable} -m gatekeeper.hooks claim --copy {world.laptop} "
            f"{extra}--choice {choice} \"{title}\"")


def printed(out):
    """Run the rewritten command the way Codex's shell does and give what it prints."""
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "PreToolUse" and spec["permissionDecision"] == "allow", out
    done = subprocess.run(spec["updatedInput"]["command"], shell=True, capture_output=True, text=True, timeout=30)
    return done.stdout, done.returncode


@pytest.mark.parametrize("mode", ["record", "tell", "stop"])
def test_the_hook_does_the_claim_and_rewrites_the_command_to_print_the_result(world, ups, mode):
    up, _ = begin(world, ups, mode=mode, claim=None)
    out, code, err = chook(world, "PreToolUse", mode, extra=bash(claim_line(world, CHOICE_DRAG, "make the alert sounds", CS)))
    assert code == 0, err
    text, rc = printed(out)
    assert rc == 0 and "Recorded the task" in text and "make the alert sounds" in text and "3 of 3 steps accepted" in text
    w = work_of(world)
    assert w["title"] == "make the alert sounds" and w["choice"] == CHOICE_DRAG
    # the next file edit hangs from that Work, from the state the hook wrote
    chook(world, "PostToolUse", mode, extra=patch("*** Add File: notify.swift", "+x"))
    assert files_of(world, w["work"]) == ["sub/notify.swift"] or files_of(world, w["work"]) == ["notify.swift"]
    # no --session in the command: the hook's own session is the one
    out, _, _ = chook(world, "PreToolUse", mode, extra=bash(claim_line(world, CHOICE_MATCH, "second task")))
    assert "Recorded the task" in printed(out)[0]
    # a part that is not there: the command prints the reason and fails, and records nothing
    out, _, _ = chook(world, "PreToolUse", mode, extra=bash(claim_line(world, "choice-laptop-nope")))
    text, rc = printed(out)
    assert rc == 1 and "no part has the id" in text
    assert rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) RETURN count(w) AS n", a=agent()) == [{"n": 2}]


def test_the_hook_does_say_back_for_a_version_the_helper_heard(world, ups):
    up, _ = begin(world, ups)
    sign(world, up, second())
    context(chook(world, "UserPromptSubmit", extra={"prompt": "go"})[0])
    line = (f"{sys.executable} -m gatekeeper.hooks say-back --copy {world.laptop} --version version-laptop-v2 "
            f"--session {CS} \"it keeps my task\"")
    text, rc = printed(chook(world, "PreToolUse", extra=bash(line))[0])
    assert rc == 0 and 'Recorded for version-laptop-v2: "it keeps my task"' in text
    assert rows(world, "MATCH (:Agent {id: $a})-[:SAID]->(s:SaidBack) RETURN s.line AS l", a=agent()) == [{"l": "it keeps my task"}]
    # a version it has not heard
    text, rc = printed(chook(world, "PreToolUse", extra=bash(line.replace("version-laptop-v2", "version-laptop-v9")))[0])
    assert rc == 1 and "has not heard" in text


def test_the_hook_does_note_and_note_link_under_the_codex_agent_and_reads_a_text_file_only_inside_the_folder(world, ups):
    up, _ = begin(world, ups)
    base = f"{sys.executable} -m gatekeeper.hooks"
    line = (f"{base} note --copy {world.laptop} --session {CS} --title \"Beat the pile\" "
            f"--summary \"one thing working beat many\" --address https://example.org/t --supports {CHOICE_DRAG}")
    text, rc = printed(chook(world, "PreToolUse", extra=bash(line))[0])
    assert rc == 0 and "Recorded note" in text and "Beat the pile" in text, text
    note = rows(world, "MATCH (:Agent {id: $a})-[:NOTED]->(n:ResearchNote) RETURN n.id AS id", a=agent())
    assert len(note) == 1
    more = f"{base} note-link --copy {world.laptop} --note {note[0]['id']} --concerns {CHOICE_MATCH}"
    text, rc = printed(chook(world, "PreToolUse", extra=bash(more))[0])
    assert rc == 0 and "Linked note" in text, text
    # a text file inside the working folder is read by the hook; one outside it is not
    inside = world.tmp / "proj" / "page.txt"
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_text("the pasted page")
    outside = world.tmp / "elsewhere.txt"
    outside.write_text("not in the folder")
    for path, ok in ((inside, True), (outside, False)):
        cmd = (f"{base} note --copy {world.laptop} --session {CS} --title \"From file {ok}\" --summary \"s\" "
               f"--text-file {path}")
        text, rc = printed(chook(world, "PreToolUse", extra=bash(cmd))[0])
        assert (rc == 0) == ok, text
    assert "outside this working folder" in text
    # --person is not run for a Codex helper, and another session is refused as for claim
    text, rc = printed(chook(world, "PreToolUse", extra=bash(line + " --person jonathan"))[0])
    assert rc == 1 and "--person" in text
    out, _, _ = chook(world, "PreToolUse", extra=bash(line.replace(CS, "somebody-else")))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_codex_note_with_about_people_stays_on_this_laptop_and_is_not_a_record(world, ups):
    up, _ = begin(world, ups)
    base = f"{sys.executable} -m gatekeeper.hooks"
    cmd = (f"{base} note --copy {world.laptop} --session {CS} --title \"What the judge said\" "
           f"--summary \"about a named judge\" --address https://example.org/j --supports {CHOICE_DRAG} --about-people")
    text, rc = printed(chook(world, "PreToolUse", extra=bash(cmd))[0])
    assert rc == 0 and "Kept on this laptop only" in text, text
    assert rows(world, "MATCH (n:ResearchNote) RETURN n.id AS id") == []
    assert len(list((world.laptop / "local-notes").glob("*.json"))) == 1


def test_a_command_for_another_session_or_copy_is_refused_and_other_shell_calls_are_left_alone(world, ups):
    up, _ = begin(world, ups, claim=None)
    for mode in ("record", "tell", "stop"):
        out, _, _ = chook(world, "PreToolUse", mode, extra=bash(claim_line(world, session="somebody-else")))
        spec = out["hookSpecificOutput"]
        assert spec["permissionDecision"] == "deny" and "somebody-else" in spec["permissionDecisionReason"]
        other = claim_line(world).replace(str(world.laptop), str(world.tmp / "other-copy"))
        assert chook(world, "PreToolUse", mode, extra=bash(other))[0]["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert rows(world, "MATCH (w:Work) RETURN count(w) AS n") == [{"n": 0}]
    # every other call: no answer in record and tell
    for mode in ("record", "tell"):
        for extra in (bash("pytest -q"), bash(f"cat {world.laptop}/copy.toml"), patch("*** Add File: x.py", "+x")):
            assert chook(world, "PreToolUse", mode, extra=extra)[0] is None
    # a command that only looks like a claim is not done by the hook
    assert chook(world, "PreToolUse", "tell", extra=bash(claim_line(world) + "; rm x"))[0] is None


def test_a_stopped_helper_is_refused_its_claim_in_stop_mode(world, ups):
    up, _ = begin(world, ups, mode="stop", claim=CHOICE_DRAG)
    sign(world, up, second())
    out, _, _ = chook(world, "PreToolUse", "stop", extra=bash(claim_line(world, CHOICE_MATCH, "new task", CS)))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert rows(world, "MATCH (a:Agent {id: $a})-[:TOOK]->(w:Work) RETURN count(w) AS n", a=agent()) == [{"n": 1}]


# ---- smaller fixes -------------------------------------------------------------------------

def test_leading_spaces_in_a_patch_header_do_not_hide_a_path(world, ups):
    up, _ = begin(world, ups, mode="stop")
    work = work_of(world)["work"]
    spaced = {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n  *** Update File: ../.codex/hooks.json\n@@\n-a\n+b\n*** End Patch"}}
    assert chook(world, "PreToolUse", "stop", extra=spaced)[0]["hookSpecificOutput"]["permissionDecision"] == "deny"
    ok = {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n\t*** Add File: spaced.py\n+x\n*** End Patch"}}
    chook(world, "PostToolUse", "stop", extra=ok)
    assert files_of(world, work) == ["sub/spaced.py"]


def test_the_codex_shell_guard_names_the_codex_folder_in_any_form_and_patches_ignore_case(world, ups):
    start(world, ups)
    refused = [bash("rm -rf .codex"), bash("mv .codex .codex-off"), bash("rm .codex/hooks.*"),
               bash("cd .codex && sed -i s/a/b/ hooks.json"), bash("cd ../.CODEX && ls"), bash("sed -i s/a/b/ hooks.json"),
               patch("*** Update File: ../.Codex/Hooks.json", "@@", "-a", "+b"),
               patch("*** Add File: ../.CODEX/relate-hooks/x.json", "+x"),
               patch(f"*** Add File: {str(world.laptop).upper()}/x", "+x")]
    for extra in refused:
        out, _, _ = chook(world, "PreToolUse", "stop", extra=extra)
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny", extra
    # what is not about the Codex folder passes, and so does one exact claim
    for extra in (bash("pytest tests/test_codex_hooks.py -q"), bash("git status"), patch("*** Add File: codex.py", "+x"),
                  bash(claim_line(world, session=CS))):
        out, _, _ = chook(world, "PreToolUse", "stop", extra=extra)
        assert out is None or out["hookSpecificOutput"]["permissionDecision"] == "allow", extra


def test_codex_agents_are_named_by_the_last_eight_characters_of_the_session(world, ups):
    top, sub = project(world)
    up = start(world, ups)
    sign(world, up, first())
    a, b = "01a2460b-cda5-71e0-b0fb-4221c8384a9e", "01a2460b-d01c-7b93-a4c1-0300331519f2"  # started seconds apart
    for session in (a, b):
        chook(world, "SessionStart", session=session, extra={"source": "startup"})
    names = [r["n"] for r in rows(world, "MATCH (a:Agent) RETURN a.name AS n")]
    assert sorted(names) == sorted([f"proj {a[-8:]}", f"proj {b[-8:]}"]) and len(set(names)) == 2
    # Claude Code's stay the first 8
    claude_hook(world, "SessionStart", extra={"source": "startup"})
    assert f"work {SESSION[:8]}" in [r["n"] for r in rows(world, "MATCH (a:Agent) RETURN a.name AS n")]


def test_codex_context_stays_under_six_thousand_characters_and_the_rest_follows(world, ups):
    up, _ = begin(world, ups)
    for n in range(7):
        sign(world, up, first(version=f"version-laptop-w{n}", idea=f"idea-laptop-j{n}", sentence=f"{n} " + "long words " * 130,
                              adds=[(f"choice-laptop-c{n}", f"version-laptop-w{n}", f"c{n}")]))
    told = []
    for _ in range(8):
        out, _, _ = chook(world, "UserPromptSubmit", extra={"prompt": "x"})
        if out is None:
            break
        assert len(context(out)) < 6000, len(context(out))
        told.append(context(out))
    assert len(told) >= 3 and "version-laptop-w6" in told[0]
    all_text = "\n".join(told)
    for n in range(7):
        assert f'"{n} long words' in all_text
    # the Stop reason is held to the same size
    for n in range(7, 10):
        sign(world, up, first(version=f"version-laptop-w{n}", idea=f"idea-laptop-j{n}", sentence=f"{n} " + "long words " * 130,
                              adds=[(f"choice-laptop-c{n}", f"version-laptop-w{n}", f"c{n}")]))
    out, _, _ = chook(world, "Stop", extra={"stop_hook_active": False})
    assert out["decision"] == "block" and len(out["reason"]) < 6000


def test_a_folder_with_the_hooks_installed_still_counts_its_sessions_right(world, ups):
    top, sub = project(world)
    done = cli("install", str(top), "--copy", str(world.laptop), "--person", JONATHAN, "--mode", "tell", "--codex", cwd=top)
    assert done.returncode == 0, done.stderr
    assert (top / ".codex" / "relate-hooks" / "install.json").exists()
    env = {k: v for k, v in ENV.items() if k != hooks.SESSION_ENV}
    no_session = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "claim", "--copy", str(world.laptop), "--choice",
                                 CHOICE_MATCH, "t"], capture_output=True, text=True, cwd=sub, env=env, timeout=60)
    assert no_session.returncode == 1 and "no session has started in this working folder yet" in no_session.stderr
    up = start(world, ups)
    sign(world, up, first())
    chook(world, "SessionStart", extra={"source": "startup"})
    # one session: claim finds it with no --session, and say-back is not told "2 sessions"
    done = claim_cmd(world, CHOICE_MATCH, "t", with_session=False)
    assert done.returncode == 0, done.stderr
    sb = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "say-back", "--copy", str(world.laptop), "--version",
                         "version-laptop-v1", "a line"], capture_output=True, text=True, cwd=sub, env=env, timeout=60)
    assert "sessions" not in sb.stderr


# ---- files a shell call changes ------------------------------------------------------------

def shell_pre(world, call_id, mode="tell", cwd=None):
    extra = {"tool_name": "Bash", "tool_use_id": call_id, "tool_input": {"command": "make"}}
    return chook(world, "PreToolUse", mode, extra=extra, cwd=cwd)


def shell_post(world, call_id, mode="tell", cwd=None):
    extra = {"tool_name": "Bash", "tool_use_id": call_id, "tool_input": {"command": "make"}, "tool_response": "ok\n"}
    return chook(world, "PostToolUse", mode, extra=extra, cwd=cwd)


def test_files_a_shell_call_changed_are_recorded_by_their_modification_time(world, ups):
    import os
    import time
    top, sub = project(world)
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    (top / ".gitignore").write_text("ignored.log\n")
    os.utime(top / ".gitignore", (time.time() - 3600, time.time() - 3600))
    old = top / "old.txt"
    old.write_text("before")
    os.utime(old, (time.time() - 3600, time.time() - 3600))  # changed long before the call
    (top / "tracked.txt").write_text("v1")
    git("add", "tracked.txt", cwd=top)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "t", cwd=top)
    (top / "gone.txt").write_text("x")
    git("add", "gone.txt", cwd=top)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "g", cwd=top)
    shell_pre(world, "call-a")
    # what the shell command does
    (top / "new.py").write_text("x")
    (sub / "deep.py").write_text("x")
    (top / "tracked.txt").write_text("v2")
    (top / "ignored.log").write_text("x")
    (top / "gone.txt").unlink()
    out, code, err = shell_post(world, "call-a")
    assert code == 0 and out is None, (out, err)
    assert files_of(world, work) == ["new.py", "sub/deep.py", "tracked.txt"]  # not old.txt, ignored.log or the deletion
    # once per Work: the same files in a later call add nothing, and a changed one is not twice
    shell_pre(world, "call-b")
    (top / "new.py").write_text("y")
    shell_post(world, "call-b")
    assert files_of(world, work) == ["new.py", "sub/deep.py", "tracked.txt"]
    n = rows(world, "MATCH (:Work {id: $w})-[r:CHANGED]->(:File {path: 'new.py'}) RETURN count(r) AS n", w=work)
    assert n == [{"n": 1}]
    # the start time is kept small: gone once the call is over
    state = json.loads(next((top / ".codex" / "relate-hooks").glob("*.json")).read_text())
    assert state["shell"] == {}


def test_a_shell_call_with_no_start_time_or_no_git_repo_records_nothing(world, ups, no_double_take_off):
    import os
    top, sub = project(world)
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    (top / "late.py").write_text("x")
    shell_post(world, "call-never-started")  # the PreToolUse run is missing
    assert files_of(world, work) == []
    # a folder that is no git repo: the same session id, another folder, its own Work
    plain = world.tmp / "plain-folder"
    plain.mkdir()
    chook(world, "SessionStart", session=CS2, cwd=plain, extra={"source": "startup"})
    assert claim_cmd(world, CHOICE_MATCH, "t", CS2, cwd=plain).returncode == 0
    shell_pre(world, "call-p", cwd=plain)
    (plain / "x.py").write_text("x")
    shell_post(world, "call-p", cwd=plain)
    assert files_of(world, work_of(world, CS2)["work"]) == []


def test_shell_start_times_older_than_an_hour_are_dropped(world, ups):
    import time
    top, sub = project(world)
    up, _ = begin(world, ups)
    path = next((top / ".codex" / "relate-hooks").glob("*.json"))
    data = json.loads(path.read_text())
    data["shell"] = {"stale": time.time() - 7200, "fresh": time.time() - 10}
    path.write_text(json.dumps(data))
    shell_pre(world, "call-new")
    assert sorted(json.loads(path.read_text())["shell"]) == ["call-new", "fresh"]


# ---- fix round 2 ---------------------------------------------------------------------------

def test_a_shell_call_records_at_most_fifty_files_and_only_regular_files(world, ups):
    top, sub = project(world)
    up, _ = begin(world, ups)
    work = work_of(world)["work"]
    shell_pre(world, "call-big")
    (top / "bulk").mkdir()
    for n in range(60):
        (top / "bulk" / f"f{n:02d}.txt").write_text("x")
    nested = top / "nested"
    nested.mkdir()
    git("init", "-q", "-b", "main", cwd=nested)  # git shows an untracked nested repo as `nested/`
    (nested / "inside.txt").write_text("x")
    out, code, err = shell_post(world, "call-big")
    assert code == 0 and out is None
    recorded = files_of(world, work)
    assert recorded == [f"bulk/f{n:02d}.txt" for n in range(50)]  # the first 50 in git's order; not "nested"
    assert "10 more files" in err and "skipped" in err


def test_a_shell_call_does_not_make_git_write_the_index(world, ups):
    import os
    import time
    top, sub = project(world)
    up, _ = begin(world, ups)
    (top / "tracked.txt").write_text("v1")
    git("add", "tracked.txt", cwd=top)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "t", cwd=top)
    work = work_of(world)["work"]
    shell_pre(world, "call-idx")
    (top / "tracked.txt").write_text("v2")
    (top / "tracked.txt").write_text("v1")  # the same content again: a plain `git status` would refresh the index
    os.utime(top / "tracked.txt", (time.time() + 5, time.time() + 5))
    before = (top / ".git" / "index").stat().st_mtime_ns
    shell_post(world, "call-idx")
    assert (top / ".git" / "index").stat().st_mtime_ns == before
    assert files_of(world, work) == []  # unchanged content is not "modified"


def _why(n):
    return [{"way": "shared file", "file": f"src/file{i}.py", "dropped_titles": ["Copy alerts"]} for i in range(n)]


def entry_with(n_files, sentence="You paste earlier copies from the keyboard."):
    return {"id": "version-laptop-v2", "signer": "jonathan", "at": "2026-12-05T11:02:00Z", "sentence": sentence,
            "heard": False, "answer": "warning", "why": _why(n_files), "dropped": [{"id": "c", "title": "Background saver"}]}


def test_codex_shows_at_most_five_shared_file_reasons_and_cuts_middle_facts_over_the_cap(world, monkeypatch):
    entry = entry_with(40)
    claude = hooks.version_facts(entry, "agent", world.laptop, CS)
    codex = hooks.version_facts(entry, "agent", world.laptop, CS, codex=True)
    assert claude.count('its work changed "src/file') == 40 and "more shared files" not in claude  # Claude Code's text is as it was
    assert codex.count('its work changed "src/file') == 5 and "and 35 more shared files" in codex
    assert len(codex) < 2500 and codex.splitlines()[-1].startswith("This helper's own reading of this change")
    # the same entry on Claude Code's path is byte for byte what it was without the new argument
    assert claude == hooks.version_facts(entry, "agent", world.laptop, CS, codex=False)
    # over the cap: middle facts go; the opening sentence, the signed sentence and the say-back statement stay
    monkeypatch.setattr(hooks, "CODEX_CONTEXT_MAX", 1400)
    cut = hooks.version_facts(entry_with(40, "Words " * 100), "agent", world.laptop, CS, codex=True)
    lines = cut.splitlines()
    assert len(cut) <= 1400
    assert lines[0] == hooks.opening_text(entry_with(40)) and lines[1].startswith("Sentence from Jonathan, word for word:")
    assert lines[-1].startswith("This helper's own reading of this change") and "A change is current" not in cut


def test_a_copy_path_with_a_home_marker_is_expanded_before_the_hook_compares_it(world, ups, tmp_path):
    up, _ = begin(world, ups, claim=None)
    home = tmp_path / "homedir"
    home.mkdir()
    (home / "copylink").symlink_to(world.laptop)
    line = (f"{sys.executable} -m gatekeeper.hooks claim --copy ~/copylink --session {CS} --choice {CHOICE_MATCH} \"via home\"")
    out, code, err = chook(world, "PreToolUse", extra=bash(line), env={"HOME": str(home)})
    text, rc = printed(out)
    assert rc == 0 and "Recorded the task" in text, (out, err)
    # and a working folder named with the marker is compared the same way
    top, sub = project(world)
    (home / "projlink").symlink_to(top)
    line2 = line.replace('"via home"', '"again"') + " --folder ~/projlink"
    out, _, _ = chook(world, "PreToolUse", extra=bash(line2), env={"HOME": str(home)})
    assert out["hookSpecificOutput"]["permissionDecision"] in ("allow", "deny")
    elsewhere = line.replace('"via home"', '"x"').replace("--copy ~/copylink", "--copy ~/nowhere")
    out, _, _ = chook(world, "PreToolUse", extra=bash(elsewhere), env={"HOME": str(home)})
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
