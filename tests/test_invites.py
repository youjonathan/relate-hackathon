"""`invites.py` and `invitewrites.py` (docs/join.md, "Made in the app"): an invite made on a real owner home (built the
way `tests/test_join.py`'s `World.make_owner` builds it) is the one `join invite` makes, the routes answer it, and the
page server never opens the owner key. Page servers run in this process on a port the system gives."""

import builtins
import io
import json
import os
import shutil

import pytest

from gatekeeper import invites, invitewrites, join, keys, start, switches
from test_join import World, home_is_a_temporary_folder  # noqa: F401
from test_talk_routes import Live, example  # noqa: F401  (the saved example copy, which is not an owner's)


@pytest.fixture
def world():
    w = World()
    w.make_owner()
    try:
        yield w
    finally:
        w.cleanup()


class Owned:
    """The saved example copy placed in an owner's home (a `start.json` that names it and a stand-in key file that is
    never read), so a page server can run on it: the same shape as `World`'s owner home for what the routes use."""

    def __init__(self, example, tmp_path):
        self.oh = start.Home(tmp_path / "owner-home")
        self.oh.root.mkdir()
        shutil.copytree(example, self.oh.copy, symlinks=True, ignore=shutil.ignore_patterns("*.sock", "*.pid"))
        self.key = tmp_path / "owner" / "owner.key"
        self.key.parent.mkdir()
        self.key.write_bytes(b"not a key: the page server must never open this\n")
        start.write_json(self.oh.state, {"version": 1, "copy": "example", "copy_dir": str(self.oh.copy),
                                         "key": str(self.key), "person": "maya"})


@pytest.fixture
def owned(example, tmp_path):  # noqa: F811
    return Owned(example, tmp_path)


def entry_of(world, name):
    return json.loads((world.oh.root / "join.json").read_text())["invites"][name]


# ---- make and state --------------------------------------------------------------------------------------

def test_owner_home_is_the_parent_of_the_copy_only_on_the_owners_laptop(world, example):  # noqa: F811
    assert invites.owner_home(world.oh.copy) == world.oh.root
    assert invites.owner_home(example) is None
    assert invites.owner_home(world.jh.copy) is None   # no start.json there


def test_an_invite_is_made_as_join_invite_makes_it(world):
    got = invites.make(world.oh.root, "priya-laptop")
    extra = {"install_line", "published"} if switches.is_on("join_paths", world.oh.copy) else set()   # the two the switch adds
    assert set(got) == {"name", "code", "line", "made_at"} | extra and got["name"] == "priya-laptop"
    assert got["line"] == f"{join.script_line()} {got['code']}"
    parsed = join.parse_code(got["code"])
    entry = entry_of(world, "priya-laptop")
    assert parsed["invite"] == entry["invite"] and parsed["copy"] == "priya-laptop" and entry["admitted"] is False
    assert parsed["kinds_sha256"] == entry["kinds_sha256"] and parsed["owner_b64"] == keys.public_key_b64(world.public)
    assert "github" not in entry


def test_with_a_github_login_the_line_offers_the_person_path(world):
    got = invites.make(world.oh.root, "priya", github="priya-gh")
    assert got["name"] == "priya-laptop"   # named as `start` names a new person's laptop; a person cannot share her copy's name
    assert got["line"] == f"{join.script_line()} {got['code']} --github priya-gh --person priya"
    assert join.parse_code(got["code"])["copy"] == "priya-laptop"
    assert entry_of(world, "priya-laptop")["github"] == "priya-gh" and entry_of(world, "priya-laptop")["person"] == "priya"
    with pytest.raises(invites.InviteError, match="already taken"):   # the person is now in use
        invites.make(world.oh.root, "priya", github="priya-gh")
    named = invites.make(world.oh.root, "priya-mac", github="priya-gh", person="priya-p")
    assert named["name"] == "priya-mac" and named["line"].endswith(" --github priya-gh --person priya-p")


def test_state_goes_waiting_asked_admitted_newest_first(world):
    first = invites.make(world.oh.root, "first")
    second = invites.make(world.oh.root, "second", github="sec-gh", person="sec")
    got = invites.state(world.oh.root)
    assert [d["name"] for d in got] in (["second", "first"],)
    assert {d["status"] for d in got} == {"waiting"} and all(d["key_id"] is None and d["asked_at"] is None for d in got)
    assert got[0]["github"] == "sec-gh" and got[0]["person"] == "sec" and got[1]["github"] is None
    assert got[1]["line"] == first["line"] and got[0]["line"] == second["line"]
    assert got[1]["admit"] == f"{join.script_line()} invite --name first"
    key_id = world.plant_request("first", join.parse_code(first["code"])["invite"])
    got = {d["name"]: d for d in invites.state(world.oh.root)}
    assert got["first"]["status"] == "asked" and got["first"]["key_id"] == key_id
    assert got["first"]["asked_at"] == "2026-12-03T00:00:00Z" and got["second"]["status"] == "waiting"
    world.plant_request("second", "0123456789abcdef")   # a request for another invite is only a request
    assert {d["name"]: d["status"] for d in invites.state(world.oh.root)}["second"] == "waiting"
    data = json.loads((world.oh.root / "join.json").read_text())
    data["invites"]["first"]["admitted"] = True
    (world.oh.root / "join.json").write_text(json.dumps(data))
    assert {d["name"]: d["status"] for d in invites.state(world.oh.root)}["first"] == "admitted"


def test_an_invite_made_while_join_invite_waits_is_kept(world):
    first = invites.make(world.oh.root, "first")
    stale = entry_of(world, "first")
    invites.make(world.oh.root, "second")
    join.save_entry(join.JoinHome(world.oh.root), "first", {**stale, "admitted": True})   # what a waiting `join invite` writes
    assert set(json.loads((world.oh.root / "join.json").read_text())["invites"]) == {"first", "second"}
    assert first["name"] == "first"


@pytest.mark.parametrize("name, github, person, word", [
    ("", None, None, invites.NAME_NEEDED),
    ("Not A Name!", None, None, "A name uses letters, numbers and hyphens"),
    ("a" * 24, None, None, "up to 23"),
    ("maya-laptop", None, None, "already taken"),
    ("priya", "-bad-", None, "isn’t a GitHub login"),
    ("priya", "has space", None, "isn’t a GitHub login"),
    ("priya", None, "priya-p", "needs a GitHub login too"),
    ("priya", "priya-gh", "maya", "already taken"),
    ("priya", "priya-gh", "Not Valid!", "can’t be a name here"),
])
def test_refusals_are_one_plain_line_and_make_nothing(world, name, github, person, word):
    with pytest.raises(invites.InviteError) as e:
        invites.make(world.oh.root, name, github, person)
    assert word in str(e.value) and "\n" not in str(e.value) and "Traceback" not in str(e.value)
    assert not (world.oh.root / "join.json").exists()


def test_a_taken_name_is_refused_once_made_or_asked(world):
    invites.make(world.oh.root, "priya")
    with pytest.raises(invites.InviteTaken, match="already taken"):
        invites.make(world.oh.root, "priya")
    world.plant_request("noor", "0123456789abcdef")
    with pytest.raises(invites.InviteTaken, match="already taken"):
        invites.make(world.oh.root, "noor")


def test_a_laptop_that_is_not_the_owners_cannot_make_or_list(world):
    for fn in (lambda: invites.make(world.jh.root, "priya"), lambda: invites.state(world.jh.root)):
        with pytest.raises(invites.InviteTaken, match=invites.NOT_OWNER):
            fn()


# ---- the routes ------------------------------------------------------------------------------------------

def test_off_the_routes_answer_like_an_unknown_address(owned, invite_off):  # noqa: F811
    page = Live(owned.oh.copy)
    try:
        for method, body in (("GET", None), ("POST", {"name": "quinn"})):
            got, want = page.request(method, "/api/invite", body), page.request(method, "/api/nothing-here", body)
            assert got[0] == want[0] and got[2] == want[2]
        assert not (owned.oh.root / "join.json").exists()
    finally:
        page.stop()


def test_on_the_routes_make_and_list(owned, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "invite")
    page = Live(owned.oh.copy)
    try:
        assert page.get("/api/invite") == (200, {"can_invite": True, "why": "", "invites": []})
        status, made = page.post("/api/invite", {"name": "quinn", "github": "quinn-gh"})
        extra = {"install_line", "published"} if switches.is_on("join_paths", owned.oh.copy) else set()   # the two the switch adds
        assert status == 201 and set(made) == {"name", "code", "line", "made_at"} | extra, made
        assert made["line"].endswith(" --github quinn-gh --person quinn")
        status, got = page.get("/api/invite")
        assert status == 200 and got["can_invite"] is True and got["why"] == ""
        assert [(d["name"], d["status"], d["line"]) for d in got["invites"]] == [(made["name"], "waiting", made["line"])]
        status, body = page.post("/api/invite", {"name": made["name"]})
        assert status == 409 and body["ok"] is False and "already taken" in body["reason"]
        for bad, code in (({"name": "Not Valid!"}, 422), ({"name": "x", "github": "-no-"}, 422), ({"name": 5}, 422),
                          ({}, 422), ({"name": "x", "person": "y"}, 422)):
            status, body = page.post("/api/invite", bad)
            assert status == code and body["ok"] is False and body["reason"], (bad, status, body)
    finally:
        page.stop()


def test_on_a_laptop_that_is_not_the_owners_it_says_so_plainly(example, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "invite")
    page = Live(example)
    try:
        status, got = page.get("/api/invite")
        assert status == 200 and got["can_invite"] is False and got["invites"] == []
        assert got["why"] == invitewrites.NOT_OWNER_PAGE and "\n" not in got["why"]
        status, body = page.post("/api/invite", {"name": "quinn"})
        assert status == 409 and body["reason"] == invites.NOT_OWNER
    finally:
        page.stop()


def test_the_page_server_never_opens_or_asks_for_the_owner_key(owned, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "invite")
    key = str(owned.key)
    opened = []

    def watch(real):
        def inner(file, *a, **k):
            if isinstance(file, (str, bytes, os.PathLike)) and os.fsdecode(file) == key:
                opened.append(file)
            return real(file, *a, **k)
        return inner
    monkeypatch.setattr(builtins, "open", watch(builtins.open))
    monkeypatch.setattr(io, "open", watch(io.open))
    monkeypatch.setattr(os, "open", watch(os.open))
    for name in ("load_private_key", "is_encrypted"):
        monkeypatch.setattr(keys, name, lambda *a, **k: pytest.fail("the page server touched the owner key"))
    page = Live(owned.oh.copy)
    try:
        assert page.post("/api/invite", {"name": "quinn", "github": "quinn-gh"})[0] == 201
        assert page.get("/api/invite")[0] == 200
    finally:
        page.stop()
    assert opened == []


# ---- review fixes ------------------------------------------------------------------------------------------

def test_a_bad_person_name_gets_the_invite_paths_own_sentence_with_no_example_name(world):
    with pytest.raises(invites.InviteError) as e:
        invites.make(world.oh.root, "kim_x", "kim-gh")
    assert str(e.value) == invites.BAD_PERSON.format(person="kim_x", max=start.PERSON_MAX)
    assert "for example" not in str(e.value) and "maya" not in str(e.value)


def test_every_refusal_sentence_is_a_constant_of_the_module(world):
    with pytest.raises(invites.InviteError) as e:
        invites.make(world.oh.root, "Not A Name!")
    assert str(e.value) == invites.BAD_NAME.format(max=join.NAME_MAX)
    with pytest.raises(invites.InviteError) as e:
        invites.make(world.oh.root, "priya", "bad login")
    assert str(e.value) == invites.NOT_LOGIN.format(github="bad login")
    with pytest.raises(invites.InviteError) as e:
        invites.make(world.oh.root, "priya", None, "priya-p")
    assert str(e.value) == invites.NEEDS_GITHUB


def test_the_not_owner_why_is_the_page_servers_constant(example):  # noqa: F811
    from gatekeeper import invitewrites
    assert invitewrites.InviteWrites(example, "maya").get()[1]["why"] == invitewrites.NOT_OWNER_PAGE


def plant_request_from(world, name, **over):
    entry = entry_of(world, name)
    _private, public = keys.generate_keypair()
    data = {"copy": name, "helper": name + "-helper", "key": keys.public_key_b64(public),
            "kinds_sha256": entry["kinds_sha256"], "invite": entry["invite"], "made_at": "2026-12-03T00:00:00Z", **over}
    data.setdefault("key_id", world.request_id_of(data))
    join.atomic_write(world.oh.shared / "joins" / f"{name}.json", json.dumps(data).encode())


def test_a_request_from_another_login_or_none_is_asked_with_a_problem(world):
    invites.make(world.oh.root, "kim", "kim-gh")
    plant_request_from(world, "kim-laptop")   # a request with no GitHub login at all: `join invite` refuses it
    got = invites.state(world.oh.root)[0]
    assert got["status"] == "asked" and got["problem"] == invites.PROBLEM_NO_LOGIN.format(expected="kim-gh")
    # a request that names a login must carry the person fields too, so the other forms are checked on the function itself
    assert invites._login_problem({"github": "someone-else"}, "kim-gh") == invites.PROBLEM_WRONG_LOGIN.format(
        expected="kim-gh", got="someone-else")
    assert invites._login_problem({"github": "KIM-GH"}, "kim-gh") == ""   # compared without regard to case, as `join` does
    assert invites._login_problem({"github": 7}, "kim-gh") == invites.PROBLEM_NO_LOGIN.format(expected="kim-gh")
    assert invites._login_problem({}, None) == ""


def test_an_invite_without_a_login_never_has_a_problem(world):
    invites.make(world.oh.root, "kim")
    plant_request_from(world, "kim")
    got = invites.state(world.oh.root)[0]
    assert got["status"] == "asked" and got["problem"] == ""


def test_two_writers_of_join_json_in_a_row_keep_both_invites_and_leave_no_temporary_file(world):
    home = join.JoinHome(world.oh.root)
    invites.make(world.oh.root, "first")
    stale = entry_of(world, "first")
    join.save_entry(home, "second", {**stale, "invite": "b" * 16})
    join.save_entry(home, "first", {**stale, "admitted": True})
    got = json.loads((world.oh.root / "join.json").read_text())["invites"]
    assert set(got) == {"first", "second"} and got["first"]["admitted"] is True
    assert (world.oh.root / "join.json.lock").exists()
    assert not [p for p in world.oh.root.iterdir() if p.name.endswith(".tmp")]


def test_writers_in_two_threads_keep_every_invite(world):
    import threading
    home = join.JoinHome(world.oh.root)
    invites.make(world.oh.root, "first")
    stale = entry_of(world, "first")
    names = [f"n{i}" for i in range(12)]
    errors = []

    def write(name):
        try:
            join.save_entry(home, name, {**stale, "invite": name * 4})
        except Exception as e:   # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=write, args=(n,)) for n in names]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert set(json.loads((world.oh.root / "join.json").read_text())["invites"]) == {"first", *names}


# ---- git mode (`start --share git`): the form's code is the rj2 code, and it needs the bridge ---------------

GIT_URL = "https://github.com/clipboard-team/clipboard.git"


def as_git_owner(world):
    """Make the owner's `start.json` say `share: git` with the kept repo address, as `start --share git` writes it."""
    saved = json.loads(world.oh.state.read_text())
    start.write_json(world.oh.state, {**saved, "share": "git", "git_url": GIT_URL, "git_store": str(world.oh.plan)})


@pytest.fixture
def bridge(world):
    """A process whose command line is what `bridge_pid` looks for, and a `bridge.json` that says it is up."""
    import subprocess
    import sys
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "bridge.py", "--git-store", str(world.oh.plan), "--mine", "x"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        start.write_json(world.oh.bridge, {"up": True, "pid": proc.pid})
        yield proc
    finally:
        proc.kill()
        proc.wait()


def test_in_git_mode_the_form_makes_the_rj2_code_with_the_repo_address(world, bridge):
    as_git_owner(world)
    got = invites.make(world.oh.root, "emma-claude", github="emma-gh", person="emma")
    assert got["code"].startswith("rj2.") and got["line"] == f"{join.script_line()} {got['code']} --github emma-gh --person emma"
    parsed = join.parse_code(got["code"])
    assert parsed["transport"] == "git" and parsed["repo"] == GIT_URL and parsed["copy"] == "emma-claude"
    assert parsed["invite"] == entry_of(world, "emma-claude")["invite"]
    if switches.is_on("join_paths", world.oh.copy):
        assert f"--join {got['code']} --github emma-gh --person emma" in got["install_line"]
    listed = invites.state(world.oh.root)   # the list gives the same line for the same invite
    assert listed[0]["line"] == got["line"]


def test_in_git_mode_with_the_bridge_not_running_the_form_makes_nothing_in_one_line(world):
    as_git_owner(world)
    with pytest.raises(invites.InviteError) as caught:
        invites.make(world.oh.root, "emma-claude")
    assert str(caught.value) == invites.BRIDGE_DOWN and "\n" not in invites.BRIDGE_DOWN
    assert "bridge" in invites.BRIDGE_DOWN and "start" in invites.BRIDGE_DOWN
    assert not (world.oh.root / "join.json").exists() or "emma-claude" not in json.loads((world.oh.root / "join.json").read_text()).get("invites", {})
    start.write_json(world.oh.bridge, {"up": True, "pid": 999999})   # a file that says up, with no such process
    with pytest.raises(invites.InviteError, match="bridge"):
        invites.make(world.oh.root, "emma-claude")


def test_folder_mode_still_makes_the_rj1_code_and_needs_no_bridge(world):
    got = invites.make(world.oh.root, "emma-claude")
    assert got["code"].startswith("rj1.") and join.parse_code(got["code"])["transport"] == "folder"


def test_an_rj1_code_is_made_byte_for_byte_as_main_makes_it(world):
    from gatekeeper import invitecodes
    sha = "ab" * 32
    body = ".".join(["rj1", invitecodes.base64.urlsafe_b64encode(keys._raw(world.public)).decode().rstrip("="), sha, "emma-laptop", "0123456789abcdef"])
    want = f"{body}.{invitecodes._checksum(body)}"   # main's make_code, written out
    assert invitecodes.make_code(world.public, sha, "emma-laptop", "0123456789abcdef") == want
    assert join.make_code(world.public, sha, "emma-laptop", "0123456789abcdef") == want


def test_an_rj2_code_round_trips_through_make_parse_and_the_pasted_line(world):
    from gatekeeper import invitecodes
    sha = "ab" * 32
    code = invitecodes.make_code(world.public, sha, "emma-laptop", "0123456789abcdef", GIT_URL)
    assert code.startswith("rj2.")
    parsed = invitecodes.parse_code(code)
    assert (parsed["transport"], parsed["repo"], parsed["invite"], parsed["copy"]) == ("git", GIT_URL, "0123456789abcdef", "emma-laptop")
    entry = {"github": "emma-gh", "person": "emma"}
    for text in (code, f"join {code} --github emma-gh --person emma", invitecodes.install_line(code, "emma-laptop", entry),
                 invitecodes.invite_line(code, "emma-laptop", entry)):
        got = invitecodes.parse_join_line(text)
        assert got["code"] == code and got["copy"] == "emma-laptop"
    with pytest.raises(invitecodes.JoinError):   # the repo address is checked: a token in it is refused
        invitecodes.parse_code(invitecodes.make_code(world.public, sha, "emma-laptop", "0123456789abcdef", "https://user:token@github.com/a/b.git"))
