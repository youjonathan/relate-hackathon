"""Saved sessions: save, play, pace, reset, and the saved example (docs/replay.md)."""

import base64
import importlib.util
import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest

from gatekeeper import cli, session, sorting, trycmd
from gatekeeper.copy import Copy
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.session import SessionError, parse_pace, play, reset, save

REPO = Path(__file__).resolve().parent.parent
EXAMPLE = REPO / "demo" / "sessions" / "example"
D = datetime(2026, 11, 28, 11, 0, 0)


def _load_maker():
    spec = importlib.util.spec_from_file_location("make_example", REPO / "demo" / "sessions" / "make_example.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


maker = _load_maker()


def tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The example made again from nothing, with its three live copies still on disk."""
    work = tmp_path_factory.mktemp("made")
    target = work / "saved"
    maker.build(work / "live", target)
    return work, target


# ---- the saved example ------------------------------------------------------------------

def test_the_saved_example_is_what_make_example_makes(made):
    work, target = made
    assert tree(target) == tree(EXAMPLE)


def test_two_makes_give_the_same_records(made, tmp_path):
    again = tmp_path / "again"
    (tmp_path / "w").mkdir()
    maker.build(tmp_path / "w", again)
    assert tree(again) == tree(made[1])


def test_the_saved_example_holds_no_private_key():
    secrets = maker.private_material()
    forms = []
    for raw in secrets:
        forms += [raw, base64.b64encode(raw), base64.urlsafe_b64encode(raw), base64.urlsafe_b64encode(raw).rstrip(b"="),
                  raw.hex().encode()]
    files = [p for p in EXAMPLE.rglob("*") if p.is_file()]
    assert len(files) > 10
    for path in files:
        data = path.read_bytes()
        assert path.suffix != ".key", path
        assert b"PRIVATE" not in data and b"relate-encrypted-key" not in data, path
        for form in forms:
            assert form not in data, path
    assert not any(p.name == "keys" for p in EXAMPLE.rglob("*"))
    toml = (EXAMPLE / "session.toml").read_text()
    assert "software" in toml and "made for the example" in toml


def test_the_example_holds_three_copies_one_per_laptop():
    s = session.load_session(EXAMPLE)
    assert s.name == "example" and s.copies == ("jonathan", "matthew", "emma")
    for c in s.copies:
        recs = [json.loads(l) for l in (EXAMPLE / "records" / f"{c}.jsonl").read_text().splitlines()]
        assert recs and {r["copy"] for r in recs} == {c}
        assert {r["helper"] for r in recs} <= {f"{c}-helper", "jonathan"}
        assert [r["seq"] for r in recs] == list(range(1, len(recs) + 1))
    jonathan = [json.loads(l) for l in (EXAMPLE / "records" / "jonathan.jsonl").read_text().splitlines()]
    assert [r["helper"] for r in jonathan if r["action"]["action"] == "change_of_mind"] == ["jonathan", "jonathan"]


def play_lines(folder, root, **kw):
    lines = []
    summary = play(folder, root, out=lines.append, **kw)
    return summary, lines


def test_play_takes_every_saved_record(tmp_path):
    summary, lines = play_lines(EXAMPLE, tmp_path / "root")
    assert summary.total == len(lines) == 321 and summary.ok
    assert summary.count("received") == 321
    assert summary.lines()[0].startswith("Played 321 of 321 saved records into jonathan-replay: 321 accepted, 0 refused, 0 stopped")
    assert lines[0].startswith("10:58:00  jonathan") and "confirms the event" in lines[0]  # the event is confirmed first
    assert lines[1].startswith("10:58:20  jonathan") and "talk box" in lines[1]  # then the two Notes edits, written by the talk box's Agent
    plan = next(l for l in lines if "changes the plan" in l)
    assert plan.startswith("11:00:00  jonathan") and "version-jonathan-1" not in plan
    assert [l[:8] for l in lines] == sorted(l[:8] for l in lines)


def answers_of(graph):
    import relate
    conn = relate.connect(str(graph), read_only=True)
    try:
        res = sorting.sort_version(conn, "version-jonathan-2")
    finally:
        conn.close()
    return {a["name"]: (a["answer"], a["heard"]) for a in res["agents"]}


def test_the_played_copy_sorts_as_the_scripted_example_does(tmp_path):
    import relate
    from gatekeeper import team_example as ex
    summary, _ = play_lines(EXAMPLE, tmp_path / "root")
    conn = relate.connect(str(tmp_path / "ref"))
    try:
        ex.write_example(conn)
        ref = sorting.sort_version(conn, ex.VERSION_2)
    finally:
        conn.close()
    # the scripted example never has matthew-codex-1 hear; the saved example has it hear at 11:08:00
    expected = {a["name"]: (a["answer"], a["heard"] or a["name"] == "matthew-codex-1") for a in ref["agents"]}
    assert answers_of(summary.path / "graph") == expected


def test_two_plays_agree_step_for_step(tmp_path):
    s1, lines1 = play_lines(EXAMPLE, tmp_path / "a")
    s2, lines2 = play_lines(EXAMPLE, tmp_path / "b")
    assert lines1 == lines2
    assert s1.counts == s2.counts and s1.lines() == s2.lines()
    assert cli.main(["compare", str(s1.path), str(s2.path)]) == 0
    assert trycmd.run([]) == trycmd.run([])
    # the entries each copy logged agree too, record for record
    def logged(path):
        return [(e["kind"], e["record"]["copy"], e["record"]["seq"]) for e in
                (json.loads(l) for l in (path / "changes.jsonl").read_text().splitlines())]
    assert logged(s1.path) == logged(s2.path) and len(logged(s1.path)) == 321


def test_a_played_copy_can_be_opened_by_a_gatekeeper_again(tmp_path):
    s, _ = play_lines(EXAMPLE, tmp_path / "a")
    gk = Gatekeeper.open(s.path)
    try:
        assert gk.positions() == {"jonathan": 149, "emma": 99, "matthew": 73}
    finally:
        gk.close()


# ---- a changed byte --------------------------------------------------------------------

def tampered_copy(tmp_path, mutate, index=0):
    dest = tmp_path / "tampered"
    shutil.copytree(EXAMPLE, dest)
    path = dest / "records" / "matthew.jsonl"
    lines = path.read_text().splitlines()
    lines[index] = mutate(lines[index])
    path.write_text("\n".join(lines) + "\n")
    return dest


def test_a_changed_byte_stops_that_record_and_the_summary_says_so(tmp_path):
    dest = tampered_copy(tmp_path, lambda l: l.replace("matthew-codex-1", "matthew-codeX-1", 1))
    assert "matthew-codeX-1" in (dest / "records" / "matthew.jsonl").read_text()
    summary, lines = play_lines(dest, tmp_path / "root")
    assert not summary.ok and summary.count("stopped") >= 1
    first = next(l for l in lines if "stopped" in l)
    assert "bad signature" in first and " matthew " in first
    text = "\n".join(summary.lines())
    assert "stopped" in text and "was not taken" in text and "Not every record was taken" in text
    assert summary.count("received") < 321
    # nothing of the changed line reached the graph; the other copies' records still arrived
    # (a record whose writer had read the changed one waits for it: it is not refused)
    assert (summary.count("received") + summary.count("stopped") + summary.count("refused")
            + summary.count("waiting")) == 321


def test_the_command_exits_1_when_a_record_is_not_taken(tmp_path, capsys):
    dest = tampered_copy(tmp_path, lambda l: l.replace("matthew-codex-1", "matthew-codeX-1", 1))
    assert session.main(["play", str(dest), "--into", str(tmp_path / "root")]) == 1
    assert "stopped" in capsys.readouterr().out
    assert session.main(["play", str(EXAMPLE), "--into", str(tmp_path / "root2")]) == 0


def test_a_line_that_is_not_json_is_stopped(tmp_path):
    dest = tampered_copy(tmp_path, lambda l: "{not json")
    summary, lines = play_lines(dest, tmp_path / "root")
    assert summary.count("stopped") >= 1 and any("unreadable line" in l for l in lines)


# ---- pace ------------------------------------------------------------------------------

def t(hms):
    h, m, s = (int(x) for x in hms.split(":"))
    return D.replace(hour=h, minute=m, second=s)


def test_pace_forms():
    assert parse_pace("instant").wall(t("11:00:00"), t("11:05:00")) == 0
    assert parse_pace("20").wall(t("11:00:00"), t("11:02:00")) == pytest.approx(6.0)
    assert parse_pace("20x").wall(t("11:00:00"), t("11:02:00")) == pytest.approx(6.0)
    assert parse_pace("1").wall(t("11:00:00"), t("11:00:30")) == pytest.approx(30.0)
    p = parse_pace("20x until 11:01:30, 1x until 11:01:40, 20x")
    assert p.wall(t("11:00:00"), t("11:02:00")) == pytest.approx(90 / 20 + 10 + 20 / 20)
    assert p.wall(t("11:01:35"), t("11:01:36")) == pytest.approx(1.0)  # inside the 1x stretch
    assert p.wall(t("11:01:39"), t("11:01:45")) == pytest.approx(1 + 5 / 20)  # across a boundary
    assert p.wall(t("11:02:00"), t("11:01:00")) == 0
    assert parse_pace("instant until 11:01:00, 1x").wall(t("11:00:00"), t("11:01:10")) == pytest.approx(10.0)
    assert parse_pace("5x until 2026-11-28T11:01:00Z, 1x").wall(t("11:00:00"), t("11:02:00")) == pytest.approx(12 + 60)


@pytest.mark.parametrize("spec", ["", "fast", "0", "-3", "20x until", "20x until noon, 1x", "20x until 11:02:00, 1x until 11:01:00, 5x",
                                  "20x until 11:01:00", "20x, 1x", "20x until 11:01:00,", "1e9"])
def test_bad_paces_are_refused(spec):
    with pytest.raises(SessionError):
        parse_pace(spec)


def test_play_keeps_to_its_pace_on_a_fake_clock(tmp_path):
    spec = "20x until 11:01:30, 1x until 11:01:40, 20x"
    pace = parse_pace(spec)
    now = [0.0]
    stamps = []

    def sleep(seconds):
        assert seconds > 0
        now[0] += seconds

    summary = play(EXAMPLE, tmp_path / "root", pace=spec, sleep=sleep, clock=lambda: now[0],
                   out=lambda line: stamps.append((now[0], line[:8])))
    assert summary.ok
    first = t("10:58:00")  # the event, signed first, is the first record
    for at, stamp in stamps:
        assert at == pytest.approx(pace.wall(first, t(stamp)), abs=1e-6)
    assert now[0] == pytest.approx(102.5)  # 210/20 + 10 + 1640/20 = 10.5 + 10 + 82 (the last record is at 11:29:00)


@pytest.mark.realtime  # measures the real clock: run with `pytest -m realtime`
def test_play_keeps_to_its_pace_in_real_time(tmp_path):
    spec = "200x until 11:01:00, 100x until 11:02:00, 2000x"
    expected = 60 / 200 + 60 / 100 + 360 / 2000
    start = time.monotonic()
    summary = play(EXAMPLE, tmp_path / "root", pace=spec)
    elapsed = time.monotonic() - start
    assert summary.ok
    assert expected - 0.02 <= elapsed <= expected + 2.5, (elapsed, expected)  # the fake-clock test is exact; this one allows a busy machine


def test_instant_does_not_wait(tmp_path):
    slept = []
    play(EXAMPLE, tmp_path / "root", sleep=slept.append)
    assert slept == []


# ---- save --------------------------------------------------------------------------------

def test_save_is_read_only_and_holds_each_copys_own_records(made, tmp_path):
    work, target = made
    live = [work / "live" / c for c in ("jonathan", "matthew", "emma")]
    before = [tree(d) for d in live]
    out = save(live, tmp_path / "second", name="again")
    assert [tree(d) for d in live] == before
    assert tree(out).keys() - {"session.toml"} == tree(target).keys() - {"session.toml"}
    for rel, data in tree(out).items():
        if rel != "session.toml":
            assert data == tree(target)[rel]
    assert 'name = "again"' in (out / "session.toml").read_text()
    assert not any(p.name.endswith(".key") for p in out.rglob("*"))


def test_save_never_overwrites_and_never_goes_inside_a_copy(made, tmp_path):
    live = [made[0] / "live" / c for c in ("jonathan", "matthew")]
    with pytest.raises(SessionError, match="never overwrites"):
        save(live, made[1])
    with pytest.raises(SessionError, match="inside a copy"):
        save(live, live[0] / "inner")
    with pytest.raises(SessionError, match="not a copy folder"):
        save([tmp_path], tmp_path / "x")
    with pytest.raises(SessionError, match="two of the copy folders"):
        save([live[0], live[0]], tmp_path / "y")
    assert not (tmp_path / "x").exists() and not (tmp_path / "y").exists()


def test_the_clock_line_is_kept_and_played_beside_the_time(made, tmp_path):
    live = [made[0] / "live" / c for c in ("jonathan", "matthew", "emma")]
    out = save(live, tmp_path / "clap", clap="11:02:00=14:31:05")
    assert session.load_session(out).clap == ("11:02:00", "14:31:05")
    assert session.load_session(out).camera_offset().total_seconds() == 3 * 3600 + 29 * 60 + 5
    summary, lines = play_lines(out, tmp_path / "root")
    assert lines[0].startswith("10:58:00 (camera 14:27:05)")
    for bad in ("nonsense", "11:02:00", "11:02:00=2026-11-28T14:31:05Z", "25:99:00=14:31:05"):
        with pytest.raises(SessionError):
            save(live, tmp_path / "bad", clap=bad)
    assert not (tmp_path / "bad").exists()


def test_save_command(made, tmp_path, capsys):
    live = [str(made[0] / "live" / c) for c in ("jonathan", "matthew", "emma")]
    assert session.main(["save", *live, "--to", str(tmp_path / "s"), "--name", "n"]) == 0
    assert "321 records from 3 of 3 copies" in capsys.readouterr().out
    assert session.main(["save", *live, "--to", str(tmp_path / "s")]) == 1


# ---- play folder and reset -----------------------------------------------------------------

def test_play_makes_the_marker_and_refuses_what_it_did_not_make(tmp_path):
    root = tmp_path / "root"
    play(EXAMPLE, root)
    assert (root / session.MARKER).is_file()
    with pytest.raises(SessionError, match="already holds a played copy"):
        play(EXAMPLE, root)
    play(EXAMPLE, root, copy="matthew")  # a second copy joins the same folder
    assert json.loads((root / session.MARKER).read_text())["copies"] == ["jonathan", "matthew"]
    other = tmp_path / "other"
    other.mkdir()
    (other / "mine.txt").write_text("keep")
    with pytest.raises(SessionError, match="did not make"):
        play(EXAMPLE, other)
    with pytest.raises(SessionError, match="not a copy of this session"):
        play(EXAMPLE, tmp_path / "z", copy="nobody")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert play(EXAMPLE, empty).ok


def test_reset_puts_the_folder_back_and_sets_the_old_one_aside(tmp_path):
    root = tmp_path / "root"
    played = play(EXAMPLE, root, copy="matthew")
    assert (root / "matthew" / "changes.jsonl").stat().st_size > 0
    old = tree(root)
    aside = reset(EXAMPLE, root)
    assert aside.parent == root.parent and aside.name.startswith("root.before-reset-")
    assert tree(aside) == old  # nothing deleted or changed
    fresh = Copy.open(root / "matthew")
    assert fresh.name == "matthew-replay"
    assert (root / "matthew" / "changes.jsonl").read_bytes() == b"" and (root / "matthew" / "refusals.jsonl").read_bytes() == b""
    assert list((root / "matthew" / "graph").iterdir()) == []
    assert sorted(p.name for p in (root / "matthew" / "slips").iterdir()) == sorted(
        p.name for p in (EXAMPLE / "slips").iterdir())
    assert not any((root / "matthew" / "keys").iterdir())
    # the folder plays again from the same starting point
    again = reset(EXAMPLE, root)
    assert again != aside and aside.exists()
    shutil.rmtree(root / "matthew")
    (root / session.MARKER).write_text(json.dumps(
        {"made_by": "gatekeeper.session", "session": "example", "copies": []}) + "\n")
    play(EXAMPLE, root)
    assert played.ok


def test_reset_refuses_a_folder_it_did_not_make(tmp_path):
    for case in ("plain", "wrong", "link", "missing", "file"):
        root = tmp_path / case
        if case == "plain":
            root.mkdir()
            (root / "important.txt").write_text("mine")
        elif case == "wrong":
            root.mkdir()
            (root / session.MARKER).write_text(json.dumps(
                {"made_by": "gatekeeper.session", "session": "another", "copies": []}))
        elif case == "link":
            real = tmp_path / "real"
            play(EXAMPLE, real)
            root.symlink_to(real)
        elif case == "file":
            root.write_text("x")
        before = tree(root) if root.is_dir() else None
        with pytest.raises(SessionError):
            reset(EXAMPLE, root)
        if before is not None:
            assert tree(root) == before
        assert not list(tmp_path.glob(f"{case}.before-reset-*"))


def test_reset_refuses_a_copy_that_is_in_use(tmp_path):
    root = tmp_path / "root"
    play(EXAMPLE, root)
    gk = Gatekeeper.open(root / "jonathan")
    try:
        with pytest.raises(SessionError, match="in use"):
            reset(EXAMPLE, root)
    finally:
        gk.close()
    assert not list(tmp_path.glob("root.before-reset-*"))
    reset(EXAMPLE, root)


def test_reset_command(tmp_path, capsys):
    root = tmp_path / "root"
    assert session.main(["play", str(EXAMPLE), "--into", str(root)]) == 0
    assert session.main(["reset", str(EXAMPLE), "--into", str(root)]) == 0
    assert "set aside at" in capsys.readouterr().out
    assert session.main(["reset", str(EXAMPLE), "--into", str(tmp_path)]) == 1


def test_a_saved_session_needs_its_files(tmp_path):
    dest = tmp_path / "s"
    shutil.copytree(EXAMPLE, dest)
    (dest / "records" / "matthew.jsonl").unlink()
    with pytest.raises(SessionError, match="missing records/matthew.jsonl"):
        session.load_session(dest)
    with pytest.raises(SessionError, match="not a saved session"):
        session.load_session(tmp_path)


def test_no_word_freed(tmp_path):
    for path in [REPO / "src" / "gatekeeper" / "session.py", REPO / "demo" / "sessions" / "make_example.py"]:
        assert "freed" not in path.read_text()


def test_a_changed_character_in_a_signature_that_decodes_the_same_is_stopped(tmp_path):
    dest = tmp_path / "s"
    shutil.copytree(EXAMPLE, dest)
    path = dest / "records" / "matthew.jsonl"
    lines = path.read_text().splitlines()
    rec = json.loads(lines[0])
    sig = rec["sig"]
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    other = next(sig[:-3] + c + "==" for c in alphabet
                 if c != sig[-3] and base64.b64decode(sig[:-3] + c + "==") == base64.b64decode(sig))
    assert other != sig
    lines[0] = lines[0].replace(sig, other)
    path.write_text("\n".join(lines) + "\n")
    summary, out = play_lines(dest, tmp_path / "root")
    assert summary.count("stopped") >= 1 and "bad signature" in next(l for l in out if "stopped" in l)


def test_reset_then_play_repeats_through_the_commands(tmp_path, capsys):
    root = str(tmp_path / "root")
    assert session.main(["play", str(EXAMPLE), "--into", root]) == 0
    for _ in range(2):
        assert session.main(["reset", str(EXAMPLE), "--into", root]) == 0
        assert session.main(["play", str(EXAMPLE), "--into", root]) == 0
        assert json.loads((Path(root) / session.MARKER).read_text())["copies"] == ["jonathan"]
    assert session.main(["play", str(EXAMPLE), "--into", root]) == 1  # already played: reset first
    assert "Played 321 of 321" in capsys.readouterr().out


def test_an_until_outside_the_session_is_refused_in_utc(tmp_path):
    for spec in ("20x until 19:01:30, 1x", "20x until 10:57:00, 1x", "20x until 11:30:00, 1x",
                 "20x until 2026-11-29T11:01:00Z, 1x"):
        with pytest.raises(SessionError, match=r"2026-11-28 10:58:00Z to 2026-11-28 11:29:00Z.*UTC"):
            play(EXAMPLE, tmp_path / "root", pace=spec)
    assert not (tmp_path / "root").exists()
    assert session.main(["play", str(EXAMPLE), "--into", str(tmp_path / "r2"), "--pace", "20x until 19:01:30, 1x"]) == 1


def test_a_full_date_and_time_works_in_until_and_clap(made, tmp_path):
    summary = play(EXAMPLE, tmp_path / "root", pace="5000x until 2026-11-28T11:01:00Z, 5000x")
    assert summary.ok
    day = parse_pace("1x until 2026-11-29T00:30:00Z, 2x")  # a session that crosses midnight
    assert day.wall(datetime(2026, 11, 28, 23, 0), datetime(2026, 11, 29, 1, 0)) == pytest.approx(5400 + 900)
    live = [made[0] / "live" / c for c in ("jonathan", "matthew", "emma")]
    out = save(live, tmp_path / "clap", clap="2026-11-28T11:02:00Z=2026-11-28T14:31:05")
    assert session.load_session(out).camera_offset().total_seconds() == 3 * 3600 + 29 * 60 + 5
    with pytest.raises(SessionError):
        save(live, tmp_path / "clap2", clap="2026-11-28T11:02:00Z=14:31:05")


def test_the_help_says_times_are_utc(capsys):
    with pytest.raises(SystemExit):
        session.main(["--help"])
    assert "UTC" in capsys.readouterr().out


# ---- records that wait ------------------------------------------------------------------

def _cloud_read_laptop_then_wrote(tmp_path):
    from test_three_copies import Trio
    from gatekeeper.sync import export_records, pull
    (tmp_path / "t").mkdir()
    t = Trio(tmp_path / "t")
    t.item("laptop", "Agent", "agent-laptop-a1", name="L", tool="x")
    export_records(t.gk["laptop"], t.shared)
    pull(t.gk["cloud"], t.shared)
    t.item("cloud", "Agent", "agent-cloud-a1", name="C", tool="x")
    t.item("cloud", "Agent", "agent-cloud-a2", name="C2", tool="x")
    t.close()
    return t


def test_play_takes_a_record_that_waited_once_what_it_needs_has_come(tmp_path, capsys):
    """Cloud read laptop's record and wrote two; saved with cloud listed first, so cloud's
    records come first in the play order (equal times go by the order of the copies)."""
    t = _cloud_read_laptop_then_wrote(tmp_path)
    saved = tmp_path / "saved"
    assert session.main(["save", str(t.dirs["cloud"]), str(t.dirs["laptop"]), "--to", str(saved)]) == 0
    capsys.readouterr()
    lines = []
    summary = play(saved, tmp_path / "play", copy="laptop", out=lines.append)
    assert summary.count("received") == 3 and summary.ok, summary.lines()
    assert summary.total == 3 and not summary.count("waiting")
    assert any("waiting" in l for l in lines) and any("(after waiting)" in l for l in lines)
    assert session.main(["reset", str(saved), "--into", str(tmp_path / "play")]) == 0
    assert session.main(["play", str(saved), "--into", str(tmp_path / "play")]) == 0


def test_a_record_still_waiting_at_the_end_is_a_problem_and_play_exits_1(tmp_path, capsys):
    t = _cloud_read_laptop_then_wrote(tmp_path)
    saved = tmp_path / "saved"
    session.main(["save", str(t.dirs["cloud"]), "--to", str(saved)])  # laptop's record is missing
    capsys.readouterr()
    lines = []
    summary = play(saved, tmp_path / "play", out=lines.append)
    assert not summary.ok and summary.count("waiting") == 2 and summary.total == 2
    text = "\n".join(summary.lines())
    assert "still waiting" in text and "2 waiting" in text and "Not every record" in text
    # the second cloud record is shown as waiting behind the first, not as a missing record
    assert not any("missing" in l for l in lines)
    assert session.main(["play", str(saved), "--into", str(tmp_path / "play2")]) == 1


# ---- the late hearing --------------------------------------------------------------------

def hearings(graph):
    import relate
    conn = relate.connect(str(graph), read_only=True)
    try:
        rows = conn.execute("MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: 'version-jonathan-2'}) "
                            "RETURN a.id AS agent, h.at AS at ORDER BY agent").fetchall()
        return {r["agent"]: r["at"] for r in rows}
    finally:
        conn.close()


def test_the_saved_example_holds_the_hearing_at_11_08_00():
    def records(copy):
        return [json.loads(line) for line in (EXAMPLE / "records" / f"{copy}.jsonl").read_text().splitlines()]

    late = [r for c in ("jonathan", "matthew", "emma") for r in records(c) if r["at"] == "2026-11-28T11:08:00Z"]
    assert len(late) == 3 and {r["copy"] for r in late} == {"matthew"} and {r["helper"] for r in late} == {"matthew-helper"}
    assert [r["action"]["action"] for r in late] == ["add_item", "add_link", "add_link"]
    assert late[0]["action"]["item_id"] == "heard-matthew-codex1v2" and late[0]["sig"]


def test_after_play_the_late_helper_heard_at_11_08_00_and_the_rest_at_11_02_07(tmp_path):
    summary = play(EXAMPLE, tmp_path / "root")
    assert summary.ok
    heard = hearings(summary.path / "graph")
    assert len(heard) == 4   # OpenCode has no hooks: jonathan-opencode never hears
    assert heard.pop("agent-matthew-codex1") == "2026-11-28T11:08:00Z"
    assert set(heard.values()) == {"2026-11-28T11:02:07Z"} and len(heard) == 3


def test_a_paced_play_shows_the_late_hearing_then_the_demo_story_all_accepted(tmp_path):
    summary, lines = play_lines(EXAMPLE, tmp_path / "root", pace="20000x until 11:02:30, 5000x")
    assert summary.ok
    late = [l for l in lines if l.startswith("11:08:00")]
    assert len(late) == 3 and all(l.startswith("11:08:00  matthew") and "accepted" in l for l in late)
    story = lines[lines.index(late[-1]) + 1:]  # the research notes follow (the made-up and real notes, the notes about this entry and the crew run: 136 records with the demo story), then the demo story: Jonathan's steps and two runs, 5 task records, the marks and Jonathan's judgment
    assert len(story) == 228 and story[0].startswith("11:09:00  emma") and story[-1].startswith("11:29:00  jonathan")
    assert len([l for l in story if l[:8] >= "11:20:00"]) == 20
    assert all("accepted" in l for l in story)


def said_back(graph):
    import relate
    conn = relate.connect(str(graph), read_only=True)
    try:
        return [r.data() for r in conn.execute(
            "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(v:Version) "
            "RETURN a.id AS agent, a.name AS name, a.tool AS tool, v.id AS version, s.id AS id, s.line AS line, "
            "s.at AS at ORDER BY agent").fetchall()]
    finally:
        conn.close()


def test_the_saved_example_holds_exactly_two_said_back_lines_for_version_2(tmp_path):
    from gatekeeper import actions, hooks
    summary = play(EXAMPLE, tmp_path / "root")
    assert summary.ok
    rows = said_back(summary.path / "graph")
    assert [r["name"] for r in rows] == ["emma-claude", "emma-claude-2"]
    assert {r["tool"] for r in rows} == {"claude-code"} and {r["version"] for r in rows} == {"version-jonathan-2"}
    assert [r["at"] for r in rows] == ["2026-11-28T11:02:19Z", "2026-11-28T11:02:24Z"]
    for r in rows:
        assert r["id"] == actions.id_prefix("SaidBack", "emma") + hooks.sha16(r["agent"], "version-jonathan-2")
        assert 0 < len(r["line"]) <= 200 and r["line"] == " ".join(r["line"].split()) and r["line"].isprintable()
    import relate
    conn = relate.connect(str(summary.path / "graph"), read_only=True)
    try:
        assert conn.execute("MATCH (s:SaidBack) RETURN count(s) AS n").fetchall()[0]["n"] == 2
    finally:
        conn.close()
