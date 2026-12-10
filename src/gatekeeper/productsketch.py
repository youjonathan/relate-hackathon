"""The assistant's sketch of the product (docs/product-drawing.md, "Who draws the sketch and when"): when a version is signed,
the laptop of the person who signed it asks the assistant (a key, else that person's Claude Code, never the relay) for an
SVG, checks it with `productdrawing.validate_svg` and records it with `productdrawing.record_drawing`. Piece "sketch" builds
both functions; until then they raise NotImplementedError."""


def maybe_start(copy, data, person, claude_code: bool) -> None:
    """Piece "sketch". Start at most one background sketch for the newest signed version that has none, only on the laptop
    of the person who signed that version and only when the assistant has a key or `claude_code` is true. Called by the page
    server on each read of the drawing route and whenever it notices a new signed version. Returns at once."""
    raise NotImplementedError


def status(copy, version_id) -> dict:
    """Piece "sketch". `{"state": "none|running|refused|done"}` for the version's sketch on this laptop."""
    raise NotImplementedError


def pick_frame(statement, parts) -> str:
    """Piece "sketch". The frame (one of `productdrawing.ALL_FRAMES`) the assistant picks for a product from its statement
    and parts; the assistant's answer also carries it. On a new version only the changed, new or dropped parts' subtrees are
    redrawn."""
    raise NotImplementedError
