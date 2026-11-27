import shutil
from pathlib import Path

import pytest

from gatekeeper import keys
from gatekeeper.actions import (
    AddItem, AddLink, AttachedLink, EditField, Facts, RemoveItem, RemoveLink,
)
from gatekeeper.slips import (
    HELPER_NAME, OWNER, Grant, SlipBook, SlipError, SlipView, Verdict, check, load_slip, parse_grant,
    sign_slip, slip_views,
)

DEMO = Path(__file__).resolve().parent.parent / "demo" / "slips"


@pytest.fixture
def owner():
    return keys.generate_keypair()


def write(tmp_path, name, text, owner_priv, sign=True):
    p = tmp_path / name
    p.write_text(text)
    if sign:
        # sign the raw bytes, so tests can also sign slips sign_slip itself refuses
        p.with_name(p.name + ".sig").write_text(keys.sign(owner_priv, p.read_bytes()) + "\n")
    return p


def assert_pasteable(v):
    """Every line a refusal offers must parse with the slip grammar."""
    for line in v.missing:
        assert parse_grant(line).line() == line


def slip_text(helper="h", version=1, allow=("add Note (text)",)):
    lines = ",\n".join(f'  "{a}"' for a in allow)
    return f'helper = "{helper}"\nversion = {version}\nallow = [\n{lines}\n]\n'


# ---- grammar ---------------------------------------------------------------

@pytest.mark.parametrize("text,canon", [
    ("add Task (title, status)", "add Task (status, title)"),
    ("add  Task (title,status )", "add Task (status, title)"),
    ("edit own Task (status)", "edit own Task (status)"),
    ("edit Decision (title)", "edit Decision (title)"),
    ("remove Task", "remove Task"),
    ("remove own Note", "remove own Note"),
    ("link Note ABOUT Task", "link Note ABOUT Task"),
    ("unlink Decision APPLIES_TO CodeArea", "unlink Decision APPLIES_TO CodeArea"),
])
def test_grammar_forms_parse_and_render(text, canon):
    # double spaces between words are not tolerated (spaces inside the brackets are: see
    # test_spaces_inside_brackets_are_tolerated)
    if "  " in text:
        with pytest.raises(SlipError):
            parse_grant(text)
        return
    assert parse_grant(text).line() == canon
    assert parse_grant(canon).line() == canon


@pytest.mark.parametrize("text", [
    "add Task ( title,status )",
    "add Task (  title ,  status  )",
    "add Task (title ,status)",
])
def test_spaces_inside_brackets_are_tolerated(text):
    # single spaces between words, odd spacing around the field names inside the brackets
    assert parse_grant(text).line() == "add Task (status, title)"


@pytest.mark.parametrize("bad", [
    "add Widget (title)",
    "add Task (colour)",
    "add Task (id)",
    "add Task (created_by)",
    "add Task ()",
    "add Task (title,)",
    "add Task (title, title)",
    "add Task",
    "add own Task (title)",
    "edit Task",
    "remove Task (title)",
    "remove Widget",
    "link Note ABOUT Widget",
    "link Note FOO Task",
    "link Task ABOUT Note",
    "unlink Task TOUCHES Note",
    "link * ABOUT Task",
    "add * (title)",
    "add Task (*)",
    "delete Task",
    "",
    "  add Task (title)",
])
def test_bad_grant_lines_rejected(bad):
    with pytest.raises(SlipError) as e:
        parse_grant(bad)
    assert "bad line" in str(e.value)


def test_one_bad_line_rejects_whole_slip(tmp_path, owner):
    priv, pub = owner
    p = write(tmp_path, "s.toml", slip_text(allow=("add Note (text)", "add Widget (x)")), priv)
    with pytest.raises(SlipError, match="add Widget"):
        load_slip(p, pub)


@pytest.mark.parametrize("text", [
    'helper = "h"\nversion = 1\n',
    'helper = "h"\nallow = []\n',
    'version = 1\nallow = []\n',
    'helper = "h"\nversion = 1\nallow = []\nextra = 1\n',
    'helper = 5\nversion = 1\nallow = []\n',
    'helper = "Bad Name"\nversion = 1\nallow = []\n',
    'helper = "h"\nversion = "1"\nallow = []\n',
    'helper = "h"\nversion = 0\nallow = []\n',
    'helper = "h"\nversion = true\nallow = []\n',
    'helper = "h"\nversion = 1\nallow = "add Note (text)"\n',
    'helper = "h"\nversion = 1\nallow = [3]\n',
    'helper = "h"\nversion = 1\nallow = [\n',
    '[sec]\nhelper = "h"\n',
])
def test_bad_top_level_rejects(tmp_path, owner, text):
    priv, pub = owner
    p = write(tmp_path, "s.toml", text, priv)
    with pytest.raises(SlipError):
        load_slip(p, pub)


def test_helper_called_owner_is_rejected(tmp_path, owner):
    priv, pub = owner
    assert OWNER == "owner" and HELPER_NAME.fullmatch(OWNER)
    p = write(tmp_path, "s.toml", slip_text(helper="owner"), priv)
    with pytest.raises(SlipError, match="reserved"):
        load_slip(p, pub)
    ok = write(tmp_path, "t.toml", slip_text(helper="owner-helper"), priv)
    assert load_slip(ok, pub).helper == "owner-helper"


def test_empty_allow_is_fine_and_denies(tmp_path, owner):
    priv, pub = owner
    p = write(tmp_path, "s.toml", slip_text(allow=()), priv)
    slip = load_slip(p, pub)
    assert slip.grants == ()


# ---- signing ---------------------------------------------------------------

def test_load_good_slip(tmp_path, owner):
    priv, pub = owner
    p = write(tmp_path, "s.toml", slip_text(), priv)
    assert p.with_name("s.toml.sig").exists()
    slip = load_slip(p, pub)
    assert (slip.helper, slip.version) == ("h", 1)
    assert slip.source == p.read_bytes()
    assert slip.signer_key_id == keys.key_id(pub)


def test_missing_sig_fails(tmp_path, owner):
    priv, pub = owner
    p = write(tmp_path, "s.toml", slip_text(), priv, sign=False)
    with pytest.raises(SlipError):
        load_slip(p, pub)


def test_edited_after_signing_fails(tmp_path, owner):
    priv, pub = owner
    p = tmp_path / "cloud-helper.toml"
    shutil.copy(DEMO / "cloud-helper.toml", p)
    sign_slip(p, priv)
    load_slip(p, pub)
    p.write_text(p.read_text().replace(
        '"link Task TOUCHES CodeArea",', '"link Task TOUCHES CodeArea",\n  "remove Decision",'))
    with pytest.raises(SlipError, match="signature"):
        load_slip(p, pub)


def test_signed_by_other_key_fails(tmp_path, owner):
    _, pub = owner
    other_priv, _ = keys.generate_keypair()
    p = write(tmp_path, "s.toml", slip_text(), other_priv)
    with pytest.raises(SlipError, match="signature"):
        load_slip(p, pub)


def test_garbage_sig_fails(tmp_path, owner):
    priv, pub = owner
    p = write(tmp_path, "s.toml", slip_text(), priv)
    p.with_name("s.toml.sig").write_text("%%%\n")
    with pytest.raises(SlipError):
        load_slip(p, pub)


# ---- slip book -------------------------------------------------------------

def signed_bytes(priv, **kw):
    b = slip_text(**kw).encode()
    return b, keys.sign(priv, b)


def test_book_keeps_newest_and_ignores_older(owner):
    priv, pub = owner
    book = SlipBook(pub)
    assert book.add_bytes(*signed_bytes(priv, version=1))
    assert book.add_bytes(*signed_bytes(priv, version=3))
    assert not book.add_bytes(*signed_bytes(priv, version=2))
    assert book.current("h").version == 3


def test_book_same_version_same_bytes_is_noop(owner):
    priv, pub = owner
    book = SlipBook(pub)
    assert book.add_bytes(*signed_bytes(priv, version=1))
    assert not book.add_bytes(*signed_bytes(priv, version=1))
    assert book.current("h").version == 1


def test_book_same_version_different_bytes_breaks_helper_until_higher(owner):
    priv, pub = owner
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv, version=2))
    with pytest.raises(SlipError, match="two different"):
        book.add_bytes(*signed_bytes(priv, version=2, allow=("add Note (text)", "remove Task")))
    assert book.current("h") is None
    # the old and same versions do not revive it
    assert not book.add_bytes(*signed_bytes(priv, version=1))
    assert not book.add_bytes(*signed_bytes(priv, version=2))
    assert book.current("h") is None
    assert book.add_bytes(*signed_bytes(priv, version=3))
    assert book.current("h").version == 3


def test_book_rejects_bad_signature_and_keeps_old(owner):
    priv, pub = owner
    other, _ = keys.generate_keypair()
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv, version=1))
    with pytest.raises(SlipError):
        book.add_bytes(*signed_bytes(other, version=5))
    assert book.current("h").version == 1


def test_book_other_helpers_unaffected_by_break(owner):
    priv, pub = owner
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv, helper="a", version=1))
    book.add_bytes(*signed_bytes(priv, helper="b", version=1))
    with pytest.raises(SlipError):
        book.add_bytes(*signed_bytes(priv, helper="a", version=1, allow=()))
    assert book.current("a") is None
    assert book.current("b") is not None


def test_load_dir_reports_bad_files_and_never_uses_them(tmp_path, owner):
    priv, pub = owner
    write(tmp_path, "good.toml", slip_text(helper="good"), priv)
    write(tmp_path, "unsigned.toml", slip_text(helper="unsigned"), priv, sign=False)
    write(tmp_path, "badline.toml", slip_text(helper="badline", allow=("add Widget (x)",)), priv)
    tampered = write(tmp_path, "tampered.toml", slip_text(helper="tampered"), priv)
    tampered.write_text(slip_text(helper="tampered", allow=("remove Task",)))
    book = SlipBook(pub)
    errors = book.load_dir(tmp_path)
    assert len(errors) == 3
    assert any(e.startswith("unsigned.toml") for e in errors)
    assert any(e.startswith("badline.toml") for e in errors)
    assert any(e.startswith("tampered.toml") for e in errors)
    assert book.current("good") is not None
    for h in ("unsigned", "badline", "tampered"):
        assert book.current(h) is None


# ---- demo files ------------------------------------------------------------

def test_demo_cloud_slip_is_short():
    assert len((DEMO / "cloud-helper.toml").read_text().splitlines()) <= 12


@pytest.fixture
def demo_book(tmp_path, owner):
    priv, pub = owner
    for name in ("cloud-helper", "laptop-helper"):
        shutil.copy(DEMO / f"{name}.toml", tmp_path / f"{name}.toml")
        sign_slip(tmp_path / f"{name}.toml", priv)
    book = SlipBook(pub)
    assert book.load_dir(tmp_path) == []
    return book


def run(book, helper, action, facts):
    v = check(book.current(helper), helper, action, facts)
    assert isinstance(v, Verdict)
    assert len(v.headline) <= 60
    assert_pasteable(v)
    return v


def test_cloud_adds_task_title_status(demo_book):
    v = run(demo_book, "cloud-helper",
            AddItem("Task", "task-1", {"title": "x", "status": "open"}), Facts())
    assert v.allowed and v.slip_version == 1
    assert v.headline == "Allowed by cloud-helper's slip (version 1)"
    assert v.matched == ("add Task (status, title)",)


def test_cloud_adds_task_with_assignee_refused(demo_book):
    v = run(demo_book, "cloud-helper",
            AddItem("Task", "task-1", {"title": "x", "status": "open", "assignee": "me"}),
            Facts())
    assert not v.allowed
    assert v.missing == ("add Task (assignee)",)
    assert v.headline == "cloud-helper may not add Task (assignee)"
    assert '"add Task (assignee)"' in v.reason


def test_cloud_edits_own_task_status(demo_book):
    v = run(demo_book, "cloud-helper", EditField("task-1", "status", "done", "open"),
            Facts(target_kind="Task", target_created_by="cloud-helper"))
    assert v.allowed
    assert v.matched == ("edit own Task (status)",)


def test_cloud_edits_laptop_task_refused(demo_book):
    v = run(demo_book, "cloud-helper", EditField("task-1", "status", "done", "open"),
            Facts(target_kind="Task", target_created_by="laptop-helper"))
    assert not v.allowed
    assert v.missing == ("edit Task (status)",)


def test_cloud_edits_task_title_refused_even_if_own(demo_book):
    v = run(demo_book, "cloud-helper", EditField("task-1", "title", "n", "o"),
            Facts(target_kind="Task", target_created_by="cloud-helper"))
    assert not v.allowed
    assert v.missing == ("edit Task (title)",)


def test_cloud_edits_decision_title_refused(demo_book):
    v = run(demo_book, "cloud-helper", EditField("decision-1", "title", "n", "o"),
            Facts(target_kind="Decision", target_created_by="laptop-helper"))
    assert not v.allowed
    assert v.missing == ("edit Decision (title)",)
    assert v.headline == "cloud-helper may not edit Decision (title)"


def test_cloud_removes_decision_with_link_refused(demo_book):
    facts = Facts(target_kind="Decision", target_created_by="laptop-helper",
                  attached_links=(AttachedLink("APPLIES_TO", "out", "CodeArea", "area-1"),))
    v = run(demo_book, "cloud-helper", RemoveItem("decision-email-login"), facts)
    assert not v.allowed
    assert v.headline == "cloud-helper may not remove Decision"
    assert v.missing == ("remove Decision", "unlink Decision APPLIES_TO CodeArea")
    assert v.reason == ('cloud-helper\'s slip (version 1) has no lines '
                        '"remove Decision", "unlink Decision APPLIES_TO CodeArea".')


def test_laptop_removes_task_with_links_allowed(demo_book):
    facts = Facts(target_kind="Task", target_created_by="cloud-helper", attached_links=(
        AttachedLink("TOUCHES", "out", "CodeArea", "area-1"),
        AttachedLink("ABOUT", "in", "Note", "note-1"),
    ))
    v = run(demo_book, "laptop-helper", RemoveItem("task-1"), facts)
    assert v.allowed
    assert v.matched == ("remove Task", "unlink Task TOUCHES CodeArea",
                         "unlink Note ABOUT Task")


def test_laptop_cannot_remove_decision_or_rule(demo_book):
    for kind in ("Decision", "Rule"):
        v = run(demo_book, "laptop-helper", RemoveItem("x-1"),
                Facts(target_kind=kind, target_created_by="laptop-helper"))
        assert not v.allowed
        assert v.missing == (f"remove {kind}",)


def test_laptop_replaces_link_but_cannot_unlink_it(demo_book):
    facts = Facts(from_kind="Decision", to_kind="Decision")
    assert run(demo_book, "laptop-helper", AddLink("REPLACES", "a-1", "b-1"), facts).allowed
    v = run(demo_book, "laptop-helper", RemoveLink("REPLACES", "a-1", "b-1"), facts)
    assert not v.allowed and v.missing == ("unlink Decision REPLACES Decision",)


def test_cloud_links(demo_book):
    ok = run(demo_book, "cloud-helper", AddLink("ABOUT", "n-1", "t-1"),
             Facts(from_kind="Note", to_kind="Task"))
    assert ok.allowed
    bad = run(demo_book, "cloud-helper", RemoveLink("ABOUT", "n-1", "t-1"),
              Facts(from_kind="Note", to_kind="Task"))
    assert not bad.allowed and bad.missing == ("unlink Note ABOUT Task",)


def test_helper_with_no_slip_refused(demo_book):
    v = run(demo_book, "stranger", AddItem("Note", "note-1", {"text": "x"}), Facts())
    assert not v.allowed
    assert v.headline == "stranger has no slip"
    assert v.slip_version is None
    assert v.missing == ("add Note (text)",)


def test_slip_for_other_helper_refused(demo_book):
    v = check(demo_book.current("cloud-helper"), "laptop-helper",
              AddItem("Note", "note-1", {"text": "x"}), Facts())
    assert not v.allowed and len(v.headline) <= 60


def test_broken_helper_refused_everything(owner):
    priv, pub = owner
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv, version=1))
    with pytest.raises(SlipError):
        book.add_bytes(*signed_bytes(priv, version=1, allow=()))
    v = run(book, "h", AddItem("Note", "note-1", {"text": "x"}), Facts())
    assert not v.allowed


def test_missing_facts_fail_closed(demo_book):
    for action in (EditField("t-1", "status", "d", None), RemoveItem("t-1")):
        assert not run(demo_book, "laptop-helper", action, Facts()).allowed
    assert not run(demo_book, "laptop-helper", AddLink("ABOUT", "n-1", "t-1"), Facts()).allowed


def test_missing_lines_deduplicated(demo_book):
    facts = Facts(target_kind="Decision", target_created_by="x", attached_links=(
        AttachedLink("APPLIES_TO", "out", "CodeArea", "a-1"),
        AttachedLink("APPLIES_TO", "out", "CodeArea", "a-2"),
    ))
    v = run(demo_book, "cloud-helper", RemoveItem("decision-1"), facts)
    assert v.missing == ("remove Decision", "unlink Decision APPLIES_TO CodeArea")


def test_own_remove_grant(tmp_path, owner):
    priv, pub = owner
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv, allow=("remove own Task",)))
    mine = run(book, "h", RemoveItem("t-1"), Facts(target_kind="Task", target_created_by="h"))
    assert mine.allowed
    theirs = run(book, "h", RemoveItem("t-1"), Facts(target_kind="Task", target_created_by="z"))
    assert not theirs.allowed and theirs.missing == ("remove Task",)


def test_long_helper_name_headline_capped(owner):
    priv, pub = owner
    name = "a" * 64
    v = check(None, name, RemoveItem("x-1"), Facts(target_kind="Decision"))
    assert len(v.headline) <= 60
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv, helper=name, allow=()))
    v = check(book.current(name), name, RemoveItem("x-1"), Facts(target_kind="Decision"))
    assert not v.allowed and len(v.headline) <= 60


def test_grant_is_frozen():
    g = Grant("remove", kind="Task")
    with pytest.raises(Exception):
        g.kind = "Note"


# ---- review fixes ----------------------------------------------------------

def test_helper_name_with_trailing_newline_rejected(tmp_path, owner):
    priv, pub = owner
    assert HELPER_NAME.fullmatch("h\n") is None and HELPER_NAME.match("h\n") is None
    p = write(tmp_path, "x.toml", 'helper = "h\\n"\nversion = 1\nallow = []\n', priv)
    with pytest.raises(SlipError):
        load_slip(p, pub)


def test_garbage_sig_file_does_not_stop_load_dir(tmp_path, owner):
    priv, pub = owner
    for name in ("cloud-helper", "laptop-helper"):
        shutil.copy(DEMO / f"{name}.toml", tmp_path / f"{name}.toml")
        sign_slip(tmp_path / f"{name}.toml", priv)
    (tmp_path / "junk.toml").write_text(slip_text(helper="junk"))
    (tmp_path / "junk.toml.sig").write_bytes(b"\xff\xfe\x80garbage")
    book = SlipBook(pub)
    errors = book.load_dir(tmp_path)
    assert len(errors) == 1 and errors[0].startswith("junk.toml")
    assert book.current("cloud-helper") is not None
    assert book.current("laptop-helper") is not None
    assert book.current("junk") is None


def test_impossible_links_refused_with_no_slip_line(demo_book):
    seeded = Facts(from_kind="Task", to_kind="CodeArea")
    for action, facts in (
        (RemoveLink("APPLIES_TO", "task-12", "area-auth"), seeded),
        (RemoveLink("TOUCHES", "area-auth", "task-12"), Facts(from_kind="CodeArea", to_kind="Task")),
        (AddLink("APPLIES_TO", "task-12", "area-auth"), seeded),
    ):
        v = run(demo_book, "laptop-helper", action, facts)
        assert not v.allowed and v.missing == ()
        assert "cannot join" in v.reason
    # also when the impossible link is attached to an item being removed
    v = run(demo_book, "laptop-helper", RemoveItem("task-1"), Facts(
        target_kind="Task", attached_links=(AttachedLink("APPLIES_TO", "out", "CodeArea", "a-1"),)))
    assert not v.allowed and v.missing == ()


def test_conflict_refuses_even_when_a_slip_is_passed(owner):
    priv, pub = owner
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv))
    slip = book.current("h")
    action = AddItem("Note", "note-1", {"text": "x"})
    assert check(slip, "h", action, Facts()).allowed
    v = check(slip, "h", action, Facts(), conflict=2)
    assert not v.allowed and v.missing == () and len(v.headline) <= 60
    assert "two different signed slips claim version 2" in v.reason.lower()


def test_remove_with_forbidden_attached_link_gets_the_remove_refusal(demo_book):
    facts = Facts(target_kind="Task", attached_links=(
        AttachedLink("APPLIES_TO", "out", "CodeArea", "a-1"),
        AttachedLink("TOUCHES", "out", "CodeArea", "a-2")))
    # the slip grants every legal line, yet the forbidden link still blocks the removal
    v = run(demo_book, "laptop-helper", RemoveItem("task-1"), facts)
    assert not v.allowed and v.missing == ()
    assert v.headline == "laptop-helper may not remove Task"
    assert "APPLIES_TO cannot join Task to CodeArea" in v.reason
    assert "no slip line can grant" in v.reason
    # a helper lacking the legal lines is offered those, never the forbidden one
    v = run(demo_book, "cloud-helper", RemoveItem("task-1"), facts)
    assert not v.allowed
    assert v.headline == "cloud-helper may not remove Task" and len(v.headline) <= 60
    assert "APPLIES_TO cannot join Task to CodeArea" in v.reason
    assert v.missing == ("remove Task", "unlink Task TOUCHES CodeArea")
    assert_pasteable(v)


def test_sign_slip_refuses_unparsable_slip(tmp_path, owner):
    priv, pub = owner
    p = tmp_path / "bad.toml"
    p.write_text(slip_text(allow=("add Widget (x)",)))
    with pytest.raises(SlipError):
        sign_slip(p, priv)
    assert not (tmp_path / "bad.toml.sig").exists()
    p.write_text("this is = = not toml")
    with pytest.raises(SlipError):
        sign_slip(p, priv)
    assert not (tmp_path / "bad.toml.sig").exists()
    with pytest.raises(SlipError):
        sign_slip(tmp_path / "missing.toml", priv)


def test_conflicting_slips_refusal_says_why(owner):
    priv, pub = owner
    book = SlipBook(pub)
    book.add_bytes(*signed_bytes(priv, version=3))
    with pytest.raises(SlipError):
        book.add_bytes(*signed_bytes(priv, version=3, allow=()))
    assert book.conflict("h") == 3
    v = book.check("h", AddItem("Note", "note-1", {"text": "x"}), Facts())
    assert not v.allowed and v.missing == () and len(v.headline) <= 60
    assert "no permission slip" not in v.reason and "no slip" not in v.headline
    assert "two different signed slips claim version 3" in v.reason.lower()
    assert "newer version" in v.reason
    # a higher version clears it
    book.add_bytes(*signed_bytes(priv, version=4))
    assert book.conflict("h") is None
    assert book.check("h", AddItem("Note", "note-1", {"text": "x"}), Facts()).allowed


# ---- helper keys -----------------------------------------------------------

def key_text(pub):
    import base64
    return base64.b64encode(pub.public_bytes_raw()).decode("ascii")


def test_slip_with_good_key_loads_and_exposes_it(tmp_path, owner):
    _, helper_pub = keys.generate_keypair()
    text = f'key = "{key_text(helper_pub)}"\ncopy = "laptop"\n' + slip_text()
    p = write(tmp_path, "h.toml", text, owner[0])
    slip = load_slip(p, owner[1])
    assert slip.copy == "laptop"
    assert slip.key is not None and slip.key_id == keys.key_id(helper_pub)
    assert slip.key.public_bytes_raw() == helper_pub.public_bytes_raw()


def test_slip_without_key_has_none(tmp_path, owner):
    p = write(tmp_path, "h.toml", slip_text(), owner[0])
    slip = load_slip(p, owner[1])
    assert slip.key is None and slip.key_id is None and slip.copy is None


@pytest.mark.parametrize("bad", [
    "not base64 !!", "AAAA", "", "QUJD",  # not base64 / too short / empty / 3 bytes
])
def test_bad_key_rejects_the_slip(tmp_path, owner, bad):
    p = write(tmp_path, "h.toml", f'key = "{bad}"\n' + slip_text(), owner[0])
    with pytest.raises(SlipError, match="key"):
        load_slip(p, owner[1])


def test_wrong_length_key_rejected(tmp_path, owner):
    import base64
    for n in (31, 33, 64):
        k = base64.b64encode(b"\x01" * n).decode()
        p = write(tmp_path, f"h{n}.toml", f'key = "{k}"\n' + slip_text(), owner[0])
        with pytest.raises(SlipError, match="key"):
            load_slip(p, owner[1])


def test_key_must_be_a_string(tmp_path, owner):
    p = write(tmp_path, "h.toml", "key = 5\n" + slip_text(), owner[0])
    with pytest.raises(SlipError, match="key"):
        load_slip(p, owner[1])


def test_editing_the_key_after_signing_fails_the_signature(tmp_path, owner):
    _, pub1 = keys.generate_keypair()
    _, pub2 = keys.generate_keypair()
    p = write(tmp_path, "h.toml", f'key = "{key_text(pub1)}"\ncopy = "laptop"\n' + slip_text(), owner[0])
    p.write_text(p.read_text().replace(key_text(pub1), key_text(pub2)))
    with pytest.raises(SlipError, match="signature"):
        load_slip(p, owner[1])


def test_sign_slip_refuses_a_bad_key(tmp_path, owner):
    p = tmp_path / "h.toml"
    p.write_text('key = "nope"\n' + slip_text())
    with pytest.raises(SlipError):
        sign_slip(p, owner[0])
    assert not (tmp_path / "h.toml.sig").exists()


def test_demo_slips_without_a_key_still_load(tmp_path, owner):
    for f in DEMO.glob("*.toml"):
        p = tmp_path / f.name
        shutil.copy(f, p)
        sign_slip(p, owner[0])
        assert load_slip(p, owner[1]).key is None


@pytest.mark.parametrize("line", [
    "remove Refusal", "edit Helper (name)", "unlink Refusal TOUCHED Decision",
    "add Slip (version)", "link Refusal BY Helper",
    "add Kind (name)", "edit Field (name)", "remove Kind", "add SlipLine (verb)",
    "link SlipLine COVERS Kind", "link Slip ALLOWS SlipLine", "unlink Helper CURRENT_SLIP Slip",
    "link SlipLine FIELD Field", "link Kind HAS_FIELD Field", "link SlipLine FROM Kind",
    "link SlipLine TO Kind",
])
def test_no_slip_line_can_name_a_system_kind_or_link(tmp_path, owner, line):
    p = write(tmp_path, "h.toml", slip_text(allow=(line,)), owner[0])
    with pytest.raises(SlipError):
        load_slip(p, owner[1])


# ---- the copy line: a helper's key is bound to one copy ---------------------------------

def test_slip_with_a_key_but_no_copy_is_rejected(tmp_path, owner):
    _, helper_pub = keys.generate_keypair()
    text = f'key = "{key_text(helper_pub)}"\n' + slip_text()
    p = tmp_path / "h.toml"
    p.write_text(text)
    with pytest.raises(SlipError, match="must also name the copy"):
        sign_slip(p, owner[0])  # never signed
    assert not (tmp_path / "h.toml.sig").exists()
    signed = write(tmp_path, "h2.toml", text, owner[0])  # signed anyway: still not loaded
    with pytest.raises(SlipError, match="must also name the copy"):
        load_slip(signed, owner[1])


@pytest.mark.parametrize("bad", ['"Laptop"', '"has space"', '""', "5", '"x' + "a" * 64 + '"'])
def test_bad_copy_name_rejects_the_slip(tmp_path, owner, bad):
    p = tmp_path / "h.toml"
    p.write_text(f"copy = {bad}\n" + slip_text())
    with pytest.raises(SlipError, match="copy"):
        sign_slip(p, owner[0])


def test_copy_alone_is_allowed(tmp_path, owner):
    p = write(tmp_path, "h.toml", 'copy = "cloud"\n' + slip_text(), owner[0])
    slip = load_slip(p, owner[1])
    assert slip.copy == "cloud" and slip.key is None


# ---- history and views ------------------------------------------------------

def _book(owner, *items):
    """A book with each (version, allow) for helper "h" added in order (clashes swallowed)."""
    priv, pub = owner
    book = SlipBook(pub)
    for version, allow in items:
        try:
            book.add_bytes(*signed_bytes(priv, version=version, allow=allow))
        except SlipError:
            pass
    return book


A, B = ("add Note (text)",), ("add Note (text)", "remove Task")


def test_history_keeps_every_valid_version_and_decisions_stay(owner):
    book = _book(owner, (1, A), (3, B), (2, A))
    assert [s.version for s in book.history("h")] == [1, 2, 3]
    assert book.helpers() == ["h"]
    assert book.current("h").version == 3  # the older one arriving later changes nothing
    assert book.history("nobody") == []


def test_bad_signature_never_reaches_history(owner):
    priv, pub = owner
    other, _ = keys.generate_keypair()
    book = SlipBook(pub)
    with pytest.raises(SlipError):
        book.add_bytes(*signed_bytes(other, version=1))
    assert book.helpers() == []


def test_history_marks_a_clashing_version_blocked_once(owner):
    book = _book(owner, (1, A), (2, A), (2, B))
    hist = book.history("h")
    assert [(s.version, s.blocked) for s in hist] == [(1, False), (2, True)]
    assert book.current("h") is None and book.conflict("h") == 2


def test_slip_views_shape_and_current(owner):
    views = slip_views(_book(owner, (1, B), (2, A)))
    assert views == [SlipView("h", 1, ("add Note (text)", "remove Task"), False, False),
                     SlipView("h", 2, ("add Note (text)",), True, False)]


def test_slip_views_blocked_version(owner):
    views = slip_views(_book(owner, (1, A), (2, A), (2, B)))
    assert views == [SlipView("h", 1, ("add Note (text)",), False, False),
                     SlipView("h", 2, (), False, True)]


def test_slip_views_blocked_then_higher_version_is_current(owner):
    views = slip_views(_book(owner, (2, A), (2, B), (3, A)))
    assert [(v.version, v.current, v.blocked) for v in views] == [
        (2, False, True), (3, True, False)]


def test_slip_views_are_the_same_in_any_order(owner):
    import itertools
    items = [(1, A), (2, A), (2, B), (3, B)]
    results = {tuple(slip_views(_book(owner, *order))) for order in itertools.permutations(items)}
    assert len(results) == 1


def test_slip_views_lines_are_canonical_and_sorted(owner):
    views = slip_views(_book(owner, (1, ("edit own Task (title, status)", "add Note (text)"))))
    assert views[0].lines == ("add Note (text)", "edit own Task (status, title)")


def test_slip_views_sort_by_helper(owner):
    priv, pub = owner
    book = SlipBook(pub)
    for h in ("zed", "abe"):
        book.add_bytes(*signed_bytes(priv, helper=h))
    assert [v.helper for v in slip_views(book)] == ["abe", "zed"]
