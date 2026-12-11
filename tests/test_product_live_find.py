"""`productlive.find`: which product a project holds, by the rules in order (docs/product-live.md, "How the product is found"). Reads files only."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import productlive as pl

REPO = Path(__file__).resolve().parent.parent


def _git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=env)


def make(root: Path, files: dict, git=True, executable=()) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if isinstance(text, str) else json.dumps(text))
        if rel in executable:
            p.chmod(0o755)
    if git:
        _git(root, "init", "-q", "-b", "main")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def fakebin(tmp_path, monkeypatch):
    """A PATH holding only git; `fakebin.add("node")` puts a program of that name on it."""
    folder = tmp_path / "fakebin"
    folder.mkdir()
    (folder / "git").symlink_to(shutil.which("git"))

    def add(name):
        (folder / name).write_text("#!/bin/sh\nexit 0\n")
        (folder / name).chmod(0o755)

    monkeypatch.setenv("PATH", str(folder))
    return SimpleNamespace(path=folder, add=add)


def pkg(**kw):
    return {"package.json": kw}


# ---- 1. the override file

def test_override_static_and_command_and_tool(tmp_path):
    a = make(tmp_path / "a", {pl.OVERRIDE_FILE: 'kind = "website"\nstatic = "site"\n', "site/index.html": "<p>x"})
    f = pl.find(a)
    assert (f.kind, f.how, f.static_dir, f.source) == ("website", "static", "site", pl.OVERRIDE_FILE)
    b = make(tmp_path / "b", {pl.OVERRIDE_FILE: 'kind = "desktop-web"\nrun = ["python3", "serve.py"]\n'})
    f = pl.find(b)
    assert (f.kind, f.how, f.argv) == ("desktop-web", "command", ("python3", "serve.py"))
    c = make(tmp_path / "c", {pl.OVERRIDE_FILE: 'kind = "cli"\nrun = ["python3", "tools/clip.py"]\n'})
    f = pl.find(c)
    assert (f.kind, f.how, f.argv, f.name) == ("cli", "tool", ("python3", "tools/clip.py"), "clip")


def test_override_wins_over_everything_and_a_bad_file_is_skipped(tmp_path):
    files = {**pkg(scripts={"start": "node s.js"}), "index.html": "<p>",
             pl.OVERRIDE_FILE: 'kind = "cli"\nrun = ["./go"]\n'}
    f = pl.find(make(tmp_path / "a", files))
    assert (f.kind, f.argv) == ("cli", ("./go",))
    for bad in ('kind = "toaster"\nrun = ["x"]\n', "not toml [[[", 'kind = "website"\nstatic = "../out"\n'):
        files[pl.OVERRIDE_FILE] = bad
        g = pl.find(make(tmp_path / f"b{abs(hash(bad))}", files))
        assert g.source != pl.OVERRIDE_FILE   # falls through to the next rule


# ---- 2. phone and desktop apps with a web build

def test_clipboard_template_read_in_place():
    f = pl.find(REPO / "templates" / "clipboard")
    in_git = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--show-toplevel"], capture_output=True).returncode == 0
    assert (f.kind, f.how, f.static_dir) == ("phone-web", "static", "dist")
    assert f.subdir == ("templates/clipboard" if in_git else "")   # a container with no .git folder has no git top
    assert f.source == "dist/index.html (Expo web build)" and f.name == "clipboard"
    assert f.native_bridge is False and f.missing == "" and f.argv == () and f.build == ()


def test_expo_static_then_web_script_then_react_native_web(tmp_path):
    base = {"expo": "~1", "react": "1"}
    f = pl.find(make(tmp_path / "a", {**pkg(dependencies=base, scripts={"web": "expo start --web"}), "dist/index.html": "<p>"}))
    assert (f.how, f.static_dir) == ("static", "dist")
    f = pl.find(make(tmp_path / "b", pkg(dependencies=base, scripts={"web": "expo start --web"})))
    assert (f.kind, f.how, f.argv) == ("phone-web", "command", ("npm", "run", "web"))
    f = pl.find(make(tmp_path / "c", pkg(dependencies={**base, "react-native-web": "1"})))
    assert (f.how, f.argv) == ("command", ("npx", "expo", "start", "--web"))
    assert pl.find(make(tmp_path / "d", pkg(dependencies={"react-native": "1"}))) is None


def test_flutter_with_and_without_sdk(tmp_path, fakebin):
    files = {"pubspec.yaml": "name: my_app\ndependencies:\n  flutter:\n    sdk: flutter\n", "web/index.html": "<p>"}
    top = make(tmp_path / "f", files)
    f = pl.find(top)
    assert (f.kind, f.how, f.build, f.static_dir) == ("phone-web", "static", ("flutter", "build", "web"), "build/web")
    assert f.missing == "the Flutter SDK isn't installed on this laptop" and f.name == "my_app"
    fakebin.add("flutter")
    assert pl.find(top).missing == ""
    built = make(tmp_path / "g", {**files, "build/web/index.html": "<p>"})
    (fakebin.path / "flutter").unlink()
    g = pl.find(built)
    assert (g.how, g.build, g.missing) == ("static", (), "") and "build/web/index.html" in g.source


def test_electron_built_renderer_then_dev_script(tmp_path):
    deps = {"electron": "1"}
    f = pl.find(make(tmp_path / "a", {**pkg(devDependencies=deps, scripts={"start": "electron ."}), "dist/renderer/index.html": "<p>"}))
    assert (f.kind, f.how, f.static_dir) == ("desktop-web", "static", "dist/renderer")
    f = pl.find(make(tmp_path / "b", pkg(devDependencies=deps, scripts={"start": "electron .", "dev:renderer": "vite"})))
    assert (f.kind, f.how, f.argv) == ("desktop-web", "command", ("npm", "run", "dev:renderer"))
    assert pl.find(make(tmp_path / "c", pkg(devDependencies=deps, scripts={"start": "electron ."}))) is None


def test_tauri_static_then_before_dev_command(tmp_path):
    conf = {"build": {"frontendDist": "../dist", "devUrl": "http://localhost:1420", "beforeDevCommand": "npm run dev"}}
    f = pl.find(make(tmp_path / "a", {"src-tauri/tauri.conf.json": conf, "dist/index.html": "<p>"}))
    assert (f.kind, f.how, f.static_dir) == ("desktop-web", "static", "dist")
    f = pl.find(make(tmp_path / "b", {"src-tauri/tauri.conf.json": conf}))
    assert (f.how, f.argv) == ("command", ("/bin/sh", "-c", "npm run dev"))


def test_capacitor_webdir_then_script(tmp_path):
    f = pl.find(make(tmp_path / "a", {"capacitor.config.ts": "export default { webDir: 'www' };", "www/index.html": "<p>"}))
    assert (f.kind, f.how, f.static_dir) == ("phone-web", "static", "www")
    f = pl.find(make(tmp_path / "b", {"capacitor.config.json": {"webDir": "www"}, **pkg(scripts={"start": "ionic serve"})}))
    assert (f.how, f.argv) == ("command", ("npm", "run", "start"))


# ---- 3. websites

def test_website_scripts_in_order_and_missing(tmp_path, fakebin):
    scripts = {"serve": "x", "dev": "vite", "preview": "p"}
    top = make(tmp_path / "w", pkg(scripts=scripts, dependencies={"vite": "1"}))
    f = pl.find(top)
    assert (f.kind, f.how, f.argv) == ("website", "command", ("npm", "run", "dev"))
    assert f.missing == "Node isn't installed on this laptop"
    fakebin.add("node")
    assert pl.find(top).missing == "its dependencies aren't installed in the project folder"
    (top / "node_modules").mkdir()
    assert pl.find(top).missing == ""
    g = pl.find(make(tmp_path / "s", pkg(scripts={"start": "node s.js", "dev": "x"})))
    assert g.argv == ("npm", "run", "dev") and g.missing == ""   # `dev` before `start`; no dependencies declared: nothing to install
    h = pl.find(make(tmp_path / "t", pkg(scripts={"serve": "x", "preview": "p", "start": "node s.js"})))
    assert h.argv == ("npm", "run", "start")
    i = pl.find(make(tmp_path / "u", pkg(scripts={"serve": "x", "preview": "p"})))
    assert i.argv == ("npm", "run", "preview")


def test_a_built_folder_that_main_does_not_hold_is_not_found_as_static(tmp_path):
    top = make(tmp_path / "w", {"README": "x"})
    (top / "dist").mkdir()
    (top / "dist" / "index.html").write_text("<p>built, never committed")
    assert pl.find(top) is None
    (top / ".all-nighter").mkdir()
    (top / pl.OVERRIDE_FILE).write_text('kind = "website"\nstatic = "dist"\n')
    assert pl.find(top) is None                       # the override's folder is held to the same rule
    _git(top, "add", "-A")
    _git(top, "commit", "-q", "-m", "build")
    assert (pl.find(top).how, pl.find(top).static_dir) == ("static", "dist")
    other = make(tmp_path / "x", {"README": "x"})
    _git(other, "checkout", "-q", "-b", "work")
    (other / "index.html").write_text("<p>only on the work branch")
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "page")
    assert pl.find(other) is None                     # main has none, whatever branch is checked out


def test_a_clone_whose_default_branch_is_trunk_agrees_between_find_and_the_checkout(tmp_path):
    # the reviewer's case: `dist/index.html` is committed on `trunk` (the clone's default), the checked-out branch is `feat`
    origin = tmp_path / "origin"
    make(origin, {"dist/index.html": "<p>built", "README": "x"})
    _git(origin, "branch", "-m", "main", "trunk")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    _git(clone, "checkout", "-q", "-b", "feat")
    _git(clone, "rm", "-q", "--cached", "dist/index.html")   # the branch does not hold it; the file stays in the folder
    _git(clone, "commit", "-q", "-m", "drop the build on the branch")
    found = pl.find(clone)
    assert found is not None and (found.how, found.static_dir) == ("static", "dist")
    sha = pl.base_sha(clone)
    assert sha == subprocess.run(["git", "-C", str(clone), "rev-parse", "origin/trunk"], check=True, capture_output=True,
                                 text=True).stdout.strip()
    assert pl.LiveRunner(tmp_path / "copy", clone)._base_sha(clone) == sha     # the checkout starts from the same commit


def test_procfile_makefile_and_plain_index(tmp_path):
    f = pl.find(make(tmp_path / "a", {"Procfile": "release: x\nweb: python3 app.py\n", "index.html": "<p>"}))
    assert (f.how, f.argv, f.source) == ("command", ("/bin/sh", "-c", "python3 app.py"), "Procfile web: line")
    f = pl.find(make(tmp_path / "b", {"Makefile": "all:\n\techo\nstart:\n\tpython3 s.py\n"}))
    assert (f.how, f.argv) == ("command", ("make", "-s", "start"))
    for folder in (".", "public", "dist", "build", "out", "site"):
        files = {f"{folder}/index.html" if folder != "." else "index.html": "<p>"}
        f = pl.find(make(tmp_path / f"p-{folder}", files))
        assert (f.kind, f.how, f.static_dir) == ("website", "static", folder)


def test_package_scripts_beat_procfile_and_index(tmp_path):
    f = pl.find(make(tmp_path / "a", {**pkg(scripts={"start": "node s.js"}), "Procfile": "web: x", "index.html": "<p>"}))
    assert f.argv == ("npm", "run", "start")


# ---- 4. command-line tools

def test_package_bin_string_and_dict(tmp_path):
    f = pl.find(make(tmp_path / "a", pkg(name="@team/clip", bin="./bin/clip.js")))
    assert (f.kind, f.how, f.argv, f.name) == ("cli", "tool", ("node", "bin/clip.js"), "clip")
    assert f.source == 'package.json "bin" clip'
    f = pl.find(make(tmp_path / "b", pkg(name="x", bin={"other": "o.js", "clip": "c.js"})))
    assert f.argv[0] == "node" and f.name in ("other", "clip")


def test_pyproject_script_runs_by_import_with_paths(tmp_path):
    files = {"pyproject.toml": '[project]\nname = "clip"\n[project.scripts]\nclip = "clip.cli:main"\n', "src/clip/cli.py": "def main(): pass\n"}
    f = pl.find(make(tmp_path / "a", files))
    assert (f.kind, f.how, f.name, f.source) == ("cli", "tool", "clip", "pyproject [project.scripts] clip")
    assert f.argv[:2] == ("python3", "-c")
    code = f.argv[2]
    assert "import clip.cli as m" in code and "sys.argv[0] = 'clip'" in code and "sys.exit(m.main())" in code
    assert "'src'" in code and "'.'" in code
    g = pl.find(make(tmp_path / "b", {**files, ".venv/bin/python": ""}))
    assert g.argv[0] == ".venv/bin/python"
    # the code runs: it imports the module and passes its exit code on
    (tmp_path / "a" / "src" / "clip" / "__init__.py").write_text("")
    (tmp_path / "a" / "src" / "clip" / "cli.py").write_text("import sys\ndef main():\n    print(sys.argv[0], sys.argv[1:])\n    return 3\n")
    out = subprocess.run([*f.argv, "hello"], cwd=tmp_path / "a", capture_output=True, text=True)
    assert out.returncode == 3 and out.stdout.strip() == "clip ['hello']"


def test_makefile_run_target_takes_no_typed_words(tmp_path):
    f = pl.find(make(tmp_path / "a", {"Makefile": "run:\n\techo hi\n"}))
    assert (f.kind, f.how, f.argv, f.name) == ("cli", "tool", ("make", "-s", "run"), "make run")


def test_single_executable_in_bin(tmp_path):
    f = pl.find(make(tmp_path / "a", {"bin/clip": "#!/bin/sh\necho hi\n"}, executable=("bin/clip",)))
    assert (f.kind, f.how, f.argv, f.name) == ("cli", "tool", ("./bin/clip",), "clip")
    assert pl.find(make(tmp_path / "b", {"bin/a": "#!/bin/sh\n", "bin/b": "#!/bin/sh\n"}, executable=("bin/a", "bin/b"))) is None


def test_nothing_found(tmp_path):
    assert pl.find(make(tmp_path / "a", {"README.md": "hi"})) is None
    assert pl.find(tmp_path / "missing") is None


# ---- subfolder, native bridge, no git

def test_project_in_a_subfolder_of_a_repo(tmp_path):
    top = make(tmp_path / "repo", {"apps/web/index.html": "<p>", "README.md": "x"})
    f = pl.find(top / "apps" / "web")
    assert (f.subdir, f.static_dir) == ("apps/web", ".")
    assert pl.find(make(tmp_path / "plain", {"index.html": "<p>"}, git=False)).subdir == ""


def test_native_bridge_scan(tmp_path):
    base = {"index.html": "<p>"}
    for i, text in enumerate(("window.electron.send()", "window.__TAURI__.invoke", "import '@capacitor/camera'")):
        f = pl.find(make(tmp_path / f"n{i}", {**base, "src/app.js": text}))
        assert f.native_bridge is True
    assert pl.find(make(tmp_path / "none", {**base, "src/app.js": "console.log(1)"})).native_bridge is False
    # never node_modules
    f = pl.find(make(tmp_path / "nm", {**base, "node_modules/x/i.js": "window.electron"}, git=False))
    assert f.native_bridge is False
    # a capped scan: a marker past the cap is not read
    big = "x" * (pl.SCAN_FILE_MAX + 10) + "window.electron"
    assert pl.find(make(tmp_path / "big", {**base, "src/big.js": big})).native_bridge is False


# ---- reads only, never runs

def test_find_runs_nothing(tmp_path, monkeypatch):
    called = []
    real = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: called.append(a) or real(*a, **k))
    top = make(tmp_path / "a", pkg(scripts={"start": "touch ran.txt"}))
    pl.find(top)
    assert not (top / "ran.txt").exists()
    assert all(a[0][0] == "git" for a in called)
