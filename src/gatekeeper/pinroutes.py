"""The page server's pins routes (docs/pins.md): the picture upload and file, the pins read, the three pin writes and the
capture. Only with the switch `pins` on: `pageserver.py` hands over these paths only then, and with it off they answer
exactly as an address the server does not know (GET 404, POST 405).

Each route calls one function in a module of its own (`pictures`, `pinstate`, `pinwrites`, `pincapture`); a function that
raises NotImplementedError (a piece not built yet) is answered 501 `{"error": "not built yet"}` by the page server. A
refusal is a `WriteError`: its status and plain reason. Every POST needs the page server to have a `--person`; without one
it answers 503."""

import re

from . import pictures, pincapture, pins, pinstate, pinwrites
from .appwrites import WriteError

FILE_NAME = re.compile(r"/api/pictures/([0-9a-f]{64})\.(png|jpg)")
ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_.\-]{0,63}")
NO_PERSON = "this page was opened without a person, so nothing can be pinned; start it with --person"  # stand-in words (picks page)
NOT_FOUND = "there is no such pin"  # stand-in words (picks page)


def match_get(path: str):
    """`(name, argument)` of a pins GET address, or None. Names: `file` (argument `<hash>.<ext>`), `read`, `capture`
    (argument the capture's id)."""
    found = FILE_NAME.fullmatch(path)
    if found:
        return ("file", f"{found.group(1)}.{found.group(2)}")
    if path == "/api/pins":
        return ("read", None)
    if path.startswith("/api/pins/capture/") and path.count("/") == 4:
        return ("capture", path.rsplit("/", 1)[1])
    return None


def match_post(path: str):
    """`(name, argument)` of a pins POST address, or None. Names: `upload` (the raw picture), `record`, `make`, `reply` and
    `state` (argument the pin's id), `capture_start`."""
    simple = {"/api/pictures": "upload", "/api/pictures/record": "record", "/api/pins": "make",
              "/api/pins/capture": "capture_start"}
    if path in simple:
        return (simple[path], None)
    parts = path.split("/")
    if len(parts) == 5 and parts[:3] == ["", "api", "pins"] and parts[4] in ("reply", "state") and parts[3] != "capture":
        return (parts[4], parts[3])
    return None


class PinRoutes:
    """What each pins route does, for one copy and the one person (or None) of this page server."""

    def __init__(self, copy_dir, person, project):
        self.copy = copy_dir
        self.person = person
        self.project = project

    def _person(self) -> str:
        if not self.person:
            raise WriteError(503, NO_PERSON)
        return self.person

    def _pin(self, pin_id) -> str:
        if not isinstance(pin_id, str) or not ID.fullmatch(pin_id):
            raise WriteError(404, NOT_FOUND)
        return pin_id

    def upload(self, data: bytes, content_type: str):
        self._person()
        return 200, pictures.store_upload(self.copy, data, content_type)

    def post(self, name: str, argument, body: dict, data):
        """`(status, answer)` of a JSON pins POST."""
        person = self._person()
        if name == "record":
            return 200, pictures.record_route(self.copy, person, body)
        if name == "make":
            return 200, pinwrites.make_pin(self.copy, data, person, body)
        if name == "reply":
            return 200, pinwrites.reply(self.copy, data, person, self._pin(argument), body)
        if name == "state":
            return 200, pinwrites.set_state(self.copy, data, person, self._pin(argument), body)
        if name == "capture_start":
            return 202, pincapture.start(self.copy, data, person, self.project, body)
        raise WriteError(404, "not found")

    def get(self, name: str, argument, data):
        """`(status, answer)` of a JSON pins GET."""
        if name == "read":
            return 200, pinstate.read(self.copy, data, self.person)
        if name == "capture":
            answer = pincapture.status(self.copy, argument)
            return (200, answer) if answer is not None else (404, {"ok": False, "reason": "there is no such capture"})
        raise WriteError(404, "not found")

    def file(self, name: str):
        """`(bytes, content type)` of a picture, or None."""
        return pictures.read_file(self.copy, name)
