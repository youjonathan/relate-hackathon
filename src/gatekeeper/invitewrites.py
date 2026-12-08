"""`GET /api/invite` and `POST /api/invite` (the switch `invite`): the page server's side of "Invite a teammate".
The routes are in `pageserver.py` and answer only while the switch is on (off: as any unknown address). This is a stub:
every method answers 501 until the invite builder fills it. It holds no key; `invites.py` does the work."""

from .appwrites import WriteError

NOT_BUILT = "not built yet"


class InviteWrites:
    def __init__(self, copy_dir, person):
        self.root = copy_dir
        self.person = person

    def get(self) -> tuple[int, dict]:
        """`GET /api/invite`: answers `{"can_invite": bool, "why": str, "invites": [...]}` (`invites.state`'s dicts)."""
        return 501, {"ok": False, "reason": NOT_BUILT}

    def make(self, body: dict) -> tuple[int, dict]:
        """`POST /api/invite {"name", "github"?, "person"?}`: makes an invite (`invites.make`) and answers its
        `{"name", "code", "line", "made_at"}`; a refusal is a WriteError with one plain line."""
        return 501, {"ok": False, "reason": NOT_BUILT}
