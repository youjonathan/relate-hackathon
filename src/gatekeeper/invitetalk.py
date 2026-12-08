"""Talk's side of "Invite a teammate" (the switch `invite`; docs/talk.md): "invite Priya" is recognized by the program
before any model call, and the key-id check is one of Talk's one-at-a-time items. A stub: builder C fills the three
functions. The hooks that call them are in `talkwrites.py` (`ask`), `talkchat.py` (`invite_item`, `Inputs.invites`) and
`talkchatwrites.py` (`_inputs`, `_do`).
"""


def answer(copy_dir, person, asked) -> dict | None:
    """Called by `TalkWrites.ask` first, only while the switch is on, before the key check. Answers None when `asked` is
    not an invite request (the turn then goes on as before). Otherwise a finished turn, answered with fixed program words
    and no model call, as this dict:
    `{"answer": str}`: the one text the feed shows (it is saved as the turn's one sentence with no facts it rests on,
    `answered` true and status "ready"). A refusal in one plain line is raised as `appwrites.WriteError(status, line)`."""
    return None


def item(inp):
    """Called by `talkchat.invite_item` as the last of the item builders before the queue's. `inp` is the `talkchat.Inputs`
    (`inp.invites` is `invites.state(home)`, or empty). Answers a `talkchat.Item` for the key-id check of an invite that
    is "asked", or None."""
    return None


def reply(writes, mid, button, body):
    """Called by `TalkChatWrites._do` for a message id that starts `invite:`. `writes` is the TalkChatWrites; `mid`, the
    button's id (`bid`) and the edited text (`text`, or None) are as `_do` has them. Answers the agent's own line to add (`{"text", "note", "buttons"}`)
    or None, as `_do` does; raises WriteError(404, ...) for a button it does not know."""
    from .appwrites import WriteError
    raise WriteError(404, "that message has no such button")
