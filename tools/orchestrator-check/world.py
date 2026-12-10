"""The throwaway world's two steps that need Relate itself, run by stills.py under the repo's Python (stills.py runs under
the Python that has Playwright).

    PYTHONPATH=src .venv/bin/python tools/orchestrator-check/world.py prepare COPY_DIR HELPER PROJECT_DIR
    PYTHONPATH=src .venv/bin/python tools/orchestrator-check/world.py tick COPY_DIR LAPTOP

`prepare` gives the played copy a helper that may record (the example's keys are made from fixed words and protect nothing,
as in tools/talk-check/make_helper.py), writes `state.json` naming that helper (the research crew reads it), and makes a small
git project with this copy's All-Nighter kit (what the page server's `--project` and Talk's "Pull an all-nighter" need).
`tick` runs All-Nighter's real hand-out round (`handoutauto.tick`) once, as the laptop LAPTOP: a played copy is named
`<name>-replay`, and its helpers sit on the laptops of the people they belong to. It prints the ids of the hand-offs made.
Nothing outside COPY_DIR and PROJECT_DIR is written."""
import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path

GIT = ["-c", "user.name=check", "-c", "user.email=check@example.invalid"]


def prepare(copy_dir, helper, project):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from gatekeeper import hooks, keys, slips
    from gatekeeper.copy import Copy, install_slip, store_helper_key
    copy = Copy.open(Path(copy_dir))
    owner = Ed25519PrivateKey.from_private_bytes(
        hashlib.sha256("relate example, made for the example only: owner".encode()).digest())
    if not keys.verify(copy.owner_public_key, b"x", keys.sign(owner, b"x")):
        raise SystemExit("The copy's owner key is not the example's fixed one.")
    private, public = keys.generate_keypair()
    store_helper_key(copy, helper, private)
    lines = []
    for line in hooks.SLIP_LINES:   # the saved example's kinds are older than the newest lines (RunChange): those are left out
        try:
            slips.parse_grant(line, copy.kinds)
            lines.append(line)
        except slips.SlipError:
            pass
    body = "".join(f'  "{line}",\n' for line in lines)
    data = (f'helper = "{helper}"\nversion = 1\nkey = "{keys.public_key_b64(public)}"\ncopy = "{copy.name}"\nallow = [\n{body}]\n').encode()
    install_slip(copy, data, keys.sign(owner, data))
    (Path(copy_dir) / "state.json").write_text(json.dumps({"helper": helper}), encoding="utf-8")
    project = Path(project)
    project.mkdir(parents=True)
    (project / "README.md").write_text("# Example project\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], [*GIT, "add", "-A"], [*GIT, "commit", "-q", "-m", "start"]):
        subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True)
    hooks.write_kit(project, copy_dir, "jonathan", "tell")
    print(f"Made {helper} and the project for {copy.name}.")


def tick(copy_dir, laptop):
    from gatekeeper import handoutauto
    handoutauto.client = types.SimpleNamespace(copy_name=lambda _dir: laptop)   # the only thing the tick reads from `client`
    made = []
    for _ in range(handoutauto.CONFIRM + 1):   # a pick is recorded once it has held for CONFIRM ticks in a row, in this one process
        made = handoutauto.tick(Path(copy_dir))
        if made:
            break
    print(json.dumps(made))


if __name__ == "__main__":
    if sys.argv[1:2] == ["prepare"] and len(sys.argv) == 5:
        prepare(*sys.argv[2:])
    elif sys.argv[1:2] == ["tick"] and len(sys.argv) == 4:
        tick(*sys.argv[2:])
    else:
        raise SystemExit(__doc__)
