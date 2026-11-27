import copy as cp
import json

import pytest

from gatekeeper import keys
from gatekeeper.records import (
    RecordError, canonical, clash_entry, clash_update_entry, entry_line, is_settlement,
    make_record, own_entry, parse_entry, parse_record, read_entries, received_entry,
    refused_entry, saw, stale_entry, superseded_entry, verify_record,
)

AT = "2026-11-26T12:00:00Z"
ACTION = {"action": "edit_field", "item_id": "task-1a2b3c4d", "field": "title",
          "value": "Use email login", "last_seen": "Old"}


@pytest.fixture(scope="module")
def pair():
    return keys.generate_keypair()


@pytest.fixture
def rec(pair):
    return make_record(1, "laptop-copy", "cloud-helper", AT, ACTION, pair[0])


VERDICT = {"step": "slip", "headline": "no", "reason": "not allowed",
           "missing": ["edit Task (title)"], "slip_version": 2}


def test_round_trip(rec, pair):
    assert verify_record(rec, pair[1])
    assert parse_record(rec) is rec


@pytest.mark.parametrize("change", [
    lambda r: r.update(seq=2),
    lambda r: r.update(copy="other-copy"),
    lambda r: r.update(helper="other-helper"),
    lambda r: r.update(at="2026-11-26T12:00:01Z"),
    lambda r: r["action"].update(value="x"),
    lambda r: r["action"].update(last_seen=None),
    lambda r: r["action"].update(extra=1),
    lambda r: r.update(sig=keys.sign(keys.generate_keypair()[0], b"x")),
    lambda r: r.update(sig="not base64!!"),
    lambda r: r.update(sig=None),
])
def test_any_change_fails(rec, pair, change):
    bad = cp.deepcopy(rec)
    change(bad)
    assert verify_record(bad, pair[1]) is False


def test_other_key_and_junk(rec):
    assert verify_record(rec, keys.generate_keypair()[1]) is False
    assert verify_record("nope", keys.generate_keypair()[1]) is False
    assert verify_record({}, keys.generate_keypair()[1]) is False


@pytest.mark.parametrize("change", [
    lambda r: r.pop("sig"),
    lambda r: r.update(extra=1),
    lambda r: r.update(seq=0),
    lambda r: r.update(seq=True),
    lambda r: r.update(seq="1"),
    lambda r: r.update(copy="Bad Name"),
    lambda r: r.update(helper="x\n"),
    lambda r: r.update(helper=5),
    lambda r: r.update(at="2026-11-26 12:00:00"),
    lambda r: r.update(at="2026-11-26T12:00:00Z\n"),
    lambda r: r.update(action={"action": "nope"}),
    lambda r: r.update(action="x"),
    lambda r: r.update(sig=7),
])
def test_parse_record_rejects(rec, change):
    bad = cp.deepcopy(rec)
    change(bad)
    with pytest.raises(RecordError):
        parse_record(bad)


def test_parse_record_rejects_non_dict():
    with pytest.raises(RecordError):
        parse_record([])


def test_canonical():
    assert canonical({"b": 1, "a": {"d": 1, "c": 2}}) == canonical({"a": {"c": 2, "d": 1}, "b": 1})
    assert canonical({"a": "é☃"}) == '{"a":"é☃"}'.encode("utf-8")
    with pytest.raises(ValueError):
        canonical({"a": float("nan")})
    with pytest.raises(ValueError):
        canonical({"a": float("inf")})


def test_non_ascii_signs(pair):
    r = make_record(1, "a", "b", AT, {**ACTION, "value": "café ☃"}, pair[0])
    assert verify_record(r, pair[1])


def entries(rec):
    return [
        own_entry(1, rec),
        received_entry(2, AT, rec),
        refused_entry(3, AT, rec, VERDICT),
        refused_entry(4, AT, rec, {**VERDICT, "step": "invalid", "slip_version": None}),
        stale_entry(5, AT, rec, None),
        stale_entry(6, AT, rec, "now"),
    ]


def test_entries_round_trip(rec):
    for e in entries(rec):
        line = entry_line(e)
        assert line.endswith("\n") and line.count("\n") == 1
        assert parse_entry(line) == e


@pytest.mark.parametrize("make", [
    lambda e, line: line[:-1],
    lambda e, line: "not json\n",
    lambda e, line: "[]\n",
    lambda e, line: json.dumps({**e, "kind": "mystery"}) + "\n",
    lambda e, line: json.dumps({**e, "extra": 1}) + "\n",
    lambda e, line: json.dumps({**e, "n": 0}) + "\n",
    lambda e, line: json.dumps({**e, "n": True}) + "\n",
    lambda e, line: json.dumps({**e, "record": {"seq": 1}}) + "\n",
    lambda e, line: '{"n":NaN}\n',
])
def test_parse_entry_rejects(rec, make):
    e = own_entry(1, rec)
    with pytest.raises(RecordError):
        parse_entry(make(e, entry_line(e)))


def test_parse_entry_rejects_by_kind(rec):
    with pytest.raises(RecordError):  # own must not carry "at"
        parse_entry(json.dumps({**own_entry(1, rec), "at": AT}) + "\n")
    with pytest.raises(RecordError):  # received lacks at
        parse_entry(json.dumps(own_entry(1, rec) | {"kind": "received"}) + "\n")
    with pytest.raises(RecordError):
        parse_entry(entry_line(received_entry(1, "yesterday", rec)))
    with pytest.raises(RecordError):
        parse_entry(entry_line(stale_entry(1, AT, rec, [1])))


@pytest.mark.parametrize("verdict", [
    {**VERDICT, "step": "other"},
    {**VERDICT, "extra": 1},
    {**VERDICT, "missing": "x"},
    {**VERDICT, "missing": [1]},
    {**VERDICT, "slip_version": True},
    {**VERDICT, "headline": 3},
    {k: v for k, v in VERDICT.items() if k != "reason"},
])
def test_bad_verdict(rec, verdict):
    with pytest.raises(RecordError):
        parse_entry(entry_line(refused_entry(1, AT, rec, verdict)))


def test_read_entries(tmp_path, rec):
    p = tmp_path / "changes.jsonl"
    assert read_entries(p) == []
    es = entries(rec)
    p.write_text("".join(entry_line(e) for e in es), encoding="utf-8")
    assert read_entries(p) == es


def test_read_entries_gap_names_line(tmp_path, rec):
    p = tmp_path / "changes.jsonl"
    p.write_text(entry_line(own_entry(1, rec)) + entry_line(own_entry(3, rec)), encoding="utf-8")
    with pytest.raises(RecordError, match="line 2"):
        read_entries(p)


def test_read_entries_bad_and_unfinished(tmp_path, rec):
    p = tmp_path / "changes.jsonl"
    p.write_text(entry_line(own_entry(1, rec)) + "junk\n", encoding="utf-8")
    with pytest.raises(RecordError, match="line 2"):
        read_entries(p)
    p.write_text(entry_line(own_entry(1, rec))[:-1], encoding="utf-8")
    with pytest.raises(RecordError, match="line 1.*unfinished"):
        read_entries(p)


# ---- settlement records and clash entries ------------------------------------

SETTLE = {"action": "settle_clash", "clash_id": "clash-0123456789abcdef", "item_id": "task-12",
          "field": "status", "value": "done", "winner_copy": "cloud", "winner_seq": 5,
          "loser_copy": "laptop", "loser_seq": 16, "loser_value": "doing",
          "base": [["laptop", 2]]}
CLASH_ID = "clash-0123456789abcdef"
BASE = [["laptop", 2]]


@pytest.fixture
def settle_rec(pair):
    return make_record(3, "cloud", "owner", AT, SETTLE, pair[0])


def test_settlement_round_trip(settle_rec, pair):
    assert parse_record(settle_rec) is settle_rec
    assert is_settlement(settle_rec)
    assert verify_record(settle_rec, pair[1])
    assert not verify_record(settle_rec, keys.generate_keypair()[1])


@pytest.mark.parametrize("change", [
    lambda r: r.update(seq=4),
    lambda r: r.update(copy="laptop"),
    lambda r: r["action"].update(value="doing"),
    lambda r: r["action"].update(winner_seq=6),
    lambda r: r["action"].update(clash_id="clash-ffffffffffffffff"),
])
def test_edited_settlement_fails_verification(settle_rec, pair, change):
    r = cp.deepcopy(settle_rec)
    change(r)
    assert not verify_record(r, pair[1])


def test_ordinary_record_is_not_a_settlement(rec):
    assert not is_settlement(rec)
    assert not is_settlement({}) and not is_settlement(None) and not is_settlement("x")


def test_only_owner_settles(pair):
    helper = make_record(1, "cloud", "cloud-helper", AT, SETTLE, pair[0])
    with pytest.raises(RecordError, match="only the owner"):
        parse_record(helper)


def test_owner_may_only_settle(pair):
    for action in (ACTION, {"action": "remove_item", "item_id": "task-1"}, "settle_clash", None):
        r = make_record(1, "cloud", "owner", AT, action, pair[0])
        with pytest.raises(RecordError):
            parse_record(r)


@pytest.mark.parametrize("change", [
    lambda a: a.pop("value"),
    lambda a: a.update(extra=1),
    lambda a: a.update(clash_id="Clash 1"),
    lambda a: a.update(clash_id=5),
    lambda a: a.update(item_id="Task 12"),
    lambda a: a.update(field="not a field"),
    lambda a: a.update(winner_copy="Cloud"),
    lambda a: a.update(winner_seq=0),
    lambda a: a.update(loser_seq=0),
    lambda a: a.update(loser_copy="Laptop"),
    lambda a: a.update(loser_copy="cloud"),
    lambda a: a.update(base=[["Laptop", 2]]),
    lambda a: a.update(base=[["laptop", 0]]),
    lambda a: a.update(base=[["laptop", 2], ["cloud", 1]]),
    lambda a: a.update(base={"copy": "laptop", "seq": 2}),
    lambda a: a.pop("base"),
    lambda a: a.update(loser_value=None),
    lambda a: a.pop("loser_value"),
    lambda a: a.update(winner_seq=True),
    lambda a: a.update(winner_seq="5"),
    lambda a: a.update(value=None),
    lambda a: a.update(value=["x"]),
    lambda a: a.update(value="x" * 2001),
])
def test_bad_settlement_shapes_rejected(pair, change):
    action = dict(SETTLE)
    change(action)
    r = make_record(1, "cloud", "owner", AT, action, pair[0])
    with pytest.raises(RecordError):
        parse_record(r)


def test_settlement_value_may_be_any_value(pair):
    for v in ("done", 3, 2.5, True, False, ""):
        parse_record(make_record(1, "cloud", "owner", AT, {**SETTLE, "value": v}, pair[0]))


def test_clash_entry_round_trip(settle_rec, rec):
    e = clash_entry(1, AT, rec, CLASH_ID, BASE)
    assert e == {"n": 1, "kind": "clash", "at": AT, "record": rec, "clash_id": CLASH_ID,
                 "base": BASE}
    assert parse_entry(entry_line(e)) == e
    for e in (clash_update_entry(1, AT, rec, CLASH_ID), superseded_entry(1, AT, rec, CLASH_ID)):
        assert parse_entry(entry_line(e)) == e


def test_clash_entries_read_back_from_a_file(tmp_path, rec):
    path = tmp_path / "changes.jsonl"
    entries = [own_entry(1, rec), clash_entry(2, AT, rec, CLASH_ID, BASE),
               clash_update_entry(3, AT, rec, CLASH_ID), superseded_entry(4, AT, rec, CLASH_ID)]
    path.write_text("".join(entry_line(e) for e in entries))
    assert read_entries(path) == entries


@pytest.mark.parametrize("base", [
    None, {}, {"copy": "laptop", "seq": 2}, [["laptop"]], [["Laptop", 2]], [["laptop", 0]],
    [["laptop", True]], [["laptop", "2"]], [["laptop", 2], ["cloud", 1]],
    [["laptop", 2], ["laptop", 3]], ["laptop"],
])
def test_bad_base_rejected(rec, base):
    with pytest.raises(RecordError):
        parse_entry(entry_line({"n": 1, "kind": "clash", "at": AT, "record": rec,
                                "clash_id": CLASH_ID, "base": base}))


def test_clash_entry_needs_exactly_its_keys(rec):
    good = clash_entry(1, AT, rec, CLASH_ID, BASE)
    local = {"copy": "laptop", "seq": 16, "helper": "laptop-helper", "value": "doing"}
    for bad in ({k: v for k, v in good.items() if k != "at"}, {**good, "current_value": "x"},
                {k: v for k, v in good.items() if k != "base"}, {**good, "at": "yesterday"},
                {**good, "local": local}, {**good, "clash_id": "Clash 1"},
                {**clash_update_entry(1, AT, rec, CLASH_ID), "base": BASE},
                {**superseded_entry(1, AT, rec, CLASH_ID), "local": local}):
        with pytest.raises(RecordError):
            parse_entry(entry_line(bad))


def test_clash_entries_may_not_carry_a_settlement_record(settle_rec, rec):
    for make in (lambda r: clash_entry(1, AT, r, CLASH_ID, BASE),
                 lambda r: clash_update_entry(1, AT, r, CLASH_ID),
                 lambda r: superseded_entry(1, AT, r, CLASH_ID)):
        with pytest.raises(RecordError, match="edit_field"):
            parse_entry(entry_line(make(settle_rec)))
        add = dict(rec, action={"action": "remove_item", "item_id": "task-1a2b3c4d"})
        with pytest.raises(RecordError, match="edit_field"):
            parse_entry(entry_line(make(add)))


# ---- seen ---------------------------------------------------------------------

def test_a_record_signs_what_it_had_seen(pair):
    r = make_record(4, "cloud", "cloud-helper", AT, ACTION, pair[0], {"laptop": 7})
    assert r["seen"] == {"laptop": 7} and verify_record(r, pair[1]) and parse_record(r) is r
    assert make_record(1, "cloud", "cloud-helper", AT, ACTION, pair[0])["seen"] == {}
    for change in (lambda x: x["seen"].update(laptop=6), lambda x: x["seen"].update(mars=1),
                   lambda x: x.update(seen={})):
        bad = cp.deepcopy(r)
        change(bad)
        assert not verify_record(bad, pair[1])


@pytest.mark.parametrize("seen", [
    None, [], [["laptop", 1]], {"cloud": 1}, {"Laptop": 1}, {"laptop": 0}, {"laptop": True},
    {"laptop": "3"}, {"laptop": 1.5}, {"laptop": None}, {"": 1},
])
def test_a_bad_seen_is_rejected(pair, seen):
    r = make_record(1, "cloud", "cloud-helper", AT, ACTION, pair[0])
    r["seen"] = seen
    with pytest.raises(RecordError):
        parse_record(r)


def test_a_record_without_seen_is_rejected(rec):
    r = {k: v for k, v in rec.items() if k != "seen"}
    with pytest.raises(RecordError, match="seen"):
        parse_record(r)


def test_saw():
    a = {"copy": "cloud", "seq": 5, "seen": {"laptop": 3}}
    assert saw(a, {"copy": "cloud", "seq": 4}) and not saw(a, {"copy": "cloud", "seq": 5})
    assert saw(a, {"copy": "laptop", "seq": 3}) and not saw(a, {"copy": "laptop", "seq": 4})
    assert not saw(a, {"copy": "third", "seq": 1})
