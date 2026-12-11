"""One Linux copy and one Windows copy exchange signed records through a shared folder; each replays the other's records and ends the same.

    python checks/crossplatform_records.py make   --side linux   --work WORK --out OUT      # this machine's copy writes signed records
    python checks/crossplatform_records.py replay --work WORK --records OUT_A [OUT_B ...]  # a fresh copy replays them all
    python checks/crossplatform_records.py compare DIGEST_FILE_A DIGEST_FILE_B             # the two digest lines must be equal

`make` builds a copy named after its side (`linux` or `windows`; on any machine either name works), signs records with the
repo's own gatekeeper (code areas whose paths come from real files in subfolders through `oscompat.record_path`, a decision,
links), and exports them to `OUT/<side>.jsonl` like `sync.export_records`. `replay` builds a fresh third copy that holds no
helper key, pulls every `*.jsonl` of the given folders into it (`sync.pull`: every signature and permission is checked as on
arrival), checks that no recorded path has a backslash, and prints one line `DIGEST <sha256> items=N links=M records=R`.
The keys are made from fixed seeds so the two machines share one owner and one pair of helper slips without sharing a file;
they exist only for this check.

The POSIX side is Linux (`ubuntu-latest` in .github/workflows/windows.yml): the Mac and Linux share every POSIX code path,
and a macOS runner costs ten times the minutes. tests/test_crossplatform_records.py runs `make` twice and `replay` twice on
one machine, so Modal and the Windows job both exercise it.
"""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from gatekeeper import actions, keys, oscompat  # noqa: E402
from gatekeeper.actions import AddItem, AddLink  # noqa: E402
from gatekeeper.copy import Copy, init_copy, install_slip  # noqa: E402
from gatekeeper.gatekeeper import Gatekeeper  # noqa: E402
from gatekeeper.sync import export_records, pull  # noqa: E402

SIDES = ("linux", "windows")
DEMO = HERE.parent / "demo"
OWNER_SEED = "crossplatform-records-owner"


def seeded_key(name: str) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(f"all-nighter crossplatform check {name}".encode()).digest())


def helper_of(side: str) -> str:
    return f"{side}-helper"


def slip_text(side: str, public_key_text: str) -> bytes:
    """The demo laptop slip, renamed to this side's helper, with the helper's key and copy lines after the version line."""
    text = (DEMO / "slips" / "laptop-helper.toml").read_text(encoding="utf-8").replace('helper = "laptop-helper"', f'helper = "{helper_of(side)}"')
    head, sep, rest = text.partition("\nversion = ")
    version_line, _, tail = rest.partition("\n")
    return f'{head}{sep}{version_line}\nkey = "{public_key_text}"\ncopy = "{side}"\n{tail}'.encode()


def build_copy(work: Path, name: str, holds: str | None) -> Path:
    """A copy folder `work/name` with the owner's key and both sides' slips; it holds the private key of `holds` only."""
    work.mkdir(parents=True, exist_ok=True)
    owner = seeded_key(OWNER_SEED)
    owner_pub = work / "owner.pub"
    keys.save_public_key(owner.public_key(), owner_pub)
    root = init_copy(work / name, name, owner_pub)
    copy = Copy.open(root)
    for side in SIDES:
        pub_file = work / f"{side}.pub"
        keys.save_public_key(seeded_key(side).public_key(), pub_file)
        data = slip_text(side, pub_file.read_text(encoding="utf-8").strip())
        install_slip(copy, data, keys.sign(owner, data))
    if holds:
        keys.save_private_key(seeded_key(holds), copy.keys_dir / f"{helper_of(holds)}.key")
    return root


def make(side: str, work: Path, out: Path) -> int:
    """Sign this side's records. The paths in them come from real files in subfolders of a project folder, so the
    recorded text is whatever `record_path` makes of this machine's own separators."""
    project = work / "project"
    files = [project / "src" / side / "auth" / "login.py", project / "docs" / side / "notes" / "deep" / "plan.md"]
    for f in files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x\n", encoding="utf-8")
    recorded = [oscompat.record_path(f, project) for f in files]
    helper = helper_of(side)
    steps = [
        AddItem("Decision", f"decision-{side}-paths", {"title": f"{side} records paths with forward slashes",
                                                       "text": "A path in a signed record is the same text on every system.",
                                                       "status": "active"}),
        AddItem("CodeArea", f"area-{side}-auth", {"path": recorded[0], "summary": f"{side} sign-in code"}),
        AddItem("CodeArea", f"area-{side}-deep", {"path": recorded[1], "summary": f"{side} notes, three folders down"}),
        AddLink("APPLIES_TO", f"decision-{side}-paths", f"area-{side}-auth"),
        AddLink("APPLIES_TO", f"decision-{side}-paths", f"area-{side}-deep"),
    ]
    root = build_copy(work / "copies", side, side)
    gk = Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05)
    try:
        for step in steps:
            outcome = gk.submit(helper, actions.to_dict(step))
            if outcome.outcome != "accepted":
                raise SystemExit(f"{side}: a record was not accepted: {outcome}")
        return export_records(gk, out)
    finally:
        gk.close()


def backslashed_paths(folder: Path) -> list[str]:
    bad = []
    for file in sorted(folder.glob("*.jsonl")):
        for line in file.read_text(encoding="utf-8").splitlines():
            def walk(node):
                if isinstance(node, dict):
                    for k, v in node.items():
                        if k == "path" and isinstance(v, str) and "\\" in v:
                            bad.append(v)
                        walk(v)
                elif isinstance(node, list):
                    for v in node:
                        walk(v)
            walk(json.loads(line))
    return bad


def replay(work: Path, record_folders: list[Path]) -> str:
    """A fresh copy with no helper key pulls every record in the folders; returns the digest line."""
    merged = work / "merged"
    shutil.rmtree(merged, ignore_errors=True)
    merged.mkdir(parents=True)
    for folder in record_folders:
        for file in sorted(Path(folder).glob("*.jsonl")):
            shutil.copyfile(file, merged / file.name)
    names = sorted(p.stem for p in merged.glob("*.jsonl"))
    if names != sorted(SIDES):
        raise SystemExit(f"expected records from {sorted(SIDES)}, found {names}")
    bad = backslashed_paths(merged)
    if bad:
        raise SystemExit(f"recorded paths with a backslash: {bad}")
    root = build_copy(work / "audit-copies", "audit", None)
    gk = Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05)
    try:
        outcomes = pull(gk, merged)
        refused = [o for o in outcomes if o.outcome != "received"]
        if not outcomes or refused:
            raise SystemExit(f"replay did not receive every record: {refused or 'none arrived'}")
        snap = gk.snapshot()
    finally:
        gk.close()
    ordered = json.dumps({"items": sorted(json.dumps(i, sort_keys=True, default=str) for i in snap["items"]),
                          "links": sorted(json.dumps(x, sort_keys=True, default=str) for x in snap["links"])})
    digest = hashlib.sha256(ordered.encode()).hexdigest()
    return f"DIGEST {digest} items={len(snap['items'])} links={len(snap['links'])} records={len(outcomes)}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--side", choices=SIDES, required=True)
    m.add_argument("--work", type=Path, required=True)
    m.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("replay")
    r.add_argument("--work", type=Path, required=True)
    r.add_argument("--records", type=Path, nargs="+", required=True)
    c = sub.add_parser("compare")
    c.add_argument("files", type=Path, nargs=2)
    a = p.parse_args(argv)
    if a.cmd == "make":
        print(f"{a.side}: {make(a.side, a.work, a.out)} signed records in {a.out}")
    elif a.cmd == "replay":
        print(replay(a.work, a.records))
    else:
        lines = [f.read_text(encoding="utf-8").strip() for f in a.files]
        print("\n".join(lines))
        if lines[0] != lines[1] or not lines[0].startswith("DIGEST "):
            print("the two systems ended with different state", file=sys.stderr)
            return 1
        print("same state on both systems")
    return 0


if __name__ == "__main__":
    sys.exit(main())
