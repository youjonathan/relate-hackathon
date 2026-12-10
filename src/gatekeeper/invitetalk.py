"""Talk's side of "Invite a teammate" (the switch `invite_talk`; docs/talk.md): "invite Priya" is recognized by the program
before any model call, and the key-id check is one of Talk's one-at-a-time items. The hooks that call these functions are
in `talkwrites.py` (`ask`), `talkchat.py` (`invite_item`, `Inputs.invites`) and `talkchatwrites.py` (`_inputs`, `_do`).
The line to send and the admit command are made by `invites.py`, never by a model; every sentence here is fixed.
"""

import re

from . import invites
from .invitecodes import group4
from .talkchat import NOT_YET, Item, button

# ---- the words (the owner picks the shared agent's wording later) ----------------------------------

MADE = "The invite for {name} is made. Send {name} this line:"                        # stand-in
MADE_NEXT = "When {name} has run it, I will show you their key to check."             # stand-in
NEEDS_LOGIN = ("To invite {name} I need their GitHub login. Ask me again with it, for example: "
               "invite {name} @their-login")                                          # stand-in
NOT_OWNER = "Only the owner's laptop can invite someone."                             # stand-in
ITEM_TEXT = ("{name} has asked to join. Their key id is {key}. Check it with {name} by voice or video: "
             "it should be the same on both sides.")                                  # stand-in
ITEM_NOTE = "If it matches, finish in Terminal, where you say yes and type your passphrase: {admit}"   # stand-in
ITEM_SUBJECT = "{name} is waiting to be admitted."                                    # stand-in
GONE = "That invite has changed; look at the chat again."                             # stand-in
ADMIT = "~/Relate/join invite --name {name}"   # the command, if `invites.state` gives none

# "invite NAME", then optionally a GitHub login as "@login", "github login X", "GitHub: X" or "GitHub X"; nothing else
# but punctuation. A leading "please", "can you" or "could you" is allowed; "who did we invite" does not start so.
_NAME = r"(?P<name>[A-Za-z][A-Za-z0-9_-]*)"
_LOGIN = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?"
REQUEST = re.compile(
    r"\A(?:(?:please|can you|could you)\s+)?invite\s+" + _NAME
    + r"(?:\s*[,;]?\s*(?:@(?P<at>" + _LOGIN + r")|github(?:\s+login)?\s*:?\s*@?(?P<gh>" + _LOGIN + r")))?"
    + r"\s*[.!?]*\Z", re.I)


# words that follow "invite" in ordinary talk and are never a person's name: such a turn goes to the model as before
NOT_NAMES = frozenset("""everyone everybody anyone anybody someone somebody all them him her me us you who whom they we
    he she it the a an team people more others other everything nobody no""".split())


def parse(asked) -> tuple[str, str | None] | None:
    """`(name, login or None)` of an invite request, else None. The name is lower case, as `join` takes copy names."""
    if not isinstance(asked, str):
        return None
    found = REQUEST.match(asked.strip())
    if found is None:
        return None
    name = found["name"].lower()
    return None if name in NOT_NAMES else (name, found["at"] or found["gh"])


def answer(copy_dir, person, asked) -> dict | None:
    """Called by `TalkWrites.ask` first, only while the switch is on, before the key check. Answers None when `asked` is
    not an invite request (the turn then goes on as before). Otherwise a finished turn, answered with fixed program words
    and no model call, as `{"answer": str}`: the one text the feed shows."""
    got = parse(asked)
    if got is None:
        return None
    name, login = got
    home = invites.owner_home(copy_dir)
    if home is None:
        return {"answer": NOT_OWNER}
    if login is None:
        return {"answer": NEEDS_LOGIN.format(name=name)}
    try:
        made = invites.make(home, name, github=login)
    except invites.InviteError as e:
        return {"answer": str(e)}
    try:   # the person's name as the back end keeps it (`make` lower-cases and may add "-laptop"), never the typed text
        who = next((i["person"] for i in invites.state(home) if i["name"] == made["name"] and i.get("person")), made["name"])
    except invites.InviteError:
        who = made["name"]
    return {"answer": "\n".join((MADE.format(name=who), made["line"], MADE_NEXT.format(name=who)))}


def _sig(one: dict) -> str:
    return "|".join((str(one.get("name")), str(one.get("key_id")), str(one.get("asked_at"))))


def item(inp):
    """Called by `talkchat.invite_item` as the last of the item builders before the queue's. Answers the key-id check of
    an invite that is "asked" and not set aside, or None. It confirms nothing: the yes and the passphrase stay in
    Terminal."""
    waiting = [i for i in inp.invites
               if i.get("status") == "asked" and inp.state["held"].get("invite:" + str(i.get("name"))) != _sig(i)]
    if not waiting:
        return None
    one = waiting[0]
    name = one["name"]
    who = one.get("person") or name
    admit = one.get("admit") or ADMIT.format(name=name)
    if one.get("problem"):   # `join invite` would refuse this request: say so, not "compare the key id and finish in Terminal"
        text, note = str(one["problem"]), ""
    else:
        text = ITEM_TEXT.format(name=who, key=group4(str(one.get("key_id") or "").replace(" ", "")))
        note = ITEM_NOTE.format(admit=admit)
    return Item(id="invite:" + name, text=text,
                buttons=[button("notyet", NOT_YET)], note=note,
                for_people=[inp.person] if inp.person else [], subject=ITEM_SUBJECT.format(name=who), after=len(waiting) - 1)


def reply(writes, mid, button_id, body, state=None):
    """Called by `TalkChatWrites._do` for a message id that starts `invite:` and by its `:step` for "Later". The one button is "Not yet": it hides the
    item for this person until that invite's request changes (its sig, as `_take` holds a part), and says nothing."""
    from .appwrites import WriteError
    if not mid.endswith(":q") or button_id != "notyet":
        raise WriteError(404, "that message has no such button")
    if state is None:
        raise WriteError(409, GONE)
    name = mid[len("invite:"):-len(":q")]
    try:
        home = invites.owner_home(writes.root)
        one = next((i for i in invites.state(home) if i.get("name") == name and i.get("status") == "asked"), None) if home else None
    except invites.InviteError:
        one = None
    if one is None:
        raise WriteError(409, GONE)
    state["held"] = {**state["held"], "invite:" + name: _sig(one)}
    return None
