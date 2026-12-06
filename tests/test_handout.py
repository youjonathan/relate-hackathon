import itertools

import pytest

from gatekeeper.handout import assign


def L(room="room", left=None, holds=(), lent=False):
    return {"room": room, "left": left, "holds": list(holds), "lent": lent}


def parts(ans):
    return {k: v["part"] for k, v in ans.items()}


def test_room_before_unknown_and_near_never_takes():
    ans = assign(["p1", "p2", "p3"], {"a": L("unknown", 99), "b": L("near", 100), "c": L("room", 1)})
    assert parts(ans) == {"a": "p2", "b": None, "c": "p1"}
    assert ans["b"]["why"] == "This laptop is near its limit, so it takes nothing new."


def test_larger_left_first_missing_last_then_name():
    ans = assign(["p1", "p2", "p3", "p4"],
                 {"d": L(left=None), "c": L(left=10), "b": L(left=10), "a": L(left=70)})
    assert parts(ans) == {"a": "p1", "b": "p2", "c": "p3", "d": "p4"}


def test_name_order_when_no_left():
    ans = assign(["p1", "p2"], {"z": L(), "y": L()})
    assert parts(ans) == {"y": "p1", "z": "p2"}


def test_zero_left_beats_missing():
    ans = assign(["p1", "p2"], {"a": L(left=None), "b": L(left=0)})
    assert parts(ans) == {"b": "p1", "a": "p2"}


def test_one_part_per_laptop_more_parts_than_laptops():
    ans = assign(["p1", "p2", "p3"], {"a": L()})
    assert parts(ans) == {"a": "p1"}


def test_more_laptops_than_parts():
    ans = assign(["p1"], {"a": L(), "b": L()})
    assert parts(ans) == {"a": "p1", "b": None}
    assert ans["b"]["why"] == "Every open part is taken by a laptop ahead of this one."


def test_held_parts_never_handed_out():
    ans = assign(["p1", "p2"], {"a": L(holds=["p1"]), "b": L("near", holds=[])})
    assert parts(ans) == {"a": "p2", "b": None}
    ans = assign(["p1"], {"a": L(holds=["p1"])})
    assert ans["a"] == {"part": None, "why": "No part of the plan is open."}


def test_no_parts_and_no_laptops():
    assert assign([], {"a": L(), "b": L("near")}) == {
        "a": {"part": None, "why": "No part of the plan is open."},
        "b": {"part": None, "why": "This laptop is near its limit, so it takes nothing new."}}
    assert assign(["p1"], {}) == {}


def test_why_lines_and_names():
    ans = assign(["p1", "p2"], {"a": L(left=5), "b": L("unknown")}, {"p1": "Shift sign-up"})
    assert ans["a"]["why"] == "Shift sign-up is the next open part in the plan, and this laptop has room."
    assert ans["b"]["why"] == ("p2 is the next open part in the plan, and this laptop's room is "
                               "not known, so it still takes work.")


def test_lent_changes_nothing():
    a = assign(["p1", "p2"], {"a": L(lent=True), "b": L(lent=False)})
    b = assign(["p1", "p2"], {"a": L(lent=False), "b": L(lent=True)})
    assert parts(a) == parts(b)


def test_same_whatever_order_laptops_built_in():
    base = {"a": L(left=3), "b": L("unknown"), "c": L(left=3), "d": L("near"), "e": L(left=50)}
    want = assign(["p1", "p2", "p3", "p4"], base)
    for order in itertools.permutations(base):
        got = assign(["p1", "p2", "p3", "p4"], {k: base[k] for k in order})
        assert got == want and list(got) == list(want)


@pytest.mark.parametrize("args", [
    (["p1"], {"a": L("full")}),
    (["p1"], {"a": {"left": 5}}),
    (["p1"], {"a": L(left=101)}),
    (["p1"], {"a": L(left=-1)}),
    (["p1"], {"a": L(left="5")}),
    (["p1"], {"a": L(left=True)}),
    (["p1"], {"a": L(left=float("nan"))}),
    ([1], {"a": L()}),
    (["p1", "p1"], {"a": L()}),
    (["p1"], {"a": L(holds=[3])}),
])
def test_bad_input_raises(args):
    with pytest.raises(ValueError) as e:
        assign(*args)
    assert "\n" not in str(e.value)


def test_bad_names_raises():
    with pytest.raises(ValueError):
        assign(["p1"], {"a": L()}, {"p1": 3})
