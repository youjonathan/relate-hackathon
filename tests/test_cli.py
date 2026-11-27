"""End-to-end tests: the real command-line tool in a subprocess, with HOME in a temp folder."""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper.name import PRODUCT_NAME

REPO = Path(__file__).resolve().parent.parent
SCENE = REPO / "demo" / "scenes" / "cloud-one-copy.jsonl"


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def run(home, *args, stdin=""):
    env = {**os.environ, "HOME": str(home), "PYTHONPATH": str(REPO / "src"),
           "DO_NOT_TRACK": "1"}
    return subprocess.run([sys.executable, "-m", "gatekeeper", *map(str, args)],
                          cwd=REPO, env=env, input=stdin, capture_output=True,
                          text=True, timeout=120)


@pytest.fixture
def two(tmp_path, home):
    """A fresh two-copy demo: the ROOT folder (laptop, cloud, shared inside)."""
    d = tmp_path / "shop"
    r = run(home, "demo-setup", d, "--key", tmp_path / "k" / "owner.key")
    assert r.returncode == 0, r.stderr
    return d


@pytest.fixture
def demo(two):
    """The cloud copy of the two-copy demo."""
    return two / "cloud"


def outcomes(r):
    return [json.loads(line) for line in r.stdout.splitlines()]


def test_owner_init_default_path_and_refuses_overwrite(home):
    r = run(home, "owner-init")
    assert r.returncode == 0, r.stderr
    key = home / ".config" / PRODUCT_NAME / "owner.key"
    pub = key.parent / "owner.pub"
    assert key.is_file() and pub.is_file()
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert stat.S_IMODE(key.parent.stat().st_mode) == 0o700
    secret = key.read_text()
    body = "".join(secret.strip().splitlines()[1:-1])
    assert body not in r.stdout + r.stderr and "PRIVATE" not in r.stdout + r.stderr
    again = run(home, "owner-init")
    assert again.returncode == 1
    assert again.stderr.startswith("error: ") and "Traceback" not in again.stderr
    assert key.read_text() == secret


def test_help_uses_product_name(home):
    r = run(home, "--help")
    assert r.returncode == 0 and PRODUCT_NAME in r.stdout


def test_demo_setup_twice(tmp_path, home):
    d = tmp_path / "shop"
    key = tmp_path / "k" / "owner.key"
    assert run(home, "demo-setup", d, "--key", key).returncode == 0
    again = run(home, "demo-setup", d, "--key", key)
    assert again.returncode == 1
    assert "already exists" in again.stderr and "Traceback" not in again.stderr
    assert not (home / ".config").exists()


def test_scene_one_copy(demo, home):
    r = run(home, "serve", demo, "--helper", "cloud-helper", stdin=SCENE.read_text())
    assert r.returncode == 0, r.stderr
    outs = outcomes(r)
    assert len(outs) == 7
    assert [o["outcome"] for o in outs] == ["accepted"] * 5 + ["refused"] * 2
    assert [o["seq"] for o in outs[:5]] == [3, 4, 5, 6, 7]
    assert outs[5]["headline"] == "cloud-helper may not remove Decision"
    assert outs[5]["missing"] == ["remove Decision", "unlink Decision APPLIES_TO CodeArea"]
    assert all(o["helper"] == "cloud-helper" for o in outs)
    assert "serving" in r.stderr and "serving" not in r.stdout


def test_serve_invalid_lines(demo, home):
    stdin = ('this is not json\n\n[1, 2]\n'
             '{"helper": "laptop-helper", "action": "remove_item", "item_id": "task-7"}\n')
    r = run(home, "serve", demo, "--helper", "cloud-helper", stdin=stdin)
    assert r.returncode == 0, r.stderr
    outs = outcomes(r)
    assert [o["outcome"] for o in outs] == ["invalid"] * 3
    assert all(o["helper"] == "cloud-helper" for o in outs)


def test_status_and_rebuild(demo, home):
    run(home, "serve", demo, "--helper", "cloud-helper", stdin=SCENE.read_text())
    s = run(home, "status", demo)
    assert s.returncode == 0, s.stderr
    assert "copy: cloud" in s.stdout
    assert "items: 11 (CodeArea 3, Decision 2, Note 1, Rule 2, Task 3)" in s.stdout
    assert "links: 8" in s.stdout and "last change: 7" in s.stdout
    assert "slip cloud-helper: version 1" in s.stdout
    assert "slip laptop-helper: version 1" in s.stdout
    assert int(re.search(r"local refusals: (\d+)", s.stdout).group(1)) >= 2

    rb = run(home, "rebuild", demo)
    assert rb.returncode == 0, rb.stderr
    asides = list(demo.glob("graph.before-rebuild-*"))
    assert len(asides) == 1 and str(asides[0]) in rb.stdout
    s2 = run(home, "status", demo)
    assert s2.returncode == 0, s2.stderr
    pick = lambda text: [ln for ln in text.splitlines() if ln.startswith(("items:", "links:"))]
    assert pick(s2.stdout) == pick(s.stdout)


def test_slip_sign_and_install(tmp_path, home):
    key = tmp_path / "owner.key"
    assert run(home, "owner-init", "--key", key).returncode == 0
    copy = tmp_path / "copy"
    assert run(home, "copy-init", copy, "--name", "my-copy",
               "--owner-pub", tmp_path / "owner.pub").returncode == 0
    slip = tmp_path / "helper.toml"
    slip.write_text('helper = "cloud-helper"\nversion = 1\nallow = ["add Note (text)"]\n')
    unsigned = run(home, "slip-install", copy, slip)
    assert unsigned.returncode == 1 and "Traceback" not in unsigned.stderr
    signed = run(home, "slip-sign", slip, "--key", key)
    assert signed.returncode == 0 and (tmp_path / "helper.toml.sig").exists()
    ok = run(home, "slip-install", copy, slip)
    assert ok.returncode == 0, ok.stderr
    assert any((copy / "slips").glob("cloud-helper.v1.*.toml"))
    assert "slip cloud-helper: version 1" in run(home, "status", copy).stdout


def test_bad_paths_are_plain_errors(tmp_path, home):
    for args in (("status", tmp_path / "nope"), ("serve", tmp_path / "nope", "--helper", "x-y"),
                 ("rebuild", tmp_path / "nope")):
        r = run(home, *args)
        assert r.returncode == 1 and r.stderr.startswith("error: ")
        assert "Traceback" not in r.stderr


def test_demo_slips_folder_stays_unsigned():
    assert list((REPO / "demo" / "slips").glob("*.sig")) == []


def test_status_on_half_written_last_line_is_one_plain_line(demo, home):
    with open(demo / "changes.jsonl", "a") as f:
        f.write('{"seq":16,"copy":"clo')
    r = run(home, "status", demo)
    assert r.returncode == 1
    assert r.stderr.startswith("error: ") and "Traceback" not in r.stderr
    assert len(r.stderr.strip().splitlines()) == 1 and r.stdout == ""


def test_serve_on_node_without_id_is_a_plain_refusal(demo, home):
    import relate
    conn = relate.connect(str(demo / "graph"))
    conn.execute("CREATE (n:Task {title: 'planted, no id'})")
    conn.close()
    r = run(home, "serve", demo, "--helper", "cloud-helper", stdin=SCENE.read_text())
    assert r.returncode == 1 and r.stdout == ""
    assert "does not match the change log" in r.stderr and "rebuild" in r.stderr.lower()
    assert "Traceback" not in r.stderr and "KeyError" not in r.stderr


def test_serve_warns_when_a_refusal_cannot_be_written(demo, home):
    (demo / "refusals.jsonl").chmod(0o444)
    try:
        r = run(home, "serve", demo, "--helper", "cloud-helper", stdin='{"action": "nope"}\n')
    finally:
        (demo / "refusals.jsonl").chmod(0o644)
    assert r.returncode == 0, r.stderr
    assert outcomes(r)[0]["outcome"] == "invalid"
    assert "warning: could not write to refusals.jsonl" in r.stderr


def test_serve_on_a_date_value_is_one_plain_line(demo, home):
    import relate
    conn = relate.connect(str(demo / "graph"))
    conn.execute("MATCH (n {id: 'task-7'}) SET n.when = date('2026-01-01')")
    conn.close()
    r = run(home, "serve", demo, "--helper", "cloud-helper", stdin=SCENE.read_text())
    assert r.returncode == 1 and r.stdout == ""
    assert "does not match the change log" in r.stderr and "rebuild" in r.stderr.lower()
    assert "Traceback" not in r.stderr
    assert len(r.stderr.strip().splitlines()) == 1


def test_status_on_a_last_line_without_its_newline_is_one_plain_line(demo, home):
    path = demo / "changes.jsonl"
    path.write_text(path.read_text()[:-1])
    r = run(home, "status", demo)
    assert r.returncode == 1 and r.stdout == ""
    assert r.stderr.startswith("error: ") and "not finished" in r.stderr
    assert len(r.stderr.strip().splitlines()) == 1
    assert run(home, "serve", demo, "--helper", "cloud-helper").returncode == 1
