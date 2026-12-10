"""Demo step stills (docs/pins.md, "Demo step stills"): the runner gives a step's command `DEMO_TEST_STILL`, a path in a
temporary folder; a PNG left there (at most 5 MB) becomes the step's Picture when the switch `pins` is on. Tiny scripts in
temporary folders: no browser. `pictures.store_bytes` is the picture store's own function; these tests give it a stand-in
that keeps the file under `<copy>/pictures/`."""

import hashlib
import struct
import sys
import zlib

import pytest

from gatekeeper import client, demotests, pictures, pins, switches
from gatekeeper.demotests import Test, record_still, run_test

PY = sys.executable
STEP = "demostep-jonathan-s1"


def png(width=2, height=3) -> bytes:
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


@pytest.fixture(autouse=True)
def lock_folder(tmp_path_factory, monkeypatch):
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, str(tmp_path_factory.mktemp("locks") / "demo-tests"))


def run(tmp_path, body, name="t.py"):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return run_test(Test(STEP, f"'{PY}' '{path}'", 30), tmp_path)


WRITE = "import os, sys\nopen(os.environ['DEMO_TEST_STILL'], 'wb').write(%r)\n"


# ---- the runner ----

def test_the_runner_gives_the_command_a_still_path_in_a_folder_that_is_gone_afterwards(tmp_path):
    r = run(tmp_path, "import os\nprint(os.environ['DEMO_TEST_STILL'])")
    shown = r["output"]
    assert shown.endswith("still.png") and "demo-test-still-" in shown
    assert not __import__("os").path.exists(shown) and "still" not in r


def test_a_png_the_step_leaves_comes_back_as_bytes_whatever_the_result(tmp_path):
    data = png()
    ok = run(tmp_path, WRITE % data)
    bad = run(tmp_path, WRITE % data + "sys.exit(1)\n", "u.py")
    assert ok["result"] == "passed" and ok["still"] == data
    assert bad["result"] == "failed" and bad["still"] == data


def test_a_still_that_is_not_a_png_or_is_over_five_megabytes_is_dropped_and_the_result_is_unchanged(tmp_path):
    not_png = run(tmp_path, WRITE % b"hello")
    big = run(tmp_path, WRITE % (demotests.PNG_MAGIC + b"\x00" * pins.MAX_PICTURE_BYTES), "u.py")
    link = run(tmp_path, "import os\nos.symlink('/etc/hosts', os.environ['DEMO_TEST_STILL'])", "v.py")
    for r in (not_png, big, link):
        assert r["result"] == "passed" and "still" not in r


def test_a_step_that_leaves_nothing_has_no_still_key(tmp_path):
    assert "still" not in run(tmp_path, "print('x')")


# ---- recording ----

@pytest.fixture
def world(tmp_path, monkeypatch):
    copy = tmp_path / "copy"
    copy.mkdir()
    calls = []

    def store_bytes(copy_dir, data):   # stand-in for the picture store's own function
        digest = hashlib.sha256(data).hexdigest()
        (copy / "pictures").mkdir(exist_ok=True)
        (copy / "pictures" / f"{digest}.png").write_bytes(data)
        return {"hash": digest, "ext": "png", "width": 2, "height": 3}

    monkeypatch.setattr(pictures, "store_bytes", store_bytes, raising=False)
    monkeypatch.setattr(demotests, "_step_has_picture", lambda c, step, digest: False)
    monkeypatch.setattr(pins, "record_picture", lambda c, **kw: calls.append((c, kw)) or "picture-copy-0123456789abcdef")
    return copy, calls


def test_with_the_switch_on_the_still_becomes_a_picture_of_the_step(world, monkeypatch):
    copy, calls = world
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    data = png()
    assert record_still(copy, STEP, {"still": data}) == "picture-copy-0123456789abcdef"
    (c, kw), = calls
    assert c == copy and kw["source"] == "demo-step" and kw["step"] == STEP and kw["by"] == "demo test"
    assert kw["hash"] == hashlib.sha256(data).hexdigest() and (copy / "pictures" / (kw["hash"] + ".png")).read_bytes() == data


def test_the_same_still_again_records_nothing_and_a_different_one_records(world, monkeypatch):
    copy, calls = world
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    data = png()
    seen = {hashlib.sha256(data).hexdigest()}
    monkeypatch.setattr(demotests, "_step_has_picture", lambda c, step, digest: digest in seen)
    assert record_still(copy, STEP, {"still": data}) is None and calls == []
    assert record_still(copy, STEP, {"still": png(4, 4)}) == "picture-copy-0123456789abcdef" and len(calls) == 1


def test_with_the_switch_off_nothing_is_stored_or_recorded(world, pins_off):
    copy, calls = world
    assert switches.is_on("pins", copy) is False
    assert record_still(copy, STEP, {"still": png()}) is None
    assert calls == [] and not (copy / "pictures").exists()


def test_trouble_in_the_store_or_the_record_is_never_raised(world, monkeypatch):
    copy, calls = world
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    monkeypatch.setattr(pins, "record_picture", lambda c, **kw: (_ for _ in ()).throw(pins.PinsError("no")))
    assert record_still(copy, STEP, {"still": png()}) is None
    assert record_still(copy, STEP, {}) is None and record_still(copy, STEP, {"still": "text"}) is None


def test_record_result_records_the_still_after_the_result_and_a_refused_result_records_none(world, monkeypatch):
    copy, calls = world
    monkeypatch.setenv("RELATE_SWITCHES_ON", "pins")
    monkeypatch.setattr(client, "copy_name", lambda d: "copy")
    answer = {"ok": True, "outcome": {"outcome": "accepted"}}
    monkeypatch.setattr(client, "call", lambda *a, **k: answer)
    result = {"result": "passed", "exit_code": "0", "seconds": "1.0", "output": "", "commit": "", "dirty": "no", "still": png()}
    demotests.record_result(copy, STEP, result)
    assert len(calls) == 1 and calls[0][1]["step"] == STEP
    answer = {"ok": False, "error": "no"}
    with pytest.raises(demotests.DemoTestsError):
        demotests.record_result(copy, STEP, result)
    assert len(calls) == 1
