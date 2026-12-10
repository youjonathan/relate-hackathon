"""The page's writes for pins (docs/pins.md): a new pin, a reply and a state. Each runs for the one person of this page
server and records through `pins.py`. A stub until they are built; a refusal is a `WriteError` (status and plain reason)."""


def make_pin(copy_dir, data, person: str, body: dict) -> dict:
    """`POST /api/pins`: answers `{"pin": id, "n", "to": [agent ids]}`."""
    raise NotImplementedError


def reply(copy_dir, data, person: str, pin_id: str, body: dict) -> dict:
    """`POST /api/pins/<id>/reply`: answers `{"reply": id}`."""
    raise NotImplementedError


def set_state(copy_dir, data, person: str, pin_id: str, body: dict) -> dict:
    """`POST /api/pins/<id>/state`: answers `{"state": id}`."""
    raise NotImplementedError
