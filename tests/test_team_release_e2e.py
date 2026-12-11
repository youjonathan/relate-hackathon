"""The app brings itself to the team's release, from the Python side (docs/releases.md, "The team's release"): two kit
checkouts at two tags, cloned from a local bare repo in temporary folders; `join` from the older kit to an owner on the
newer says `release` and exits 3, and goes through once the kit is checked out at the team's tag (what the app's update
does); the same from newer to older; and an owner whose marker moves to a new release makes `desktop release HOME` say
behind. No install, no network, no real key or keychain."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import invitecodes, keys, release, teamrelease
from test_team_release import Team, make_home  # noqa: F401  (Team is the owner and teammate copies)

REPO = Path(__file__).resolve().parent.parent
OLD, NEW = "v1.0.0", "v1.1.0"
KINDS_SHA = __import__("hashlib").sha256((REPO / "kinds" / "team.toml").read_bytes()).hexdigest()


def git(cwd, *args, env):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()


class Kits:
    """A bare remote with two tagged commits of the kit's code, and the folders this test checks them out in."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        (tmp_path / "home").mkdir()
        self.env = {"HOME": str(tmp_path / "home"), "PATH": os.environ["PATH"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null",
                    "DO_NOT_TRACK": "1"}
        work = tmp_path / "work"
        work.mkdir()
        git(work, "init", "-q", "-b", "main", env=self.env)
        shutil.copytree(REPO / "src", work / "src", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "kinds", work / "kinds")
        self.bare = tmp_path / "remote.git"
        git(tmp_path, "init", "-q", "--bare", str(self.bare), env=self.env)
        git(work, "remote", "add", "origin", str(self.bare), env=self.env)
        for tag in (OLD, NEW):
            (work / "VERSION").write_text(tag)
            git(work, "add", ".", env=self.env)
            git(work, "commit", "-q", "-m", tag, env=self.env)
            git(work, "tag", tag, env=self.env)
        git(work, "push", "-q", "origin", "main", "--tags", env=self.env)

    def kit(self, name, tag):
        folder = self.tmp / name
        git(self.tmp, "clone", "-q", str(self.bare), str(folder), env=self.env)
        self.checkout(folder, tag)
        return folder

    def checkout(self, folder, tag):
        git(folder, "checkout", "-q", "--detach", tag, env=self.env)

    def run(self, kit, module, *args, home=None):
        env = {**self.env, "PYTHONPATH": str(kit / "src")}
        if home is not None:
            env["HOME"] = str(home)
        return subprocess.run([sys.executable, "-m", module, *args], cwd=self.tmp, env=env, capture_output=True, text=True, timeout=180)


@pytest.fixture
def kits(tmp_path):
    return Kits(tmp_path)


def owner_code(release_ref):
    """The code an owner on `release_ref` makes (the kit's own `make_code`; nothing of the owner's machine is needed)."""
    public = keys.generate_keypair()[1]
    return invitecodes.make_code(public, KINDS_SHA, "emma-laptop", "0123456789abcdef", None, None, release_ref, "jonathan-laptop")


def events_of(out):
    return [json.loads(line) for line in out.splitlines() if line.strip()]


@pytest.mark.parametrize("have, team", [(OLD, NEW), (NEW, OLD)])
def test_a_join_from_a_kit_on_another_release_says_release_makes_nothing_and_goes_through_after_the_update(kits, tmp_path, have, team):
    kit = kits.kit("kit", have)
    code = owner_code(team)
    joiner_home = tmp_path / "emma-home"
    joiner_home.mkdir()

    # the kit is on another release: one event, exit 3, nothing made
    first = kits.run(kit, "gatekeeper.join", code, "--events", "--no-project", home=joiner_home)
    assert first.returncode == 3, first.stderr
    found = events_of(first.stdout)
    assert found == [{"event": "release", "team": team, "have": have, "words": f"Your team is on All-Nighter {team}: Update"}]
    assert not (joiner_home / ".local").exists()

    # the same words and the line that updates, for a person at a terminal
    plain = kits.run(kit, "gatekeeper.join", code, "--no-project", home=joiner_home)
    assert plain.returncode == 3
    assert f"Your team is on All-Nighter {team}: Update" in plain.stdout
    assert f"install.sh --release {team}" in plain.stdout and "Nothing was made" in plain.stdout
    assert not (joiner_home / ".local").exists()

    # the app updates the kit to the team's release (here: the checkout); the same join line goes through
    kits.checkout(kit, team)
    second = kits.run(kit, "gatekeeper.join", code, "--events", "--request-only", "--no-project", "--person", "emma", home=joiner_home)
    assert second.returncode == 0, second.stdout + second.stderr
    assert all(e["event"] != "release" for e in events_of(second.stdout))
    assert {"event": "requested"} in events_of(second.stdout)   # the join made its request


def test_a_development_copy_is_named_by_its_commit_and_a_code_without_a_release_still_joins(kits, tmp_path):
    kit = kits.kit("kit", OLD)
    commit = git(kit, "rev-parse", f"{NEW}^{{commit}}", env=kits.env)
    joiner_home = tmp_path / "emma-home"
    joiner_home.mkdir()
    # an owner on a development copy names its full commit id; the kit at a tag is told apart from it
    result = kits.run(kit, "gatekeeper.join", owner_code(commit), "--events", "--no-project", home=joiner_home)
    assert result.returncode == 3
    assert events_of(result.stdout) == [{"event": "release", "team": commit, "have": OLD,
                                         "words": f"Your team is on a development copy ({commit[:7]}): Update"}]
    # a code made before codes named a release goes through whatever the kit is on
    public = keys.generate_keypair()[1]
    old_code = invitecodes.make_code(public, KINDS_SHA, "emma-laptop", "0123456789abcdef")
    result = kits.run(kit, "gatekeeper.join", old_code, "--events", "--request-only", "--no-project", "--person", "emma", home=joiner_home)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_code_with_no_release_and_other_kinds_says_the_team_is_on_another_version(kits, tmp_path):
    kit = kits.kit("kit", OLD)
    public = keys.generate_keypair()[1]
    code = invitecodes.make_code(public, "f" * 64, "emma-laptop", "0123456789abcdef")
    result = kits.run(kit, "gatekeeper.join", code, "--no-project", home=tmp_path)
    assert result.returncode == 1
    assert "another version of All-Nighter" in result.stderr and "new invite" in result.stderr
    assert "same commit" not in result.stderr


def test_an_owner_whose_marker_moves_to_a_new_release_makes_desktop_release_say_behind(kits, tmp_path):
    kit = kits.kit("kit", OLD)
    (tmp_path / "team").mkdir()
    team = Team(tmp_path / "team")
    home = make_home(team, tmp_path / "emma-home", "join")
    owner, helper = team.copy("jonathan-laptop"), "jonathan-laptop-helper"

    def ask():
        done = kits.run(kit, "gatekeeper.desktop", "release", str(home))
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    assert ask() == {"team": None, "have": OLD, "owner": False, "behind": False, "quiet": True, "words": ""}
    teamrelease.write_marker(owner, helper, team.shared, OLD)
    now = ask()
    assert now["team"] == OLD and now["have"] == OLD and now["behind"] is False and now["words"] == ""
    teamrelease.write_marker(owner, helper, team.shared, NEW)   # the owner moved the project to a new release
    now = ask()
    assert now == {"team": NEW, "have": OLD, "owner": False, "behind": True, "quiet": True, "words": f"Your team is on All-Nighter {NEW}: Update"}
    kits.checkout(kit, NEW)   # the app updated this laptop
    assert ask()["behind"] is False


def test_a_git_mode_teammate_names_the_owners_release_through_the_bridge(kits, tmp_path):
    kit = kits.kit("kit", OLD)
    (tmp_path / "team").mkdir()
    team = Team(tmp_path / "team")
    home = make_home(team, tmp_path / "emma-home", "join")   # emma's shared folder is team.shared
    owner_shared = tmp_path / "owner-shared"
    owner_shared.mkdir()
    teamrelease.write_marker(team.copy("jonathan-laptop"), "jonathan-laptop-helper", owner_shared, NEW)
    remote = tmp_path / "remote-records.git"
    git(tmp_path, "init", "-q", "--bare", str(remote), env=kits.env)
    bridge = REPO / "tools" / "shared-bridge" / "bridge.py"

    def run_bridge(shared, copy_name):
        Path(shared).mkdir(exist_ok=True)
        done = subprocess.run([sys.executable, str(bridge), str(shared), f"git:file://{remote}", "--mine", copy_name,
                               "--git-store", str(tmp_path / f"store-{copy_name}.git"), "--home-id", f"home-{copy_name}-0001", "--owner-pub", str(team.tmp / "owner.pub"),
                               "--python", sys.executable, "--log", str(tmp_path / f"log-{copy_name}"), "--once"],
                              env=kits.env, capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr

    def ask():
        done = kits.run(kit, "gatekeeper.desktop", "release", str(home))
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    assert ask()["team"] is None
    for who in (owner_shared, "jonathan-laptop"), (team.shared, "emma-laptop"), (owner_shared, "jonathan-laptop"), (team.shared, "emma-laptop"):
        run_bridge(*who)
    now = ask()
    assert now["team"] == NEW and now["have"] == OLD and now["behind"] is True


def test_a_tag_and_the_commit_it_names_are_one_release_and_the_join_goes_through(kits, tmp_path):
    kit = kits.kit("kit", OLD)
    commit = git(kit, "rev-parse", f"{OLD}^{{commit}}", env=kits.env)
    other = git(kit, "rev-parse", f"{NEW}^{{commit}}", env=kits.env)
    assert release.same(OLD, commit, kit) and release.same(commit, OLD, kit) and release.same(OLD, OLD, kit)
    assert not release.same(OLD, NEW, kit) and not release.same(OLD, other, kit)
    assert not release.same(OLD, "v9.9.9", kit) and not release.same("c" * 40, OLD, kit)   # cannot be resolved: different
    # the owner names the commit id, the joiner is at the same commit with the tag: nothing is behind
    joiner_home = tmp_path / "emma-home"
    joiner_home.mkdir()
    result = kits.run(kit, "gatekeeper.join", owner_code(commit), "--events", "--request-only", "--no-project", "--person", "emma",
                      home=joiner_home)
    assert result.returncode == 0, result.stdout + result.stderr
    assert all(e["event"] != "release" for e in events_of(result.stdout))
    # a tag the kit does not know yet is fetched to be resolved
    git(kit, "tag", "-d", NEW, env=kits.env)
    assert release.same(NEW, other, kit)


def test_an_owners_marker_follows_the_kit_and_only_the_teammate_is_behind(kits, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from gatekeeper import always_on
    owner_kit, mate_kit = kits.kit("owner-kit", OLD), kits.kit("mate-kit", OLD)
    (tmp_path / "team").mkdir()
    team = Team(tmp_path / "team")
    kit_of = {"now": owner_kit}
    real_ref_of = release.ref_of
    monkeypatch.setattr(release, "ref_of", lambda kit=None: real_ref_of(kit_of["now"]))
    owner_home = tmp_path / "owner-home"
    owner_home.mkdir()
    (owner_home / "copy").symlink_to(team.dirs["jonathan-laptop"])
    (owner_home / "shared").symlink_to(team.shared)
    (owner_home / "start.json").write_text(json.dumps({"copy": "jonathan-laptop", "project": None}))
    mate_home = make_home(team, tmp_path / "emma-home", "join")
    up = SimpleNamespace(copy=team.copy("jonathan-laptop"), helper="jonathan-laptop-helper", shared=team.shared)

    teamrelease.write_marker(up.copy, up.helper, up.shared)   # `up` starts at v1.0.0
    started = release.ref_of()
    monkeypatch.setattr(always_on, "kit_ready", lambda kit, timeout=30.0: True)
    assert started == OLD and always_on.follow_kit(up, started, owner_kit) is False
    kits.checkout(owner_kit, NEW)   # the owner moves the project to v1.1.0 (no marker written by hand)
    assert always_on.follow_kit(up, started, owner_kit) is True
    owner = teamrelease.status(owner_home)
    assert owner["team"] == NEW and owner["have"] == NEW and owner["owner"] is True and owner["behind"] is False
    # the owner's kit and marker disagree: still not behind, it is the owner
    kit_of["now"] = mate_kit
    stale_owner = teamrelease.status(owner_home)
    assert stale_owner["team"] == NEW and stale_owner["have"] == OLD and stale_owner["behind"] is False
    mate = teamrelease.status(mate_home)
    assert mate["team"] == NEW and mate["have"] == OLD and mate["owner"] is False and mate["behind"] is True



def make_ready_kit(root, python_body="exit 0", stamp=True):
    """A folder shaped like a set-up kit: requirements.txt, and a `.venv/bin/python` that is a small script."""
    import hashlib
    (root / ".venv" / "bin").mkdir(parents=True)
    (root / "requirements.txt").write_text("pinned==1.0\n")
    py = root / ".venv" / "bin" / "python"
    py.write_text(f"#!/bin/sh\n{python_body}\n")
    py.chmod(0o755)
    if stamp:
        (root / ".venv" / ".requirements-sha256").write_text(hashlib.sha256(b"pinned==1.0\n").hexdigest() + "\n")
    return root


def test_a_kit_is_ready_only_with_its_python_running_the_code_and_the_pinned_packages(tmp_path):
    from gatekeeper import always_on
    assert always_on.kit_ready(make_ready_kit(tmp_path / "ready")) is True
    assert always_on.kit_ready(tmp_path / "no-venv-at-all") is False
    (tmp_path / "half").mkdir()
    (tmp_path / "half" / "requirements.txt").write_text("pinned==1.0\n")
    assert always_on.kit_ready(tmp_path / "half") is False   # .venv deleted by ./setup, not made yet
    assert always_on.kit_ready(make_ready_kit(tmp_path / "unstamped", stamp=False)) is False
    stale = make_ready_kit(tmp_path / "stale")
    (stale / "requirements.txt").write_text("pinned==2.0\n")
    assert always_on.kit_ready(stale) is False   # requirements changed, packages not yet installed
    assert always_on.kit_ready(make_ready_kit(tmp_path / "broken", python_body="exit 1")) is False   # import fails


def test_up_does_not_follow_a_kit_that_is_not_ready_and_does_not_follow_a_rename(kits, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from gatekeeper import always_on
    kit = kits.kit("kit", OLD)
    (tmp_path / "team").mkdir()
    team = Team(tmp_path / "team")
    up = SimpleNamespace(copy=team.copy("jonathan-laptop"), helper="jonathan-laptop-helper", shared=team.shared)
    seen = []
    monkeypatch.setattr(teamrelease, "write_marker", lambda *a, **k: seen.append(a))
    commit = git(kit, "rev-parse", f"{OLD}^{{commit}}", env=kits.env)
    # a new tag on the same commit, or the commit id for the tag, is no move, even with a kit that is ready
    monkeypatch.setattr(always_on, "kit_ready", lambda kit, timeout=30.0: True)
    assert always_on.follow_kit(up, OLD, kit) is False
    assert always_on.follow_kit(up, commit, kit) is False
    git(kit, "tag", "v1.0.1", env=kits.env)
    monkeypatch.setattr(release, "ref_of", lambda k=None: "v1.0.1")
    assert always_on.follow_kit(up, OLD, kit) is False and seen == []
    # the kit moved but is not ready: nothing stops, nothing is written, the next look tries again
    kits.checkout(kit, NEW)
    monkeypatch.setattr(release, "ref_of", lambda k=None: NEW)
    monkeypatch.setattr(always_on, "kit_ready", lambda kit, timeout=30.0: False)
    assert always_on.follow_kit(up, OLD, kit) is False and seen == []
    monkeypatch.setattr(always_on, "kit_ready", lambda kit, timeout=30.0: True)
    assert always_on.follow_kit(up, OLD, kit) is True and len(seen) == 1


def test_a_failing_restart_is_said_and_up_carries_on(tmp_path, monkeypatch, capsys):
    from gatekeeper import always_on
    (tmp_path / "team").mkdir()
    team = Team(tmp_path / "team")
    monkeypatch.setattr(always_on, "RELEASE_LOOK", 0.0)
    calls = []

    def follow(up, started, kit=None):
        calls.append(1)
        if len(calls) == 1:
            return True
        up.stop_event.set()   # the second run (the one that carried on) is asked to close
        return False

    def failing_exec():
        raise OSError("no such file")
    monkeypatch.setattr(always_on, "follow_kit", follow)
    monkeypatch.setattr(always_on, "reexec", failing_exec)
    code = always_on.run(team.dirs["jonathan-laptop"], team.shared, "jonathan-laptop-helper", 3600.0)
    err = capsys.readouterr().err
    assert code == 0 and len(calls) == 2
    assert "could not start again on the new release" in err and "carrying on" in err
