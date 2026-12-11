"""checks/crossplatform_records.py on one machine: two copies named linux and windows sign records, a fresh copy replays them
twice (two separate folders), and both runs end with the same digest. In CI the Linux and the Windows machine each run one side."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "checks" / "crossplatform_records.py"


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("crossplatform_records", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_both(check, tmp_path):
    out = {}
    for side in check.SIDES:
        out[side] = tmp_path / f"out-{side}"
        assert check.make(side, tmp_path / f"work-{side}", out[side]) == 5
    return out


def test_two_replays_of_both_sides_end_with_the_same_digest(check, tmp_path):
    out = make_both(check, tmp_path)
    first = check.replay(tmp_path / "replay-1", [out["linux"], out["windows"]])
    second = check.replay(tmp_path / "replay-2", [out["windows"], out["linux"]])
    assert first == second and first.startswith("DIGEST ") and "items=" in first and "records=10" in first
    print(first)


def test_recorded_paths_are_forward_slash_subfolder_paths(check, tmp_path):
    out = make_both(check, tmp_path)
    paths = []
    for side, folder in out.items():
        for line in (folder / f"{side}.jsonl").read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            text = json.dumps(record)
            if "src/" in text or "docs/" in text:
                paths.append(text)
    assert paths and not any("\\\\" in t for t in paths)
    assert any("src/linux/auth/login.py" in t for t in paths) and any("docs/windows/notes/deep/plan.md" in t for t in paths)
    assert check.backslashed_paths(out["linux"]) == [] and check.backslashed_paths(out["windows"]) == []


def test_a_backslash_in_a_recorded_path_stops_the_replay(check, tmp_path):
    out = make_both(check, tmp_path)
    file = out["linux"] / "linux.jsonl"
    lines = file.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[1])
    record["path"] = "src\\linux\\auth"
    file.write_text("\n".join([lines[0], json.dumps(record)] + lines[2:]) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        check.replay(tmp_path / "replay-bad", [out["linux"], out["windows"]])
