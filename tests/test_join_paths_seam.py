"""The seam of the three ways to join (the `join_paths` switch): the key id that covers the owner key and the invite, the
install line, reading a pasted line, the invite file in the shared folder, the person an invite is bound to, the
no-project home, and the switch. Everything is offline, in `tmp_path`; no process is started."""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gatekeeper import invitecodes, keys, switches
from gatekeeper.invitecodes import JoinError, JoinHome
from gatekeeper.name import PRODUCT_NAME

REPO = Path(__file__).resolve().parents[1]
KINDS = "a" * 64
INVITE = "0123456789abcdef"
COPY = "emma-laptop"
LOGIN = "emma-gh"
PERSON = "emma"


def pub_b64():
    return keys.public_key_b64(keys.generate_keypair()[1])


_OWNER_PUBLIC = keys.generate_keypair()[1]
OWNER_B64 = keys.public_key_b64(_OWNER_PUBLIC)


def code_for(kinds=KINDS, copy=COPY, invite=INVITE, owner=_OWNER_PUBLIC):
    return invitecodes.make_code(owner, kinds, copy, invite)


CODE = code_for()
OTHER_CODE = code_for(invite="fedcba9876543210", copy="sam-laptop")


def stamp(delta=timedelta(0)):
    return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the key id (v2) ---------------------------------------------------------------------------------

def v2(owner_b64, invite, copy, kinds, helper_b64, github=None):
    parts = ["relate-join-request-v2", owner_b64, invite, copy, kinds, helper_b64]
    if github is not None:
        parts += [github["person"], github["person_key"], github["github"]]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def v1(helper_b64, github=None):
    if github is None:
        return keys.key_id(invitecodes.public_from_b64(helper_b64))
    parts = ["relate-join-request-v1", helper_b64, github["person"], github["person_key"], github["github"]]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def github_part(helper_b64):
    return {"person": PERSON, "person_key": pub_b64(), "github": LOGIN}


def test_request_id_is_the_v2_formula_without_github():
    helper = pub_b64()
    got = invitecodes.request_id(helper, None, owner_b64=OWNER_B64, invite=INVITE, copy=COPY, kinds_sha256=KINDS)
    assert got == v2(OWNER_B64, INVITE, COPY, KINDS, helper)
    assert len(got) == 16 and set(got) <= set("0123456789abcdef")


def test_request_id_is_the_v2_formula_with_github():
    helper = pub_b64()
    gh = github_part(helper)
    got = invitecodes.request_id(helper, gh, owner_b64=OWNER_B64, invite=INVITE, copy=COPY, kinds_sha256=KINDS)
    assert got == v2(OWNER_B64, INVITE, COPY, KINDS, helper, gh)


@pytest.mark.parametrize("field,other", [
    ("owner_b64", pub_b64()), ("invite", "fedcba9876543210"), ("copy", "sam-laptop"), ("kinds_sha256", "b" * 64)])
def test_request_id_changes_with_each_thing_it_covers(field, other):
    helper = pub_b64()
    base = dict(owner_b64=OWNER_B64, invite=INVITE, copy=COPY, kinds_sha256=KINDS)
    a = invitecodes.request_id(helper, None, **base)
    b = invitecodes.request_id(helper, None, **{**base, field: other})
    assert a != b


def test_request_id_v1_is_the_old_formula_and_differs_from_v2():
    helper = pub_b64()
    gh = github_part(helper)
    assert invitecodes.request_id_v1(helper, None) == v1(helper)
    assert invitecodes.request_id_v1(helper, gh) == v1(helper, gh)
    new = invitecodes.request_id(helper, gh, owner_b64=OWNER_B64, invite=INVITE, copy=COPY, kinds_sha256=KINDS)
    assert new != invitecodes.request_id_v1(helper, gh)


# ---- request_problem ---------------------------------------------------------------------------------

def request(key_id=None, github=False, helper=None, **over):
    helper = helper or pub_b64()
    gh = github_part(helper) if github else None
    data = {"copy": COPY, "helper": COPY + "-helper", "key": helper, "kinds_sha256": KINDS, "invite": INVITE,
            "made_at": stamp(), **(gh or {})}
    data["key_id"] = key_id if key_id is not None else v2(OWNER_B64, INVITE, COPY, KINDS, helper, gh)
    data.update(over)
    return data


def check(data, owner_b64=OWNER_B64):
    return invitecodes.request_problem(json.dumps(data).encode(), COPY, INVITE, KINDS, owner_b64)


@pytest.mark.parametrize("github", [False, True])
def test_request_problem_accepts_a_v2_request(github):
    data = request(github=github)
    got, key = check(data)
    assert got == data and keys.public_key_b64(key) == data["key"]


@pytest.mark.parametrize("github", [False, True])
def test_request_problem_refuses_a_v1_request_with_the_older_version_line(github):
    helper = pub_b64()
    gh = github_part(helper) if github else None
    data = request(key_id=v1(helper, gh), github=github, helper=helper)
    if github:
        data.update(gh)
    with pytest.raises(JoinError) as e:
        check(data)
    assert str(e.value) == (f"the join request for {COPY} was made by an older version of join; the other machine "
                            "must be on the same release as this one. It is ignored")


def test_request_problem_refuses_a_mismatched_id_with_todays_message():
    with pytest.raises(JoinError) as e:
        check(request(key_id="0" * 16))
    assert "states a key id that is not what its fields give" in str(e.value)
    assert "older version" not in str(e.value)


def test_request_problem_refuses_an_id_made_for_another_owner_key():
    data = request(key_id=v2(pub_b64(), INVITE, COPY, KINDS, pub_b64()))
    with pytest.raises(JoinError):
        check(data)
    good = request()
    with pytest.raises(JoinError):
        check(good, owner_b64=pub_b64())   # the planted-invite case: this owner never computes that id


# ---- the install line ---------------------------------------------------------------------------------

def test_install_url_is_in_install_sh_line_3_and_the_readme():
    assert invitecodes.INSTALL_URL == "https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh"
    assert invitecodes.INSTALL_URL in (REPO / "install.sh").read_text(encoding="utf-8").splitlines()[2]
    assert invitecodes.INSTALL_URL in (REPO / "README.md").read_text(encoding="utf-8")


def test_install_line_without_the_github_part():
    assert invitecodes.install_line(CODE, PERSON, {}) == f"curl -fsSL {invitecodes.INSTALL_URL} | bash -s -- --join {CODE}"
    assert invitecodes.install_line(CODE, PERSON, {"github": None}).endswith(f"--join {CODE}")


def test_install_line_with_the_github_part():
    want = f"curl -fsSL {invitecodes.INSTALL_URL} | bash -s -- --join {CODE} --github {LOGIN} --person {PERSON}"
    assert invitecodes.install_line(CODE, "ignored-name", {"github": LOGIN, "person": PERSON}) == want
    # as `invite_line` does: without a stored person the invite's name stands in
    assert invitecodes.install_line(CODE, "sam", {"github": LOGIN}).endswith(f"--github {LOGIN} --person sam")


# ---- parse_join_line ----------------------------------------------------------------------------------

JOIN = "~/Relate/join"
INSTALL = f"curl -fsSL {invitecodes.INSTALL_URL} | bash -s -- --join"
NONE = {"code": CODE, "github": None, "person": None, "copy": COPY, "owner": None}
WITH = {"code": CODE, "github": LOGIN, "person": PERSON, "copy": COPY, "owner": None}

ACCEPTED = [
    ("bare code", CODE, NONE),
    ("bare code, white space around", f"  \n{CODE}\t \n", NONE),
    ("join line", f"{JOIN} {CODE}", NONE),
    ("join line, absolute path", f"/Users/sam/Relate/join {CODE}", NONE),
    ("join line, relative path", f"./join {CODE}", NONE),
    ("join line, quoted path with a space", f"'/Users/sam/My Relate/join' {CODE}", NONE),
    ("join line, github then person", f"{JOIN} {CODE} --github {LOGIN} --person {PERSON}", WITH),
    ("join line, person then github", f"{JOIN} {CODE} --person {PERSON} --github {LOGIN}", WITH),
    ("join line, = form", f"{JOIN} {CODE} --github={LOGIN} --person={PERSON}", WITH),
    ("join line, = form, person first", f"{JOIN} {CODE} --person={PERSON} --github={LOGIN}", WITH),
    ("join line, one flag = and one space", f"{JOIN} {CODE} --github={LOGIN} --person {PERSON}", WITH),
    ("install line", f"{INSTALL} {CODE}", NONE),
    ("install line, github then person", f"{INSTALL} {CODE} --github {LOGIN} --person {PERSON}", WITH),
    ("install line, person then github", f"{INSTALL} {CODE} --person {PERSON} --github {LOGIN}", WITH),
    ("install line, = form", f"{INSTALL} {CODE} --github={LOGIN} --person={PERSON}", WITH),
    ("install line, white space around", f"\n  {INSTALL} {CODE} --github {LOGIN} --person {PERSON}  \n", WITH),
]


@pytest.mark.parametrize("label,text,want", ACCEPTED, ids=[a[0] for a in ACCEPTED])
def test_parse_join_line_accepts(label, text, want):
    assert invitecodes.parse_join_line(text) == want


def test_parse_join_line_names_the_owner_when_the_code_carries_the_owners_copy():
    code = invitecodes.make_code(_OWNER_PUBLIC, KINDS, COPY, INVITE, release="v1.0.0", owner_copy="jonathan-laptop")
    assert invitecodes.parse_join_line(code)["owner"] == "jonathan"   # the owner's person: the copy name without -laptop
    odd = invitecodes.make_code(_OWNER_PUBLIC, KINDS, COPY, INVITE, release="v1.0.0", owner_copy="judge-m2")
    assert invitecodes.parse_join_line(odd)["owner"] == "judge-m2"    # a copy name that is not `<person>-laptop` stays as it is
    assert invitecodes.parse_join_line(CODE)["owner"] is None         # an older code names no owner


def test_parse_join_line_copy_is_the_codes_copy_name():
    assert invitecodes.parse_join_line(OTHER_CODE)["copy"] == "sam-laptop"
    assert invitecodes.parse_join_line(f"{JOIN} {OTHER_CODE}")["code"] == OTHER_CODE


BAD_CHECK = CODE[:-1] + ("0" if CODE[-1] != "0" else "1")
REFUSED = [
    ("empty", ""),
    ("only white space", "  \n\t "),
    ("over 4096 characters", f"{JOIN} {CODE}" + " " * 5000 + f"--github {LOGIN} --person {PERSON}"),
    ("two lines, two codes", f"{CODE}\n{CODE}"),
    ("two lines, a second command", f"{JOIN} {CODE}\nrm -rf ~"),
    ("semicolon", f"{JOIN} {CODE}; rm -rf ~"),
    ("semicolon, spaced", f"{JOIN} {CODE} ; rm -rf ~"),
    ("and and", f"{JOIN} {CODE} && echo hi"),
    ("single and", f"{JOIN} {CODE} &"),
    ("dollar paren", f"{JOIN} {CODE} --person $(id) --github {LOGIN}"),
    ("backticks", f"{JOIN} {CODE} --person `id` --github {LOGIN}"),
    ("redirect out", f"{JOIN} {CODE} > /tmp/x"),
    ("redirect in", f"{JOIN} {CODE} < /tmp/x"),
    ("pipe in a join line", f"{JOIN} {CODE} | cat"),
    ("pipe in a bare code", f"{CODE} | cat"),
    ("two pipes in an install line", f"{INSTALL} {CODE} | cat"),
    ("install line piped to sh", f"curl -fsSL {invitecodes.INSTALL_URL} | sh -s -- --join {CODE}"),
    ("two codes, bare", f"{CODE} {OTHER_CODE}"),
    ("two codes, join line", f"{JOIN} {CODE} {OTHER_CODE}"),
    ("not a join program", f"rm {CODE}"),
    ("unknown flag", f"{JOIN} {CODE} --force"),
    ("unknown flag, = form", f"{JOIN} {CODE} --home=/tmp/x"),
    ("github without person", f"{JOIN} {CODE} --github {LOGIN}"),
    ("person without github", f"{JOIN} {CODE} --person {PERSON}"),
    ("github without person, install line", f"{INSTALL} {CODE} --github {LOGIN}"),
    ("bad login, leading hyphen", f"{JOIN} {CODE} --github -emma --person {PERSON}"),
    ("bad login, double hyphen", f"{JOIN} {CODE} --github pri--ya --person {PERSON}"),
    ("bad login, too long", f"{JOIN} {CODE} --github {'a' * 40} --person {PERSON}"),
    ("bad person, capital", f"{JOIN} {CODE} --github {LOGIN} --person Emma"),
    ("bad person, owner", f"{JOIN} {CODE} --github {LOGIN} --person owner"),
    ("bad person, too long", f"{JOIN} {CODE} --github {LOGIN} --person {'a' * 40}"),
    ("code with a wrong check", f"{JOIN} {CODE[:-1]}{'0' if CODE[-1] != '0' else '1'}"),
    ("not a code", f"{JOIN} hello"),
    ("code from another version", f"{JOIN} " + CODE.replace("rj1.", "rj2.", 1)),
]


@pytest.mark.parametrize("label,text", REFUSED, ids=[r[0] for r in REFUSED])
def test_parse_join_line_refuses(label, text):
    with pytest.raises(JoinError) as e:
        invitecodes.parse_join_line(text)
    assert str(e.value) and "\n" not in str(e.value)   # one plain line


@pytest.mark.parametrize("label,text,flag,says", [
    ("github with no value before person", f"{JOIN} {CODE} --github --person {PERSON}", "--github", "needs a value"),
    ("person with no value at the end", f"{JOIN} {CODE} --github {LOGIN} --person", "--person", "needs a value"),
    ("github twice", f"{JOIN} {CODE} --github {LOGIN} --github {LOGIN} --person {PERSON}", "--github", "twice"),
    ("person twice, = form", f"{JOIN} {CODE} --github {LOGIN} --person={PERSON} --person={PERSON}", "--person", "twice"),
])
def test_parse_join_line_names_the_flag_with_no_value_or_repeated(label, text, flag, says):
    with pytest.raises(JoinError) as e:
        invitecodes.parse_join_line(text)
    assert str(e.value).startswith(flag) and says in str(e.value) and "more than one code" not in str(e.value)
    assert "does not know" not in str(e.value) and "\n" not in str(e.value)


def test_parse_join_line_wrong_check_gives_parse_codes_own_message():
    with pytest.raises(JoinError) as want:
        invitecodes.parse_code(BAD_CHECK)
    for text in (BAD_CHECK, f"{JOIN} {BAD_CHECK}", f"{INSTALL} {BAD_CHECK}"):
        with pytest.raises(JoinError) as got:
            invitecodes.parse_join_line(text)
        assert str(got.value) == str(want.value)


# ---- the invite file ----------------------------------------------------------------------------------

def entry(login=LOGIN, person=PERSON, invite=INVITE, made=None):
    return {"github": login, "person": person, "invite": invite, "created_at": made or stamp()}


def test_invites_dir_and_file_name():
    assert invitecodes.INVITES_DIR == "invites"
    assert invitecodes.invite_file_name("Emma-GH", INVITE) == f"emma-gh.{INVITE}.json"


def test_publish_invite_writes_the_file(tmp_path):
    e = entry(login="Emma-GH")
    path = invitecodes.publish_invite(tmp_path, CODE, e, "jonathan")
    assert path == tmp_path / "invites" / f"emma-gh.{INVITE}.json"
    raw = path.read_bytes()
    want = {"v": 1, "code": CODE, "github": "Emma-GH", "person": PERSON, "owner": "jonathan", "made_at": e["created_at"]}
    assert json.loads(raw) == want
    assert raw == (json.dumps(want, sort_keys=True) + "\n").encode("utf-8") or raw.endswith(b"\n")
    assert [p.name for p in (tmp_path / "invites").iterdir()] == [path.name]   # no temporary file left


def test_publish_invite_owner_may_be_none(tmp_path):
    path = invitecodes.publish_invite(tmp_path, CODE, entry(), None)
    assert json.loads(path.read_bytes())["owner"] is None


def test_publish_invite_same_bytes_is_a_no_op(tmp_path):
    e = entry()
    path = invitecodes.publish_invite(tmp_path, CODE, e, "jonathan")
    os.utime(path, (1_000_000, 1_000_000))
    again = invitecodes.publish_invite(tmp_path, CODE, e, "jonathan")
    assert again == path and path.stat().st_mtime == 1_000_000
    assert [p.name for p in (tmp_path / "invites").iterdir()] == [path.name]


def test_publish_invite_is_add_only(tmp_path):
    path = invitecodes.publish_invite(tmp_path, CODE, entry(), "jonathan")
    before = path.read_bytes()
    with pytest.raises(JoinError):
        invitecodes.publish_invite(tmp_path, CODE, entry(), "someone-else")   # other bytes (the owner differs)
    with pytest.raises(JoinError):
        invitecodes.publish_invite(tmp_path, CODE, entry(made=stamp(timedelta(minutes=-3))), "jonathan")
    assert path.read_bytes() == before
    assert [p.name for p in (tmp_path / "invites").iterdir()] == [path.name]


def test_publish_invite_refuses_a_symlinked_folder(tmp_path):
    shared, elsewhere = tmp_path / "shared", tmp_path / "elsewhere"
    shared.mkdir()
    elsewhere.mkdir()
    (shared / "invites").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(JoinError):
        invitecodes.publish_invite(shared, CODE, entry(), "jonathan")
    assert list(elsewhere.iterdir()) == []


def test_publish_invite_refuses_invites_that_is_not_a_folder(tmp_path):
    (tmp_path / "invites").write_text("x")
    with pytest.raises(JoinError):
        invitecodes.publish_invite(tmp_path, CODE, entry(), "jonathan")


def test_publish_invite_requires_a_github_login(tmp_path):
    with pytest.raises((JoinError, KeyError)):
        invitecodes.publish_invite(tmp_path, CODE, {k: v for k, v in entry().items() if k != "github"}, "jonathan")
    assert not (tmp_path / "invites").exists() or list((tmp_path / "invites").iterdir()) == []


# ---- find_invites -------------------------------------------------------------------------------------

def plant(shared, code=CODE, name=None, raw=None, **over):
    """A valid invite file in `shared/invites/` (the file name made from its own login and code), with `over` changing fields."""
    data = {"v": 1, "code": code, "github": LOGIN, "person": PERSON, "owner": "jonathan", "made_at": stamp(), **over}
    folder = shared / "invites"
    folder.mkdir(exist_ok=True)
    if name is None:
        login = data["github"] if isinstance(data["github"], str) else "x"
        name = invitecodes.invite_file_name(login, invitecodes.parse_code(code)["invite"])
    (folder / name).write_bytes(raw if raw is not None else (json.dumps(data, sort_keys=True) + "\n").encode())
    return folder / name, data


def found(shared, login=LOGIN, kinds=KINDS):
    return invitecodes.find_invites(shared, login, kinds)


def test_find_invites_answers_the_documented_shape(tmp_path):
    path, data = plant(tmp_path)
    [got] = found(tmp_path)
    assert {k: got[k] for k in ("code", "github", "person", "owner", "made_at", "copy", "invite")} == {
        "code": CODE, "github": LOGIN, "person": PERSON, "owner": "jonathan", "made_at": data["made_at"],
        "copy": COPY, "invite": INVITE}
    assert set(got) == {"code", "github", "person", "owner", "made_at", "copy", "invite", "file"}
    assert str(got["file"]).endswith(path.name)


def test_find_invites_with_no_folder_or_an_empty_one(tmp_path):
    assert found(tmp_path) == []
    (tmp_path / "invites").mkdir()
    assert found(tmp_path) == []


def test_find_invites_matches_the_login_in_any_case(tmp_path):
    plant(tmp_path, github="Emma-GH", name=invitecodes.invite_file_name("Emma-GH", INVITE))
    for login in ("emma-gh", "EMMA-GH", "Emma-Gh"):
        assert len(found(tmp_path, login)) == 1
    assert found(tmp_path, "someone-else") == []


def test_find_invites_owner_null_and_a_person_are_both_kept(tmp_path):
    plant(tmp_path, owner=None)
    plant(tmp_path, code=OTHER_CODE, owner="jonathan")
    assert {i["owner"] for i in found(tmp_path)} == {None, "jonathan"}


def test_find_invites_newest_first(tmp_path):
    code_b, code_c = code_for(invite="1111111111111111"), code_for(invite="2222222222222222")
    plant(tmp_path, made_at=stamp(timedelta(minutes=-30)))
    plant(tmp_path, code=code_b, made_at=stamp(timedelta(minutes=-5)))
    plant(tmp_path, code=code_c, made_at=stamp(timedelta(minutes=-60)))
    got = found(tmp_path)
    assert [i["invite"] for i in got] == ["1111111111111111", INVITE, "2222222222222222"]
    assert [i["made_at"] for i in got] == sorted((i["made_at"] for i in got), reverse=True)


def test_find_invites_a_little_ahead_of_the_clock_is_kept(tmp_path):
    plant(tmp_path, made_at=stamp(timedelta(minutes=2)))
    assert len(found(tmp_path)) == 1


def test_find_invites_skips_a_symlinked_file(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    real, _ = plant(elsewhere)
    (tmp_path / "invites").mkdir()
    (tmp_path / "invites" / real.name).symlink_to(real)
    assert found(tmp_path) == []


def test_find_invites_skips_a_symlinked_folder(tmp_path):
    shared, elsewhere = tmp_path / "shared", tmp_path / "elsewhere"
    shared.mkdir()
    elsewhere.mkdir()
    (elsewhere / "invites").mkdir()
    plant(elsewhere)
    (shared / "invites").symlink_to(elsewhere / "invites", target_is_directory=True)
    assert found(shared) == []


def test_find_invites_skips_an_oversize_file(tmp_path):
    data = {"v": 1, "code": CODE, "github": LOGIN, "person": PERSON, "owner": None, "made_at": stamp()}
    raw = json.dumps(data).encode() + b" " * (invitecodes.SMALL + 1)
    plant(tmp_path, raw=raw)
    assert found(tmp_path) == []


def test_find_invites_skips_other_kinds(tmp_path):
    plant(tmp_path, code=code_for(kinds="b" * 64))
    assert found(tmp_path) == []
    assert len(found(tmp_path, kinds="b" * 64)) == 1


def test_find_invites_skips_a_folder_a_non_json_file_and_unreadable_json(tmp_path):
    plant(tmp_path)
    folder = tmp_path / "invites"
    (folder / "a-folder.json").mkdir()
    (folder / "notes.txt").write_text("hello")
    plant(tmp_path, name="broken.json", raw=b"{not json")
    plant(tmp_path, name="array.json", raw=b"[]")
    plant(tmp_path, name="binary.json", raw=b"\xff\xfe\x00")
    assert len(found(tmp_path)) == 1


BAD_FIELDS = [
    ("v is 2", {"v": 2}),
    ("v missing", {"v": None}),
    ("v is text", {"v": "1"}),
    ("code is not a code", {"code": "rj1.nonsense"}),
    ("code has a wrong check", {"code": BAD_CHECK}),
    ("github is another login", {"github": "someone-else"}),
    ("github is not a login", {"github": "-bad"}),
    ("github is not text", {"github": 5}),
    ("person is not a name", {"person": "Emma"}),
    ("person is owner", {"person": "owner"}),
    ("person missing", {"person": None}),
    ("owner is not a name", {"owner": "Jonathan You"}),
    ("owner is a number", {"owner": 7}),
    ("made_at has a space", {"made_at": "2026-12-09 10:00:00"}),
    ("made_at has an offset", {"made_at": "2026-12-09T10:00:00+00:00"}),
    ("made_at has fractions", {"made_at": "2026-12-09T10:00:00.5Z"}),
    ("made_at is a number", {"made_at": 1_700_000_000}),
    ("made_at is empty", {"made_at": ""}),
    ("made_at is an hour ahead", {"made_at": stamp(timedelta(hours=1))}),
]


@pytest.mark.parametrize("label,over", BAD_FIELDS, ids=[b[0] for b in BAD_FIELDS])
def test_find_invites_skips_a_bad_field_and_never_raises(tmp_path, label, over):
    # the file name is the right one for the code and login it carries, so only the field itself is wrong
    name = invitecodes.invite_file_name(LOGIN, INVITE)
    data = {"v": 1, "code": CODE, "github": LOGIN, "person": PERSON, "owner": "jonathan", "made_at": stamp(), **over}
    plant(tmp_path, name=name, raw=(json.dumps({k: v for k, v in data.items() if v is not None}) + "\n").encode())
    assert found(tmp_path) == []


def test_find_invites_skips_a_file_name_that_does_not_match(tmp_path):
    plant(tmp_path, name=invitecodes.invite_file_name(LOGIN, "fedcba9876543210"))   # another invite's name
    plant(tmp_path, code=OTHER_CODE, name="emma-gh.json")
    plant(tmp_path, code=code_for(invite="1111111111111111"), name="other-login.1111111111111111.json")
    assert found(tmp_path) == []


def test_find_invites_one_bad_file_does_not_hide_a_good_one(tmp_path):
    plant(tmp_path, made_at=stamp(timedelta(hours=1)), code=OTHER_CODE)
    plant(tmp_path)
    assert [i["invite"] for i in found(tmp_path)] == [INVITE]


# ---- person_problem -----------------------------------------------------------------------------------

def test_person_problem_passes_the_same_person_and_does_nothing_without_one(tmp_path):
    home = JoinHome(tmp_path)
    assert invitecodes.person_problem({"person": PERSON}, PERSON, home, COPY) is None
    assert invitecodes.person_problem({"person": "anyone"}, None, home, COPY) is None
    assert invitecodes.person_problem({}, None, home, COPY) is None


@pytest.mark.parametrize("data,got", [({"person": "sam"}, "sam"), ({}, "no person"), ({"person": None}, "no person"),
                                      ({"person": "Emma"}, "Emma")])
def test_person_problem_refuses_another_person_or_none(tmp_path, data, got):
    home = JoinHome(tmp_path)
    with pytest.raises(JoinError) as e:
        invitecodes.person_problem(data, PERSON, home, COPY)
    assert str(e.value) == (f"This invite is for the person {PERSON}, but the request names {got}. Nothing was signed. "
                            f"Delete {home.requests / (COPY + '.json')} and ask them to run join again with the line as sent.")


# ---- the no-project home -------------------------------------------------------------------------------

def test_projectless_home_follows_home(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    monkeypatch.setenv("HOME", str(a))
    first = invitecodes.projectless_home()
    monkeypatch.setenv("HOME", str(b))
    second = invitecodes.projectless_home()
    assert first == a / ".local" / "share" / PRODUCT_NAME / "no-project"
    assert second == b / ".local" / "share" / PRODUCT_NAME / "no-project"
    assert first.parts[-4:] == (".local", "share", PRODUCT_NAME, "no-project")
    assert not first.exists() and not a.exists()   # it only names the path


# ---- the switch ----------------------------------------------------------------------------------------

def test_the_switch_is_shipped_on_and_near_last():
    shipped = json.loads(switches.FILE.read_text(encoding="utf-8"))
    assert shipped["join_paths"] is True
    assert list(shipped)[-13:-6] == ["work_list", "no_double_take", "judge_path", "notes_writer", "pins", "product_drawn", "fresh_helper"] and list(shipped)[-6:] == ["part_reports", "pins_options", "product_live", "signin_lines", "app_setup", "tabs_seven"]   # these seven are the last but five (all on); the part reports' switch (off), the design options' switch (on), the product going live and the sign-in lines' switches (off), the app setup switch (off) and `tabs_seven` (on) are the last six
    assert len((switches.FILE.read_text(encoding="utf-8")).strip().splitlines()) == 1   # the one-line form


def test_the_environment_turns_the_switch_on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "join_paths")
    assert switches.is_on("join_paths") is True


def test_join_paths_off_fixture_keeps_it_off_and_the_rest_as_shipped(join_paths_off):
    assert os.environ.get("RELATE_SWITCHES_ON") is None
    assert switches.is_on("join_paths") is False
    shipped_others = json.loads(switches.FILE.read_text(encoding="utf-8"))
    assert shipped_others["join_paths"] is False and shipped_others["invite"] is True   # the fixture's own file, not the shipped one
