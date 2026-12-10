"""The talk box answers an AI helper's question to the team from the plan (docs/talk.md, "An AI helper's question to
the team"), with no person's click, only when the question is not the team's to decide.

What reaches a helper without a person's click is put together by the program from the record: a quoted plan line, and
where it is, in fixed words. The model only points: its answer is `{"plan_lines": [ids], "team_line": key or null}` and
has no free-text field. The program checks it whole (any other key, an id or key it was not given, a non-text value or
more than three ids refuses the whole answer and the question waits for a person, as it does with the switch off).

The decision, in this order: a valid `team_line` (a Rights line whose `who` is `person`) is path "team" (the question
is the team's; this file only keeps the result, `result`); else one or more valid `plan_lines` is path "plan"; else
path "wait" (nothing is recorded). Path "plan" records one `Message` to the helper, `ASKED_IN` the question's turn, so
it is the counted answer and no answer box waits, then one `Decided` line by the talk box's own Agent, `DECIDED_IN` the
turn. Each question is looked at once, on the laptop whose agent asked (the turn's id starts with this copy's prefix);
what was done is kept in `DIR/talk/answers-looked.json` and nothing there syncs.

`Background` runs `run_once` every `INTERVAL` seconds for the page server while `talk` and `talk_answers` are on and an
assistant is connected (a person's own key or Claude Code), in a thread of its own."""

import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from . import actions, assistant, client, decided, hooks, talk, talkheadsup, talkrecords

SECTION = assistant.CONTRACT["talk_answers"]
PLAN_MAX = SECTION["plan_lines_max"]
INTERVAL = talkheadsup.INTERVAL
FILE = "answers-looked.json"   # in the copy's `talk` folder, this laptop only
TRIES = 3                      # a call or a write that fails is tried this many times in all, then the question waits
QUESTION_MAX = 2000
CHOSE_MAX, WHY_MAX = decided.DECIDED_MAX, decided.DECIDED_MAX

# stand-in words (picks page): the words the helper hears, with the exact plan lines it quotes
PLAN_WORDS = "From the plan: {lines}"
LINE_WORDS = "“{quote}” ({where})"
# stand-in words (picks page): the choice line the talk box writes in the choice log, with the quote as its reason
CHOSE_WORDS = "Answered {name}'s question from the plan"
# stand-in words (picks page): where a plan line is, as the helper and the team read it
WHERE_VERSION = "the plan now, version {n}"
WHERE_IDEA = "the idea of version {n}"
WHERE_PRODUCT = "the product statement of version {n}"
WHERE_PART = "part “{name}” of version {n}"


class Refused(Exception):
    """The model's answer was not the shape the program allows; one plain line, never holding a key."""


def _one_line(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _tagless(text: str) -> str:
    return text.replace("</helper_question>", "</ helper_question>").replace("<helper_question>", "< helper_question>")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- the lines the model may point at ---------------------------------------------------------

def plan_lines(data) -> list[dict]:
    """The plan as lines the program quotes: `[{"id", "text", "where"}]`, read the way `talk.facts` reads it (the
    current version and its live parts, through `data.changes()`). `id` is the record's id (a version's, a part's; the
    idea and the product statement of the version add `:idea` and `:product` to the version's), `text` is what the
    record says, on one line, and `where` says where it is. A line with a character that cannot be kept is left out.
    `[]` when there is no current version."""
    changes = data.changes()["changes"]
    now = talk._current(changes)
    if not now:
        return []
    v = now[0]
    n = talk._numbers(changes).get(v["id"], 0)
    out, seen = [], set()

    def add(item: str, text, where: str) -> None:
        text = _one_line(text)
        if text and item not in seen and not talkrecords._BAD_CHAR.search(text):
            seen.add(item)
            out.append({"id": item, "text": text, "where": where})

    add(v["id"], v["sentence"], WHERE_VERSION.format(n=n))
    add(f'{v["id"]}:idea', v.get("idea"), WHERE_IDEA.format(n=n))
    add(f'{v["id"]}:product', v.get("product"), WHERE_PRODUCT.format(n=n))
    try:
        parts = assistant.build_state(data, v["id"])["parts"]   # every part live under the version, as Talk's state holds them
    except assistant.SuggestionError:
        parts = []
    for part in parts:
        add(part["id"], part["description"] or part["name"], WHERE_PART.format(name=_one_line(part["name"]), n=n))
    return out


def team_lines(copy_dir, agent_id: str) -> list[dict]:
    """The Rights lines in force that are a person's (`who` is `person`): `[{"key", "words"}]`, from the running
    gatekeeper as `hooks.fetch_rights` asks it, else the starter copy."""
    rights = None
    try:
        answer = client.call(copy_dir, {"op": "rights", "agent": agent_id})
        if answer.get("ok") and isinstance(answer.get("rights"), dict):
            rights = answer["rights"]
    except (client.GatekeeperDown, client.NoAnswer):
        pass
    if rights is None:
        rights = hooks.starter_rights()
    lines = hooks.table((rights or {}).get("lines"))
    return [{"key": k, "words": _one_line(e.get("words"))} for k, e in sorted(lines.items()) if e.get("who") == "person"]


# ---- the model call ---------------------------------------------------------------------------

def schema_for(plan: list[dict], team: list[dict]) -> dict:
    ids = [p["id"] for p in plan]
    keys = [t["key"] for t in team]
    items = {"type": "string", "enum": ids} if ids else {"type": "string"}
    props = {"plan_lines": {"type": "array", "items": items, **({} if ids else {"maxItems": 0})},
             "team_line": {"type": ["string", "null"], "enum": [*keys, None]} if keys else {"type": "null"}}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def body(question: str, plan: list[dict], team: list[dict]) -> dict:
    """The request to Anthropic: the contract's model and prompt, the plan's lines, the team's lines and the question,
    and a schema with no free-text field."""
    values = {"plan": "\n".join(f'{p["id"]}: {_tagless(p["text"])}' for p in plan) or "(no lines)",
              "team": "\n".join(f'{t["key"]}: {_tagless(t["words"])}' for t in team) or "(no lines)",
              "question": _tagless(question[:QUESTION_MAX])}
    message = re.sub(r"\{\{(plan|team|question)\}\}", lambda m: values[m.group(1)], SECTION["user_template"])
    return {"model": assistant.CONTRACT["model"], "max_tokens": SECTION["max_tokens"], "system": SECTION["system"],
            "messages": [{"role": "user", "content": message}],
            "output_config": {"format": {"type": "json_schema", "schema": schema_for(plan, team)}}}


def ask_model(question: str, plan: list[dict], team: list[dict]):
    """The model's answer, not yet checked. Raises `talk.TalkError` (one plain line) when it could not be had."""
    if not assistant.connected():
        raise talk.TalkError(talk.NO_KEY)
    return talk._call(lambda: assistant._anthropic_answer(body(question, plan, team)))


def validate(raw, plan: list[dict], team: list[dict]) -> dict:
    """`{"plan_lines": [ids], "team_line": key or None}`, or `Refused`. Whole or nothing: exactly those two keys, a list
    of at most `PLAN_MAX` ids that were given, a key of a line that was given or null; anything else refuses it."""
    ids, keys = {p["id"] for p in plan}, {t["key"] for t in team}
    if not isinstance(raw, dict) or set(raw) != {"plan_lines", "team_line"}:
        raise Refused("it does not have the two fields it may have")
    chosen, team_line = raw["plan_lines"], raw["team_line"]
    if not isinstance(chosen, list) or len(chosen) > PLAN_MAX:
        raise Refused(f"plan_lines is not a list of at most {PLAN_MAX}")
    if any(not isinstance(c, str) or c not in ids for c in chosen):
        raise Refused("it names a plan line it was not given")
    if team_line is not None and (not isinstance(team_line, str) or team_line not in keys):
        raise Refused("it names a team line it was not given")
    return {"plan_lines": list(dict.fromkeys(chosen)), "team_line": team_line}


def decide(checked: dict) -> tuple[str, object]:
    """`("team", key)`, `("plan", [ids])` or `("wait", None)`, in that order."""
    if checked["team_line"] is not None:
        return "team", checked["team_line"]
    if checked["plan_lines"]:
        return "plan", checked["plan_lines"]
    return "wait", None


# ---- the words --------------------------------------------------------------------------------

def words(lines: list[dict]) -> tuple[str, list[dict]] | None:
    """The words the helper hears and the lines they quote: the fixed words around each whole quote and where it is,
    in the order given, at most `talkrecords.WORDS_MAX` characters. A line that does not fit whole is left out (a quote
    is never cut); `None` when not even one fits."""
    used, text = [], ""
    for line in lines:
        piece = LINE_WORDS.format(quote=line["text"], where=line["where"])
        trial = PLAN_WORDS.format(lines=" ".join([*(LINE_WORDS.format(quote=u["text"], where=u["where"]) for u in used), piece]))
        if len(trial) <= talkrecords.WORDS_MAX:
            used.append(line)
            text = trial
    return (text, used) if used else None


def _cut(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word with "…" when too long."""
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip(" ,;:.-") + "…"


# ---- what was looked at ----------------------------------------------------------------------

def _path(copy_dir) -> Path:
    return Path(copy_dir) / "talk" / FILE


def looked(copy_dir) -> dict:
    """`{turn id: {"path", "at", ...}}` for each question already looked at on this laptop."""
    try:
        found = json.loads(_path(copy_dir).read_text(encoding="utf-8")).get("looked")
    except (OSError, ValueError, AttributeError):
        return {}
    return {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}


def result(copy_dir, turn_id: str) -> dict | None:
    """What was decided for a question: `{"path": "plan" | "team" | "wait" | "refused", "at", "team_line"?, ...}`, or
    None when it was not looked at. A "team" result carries the `team_line` key."""
    return looked(copy_dir).get(turn_id)


def _keep(copy_dir, turn_id: str, entry: dict) -> None:
    path = _path(copy_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{FILE}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps({"looked": {**looked(copy_dir), turn_id: entry}}, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# ---- recording --------------------------------------------------------------------------------

def message_id(copy_name: str, turn_id: str) -> str:
    """The answer's id: `message-<copy>-<16 hex of the question's turn>`, so it is written once."""
    return f"{actions.id_prefix(talkrecords.MESSAGE, copy_name)}{hooks.sha16('plan answer', turn_id)}"


def _open(data, turn_id: str) -> bool:
    """Whether the question is still there with no answer (read now, through `data`)."""
    return any(a["id"] == turn_id and a["answer"] is None for a in talkrecords.helper_questions(data))


def _record_plan(copy, name: str, ask: dict, text: str, used: list[dict], log) -> None:
    """Record the answer to the helper and the talk box's Decided line, `DECIDED_IN` the question's turn. Raises
    `TalkRecordError` when the answer could not be recorded; the choice line and its link failing are only logged."""
    talkrecords.record_heads_up(copy, ask["agent"], text, message_id(name, ask["id"]), ask["id"])   # by "" : no person sent it
    try:
        chose = _cut(CHOSE_WORDS.format(name=_cut(ask["agent_name"], 40)), CHOSE_MAX)
        why = _cut(LINE_WORDS.format(quote=used[0]["text"], where=used[0]["where"]), WHY_MAX)
        decided.record(copy, decided.talkbox_agent(copy), chose, why)
        chose, why, over = decided.clean_texts(chose, why, "")
        did = hooks.decided_item_id(name, f"agent-{name}-talkbox", decided.CHOICE, chose, why, over)
        talkrecords.record_link(copy, "DECIDED_IN", did, ask["id"])
    except Exception as e:   # the answer stands; the choice line is the record of it and may be missing
        log(f"talk box answers: the choice line for {ask['id']} could not be written ({type(e).__name__})")


def run_once(copy_dir, data, ask=None, tries: dict | None = None, log=print) -> list[str]:
    """Look at each AI helper's question that this laptop's agent asked, has no answer and was not looked at, once
    (see the top of this file). `ask(question, plan, team)` is the model's answer (default: the assistant). Returns one
    plain line for each question looked at. A call or a write that fails is tried again at the next check (`tries`
    counts them), then the question waits. Never raises for one question's failure."""
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        return []
    prefix = actions.id_prefix(talkrecords.KIND, name)
    done = looked(copy)
    waiting = [a for a in talkrecords.helper_questions(data) if a["answer"] is None and a["id"].startswith(prefix)
               and a["id"] not in done]
    if not waiting:
        return []
    if ask is None:
        if not assistant.connected():
            return []
        ask = ask_model
    tries = {} if tries is None else tries
    plan = plan_lines(data)
    lines, teams = [], {}
    for q in waiting:
        try:
            if q["agent"] not in teams:
                teams[q["agent"]] = team_lines(copy, q["agent"])
            team = teams[q["agent"]]
            if not plan and not team:
                raw, entry = None, {"path": "wait"}
            else:
                raw = ask(q["asked"], plan, team)
                entry = None
            if entry is None:
                try:
                    path, chosen = decide(validate(raw, plan, team))
                except Refused as e:
                    log(f"talk box answers: the answer for {q['id']} was refused ({e}); the question waits for a person")
                    entry = {"path": "refused"}
                else:
                    entry = {"path": path}
                    if path == "team":
                        entry["team_line"] = chosen
                    elif path == "plan":
                        by_id = {p["id"]: p for p in plan}
                        made = words([by_id[i] for i in chosen])
                        if made is None or not _open(data, q["id"]):
                            entry = {"path": "wait"}
                        else:
                            _record_plan(copy, name, q, made[0], made[1], log)
                            entry.update(lines=[u["id"] for u in made[1]], message=message_id(name, q["id"]))
            _keep(copy, q["id"], {**entry, "at": _now()})
            lines.append(f"Looked at {q['id']}: {entry['path']}")
        except Exception as e:   # one question's trouble never stops the others; the message may not be safe to show
            tries[q["id"]] = tries.get(q["id"], 0) + 1
            if tries[q["id"]] >= TRIES:
                log(f"talk box answers: {q['id']} could not be answered ({type(e).__name__}); it waits for a person")
                try:
                    _keep(copy, q["id"], {"path": "wait", "at": _now()})
                except OSError:
                    pass
    return lines


# ---- the page server's background check -------------------------------------------------------

class Background(talkheadsup.Background):
    """The heads-up's background check (`talkheadsup.Background`), running `run_once` instead, in a thread of its own so
    a slow model call never holds the heads-up. Nothing at all unless `switch_on()` is true (`talk` and `talk_answers`
    both on), there is a person and `up` answers; `run_once` itself runs no call when no assistant is connected."""

    def __init__(self, copy_dir, person, switch_on, log=print):
        super().__init__(copy_dir, person, switch_on, log)
        self._tries: dict = {}

    def check(self) -> list[str]:
        if self.person is None or not self.switch_on() or not self._up():
            return []
        from .pagedata import PageData
        try:
            if self._data is None:
                self._data = PageData(self.copy)
            lines = run_once(self.copy, self._data, tries=self._tries, log=self.log)
            self._last = ""
            return lines
        except Exception as e:   # the check must never stop; the message may not be safe to show
            self._close()
            self._complain(f"the answers check could not run ({type(e).__name__})")
        return []

    def _complain(self, reason: str) -> None:
        line = f"talk box answers: {reason}"
        if line != self._last:
            self._last = line
            self.log(line)
