"""The server side of the Invite panel's answers for the switch `join_paths`: the invite file written when an invite is
made, `install_line` and `published` in the answers, and the problem for a request from another person.
With the switch off every answer is exactly as it was. Nothing here starts a page server or a browser."""

import json

import pytest

from gatekeeper import invitecodes, invites, invitewrites, join, keys
from test_invites import entry_of, world  # noqa: F401

OLD_MAKE_KEYS = {"name", "code", "line", "made_at"}
OLD_STATE_KEYS = {"name", "github", "person", "status", "key_id", "asked_at", "problem", "line", "admit"}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "join_paths")


def invite_file(world, github, code):
    return world.oh.shared / invitecodes.INVITES_DIR / invitecodes.invite_file_name(github, join.parse_code(code)["invite"])


def test_p1_with_a_login_make_writes_the_invite_file_and_answers_the_install_line(world, on):  # noqa: F811
    got = invites.make(world.oh.root, "emma", github="emma-gh")
    assert set(got) == OLD_MAKE_KEYS | {"install_line", "published"}
    entry = entry_of(world, got["name"])
    assert got["install_line"] == invitecodes.install_line(got["code"], got["name"], entry)
    assert got["install_line"].endswith(" --github emma-gh --person emma") and got["published"] is True
    path = invite_file(world, "emma-gh", got["code"])
    data = json.loads(path.read_text())
    assert data["code"] == got["code"] and data["github"] == "emma-gh" and data["person"] == "emma"
    assert data["owner"] == "jonathan"   # the owner's person in the saved start.json of the test world


def test_p1_without_a_login_nothing_is_written_and_the_install_line_has_no_github_part(world, on):  # noqa: F811
    got = invites.make(world.oh.root, "matthew-codex-1")
    assert got["published"] is False and "--github" not in got["install_line"] and "--person" not in got["install_line"]
    assert got["install_line"] == invitecodes.install_line(got["code"], got["name"], entry_of(world, got["name"]))
    assert not (world.oh.shared / invitecodes.INVITES_DIR).exists()


def test_p1_an_error_writing_the_invite_file_never_fails_the_invite(world, on):  # noqa: F811
    (world.oh.shared / invitecodes.INVITES_DIR).write_text("a file where the folder should be\n")
    got = invites.make(world.oh.root, "emma", github="emma-gh")
    assert got["published"] is False and got["install_line"] and entry_of(world, got["name"])["github"] == "emma-gh"


def test_p2_state_reports_the_install_line_and_published_per_invite(world, on):  # noqa: F811
    with_login = invites.make(world.oh.root, "emma", github="emma-gh")
    plain = invites.make(world.oh.root, "matthew")
    got = {d["name"]: d for d in invites.state(world.oh.root)}
    assert set(got[with_login["name"]]) == OLD_STATE_KEYS | {"install_line", "published"}
    assert got[with_login["name"]]["install_line"] == with_login["install_line"] and got[with_login["name"]]["published"] is True
    assert got["matthew"]["install_line"] == plain["install_line"] and got["matthew"]["published"] is False
    invite_file(world, "emma-gh", with_login["code"]).unlink()
    assert {d["name"]: d["published"] for d in invites.state(world.oh.root)}[with_login["name"]] is False


def test_p3_off_every_answer_is_exactly_todays(world, join_paths_off):  # noqa: F811
    got = invites.make(world.oh.root, "emma", github="emma-gh")
    assert set(got) == OLD_MAKE_KEYS and got["line"] == f"{join.script_line()} {got['code']} --github emma-gh --person emma"
    assert not (world.oh.shared / invitecodes.INVITES_DIR).exists()
    assert all(set(d) == OLD_STATE_KEYS for d in invites.state(world.oh.root))
    page = invitewrites.InviteWrites(world.oh.copy, "jonathan")
    status, listed = page.get()
    assert status == 200 and all(set(d) == OLD_STATE_KEYS for d in listed["invites"])
    status, made = page.make({"name": "matthew"})
    assert status == 201 and set(made) == OLD_MAKE_KEYS


def test_the_page_routes_carry_the_new_fields_through_whole(world, on):  # noqa: F811
    page = invitewrites.InviteWrites(world.oh.copy, "jonathan")
    status, made = page.make({"name": "emma", "github": "emma-gh"})
    assert status == 201 and made["published"] is True and "--github emma-gh" in made["install_line"]
    status, listed = page.get()
    assert status == 200 and listed["invites"][0]["install_line"] == made["install_line"] and listed["invites"][0]["published"] is True


def plant_github_request(world, name, **over):
    """A request from a login with a person, as a joining machine writes it (the person's carrier key is any key)."""
    entry = entry_of(world, name)
    _private, public = keys.generate_keypair()
    _p, person_key = keys.generate_keypair()
    data = {"copy": name, "helper": name + "-helper", "key": keys.public_key_b64(public), "kinds_sha256": entry["kinds_sha256"],
            "invite": entry["invite"], "made_at": "2026-12-03T00:00:00Z", "person": "emma", "person_key": keys.public_key_b64(person_key),
            "github": "emma-gh", **over}
    data["key_id"] = world.request_id_of(data, {f: data[f] for f in invitecodes.GITHUB_FIELDS})
    join.atomic_write(world.oh.shared / "joins" / f"{name}.json", json.dumps(data).encode())


def test_p4_a_request_naming_another_person_gives_the_new_problem(world, on):  # noqa: F811
    made = invites.make(world.oh.root, "emma", github="emma-gh")
    plant_github_request(world, made["name"], person="jonathan")
    got = invites.state(world.oh.root)[0]
    assert got["status"] == "asked"
    assert got["problem"] == invites.PROBLEM_WRONG_PERSON.format(expected="emma", got="jonathan")
    plant_github_request(world, made["name"])   # the right person: no problem
    assert invites.state(world.oh.root)[0]["problem"] == ""
    assert invites._person_problem({}, "emma") == invites.PROBLEM_WRONG_PERSON.format(expected="emma", got="no person")
    assert invites._person_problem({"person": "x"}, None) == ""


def test_p4_off_the_person_is_not_checked_in_state(world, join_paths_off):  # noqa: F811
    made = invites.make(world.oh.root, "emma", github="emma-gh")
    plant_github_request(world, made["name"], person="jonathan")
    assert invites.state(world.oh.root)[0]["problem"] == ""
