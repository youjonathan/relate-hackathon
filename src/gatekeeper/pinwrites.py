"""The page's writes for pins (docs/pins.md): a new pin, a reply and a state. Each runs for the one person of this page
server and records through `pins.py` as the laptop's helper with `by` = that person. A refusal is a `WriteError` (status and
plain reason): 409 when pins cannot be recorded here now (All-Nighter not running, kinds or slip too old), 404 for a pin or
picture that is not there, 422 for anything wrong in what was sent."""

from . import design, pins
from .appwrites import WriteError

NOT_A_PIN = "there is no such pin"  # stand-in words (picks page)
NOT_A_PICTURE = "there is no such picture"  # stand-in words (picks page)
NOT_OBJECT = "what was sent is not a set of fields, so nothing was recorded"  # stand-in words (picks page)
_PICTURE = ("MATCH (p:Picture {id: $id}) OPTIONAL MATCH (p)-[:OF]->(s:DemoStep) RETURN p.id AS id, s.id AS step, "
            "p.source AS source")
_VERSION = "MATCH (v:DesignVersion)-[:SHOWN_AS]->(p:Picture {id: $id}) RETURN v.id AS version LIMIT 1"   # only a version's own picture
_PICTURE_PARTS = "MATCH (p:Picture {id: $id})-[:ABOUT]->(c:Choice) RETURN c.id AS part ORDER BY c.id"
_STEP_PARTS = "MATCH (s:DemoStep {id: $id})-[:SHOWS]->(c:Choice) RETURN c.id AS part ORDER BY c.id"
_NUMBERS = "MATCH (n:Pin)-[:PINNED_ON]->(p:Picture {id: $id}) RETURN n.n AS n"
_PIN = "MATCH (n:Pin {id: $id}) RETURN n.id AS id"
_AGENTS = "MATCH (a:Agent) RETURN a.id AS id"


def _body(body) -> dict:
    if not isinstance(body, dict):
        raise WriteError(422, NOT_OBJECT)
    return body


def _ready(copy_dir) -> None:
    ok, why = pins.may_record(copy_dir)
    if not ok:
        raise WriteError(409, why)


def _refused(e: pins.PinsError) -> WriteError:
    """The page's refusal for one of `pins.py`'s: 409 when pins cannot be recorded here now, else 422."""
    text = str(e)
    status = 409 if text in (pins.NOT_UP, pins.NO_KINDS, pins.NO_SLIP) or text.startswith("All-Nighter was asked") else 422
    return WriteError(status, text)


def _exists(data, statement: str, item: str) -> bool:
    return bool(data._read(lambda: data._rows(statement, {"id": item})))


def _need_pin(data, pin_id) -> None:
    if not isinstance(pin_id, str) or not _exists(data, _PIN, pin_id):
        raise WriteError(404, NOT_A_PIN)


def make_pin(copy_dir, data, person: str, body: dict) -> dict:
    """`POST /api/pins`: answers `{"pin": id, "n", "to": [agent ids]}`, plus `"round": id` when the pin started a design round
    (or `"round_error": the line` when it could not; the pin stands), plus `"unrouted": true` when the pin has no parts and no
    helper in `to`, so no one will hear it (the screen asks for a part first; this is the safety net, and the talk box counts
    such a pin nowhere). The pin goes to the helpers whose current task serves
    one of its parts (`pins.owners_of`) and to every helper in `to`; `parts` default to the picture's own."""
    from . import handout
    body = _body(body)
    _ready(copy_dir)
    picture = body.get("picture")
    found = data._read(lambda: data._rows(_PICTURE, {"id": picture})) if isinstance(picture, str) else []
    if not found:
        raise WriteError(404, NOT_A_PICTURE)
    live = handout._plan(data)
    parts = body.get("parts")
    if parts is None:
        step = found[0].get("step")
        parts = [r["part"] for r in data._read(lambda: data._rows(_STEP_PARTS, {"id": step}))] if step else \
            [r["part"] for r in data._read(lambda: data._rows(_PICTURE_PARTS, {"id": picture}))]
        parts = [p for p in parts if p in live]
    else:
        try:
            parts = pins._ids(parts, "parts")
        except pins.PinsError as e:
            raise _refused(e) from None
        for p in parts:
            if p not in live:
                raise WriteError(422, f"{p} is not a part in the plan, so nothing was recorded")
    try:
        to = pins._ids(body.get("to"), "helpers")
    except pins.PinsError as e:
        raise _refused(e) from None
    known = {r["id"] for r in data._read(lambda: data._rows(_AGENTS))}
    for a in to:
        if a not in known:
            raise WriteError(422, f"{a} is not an AI helper in the plan, so nothing was recorded")
    owners = pins.owners_of(data.helpers()["helpers"], live, parts)
    sent = list(dict.fromkeys([*owners, *to]))
    source, version = found[0].get("source") or "", ""
    if source == design.SOURCE:   # only a version's own picture has this source, so the kind is there to read
        shown = data._read(lambda: data._rows(_VERSION, {"id": picture}))
        version = shown[0]["version"] if shown else ""
    if design.asks(copy_dir, body, source):   # the round's owner hears the pin, so it is one of the helpers it goes to
        owner = design.owner_for(data, source, version, sent)
        if owner and owner not in sent:
            sent.append(owner)
    taken = [r["n"] for r in data._read(lambda: data._rows(_NUMBERS, {"id": picture}))]
    n = 1 + max([int(t) for t in taken if isinstance(t, str) and t.isdigit()], default=0)
    try:
        pin = pins.record_pin(copy_dir, picture=picture, x=body.get("x"), y=body.get("y"), w=body.get("w", 0),
                              h=body.get("h", 0), words=body.get("words"), by=person, parts=parts, to=sent, n=n,
                              drawn=body.get("drawn"))
    except pins.PinsError as e:
        raise _refused(e) from None
    answer = {"pin": pin, "n": n, "to": sent}
    if not parts and not to:
        answer["unrouted"] = True
    design.on_pin(copy_dir, data, person, pin, body, answer, source, version)   # a pin that asks for options starts a design round
    return answer


def reply(copy_dir, data, person: str, pin_id: str, body: dict) -> dict:
    """`POST /api/pins/<id>/reply`: answers `{"reply": id}`."""
    body = _body(body)
    _ready(copy_dir)
    _need_pin(data, pin_id)
    try:
        return {"reply": pins.record_reply(copy_dir, pin=pin_id, words=body.get("words"), by=person)}
    except pins.PinsError as e:
        raise _refused(e) from None


def set_state(copy_dir, data, person: str, pin_id: str, body: dict) -> dict:
    """`POST /api/pins/<id>/state`: answers `{"state": id}`. The state is `open`, `done` or `wont`."""
    body = _body(body)
    _ready(copy_dir)
    _need_pin(data, pin_id)
    try:
        return {"state": pins.record_state(copy_dir, pin=pin_id, state=body.get("state"), by=person)}
    except pins.PinsError as e:
        raise _refused(e) from None
