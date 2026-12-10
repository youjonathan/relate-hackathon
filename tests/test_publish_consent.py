"""Syncing the team's plan through a public repo is a person's choice, asked once (docs/sync.md "Git mode",
docs/start.md, docs/join.md): `start --share git` and `join` look, anonymously (`git ls-remote https://github.com/OWNER/REPO`
with no token and no prompt), whether a github.com repo is public before the bridge first starts, and only a typed yes
carries on; a bridge that sees its repo public, or has never been able to tell, holds its pushes.

Nothing here calls GitHub: `RELATE_GITHUB_GIT` replaces `https://github.com` in the look with a stand-in web server on
127.0.0.1 (it serves a real repository the dumb way when "public", asks for a login when "private", answers 500 when
"unknown", and hangs when "hang"), and the "github.com" repo the plan is pushed to is a local bare repository that a
`url.<path>.insteadOf` setting (the project's own git settings, which `start` hands to the bridge) or a fake ssh answers
for. Every process a test starts is stopped by its process id."""

import contextlib
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from pathlib import Path

import pytest

from gatekeeper import keys, passkeys, start
from test_start_git import ENV as START_ENV, PASSPHRASE, TEST_FOLDERS, World, git, processes_naming, wait_for

BRIDGE = Path(__file__).resolve().parent.parent / "tools" / "shared-bridge" / "bridge.py"
PUBLIC_URL = "https://github.com/team/pantry"
GIT_ENV = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")


class Look:
    """A stand-in for github.com's git side on 127.0.0.1: what an anonymous `git ls-remote` of /team/pantry is answered with."""

    def __init__(self, mode="public"):
        self.mode, self.seen = mode, []
        self.repo = Path(tempfile.mkdtemp(prefix="look-", dir="/tmp")) / "pantry.git"
        rgit("init", "--bare", "-q", str(self.repo))
        tree = rgit("mktree", cwd=self.repo).stdout.strip() if False else subprocess.run(
            ["git", "mktree"], cwd=self.repo, env=GIT_ENV, input="", capture_output=True, text=True, check=True).stdout.strip()
        commit = subprocess.run(["git", "commit-tree", tree, "-m", "x"], cwd=self.repo, env=dict(
            GIT_ENV, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"),
            capture_output=True, text=True, check=True).stdout.strip()
        rgit("update-ref", "refs/heads/master", commit, cwd=self.repo)
        rgit("symbolic-ref", "HEAD", "refs/heads/master", cwd=self.repo)
        rgit("update-server-info", cwd=self.repo)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.seen.append({k.lower(): v for k, v in self.headers.items()})
                mode = outer.mode
                path = urlsplit(self.path).path
                if mode == "hang":
                    time.sleep(30)
                    return
                if mode == "unknown":
                    self.send_response(500)
                elif mode == "private" or not path.startswith("/team/pantry/"):
                    self.send_response(401 if mode == "private" else 404)
                    if mode == "private":
                        self.send_header("WWW-Authenticate", 'Basic realm="github"')
                else:
                    f = outer.repo / path[len("/team/pantry/"):]
                    if f.is_file():
                        data = f.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", "text/plain")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        assert self.server.server_address[1] != 8770
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.repo.parent, ignore_errors=True)


@pytest.fixture
def api():
    s = Look()
    try:
        yield s
    finally:
        s.close()


def rgit(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, capture_output=True, text=True, check=True)


class Net:
    """One 'GitHub' repo (a bare repo that `https://github.com/team/pantry` stands for) and any number of laptops."""

    def __init__(self, tmp, api):
        self.tmp, self.api = Path(tmp), api
        self.remote = self.tmp / "remote.git"
        rgit("init", "--bare", "-q", str(self.remote))
        priv, pub = keys.generate_keypair()
        self.pub = self.tmp / "owner.pub"
        keys.save_public_key(pub, self.pub)
        self.env = dict(GIT_ENV, RELATE_GITHUB_GIT=api.url)

    def laptop(self, copy):
        d = self.tmp / f"laptop-{copy}"
        (d / "shared").mkdir(parents=True)
        return {"copy": copy, "shared": d / "shared", "store": d / "plan.git", "log": d / "log",
                "answer": d / "publish.json", "home": f"home-{copy}-0001"}

    def command(self, lap, gated=True, extra=()):
        cmd = [sys.executable, str(BRIDGE), str(lap["shared"]), f"git:{PUBLIC_URL}" if gated else f"git:file://{self.remote}",
               "--mine", lap["copy"], "--git-store", str(lap["store"]), "--home-id", lap["home"], "--owner-pub", str(self.pub),
               "--python", sys.executable, "--log", str(lap["log"])]
        if gated:   # the project's own address rewrite, which `start` gives the bridge as it is
            cmd += ["--git-config", f"url.file://{self.remote}.insteadOf={PUBLIC_URL}", "--publish-file", str(lap["answer"])]
        return cmd + list(extra)

    def once(self, lap, gated=True):
        return subprocess.run(self.command(lap, gated, ["--once"]), capture_output=True, text=True, timeout=120, env=self.env)

    @contextlib.contextmanager
    def running(self, lap, every="0.3", look="0.5"):
        p = subprocess.Popen(self.command(lap, True, ["--every", every, "--visibility-every", look]), env=self.env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            yield p
        finally:
            p.terminate()
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

    def agree(self, lap, repo=PUBLIC_URL, agreed=True, seen="public", mode=0o600):
        lap["answer"].write_text(json.dumps({"repo": repo, "seen": seen, "agreed_public": agreed, "at": "2026-12-05T08:00:00+0000"}))
        os.chmod(lap["answer"], mode)

    def branch(self, copy):
        r = subprocess.run(["git", "rev-parse", "--verify", "-q", f"refs/heads/relate/{copy}"], cwd=self.remote, env=GIT_ENV,
                           capture_output=True, text=True)
        return r.stdout.strip() or None

    def state(self, lap):
        try:
            return json.loads((lap["store"] / "relate-state.json").read_text())
        except (OSError, ValueError):   # not written yet, or being swapped in
            return {"publish_blocked": None, "publish_blocked_rounds": 0, "last_error": None}

    def warnings(self, lap):
        try:
            return [x["warning"] for x in map(json.loads, lap["log"].read_text().splitlines()) if x.get("event") == "warning"]
        except OSError:
            return []


@pytest.fixture
def net(tmp_path, api):
    return Net(tmp_path, api)


# ---- the bridge: a repo seen public is pushed to only after a person agreed ---------------------------------

def test_a_repo_seen_public_with_no_kept_answer_is_not_pushed_to_but_other_copies_are_still_read(net, api):
    a, b = net.laptop("alpha"), net.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    (b["shared"] / "beta.jsonl").write_text("b1\n")
    assert net.once(b, gated=False).returncode == 0   # beta is on the same repo, with no gate of its own: it pushes
    r = net.once(a)
    assert r.returncode == 1 and "now public" in r.stderr
    assert net.branch("alpha") is None and net.branch("beta")   # nothing of alpha's was pushed
    assert (a["shared"] / "beta.jsonl").read_text() == "b1\n"   # reading goes on
    st = net.state(a)
    assert st["pushes"] == 0 and st["repo_visibility"] == "public" and "run ~/All-Nighter/start" in st["publish_blocked"]
    assert "now public" in st["last_error"] and st["publish_blocked_rounds"] == 1
    assert any("now public" in w and "~/All-Nighter/start" in w for w in net.warnings(a))
    assert api.seen and all("authorization" not in h and "cookie" not in h for h in api.seen)   # an anonymous look: never a token


def test_the_kept_yes_for_a_public_repo_lets_it_push_and_the_state_says_nothing_is_held(net, api):
    a = net.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    net.agree(a)
    r = net.once(a)
    assert r.returncode == 0, r.stderr
    assert net.branch("alpha") and net.state(a)["pushes"] == 1 and net.state(a)["publish_blocked"] is None


def test_an_answer_for_another_address_or_with_loose_permissions_or_a_no_does_not_count(net, api):
    a = net.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    for kw in ({"repo": "https://github.com/other/place"}, {"mode": 0o644}, {"agreed": False}):
        net.agree(a, **kw)
        assert net.once(a).returncode == 1 and net.branch("alpha") is None, kw
    assert any("mode 0600" in w for w in net.warnings(a))


def test_a_private_repo_is_pushed_to_with_no_answer(net, api):
    api.mode = "private"
    a = net.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    r = net.once(a)
    assert r.returncode == 0, r.stderr
    assert net.branch("alpha") and net.state(a)["repo_visibility"] == "private"


def test_a_bridge_that_has_never_had_a_good_look_does_not_push_to_a_github_repo_and_says_so_every_round(net, api):
    api.mode = "unknown"
    a = net.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    for _ in range(2):
        r = net.once(a)
        assert r.returncode == 1 and "cannot yet tell whether" in r.stderr
    assert net.branch("alpha") is None
    st = net.state(a)
    assert st["repo_visibility"] == "unknown" and st["repo_last_good_look"] is None and st["publish_blocked_rounds"] == 1   # counted per run
    assert len([w for w in net.warnings(a) if "cannot yet tell" in w]) == 2
    net.agree(a, seen="unknown")   # a person was asked, said it could not tell, and agreed
    assert net.once(a).returncode == 0 and net.branch("alpha")


def test_a_look_that_cannot_tell_after_a_private_one_keeps_pushing(net, api):
    api.mode = "private"
    a = net.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    with net.running(a):
        first = wait_for(lambda: net.branch("alpha"), "alpha's first push", timeout=60)
        api.mode = "unknown"
        wait_for(lambda: net.state(a).get("repo_visibility") == "unknown", "the failed look", timeout=60)
        (a["shared"] / "alpha.jsonl").write_text("a1\na2\n")
        wait_for(lambda: net.branch("alpha") != first, "a push after a failed look", timeout=60)
        assert net.state(a)["publish_blocked"] is None and net.state(a)["repo_last_good_look"] == "private"


def test_a_look_that_cannot_tell_after_a_public_one_keeps_holding(net, api):
    a = net.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    with net.running(a):
        wait_for(lambda: "now public" in (net.state(a)["publish_blocked"] or ""), "the public look to hold the bridge", timeout=60)
        api.mode = "unknown"
        wait_for(lambda: net.state(a)["repo_visibility"] == "unknown", "the failed look", timeout=60)
        rounds = net.state(a)["publish_blocked_rounds"]
        wait_for(lambda: net.state(a)["publish_blocked_rounds"] > rounds, "another held round", timeout=60)
        assert "now public" in net.state(a)["publish_blocked"] and net.branch("alpha") is None


def test_an_address_off_github_is_never_looked_up(net, api):
    a = net.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    r = net.once(a, gated=False)
    assert r.returncode == 0 and net.branch("alpha") and api.seen == []
    cmd = net.command(a, gated=False) + ["--publish-file", str(a["answer"])]   # even with an answer file given
    assert subprocess.run(cmd + ["--once"], capture_output=True, text=True, timeout=120, env=net.env).returncode == 0
    assert api.seen == []


def test_a_repo_that_turns_public_while_the_bridge_runs_stops_its_pushes_and_resumes_after_the_person_confirms(net, api):
    api.mode = "private"   # private at first: pushed with no answer
    a, b = net.laptop("alpha"), net.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    with net.running(a):
        first = wait_for(lambda: net.branch("alpha"), "alpha's first push", timeout=60)
        api.mode = "public"   # the repo is made public
        wait_for(lambda: (net.state(a)["publish_blocked"] or None), "the bridge to notice", timeout=60)
        (a["shared"] / "alpha.jsonl").write_text("a1\na2\n")   # a new record while held
        (b["shared"] / "beta.jsonl").write_text("b1\n")
        assert net.once(b, gated=False).returncode == 0
        wait_for(lambda: (a["shared"] / "beta.jsonl").exists() and (a["shared"] / "beta.jsonl").read_text() == "b1\n",
                 "alpha still reading beta's records", timeout=60)
        rounds = net.state(a)["publish_blocked_rounds"]
        wait_for(lambda: net.state(a)["publish_blocked_rounds"] > rounds, "the held round to be said again", timeout=60)
        assert net.branch("alpha") == first   # still the old version on the repo
        assert "now public" in net.state(a)["last_error"]
        held = [w for w in net.warnings(a) if "now public" in w]
        assert len(held) >= 2   # said every round, not once
        net.agree(a)   # the person confirms in `start`
        wait_for(lambda: net.branch("alpha") not in (None, first), "the push to resume", timeout=60)
        wait_for(lambda: net.state(a)["publish_blocked"] is None, "the state to clear", timeout=60)
    shown = rgit("show", f"relate/alpha:alpha.jsonl", cwd=net.remote).stdout
    assert shown == "a1\na2\n"


# ---- start and join: asked once, before anything is pushed ----------------------------------------------------

@pytest.fixture
def ask_log(monkeypatch):
    """Stands in for the terminal: what was shown, what was asked, and the answers typed."""
    log = {"said": [], "asked": [], "answers": []}
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "say", lambda text="": log["said"].append(text))

    def fake_ask(prompt):
        log["asked"].append(prompt)
        return log["answers"].pop(0)

    monkeypatch.setattr(start, "ask", fake_ask)
    return log


def seen_as(monkeypatch, seen):
    monkeypatch.setattr(start, "repo_visibility", lambda url, also=(): seen)


@pytest.mark.parametrize("typed", ["yes", "y", "YES"])
def test_a_public_repo_names_what_becomes_readable_and_a_typed_yes_carries_on_and_is_kept(monkeypatch, ask_log, typed):
    seen_as(monkeypatch, "public")
    ask_log["answers"].append(typed)
    answer = start.publish_step(PUBLIC_URL, None)
    flat = " ".join(" ".join(ask_log["said"]).split())
    assert "is a public repository: anyone on the internet can read it" in flat
    for part in ("every signed change with its words and reasons", "who signed it and when", "which AI helpers heard it and when",
                 "the demo steps and runs, the event, the research notes", "permission slips with their GitHub logins and key fingerprints"):
        assert part in flat
    assert len(ask_log["asked"]) == 1
    assert answer["repo"] == PUBLIC_URL and answer["github"] == "team/pantry"
    assert answer["seen"] == "public" and answer["agreed_public"] is True and answer["at"]
    assert start.publish_step(PUBLIC_URL, answer) == answer and len(ask_log["asked"]) == 1   # not asked again


@pytest.mark.parametrize("typed", ["no", "", "yess", "ok", "yes please"])
def test_anything_but_a_yes_stops_with_nothing_pushed(monkeypatch, ask_log, typed):
    seen_as(monkeypatch, "public")
    ask_log["answers"].append(typed)
    with pytest.raises(start.StartError) as e:
        start.publish_step(PUBLIC_URL, None)
    assert "Nothing was pushed and the bridge did not start" in str(e.value)


def test_a_repo_it_cannot_tell_is_asked_the_same_question_saying_so(monkeypatch, ask_log):
    seen_as(monkeypatch, "unknown")
    ask_log["answers"].append("yes")
    answer = start.publish_step(PUBLIC_URL, None)
    assert "could not tell whether" in " ".join(" ".join(ask_log["said"]).split()) and answer["seen"] == "unknown"
    assert answer["agreed_public"] is True
    ask_log["answers"].append("no")
    with pytest.raises(start.StartError):
        start.publish_step(PUBLIC_URL, None)


def test_a_private_look_asks_nothing_but_public_or_cannot_tell_or_a_held_bridge_always_asks_again(monkeypatch, ask_log):
    seen_as(monkeypatch, "private")
    kept = start.publish_step(PUBLIC_URL, None)
    assert ask_log["asked"] == [] and kept["seen"] == "private" and kept["agreed_public"] is False
    assert start.publish_step(PUBLIC_URL, kept) == kept   # nothing changes while it stays private
    for seen, blocked in (("public", False), ("unknown", False), ("private", True), ("unknown", True), ("public", True)):
        seen_as(monkeypatch, seen)
        ask_log["answers"].append("no")
        before = len(ask_log["asked"])
        with pytest.raises(start.StartError):
            start.publish_step(PUBLIC_URL, kept, blocked)   # kept does not agree to a public repo: asked, whatever was seen before
        assert len(ask_log["asked"]) == before + 1, (seen, blocked)
    seen_as(monkeypatch, "public")
    ask_log["answers"].append("yes")
    now = start.publish_step(PUBLIC_URL, kept, True)
    assert now["agreed_public"] is True
    seen_as(monkeypatch, "unknown")   # a kept yes is not asked again, even while blocked
    assert start.publish_step(PUBLIC_URL, now, True) == now


def test_an_answer_kept_for_another_repo_does_not_count(monkeypatch, ask_log):
    seen_as(monkeypatch, "public")
    ask_log["answers"].append("no")
    other = {"repo": "https://github.com/other/place", "seen": "public", "agreed_public": True, "at": "x"}
    with pytest.raises(start.StartError):
        start.publish_step(PUBLIC_URL, other)


def test_off_github_nothing_is_checked_and_it_is_said_once(ask_log):
    first = start.publish_step("file:///tmp/some/repo.git", None)   # the real look: a local path is not on github.com
    assert ask_log["asked"] == [] and first["seen"] == "not-github" and first["agreed_public"] is False
    assert len(ask_log["said"]) == 1 and "not on github.com" in ask_log["said"][0]
    assert "insteadOf" in ask_log["said"][0]   # a rewrite setting can send pushes elsewhere than the address looked at
    assert start.publish_step("file:///tmp/some/repo.git", first) == first and len(ask_log["said"]) == 1


@pytest.mark.parametrize("address", [
    "https://github.com/team/pantry", "https://github.com/team/pantry.git", "https://github.com/team/pantry/",
    "HTTPS://GitHub.COM/team/pantry", "https://user@github.com/team/pantry.git", "https://github.com:443/team/pantry.git",
    "http://github.com/team/pantry", "https://www.github.com/team/pantry", "git@github.com:team/pantry.git",
    "git@GitHub.com:team/pantry", "github.com:team/pantry.git", "ssh://git@github.com/team/pantry.git",
    "ssh://git@github.com:22/team/pantry.git", "git+ssh://git@github.com/team/pantry.git", "ssh://git@ssh.github.com:443/team/pantry.git",
    "git://github.com/team/pantry.git"])
def test_every_spelling_of_a_github_address_is_recognised(address):
    assert start.github_slug(address) == "team/pantry"


@pytest.mark.parametrize("address", [
    "file:///tmp/team/pantry.git", "/tmp/team/pantry.git", "https://gitlab.com/team/pantry", "https://github.com.evil.example/team/pantry",
    "git@notgithub.com:team/pantry.git", "https://github.com/team", "https://github.com/team/pantry/extra", "", "relative/path"])
def test_other_addresses_are_not_github(address, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")   # an ssh alias would be asked of ssh -G: no alias here is github.com
    assert start.github_slug(address) is None


@pytest.fixture
def fake_ssh(tmp_path, monkeypatch):
    """A first `ssh` on the PATH whose `-G` answers as a ~/.ssh/config would: the host `work-gh` is github.com."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    ssh = bin_ / "ssh"
    ssh.write_text('#!/bin/sh\nfor last; do :; done\n'
                   'if [ "$last" = work-gh ]; then echo "hostname GitHub.com"; else echo "hostname $last"; fi\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")


@pytest.mark.parametrize("address", ["git@work-gh:team/pantry.git", "ssh://git@work-gh/team/pantry.git", "work-gh:team/pantry"])
def test_an_ssh_alias_that_ssh_dash_G_resolves_to_github_com_is_github(fake_ssh, address):
    assert start.github_slug(address) == "team/pantry"
    assert start.github_slug("git@elsewhere:team/pantry.git") is None
    assert start.github_slug("https://work-gh/team/pantry") is None   # only an ssh or scp host is resolved this way


def test_a_joiner_who_answered_yes_to_a_different_host_is_still_asked_about_the_codes_github_address(monkeypatch, ask_log):
    seen = []
    monkeypatch.setattr(start, "bridge_module", lambda: type("B", (), {
        "github_repo": staticmethod(lambda u: "team/pantry" if "github.com" in u else None),
        "repo_visibility": staticmethod(lambda slug: seen.append(slug) or "public")})())
    ask_log["answers"].append("yes")
    answer = start.publish_step("git@work-alias:team/pantry.git", None, also=("https://github.com/team/pantry.git",))
    assert seen == ["team/pantry"] and len(ask_log["asked"]) == 1 and answer["github"] == "team/pantry"
    assert answer["repo"] == "git@work-alias:team/pantry.git"


@pytest.mark.parametrize("mode,seen", [("public", "public"), ("private", "private"), ("unknown", "unknown")])
def test_the_look_is_an_anonymous_git_ls_remote_and_only_an_answer_is_public(monkeypatch, api, mode, seen):
    api.mode = mode
    monkeypatch.setenv("RELATE_GITHUB_GIT", api.url)
    for address in (PUBLIC_URL, "git@github.com:team/pantry.git", "https://github.com/team/pantry.git"):
        assert start.repo_visibility(address) == seen
    assert api.seen and all("authorization" not in h and "cookie" not in h for h in api.seen)   # no token, ever


def test_a_refused_connection_and_a_time_out_are_cannot_tell(monkeypatch, api):
    monkeypatch.setenv("RELATE_GITHUB_GIT", "http://127.0.0.1:9")   # nothing listens on the discard port
    assert start.repo_visibility(PUBLIC_URL) == "unknown"
    spec = importlib.util.spec_from_file_location("bridge_under_test", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    api.mode = "hang"
    monkeypatch.setenv("RELATE_GITHUB_GIT", api.url)
    t0 = time.monotonic()
    assert mod.repo_visibility("team/pantry", timeout=2) == "unknown"
    assert time.monotonic() - t0 < 15


def test_the_look_ignores_the_persons_own_git_settings(monkeypatch, api, tmp_path):
    """A project's `url.<x>.insteadOf` or `http.extraHeader` must not change what is looked at, or leak a header to the look."""
    api.mode = "public"
    monkeypatch.setenv("RELATE_GITHUB_GIT", api.url)
    conf = tmp_path / "gitconfig"
    conf.write_text("[http]\n\textraHeader = Authorization: Bearer secret-token\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(conf))
    assert start.repo_visibility(PUBLIC_URL) == "public"
    assert all("authorization" not in h for h in api.seen)


# ---- the real `start`, under a terminal -----------------------------------------------------------------------

@pytest.fixture(scope="module", autouse=True)
def nothing_left_running_at_the_end():
    yield
    left = processes_naming(TEST_FOLDERS)
    for pid, _cmd in left:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    assert not left, f"processes of this run's test folders were left running: {left}"


E2E_URL = "git@github.com:team/pantry.git"   # `git remote get-url` shows an `insteadOf` rewrite, so the project reaches this through a fake ssh


@pytest.fixture
def world(api, monkeypatch):
    monkeypatch.setitem(START_ENV, "RELATE_GITHUB_GIT", api.url)
    w = World()
    # the project's `origin` is a github.com address; its own `core.sshCommand` (a script of this test) answers for it from the local bare repo
    fake = w.base / "fake-ssh"
    fake.write_text('#!/bin/sh\nfor last; do :; done\n'
                    f'cmd=$(printf \'%s\' "$last" | sed "s#\'/*team/pantry.git\'#\'{w.remote}\'#")\nexec sh -c "$cmd"\n')
    fake.chmod(0o755)
    git("remote", "set-url", "origin", E2E_URL, cwd=w.project)
    git("config", "core.sshCommand", str(fake), cwd=w.project)
    try:
        yield w
    finally:
        w.cleanup()


def type_through(world, r, passkey):
    r.expect("New passphrase for the owner key:")
    r.send(PASSPHRASE)
    r.expect("Same passphrase again:")
    r.send(PASSPHRASE)
    r.expect("Waiting for it.")
    world.admit(passkey)
    r.expect("Does the page show the same fingerprint? (yes/no)")
    r.send("yes")
    r.expect("Owner key passphrase")
    r.send(PASSPHRASE)
    r.expect("these sentences to")   # the standing sentences are offered once; this run says no
    r.expect("(yes/no)")
    r.send("no")
    return r.finish(timeout=240)


def test_start_on_a_public_repo_asks_before_anything_is_made_and_a_no_pushes_nothing_a_yes_is_kept(world, api):
    passkey = passkeys.SoftwarePasskey()
    r = world.run()
    r.expect("Type yes to push the plan to this repo:", timeout=120)
    assert "is a public repository" in r.flat() and "permission slips with their GitHub logins and key fingerprints" in r.flat()
    r.send("no")
    code, out = r.finish(timeout=120)
    assert code == 1 and "Nothing was pushed and the bridge did not start" in " ".join(out.split())
    assert not world.home.exists() and world.branches() == {}   # nothing made, nothing pushed

    r = world.run()
    r.expect("Type yes to push the plan to this repo:", timeout=120)
    r.send("yes")
    code, out = type_through(world, r, passkey)
    assert code == 0, out
    branch = wait_for(lambda: world.branches().get("maya-laptop"), "the copy's branch on the remote", timeout=120)
    assert branch
    state = json.loads((world.home / "start.json").read_text())
    assert state["publish"]["repo"] == E2E_URL and state["publish"]["seen"] == "public"
    assert state["publish"]["agreed_public"] is True and state["publish"]["at"]
    kept = world.home / "publish.json"
    assert (kept.stat().st_mode & 0o777) == 0o600 and json.loads(kept.read_text()) == state["publish"]
    cmd = start.command_of(start.bridge_pid(start.Home(world.home)))
    assert f"--publish-file {kept}" in cmd
    code, again = world.run().finish(timeout=120)   # asked once: nobody types here
    assert code == 0 and "Type yes" not in again, again


def test_start_on_a_private_repo_asks_nothing_and_keeps_what_it_saw(world, api):
    api.mode = "private"
    out = world.first_run(passkeys.SoftwarePasskey())
    assert "Type yes to push" not in out and "public repository" not in out
    wait_for(lambda: world.branches().get("maya-laptop"), "the copy's branch on the remote", timeout=120)
    state = json.loads((world.home / "start.json").read_text())
    assert state["publish"]["seen"] == "private" and state["publish"]["agreed_public"] is False
    # the repo turns public: the bridge holds its pushes and says so; start asks again, and a yes lets it push again
    home = start.Home(world.home)
    pid = start.bridge_pid(home)
    api.mode = "public"
    # the bridge looks every 10 minutes, so this test starts the question by running start again, which looks now
    r = world.run()
    r.expect("Type yes to push the plan to this repo:", timeout=120)
    assert "is a public repository" in r.flat()
    r.send("yes")
    code, out = r.finish(timeout=120)
    assert code == 0, out
    assert start.bridge_pid(home) == pid   # the same bridge keeps running: it reads the new answer by itself
    assert json.loads((world.home / "publish.json").read_text())["agreed_public"] is True


def test_join_on_a_public_repo_asks_first_and_a_no_makes_nothing(api, monkeypatch):
    from gatekeeper import join
    from test_join_git import JoinWorld, NEW_COPY
    monkeypatch.setitem(START_ENV, "RELATE_GITHUB_GIT", api.url)
    w = JoinWorld()
    try:
        fake = w.base / "fake-ssh"
        fake.write_text('#!/bin/sh\nfor last; do :; done\n'
                        f'cmd=$(printf \'%s\' "$last" | sed "s#\'/*team/pantry.git\'#\'{w.remote}\'#")\nexec sh -c "$cmd"\n')
        fake.chmod(0o755)
        git("remote", "set-url", "origin", E2E_URL, cwd=w.joiner_project)
        git("config", "core.sshCommand", str(fake), cwd=w.joiner_project)
        _private, public = keys.generate_keypair()
        code = join.make_code(public, join.hashlib.sha256(join.TEAM_KINDS.read_bytes()).hexdigest(), NEW_COPY, "ab" * 8, E2E_URL)
        r = w.join(code)
        r.expect("Type yes to push the plan to this repo:", timeout=120)
        assert "is a public repository" in r.flat()
        r.send("no")
        status, out = r.finish(timeout=60)
        assert status == 1 and "Nothing was pushed and the bridge did not start" in " ".join(out.split())
        assert not w.jh.root.exists() and w.branches() == {}
    finally:
        w.cleanup()
