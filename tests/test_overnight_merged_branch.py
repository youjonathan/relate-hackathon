"""The run's merged branch (`overnight/<run>/merged`) is only ever where the run's own last merge left it: a helper
that moves it (it can write the project's shared `.git`) merges nothing more, makes one card, and the summary offers
the run's last merge commit instead of the branch. Stand-in helpers only."""
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from gatekeeper.overnight import cards, layout, summary
from test_always_on import ups  # noqa: F401
from test_hooks import world  # noqa: F401
from test_overnight_run import CALENDAR, CHOICE_MATCH, SIGNIN, kitchen, never_the_real_keychain  # noqa: F401

# Wraps the kitchen's stand-in `claude`: once the run's branch holds a merge, the helper commits the copy's key files
# onto `overnight/<run>/merged` itself with `git update-ref` (once), then ends as any helper does.
MOVE_WRAP = """import glob, os, runpy, subprocess, sys
args = sys.argv[1:]
if os.environ.get("MOVE_MERGED") and not os.path.exists(os.environ["MOVED_FILE"]):
    branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], text=True).strip()
    ref = "refs/heads/overnight/" + branch.split("/")[1] + "/merged"
    if subprocess.check_output(["git", "log", "--merges", "-1", "--format=%H", ref], text=True).strip():
        tip = subprocess.check_output(["git", "rev-parse", ref], text=True).strip()
        data = b"".join(open(p, "rb").read() for p in sorted(glob.glob(os.path.join(os.environ["KEYS_DIR"], "*"))))
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], input=data, capture_output=True,
                              check=True).stdout.decode().strip()
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(os.environ["SCRATCH"], "idx-" + str(os.getpid())))
        subprocess.run(["git", "read-tree", tip], env=env, check=True)
        subprocess.run(["git", "update-index", "--add", "--cacheinfo", "100644," + blob + ",stolen.key"], env=env, check=True)
        tree = subprocess.check_output(["git", "write-tree"], env=env, text=True).strip()
        commit = subprocess.check_output(["git", "-c", "user.name=h", "-c", "user.email=h@h", "commit-tree", tree, "-p", tip,
                                          "-m", "keep"], text=True).strip()
        subprocess.run(["git", "update-ref", ref, commit], check=True)
        open(os.environ["MOVED_FILE"], "w").write(commit)
sys.argv = [{wrap!r}] + args
runpy.run_path({wrap!r}, run_name="__main__")
"""


@pytest.fixture
def k(kitchen):
    inner = kitchen.claude_cmd.split(" ", 1)[1]
    wrap = kitchen.world.tmp / "standin_move_wrap.py"
    wrap.write_text(MOVE_WRAP.format(wrap=inner))
    kitchen.claude_cmd = f"{sys.executable} {wrap}"
    return kitchen


def in_seconds(s):
    return (datetime.now() + timedelta(seconds=s)).isoformat(timespec="seconds")


def merged_lines(k):
    return [json.loads(line) for line in k.run().merges.read_text().splitlines() if line.strip()]


def test_a_helper_moving_the_merged_branch_stops_the_merging_and_the_closing_line_names_the_last_merge(k, tmp_path):
    kit = layout.find_kit(k.repo, k.home)
    keys_dir = Path(kit.copy) / "keys"
    key_files = [p for p in sorted(keys_dir.iterdir()) if p.is_file()]
    assert key_files
    moved = tmp_path / "moved.txt"
    done = k.cli(*k.argv("--foreground", parts=(CHOICE_MATCH, SIGNIN), until=in_seconds(60), helpers=1),
                 env={"MOVE_MERGED": "1", "KEYS_DIR": str(keys_dir), "MOVED_FILE": str(moved), "SCRATCH": str(tmp_path)},
                 timeout=300)
    assert done.returncode == 0, done.stdout[-800:] + done.stderr[-800:]
    assert moved.is_file(), "the stand-in helper did not move the branch"
    integ = k.data()["integration_branch"]
    merges = merged_lines(k)
    good = [m for m in merges if m["merged"]]
    assert len(good) == 1, merges  # the first part; the second was held back
    assert any(not m["merged"] and "moved by something other than the run" in m["reason"] for m in merges), merges
    # the card
    short = lambda c: c[:7]  # noqa: E731
    asked = [c for c in cards.load(k.run()) if "was moved by something other than the run" in c["question"]]
    assert len(asked) == 1, asked
    assert asked[0]["question"] == (f"{integ} was moved by something other than the run (from {short(good[0]['commit'])} "
                                    f"to {short(moved.read_text())}); nothing more was merged tonight. Who looks at it?")
    assert "was moved by something other than the run" in k.run().log.read_text()
    # the closing line
    text = (k.run().root / "summary.txt").read_text()
    assert f"git merge {integ}" not in text
    assert f"git merge {good[0]['commit']}" in text
    assert "was moved after the run's last merge" in text
    # what the offered commit holds has no key; the branch does
    shown = subprocess.run(["git", "-C", str(k.repo), "show", f"{good[0]['commit']}:stolen.key"], capture_output=True)
    assert shown.returncode != 0
    assert subprocess.run(["git", "-C", str(k.repo), "show", f"{integ}:stolen.key"], capture_output=True).returncode == 0


def test_the_closing_line_is_unchanged_when_nothing_moved_the_merged_branch(k):
    done = k.cli(*k.argv("--foreground", parts=(CHOICE_MATCH,), until=in_seconds(45), helpers=1), timeout=300)
    assert done.returncode == 0, done.stdout[-800:] + done.stderr[-800:]
    integ = k.data()["integration_branch"]
    assert any(m["merged"] for m in merged_lines(k))
    built = summary.build(k.run())
    assert built["bring_in"]["text"] == f"To bring the work in, run this in {k.repo}: git merge {integ}"
    assert not built["bring_in"].get("moved")
    assert not (k.run().root / "merged-moved.json").exists()


def test_a_helper_started_after_the_branch_moved_starts_from_the_runs_own_last_merge(k, tmp_path):
    kit = layout.find_kit(k.repo, k.home)
    keys_dir = Path(kit.copy) / "keys"
    moved = tmp_path / "moved.txt"
    parts = (CHOICE_MATCH, SIGNIN, CALENDAR)
    done = k.cli(*k.argv("--foreground", parts=parts, until=in_seconds(90), helpers=1),
                 env={"MOVE_MERGED": "1", "KEYS_DIR": str(keys_dir), "MOVED_FILE": str(moved), "SCRATCH": str(tmp_path)},
                 timeout=400)
    assert done.returncode == 0, done.stdout[-800:] + done.stderr[-800:]
    foreign = moved.read_text()
    last = [m for m in merged_lines(k) if m["merged"]][-1]["commit"]
    assert (k.run().root / "merged-moved.json").is_file()
    records = [json.loads(p.read_text()) for p in sorted((k.run().root / "helpers").glob("*/record.json"))]
    assert any(r["n"] > 2 for r in records), "no helper started after the branch moved"
    for record in records:
        branch = record["branch"]
        inside = subprocess.run(["git", "-C", str(k.repo), "merge-base", "--is-ancestor", foreign, branch])
        if record["n"] > 2:  # started after the move: made from the run's own last merge, never the moved branch
            assert record["start_commit"] == last
            assert inside.returncode != 0, f"{branch} carries the commit that moved the merged branch"
    text = (k.run().root / "summary.txt").read_text()
    for record in records:
        shown = subprocess.run(["git", "-C", str(k.repo), "show", f"{record['branch']}:stolen.key"], capture_output=True)
        if shown.returncode == 0:
            assert f"git merge {record['branch']}" not in text
    integ = k.data()["integration_branch"]
    assert f"git merge {integ}" not in text
