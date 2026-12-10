"""checks/modal_tests.py: the split into parts and the estimate, with a stand-in `modal` (no network, no Modal)."""

import importlib.util
import sys
from pathlib import Path
from unittest import mock

import pytest

REPO = Path(__file__).resolve().parent.parent

_fake = mock.MagicMock()
_fake.is_local.return_value = False   # no staging folder, no git call at import
_real = sys.modules.get("modal")
sys.modules["modal"] = _fake
try:
    spec = importlib.util.spec_from_file_location("modal_tests", REPO / "checks" / "modal_tests.py")
    mt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mt)
finally:
    if _real is None:
        del sys.modules["modal"]
    else:
        sys.modules["modal"] = _real


def _files(n):
    return [f"tests/test_{i:03d}.py" for i in range(n)]


def test_the_parts_are_sized_at_60_and_the_run_cap_is_100():
    assert mt.PART_SPLIT_CPU_MINUTES == 60
    assert mt.BUDGET_CPU_MINUTES == 100
    assert mt.CONTAINERS == 4


def test_check_split_proves_every_file_runs_exactly_once():
    files = _files(9)
    plan = mt.split(files, {f: 5.0 for f in files}, 4)
    assert "union equals the part's 9 files, no duplicates" in mt.check_split(files, plan)
    with pytest.raises(ValueError):
        mt.check_split(files, [(0, files[:5]), (0, files[4:])])   # a duplicate
    with pytest.raises(ValueError):
        mt.check_split(files, [(0, files[:8])])   # a missing file


def test_the_same_files_and_timings_always_give_the_same_container_split():
    files = _files(20)
    timings = {f: float(i % 7 + 1) for i, f in enumerate(files)}
    assert mt.split(files, timings, 4) == mt.split(list(reversed(sorted(files))), timings, 4)


def test_estimate_is_containers_times_cpus_times_slowest_plus_setup():
    plan = [(300.0, ["a"]), (200.0, ["b"])]
    assert mt.estimate_cpu_minutes(plan) == 2 * mt.CPUS * (300 + mt.SETUP_GUESS_SECONDS) / 60


def test_split_balances_by_seconds_and_keeps_every_file_once():
    timings = {"a": 100, "b": 90, "c": 50, "d": 40}
    plan = mt.split(["a", "b", "c", "d"], timings, 2)
    assert sorted(f for _, fs in plan for f in fs) == ["a", "b", "c", "d"]
    assert sorted(w for w, _ in plan) == [140.0, 140.0]


def test_best_groups_picks_the_lowest_estimate_and_groups_fixes_the_count():
    files = _files(8)
    timings = {f: 60.0 for f in files}
    plan, estimate = mt.best_groups(files, timings)
    assert len(plan) == 1 and estimate == 2 * (480 + mt.SETUP_GUESS_SECONDS) / 60
    plan, estimate = mt.best_groups(files, timings, groups=4)
    assert len(plan) == 4 and estimate == 4 * 2 * (120 + mt.SETUP_GUESS_SECONDS) / 60


def test_a_small_set_is_one_part():
    files = _files(10)
    parts = mt.split_parts(files, {f: 10.0 for f in files})
    assert len(parts) == 1 and parts[0][0] <= 60


def test_a_big_set_is_the_fewest_parts_each_at_or_under_the_budget():
    files = _files(96)
    timings = {f: 40.0 for f in files}   # 3840 s in all: one part is 2 x (3840 + 90) / 60 = 131 CPU-minutes
    parts = mt.split_parts(files, timings)
    assert len(parts) == 3
    assert all(e <= 60 for e, _ in parts)
    assert len(mt.split_parts(files, timings, budget=130)) == 2   # one part is over 130 (about 131): fewest is two
    covered = sorted(f for _, plan in parts for _, fs in plan for f in fs)
    assert covered == files


def test_the_split_is_deterministic():
    files = _files(96)
    timings = {f: 20.0 + (i * 7) % 31 for i, f in enumerate(files)}
    one = mt.split_parts(files, timings)
    assert one == mt.split_parts(files, timings)
    covered = sorted(f for _, plan in one for _, fs in plan for f in fs)
    assert covered == files   # `--part 1` and `--part 2` together cover every file once


def test_a_file_that_cannot_fit_alone_stops_with_the_reason():
    files = _files(5)
    timings = {f: 10.0 for f in files} | {files[2]: 3600.0}
    with pytest.raises(ValueError, match="single test file"):
        mt.split_parts(files, timings)


def test_unknown_files_get_the_average_of_the_known_ones():
    plan = mt.split(["a", "b", "new"], {"a": 100, "b": 100}, 1)
    assert plan == [(300.0, ["a", "b", "new"])]
