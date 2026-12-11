"""The before-a-tool-call guard and the helper's two design commands (hooks.py `DESIGN_START_FORM`, `DESIGN_DONE_FORM`): the
exact commands `designhooks.job_lines` prints pass only with the design options switch on; a chained or altered one is
refused, with a reason of its own. No copy, no git: the guard reads only the switch."""

import pytest

from gatekeeper import designhooks, hooks
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_hooks import hook, started, world  # noqa: F401  (the `world` fixture)

COPY = "/tmp/some copy/relate-copy"
ROUND = {"id": "round-ab12cd34ef56", "count": 4, "owner": "emma-claude"}
SESSION = "11111111-aaaa-bbbb-cccc-222222222222"
WHY = "it's the clearest, and the shortest, of the four"
TITLES = ["Paste above the row", "Paste, then undo", "Don't paste", "One-key, paste"]


@pytest.fixture
def switch(monkeypatch):
    def set_to(names):
        monkeypatch.setenv("RELATE_SWITCHES_ON", names)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    set_to("pins,pins_options")
    return set_to


def start():
    return designhooks.start_command(COPY, ROUND["id"], SESSION)


def done():
    cmd = designhooks.done_command(COPY, ROUND["id"], 4, SESSION)
    for n, t in enumerate(TITLES, 1):   # the helper fills the blanks the line prints
        cmd = cmd.replace(f'--title {n} "title"', f'--title {n} "{t}"')
    return cmd.replace("--pick N", "--pick 2").replace('"one line of why"', f'"{WHY}"')


def test_the_printed_commands_pass_with_the_switch_on(switch):
    for cmd in (start(), done(), designhooks.done_command(COPY, ROUND["id"], 4, SESSION)):
        assert hooks.helper_form(cmd, COPY), cmd
    assert hooks.DESIGN_START_FORM.match(start()) and not hooks.DESIGN_DONE_FORM.match(start())
    assert hooks.DESIGN_DONE_FORM.match(done()) and not hooks.DESIGN_START_FORM.match(done())
    assert hooks.helper_form(start() + f" --repo '/tmp/a b/proj'", COPY)


def test_the_job_lines_hold_commands_the_guard_passes(switch):
    lines = designhooks.job_lines(COPY, ROUND, "emma-claude", SESSION, {"by": "emma", "words": "ugly"})
    commands = [l.split(": ", 1)[1] for l in lines if "-m gatekeeper.hooks" in l]
    assert len(commands) == 1 and all(hooks.helper_form(c, COPY) for c in commands)


@pytest.mark.parametrize("names", ["", "pins", "talk"])   # the file has pins_options off for this test, so no name in the environment turns it on
def test_with_the_switch_off_neither_passes_and_no_design_reason_is_given(options_off, switch, names):
    switch(names)
    for cmd in (start(), done()):
        assert not hooks.helper_form(cmd, COPY)
        assert hooks.near_miss_why(cmd, COPY) in (None, hooks.NEAR_MISS_WHY) or "design" not in hooks.near_miss_why(cmd, COPY)


def test_a_chained_or_altered_command_is_refused_with_its_own_reason(switch):
    for cmd in (start(), done()):
        for bad in (cmd + "; rm -rf x", cmd + " && echo hi", cmd + " | cat", cmd + " $(id)", cmd + " > out",
                    cmd.replace("--round", "--bogus"), cmd + " --extra"):
            assert not hooks.helper_form(bad, COPY), bad
            assert hooks.near_miss_why(bad, COPY) == hooks.NEAR_MISS_DESIGN_WHY, bad
    assert "design-start or design-done" in hooks.NEAR_MISS_DESIGN_WHY
    assert not hooks.helper_form(done().replace('"it\'s', '"$HOME it\'s'), COPY)


def test_the_before_a_tool_call_guard_passes_the_printed_commands_and_refuses_a_chained_one(world, ups, options_off):
    started(world, ups, "stop")
    copy = world.laptop

    def verdict(cmd, env=None):
        out, _, _ = hook(world, "PreToolUse", "stop", extra={"tool_name": "Bash", "tool_input": {"command": cmd}}, env=env)
        return out["hookSpecificOutput"]["permissionDecisionReason"] if out else None

    on = {"RELATE_SWITCHES_ON": "pins,pins_options"}
    for cmd in (designhooks.start_command(copy, ROUND["id"], SESSION), designhooks.done_command(copy, ROUND["id"], 4, SESSION)):
        assert verdict(cmd, on) is None
        assert verdict(cmd + "; rm -rf x", on) == hooks.NEAR_MISS_DESIGN_WHY
        assert verdict(cmd, {"RELATE_SWITCHES_ON": "pins"}) is not None   # the design switch off: any command naming the copy
