"""Room readings for each of this laptop's sign-ins (switches `room` and `work_list` both on, docs/work-list.md): `up`'s room tick
reads every sign-in in the laptop's signins file in its own folder and writes a `Room` linked from its `SignIn`, only when a
reading changes. The readers are stand-ins (no real `~/.claude` or `~/.codex` is read), the `up` is an `AlwaysOn` with its
real socket in this process, and nothing reaches a model."""

import threading

import pytest

from gatekeeper import hooks, keys, room, signins, sorting
from gatekeeper.always_on import AlwaysOn
from gatekeeper.copy import Copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.pagedata import ReadOnlyConnection
from test_changes import L, World
from test_research_notes import helper_slip_text

SIGNIN_ROOMS = ("MATCH (s:SignIn)-[:READ_ROOM]->(r:Room) RETURN s.id AS signin, s.label AS label, r.tool AS tool, "
                "r.reading AS reading, r.left AS left ORDER BY s.label, r.at, r.id")
EVERYTHING = "MATCH (n) RETURN n.id AS id, n.tool AS tool, n.label AS label, n.reading AS reading, n.left AS left"


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room,work_list")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))   # never the real ~/.claude or ~/.codex
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "home" / ".claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "home" / ".codex"))
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES + room.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


class Readers:
    """What each sign-in's folder reads as, and what the readers were asked."""

    def __init__(self, monkeypatch):
        self.claude = {}      # transcripts folder (or "status") -> (reading, left)
        self.codex = {}       # folder -> (reading, left)
        self.asked_claude, self.asked_codex = [], []
        monkeypatch.setattr(room, "read_codex", self._codex)
        monkeypatch.setattr(room, "read_claude", self._claude)
        monkeypatch.setattr(AlwaysOn, "_room_transcripts", lambda s, config_dir=None: [f"{config_dir}/projects/x"] if config_dir else [])

    def _codex(self, folder, now):
        self.asked_codex.append(str(folder))
        reading, left = self.codex.get(str(folder), ("unknown", None))
        return {"tool": "codex", "reading": reading, "left": left, "at": "2026-12-09T17:00:00Z", "resets_at": None}

    def _claude(self, status, dirs, now):
        self.asked_claude.append((str(status), list(dirs)))
        reading, left = self.claude.get(dirs[0].split("/projects")[0] if dirs else "none", ("unknown", None))
        return {"tool": "claude", "reading": reading, "left": left, "at": "2026-12-09T17:00:00Z", "resets_at": None}


@pytest.fixture
def readers(monkeypatch):
    return Readers(monkeypatch)


def tick(world, rounds=1):
    """A running `up` on the laptop's copy (its real socket), `rounds` ticks of the room, and it stopped."""
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    on = AlwaysOn(gk, world.shared, L, 3600)
    monkeypatch_every = room.EVERY_SECONDS
    room.EVERY_SECONDS = 3600   # the loop thread makes no tick of its own during the test
    try:
        on.start()
        for _ in range(rounds):
            on.room_tick()
    finally:
        room.EVERY_SECONDS = monkeypatch_every
        on.stop()
    return on


def graph(world, statement):
    conn = ReadOnlyConnection(world.laptop / "graph")
    try:
        return sorting.run(conn, statement, {})
    finally:
        conn.close()


def sign_ins(world, tmp_path, claude=("personal", "school"), codex=("work",)):
    folders = {}
    for label in claude:
        folders[("claude", label)] = tmp_path / f"claude-{label}"
    for label in codex:
        folders[("codex", label)] = tmp_path / f"codex-{label}"
    for (tool, label), folder in folders.items():
        folder.mkdir()
        signins.add(world.laptop.parent, tool, label, str(folder))
    return folders


def test_each_sign_in_is_read_in_its_own_folder_and_written_once_until_it_changes(world, readers, tmp_path):
    folders = sign_ins(world, tmp_path)
    personal, school, work = (str(folders[k]) for k in (("claude", "personal"), ("claude", "school"), ("codex", "work")))
    readers.claude.update({personal: ("room", 70), school: ("near", 4)})
    readers.codex[work] = ("room", 55)
    tick(world)
    assert work in readers.asked_codex
    rows = graph(world, SIGNIN_ROOMS)
    assert [(r["label"], r["tool"], r["reading"], r["left"]) for r in rows] == [
        ("personal", "claude", "room", "70"), ("school", "claude", "near", "0"), ("work", "codex", "room", "50")]
    assert {r["signin"] for r in rows} == {signins.signin_id("laptop", t, label) for t, label in
                                           (("claude", "personal"), ("claude", "school"), ("codex", "work"))}
    tick(world, rounds=2)   # a restart and two more looks: nothing changed, so nothing is written
    assert len(graph(world, SIGNIN_ROOMS)) == 3
    readers.claude[personal] = ("room", 40)
    tick(world)
    assert [(r["label"], r["left"]) for r in graph(world, SIGNIN_ROOMS) if r["label"] == "personal"] == [("personal", "40"), ("personal", "70")] \
        or sorted(r["left"] for r in graph(world, SIGNIN_ROOMS) if r["label"] == "personal") == ["40", "70"]


def test_with_several_claude_sign_ins_none_reads_the_shared_status_file_and_each_reads_its_own_transcripts(world, readers, tmp_path):
    folders = sign_ins(world, tmp_path, codex=())
    tick(world)
    seen = dict((dirs[0].split("/projects")[0], status) for status, dirs in readers.asked_claude if dirs)
    assert set(seen) == {str(folders[("claude", "personal")]), str(folders[("claude", "school")])}
    status_file = str(room.status_file(world.laptop))
    assert status_file not in seen.values()   # the file one status line wrote cannot tell the sign-ins apart
    assert all(not v.startswith(str(world.laptop)) for v in seen.values())


def test_with_one_claude_sign_in_the_status_file_is_read(world, readers, tmp_path):
    folders = sign_ins(world, tmp_path, claude=("personal",), codex=())
    tick(world)
    assert (str(room.status_file(world.laptop)), [f"{folders[('claude', 'personal')]}/projects/x"]) in readers.asked_claude


def test_the_transcript_folders_come_from_the_sign_ins_own_projects_folder(world, tmp_path):
    folder = tmp_path / "claude-school"
    project = tmp_path / "proj"
    project.mkdir()
    name = "".join(c if c.isalnum() else "-" for c in str(project))
    (folder / "projects" / name).mkdir(parents=True)
    (tmp_path / "home" / ".claude" / "projects" / name).mkdir(parents=True)
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        on = AlwaysOn(gk, world.shared, L, 3600, project=project)
        assert on._room_transcripts(str(folder)) == [str(folder / "projects" / name)]
        assert on._room_transcripts() == [str(tmp_path / "home" / ".claude" / "projects" / name)]   # no folder given: as before
    finally:
        gk.close()


def test_no_path_token_or_key_reaches_the_plan(world, readers, tmp_path):
    folders = sign_ins(world, tmp_path)
    readers.claude[str(folders[("claude", "personal")])] = ("room", 70)
    tick(world)
    text = repr(graph(world, EVERYTHING))
    assert str(tmp_path) not in text and "claude-personal" not in text and ".claude" not in text


def test_with_work_list_off_only_the_laptops_own_readings_are_made(work_list_off, world, readers, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room")
    sign_ins(world, tmp_path)
    tick(world)
    assert graph(world, "MATCH (s:SignIn) RETURN s.id AS id") == []
    assert readers.asked_codex and not any(dirs and "claude-" in dirs[0] for _, dirs in readers.asked_claude)
    assert {r["tool"] for r in graph(world, "MATCH (r:Room) RETURN r.tool AS tool")} == {"claude", "codex"}


def test_with_room_off_the_room_thread_is_not_made_even_with_work_list_on(world, readers, tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")
    sign_ins(world, tmp_path)
    gk = Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    try:
        on = AlwaysOn(gk, world.shared, L, 3600)
        on._ensure_room_thread()
        assert on._room_thread is None and readers.asked_codex == [] and readers.asked_claude == []
    finally:
        gk.close()


def test_a_slip_without_the_sign_in_lines_writes_no_sign_in_reading_and_says_so_once(tmp_path, monkeypatch, readers, capsys):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "room,work_list")
    w = World(tmp_path)
    try:
        data = helper_slip_text(L, "laptop", w.helper_keys[L][1], room.SLIP_LINES)   # the room's lines, not the work list's
        install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
        sign_ins(w, tmp_path)
        tick(w, rounds=2)
        assert graph(w, "MATCH (s:SignIn) RETURN s.id AS id") == []
        said = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("room:")]
        assert said.count("room: " + room.NO_SLIP) == 1
    finally:
        w.close_all()


def test_a_broken_signins_file_is_one_line_and_never_raises(world, readers, capsys):
    (world.laptop.parent / signins.FILE_NAME).write_text("not json")
    tick(world, rounds=2)
    said = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("room: the sign-ins could not be read")]
    assert len(said) == 1
    assert {r["tool"] for r in graph(world, "MATCH (r:Room) RETURN r.tool AS tool")} == {"claude", "codex"}   # the laptop's own readings went on
