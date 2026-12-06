"""Open questions, the reads and the `question show` command line. A stub: the reads and drafting piece fills it."""

NOT_BUILT = (501, {"ok": False, "reason": "not built yet"})


def page_read(data, idea: str | None) -> tuple[int, dict]:
    """`GET /api/questions[?idea=ID]`: the idea's questions with their options, evidence and helpers."""
    return NOT_BUILT


def cli(argv: list[str]) -> int:
    """`question show` (read-only): prints a question; returns the exit code."""
    import sys
    print("error: not built yet", file=sys.stderr)
    return 1
