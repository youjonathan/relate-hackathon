"""Changing what All-Nighter chose for the night, said in Talk in words (docs/talk.md, "Changing what All-Nighter
chose"): while the switches `orchestrator_decides` and `talk` are on, a message that is wholly one command ("stop at 6",
"don't use Codex tonight", "keep half of Emma's week", "run 3 helpers at once", "test with `make test`", "give
Groundwork to matthew-codex-1") is turned into its change by this program, never by a model, and answered with fixed
words. Anything else (a longer message, a paste, a question) is not touched here and goes on to the model as before.

The change is a run change (`runchange.record`) or a hand-off (`handout.record`) made `by` the person, with the
person's own words as the reason. `TalkWrites.ask` calls `turn` first, beside the invite request.

`EXTRA` is the hook for later grammars: callables `(text, person, ctx) -> answer or None`, tried after the commands
here, each given the whole message, the person and `ctx`. `ctx` is a dict with `talk.handout_context`'s keys (`parts`,
`laptops`, `current`, `kinds`, `agents`, `message_kinds`) and `helper_laptops` ({helper id: copy name}), `copy_dir` (the copy
folder, to pass to `runchange.record` and the like), `copy_name` (this copy's own name), `now` (a UTC datetime), `person`
(who asked) and `data` (the page server's read-only `PageData`).
"""

import re
import time
from datetime import datetime, timedelta, timezone

from . import client, handout, runchange, switches, talk, talkchat, talkrecords
from .appwrites import WriteError
from .pagedata import PageDataError

EXTRA: list = []

MAX_CHARS = 200
SHORTEST = timedelta(minutes=15)
LONGEST = timedelta(hours=24)
FIT = 60                   # the longest part title kept in a reason
ZONE = None                # the page server's zone; None is the laptop's own clock (tests set a zone)

# ---- the words (every line is a stand-in) -------------------------------------------------------------

DONE_UNTIL = "Done: All-Nighter stops at {time}, on {where}."  # stand-in words (picks page)
DONE_CODEX_OFF = "Done: no Codex helpers start on {where} tonight."  # stand-in words (picks page)
DONE_CODEX_ON = "Done: Codex helpers may start on {where} tonight."  # stand-in words (picks page)
DONE_KEEP = "Done: {where} keeps {amount} of its usage free."  # stand-in words (picks page)
DONE_HELPERS = "Done: {n} helpers at once on {where}."  # stand-in words (picks page)
DONE_HELPER = "Done: 1 helper at once on {where}."  # stand-in words (picks page)
DONE_TEST = "Done: tests run `{cmd}` on this laptop."  # stand-in words (picks page)
DONE_NO_TEST = "Done: no test command runs on this laptop."  # stand-in words (picks page)
DONE_GIVE = "Done: {part} goes to {helper}."  # stand-in words (picks page)
DONE_BACK = "Done: {part} is taken back from every laptop."  # stand-in words (picks page)
BACK_WHY = "Asked for in Talk: “{words}”"
BASIS = "{person} asked for this in Talk."  # stand-in words (picks page)

NO_LAPTOP_NAMED = "I do not know a laptop called {name}, so nothing was changed."  # stand-in words (picks page)
NO_PART = "I do not know a part called {name}, so nothing was changed."  # stand-in words (picks page)
NO_HELPER = "I do not know a helper called {name}, so nothing was changed."  # stand-in words (picks page)
TWO_HELPERS = "More than one helper is called {name}; say its id, so nothing was changed."  # stand-in words (picks page)
NO_HELPER_LAPTOP = "{name}'s laptop is not known, so nothing was changed."  # stand-in words (picks page)
BAD_TIME = "I could not read {text} as a time, so nothing was changed."  # stand-in words (picks page)
TOO_SOON = "That is less than 15 minutes from now, so nothing was changed."  # stand-in words (picks page)
TOO_FAR = "That is more than 24 hours from now, so nothing was changed."  # stand-in words (picks page)
BAD_NUMBER = "Helpers at once must be from 1 to 4, so nothing was changed."  # stand-in words (picks page)
NO_PLAN = "I could not read the plan just now, so nothing was changed."  # stand-in words (picks page)
NO_HANDOUTS = handout.NO_KINDS

_EVERY = {"everyone", "everybody", "every", "all", "our", "us", "the team", "team", "every laptop", "all laptops",
          "everyone's laptop", "our laptop", "our laptops", "every laptops"}
_FRACTIONS = {"half": 50, "a third": 33, "one third": 33, "a quarter": 25, "one quarter": 25, "a fifth": 20, "one fifth": 20,
              "a tenth": 10, "one tenth": 10}
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4}

# ---- the grammar --------------------------------------------------------------------------------------

_WHEN = r"(?:\s+(?:tonight|tomorrow|today))?"
_LAP = (r"(?:\s+on\s+(?P<lap>every\s+laptop|everyone(?:'s)?(?:\s+laptop)?|all\s+laptops|our\s+laptops?"
        r"|[a-z0-9][\w-]*(?:'s)?(?:\s+laptop)?))?")
_NUM = r"\d+|one|two|three|four"
_AMT = r"(?P<amt>half|(?:a|one)\s+(?:third|quarter|fifth|tenth)|\d{1,3}\s*%)"

STOP = re.compile(r"(?:stop|end)(?:\s+all-?nighter)?\s+at\s+(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>[ap]\.?m\.?)?" + _WHEN, re.I)
CODEX_OFF = re.compile(r"(?:don'?t\s+use|do\s+not\s+use|no|stop\s+using)\s+codex" + _WHEN + _LAP, re.I)
CODEX_ON = re.compile(r"use\s+codex" + _WHEN + _LAP, re.I)
KEEP = re.compile(r"keep\s+" + _AMT + r"\s+of\s+(?:(?P<who>[\w-]+)'s|(?P<our>our))\s+(?:weekly\s+)?(?:week|usage)", re.I)
LEAVE = re.compile(r"leave\s+(?P<who>[\w-]+)\s+" + _AMT, re.I)
HELPERS = re.compile(r"(?:run\s+(?P<n>" + _NUM + r")\s+helpers?(?:\s+at\s+once)?|(?P<n2>" + _NUM + r")\s+helpers?\s+at\s+once)"
                     + _LAP, re.I)
NO_TESTS = re.compile(r"no\s+tests?(?:\s+command)?", re.I)
_TAIL = r"(?:\s*,?\s*please)?\s*[.!]*"   # outside the backticks only
TESTS = (re.compile(r"(?:please\s+)?tests?\s*:\s*`(?P<cmd>[^`]+)`" + _TAIL, re.I),
         re.compile(r"(?:please\s+)?test\s+with\s+`(?P<cmd>[^`]+)`" + _TAIL, re.I),
         re.compile(r"(?:please\s+)?use\s+`(?P<cmd>[^`]+)`\s+for\s+tests?" + _TAIL, re.I))
GIVE = "Done: {part} goes to {helper}."  # stand-in words (picks page)
DONE_BACK = "Done: {part} is taken back from every laptop."  # stand-in words (picks page)
BACK_WHY = "Asked for in Talk: “{words}”"
BASIS = "{person} asked for this in Talk."  # stand-in words (picks page)

NO_LAPTOP_NAMED = "I do not know a laptop called {name}, so nothing was changed."  # stand-in words (picks page)
NO_PART = "I do not know a part called {name}, so nothing was changed."  # stand-in words (picks page)
NO_HELPER = "I do not know a helper called {name}, so nothing was changed."  # stand-in words (picks page)
TWO_HELPERS = "More than one helper is called {name}; say its id, so nothing was changed."  # stand-in words (picks page)
NO_HELPER_LAPTOP = "{name}'s laptop is not known, so nothing was changed."  # stand-in words (picks page)
BAD_TIME = "I could not read {text} as a time, so nothing was changed."  # stand-in words (picks page)
TOO_SOON = "That is less than 15 minutes from now, so nothing was changed."  # stand-in words (picks page)
TOO_FAR = "That is more than 24 hours from now, so nothing was changed."  # stand-in words (picks page)
BAD_NUMBER = "Helpers at once must be from 1 to 4, so nothing was changed."  # stand-in words (picks page)
NO_PLAN = "I could not read the plan just now, so nothing was changed."  # stand-in words (picks page)
NO_HANDOUTS = handout.NO_KINDS

_EVERY = {"everyone", "everybody", "every", "all", "our", "us", "the team", "team", "every laptop", "all laptops",
          "everyone's laptop", "our laptop", "our laptops", "every laptops"}
_FRACTIONS = {"half": 50, "a third": 33, "one third": 33, "a quarter": 25, "one quarter": 25, "a fifth": 20, "one fifth": 20,
              "a tenth": 10, "one tenth": 10}
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4}

# ---- the grammar --------------------------------------------------------------------------------------

_WHEN = r"(?:\s+(?:tonight|tomorrow|today))?"
_LAP = (r"(?:\s+on\s+(?P<lap>every\s+laptop|everyone(?:'s)?(?:\s+laptop)?|all\s+laptops|our\s+laptops?"
        r"|[a-z0-9][\w-]*(?:'s)?(?:\s+laptop)?))?")
_NUM = r"\d+|one|two|three|four"
_AMT = r"(?P<amt>half|(?:a|one)\s+(?:third|quarter|fifth|tenth)|\d{1,3}\s*%)"

STOP = re.compile(r"(?:stop|end)(?:\s+all-?nighter)?\s+at\s+(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>[ap]\.?m\.?)?" + _WHEN, re.I)
CODEX_OFF = re.compile(r"(?:don'?t\s+use|do\s+not\s+use|no|stop\s+using)\s+codex" + _WHEN + _LAP, re.I)
CODEX_ON = re.compile(r"use\s+codex" + _WHEN + _LAP, re.I)
KEEP = re.compile(r"keep\s+" + _AMT + r"\s+of\s+(?:(?P<who>[\w-]+)'s|(?P<our>our))\s+(?:weekly\s+)?(?:week|usage)", re.I)
LEAVE = re.compile(r"leave\s+(?P<who>[\w-]+)\s+" + _AMT, re.I)
HELPERS = re.compile(r"(?:run\s+(?P<n>" + _NUM + r")\s+helpers?(?:\s+at\s+once)?|(?P<n2>" + _NUM + r")\s+helpers?\s+at\s+once)"
                     + _LAP, re.I)
NO_TESTS = re.compile(r"no\s+tests?(?:\s+command)?", re.I)
TESTS = (re.compile(r"tests?\s*:\s*`?(?P<cmd>[^`]+?)`?", re.I),
         re.compile(r"test\s+with\s+`(?P<cmd>[^`]+)`\s*[.!]*", re.I),
         re.compile(r"use\s+`(?P<cmd>[^`]+)`\s+for\s+tests?\s*[.!]*", re.I))
GIVE = re.compile(r"(?:give|hand)\s+(?P<rest>.+)", re.I)
BACK = (re.compile(r"take\s+(?P<part>.+?)\s+back", re.I), re.compile(r"(?:don'?t|do\s+not)\s+build\s+(?P<part>.+)", re.I))


def _clean(text: str) -> str:
    """The text on one line with curly apostrophes made plain, a "please" at the start or end and the closing "." or "!" gone."""
    t = " ".join(text.replace("’", "'").split())
    t = re.sub(r"(?i)^please\s+", "", t)
    t = re.sub(r"(?i)[,\s]+please\s*[.!]*$", "", t)
    return re.sub(r"[.!]+$", "", t).strip()


def _whole(pattern, text):
    return pattern.fullmatch(text)


def grammar(text) -> tuple | None:
    """`(kind, parts)` when `text` is wholly one command, names not yet looked up, else None. A message of more than one
    line or more than 200 characters is never a command."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw or "\n" in raw or "\r" in raw or len(raw) > MAX_CHARS:
        return None
    t = _clean(raw)
    for pattern in TESTS:   # a test command is only ever taken from inside backticks, and keeps its own case
        if (m := pattern.fullmatch(raw)) and m["cmd"].strip():
            return "test", {"cmd": m["cmd"].strip()}
    if NO_TESTS.fullmatch(t):
        return "test", {"cmd": ""}
    if (m := _whole(STOP, t)):
        return "stop", m.groupdict()
    if (m := _whole(CODEX_OFF, t)):
        return "codex", {"value": "off", "lap": m["lap"]}
    if (m := _whole(CODEX_ON, t)):
        return "codex", {"value": "on", "lap": m["lap"]}
    if (m := _whole(KEEP, t)):
        return "keep", {"amt": m["amt"], "lap": "" if m["our"] else m["who"]}
    if (m := _whole(LEAVE, t)):
        return "keep", {"amt": m["amt"], "lap": m["who"]}
    if (m := _whole(HELPERS, t)):
        return "helpers", {"n": m["n"] or m["n2"], "lap": m["lap"]}
    for pattern in BACK:
        if (m := _whole(pattern, t)):
            return "back", {"part": m["part"].strip()}
    if (m := _whole(GIVE, t)):
        return "give", {"rest": m["rest"].strip()}
    return None


# ---- looking names up ---------------------------------------------------------------------------------

class Refused(Exception):
    """One plain line; nothing was recorded."""


class NotACommand(Refused):
    """The words look like a command but name nothing the plan has ("take it back", "give me a minute to think"): the
    message goes to the model as any other does."""


def _laptop(raw, ctx) -> str:
    """The copy name a person named ("emma", "emma's laptop"), or "" for every laptop; Refused for a name the plan lacks."""
    if raw is None:
        return ""
    name = re.sub(r"(?:'s)?(?:\s+laptops?)?$", "", raw.strip().lower()).strip()
    if not name or name in _EVERY or raw.strip().lower() in _EVERY:
        return ""
    known = {n.lower(): n for n in ctx["laptops"]}
    if name not in known:
        raise Refused(NO_LAPTOP_NAMED.format(name=raw.strip()))
    return known[name]


def _where(laptop: str) -> str:
    return f"{laptop}'s laptop" if laptop else "every laptop"


def _part(raw, ctx) -> str:
    """The id of the part whose title is `raw` (case-insensitive), a trailing "tonight" allowed; Refused if none."""
    titles = {t.casefold(): i for i, t in ctx["parts"].items()}
    name = " ".join(raw.split())
    for cand in (name, re.sub(r"(?i)\s+(?:tonight|today|tomorrow)$", "", name)):
        if cand.casefold() in titles:
            return titles[cand.casefold()]
    raise Refused(NO_PART.format(name=name))


def _helper(raw, ctx) -> str:
    """The id of the helper whose name or id is `raw` (case-insensitive); Refused if none or two."""
    name = " ".join(raw.split())
    for cand in (name, re.sub(r"(?i)\s+(?:tonight|today|tomorrow)$", "", name)):
        hits = [i for i, a in ctx["agents"].items() if cand.casefold() in (str(a["name"]).casefold(), i.casefold())]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise Refused(TWO_HELPERS.format(name=cand))
    raise Refused(NO_HELPER.format(name=name))


def _local(now: datetime) -> datetime:
    return now.astimezone(ZONE) if ZONE is not None else now.astimezone()


def _at(day, hour: int, minute: int) -> datetime:
    if ZONE is not None:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ZONE)
    return datetime(day.year, day.month, day.day, hour, minute).astimezone()


def stop_time(parts: dict, now: datetime) -> datetime:
    """The next local time the words name, as a UTC time: a bare hour 1 to 12 is whichever of am and pm comes first after
    `now`. Refused when it is under 15 minutes or over 24 hours ahead, or not a time."""
    hour, minute = int(parts["h"]), int(parts["m"] or 0)
    ap = (parts["ap"] or "").replace(".", "").lower()
    said = (parts["h"] + (":" + parts["m"] if parts["m"] else "") + (" " + ap if ap else ""))
    if minute > 59 or hour > 23 or (ap and not 1 <= hour <= 12) or (hour == 0 and not parts["m"]):
        raise Refused(BAD_TIME.format(text=f"“{said}”"))
    if ap:
        hours = [hour % 12 + (12 if ap == "pm" else 0)]
    elif 1 <= hour <= 12:
        hours = [hour % 12, hour % 12 + 12]
    else:
        hours = [hour]
    here = _local(now)
    found = None
    for plus in (0, 1):
        for h in hours:
            cand = _at(here.date() + timedelta(days=plus), h, minute)
            if cand > now and (found is None or cand < found):
                found = cand
    ahead = found - now
    if ahead < SHORTEST:
        raise Refused(TOO_SOON)
    if ahead > LONGEST:
        raise Refused(TOO_FAR)
    return found.astimezone(timezone.utc)


def _clock(when: datetime) -> str:
    local = _local(when)
    zone = local.strftime("%Z")
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}" + (f" {zone}" if zone else "")


def _amount(raw: str) -> tuple[str, str]:
    """`(percent as text, the words for it)` of "half", "a tenth" or "30%"."""
    key = " ".join(raw.lower().split())
    if key in _FRACTIONS:
        return str(_FRACTIONS[key]), "half" if key == "half" else key.replace("one ", "a ")
    n = int(re.sub(r"\D", "", key))
    return str(n), f"{n}%"


# ---- doing it -----------------------------------------------------------------------------------------

def _change(root, person, words, setting, value, laptop) -> None:
    try:
        runchange.record(root, setting, value, laptop=laptop, by=person, why=" ".join(words.split()))
    except runchange.RunChangeError as e:
        raise Refused(str(e)) from None


def _try(fn, raw, ctx) -> bool:
    try:
        fn(raw, ctx)
        return True
    except Refused:
        return False


def _give(root, person, words, kind, parts, ctx) -> str:
    if not ctx["kinds"]:
        raise Refused(NO_HANDOUTS)
    held = ctx["current"]
    if kind == "back":
        try:
            part = _part(parts["part"], ctx)
        except Refused:
            raise NotACommand() from None
        title = ctx["parts"][part]
        why, brief, laptop, said = BACK_WHY.format(words=" ".join(words.split())[:200]), "", "", DONE_BACK.format(part=title)
    else:
        rest = parts["rest"]
        fits = []   # every way of cutting "<part> to <helper>" at a " to "
        for m in re.finditer(r"\s+to\s+", rest, re.I):
            fits.append((rest[:m.start()], rest[m.end():]))
        if not fits:
            raise Refused(NO_HELPER.format(name=rest))
        chosen, refusal = None, None
        for left, right in fits:
            try:
                chosen = (_part(left, ctx), _helper(right, ctx))
                break
            except Refused as e:   # the cut where the part is known explains best what is wrong
                known = _try(_part, left, ctx)
                if refusal is None or (known and not refusal[0]):
                    refusal = (known, e)
        if chosen is None:
            if not any(_try(_part, l, ctx) or _try(_helper, r, ctx) for l, r in fits):
                raise NotACommand()
            raise refusal[1]
        part, helper = chosen
        title = ctx["parts"][part]
        name = ctx["agents"][helper]["name"]
        laptop = ctx["helper_laptops"].get(helper) or ""
        if not laptop:
            raise Refused(NO_HELPER_LAPTOP.format(name=name))
        why = talkchat.TAKE_WHY.format(helper=name, part=talk._fit(title, FIT))
        brief, said = talkchat.TAKE_BRIEF.format(part=title), DONE_GIVE.format(part=title, helper=name)
    try:
        handout.record(root, part, laptop, why, by=person, replaces=(held.get(part) or {}).get("handout"), brief=brief)
    except handout.HandoutError as e:
        raise Refused(str(e)) from None
    return said


def run(root, person, text, ctx, now: datetime | None = None) -> str | None:
    """The program's answer to `text`, or None when it is not wholly one of the commands (and no `EXTRA` grammar takes
    it). Does the change before it answers. A refusal is its one plain line; nothing is recorded then."""
    found = grammar(text)
    now = now or datetime.now(timezone.utc)
    ctx = {**ctx, "copy_dir": root, "now": now, "person": person}
    if found is None:
        for extra in EXTRA:
            answer = extra(text, person, ctx)
            if answer is not None:
                return answer
        return None
    kind, parts = found
    try:
        if kind == "stop":
            until = stop_time(parts, now)
            _change(root, person, text, "until", until.strftime("%Y-%m-%dT%H:%M:%SZ"), "")
            return DONE_UNTIL.format(time=_clock(until), where="every laptop")
        if kind == "test":
            try:
                runchange.check_value("test", parts["cmd"])
            except runchange.RunChangeError as e:
                raise Refused(str(e)) from None
            _change(root, person, text, "test", parts["cmd"], ctx.get("copy_name") or "")   # code that runs on this laptop only
            return DONE_TEST.format(cmd=parts["cmd"]) if parts["cmd"] else DONE_NO_TEST
        if kind == "back" or kind == "give":
            return _give(root, person, text, kind, parts, ctx)
        laptop = _laptop(parts.get("lap"), ctx)
        if kind == "codex":
            _change(root, person, text, "codex", parts["value"], laptop)
            return (DONE_CODEX_OFF if parts["value"] == "off" else DONE_CODEX_ON).format(where=_where(laptop).replace("every laptop", "any laptop"))
        if kind == "keep":
            value, amount = _amount(parts["amt"])
            _change(root, person, text, "keep", value, laptop)
            return DONE_KEEP.format(where=_where(laptop), amount=amount)
        n = _NUMBERS.get(parts["n"].lower()) or int(parts["n"])
        if not 1 <= n <= 4:
            raise Refused(BAD_NUMBER)
        _change(root, person, text, "helpers", str(n), laptop)
        return (DONE_HELPER if n == 1 else DONE_HELPERS).format(n=n, where=_where(laptop))
    except NotACommand:
        return None
    except Refused as e:
        return str(e)


def context(writes) -> dict | None:
    """`talk.handout_context` for the page server's plan, with each helper's laptop; None when the plan cannot be read."""
    try:
        ctx = talk.handout_context(writes.data)
        ctx["helper_laptops"] = {h["id"]: h.get("laptop") or "" for h in writes.data.helpers()["helpers"]}
    except (PageDataError, talk.SortingBusy):
        return None
    ctx["data"], ctx["copy_name"] = writes.data, client.copy_name(writes.root)
    return ctx


def turn(writes, asked) -> tuple[int, dict] | None:
    """Called first by `TalkWrites.ask`. While `orchestrator_decides` and `talk` are on and `asked` is wholly a command
    (or an `EXTRA` grammar takes it), do it and save the turn as finished, answered in the program's words for everyone,
    with no model call and no key: `(202, {"ok", "id"})`. None for any other message (it goes on as before)."""
    if not (switches.is_on("orchestrator_decides", writes.root) and switches.is_on("talk", writes.root)):
        return None
    if not isinstance(asked, str) or (grammar(asked) is None and not EXTRA):
        return None
    ctx = context(writes)
    if ctx is None:
        answer = NO_PLAN if grammar(asked) is not None else None
    else:
        answer = run(writes.root, writes.person, asked, ctx)
    if answer is None:
        return None
    asked = writes._check_asked(asked)   # a command turn gets the refusals any turn gets
    name = client.copy_name(writes.root)
    if name is None:
        raise WriteError(503, "this folder is not a full copy, so nothing can be asked")
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rec = {"id": talkrecords.turn_id(name), "at": at, "by": writes.person, "asked": asked, "status": "ready", "reason": "",
           "ns": time.time_ns(), "everyone": True, "answered": True,
           "sentences": [{"text": answer, "rests": [0]}],
           "rests_on": [{"kind": "", "item": "", "line": BASIS.format(person=writes.person), "read": ""}],
           "drafted": "", "draft": None, "draft_problem": "", "offers_held_back": False, "version": "", "shared": False,
           "shared_reason": "", "team_call": None, "decided": None, "decided_problem": "", "kind": "asked", "for": []}
    try:   # for everyone: the graph carries it to the other laptops
        talkrecords.record_turn(writes.root, rec["id"], rec, writes.person, kind="asked", for_people=[])
        rec["shared"] = True
    except talkrecords.TalkRecordError as e:
        rec["shared_reason"] = str(e)
    try:
        writes._save(rec)
    except OSError:
        raise WriteError(500, "the turn could not be written to the talk folder") from None
    return 202, {"ok": True, "id": rec["id"]}
