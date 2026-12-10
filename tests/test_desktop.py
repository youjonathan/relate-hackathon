"""`python -m gatekeeper.desktop homes` (HOME in a temporary folder) and the desktop app's pure parts,
read by node's own test runner (desktop/test/*.test.js)."""
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import copy as copy_mod, githubkeys, keys, passkeys, slips
from gatekeeper.name import PRODUCT_NAME

ROOT = Path(__file__).resolve().parent.parent


def homes_with(tmp_path: Path, states: dict[str, str | None], joins: dict[str, str] | None = None) -> list[dict]:
    """Run `homes` with HOME in tmp_path; `states` maps a home folder name to start.json's text (None: no file),
    `joins` a home folder name to join.json's text."""
    root = tmp_path / ".local" / "share" / PRODUCT_NAME
    for name, text in states.items():
        (root / name / "copy").mkdir(parents=True)
        if text is not None:
            (root / name / "start.json").write_text(text)
    for name, text in (joins or {}).items():
        (root / name / "copy").mkdir(parents=True, exist_ok=True)
        (root / name / "join.json").write_text(text)
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"}
    run = subprocess.run([sys.executable, "-m", "gatekeeper.desktop", "homes"], env=env, capture_output=True,
                         text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_no_homes(tmp_path):
    assert homes_with(tmp_path, {}) == []


def test_one_home(tmp_path):
    state = json.dumps({"project": "/p/team", "person": "jonathan", "port": 8771})
    found = homes_with(tmp_path, {"team-1": state, "half-made": None, "broken-2": "{not json"})
    home = tmp_path / ".local" / "share" / PRODUCT_NAME / "team-1"
    assert found == [{"kind": "start", "project": "/p/team", "person": "jonathan", "copy_dir": str(home / "copy"),
                      "home": str(home), "port": 8771}]


def test_two_homes_in_order_and_person_may_be_missing(tmp_path):
    found = homes_with(tmp_path, {"b-2": json.dumps({"project": "/p/b", "port": 8772}),
                                  "a-1": json.dumps({"project": "/p/a", "person": "", "port": 8771})})
    assert [h["project"] for h in found] == ["/p/a", "/p/b"]
    assert [h["person"] for h in found] == [None, None]


def test_joined_home_has_kind_join_and_no_person(tmp_path):
    joiner = json.dumps({"version": 1, "role": "joiner", "project": "/p/team", "person": "lee", "copy": "x"})
    owner_invites = json.dumps({"version": 1, "role": "owner", "invites": {}})
    found = homes_with(tmp_path, {"a-owner": json.dumps({"project": "/p/a", "person": "jonathan", "port": 8771})},
                       {"b-join": joiner, "a-owner": owner_invites, "c-bad": "{nope", "d-other": "[]"})
    root = tmp_path / ".local" / "share" / PRODUCT_NAME
    assert [(h["kind"], h["project"], h["person"]) for h in found] == [("start", "/p/a", "jonathan"),
                                                                       ("join", "/p/team", None)]
    assert found[1] == {"kind": "join", "project": "/p/team", "person": None,
                        "copy_dir": str(root / "b-join" / "copy"), "home": str(root / "b-join"), "port": None}


def test_desktop_parts_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the desktop app's tests do not run")
    files = sorted(glob.glob(str(ROOT / "desktop" / "test" / "*.test.js")))
    run = subprocess.run([node, "--test", *files], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


# ---- `people` and the key the node code makes ----------------------------------------------------------

def node_key_and_signature(statement: str) -> dict:
    """A key and a signature made by the app's own code (desktop/github.js), run under node."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on the path here, so the desktop app's key code does not run")
    script = ("const g = require('./desktop/github.js'); const k = g.makeKey();"
              "console.log(JSON.stringify({public_key: k.publicKey, fingerprint: k.fingerprint,"
              " sig: g.signStatement(k.privateDer, process.argv[1])}));")
    run = subprocess.run([node, "-e", script, statement], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def people_in(tmp_path: Path, statement: str = "{}"):
    """A copy with a passkey person (ann) and a GitHub person (jonathan, with a key the node code made),
    both slips signed by the owner; returns (copy folder, the node key's data)."""
    owner_private, owner_public = keys.generate_keypair()
    owner_pub = tmp_path / "owner.pub"
    keys.save_public_key(owner_public, owner_pub)
    folder = copy_mod.init_copy(tmp_path / "copy", "laptop", owner_pub, ROOT / "kinds" / "team.toml")
    copy = copy_mod.Copy.open(folder)
    made = node_key_and_signature(statement)
    _, carrier = keys.generate_keypair()
    _, carrier2 = keys.generate_keypair()
    pk = passkeys.SoftwarePasskey()
    texts = {
        "ann": slips.person_slip_text("ann", keys.public_key_b64(carrier), "laptop", passkeys.b64u_encode(pk.public_key_spki_der),
                                      passkeys.b64u_encode(pk.credential_id), "http://localhost:8771", copy.kinds),
        "jonathan": slips.github_slip_text("jonathan", keys.public_key_b64(carrier2), "laptop", "Jonathan-GH", "4242", made["public_key"],
                                       1, copy.kinds),
    }
    for name, text in texts.items():
        path = tmp_path / f"{name}.toml"
        path.write_text(text)
        slips.sign_slip(path, owner_private, copy.kinds)
        copy_mod.install_slip(copy, path.read_bytes(), (tmp_path / f"{name}.toml.sig").read_text())
    return folder, made, pk


def people(folder: Path, home: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(home), "PYTHONPATH": str(ROOT / "src"), "DO_NOT_TRACK": "1"}
    return subprocess.run([sys.executable, "-m", "gatekeeper.desktop", "people", str(folder)], env=env,
                          capture_output=True, text=True, timeout=120)


def test_people_lists_both_forms_with_their_fingerprints(tmp_path):
    folder, made, pk = people_in(tmp_path)
    run = people(folder, tmp_path)
    assert run.returncode == 0, run.stderr
    found = json.loads(run.stdout)
    assert [p["person"] for p in found] == ["ann", "jonathan"]
    ann, jonathan = found
    assert ann == {"person": "ann", "form": "passkey", "github": None, "github_id": None, "github_key": None,
                   "fingerprint": passkeys.key_fingerprint(pk.public_key_spki_der)}
    assert jonathan == {"person": "jonathan", "form": "github", "github": "Jonathan-GH", "github_id": "4242",
                    "github_key": made["public_key"], "fingerprint": made["fingerprint"]}


def test_people_names_no_helper_and_fails_plainly_on_a_folder_that_is_not_a_copy(tmp_path):
    folder, _made, _pk = people_in(tmp_path)
    assert [p["person"] for p in json.loads(people(folder, tmp_path).stdout)] == ["ann", "jonathan"]
    run = people(tmp_path / "nowhere", tmp_path)
    assert run.returncode == 1 and "not a copy folder" in run.stderr
    bad = subprocess.run([sys.executable, "-m", "gatekeeper.desktop", "people"], capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, timeout=60)
    assert bad.returncode == 2 and "usage" in bad.stderr


def test_a_key_and_signature_made_by_the_node_code_verify_with_the_python_side(tmp_path):
    statement = '{"what":"change of mind","sentence":"caf\u00e9 \u2713"}'
    made = node_key_and_signature(statement)
    assert githubkeys.key_fingerprint(made["public_key"]) == made["fingerprint"]
    assert githubkeys.signature_problem(made["public_key"], made["sig"], statement) is None
    assert githubkeys.signature_problem(made["public_key"], made["sig"], statement + " ") is not None
    assert len(made["sig"]) == 86 and "=" not in made["sig"]
