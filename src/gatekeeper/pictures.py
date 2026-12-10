"""Pictures the team can pin on (docs/pins.md): the stored files under `<copy>/pictures/<hash>.<ext>` and the page's three
routes for them. A stub until the picture store is built; `pinroutes.py` answers 501 while a function raises
NotImplementedError."""


def store_upload(copy_dir, data: bytes, content_type: str) -> dict:
    """`POST /api/pictures`: keep the file and answer `{"hash", "ext", "width", "height"}`; no record yet."""
    raise NotImplementedError


def read_file(copy_dir, name: str) -> tuple[bytes, str] | None:
    """`GET /api/pictures/<hash>.<ext>`: the file's bytes and its content type, or None when it is not here."""
    raise NotImplementedError


def record_route(copy_dir, person: str, body: dict) -> dict:
    """`POST /api/pictures/record`: record the stored file as a Picture (`pins.record_picture`); answers `{"picture": id}`."""
    raise NotImplementedError
