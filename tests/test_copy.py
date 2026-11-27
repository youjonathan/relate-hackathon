from pathlib import Path

import pytest

from gatekeeper import keys
from gatekeeper.actions import AddItem, Facts
from gatekeeper.copy import Copy, CopyError, init_copy, install_slip, load_slipbook
from gatekeeper.slips import SlipError

DEMO = Path(__file__).resolve().parent.parent / "demo" / "slips"


@pytest.fixture
def owner(tmp_path):
    priv, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner.pub")
    return priv, tmp_path / "owner.pub"


@pytest.fixture
def copy(tmp_path, owner):
    init_copy(tmp_path / "copy", "laptop-copy", owner[1])
    return Copy.open(tmp_path / "copy")


def signed(priv, text: str) -> tuple[bytes, str]:
    data = text.encode()
    return data, keys.sign(priv, data)


def slip_text(helper="cloud-helper", version=1, allow=('"add Task (title)"',)):
    return f'helper = "{helper}"\nversion = {version}\nallow = [{", ".join(allow)}]\n'


def test_init_and_open(tmp_path, owner):
    root = init_copy(tmp_path / "c", "my-copy", owner[1])
    c = Copy.open(root)
    assert c.name == "my-copy"
    assert c.slips_dir.is_dir() and c.graph_dir.is_dir()
    assert c.changes_path.exists() and c.refusals_path.exists()
    assert keys.key_id(c.owner_public_key) == keys.key_id(keys.load_public_key(owner[1]))


def test_second_init_refused(tmp_path, owner):
    init_copy(tmp_path / "c", "my-copy", owner[1])
    with pytest.raises(CopyError):
        init_copy(tmp_path / "c", "other", owner[1])


@pytest.mark.parametrize("bad", ["", "Big", "1abc", "a b", "a\n", "x" * 65, "a_b", 5])
def test_bad_name(tmp_path, owner, bad):
    with pytest.raises(CopyError):
        init_copy(tmp_path / "c", bad, owner[1])
    assert not (tmp_path / "c" / "copy.toml").exists()


def test_open_not_a_copy(tmp_path):
    with pytest.raises(CopyError):
        Copy.open(tmp_path)


def test_install_good_slip_is_content_addressed(copy, owner):
    data, sig = signed(owner[0], slip_text())
    p = install_slip(copy, data, sig)
    assert p.parent == copy.slips_dir
    assert p.name.startswith("cloud-helper.v1.") and p.name.endswith(".toml")
    assert len(p.name.split(".")[2]) == 12
    assert p.read_bytes() == data
    assert p.with_name(p.name + ".sig").exists()
    book, errors = load_slipbook(copy)
    assert errors == [] and book.current("cloud-helper").version == 1


def test_install_identical_is_noop(copy, owner):
    data, sig = signed(owner[0], slip_text())
    p1 = install_slip(copy, data, sig)
    before = sorted(copy.slips_dir.iterdir())
    p2 = install_slip(copy, data, sig)
    assert p1 == p2 and sorted(copy.slips_dir.iterdir()) == before


def test_bad_signature_writes_nothing(copy, owner):
    other, _ = keys.generate_keypair()
    data, sig = signed(other, slip_text())
    with pytest.raises(SlipError):
        install_slip(copy, data, sig)
    with pytest.raises(SlipError):
        install_slip(copy, data, "not base64!!")
    assert list(copy.slips_dir.iterdir()) == []


def test_unparsable_slip_writes_nothing(copy, owner):
    data, sig = signed(owner[0], 'helper = "x"\n')
    with pytest.raises(SlipError):
        install_slip(copy, data, sig)
    assert list(copy.slips_dir.iterdir()) == []


def test_same_version_clash_survives_restart_and_higher_clears(copy, owner):
    a = signed(owner[0], slip_text(allow=('"add Task (title)"',)))
    b = signed(owner[0], slip_text(allow=('"add Note (text)"',)))
    install_slip(copy, *a)
    install_slip(copy, *b)
    assert len(list(copy.slips_dir.glob("*.toml"))) == 2
    fresh = Copy.open(copy.root)  # restart
    book, errors = load_slipbook(fresh)
    assert len(errors) == 1 and "two different signed slips" in errors[0]
    assert book.current("cloud-helper") is None
    assert book.conflict("cloud-helper") == 1
    v = book.check("cloud-helper", AddItem("Task", "task-1", {"title": "x"}), Facts())
    assert not v.allowed and "conflict" in v.headline
    install_slip(fresh, *signed(owner[0], slip_text(version=2)))
    book, _ = load_slipbook(Copy.open(copy.root))
    assert book.conflict("cloud-helper") is None
    assert book.current("cloud-helper").version == 2


def test_older_version_installed_later_is_ignored(copy, owner):
    install_slip(copy, *signed(owner[0], slip_text(version=2)))
    install_slip(copy, *signed(owner[0], slip_text(version=1, allow=('"add Note (text)"',))))
    book, errors = load_slipbook(copy)
    assert errors == [] and book.current("cloud-helper").version == 2


def test_slip_edited_on_disk_is_not_used(copy, owner):
    p = install_slip(copy, *signed(owner[0], slip_text()))
    p.write_bytes(p.read_bytes().replace(b"title", b"title, status"))
    book, errors = load_slipbook(copy)
    assert len(errors) == 1 and "signature" in errors[0]
    assert book.current("cloud-helper") is None
    v = book.check("cloud-helper", AddItem("Task", "task-1", {"title": "x"}), Facts())
    assert not v.allowed


def test_demo_slips_install(copy, owner):
    for f in sorted(DEMO.glob("*.toml")):
        install_slip(copy, *signed(owner[0], f.read_text()))
    book, errors = load_slipbook(copy)
    assert errors == []
    assert book.current("laptop-helper") and book.current("cloud-helper")
    assert not list(DEMO.glob("*.sig"))


def test_init_makes_keys_dir(copy):
    assert copy.keys_dir.is_dir()
    assert copy.keys_dir.stat().st_mode & 0o777 == 0o700


def test_create_helper_key(copy):
    from gatekeeper.copy import create_helper_key, load_helper_key
    pub = create_helper_key(copy, "cloud-helper")
    path = copy.keys_dir / "cloud-helper.key"
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(CopyError):
        create_helper_key(copy, "cloud-helper")
    with pytest.raises(CopyError):
        create_helper_key(copy, "Bad Name")
    assert keys.key_id(load_helper_key(copy, "cloud-helper").public_key()) == keys.key_id(pub)


def test_load_helper_key_reads_only_that_file(copy):
    from gatekeeper.copy import create_helper_key, load_helper_key
    assert load_helper_key(copy, "a-helper") is None
    create_helper_key(copy, "a-helper")
    (copy.keys_dir / "b-helper.key").write_text("junk that must not be read")
    assert load_helper_key(copy, "a-helper") is not None
    assert load_helper_key(copy, "c-helper") is None
    assert load_helper_key(copy, "../keys/a-helper") is None  # not a helper name


def test_junk_key_file_named_not_shown(copy):
    from gatekeeper.copy import load_helper_key
    (copy.keys_dir / "bad-helper.key").write_text("SECRET-JUNK-CONTENT")
    with pytest.raises(CopyError) as ei:
        load_helper_key(copy, "bad-helper")
    assert "bad-helper.key" in str(ei.value)
    assert "SECRET-JUNK-CONTENT" not in str(ei.value)


def test_old_copy_without_keys_dir(copy):
    import shutil
    from gatekeeper.copy import load_helper_key
    shutil.rmtree(copy.keys_dir)
    c = Copy.open(copy.root)
    assert load_helper_key(c, "a-helper") is None
