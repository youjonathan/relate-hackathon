"""Pin this screen (docs/pins.md, `POST /api/pins/capture`): the address checks, the background thread, the status. The thread
tests give the browser run and `pictures.store_bytes` (the picture store's own function) stand-ins; one test takes a real
picture of a tiny page on this laptop and is skipped where no Python has Playwright."""

import hashlib
import http.server
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from gatekeeper import pincapture, pictures, pins
from gatekeeper.appwrites import WriteError
from gatekeeper.video import templates

MINICONDA = "/opt/miniconda3/bin/python"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20


@pytest.fixture(autouse=True)
def clean_state():
    pincapture._state.clear()
    yield
    pincapture._state.clear()


@pytest.fixture
def world(tmp_path, monkeypatch):
    copy = tmp_path / "copy"
    copy.mkdir()
    made = []

    def store_bytes(copy_dir, data):   # stand-in for the picture store's own function
        digest = hashlib.sha256(data).hexdigest()
        (Path(copy_dir) / "pictures").mkdir(exist_ok=True)
        (Path(copy_dir) / "pictures" / f"{digest}.png").write_bytes(data)
        return {"hash": digest, "ext": "png", "width": 1440, "height": 900}

    monkeypatch.setattr(pictures, "store_bytes", store_bytes, raising=False)
    monkeypatch.setattr(pins, "record_picture", lambda c, **kw: made.append(kw) or "picture-copy-0123456789abcdef")
    return copy, made


def wait_for(copy, capture_id, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = pincapture.status(copy, capture_id)
        if got and got["state"] != "running":
            return got
        time.sleep(0.02)
    raise AssertionError("the capture did not finish")


def fake_browser(monkeypatch, png=PNG, fail=None, gate=None, seen=None):
    def run_script(script, args, timeout, what):
        if seen is not None:
            seen.append((script, args, timeout))
        if gate is not None:
            gate.wait(10)
        if fail:
            raise templates.media.MediaError(fail)
        Path(args[args.index("--out") + 1]).write_bytes(png)
    monkeypatch.setattr(templates, "run_script", run_script)


# ---- the address and the body ----

@pytest.mark.parametrize("address", ["http://localhost:5173/paste", "https://localhost/x", "http://127.0.0.1:3000", "http://[::1]:8080/a",
                                     "http://clipboard.localhost:3000/"])
def test_loopback_addresses_are_taken(world, monkeypatch, address):
    copy, made = world
    fake_browser(monkeypatch)
    got = pincapture.start(copy, None, "emma", None, {"address": address})
    assert wait_for(copy, got["id"])["state"] == "done" and made[0]["address"] == address


@pytest.mark.parametrize("address", ["http://example.com", "http://localhost.evil.com/", "http://127.0.0.2/", "ftp://localhost/", "file:///etc/passwd",
                                     "javascript:alert(1)", "http://user:pw@localhost/", "http://evil.com@localhost.evil.com/", "//localhost/x",
                                     "localhost:3000", "", "   ", None, 5, "http://localhost:99999/", "http://" + "a" * 600 + ".localhost/", "http://10.0.0.1/",
                                     "http://[::2]/"])
def test_anything_else_is_refused_before_a_thread_starts(world, monkeypatch, address):
    copy, made = world
    seen = []
    fake_browser(monkeypatch, seen=seen)
    with pytest.raises(WriteError) as e:
        pincapture.start(copy, None, "emma", None, {"address": address})
    assert e.value.status == 400 and seen == [] and pincapture._state == {}


@pytest.mark.parametrize("body", [{}, {"address": "http://localhost/", "extra": 1}, {"address": "http://localhost/", "part": "Not An Id"},
                                  {"address": "http://localhost/", "step": 7}, [], "text"])
def test_a_bad_body_is_refused(world, body):
    copy, _ = world
    with pytest.raises(WriteError) as e:
        pincapture.start(copy, None, "emma", None, body)
    assert e.value.status == 400


# ---- the thread ----

def test_a_capture_runs_the_script_stores_the_picture_and_records_it_with_its_part_and_step(world, monkeypatch):
    copy, made = world
    seen = []
    fake_browser(monkeypatch, seen=seen)
    got = pincapture.start(copy, None, "emma", None, {"address": " http://localhost:5173/paste ", "part": "choice-x-paste", "step": "demostep-x-s1"})
    assert pincapture.status(copy, got["id"])["state"] in ("running", "done")
    done = wait_for(copy, got["id"])
    assert done == {"state": "done", "picture": "picture-copy-0123456789abcdef"}
    script, args, timeout = seen[0]
    assert script.name == "pinshot.py" and args[:2] == ["--address", "http://localhost:5173/paste"] and 0 < timeout <= 120
    digest = hashlib.sha256(PNG).hexdigest()
    assert made == [{"hash": digest, "ext": "png", "width": 1440, "height": 900, "source": "capture", "by": "emma",
                     "step": "demostep-x-s1", "part": "choice-x-paste", "address": "http://localhost:5173/paste"}]
    assert (copy / "pictures" / f"{digest}.png").read_bytes() == PNG


def test_a_browser_failure_is_a_failed_status_with_one_plain_line(world, monkeypatch):
    copy, made = world
    fake_browser(monkeypatch, fail="cannot take a picture of the page: net::ERR_CONNECTION_REFUSED")
    got = pincapture.start(copy, None, "emma", None, {"address": "http://localhost:1/"})
    assert wait_for(copy, got["id"]) == {"state": "failed", "why": "cannot take a picture of the page: net::ERR_CONNECTION_REFUSED"}
    assert made == []


def test_a_refused_record_and_a_huge_picture_are_failed_statuses(world, monkeypatch):
    copy, made = world
    fake_browser(monkeypatch, png=b"\x89PNG" + b"\x00" * (pins.MAX_PICTURE_BYTES + 1))
    got = pincapture.start(copy, None, "emma", None, {"address": "http://localhost/"})
    assert wait_for(copy, got["id"])["state"] == "failed"
    fake_browser(monkeypatch)
    monkeypatch.setattr(pins, "record_picture", lambda c, **kw: (_ for _ in ()).throw(pins.PinsError(pins.NOT_UP)))
    got = pincapture.start(copy, None, "emma", None, {"address": "http://localhost/"})
    assert wait_for(copy, got["id"]) == {"state": "failed", "why": pins.NOT_UP}


def test_only_one_capture_runs_per_copy(world, monkeypatch, tmp_path):
    copy, _ = world
    other = tmp_path / "other"
    other.mkdir()
    gate = threading.Event()
    fake_browser(monkeypatch, gate=gate)
    first = pincapture.start(copy, None, "emma", None, {"address": "http://localhost/"})
    assert pincapture.status(copy, first["id"]) == {"state": "running"}
    with pytest.raises(WriteError) as e:
        pincapture.start(copy, None, "emma", None, {"address": "http://localhost/"})
    assert e.value.status == 409
    second = pincapture.start(other, None, "emma", None, {"address": "http://localhost/"})   # another copy has its own
    gate.set()
    assert wait_for(copy, first["id"])["state"] == "done" and wait_for(other, second["id"])["state"] == "done"
    again = pincapture.start(copy, None, "emma", None, {"address": "http://localhost/"})   # the first one is over
    assert wait_for(copy, again["id"])["state"] == "done"


def test_status_of_an_unknown_id_or_another_copy_is_none_and_old_ones_are_forgotten(world, monkeypatch, tmp_path):
    copy, _ = world
    fake_browser(monkeypatch)
    got = pincapture.start(copy, None, "emma", None, {"address": "http://localhost/"})
    wait_for(copy, got["id"])
    assert pincapture.status(copy, "capture-nothing") is None and pincapture.status(tmp_path / "other", got["id"]) is None
    pincapture._state[got["id"]]["ended"] -= pincapture.KEEP + 1
    assert pincapture.status(copy, got["id"]) is None and got["id"] not in pincapture._state


# ---- a real browser ----

def have_playwright() -> bool:
    try:
        return subprocess.run([MINICONDA, "-c", "import playwright"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class Quiet(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<html><body style='background:#123456'><h1>Paste</h1></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.mark.skipif(not os.path.exists(MINICONDA) or not have_playwright(), reason="no Python with Playwright here")
def test_a_real_capture_of_a_tiny_local_page_is_a_1440_by_900_png(world, monkeypatch, tmp_path):
    copy, made = world
    monkeypatch.setenv(templates.PYTHON_ENV, MINICONDA)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        address = f"http://localhost:{server.server_address[1]}/paste"
        got = pincapture.start(copy, None, "emma", None, {"address": address})
        done = wait_for(copy, got["id"], seconds=90)
        assert done["state"] == "done", done
        digest = made[0]["hash"]
        data = (copy / "pictures" / f"{digest}.png").read_bytes()
        assert data.startswith(b"\x89PNG") and int.from_bytes(data[16:20], "big") == 1440 and int.from_bytes(data[20:24], "big") == 900
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.skipif(not os.path.exists(MINICONDA) or not have_playwright(), reason="no Python with Playwright here")
def test_the_script_says_one_error_line_and_exits_1_for_a_page_that_is_not_there(tmp_path):
    r = subprocess.run([MINICONDA, str(pincapture.SHOT), "--address", "http://127.0.0.1:9/", "--out", str(tmp_path / "x.png")],
                       capture_output=True, text=True, timeout=90)
    lines = r.stderr.strip().splitlines()
    assert r.returncode == 1 and len(lines) == 1 and lines[0].startswith("error: ") and not (tmp_path / "x.png").exists()
    r = subprocess.run([MINICONDA, str(pincapture.SHOT), "--address", "file:///etc/hosts", "--out", str(tmp_path / "y.png")],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and r.stderr.startswith("error: only http")


# ---- the capture stays on this laptop ----

def test_only_addresses_on_this_laptop_are_loopback():
    from gatekeeper import pinshot
    for ok in ("http://localhost:5173/paste", "http://127.0.0.1:8770/", "http://[::1]:3000/", "https://app.localhost/x"):
        assert pinshot.is_loopback(ok), ok
    for bad in ("https://example.com/", "http://localhost.example.com/", "http://127.0.0.1.example.com/", "http://10.0.0.5/", "http:///x"):
        assert not pinshot.is_loopback(bad), bad


def test_an_address_off_this_laptop_is_refused_with_one_error_line_and_exit_1(capsys):
    from gatekeeper import pinshot
    assert pinshot.main(["--address", "https://example.com/", "--out", "/nonexistent/x.png"]) == 1
    assert capsys.readouterr().err == f"error: {pinshot.NOT_HERE}\n"
