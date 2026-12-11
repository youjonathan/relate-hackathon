"""A fresh helper for the next part (`gatekeeper.freshhelper`, switch `fresh_helper`): the two settings, the count of parts
an Agent carries, the fullness reading the status line writes, `tired` and `last_report`. Real copies and a real `up`,
stand-in records and stand-in status line input only: no helper process, no model, no real `claude`.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import os
import stat
from datetime import datetime, timedelta, timezone

import pytest

from gatekeeper import freshhelper, giveback, handout, hooks, keys, room, sorting
from gatekeeper.copy import Copy, install_slip
from gatekeeper.pagedata import PageData, ReadOnlyConnection
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, World
from test_overnight_takenext import CAL, order, two_with_five
from test_research_notes import helper_slip_text
from test_work_list_handout import A_SCHOOL, A_PERSONAL, ok, agent

COPY_NAME = "laptop"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "fresh_helper,work_list")


@pytest.fixture
def world(tmp_path):
    """A laptop and a cloud copy whose helpers may record everything the hooks list, the give-back lines included."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, "cloud-helper", "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def conn_of(root):
    return ReadOnlyConnection(root / "graph")


def work(up, agent_id, part, n):
    wid = f"work-laptop-{n:016x}"
    ok(up.submit({"action": "add_item", "kind": "Work", "item_id": wid, "fields": {"title": "w"}}))
    ok(up.submit({"action": "add_link", "link": "SERVES", "from_id": wid, "to_id": part}))
    ok(up.submit({"action": "add_link", "link": "TOOK", "from_id": agent_id, "to_id": wid}))


def status_input(**window):
    return json.dumps({"session_id": "s-1", "model": {"id": "m"}, "context_window": window})


def put_reading(copy, agent_id, percent, at=None):
    path = freshhelper.context_file(copy, agent_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    at = at or datetime.now(timezone.utc)
    path.write_text(json.dumps({"at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "used_percent": percent}))


# ---- the settings -------------------------------------------------------------------------------

def test_the_settings_default_with_no_file(tmp_path):
    assert freshhelper.settings(tmp_path) == {"parts": 3, "percent": 60}
    assert (freshhelper.PARTS, freshhelper.PERCENT, freshhelper.SETTINGS_FILE) == (3, 60, "fresh-helper.json")


@pytest.mark.parametrize("text", ["not json", "[1, 2]", '{"parts": "4", "percent": 60.5}', '{"parts": 0, "percent": 5}',
                                  '{"parts": 21, "percent": 96}', '{"parts": true, "percent": true}'])
def test_a_bad_file_or_value_gives_the_default_and_never_raises(tmp_path, text):
    (tmp_path / "fresh-helper.json").write_text(text)
    assert freshhelper.settings(tmp_path) == {"parts": 3, "percent": 60}


def test_one_bad_value_does_not_spoil_the_other(tmp_path):
    (tmp_path / "fresh-helper.json").write_text('{"parts": 99, "percent": 40}')
    assert freshhelper.settings(tmp_path) == {"parts": 3, "percent": 40}


def test_set_writes_atomically_with_mode_600_and_changes_only_what_it_is_given(tmp_path):
    assert freshhelper.set_settings(tmp_path, parts=5) == {"parts": 5, "percent": 60}
    assert freshhelper.set_settings(tmp_path, percent=80) == {"parts": 5, "percent": 80}
    assert freshhelper.settings(tmp_path) == {"parts": 5, "percent": 80}
    assert stat.S_IMODE(os.stat(tmp_path / "fresh-helper.json").st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == ["fresh-helper.json"]


@pytest.mark.parametrize("kw", [{"parts": 0}, {"parts": 21}, {"parts": 2.5}, {"percent": 9}, {"percent": 96}, {"parts": True}])
def test_set_refuses_a_bad_value_in_one_plain_line_and_writes_nothing(tmp_path, kw):
    with pytest.raises(freshhelper.FreshHelperError) as e:
        freshhelper.set_settings(tmp_path, **kw)
    assert "\n" not in str(e.value) and str(e.value) in (freshhelper.BAD_PARTS, freshhelper.BAD_PERCENT)
    assert not (tmp_path / "fresh-helper.json").exists()


def test_the_command_sets_and_shows(tmp_path, capsys):
    assert freshhelper.main(["set", "--home", str(tmp_path), "--parts", "4"]) == 0
    assert freshhelper.main(["show", "--home", str(tmp_path)]) == 0
    assert capsys.readouterr().out.split() == ["parts", "4", "percent", "60", "parts", "4", "percent", "60"]
    assert freshhelper.main(["set", "--home", str(tmp_path), "--percent", "5"]) == 1
    assert freshhelper.settings(tmp_path)["percent"] == 60


# ---- the fullness reading -----------------------------------------------------------------------

def test_fullness_is_none_with_no_file_a_bad_file_or_an_old_one(tmp_path):
    assert freshhelper.fullness(tmp_path, "agent-x") is None
    path = freshhelper.context_file(tmp_path, "agent-x")
    path.parent.mkdir()
    path.write_text("nope")
    assert freshhelper.fullness(tmp_path, "agent-x") is None
    put_reading(tmp_path, "agent-x", 70, at=datetime.now(timezone.utc) - timedelta(hours=13))
    assert freshhelper.fullness(tmp_path, "agent-x") is None
    put_reading(tmp_path, "agent-x", 70, at=datetime.now(timezone.utc) - timedelta(hours=11))
    assert freshhelper.fullness(tmp_path, "agent-x") == 70


def test_a_named_pipe_in_place_of_a_helper_owned_file_is_not_read_and_does_not_hang(tmp_path):
    """The context file and the settings file are the helper's own: `read_json_file` looks before it opens, so a pipe
    nobody writes to returns at once (a plain read would wait for a writer forever)."""
    path = freshhelper.context_file(tmp_path, "agent-x")
    path.parent.mkdir()
    os.mkfifo(path)
    os.mkfifo(tmp_path / freshhelper.SETTINGS_FILE)
    assert freshhelper.fullness(tmp_path, "agent-x") is None
    assert freshhelper.settings(tmp_path) == {"parts": 3, "percent": 60}
    link = freshhelper.context_file(tmp_path, "agent-y")
    put_reading(tmp_path, "agent-z", 70)
    os.symlink(freshhelper.context_file(tmp_path, "agent-z"), link)
    assert freshhelper.fullness(tmp_path, "agent-y") is None   # a link is not followed


def test_the_context_file_is_in_the_copys_context_folder(tmp_path):
    assert freshhelper.context_file(tmp_path, "agent-x") == tmp_path / "context" / "agent-x.json"


# ---- carried, tired, last_report ----------------------------------------------------------------

def two_agents(world, ups):
    up, _ = two_with_five(world, ups)
    agent(up, A_SCHOOL, "emma-claude")
    agent(up, A_PERSONAL, "emma-second")
    ids = order(world.laptop)
    return up, ids


def test_carried_counts_distinct_parts_of_one_agent(world, ups):
    up, ids = two_agents(world, ups)
    work(up, A_SCHOOL, ids[0], 1)
    work(up, A_SCHOOL, ids[0], 2)   # a second Work on the same part is still one part
    work(up, A_SCHOOL, ids[1], 3)
    work(up, A_PERSONAL, ids[2], 4)
    conn = conn_of(world.laptop)
    try:
        assert freshhelper.carried(conn, A_SCHOOL) == 2 and freshhelper.carried(conn, A_PERSONAL) == 1
        assert freshhelper.carried(conn, "agent-laptop-ffffffffffffffff") == 0
        assert freshhelper.carried(lambda s, p: sorting.run(conn, s, p), A_SCHOOL) == 2
    finally:
        conn.close()
    data = PageData(world.laptop)
    try:
        assert freshhelper.carried_all(data) == {A_SCHOOL: 2, A_PERSONAL: 1}
        assert freshhelper.carried(data, A_SCHOOL) == 2
    finally:
        data.close()


def test_carried_all_and_tired_all_read_every_agent_in_one_query(world, ups, on):
    up, ids = two_agents(world, ups)
    for i in range(3):
        work(up, A_SCHOOL, ids[i], i + 1)
    work(up, A_PERSONAL, ids[3], 4)
    conn = conn_of(world.laptop)
    try:
        assert freshhelper.carried_all(conn) == {A_SCHOOL: 3, A_PERSONAL: 1}
        got = freshhelper.tired_all(conn, world.laptop, [A_SCHOOL, A_PERSONAL])
        assert got[A_SCHOOL]["why"] == "parts" and got[A_PERSONAL] is None
        assert got[A_SCHOOL] == freshhelper.tired(conn, world.laptop, A_SCHOOL)
    finally:
        conn.close()


def carry(world, ups, n):
    up, ids = two_agents(world, ups)
    for i in range(n):
        work(up, A_SCHOOL, ids[i], i + 1)
    return up, ids


def tired(world, agent_id=A_SCHOOL):
    conn = conn_of(world.laptop)
    try:
        return freshhelper.tired(conn, world.laptop, agent_id)
    finally:
        conn.close()


def test_a_switched_off_helper_is_never_tired(world, ups, fresh_helper_off):
    carry(world, ups, 3)
    assert tired(world) is None


def test_three_parts_is_tired_whatever_the_fullness(world, ups, on):
    carry(world, ups, 3)
    assert tired(world) == {"why": "parts", "parts": 3, "percent": None, "count_only": True}
    put_reading(world.laptop, A_SCHOOL, 90)
    assert tired(world) == {"why": "parts", "parts": 3, "percent": 90, "count_only": False}


def test_two_parts_and_fullness_61_is_tired_but_60_is_not(world, ups, on):
    carry(world, ups, 2)
    put_reading(world.laptop, A_SCHOOL, 60)
    assert tired(world) is None
    put_reading(world.laptop, A_SCHOOL, 61)
    assert tired(world) == {"why": "full", "parts": 2, "percent": 61, "count_only": False}


def test_with_no_reading_only_the_count_counts(world, ups, on):
    carry(world, ups, 2)
    assert tired(world) is None
    assert tired(world, A_PERSONAL) is None


def test_the_settings_in_the_kit_home_are_used(world, ups, on):
    carry(world, ups, 2)
    freshhelper.set_settings(world.laptop.parent, parts=2)
    assert tired(world)["why"] == "parts"
    freshhelper.set_settings(world.laptop.parent, parts=20, percent=30)
    put_reading(world.laptop, A_SCHOOL, 31)
    assert tired(world)["why"] == "full"


def test_last_report_is_the_newest_give_back_of_the_agent(world, ups, on):
    up, ids = two_agents(world, ups)
    conn = conn_of(world.laptop)
    try:
        assert freshhelper.last_report(conn, A_SCHOOL) is None
    finally:
        conn.close()
    handout.record(world.laptop, CAL, "laptop", "chosen")
    giveback.record(world.laptop, part=CAL, reason="near", note=giveback.note_path(CAL), branch="overnight/r1/01-cal",
                    commit="abc1234", tests="3 passed", by="helper", agent=A_SCHOOL)
    conn = conn_of(world.laptop)
    try:
        assert freshhelper.last_report(conn, A_SCHOOL) == {"part": CAL, "path": giveback.note_path(CAL),
                                                           "branch": "overnight/r1/01-cal"}
        assert freshhelper.last_report(conn, A_PERSONAL) is None
    finally:
        conn.close()


# ---- the status line writes the reading ---------------------------------------------------------

@pytest.fixture
def copy(tmp_path, monkeypatch):
    root = tmp_path / "copy"
    root.mkdir()
    (root / "copy.toml").write_text(f'name = "{COPY_NAME}"\n')
    monkeypatch.setenv("RELATE_SWITCHES_ON", "fresh_helper")
    return root


def reading(root):
    return json.loads(freshhelper.context_file(root, hooks.agent_item_id(COPY_NAME, "s-1")).read_text())


def test_the_status_line_writes_used_percentage(copy):
    line = room.statusline(status_input(used_percentage=42.7), copy)
    assert line  # no limits: just the product's name, as before
    got = reading(copy)
    assert set(got) == {"at", "used_percent"} and got["used_percent"] == 42
    assert freshhelper.fullness(copy, hooks.agent_item_id(COPY_NAME, "s-1")) == 42
    assert stat.S_IMODE(os.stat(copy / "context").st_mode) == 0o700
    assert stat.S_IMODE(os.stat(freshhelper.context_file(copy, hooks.agent_item_id(COPY_NAME, "s-1"))).st_mode) == 0o600
    assert not room.status_file(copy).exists()   # no limits, so the limits file is not written


def test_the_status_line_works_it_out_from_the_tokens_when_there_is_no_percentage(copy):
    room.statusline(status_input(context_window_size=200000, current_usage={
        "input_tokens": 20000, "cache_creation_input_tokens": 30000, "cache_read_input_tokens": 50000, "output_tokens": 9}), copy)
    assert reading(copy)["used_percent"] == 50


def test_the_status_line_writes_nothing_without_either_number(copy):
    room.statusline(status_input(context_window_size=200000), copy)
    room.statusline(json.dumps({"session_id": "s-1"}), copy)
    room.statusline("not json", copy)
    assert not (copy / "context").exists()


def test_the_reading_and_the_limits_are_both_written_when_limits_are_there(copy):
    both = json.dumps({"session_id": "s-1", "context_window": {"used_percentage": 12},
                       "rate_limits": {"five_hour": {"used_percentage": 30, "resets_at": 1900000000}}})
    line = room.statusline(both, copy)
    assert line.endswith("70%")
    assert reading(copy)["used_percent"] == 12
    assert json.loads(room.status_file(copy).read_text())["rate_limits"]["five_hour"]["used_percentage"] == 30
    assert "session" not in room.status_file(copy).read_text()


def test_the_status_line_writes_no_reading_with_the_switch_off(copy, fresh_helper_off):
    room.statusline(status_input(used_percentage=42), copy)
    assert not (copy / "context").exists()


def test_the_status_line_id_is_the_one_the_hooks_make(tmp_path):
    for session in ("s-1", "a longer session id", "ünï"):
        assert freshhelper.agent_id_of("laptop", session) == hooks.agent_item_id("laptop", session)
    assert freshhelper.agent_id_of("ana-2", "s") == hooks.agent_item_id("ana-2", "s")


def test_the_status_line_does_not_import_hooks_and_its_answer_and_limits_file_are_the_same_with_the_switch_on(tmp_path, monkeypatch, fresh_helper_off):
    both = json.dumps({"session_id": "s-1", "context_window": {"used_percentage": 12},
                       "rate_limits": {"five_hour": {"used_percentage": 30, "resets_at": 1900000000},
                                       "seven_day": {"used_percentage": 10, "resets_at": 1900000000}}})
    answers, files = {}, {}
    for label, names in (("off", "room"), ("on", "room,fresh_helper")):
        root = tmp_path / label
        root.mkdir()
        (root / "copy.toml").write_text(f'name = "{COPY_NAME}"\n')
        monkeypatch.setenv("RELATE_SWITCHES_ON", names)
        answers[label] = room.statusline(both, root)
        data = json.loads(room.status_file(root).read_text())
        data.pop("at")
        files[label] = data
    assert answers["on"] == answers["off"] and files["on"] == files["off"]
    assert not (tmp_path / "off" / "context").exists() and (tmp_path / "on" / "context").is_dir()


def test_the_status_line_with_the_switch_on_never_imports_hooks(tmp_path):
    import subprocess
    import sys
    root = tmp_path / "copy"
    root.mkdir()
    (root / "copy.toml").write_text(f'name = "{COPY_NAME}"\n')
    code = ("import sys, json\nfrom gatekeeper import room\n"
            f"room.statusline(json.dumps({{'session_id': 's', 'context_window': {{'used_percentage': 5}}}}), {str(root)!r})\n"
            "print('gatekeeper.hooks' in sys.modules)")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                          env={**ENV, "RELATE_SWITCHES_ON": "fresh_helper"})
    assert done.stdout.strip() == "False", done.stderr


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "1e999", "-1", "101", "-Infinity"])
def test_a_fullness_that_is_not_a_number_from_0_to_100_is_no_reading(tmp_path, raw):
    """Root cause: `int(used)` raised on NaN and 1e999, which json accepts."""
    path = freshhelper.context_file(tmp_path, "agent-x")
    path.parent.mkdir()
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path.write_text('{"at": "%s", "used_percent": %s}' % (at, raw))
    assert freshhelper.fullness(tmp_path, "agent-x") is None


def test_carried_all_is_none_when_it_cannot_be_read():
    assert freshhelper.carried_all(object()) is None
