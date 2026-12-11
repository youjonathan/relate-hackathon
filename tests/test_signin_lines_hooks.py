"""A helper hears its sign-in's give-back line (switch `signin_lines`, with `work_list` and `room`; docs/work-list.md "Lines per
sign-in"): once, at its next hook that adds text, when its own sign-in is at or above its give-back line; the reading is taken
at most once in `hooks.SIGNIN_READ_EVERY` seconds, and the line is told again only after a reading below the line. Real hook
programs and stand-in Codex rollout files only (the sign-in's folder points at them); no model, no real Codex."""

import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from gatekeeper import giveback, hooks, signins
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_codex_hooks import CS, chook, project
from test_hooks import context, sign, start, world  # noqa: F401
from test_changes import first

ALL = "signin_lines,work_list,room"


def used(folder, percent):
    """A stand-in Codex rollout, written now, saying `percent` used (the newest event wins, so each call replaces the last)."""
    now = datetime.now(timezone.utc)
    day = folder / "sessions" / now.strftime("%Y/%m/%d")
    day.mkdir(parents=True, exist_ok=True)
    for old in day.glob("rollout-*.jsonl"):
        old.unlink()
    event = {"timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "type": "event_msg",
             "payload": {"type": "token_count", "info": None, "rate_limits": {
                 "primary": {"used_percent": percent, "window_minutes": 300,
                             "resets_at": int((now + timedelta(hours=2)).timestamp())},
                 "secondary": None, "rate_limit_reached_type": None, "spend_control_reached": False}}}
    (day / "rollout-a.jsonl").write_text(json.dumps(event) + "\n")


@pytest.fixture
def codex_folder(world, tmp_path, monkeypatch):
    """A Codex sign-in on this laptop whose folder holds the stand-in rollouts; the switches are on here and in every program."""
    folder = tmp_path / "codex-home"
    folder.mkdir()
    signins.add(world.laptop.parent, "codex", "work", str(folder))
    monkeypatch.setenv("RELATE_SWITCHES_ON", ALL)
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", ALL)
    return folder


def prompt(world, folder, session=CS):
    return chook(world, "UserPromptSubmit", "tell", session, {"prompt": "go"}, env={"CODEX_HOME": str(folder)})


def said(out):
    if not out:
        return False
    if "hookSpecificOutput" not in out:   # a Stop hook answers {"decision": "block", "reason": ...}: the reason is the helper's next turn
        return "give-back line" in out.get("reason", "")
    return "give-back line" in context(out)


def opened(world, ups, folder):
    up = start(world, ups)
    sign(world, up, first())
    out, code, err = chook(world, "SessionStart", "tell", CS, {"source": "startup"}, env={"CODEX_HOME": str(folder)})
    assert code == 0, err
    return out


# ---- the whole hook ---------------------------------------------------------------------------

def test_at_96_percent_the_helper_hears_the_line_once(world, ups, codex_folder):
    used(codex_folder, 96)
    out = opened(world, ups, codex_folder)   # the session start is the first hook that can add text
    assert said(out) and "(95%)" in context(out) and giveback.note_path("PART_ID") in context(out)
    again, code, err = prompt(world, codex_folder)
    assert code == 0 and not said(again)
    third, code, err = prompt(world, codex_folder)
    assert code == 0 and not said(third)


def test_it_is_not_told_at_the_end_of_a_turn_and_is_told_at_the_next_hook(world, ups, codex_folder):
    used(codex_folder, 96)
    up = start(world, ups)
    sign(world, up, first())
    stop, code, err = chook(world, "Stop", "tell", CS, {}, env={"CODEX_HOME": str(codex_folder)})   # its text would be the helper's reason to go on
    assert code == 0 and not said(stop)
    out, code, err = prompt(world, codex_folder)   # the next hook that can add text tells it, once
    assert code == 0 and said(out)
    again, code, err = prompt(world, codex_folder)
    assert code == 0 and not said(again)


def test_at_90_percent_it_hears_nothing(world, ups, codex_folder):
    used(codex_folder, 90)
    out = opened(world, ups, codex_folder)
    assert not said(out)
    out, code, err = prompt(world, codex_folder)
    assert code == 0 and not said(out)


@pytest.mark.parametrize("on", ["signin_lines,work_list", "work_list,room"])   # room off, lines off
def test_with_a_switch_off_it_hears_nothing(world, ups, codex_folder, monkeypatch, on):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", on)   # `up` writes the run's switches before the hooks read them
    monkeypatch.setenv("RELATE_SWITCHES_ON", on)
    used(codex_folder, 99)
    out = opened(world, ups, codex_folder)
    assert not said(out)
    out, code, err = prompt(world, codex_folder, f"{CS}-b")
    assert code == 0 and not said(out)


def test_with_the_work_list_off_it_hears_nothing(work_list_off, world, ups, codex_folder, monkeypatch):
    for put in (monkeypatch.setenv, lambda k, v: monkeypatch.setitem(ENV, k, v)):
        put("RELATE_SWITCHES_ON", "signin_lines,room")   # the shipped file's work_list is made false by the fixture
    used(codex_folder, 99)
    out = opened(world, ups, codex_folder)
    assert not said(out)
    out, code, err = prompt(world, codex_folder, f"{CS}-b")
    assert code == 0 and not said(out)


def test_with_no_matching_sign_in_or_no_reading_it_hears_nothing(world, ups, codex_folder, tmp_path):
    other = tmp_path / "codex-other"   # a folder no sign-in names
    other.mkdir()
    used(other, 99)
    empty = tmp_path / "codex-empty"   # a sign-in with no reading
    empty.mkdir()
    signins.add(world.laptop.parent, "codex", "idle", str(empty))
    up = start(world, ups)
    sign(world, up, first())
    for folder in (other, empty):
        out, code, err = prompt(world, folder, f"{CS}-{folder.name}")
        assert code == 0 and not said(out)
    out, code, err = prompt(world, codex_folder, f"{CS}-none")   # the matching sign-in's folder has no rollout yet
    assert code == 0 and not said(out)
    used(codex_folder, 99)
    out, code, err = prompt(world, codex_folder, f"{CS}-later")   # the same switches and sign-in do tell once there is a reading
    assert code == 0 and said(out)


# ---- the rules of the line, in one process ---------------------------------------------------------

class FakeState:
    def __init__(self):
        self.data = {"work": {"choice": "choice-laptop-abc"}}
        self.ag = {}

    def agent(self, key):
        return self.ag


@pytest.fixture
def fake(world, codex_folder, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(codex_folder))
    monkeypatch.setattr(hooks, "SIGNIN_READ_EVERY", 0)
    return SimpleNamespace(inner=False, mode="tell", program=hooks.CODEX_TOOL, copy=world.laptop, folder=world.tmp,
                           session=CS, key="k", st=FakeState())


def test_it_names_the_part_and_is_told_again_only_after_a_reading_below_the_line(fake, codex_folder):
    used(codex_folder, 96)
    first_time = hooks.signin_line_news(fake)
    assert first_time and giveback.note_path("choice-laptop-abc") in first_time and "--reason near" in first_time
    assert hooks.signin_line_news(fake) is None   # still past: not twice
    used(codex_folder, 50)
    assert hooks.signin_line_news(fake) is None   # fell below
    used(codex_folder, 96)
    assert hooks.signin_line_news(fake) == first_time   # crossed again
    used(codex_folder, 90)
    assert hooks.signin_line_news(fake) is None


def test_a_reading_is_taken_at_most_once_in_the_read_interval(fake, codex_folder, monkeypatch):
    monkeypatch.setattr(hooks, "SIGNIN_READ_EVERY", 60)
    reads = []
    real = signins.read_now
    monkeypatch.setattr(signins, "read_now", lambda *a, **k: reads.append(1) or real(*a, **k))
    clock = [1000.0]
    monkeypatch.setattr(hooks.time, "time", lambda: clock[0])
    used(codex_folder, 50)
    assert hooks.signin_line_news(fake) is None and len(reads) == 1
    used(codex_folder, 96)
    clock[0] += 59
    assert hooks.signin_line_news(fake) is None and len(reads) == 1   # too soon: not read
    clock[0] += 2
    assert hooks.signin_line_news(fake) and len(reads) == 2


def test_with_the_switch_off_no_file_is_read_and_a_failure_is_silent(fake, codex_folder, monkeypatch):
    used(codex_folder, 99)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list,room")
    reads = []
    monkeypatch.setattr(signins, "find", lambda *a, **k: reads.append(1))
    assert hooks.signin_line_news(fake) is None and reads == [] and fake.st.ag == {}
    monkeypatch.setenv("RELATE_SWITCHES_ON", ALL)
    monkeypatch.setattr(signins, "find", lambda *a, **k: 1 / 0)
    assert hooks.signin_line_news(fake) is None   # never raises


def test_an_inner_helper_and_a_record_mode_session_hear_nothing(fake, codex_folder):
    used(codex_folder, 99)
    fake.inner = True
    assert hooks.signin_line_news(fake) is None
    fake.inner, fake.mode = False, "record"
    assert hooks.signin_line_news(fake) is None
