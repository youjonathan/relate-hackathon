"""The hearing check for pins (docs/pins.md, "The hook note"), with stand-in model tools only: the stand-in for `claude -p`
(`tools/real-session/standin_claude.py`, no model, no login, no network) runs as the helper in a throwaway working folder whose
hooks are installed, takes the Keyboard row part, and is told the pin Emma pinned (sent to no one: the part's new owner
hears it) at its next step, with the path to the drawn copy of the picture. The stand-in cannot be scripted to answer a note,
so the reply is run the way its own Bash tool runs a command, after the hook's guard has let the exact command through, and
lands as a `PinReply` from the helper's Agent. Needs no node and no real Claude Code; runs on Modal as on the laptop."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import hooks, pins
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_hooks import CHOICE_MATCH, SESSION, agent_id, folder_of, hook, rows, started, world  # noqa: F401

STANDIN = Path(__file__).resolve().parent.parent / "tools" / "real-session" / "standin_claude.py"
HASH = "ab" * 32
DRAWN = "cd" * 32
WORDS = "move this above the keyboard row"


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "pins")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


def run_standin(world, prompt):
    done = subprocess.run([sys.executable, str(STANDIN), "-p", prompt, "--session-id", SESSION, "--output-format", "stream-json",
                           "--verbose", "--include-hook-events", "--standin-pause", "0"],
                          capture_output=True, text=True, cwd=folder_of(world), env=ENV, timeout=300)
    assert done.returncode == 0, done.stderr
    return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]


def hook_texts(stream):
    """What the installed hooks added to the stand-in's context, as the stream shows it."""
    out = []
    for item in stream:
        if item.get("subtype") == "hook_response" and item.get("stdout", "").strip():
            try:
                spec = json.loads(item["stdout"]).get("hookSpecificOutput") or {}
            except ValueError:
                continue
            if spec.get("additionalContext"):
                out.append(spec["additionalContext"])
    return out


def test_a_stand_in_helper_that_takes_the_part_is_told_the_pin_with_the_drawn_copy_and_its_reply_lands_in_the_graph(world, ups):
    up, _ = started(world, ups)
    hooks.install_one(folder_of(world), world.laptop, JONATHAN, "tell")
    folder = world.laptop / "pictures"
    folder.mkdir(exist_ok=True)
    (folder / f"{HASH}.png").write_bytes(b"\x89PNG the picture")
    (folder / f"{DRAWN}.png").write_bytes(b"\x89PNG the picture with the numbered marks")
    pic = pins.record_picture(world.laptop, hash=HASH, ext="png", width=800, height=600, source="pasted", by="Emma",
                              part=CHOICE_MATCH)
    pid = pins.record_pin(world.laptop, picture=pic, x=0.62, y=0.31, w=0.10, h=0.06, words=WORDS, by="Emma",
                          parts=[CHOICE_MATCH], to=[], n=1, drawn=DRAWN)
    claim = hooks.claim_command(world.laptop).replace("PART_ID", CHOICE_MATCH).replace("task title", "the keyboard row")
    prompt = f"You are the helper for the keyboard row. Record your task by running exactly this command: {claim}"
    stream = run_standin(world, prompt)
    notes = [t for t in hook_texts(stream) if "pinned a note" in t]
    assert len(notes) == 1, hook_texts(stream)
    note = notes[0]
    print("\nTHE NOTE THE STAND-IN RECEIVED:\n" + note)
    drawn = world.laptop.resolve() / "pictures" / f"{DRAWN}.png"
    assert f"1. “{WORDS}” at 62% across, 31% down (a box 10% wide, 6% tall)." in note
    assert f"Open the picture with the numbered marks: {drawn}." in note and drawn.is_file()
    assert [r["id"] for r in rows(world, "MATCH (a:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(p:Pin) RETURN p.id AS id",
                                  a=agent_id(world))] == [pid]
    assert not rows(world, "MATCH (r:PinReply) RETURN r.id AS id")
    # the reply: the command the note gave, with the line put in (the stand-in has no way to answer a note)
    command = re.search(r"reply with: (.+)$", note, re.M).group(1).replace('"what you did"', '"moved it above the keyboard row"')
    passed, code, err = hook(world, "PreToolUse", extra={"tool_name": "Bash", "tool_input": {"command": command}})
    assert code == 0 and passed is None, (passed, err)  # the guard lets the exact command through
    done = subprocess.run(command, shell=True, capture_output=True, text=True, cwd=folder_of(world), env=ENV, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout == hooks.PIN_REPLY_DONE + "\n"
    [r] = rows(world, "MATCH (a:Agent)-[:REPLIED]->(r:PinReply)-[:OF]->(p:Pin) RETURN a.id AS agent, p.id AS pin, r.words AS words")
    assert r == {"agent": agent_id(world), "pin": pid, "words": "moved it above the keyboard row"}
    up.stop()
