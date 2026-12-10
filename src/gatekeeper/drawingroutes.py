"""The page server's product drawing routes (docs/product-drawing.md): the drawing read, a drawing's file and the recording of a
person's picture with each part boxed. Only with the switch `product_drawn` on: `pageserver.py` hands over these paths only
then, and with it off they answer exactly as an address the server does not know (GET 404, POST 405).

Each route calls one function in `productdrawing`; a function that raises NotImplementedError (a piece not built yet) is
answered 501 `{"error": "not built yet"}` by the page server. A refusal is a `WriteError`: its status and plain reason. The
POST needs the page's own Origin (403) and a `--person` on the page server (503)."""

import re

from . import claudecode, productdrawing, productsketch
from .appwrites import WriteError
from .schema import ITEM_ID

FILE_NAME = re.compile(r"/api/drawings/([0-9a-f]{64}\.json)")
NO_PERSON = "this page was opened without a person, so nothing can be recorded; start it with --person"  # stand-in words (picks page)
NO_VERSION = "ask for one version's drawing with ?version=<id>"  # stand-in words (picks page)
FILE_HEADERS = (("Content-Type", "application/json"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"))


def match_get(path: str):
    """`(name, argument)` of a product drawing GET address, or None. Names: `file` (argument `<hash>.json`), `read`."""
    found = FILE_NAME.fullmatch(path)
    if found:
        return ("file", found.group(1))
    if path == "/api/product/drawing":
        return ("read", None)
    return None


def match_post(path: str):
    """`(name, argument)` of a product drawing POST address, or None. Names: `picture`, `frame`."""
    simple = {"/api/product/drawing/picture": "picture", "/api/product/drawing/frame": "frame"}
    if path in simple:
        return (simple[path], None)
    return None


class DrawingRoutes:
    """What each product drawing route does, for one copy and the one person (or None) of this page server."""

    def __init__(self, copy_dir, person, project):
        self.copy = copy_dir
        self.person = person
        self.project = project

    def post(self, name: str, argument, body: dict, data):
        """`(status, answer)` of a JSON product drawing POST."""
        if not self.person:
            raise WriteError(503, NO_PERSON)
        if name == "picture":
            return 200, productdrawing.record_picture_route(self.copy, data, self.person, body)
        if name == "frame":
            return 200, productdrawing.record_frame_route(self.copy, data, self.person, body)
        raise WriteError(404, "not found")

    def get(self, name: str, argument, data):
        """`(status, answer)` of a JSON product drawing GET; `argument` is the `version` asked for."""
        if name != "read":
            raise WriteError(404, "not found")
        if not isinstance(argument, str) or not ITEM_ID.fullmatch(argument):
            raise WriteError(400, NO_VERSION)
        try:
            productsketch.maybe_start(self.copy, data, self.person, claudecode.enabled())
        except NotImplementedError:   # the sketch piece is not built yet: the read still answers
            pass
        return 200, productdrawing.read(self.copy, data, self.person, argument)

    def file(self, name: str):
        """`(bytes, content type)` of a drawing's file, or None."""
        return productdrawing.read_file(self.copy, name)
