"""Remake demo/store/graph: the Relate store of the played example, for judges to open.

    PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/store/make_store.py

Plays demo/sessions/example/ the way `./try` does (gatekeeper.trycmd) into a temporary folder and
copies the Relate store of the `maya` copy to demo/store/graph/, replacing what is there. Nothing
else in the repo is written. Commit the result; tests/test_committed_store.py fails until you do.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

import relate

from gatekeeper import sorting, trycmd

STORE = Path(__file__).resolve().parent / "graph"


def play_example(root: Path) -> Path:
    """Play the example into `root`, the way `./try` does; the played copy's graph folder."""
    return trycmd._play_example(root, "instant")


def dump(graph: Path) -> tuple[list[dict], list[dict]]:
    """Every item (kind and properties) and every link (type, both ends, properties) of a store,
    read through Relate, in a fixed order."""
    conn = relate.connect(str(graph), read_only=True)
    try:
        items = sorting.run(conn, "MATCH (n) RETURN labels(n) AS kind, properties(n) AS props")
        links = sorting.run(conn, "MATCH (a)-[r]->(b) RETURN type(r) AS type, labels(a) AS from_kind, "
                            "properties(a).id AS from_id, labels(b) AS to_kind, properties(b).id AS to_id, "
                            "properties(r) AS props")
    finally:
        conn.close()
    key = lambda x: json.dumps(x, sort_keys=True, default=str)
    return sorted(items, key=key), sorted(links, key=key)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="make-store-") as tmp:
        graph = play_example(Path(tmp))
        if STORE.exists():
            shutil.rmtree(STORE)
        shutil.copytree(graph, STORE)
    items, links = dump(STORE)
    # The writer's lock files are not part of the store. The `.cypherlite.lock` files stay: Relate
    # refuses a read-only open of a folder without them.
    for writer in STORE.rglob(".cypherlite.writer"):
        writer.unlink()
    print(f"wrote {STORE}")
    print(f"{len(items)} items, {len(links)} links")
    return 0


if __name__ == "__main__":
    sys.exit(main())
