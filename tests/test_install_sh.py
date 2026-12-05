"""install.sh: syntax, the dry run, the Node step against a fake download folder, the replace rule for the app, the repo step. HOME is a temporary folder in every test; nothing is downloaded from the internet."""

import hashlib
import platform
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
mac_only = pytest.mark.skipif(platform.system() != "Darwin", reason="install.sh's app steps use macOS tools")


def run_install(home, *args, extra_env=None, path=SYSTEM_PATH):
    env = {"HOME": str(home), "PATH": path}
    env.update(extra_env or {})
    return subprocess.run(["bash", str(INSTALL), *args], capture_output=True, text=True, env=env)


def call(home, func, *args, extra_env=None, path=SYSTEM_PATH):
    """Source install.sh without running it, then call one of its functions."""
    env = {"HOME": str(home), "PATH": path, "RELATE_INSTALL_LIB": "1"}
    env.update(extra_env or {})
    return subprocess.run(["bash", "-c", '. "$0"; "$@"', str(INSTALL), func, *args], capture_output=True, text=True, env=env)


def test_bash_syntax():
    assert subprocess.run(["bash", "-n", str(INSTALL)]).returncode == 0


def test_is_executable():
    assert INSTALL.stat().st_mode & 0o111


def test_shellcheck():
    if not shutil.which("shellcheck"):
        pytest.skip("shellcheck is not installed")
    r = subprocess.run(["shellcheck", str(INSTALL)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_dry_run_lists_the_steps_in_order_and_does_nothing(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_install(home, "--dry")
    assert r.returncode == 0, r.stderr
    positions = [r.stdout.index(f"Step {n} of 9") for n in range(1, 10)]
    assert positions == sorted(positions)
    for word in ("Mac", "git", "project", "uv", "Python", "Node", "Building", "Applications", "Done"):
        assert word in r.stdout
    assert list(home.iterdir()) == []


def _fake_dist(tmp_path, version="v1.0.0", listed_hash=None):
    arch = "arm64" if platform.machine() == "arm64" else "x64"
    name = f"node-{version}-darwin-{arch}"
    build = tmp_path / "build" / name / "bin"
    build.mkdir(parents=True)
    node = build / "node"
    node.write_text("#!/bin/sh\necho fake node\n")
    node.chmod(0o755)
    dist = tmp_path / "dist" / version
    dist.mkdir(parents=True)
    tar = dist / f"{name}.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        t.add(tmp_path / "build" / name, arcname=name)
    real = hashlib.sha256(tar.read_bytes()).hexdigest()
    (dist / "SHASUMS256.txt").write_text(f"{listed_hash or real}  {name}.tar.gz\n")
    return tmp_path / "dist", name


def _node_env(dist, version="v1.0.0"):
    return {"RELATE_NODE_DIST": f"file://{dist}", "RELATE_NODE_VERSION": version}


def test_node_good_tarball_unpacks_and_is_reported(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    dist, name = _fake_dist(tmp_path)
    work = tmp_path / "relate"
    work.mkdir()
    r = call(home, "ensure_node", extra_env={**_node_env(dist), "RELATE_DIR": str(work)})
    assert r.returncode == 0, r.stderr
    bindir = Path(r.stdout.strip().splitlines()[-1])
    assert bindir == work / ".tools" / "node" / name / "bin"
    assert (bindir / "node").is_file()
    assert [p.name for p in (work / ".tools" / "node").iterdir()] == [name]   # no download leftovers


def test_node_wrong_checksum_leaves_nothing(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    dist, _ = _fake_dist(tmp_path, listed_hash="0" * 64)
    work = tmp_path / "relate"
    work.mkdir()
    r = call(home, "ensure_node", extra_env={**_node_env(dist), "RELATE_DIR": str(work)})
    assert r.returncode != 0
    assert "checksum" in r.stderr
    assert list(work.rglob("*")) == []   # nothing unpacked, not even the folders


def test_node_missing_download_stops_with_a_line(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "relate"
    work.mkdir()
    r = call(home, "ensure_node", extra_env={"RELATE_NODE_DIST": f"file://{tmp_path}/nothing", "RELATE_DIR": str(work)})
    assert r.returncode != 0
    assert "could not download" in r.stderr
    assert list(work.rglob("*")) == []


def _plist(app: Path, bundle_id: str):
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        f"<plist version=\"1.0\"><dict><key>CFBundleIdentifier</key><string>{bundle_id}</string></dict></plist>\n"
    )


@mac_only
def test_app_with_another_bundle_id_is_not_replaced(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    apps = tmp_path / "Apps"
    built = tmp_path / "out" / "thing.app"
    _plist(built, "local.thing.desktop")
    other = apps / "thing.app"
    _plist(other, "com.someone.else")
    (other / "keep.txt").write_text("mine")
    r = call(home, "install_app", str(built), extra_env={"RELATE_APPS_DIR": str(apps)})
    assert r.returncode != 0
    assert "different app" in r.stderr
    assert (other / "keep.txt").read_text() == "mine"
    assert not (apps / "thing.app.installing").exists()


@mac_only
def test_app_with_our_bundle_id_is_replaced_and_a_fresh_one_is_copied(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    apps = tmp_path / "Apps"
    built = tmp_path / "out" / "thing.app"
    _plist(built, "local.thing.desktop")
    (built / "new.txt").write_text("new")
    env = {"RELATE_APPS_DIR": str(apps)}
    r = call(home, "install_app", str(built), extra_env=env)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == str(apps / "thing.app")
    assert (apps / "thing.app" / "new.txt").read_text() == "new"
    (apps / "thing.app" / "old.txt").write_text("old")
    r = call(home, "install_app", str(built), extra_env=env)
    assert r.returncode == 0, r.stderr
    assert not (apps / "thing.app" / "old.txt").exists()
    assert (apps / "thing.app" / "new.txt").exists()


@mac_only
def test_built_app_with_a_foreign_bundle_id_is_refused(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    built = tmp_path / "out" / "thing.app"
    _plist(built, "com.someone.else")
    r = call(home, "install_app", str(built), extra_env={"RELATE_APPS_DIR": str(tmp_path / "Apps")})
    assert r.returncode != 0
    assert not (tmp_path / "Apps" / "thing.app").exists()


def _git(cwd, *args, home):
    env = {"HOME": str(home), "PATH": SYSTEM_PATH, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=env)


def _source_repo(tmp_path, home):
    src = tmp_path / "source"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main", home=home)
    (src / "a.txt").write_text("one")
    _git(src, "add", ".", home=home)
    _git(src, "commit", "-q", "-m", "one", home=home)
    return src


def test_existing_folder_that_is_another_repo_stops(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    other = tmp_path / "Relate"
    other.mkdir()
    _git(other, "init", "-q", home=home)
    _git(other, "remote", "add", "origin", "https://example.com/not-this.git", home=home)
    r = call(home, "ensure_repo", extra_env={"RELATE_DIR": str(other), "RELATE_REPO_URL": f"file://{src}"})
    assert r.returncode != 0
    assert "not this project" in r.stderr


def test_existing_folder_that_is_not_a_repo_stops(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    other = tmp_path / "Relate"
    other.mkdir()
    (other / "file.txt").write_text("x")
    r = call(home, "ensure_repo", extra_env={"RELATE_DIR": str(other), "RELATE_REPO_URL": f"file://{src}"})
    assert r.returncode != 0
    assert "not this project" in r.stderr
    assert (other / "file.txt").exists()


def test_repo_is_cloned_then_updated_and_local_changes_refuse(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    dest = tmp_path / "Relate"
    env = {"RELATE_DIR": str(dest), "RELATE_REPO_URL": f"file://{src}", "GIT_CONFIG_GLOBAL": "/dev/null"}
    assert call(home, "ensure_repo", extra_env=env).returncode == 0
    assert (dest / "a.txt").read_text() == "one"
    (src / "a.txt").write_text("two")
    _git(src, "commit", "-q", "-am", "two", home=home)
    assert call(home, "ensure_repo", extra_env=env).returncode == 0
    assert (dest / "a.txt").read_text() == "two"
    (src / "a.txt").write_text("three")
    _git(src, "commit", "-q", "-am", "three", home=home)
    (dest / "a.txt").write_text("my own edit")
    r = call(home, "ensure_repo", extra_env=env)
    assert r.returncode != 0
    assert "changes of your own" in r.stderr
    assert (dest / "a.txt").read_text() == "my own edit"
    # an untracked file (a build's output) is not a change of the user's
    (dest / "a.txt").write_text("two")
    (dest / "node_modules").mkdir()
    assert call(home, "ensure_repo", extra_env=env).returncode == 0
    assert (dest / "a.txt").read_text() == "three"


def test_waits_for_the_command_line_tools_then_goes_on(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    fake = tmp_path / "fakebin"
    fake.mkdir()
    marker = tmp_path / "installed"
    (fake / "xcode-select").write_text(f'#!/bin/sh\ncase "$1" in\n  --install) touch "{marker}.1" ;;\n  -p) [ -e "{marker}.2" ] || {{ [ -e "{marker}.1" ] && touch "{marker}.2"; exit 1; }} ;;\nesac\n')
    (fake / "git").write_text("#!/bin/sh\necho git version fake\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    r = call(home, "ensure_git", extra_env={"RELATE_CLT_POLL": "1"}, path=f"{fake}:{SYSTEM_PATH}")
    assert r.returncode == 0, r.stderr
    assert "click Install" in r.stdout
    assert marker.with_suffix(".1").exists()
