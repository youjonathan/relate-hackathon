"""A person's signed change of mind: the statement, the checks on arrival, replay and rebuild,
the refusals, drafting and the preview (docs/changes.md).

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): its private key is an
ordinary object in memory, so these tests show the checks work, not that a real passkey
protects anyone. Real protection needs a real passkey in a real device (docs/passkeys.md)."""

import base64
import json
from pathlib import Path

import pytest

from gatekeeper import actions, changes, cli, keys, passkeys, slips
from gatekeeper.actions import InvalidAction
from gatekeeper.changes import ChangeError, build_statement, parse_statement
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.records import canonical, make_record
from gatekeeper.store import Store, refusal_id_for, same_snapshot
from gatekeeper.sync import sync
from gatekeeper.tampered import TamperedGatekeeper

REPO = Path(__file__).resolve().parent.parent
TEAM_FILE = REPO / "kinds" / "team.toml"
ORIGIN = "http://localhost:8765"
L, C, JONATHAN = "laptop-helper", "cloud-helper", "jonathan"
HELPER_ALLOW = [
    "add Work (title)", "add File (path)", "add Heard (at)", "add Agent (name, tool)",
    "link Work SERVES Choice", "link Work CHANGED File", "link Heard OF Version",
    "link Agent HEARD Heard", "link Agent TOOK Work", "link Choice NEEDS Choice",
]


def b64(key) -> str:
    return keys.public_key_b64(key)


def helper_slip(name, copy, public) -> bytes:
    lines = "".join(f'  "{a}",\n' for a in HELPER_ALLOW)
    return (f'helper = "{name}"\nversion = 1\nkey = "{b64(public)}"\ncopy = "{copy}"\n'
            f"allow = [\n{lines}]\n").encode()


class World:
    """A laptop and a cloud copy on the team's kinds (with [signed]); Jonathan is a person on the
    laptop with a software passkey; the two helpers are ordinary."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.owner, owner_pub = keys.generate_keypair()
        keys.save_public_key(owner_pub, tmp_path / "owner.pub")
        self.shared = tmp_path / "shared"
        self.shared.mkdir()
        self.laptop = init_copy(tmp_path / "laptop", "laptop", tmp_path / "owner.pub", TEAM_FILE)
        self.cloud = init_copy(tmp_path / "cloud", "cloud", tmp_path / "owner.pub", TEAM_FILE)
        self.passkey = passkeys.SoftwarePasskey()
        self.carrier, carrier_pub = keys.generate_keypair()
        self.helper_keys = {L: keys.generate_keypair(), C: keys.generate_keypair()}
        jonathan = (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
                f'passkey = "{passkeys.b64u_encode(self.passkey.public_key_spki_der)}"\n'
                f'credential = "{passkeys.b64u_encode(self.passkey.credential_id)}"\n'
                f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()
        slips_for = [jonathan, helper_slip(L, "laptop", self.helper_keys[L][1]),
                     helper_slip(C, "cloud", self.helper_keys[C][1])]
        for root, held in ((self.laptop, (L,)), (self.cloud, (C,))):
            copy = Copy.open(root)
            for data in slips_for:
                install_slip(copy, data, keys.sign(self.owner, data))
            for h in held:
                store_helper_key(copy, h, self.helper_keys[h][0])
        store_helper_key(Copy.open(self.laptop), JONATHAN, self.carrier)
        self._open = []

    def open(self, root, cls=Gatekeeper):
        gk = cls.open(root, lock_attempts=2, lock_wait=0.05)
        self._open.append(gk)
        return gk

    def close_all(self):
        for gk in self._open:
            try:
                gk.close()
            except Exception:
                pass
        self._open = []

    def sign(self, text, passkey=None, origin=ORIGIN):
        return (passkey or self.passkey).assertion(text.encode("utf-8"), origin)

    def credential(self, passkey=None):
        return passkeys.b64u_encode((passkey or self.passkey).credential_id)

    def submit(self, gk, text, **kw):
        return gk.submit_change(kw.get("person", JONATHAN), text, kw.get("assertion", self.sign(text)),
                                kw.get("credential", self.credential()))

    def forge(self, seq, text, assertion=None, credential=None, helper=JONATHAN, key=None, copy="laptop",
              at="2026-11-28T10:00:00Z"):
        """A record as Jonathan's laptop could have sent it (signed with his carrier key)."""
        action = {"action": "change_of_mind", "statement": text,
                  "assertion": assertion or self.sign(text),
                  "credential": credential or self.credential()}
        return make_record(seq, copy, helper, at, action, key or self.carrier, {})


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


def first(version="version-laptop-v1", idea="idea-laptop-i1", sentence="an app saves everything you copy",
          reason="the first plan", person=JONATHAN, copy="laptop", adds=None, idea_title="Clipboard"):
    adds = [("choice-laptop-backgroundsaver", version, "Background saver"),
            ("choice-laptop-accountsignin", version, "Account sign-in"),
            ("choice-laptop-copyalerts", "choice-laptop-backgroundsaver", "Copy alerts"),
            ("choice-laptop-history", version, "History")] if adds is None else adds
    return build_statement(person, copy, version, idea, sentence, reason, "", (), (), adds,
                           idea_title)


def second(version="version-laptop-v2", sentence="You paste earlier copies from the keyboard, not from an app.",
           reason="nobody opens a clipboard app in the middle of typing", goes=("choice-laptop-backgroundsaver",
                                                              "choice-laptop-accountsignin"),
           stays=("choice-laptop-history",), adds=None, person=JONATHAN, copy="laptop"):
    adds = [("choice-laptop-keyboardrow", version, "Keyboard row")] if adds is None else adds
    return build_statement(person, copy, version, "idea-laptop-i1", sentence, reason,
                           "version-laptop-v1", stays, goes, adds)


def snap(gk):
    return gk.snapshot()


def memory_only(snapshot):
    """A snapshot without the permission layer, which shows each slip version the copy holds."""
    from gatekeeper import permissions
    labels, link_types = set(permissions.LAYER_LABELS), set(permissions.LAYER_LINKS)
    return {"items": [i for i in snapshot["items"] if not labels & set(i["labels"])],
            "links": [x for x in snapshot["links"] if x[1] not in link_types]}


def kinds_in(gk, kind):
    return [i["id"] for i in snap(gk)["items"] if kind in i["labels"]]


def links_in(gk, link):
    return [(a, b) for a, t, b, *_ in snap(gk)["links"] if t == link]


# ---- the statement ------------------------------------------------------------------------

def test_a_statement_builds_to_canonical_text_and_parses_back():
    text = first()
    assert passkeys.is_canonical(text.encode())
    st = parse_statement(text)
    assert (st.person, st.copy, st.version, st.idea) == (JONATHAN, "laptop", "version-laptop-v1",
                                                         "idea-laptop-i1")
    assert st.idea_title == "Clipboard" and st.replaces == "" and st.stays == st.goes == ()
    assert [a.title for a in st.adds] == ["Background saver", "Account sign-in", "Copy alerts",
                                          "History"]
    assert changes.to_text(st) == text
    d = json.loads(text)
    assert d["what"] == "change of mind"
    assert set(d) == {"what", "person", "copy", "version", "idea", "idea_title", "sentence",
                      "reason", "replaces", "stays", "goes", "adds"}


def test_a_later_statement_has_no_idea_title_and_stays_and_goes_are_sorted():
    d = json.loads(second(goes=("choice-laptop-backgroundsaver", "choice-laptop-accountsignin"),
                          stays=("choice-laptop-history",)))
    assert "idea_title" not in d
    assert d["goes"] == ["choice-laptop-accountsignin", "choice-laptop-backgroundsaver"]
    assert d["replaces"] == "version-laptop-v1"


def test_a_new_choice_title_may_hold_a_bar():
    st = parse_statement(second(adds=[("choice-laptop-x", "version-laptop-v2", "a|b")]))
    assert st.adds[0].title == "a|b"


@pytest.mark.parametrize("make", [
    lambda: "not json",
    lambda: json.dumps({"what": "change of mind"}),
    lambda: json.dumps(json.loads(first()), indent=2),  # not canonical
    lambda: json.dumps({**json.loads(first()), "extra": "x"}, sort_keys=True,
                       separators=(",", ":")),
    lambda: json.dumps({**json.loads(first()), "what": "something else"}, sort_keys=True,
                       separators=(",", ":")),
    lambda: json.dumps({k: v for k, v in json.loads(first()).items() if k != "reason"},
                       sort_keys=True, separators=(",", ":")),
    lambda: json.dumps({**json.loads(first()), "stays": "choice-laptop-x"}, sort_keys=True,
                       separators=(",", ":")),
    lambda: json.dumps({**json.loads(first()), "adds": ["no bars here"]}, sort_keys=True,
                       separators=(",", ":")),
    lambda: json.dumps({**json.loads(second()), "idea_title": "x"}, sort_keys=True,
                       separators=(",", ":")),
])
def test_anything_but_a_change_of_mind_is_refused_by_the_parser(make):
    with pytest.raises(ChangeError):
        parse_statement(make())


def test_builder_refuses_what_the_parser_would():
    with pytest.raises(ChangeError):
        build_statement(JONATHAN, "laptop", "version-laptop-v2", "idea-laptop-i1", "", "reason",
                        "version-laptop-v1", ["choice-laptop-a"], [], [])
    with pytest.raises(ChangeError):  # a first version replaces nothing, so nothing stays
        build_statement(JONATHAN, "laptop", "version-laptop-v1", "idea-laptop-i1", "s", "r", "",
                        ["choice-laptop-a"], [], [], "t")
    with pytest.raises(ChangeError):  # a choice named twice
        build_statement(JONATHAN, "laptop", "version-laptop-v2", "idea-laptop-i1", "s", "r",
                        "version-laptop-v1", ["choice-laptop-a", "choice-laptop-a"], [], [])
    with pytest.raises(ChangeError):  # a choice in both
        build_statement(JONATHAN, "laptop", "version-laptop-v2", "idea-laptop-i1", "s", "r",
                        "version-laptop-v1", ["choice-laptop-a"], ["choice-laptop-a"], [])


def test_the_action_is_valid_only_where_the_kinds_have_a_signed_table(tmp_path):
    from conftest import unsigned_team_kinds
    action = actions.ChangeOfMind(first(), {"authenticator_data": "a", "client_data_json": "b",
                                            "signature": "c"}, "cred")
    actions.validate(action, load_kinds(TEAM_FILE), "laptop")
    for kinds in (load_kinds(unsigned_team_kinds()), actions.SHOP):
        with pytest.raises(InvalidAction):
            actions.validate(action, kinds, "laptop")


def test_the_action_round_trips_through_its_dict_form():
    d = {"action": "change_of_mind", "statement": first(),
         "assertion": {"authenticator_data": "a", "client_data_json": "b", "signature": "c"},
         "credential": "cred"}
    assert actions.to_dict(actions.from_dict(d)) == d
    for bad in ({**d, "assertion": {"signature": "c"}}, {**d, "credential": 5},
                {**d, "extra": 1}, {k: v for k, v in d.items() if k != "statement"}):
        with pytest.raises(InvalidAction):
            actions.from_dict(bad)


def test_no_slip_line_grants_a_change_of_mind():
    for line in ("add Version (sentence)", "add Idea (title)", "link Version REPLACES Version",
                 "link Choice PART_OF Version", "link Version DROPS Choice"):
        with pytest.raises(slips.SlipError):
            slips.parse_grant(line, load_kinds(TEAM_FILE))


# ---- a signed change goes through, on both copies ---------------------------------------

def test_a_first_version_is_accepted_and_written_in_one_batch(world):
    laptop = world.open(world.laptop)
    out = world.submit(laptop, first())
    assert out.outcome == "accepted", out
    assert out.seq == 1 and out.item_id == "version-laptop-v1"
    assert kinds_in(laptop, "Idea") == ["idea-laptop-i1"]
    assert kinds_in(laptop, "Version") == ["version-laptop-v1"]
    assert len(kinds_in(laptop, "Choice")) == 4
    assert len(kinds_in(laptop, "Person")) == 1
    assert links_in(laptop, "OF") == [("version-laptop-v1", "idea-laptop-i1")]
    assert ("choice-laptop-copyalerts", "choice-laptop-backgroundsaver") in links_in(laptop, "PART_OF")
    assert ("choice-laptop-backgroundsaver", "version-laptop-v1") in links_in(laptop, "PART_OF")
    assert len(links_in(laptop, "SIGNED_BY")) == 1
    version = next(i for i in snap(laptop)["items"] if i["id"] == "version-laptop-v1")
    assert version["fields"]["sentence"] == "an app saves everything you copy"
    assert version["fields"]["reason"] == "the first plan"
    assert version["fields"]["at"] == laptop.own_records()[0]["at"]  # the record's own time
    assert version["fields"]["created_by"] == JONATHAN


def test_a_later_version_replaces_and_each_choice_stays_or_goes(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    out = world.submit(laptop, second())
    assert out.outcome == "accepted", out
    assert links_in(laptop, "REPLACES") == [("version-laptop-v2", "version-laptop-v1")]
    assert sorted(links_in(laptop, "DROPS")) == sorted([("version-laptop-v2", "choice-laptop-backgroundsaver"),
                                                 ("version-laptop-v2", "choice-laptop-accountsignin")])
    assert ("choice-laptop-history", "version-laptop-v2") in links_in(laptop, "PART_OF")
    assert ("choice-laptop-keyboardrow", "version-laptop-v2") in links_in(laptop, "PART_OF")
    assert len(kinds_in(laptop, "Person")) == 1  # Jonathan is added once, not twice
    assert len(links_in(laptop, "SIGNED_BY")) == 2


def test_the_cloud_copy_accepts_it_and_both_graphs_are_identical(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    assert world.submit(laptop, first()).outcome == "accepted"
    assert world.submit(laptop, second()).outcome == "accepted"
    sync(laptop, world.shared)
    outcomes = sync(cloud, world.shared)
    assert [o.outcome for o in outcomes] == ["received", "received"], outcomes
    assert same_snapshot(snap(laptop), snap(cloud))
    assert cloud.positions() == {"laptop": 2}


def test_restart_and_rebuild_give_the_same_graph(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    world.submit(laptop, first())
    world.submit(laptop, second())
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    before = snap(cloud)
    laptop.close()
    cloud.close()
    cloud = world.open(world.cloud)  # replay at start checks the passkey signatures again
    assert same_snapshot(snap(cloud), before)
    cloud.close()
    Gatekeeper.rebuild(world.cloud)
    cloud = world.open(world.cloud)
    assert same_snapshot(snap(cloud), before)
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before)
    assert cli.main(["compare", str(world.laptop), str(world.cloud)]) == 0


def test_a_sync_arriving_while_the_person_waits_breaks_nothing(world):
    """The record number and `seen` are not part of what is signed: the assertion made before
    another record arrived still holds after."""
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    text = first()
    assertion = world.sign(text)  # the person is at the fingerprint reader
    cloud_helper = cloud.submit(C, {"action": "add_item", "kind": "Work", "fields": {"title": "t"}})
    assert cloud_helper.outcome == "accepted"
    sync(cloud, world.shared)
    sync(laptop, world.shared)  # a record arrives, so the laptop's next `seen` changes
    assert laptop.positions() == {"cloud": 1}
    out = laptop.submit_change(JONATHAN, text, assertion, world.credential())
    assert out.outcome == "accepted", out
    assert laptop.own_records()[0]["seen"] == {"cloud": 1}
    sync(laptop, world.shared)
    assert [o.outcome for o in sync(cloud, world.shared)] == ["received"]


def test_the_same_record_arriving_twice_changes_nothing(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    world.submit(laptop, first())
    record = laptop.own_records()[0]
    assert cloud.receive(record).outcome == "received"
    after = snap(cloud)
    again = cloud.receive(record)
    assert again.outcome == "skipped"
    assert same_snapshot(snap(cloud), after)
    assert cloud.positions() == {"laptop": 1}


# ---- refusals, locally and on arrival -------------------------------------------------

def refusal_of(gk, outcome):
    assert outcome.outcome == "refused", outcome
    why = gk.why_refused(outcome.refusal_id)
    assert why is not None
    return why


def test_a_helper_cannot_sign_a_change_of_mind_locally(world):
    laptop = world.open(world.laptop)
    text = first(person=L)
    out = laptop.submit_change(L, text, world.sign(text), world.credential())
    assert out.outcome == "refused"
    assert out.headline == "a helper cannot sign a change"
    assert kinds_in(laptop, "Version") == []


def test_a_tampered_helper_gatekeeper_is_refused_on_arrival_with_a_refusal_item(world):
    tampered = world.open(world.laptop, TamperedGatekeeper)
    text = first(person=L)
    out = tampered.submit_change(L, text, world.sign(text), world.credential())
    assert out.outcome == "accepted"  # the tampered gatekeeper skips the person check
    sync(tampered, world.shared)
    cloud = world.open(world.cloud)
    arrivals = sync(cloud, world.shared)
    assert [a.outcome for a in arrivals] == ["refused"]
    assert arrivals[0].headline == "a helper cannot sign a change"
    why = refusal_of(cloud, arrivals[0])
    assert why["headline"] == "a helper cannot sign a change"
    assert why["helper"] == L and why["step"] == "slip"
    assert kinds_in(cloud, "Version") == [] and kinds_in(cloud, "Idea") == []
    assert refusal_id_for("laptop", 1) in kinds_in(cloud, "Refusal")


def test_a_passkey_that_is_not_the_one_in_the_slip_is_refused(world):
    other = passkeys.SoftwarePasskey()
    text = first()
    laptop = world.open(world.laptop)
    out = world.submit(laptop, text, assertion=world.sign(text, other),
                       credential=world.credential(other))
    assert out.outcome == "refused" and out.headline == "the passkey is not the one in the slip"
    # the right credential but another key's signature
    out = world.submit(laptop, text, assertion=world.sign(text, other))
    assert out.outcome == "refused"
    assert out.headline == "the passkey signature does not match this change"
    assert kinds_in(laptop, "Version") == []
    cloud = world.open(world.cloud)
    wrong_both = {"assertion": world.sign(text, other), "credential": world.credential(other)}
    wrong_signature = {"assertion": world.sign(text, other)}
    for seq, args in enumerate((wrong_both, wrong_signature), 1):
        arrival = cloud.receive(world.forge(seq, text, **args))
        assert arrival.outcome == "refused", (seq, arrival)
    assert kinds_in(cloud, "Version") == []
    assert refusal_id_for("laptop", 1) in kinds_in(cloud, "Refusal")
    assert refusal_id_for("laptop", 2) in kinds_in(cloud, "Refusal")


def test_one_changed_letter_after_signing_is_refused(world):
    text = first()
    changed = text.replace("an app saves everything you copy", "an app saves everything you copq")
    assert changed != text and passkeys.is_canonical(changed.encode())
    laptop = world.open(world.laptop)
    out = laptop.submit_change(JONATHAN, changed, world.sign(text), world.credential())
    assert out.outcome == "refused"
    assert out.headline == "the passkey signature does not match this change"
    cloud = world.open(world.cloud)
    arrival = cloud.receive(world.forge(1, changed, assertion=world.sign(text)))
    assert arrival.outcome == "refused"
    assert refusal_of(cloud, arrival)["headline"] == "the passkey signature does not match this change"
    assert kinds_in(cloud, "Version") == []


def test_an_assertion_moved_to_another_statement_is_refused(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    one = first()
    assert world.submit(laptop, one).outcome == "accepted"
    signed_for_one = laptop.own_records()[0]["action"]["assertion"]
    two = second()
    out = laptop.submit_change(JONATHAN, two, signed_for_one, world.credential())
    assert out.outcome == "refused"
    assert out.headline == "the passkey signature does not match this change"
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    arrival = cloud.receive(world.forge(2, two, assertion=signed_for_one))
    assert arrival.outcome == "refused"
    assert kinds_in(cloud, "Version") == ["version-laptop-v1"]


def test_a_statement_naming_another_person_or_copy_is_refused(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    for text in (first(person="matthew"), first(copy="cloud")):
        out = world.submit(laptop, text)
        assert out.outcome in ("invalid", "refused"), out
    assert kinds_in(laptop, "Version") == []
    matthew = first(person="matthew")
    arrival = cloud.receive(world.forge(1, matthew))
    assert arrival.outcome == "refused"
    assert refusal_of(cloud, arrival)["headline"] == "the statement names another person"
    other_copy = first(copy="cloud")
    arrival = cloud.receive(world.forge(2, other_copy))
    assert arrival.outcome == "refused"
    assert kinds_in(cloud, "Version") == []


def test_a_wrong_credential_is_refused_on_arrival(world):
    cloud = world.open(world.cloud)
    text = first()
    arrival = cloud.receive(world.forge(1, text, credential="AAAA"))
    assert arrival.outcome == "refused"
    assert refusal_of(cloud, arrival)["headline"] == "the passkey is not the one in the slip"


def test_a_bad_carrier_signature_is_still_stopped_not_logged(world):
    cloud = world.open(world.cloud)
    wrong_key, _ = keys.generate_keypair()
    arrival = cloud.receive(world.forge(1, first(), key=wrong_key))
    assert arrival.outcome == "stopped"
    assert cloud.positions() == {}
    assert kinds_in(cloud, "Refusal") == []


def test_a_statement_missing_a_choice_of_the_replaced_version_is_invalid(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    missing = second(stays=(), goes=("choice-laptop-backgroundsaver", "choice-laptop-accountsignin"))
    out = world.submit(laptop, missing)
    assert out.outcome == "invalid", out
    assert "choice-laptop-history" in out.reason and "neither kept nor dropped" in out.reason
    assert kinds_in(laptop, "Version") == ["version-laptop-v1"]


def test_a_statement_naming_a_choice_twice_is_invalid(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    for kw in ({"stays": ("choice-laptop-history", "choice-laptop-history")},
               {"goes": ("choice-laptop-backgroundsaver", "choice-laptop-accountsignin",
                         "choice-laptop-history")}):
        with pytest.raises(ChangeError):  # the builder will not make it
            second(**kw)
    # a text made by hand, signed by Jonathan's passkey
    d = json.loads(second())
    d["stays"] = ["choice-laptop-history", "choice-laptop-history"]
    text = json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    out = world.submit(laptop, text)
    assert out.outcome == "invalid" and "twice" in out.reason
    both = dict(d, stays=["choice-laptop-history"], goes=["choice-laptop-backgroundsaver",
                "choice-laptop-accountsignin", "choice-laptop-history"])
    out = world.submit(laptop, json.dumps(both, sort_keys=True, separators=(",", ":")))
    assert out.outcome == "invalid"
    assert kinds_in(laptop, "Version") == ["version-laptop-v1"]


def test_other_statements_that_do_not_fit_the_graph_are_invalid(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    cases = {
        "a version id already taken": second().replace("version-laptop-v2", "version-laptop-v1"),
        "a version id with another copy's name": second(version="version-cloud-v2"),
        "a choice that is not part of the replaced version": second(
            stays=("choice-laptop-history", "choice-laptop-zzz"),
            goes=("choice-laptop-backgroundsaver", "choice-laptop-accountsignin")),
        "a new choice under a choice that is gone": second(
            adds=[("choice-laptop-x", "choice-laptop-backgroundsaver", "x")]),
        "an unknown idea": build_statement(JONATHAN, "laptop", "version-laptop-v2", "idea-laptop-zz",
                                           "s", "r", "version-laptop-v1",
                                           ["choice-laptop-history"],
                                           ["choice-laptop-backgroundsaver", "choice-laptop-accountsignin"], []),
        "a replaced version that is not a version": second().replace("version-laptop-v1",
                                                                      "choice-laptop-backgroundsaver"),
        "a second first version of the idea": first(version="version-laptop-v9"),
    }
    with pytest.raises(ChangeError):  # one id for two things is refused before it is signed
        second(adds=[("choice-laptop-history", "version-laptop-v2", "dup")])
    for why, text in cases.items():
        out = world.submit(laptop, text)
        assert out.outcome == "invalid", (why, out)
    assert kinds_in(laptop, "Version") == ["version-laptop-v1"]
    assert len(kinds_in(laptop, "Choice")) == 4


def test_a_statement_that_does_not_fit_is_refused_on_arrival_with_a_refusal_item(world):
    cloud = world.open(world.cloud)
    text = second()  # the cloud has no version-laptop-v1
    arrival = cloud.receive(world.forge(1, text))
    assert arrival.outcome == "refused"
    why = refusal_of(cloud, arrival)
    assert why["step"] == "invalid" and "idea-laptop-i1" in why["reason"]
    assert why["headline"] == "the change is not valid here"


def test_a_change_of_mind_is_not_taken_by_a_copy_without_a_signed_table(tmp_path):
    from conftest import unsigned_team_kinds
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "plain", "laptop", tmp_path / "owner.pub", unsigned_team_kinds())
    copy = Copy.open(root)
    pk, (carrier, carrier_pub) = passkeys.SoftwarePasskey(), keys.generate_keypair()
    data = (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    store_helper_key(copy, JONATHAN, carrier)
    text = first()
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        out = gk.submit_change(JONATHAN, text, pk.assertion(text.encode(), ORIGIN),
                               passkeys.b64u_encode(pk.credential_id))
        assert out.outcome == "invalid" and "no [signed] table" in out.reason


def test_a_person_with_no_carrier_key_on_this_copy_is_refused(world):
    cloud = world.open(world.cloud)  # Jonathan's carrier key is only on the laptop
    text = first()
    out = world.submit(cloud, text)
    assert out.outcome == "refused"
    assert "holds no key" in out.reason


def test_a_change_that_fails_part_way_writes_nothing(world, monkeypatch):
    from gatekeeper import store as store_mod
    real = store_mod.statements_for_change

    def broken(*a, **kw):
        steps = real(*a, **kw)
        return steps + [("MATCH (a:Version {id: 'nope'}), (b:Idea {id: 'nope'}) "
                         "CREATE (a)-[r:OF]->(b)", {}, 1)]
    monkeypatch.setattr(store_mod, "statements_for_change", broken)
    laptop = world.open(world.laptop)
    before = snap(laptop)
    out = world.submit(laptop, first())
    assert out.outcome == "invalid", out
    assert same_snapshot(snap(laptop), before)
    assert laptop.own_records() == []


def test_replay_refuses_a_change_whose_assertion_does_not_match_any_slip_passkey(world):
    """A log changed by hand: the assertion no longer fits the statement, so the copy will
    not start (replay checks the passkey signature again)."""
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    laptop.close()
    log = Path(world.laptop) / "changes.jsonl"
    entry = json.loads(log.read_text())
    stmt = entry["record"]["action"]["statement"]
    # re-sign the record with the carrier key so only the passkey check can catch it
    action = dict(entry["record"]["action"], statement=stmt.replace("Clipboard", "Clipboarx"))
    rec = entry["record"]
    entry["record"] = make_record(rec["seq"], rec["copy"], rec["helper"], rec["at"], action,
                                  world.carrier, rec["seen"])
    log.write_text(canonical(entry).decode() + "\n")
    from gatekeeper.gatekeeper import GatekeeperError
    with pytest.raises(GatekeeperError, match="passkey"):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    with pytest.raises(GatekeeperError, match="passkey"):
        Gatekeeper.rebuild(world.laptop)


def test_the_cli_can_draft_an_unsigned_change(world, capsys):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    laptop.close()
    code = cli.main(["change-draft", str(world.laptop), "--person", JONATHAN,
                     "--replaces", "version-laptop-v1", "--sentence", "from the keyboard",
                     "--reason", "no app", "--goes", "choice-laptop-backgroundsaver", "--goes",
                     "choice-laptop-accountsignin", "--add", "Keyboard row"])
    out = capsys.readouterr().out
    assert code == 0, out
    drafts = list((Path(world.laptop) / "drafts").glob("version-laptop-*.json"))
    assert len(drafts) == 1
    text = json.loads(drafts[0].read_text())["statement"]
    assert text in out
    st = parse_statement(text)
    assert st.replaces == "version-laptop-v1" and st.stays == ("choice-laptop-history",)
    assert st.goes == ("choice-laptop-accountsignin", "choice-laptop-backgroundsaver")
    assert st.adds[0].title == "Keyboard row" and st.adds[0].parent == st.version
    # the draft is unsigned: nothing was written to the copy
    laptop = world.open(world.laptop)
    assert kinds_in(laptop, "Version") == ["version-laptop-v1"]
    assert len(laptop.own_records()) == 1
    # and a person can sign exactly that text
    assert world.submit(laptop, text).outcome == "accepted"


def test_the_cli_refuses_a_draft_that_does_not_fit(world, capsys):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    laptop.close()
    code = cli.main(["change-draft", str(world.laptop), "--person", JONATHAN,
                     "--replaces", "version-laptop-v1", "--sentence", "s", "--reason", "r",
                     "--goes", "choice-laptop-nope"])
    assert code == 1
    assert not (Path(world.laptop) / "drafts").exists()


# ---- the example team, sorted by the cloud copy; the preview -----------------------------------

def seed_example(world, laptop):
    """Jonathan signs versions 1 and 2 of the Clipboard; the rest of the example is
    written by an ordinary helper (Choices, Work, Files, Agents and Heard items only)."""
    from gatekeeper import team_example as ex
    ids = {name: f"choice-laptop-{cid.replace('-', '')}" for cid, name in ex.CHOICES}
    by_id = {cid: ids[name] for cid, name in ex.CHOICES}
    v1, v2, idea = "version-laptop-v1", "version-laptop-v2", "idea-laptop-clipboardapp"
    adds = []
    for child, parent in ex.PART_OF:
        if parent == ex.VERSION_1 and child in by_id:
            adds.append((by_id[child], v1, dict(ex.CHOICES)[child]))
    adds += [(by_id[c], by_id[p], dict(ex.CHOICES)[c]) for c, p in ex.PART_OF if p in by_id
             and p != ex.VERSION_1 and (c, p) not in [(a, b) for a, b in ex.PART_OF
                                                       if b == ex.VERSION_2]]
    text1 = build_statement(JONATHAN, "laptop", v1, idea, "an app saves everything you copy", "the first plan",
                            "", (), (), adds, "Clipboard")
    assert world.submit(laptop, text1).outcome == "accepted"

    def helper(action):
        out = laptop.submit(L, action)
        assert out.outcome == "accepted", (action, out)
        return out.item_id

    def link(name, a, b):
        helper({"action": "add_link", "link": name, "from_id": a, "to_id": b})

    agents = {}
    for aid, name, tool, _person in ex.AGENTS:
        agents[aid] = helper({"action": "add_item", "kind": "Agent",
                              "fields": {"name": name, "tool": tool}})
    files = {}
    for wid, title, agent, choice, paths in ex.WORK:
        work = helper({"action": "add_item", "kind": "Work", "fields": {"title": title}})
        link("SERVES", work, by_id[choice])
        link("TOOK", agents[agent], work)
        for path in paths:
            if path not in files:
                files[path] = helper({"action": "add_if_absent", "kind": "File",
                                      "fields": {"path": path}})
            link("CHANGED", work, files[path])
    link("NEEDS", by_id["laptop-link"], by_id["account-sign-in"])
    for aid, *_ in ex.AGENTS:
        if aid == "jonathan-opencode":   # OpenCode has no hooks: it never hears
            continue
        h = helper({"action": "add_item", "kind": "Heard", "fields": {}})
        link("OF", h, v1)
        link("HEARD", agents[aid], h)
    goes = [by_id["background-saver"], by_id["account-sign-in"]]
    stays = [by_id[c] for c in ("history", "pins", "laptop-link", "groundwork")]
    text2 = build_statement(JONATHAN, "laptop", v2, idea, ex.VERSION_2_SENTENCE,
                            "nobody opens a clipboard app in the middle of typing", v1, stays, goes,
                            [(by_id["keyboard-row"], v2, "Keyboard row")])
    assert world.submit(laptop, text2).outcome == "accepted"
    for aid, *_ in ex.AGENTS:
        if aid not in ("matthew-codex-1", "jonathan-opencode"):
            h = helper({"action": "add_item", "kind": "Heard", "fields": {}})
            link("OF", h, v2)
            link("HEARD", agents[aid], h)
    return v2, by_id


def answers(result):
    return {a["name"]: (a["answer"], a["heard"]) for a in result["agents"]}


def reference_answers(tmp_path):
    import relate
    from gatekeeper import sorting, team_example as ex
    conn = relate.connect(str(tmp_path / "reference"))
    try:
        ex.write_example(conn)
        return answers(sorting.sort_version(conn, ex.VERSION_2))
    finally:
        conn.close()


def sorted_on(copy_root, version):
    import relate
    from gatekeeper import sorting
    conn = relate.connect(str(Path(copy_root) / "graph"), read_only=True)
    try:
        return sorting.sort_version(conn, version)
    finally:
        conn.close()


def test_the_cloud_copy_sorts_a_signed_version_as_try_does_for_the_example(world, tmp_path):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    v2, _ = seed_example(world, laptop)
    sync(laptop, world.shared)
    outcomes = sync(cloud, world.shared)
    assert all(o.outcome == "received" for o in outcomes), outcomes
    assert same_snapshot(snap(laptop), snap(cloud))
    laptop.close()
    cloud.close()
    got = answers(sorted_on(world.cloud, v2))
    assert got == reference_answers(tmp_path)
    assert {n: a for n, (a, _) in got.items()} == {
        "emma-claude": "stop", "matthew-codex-1": "stop",
        "emma-claude-2": "warning", "jonathan-opencode": "warning",
        "matthew-codex-2": "carry on"}


def test_the_preview_is_what_if_and_saves_nothing(world, tmp_path):
    from gatekeeper import sorting
    laptop = world.open(world.laptop)
    v2, by_id = seed_example(world, laptop)
    draft = build_statement(JONATHAN, "laptop", "version-laptop-v3", "idea-laptop-clipboardapp",
                            "no pins either", "it can wait", v2,
                            [by_id[c] for c in ("history", "laptop-link", "groundwork",
                                                "keyboard-row")], [by_id["pins"]], [])
    before, own_before = snap(laptop), len(laptop.own_records())
    preview = laptop.preview_change(draft)
    assert same_snapshot(snap(laptop), before)
    assert len(laptop.own_records()) == own_before  # no record was written for a preview
    laptop.close()
    import relate
    conn = relate.connect(str(Path(world.laptop) / "graph"))
    try:
        direct = sorting.what_if(conn, v2, "no pins either", [by_id["pins"]])
    finally:
        conn.close()
    assert preview == direct
    assert answers(preview)["emma-claude-2"][0] == "stop"
    assert preview["coverage"]["sorted"] == 5 and preview["draft"] is True
    laptop = world.open(world.laptop)
    assert same_snapshot(snap(laptop), before)


def test_the_preview_of_a_first_version_or_a_bad_statement_raises_a_change_error(world):
    laptop = world.open(world.laptop)
    with pytest.raises(ChangeError):
        laptop.preview_change(first())  # nothing to compare a first version with
    with pytest.raises(ChangeError):
        laptop.preview_change("not a statement")


# ---- fixes folded in from the review of the first half --------------------------------

def newer_jonathan_slip(world, passkey, origin=ORIGIN, version=2):
    return (f'helper = "{JONATHAN}"\nversion = {version}\n'
            f'key = "{keys.public_key_b64(world.carrier.public_key())}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(passkey.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(passkey.credential_id)}"\n'
            f'origin = "{origin}"\nallow = ["add Choice (text, title)"]\n').encode()


def test_a_newer_slip_that_changes_only_the_origin_leaves_earlier_changes_replaying(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    world.submit(laptop, second())
    before = memory_only(snap(laptop))
    laptop.close()
    newer = newer_jonathan_slip(world, world.passkey, origin="http://localhost:9000")
    install_slip(Copy.open(world.laptop), newer, keys.sign(world.owner, newer))
    laptop = world.open(world.laptop)  # replay at start: the version 1 slip still backs them
    assert same_snapshot(memory_only(snap(laptop)), before)
    laptop.close()
    Gatekeeper.rebuild(world.laptop)
    laptop = world.open(world.laptop)
    assert same_snapshot(memory_only(snap(laptop)), before)


def test_a_newer_slip_with_another_passkey_leaves_earlier_changes_replaying_but_new_ones_use_it(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    world.submit(laptop, first())
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    other = passkeys.SoftwarePasskey()
    newer = newer_jonathan_slip(world, other)
    for root in (world.laptop, world.cloud):
        install_slip(Copy.open(root), newer, keys.sign(world.owner, newer))
    laptop.reload_slips()
    cloud.reload_slips()
    # a new change signed with the old passkey is refused (the newest slip rules on arrival)
    old = laptop.submit_change(JONATHAN, second(), world.sign(second()), world.credential())
    assert old.outcome == "refused"
    out = laptop.submit_change(JONATHAN, second(), world.sign(second(), other),
                               world.credential(other))
    assert out.outcome == "accepted", out
    sync(laptop, world.shared)
    assert [o.outcome for o in sync(cloud, world.shared)] == ["skipped", "received"]
    before = memory_only(snap(cloud))
    laptop.close()
    cloud.close()
    cloud = world.open(world.cloud)  # the first change replays by the first slip, the second by the newer
    assert same_snapshot(memory_only(snap(cloud)), before)


def test_a_hand_edited_change_still_stops_replay_without_advice_to_rebuild(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    laptop.close()
    newer = newer_jonathan_slip(world, world.passkey, origin="http://localhost:9000")
    install_slip(Copy.open(world.laptop), newer, keys.sign(world.owner, newer))
    log = Path(world.laptop) / "changes.jsonl"
    entry = json.loads(log.read_text())
    rec = entry["record"]
    action = dict(rec["action"], statement=rec["action"]["statement"].replace("Clipboard", "Clipboarx"))
    entry["record"] = make_record(rec["seq"], rec["copy"], rec["helper"], rec["at"], action,
                                  world.carrier, rec["seen"])
    log.write_text(canonical(entry).decode() + "\n")
    from gatekeeper.gatekeeper import GatekeeperError
    with pytest.raises(GatekeeperError) as e:
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)
    assert "Rebuild" not in str(e.value) and "rebuild" not in str(e.value)


def test_a_slip_origin_with_a_default_port_is_refused():
    pk = passkeys.SoftwarePasskey()
    _, pub = keys.generate_keypair()
    for origin in ("http://localhost:80", "https://localhost:443"):
        with pytest.raises(slips.SlipError, match="default port"):
            slips.person_slip_text(JONATHAN, keys.public_key_b64(pub), "laptop",
                                   passkeys.b64u_encode(pk.public_key_spki_der),
                                   passkeys.b64u_encode(pk.credential_id), origin,
                                   load_kinds(TEAM_FILE))
    for origin in ("http://localhost:443", "https://localhost:80", "http://localhost"):
        slips.person_slip_text(JONATHAN, keys.public_key_b64(pub), "laptop",
                               passkeys.b64u_encode(pk.public_key_spki_der),
                               passkeys.b64u_encode(pk.credential_id), origin,
                               load_kinds(TEAM_FILE))


def test_refusal_text_says_an_before_a_vowel():
    with pytest.raises(slips.SlipError, match="may add an Idea"):
        slips.parse_grant("add Idea (title)", load_kinds(TEAM_FILE))
    with pytest.raises(slips.SlipError, match="may add a Version"):
        slips.parse_grant("add Version (sentence)", load_kinds(TEAM_FILE))


def test_ctrl_c_outside_a_passphrase_prompt_is_not_blamed_on_a_passphrase(monkeypatch):
    def interrupted(args):
        raise KeyboardInterrupt
    parser = cli.build_parser()
    args = parser.parse_args(["status", "x"])
    args.fn = interrupted
    monkeypatch.setattr(cli, "build_parser", lambda: type("P", (), {"parse_args":
                                                                  lambda self, a: args})())
    with pytest.raises(KeyboardInterrupt):
        cli.main(["status", "x"])


def test_end_of_input_at_a_passphrase_prompt_is_a_plain_error(monkeypatch, capsys):
    def eof(prompt):
        raise EOFError
    monkeypatch.setattr(cli.getpass, "getpass", eof)
    with pytest.raises(cli.CliError, match="no passphrase was typed"):
        cli._ask_passphrase("x: ")


# ---- the size of a record ----------------------------------------------------------------

def huge_statement(ch='"'):
    adds = [(f"choice-laptop-c{i}", "version-laptop-v1", ch * 2000) for i in range(200)]
    return build_statement(JONATHAN, "laptop", "version-laptop-v1", "idea-laptop-i1", "s" * 2000,
                           "r" * 2000, "", (), (), adds, "t")


@pytest.mark.parametrize("ch", ['"', "\u0001", "\\"])
def test_a_change_too_big_to_sync_is_refused_before_it_is_signed_or_logged(world, ch):
    from gatekeeper.sync import MAX_LINE
    laptop = world.open(world.laptop)
    text = huge_statement(ch)
    out = world.submit(laptop, text)
    assert out.outcome == "invalid"
    assert out.headline == "the record is too big to share"
    assert "bytes" in out.reason and f"{MAX_LINE:,}" in out.reason
    assert laptop.own_records() == [] and kinds_in(laptop, "Version") == []
    assert (Path(world.laptop) / "changes.jsonl").read_text() == ""
    with pytest.raises(ChangeError, match="bytes"):
        laptop.preview_change(text)


def test_the_size_check_counts_what_is_written_out_not_the_characters(world):
    from gatekeeper.records import export_size
    plain = huge_statement("a")  # 200 x 2000 letters: under the limit
    assert len(plain) < 1_000_000
    assert changes.size_problem(plain, JONATHAN, "laptop") is None
    assert changes.size_problem(huge_statement('"'), JONATHAN, "laptop") is not None
    assert export_size(1, "laptop", JONATHAN, "2026-11-28T10:00:00Z",
                       {"action": "remove_item", "item_id": "x"}) > 100


def test_a_big_record_from_a_helper_is_refused_too(world, monkeypatch):
    from gatekeeper import records
    laptop = world.open(world.laptop)
    monkeypatch.setattr(records, "MAX_RECORD_LINE", 400)
    out = laptop.submit(L, {"action": "add_item", "kind": "Work", "fields": {"title": "t" * 1500}})
    assert out.outcome == "invalid" and out.headline == "the record is too big to share"
    assert laptop.own_records() == []
    ok = laptop.submit(L, {"action": "add_item", "kind": "Work", "fields": {"title": "t"}})
    assert ok.outcome == "accepted"


def test_change_draft_refuses_a_change_too_big_to_sync(world, capsys):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    laptop.close()
    code = cli.main(["change-draft", str(world.laptop), "--person", JONATHAN, "--replaces",
                     "version-laptop-v1", "--sentence", "s", "--reason", "r",
                     *sum((["--add", '"' * 2000] for _ in range(200)), [])])
    assert code == 1
    assert "bytes" in capsys.readouterr().err
    assert not (Path(world.laptop) / "drafts").exists()


# ---- person-slip: ids that start with a dash, and --from -----------------------------------

def person_slip_world(tmp_path):
    key = tmp_path / "k" / "owner.key"
    assert cli.main(["owner-init", "--key", str(key), "--no-passphrase"]) == 0
    d = tmp_path / "laptop"
    assert cli.main(["copy-init", str(d), "--name", "laptop", "--owner-pub",
                     str(key.parent / "owner.pub"), "--kinds", str(TEAM_FILE)]) == 0
    return d


def test_person_slip_takes_a_credential_that_starts_with_a_dash_and_a_json_file(tmp_path):
    d = person_slip_world(tmp_path)
    pk = passkeys.SoftwarePasskey()
    pk.credential_id = b"\xfb\xef\xbe" + bytes(13)  # base64url starts with "-"
    credential = passkeys.b64u_encode(pk.credential_id)
    assert credential.startswith("-")
    assert cli.main(["person-slip", str(d), "jonathan",
                     f"--passkey={passkeys.b64u_encode(pk.public_key_spki_der)}",
                     f"--credential={credential}", "--origin", ORIGIN,
                     str(tmp_path / "a.toml")]) == 0
    assert f'credential = "{credential}"' in (tmp_path / "a.toml").read_text()
    spec = tmp_path / "jonathan.json"
    spec.write_text(json.dumps({"passkey": passkeys.b64u_encode(pk.public_key_spki_der),
                                "credential": credential, "origin": ORIGIN}))
    assert cli.main(["person-slip", str(d), "matthew", "--from", str(spec),
                     str(tmp_path / "b.toml")]) == 0
    assert f'credential = "{credential}"' in (tmp_path / "b.toml").read_text()


def test_person_slip_from_file_refuses_a_bad_file_or_a_mix(tmp_path, capsys):
    d = person_slip_world(tmp_path)
    pk = passkeys.SoftwarePasskey()
    good = {"passkey": passkeys.b64u_encode(pk.public_key_spki_der),
            "credential": passkeys.b64u_encode(pk.credential_id), "origin": ORIGIN}
    for name, content in (("extra", dict(good, more="x")), ("missing", {"origin": ORIGIN}),
                          ("number", dict(good, origin=5))):
        f = tmp_path / f"{name}.json"
        f.write_text(json.dumps(content))
        assert cli.main(["person-slip", str(d), "jonathan", "--from", str(f),
                         str(tmp_path / f"{name}.toml")]) == 1
    f = tmp_path / "good.json"
    f.write_text(json.dumps(good))
    assert cli.main(["person-slip", str(d), "jonathan", "--from", str(f), "--origin", ORIGIN,
                     str(tmp_path / "mix.toml")]) == 1
    assert cli.main(["person-slip", str(d), "jonathan", "--origin", ORIGIN,
                     str(tmp_path / "few.toml")]) == 1
    assert cli.main(["person-slip", str(d), "jonathan", "--from", str(tmp_path / "nope.json"),
                     str(tmp_path / "nofile.toml")]) == 1
    assert not (d / "keys" / "jonathan.key").exists()
    assert "Traceback" not in capsys.readouterr().err


def test_a_first_version_may_have_no_reason_but_a_later_one_may_not(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first(reason="")).outcome == "accepted"
    assert parse_statement(first(reason="")).reason == ""
    for reason in ("", "   "):
        with pytest.raises(ChangeError, match="needs a reason"):
            build_statement(JONATHAN, "laptop", "version-laptop-v2", "idea-laptop-i1", "s", reason,
                            "version-laptop-v1", ("choice-laptop-history",),
                            ("choice-laptop-backgroundsaver", "choice-laptop-accountsignin"), [])
    with pytest.raises(ChangeError, match="needs a sentence"):
        first(sentence="")
