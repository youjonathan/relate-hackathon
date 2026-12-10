"""A picture of a page running on this laptop (docs/pins.md, `POST /api/pins/capture`). A stub until the capture is built."""


def start(copy_dir, data, person: str, project: str | None, body: dict) -> dict:
    """`POST /api/pins/capture`: start a capture of a loopback address and answer `{"id"}` (the route answers 202)."""
    raise NotImplementedError


def status(copy_dir, capture_id: str) -> dict | None:
    """`GET /api/pins/capture/<id>`: `{"state": "running|done|failed", "picture"?, "why"?}`, or None for an id not known."""
    raise NotImplementedError
