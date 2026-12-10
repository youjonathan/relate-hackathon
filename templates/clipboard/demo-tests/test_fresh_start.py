"""Demo step 4: build and start the app on a fresh laptop with the setup steps (see README.md)."""
import functools
import http.server
import json
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parent.parent


def fresh_copy(tmp_path):
    """A temporary copy of the project, as a judge's new project folder would be."""
    dest = tmp_path / "clipboard"
    shutil.copytree(TEMPLATE, dest, symlinks=True,
                    ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".pytest_cache", ".venv", "venv", ".git", ".expo"))
    return dest


def test_laptop_companion_starts(tmp_path):
    project = fresh_copy(tmp_path)
    proc = subprocess.Popen([sys.executable, "-u", "clipboard.py", "--port", "0", "--no-watch",
                             "--store", str(tmp_path / "store")], cwd=project,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines: list[str] = []
    threading.Thread(target=lambda: [lines.append(l) for l in proc.stdout], daemon=True).start()
    try:
        port = code = None
        for _ in range(200):
            text = "".join(lines)
            m, c = re.search(r"port (\d+)", text), re.search(r"Pairing code: (\w+)", text)
            if m and c:
                port, code = m.group(1), c.group(1)
                break
            assert proc.poll() is None, "the companion stopped early:\n" + text
            threading.Event().wait(0.1)
        assert port and code, "the companion did not print its port and pairing code:\n" + "".join(lines)
        req = urllib.request.Request(f"http://127.0.0.1:{port}/copies", headers={"X-Pairing-Code": code})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert json.loads(r.read()) == {"copies": []}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def test_phone_app_is_served(tmp_path):
    dist = TEMPLATE / "dist"
    if not (dist / "index.html").is_file():
        pytest.fail("dist/index.html is missing: dist/ is the project's committed web build, which the phone frame runs "
                    "without any package download. Make it again with `npm run build:web` and commit it.")
    project = fresh_copy(tmp_path)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(project / "dist"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        with urllib.request.urlopen(base + "/", timeout=5) as r:
            html = r.read().decode()
        assert (project / "dist" / "index.html").read_text(encoding="utf-8") == html
        scripts = re.findall(r'["\'](/_expo/[^"\']+)["\']', html)
        assert scripts, "index.html names no /_expo/ scripts"
        for path in scripts:
            with urllib.request.urlopen(base + path, timeout=5) as r:
                assert r.status == 200 and r.read(), path
    finally:
        server.shutdown()
        server.server_close()
