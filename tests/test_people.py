"""People as signers: the owner's key under a passphrase, a person's slip (a passkey), admitting
a person, and the kinds only a signed change may write (docs/slips.md, docs/kinds.md)."""

import base64
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import cli, keys, passkeys, slips
from gatekeeper.copy import Copy, init_copy, install_slip, load_slipbook, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.slips import SlipError, parse_grant, parse_slip, sign_slip

REPO = Path(__file__).resolve().parent.parent
TEAM_FILE = REPO / "kinds" / "team.toml"
TEAM = load_kinds(TEAM_FILE)
ORIGIN = "http://localhost:8765"


def b64(key) -> str:
    return base64.b64encode(keys._raw(key)).decode("ascii")


def person_text(passkey=None, credential=None, origin=ORIGIN, with_key=True, with_copy=True,
                drop=(), name="jonathan", allow=("add Choice (text, title)",)) -> str:
    pk = passkey or passkeys.SoftwarePasskey()
    lines = [f'helper = "{name}"', "version = 1"]
    if with_key:
        lines.append(f'key = "{b64(keys.generate_keypair()[1])}"')
    if with_copy:
        lines.append('copy = "laptop"')
    lines += [f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"',
              f'credential = "{passkeys.b64u_encode(credential or pk.credential_id)}"',
              f'origin = "{origin}"']
    lines = [ln for ln in lines if ln.split(" = ")[0] not in drop]
    return "\n".join(lines) + "\nallow = [" + ", ".join(f'"{a}"' for a in allow) + "]\n"


# ---- the owner's key under a passphrase ---------------------------------------------

def test_encrypted_key_round_trip_and_file_shape(tmp_path):
    private, _ = keys.generate_keypair()
    path = tmp_path / "owner.key"
    keys.save_private_key(private, path, "correct horse")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert keys.is_encrypted(path)
    doc = json.loads(path.read_text())
    assert doc["format"] == keys.ENCRYPTED_FORMAT and doc["kdf"] == "scrypt"
    assert (doc["n"], doc["r"], doc["p"]) == (2 ** 15, 8, 1)
    assert len(base64.b64decode(doc["salt"])) == 16 and len(base64.b64decode(doc["nonce"])) == 12
    loaded = keys.load_private_key(path, "correct horse")
    assert loaded.private_bytes_raw() == private.private_bytes_raw()


def test_encrypted_key_file_holds_no_readable_key(tmp_path):
    private, _ = keys.generate_keypair()
    path = tmp_path / "owner.key"
    keys.save_private_key(private, path, "correct horse")
    data = path.read_bytes()
    raw = private.private_bytes_raw()
    pem = private.private_bytes(keys.serialization.Encoding.PEM,
                                keys.serialization.PrivateFormat.PKCS8,
                                keys.serialization.NoEncryption())
    assert raw not in data and base64.b64encode(raw) not in data
    assert pem not in data and b"PRIVATE KEY" not in data
    assert b"correct horse" not in data
    with pytest.raises(Exception):  # the library's own loader cannot read it
        keys.serialization.load_pem_private_key(data, password=None)


def test_wrong_or_missing_passphrase(tmp_path):
    private, _ = keys.generate_keypair()
    path = tmp_path / "owner.key"
    keys.save_private_key(private, path, "right")
    with pytest.raises(keys.WrongPassphrase):
        keys.load_private_key(path, "wrong")
    with pytest.raises(keys.PassphraseNeeded):
        keys.load_private_key(path)


def test_two_saves_differ_and_overwrite_is_refused(tmp_path):
    private, _ = keys.generate_keypair()
    a, b = tmp_path / "a.key", tmp_path / "b.key"
    keys.save_private_key(private, a, "pw")
    keys.save_private_key(private, b, "pw")
    assert a.read_bytes() != b.read_bytes()  # a fresh salt and nonce each time
    with pytest.raises(FileExistsError):
        keys.save_private_key(private, a, "pw")


def test_changed_scrypt_settings_do_not_open(tmp_path):
    private, _ = keys.generate_keypair()
    path = tmp_path / "owner.key"
    keys.save_private_key(private, path, "pw")
    doc = json.loads(path.read_text())
    doc["n"] = 2 ** 14
    path.write_text(json.dumps(doc))
    with pytest.raises(keys.KeyFileError):
        keys.load_private_key(path, "pw")


def test_empty_passphrase_is_refused(tmp_path):
    private, _ = keys.generate_keypair()
    with pytest.raises(keys.KeyFileError):
        keys.save_private_key(private, tmp_path / "k", "")


def test_unencrypted_key_still_loads(tmp_path):
    private, _ = keys.generate_keypair()
    path = tmp_path / "plain.key"
    keys.save_private_key(private, path)
    assert not keys.is_encrypted(path)
    assert keys.load_private_key(path).private_bytes_raw() == private.private_bytes_raw()


def test_cli_loader_asks_only_for_an_encrypted_key(tmp_path):
    private, _ = keys.generate_keypair()
    plain, boxed = tmp_path / "plain.key", tmp_path / "boxed.key"
    keys.save_private_key(private, plain)
    keys.save_private_key(private, boxed, "pw")

    def never(prompt):
        raise AssertionError("an unencrypted key must not ask")

    cli._load_owner_key(plain, ask=never)
    assert cli._load_owner_key(boxed, ask=lambda prompt: "pw").private_bytes_raw() \
        == private.private_bytes_raw()
    with pytest.raises(cli.CliError, match="wrong passphrase"):
        cli._load_owner_key(boxed, ask=lambda prompt: "nope")


def make_boxed_owner(tmp_path, passphrase="pw"):
    private, public = keys.generate_keypair()
    key = tmp_path / "k" / "owner.key"
    key.parent.mkdir()
    keys.save_private_key(private, key, passphrase)
    keys.save_public_key(public, key.parent / "owner.pub")
    return key, private


def test_slip_sign_with_wrong_passphrase_is_one_line_exit_1(tmp_path, monkeypatch, capsys):
    key, _ = make_boxed_owner(tmp_path)
    slip = tmp_path / "s.toml"
    slip.write_text('helper = "h"\nversion = 1\nallow = ["add Task (title)"]\n')
    monkeypatch.setattr(cli, "_ask_passphrase", lambda prompt: "wrong")
    assert cli.main(["slip-sign", str(slip), "--key", str(key)]) == 1
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and err.startswith("error: wrong passphrase")
    assert not Path(str(slip) + ".sig").exists()
    monkeypatch.setattr(cli, "_ask_passphrase", lambda prompt: "pw")
    assert cli.main(["slip-sign", str(slip), "--key", str(key)]) == 0
    assert Path(str(slip) + ".sig").exists()


def test_owner_init_asks_twice_and_encrypts(tmp_path, monkeypatch, capsys):
    key = tmp_path / "k" / "owner.key"
    answers = iter(["pw one", "pw one"])
    monkeypatch.setattr(cli, "_ask_passphrase", lambda prompt: next(answers))
    assert cli.main(["owner-init", "--key", str(key)]) == 0
    assert keys.is_encrypted(key)
    out = capsys.readouterr()
    assert "pw one" not in out.out + out.err
    keys.load_private_key(key, "pw one")


def test_owner_init_mismatch_makes_no_key(tmp_path, monkeypatch, capsys):
    key = tmp_path / "k" / "owner.key"
    answers = iter(["one", "two"])
    monkeypatch.setattr(cli, "_ask_passphrase", lambda prompt: next(answers))
    assert cli.main(["owner-init", "--key", str(key)]) == 1
    assert not key.exists() and "differ" in capsys.readouterr().err


def test_owner_init_refuses_overwrite_before_asking(tmp_path, monkeypatch, capsys):
    key, _ = make_boxed_owner(tmp_path)

    def never(prompt):
        raise AssertionError("asked for a passphrase")

    monkeypatch.setattr(cli, "_ask_passphrase", never)
    before = key.read_bytes()
    assert cli.main(["owner-init", "--key", str(key)]) == 1
    assert key.read_bytes() == before and "already exists" in capsys.readouterr().err


def test_owner_init_no_passphrase_keeps_an_unencrypted_key(tmp_path, monkeypatch):
    key = tmp_path / "k" / "owner.key"
    monkeypatch.setattr(cli, "_ask_passphrase", lambda p: pytest.fail("asked"))
    assert cli.main(["owner-init", "--key", str(key), "--no-passphrase"]) == 0
    assert not keys.is_encrypted(key)


def test_no_passphrase_flag_is_the_only_way_the_command_line_takes_one():
    help_text = cli.build_parser().format_help() + "".join(
        sp.format_help() for sp in cli.build_parser()._subparsers._group_actions[0]
        .choices.values())
    assert "--passphrase" not in help_text.replace("--no-passphrase", "")


def test_demo_setup_says_it_made_an_unprotected_key(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(REPO / "src"),
           "DO_NOT_TRACK": "1"}
    r = subprocess.run([sys.executable, "-m", "gatekeeper", "demo-setup", str(tmp_path / "d"),
                        "--key", str(tmp_path / "k" / "owner.key")], cwd=REPO, env=env,
                       capture_output=True, text=True, timeout=300, input="")
    assert r.returncode == 0, r.stderr
    assert "no passphrase" in r.stderr and not keys.is_encrypted(tmp_path / "k" / "owner.key")


# ---- a person's slip ---------------------------------------------------------------

def test_person_slip_loads_with_its_lines():
    pk = passkeys.SoftwarePasskey()
    slip = parse_slip(person_text(pk).encode(), kinds=TEAM)
    assert slip.is_person
    assert slip.passkey == passkeys.b64u_encode(pk.public_key_spki_der)
    assert slip.credential == passkeys.b64u_encode(pk.credential_id)
    assert slip.origin == ORIGIN
    assert slip.passkey_fingerprint == passkeys.key_fingerprint(pk.public_key_spki_der)
    assert slip.key is not None and slip.copy == "laptop"


def test_a_helper_slip_is_not_a_person_slip():
    slip = parse_slip(b'helper = "h"\nversion = 1\nallow = ["add Choice (title)"]\n', kinds=TEAM)
    assert not slip.is_person
    assert (slip.passkey, slip.credential, slip.origin) == (None, None, None)


@pytest.mark.parametrize("drop", [("passkey",), ("credential",), ("origin",),
                                  ("passkey", "credential"), ("credential", "origin")])
def test_the_three_lines_go_together(drop):
    with pytest.raises(SlipError, match="go together"):
        parse_slip(person_text(drop=drop).encode(), kinds=TEAM)


def test_a_passkey_needs_key_and_copy():
    with pytest.raises(SlipError, match="key and copy"):
        parse_slip(person_text(with_key=False, with_copy=False).encode(), kinds=TEAM)
    with pytest.raises(SlipError, match="copy"):
        parse_slip(person_text(with_copy=False).encode(), kinds=TEAM)
    with pytest.raises(SlipError, match="copy"):  # a key and no copy is refused already
        parse_slip(person_text(with_copy=False).encode(), kinds=TEAM)
    with pytest.raises(SlipError, match="key and copy"):
        parse_slip(person_text(with_key=False).encode(), kinds=TEAM)


def test_a_non_p256_passkey_is_refused():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    p384 = ec.generate_private_key(ec.SECP384R1()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ed = keys.generate_keypair()[1].public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    for der in (p384, ed, b"junk"):
        lines = person_text().splitlines()
        lines = [f'passkey = "{passkeys.b64u_encode(der)}"' if ln.startswith("passkey") else ln
                 for ln in lines]
        with pytest.raises(SlipError, match="P-256"):
            parse_slip(("\n".join(lines) + "\n").encode(), kinds=TEAM)


@pytest.mark.parametrize("field,value,match", [
    ("passkey", "not base64url!", "passkey"),
    ("passkey", "", "passkey must be text"),
    ("credential", "###", "credential"),
    ("credential", "", "credential must be text"),
    ("origin", "http://localhost:8765/", "origin"),
    ("origin", "http://example.com", "origin"),
    ("origin", "http://localhost:99999", "origin"),
    ("origin", "http://localhost:08765", "origin"),
    ("origin", "localhost:8765", "origin"),
    ("origin", "ftp://localhost", "origin"),
])
def test_malformed_person_lines_are_refused_with_a_reason(field, value, match):
    lines = [f'{field} = "{value}"' if ln.startswith(field + " =") else ln
             for ln in person_text().splitlines()]
    with pytest.raises(SlipError, match=match):
        parse_slip(("\n".join(lines) + "\n").encode(), kinds=TEAM)


def test_wrong_type_lines_are_refused():
    lines = [f'passkey = 5' if ln.startswith("passkey") else ln
             for ln in person_text().splitlines()]
    with pytest.raises(SlipError, match="passkey must be text"):
        parse_slip(("\n".join(lines) + "\n").encode(), kinds=TEAM)


def test_a_person_slip_works_on_https_localhost_and_a_bare_origin():
    for origin in ("https://localhost", "http://localhost", "http://localhost:65535"):
        assert parse_slip(person_text(origin=origin).encode(), kinds=TEAM).origin == origin


def test_the_signed_slip_covers_the_passkey_lines(tmp_path):
    owner_priv, owner_pub = keys.generate_keypair()
    path = tmp_path / "jonathan.toml"
    path.write_text(person_text())
    sign_slip(path, owner_priv, TEAM)
    book = slips.SlipBook(owner_pub, TEAM)
    assert book.add(path) and book.current("jonathan").is_person
    other = passkeys.SoftwarePasskey()
    path.write_text(path.read_text().replace(
        [ln for ln in path.read_text().splitlines() if ln.startswith("passkey")][0],
        f'passkey = "{passkeys.b64u_encode(other.public_key_spki_der)}"'))
    with pytest.raises(SlipError, match="does not verify"):
        slips.SlipBook(owner_pub, TEAM).add(path)


# ---- nothing a slip says can grant a signed kind or link ------------------------------

SIGNED_ADDS = ["add Idea (title, text)", "add Idea (title)", "add Version (sentence)",
               "add Version (sentence, reason)", "add Person (name)"]
SIGNED_LINKS = ["link Version OF Idea", "link Version REPLACES Version",
                "link Choice PART_OF Version", "link Choice PART_OF Choice",
                "link Version DROPS Choice", "link Version SIGNED_BY Person"]


@pytest.mark.parametrize("line", SIGNED_ADDS + SIGNED_LINKS)
def test_no_slip_line_grants_a_signed_kind_or_link(line):
    with pytest.raises(SlipError, match=r'bad line "' + line.replace("(", r"\(").replace(")", r"\)")):
        parse_grant(line, TEAM)
    helper_slip = f'helper = "h"\nversion = 1\nallow = ["{line}"]\n'.encode()
    with pytest.raises(SlipError, match="signed change"):
        parse_slip(helper_slip, kinds=TEAM)
    with pytest.raises(SlipError, match="signed change"):
        parse_slip(person_text(allow=("add Choice (title)", line)).encode(), kinds=TEAM)


def test_the_same_lines_after_the_signed_change_are_fine_for_unsigned_pairs():
    for line in ("add Choice (text, title)", "link Choice NEEDS Choice", "link Heard OF Version",
                 "add Work (title)", "add File (path)", "link Agent HEARD Heard"):
        parse_grant(line, TEAM)


def test_a_helper_slip_takes_the_say_back_lines():
    lines = ("add SaidBack (line, at)", "link Agent SAID SaidBack", "link SaidBack OF Version")
    from gatekeeper import hooks
    assert set(lines) <= set(hooks.SLIP_LINES)
    text = 'helper = "h"\nversion = 1\nallow = [' + ", ".join(f'"{x}"' for x in lines) + "]\n"
    assert [g.verb for g in parse_slip(text.encode(), kinds=TEAM).grants] == ["add", "link", "link"]


def test_the_shop_has_no_signed_lines():
    assert parse_grant("add Task (title)").verb == "add"


class TeamWorld:
    """One copy on the team's real kinds file, with a helper who may add Choices only."""

    def __init__(self, tmp_path):
        self.owner_priv, owner_pub = keys.generate_keypair()
        keys.save_public_key(owner_pub, tmp_path / "owner.pub")
        self.root = init_copy(tmp_path / "laptop", "laptop", tmp_path / "owner.pub", TEAM_FILE)
        self.copy = Copy.open(self.root)
        self.helper_priv, helper_pub = keys.generate_keypair()
        text = (f'helper = "agent"\nversion = 1\nkey = "{b64(helper_pub)}"\ncopy = "laptop"\n'
                'allow = ["add Choice (text, title)", "link Choice NEEDS Choice"]\n')
        path = tmp_path / "agent.toml"
        path.write_text(text)
        sign_slip(path, self.owner_priv, TEAM)
        install_slip(self.copy, text.encode(), Path(str(path) + ".sig").read_text())
        store_helper_key(self.copy, "agent", self.helper_priv)


def test_a_record_for_a_signed_kind_is_refused_whatever_the_slip(tmp_path):
    world = TeamWorld(tmp_path)
    with Gatekeeper.open(world.root) as gk:
        assert gk.submit("agent", {"action": "add_item", "kind": "Choice",
                                   "fields": {"title": "a", "text": "b"}}).outcome == "accepted"
        idea = gk.submit("agent", {"action": "add_item", "kind": "Idea", "item_id": "idea-laptop-1",
                                   "fields": {"title": "t", "text": "x"}})
        assert idea.outcome == "refused" and "no slip line can grant" in idea.reason
        assert idea.missing == ()
        version = gk.submit("agent", {"action": "add_item", "kind": "Version",
                                      "item_id": "version-laptop-1",
                                      "fields": {"sentence": "s", "reason": "r"}})
        assert version.outcome == "refused" and version.missing == ()
        person = gk.submit("agent", {"action": "add_if_absent", "kind": "Person",
                                     "fields": {"name": "Jonathan"}})
        assert person.outcome == "refused" and person.missing == ()


# ---- admitting a person ----------------------------------------------------------------

def test_person_slip_command_end_to_end(tmp_path, capsys):
    key = tmp_path / "k" / "owner.key"
    assert cli.main(["owner-init", "--key", str(key), "--no-passphrase"]) == 0
    pub = key.parent / "owner.pub"
    dirs = [tmp_path / "laptop", tmp_path / "cloud"]
    for d in dirs:
        assert cli.main(["copy-init", str(d), "--name", d.name, "--owner-pub", str(pub),
                         "--kinds", str(TEAM_FILE)]) == 0
    pk = passkeys.SoftwarePasskey()
    out = tmp_path / "jonathan.toml"
    capsys.readouterr()
    assert cli.main(["person-slip", str(dirs[0]), "jonathan",
                     f"--passkey={passkeys.b64u_encode(pk.public_key_spki_der)}",
                     f"--credential={passkeys.b64u_encode(pk.credential_id)}",
                     "--origin", ORIGIN, str(out)]) == 0
    printed = capsys.readouterr().out
    fingerprint = passkeys.key_fingerprint(pk.public_key_spki_der)
    assert fingerprint in printed and "slip-sign" in printed and "slip-install" in printed
    assert (dirs[0] / "keys" / "jonathan.key").is_file()
    assert stat.S_IMODE((dirs[0] / "keys" / "jonathan.key").stat().st_mode) == 0o600
    text = out.read_text()
    assert 'helper = "jonathan"' in text and "version = 1" in text and 'copy = "laptop"' in text
    assert '"add Choice (text, title)"' in text and '"link Choice NEEDS Choice"' in text
    assert "add Version" not in text and "add Idea" not in text

    assert cli.main(["slip-sign", str(out), "--key", str(key), "--kinds", str(TEAM_FILE)]) == 0
    signed = capsys.readouterr().out
    assert f"passkey fingerprint: {fingerprint}" in signed
    for d in dirs:
        assert cli.main(["slip-install", str(d), str(out)]) == 0
    for d in dirs:
        book, errors = load_slipbook(Copy.open(d))
        assert errors == [] and book.current("jonathan").is_person
        assert book.current("jonathan").passkey_fingerprint == fingerprint
    # the carrier key stays only on the laptop copy
    assert not (dirs[1] / "keys" / "jonathan.key").exists()


def test_person_slip_refuses_what_it_cannot_use_and_leaves_nothing(tmp_path, capsys):
    key = tmp_path / "k" / "owner.key"
    cli.main(["owner-init", "--key", str(key), "--no-passphrase"])
    d = tmp_path / "laptop"
    cli.main(["copy-init", str(d), "--name", "laptop", "--owner-pub",
              str(key.parent / "owner.pub"), "--kinds", str(TEAM_FILE)])
    pk = passkeys.SoftwarePasskey()
    good = [f"--passkey={passkeys.b64u_encode(pk.public_key_spki_der)}",
            f"--credential={passkeys.b64u_encode(pk.credential_id)}", "--origin", ORIGIN]
    out = tmp_path / "x.toml"
    capsys.readouterr()
    assert cli.main(["person-slip", str(d), "jonathan", "--passkey=AAAA", "--credential=AAAA",
                     "--origin", ORIGIN, str(out)]) == 1
    assert cli.main(["person-slip", str(d), "Jonathan", *good, str(out)]) == 1
    assert cli.main(["person-slip", str(d), "jonathan", *good[:2], "--origin", "http://x.com",
                     str(out)]) == 1
    assert not out.exists() and not (d / "keys" / "jonathan.key").exists()
    assert cli.main(["person-slip", str(d), "jonathan", *good, str(out)]) == 0
    assert cli.main(["person-slip", str(d), "jonathan", *good, str(tmp_path / "y.toml")]) == 1
    assert cli.main(["person-slip", str(d), "matthew", *good, str(out)]) == 1  # OUT exists
    assert not (d / "keys" / "matthew.key").exists()
    err = capsys.readouterr().err
    assert "Traceback" not in err


def test_person_slip_on_the_shops_kinds_is_refused_and_leaves_no_key(tmp_path):
    key = tmp_path / "k" / "owner.key"
    cli.main(["owner-init", "--key", str(key), "--no-passphrase"])
    d = tmp_path / "shop"
    cli.main(["copy-init", str(d), "--name", "laptop", "--owner-pub",
              str(key.parent / "owner.pub")])
    pk = passkeys.SoftwarePasskey()
    assert cli.main(["person-slip", str(d), "jonathan",
                     f"--passkey={passkeys.b64u_encode(pk.public_key_spki_der)}",
                     f"--credential={passkeys.b64u_encode(pk.credential_id)}",
                     "--origin", ORIGIN, str(tmp_path / "m.toml")]) == 1
    assert not (d / "keys" / "jonathan.key").exists()
