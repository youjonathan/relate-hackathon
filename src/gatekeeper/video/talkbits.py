"""What Talk takes from the demo video (docs/talk.md, "Talk and the demo video"), only with the switch `video` on: the
newest check's notes as numbered facts, the one line added to the system text, the answer's `video` field, and the offer
of a check of the newest cut. Nothing here starts a check: a person clicks "Check our video" in Talk, and that goes to
`POST /api/video/check`. Standard library only; `talk.py` imports this file when the switch is on and not before."""

import re

from . import check, codechecks, make

NOTES_MAX = 12   # notes of the newest check that become facts
MENTION = re.compile(r"\bvideos?\b|\bdemo video\b|\bour cut\b", re.I)

# stand-in words (picks page): the line added to Talk's system text while the switch is on
SYSTEM_LINE = ("The facts may hold lines about the team's demo video: a VideoNote is one note of the newest check of it, and a "
               "VideoCheck says when that check ran. Set video.wants to true only when the person asks you to check the team's "
               "video; it offers a check, and nothing starts until a person clicks it.")

SCHEMA = {"type": "object", "properties": {"wants": {"type": "boolean"}}, "required": ["wants"], "additionalProperties": False}


def facts_for(copy) -> list[tuple[str, str, str]]:
    """`[(kind, item, line)]`: one `VideoCheck` line for the newest check, then at most `NOTES_MAX` of its notes as
    `VideoNote` lines. No check yet: nothing."""
    from .. import talk
    report = check.latest(copy)
    if report is None:
        return []
    # stand-in words (picks page)
    out = [("VideoCheck", report["id"], f"The newest check of the demo video ran at {talk._when(report.get('at'))} on the cut "
                                       f"{report['input']['name']}: {len(report['notes'])} notes.")]
    for n, note in enumerate(report["notes"][:NOTES_MAX], 1):
        # stand-in words (picks page)
        out.append(("VideoNote", f"{report['id']}:{n}", f"{codechecks.mmss(note['at'])} {note['says']} (rule {note['rule']})"))
    return out


def asks_for_video(asked: str) -> bool:
    """The person's own words name the video: the answer's `video.wants` is kept only then, as a hand-off offer is kept
    only when the question names the part."""
    return bool(MENTION.search(asked or ""))


def checked(raw, asked: str, looked) -> bool:
    """Whether the answer's `video` field is a real offer: exactly `{"wants": true}`, the question names the video, and
    nothing in the answer came from looking back through the chat."""
    return (isinstance(raw, dict) and set(raw) == {"wants"} and raw["wants"] is True and not looked
            and asks_for_video(asked))


def newest_cut(copy) -> dict | None:
    """`{"make", "cut", "line"}` for the newest cut of the newest make that is still on disk, else None."""
    mk = make.newest(copy)
    if mk is None:
        return None
    try:
        cuts = make.load_state(mk)["cuts"]
    except make.MakeError:
        return None
    for name in reversed(cuts):
        if (mk / name).is_file():
            # stand-in words (picks page)
            return {"make": mk.name, "cut": name, "line": f"Check our video ({name})"}
    return None
