"""Pins: copies you pin stay at the top and are never cleared.

A copy record is `{"id", "text", "copied_at", "device", "pinned"}`. While it is in the laptop's store it also
carries `pinned_at` and `seq` (when it was pinned, and the order it arrived in); `public` takes those off.
"""

PRIVATE_FIELDS = ("pinned_at", "seq")


def pin(history, copy_id: str) -> dict:
    """Pin a copy: it goes to the top and the 8-hour clearing leaves it alone."""
    return history.set_pinned(copy_id, True)


def unpin(history, copy_id: str) -> dict:
    """Unpin a copy: it is cleared with the others once it is 8 hours old."""
    return history.set_pinned(copy_id, False)


def order(records: list[dict]) -> list[dict]:
    """Pinned copies first (newest pin first), then the rest newest first."""
    pinned = [r for r in records if r.get("pinned")]
    rest = [r for r in records if not r.get("pinned")]
    pinned.sort(key=lambda r: (r.get("pinned_at") or "", r.get("seq") or 0), reverse=True)
    rest.sort(key=lambda r: (r.get("copied_at") or "", r.get("seq") or 0), reverse=True)
    return pinned + rest


def row(records: list[dict], n: int = 3) -> list[dict]:
    """What the keyboard row shows: pinned copies first, then the latest copies, `n` chips in all."""
    return order(records)[:max(0, n)]


def public(record: dict) -> dict:
    return {k: v for k, v in record.items() if k not in PRIVATE_FIELDS}
