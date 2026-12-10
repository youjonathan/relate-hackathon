"""Pin search: find a pinned copy by words you remember from it."""

from pins import order


def search_pins(records: list[dict], query: str) -> list[dict]:
    """The pinned records whose text has every word of `query`, any case, in the usual order.
    A record with no `copied_at` (or no text) is handled: it sorts last and never breaks the search."""
    words = [w for w in str(query or "").lower().split() if w]
    if not words:
        return []
    found = []
    for r in records:
        if not r.get("pinned"):
            continue
        text = str(r.get("text") or "").lower()
        if all(w in text for w in words):
            found.append(r)
    return order(found)
