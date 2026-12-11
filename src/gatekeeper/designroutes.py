"""The page server's design routes (docs/pins.md, switch `pins_options`): the rounds read, one round with its compare view's
input, and a person's pick. `pageserver.py` hands over these paths only with the switch on; with it off they answer exactly
as an address the server does not know (GET 404, POST 405). A refusal is a `WriteError`: its status and plain reason. Every
POST needs the page server to have a `--person`; without one it answers 503."""

import re

from . import design, designtalk, talkrecords
from .appwrites import WriteError

ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_.\-]{0,63}")
NO_PERSON = "this page was opened without a person, so nothing can be picked; start it with --person"  # stand-in words (picks page)
NOT_FOUND = "there is no such round"  # stand-in words (picks page)
NOT_READY = "this round has no versions yet, so there is nothing to pick"  # stand-in words (picks page)
NOT_OBJECT = "what was sent is not a set of fields, so nothing was recorded"  # stand-in words (picks page)
NEITHER = "a pick names a version or gives words, and this has neither, so nothing was recorded"  # stand-in words (picks page)
NO_VERSION = "version {n} is not one of that round's versions, so nothing was recorded"  # stand-in words (picks page)
BAD_N = "the version picked has to be a whole number, so nothing was recorded"  # stand-in words (picks page)
BAD_WORDS = "the words have to be text of 1 to {max} characters, so nothing was recorded"  # stand-in words (picks page)
BRIEF_MAX = 500
BRIEF_PICK = ("{who} picked version {n} of {about}'s options (“{title}”, branch {branch}). Build it in your own work on your "
              "branch: take its changes from that branch. The other versions' branches stay as they are.")   # stand-in words (picks page)
BRIEF_MIX = ("{who}'s pick for {about}'s options, in their words: “{words}”. The versions: {versions}. Build that in your own "
             "work on your branch. The other versions' branches stay as they are.")   # stand-in words (picks page)
BRIEF_VERSION = "{n} “{title}” on {branch}"   # stand-in words (picks page)
BRIEF_BARE = "{n} on {branch}"   # stand-in words (picks page)


def match_get(path: str):
    """`(name, argument)` of a design GET address, or None. Names: `read`, `round` (argument the round's id)."""
    if path == "/api/design":
        return ("read", None)
    parts = path.split("/")
    if len(parts) == 4 and parts[:3] == ["", "api", "design"]:
        return ("round", parts[3])
    return None


def match_post(path: str):
    """`("pick", round id)` of a design POST address, or None."""
    parts = path.split("/")
    if len(parts) == 5 and parts[:3] == ["", "api", "design"] and parts[4] == "pick":
        return ("pick", parts[3])
    return None


def _fit(text: str, size: int) -> str:
    return text if len(text) <= size else text[:max(size - 1, 0)].rstrip() + "…"


def brief(round: dict, who: str, n, words: str) -> str:
    """The words the owner helper hears for a pick, at most `BRIEF_MAX` characters (the versions' titles are cut first)."""
    about = designtalk.about(round)
    versions = {v["n"]: v for v in round["versions"]}
    for size in (120, 40, 20, 0):
        if not words:
            v = versions[n]
            text = BRIEF_PICK.format(who=who, n=n, about=about, title=_fit(v["title"], size), branch=v["branch"])
        else:
            named = {int(x) for x in re.findall(r"(?<!\d)\d+(?!\d)", words)} | ({n} if n is not None else set())
            named = sorted(named & set(versions)) or sorted(versions)
            listed = "; ".join((BRIEF_VERSION if size else BRIEF_BARE).format(n=i, title=_fit(versions[i]["title"], size),
                                                                             branch=versions[i]["branch"]) for i in named)
            text = BRIEF_MIX.format(who=who, about=about, words=words, versions=listed)
        if len(text) <= BRIEF_MAX:
            return text
    if not words:
        return text[:BRIEF_MAX]
    over = len(text) - BRIEF_MAX
    return BRIEF_MIX.format(who=who, about=about, words=_fit(words, len(words) - over), versions=listed)[:BRIEF_MAX]


class DesignRoutes:
    """What each design route does, for one copy and the one person (or None) of this page server."""

    def __init__(self, copy_dir, person, project):
        self.copy = copy_dir
        self.person = person
        self.project = project

    def _person(self) -> str:
        if not self.person:
            raise WriteError(503, NO_PERSON)
        return self.person

    def _round(self, data, round_id) -> dict:
        found = design.read_round(self.copy, data, self.person, round_id) \
            if isinstance(round_id, str) and ID.fullmatch(round_id) else None
        if found is None:
            raise WriteError(404, NOT_FOUND)
        return found

    def get(self, name: str, argument, data):
        """`(status, answer)` of a JSON design GET."""
        if name == "read":
            return 200, design.read(self.copy, data, self.person)
        if name == "round":
            found = self._round(data, argument)
            can = self.person is not None and found["state"] in ("ready", "picked")
            return 200, {"round": found, "compare": designtalk.compare(found, can)}
        raise WriteError(404, "not found")

    def post(self, name: str, argument, body, data):
        """`(status, answer)` of a JSON design POST: `{"pick": id, "message": id or ""}`."""
        person = self._person()
        if name != "pick":
            raise WriteError(404, "not found")
        if not isinstance(body, dict):
            raise WriteError(422, NOT_OBJECT)
        found = self._round(data, argument)
        if found["state"] not in ("ready", "picked"):
            raise WriteError(409, NOT_READY)
        n, words = body.get("n"), body.get("words", "")
        if n is not None and (isinstance(n, bool) or not isinstance(n, int)):
            raise WriteError(422, BAD_N)
        if words is None:
            words = ""
        if not isinstance(words, str) or len(words.strip()) > design.WORDS_MAX:
            raise WriteError(422, BAD_WORDS.format(max=design.WORDS_MAX))
        words = words.strip()
        if n is None and not words:
            raise WriteError(422, NEITHER)
        if n is not None and n not in {v["n"] for v in found["versions"]}:
            raise WriteError(422, NO_VERSION.format(n=n))
        ok, why = design.may_record(self.copy)
        if not ok:
            raise WriteError(409, why)
        message = ""
        owner = (found.get("owner") or {}).get("id")
        if owner:
            from .talkchat import who
            try:
                message = talkrecords.record_message(self.copy, owner, brief(found, who(person) or person, n, words), by=person)
            except talkrecords.TalkRecordError as e:
                raise WriteError(409, str(e)) from None
        try:
            pick = design.record_pick(self.copy, round=found["id"], by=person, n=n, words=words, message=message)
        except design.DesignError as e:
            text = str(e)
            raise WriteError(409 if text in (design.NO_KINDS, design.NO_SLIP, design.NOT_UP) else 422, text) from None
        return 200, {"pick": pick, "message": message}
