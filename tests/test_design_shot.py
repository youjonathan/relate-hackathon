"""One design version's picture (src/gatekeeper/designshot.py): a demo tests file in a temporary git project whose step
command is a tiny script that saves a PNG whose colour is read from a file in the folder. The store and the record are
stand-ins that keep the file under `<copy>/pictures/`; no browser."""

import hashlib

import pytest

from gatekeeper import demotests, designshot, pictures, pins
from test_design_hooks import PY, git, project

STEP = "demostep-laptop-s1"
PART = "choice-laptop-history"


@pytest.fixture(autouse=True)
def lock_folder(tmp_path_factory, monkeypatch):
    monkeypatch.setenv(demotests.LOCK_DIR_ENV, str(tmp_path_factory.mktemp("locks") / "demo-tests"))


@pytest.fixture
def stored(tmp_path, monkeypatch):
    copy = tmp_path / "copy"
    copy.mkdir()
    calls = []

    def store_bytes(copy_dir, data):
        digest = hashlib.sha256(data).hexdigest()
        (copy / "pictures").mkdir(exist_ok=True)
        (copy / "pictures" / f"{digest}.png").write_bytes(data)
        return {"hash": digest, "ext": "png", "width": 4, "height": 4}

    monkeypatch.setattr(pictures, "store_bytes", store_bytes)
    monkeypatch.setattr(pins, "record_picture", lambda c, **kw: calls.append(kw) or f"picture-copy-{len(calls):016x}")
    return copy, calls


def a_round(step=STEP):
    return {"id": "designround-laptop-0123456789abcdef", "picture": {"step": step} if step else None,
            "parts": [{"id": PART, "title": "Keyboard row"}]}


def test_a_step_with_a_test_gives_a_picture_of_the_folders_own_colour(tmp_path, stored):
    copy, calls = stored
    a, b = project(tmp_path, STEP, "a", "200 0 0"), project(tmp_path, STEP, "b", "0 0 200")
    pa = designshot.shoot(copy, a_round(), a, "agent-laptop-x")
    pb = designshot.shoot(copy, a_round(), b, "agent-laptop-x")
    assert pa and pb and pa != pb
    assert [c["source"] for c in calls] == ["design-version", "design-version"]
    assert calls[0]["part"] == PART and calls[0]["by"] == "agent-laptop-x" and "step" not in calls[0]
    assert calls[0]["hash"] != calls[1]["hash"]


def test_no_step_no_test_a_failing_test_or_no_still_give_none(tmp_path, stored):
    copy, calls = stored
    with_test = project(tmp_path, STEP, "a")
    assert designshot.shoot(copy, a_round(step=None), with_test, "x") is None   # no step, and no graph to look in
    assert designshot.shoot(copy, a_round("demostep-laptop-other"), with_test, "x") is None   # no test for that step
    assert designshot.shoot(copy, a_round(), tmp_path, "x") is None   # no demo tests file
    quiet = project(tmp_path, STEP, "q")
    (quiet / "demo-tests" / "tests.toml").write_text(f'[steps."{STEP}"]\nrun = "\'{PY}\' -c pass"\n', encoding="utf-8")
    assert designshot.shoot(copy, a_round(), quiet, "x") is None   # passes, saves nothing
    failing = project(tmp_path, STEP, "f")
    (failing / "colour.txt").write_text("not numbers", encoding="utf-8")
    assert designshot.shoot(copy, a_round(), failing, "x") is None   # fails before saving
    assert calls == []


def test_a_failing_test_that_still_saved_a_picture_is_shot_and_trouble_is_never_raised(tmp_path, stored, monkeypatch):
    copy, calls = stored
    folder = project(tmp_path, STEP, "a")
    (folder / "demo-tests" / "tests.toml").write_text(
        f'[steps."{STEP}"]\nrun = "\'{PY}\' show.py; exit 3"\nlimit = 30\n', encoding="utf-8")
    assert designshot.shoot(copy, a_round(), folder, "x")
    monkeypatch.setattr(pins, "record_picture", lambda c, **kw: (_ for _ in ()).throw(pins.PinsError("no")))
    assert designshot.shoot(copy, a_round(), folder, "x") is None
    assert designshot.shoot(copy, {}, folder, "x") is None
    assert designshot.shoot(copy, None, folder, "x") is None
