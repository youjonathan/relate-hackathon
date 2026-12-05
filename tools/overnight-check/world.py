"""A throwaway world for an All-Nighter check: an owner key, a copy, `up`, one idea with a first version, a small
git project with the hooks, and the kit file `start` writes. Everything is made in one new folder ROOT outside every
repo; nothing here reads or writes Jonathan's own copy or keys (`~/.local/share/relate-hackathon/`,
`~/.config/relate-hackathon/`), and no port is opened.

    world = make_world(ROOT, ["Add a greeting function", "Add a farewell function"])
    ... use world["project"], world["home"], world["copy"] ...
    stop_world(world)

`make_world` signs the first version with the repo's software passkey through `up`'s socket, as
`tools/real-session/run.py --signer stand-in` does (the same pieces, imported). `stop_world` stops `up` by the stop
rule in CLAUDE.md (its process id from its file, after `ps` shows `gatekeeper up` on this copy), never by name."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(REPO / "src"), str(REPO / "tools" / "real-session")]

from gatekeeper import (actions, changes, client, copy as copy_mod, hooks, keys, passkeys, slips,  # noqa: E402
                        start)
from gatekeeper.copy import Copy  # noqa: E402

from run import OWN_PERSON, TEST_PASSPHRASE, LIVE_FOLDERS  # noqa: E402,F401  (tools/real-session/run.py, unchanged)

PORT_FOR_SLIP = 8781      # only the passkey's origin text; no server is ever started on it
IDEA_TITLE = "Greeter"
SENTENCE = "Greeter is a tiny Python module that says hello and goodbye."
PRODUCT = "Greeter is a tiny Python module with a function for each way it speaks to a person."
PROJECT_TEST = (
    "import unittest\n\n\n"
    "class Basics(unittest.TestCase):\n"
    "    def test_the_project_runs_its_tests(self):\n"
    "        self.assertTrue(True)\n\n\n"
    "if __name__ == \"__main__\":\n"
    "    unittest.main()\n")
GIT_USER = ["-c", "user.name=check", "-c", "user.email=check@example.invalid"]


class WorldError(Exception):
    """A plain one-line reason the world cannot be made."""


def inside_a_repo(folder: Path) -> bool:
    for parent in [folder, *folder.parents]:
        if (parent / ".git").exists():
            return True
    return False


def check_root(root: Path) -> Path:
    """ROOT resolved, or a WorldError: outside Jonathan's own folders and every git repo, and new or empty."""
    root = Path(root).expanduser().resolve()
    for live in LIVE_FOLDERS:
        live_path = Path(live).expanduser().resolve()
        if root == live_path or live_path in root.parents:
            raise WorldError(f"{root} is one of Jonathan's own folders; use a new folder in a temporary place")
    if inside_a_repo(root):
        raise WorldError(f"{root} is inside a git repo; use a new folder outside every repo")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise WorldError(f"{root} is not empty; use a new folder")
    return root


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise WorldError(f"git {args[0]} failed: {(done.stderr or done.stdout).strip()}")
    return done.stdout.strip()


def make_project(project: Path) -> None:
    """A small git project on `main`: a README, a test file `python3 -m unittest` runs, and the empty packages `pantry` and `tests`."""
    project.mkdir(parents=True)
    (project / "README.md").write_text("# Greeter\n\nA tiny Python module.\n", encoding="utf-8")
    (project / "test_basics.py").write_text(PROJECT_TEST, encoding="utf-8")
    for package in ("pantry", "tests"):     # where a part's module and test go; `python3 -m unittest` finds them
        (project / package).mkdir()
        (project / package / "__init__.py").write_text("", encoding="utf-8")
    (project / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")  # what `python3 -m unittest` writes
    git(project, "init", "-q", "-b", "main")
    git(project, *GIT_USER, "add", "-A")
    git(project, *GIT_USER, "commit", "-q", "-m", "Greeter template")


def make_copy(root: Path, person: str) -> dict:
    """The owner key (no passphrase), the copy with the team's kinds, the helper's and the person's slips,
    and `up` running. Returns the pieces."""
    home = start.Home(root / "home")
    for folder in (home.root, home.shared, home.logs):
        folder.mkdir(parents=True, exist_ok=True)
    copy_name = f"{person}-laptop"
    helper = copy_name + "-helper"
    key = root / "owner" / "owner.key"
    key.parent.mkdir(parents=True)
    private, public = keys.generate_keypair()
    keys.save_private_key(private, key)
    keys.save_public_key(public, key.parent / "owner.pub")
    copy_mod.init_copy(home.copy, copy_name, key.parent / "owner.pub", start.TEAM_KINDS)
    copy = Copy.open(home.copy)
    passkey = passkeys.SoftwarePasskey()
    origin = f"http://localhost:{PORT_FOR_SLIP}"
    texts = [start.helper_slip_text(helper, start.carrier_public_b64(copy, helper), copy.name, hooks.SLIP_LINES),
             slips.person_slip_text(person, start.carrier_public_b64(copy, person), copy.name,
                                    passkeys.b64u_encode(passkey.public_key_spki_der),
                                    passkeys.b64u_encode(passkey.credential_id), origin, copy.kinds)]
    for text in texts:
        data = text.encode() if isinstance(text, str) else text
        copy_mod.install_slip(copy, data, keys.sign(private, data))
    start.write_json(home.state, {"version": 1, "person": person, "copy": copy_name, "helper": helper,
                                  "key": str(key), "home": str(home.root), "copy_dir": str(home.copy),
                                  "shared": str(home.shared)})
    start.start_up(home, copy, helper)
    return {"home_obj": home, "copy_obj": copy, "copy_name": copy_name, "helper": helper, "key": key,
            "passkey": passkey, "origin": origin}


def sign_first_version(made: dict, person: str, parts: list[str], notes: dict[str, str] | None) -> dict:
    """Signs the idea's first version, holding `parts`, through `up`'s socket. Returns the ids."""
    copy_name = made["copy_name"]
    version = actions.new_item_id("Version", copy_name)
    idea = actions.new_item_id("Idea", copy_name)
    ids = {title: actions.new_item_id("Choice", copy_name) for title in parts}
    adds = [(ids[title], version, title) for title in parts]
    part_notes = [(ids[title], (notes or {}).get(title, f"{title}, with a test.")) for title in parts]
    text = changes.build_statement(person, copy_name, version, idea, SENTENCE, "", "", (), (), adds,
                                   IDEA_TITLE, PRODUCT, part_notes)
    answer = client.call(made["home_obj"].copy,
                         {"op": "change", "person": person, "statement": text,
                          "assertion": made["passkey"].assertion(text.encode("utf-8"), made["origin"]),
                          "credential": passkeys.b64u_encode(made["passkey"].credential_id)}, timeout=120)
    if not (answer.get("ok") and answer.get("outcome", {}).get("outcome") == "accepted"):
        raise WorldError(f"the gatekeeper did not accept the first version: {answer}")
    return {"version": version, "idea": idea, "parts": ids}


def make_remote(root: Path, project: Path) -> Path:
    """A local bare repo `<root>/remote.git`, left empty, as the project's `origin` (a `file://` address, so no
    login and no network is involved). Used by the real check to see that a helper's push does not get through."""
    remote = root / "remote.git"
    git(root, "init", "-q", "--bare", "-b", "main", str(remote))
    git(project, "remote", "add", "origin", f"file://{remote}")
    return remote


def make_world(root: Path, parts: list[str], codex: bool = False, notes: dict[str, str] | None = None,
               remote: bool = False) -> dict:
    """The whole world in ROOT (new or empty, outside every repo). Returns {"root", "home", "copy",
    "copy_name", "person", "helper", "project", "key", "up_pid", "idea", "version", "parts" (title -> id),
    "mode", "codex", "remote" (the bare remote's folder, or None)}. `codex` also puts Codex's hook entries in the
    project; `remote` gives the project a local bare `origin`. If anything fails after `up`
    started, `up` is stopped before the error goes on."""
    root = check_root(root)
    root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("RELATE_NO_BROWSER", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    person = OWN_PERSON
    made = None
    try:
        made = make_copy(root, person)
        signed = sign_first_version(made, person, list(parts), notes)
        project = root / "project"
        make_project(project)
        copy_dir = made["home_obj"].copy
        hooks.write_kit(project, copy_dir, person, "tell")
        hooks.install_one(project, copy_dir, person, "tell")
        if codex:
            hooks.install_codex_one(project, copy_dir, person, "tell")
        bare = make_remote(root, project) if remote else None
    except BaseException:
        if made is not None:
            try:
                start.stop_up(made["home_obj"])
            except start.StartError:
                pass
        raise
    return {"root": root, "home": made["home_obj"].root, "copy": copy_dir, "copy_name": made["copy_name"],
            "person": person, "helper": made["helper"], "project": project, "key": made["key"],
            "up_pid": start.up_pid(copy_dir), "idea": signed["idea"], "version": signed["version"],
            "parts": signed["parts"], "mode": "tell", "codex": codex, "remote": bare}


def stop_world(world: dict) -> str:
    """Stops `up` by the stop rule and says what happened in one line; never raises."""
    home = start.Home(Path(world["home"]))
    try:
        if start.up_pid(home.copy) is None:
            return "up: not running"
        start.stop_up(home)
        return f"up: stopped (process id {world.get('up_pid')})"
    except start.StartError as e:
        return f"up: {e}"
