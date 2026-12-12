"""Git mode is the default when the project has a remote (docs/start.md, docs/sync.md): the default, the records branch
prefix in codes and in the bridge, and the functions of `gatekeeper.share`. Real git on local folders; a local bare
repository stands in for GitHub; nothing reaches the network."""

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import desktop, invitecodes, keys, share, start
from test_start_git import PASSPHRASE, START, Run, git
from test_shared_bridge_git import BRIDGE, ENV, World as BridgeWorld

PREFIX, LEGACY = invitecodes.DEFAULT_PREFIX, invitecodes.LEGACY_PREFIX
KINDS = "ab" * 32


def repo(tmp_path, name="project", origin=None):
    p = tmp_path / name
    p.mkdir()
    git("init", "-q", "-b", "main", cwd=p)
    (p / "README.txt").write_text("a project\n")
    git("add", "README.txt", cwd=p)
    git("commit", "-q", "-m", "first", cwd=p)
    if origin:
        git("remote", "add", "origin", origin, cwd=p)
    return p


@pytest.fixture
def bare(tmp_path):
    b = tmp_path / "remote.git"
    git("init", "--bare", "-q", "-b", "main", str(b))
    return b


# ---- the default ----------------------------------------------------------------------------------------

def test_default_share_is_git_with_an_origin_and_folder_without(tmp_path, bare):
    assert share.default_share(repo(tmp_path, "a", f"file://{bare}")) == "git"
    assert share.default_share(repo(tmp_path, "b")) == "folder"
    assert share.default_share(tmp_path / "not-a-folder") == "folder"


def start_run(tmp_path, project, *extra, home_name="kit", saved=None):
    """A `start` that stops early on a taken port, after it has chosen how the team shares: what was printed. `saved`: a
    `start.json` (without its port) written first, as an earlier run would have left it."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        home = tmp_path / home_name
        if saved is not None:
            home.mkdir(exist_ok=True)
            (home / "start.json").write_text(json.dumps({
                "version": 1, "project": str(project.resolve()), "person": "jonathan", "copy": "jonathan-laptop",
                "helper": "jonathan-laptop-helper", "port": port, "key": str(tmp_path / "owner" / "owner.key"), "mode": "tell",
                "home": str(home), "copy_dir": str(home / "copy"), "shared": str(home / "shared"), **saved}))
        fake = tmp_path / "fakehome"
        fake.mkdir(exist_ok=True)
        r = Run(START, ["--person", "jonathan", "--key", str(tmp_path / "owner" / "owner.key"), "--home", str(home),
                        "--port", str(port), "--no-open", *extra], project, fake)
        try:
            code, out = r.finish(timeout=120)
        finally:
            r.abandon()
    return code, " ".join(out.split())


def test_start_with_an_origin_and_no_share_runs_git_mode(tmp_path, bare):
    code, out = start_run(tmp_path, repo(tmp_path, "p", f"file://{bare}"))
    assert f"Git mode: the team's plan will travel on branches named {PREFIX}<copy>" in out and "a folder on this laptop" not in out, out


def test_start_with_no_origin_runs_folder_mode_and_says_so_once(tmp_path):
    code, out = start_run(tmp_path, repo(tmp_path))
    assert "Git mode" not in out and out.count("Your team shares its records through a folder on this laptop.") == 1, out
    assert "git remote add origin" in out and "private repo" not in out


def test_share_folder_and_share_git_still_choose(tmp_path, bare):
    code, out = start_run(tmp_path, repo(tmp_path, "p", f"file://{bare}"), "--share", "folder")
    assert "Git mode" not in out and "a folder on this laptop" not in out, out
    code, out = start_run(tmp_path, repo(tmp_path, "q"), "--share", "git", home_name="kit2")
    assert code == 1 and "has no `origin` remote" in out, out


def test_a_kept_share_wins_over_the_default(tmp_path, bare):
    project = repo(tmp_path, "p", f"file://{bare}")
    code, out = start_run(tmp_path, project, saved={})   # no kept share: the folder it has always been
    assert code == 1 and "Port" in out and "Git mode" not in out and "a folder on this laptop" not in out, out
    code, out = start_run(tmp_path, project, "--share", "git", saved={}, home_name="kit")
    assert code == 1 and "shares through a folder, so --share git cannot be used" in out, out


# ---- the prefix in codes ------------------------------------------------------------------------------------

def code_for(prefix=None, repo_url="https://github.com/acme/proj.git"):
    pub = keys.generate_keypair()[1]
    return invitecodes.make_code(pub, KINDS, "emma-laptop", "cd" * 8, repo_url, prefix)


def test_a_new_rj2_code_carries_the_prefix_and_an_old_one_means_relate():
    new = invitecodes.parse_code(code_for(PREFIX))
    assert new["transport"] == "git" and new["prefix"] == PREFIX and new["repo"] == "https://github.com/acme/proj.git"
    old = invitecodes.parse_code(code_for(None))
    assert old["prefix"] == LEGACY and old["repo"] == new["repo"]
    assert invitecodes.parse_code(code_for(LEGACY))["prefix"] == LEGACY
    folder = invitecodes.make_code(keys.generate_keypair()[1], KINDS, "emma-laptop", "cd" * 8, None, PREFIX)
    assert folder.startswith("rj1.") and invitecodes.parse_code(folder)["prefix"] is None


def test_a_prefix_that_is_not_a_prefix_is_refused():
    for bad in ("", "Relate/", "../x/", "relate", "a b/"):
        with pytest.raises(invitecodes.StartError):
            invitecodes.make_code(keys.generate_keypair()[1], KINDS, "emma-laptop", "cd" * 8, "https://github.com/a/b.git", bad)


# ---- the bridge ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("extra,branch", [((), "relate/alpha"), (("--branch-prefix", PREFIX), PREFIX + "alpha")])
def test_the_bridge_pushes_to_its_prefix(tmp_path, extra, branch):
    w = BridgeWorld(tmp_path)
    lap = w.laptop("alpha")
    (lap["shared"] / "alpha.jsonl").write_text("one\n")
    done = w.run(lap, extra=extra)
    assert done.returncode == 0, (done.stdout, done.stderr)
    assert w.branch_commit(branch)
    other = "relate/alpha" if branch != "relate/alpha" else PREFIX + "alpha"
    assert w.branch_commit(other) is None


def test_the_bridge_refuses_a_bad_prefix(tmp_path):
    w = BridgeWorld(tmp_path)
    done = w.run(w.laptop("alpha"), extra=("--branch-prefix", "Bad"))
    assert done.returncode != 0 and "--branch-prefix" in done.stderr


# ---- find_invites ---------------------------------------------------------------------------------------------

def publish_to_branch(tmp_path, bare, branch, login="emma-gh", prefix=None):
    """An owner's records branch that holds an invite file for `login`, made as `invitecodes.publish_invite` makes it."""
    shared = tmp_path / f"shared-{branch.replace('/', '-')}"
    code = code_for(prefix)
    invitecodes.publish_invite(shared, code, {"github": login, "person": "emma", "created_at": invitecodes.now_utc()}, "jonathan")
    work = tmp_path / f"work-{branch.replace('/', '-')}"
    work.mkdir()
    git("init", "-q", cwd=work)
    (work / "invites").mkdir()
    for f in (shared / "invites").iterdir():
        (work / "invites" / f.name).write_bytes(f.read_bytes())
    git("add", "-A", cwd=work)
    git("commit", "-q", "-m", "x", cwd=work)
    git("push", "-q", f"file://{bare}", f"HEAD:refs/heads/{branch}", cwd=work)
    return code


@pytest.fixture
def team_kinds(monkeypatch):
    import hashlib
    sha = hashlib.sha256(start.TEAM_KINDS.read_bytes()).hexdigest()
    monkeypatch.setattr(sys.modules[__name__], "KINDS", sha)
    return sha


@pytest.mark.parametrize("branch,prefix", [(PREFIX + "jonathan-laptop", PREFIX), ("relate/jonathan-laptop", None)])
def test_find_invites_reads_new_and_old_prefix_branches_from_a_project_or_an_address(tmp_path, bare, team_kinds, branch, prefix):
    code = publish_to_branch(tmp_path, bare, branch, prefix=prefix)
    clone = repo(tmp_path, "clone", f"file://{bare}")
    for found in (share.find_invites("emma-gh", project=clone), share.find_invites("EMMA-GH", repo_url=f"file://{bare}")):
        assert [i["code"] for i in found] == [code] and found[0]["github"] == "emma-gh" and found[0]["person"] == "emma", found
        assert set(found[0]) == {"code", "github", "person", "owner", "made_at", "copy", "invite", "file"}
    assert share.find_invites("noor-gh", project=clone) == []
    joined = invitecodes.parse_code(code)
    assert joined["prefix"] == (prefix or LEGACY)


def test_find_invites_says_in_plain_words_what_went_wrong(tmp_path):
    with pytest.raises(share.ShareError, match="no repo"):
        share.find_invites("emma-gh")
    with pytest.raises(share.ShareError, match="no repo"):
        share.find_invites("emma-gh", project=repo(tmp_path))
    with pytest.raises(share.ShareError):
        share.find_invites("emma-gh", repo_url=f"file://{tmp_path}/missing.git")
    with pytest.raises(share.ShareError, match="address"):
        share.find_invites("emma-gh", repo_url="-bad")


def test_desktop_invites_with_a_repo_answers_the_same_shape(tmp_path, bare, team_kinds, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "join_paths")
    code = publish_to_branch(tmp_path, bare, PREFIX + "jonathan-laptop", prefix=PREFIX)
    got = desktop.invites("emma-gh", repo=f"file://{bare}")
    assert got["on"] is True and got["shared"] is None and [i["code"] for i in got["invites"]] == [code] and "reason" not in got
    bad = desktop.invites("emma-gh", repo=f"file://{tmp_path}/missing.git")
    assert bad["invites"] == [] and bad["reason"]
    assert desktop.invites("not a login!", repo=f"file://{bare}")["reason"]


# ---- attach_remote and connection ---------------------------------------------------------------------------------

def test_attach_remote_sets_origin_once_and_refuses_a_different_one(tmp_path, bare):
    project = repo(tmp_path)
    url = f"file://{bare}"
    assert share.attach_remote(project, url) == {"ok": True, "origin": url}
    assert git("remote", "get-url", "origin", cwd=project).stdout.strip() == url
    assert share.attach_remote(project, url)["ok"] is True
    with pytest.raises(share.ShareError, match="different remote"):
        share.attach_remote(project, "https://github.com/acme/other.git")
    with pytest.raises(share.ShareError, match="not a folder in a git repo"):
        share.attach_remote(tmp_path / "nowhere", url)
    with pytest.raises(share.ShareError, match="address"):
        share.attach_remote(repo(tmp_path, "z"), "https://user:secret@github.com/a/b.git")


def test_connection_in_folder_and_git_homes(tmp_path):
    folder = tmp_path / "home-folder"
    (folder / "shared").mkdir(parents=True)
    (folder / "start.json").write_text(json.dumps({"copy": "jonathan-laptop", "shared": str(folder / "shared")}))
    (folder / "shared" / "emma-laptop.jsonl").write_text("x\n")
    got = share.connection(folder)
    assert got["how"] == "folder" and got["where"] == str(folder / "shared") and got["words"] == "Through a shared folder"
    assert [x["copy"] for x in got["laptops"]] == ["jonathan-laptop", "emma-laptop"] and got["laptops"][0]["last_swap"] is None
    assert got["laptops"][1]["last_swap"].endswith("Z")

    home = tmp_path / "home-git"
    (home / "shared").mkdir(parents=True)
    (home / "plan.git").mkdir()
    (home / "plan.git" / "relate-state.json").write_text(json.dumps({"last_push_at": "2026-12-10T10:00:00Z"}))
    (home / "join.json").write_text(json.dumps({"copy": "emma-laptop", "share": "git", "shared": str(home / "shared"),
                                                "git_url": "https://user@github.com/acme/proj.git", "git_store": str(home / "plan.git")}))
    (home / "shared" / "jonathan-laptop.jsonl").write_text("x\n")
    got = share.connection(home)
    assert got["how"] == "git" and got["where"] == "acme/proj" and got["words"] == "Through your repo on GitHub (acme/proj)"
    assert got["laptops"][0] == {"copy": "emma-laptop", "last_swap": "2026-12-10T10:00:00Z"}
    assert got["laptops"][1]["copy"] == "jonathan-laptop"
    assert share.connection(tmp_path / "nothing")["how"] == "folder"


def test_connection_says_in_plain_words_when_the_remote_refuses_the_records(tmp_path):
    home = tmp_path / "home-git"
    (home / "shared").mkdir(parents=True)
    (home / "plan.git").mkdir()
    (home / "join.json").write_text(json.dumps({"copy": "emma-laptop", "share": "git", "shared": str(home / "shared"),
                                                "git_url": "https://github.com/acme/proj.git", "git_store": str(home / "plan.git")}))
    state = home / "plan.git" / "relate-state.json"
    state.write_text(json.dumps({"push_problem": None}))
    assert "problem" not in share.connection(home)
    state.write_text(json.dumps({"push_problem": "remote: Permission to acme/proj.git denied to emma-gh."}))
    got = share.connection(home)
    assert got["problem"] == "Records can't be sent to acme/proj: remote: Permission to acme/proj.git denied to emma-gh.", got
    state.write_text("not json")
    assert "problem" not in share.connection(home)


def test_find_invites_on_a_repo_with_no_records_branches_finds_none_and_does_not_say_offline(tmp_path, bare, team_kinds):
    clone = repo(tmp_path, "clone", f"file://{bare}")
    git("push", "-q", "origin", "main", cwd=clone)   # the bare repo holds only main
    assert share.find_invites("emma-gh", project=clone) == []
    assert share.find_invites("emma-gh", repo_url=f"file://{bare}") == []


def test_start_with_an_origin_that_holds_a_token_does_not_say_to_add_a_remote(tmp_path):
    code, out = start_run(tmp_path, repo(tmp_path, "p", "https://user:secret@github.com/acme/proj.git"))
    assert "a folder on this laptop" in out and "login or token" in out and "cannot be used for records" in out, out
    assert "add a remote" not in out and "git remote add origin" not in out and "secret" not in out, out
    assert start.folder_default_line(repo(tmp_path, "q")) == start.FOLDER_DEFAULT_LINE
