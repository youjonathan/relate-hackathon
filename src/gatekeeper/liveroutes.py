"""The page server's live frame routes (docs/product-live.md, "The routes and the part overlay"): the live read, the run, stop,
touch and measure writes and the last picture. Only with the switches `product_live` and `product_drawn` on: `pageserver.py`
hands over these paths only then, and with them off they answer exactly as an address the server does not know (GET 404,
POST 405). Not built yet: every route answers 404."""

from . import productlive

NOT_BUILT = {"ok": False, "reason": "not built yet"}
PICTURE_HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"))
POSTS = {"/api/product/live/run": "run", "/api/product/live/stop": "stop", "/api/product/live/touch": "touch",
         "/api/product/live/measure": "measure"}


def match_get(path: str):
    """`(name, argument)` of a live GET address, or None (the terminal's socket path is not one). Names: `read`, `picture`."""
    if path == "/api/product/live":
        return ("read", None)
    if path == "/api/product/live/picture.png":
        return ("picture", None)
    return None


def match_post(path: str):
    """`(name, argument)` of a live POST address, or None. Names: `run`, `stop`, `touch`, `measure`."""
    if path in POSTS:
        return (POSTS[path], None)
    return None


class LiveRoutes:
    """What each live route does, for one copy and the one person (or None) of this page server."""

    def __init__(self, copy_dir, person, project, data, token):
        self.copy = copy_dir
        self.person = person
        self.project = project
        self.data = data
        self.token = token
        self.runner = productlive.LiveRunner(copy_dir, project)

    def get(self, name: str, argument, query: dict):
        """`(status, dict or bytes, content type or None)`."""
        return 404, dict(NOT_BUILT), None

    def post(self, name: str, argument, body: dict):
        """`(status, answer)`."""
        return 404, dict(NOT_BUILT)

    def close(self) -> None:
        self.runner.close()
