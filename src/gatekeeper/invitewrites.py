"""`GET /api/invite` and `POST /api/invite` (the switch `invite`): the page server's side of "Invite a teammate".
The routes are in `pageserver.py` and answer only while the switch is on (off: as any unknown address). It holds no
key and never opens the owner key; `invites.py` does the work."""

from . import invites
from .appwrites import WriteError

# ---- the words (the owner picks the wording later) ----------------------------------------------------

NOT_OWNER_PAGE = "This laptop is not the owner's, so it cannot invite anyone."   # stand-in
NAME_FIELD_TEXT = "The {field} must be text."                                       # stand-in
SEND_AS = "Send the invite as a name and, if there is one, a GitHub login."   # stand-in


class InviteWrites:
    def __init__(self, copy_dir, person):
        self.root = copy_dir
        self.person = person

    def get(self) -> tuple[int, dict]:
        """`GET /api/invite`: answers `{"can_invite": bool, "why": str, "invites": [...]}` (`invites.state`'s dicts)."""
        home = invites.owner_home(self.root)
        if home is None:
            return 200, {"can_invite": False, "why": NOT_OWNER_PAGE, "invites": []}
        try:
            return 200, {"can_invite": True, "why": "", "invites": invites.state(home)}
        except invites.InviteError as e:
            return 200, {"can_invite": False, "why": str(e), "invites": []}

    def make(self, body: dict) -> tuple[int, dict]:
        """`POST /api/invite {"name", "github"?, "person"?}`: makes an invite (`invites.make`) and answers its
        `{"name", "code", "line", "made_at"}`; a refusal is a WriteError with one plain line."""
        if not isinstance(body, dict):
            raise WriteError(422, SEND_AS)
        for field in ("name", "github", "person"):
            if body.get(field) is not None and not isinstance(body[field], str):
                raise WriteError(422, NAME_FIELD_TEXT.format(field=field))
        home = invites.owner_home(self.root)
        if home is None:
            raise WriteError(409, invites.NOT_OWNER)
        try:
            return 201, invites.make(home, body.get("name"), body.get("github"), body.get("person"))
        except invites.InviteTaken as e:
            raise WriteError(409, str(e)) from None
        except invites.InviteError as e:
            raise WriteError(422, str(e)) from None
