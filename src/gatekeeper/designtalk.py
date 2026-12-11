"""Design rounds in Talk (docs/pins.md): the one maker of the compare view's input (`compare`) and the lines a round puts in
the Team conversation (`messages`): started, ready (the versions side by side) and picked. A round is read through
`design.read`; nothing here reads or writes the graph."""

from . import talkacts
from .name import DISPLAY_NAME

NOW_LABEL = "Now"  # stand-in words (picks page)
OPEN_SIDE_BY_SIDE = "Open side by side"   # stand-in words (picks page)
STARTED = "{who} asked {owner} for options on {where}: “{words}”."   # stand-in words (picks page)
STARTED_UNOWNED = ("{who} asked for options on {where}: “{words}”; no helper works on {part} yet, so they wait for one.")   # stand-in words (picks page)
READY = "{owner} made {count} of {about}."   # stand-in words (picks page)
READY_ADVICE = " {name}'s pick: {n}, “{why}”."   # stand-in words (picks page)
PICKED = "{who} picked {n} for {about}; sent to {owner} as its brief."   # stand-in words (picks page)
PICKED_UNSENT = "{who} picked {n} for {about}."   # stand-in words (picks page)
MIXED = "{who} mixed: “{words}”; sent to {owner} as its brief."   # stand-in words (picks page)
MIXED_UNSENT = "{who} mixed: “{words}”."   # stand-in words (picks page)
ABOUT_PICTURE = "a picture"   # stand-in words (picks page)
THIS_PART = "this part"   # stand-in words (picks page)
STEP_TITLE_MAX = 60


def step_title(title: str) -> str:
    """A step's title as it reads inside quotes: no trailing full stop, cut to `STEP_TITLE_MAX` characters with a …."""
    title = (title or "").strip()
    title = title[:-1].rstrip() if title.endswith(".") else title
    if len(title) > STEP_TITLE_MAX:
        title = title[:STEP_TITLE_MAX - 1].rstrip() + "…"
    return title


def _step(round: dict) -> str:
    """The step's name as a phrase (`the step “Paste”`, the title cut to `STEP_TITLE_MAX` characters), or "" when the round's picture has no step."""
    title = step_title((round.get("picture") or {}).get("step_title") or "")
    return f"the step “{title}”" if title else ""


def about(round: dict) -> str:
    return _step(round) or ABOUT_PICTURE


def compare(round: dict, can_pick: bool) -> dict:
    """The compare view's input for one round (`design.read`'s round shape in, the COMPARE shape out)."""
    pick, advice, picture = round.get("pick"), round.get("advice"), round.get("picture")
    owner_name = (round.get("owner") or {}).get("name") or ""
    items = []
    for v in round.get("versions") or []:
        shot = v.get("picture") or {}
        shown = bool(shot.get("here"))
        state = "open"
        if pick:
            state = "picked" if pick.get("n") is not None and pick["n"] == v["n"] else "kept"
        items.append({"n": v["n"], "label": str(v["n"]), "title": v["title"], "url": shot.get("url", "") if shown else "",
                      "width": shot.get("width") if shown else None, "height": shot.get("height") if shown else None,
                      "picture": shot.get("id", "") if shown else "", "files": list(v.get("files") or []), "branch": v["branch"],
                      "state": state, "try": None})
    return {"kind": "design", "id": round["id"], "title": _step(round) or ABOUT_PICTURE,
            "now": {"label": NOW_LABEL, "url": picture["url"], "width": picture.get("width"), "height": picture.get("height")} if picture else None,
            "items": items,
            "advice": {"n": advice["n"], "why": advice["why"], "by": advice["by"], "who": owner_name or advice.get("who") or ""} if advice else None,
            "pick": {"n": pick.get("n"), "words": pick.get("words", ""), "by": pick.get("by", ""), "at": pick.get("at", "")} if pick else None,
            "can_pick": bool(can_pick), "pick_url": f"/api/design/{round['id']}/pick", "open": f"#/compare/{round['id']}"}


def messages(rounds: list, person) -> list:
    """The Team lines of the rounds, oldest round first, each at its own record's time: `design:<round>:started`,
    `design:<round>:ready` (with `compare` and the open button) and `design:<round>:picked`. `started` and `picked` are what
    All-Nighter did and carry an `act`; `ready` is All-Nighter speaking, with buttons for the person, so it stays a reply."""
    from .talkchat import button, msg, who
    out = []
    for r in sorted(rounds, key=lambda r: (r["at"], r["id"])):
        by = who(r["by"]) or "Someone"
        owner = (r.get("owner") or {}).get("name") or ""
        where = f"the picture of {_step(r)}" if _step(r) else ABOUT_PICTURE
        words = r["pin"]["words"]
        if owner:
            text = STARTED.format(who=by, owner=owner, where=where, words=words)
        else:
            part = r["parts"][0]["title"] if r.get("parts") else THIS_PART
            text = STARTED_UNOWNED.format(who=by, where=where, words=words, part=part)
        out.append(msg(f"design:{r['id']}:started", "agent", text, r["at"],   # All-Nighter passed an ask on: an action
                       act=talkacts.make("message" if owner else "did", text, [owner], detail=text)))
        advice, versions = r.get("advice"), r.get("versions") or []
        if advice and versions:
            count = f"{len(versions)} version{'' if len(versions) == 1 else 's'}"
            text = READY.format(owner=owner or advice.get("who") or advice["by"] or DISPLAY_NAME, count=count, about=about(r))
            text += READY_ADVICE.format(name=owner or advice.get("who") or DISPLAY_NAME, n=advice["n"], why=advice["why"])
            waits = person is not None and r["state"] == "ready" and not r.get("pick")   # a pick is typed (`talkchat.REPLY_PICK`) only while the round waits for one
            line = msg(f"design:{r['id']}:ready", "agent", text, advice["at"] or r["at"],
                       buttons=[button("open", OPEN_SIDE_BY_SIDE, "open", f"#/compare/{r['id']}"),
                                *[button(f"pick:{v['n']}", v["title"] or str(v["n"]), "reply") for v in versions if waits]])
            line["compare"] = compare(r, person is not None and r["state"] in ("ready", "picked"))
            out.append(line)
        k = r.get("pick")
        if k:
            sent = bool(k.get("message")) and bool(owner)
            if k.get("n") is None or k.get("words"):
                form = (MIXED, MIXED_UNSENT)[not sent]
                text = form.format(who=who(k["by"]) or "Someone", words=k["words"], owner=owner)
            else:
                form = (PICKED, PICKED_UNSENT)[not sent]
                text = form.format(who=who(k["by"]) or "Someone", n=k["n"], about=about(r), owner=owner)
            out.append(msg(f"design:{r['id']}:picked", "agent", text, k["at"] or r["at"],   # the brief it sent to the helper: an action
                           act=talkacts.make("message" if sent else "did", text, [owner] if sent else [], detail=text)))
    return sorted(out, key=lambda m: m["at"])
