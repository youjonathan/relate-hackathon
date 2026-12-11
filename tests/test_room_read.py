"""The room readers (docs/room.md, "Reading room on a laptop"): Codex's own session files, the status line file Claude
Code's status line command writes, the limit-hit entries in Claude Code's transcripts, `coarse`, `for_assign`, and the
status line install. Every file is made in a temporary folder; the real `~/.codex` and `~/.claude` are never read."""

import json
import os
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gatekeeper import hooks, room

NOW = datetime(2026, 12, 8, 18, 0, 0, tzinfo=timezone.utc)
SRC = Path(__file__).resolve().parents[1] / "src"


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def epoch(when):
    return int(when.timestamp())


def hours(n):
    return NOW + timedelta(hours=n)


# ---- Codex ----------------------------------------------------------------------------------

def codex_event(at, primary=None, secondary=None, **more):
    limits = {"primary": {"used_percent": primary[0], "window_minutes": 300, "resets_at": epoch(primary[1])} if primary else None,
              "secondary": {"used_percent": secondary[0], "window_minutes": 10080, "resets_at": epoch(secondary[1])} if secondary else None,
              "rate_limit_reached_type": None, "spend_control_reached": False, **more}
    return json.dumps({"timestamp": iso(at), "type": "event_msg",
                       "payload": {"type": "token_count", "info": None, "rate_limits": limits}})


def codex_file(home, name, lines, age_hours=0.0, day="2026/12/08"):
    folder = home / "sessions" / day
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"rollout-{name}.jsonl"
    path.write_text("\n".join(lines) + "\n")
    t = (NOW - timedelta(hours=age_hours)).timestamp()
    os.utime(path, (t, t))
    return path


def test_codex_the_newest_event_wins_across_files_and_inside_one(tmp_path):
    codex_file(tmp_path, "a", [codex_event(hours(-3), (10, hours(2)))], age_hours=3)
    codex_file(tmp_path, "b", [codex_event(hours(-2), (40, hours(2))), codex_event(hours(-1), (60, hours(2)), (20, hours(100)))],
               age_hours=1)
    got = room.read_codex(tmp_path, NOW)
    assert (got["tool"], got["reading"], got["left"]) == ("codex", "room", 40)
    assert got["at"] == "2026-12-08T17:00:00Z" and got["resets_at"] == "2026-12-08T20:00:00Z"


def test_codex_a_window_past_its_reset_counts_as_reset(tmp_path):
    codex_file(tmp_path, "a", [codex_event(hours(-1), (95, hours(-0.5)), (30, hours(50)))])
    got = room.read_codex(tmp_path, NOW)
    assert (got["reading"], got["left"]) == ("room", 70)
    codex_file(tmp_path, "b", [codex_event(hours(-0.5), (95, hours(-0.2)), (99, hours(-0.1)))], age_hours=0.5)
    assert room.read_codex(tmp_path, NOW)["left"] == 100


def test_codex_a_reached_flag_gives_near_until_its_window_resets(tmp_path):
    codex_file(tmp_path, "a", [codex_event(hours(-1), (100, hours(2)), (40, hours(50)), rate_limit_reached_type="rate_limit_reached")])
    got = room.read_codex(tmp_path, NOW)
    assert (got["reading"], got["left"], got["resets_at"]) == ("near", 0, "2026-12-08T20:00:00Z")
    codex_file(tmp_path, "b", [codex_event(hours(-0.5), (100, hours(-0.1)), (40, hours(50)), rate_limit_reached_type="rate_limit_reached")],
               age_hours=0.5)
    got = room.read_codex(tmp_path, NOW)
    assert (got["reading"], got["left"]) == ("room", 60)


def test_codex_reads_room_again_once_the_reached_five_hour_window_has_reset(tmp_path):
    # the reviewer's case: the event at 10:00 has primary 100% (reset 12:00) and secondary 40% (5 more days)
    at = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
    codex_file(tmp_path, "a", [codex_event(at, (100.0, at + timedelta(hours=2)), (40.0, at + timedelta(days=5)),
                                           rate_limit_reached_type="rate_limit_reached", plan_type="plus")], age_hours=8)
    got = {h: room.read_codex(tmp_path, at + timedelta(hours=h)) for h in (1, 3, 9)}
    assert (got[1]["reading"], got[1]["left"]) == ("near", 0)
    assert (got[3]["reading"], got[3]["left"]) == ("room", 60)
    assert (got[9]["reading"], got[9]["left"]) == ("room", 60)
    codex_file(tmp_path, "w", [codex_event(at, (30.0, at + timedelta(hours=2)), (100.0, at + timedelta(days=5)),
                                           rate_limit_reached_type="rate_limit_reached")], age_hours=-1)
    later = room.read_codex(tmp_path, at + timedelta(hours=3))  # the weekly window is the one at 100 and has not reset
    assert (later["reading"], later["left"]) == ("near", 0)


@pytest.mark.parametrize("kind", ["workspace_owner_credits_depleted", "workspace_member_credits_depleted",
                                  "workspace_owner_usage_limit_reached", "workspace_member_usage_limit_reached"])
def test_codex_credits_and_usage_limit_types_hold_while_the_newest_event_has_them_until_it_is_stale(tmp_path, kind):
    at = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
    codex_file(tmp_path, "a", [codex_event(at, (20.0, at + timedelta(hours=2)), (10.0, at + timedelta(days=5)),
                                           rate_limit_reached_type=kind)], age_hours=8)
    for h in (1, 3, 9):  # nothing names a reset time, so the windows' own resets do not end it
        got = room.read_codex(tmp_path, at + timedelta(hours=h))
        assert (got["reading"], got["left"]) == ("near", 0), h
    assert room.read_codex(tmp_path, at + timedelta(hours=13))["reading"] == "unknown"


def test_codex_a_spend_control_flag_gives_near(tmp_path):
    codex_file(tmp_path, "a", [codex_event(hours(-1), (20, hours(2)), spend_control_reached=True)])
    assert room.read_codex(tmp_path, NOW)["reading"] == "near"


def test_codex_used_over_100_is_left_0_and_near(tmp_path):
    codex_file(tmp_path, "a", [codex_event(hours(-1), (130, hours(2)))])
    got = room.read_codex(tmp_path, NOW)
    assert (got["reading"], got["left"]) == ("near", 0)


def test_codex_under_ten_left_is_near(tmp_path):
    codex_file(tmp_path, "a", [codex_event(hours(-1), (92, hours(2)))])
    assert room.read_codex(tmp_path, NOW)["reading"] == "near"


def test_codex_no_files_nothing_readable_or_an_old_file_is_unknown(tmp_path):
    assert room.read_codex(tmp_path / "none", NOW) == {"tool": "codex", "reading": "unknown", "left": None,
                                                        "at": "2026-12-08T18:00:00Z", "resets_at": None}
    codex_file(tmp_path, "junk", ["not json", '{"payload": {"type": "token_count", "rate_limits": 5}}'])
    assert room.read_codex(tmp_path, NOW)["reading"] == "unknown"
    codex_file(tmp_path, "old", [codex_event(hours(-13), (10, hours(2)))], age_hours=13, day="2026/12/07")
    got = room.read_codex(tmp_path, NOW)
    assert (got["reading"], got["left"], got["resets_at"]) == ("unknown", None, None)


def test_codex_reads_only_the_end_of_a_big_file_and_the_newest_files(tmp_path):
    filler = json.dumps({"payload": {"type": "agent_message", "message": "x" * 1000}})
    lines = [codex_event(hours(-5), (1, hours(2)))] + [filler] * 400 + [codex_event(hours(-1), (50, hours(2)))]
    codex_file(tmp_path, "big", lines)
    assert room.read_codex(tmp_path, NOW)["left"] == 50
    for i in range(room.CODEX_SCAN_FILES + 3):  # older files past the scan count are never opened
        codex_file(tmp_path, f"old{i}", [codex_event(hours(-2), (99, hours(2)))], age_hours=2 + i, day=f"2026/11/{10 + i:02d}")
    assert room.read_codex(tmp_path, NOW)["left"] == 50


def test_codex_a_session_that_runs_for_days_is_found_among_many_short_ones(tmp_path):
    long_one = codex_file(tmp_path, "long", [codex_event(hours(-0.1), (95, hours(3)))], age_hours=0.1, day="2026/12/06")
    for i in range(30):
        codex_file(tmp_path, f"s{i:02d}", [codex_event(hours(-3), (20, hours(3)))], age_hours=3, day=f"2026/12/0{7 + i % 2}")
    assert long_one.exists()
    got = room.read_codex(tmp_path, NOW)
    assert (got["reading"], got["left"]) == ("near", 5)


def test_codex_looks_only_in_the_date_folders_of_the_last_seven_days_and_opens_only_twelve(tmp_path):
    codex_file(tmp_path, "ancient", [codex_event(hours(-1), (99, hours(3)))], age_hours=1, day="2026/11/20")
    assert room.read_codex(tmp_path, NOW)["reading"] == "unknown"
    for i in range(room.CODEX_SCAN_FILES + 2):
        codex_file(tmp_path, f"n{i}", [codex_event(hours(-2 - i / 100), (50, hours(3)))], age_hours=2 + i, day="2026/12/05")
    files = room._codex_files(tmp_path, NOW)
    assert len(files) == room.CODEX_SCAN_FILES and not any("2026/11" in f for f in files)


def test_codex_no_text_path_or_account_is_in_the_reading(tmp_path):
    line = json.loads(codex_event(hours(-1), (10, hours(2))))
    line["payload"]["account"] = "someone@example.com"
    codex_file(tmp_path, "a", [json.dumps(line)])
    got = room.read_codex(tmp_path, NOW)
    assert set(got) == {"tool", "reading", "left", "at", "resets_at"} and "example.com" not in json.dumps(got)


# ---- Claude Code: the status line file and the transcripts ------------------------------------

def status(tmp_path, five=None, seven=None, at=None):
    limits = {}
    if five:
        limits["five_hour"] = {"used_percentage": five[0], "resets_at": epoch(five[1])}
    if seven:
        limits["seven_day"] = {"used_percentage": seven[0], "resets_at": epoch(seven[1])}
    path = tmp_path / "claude-room.json"
    path.write_text(json.dumps({"at": iso(at or hours(-1)), "rate_limits": limits}))
    return path


def test_claude_both_windows_the_most_used_one_counts(tmp_path):
    got = room.read_claude(status(tmp_path, (25, hours(3)), (62, hours(70))), [], NOW)
    assert (got["tool"], got["reading"], got["left"]) == ("claude", "room", 38)
    assert got["at"] == "2026-12-08T17:00:00Z" and got["resets_at"] == "2026-12-11T16:00:00Z"


def test_claude_one_window_missing(tmp_path):
    got = room.read_claude(status(tmp_path, five=(30, hours(3))), [], NOW)
    assert (got["reading"], got["left"]) == ("room", 70)
    got = room.read_claude(status(tmp_path, seven=(95, hours(70))), [], NOW)
    assert (got["reading"], got["left"]) == ("near", 5)


def test_claude_a_window_past_its_reset_counts_as_reset(tmp_path):
    got = room.read_claude(status(tmp_path, (99, hours(-1)), (20, hours(70))), [], NOW)
    assert (got["reading"], got["left"]) == ("room", 80)


def test_claude_a_stale_missing_or_bad_file_is_unknown(tmp_path):
    assert room.read_claude(status(tmp_path, (10, hours(3)), at=hours(-13)), [], NOW)["reading"] == "unknown"
    assert room.read_claude(tmp_path / "none.json", [], NOW)["reading"] == "unknown"
    (tmp_path / "bad.json").write_text("{nope")
    assert room.read_claude(tmp_path / "bad.json", None, NOW)["left"] is None
    assert room.read_claude(status(tmp_path), [], NOW)["reading"] == "unknown"  # a file with no window at all


def limit_entry(at, text="You've hit your session limit · resets 3:20pm", flagged=True):
    return json.dumps({"type": "assistant", "timestamp": iso(at), "isApiErrorMessage": flagged,
                       "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})


@pytest.fixture
def pacific(monkeypatch):
    """The laptop's clock in Los Angeles, which is UTC-8 in December."""
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def transcripts(tmp_path, *lines, name="s1"):
    folder = tmp_path / "projects" / "-some-project"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.jsonl").write_text("\n".join(lines) + "\n")
    return [tmp_path / "projects"]


def test_claude_a_limit_hit_before_its_reset_is_near(tmp_path, pacific):
    # 3:20pm Pacific is 23:20 UTC; the entry is at 21:00 UTC (1pm Pacific), now is 22:00 UTC
    dirs = transcripts(tmp_path, limit_entry(datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)))
    now = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
    got = room.read_claude(tmp_path / "none.json", dirs, now)
    assert (got["reading"], got["left"], got["resets_at"]) == ("near", 0, "2026-12-08T23:20:00Z")
    assert got["at"] == "2026-12-08T21:00:00Z"


def test_claude_a_limit_hit_after_its_reset_is_unknown_without_a_file(tmp_path, pacific):
    dirs = transcripts(tmp_path, limit_entry(datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)))
    now = datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc)
    assert room.read_claude(tmp_path / "none.json", dirs, now)["reading"] == "unknown"


def test_claude_a_limit_hit_across_midnight_names_the_next_day(tmp_path, pacific):
    # entry 11pm Pacific (07:00 UTC next day); "resets 1am" is 01:00 Pacific = 09:00 UTC
    entry = datetime(2026, 12, 9, 7, 0, tzinfo=timezone.utc)
    dirs = transcripts(tmp_path, limit_entry(entry, "You've hit your 5-hour limit · resets 1am"))
    got = room.read_claude(tmp_path / "none.json", dirs, datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))
    assert (got["reading"], got["resets_at"]) == ("near", "2026-12-09T09:00:00Z")


def test_claude_a_weekly_limit_with_a_date(tmp_path, pacific):
    entry = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)
    dirs = transcripts(tmp_path, limit_entry(entry, "You've hit your weekly limit · resets Dec 12, 9am"))
    got = room.read_claude(tmp_path / "none.json", dirs, hours(0))
    assert (got["reading"], got["resets_at"]) == ("near", "2026-12-12T17:00:00Z")


@pytest.mark.parametrize("text", ["You've hit your limit · resets at 3pm", "Your limit will reset at 3pm (America/Los_Angeles)",
                                  "5-hour limit reached ∙ resets 3pm", "You've hit your session limit · resets 3:00pm"])
def test_claude_the_limit_hit_reader_takes_reset_at_and_resets_at_wordings(tmp_path, pacific, text):
    entry = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)  # 1pm Pacific; 3pm Pacific is 23:00 UTC
    dirs = transcripts(tmp_path, limit_entry(entry, text))
    got = room.read_claude(tmp_path / "none.json", dirs, datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc))
    assert (got["reading"], got["resets_at"]) == ("near", "2026-12-08T23:00:00Z")


def test_claude_a_newer_status_file_beats_an_older_limit_hit(tmp_path, pacific):
    entry = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)
    dirs = transcripts(tmp_path, limit_entry(entry))
    now = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
    newer = status(tmp_path, (50, now + timedelta(hours=3)), at=now - timedelta(minutes=10))
    assert room.read_claude(newer, dirs, now)["left"] == 50
    older = status(tmp_path, (50, now + timedelta(hours=3)), at=entry - timedelta(minutes=10))
    assert room.read_claude(older, dirs, now)["reading"] == "near"


def test_claude_no_limit_entry_or_an_unflagged_one_changes_nothing(tmp_path, pacific):
    entry = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)
    dirs = transcripts(tmp_path, limit_entry(entry, flagged=False),
                       json.dumps({"type": "user", "timestamp": iso(entry), "message": {"content": "resets 3:20pm limit"}}))
    now = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
    assert room.read_claude(tmp_path / "none.json", dirs, now)["reading"] == "unknown"
    assert room.read_claude(status(tmp_path, (20, hours(8))), dirs, now)["left"] == 80


def test_claude_reading_keeps_no_transcript_text(tmp_path, pacific):
    dirs = transcripts(tmp_path, limit_entry(datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc),
                                             "You've hit your session limit · resets 3:20pm secret-words"))
    got = room.read_claude(tmp_path / "none.json", dirs, datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc))
    assert "secret" not in json.dumps(got) and set(got) == {"tool", "reading", "left", "at", "resets_at"}


# ---- coarse and for_assign --------------------------------------------------------------------

def reading(tool, kind, left, at="2026-12-08T17:00:00Z"):
    return {"tool": tool, "reading": kind, "left": left, "at": at, "resets_at": "2026-12-08T20:00:00Z", "extra": 1}


def test_coarse_rounds_down_and_keeps_only_four_fields():
    got = room.coarse([reading("claude", "room", 79), reading("codex", "room", 100)])
    assert got == [{"tool": "claude", "reading": "room", "left": 70, "at": "2026-12-08T17:00:00Z"},
                   {"tool": "codex", "reading": "room", "left": 100, "at": "2026-12-08T17:00:00Z"}]


def test_coarse_below_ten_is_near_unknown_has_no_left_and_a_missing_tool_is_not_listed():
    got = room.coarse([reading("claude", "room", 9), reading("codex", "unknown", 50)])
    assert got[0] == {"tool": "claude", "reading": "near", "left": 0, "at": "2026-12-08T17:00:00Z"}
    assert got[1]["reading"] == "unknown" and got[1]["left"] is None
    assert [r["tool"] for r in room.coarse([reading("codex", "room", 50)])] == ["codex"]
    assert room.coarse([]) == []
    assert room.coarse([reading("other", "room", 50), {"tool": "claude", "reading": "bogus", "left": 40}])[0]["reading"] == "unknown"


def test_coarse_keeps_a_limit_hit_near_with_room_left_zero():
    got = room.coarse([reading("claude", "near", 0)])
    assert (got[0]["reading"], got[0]["left"]) == ("near", 0)


def row(copy, tool, kind, left, at="2026-12-08T17:00:00Z"):
    return {"copy": copy, "tool": tool, "reading": kind, "left": left, "at": at}


def test_for_assign_picks_each_laptops_room_and_the_most_left_among_the_tools_that_give_it():
    got = room.for_assign([row("a", "claude", "room", 30), row("a", "codex", "room", 70),
                           row("b", "claude", "near", 0), row("b", "codex", "unknown", None),
                           row("c", "claude", "near", 0), row("c", "codex", "near", 0),
                           row("d", "claude", "unknown", None), row("d", "codex", "near", 0),
                           row("e", "codex", "room", 20)])
    assert got["a"] == {"room": "room", "left": 70, "holds": [], "lent": []}
    assert got["b"]["room"] == "unknown" and got["b"]["left"] is None
    assert got["c"] == {"room": "near", "left": 0, "holds": [], "lent": []}
    assert got["d"]["room"] == "unknown"
    assert got["e"]["left"] == 20 and set(got) == {"a", "b", "c", "d", "e"}
    assert room.for_assign([]) == {}


def test_for_assign_uses_the_later_row_of_a_laptop_and_tool_and_does_not_share_the_lists():
    got = room.for_assign([row("a", "claude", "room", 90, at="2026-12-08T10:00:00Z"),
                           row("a", "claude", "near", 0, at="2026-12-08T11:00:00Z"),
                           row("b", "claude", "room", 50)])
    assert got["a"]["room"] == "near"
    got["a"]["holds"].append("x")
    assert got["b"]["holds"] == []


# ---- the status line command ------------------------------------------------------------------

def test_statusline_writes_the_file_atomically_mode_600_and_returns_one_line(tmp_path):
    # statusline reads the real clock, so the reset times are counted from now, not from NOW
    real_now = datetime.now(timezone.utc)
    five_reset, week_reset = epoch(real_now + timedelta(hours=3)), epoch(real_now + timedelta(hours=70))
    body = {"session_id": "s", "cwd": "/secret/path", "rate_limits": {
        "five_hour": {"used_percentage": 23.5, "resets_at": five_reset},
        "seven_day": {"used_percentage": 41.2, "resets_at": week_reset}}, "model": {"id": "x"}}
    line = room.statusline(json.dumps(body), tmp_path)
    assert line == "All-Nighter room 58%" and "\n" not in line
    path = room.status_file(tmp_path)
    assert path.parent == tmp_path and stat.S_IMODE(path.stat().st_mode) == 0o600
    text = path.read_text()
    assert "secret" not in text and "session" not in text
    assert sorted(p.name for p in tmp_path.iterdir()) == [path.name]  # no temporary file left
    assert json.loads(text)["rate_limits"]["five_hour"] == {"used_percentage": 23.5, "resets_at": five_reset}
    again = room.read_claude(path, [], datetime.now(timezone.utc))
    assert (again["reading"], again["left"]) == ("room", 58)


def test_statusline_one_window_only_and_a_reset_one(tmp_path):
    body = {"rate_limits": {"seven_day": {"used_percentage": 12, "resets_at": epoch(datetime.now(timezone.utc) + timedelta(days=2))}}}
    assert room.statusline(json.dumps(body), tmp_path) == "All-Nighter room 88%"
    assert set(json.loads(room.status_file(tmp_path).read_text())["rate_limits"]) == {"seven_day"}


@pytest.mark.parametrize("text", ["", "{bad", "[]", "null", "{}", '{"rate_limits": null}', '{"rate_limits": {}}',
                                  '{"rate_limits": {"five_hour": {"used_percentage": "lots"}}}',
                                  '{"rate_limits": {"five_hour": {"used_percentage": true}}}'])
def test_statusline_bad_input_prints_the_line_without_numbers_and_writes_nothing(tmp_path, text):
    assert room.statusline(text, tmp_path) == "All-Nighter"
    assert list(tmp_path.iterdir()) == []


def test_statusline_never_raises_when_the_folder_is_missing(tmp_path):
    body = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 5, "resets_at": 1}}})
    assert room.statusline(body, tmp_path / "gone") == "All-Nighter"


# ---- the status line install ------------------------------------------------------------------

COMMIT = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def make_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (("init", "-q", "-b", "main"), (*COMMIT, "commit", "-q", "--allow-empty", "-m", "one")):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    return repo


@pytest.fixture
def setup(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)   # a laptop that sets it never has its real file read
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room")
    copy = tmp_path / "copy"
    copy.mkdir()
    return make_repo(tmp_path), home, copy


def shared(repo):
    return json.loads((repo / ".claude" / "settings.json").read_text())


def local(repo):
    return json.loads((repo / ".claude" / "settings.local.json").read_text())


def excluded(repo):
    return "/.claude/settings.local.json" in (Path(hooks.common_dir(repo)) / "info" / "exclude").read_text().splitlines()


def test_install_puts_our_status_line_in_the_local_file_only_never_the_committed_one(setup):
    repo, home, copy = setup
    hooks.install_shared(repo, copy, "p", "tell", False)
    line = local(repo)["statusLine"]
    assert line["type"] == "command" and line["command"] == hooks.statusline_command(copy.resolve())
    assert "-m gatekeeper.hooks statusline --copy" in line["command"] and ".relate-hook" not in line["command"]
    assert "statusLine" not in shared(repo)
    assert excluded(repo)
    assert ".claude/settings.local.json" not in subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=repo,
                                                               capture_output=True, text=True).stdout
    assert not (home / ".claude" / "settings.json").exists()


def test_install_leaves_a_gitignore_alone_and_adds_no_exclude_when_git_ignores_the_file(setup):
    repo, home, copy = setup
    (repo / ".gitignore").write_text(".claude/settings.local.json\n")
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert "statusLine" in local(repo) and not excluded(repo)
    assert (repo / ".gitignore").read_text() == ".claude/settings.local.json\n"


def test_install_keeps_the_local_files_other_settings(setup):
    repo, home, copy = setup
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.local.json").write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}))
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert local(repo)["permissions"] == {"allow": ["Bash(ls)"]} and "statusLine" in local(repo)
    hooks.uninstall_shared(repo)
    assert local(repo) == {"permissions": {"allow": ["Bash(ls)"]}}


def test_install_with_the_switch_off_adds_none_and_takes_ours_out(setup, monkeypatch):
    repo, home, copy = setup
    hooks.install_shared(repo, copy, "p", "tell", False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists() and not any("status line" in line for line in out)


def test_install_never_replaces_a_status_line_in_the_local_or_the_shared_project_file(setup):
    repo, home, copy = setup
    (repo / ".claude").mkdir()
    mine = {"type": "command", "command": "echo mine"}
    (repo / ".claude" / "settings.local.json").write_text(json.dumps({"statusLine": mine}))
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert local(repo)["statusLine"] == mine and sum("status line" in line for line in out) == 1
    hooks.uninstall_shared(repo)
    assert local(repo) == {"statusLine": mine}
    (repo / ".claude" / "settings.local.json").unlink()
    (repo / ".claude" / "settings.json").write_text(json.dumps({"statusLine": mine}))
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert shared(repo)["statusLine"] == mine and not (repo / ".claude" / "settings.local.json").exists()
    assert sum("status line" in line for line in out) == 1
    hooks.uninstall_shared(repo)
    assert shared(repo) == {"statusLine": mine}


def test_install_never_replaces_or_adds_over_the_persons_own_status_line(setup):
    repo, home, copy = setup
    (home / ".claude" / "settings.json").write_text(json.dumps({"statusLine": {"type": "command", "command": "echo hers"}}))
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists()
    assert sum("status line" in line for line in out) == 1
    (home / ".claude" / "settings.json").write_text("{not json")  # unreadable counts as having one
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists()
    (home / ".claude" / "settings.json").write_text(json.dumps({"theme": "dark"}))
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert "statusLine" in local(repo)


def test_install_removes_ours_when_the_persons_own_appears_later_and_an_older_committed_one_moves(setup):
    repo, home, copy = setup
    hooks.install_shared(repo, copy, "p", "tell", False)
    (home / ".claude" / "settings.json").write_text(json.dumps({"statusLine": {"command": "echo hers"}}))
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists()
    (home / ".claude" / "settings.json").unlink()
    (repo / ".claude" / "settings.json").write_text(json.dumps({"statusLine": {"type": "command", "command": hooks.SHARED_STATUSLINE_COMMAND}}))
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert "statusLine" not in shared(repo) and "statusLine" in local(repo)


def test_uninstall_removes_only_our_status_line_and_a_file_left_empty_goes(setup):
    repo, home, copy = setup
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert "statusLine" in local(repo)
    hooks.uninstall_shared(repo)
    assert not (repo / ".claude" / "settings.local.json").exists()


def test_the_installed_command_runs_the_kits_python_directly_and_writes_the_file(setup):
    repo, home, copy = setup
    (copy / "copy.toml").write_text('name = "x"\n')
    hooks.install_shared(repo, copy, "p", "tell", False)
    command = local(repo)["statusLine"]["command"]
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "DO_NOT_TRACK")}
    body = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 30, "resets_at": epoch(datetime.now(timezone.utc) + timedelta(hours=2))}}})
    done = subprocess.run(command, shell=True, input=body, capture_output=True, text=True, cwd=repo, env=env, timeout=60)
    assert done.stdout.strip() == "All-Nighter room 70%", done.stderr
    assert room.status_file(copy).exists()


def test_a_status_line_command_from_an_earlier_install_is_replaced_and_still_known_as_ours(setup):
    repo, home, copy = setup
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.local.json").write_text(json.dumps({"statusLine": {"type": "command", "command": hooks.SHARED_STATUSLINE_COMMAND}}))
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert local(repo)["statusLine"]["command"] == hooks.statusline_command(copy.resolve())


def git(repo, *args):
    return subprocess.run(["git", *COMMIT, *args], cwd=repo, check=True, capture_output=True, text=True)


def test_a_tracked_local_settings_file_gets_no_status_line_and_is_never_rewritten(setup, monkeypatch):
    repo, home, copy = setup
    (repo / ".claude").mkdir()
    path = repo / ".claude" / "settings.local.json"
    path.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}, indent=2) + "\n")
    git(repo, "add", ".claude/settings.local.json")
    git(repo, "commit", "-q", "-m", "team file")
    before = path.read_bytes()
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert path.read_bytes() == before and sum("status line" in line and "tracks" in line for line in out) == 1
    assert git(repo, "status", "--porcelain", ".claude/settings.local.json").stdout == ""
    # a tracked file that already holds ours (an install from before) is left as it is on switch-off and on uninstall
    path.write_text(json.dumps({"statusLine": {"type": "command", "command": hooks.statusline_command(copy)}}) + "\n")
    held = path.read_bytes()
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert path.read_bytes() == held and not any("status line" in line for line in out)
    hooks.uninstall_shared(repo)
    assert path.read_bytes() == held


def test_install_does_not_add_ours_when_claude_config_dir_holds_the_persons_own_status_line(setup, tmp_path, monkeypatch):
    repo, home, copy = setup
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text(json.dumps({"statusLine": {"type": "command", "command": "echo mine"}}))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists() and sum("status line" in line for line in out) == 1
    (cfg / "settings.json").write_text("{not json")  # unreadable counts as having one
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists()
    (cfg / "settings.json").write_text(json.dumps({"theme": "dark"}))
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert "statusLine" in local(repo)
    (cfg / "settings.json").write_text(json.dumps({"statusLine": {"command": "echo mine"}}))  # appears later: ours goes
    hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists()


@pytest.mark.parametrize("switch", ["room", ""])
def test_an_unreadable_local_settings_file_does_not_stop_install_switch_on_or_off(tmp_path, monkeypatch, switch):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("RELATE_SWITCHES_ON", switch)
    copy = tmp_path / "copy"
    copy.mkdir()
    repo = make_repo(tmp_path)
    (repo / ".claude").mkdir()
    path = repo / ".claude" / "settings.local.json"
    path.write_text("{}")
    path.chmod(0)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("this account can read a mode 0 file")
        out = hooks.install_shared(repo, copy, "p", "tell", False)
        assert (Path(hooks.common_dir(repo)) / "relate-kit.env").exists() and (repo / ".relate-hook").exists()
        assert any("status line" in line for line in out) == bool(switch)
        hooks.uninstall_shared(repo)
    finally:
        path.chmod(0o600)


def test_the_committed_launcher_text_is_the_one_on_build_carry_hook():
    from gatekeeper.launcher import LAUNCHER
    assert "statusline" not in LAUNCHER and "# with the hook's JSON on stdin. Committed with the project; the same file on every laptop." in LAUNCHER


def test_the_statusline_subcommand_does_nothing_with_the_switch_off(tmp_path):
    body = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 30, "resets_at": 0}}})
    env = {k: v for k, v in os.environ.items() if k != "RELATE_SWITCHES_ON"}
    env.update(PYTHONPATH=str(SRC), HOME=str(tmp_path))
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "statusline", "--copy", str(tmp_path)], input=body,
                          capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 0 and done.stdout == "" and list(tmp_path.iterdir()) == []
    env["RELATE_SWITCHES_ON"] = "room"
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "statusline", "--copy", str(tmp_path)], input=body,
                          capture_output=True, text=True, env=env, timeout=60)
    assert done.stdout.strip() == "All-Nighter room 70%" and room.status_file(tmp_path).exists()


def test_the_statusline_subcommand_never_fails_on_bad_input(tmp_path):
    done = subprocess.run([sys.executable, "-m", "gatekeeper.hooks", "statusline", "--copy", str(tmp_path)], input="{bad",
                          capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(SRC), "RELATE_SWITCHES_ON": "room"}, timeout=60)
    assert done.returncode == 0 and done.stdout.strip() == "All-Nighter" and list(tmp_path.iterdir()) == []


# ---- the status line on every `start` and `join`, hooks in place or not ---------------------------------------

def git_in(cwd, *args):
    return subprocess.run(["git", *COMMIT, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def test_a_start_run_adds_ours_when_room_is_turned_on_after_the_hooks_went_in_and_takes_it_out_again(setup, monkeypatch, capsys):
    import types
    from gatekeeper import start
    repo, home, copy = setup
    home_like = types.SimpleNamespace(copy=copy)
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")
    hooks.install_shared(repo, copy, "p", "tell", False)
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-q", "-m", "hooks")
    assert not (repo / ".claude" / "settings.local.json").exists()
    assert start.hooks_in_place(repo, copy, "p", "tell")          # everything else is in place
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room")
    capsys.readouterr()
    start.hooks_step(repo, home_like, {"codex_hooks": "no"}, "p", "tell")
    assert hooks.is_our_statusline(local(repo)["statusLine"])
    assert f"{repo.resolve()}: put our status line in .claude/settings.local.json" in capsys.readouterr().out
    start.hooks_step(repo, home_like, {"codex_hooks": "no"}, "p", "tell")
    assert capsys.readouterr().out.strip() == ""                    # a rerun changes nothing and says nothing
    monkeypatch.setenv("RELATE_SWITCHES_ON", "")
    start.hooks_step(repo, home_like, {"codex_hooks": "no"}, "p", "tell")
    assert not (repo / ".claude" / "settings.local.json").exists()
    assert "took our status line out of" in capsys.readouterr().out


def test_a_joiners_laptop_gets_the_status_line_though_the_committed_hook_files_are_there(setup, capsys):
    from gatekeeper import join as join_mod
    repo, home, copy = setup
    hooks.install_shared(repo, copy, "owner", "tell", False)
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-q", "-m", "hooks")
    clone = repo.parent / "clone"
    git_in(repo.parent, "clone", "-q", str(repo), str(clone))
    assert not (clone / ".claude" / "settings.local.json").exists()
    joiner = repo.parent / "joiner-copy"
    joiner.mkdir()
    capsys.readouterr()
    join_mod.join_hooks(clone, joiner, "jonathan", "tell")
    assert hooks.is_our_statusline(local(clone)["statusLine"])
    assert hooks.statusline_command(joiner.resolve()) == local(clone)["statusLine"]["command"]
    assert git_in(clone, "status", "--porcelain", "-uall").strip() == ""   # never committed


def test_the_sync_leaves_a_persons_own_status_line_and_says_why(setup):
    repo, home, copy = setup
    (home / ".claude" / "settings.json").write_text(json.dumps({"statusLine": {"type": "command", "command": "mine"}}))
    lines = hooks.statusline_sync(repo, copy)
    assert len(lines) == 1 and "has one" in lines[0]
    assert not (repo / ".claude" / "settings.local.json").exists()


def test_install_does_not_install_where_a_gitignore_line_overrides_our_exclude(setup):
    repo, home, copy = setup
    (repo / ".gitignore").write_text("!.claude/settings.local.json\n")
    out = hooks.install_shared(repo, copy, "p", "tell", False)
    assert not (repo / ".claude" / "settings.local.json").exists()
    assert any("would not ignore .claude/settings.local.json" in line for line in out)


def test_codex_reached_with_no_window_at_100_counts_only_the_fullest_window(tmp_path):
    at = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)
    codex_file(tmp_path, "a", [codex_event(at, (99.5, hours(2)), (40.0, hours(50)), rate_limit_reached_type="rate_limit_reached")])
    got = room.read_codex(tmp_path, NOW)
    assert (got["reading"], got["left"], got["resets_at"]) == ("near", 0, "2026-12-08T20:00:00Z")
    codex_file(tmp_path, "b", [codex_event(hours(-0.5), (99.5, hours(-0.1)), (40.0, hours(50)), rate_limit_reached_type="rate_limit_reached")],
               age_hours=0.5)
    got = room.read_codex(tmp_path, NOW)    # the fullest has reset: the other window decides, not "every window"
    assert (got["reading"], got["left"]) == ("room", 60)
