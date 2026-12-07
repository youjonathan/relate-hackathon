"""Open questions, the branches: `build` (one branch for each option) and `branches` (where they are). A stub: the
branches piece fills it."""

NOT_BUILT = (501, {"ok": False, "reason": "not built yet"})


def page_build(writes, question_id: str, body: dict) -> tuple[int, dict]:
    """`POST /api/questions/<id>/build`: makes each option's branch and folder for the helpers to build in."""
    return NOT_BUILT


def cli(sub: str, argv: list[str]) -> int:
    """`question build|branches`: makes or lists the option branches; returns the exit code."""
    import sys
    print("error: not built yet", file=sys.stderr)
    return 1
