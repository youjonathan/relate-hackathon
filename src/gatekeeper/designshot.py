"""One design version's picture (docs/pins.md, "Design rounds"): the demo step the round is about, run by its own demo test
in the version's folder. The test saves a still at `DEMO_TEST_STILL`; it is stored and recorded as a Picture of source
`design-version`. Nothing here ever raises: when no picture can be taken the version shows its changed files only."""

from pathlib import Path

_STEP_SHOWING = ("MATCH (s:DemoStep)-[:SHOWS]->(c:Choice {id: $part}) RETURN s.id AS id ORDER BY s.id LIMIT 1")


def _step_for(copy_dir, round: dict) -> str | None:
    """The round's step: the pinned picture's own step, else the first demo step that shows one of the round's parts."""
    own = (round.get("picture") or {}).get("step")
    if isinstance(own, str) and own:
        return own
    from . import sorting
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        for part in round.get("parts") or []:
            found = sorting.run(conn, _STEP_SHOWING, {"part": part["id"]})
            if found:
                return found[0]["id"]
    finally:
        conn.close()
    return None


def shoot(copy_dir, round: dict, folder, by: str) -> str | None:
    """The id of the picture of one version, or None. `round` is a round as `design.read_round` gives it, `folder` the
    version's working folder (its own demo tests file is the one read) and `by` the helper's agent id. No step, no test for
    the step, a test that saved no still, or any trouble at all gives None."""
    try:
        from . import demotests, pictures, pins
        step = _step_for(copy_dir, round)
        if step is None:
            return None
        test = demotests.test_for(demotests.load_tests(folder), step)
        if test is None:
            return None
        still = demotests.run_test(test, folder).get("still")
        if not isinstance(still, bytes):
            return None
        stored = pictures.store_bytes(copy_dir, still)
        parts = round.get("parts") or []
        return pins.record_picture(copy_dir, hash=stored["hash"], ext=stored["ext"], width=stored["width"],
                                   height=stored["height"], source="design-version", by=by,
                                   part=parts[0]["id"] if parts else None)
    except Exception:
        return None
