"""A helper's own line about a change, cleaned one way for every reader (the command that records
it, the page, `./try`). It imports nothing from the gatekeeper, so each of them can import it."""

import re

SAID_MAX = 200  # the most characters of a helper's line, the ellipsis included when a line is cut

# control characters (also \x85), the Unicode line and paragraph separators, the direction controls
# and the direction marks: each becomes a space
_ODD = re.compile("[\x00-\x1f\x7f-\x9f  ‪-‮⁦-⁩‎‏؜]")


def clean(text) -> str:
    """The line on one line: odd characters become spaces, runs of white space collapse, the ends
    are cut. Anything that is not text is empty."""
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    return " ".join(_ODD.sub(" ", text).split())


def shown(text) -> str | None:
    """The cleaned line as people read it: more than SAID_MAX characters are cut to SAID_MAX, the
    last being "…". None when nothing is left."""
    text = clean(text)
    if len(text) > SAID_MAX:
        text = text[:SAID_MAX - 1].rstrip() + "…"
    return text or None
