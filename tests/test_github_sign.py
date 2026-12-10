"""A person who signs with a GitHub-registered key: the record, the check on the laptop and on
arrival, replay and rebuild, a team of both kinds, the tampered gatekeeper, and the always-on
operations (docs/github-signin.md).

Every key is an ordinary Ed25519 key in memory; nothing here calls GitHub."""

import json
from pathlib import Path

import pytest

from gatekeeper import actions, githubkeys, keys, passkeys
from gatekeeper.actions import InvalidAction
from gatekeeper.copy import Copy, install_slip
from gatekeeper.demo import build_steps
from gatekeeper.gatekeeper import Gatekeeper, GatekeeperError
from gatekeeper.records import canonical, make_record
from gatekeeper.store import refusal_id_for, same_snapshot
from gatekeeper.sync import sync
from gatekeeper.tampered import TamperedGatekeeper
from test_always_on import ups, wait_for  # noqa: F401  (ups is a fixture)
from test_changes import JONATHAN, first, kinds_in, memory_only, refusal_of, second, snap
from test_github_slips import ANN, GWorld, ann_first, switch_slip
from test_githubkeys import new_ssh_key, no_real_gh  # noqa: F401  (a fixture)

ASSERTION = {"authenticator_data": "a", "client_data_json": "b", "signature": "c"}


@pytest.fixture
def gworld(tmp_path):
    w = GWorld(tmp_path)
    yield w
    w.close_all()


def sig_of(private, statement: str) -> str:
    return passkeys.b64u_encode(private.sign(githubkeys.signed_bytes(statement)))


# ---- the record ------------------------------------------------------------------------------

GOOD_SIG = passkeys.b64u_encode(bytes(range(64)))
PASSKEY_FORM = {"action": "change_of_mind", "statement": "s", "assertion": ASSERTION,
                "credential": "AAAA"}
GITHUB_FORM = {"action": "change_of_mind", "statement": "s", "github_sig": GOOD_SIG}


@pytest.mark.parametrize("name", ["change_of_mind", "person_statement"])
def test_both_forms_of_a_record_round_trip(name):
    for d in (dict(PASSKEY_FORM, action=name), dict(GITHUB_FORM, action=name)):
        action = actions.from_dict(d)
        assert actions.to_dict(action) == d
        assert actions.from_dict(actions.to_dict(action)) == action
        assert (action.github_sig is not None) == ("github_sig" in d)
    github = actions.from_dict(dict(GITHUB_FORM, action=name))
    assert (github.assertion, github.credential) == (None, None)
    passkey = actions.from_dict(dict(PASSKEY_FORM, action=name))
    assert passkey.github_sig is None


@pytest.mark.parametrize("bad", [
    dict(GITHUB_FORM, assertion=ASSERTION),  # both forms
    dict(GITHUB_FORM, credential="AAAA"),
    dict(PASSKEY_FORM, github_sig=GOOD_SIG),
    {"action": "change_of_mind", "statement": "s"},  # neither
    {"action": "change_of_mind", "statement": "s", "assertion": ASSERTION},  # half a pair
    {"action": "change_of_mind", "statement": "s", "credential": "AAAA"},
    dict(GITHUB_FORM, more="x"),
    dict(GITHUB_FORM, github_sig=GOOD_SIG + "="),  # padded: a second spelling
    dict(GITHUB_FORM, github_sig=GOOD_SIG.replace("-", "+").replace("_", "/")),
    dict(GITHUB_FORM, github_sig=passkeys.b64u_encode(bytes(63))),
    dict(GITHUB_FORM, github_sig=passkeys.b64u_encode(bytes(65))),
    dict(GITHUB_FORM, github_sig=GOOD_SIG[:-1] + ("B" if GOOD_SIG[-1] != "B" else "C")),
    dict(GITHUB_FORM, github_sig=""),
    dict(GITHUB_FORM, github_sig=7),
    dict(GITHUB_FORM, github_sig=None),
    dict(GITHUB_FORM, statement=3),
])
def test_a_record_that_is_not_exactly_one_whole_form_is_refused(bad):
    with pytest.raises(InvalidAction):
        actions.from_dict(bad)


def test_a_signature_with_stray_bits_is_a_second_spelling_and_refused():
    raw = bytes(range(64))
    # the last base64url character of 64 bytes carries 4 spare bits: a nonzero spare is another
    # text for the same bytes
    alt = passkeys.b64u_encode(raw)[:-1] + "B"
    with pytest.raises(InvalidAction):
        actions.from_dict(dict(GITHUB_FORM, github_sig=alt))


# ---- on the laptop ----------------------------------------------------------------------------

def test_a_github_signed_change_is_accepted_and_written(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    text = ann_first()
    out = w.gsubmit(laptop, text)
    assert out.outcome == "accepted", out
    assert kinds_in(laptop, "Version") == ["version-laptop-a1"]
    assert len(kinds_in(laptop, "Person")) == 1  # Ann, added once
    record = laptop.own_records()[0]
    assert record["helper"] == ANN and set(record["action"]) == {"action", "statement",
                                                                  "github_sig"}
    assert record["action"]["github_sig"] == w.gsign(text)


def test_a_github_signed_demo_statement_is_accepted(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    assert w.gsubmit(laptop, ann_first()).outcome == "accepted"
    steps = build_steps(ANN, "laptop", "demo-laptop-a1", "idea-laptop-a",
                        [("demostep-laptop-a1", ["choice-laptop-aone"], "Open it")], "", "")
    out = laptop.submit_person_statement(ANN, steps, github_sig=w.gsign(steps))
    assert out.outcome == "accepted", out
    other = build_steps(ANN, "laptop", "demo-laptop-a2", "idea-laptop-a",
                        [("demostep-laptop-a2", ["choice-laptop-aone"], "Again")], "", "")
    bad = laptop.submit_person_statement(ANN, other, github_sig=w.gsign(steps))
    assert bad.outcome == "refused" and "GitHub signature does not match" in bad.headline


def test_a_wrong_key_a_wrong_statement_and_a_bare_signature_are_refused(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    text = ann_first()
    stranger, _ = new_ssh_key()
    other_text = ann_first(version="version-laptop-a9")
    for sig in (sig_of(stranger, text),  # another person's key
                w.gsign(other_text),  # a signature over another statement
                passkeys.b64u_encode(w.ann_key.sign(text.encode())),  # no domain prefix
                passkeys.b64u_encode(w.ann_key.sign(b"relate-statement-v1" + text.encode()))):
        out = w.gsubmit(laptop, text, github_sig=sig)
        assert out.outcome == "refused", out
        assert out.headline == "the GitHub signature does not match this change"
        assert "passkey" not in out.headline + out.reason
    assert kinds_in(laptop, "Version") == [] and laptop.own_records() == []


def test_a_missing_or_doubled_form_is_refused(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    text = ann_first()
    neither = laptop.submit(ANN, {"action": "change_of_mind", "statement": text})
    both = laptop.submit(ANN, {"action": "change_of_mind", "statement": text,
                               "github_sig": w.gsign(text), "assertion": ASSERTION,
                               "credential": "AAAA"})
    half = laptop.submit(ANN, {"action": "change_of_mind", "statement": text,
                               "github_sig": w.gsign(text), "credential": "AAAA"})
    python_both = laptop.submit_change(ANN, text, ASSERTION, "AAAA", github_sig=w.gsign(text))
    for out in (neither, both, half, python_both):
        assert out.outcome == "invalid", out
    assert kinds_in(laptop, "Version") == []


def test_the_slip_decides_the_form_not_the_record(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    text = ann_first()
    # Ann is a GitHub person: a passkey change in her name is refused, and says GitHub
    out = laptop.submit_change(ANN, text, w.sign(text), w.credential())
    assert out.outcome == "refused" and out.headline == "this person signs with GitHub"
    assert "passkey" not in out.headline + out.reason
    # Jonathan is a passkey person: a GitHub signature in her name is refused, and says passkey
    mtext = first()
    out = laptop.submit_change(JONATHAN, mtext, github_sig=sig_of(w.ann_key, mtext))
    assert out.outcome == "refused" and out.headline == "this person signs with a passkey"
    assert "GitHub" in out.reason  # it names the form that was sent
    # a helper's slip holds neither
    out = laptop.submit_change("laptop-helper", mtext, github_sig=sig_of(w.ann_key, mtext))
    assert out.outcome == "refused" and "helper" in out.headline
    assert kinds_in(laptop, "Version") == []


def test_a_change_ann_signs_for_another_person_or_copy_is_refused(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    for text in (first(person=JONATHAN, version="version-laptop-a1", idea="idea-laptop-a"),
                 first(person=ANN, copy="cloud", version="version-cloud-a1",
                       idea="idea-cloud-a", adds=[("choice-cloud-x", "version-cloud-a1", "X")])):
        out = w.gsubmit(laptop, text)
        assert out.outcome in ("invalid", "refused"), out
    assert kinds_in(laptop, "Version") == []


# ---- arrival from another copy ------------------------------------------------------------------

def test_a_github_signed_change_reaches_the_other_copy_and_the_graphs_match(gworld):
    w = gworld
    laptop, cloud = w.open(w.laptop), w.open(w.cloud)
    assert w.gsubmit(laptop, ann_first()).outcome == "accepted"
    sync(laptop, w.shared)
    arrivals = sync(cloud, w.shared)
    assert [a.outcome for a in arrivals] == ["received"], arrivals
    assert same_snapshot(snap(laptop), snap(cloud)) and cloud.positions() == {"laptop": 1}


def test_a_bad_github_signature_on_arrival_is_refused_logged_and_the_position_moves_on(gworld):
    w = gworld
    cloud = w.open(w.cloud)
    text = ann_first()
    stranger, _ = new_ssh_key()
    bad = cloud.receive(w.gforge(1, text, github_sig=sig_of(stranger, text)))
    assert bad.outcome == "refused", bad
    why = refusal_of(cloud, bad)
    assert why["headline"] == "the GitHub signature does not match this change"
    assert refusal_id_for("laptop", 1) in kinds_in(cloud, "Refusal")
    assert cloud.positions() == {"laptop": 1}  # the read position moved on
    assert kinds_in(cloud, "Version") == []
    good = cloud.receive(w.gforge(2, text))  # the next record is read and taken in
    assert good.outcome == "received", good
    assert kinds_in(cloud, "Version") == ["version-laptop-a1"]


def test_a_tampered_laptop_signs_without_the_check_and_the_other_copy_refuses_through_sync(gworld):
    w = gworld
    laptop = w.open(w.laptop, TamperedGatekeeper)
    cloud = w.open(w.cloud)
    text = ann_first()
    stranger, _ = new_ssh_key()
    out = w.gsubmit(laptop, text, github_sig=sig_of(stranger, text))  # the person check is skipped
    assert out.outcome == "accepted", out
    assert kinds_in(laptop, "Version") == ["version-laptop-a1"]
    sync(laptop, w.shared)
    arrivals = sync(cloud, w.shared)
    assert [a.outcome for a in arrivals] == ["refused"], arrivals
    assert kinds_in(cloud, "Version") == []
    assert cloud.positions() == {"laptop": 1}
    assert refusal_of(cloud, arrivals[0])["headline"] == \
        "the GitHub signature does not match this change"


def test_a_record_of_the_other_form_or_both_forms_is_refused_on_arrival(gworld):
    w = gworld
    cloud = w.open(w.cloud)
    text = ann_first()
    passkey_record = make_record(1, "laptop", ANN, "2026-11-28T10:00:00Z",
                                 {"action": "change_of_mind", "statement": text,
                                  "assertion": w.sign(text), "credential": w.credential()},
                                 w.ann_carrier, {})
    one = cloud.receive(passkey_record)
    assert one.outcome == "refused" and refusal_of(cloud, one)["headline"] == \
        "this person signs with GitHub"
    both = cloud.receive(w.gforge(2, text, extra={"assertion": w.sign(text),
                                                  "credential": w.credential()}))
    assert both.outcome == "stopped" and both.headline == "not a record"  # as a bad passkey shape
    mtext = first()
    jonathan_github = make_record(2, "laptop", JONATHAN, "2026-11-28T10:00:00Z",
                              {"action": "change_of_mind", "statement": mtext,
                               "github_sig": sig_of(w.ann_key, mtext)}, w.carrier, {})
    three = cloud.receive(jonathan_github)
    assert three.outcome == "refused"
    assert refusal_of(cloud, three)["headline"] == "this person signs with a passkey"
    assert kinds_in(cloud, "Version") == []


def test_a_passkey_change_still_in_transit_at_the_switch_is_taken_in_by_the_cut_off(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    assert w.submit(laptop, first()).outcome == "accepted"  # record 1, signed by the passkey
    record = laptop.own_records()[0]
    laptop.close()
    jonathan_priv, jonathan_text = new_ssh_key()
    slip = switch_slip(w, jonathan_text, github_from=2)  # written when record 1 was the last
    install_slip(Copy.open(w.cloud), slip, keys.sign(w.owner, slip))
    cloud = w.open(w.cloud)  # this copy had not read the change before the switch
    out = cloud.receive(record)
    assert out.outcome == "received", out
    assert kinds_in(cloud, "Version") == ["version-laptop-v1"]
    # a passkey record numbered at the cut-off is refused
    late = cloud.receive(w.forge(2, second()))
    assert late.outcome == "refused"
    assert refusal_of(cloud, late)["headline"] == "this person signs with GitHub"


# ---- replay and rebuild ----------------------------------------------------------------------

def test_a_mixed_team_one_passkey_person_and_one_github_person(gworld):
    w = gworld
    laptop, cloud = w.open(w.laptop), w.open(w.cloud)
    assert w.submit(laptop, first()).outcome == "accepted"  # Jonathan, by passkey
    assert w.gsubmit(laptop, ann_first()).outcome == "accepted"  # Ann, by GitHub
    assert w.submit(laptop, second()).outcome == "accepted"
    sync(laptop, w.shared)
    arrivals = sync(cloud, w.shared)
    assert [a.outcome for a in arrivals] == ["received"] * 3, arrivals
    assert same_snapshot(snap(laptop), snap(cloud))
    assert len(kinds_in(cloud, "Person")) == 2
    before = memory_only(snap(cloud))
    laptop.close()
    cloud.close()
    cloud = w.open(w.cloud)  # replay: each record by its own person's slip form
    assert same_snapshot(memory_only(snap(cloud)), before)
    cloud.close()
    Gatekeeper.rebuild(w.cloud)
    cloud = w.open(w.cloud)
    assert same_snapshot(memory_only(snap(cloud)), before)


def test_replay_checks_any_slip_of_the_person_by_its_own_form(gworld):
    """Ann's later slip names a new key; her earlier change, signed by the key of her first
    slip, still replays; a log record edited by hand does not."""
    w = gworld
    laptop = w.open(w.laptop)
    assert w.gsubmit(laptop, ann_first()).outcome == "accepted"
    before = memory_only(snap(laptop))
    laptop.close()
    new_priv, new_text = new_ssh_key()
    newer = w.github_slip(ANN, w.ann_carrier, new_text, "ann-gh", "4242", version=2)
    install_slip(Copy.open(w.laptop), newer, keys.sign(w.owner, newer))
    laptop = w.open(w.laptop)
    assert same_snapshot(memory_only(snap(laptop)), before)
    second_text = ann_first("version-laptop-a2", "idea-laptop-b", "b")
    out = w.gsubmit(laptop, second_text, github_sig=sig_of(new_priv, second_text))
    assert out.outcome == "accepted", out
    old_key_out = w.gsubmit(laptop, ann_first("version-laptop-a3", "idea-laptop-c", "c"))
    assert old_key_out.outcome == "refused"  # the newest slip decides locally
    after = memory_only(snap(laptop))
    laptop.close()
    Gatekeeper.rebuild(w.laptop)  # each change by the slip whose key signed it
    laptop = w.open(w.laptop)
    assert same_snapshot(memory_only(snap(laptop)), after)


def test_a_hand_edited_github_change_stops_replay(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    w.gsubmit(laptop, ann_first())
    laptop.close()
    log = Path(w.laptop) / "changes.jsonl"
    entry = json.loads(log.read_text())
    rec = entry["record"]
    action = dict(rec["action"], statement=rec["action"]["statement"].replace("Clipboard", "Clipboarx"))
    entry["record"] = make_record(rec["seq"], rec["copy"], rec["helper"], rec["at"], action,
                                  w.ann_carrier, rec["seen"])
    log.write_text(canonical(entry).decode() + "\n")
    with pytest.raises(GatekeeperError, match="GitHub signature"):
        Gatekeeper.open(w.laptop, lock_attempts=2, lock_wait=0.05)
    with pytest.raises(GatekeeperError, match="GitHub signature"):
        Gatekeeper.rebuild(w.laptop)


def test_a_change_whose_form_no_slip_of_the_person_holds_stops_replay(gworld):
    """A GitHub-form record in the log of a person whose only slips hold a passkey."""
    w = gworld
    laptop = w.open(w.laptop)
    w.gsubmit(laptop, ann_first())
    laptop.close()
    log = Path(w.laptop) / "changes.jsonl"
    entry = json.loads(log.read_text())
    rec = entry["record"]
    entry["record"] = make_record(rec["seq"], rec["copy"], JONATHAN, rec["at"],
                                  dict(rec["action"], statement=first()), w.carrier, rec["seen"])
    log.write_text(canonical(entry).decode() + "\n")
    with pytest.raises(GatekeeperError):
        Gatekeeper.open(w.laptop, lock_attempts=2, lock_wait=0.05)


# ---- the always-on operations -----------------------------------------------------------------

def test_the_change_operation_takes_a_github_signature_and_the_passkey_shape(gworld, ups):
    w = gworld
    laptop = ups(w.laptop, w.shared, "laptop-helper", every="30").ready()
    cloud = ups(w.cloud, w.shared, "cloud-helper", every="0.3").ready()
    text = ann_first()
    ok = laptop.call({"op": "change", "person": ANN, "statement": text,
                      "github_sig": w.gsign(text)})
    assert ok["ok"] and ok["outcome"]["outcome"] == "accepted", ok
    wait_for(lambda: cloud.call({"op": "status"})["status"]["positions"].get("laptop") == 1,
             "the cloud copy to hear the change", timeout=25)  # a change is shared at once
    # the passkey shape still works for a passkey person
    mtext = first()
    jonathan = laptop.call({"op": "change", "person": JONATHAN, "statement": mtext,
                        "assertion": w.sign(mtext), "credential": w.credential()})
    assert jonathan["outcome"]["outcome"] == "accepted", jonathan
    # the wording names the right form
    more = ann_first("version-laptop-a7", "idea-laptop-g", "g")
    wrong = laptop.call({"op": "change", "person": ANN, "statement": more,
                         "assertion": w.sign(more), "credential": w.credential()})
    assert wrong["outcome"]["outcome"] == "refused"
    assert "GitHub" in wrong["outcome"]["headline"]
    assert "passkey" not in wrong["outcome"]["headline"] + wrong["outcome"]["reason"]
    bad_sig = laptop.call({"op": "change", "person": ANN, "statement": more,
                           "github_sig": w.gsign(text)})
    assert bad_sig["outcome"]["outcome"] == "refused"
    # shapes that are not one whole form are errors, not outcomes
    for request in ({"op": "change", "person": ANN, "statement": text, "github_sig": 5},
                    {"op": "change", "person": ANN, "statement": text, "github_sig": w.gsign(text),
                     "assertion": w.sign(text)},
                    {"op": "change", "person": ANN, "statement": text, "github_sig": w.gsign(text),
                     "credential": "AAAA"},
                    {"op": "change", "person": ANN, "statement": text},
                    {"op": "person_statement", "person": ANN, "statement": text,
                     "github_sig": None}):
        answer = laptop.call(request)
        assert answer["ok"] is False and "github_sig" in answer["error"], (request, answer)
    steps = build_steps(ANN, "laptop", "demo-laptop-a1", "idea-laptop-a",
                        [("demostep-laptop-a1", ["choice-laptop-aone"], "Open it")], "", "")
    done = laptop.call({"op": "person_statement", "person": ANN, "statement": steps,
                        "github_sig": w.gsign(steps)})
    assert done["outcome"]["outcome"] == "accepted", done
    # a helper's own request cannot carry a person's record, and the reason says so
    helper = laptop.submit({"action": "change_of_mind", "statement": text,
                            "github_sig": w.gsign(text)})["outcome"]
    assert helper["outcome"] == "refused" and "does not go this way" in helper["headline"]
    assert laptop.stop() == 0 and cloud.stop() == 0
