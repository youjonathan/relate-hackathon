"""The GitHub form of a person's slip: parsing, the switch of a passkey person, and the
`person-slip --github` and `slip-sign` commands (docs/github-signin.md).

The stand-in GitHub of `test_githubkeys.py` stands for GitHub; no test calls it. Every key is an
ordinary Ed25519 key in memory."""

import io
import json
from pathlib import Path

import pytest

from gatekeeper import cli, githubadmit, githubkeys, keys, passkeys, slips
from gatekeeper.copy import Copy, init_copy, install_slip, load_slipbook, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.kinds import load as load_kinds
from gatekeeper.slips import SlipError, github_slip_text, parse_slip
from gatekeeper.store import same_snapshot
from gatekeeper.sync import sync
from test_changes import (L, JONATHAN, TEAM_FILE, World, first, kinds_in, memory_only, second,
                          snap, b64)
from test_changes import refusal_of as refusal_of_
from test_githubkeys import StandIn, fake_gh, iso, new_ssh_key, no_real_gh  # noqa: F401

ANN = "ann"
GIT = __import__("shutil").which("git")
KINDS = load_kinds(TEAM_FILE)


def good_text(**over) -> str:
    """A GitHub-form person's slip with every line replaceable (None removes the line)."""
    _, carrier = keys.generate_keypair()
    lines = {"helper": '"ann"', "version": "1", "key": f'"{b64(carrier)}"', "copy": '"laptop"',
             "github": '"ann-gh"', "github_id": '"4242"', "github_key": f'"{new_ssh_key()[1]}"',
             "allow": '["add Choice (text, title)"]'}
    for k, v in over.items():
        if v is None:
            lines.pop(k)
        else:
            lines[k] = v if k in ("version", "allow") else f'"{v}"'
    return "".join(f"{k} = {v}\n" for k, v in lines.items())


def parse(text):
    return parse_slip(text.encode() if isinstance(text, str) else text, kinds=KINDS)


# ---- parsing ---------------------------------------------------------------------------------

def test_a_good_github_slip_parses_and_is_a_person_of_the_github_form():
    private, key_text = new_ssh_key()
    slip = parse(good_text(github_key=key_text))
    assert (slip.form, slip.is_person) == ("github", True)
    assert (slip.github, slip.github_id, slip.github_key) == ("ann-gh", "4242", key_text)
    assert slip.github_fingerprint == githubkeys.key_fingerprint(key_text)
    assert slip.key is not None and slip.copy == "laptop"
    assert (slip.passkey, slip.credential, slip.origin) == (None, None, None)


def test_a_passkey_slip_and_a_helper_slip_keep_their_forms():
    pk = passkeys.SoftwarePasskey()
    _, carrier = keys.generate_keypair()
    text = (f'helper = "jonathan"\nversion = 1\nkey = "{b64(carrier)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\n'
            f'origin = "http://localhost:8765"\nallow = []\n')
    slip = parse(text)
    assert (slip.form, slip.is_person, slip.github, slip.github_key) == ("passkey", True, None, None)
    helper = parse('helper = "h"\nversion = 1\nallow = []\n')
    assert (helper.form, helper.is_person, helper.github_fingerprint) == (None, False, None)


def test_logins_compare_without_case():
    slip = parse(good_text(github="Ann-GH"))
    assert slip.is_login("ann-gh") and slip.is_login("ANN-GH") and not slip.is_login("ann")
    assert not parse('helper = "h"\nversion = 1\nallow = []\n').is_login("ann-gh")


@pytest.mark.parametrize("login", ["-ann", "ann-", "a--b", "a_b", "x" * 40, "", "a b", "a.b",
                                   "an\u00e9"])
def test_a_bad_login_rejects_the_slip(login):
    with pytest.raises(SlipError, match="github"):
        parse(good_text(github=login))


@pytest.mark.parametrize("uid", ["", "12a", "-1", "0", "007", "1" * 21, " 1"])
def test_a_bad_numeric_id_rejects_the_slip(uid):
    with pytest.raises(SlipError, match="github_id"):
        parse(good_text(github_id=uid))


def test_a_bad_key_rejects_the_slip():
    _, text = new_ssh_key()
    for bad in (text + " ann@laptop", text.replace(" ", "  "), "ssh-rsa " + text.split()[1],
                text[:-4], text + "A", "AAAA", text.split()[1]):
        with pytest.raises(SlipError, match="github_key"):
            parse(good_text(github_key=bad))


def test_the_github_lines_go_together():
    for gone in ("github", "github_id", "github_key"):
        with pytest.raises(SlipError, match="go together"):
            parse(good_text(**{gone: None}))


def test_a_github_slip_never_holds_a_passkey_line_and_needs_key_and_copy():
    pk = passkeys.SoftwarePasskey()
    base = good_text()
    for extra in (f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n',
                  'credential = "AAAA"\n', 'origin = "http://localhost:8765"\n'):
        with pytest.raises(SlipError):
            parse(base + extra)
    for gone in ("key", "copy"):
        with pytest.raises(SlipError):
            parse(good_text(**{gone: None}))


def test_other_lines_are_still_refused():
    with pytest.raises(SlipError, match="unexpected"):
        parse(good_text() + 'github_name = "Ann"\n')


def test_the_writer_makes_a_slip_that_parses_and_allows_the_space_in_the_key():
    _, key_text = new_ssh_key()
    _, carrier = keys.generate_keypair()
    text = github_slip_text("ann", b64(carrier), "laptop", "Ann-GH", "4242", key_text,
                            kinds=KINDS)
    slip = parse(text)
    assert slip.version == 1 and slip.github_key == key_text and slip.github == "Ann-GH"
    assert f'github_key = "{key_text}"' in text
    assert github_slip_text("ann", b64(carrier), "laptop", "ann-gh", "4242", key_text, 3,
                            KINDS).count("version = 3") == 1
    for bad in (dict(login="-x"), dict(github_id="x"), dict(github_key="nope"),
                dict(copy="Bad Copy"), dict(version=0), dict(version=True)):
        args = dict(name="ann", key_b64=b64(carrier), copy="laptop", login="ann-gh",
                    github_id="4242", github_key=key_text, version=1)
        args.update(bad)
        with pytest.raises(SlipError):
            github_slip_text(kinds=KINDS, **args)
    with pytest.raises(SlipError):
        github_slip_text("Ann", b64(carrier), "laptop", "ann-gh", "4242", key_text, kinds=KINDS)
    with pytest.raises(SlipError, match="not allowed"):
        github_slip_text("ann", b64(carrier), "laptop", 'a"b', "4242", key_text, kinds=KINDS)


# ---- a world with a GitHub person -------------------------------------------------------------

class GWorld(World):
    """The change tests' world (Jonathan, a passkey person on the laptop) and Ann, a GitHub person
    on the laptop, admitted by a slip."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.ann_key, self.ann_text = new_ssh_key()
        self.ann_carrier, ann_pub = keys.generate_keypair()
        self.ann_slip = self.github_slip(ANN, self.ann_carrier, self.ann_key_text(), "ann-gh",
                                         "4242")
        for root in (self.laptop, self.cloud):
            install_slip(Copy.open(root), self.ann_slip, keys.sign(self.owner, self.ann_slip))
        store_helper_key(Copy.open(self.laptop), ANN, self.ann_carrier)

    def ann_key_text(self):
        return self.ann_text

    def github_slip(self, name, carrier, key_text, login, uid, version=1,
                    github_from=None) -> bytes:
        return github_slip_text(name, b64(carrier.public_key()), "laptop", login, uid, key_text,
                                version, KINDS, github_from).encode()

    def gsign(self, text, private=None):
        """The signature of `text` by a GitHub-registered key (Ann's, unless another is given)."""
        return passkeys.b64u_encode((private or self.ann_key).sign(githubkeys.signed_bytes(text)))

    def gsubmit(self, gk, text, person=ANN, **kw):
        return gk.submit_change(person, text, github_sig=kw.get("github_sig", self.gsign(text)))

    def gforge(self, seq, text, helper=ANN, github_sig=None, key=None, copy="laptop",
               at="2026-11-28T10:00:00Z", extra=None):
        from gatekeeper.records import make_record
        action = {"action": "change_of_mind", "statement": text,
                  "github_sig": github_sig or self.gsign(text), **(extra or {})}
        return make_record(seq, copy, helper, at, action, key or self.ann_carrier, {})


@pytest.fixture
def gworld(tmp_path):
    w = GWorld(tmp_path)
    yield w
    w.close_all()


def ann_first(version="version-laptop-a1", idea="idea-laptop-a", tag="a"):
    return first(version=version, idea=idea, person=ANN, adds=[
        (f"choice-laptop-{tag}one", version, "One"), (f"choice-laptop-{tag}two", version, "Two")])


# ---- the switch of a passkey person -----------------------------------------------------------

def switch_slip(world, key_text, version=2, login="jonathan-gh", github_from=2):
    """Jonathan's next slip: the same carrier `key` and `copy`, the passkey lines swapped for GitHub,
    and the cut-off: his records numbered `github_from` and later on the laptop are GitHub's."""
    return world.github_slip(JONATHAN, world.carrier, key_text, login, "9001", version, github_from)


def test_a_passkey_change_before_the_switch_and_a_github_change_after_it_both_replay(gworld):
    w = gworld
    laptop, cloud = w.open(w.laptop), w.open(w.cloud)
    assert w.submit(laptop, first()).outcome == "accepted"  # by the passkey, version 1
    sync(laptop, w.shared)
    sync(cloud, w.shared)
    laptop.close()
    cloud.close()
    jonathan_priv, jonathan_text = new_ssh_key()
    slip = switch_slip(w, jonathan_text)
    assert parse(slip.decode()).version == 2
    for root in (w.laptop, w.cloud):
        install_slip(Copy.open(root), slip, keys.sign(w.owner, slip))
    laptop, cloud = w.open(w.laptop), w.open(w.cloud)
    # the passkey is no longer the way, the key on GitHub is
    late = w.submit(laptop, second())
    assert late.outcome == "refused" and "GitHub" in late.headline
    out = w.gsubmit(laptop, second(), person=JONATHAN, github_sig=w.gsign(second(), jonathan_priv))
    assert out.outcome == "accepted", out
    sync(laptop, w.shared)
    arrivals = sync(cloud, w.shared)
    assert [a.outcome for a in arrivals] == ["skipped", "received"], arrivals  # 1: handled
    assert same_snapshot(snap(laptop), snap(cloud))
    before = memory_only(snap(cloud))
    laptop.close()
    cloud.close()
    # replay at start: the first change by the slip that held the passkey, the second by the newer
    cloud = w.open(w.cloud)
    assert same_snapshot(memory_only(snap(cloud)), before)
    cloud.close()
    Gatekeeper.rebuild(w.cloud)
    cloud = w.open(w.cloud)
    assert same_snapshot(memory_only(snap(cloud)), before)
    laptop = w.open(w.laptop)
    laptop.close()
    Gatekeeper.rebuild(w.laptop)
    laptop = w.open(w.laptop)
    assert same_snapshot(memory_only(snap(laptop)), before)


def test_a_copy_made_after_the_switch_takes_the_earlier_passkey_change_and_the_later_github_one(
        gworld, tmp_path):
    w = gworld
    laptop = w.open(w.laptop)
    assert w.submit(laptop, first()).outcome == "accepted"  # record 1, by the passkey
    laptop.close()
    jonathan_priv, jonathan_text = new_ssh_key()
    slip = switch_slip(w, jonathan_text, github_from=2)
    assert parse(slip).github_from == 2
    install_slip(Copy.open(w.laptop), slip, keys.sign(w.owner, slip))
    laptop = w.open(w.laptop)
    out = w.gsubmit(laptop, second(), person=JONATHAN, github_sig=w.gsign(second(), jonathan_priv))
    assert out.outcome == "accepted", out  # record 2, by GitHub
    sync(laptop, w.shared)
    # a copy made now holds Jonathan's newest slip, which is the GitHub one
    late_root = init_copy(tmp_path / "late", "late", tmp_path / "owner.pub", TEAM_FILE)
    for path in sorted(Path(w.laptop, "slips").glob("*.toml")):
        install_slip(Copy.open(late_root), path.read_bytes(),
                     Path(str(path) + ".sig").read_text())
    late = w.open(late_root)
    arrivals = sync(late, w.shared)
    assert [a.outcome for a in arrivals] == ["received", "received"], arrivals
    assert same_snapshot(memory_only(snap(late)), memory_only(snap(laptop)))
    laptop.close()
    late.close()
    assert cli.main(["compare", str(w.laptop), str(late_root)]) == 0
    late = w.open(late_root)  # replay of both, and a rebuild
    before = memory_only(snap(late))
    late.close()
    Gatekeeper.rebuild(late_root)
    assert same_snapshot(memory_only(snap(w.open(late_root))), before)


def test_a_passkey_record_at_or_past_the_cut_off_is_refused_and_one_before_it_is_not(gworld):
    w = gworld
    laptop = w.open(w.laptop)
    assert w.submit(laptop, first()).outcome == "accepted"  # record 1
    record = laptop.own_records()[0]
    laptop.close()
    _, jonathan_text = new_ssh_key()
    slip = switch_slip(w, jonathan_text, github_from=2)
    install_slip(Copy.open(w.cloud), slip, keys.sign(w.owner, slip))
    cloud = w.open(w.cloud)
    assert cloud.receive(record).outcome == "received"  # number 1: before the cut-off
    late = w.forge(2, second())  # number 2: at the cut-off, signed by the passkey
    out = cloud.receive(late)
    assert out.outcome == "refused"
    assert refusal_of_(cloud, out)["headline"] == "this person signs with GitHub"
    assert kinds_in(cloud, "Version") == ["version-laptop-v1"]


def test_a_passkey_change_signed_inside_the_switch_window_stays_where_it_was_taken(gworld,
                                                                                tmp_path):
    w = gworld
    laptop = w.open(w.laptop)
    assert w.submit(laptop, first()).outcome == "accepted"  # record 1
    jonathan_priv, jonathan_text = new_ssh_key()
    slip = switch_slip(w, jonathan_text, github_from=2)  # written now: record 1 is the last
    assert w.submit(laptop, second()).outcome == "accepted"  # record 2, inside the window
    laptop.close()
    install_slip(Copy.open(w.laptop), slip, keys.sign(w.owner, slip))
    laptop = w.open(w.laptop)  # restart: replay tries every slip of Jonathan, each by its form
    third = first(version="version-laptop-m3", idea="idea-laptop-m3",
                  adds=[("choice-laptop-m3a", "version-laptop-m3", "A")])
    assert w.gsubmit(laptop, third, person=JONATHAN,
                     github_sig=w.gsign(third, jonathan_priv)).outcome == "accepted"  # record 3
    want = ["version-laptop-m3", "version-laptop-v1", "version-laptop-v2"]
    assert sorted(kinds_in(laptop, "Version")) == want
    before = memory_only(snap(laptop))
    sync(laptop, w.shared)
    laptop.close()
    Gatekeeper.rebuild(w.laptop)  # the copy still starts and keeps the change
    laptop = w.open(w.laptop)
    assert same_snapshot(memory_only(snap(laptop)), before)
    # a copy made later checks arrivals by the cut-off: record 2 is refused there, 1 and 3 are not
    late_root = init_copy(tmp_path / "late", "late", tmp_path / "owner.pub", TEAM_FILE)
    for path in sorted(Path(w.laptop, "slips").glob("*.toml")):
        install_slip(Copy.open(late_root), path.read_bytes(),
                     Path(str(path) + ".sig").read_text())
    late = w.open(late_root)
    arrivals = sync(late, w.shared)
    assert [a.outcome for a in arrivals] == ["received", "refused", "received"], arrivals
    assert sorted(kinds_in(late, "Version")) == ["version-laptop-m3", "version-laptop-v1"]
    assert refusal_of_(late, arrivals[1])["headline"] == "this person signs with GitHub"


def test_a_cut_off_with_no_passkey_slip_behind_it_refuses_on_arrival_and_replays_as_before(
        gworld):
    w = gworld
    laptop = w.open(w.laptop)
    text = ann_first()
    assert w.gsubmit(laptop, text).outcome == "accepted"  # record 1, GitHub, no cut-off yet
    record = laptop.own_records()[0]
    laptop.close()
    # a later slip, same key and copy, that claims records below 2 were passkey changes: the
    # history holds no passkey slip of Ann's
    newer = w.github_slip(ANN, w.ann_carrier, w.ann_text, "ann-gh", "4242", version=2,
                          github_from=2)
    for root in (w.laptop, w.cloud):
        install_slip(Copy.open(root), newer, keys.sign(w.owner, newer))
    laptop = w.open(w.laptop)  # replay: the record is backed by one of Ann's slips, as before
    assert kinds_in(laptop, "Version") == ["version-laptop-a1"]
    laptop.close()
    Gatekeeper.rebuild(w.laptop)
    cloud = w.open(w.cloud)
    out = cloud.receive(record)  # arrival: below the cut-off, and no passkey slip to check by
    assert out.outcome == "refused", out
    assert refusal_of_(cloud, out)["headline"] == "no passkey slip backs a record before the switch"
    assert kinds_in(cloud, "Version") == []
    # the same on the laptop for a new local record below the cut-off is not possible: its
    # next number is 2, at the cut-off, and GitHub signs it
    laptop = w.open(w.laptop)
    more = ann_first("version-laptop-a2", "idea-laptop-b", "b")
    assert w.gsubmit(laptop, more).outcome == "accepted"


# ---- person-slip --github and slip-sign -------------------------------------------------------

QUESTION = ("Read this fingerprint to {name} by voice, video or in person and check it matches "
            "the one in {name}'s app (never from a chat or email message). Same? (yes/no)")


@pytest.fixture
def cli_world(tmp_path, monkeypatch):
    """A laptop copy, the stand-in GitHub and an empty working folder (so no git remote)."""
    w = GWorld(tmp_path)
    g = StandIn()
    monkeypatch.setenv("RELATE_GITHUB_API", g.url)
    monkeypatch.chdir(tmp_path)
    w.github = g
    yield w
    g.close()
    w.close_all()


def person_slip(world, monkeypatch, capsys, answer, *args, name="zed", out="zed.toml"):
    monkeypatch.setattr("sys.stdin", io.StringIO(answer))
    code = cli.main(["person-slip", str(world.laptop), name, *args,
                     str(world.tmp / out)])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_person_slip_github_asks_the_question_and_writes_the_slip_on_yes(cli_world, monkeypatch,
                                                                         capsys):
    w = cli_world
    _, text = new_ssh_key()
    w.github.add_user("Zed-GH", 31, relate_keys=[(new_ssh_key()[1], 600), (text, 4)])
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh")
    assert code == 0, err
    assert QUESTION.format(name="zed") in out
    fp = githubkeys.key_fingerprint(text)
    assert fp in out and out.count("Relate Desk") >= 2  # every Relate key is listed
    slip = parse((w.tmp / "zed.toml").read_text())
    assert (slip.helper, slip.version, slip.github, slip.github_id) == ("zed", 1, "Zed-GH", "31")
    assert slip.github_key == text and slip.copy == "laptop" and slip.key is not None
    assert (Copy.open(w.laptop).keys_dir / "zed.key").exists()  # the carrier key was made
    assert "next:" in out and "slip-sign" in out


def test_person_slip_github_takes_a_y_and_nothing_else_goes_on(cli_world, monkeypatch, capsys):
    w = cli_world
    w.github.add_user("zed-gh", 31, relate_keys=[(new_ssh_key()[1], 4)])
    code, out, err = person_slip(w, monkeypatch, capsys, "Y\n", "--github", "zed-gh")
    assert code == 0, err
    for answer in ("no\n", "", "yeah\n", "yes please\n", "\n", "n\n"):
        code, out, err = person_slip(w, monkeypatch, capsys, answer, "--github", "zed-gh",
                                     name="yan", out="yan.toml")
        assert code == 1 and "not confirmed" in err, (answer, err)
        assert not (w.tmp / "yan.toml").exists()
        assert not (Copy.open(w.laptop).keys_dir / "yan.key").exists()


def test_person_slip_github_with_no_key_in_30_minutes_is_one_plain_line_and_asks_nothing(
        cli_world, monkeypatch, capsys):
    w = cli_world
    w.github.add_user("zed-gh", 31, relate_keys=[(new_ssh_key()[1], 45)])
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh")
    assert code == 1 and err.count("\n") == 1 and "last 30 minutes" in err
    assert "Same?" not in out and not (w.tmp / "zed.toml").exists()
    assert not (Copy.open(w.laptop).keys_dir / "zed.key").exists()


def test_person_slip_github_with_no_relate_key_at_all_stops_plainly(cli_world, monkeypatch,
                                                                     capsys):
    w = cli_world
    w.github.add_user("zed-gh", 31, others=[(new_ssh_key()[1], 2, "my laptop")])
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh")
    assert code == 1 and "no Relate key" in err and "Same?" not in out


def test_person_slip_github_with_a_fingerprint_picks_that_key_even_when_old(
        cli_world, monkeypatch, capsys):
    w = cli_world
    _, old = new_ssh_key()
    _, new = new_ssh_key()
    w.github.add_user("zed-gh", 31, relate_keys=[(old, 600), (new, 2)])
    fp = githubkeys.key_fingerprint(old)
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh",
                                 "--key-fingerprint", fp.replace(" ", "").upper())
    assert code == 0, err
    assert parse((w.tmp / "zed.toml").read_text()).github_key == old
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh",
                                 "--key-fingerprint", "0000 0000 0000 0000", name="yan",
                                 out="yan.toml")
    assert code == 1 and "0000 0000 0000 0000" in err and not (w.tmp / "yan.toml").exists()
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh",
                                 "--key-fingerprint", "xyz", name="yan", out="yan.toml")
    assert code == 1 and "16 hex" in err


def test_person_slip_github_for_a_user_that_is_not_there_or_a_limit_is_one_plain_error(
        cli_world, monkeypatch, capsys):
    w = cli_world
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "nobody")
    assert code == 1 and "GitHub could not be read" in err
    w.github.add_user("zed-gh", 31)
    w.github.fail["/users/zed-gh"] = 429
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh")
    assert code == 1 and "GitHub could not be read" in err and "429" in err
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github=-bad-")
    assert code == 1 and "not a GitHub login" in err


def test_person_slip_github_warns_but_does_not_refuse_when_gh_says_no_access(
        cli_world, monkeypatch, capsys, tmp_path):
    w = cli_world
    w.github.add_user("zed-gh", 31, relate_keys=[(new_ssh_key()[1], 4)])
    fake_gh(tmp_path / "empty-bin", access="404")
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh",
                                 "--repo", "acme/thing")
    assert code == 0 and "warning" in err and "cannot reach acme/thing" in err
    assert (w.tmp / "zed.toml").exists()
    fake_gh(tmp_path / "empty-bin", access="204")
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh",
                                 "--repo", "acme/thing", name="yan", out="yan.toml")
    assert code == 0 and "warning" not in err and "cannot reach" not in err


def test_person_slip_github_checks_a_repo_only_when_one_is_given(cli_world, monkeypatch,
                                                                 capsys, tmp_path):
    import subprocess
    w = cli_world
    (tmp_path / "empty-bin" / "git").symlink_to(GIT)
    subprocess.run([GIT, "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run([GIT, "remote", "add", "origin", "git@github.com:acme/thing.git"],
                   cwd=tmp_path, check=True)
    w.github.add_user("zed-gh", 31, relate_keys=[(new_ssh_key()[1], 4)])
    fake_gh(tmp_path / "empty-bin", access="404")
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh")
    assert code == 0 and "cannot reach" not in err and "note:" not in err  # the folder's origin is not used


def test_person_slip_github_never_prints_the_token_and_sends_it_only_to_github(
        cli_world, monkeypatch, capsys, tmp_path):
    w = cli_world
    token = "ghp_FAKE_TOKEN_FOR_TESTS"
    fake_gh(tmp_path / "empty-bin", token=token)
    w.github.add_user("zed-gh", 31, relate_keys=[(new_ssh_key()[1], 4)])
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh")
    assert code == 0 and token not in out + err
    assert {a for _, a in w.github.requests} == {None}  # a stand-in address gets no token


def test_person_slip_options_do_not_mix(cli_world, monkeypatch, capsys):
    w = cli_world
    w.github.add_user("zed-gh", 31, relate_keys=[(new_ssh_key()[1], 4)])
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh",
                                 "--origin", "http://localhost:8765")
    assert code == 1 and "not both" in err
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--key-fingerprint",
                                 "1a2b 3c4d 5e6f 7a8b", "--passkey=AAAA", "--credential=AAAA",
                                 "--origin", "http://localhost:8765")
    assert code == 1 and "go with --github" in err


def test_the_switch_writes_the_next_version_with_the_same_key_and_copy(cli_world, monkeypatch,
                                                                       capsys):
    w = cli_world
    _, text = new_ssh_key()
    w.github.add_user("Jonathan-GH", 9001, relate_keys=[(text, 3)])
    old = parse(next(Copy.open(w.laptop).slips_dir.glob("jonathan.v1.*.toml")).read_text())
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "jonathan-gh",
                                 name=JONATHAN, out="jonathan2.toml")
    assert code == 0, err
    slip = parse((w.tmp / "jonathan2.toml").read_text())
    assert (slip.helper, slip.version, slip.form) == (JONATHAN, 2, "github")
    assert slip.key_id == old.key_id and slip.copy == old.copy == "laptop"
    assert slip.github == "Jonathan-GH" and slip.github_key == text
    assert slip.github_from == 1  # the laptop has written nothing yet: record 1 is GitHub's
    assert "numbered 1 and later" in out and "Sign nothing between writing this slip and "\
        "installing it" in out
    assert "number 9001" in out  # the account's number is shown
    # no second carrier key was made, and the first is the one the slip names
    assert keys.key_id(w.carrier.public_key()) == slip.key_id
    # the owner's side: sign it, install it, and the copy now holds the GitHub form
    key_file = w.tmp / "owner.key"
    keys.save_private_key(w.owner, key_file)
    assert cli.main(["slip-sign", str(w.tmp / "jonathan2.toml"), "--key", str(key_file),
                     "--kinds", str(TEAM_FILE)]) == 0
    signed = capsys.readouterr().out
    assert "Jonathan-GH" in signed and githubkeys.key_fingerprint(text) in signed
    assert "number 9001" in signed and "numbered 1 and later" in signed
    assert "None" not in signed
    assert cli.main(["slip-install", str(w.laptop), str(w.tmp / "jonathan2.toml")]) == 0
    book, errors = load_slipbook(Copy.open(w.laptop))
    assert errors == [] and book.current(JONATHAN).form == "github"
    assert [s.form for s in book.history(JONATHAN)] == ["passkey", "github"]
    # a later new key for the same person keeps the cut-off
    w.github.signing["Jonathan-GH"].append({"id": 1, "key": new_ssh_key()[1], "title": "Relate Desk 9",
                                        "created_at": iso(1)})
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "jonathan-gh",
                                 name=JONATHAN, out="jonathan3.toml")
    assert code == 0, err
    third = parse((w.tmp / "jonathan3.toml").read_text())
    assert (third.version, third.github_from) == (3, 1)


def test_a_person_with_slips_but_no_carrier_key_here_is_not_given_a_new_one(cli_world,
                                                                          monkeypatch, capsys):
    w = cli_world
    w.github.add_user("jonathan-gh", 9001, relate_keys=[(new_ssh_key()[1], 3)])
    # the cloud copy holds Jonathan's slips but his carrier key is only on the laptop
    monkeypatch.setattr("sys.stdin", io.StringIO("yes\n"))
    assert cli.main(["person-slip", str(w.cloud), JONATHAN, "--github", "jonathan-gh",
                     str(w.tmp / "jonathan2.toml")]) == 1
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "no carrier key in this copy" in err and "own copy" in err
    assert not (w.tmp / "jonathan2.toml").exists()
    assert not (Copy.open(w.cloud).keys_dir / f"{JONATHAN}.key").exists()


def test_the_cut_off_counts_the_copys_own_records_and_a_bad_log_stops_the_tool(
        cli_world, monkeypatch, capsys):
    w = cli_world
    w.github.add_user("jonathan-gh", 9001, relate_keys=[(new_ssh_key()[1], 3)])
    laptop = w.open(w.laptop)
    assert w.submit(laptop, first()).outcome == "accepted"
    assert w.submit(laptop, second()).outcome == "accepted"
    laptop.close()
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "jonathan-gh",
                                 name=JONATHAN, out="jonathan2.toml")
    assert code == 0, err
    assert parse((w.tmp / "jonathan2.toml").read_text()).github_from == 3  # 2 own records, plus one
    log = Path(w.laptop) / "changes.jsonl"
    good = log.read_text()
    log.write_text(good + "not a log line\n")
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "jonathan-gh",
                                 name=JONATHAN, out="jonathan3.toml")
    assert code == 1 and err.count("\n") == 1 and "malformed" in err
    assert not (w.tmp / "jonathan3.toml").exists()
    log.unlink()  # no change log at all counts as no records
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "jonathan-gh",
                                 name=JONATHAN, out="jonathan4.toml")
    assert code == 0, err
    assert parse((w.tmp / "jonathan4.toml").read_text()).github_from == 1


def test_a_second_switch_is_the_next_version_again(cli_world, monkeypatch, capsys):
    w = cli_world
    w.github.add_user("ann-gh", 4242, relate_keys=[(new_ssh_key()[1], 3)])
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "ann-gh",
                                 name=ANN, out="ann2.toml")
    assert code == 0, err
    again = parse((w.tmp / "ann2.toml").read_text())
    assert again.version == 2 and again.github_from is None  # never switched: no cut-off


def test_a_helper_is_not_switched_into_a_person(cli_world, monkeypatch, capsys):
    w = cli_world
    w.github.add_user("zed-gh", 31, relate_keys=[(new_ssh_key()[1], 4)])
    code, out, err = person_slip(w, monkeypatch, capsys, "yes\n", "--github", "zed-gh",
                                 name=L)
    assert code == 1 and "helper" in err and not (w.tmp / "zed.toml").exists()


def test_slip_sign_prints_the_login_and_fingerprint_of_a_github_slip(cli_world, capsys):
    w = cli_world
    key_file = w.tmp / "owner.key"
    keys.save_private_key(w.owner, key_file)
    path = w.tmp / "ann.toml"
    path.write_bytes(w.ann_slip)
    assert cli.main(["slip-sign", str(path), "--key", str(key_file),
                     "--kinds", str(TEAM_FILE)]) == 0
    out = capsys.readouterr().out
    assert "ann-gh" in out and githubkeys.key_fingerprint(w.ann_text) in out
    assert "passkey fingerprint" not in out and "None" not in out


# ---- the one admission path (githubadmit.py) ---------------------------------------------------

def test_githubadmit_plans_a_new_person_a_switch_and_a_wrong_copy(cli_world, tmp_path):
    w = cli_world
    laptop = Copy.open(w.laptop)
    _, key_text = new_ssh_key()
    # a new person: version 1, a new carrier key to keep, no cut-off
    plan = githubadmit.plan_github_slip(laptop, "zed", "Zed-GH", "31", key_text)
    assert (plan.version, plan.switching, plan.github_from) == (1, False, None)
    assert plan.new_carrier_private is not None and not (laptop.keys_dir / "zed.key").exists()
    assert parse(plan.text).github_from is None
    githubadmit.write_github_slip(laptop, "zed", plan, tmp_path / "zed.toml")
    assert (laptop.keys_dir / "zed.key").exists() and (tmp_path / "zed.toml").read_text() == plan.text
    with pytest.raises(FileExistsError):
        githubadmit.write_github_slip(laptop, "yan", githubadmit.plan_github_slip(
            laptop, "yan", "Yan-GH", "32", key_text), tmp_path / "zed.toml")
    assert not (laptop.keys_dir / "yan.key").exists()  # the key made for it is taken back
    # a switch of Jonathan, who has a carrier key here: the next version, the cut-off from the log
    gk = w.open(w.laptop)
    assert w.submit(gk, first()).outcome == "accepted"
    gk.close()
    switch = githubadmit.admit_github_slip(laptop, JONATHAN, "Jonathan-GH", "9001", key_text,
                                           tmp_path / "jonathan2.toml")
    slip = parse(switch.text)
    assert (switch.version, switch.switching, slip.github_from) == (2, True, 2)
    assert slip.key_id == keys.key_id(w.carrier.public_key()) and slip.copy == "laptop"
    assert "Sign nothing between" in githubadmit.switch_notice(JONATHAN, switch)
    assert githubadmit.switch_notice("zed", plan) is None
    # the wrong copy: the cloud copy holds Jonathan's slips, not his carrier key
    with pytest.raises(githubadmit.AdmitError, match="own copy"):
        githubadmit.plan_github_slip(Copy.open(w.cloud), JONATHAN, "Jonathan-GH", "9001", key_text)


def test_the_old_private_names_in_cli_still_work_and_raise_clierror(cli_world):
    w = cli_world
    assert cli.FINGERPRINT_QUESTION == githubadmit.FINGERPRINT_QUESTION
    key, copy_name, version, switching, cut = cli._github_carrier(Copy.open(w.laptop), JONATHAN)
    assert (version, switching, cut, copy_name) == (2, True, 1, "laptop") and key
    with pytest.raises(cli.CliError, match="own copy"):
        cli._github_carrier(Copy.open(w.cloud), JONATHAN)
    with pytest.raises(cli.CliError, match="16 hex"):
        cli._chosen_relate_key("x", [], "zz")
    assert cli._last_own_seq(Copy.open(w.laptop)) == 0
