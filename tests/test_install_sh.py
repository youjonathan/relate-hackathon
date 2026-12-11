"""install.sh: syntax, the dry run, the Node step against a fake download folder, the replace rule for the app, the repo step. HOME is a temporary folder in every test; nothing is downloaded from the internet."""

import hashlib
import os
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


def _fake_tool_dir(tmp_path, node_version):
    fake = tmp_path / "fakebin"
    fake.mkdir(exist_ok=True)
    (fake / "node").write_text(f'#!/bin/sh\n[ "$1" = "-v" ] && echo v{node_version}\n')
    (fake / "npm").write_text("#!/bin/sh\nexit 0\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    return fake


@pytest.mark.parametrize("version,uses_path_node", [("22.12.0", True), ("22.11.9", False), ("20.18.0", False), ("24.1.0", True), ("23.0.0", True), ("garbage", False)])
def test_node_on_the_path_is_used_only_from_22_12(tmp_path, version, uses_path_node):
    home = tmp_path / "home"
    home.mkdir()
    fake = _fake_tool_dir(tmp_path, version)
    dist, name = _fake_dist(tmp_path)
    work = tmp_path / "relate"
    work.mkdir()
    r = call(home, "ensure_node", extra_env={**_node_env(dist), "RELATE_DIR": str(work)}, path=f"{fake}:{SYSTEM_PATH}")
    assert r.returncode == 0, r.stderr
    if uses_path_node:
        assert r.stdout.strip() == ""
        assert not (work / ".tools").exists()
    else:
        assert Path(r.stdout.strip().splitlines()[-1]) == work / ".tools" / "node" / name / "bin"


def test_build_step_gets_caches_under_the_tools_folder(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "relate"
    (work / "desktop").mkdir(parents=True)
    (work / "desktop" / "package.json").write_text("{}")
    fake = tmp_path / "fakebin"
    fake.mkdir()
    seen = tmp_path / "seen.txt"
    (fake / "npm").write_text(
        f'#!/bin/sh\nenv | grep -E "^(npm_config_cache|electron_config_cache)=" | sort >> "{seen}"\n'
        f'case "$*" in *build*) mkdir -p "{work}/desktop/out/thing.app" ;; esac\n'
    )
    (fake / "npm").chmod(0o755)
    r = call(home, "build_app", "", extra_env={"RELATE_DIR": str(work)}, path=f"{fake}:{SYSTEM_PATH}")
    assert r.returncode == 0, r.stderr
    lines = seen.read_text().splitlines()
    assert lines.count(f"npm_config_cache={work}/.tools/npm-cache") == 2   # ci and build
    assert lines.count(f"electron_config_cache={work}/.tools/electron-cache") == 2
    assert not (home / ".npm").exists()


def test_uv_output_goes_to_a_log_that_a_failure_names(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "relate"
    work.mkdir()
    fake = tmp_path / "fakebin"
    fake.mkdir()
    cache = tmp_path / "cache.txt"
    (fake / "uv").write_text(f'#!/bin/sh\necho "uv says: no network"\necho "$UV_CACHE_DIR" > "{cache}"\nexit 1\n')
    (fake / "uv").chmod(0o755)
    r = call(home, "ensure_python_and_setup", extra_env={"RELATE_DIR": str(work)}, path=f"{fake}:{SYSTEM_PATH}")
    assert r.returncode != 0
    log = work / ".tools" / "uv.log"
    assert str(log) in r.stderr
    assert "uv says: no network" in log.read_text()
    assert cache.read_text().strip() == str(work / ".tools" / "uv-cache")


@mac_only
def test_old_macos_without_a_new_enough_node_is_told_plainly(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "sw_vers").write_text("#!/bin/sh\necho 13.2\n")
    (fake / "sw_vers").chmod(0o755)
    r = call(home, "check_mac", path=f"{fake}:{SYSTEM_PATH}")
    assert r.returncode != 0
    assert "13.5" in r.stderr
    # a new enough Node already on the Mac makes the download, and so the limit, moot
    node = _fake_tool_dir(tmp_path, "22.12.0")
    r = call(home, "check_mac", path=f"{fake}:{node}:{SYSTEM_PATH}")
    assert r.returncode == 0, r.stderr


def _copy_checkout(tmp_path, home):
    co = tmp_path / "checkout"
    co.mkdir()
    _git(co, "init", "-q", "-b", "main", home=home)
    shutil.copy(INSTALL, co / "install.sh")
    (co / "setup").write_text("#!/bin/sh\n")
    _git(co, "add", ".", home=home)
    _git(co, "commit", "-q", "-m", "one", home=home)
    return co


def _call_in(co, home, func):
    env = {"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_INSTALL_LIB": "1", "RELATE_REPO_URL": "file:///nonexistent/repo.git"}
    return subprocess.run(["bash", "-c", '. "$0"; "$@"', str(co / "install.sh"), func], capture_output=True, text=True, env=env)


def test_run_from_a_checkout_uses_it_without_downloading(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    co = _copy_checkout(tmp_path, home)
    before = subprocess.run(["git", "-C", str(co), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    r = _call_in(co, home, "ensure_repo")
    assert r.returncode == 0, r.stderr
    assert "as it is" in r.stdout
    assert not (home / "Relate").exists() and not (home / "All-Nighter").exists()
    # local changes are built as they are, with a line saying so, and are not touched
    (co / "setup").write_text("#!/bin/sh\n# mine\n")
    r = _call_in(co, home, "ensure_repo")
    assert r.returncode == 0, r.stderr
    assert "changes of your own" in r.stdout
    assert "# mine" in (co / "setup").read_text()
    assert subprocess.run(["git", "-C", str(co), "rev-parse", "HEAD"], capture_output=True, text=True).stdout == before


def test_checkout_is_the_project_folder_unless_relate_dir_is_set(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    co = _copy_checkout(tmp_path, home)
    r = subprocess.run(["bash", "-c", '. "$0"; echo "$DIR $LOCAL_CHECKOUT"', str(co / "install.sh")], capture_output=True, text=True,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_INSTALL_LIB": "1"})
    assert r.stdout.split() == [str(co.resolve()), "1"]
    r = subprocess.run(["bash", "-c", '. "$0"; echo "$DIR $LOCAL_CHECKOUT"', str(co / "install.sh")], capture_output=True, text=True,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_INSTALL_LIB": "1", "RELATE_DIR": str(tmp_path / "elsewhere")})
    assert r.stdout.split() == [str(tmp_path / "elsewhere"), "0"]
    # a file that is in no git checkout, and a piped script, use ~/All-Nighter
    lone = tmp_path / "lone"
    lone.mkdir()
    shutil.copy(INSTALL, lone / "install.sh")
    r = subprocess.run(["bash", "-c", '. "$0"; echo "$DIR $LOCAL_CHECKOUT"', str(lone / "install.sh")], capture_output=True, text=True,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_INSTALL_LIB": "1"})
    assert r.stdout.split() == [f"{home}/All-Nighter", "0"]
    r = subprocess.run(["bash"], input='RELATE_INSTALL_LIB=1\n' + INSTALL.read_text() + '\necho "$DIR $LOCAL_CHECKOUT"\n', capture_output=True, text=True,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH}, cwd=co)
    assert r.stdout.split()[-2:] == [f"{home}/All-Nighter", "0"]


def test_a_git_worktree_or_linked_tools_folder_is_refused(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    co = _copy_checkout(tmp_path, home)
    wt = tmp_path / "wt"
    _git(co, "worktree", "add", "-q", "-b", "side", str(wt), home=home)
    r = _call_in(wt, home, "ensure_repo")
    assert r.returncode != 0
    assert "worktree" in r.stderr
    assert _call_in(co, home, "ensure_repo").returncode == 0   # the main checkout is fine
    (tmp_path / "elsewhere").mkdir()
    (co / ".tools").symlink_to(tmp_path / "elsewhere")
    r = _call_in(co, home, "ensure_repo")
    assert r.returncode != 0
    assert "link" in r.stderr


def _lone_install(tmp_path):
    """install.sh copied to a folder that is no checkout, so the default install folder applies."""
    lone = tmp_path / "lone"
    lone.mkdir(exist_ok=True)
    shutil.copy(INSTALL, lone / "install.sh")
    return lone / "install.sh"


def _call_lone(script, home, func, extra_env=None):
    env = {"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_INSTALL_LIB": "1"}
    env.update(extra_env or {})
    return subprocess.run(["bash", "-c", '. "$0"; "$@"', str(script), func], capture_output=True, text=True, env=env)


def _old_install(tmp_path, home, src):
    old = home / "Relate"
    subprocess.run(["git", "clone", "-q", f"file://{src}", str(old)], check=True, capture_output=True,
                   env={"HOME": str(home), "PATH": SYSTEM_PATH, "GIT_CONFIG_GLOBAL": "/dev/null"})
    return old


def test_an_earlier_install_in_relate_is_linked_not_moved(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    old = _old_install(tmp_path, home, src)
    r = _call_lone(_lone_install(tmp_path), home, "link_old_install", {"RELATE_REPO_URL": f"file://{src}"})
    assert r.returncode == 0, r.stderr
    assert (home / "All-Nighter").is_symlink() and (home / "All-Nighter").resolve() == old.resolve()
    assert not old.is_symlink() and (old / "a.txt").read_text() == "one"
    assert len(r.stdout.strip().splitlines()) == 1
    # the whole repo step then works through the link
    r = _call_lone(_lone_install(tmp_path), home, "ensure_repo", {"RELATE_REPO_URL": f"file://{src}", "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert r.returncode == 0, r.stderr
    assert old.exists() and not old.is_symlink()


def test_the_repo_step_run_again_leaves_the_link_and_relate_as_they_are(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    old = _old_install(tmp_path, home, src)
    env = {"RELATE_REPO_URL": f"file://{src}", "GIT_CONFIG_GLOBAL": "/dev/null"}
    for _ in range(2):
        r = _call_lone(_lone_install(tmp_path), home, "ensure_repo", env)
        assert r.returncode == 0, r.stderr
    link = home / "All-Nighter"
    assert link.is_symlink() and link.resolve() == old.resolve() and Path(os.readlink(link)) == old
    assert not old.is_symlink() and (old / "a.txt").read_text() == "one" and not (old / "Relate").exists()


def test_no_earlier_install_leaves_all_nighter_to_be_made_by_the_download(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    env = {"RELATE_REPO_URL": f"file://{src}", "GIT_CONFIG_GLOBAL": "/dev/null"}
    r = _call_lone(_lone_install(tmp_path), home, "ensure_repo", env)
    assert r.returncode == 0, r.stderr
    assert (home / "All-Nighter" / "a.txt").read_text() == "one"
    assert not (home / "All-Nighter").is_symlink() and not (home / "Relate").exists()


def test_an_existing_all_nighter_is_used_as_it_is(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    _old_install(tmp_path, home, src)
    mine = home / "All-Nighter"
    mine.mkdir()
    r = _call_lone(_lone_install(tmp_path), home, "link_old_install", {"RELATE_REPO_URL": f"file://{src}"})
    assert r.returncode == 0, r.stderr
    assert not mine.is_symlink() and r.stdout == ""


def test_relate_that_is_another_project_or_relate_dir_set_is_not_linked(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    old = _old_install(tmp_path, home, src)
    script = _lone_install(tmp_path)
    r = _call_lone(script, home, "link_old_install", {"RELATE_REPO_URL": "https://example.com/not-this.git"})
    assert r.returncode == 0 and not (home / "All-Nighter").exists()
    r = _call_lone(script, home, "link_old_install", {"RELATE_REPO_URL": f"file://{src}", "RELATE_DIR": str(tmp_path / "elsewhere")})
    assert r.returncode == 0 and not (home / "All-Nighter").exists() and old.exists()


@mac_only
def test_our_app_under_its_earlier_name_is_removed_but_another_app_is_not(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    apps = tmp_path / "Apps"
    built = tmp_path / "out" / "Shown.app"
    _plist(built, "local.codename.desktop")
    _plist(apps / "codename.app", "local.codename.desktop")
    _plist(apps / "Stranger.app", "com.someone.else")
    r = call(home, "install_app", str(built), extra_env={"RELATE_APPS_DIR": str(apps)})
    assert r.returncode == 0, r.stderr
    assert (apps / "Shown.app").is_dir() and not (apps / "codename.app").exists()
    assert (apps / "Stranger.app").is_dir()
    # an app of the earlier name that is someone else's stays
    _plist(apps / "codename.app", "com.someone.else")
    assert call(home, "install_app", str(built), extra_env={"RELATE_APPS_DIR": str(apps)}).returncode == 0
    assert (apps / "codename.app").is_dir()


# --- releases: the newest release tag by default, --release REF, --update ---------------------------------------------------------------

def _tagged_source(tmp_path, home, tags=("v1.2.0", "v1.10.0", "v1.9.0")):
    """A source repo with one commit per tag, in the order given, plus an untagged commit on main after them; returns (repo, {tag: commit})."""
    src = tmp_path / "source"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main", home=home)
    ids = {}
    for t in tags:
        (src / "a.txt").write_text(t)
        _git(src, "add", ".", home=home)
        _git(src, "commit", "-q", "-m", t, home=home)
        _git(src, "tag", t, home=home)
        ids[t] = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    (src / "a.txt").write_text("main after the tags")
    _git(src, "commit", "-q", "-am", "later", home=home)
    return src, ids


def _head_text(dest):
    return (dest / "a.txt").read_text()


def _detached(dest):
    return subprocess.run(["git", "-C", str(dest), "symbolic-ref", "-q", "HEAD"], capture_output=True).returncode != 0


def _repo_env(src, dest, **more):
    return {"RELATE_DIR": str(dest), "RELATE_REPO_URL": f"file://{src}", "GIT_CONFIG_GLOBAL": "/dev/null", **more}


def _call_release(home, release_ref, env):
    """ensure_repo as if --release release_ref was given."""
    full = {"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_INSTALL_LIB": "1", **env}
    return subprocess.run(["bash", "-c", '. "$0"; RELEASE_REF="$1"; ensure_repo', str(INSTALL), release_ref], capture_output=True, text=True, env=full)


def test_default_installs_the_newest_release_tag_detached(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src, ids = _tagged_source(tmp_path, home)
    dest = tmp_path / "kit"
    r = call(home, "ensure_repo", extra_env=_repo_env(src, dest))
    assert r.returncode == 0, r.stderr
    assert _head_text(dest) == "v1.10.0"   # the highest version, not the newest commit and not the last tag made
    assert _detached(dest)
    assert "(v1.10.0)" in r.stdout


def test_release_older_and_newer_than_what_the_folder_has(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src, ids = _tagged_source(tmp_path, home)
    dest = tmp_path / "kit"
    env = _repo_env(src, dest)
    assert call(home, "ensure_repo", extra_env=env).returncode == 0   # at v1.10.0
    r = _call_release(home, "v1.2.0", env)   # older
    assert r.returncode == 0, r.stderr
    assert _head_text(dest) == "v1.2.0" and _detached(dest)
    r = _call_release(home, "v1.9.0", env)   # newer than the folder now has
    assert r.returncode == 0, r.stderr
    assert _head_text(dest) == "v1.9.0" and _detached(dest)
    r = _call_release(home, ids["v1.10.0"], env)   # a commit id
    assert r.returncode == 0, r.stderr
    assert _head_text(dest) == "v1.10.0" and _detached(dest)


def test_release_the_remote_does_not_have_stops_with_one_line(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src, _ = _tagged_source(tmp_path, home)
    dest = tmp_path / "kit"
    r = _call_release(home, "v9.9.9", _repo_env(src, dest))
    assert r.returncode != 0
    assert r.stderr.strip().splitlines()[0:1] == ["Stopped: the project has no release or version called 'v9.9.9'."]
    r = _call_release(home, "0123456789abcdef0123456789abcdef01234567", _repo_env(src, dest))
    assert r.returncode != 0
    assert "has no release or version called" in r.stderr


def test_a_remote_with_no_release_tag_installs_main_and_says_so(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src = _source_repo(tmp_path, home)
    (src / "a.txt").write_text("two")
    _git(src, "commit", "-q", "-am", "two", home=home)
    _git(src, "tag", "nightly", home=home)   # not a release tag
    dest = tmp_path / "kit"
    r = call(home, "ensure_repo", extra_env=_repo_env(src, dest))
    assert r.returncode == 0, r.stderr
    assert "no release yet, so main is installed" in r.stdout
    assert _head_text(dest) == "two"


def test_relate_ref_still_overrides(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    src, _ = _tagged_source(tmp_path, home)
    dest = tmp_path / "kit"
    r = call(home, "ensure_repo", extra_env=_repo_env(src, dest, RELATE_REF="v1.2.0"))
    assert r.returncode == 0, r.stderr
    assert _head_text(dest) == "v1.2.0"
    r = call(home, "ensure_repo", extra_env=_repo_env(src, dest, RELATE_REF="main"))
    assert r.returncode == 0, r.stderr
    assert _head_text(dest) == "main after the tags"


def test_update_dry_lists_five_steps_and_never_clones_or_fetches(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    dest = tmp_path / "kit"
    r = run_install(home, "--update", "--dry", extra_env={"RELATE_DIR": str(dest), "RELATE_REPO_URL": f"file://{tmp_path}/nothing.git"})
    assert r.returncode == 0, r.stderr
    positions = [r.stdout.index(f"Step {n} of 5") for n in range(1, 6)]
    assert positions == sorted(positions)
    for word in ("uv", "Python", "Node", "Building", "Applications"):
        assert word in r.stdout
    for word in ("Downloading", "updating it", "Checking this is a Mac", "UPDATE DONE"):
        assert word not in r.stdout
    assert not dest.exists() and list(home.iterdir()) == []


def test_update_goes_with_no_other_option_but_dry(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    for extra in (["--release", "v1.0.0"], ["--join", "rj1.abc"], ["--stop-after", "2"]):
        r = run_install(home, "--update", *extra)
        assert r.returncode == 1
        assert r.stderr.strip() == "Stopped: --update goes with no other option but --dry."
    r = run_install(home, "--update", extra_env={"RELATE_REF": "main"})
    assert r.returncode == 1


def test_release_option_needs_a_value(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_install(home, "--release")
    assert r.returncode == 1 and "--release needs" in r.stderr


def test_dry_run_with_release_lists_the_nine_steps(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_install(home, "--dry", "--release", "v1.0.0")
    assert r.returncode == 0, r.stderr
    assert "Step 9 of 9" in r.stdout and list(home.iterdir()) == []


def _stub(path, text):
    path.write_text("#!/bin/sh\n" + text)
    path.chmod(0o755)


@mac_only
def test_update_runs_the_steps_and_ends_with_one_update_done_line(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    kit = tmp_path / "kit"
    kit.mkdir()
    _git(kit, "init", "-q", "-b", "main", home=home)
    shutil.copy(INSTALL, kit / "install.sh")
    _stub(kit / "setup", "echo setup ran\n")
    (kit / "desktop").mkdir()
    (kit / "desktop" / "package.json").write_text("{}")
    _git(kit, "add", ".", home=home)
    _git(kit, "commit", "-q", "-m", "one", home=home)
    _git(kit, "tag", "v1.4.0", home=home)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _stub(bin_ / "uv", "exit 0\n")
    _stub(bin_ / "node", 'echo v24.0.0\n')
    _stub(bin_ / "npm", 'case "$*" in *run*build*) mkdir -p desktop/out/Thing.app/Contents; cp "$PLIST" desktop/out/Thing.app/Contents/Info.plist ;; esac\nexit 0\n')
    plist = tmp_path / "Info.plist"
    plist.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>local.oldname.desktop</string></dict></plist>\n')
    apps = tmp_path / "Apps"
    env = {"HOME": str(home), "PATH": f"{bin_}:{SYSTEM_PATH}", "PLIST": str(plist), "RELATE_APPS_DIR": str(apps),
           "RELATE_REPO_URL": f"file://{tmp_path}/nothing.git", "GIT_CONFIG_GLOBAL": "/dev/null"}
    r = subprocess.run(["bash", str(kit / "install.sh"), "--update"], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert [ln for ln in lines if ln.startswith("Step ")][-1].startswith("Step 5 of 5")
    assert lines[-1] == f"UPDATE DONE v1.4.0 {apps}/Thing.app"
    assert sum(1 for ln in lines if ln.startswith("UPDATE DONE")) == 1
    assert (apps / "Thing.app").is_dir()
    # a failed step: one plain line on stderr from the script, non-zero exit, no UPDATE DONE
    _stub(bin_ / "npm", "exit 1\n")
    r = subprocess.run(["bash", str(kit / "install.sh"), "--update"], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
    assert r.returncode != 0
    assert "UPDATE DONE" not in r.stdout
    assert [ln for ln in r.stderr.splitlines() if ln.startswith("Stopped:")] == ["Stopped: npm ci failed; the lines above say why. Paste the line again once that is fixed."]


# --- --release from a kit checkout: the update line a Terminal user is shown ---------------------------------------------------------------

def _kit_checkout(tmp_path, home, tag_at="v1.2.0"):
    """A clone of a tagged source with install.sh and setup in it, as a person's ~/All-Nighter, detached at `tag_at`."""
    src, ids = _tagged_source(tmp_path, home)
    kit = tmp_path / "kit"
    subprocess.run(["git", "clone", "-q", f"file://{src}", str(kit)], check=True, capture_output=True, env={**os.environ, "HOME": str(home), "GIT_CONFIG_GLOBAL": "/dev/null"})
    _git(kit, "checkout", "-q", "--detach", tag_at, home=home)
    (kit / "install.sh").write_text(INSTALL.read_text())   # the script under test, run from inside the checkout (untracked)
    (kit / "setup").write_text("#!/bin/sh\n")
    return kit, ids


def _run_from(kit, home, *args):
    env = {"HOME": str(home), "PATH": SYSTEM_PATH, "GIT_CONFIG_GLOBAL": "/dev/null", "RELATE_INSTALL_LIB": "1"}
    return subprocess.run(["bash", "-c", '. "$0"; RELEASE_REF="$1"; ensure_repo', str(kit / "install.sh"), *args],
                          capture_output=True, text=True, env=env, cwd=kit)


def test_release_from_a_kit_checkout_brings_that_checkout_to_the_release(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    kit, ids = _kit_checkout(tmp_path, home)
    r = _run_from(kit, home, "v1.9.0")
    assert r.returncode == 0, r.stderr
    assert "--release is not used" not in r.stdout and _detached(kit) and _head_text(kit) == "v1.9.0"
    assert subprocess.run(["git", "-C", str(kit), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() == ids["v1.9.0"]


def test_release_from_a_kit_checkout_with_changes_of_the_persons_own_stops_in_one_line(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    kit, ids = _kit_checkout(tmp_path, home)
    (kit / "a.txt").write_text("my own change")
    r = _run_from(kit, home, "v1.9.0")
    assert r.returncode == 1 and r.stderr.startswith("Stopped: the project in ") and "changes of your own" in r.stderr
    assert len(r.stderr.strip().splitlines()) == 1 and _head_text(kit) == "my own change"


def test_a_dry_release_from_a_kit_checkout_changes_nothing(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    kit, ids = _kit_checkout(tmp_path, home)
    before = subprocess.run(["git", "-C", str(kit), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    r = subprocess.run(["bash", str(kit / "install.sh"), "--dry", "--release", "v1.9.0"], capture_output=True, text=True, cwd=kit,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH, "GIT_CONFIG_GLOBAL": "/dev/null"})
    assert r.returncode == 0, r.stderr
    assert "Step 9 of 9" in r.stdout
    assert subprocess.run(["git", "-C", str(kit), "rev-parse", "HEAD"], capture_output=True, text=True).stdout == before
