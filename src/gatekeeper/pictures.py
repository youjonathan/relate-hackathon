"""Pictures the team can pin on (docs/pins.md): the stored files under `<copy>/pictures/<hash>.<ext>` and the page's three
routes for them. A file is a PNG or a JPEG, at most `pins.MAX_PICTURE_BYTES`, named by the sha256 of its bytes. The type is
read from the bytes themselves (never only from a name or a header), and so are the width and height (no image library is
installed). `sync.py` uses `inspect` to check a file that arrives from the shared folder. A refusal at the page is the page
server's `appwrites.WriteError(status, plain reason)`."""

import hashlib
import os
import re
import stat
import struct
import tempfile
from pathlib import Path

from . import pins
from . import oscompat

DIR_NAME = "pictures"
NAME = re.compile(r"([0-9a-f]{64})\.(png|jpg)")
MAX_SIDE = 10000  # pixels, each way
MIN_SIDE = 1
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"
# stand-in words (picks page)
NOT_A_TYPE = "Only a PNG or a JPEG picture can be kept."
WRONG_TYPE = "The file is not the kind of picture it says it is."
TOO_BIG = f"The picture is larger than the {pins.MAX_PICTURE_BYTES // (1024 * 1024)} MB allowed."
BROKEN = "The picture file is damaged or cut short."
BAD_SIDES = f"The picture must be between {MIN_SIDE} and {MAX_SIDE} pixels each way."
NOT_HERE = "That picture is not stored on this laptop."
PAGE_SOURCES = tuple(s for s in pins.SOURCES if s != "design-version")   # what a page may send
BAD_BODY = "The picture's details are not in the form expected."


class PictureError(Exception):
    """Why bytes are not a keepable picture: `status` is the HTTP status the page answers, `reason` plain words."""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def _write_error(e: PictureError):
    from .appwrites import WriteError
    return WriteError(e.status, e.reason)


def _png_sides(data: bytes) -> tuple[int, int]:
    if len(data) < 33 or data[12:16] != b"IHDR" or struct.unpack(">I", data[8:12])[0] != 13 or not data.endswith(PNG_END):
        raise PictureError(422, BROKEN)
    return struct.unpack(">II", data[16:24])


def _jpeg_sides(data: bytes) -> tuple[int, int]:
    if not data.rstrip(b"\x00").endswith(b"\xff\xd9"):
        raise PictureError(422, BROKEN)
    i, n = 2, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            raise PictureError(422, BROKEN)
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker in (0x01, *range(0xD0, 0xD9)):  # markers with no length
            i += 2
            continue
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if length < 2:
            raise PictureError(422, BROKEN)
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if length < 8 or i + 9 > n:
                raise PictureError(422, BROKEN)
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            return width, height
        if marker == 0xDA:  # the picture data begins and no frame header came before it
            break
        i += 2 + length
    raise PictureError(422, BROKEN)


def inspect(data: bytes) -> tuple[str, int, int]:
    """`(ext, width, height)` of PNG or JPEG bytes, read from the bytes. Raises PictureError: 415 not a PNG or JPEG, 413
    too large, 422 damaged or with sides out of range."""
    if len(data) > pins.MAX_PICTURE_BYTES:
        raise PictureError(413, TOO_BIG)
    if data.startswith(PNG_SIGNATURE):
        ext, sides = "png", _png_sides
    elif data.startswith(b"\xff\xd8\xff"):
        ext, sides = "jpg", _jpeg_sides
    else:
        raise PictureError(415, NOT_A_TYPE)
    width, height = sides(data)
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
        raise PictureError(422, BAD_SIDES)
    return ext, width, height


def pictures_dir(copy_dir) -> Path:
    return Path(copy_dir) / DIR_NAME


def _plain_dir(folder: Path) -> bool:
    """Whether `folder` is a real folder (not a link, not a file)."""
    try:
        return stat.S_ISDIR(os.lstat(folder).st_mode)
    except OSError:
        return False


def read_plain(path: Path, cap: int = pins.MAX_PICTURE_BYTES) -> bytes | None:
    """The bytes of a plain file of at most `cap` bytes, never through a link; None otherwise."""
    try:
        oscompat.refuse_link(path)
        fd = os.open(path, os.O_RDONLY | oscompat.O_NONBLOCK | oscompat.O_NOFOLLOW | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(cap + 1)
        return data if len(data) <= cap else None
    finally:
        os.close(fd)


def write_new(path: Path, data: bytes) -> None:
    """Add a file a reader never sees half of: a temporary file in the same folder, then a rename."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        oscompat.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _valid_bytes(data: bytes | None, hash: str, ext: str) -> bool:
    if data is None or hashlib.sha256(data).hexdigest() != hash:
        return False
    try:
        return inspect(data)[0] == ext
    except PictureError:
        return False


def path_of(copy_dir, hash: str, ext: str) -> Path | None:
    """The picture's file when it is here and valid (its bytes hash to its name and are a PNG or JPEG of that
    extension); None otherwise."""
    if not isinstance(hash, str) or not isinstance(ext, str) or not NAME.fullmatch(f"{hash}.{ext}"):
        return None
    folder = pictures_dir(copy_dir)
    path = folder / f"{hash}.{ext}"
    if not _plain_dir(folder) or not _valid_bytes(read_plain(path), hash, ext):
        return None
    return path


def read_file(copy_dir, name: str) -> tuple[bytes, str] | None:
    """`GET /api/pictures/<hash>.<ext>`: the file's bytes and its content type, or None when it is not here, the name is
    not `<64 hex>.png|jpg`, the file is a link, or its bytes do not hash to its name."""
    m = NAME.fullmatch(name) if isinstance(name, str) else None
    if not m:
        return None
    path = path_of(copy_dir, m.group(1), m.group(2))
    data = read_plain(path) if path else None
    if data is None or not _valid_bytes(data, m.group(1), m.group(2)):
        return None
    return data, pins.PICTURE_EXTS[m.group(2)]


def store_bytes(copy_dir, data: bytes, ext: str | None = None) -> dict:
    """Keep PNG or JPEG bytes at `<copy>/pictures/<sha256>.<ext>` and answer `{"hash", "ext", "width", "height"}`. `ext`,
    when given, must be the type the bytes really are. Raises the page server's WriteError (415 not a PNG or JPEG, or not
    the type said; 413 too large; 422 damaged or sides out of range). An identical file already there is fine."""
    try:
        if not isinstance(data, (bytes, bytearray)):
            raise PictureError(415, NOT_A_TYPE)
        data = bytes(data)
        real, width, height = inspect(data)
        if ext is not None and ext != real:
            raise PictureError(415, WRONG_TYPE)
    except PictureError as e:
        raise _write_error(e) from None
    digest = hashlib.sha256(data).hexdigest()
    folder = pictures_dir(copy_dir)
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise _write_error(PictureError(409, "This copy's pictures folder is not a folder."))
    folder.mkdir(exist_ok=True)
    path = folder / f"{digest}.{real}"
    if not _valid_bytes(read_plain(path), digest, real):
        write_new(path, data)
    return {"hash": digest, "ext": real, "width": width, "height": height}


def store_upload(copy_dir, data: bytes, content_type: str) -> dict:
    """`POST /api/pictures`: keep the file and answer `{"hash", "ext", "width", "height"}`; no record yet. The content type
    must be `image/png` or `image/jpeg` and match what the bytes are."""
    kind = (content_type or "").split(";")[0].strip().lower()
    ext = {"image/png": "png", "image/jpeg": "jpg"}.get(kind)
    if ext is None:
        raise _write_error(PictureError(415, NOT_A_TYPE))
    return store_bytes(copy_dir, data, ext)


def record_route(copy_dir, person: str, body: dict) -> dict:
    """`POST /api/pictures/record`: record the stored file as a Picture (`pins.record_picture`); answers `{"picture": id}`."""
    from .appwrites import WriteError
    if not isinstance(body, dict):
        raise WriteError(422, BAD_BODY)
    hash, ext = body.get("hash"), body.get("ext")
    if body.get("source") not in PAGE_SOURCES:   # a version's picture is recorded only by `designshot`
        raise WriteError(422, f"the picture's source is not one of {', '.join(PAGE_SOURCES)}, so nothing was recorded")
    path = path_of(copy_dir, hash, ext)
    if path is None:
        raise WriteError(422, NOT_HERE)
    data = read_plain(path)
    try:
        _, width, height = inspect(data)
    except PictureError as e:
        raise _write_error(e) from None
    extra = {k: body[k] for k in ("part", "step", "seconds", "address") if body.get(k) is not None}
    try:
        picture = pins.record_picture(copy_dir, hash=hash, ext=ext, width=width, height=height, source=body.get("source"),
                                      by=person, **extra)
    except pins.PinsError as e:
        refusal = str(e)
        raise WriteError(409 if refusal in (pins.NO_KINDS, pins.NO_SLIP, pins.NOT_UP) or "did not answer" in refusal
                         else 422, refusal) from None
    return {"picture": picture}
