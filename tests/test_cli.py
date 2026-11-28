"""End-to-end tests: the real command-line tool in a subprocess, with HOME in a temp folder."""

import json
import os
import re
import shutil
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
    r = run(home, "owner-init", "--no-passphrase")
    assert r.returncode == 0, r.stderr
    key = home / ".config" / PRODUCT_NAME / "owner.key"
    pub = key.parent / "owner.pub"
    assert key.is_file() and pub.is_file()
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert stat.S_IMODE(key.parent.stat().st_mode) == 0o700
    secret = key.read_text()
    body = "".join(secret.strip().splitlines()[1:-1])
    assert body not in r.stdout + r.stderr and "PRIVATE" not in r.stdout + r.stderr
    again = run(home, "owner-init", "--no-passphrase")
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
    assert run(home, "owner-init", "--key", key, "--no-passphrase").returncode == 0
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


# ---- sync, tampered-serve, why: the real commands, end to end --------------------------

TAMPERED = REPO / "demo" / "scenes" / "cloud-tampered.jsonl"
BREAK_IN = "cloud-helper may not remove Decision"


def sync_cmd(home, two, name):
    return run(home, "sync", two / name, "--shared", two / "shared")


def refusal_id_from(r):
    refused = [o for o in outcomes(r) if o["outcome"] == "refused"]
    assert len(refused) == 1, r.stdout
    return refused[0]["refusal_id"]


def test_sync_receives_honest_records_and_prints_a_summary(two, home):
    served = run(home, "serve", two / "cloud", "--helper", "cloud-helper", stdin=SCENE.read_text())
    assert served.returncode == 0, served.stderr
    cloud = sync_cmd(home, two, "cloud")
    assert cloud.returncode == 0, cloud.stderr
    assert cloud.stdout == ""  # laptop's 13 records were all handled already: skipped, not printed
    assert "synced cloud: exported 7; received 0, refused 0, stale 0, clashes 0, stopped 0, clash updates 0, superseded 0" in cloud.stderr
    laptop = sync_cmd(home, two, "laptop")
    assert laptop.returncode == 0, laptop.stderr
    outs = outcomes(laptop)
    assert [o["outcome"] for o in outs] == ["received"] * 5
    assert [o["origin_seq"] for o in outs] == [3, 4, 5, 6, 7]
    assert all(o["origin_copy"] == "cloud" and o["helper"] == "cloud-helper" for o in outs)
    assert laptop.stderr.strip() == "synced laptop: exported 13; received 5, refused 0, stale 0, clashes 0, stopped 0, clash updates 0, superseded 0"
    again = sync_cmd(home, two, "laptop")  # nothing new: nothing printed
    assert again.returncode == 0 and again.stdout == ""
    assert "received 0" in again.stderr


def test_tampered_serve_then_the_laptop_refuses_and_why_explains(two, home):
    cloud = two / "cloud"
    t = run(home, "tampered-serve", cloud, "--helper", "cloud-helper", stdin=TAMPERED.read_text())
    assert t.returncode == 0, t.stderr
    assert t.stderr.splitlines()[0].startswith("DEMO ONLY")
    assert "DEMO ONLY" not in t.stdout
    removal = outcomes(t)
    assert [o["outcome"] for o in removal] == ["accepted"]  # cloud's own gatekeeper let it through
    assert sync_cmd(home, two, "cloud").returncode == 0
    laptop = sync_cmd(home, two, "laptop")
    assert laptop.returncode == 0, laptop.stderr  # exit 0 even though a record was refused
    [refused] = outcomes(laptop)
    assert refused["outcome"] == "refused" and refused["headline"] == BREAK_IN
    assert refused["missing"] == ["remove Decision", "unlink Decision APPLIES_TO CodeArea"]
    assert "refused 1" in laptop.stderr
    entries = [json.loads(x) for x in (two / "laptop" / "changes.jsonl").read_text().split("\n") if x]
    assert entries[-1]["kind"] == "refused" and entries[-1]["verdict"]["step"] == "slip"
    # why, with the id
    rid = refused["refusal_id"]
    why = run(home, "why", two / "laptop", rid)
    assert why.returncode == 0, why.stderr
    assert f"refused: {BREAK_IN}" in why.stdout
    assert "helper: cloud-helper" in why.stdout and "slip version: 1" in why.stdout
    assert "missing slip line: remove Decision" in why.stdout
    assert "missing slip line: unlink Decision APPLIES_TO CodeArea" in why.stdout
    assert "decision-email-login" in why.stdout
    # why, without an id: the list
    listing = run(home, "why", two / "laptop")
    assert listing.returncode == 0 and listing.stdout.strip() == f"{rid}: {BREAK_IN}"
    # why --show-query prints the question first
    shown = run(home, "why", two / "laptop", rid, "--show-query")
    assert shown.returncode == 0 and shown.stdout.startswith("MATCH (r:Refusal {id: $id})")
    assert f"refused: {BREAK_IN}" in shown.stdout
    # an unknown id is a plain error
    missing = run(home, "why", two / "laptop", "refusal-nope-1")
    assert missing.returncode == 1 and missing.stderr.startswith("error: ")
    # status labels
    status = run(home, "status", two / "laptop")
    assert "refused on arrival (items in the graph): 1" in status.stdout
    assert "local refusals: 0" in status.stdout


def test_why_with_no_refusals(two, home):
    r = run(home, "why", two / "laptop")
    assert r.returncode == 0 and r.stdout.strip() == "no refusals"


def test_sync_while_a_serve_holds_the_copy_is_a_plain_error(two, home):
    env = {**os.environ, "HOME": str(home), "PYTHONPATH": str(REPO / "src"),
           "DO_NOT_TRACK": "1"}
    server = subprocess.Popen(
        [sys.executable, "-m", "gatekeeper", "serve", str(two / "cloud"),
         "--helper", "cloud-helper"],
        cwd=REPO, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True)
    try:
        assert server.stderr.readline().startswith("serving copy cloud")  # it holds the copy now
        r = sync_cmd(home, two, "cloud")
        assert r.returncode == 1 and r.stdout == ""
        assert r.stderr.startswith("error: ") and "in use by a running serve" in r.stderr
        assert "Traceback" not in r.stderr and len(r.stderr.strip().splitlines()) == 1
    finally:
        server.stdin.close()
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:  # pragma: no cover
            server.kill()
            server.wait()
        server.stdout.close()
        server.stderr.close()
    assert server.returncode == 0
    assert sync_cmd(home, two, "cloud").returncode == 0  # the copy is free again


def test_status_works_after_text_with_unicode_line_separators_is_synced(two, home):
    text = "a b\x85c d"
    request = {"action": "add_item", "kind": "Note", "item_id": "note-sep", "fields": {"text": text}}
    served = run(home, "serve", two / "laptop", "--helper", "laptop-helper",
                 stdin=json.dumps(request) + "\n")
    assert served.returncode == 0, served.stderr
    assert outcomes(served)[0]["outcome"] == "accepted", served.stdout
    assert sync_cmd(home, two, "laptop").returncode == 0
    cloud = sync_cmd(home, two, "cloud")
    assert cloud.returncode == 0, cloud.stderr
    assert [o["outcome"] for o in outcomes(cloud)] == ["received"]
    for name, (own, received) in {"laptop": (14, 2), "cloud": (2, 14)}.items():
        r = run(home, "status", two / name)
        assert r.returncode == 0, r.stderr
        assert f"log entries: own {own}, received {received}, refused 0, stale 0" in r.stdout
        assert "Note 1" in r.stdout


def test_two_copies_script_runs_the_whole_story(tmp_path, home):
    tmpdir = tmp_path / "scripttmp"
    tmpdir.mkdir()
    env = {**os.environ, "HOME": str(home), "TMPDIR": str(tmpdir), "DO_NOT_TRACK": "1"}
    env.pop("KEEP", None)
    r = subprocess.run(["bash", str(REPO / "demo" / "two-copies.sh")], cwd=REPO, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    assert BREAK_IN in r.stdout and "decision-email-login" in r.stdout
    assert "DEMO ONLY" in r.stderr
    assert not (home / ".config").exists()
    assert list(tmpdir.glob("two-copies.*")) == []  # the script removed its own temp folder
    kept = subprocess.run(["bash", str(REPO / "demo" / "two-copies.sh")], cwd=REPO,
                          env={**env, "KEEP": "1"}, capture_output=True, text=True, timeout=300)
    assert kept.returncode == 0, kept.stderr
    left = list(tmpdir.glob("two-copies.*"))
    assert len(left) == 1 and f"kept: {left[0]}" in kept.stdout
    shutil.rmtree(left[0])


def test_sync_with_a_folder_in_place_of_its_own_file_still_receives(two, home):
    assert run(home, "serve", two / "cloud", "--helper", "cloud-helper", stdin=SCENE.read_text()).returncode == 0
    assert sync_cmd(home, two, "cloud").returncode == 0
    (two / "shared" / "laptop.jsonl").unlink()  # demo-setup already wrote it
    (two / "shared" / "laptop.jsonl").mkdir()
    r = sync_cmd(home, two, "laptop")
    assert r.returncode == 0, r.stderr
    assert "laptop.jsonl" in r.stderr and "not a regular file" in r.stderr
    assert ".tmp" not in r.stderr
    assert "received 5" in r.stderr
    assert len(outcomes(r)) >= 5
    assert [p.name for p in (two / "shared").iterdir() if p.name.endswith(".tmp")] == []


# ---- may and who-may --------------------------------------------------------------------

CLOUD_MAY = ["cloud-helper (slip version 1) may:",
             "  add notes (text)", "  add tasks (status, title)",
             "  edit status on tasks it created",
             "  link notes to tasks (ABOUT)", "  link tasks to code areas (TOUCHES)"]


def test_may_lists_what_a_helper_may_change(two, home):
    r = run(home, "may", two / "laptop", "cloud-helper")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == CLOUD_MAY


def test_may_for_a_helper_with_no_current_slip_is_a_plain_line(two, home):
    r = run(home, "may", two / "laptop", "nobody")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "nobody is not in this graph, so it has no current slip."


def test_who_may_for_the_email_login_decision_shows_only_the_laptop_helper(two, home):
    r = run(home, "who-may", two / "laptop", "decision-email-login")
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    assert out[0] == 'decision-email-login (Decision, "Use email login")'
    assert out[1] == "laptop-helper (slip version 1) may:"
    assert out[2] == "  edit status, text, title on decisions"
    assert "  link decisions to code areas (APPLIES_TO)" in out
    assert "  unlink notes from decisions (ABOUT)" in out
    assert out[-1] == "No helper may remove it."
    assert "cloud-helper" not in r.stdout and "remove decisions" not in r.stdout


def test_who_may_for_a_task_shows_both_helpers(two, home):
    r = run(home, "who-may", two / "laptop", "task-12")
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    assert out[0] == 'task-12 (Task, "Add password reset email")'
    cloud, laptop = out.index("cloud-helper (slip version 1) may:"), out.index(
        "laptop-helper (slip version 1) may:")
    assert "  edit status on tasks it created" in out[cloud:laptop]
    assert "  edit assignee, status, title on tasks" in out[laptop:]
    assert out.index("  remove tasks") < out.index("  link tasks to code areas (TOUCHES)", laptop)
    assert out[-1] == "Helpers that may remove it: laptop-helper."


def test_may_and_who_may_show_the_query_and_read_only(two, home):
    r = run(home, "may", two / "laptop", "cloud-helper", "--show-query")
    assert r.returncode == 0 and r.stdout.startswith("MATCH (h:Helper {name: $helper})")
    assert r.stdout.splitlines()[1:] == CLOUD_MAY
    r = run(home, "who-may", two / "laptop", "task-12", "--show-query")
    assert r.returncode == 0 and r.stdout.startswith("MATCH (i {id: $id})")
    assert (two / "laptop" / "changes.jsonl").exists()


def test_who_may_and_may_errors_are_one_plain_line(two, home, tmp_path):
    for args in (("who-may", two / "laptop", "no-such-item"),
                 ("who-may", two / "laptop", "kind-task"),
                 ("who-may", tmp_path / "nowhere", "task-12"),
                 ("may", tmp_path / "nowhere", "cloud-helper")):
        r = run(home, *args)
        assert r.returncode == 1 and r.stdout == "", args
        assert r.stderr.startswith("error: ") and len(r.stderr.strip().splitlines()) == 1


def test_the_demo_script_shows_the_permissions_before_any_helper_runs(tmp_path, home):
    tmpdir = tmp_path / "scripttmp2"
    tmpdir.mkdir()
    env = {**os.environ, "HOME": str(home), "TMPDIR": str(tmpdir), "DO_NOT_TRACK": "1"}
    env.pop("KEEP", None)
    r = subprocess.run(["bash", str(REPO / "demo" / "two-copies.sh")], cwd=REPO, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    heading = ("== 2. Before any helper runs: what the cloud helper may change, "
               "and who may change the email-login decision")
    assert heading in r.stdout
    step = r.stdout.split(heading)[1].split("\n== 3.")[0]
    for line in CLOUD_MAY:
        assert line in step.splitlines()
    assert "No helper may remove it." in step


def test_status_counts_the_permission_layer_on_its_own_line(two, home):
    r = run(home, "status", two / "laptop")
    assert r.returncode == 0, r.stderr
    assert re.search(r"^permission layer: \d+ items, \d+ links$", r.stdout, re.M)
    assert "SlipLine" not in r.stdout and "Kind " not in r.stdout
