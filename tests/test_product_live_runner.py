"""`productlive.LiveRunner` and `clean_env`: the throwaway checkout of main, the static page server, a start command,
the one-per-laptop lock, the idle stop and state.json (docs/product-live.md, "The throwaway checkout"). No test reaches the network or a model."""

import http.client
import json
import os
import socket
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gatekeeper import productlive as pl

SERVER = '''import http.server, os
open("envnames.txt", "w").write("\\n".join(sorted(os.environ)))
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"hello from the product"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''


def _git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, env=env).stdout


def make(root: Path, files: dict, executable=()) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if isinstance(text, str) else json.dumps(text))
        if rel in executable:
            p.chmod(0o755)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return root


def commit(root: Path, files: dict, message="next"):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


@pytest.fixture(autouse=True)
def live_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_PRODUCT_LIVE_DIR", str(tmp_path / "live"))
    monkeypatch.setattr(pl, "WATCH_TICK", 0.1)
    return tmp_path / "live"


@pytest.fixture
def runner(tmp_path):
    made = []

    def new(project, name="copy"):
        r = pl.LiveRunner(tmp_path / name, project)
        made.append(r)
        return r

    yield new
    for r in made:
        r.close()


def wait(cond, seconds=20.0, what="the condition"):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def settle(r, seconds=20.0):
    """Stop answers at once and tears down on a worker: wait for that worker."""
    wait(lambda: r._reaping == 0, seconds, "the teardown to end")


def get(url, path="/", method="GET"):
    host, port = url.split("//")[1].rstrip("/").split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=5)
    c.request(method, path)
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, dict(r.getheaders()), body


def raw_get(url, target):
    """A request line sent as it is, so a `../` reaches the server unchanged."""
    host, port = url.split("//")[1].rstrip("/").split(":")
    with socket.create_connection((host, int(port)), timeout=5) as s:
        s.sendall(f"GET {target} HTTP/1.0\r\nHost: x\r\n\r\n".encode())
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    return int(data.split(b" ", 2)[1]), data


def group_gone(pgid):
    try:
        os.killpg(pgid, 0)
    except (ProcessLookupError, PermissionError):
        return True
    return False


def web_project(tmp_path, name="web", procfile="web: python3 server.py\n"):
    return make(tmp_path / name, {"Procfile": procfile, "server.py": SERVER})


# ---- clean_env

def test_clean_env_keeps_the_allow_list_and_drops_secrets(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-aaaa")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_aaaa")
    monkeypatch.setenv("GH_HOST", "x")
    monkeypatch.setenv("RELATE_OWNER_KEY_FILE", "/home/x/owner.key")
    monkeypatch.setenv("RELATE_ANYTHING", "1")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "s")
    monkeypatch.setenv("MY_PASSWORD", "p")
    monkeypatch.setenv("OTHER_AUTH_THING", "a")
    monkeypatch.setenv("SOME_RANDOM", "kept-not")
    env = pl.clean_env({"PORT": "123", "HOST": "127.0.0.1", "BROWSER": "none", "TERM": "xterm", "COLUMNS": "80",
                        "LINES": "24", "PYTHONPATH": "src", "NODE_ENV": "development",
                        "GITHUB_TOKEN": "ghp_bbbb", "ANTHROPIC_API_KEY": "sk-ant-x", "RELATE_OWNER_KEY_FILE": "/x",
                        "GH_TOKEN": "t", "STRIPE_KEY": "k"})
    assert env["PORT"] == "123" and env["PYTHONPATH"] == "src" and env["NODE_ENV"] == "development"
    assert env["TERM"] == "xterm" and env["COLUMNS"] == "80" and "PATH" in env and "HOME" in env
    for gone in ("ANTHROPIC_API_KEY", "GITHUB_TOKEN", "GH_HOST", "GH_TOKEN", "RELATE_OWNER_KEY_FILE", "RELATE_ANYTHING",
                 "AWS_SECRET_ACCESS_KEY", "MY_PASSWORD", "OTHER_AUTH_THING", "STRIPE_KEY", "SOME_RANDOM"):
        assert gone not in env
    assert not any("sk-ant" in v or "ghp_" in v or "owner.key" in v for v in env.values())


def test_live_root_is_private(live_dir):
    root = pl.live_root()
    assert root == live_dir and (root.stat().st_mode & 0o077) == 0


# ---- the checkout

def test_checkout_is_main_not_the_working_folder(tmp_path, runner):
    top = make(tmp_path / "repo", {"a.txt": "committed\n", ".gitignore": "node_modules\n", "index.html": "<p>"})
    (top / "a.txt").write_text("dirty\n")
    (top / "new.txt").write_text("untracked\n")
    (top / "node_modules" / "dep").mkdir(parents=True)
    r = runner(top)
    out = r.checkout()
    assert (out / "a.txt").read_text() == "committed\n" and not (out / "new.txt").exists()
    assert (top / "a.txt").read_text() == "dirty\n" and (top / "new.txt").read_text() == "untracked\n"
    assert (out / "node_modules").is_symlink() and (out / "node_modules").resolve() == (top / "node_modules").resolve()
    assert out.parent == pl.live_root() and len(out.name) == 16
    assert _git(top, "status", "--short").count("\n") == 2   # a.txt and new.txt only; nothing of ours
    assert not (top / ".git" / "index.lock").exists()


def test_checkout_follows_main_not_the_branch_and_is_remade_when_main_moves(tmp_path, runner):
    top = make(tmp_path / "repo", {"a.txt": "one\n"})
    _git(top, "checkout", "-q", "-b", "feature")
    commit(top, {"a.txt": "feature\n"})
    r = runner(top)
    out = r.checkout()
    assert (out / "a.txt").read_text() == "one\n"
    again = r.checkout()
    assert again == out and (again / "a.txt").read_text() == "one\n"
    _git(top, "checkout", "-q", "main")
    commit(top, {"a.txt": "two\n"})
    third = r.checkout()
    assert third == out and (third / "a.txt").read_text() == "two\n"
    assert _git(top, "worktree", "list").count("\n") == 2   # the project and one throwaway


def test_checkout_of_a_subfolder_project_and_master_fallback(tmp_path, runner):
    top = tmp_path / "repo"
    top.mkdir()
    (top / "apps" / "web").mkdir(parents=True)
    (top / "apps" / "web" / "index.html").write_text("<p>")
    _git(top, "init", "-q", "-b", "master")
    _git(top, "add", "-A")
    _git(top, "commit", "-q", "-m", "x")
    r = runner(top / "apps" / "web")
    out = r.checkout()
    assert out.name == "web" and out.parent.name == "apps" and (out / "index.html").is_file()


def test_checkout_refuses_a_folder_that_is_not_in_git(tmp_path, runner):
    (tmp_path / "plain").mkdir()
    with pytest.raises(pl.LiveError):
        runner(tmp_path / "plain").checkout()


# ---- static

def test_static_serves_files_the_fallback_and_refuses_escapes(tmp_path, runner):
    secret = tmp_path / "secret.txt"
    secret.write_text("outside")
    top = tmp_path / "repo"
    (top / "site" / "sub").mkdir(parents=True)
    (top / "site" / "index.html").write_text("<p>home")
    (top / "site" / "app.js").write_text("console.log(1)")
    (top / "site" / "sub" / "index.html").write_text("<p>sub")
    (top / "site" / "leak").symlink_to(secret)
    (top / "site" / "leak.txt").symlink_to(secret)
    (top / "site" / ".hidden").write_text("dot")
    (top / "pl.py").write_text("")
    (top / pl.OVERRIDE_FILE).parent.mkdir()
    (top / pl.OVERRIDE_FILE).write_text('kind = "website"\nstatic = "site"\n')
    _git(top, "init", "-q", "-b", "main")
    _git(top, "add", "-A")
    _git(top, "commit", "-q", "-m", "x")
    r = runner(top)
    assert r.start()["starting"] is True
    wait(lambda: r.state()["running"], what="the static server")
    st = r.state()
    assert st["running"] and st["url"].startswith("http://127.0.0.1:") and st["error"] == "" and st["since"]
    url = st["url"]
    status, headers, body = get(url)
    assert (status, body) == (200, b"<p>home") and headers["Cache-Control"] == "no-store"
    assert get(url, "/app.js")[1]["Content-Type"].startswith("text/javascript")
    assert get(url, "/sub/")[2] == b"<p>sub" and get(url, "/sub")[2] == b"<p>sub"
    assert get(url, "/some/route")[2] == b"<p>home"                       # no dot: the app's own route
    assert get(url, "/missing.png")[0] == 404                             # a dot: a real file that is not there
    assert get(url, "/", "POST")[0] == 405
    assert get(url, "/", "HEAD")[0] == 200
    for target in ("/../secret.txt", "/%2e%2e/secret.txt", "/sub/../../secret.txt", "/..%2fsecret.txt", "/.hidden"):
        status, data = raw_get(url, target)
        assert status in (404, 400) and b"outside" not in data
    for target in ("/leak", "/leak.txt"):
        status, data = raw_get(url, target)
        assert status == 404 and b"outside" not in data


def test_static_serves_the_committed_clipboard_build(tmp_path, runner):
    repo = Path(__file__).resolve().parent.parent
    dist = repo / "templates" / "clipboard" / "dist"
    top = tmp_path / "repo"
    (top / "dist").mkdir(parents=True)
    for p in dist.rglob("*"):
        if p.is_file():
            (top / "dist" / p.relative_to(dist)).parent.mkdir(parents=True, exist_ok=True)
            (top / "dist" / p.relative_to(dist)).write_bytes(p.read_bytes())
    (top / "app.json").write_text('{"expo": {"name": "Clipboard"}}')
    (top / "package.json").write_text('{"name": "clipboard", "dependencies": {"expo": "1"}}')
    _git(top, "init", "-q", "-b", "main")
    _git(top, "add", "-A")
    _git(top, "commit", "-q", "-m", "x")
    r = runner(top)
    assert r.found().how == "static"
    r.start()
    wait(lambda: r.state()["running"], what="the static server")
    st = r.state()
    assert st["running"]
    status, _, body = get(st["url"])
    assert status == 200 and b"<html" in body.lower()


# ---- a start command

def test_command_comes_up_answers_and_stops_leaving_nothing(tmp_path, runner):
    top = web_project(tmp_path)
    r = runner(top)
    st = r.start()
    assert st["starting"] or st["running"]
    wait(lambda: r.state()["running"], what="the product to answer")
    st = r.state()
    assert st["url"].startswith("http://127.0.0.1:") and not st["starting"] and st["error"] == ""
    assert get(st["url"])[2] == b"hello from the product"
    pgid = r._proc.pid
    r.stop("test")
    settle(r)
    assert r.state() == {"running": False, "starting": False, "url": None, "error": "", "elsewhere": False, "since": None}
    assert group_gone(pgid)
    with pytest.raises(OSError):
        get(st["url"])


def test_stop_leaves_no_group_behind_twenty_times(tmp_path, runner):
    for i in range(20):
        r = runner(web_project(tmp_path, name=f"web{i}"))
        r.start()
        wait(lambda: r._proc is not None, 10, "the command to start")
        pgid = r._proc.pid
        r.stop("loop")
        settle(r)
        assert group_gone(pgid), f"group still there after stop {i}"
        assert r.state()["running"] is False


def test_command_environment_holds_no_key_and_runs_in_the_checkout(tmp_path, runner, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-zzzz")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_zzzz")
    monkeypatch.setenv("RELATE_OWNER_KEY_FILE", "/x/owner.key")
    top = web_project(tmp_path)
    (top / "server.py").write_text(SERVER + "# edited, not committed\n")
    r = runner(top)
    r.start()
    wait(lambda: r.state()["running"])
    names = (r.checkout() / "envnames.txt").read_text().split("\n")
    assert {"PORT", "HOST", "BROWSER", "PATH"} <= set(names)
    assert not [n for n in names if n.startswith(("ANTHROPIC_", "GITHUB_", "RELATE_", "GH_"))]
    assert not (top / "envnames.txt").exists()   # it ran in the throwaway checkout
    r.stop()


def test_start_while_running_returns_the_state_as_is(tmp_path, runner):
    r = runner(web_project(tmp_path))
    r.start()
    wait(lambda: r.state()["running"])
    first = r.state()
    assert r.start() == first
    r.stop()


def test_command_that_never_answers_fails_with_the_reason(tmp_path, runner, monkeypatch):
    monkeypatch.setattr(pl, "READY_SECONDS", 1.5)
    r = runner(web_project(tmp_path, procfile="web: echo warming up; sleep 60\n"))
    r.start()
    wait(lambda: r.state()["error"], 15, "the failure")
    st = r.state()
    assert not st["running"] and not st["starting"] and st["url"] is None
    assert "didn't answer within 1.5 seconds" in st["error"] and "warming up" in st["error"]
    settle(r)
    assert not r.state()["elsewhere"]   # the lock was let go


def test_command_that_exits_early_shows_its_last_lines_with_secrets_hidden(tmp_path, runner):
    r = runner(web_project(tmp_path, procfile="web: echo 'line one'; echo 'token sk-ant-api03-abcdefgh1234'; exit 3\n"))
    r.start()
    wait(lambda: r.state()["error"], 15, "the failure")
    st = r.state()
    assert not st["running"] and "stopped before it answered" in st["error"] and "line one" in st["error"]
    assert "sk-ant-api03-abcdefgh1234" not in st["error"]


def test_a_product_that_dies_later_is_noticed(tmp_path, runner):
    r = runner(web_project(tmp_path))
    r.start()
    wait(lambda: r.state()["running"])
    os_pid = r._proc.pid
    import signal
    os.killpg(os_pid, signal.SIGKILL)
    wait(lambda: not r.state()["running"], 10, "the stop to be noticed")
    assert "stopped by itself" in r.state()["error"]
    settle(r)
    assert not r.state()["elsewhere"]


def test_missing_things_stop_the_start_with_the_reason(tmp_path, runner):
    top = make(tmp_path / "n", {"package.json": {"scripts": {"start": "node s.js"}, "dependencies": {"x": "1"}}, "s.js": ""})
    r = runner(top)
    st = r.start()
    assert not st["running"] and not st["starting"]
    assert st["error"] in ("Its dependencies aren't installed in the project folder", "Node isn't installed on this laptop")
    empty = make(tmp_path / "e", {"README.md": "x"})
    assert "no product" in runner(empty).start()["error"]


# ---- the lock

def test_one_running_product_per_laptop(tmp_path, runner):
    a = runner(web_project(tmp_path, "one"), "copy1")
    b = runner(web_project(tmp_path, "two"), "copy2")
    a.start()
    wait(lambda: a.state()["running"])
    assert b.state()["elsewhere"] is True
    st = b.start()
    assert st["elsewhere"] is True and not st["running"] and not st["starting"] and b._proc is None   # answered in the call
    assert a.state()["elsewhere"] is False
    a.stop()
    settle(a)
    assert b.state()["elsewhere"] is False
    b.start()
    wait(lambda: b.state()["running"])
    assert a.state()["elsewhere"] is True
    b.stop()


# ---- idle

def test_idle_stops_a_web_product_and_touch_keeps_it(tmp_path, runner, monkeypatch):
    monkeypatch.setattr(pl, "IDLE_SECONDS", 1.0)
    r = runner(web_project(tmp_path))
    r.start()
    wait(lambda: r.state()["running"])
    pgid = r._proc.pid
    for _ in range(12):   # 2.4 seconds of heartbeats, longer than the idle time
        r.touch()
        time.sleep(0.2)
    assert r.state()["running"]
    wait(lambda: not r.state()["running"], 8, "the idle stop")
    settle(r)
    assert group_gone(pgid)
    assert r.state()["error"] == ""


def test_idle_stops_a_static_product(tmp_path, runner, monkeypatch):
    monkeypatch.setattr(pl, "IDLE_SECONDS", 0.5)
    top = make(tmp_path / "s", {"index.html": "<p>"})
    r = runner(top)
    r.start()
    wait(lambda: r.state()["running"], what="the static server")
    url = r.state()["url"]
    assert get(url)[0] == 200
    wait(lambda: not r.state()["running"], 8, "the idle stop")
    settle(r)
    with pytest.raises(OSError):
        get(url)


# ---- a tool

def test_tool_start_only_prepares_the_checkout(tmp_path, runner):
    top = make(tmp_path / "t", {"bin/clip": "#!/bin/sh\necho hi\n", ".gitignore": ".venv\n"}, executable=("bin/clip",))
    r = runner(top)
    f = r.found()
    assert f.how == "tool"
    r.start()
    wait(lambda: r.state()["running"], what="the tool's checkout")
    st = r.state()
    assert st["running"] and st["url"] is None and st["error"] == ""
    out = r.checkout()
    assert (out / "bin" / "clip").is_file()
    assert subprocess.run(list(f.argv), cwd=out, capture_output=True, text=True).stdout.strip() == "hi"
    r.stop()
    assert not r.state()["running"]


# ---- state.json

def test_state_json_is_written_and_found_at_only_moves_with_what_is_found(tmp_path, runner, monkeypatch):
    monkeypatch.setattr(pl, "KEY_SECONDS", 0)
    top = web_project(tmp_path)
    r = runner(top)
    path = pl.state_dir(tmp_path / "copy") / "state.json"
    r.found()
    first = json.loads(path.read_text())
    assert first["found"] == {"kind": "website", "how": "command", "source": "Procfile web: line", "name": "web",
                              "frame": "browser", "missing": ""}
    assert first["live_at"] is None and first["live_shows"] is None and first["found_at"].endswith("Z")
    r.start()
    wait(lambda: r.state()["running"])
    live = json.loads(path.read_text())
    assert live["live_shows"] == "live-website" and live["live_at"].endswith("Z") and live["found_at"] == first["found_at"]
    r.stop()
    after = json.loads(path.read_text())
    assert after["live_at"] is None and after["live_shows"] is None and after["found_at"] == first["found_at"]
    assert not list(path.parent.glob("*.tmp"))
    # a new page server on the same folder keeps found_at; another product moves it
    r2 = runner(top)
    r2.found()
    assert json.loads(path.read_text())["found_at"] == first["found_at"]
    time.sleep(1.1)
    commit(top, {"Procfile": "x: y\n", "index.html": "<p>"})
    r2.found()
    moved = json.loads(path.read_text())
    assert moved["found"]["how"] == "static" and moved["found_at"] != first["found_at"]


def test_state_json_for_nothing_found_and_the_tool_first_run(tmp_path, runner):
    r = runner(make(tmp_path / "n", {"README.md": "x"}))
    r.found()
    body = json.loads((pl.state_dir(tmp_path / "copy") / "state.json").read_text())
    assert body["found"] is None and body["live_at"] is None
    t = make(tmp_path / "t", {"Makefile": "run:\n\techo hi\n"})
    r2 = runner(t, "copy2")
    r2.start()
    wait(lambda: r2.state()["running"], what="the tool's checkout")
    r2.mark_live()
    body = json.loads((pl.state_dir(tmp_path / "copy2") / "state.json").read_text())
    assert body["live_shows"] == "live-cli" and body["live_at"].endswith("Z")
    r2.stop()
    assert json.loads((pl.state_dir(tmp_path / "copy2") / "state.json").read_text())["live_at"] is None


def test_found_is_cached_and_looked_again_when_the_head_moves(tmp_path, runner, monkeypatch):
    monkeypatch.setattr(pl, "KEY_SECONDS", 0)
    top = make(tmp_path / "w", {"index.html": "<p>"})
    r = runner(top)
    a = r.found()
    assert r.found() is a
    commit(top, {"Procfile": "web: x\n", "package.json": '{"scripts": {"dev": "vite"}}'})
    assert r.found() is not a and r.found().argv == ("npm", "run", "dev")


def test_found_looks_at_git_at_most_every_ten_seconds_and_not_under_the_lock(tmp_path, runner, monkeypatch):
    top = make(tmp_path / "w", {"index.html": "<p>"})
    r = runner(top)
    looks, held = [], []
    real = r._key

    def counting():
        looks.append(1)
        held.append(r._mu._is_owned())   # the runner's lock is not held while git is asked
        return real()

    monkeypatch.setattr(r, "_key", counting)
    assert pl.KEY_SECONDS == 10.0
    first = r.found()
    for _ in range(20):
        assert r.found() is first
    assert len(looks) == 1 and held == [False]
    monkeypatch.setattr(pl, "KEY_SECONDS", 0)
    commit(top, {"Procfile": "web: x\n", "package.json": '{"scripts": {"dev": "vite"}}'})
    assert r.found() is not first and len(looks) == 2


def test_the_files_that_name_a_product_invalidate_the_cache(tmp_path, runner, monkeypatch):
    monkeypatch.setattr(pl, "KEY_SECONDS", 0)
    top = make(tmp_path / "w", {"README": "x"})
    r = runner(top)
    assert r.found() is None
    (top / "index.html").write_text("<p>")           # not committed: still not found
    assert r.found() is None
    (top / "bin").mkdir()
    (top / "bin" / "clip").write_text("#!/bin/sh\n")
    (top / "bin" / "clip").chmod(0o755)
    assert r._key()[2] != ()                          # `index.html` and `bin` are among the files that are watched
    names = {rel for rel, *_ in r._key()[2]}
    assert {"index.html", "bin"} <= names


def _static_found(folder):
    return pl.Found(kind="website", how="static", argv=(), static_dir=folder, build=(), subdir="", source="x", name="x",
                    native_bridge=False, missing="")


def test_a_static_folder_that_is_a_link_out_of_the_checkout_is_refused(tmp_path, runner):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "index.html").write_text("outside secret")
    top = tmp_path / "repo"
    top.mkdir()
    (top / "public").symlink_to(outside)
    make(top, {"README": "x"})
    r = runner(top)
    product = r.checkout()
    with pytest.raises(pl.LiveError, match="leads outside the project"):
        r._serve_static(_static_found("public"), product, pl.threading.Event())
    assert r.state()["running"] is False and r._server is None


def test_a_built_folder_kept_only_in_the_working_folder_is_never_served(tmp_path, runner):
    top = make(tmp_path / "repo", {"README": "x"})
    (top / "dist").mkdir()
    (top / "dist" / "index.html").write_text("<p>not committed")
    r = runner(top)
    assert r.found() is None
    product = r.checkout()
    with pytest.raises(pl.LiveError, match="isn't on the main branch"):
        r._serve_static(_static_found("dist"), product, pl.threading.Event())
    assert r._server is None


def test_a_launch_that_stop_cancelled_never_marks_a_later_run_as_running(tmp_path, runner):
    r = runner(web_project(tmp_path))
    found = r.found()
    stale = pl.threading.Event()
    r._cancel = pl.threading.Event()   # the later run's own event
    stale.set()                        # the first run was stopped; its launch thread is still on its way up
    r._up("http://127.0.0.1:1/old/", found, stale)
    assert r.state()["running"] is False and r.state()["url"] is None
    # even an event nobody set cannot count when it is not the current run's
    r._up("http://127.0.0.1:1/old/", found, pl.threading.Event())
    assert r.state()["running"] is False and r._url is None
    r._up("http://127.0.0.1:2/new/", found, r._cancel)
    assert r.state()["running"] is True and r.state()["url"] == "http://127.0.0.1:2/new/"
    r.stop()


def test_stop_then_run_again_comes_up_with_the_new_url_only(tmp_path, runner):
    r = runner(web_project(tmp_path))
    r.start()
    wait(lambda: r.state()["running"])
    old = r.state()["url"]
    r.stop("stopped")
    r.start()
    wait(lambda: r.state()["running"])
    assert r.state()["url"] != old and get(r.state()["url"])[2] == b"hello from the product"
    r.stop()


VITE = ("--", "--port", "4567", "--host", "127.0.0.1", "--strictPort")


@pytest.mark.parametrize("scripts, deps, extra", [
    ({"dev": "vite"}, {}, VITE),
    ({"dev": "vite --open && echo ok"}, {}, ()),   # the flags would land on `echo`: the script runs as it is, PORT and HOST in the environment
    ({"dev": "concurrently \"vite\" \"node api.js\""}, {}, ()),
    ({"dev": "vite | cat"}, {}, ()),
    ({"dev": "PORT=1 vite --open"}, {}, ("--", "--port", "4567", "--host", "127.0.0.1", "--strictPort")),
    ({"dev": "astro dev"}, {}, ("--", "--port", "4567", "--host", "127.0.0.1")),
    ({"dev": "next dev"}, {}, ()),
    ({"dev": "vite --mode $MODE"}, {}, VITE),
    ({"dev": "cross-env NODE_ENV=x vite"}, {}, VITE),
    ({"dev": "npx --yes vite"}, {}, VITE),
    ({"dev": "pnpm exec vite --open"}, {}, VITE),
    ({"dev": "vite build && vite preview"}, {}, VITE),   # npm appends the flags to the LAST command
    ({"dev": "tsc && vite"}, {}, VITE),
    ({"dev": "export FOO=1 && vite"}, {}, VITE),
    ({"dev": "vite # open it"}, {}, ()),   # the flags would land in the comment
    ({"dev": "vite \\\n --open"}, {}, VITE),   # a backslash-newline continues the line
    ({"dev": "vite; run-p a b"}, {}, ()),
    ({"dev": "(cd app && vite)"}, {}, ()),
    ({"dev": "npm-run-all --parallel vite api"}, {}, ()),
    ({"dev": "expo start --web"}, {}, ("--", "--port", "4567")),
    ({"dev": "echo hi && expo start --web"}, {}, ("--", "--port", "4567")),
    ({"dev": "expo start --web && echo done"}, {}, ()),
    ({"dev": "concurrently \"expo start\" \"node api.js\""}, {}, ()),
    ({"dev": "export FOO=1 && node server.js"}, {}, ()),
    ({"dev": "nodemon --watch invite.js"}, {}, ()),
])
def test_a_vite_start_command_gets_its_port_by_flag(tmp_path, runner, scripts, deps, extra):
    top = make(tmp_path / "w", {"package.json": {"scripts": scripts, "dependencies": deps}})
    r = runner(top)
    found = r.found()
    assert found.argv == ("npm", "run", "dev")
    assert r._command_argv(found, r.checkout(), 4567) == ("npm", "run", "dev") + extra


def test_a_vite_command_by_override_gets_the_flags_without_a_double_dash(tmp_path, runner):
    top = make(tmp_path / "w", {pl.OVERRIDE_FILE: 'kind = "website"\nrun = ["npx", "vite"]\n'})
    r = runner(top)
    assert r._command_argv(r.found(), r.checkout(), 4567) == ("npx", "vite", "--port", "4567", "--host", "127.0.0.1", "--strictPort")


@pytest.mark.parametrize("script, expo", [
    ("expo start --web", True), ("npx expo start", True), ("export FOO=1 && node server.js", False), ("expo-cli start", False),
])
def test_ci_is_set_only_for_the_word_expo_never_for_export(tmp_path, runner, script, expo):
    top = make(tmp_path / "w", {"package.json": {"scripts": {"dev": script}}})
    r = runner(top)
    assert r._mentions_expo(r.found(), r.checkout()) is expo


def test_a_late_cancelled_launch_writes_into_its_own_output_buffer_not_the_next_runs(tmp_path, runner):
    r = runner(web_project(tmp_path))
    mine = bytearray()
    r._buf = bytearray()                                 # the next run's buffer
    proc = r._spawn(("echo", "from the old run"), tmp_path, os.environ.copy(), mine)
    proc.wait(5)
    proc.reader.join(5)
    assert b"from the old run" in mine and bytes(r._buf) == b""


def test_a_late_build_end_of_a_cancelled_run_never_untracks_the_next_runs_process(tmp_path, runner):
    """Run 1's build ends while the test holds the runner's lock; Stop and run 2 happen in that gap; when run 1 gets the lock
    it must leave run 2's process in `_proc`."""
    r = runner(web_project(tmp_path))
    product = tmp_path / "product"
    product.mkdir()
    first = pl.threading.Event()
    r._cancel = first
    build = SimpleNamespace(build=("sleep", "0.5"))
    late = pl.threading.Thread(target=r._build, args=(build, product, first), daemon=True)
    late.start()
    wait(lambda: r._proc is not None, 5, "run 1's build to be tracked")
    old = r._proc
    r._mu.acquire()
    try:
        wait(lambda: old.poll() is not None, 5, "run 1's build to end")
        time.sleep(0.3)                                  # run 1 is now past its wait loop and blocked on the runner's lock
        first.set()
        bundle = r._detach()                             # what stop() does
        r._cancel = pl.threading.Event()
        second = subprocess.Popen(["sleep", "30"], start_new_session=True)
        r._proc = second
    finally:
        r._mu.release()
    r._reap_async(bundle)
    late.join(5)
    assert not late.is_alive()
    try:
        assert r._proc is second and second.poll() is None
    finally:
        pl.demotests._kill_group(second)
        second.wait(5)
        r._proc = None
        settle(r)


def test_a_start_while_a_group_is_still_dying_returns_at_once_and_waits_for_the_group_on_its_worker(tmp_path, runner, monkeypatch):
    log = tmp_path / "starts.log"
    monkeypatch.setattr(pl, "GROUP_GRACE", 1.0)
    stub = SERVER.replace("import http.server, os", "import http.server, os, signal, time\n"
                          "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                          f"open({str(log)!r}, 'a').write(str(os.getpid()) + ' ' + str(time.time()) + chr(10))", 1)
    r = runner(make(tmp_path / "web", {"Procfile": "web: python3 server.py\n", "server.py": stub}), "copy1")
    other = runner(tmp_path / "web", "copy2")            # a second page server on the same lock
    r.start()
    wait(lambda: r.state()["running"], 30, "the first run")
    pgid = r._proc.pid
    stopped = time.time()
    r.stop("stopped")
    t0 = time.monotonic()
    st = r.start()
    assert time.monotonic() - t0 < 0.5 and st["starting"] is True and not st["running"]
    assert other.state()["elsewhere"] is True            # the old group still holds the lock
    assert not group_gone(pgid)                          # it ignores SIGTERM: it lives until SIGKILL
    wait(lambda: r.state()["running"], 30, "the second run")
    assert group_gone(pgid)
    first, second = [line.split() for line in log.read_text().splitlines()]
    assert first[0] != second[0] and float(second[1]) - stopped >= 0.9   # the new process began after the grace period
    r.stop()
    settle(r)


def test_a_runner_with_no_project_finds_nothing_and_says_why(tmp_path, runner):
    r = runner(None)
    assert r.found() is None
    assert r.start()["error"] == "no product was found in the project"
    with pytest.raises(pl.LiveError, match="no project folder"):
        r.checkout()


# ---- find and start agree, and Run never goes by an old find

def test_run_looks_at_the_files_again_at_once(tmp_path, runner):
    top = make(tmp_path / "w", {"index.html": "<p>home"})
    r = runner(top)
    assert r.found().static_dir == "." and pl.KEY_SECONDS == 10.0
    _git(top, "mv", "index.html", "site_index.html")
    (top / "site").mkdir()
    _git(top, "mv", "site_index.html", "site/index.html")
    _git(top, "commit", "-q", "-m", "move the page")
    assert r.found().static_dir == "."                   # the cached one, up to 10 seconds old
    assert r.found(fresh=True).static_dir == "site"
    r2 = runner(top, "copy2")
    r2.found()
    _git(top, "mv", "site/index.html", "site/home.html")
    _git(top, "commit", "-q", "-m", "no page left")
    r2.start()                                           # not the cached find: nothing is there now
    assert r2.state()["error"] == "no product was found in the project" and not r2.state()["starting"]


def test_found_fresh_sees_a_commit_that_arrived_on_the_default_branch_by_a_fetch(tmp_path, runner):
    origin = tmp_path / "origin"
    make(origin, {"README": "x"})
    _git(origin, "branch", "-m", "main", "trunk")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    _git(clone, "checkout", "-q", "-b", "feat")           # HEAD stays put; only `origin/trunk` moves
    r = runner(clone)
    assert r.found() is None
    commit(origin, {"dist/index.html": "<p>built"}, "build lands on trunk")   # another clone's work reaching the shared origin
    _git(clone, "fetch", "-q", "origin")
    (clone / "dist").mkdir()
    (clone / "dist" / "index.html").write_text("<p>built")   # the built folder is on disk here too (find wants both)
    found = r.found(fresh=True)
    assert found is not None and (found.how, found.static_dir) == ("static", "dist")


# ---- the page server answers at once

SLOW_GIT = """#!/bin/sh
for a in "$@"; do
  if [ "$a" = "worktree" ]; then sleep 4; fi
done
exec {git} "$@"
"""


def test_start_stop_and_state_return_at_once_and_the_group_goes_soon_after(tmp_path, runner, monkeypatch):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "git").write_text(SLOW_GIT.format(git=shutil.which("git")))
    (stubs / "git").chmod(0o755)
    monkeypatch.setattr(pl, "GROUP_GRACE", 1.0)
    stub_server = SERVER.replace("import http.server, os", "import http.server, os, signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)")
    r = runner(make(tmp_path / "web", {"Procfile": "web: python3 server.py\n", "server.py": stub_server}))
    r.found()                                            # looked at with the real git first
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")

    def quick(call):
        t0 = time.monotonic()
        out = call()
        assert time.monotonic() - t0 < 0.5, f"{call} took {time.monotonic() - t0:.2f}s"
        return out

    # a slow checkout: start answers at once with `starting`, stop answers at once with nothing running
    st = quick(r.start)
    assert st["starting"] is True
    quick(lambda: r.stop("stopped"))
    assert r.state()["running"] is False and quick(r.state)["starting"] is False
    # a start straight after the stop waits for the old teardown on its worker, not on this thread
    assert quick(r.start)["starting"] is True
    monkeypatch.setenv("PATH", os.environ["PATH"].split(os.pathsep, 1)[1])   # the checkout is quick again from now on
    wait(lambda: r.state()["running"], 40, "the product after a slow checkout")
    pgid = r._proc.pid
    # a product that ignores SIGTERM
    quick(lambda: r.stop("stopped"))
    assert quick(r.state)["running"] is False
    wait(lambda: group_gone(pgid), 15, "the group to be gone")
    wait(lambda: r._reaping == 0, 15, "the teardown to end")
    assert r.state()["elsewhere"] is False


def test_state_hands_a_dead_product_to_a_worker_and_answers_at_once(tmp_path, runner, monkeypatch):
    import signal
    monkeypatch.setattr(pl, "GROUP_GRACE", 0.5)
    r = runner(web_project(tmp_path))
    r.start()
    wait(lambda: r.state()["running"], what="the product")
    proc = r._proc
    pgid = proc.pid
    real = pl._stop_group_confirmed

    def slow(proc):
        time.sleep(2)
        real(proc)

    monkeypatch.setattr(pl, "_stop_group_confirmed", slow)
    os.killpg(pgid, signal.SIGKILL)
    wait(lambda: proc.poll() is not None, 5, "the product to die")
    t0 = time.monotonic()
    st = r.state()
    assert time.monotonic() - t0 < 0.5 and not st["running"] and "stopped by itself" in st["error"]
    wait(lambda: r._reaping == 0, 10, "the teardown")
