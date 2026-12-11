"""Reading GitHub for admission (`githubkeys.py`, docs/github-signin.md).

No test here calls GitHub: a stand-in GitHub listens on 127.0.0.1 (a port the system picks, never
8770) and `RELATE_GITHUB_API` points the code at it. A fake `gh` program in a temporary folder
stands for GitHub's own tool, so a real login of the person running the tests is never used."""

import base64
import hashlib
import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from gatekeeper import githubkeys, keys
from gatekeeper.githubkeys import GitHubError
from gatekeeper.sshkeys import SshKeyError


def ssh_text(public, comment=None) -> str:
    """`ssh-ed25519 <base64>` of an Ed25519 public key (or raw 32 bytes), as GitHub writes it."""
    raw = public if isinstance(public, bytes) else keys._raw(public)
    wire = (11).to_bytes(4, "big") + b"ssh-ed25519" + (32).to_bytes(4, "big") + raw
    text = "ssh-ed25519 " + base64.b64encode(wire).decode("ascii")
    return text + (f" {comment}" if comment else "")


def new_ssh_key():
    private, public = keys.generate_keypair()
    return private, ssh_text(public)


def iso(minutes_ago: float) -> str:
    import time
    t = time.time() - minutes_ago * 60
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class StandIn:
    """A stand-in GitHub: `users` maps a login to its numeric id, `signing` a login to its keys
    (dicts with id, key, title, created_at), `fail` a path prefix to a status to answer with."""

    def __init__(self, page_size=100):
        self.users: dict[str, int] = {}
        self.signing: dict[str, list[dict]] = {}
        self.fail: dict[str, int] = {}
        self.page_size = page_size
        self.requests: list[tuple[str, str | None]] = []  # (path with query, Authorization)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, status, body=b"{}", headers=()):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.requests.append((self.path, self.headers.get("Authorization")))
                url = urlparse(self.path)
                for prefix, status in outer.fail.items():
                    if url.path.startswith(prefix):
                        return self.reply(status, b'{"message": "no"}')
                parts = url.path.strip("/").split("/")
                if len(parts) == 2 and parts[0] == "users":
                    login = next((u for u in outer.users if u.lower() == parts[1].lower()), None)
                    if login is None:
                        return self.reply(404, b'{"message": "Not Found"}')
                    return self.reply(200, json.dumps({"login": login,
                                                       "id": outer.users[login]}).encode())
                if len(parts) == 3 and parts[0] == "users" and parts[2] == "ssh_signing_keys":
                    login = next((u for u in outer.signing if u.lower() == parts[1].lower()), None)
                    if login is None:
                        return self.reply(404, b'{"message": "Not Found"}')
                    page = int(parse_qs(url.query).get("page", ["1"])[0])
                    size = outer.page_size
                    chunk = outer.signing[login][(page - 1) * size: page * size]
                    more = page * size < len(outer.signing[login])
                    link = [("Link", f'<{outer.url}/users/{login}/ssh_signing_keys?per_page=100'
                                     f'&page={page + 1}>; rel="next"')] if more else []
                    return self.reply(200, json.dumps(chunk).encode(), link)
                self.reply(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def add_user(self, login, uid, relate_keys=(), others=()):
        """A user with Relate keys (each `(public ssh text, minutes ago)`) and other keys."""
        self.users[login] = uid
        entries = []
        for n, (text, ago) in enumerate(relate_keys, 1):
            entries.append({"id": uid * 100 + n, "key": text, "title": f"Relate Desk {n}",
                            "created_at": iso(ago)})
        for n, (text, ago, title) in enumerate(others, 50):
            entries.append({"id": uid * 100 + n, "key": text, "title": title,
                            "created_at": iso(ago)})
        self.signing[login] = entries

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def fake_gh(folder, token="ghp_FAKE_TOKEN_FOR_TESTS", access="204"):
    """A `gh` program that answers `auth token` and `api --include ...` like GitHub's tool."""
    if os.name == "nt":   # Windows runs a `gh.cmd` (the PATHEXT lookup finds it, as it finds the real `gh.exe`)
        path = folder / "gh.cmd"
        path.write_text(
            "@echo off\r\n"
            'if "%1"=="auth" if "%2"=="token" goto tok\r\n'
            'if "%1"=="api" goto api\r\n'
            "exit /b 2\r\n"
            ":tok\r\n"
            + (f"echo {token}\r\nexit /b 0\r\n" if token else "echo not logged in 1>&2\r\nexit /b 1\r\n") +
            ":api\r\n"
            f"echo HTTP/2.0 {access} X\r\n"
            "echo.\r\n"
            "exit /b 0\r\n")
        return path
    path = folder / "gh"
    path.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "auth" ] && [ "$2" = "token" ]; then\n'
        f'  [ -n "{token}" ] && echo "{token}" && exit 0\n  echo "not logged in" >&2; exit 1\n'
        'fi\n'
        'if [ "$1" = "api" ]; then\n'
        f'  echo "HTTP/2.0 {access} X"; echo; exit 0\n'
        'fi\nexit 2\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture(autouse=True)
def no_real_gh(tmp_path, monkeypatch):
    """No test sees the real `gh` or a real token: PATH holds only an empty folder."""
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))


@pytest.fixture
def github(monkeypatch):
    g = StandIn()
    monkeypatch.setenv("RELATE_GITHUB_API", g.url)
    yield g
    g.close()


# ---- the key text ----------------------------------------------------------------------------

def test_a_plain_key_parses_to_its_32_bytes_and_has_a_fingerprint():
    private, public = keys.generate_keypair()
    text = ssh_text(public)
    assert githubkeys.parse_openssh_ed25519(text) == keys._raw(public)
    want = hashlib.sha256(keys._raw(public)).hexdigest()[:16]
    assert githubkeys.key_fingerprint(text) == " ".join(want[i:i + 4] for i in range(0, 16, 4))
    assert len(githubkeys.key_fingerprint(text)) == 19


def test_fingerprints_look_like_the_passkeys_do():
    from gatekeeper import passkeys
    fp = githubkeys.key_fingerprint(new_ssh_key()[1])
    assert len(fp) == len(passkeys.key_fingerprint(passkeys.SoftwarePasskey().public_key_spki_der))
    assert githubkeys.normal_fingerprint(fp.upper().replace(" ", "")) == fp
    assert githubkeys.normal_fingerprint("12") is None


@pytest.mark.parametrize("make", [
    lambda t: t + " jonathan@laptop",  # a comment
    lambda t: t.replace(" ", "  "),  # two spaces
    lambda t: t + "\n",
    lambda t: " " + t,
    lambda t: t.replace("ssh-ed25519", "ssh-rsa"),
    lambda t: "ssh-ed25519",
    lambda t: "ssh-ed25519 ",
    lambda t: t[:-4],  # too short
    lambda t: t + "AAAA",  # too long
    lambda t: t.replace("AAAA", "AAA*", 1),
])
def test_a_key_text_that_is_not_exactly_a_plain_ed25519_key_is_refused(make):
    with pytest.raises(SshKeyError):
        githubkeys.parse_openssh_ed25519(make(new_ssh_key()[1]))


def test_a_key_of_another_type_inside_the_text_is_refused():
    wire = (7).to_bytes(4, "big") + b"ssh-rsa" + (32).to_bytes(4, "big") + bytes(32)
    with pytest.raises(SshKeyError):
        githubkeys.parse_openssh_ed25519("ssh-ed25519 " + base64.b64encode(wire).decode())
    for bad in (None, 5, b"ssh-ed25519 AAAA"):
        with pytest.raises(SshKeyError):
            githubkeys.parse_openssh_ed25519(bad)


@pytest.mark.parametrize("login,ok", [
    ("jonathan", True), ("jonathan-gh", True), ("A", True), ("a1-b2-c3", True), ("x" * 39, True),
    ("x" * 40, False), ("", False), ("-jonathan", False), ("jonathan-", False), ("ma--ya", False),
    ("ma_ya", False), ("ma ya", False), ("jonathan/..", False), (None, False),
])
def test_what_a_github_login_may_be(login, ok):
    assert githubkeys.is_login(login) is ok


# ---- reading GitHub --------------------------------------------------------------------------

def test_read_user_gives_the_login_as_github_spells_it_and_the_numeric_id(github):
    github.add_user("Jonathan-GH", 4242)
    user = githubkeys.read_user("jonathan-gh")
    assert (user.login, user.id) == ("Jonathan-GH", "4242")


def test_read_user_for_a_login_that_is_not_there_is_one_plain_error(github):
    with pytest.raises(GitHubError, match="GitHub could not be read"):
        githubkeys.read_user("nobody")
    with pytest.raises(GitHubError, match="not a GitHub login"):
        githubkeys.read_user("-bad-")


def test_only_keys_titled_relate_count_and_the_newest_comes_first(github):
    _, a = new_ssh_key()
    _, b = new_ssh_key()
    _, other = new_ssh_key()
    github.add_user("jonathan", 7, relate_keys=[(a, 100), (b, 5)],
                    others=[(other, 1, "my laptop"), (new_ssh_key()[1], 2, "relate lower"),
                            (new_ssh_key()[1], 3, "Relate")])
    found = githubkeys.read_relate_keys("jonathan")
    assert [k.key for k in found] == [b, a]
    assert [k.title for k in found] == ["Relate Desk 2", "Relate Desk 1"]
    assert found[0].fingerprint == githubkeys.key_fingerprint(b)
    assert found[0].created_at and found[0].id == 702


def test_a_comment_after_the_key_is_dropped_and_a_key_of_another_type_is_skipped(github):
    _, plain = new_ssh_key()
    github.add_user("jonathan", 7, relate_keys=[(plain + " from-the-app", 3)])
    github.signing["jonathan"].append({"id": 9, "key": "ssh-rsa AAAAB3Nza", "title": "Relate RSA",
                                   "created_at": iso(1)})
    found = githubkeys.read_relate_keys("jonathan")
    assert [k.key for k in found] == [plain]


def test_pages_are_followed_to_the_end(github):
    github.page_size = 2
    texts = [new_ssh_key()[1] for _ in range(5)]
    github.add_user("jonathan", 7, relate_keys=[(t, 50 - n) for n, t in enumerate(texts)])
    found = githubkeys.read_relate_keys("jonathan")
    assert sorted(k.key for k in found) == sorted(texts)
    pages = [p for p, _ in github.requests if "ssh_signing_keys" in p]
    assert len(pages) == 3 and pages[0].endswith("per_page=100")


def test_a_next_page_at_another_address_is_not_followed(github, monkeypatch):
    github.page_size = 1
    github.add_user("jonathan", 7, relate_keys=[(new_ssh_key()[1], 3), (new_ssh_key()[1], 2)])
    monkeypatch.setattr(github, "url", "http://example.invalid", raising=False)
    with pytest.raises(GitHubError, match="another address"):
        githubkeys.read_relate_keys("jonathan")


@pytest.mark.parametrize("status", [403, 429, 500, 502, 503])
def test_a_limit_or_a_server_error_is_one_plain_error(github, status):
    github.add_user("jonathan", 7)
    github.fail["/users/jonathan/ssh_signing_keys"] = status
    with pytest.raises(GitHubError) as e:
        githubkeys.read_relate_keys("jonathan")
    assert str(e.value).startswith("GitHub could not be read: ")
    assert str(status) in str(e.value)


def test_no_answer_at_all_is_the_same_plain_error(monkeypatch):
    monkeypatch.setenv("RELATE_GITHUB_API", "http://127.0.0.1:9")  # nothing listens on the discard port
    with pytest.raises(GitHubError, match="GitHub could not be read"):
        githubkeys.read_user("jonathan")


@pytest.mark.parametrize("raw", [
    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 500\r\n\r\n[{\"id\": 1,",  # body cut off
    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n10\r\n[{\"id\"",  # chunked, cut off
    b"this is not HTTP at all\r\n\r\n"])
def test_an_answer_cut_off_half_way_is_the_same_plain_error(monkeypatch, raw):
    import socket
    import threading
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def answer():
        conn, _ = server.accept()
        conn.recv(65536)
        conn.sendall(raw)
        conn.close()   # closes early
    threading.Thread(target=answer, daemon=True).start()
    monkeypatch.setenv("RELATE_GITHUB_API", f"http://127.0.0.1:{server.getsockname()[1]}")
    try:
        with pytest.raises(GitHubError, match="GitHub could not be read"):
            githubkeys.read_user("jonathan")
    finally:
        server.close()


def test_a_redirect_is_not_followed(github):
    github.add_user("jonathan", 7)
    github.fail["/users/jonathan"] = 301
    with pytest.raises(GitHubError, match="GitHub could not be read: HTTP 301"):
        githubkeys.read_user("jonathan")


def test_without_gh_the_requests_carry_no_token(github):
    github.add_user("jonathan", 7, relate_keys=[(new_ssh_key()[1], 1)])
    githubkeys.read_user("jonathan")
    githubkeys.read_relate_keys("jonathan")
    assert github.requests and all(auth is None for _, auth in github.requests)


def test_the_token_goes_only_to_githubs_own_address_and_is_never_printed(github, tmp_path,
                                                                        monkeypatch, capsys):
    token = "ghp_FAKE_TOKEN_FOR_TESTS"
    fake_gh(tmp_path / "empty-bin", token)
    github.add_user("jonathan", 7, relate_keys=[(new_ssh_key()[1], 1)])
    github.add_user("other", 8)
    github.fail["/users/other"] = 403
    # a stand-in address (RELATE_GITHUB_API set): no token at all, though `gh` is logged in
    assert githubkeys.gh_token() is None
    githubkeys.read_user("jonathan")
    githubkeys.read_relate_keys("jonathan")
    assert github.requests and all(auth is None for _, auth in github.requests)
    with pytest.raises(GitHubError) as e:
        githubkeys.read_relate_keys("other")
    assert token not in str(e.value) and token not in repr(e.value)
    # GitHub's own address: the token is found, and goes only as the Authorization header
    monkeypatch.delenv("RELATE_GITHUB_API")
    assert githubkeys.gh_token() == token
    seen = []

    def fake_get(url, tok):
        seen.append((url, tok))
        return {"login": "jonathan", "id": 7}, None

    monkeypatch.setattr(githubkeys, "_get", fake_get)
    githubkeys.read_user("jonathan")
    assert seen == [("https://api.github.com/users/jonathan", token)]
    out = capsys.readouterr()
    assert token not in out.out + out.err


def test_gh_not_logged_in_means_no_token(github, tmp_path):
    fake_gh(tmp_path / "empty-bin", token="")
    github.add_user("jonathan", 7)
    githubkeys.read_user("jonathan")
    assert github.requests[0][1] is None


def test_the_request_times_out_in_ten_seconds():
    assert githubkeys.TIMEOUT == 10


# ---- who can reach the repo (a warning only) -------------------------------------------------

@pytest.mark.parametrize("access,want", [("204", True), ("404", False), ("403", None),
                                         ("500", None)])
def test_repo_access_by_gh(tmp_path, monkeypatch, access, want):
    fake_gh(tmp_path / "empty-bin", access=access)
    assert githubkeys.check_repo_access("jonathan", "owner/repo") is want


def test_repo_access_is_unknown_without_gh_or_with_a_bad_name(tmp_path):
    assert githubkeys.check_repo_access("jonathan", "owner/repo") is None
    fake_gh(tmp_path / "empty-bin")
    assert githubkeys.check_repo_access("-bad-", "owner/repo") is None
    assert githubkeys.check_repo_access("jonathan", "owner/repo; rm -rf") is None
    assert githubkeys.check_repo_access("jonathan", "no-slash") is None


# ---- the signature -----------------------------------------------------------------------------

def test_the_signed_bytes_are_domain_separated_and_the_check_is_exact():
    from gatekeeper import passkeys
    private, text = new_ssh_key()
    statement = '{"what":"change of mind"}'
    assert githubkeys.signed_bytes(statement) == b"relate-statement-v1\n" + statement.encode()
    sig = passkeys.b64u_encode(private.sign(githubkeys.signed_bytes(statement)))
    assert githubkeys.signature_problem(text, sig, statement) is None
    assert "does not verify" in githubkeys.signature_problem(text, sig, statement + " ")
    bare = passkeys.b64u_encode(private.sign(statement.encode()))  # no prefix: refused
    assert githubkeys.signature_problem(text, bare, statement) is not None
    other = new_ssh_key()[1]
    assert githubkeys.signature_problem(other, sig, statement) is not None
    for bad in ("", "AAAA", sig + "=", sig[:-1], "+" + sig[1:]):
        assert githubkeys.signature_problem(text, bad, statement) is not None


# ---- nothing else calls GitHub -----------------------------------------------------------------

def _imports_of(path):
    """The sibling modules a source file imports (`from . import x`, `from .x import y`)."""
    import ast
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module:
                found.add(node.module.split(".")[0])
            else:
                found.update(a.name for a in node.names)
    return found


def test_no_module_the_gatekeeper_reaches_can_import_githubkeys_or_the_network():
    from pathlib import Path
    src = Path(githubkeys.__file__).parent
    reached, todo = set(), ["gatekeeper", "always_on", "sync", "session", "slips", "copy",
                            "tampered", "client", "store"]
    while todo:
        name = todo.pop()
        if name in reached or not (src / f"{name}.py").exists():
            continue
        reached.add(name)
        todo.extend(_imports_of(src / f"{name}.py"))
    assert "sshkeys" in reached and "slips" in reached
    assert "githubkeys" not in reached, sorted(reached)
    # the offline module imports no network code, no program runner
    import ast
    tree = ast.parse((src / "sshkeys.py").read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)
             for a in n.names} | {n.module.split(".")[0] for n in ast.walk(tree)
                                  if isinstance(n, ast.ImportFrom) and n.module}
    assert not names & {"urllib", "http", "socket", "subprocess", "requests", "ssl"}, names
