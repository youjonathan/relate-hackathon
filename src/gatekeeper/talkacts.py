"""What All-Nighter did in a turn, as the chat shows it (docs/talk.md, "What I did this turn"): each message that is
an action carries an `act`, and `fold` takes the actions out of the feed and puts them in groups (above their own turn's
reply, or by time), one group, with one grey summary line ("Handed out 2 parts, warned 1 helper"). The screen only draws the
group; nothing here is asked of a model or written to the graph.

The act: `{"kind", "line", "names", "detail", "brief", "reassign"}` (`make`). The kinds and their summary words are
`KINDS`. A message with no `act` of its own folds by its id when `PREFIXES` names it, so a build that adds lines
without an `act` (the pins' "pin:<id>") folds in without changing. `SOURCES` is the slot for other builds' actions.
"""

import re

# the summary phrase of each kind: (singular, plural) with the count after the words; the first phrase's first word is capitalised
# stand-in words (picks page), except "Handed out 2 parts, warned 1 helper", which the V1 drawing says
KINDS = {
    "handout": ("handed out {n} part", "handed out {n} parts"),
    "warned": ("warned {n} helper", "warned {n} helpers"),
    "message": ("sent {n} message", "sent {n} messages"),
    "drafted": ("drafted {n} change", "drafted {n} changes"),
    "decided": ("made {n} call", "made {n} calls"),
    "pin": ("passed on {n} pin", "passed on {n} pins"),
    "did": ("did {n} thing", "did {n} things"),
    "researched": ("sent {n} researcher", "sent {n} researchers"),   # stand-in words (picks page), with " on <topic>" after
    "kept": ("kept {n} view", "kept {n} views"),   # a kind that carries a `phrase` says its own words in the summary
    "read": ("read {n} report", "read {n} reports"),
}

# id to kind for a message with no `act` of its own: a key is an id prefix, or an id suffix when it starts with "*"
PREFIXES = {
    "pin:": "pin",
}

# functions `f(inputs) -> list of messages` (each built with talkchat.msg and carrying an `act`), called by
# talkchat.build for the Team conversation and merged by time before folding; the orchestrator build appends its own.
# A message of a source may carry `conv: "you"`, and goes to You instead (research asked in a kept turn)
SOURCES: list = []

SAYS = re.compile(r"“(?P<a>.*)” \((?P<na>.*)\) and “(?P<b>.*)” \((?P<nb>.*)\) both change (?P<path>.*)\.\Z", re.S)


def make(kind: str, line: str, names=(), detail: str = "", brief: str = "", reassign: str = "", topic: str = "",
         phrase: str = "") -> dict:
    """An act; `names` that the line does not hold are left out, since the screen shows them brighter by finding them.
    `topic` (what researchers look into) and `phrase` (the act's own summary words) are only there when given."""
    out = {"kind": kind if kind in KINDS else "did", "line": line, "names": [n for n in names if n and n in line],
           "detail": detail, "brief": brief, "reassign": reassign}
    if topic:
        out["topic"] = topic
    if phrase:
        out["phrase"] = phrase
    return out


def warned(says: str) -> dict:
    """The act of the heads-up turn's sentence (`talkheadsup.SAYS_WORDS`): who was warned, or its own sentence."""
    found = SAYS.match(says or "")
    if not found:
        return make("warned", says)
    a, b = found["na"], found["nb"]
    # stand-in words (picks page)
    return make("warned", f"Warned {a} and {b} that “{found['a']}” and “{found['b']}” both change {found['path']}",
                [a, b], detail=says)


def _waits(m: dict) -> bool:
    """A message with a reply button waits for this person's tap: never an action."""
    return any(b.get("kind") == "reply" for b in m.get("buttons") or [])


def act_of(m: dict) -> dict | None:
    """The act of a message: its own, else by its id through `PREFIXES`, else None."""
    if m.get("change"):
        return None   # a drafted change with its block (`change` is the block's key) stays in the conversation, never inside a group
    own = m.get("act")
    if isinstance(own, dict):
        a = {**make("did", ""), **own}
        if a["kind"] not in KINDS:
            a["kind"] = "did"   # a kind this build does not know is still one thing done
        return a
    if m.get("from") != "agent" or _waits(m):
        return None
    for key, kind in PREFIXES.items():
        i = str(m.get("id") or "")
        if i.endswith(key[1:]) if key.startswith("*") else i.startswith(key):
            return make(kind, str(m.get("text") or ""))
    return None


def summary(acts: list) -> str:
    """"Handed out 2 parts, warned 1 helper": each kind once, in order of first appearance, with its count."""
    counts: dict = {}
    said: dict = {}   # kind -> the acts' own phrases and topics, in order, each once
    for a in acts:
        act = a.get("act") or a
        k = act["kind"]
        counts[k] = counts.get(k, 0) + 1
        for key in ("phrase", "topic"):
            if act.get(key) and act[key] not in said.setdefault((k, key), []):
                said[(k, key)].append(act[key])
    words = []
    for k, n in counts.items():
        if said.get((k, "phrase")):
            words.append(", ".join(p[:1].lower() + p[1:] for p in said[(k, "phrase")]))
        else:
            words.append(KINDS[k][0 if n == 1 else 1].format(n=n) + (" on " + said[(k, "topic")][0] if said.get((k, "topic")) else ""))
    return (words[0][:1].upper() + words[0][1:] + "".join(", " + w for w in words[1:])) if words else ""


def _group(acts: list) -> dict:
    first = acts[0]
    text = summary(acts)
    return {"id": "acts:" + first["id"], "from": "agent", "kind": "acts", "status": "ready", "at": first.get("at") or "",
            "to": first.get("to") or "", "text": text, "summary": text, "note": "", "buttons": [], "edit": None, "acts": acts}


def _turn(m: dict) -> str:
    """The turn a message belongs to: its `turn` when the maker names it (research messages, whose ids start `research:`),
    else the part of its id before the first ":". A design round's line is a turn of its own."""
    if m.get("turn"):
        return str(m["turn"])
    i = str(m.get("id") or "")
    return i if i.startswith("design:") else i.split(":", 1)[0]


def _bare(m: dict) -> dict:
    """The message without its `turn` (only `fold` reads it)."""
    return {k: v for k, v in m.items() if k != "turn"} if "turn" in m else m


def fold(messages: list) -> list:
    """One conversation's messages (oldest first), time order kept, with each action in a group. An action of a turn that
    has a reply (a message of the same turn that is not an action) joins the group placed just above that turn's first
    reply message. An action of no reply (a hand-off from a tap, a heads-up, a pin line, an action from `SOURCES`) joins
    the actions of no reply next to it in time, in a group that stays at its own place. Nothing moves above an earlier
    message, so a new action lands at the bottom of the chat."""
    found = [act_of(m) for m in messages]
    replying = {_turn(m) for m, a in zip(messages, found) if a is None and m.get("from") not in ("me", "person")}
    kept: dict = {}      # turn -> its actions, for the turns that have a reply
    for m, a in zip(messages, found):
        if a is not None and _turn(m) in replying:
            kept.setdefault(_turn(m), []).append(_bare(m) if m.get("act") == a else {**_bare(m), "act": a})
    out, loose, given = [], [], set()
    turns: list = []   # the turn of each message in `out`, for `_fold_news` (a group's is the turn of its first action)

    def close():
        if loose:
            turns.append(_turn(loose[0]))
            out.append(_group(list(loose)))
            loose.clear()

    for m, a in zip(messages, found):
        if a is not None:
            if _turn(m) not in replying:
                loose.append(_bare(m) if m.get("act") == a else {**_bare(m), "act": a})
            continue
        close()
        t = _turn(m)
        if m.get("from") not in ("me", "person") and t in kept and t not in given:
            given.add(t)
            turns.append(t)
            out.append(_group(kept[t]))
        turns.append(t)
        out.append(_bare(m))
    close()
    out = _fold_news(out, turns)
    return messages if len(out) == len(messages) and all(a is b for a, b in zip(out, messages)) else out


NEWS_PREFIX = "news:"   # the id every news line of You starts with (talkchat.news_messages)
NEWS_REST = ("news:more", "news:reports_more")   # "and N more" lines: they stand for lines not shown, so the summary counts them by N
NEWS_SUMMARY = "{n} updates from the team"   # stand-in words (picks page)
NEWS_SUMMARY_ONE = "1 update from the team"   # stand-in words (picks page)


def _news_group(lines: list, after) -> dict:
    """One folded run of news lines: a quiet summary of how many updates it holds, the lines kept in order under `lines`.
    Its id names the turn of the message just before the run (`newsgroup:after:<that turn>`), or `newsgroup:start` when the
    run opens the conversation (`after` is None), so the id stays the same while lines join or leave the run and while the
    turn before it is answered (its wait line becomes sentences, an action group gains a first action). Two runs never share
    an id: one turn's messages sit together, so a run is not inside a turn; `_fold_news` adds a number if one ever would."""
    n = 0
    for m in lines:
        if m["id"] in NEWS_REST:
            found = re.search(r"\d+", str(m.get("text") or ""))
            n += int(found.group()) if found else 0
        else:
            n += 1
    text = NEWS_SUMMARY_ONE if n == 1 else NEWS_SUMMARY.format(n=n)
    return {"id": "newsgroup:" + ("start" if after is None else "after:" + after), "from": "agent", "kind": "news", "status": "ready",
            "at": max((m.get("at") or "" for m in lines), default=""), "to": "", "text": text, "summary": text, "note": "",
            "buttons": [], "edit": None, "lines": lines}


def _fold_news(messages: list, turns: list = None) -> list:
    """Each run of adjacent news lines, even one line, becomes one group of kind "news" at the run's own place, so the group
    does not come and go as the count moves between one and two. Any other message ends a run. `turns` is the turn of each
    message (`fold` passes it, since it strips the `turn` field); without it each message's own turn is read."""
    out, run, used = [], [], set()
    before = prev = None   # `before`: the turn of the message just before the run, None when the run opens the conversation

    def close():
        if run:
            g = _news_group(list(run), before)
            base, n = g["id"], 1
            while g["id"] in used:
                n += 1
                g["id"] = f"{base}:{n}"
            used.add(g["id"])
            out.append(g)
        run.clear()

    for i, m in enumerate(messages):
        if str(m.get("id") or "").startswith(NEWS_PREFIX):
            if not run:
                before = prev if out else None
            run.append(m)
        else:
            close()
            out.append(m)
            prev = turns[i] if turns is not None else _turn(m)
    close()
    return out


def flat(messages: list) -> list:
    """The messages with each group replaced by its lines or actions: what a read or a tap looks through."""
    return [x for m in messages for x in (m["acts"] if m.get("kind") == "acts" else m["lines"] if m.get("kind") == "news" else [m])]


# ---- research asked in Talk (docs/talk.md, "Research in Talk") ----------------------------------------------------------

BACK_FOLLOW_UP = "They're back. I wrote it up as its own report, under the first one on the shelf."   # the final mock's words
BACK_FIRST = "Here's the report."   # the final mock's words
CARD_OPEN = "Open"   # the final mock's words
TOPIC_MAX = 60
NOT_STARTED = "Research didn't start: {why}"   # stand-in words (picks page)


def _topic(asked: str, said: str = "") -> str:
    words = " ".join((said or asked or "").split())
    return words if len(words) <= TOPIC_MAX else words[:TOPIC_MAX - 1].rstrip() + "…"


# what each of the crew's jobs looks into, in plain words (the job names themselves are never shown)
LOOKS_INTO = {   # stand-in words (picks page)
    "rules": "the event's rules and judges",
    "field": "the closest entries and the ideas nobody took",
    "problem": "first-hand accounts of the problem",
    "judge": "evidence for each scoring line",
}
LOOKS_INTO_REVIEW = "the case for the idea"   # stand-in words (picks page)


def looks_into(job: dict) -> str:
    """What one researcher looks into: the job's own `topic` when the run record gives one, else words for its kind of job
    (a review job's words come from its checklist's part title), else the first checklist item; never the job's name."""
    own = " ".join(str(job.get("topic") or "").split())
    if own:
        return own
    name = str(job.get("name") or "")
    if name in LOOKS_INTO:
        return LOOKS_INTO[name]
    items = [str(i) for i in job.get("items") or [] if i]
    if name.startswith("review"):
        titles = [m.group(1) for m in (re.search(r"\((.*)\)\Z", i) for i in items) if m]
        return "the case for " + " and ".join(titles[:2]) if titles else LOOKS_INTO_REVIEW
    return items[0] if items else "the question"   # stand-in words (picks page)


def _row(job: dict, running: bool) -> str:
    """One researcher's row: what it is looking into and, while the run goes, how far along."""
    name = looks_into(job)
    done, total, status = job.get("done") or 0, job.get("total") or 0, job.get("status")
    if status in ("failed", "stopped"):
        return f"{name}: {status}"   # stand-in words (picks page)
    if running and status != "done" and total:
        return f"{name}: {done} of {total} checked"   # stand-in words (picks page)
    return f"{name}: " + ("finished" if status == "done" or not running else "starting")   # stand-in words (picks page)


def stops_line(rules: dict | None) -> str:
    """The quiet line of a running run: when it stops by itself, from the run's own rules; "" when they are not known."""
    r = rules if isinstance(rules, dict) else {}
    minutes, cap = r.get("minutes"), r.get("cap_usd")
    if not isinstance(minutes, (int, float)) or not isinstance(cap, (int, float)) or isinstance(minutes, bool) or isinstance(cap, bool):
        return ""
    return f"Stops by itself at {minutes:g} min or ${cap:g}."   # stand-in words (picks page)


def research_messages(inp) -> list:
    """The turns that sent researchers, as one act for each researcher ("Sent 3 researchers on <topic>", opened to one row
    each: what it looks into and, while it runs, how far along), and the report that came back, as a message with a card
    (`card`: title, meta, href, open) that opens its place on the shelf. They are read from `inp.research`
    (`talkrecords.read_research` with each run's jobs); a turn kept in You keeps its research there."""
    from . import talkchat
    found = getattr(inp, "research", None)
    if not found:
        return []
    turns = {t["id"]: t for t in inp.turns}
    out = []

    def conv_of(t):
        return talkchat.conversation_of(t.get("for") or [], inp.person)

    for run in found.get("runs") or []:
        t = turns.get(run.get("turn"))
        conv = conv_of(t) if t else None
        if conv is None:
            continue
        topic = _topic(t.get("asked") or "", (t.get("research") or {}).get("question") or "")
        jobs = run.get("jobs") or [{"topic": topic, "status": "done" if run.get("report") else None}]
        running = bool(run.get("running"))
        for n, job in enumerate(jobs):
            line = _row(job, running)
            act = make("researched", line, [], detail=stops_line(run.get("rules")) if running else "", topic=topic)
            if running:
                act["stop"] = True   # the screen draws a "Stop" link that calls POST /api/research/crew/stop
            m = talkchat.msg(f"research:{run['id']}:row{n}", "agent", line, run.get("at") or t.get("at") or "", act=act)
            m["conv"], m["turn"] = conv, t["id"]
            out.append(m)
    for turn_id, why in sorted((found.get("refused") or {}).items()):   # a run asked in a turn that never started
        t = turns.get(turn_id)
        conv = conv_of(t) if t else None
        if conv is None:
            continue
        line = NOT_STARTED.format(why=why)
        m = talkchat.msg(f"research:{turn_id}:refused", "agent", line, t.get("at") or "", act=make("did", line, phrase=line))
        m["conv"], m["turn"] = conv, t["id"]
        out.append(m)
    rows, out = out, []   # the rows and refusals so far; `out` now holds the report cards
    for rep in found.get("reports") or []:
        t = turns.get(rep.get("turn"))
        conv = conv_of(t) if t else None
        if conv is None:
            continue
        first = not rep.get("follows_up")
        meta = ("report" if first else "follow-up") + " · " + talkchat.clock(rep.get("at") or "")   # "follow-up · 11:52" is the final mock's; "report" is stand-in words (picks page)
        words = BACK_FIRST if first else BACK_FOLLOW_UP
        if rep.get("unwritten"):
            from . import research
            words += " " + research.UNWRITTEN_TEXT   # the same plain words the shelf's report carries
        m = talkchat.msg(f"research:{rep['id']}:back", "agent", words, rep.get("at") or "")
        m["card"] = {"title": rep.get("title") or "", "meta": meta, "open": CARD_OPEN,
                     "href": talkchat.href_of("ResearchReport", rep["id"])}
        m["conv"], m["turn"] = conv, t["id"]
        out.append(m)
    merged = []   # the rows and the cards by time, each kept in its own order: `talkchat.merge_by_time` sets a source's lines in by their order
    for m in out:
        while rows and m["at"] and (not rows[0]["at"] or rows[0]["at"] <= m["at"]):
            merged.append(rows.pop(0))
        merged.append(m)
    return merged + rows


SOURCES.append(research_messages)
