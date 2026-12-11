"""The team's release (docs/releases.md, "The team's release"): the invite codes name the owner's release, each laptop's
signed release marker, and `desktop release HOME`. Offline, temporary folders only."""

import json
import os
import time
from pathlib import Path

import pytest

from gatekeeper import copy as copy_mod, desktop, invitecodes, keys, release, teamrelease
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.invitecodes import JoinError
from test_changes import HELPER_ALLOW, b64

REPO = Path(__file__).resolve().parent.parent
TAG, OTHER_TAG, COMMIT = "v1.2.0", "v1.3.0", "b" * 40
INVITE = "0123456789abcdef"
URL = "https://github.com/jonathan/team.git"


def code_for(key, release_ref=None, repo=None):
    return invitecodes.make_code(key, "a" * 64, "emma-laptop", INVITE, repo, "all-nighter/records/" if repo else None,
                                 release_ref, "jonathan-laptop" if release_ref else None)


# ---- the codes ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("repo", [None, URL])
@pytest.mark.parametrize("ref", [TAG, COMMIT])
def test_a_code_carries_the_owners_release_and_copy_either_way(repo, ref):
    public = keys.generate_keypair()[1]
    parsed = invitecodes.parse_code(code_for(public, ref, repo))
    assert (parsed["release"], parsed["owner_copy"], parsed["invite"], parsed["repo"]) == (ref, "jonathan-laptop", INVITE, repo)
    assert parsed["transport"] == ("git" if repo else "folder") and parsed["copy"] == "emma-laptop"


@pytest.mark.parametrize("repo", [None, URL])
def test_a_code_made_before_codes_named_a_release_still_reads(repo):
    public = keys.generate_keypair()[1]
    parsed = invitecodes.parse_code(code_for(public, None, repo))
    assert parsed["release"] is None and parsed["owner_copy"] is None and parsed["invite"] == INVITE


def test_a_code_whose_release_is_not_a_tag_or_a_commit_is_not_a_code():
    public = keys.generate_keypair()[1]
    for bad in ("main", "v1.2", "v1.2.0-rc1", "--upload-pack=x"):
        with pytest.raises(invitecodes.StartError):
            code_for(public, bad)
    good = code_for(public, TAG)
    body, _dot, _check = good.rpartition(".")
    forged = body.replace(TAG.encode().hex(), "main".encode().hex()) + "." + invitecodes._checksum(body.replace(TAG.encode().hex(), "main".encode().hex()))
    with pytest.raises(JoinError):
        invitecodes.parse_code(forged)


@pytest.mark.parametrize("repo", [None, URL])
def test_the_install_line_names_the_release_before_the_join(repo):
    public = keys.generate_keypair()[1]
    code = code_for(public, TAG, repo)
    line = invitecodes.install_line(code, "emma-laptop", {})
    assert line.endswith(f"| bash -s -- --release {TAG} --join {code}")
    assert invitecodes.parse_join_line(line)["code"] == code
    plain = invitecodes.install_line(code_for(public, None, repo), "emma-laptop", {})
    assert "--release" not in plain and "bash -s -- --join " in plain


def test_an_install_line_with_a_release_that_is_not_one_is_refused():
    public = keys.generate_keypair()[1]
    code = code_for(public, TAG)
    line = invitecodes.install_line(code, "emma-laptop", {}).replace(f"--release {TAG}", "--release main")
    with pytest.raises(JoinError):
        invitecodes.parse_join_line(line)


def test_the_updating_line_is_the_kits_own_installer():
    assert invitecodes.install_script_line(Path("/nowhere")).endswith("/install.sh")


# ---- the marker ---------------------------------------------------------------------------------------

def slip_text(helper, copy, public):
    lines = "".join(f'  "{a}",\n' for a in HELPER_ALLOW)
    return f'helper = "{helper}"\nversion = 1\nkey = "{b64(public)}"\ncopy = "{copy}"\nallow = [\n{lines}]\n'.encode()


class Team:
    """Two copies on the team's kinds, each holding its own helper key and both helpers' slips."""

    def __init__(self, tmp_path):
        self.owner_private, owner_public = keys.generate_keypair()
        pub = tmp_path / "owner.pub"
        keys.save_public_key(owner_public, pub)
        self.tmp = tmp_path
        self.dirs, self.helper_key = {}, {}
        for name in ("jonathan-laptop", "emma-laptop"):
            self.dirs[name] = init_copy(tmp_path / name, name, pub, REPO / "kinds" / "team.toml")
            self.helper_key[name] = copy_mod.create_helper_key(Copy.open(self.dirs[name]), name + "-helper")
        for target in self.dirs:
            for name, public in self.helper_key.items():
                self.install(target, name, public)
        self.shared = tmp_path / "shared"

    def install(self, target, name, public):
        data = slip_text(name + "-helper", name, public)
        install_slip(Copy.open(self.dirs[target]), data, keys.sign(self.owner_private, data))

    def copy(self, name):
        return Copy.open(self.dirs[name])


@pytest.fixture
def team(tmp_path):
    return Team(tmp_path)


def test_a_marker_is_written_signed_and_read_by_another_laptop(team):
    path = teamrelease.write_marker(team.copy("jonathan-laptop"), "jonathan-laptop-helper", team.shared, TAG)
    assert path == team.shared / "release" / "jonathan-laptop.json"
    data = json.loads(path.read_text())
    assert data["copy"] == "jonathan-laptop" and data["release"] == TAG and data["helper"] == "jonathan-laptop-helper" and data["sig"]
    assert teamrelease.read_marker(team.copy("emma-laptop"), team.shared, "jonathan-laptop") == TAG


def test_a_marker_that_says_the_same_release_is_left_alone_and_a_new_release_replaces_it(team):
    mine, helper = team.copy("jonathan-laptop"), "jonathan-laptop-helper"
    path = teamrelease.write_marker(mine, helper, team.shared, TAG)
    first = path.read_text()
    os.utime(path, (1, 1))
    teamrelease.write_marker(mine, helper, team.shared, TAG)
    assert path.read_text() == first and path.stat().st_mtime == 1
    teamrelease.write_marker(mine, helper, team.shared, OTHER_TAG)
    assert teamrelease.read_marker(team.copy("emma-laptop"), team.shared, "jonathan-laptop") == OTHER_TAG


def test_a_marker_is_taken_only_when_the_laptops_helper_slip_checks_it(team):
    teamrelease.write_marker(team.copy("jonathan-laptop"), "jonathan-laptop-helper", team.shared, TAG)
    path = team.shared / "release" / "jonathan-laptop.json"
    good = json.loads(path.read_text())
    emma = team.copy("emma-laptop")
    read = lambda: teamrelease.read_marker(emma, team.shared, "jonathan-laptop")  # noqa: E731
    assert read() == TAG
    # the release changed after signing
    path.write_text(json.dumps({**good, "release": OTHER_TAG}))
    assert read() is None
    # signed by the other laptop's helper, claiming to be this one
    other_key = copy_mod.load_helper_key(emma, "emma-laptop-helper")
    forged = {**good, "release": OTHER_TAG}
    forged["sig"] = keys.sign(other_key, teamrelease._signed_text("jonathan-laptop", OTHER_TAG, good["at"]))
    path.write_text(json.dumps(forged))
    assert read() is None
    # a release name that is not a tag or a commit, even correctly signed
    mine = copy_mod.load_helper_key(team.copy("jonathan-laptop"), "jonathan-laptop-helper")
    for bad in ("main", "--upload-pack=x", "v1.2"):
        path.write_text(json.dumps({**good, "release": bad, "sig": keys.sign(mine, teamrelease._signed_text("jonathan-laptop", bad, good["at"]))}))
        assert read() is None
    # a file that is not JSON, a file that is too big, a marker named for another copy
    path.write_text("not json")
    assert read() is None
    path.write_text(json.dumps({**good, "pad": "x" * 5000}))
    assert read() is None
    path.write_text(json.dumps({**good, "copy": "emma-laptop"}))
    assert read() is None
    path.write_text(json.dumps(good))
    assert read() == TAG


def test_a_marker_from_a_laptop_with_no_slip_here_is_ignored(team, tmp_path):
    other_private, other_public = keys.generate_keypair()
    pub = tmp_path / "o2.pub"
    keys.save_public_key(other_public, pub)
    stranger = Copy.open(init_copy(tmp_path / "stranger", "stranger-laptop", pub, REPO / "kinds" / "team.toml"))
    copy_mod.create_helper_key(stranger, "stranger-laptop-helper")
    teamrelease.write_marker(stranger, "stranger-laptop-helper", team.shared, TAG)
    assert (team.shared / "release" / "stranger-laptop.json").exists()
    assert teamrelease.read_marker(team.copy("emma-laptop"), team.shared, "stranger-laptop") is None


def test_no_marker_is_written_without_a_helper_key_or_with_a_bad_release(team, tmp_path):
    pub = tmp_path / "owner.pub"
    bare = Copy.open(init_copy(tmp_path / "bare", "bare-laptop", pub, REPO / "kinds" / "team.toml"))
    assert teamrelease.write_marker(bare, "bare-laptop-helper", team.shared, TAG) is None
    assert teamrelease.write_marker(team.copy("jonathan-laptop"), "jonathan-laptop-helper", team.shared, "main") is None
    assert not (team.shared / "release").exists()


# ---- desktop release HOME -------------------------------------------------------------------------------

def make_home(team, root, kind, project=None):
    """A home folder for `emma-laptop` that knows `jonathan-laptop` as the owner."""
    root.mkdir()
    (root / "copy").symlink_to(team.dirs["emma-laptop"])
    (root / "shared").symlink_to(team.shared)
    data = {"copy": "emma-laptop", "owner_copy": "jonathan-laptop", "project": project}
    (root / f"{kind}.json").write_text(json.dumps(data))
    return root


@pytest.fixture(autouse=True)
def no_real_github(monkeypatch):
    """`release.same` on the real repo would fetch a tag from its origin: names are compared as text here."""
    monkeypatch.setattr(release, "same", lambda a, b, kit=release.REPO: a == b)


def test_release_says_behind_when_the_owners_marker_names_another_release(team, tmp_path, monkeypatch):
    monkeypatch.setattr(release, "ref_of", lambda kit=release.REPO: TAG)
    home = make_home(team, tmp_path / "home", "join")
    owner = team.copy("jonathan-laptop")
    assert teamrelease.status(home) == {"team": None, "have": TAG, "owner": False, "behind": False, "quiet": True, "words": ""}
    teamrelease.write_marker(owner, "jonathan-laptop-helper", team.shared, TAG)
    assert teamrelease.status(home)["team"] == TAG and teamrelease.status(home)["behind"] is False
    teamrelease.write_marker(owner, "jonathan-laptop-helper", team.shared, OTHER_TAG)
    assert teamrelease.status(home) == {"team": OTHER_TAG, "have": TAG, "owner": False, "behind": True, "quiet": True,
                                        "words": f"Your team is on All-Nighter {OTHER_TAG}: Update"}
    teamrelease.write_marker(owner, "jonathan-laptop-helper", team.shared, COMMIT)
    assert teamrelease.status(home)["words"] == f"Your team is on a development copy ({COMMIT[:7]}): Update"


def test_release_command_prints_the_json(team, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release, "ref_of", lambda kit=release.REPO: TAG)
    home = make_home(team, tmp_path / "home", "join")
    teamrelease.write_marker(team.copy("jonathan-laptop"), "jonathan-laptop-helper", team.shared, OTHER_TAG)
    assert desktop.main(["release", str(home)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"team", "have", "owner", "behind", "quiet", "words"} and out["behind"] is True and out["team"] == OTHER_TAG


def test_a_home_with_no_owner_copy_named_has_no_team_release(team, tmp_path, monkeypatch):
    monkeypatch.setattr(release, "ref_of", lambda kit=release.REPO: TAG)
    home = make_home(team, tmp_path / "home", "join")
    (home / "join.json").write_text(json.dumps({"copy": "emma-laptop", "project": None}))
    teamrelease.write_marker(team.copy("jonathan-laptop"), "jonathan-laptop-helper", team.shared, OTHER_TAG)
    assert teamrelease.status(home)["team"] is None and teamrelease.status(home)["behind"] is False


def test_quiet_is_false_while_a_helpers_hook_ran_in_the_last_ten_minutes(tmp_path):
    project = tmp_path / "project"
    state = project / ".claude" / "relate-hooks"
    state.mkdir(parents=True)
    assert teamrelease.quiet(str(project)) is True and teamrelease.quiet(None) is True
    session = state / "abc.json"
    session.write_text("{}")
    assert teamrelease.quiet(str(project)) is False
    old = time.time() - teamrelease.QUIET_SECONDS - 5
    os.utime(session, (old, old))
    assert teamrelease.quiet(str(project)) is True
    (state / "install.json").write_text("{}")   # not a session
    assert teamrelease.quiet(str(project)) is True


# ---- an old signed marker put back, and the quiet rule ---------------------------------------------------

def test_an_old_signed_marker_put_back_is_ignored_once_a_newer_one_was_taken(team):
    mine = copy_mod.load_helper_key(team.copy("jonathan-laptop"), "jonathan-laptop-helper")
    path = team.shared / "release" / "jonathan-laptop.json"
    path.parent.mkdir(parents=True)

    def signed(ref, at):
        return {"copy": "jonathan-laptop", "release": ref, "at": at, "helper": "jonathan-laptop-helper",
                "sig": keys.sign(mine, teamrelease._signed_text("jonathan-laptop", ref, at))}

    old, new = signed(TAG, "2026-12-01T00:00:00Z"), signed(OTHER_TAG, "2026-12-02T00:00:00Z")
    emma = team.copy("emma-laptop")
    read = lambda: teamrelease.read_marker(emma, team.shared, "jonathan-laptop")  # noqa: E731
    path.write_text(json.dumps(old))
    assert read() == TAG
    path.write_text(json.dumps(new))
    assert read() == OTHER_TAG
    path.write_text(json.dumps(old))   # the old marker, validly signed, put back
    assert read() is None
    path.write_text(json.dumps(new))
    assert read() == OTHER_TAG
    path.write_text(json.dumps(signed(COMMIT, "2026-12-03T00:00:00Z")))
    assert read() == COMMIT


def test_quiet_looks_at_the_hook_sessions_of_every_worktree_of_the_project(tmp_path):
    import subprocess
    main = tmp_path / "main"
    main.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "x"],
                 ["worktree", "add", "-q", str(tmp_path / "other"), "-b", "side"]):
        subprocess.run(["git", "-C", str(main), *args], check=True, capture_output=True, env=env)
    assert teamrelease.quiet(str(main)) is True
    state = tmp_path / "other" / ".claude" / "relate-hooks"
    state.mkdir(parents=True)
    session = state / "abc.json"
    session.write_text("{}")
    assert teamrelease.quiet(str(main)) is False   # a helper in another worktree is mid-step
    old = time.time() - 300   # five minutes ago: still mid-step; ten is the line
    os.utime(session, (old, old))
    assert teamrelease.quiet(str(main)) is False
    assert teamrelease.QUIET_SECONDS == 600
    old = time.time() - 605
    os.utime(session, (old, old))
    assert teamrelease.quiet(str(main)) is True
