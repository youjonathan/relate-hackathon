"""The pins as the page reads them (docs/pins.md, `GET /api/pins`). A stub until the reads are built."""


def read(copy_dir, data, person: str | None) -> dict:
    """`GET /api/pins`: the pictures, pins, counts, parts, helpers and people the Pins screen draws. `data` is the page
    server's `PageData` (its read-only connection, `data._read` and `data._rows`)."""
    raise NotImplementedError
