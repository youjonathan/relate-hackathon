"""A stand-in for GitHub's git over https, for tests: a small threaded HTTP server on 127.0.0.1 (port 0, the system's free
port) that runs `git http-backend` as CGI for the bare repositories under a folder (`<root>/<owner>/<repo>.git`).

It answers only requests with HTTP Basic auth whose password is a token on that repo's list: 401 with
`WWW-Authenticate: Basic` when there is none, 404 for a token not on the list (as GitHub does for a private repo).
It counts requests (`count`, `by_user`), and never writes a token or a header to any log or file.

    server = StandinGitServer(root)          # raises Unavailable when `git http-backend` is missing
    server.allow("jonathan/clipboard", {"token-of-jonathan"})
    server.start(); ... server.url ...; server.stop()
"""
import base64
import os
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Unavailable(Exception):
    """`git http-backend` is not installed here."""


def backend_program() -> str:
    try:
        exec_path = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError) as e:
        raise Unavailable(f"git is not usable ({type(e).__name__})") from None
    program = Path(exec_path) / "git-http-backend"
    if not program.exists():
        raise Unavailable("`git http-backend` is not installed here")
    return str(program)


REPO_PATH = re.compile(r"/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?(/.*)")


class StandinGitServer:
    def __init__(self, root):
        self.root = Path(root)
        self.program = backend_program()
        self.lists = {}                       # "owner/repo" -> set of tokens
        self.lock = threading.Lock()
        self.count = 0                        # every request that reached the server
        self.by_user = {}                     # user name -> requests answered with a token on the repo's list
        self.refused = {"401": 0, "404": 0}
        self.httpd = None
        self.thread = None
        self.port = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def allow(self, repo: str, tokens) -> None:
        with self.lock:
            self.lists[repo] = set(tokens)

    def forget_token(self, repo: str, token: str) -> None:
        with self.lock:
            self.lists.get(repo, set()).discard(token)

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):   # nothing about a request is ever logged
                pass

            def reply(self, status, headers=(), body=b""):
                self.send_response(status)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def body(self):
                if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
                    out = b""
                    while True:
                        size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                        if size == 0:
                            self.rfile.readline()
                            return out
                        out += self.rfile.read(size)
                        self.rfile.readline()
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def handle_any(self):
                with server.lock:
                    server.count += 1
                data = self.body()
                path, _, query = self.path.partition("?")
                found = REPO_PATH.fullmatch(path)
                auth = self.headers.get("Authorization", "")
                user = token = None
                if auth.startswith("Basic "):
                    try:
                        user, _, token = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
                    except ValueError:
                        user = token = None
                if not token:
                    with server.lock:
                        server.refused["401"] += 1
                    return self.reply(401, [("WWW-Authenticate", 'Basic realm="stand-in"')], b"authentication required\n")
                repo = f"{found[1]}/{found[2]}" if found else None
                with server.lock:
                    allowed = repo is not None and token in server.lists.get(repo, set())
                    if allowed:
                        server.by_user[user] = server.by_user.get(user, 0) + 1
                    else:
                        server.refused["404"] += 1
                if not allowed:
                    return self.reply(404, [], b"Repository not found.\n")
                env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_PROJECT_ROOT": str(server.root),
                       "GIT_HTTP_EXPORT_ALL": "1", "REQUEST_METHOD": self.command, "PATH_INFO": path, "QUERY_STRING": query,
                       "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(len(data)),
                       "REMOTE_USER": user or "stand-in", "REMOTE_ADDR": "127.0.0.1", "GIT_CONFIG_GLOBAL": "/dev/null",
                       "GIT_CONFIG_NOSYSTEM": "1"}
                if self.headers.get("Content-Encoding"):
                    env["HTTP_CONTENT_ENCODING"] = self.headers["Content-Encoding"]
                done = subprocess.run([server.program], input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                                      timeout=120)
                head, _, rest = done.stdout.partition(b"\r\n\r\n")
                if not rest and b"\r\n\r\n" not in done.stdout:
                    head, _, rest = done.stdout.partition(b"\n\n")
                status, headers = 200, []
                for line in head.decode("utf-8", "replace").splitlines():
                    name, _, value = line.partition(":")
                    if name.lower() == "status":
                        status = int(value.strip().split()[0])
                    elif name and name.lower() not in ("content-length", "transfer-encoding"):
                        headers.append((name, value.strip()))
                self.reply(status, headers, rest)

            do_GET = do_POST = handle_any

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
