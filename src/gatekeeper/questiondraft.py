"""Open questions, drafting: `ask`, `offer` and `pick` (an unsigned statement to confirm). A stub: the reads and
drafting piece fills it."""

NOT_BUILT = (501, {"ok": False, "reason": "not built yet"})


def page_draft(writes, body: dict) -> tuple[int, dict]:
    """`POST /api/questions/drafts`: saves one unsigned question statement (ask, offer or pick) as a draft."""
    return NOT_BUILT


def cli(sub: str, argv: list[str]) -> int:
    """`question ask|offer|pick`: writes the unsigned draft and prints it; returns the exit code."""
    import sys
    print("error: not built yet", file=sys.stderr)
    return 1
