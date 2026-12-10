"""The two-machine proof with no shared folder (`checks/share_default_two_machines.py`, docs/sync.md "Git mode is the
default"): the owner's `start` with no `--share`, a teammate's invite found on the repo's records branches, the join, and a
record each way, all through a local bare git repository. The steps are the check's; this runs them as a test."""

import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "checks"))

import share_default_two_machines as check  # noqa: E402


def test_two_machines_share_through_the_projects_git_remote_with_no_shared_folder(capsys):
    lines = []

    def out(line):
        lines.append(line)
        print(line, file=sys.stderr)

    try:
        check.run(out=out)
    finally:   # pytest's warnings summary shows the step lines even when the test passes (the Modal run saves them)
        warnings.warn("share-default two machines, one line per step:\n" + "\n".join(lines), UserWarning)
    assert lines and all(x.startswith("PASS") for x in lines), lines
