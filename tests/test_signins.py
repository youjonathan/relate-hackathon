"""Sign-ins (`gatekeeper.signins`, switch `work_list`): the laptop's own file, the ids, the label checks, the folder a tool
reads, and the records through a real running `up` as the laptop's helper (the SignIn item, a helper's `RUNS_UNDER`, a
room reading per sign-in). Stand-ins only: no sign-in, no token, no tool's real folder is read.

Passkeys are software passkeys, so these tests show the checks work, not that a real passkey protects anyone."""

import json
import os
import stat
import subprocess
import sys
import time

import pytest

from gatekeeper import hooks, signins
from gatekeeper import kinds as kinds_mod
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import L, REPO, TEAM_FILE, first
from test_handout_records import world  # noqa: F401  (the `world` fixture)
from test_hooks import sign

OLD_FILE = REPO / "tests" / "fixtures" / "team-before-taking.toml"


@pytest.fixture
def on(monkeypatch):
    """The switch `work_list` on for this process."""
    monkeypatch.setenv("RELATE_SWITCHES_ON", "work_list")


def refused(fn, *args):
    with pytest.raises(signins.SignInError) as e:
        fn(*args)
    text = str(e.value)
    assert "\n" not in text and "Traceback" not in text
    return text


def read(root, fn):
    data = PageData(root)
    try:
        return fn(data)
    finally:
        data.close()


def folder(tmp_path, name):
    path = tmp_path / name
    path.mkdir(exist_ok=True)
    return str(path)


# ---- ids and labels -----------------------------------------------------------------------------

def test_the_id_carries_the_laptop_and_is_the_same_each_time():
    a = signins.signin_id("laptop", "claude", "school")
    assert a == signins.signin_id("laptop", "claude", "school")
    assert a != signins.signin_id("laptop", "claude", "personal") != signins.signin_id("laptop", "codex", "personal")
    assert a.startswith("signin-laptop-") and len(a) == len("signin-laptop-") + 16
    assert signins.laptop_of(a) == "laptop"
    assert signins.laptop_of(signins.signin_id("mac-b", "codex", "x")) == "mac-b"
    for bad in ("", None, "agent-laptop-0123456789abcdef", "signin-laptop-xyz", "signin--0123456789abcdef"):
        assert signins.laptop_of(bad) is None


@pytest.mark.parametrize("label", ["school", " personal ", "Work 2", "a", "a.b_c-d", "x" * 40])
def test_a_good_label_is_trimmed_and_kept(label):
    assert signins.check_label(label) == label.strip()


@pytest.mark.parametrize("label", ["", "  ", " -x", ".x", "x" * 41, "a\nb", "a/b", "é", None, 3])
def test_a_bad_label_is_one_plain_line(label):
    assert refused(signins.check_label, label) == signins.BAD_LABEL


# ---- the laptop's file --------------------------------------------------------------------------

def test_no_file_means_no_sign_ins(tmp_path):
    assert signins.load(tmp_path) == []


def test_add_writes_the_file_private_and_load_reads_it_back(tmp_path):
    home = tmp_path / "kit"
    got = signins.add(home, "claude", "school", folder(tmp_path, "c1"), helpers=7)
    assert got == {"tool": "claude", "label": "school", "folder": str(tmp_path / "c1"), "helpers": 7,
                   "stop_new_at": 85, "give_back_at": 95, "starts": 2}
    signins.add(home, "codex", " personal ", folder(tmp_path, "x1"))
    assert signins.load(home) == [got, {"tool": "codex", "label": "personal", "folder": str(tmp_path / "x1"), "helpers": 1,
                                       "stop_new_at": 85, "give_back_at": 95, "starts": 2}]
    path = home / signins.FILE_NAME
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert sorted(p.name for p in home.iterdir()) == [signins.FILE_NAME]   # no temporary file is left
    signins.add(home, "opencode", "third", folder(tmp_path, "o1"))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_add_refuses_what_it_cannot_keep_and_writes_nothing(tmp_path):
    home = tmp_path / "kit"
    here = folder(tmp_path, "c1")
    signins.add(home, "claude", "school", here)
    before = (home / signins.FILE_NAME).read_text()
    assert refused(signins.add, home, "claude", "school", here) == signins.TWICE
    assert refused(signins.add, home, "gemini", "x", here) == signins.BAD_TOOL
    assert refused(signins.add, home, "claude", "-x", here) == signins.BAD_LABEL
    assert refused(signins.add, home, "claude", "new", "relative/path") == signins.BAD_FOLDER
    assert refused(signins.add, home, "claude", "new", str(tmp_path / "nope")) == signins.BAD_FOLDER
    assert refused(signins.add, home, "claude", "new", here, 0) == signins.BAD_HELPERS
    assert refused(signins.add, home, "claude", "new", here, 9) == signins.BAD_HELPERS
    assert refused(signins.add, home, "claude", "new", here, True) == signins.BAD_HELPERS
    assert (home / signins.FILE_NAME).read_text() == before
    signins.add(home, "codex", "school", here)   # the same label under another tool is another sign-in


def test_drop_removes_one_and_says_when_it_was_not_there(tmp_path):
    home = tmp_path / "kit"
    signins.add(home, "claude", "school", folder(tmp_path, "c1"))
    signins.add(home, "claude", "personal", folder(tmp_path, "c2"))
    assert signins.drop(home, "claude", "school") is True
    assert [e["label"] for e in signins.load(home)] == ["personal"]
    assert signins.drop(home, "claude", "school") is False
    assert signins.drop(home, "codex", "personal") is False
    assert stat.S_IMODE((home / signins.FILE_NAME).stat().st_mode) == 0o600


@pytest.mark.parametrize("text", ["not json", "{}", '["x"]', '[{"tool": "claude"}]',
                                  '[{"tool": "claude", "label": "a", "folder": "rel", "helpers": 1}]',
                                  '[{"tool": "claude", "label": "a", "folder": "/x", "helpers": 99}]',
                                  '[{"tool": "claude", "label": "a", "folder": "/x"}, {"tool": "claude", "label": "a", "folder": "/y"}]'])
def test_a_file_that_cannot_be_read_is_one_plain_line_and_nothing_is_guessed(tmp_path, text):
    (tmp_path / signins.FILE_NAME).write_text(text)
    assert refused(signins.load, tmp_path)
    assert refused(signins.add, tmp_path, "codex", "ok", folder(tmp_path, "z"))   # a bad file is never written over


def test_helpers_default_to_one_in_a_file_written_by_hand(tmp_path):
    (tmp_path / signins.FILE_NAME).write_text(json.dumps([{"tool": "claude", "label": "a", "folder": "/x"}]))
    assert signins.load(tmp_path)[0]["helpers"] == 1


# ---- the folder a tool reads --------------------------------------------------------------------

def test_folder_of_uses_the_tools_variable_else_its_default_under_home(tmp_path):
    home = str(tmp_path / "home")
    os.makedirs(home)
    assert signins.folder_of("claude", {"HOME": home}) == str((tmp_path / "home" / ".claude").resolve())
    assert signins.folder_of("codex", {"HOME": home}) == str((tmp_path / "home" / ".codex").resolve())
    assert signins.folder_of("opencode", {"HOME": home}) == str((tmp_path / "home" / ".local/share/opencode").resolve())
    assert signins.folder_of("claude", {"HOME": home, "CLAUDE_CONFIG_DIR": str(tmp_path / "other")}) == str((tmp_path / "other").resolve())
    assert signins.folder_of("codex", {"HOME": home, "CODEX_HOME": "~/elsewhere"}) == str((tmp_path / "home" / "elsewhere").resolve())
    assert signins.folder_of("claude", {"HOME": home, "CLAUDE_CONFIG_DIR": ""}) == str((tmp_path / "home" / ".claude").resolve())
    assert refused(signins.folder_of, "gemini") == signins.BAD_TOOL


def test_folder_of_resolves_links_and_reads_the_process_environment_by_default(tmp_path, monkeypatch):
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "link"))
    assert signins.folder_of("claude") == str(real.resolve())
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert signins.folder_of("codex") == str((tmp_path / ".codex").resolve())


def test_find_matches_the_environments_folder_to_the_file(tmp_path):
    home = tmp_path / "kit"
    school, personal = folder(tmp_path, "school"), folder(tmp_path, "personal")
    signins.add(home, "claude", "school", school, 7)
    signins.add(home, "claude", "personal", personal, 5)
    got = signins.find(home, "claude", {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": personal})
    assert got["label"] == "personal" and got["helpers"] == 5
    assert signins.find(home, "claude", {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": school})["label"] == "school"
    (tmp_path / "link").symlink_to(school)
    assert signins.find(home, "claude", {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(tmp_path / "link")})["label"] == "school"
    assert signins.find(home, "claude", {"HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": folder(tmp_path, "unknown")}) is None
    assert signins.find(home, "codex", {"HOME": str(tmp_path), "CODEX_HOME": school}) is None   # another tool's sign-in
    assert signins.find(tmp_path / "empty", "claude", {"HOME": str(tmp_path)}) is None


def test_environ_for_names_the_tools_variable():
    assert signins.environ_for({"tool": "claude", "folder": "/a"}) == {"CLAUDE_CONFIG_DIR": "/a"}
    assert signins.environ_for({"tool": "codex", "folder": "/b"}) == {"CODEX_HOME": "/b"}
    assert signins.environ_for({"tool": "opencode", "folder": "/c"}) == {"OPENCODE_DATA_DIR": "/c"}


# ---- the kinds and the slip lines ---------------------------------------------------------------

def test_the_kinds_file_allows_sign_ins_and_the_one_before_does_not():
    assert signins.kinds_allow(kinds_mod.load(TEAM_FILE))
    assert not signins.kinds_allow(kinds_mod.loads(OLD_FILE.read_bytes()))


def test_the_slip_lines_are_in_the_hooks_lines_and_a_slip_may_hold_each():
    from gatekeeper import slips
    kinds = kinds_mod.load(TEAM_FILE)
    for line in signins.SLIP_LINES:
        slips.parse_grant(line, kinds)
        assert line in hooks.SLIP_LINES
    assert "SignIn" not in kinds.signed_kinds


def test_the_module_imports_nothing_heavy_when_it_loads():
    code = ("import sys; import gatekeeper.signins, gatekeeper.giveback; "
            "print(sorted(m for m in ('gatekeeper.pagedata', 'gatekeeper.research', 'gatekeeper.hooks', 'gatekeeper.talkrecords', "
            "'gatekeeper.handout', 'gatekeeper.copy') if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=ENV, check=True).stdout
    assert out.strip() == "[]"


# ---- pure: what assign reads --------------------------------------------------------------------

def test_for_assign_keys_each_sign_in_and_says_unknown_when_it_has_no_reading():
    rows = [{"id": "signin-a-1", "reading": "room", "left": 80}, {"id": "signin-a-2", "reading": "near", "left": 0},
            {"id": "signin-a-3", "reading": "unknown", "left": None}, {"id": "signin-a-4"}]
    assert signins.for_assign(rows) == {
        "signin-a-1": {"room": "room", "left": 80, "holds": [], "lent": False},
        "signin-a-2": {"room": "near", "left": 0, "holds": [], "lent": False},
        "signin-a-3": {"room": "unknown", "left": None, "holds": [], "lent": False},
        "signin-a-4": {"room": "unknown", "left": None, "holds": [], "lent": False}}
    assert signins.for_assign([]) == {}
    from gatekeeper import handout
    handout.assign(["p"], signins.for_assign(rows))   # assign takes it as it is


# ---- the command line ---------------------------------------------------------------------------

def cli(*args):
    done = subprocess.run([sys.executable, "-m", "gatekeeper.signins", *args], capture_output=True, text=True, env=ENV)
    return done.returncode, done.stdout, done.stderr


def test_the_command_line_adds_lists_and_drops(tmp_path):
    home, here = str(tmp_path / "kit"), folder(tmp_path, "c1")
    code, out, err = cli("list", "--home", home)
    assert (code, err) == (0, "") and "no sign-ins" in out
    code, out, err = cli("add", "--home", home, "--tool", "claude", "--label", "school", "--folder", here, "--helpers", "7")
    assert (code, err) == (0, "") and "school" in out
    code, out, err = cli("add", "--home", home, "--tool", "claude", "--label", "school", "--folder", here)
    assert code == 1 and err.strip() == f"error: {signins.TWICE}" and out == ""
    code, out, _ = cli("list", "--home", home)
    assert code == 0 and here in out and "7 helpers" in out
    code, out, _ = cli("drop", "--home", home, "--tool", "claude", "--label", "school")
    assert code == 0 and "Dropped" in out
    code, out, _ = cli("drop", "--home", home, "--tool", "claude", "--label", "school")
    assert code == 0 and "no claude sign-in" in out
    code, _, err = cli("add", "--home", home, "--tool", "claude", "--label", "bad/label", "--folder", here)
    assert code == 1 and signins.BAD_LABEL in err
    assert cli("nothing")[0] == 1


def test_the_command_line_uses_this_environments_folder_when_none_is_given(tmp_path):
    home, here = str(tmp_path / "kit"), folder(tmp_path, "mine")
    done = subprocess.run([sys.executable, "-m", "gatekeeper.signins", "add", "--home", home, "--tool", "claude",
                           "--label", "mine"], capture_output=True, text=True, env={**ENV, "CLAUDE_CONFIG_DIR": here})
    assert done.returncode == 0, done.stderr
    assert signins.load(home)[0]["folder"] == here


# ---- the records --------------------------------------------------------------------------------

def one_copy(world, ups):
    up = ups(world.laptop, world.shared, L, every="30").ready()
    sign(world, up, first())
    return up


def test_every_record_is_refused_in_one_plain_line_with_the_switch_off(work_list_off, world, ups):
    one_copy(world, ups)
    sid = signins.signin_id("laptop", "claude", "school")
    assert refused(signins.ensure, world.laptop, "claude", "school") == signins.OFF
    assert refused(signins.record_room, world.laptop, sid, "room", 80) == signins.OFF
    assert refused(signins.runs_under, world.laptop, "agent-laptop-0123456789abcdef", sid) == signins.OFF
    assert read(world.laptop, signins.rows) == []


def test_ensure_adds_the_sign_in_once_and_returns_its_id(world, ups, on):
    one_copy(world, ups)
    sid = signins.ensure(world.laptop, "claude", "school")
    assert sid == signins.signin_id("laptop", "claude", "school")
    assert signins.ensure(world.laptop, "claude", "school") == sid   # there already counts as done
    assert signins.ensure(world.laptop, "codex", "personal") != sid
    rows = read(world.laptop, signins.rows)
    assert [(r["copy"], r["tool"], r["label"], r["reading"], r["left"], r["at"]) for r in rows] == [
        ("laptop", "claude", "school", "unknown", None, None), ("laptop", "codex", "personal", "unknown", None, None)]
    refs = read(world.laptop, lambda d: d._rows("MATCH (r:Refusal) RETURN r.id AS id"))
    assert refs == []   # the second call asked nothing of the gatekeeper


def test_ensure_refuses_a_bad_tool_or_label_before_asking_anything(world, ups, on):
    one_copy(world, ups)
    assert refused(signins.ensure, world.laptop, "claude", "-no") == signins.BAD_LABEL
    assert refused(signins.ensure, world.laptop, "gemini", "ok") == signins.BAD_TOOL


def test_ensure_says_when_the_gatekeeper_is_not_running(world, on):
    assert refused(signins.ensure, world.laptop, "claude", "school") == signins.NOT_UP


def test_ensure_says_when_the_copys_kinds_have_no_sign_ins(tmp_path, on):
    import test_changes
    from gatekeeper.copy import Copy
    root = test_changes.init_copy(tmp_path / "old", "old", _owner_pub(tmp_path), OLD_FILE)
    assert Copy.open(root).name == "old"
    assert refused(signins.ensure, root, "claude", "school") == signins.NO_KINDS


def _owner_pub(tmp_path):
    from gatekeeper import keys
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner-old.pub")
    return tmp_path / "owner-old.pub"


def test_a_room_reading_is_written_only_when_it_changes(world, ups, on):
    one_copy(world, ups)
    sid = signins.ensure(world.laptop, "claude", "school")
    first_id = signins.record_room(world.laptop, sid, "room", 80)
    assert first_id and first_id.startswith("room-laptop-")
    assert signins.record_room(world.laptop, sid, "room", "80") is None   # the same reading, as digits
    assert signins.record_room(world.laptop, sid, "room", 80) is None
    [row] = read(world.laptop, signins.rows)
    assert (row["reading"], row["left"]) == ("room", 80) and row["at"]
    time.sleep(1.1)   # `at` has one-second steps
    assert signins.record_room(world.laptop, sid, "near", 0)
    time.sleep(1.1)
    assert signins.record_room(world.laptop, sid, "unknown", None)
    [row] = read(world.laptop, signins.rows)
    assert (row["reading"], row["left"]) == ("unknown", None)
    time.sleep(1.1)
    assert signins.record_room(world.laptop, sid, "room", 80)   # back to an old reading is a change
    assert read(world.laptop, signins.rows)[0]["left"] == 80
    tools = read(world.laptop, lambda d: d._rows("MATCH (s:SignIn)-[:READ_ROOM]->(r:Room) RETURN DISTINCT r.tool AS tool"))
    assert tools == [{"tool": "claude"}]   # the Room carries the sign-in's tool, and the plan holds no path or token


def test_a_first_reading_of_unknown_is_still_a_record(world, ups, on):
    one_copy(world, ups)
    sid = signins.ensure(world.laptop, "codex", "personal")
    assert signins.record_room(world.laptop, sid, "unknown", None)
    assert signins.record_room(world.laptop, sid, "unknown", "") is None


def test_a_room_reading_is_refused_for_what_it_cannot_say(world, ups, on):
    one_copy(world, ups)
    sid = signins.ensure(world.laptop, "claude", "school")
    for reading, left in (("plenty", 5), ("room", 101), ("room", -1), ("room", "lots"), ("room", True), ("room", 1.5)):
        assert refused(signins.record_room, world.laptop, sid, reading, left) == signins.BAD_READING
    assert "not a sign-in of this laptop" in refused(signins.record_room, world.laptop, signins.signin_id("cloud", "claude", "x"), "room", 5)
    assert "not in the plan" in refused(signins.record_room, world.laptop, signins.signin_id("laptop", "claude", "ghost"), "room", 5)
    assert read(world.laptop, lambda d: d._rows("MATCH (r:Room) RETURN r.id AS id")) == []


def test_runs_under_links_a_helper_once_and_agents_reads_it(world, ups, on):
    up = one_copy(world, ups)
    school, personal = (signins.ensure(world.laptop, "claude", n) for n in ("school", "personal"))
    agent = "agent-laptop-00000000000000a1"
    assert up.submit({"action": "add_item", "kind": "Agent", "item_id": agent,
                      "fields": {"name": "emma-claude", "tool": "claude-code"}})["outcome"]["outcome"] == "accepted"
    signins.runs_under(world.laptop, agent, school)
    signins.runs_under(world.laptop, agent, school)   # a link that is there already counts as done
    assert read(world.laptop, signins.agents) == {agent: school}
    signins.runs_under(world.laptop, agent, personal)
    assert read(world.laptop, signins.agents) == {agent: max(school, personal)}   # two: the larger id wins
    assert "not a sign-in of this laptop" in refused(signins.runs_under, world.laptop, agent, signins.signin_id("cloud", "claude", "x"))


def test_rows_and_agents_are_empty_for_kinds_without_sign_ins(tmp_path):
    import test_changes
    from gatekeeper import keys
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "o.pub")
    root = test_changes.init_copy(tmp_path / "old", "old", tmp_path / "o.pub", OLD_FILE)
    from gatekeeper.gatekeeper import Gatekeeper
    Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05).close()   # the graph folder is made by the first open
    assert read(root, signins.rows) == [] and read(root, signins.agents) == {}


def test_the_newest_reading_of_each_sign_in_is_the_one_shown(world, ups, on):
    one_copy(world, ups)
    a, b = signins.ensure(world.laptop, "claude", "a"), signins.ensure(world.laptop, "claude", "b")
    signins.record_room(world.laptop, a, "room", 90)
    signins.record_room(world.laptop, b, "near", 0)
    time.sleep(1.1)
    signins.record_room(world.laptop, a, "near", 0)
    rows = {r["label"]: r for r in read(world.laptop, signins.rows)}
    assert rows["a"]["reading"] == "near" and rows["b"]["reading"] == "near"
    assert [r["label"] for r in read(world.laptop, signins.rows)] == ["a", "b"]   # sorted by copy, tool, label
