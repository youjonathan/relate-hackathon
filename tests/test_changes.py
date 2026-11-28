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
L, C, MAYA = "laptop-helper", "cloud-helper", "maya"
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
    """A laptop and a cloud copy on the team's kinds (with [signed]); Maya is a person on the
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
        maya = (f'helper = "{MAYA}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
                f'passkey = "{passkeys.b64u_encode(self.passkey.public_key_spki_der)}"\n'
                f'credential = "{passkeys.b64u_encode(self.passkey.credential_id)}"\n'
                f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()
        slips_for = [maya, helper_slip(L, "laptop", self.helper_keys[L][1]),
                     helper_slip(C, "cloud", self.helper_keys[C][1])]
        for root, held in ((self.laptop, (L,)), (self.cloud, (C,))):
            copy = Copy.open(root)
            for data in slips_for:
                install_slip(copy, data, keys.sign(self.owner, data))
            for h in held:
                store_helper_key(copy, h, self.helper_keys[h][0])
        store_helper_key(Copy.open(self.laptop), MAYA, self.carrier)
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
        return gk.submit_change(kw.get("person", MAYA), text, kw.get("assertion", self.sign(text)),
                                kw.get("credential", self.credential()))

    def forge(self, seq, text, assertion=None, credential=None, helper=MAYA, key=None, copy="laptop",
              at="2026-11-28T10:00:00Z"):
        """A record as Maya's laptop could have sent it (signed with her carrier key)."""
        action = {"action": "change_of_mind", "statement": text,
                  "assertion": assertion or self.sign(text),
                  "credential": credential or self.credential()}
        return make_record(seq, copy, helper, at, action, key or self.carrier, {})


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


def first(version="version-laptop-v1", idea="idea-laptop-i1", sentence="volunteers use an app",
          reason="the first plan", person=MAYA, copy="laptop", adds=None, idea_title="shift app"):
    adds = [("choice-laptop-calendar", version, "calendar view"),
            ("choice-laptop-signin", version, "Google sign-in"),
            ("choice-laptop-drag", "choice-laptop-calendar", "drag-to-swap"),
            ("choice-laptop-matching", version, "shift matching")] if adds is None else adds
    return build_statement(person, copy, version, idea, sentence, reason, "", (), (), adds,
                           idea_title)


def second(version="version-laptop-v2", sentence="by text message; no app for volunteers",
           reason="volunteers will not install an app", goes=("choice-laptop-calendar",
                                                              "choice-laptop-signin"),
           stays=("choice-laptop-matching",), adds=None, person=MAYA, copy="laptop"):
    adds = [("choice-laptop-texts", version, "texts")] if adds is None else adds
    return build_statement(person, copy, version, "idea-laptop-i1", sentence, reason,
                           "version-laptop-v1", stays, goes, adds)


def snap(gk):
    return gk.snapshot()


def kinds_in(gk, kind):
    return [i["id"] for i in snap(gk)["items"] if kind in i["labels"]]


def links_in(gk, link):
    return [(a, b) for a, t, b, *_ in snap(gk)["links"] if t == link]


# ---- the statement ------------------------------------------------------------------------

def test_a_statement_builds_to_canonical_text_and_parses_back():
    text = first()
    assert passkeys.is_canonical(text.encode())
    st = parse_statement(text)
    assert (st.person, st.copy, st.version, st.idea) == (MAYA, "laptop", "version-laptop-v1",
                                                         "idea-laptop-i1")
    assert st.idea_title == "shift app" and st.replaces == "" and st.stays == st.goes == ()
    assert [a.title for a in st.adds] == ["calendar view", "Google sign-in", "drag-to-swap",
                                          "shift matching"]
    assert changes.to_text(st) == text
    d = json.loads(text)
    assert d["what"] == "change of mind"
    assert set(d) == {"what", "person", "copy", "version", "idea", "idea_title", "sentence",
                      "reason", "replaces", "stays", "goes", "adds"}


def test_a_later_statement_has_no_idea_title_and_stays_and_goes_are_sorted():
    d = json.loads(second(goes=("choice-laptop-signin", "choice-laptop-calendar"),
                          stays=("choice-laptop-matching",)))
    assert "idea_title" not in d
    assert d["goes"] == ["choice-laptop-calendar", "choice-laptop-signin"]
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
        build_statement(MAYA, "laptop", "version-laptop-v2", "idea-laptop-i1", "", "reason",
                        "version-laptop-v1", ["choice-laptop-a"], [], [])
    with pytest.raises(ChangeError):  # a first version replaces nothing, so nothing stays
        build_statement(MAYA, "laptop", "version-laptop-v1", "idea-laptop-i1", "s", "r", "",
                        ["choice-laptop-a"], [], [], "t")
    with pytest.raises(ChangeError):  # a choice named twice
        build_statement(MAYA, "laptop", "version-laptop-v2", "idea-laptop-i1", "s", "r",
                        "version-laptop-v1", ["choice-laptop-a", "choice-laptop-a"], [], [])
    with pytest.raises(ChangeError):  # a choice in both
        build_statement(MAYA, "laptop", "version-laptop-v2", "idea-laptop-i1", "s", "r",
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
    assert ("choice-laptop-drag", "choice-laptop-calendar") in links_in(laptop, "PART_OF")
    assert ("choice-laptop-calendar", "version-laptop-v1") in links_in(laptop, "PART_OF")
    assert len(links_in(laptop, "SIGNED_BY")) == 1
    version = next(i for i in snap(laptop)["items"] if i["id"] == "version-laptop-v1")
    assert version["fields"]["sentence"] == "volunteers use an app"
    assert version["fields"]["reason"] == "the first plan"
    assert version["fields"]["at"] == laptop.own_records()[0]["at"]  # the record's own time
    assert version["fields"]["created_by"] == MAYA


def test_a_later_version_replaces_and_each_choice_stays_or_goes(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    out = world.submit(laptop, second())
    assert out.outcome == "accepted", out
    assert links_in(laptop, "REPLACES") == [("version-laptop-v2", "version-laptop-v1")]
    assert sorted(links_in(laptop, "DROPS")) == [("version-laptop-v2", "choice-laptop-calendar"),
                                                 ("version-laptop-v2", "choice-laptop-signin")]
    assert ("choice-laptop-matching", "version-laptop-v2") in links_in(laptop, "PART_OF")
    assert ("choice-laptop-texts", "version-laptop-v2") in links_in(laptop, "PART_OF")
    assert len(kinds_in(laptop, "Person")) == 1  # Maya is added once, not twice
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
    out = laptop.submit_change(MAYA, text, assertion, world.credential())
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
    assert out.headline == "a helper cannot sign a change of mind"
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
    assert arrivals[0].headline == "a helper cannot sign a change of mind"
    why = refusal_of(cloud, arrivals[0])
    assert why["headline"] == "a helper cannot sign a change of mind"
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
    for n, args in enumerate(({"assertion": world.sign(text, other),
                               "credential": world.credential(other)},
                              {"assertion": world.sign(text, other)}), 1):
        assert cloud.receive(world.forge(1, text, **args)).outcome == "refused"
        break
    assert kinds_in(cloud, "Version") == []
    assert refusal_id_for("laptop", 1) in kinds_in(cloud, "Refusal")


def test_one_changed_letter_after_signing_is_refused(world):
    text = first()
    changed = text.replace("volunteers use an app", "volunteers use an apq")
    assert changed != text and passkeys.is_canonical(changed.encode())
    laptop = world.open(world.laptop)
    out = laptop.submit_change(MAYA, changed, world.sign(text), world.credential())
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
    out = laptop.submit_change(MAYA, two, signed_for_one, world.credential())
    assert out.outcome == "refused"
    assert out.headline == "the passkey signature does not match this change"
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    arrival = cloud.receive(world.forge(2, two, assertion=signed_for_one))
    assert arrival.outcome == "refused"
    assert kinds_in(cloud, "Version") == ["version-laptop-v1"]


def test_a_statement_naming_another_person_or_copy_is_refused(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    for text in (first(person="theo"), first(copy="cloud")):
        out = world.submit(laptop, text)
        assert out.outcome in ("invalid", "refused"), out
    assert kinds_in(laptop, "Version") == []
    theo = first(person="theo")
    arrival = cloud.receive(world.forge(1, theo))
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
    missing = second(stays=(), goes=("choice-laptop-calendar", "choice-laptop-signin"))
    out = world.submit(laptop, missing)
    assert out.outcome == "invalid", out
    assert "choice-laptop-matching" in out.reason and "neither stays nor goes" in out.reason
    assert kinds_in(laptop, "Version") == ["version-laptop-v1"]


def test_a_statement_naming_a_choice_twice_is_invalid(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    for kw in ({"stays": ("choice-laptop-matching", "choice-laptop-matching")},
               {"goes": ("choice-laptop-calendar", "choice-laptop-signin",
                         "choice-laptop-matching")}):
        with pytest.raises(ChangeError):  # the builder will not make it
            second(**kw)
    # a text made by hand, signed by Maya's passkey
    d = json.loads(second())
    d["stays"] = ["choice-laptop-matching", "choice-laptop-matching"]
    text = json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    out = world.submit(laptop, text)
    assert out.outcome == "invalid" and "twice" in out.reason
    both = dict(d, stays=["choice-laptop-matching"], goes=["choice-laptop-calendar",
                "choice-laptop-signin", "choice-laptop-matching"])
    out = world.submit(laptop, json.dumps(both, sort_keys=True, separators=(",", ":")))
    assert out.outcome == "invalid"
    assert kinds_in(laptop, "Version") == ["version-laptop-v1"]


def test_other_statements_that_do_not_fit_the_graph_are_invalid(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    cases = {
        "a version id already taken": second().replace("version-laptop-v2", "version-laptop-v1", 1),
        "a version id with another copy's name": second(version="version-cloud-v2"),
        "a choice that is not part of the replaced version": second(
            stays=("choice-laptop-matching", "choice-laptop-texts"),
            goes=("choice-laptop-calendar", "choice-laptop-signin")),
        "a new choice under a choice that is gone": second(
            adds=[("choice-laptop-x", "choice-laptop-calendar", "x")]),
        "an unknown idea": build_statement(MAYA, "laptop", "version-laptop-v2", "idea-laptop-zz",
                                           "s", "r", "version-laptop-v1",
                                           ["choice-laptop-matching"],
                                           ["choice-laptop-calendar", "choice-laptop-signin"], []),
        "a replaced version that is not a version": second().replace("version-laptop-v1",
                                                                      "choice-laptop-calendar"),
        "a second first version of the idea": first(version="version-laptop-v9"),
    }
    with pytest.raises(ChangeError):  # one id for two things is refused before it is signed
        second(adds=[("choice-laptop-matching", "version-laptop-v2", "dup")])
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
    data = (f'helper = "{MAYA}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    store_helper_key(copy, MAYA, carrier)
    text = first()
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        out = gk.submit_change(MAYA, text, pk.assertion(text.encode(), ORIGIN),
                               passkeys.b64u_encode(pk.credential_id))
        assert out.outcome == "invalid" and "no [signed] table" in out.reason


def test_a_person_with_no_carrier_key_on_this_copy_is_refused(world):
    cloud = world.open(world.cloud)  # Maya's carrier key is only on the laptop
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
    action = dict(entry["record"]["action"], statement=stmt.replace("shift app", "shift apq"))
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
    code = cli.main(["change-draft", str(world.laptop), "--person", MAYA,
                     "--replaces", "version-laptop-v1", "--sentence", "by text message",
                     "--reason", "no app", "--goes", "choice-laptop-calendar", "--goes",
                     "choice-laptop-signin", "--add", "texts"])
    out = capsys.readouterr().out
    assert code == 0, out
    drafts = list((Path(world.laptop) / "drafts").glob("version-laptop-*.json"))
    assert len(drafts) == 1
    text = json.loads(drafts[0].read_text())["statement"]
    assert text in out
    st = parse_statement(text)
    assert st.replaces == "version-laptop-v1" and st.stays == ("choice-laptop-matching",)
    assert st.goes == ("choice-laptop-calendar", "choice-laptop-signin")
    assert st.adds[0].title == "texts" and st.adds[0].parent == st.version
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
    code = cli.main(["change-draft", str(world.laptop), "--person", MAYA,
                     "--replaces", "version-laptop-v1", "--sentence", "s", "--reason", "r",
                     "--goes", "choice-laptop-nope"])
    assert code == 1
    assert not (Path(world.laptop) / "drafts").exists()


# ---- the example team, sorted by the cloud copy; the preview -----------------------------------

def seed_example(world, laptop):
    """Maya signs versions 1 and 2 of the volunteer shift app; the rest of the example is
    written by an ordinary helper (Choices, Work, Files, Agents and Heard items only)."""
    from gatekeeper import team_example as ex
    ids = {name: f"choice-laptop-{cid.replace('-', '')}" for cid, name in ex.CHOICES}
    by_id = {cid: ids[name] for cid, name in ex.CHOICES}
    v1, v2, idea = "version-laptop-v1", "version-laptop-v2", "idea-laptop-shiftapp"
    adds = []
    for child, parent in ex.PART_OF:
        if parent == ex.VERSION_1 and child in by_id:
            adds.append((by_id[child], v1, dict(ex.CHOICES)[child]))
    adds += [(by_id[c], by_id[p], dict(ex.CHOICES)[c]) for c, p in ex.PART_OF if p in by_id
             and p != ex.VERSION_1 and (c, p) not in [(a, b) for a, b in ex.PART_OF
                                                       if b == ex.VERSION_2]]
    text1 = build_statement(MAYA, "laptop", v1, idea, "volunteers use an app", "the first plan",
                            "", (), (), adds, "volunteer shift app")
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
    link("NEEDS", by_id["reminders"], by_id["google-sign-in"])
    for aid, *_ in ex.AGENTS:
        h = helper({"action": "add_item", "kind": "Heard", "fields": {}})
        link("OF", h, v1)
        link("HEARD", agents[aid], h)
    goes = [by_id["calendar-view"], by_id["google-sign-in"]]
    stays = [by_id[c] for c in ("shift-matching", "dashboard", "reminders", "groundwork")]
    text2 = build_statement(MAYA, "laptop", v2, idea, ex.VERSION_2_SENTENCE,
                            "volunteers will not install an app", v1, stays, goes,
                            [(by_id["texts"], v2, "texts")])
    assert world.submit(laptop, text2).outcome == "accepted"
    for aid, *_ in ex.AGENTS:
        if aid != "theo-codex-1":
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
        "Priya's first Claude Code helper": "stop", "Theo's first Codex helper": "stop",
        "Priya's second Claude Code helper": "warning", "Maya's OpenCode helper": "warning",
        "Theo's second Codex helper": "carry on"}


def test_the_preview_is_what_if_and_saves_nothing(world, tmp_path):
    from gatekeeper import sorting
    laptop = world.open(world.laptop)
    v2, by_id = seed_example(world, laptop)
    draft = build_statement(MAYA, "laptop", "version-laptop-v3", "idea-laptop-shiftapp",
                            "no dashboard either", "it can wait", v2,
                            [by_id[c] for c in ("shift-matching", "reminders", "groundwork",
                                                "texts")], [by_id["dashboard"]], [])
    before, own_before = snap(laptop), len(laptop.own_records())
    preview = laptop.preview_change(draft)
    assert same_snapshot(snap(laptop), before)
    assert len(laptop.own_records()) == own_before  # no record was written for a preview
    laptop.close()
    import relate
    conn = relate.connect(str(Path(world.laptop) / "graph"))
    try:
        direct = sorting.what_if(conn, v2, "no dashboard either", [by_id["dashboard"]])
    finally:
        conn.close()
    assert preview == direct
    assert answers(preview)["Priya's second Claude Code helper"][0] == "stop"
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

def test_a_newer_slip_with_another_passkey_stops_older_changes_verifying(world):
    laptop = world.open(world.laptop)
    world.submit(laptop, first())
    laptop.close()
    other = passkeys.SoftwarePasskey()
    _, carrier_pub = keys.generate_keypair()
    newer = (f'helper = "{MAYA}"\nversion = 2\nkey = "{keys.public_key_b64(world.carrier.public_key())}"\n'
             'copy = "laptop"\n'
             f'passkey = "{passkeys.b64u_encode(other.public_key_spki_der)}"\n'
             f'credential = "{passkeys.b64u_encode(other.credential_id)}"\n'
             f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()
    install_slip(Copy.open(world.laptop), newer, keys.sign(world.owner, newer))
    from gatekeeper.gatekeeper import GatekeeperError
    with pytest.raises(GatekeeperError, match="current slip"):
        Gatekeeper.open(world.laptop, lock_attempts=2, lock_wait=0.05)


def test_a_slip_origin_with_a_default_port_is_refused():
    pk = passkeys.SoftwarePasskey()
    _, pub = keys.generate_keypair()
    for origin in ("http://localhost:80", "https://localhost:443"):
        with pytest.raises(slips.SlipError, match="default port"):
            slips.person_slip_text(MAYA, keys.public_key_b64(pub), "laptop",
                                   passkeys.b64u_encode(pk.public_key_spki_der),
                                   passkeys.b64u_encode(pk.credential_id), origin,
                                   load_kinds(TEAM_FILE))
    for origin in ("http://localhost:443", "https://localhost:80", "http://localhost"):
        slips.person_slip_text(MAYA, keys.public_key_b64(pub), "laptop",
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
