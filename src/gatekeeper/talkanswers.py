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

Path "team" (the question is the team's): the program records one Talk turn of kind `says` for everyone, in fixed words
(`TEAM_SAYS`) naming the helper, the Rights line's words and the question, and nothing reaches the helper. With the
`questions` switch on (`talk.questions_allowed`), Talk's own call (`talk.ask`, `talk.validate_answer`: its team call and
open-question offer, drafted by the model in its own words) may add a drafted open question with 2 to 4 options; it is
kept in this laptop's own copy of the turn (`DIR/talk/<turn>.json`, as every Talk turn's offer is) for the person here,
whose click is the existing "Ask the team" button (`/api/questions/drafts` with `talk_turn`). A draft that is missing or
malformed leaves only the fixed turn. The helper's question keeps its answer box.

`Background` runs `run_once` every `INTERVAL` seconds for the page server while `talk` and `talk_answers` are on and an
assistant is connected (a person's own key or Claude Code), in a thread of its own."""

import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import actions, assistant, claudecheck, client, decided, hooks, research, talk, talkheadsup, talkrecords

SECTION = assistant.CONTRACT["talk_answers"]
PLAN_MAX = SECTION["plan_lines_max"]
INTERVAL = talkheadsup.INTERVAL
FILE = "answers-looked.json"   # in the copy's `talk` folder, this laptop only
TRIES = 3                      # a call or a write that fails is tried this many times in all, then the question waits
QUESTION_MAX = 2000
TEAM_OPTIONS_MAX = 4           # a drafted team question carries 2 (Talk's own least) to 4 options
RECENT = 3600                  # only a question asked within this many seconds is looked at: old open ones are left to a person
CHOSE_MAX, WHY_MAX = decided.DECIDED_MAX, decided.DECIDED_MAX

# stand-in words (picks page): the words the helper hears, with the exact plan lines it quotes
PLAN_WORDS = "From the plan: {lines}"
LINE_WORDS = "“{quote}” ({where})"
# stand-in words (picks page): the choice line the talk box writes in the choice log, with the quote as its reason
CHOSE_WORDS = "Answered {name}'s question from the plan"
# stand-in words (picks page): what the choice line says it chose over: the question's own turn, so each question has its own line
OVER_WORDS = "leaving the question “{question}” ({turn}) to a person"
# stand-in words (picks page): where a plan line is, as the helper and the team read it
WHERE_VERSION = "the plan now, version {n}"
WHERE_IDEA = "the idea of version {n}"
WHERE_PRODUCT = "the product statement of version {n}"
WHERE_PART = "part “{name}” of version {n}"
# stand-in words (picks page): what the talk box says to the team when a helper's question is the team's to decide
TEAM_SAYS = "{helper} asks something that is the team's to decide ({rights}): “{question}”"


class Refused(Exception):
    """The model's answer was not the shape the program allows; one plain line, never holding a key."""


def _one_line(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _tagless(text: str) -> str:
    return text.replace("</helper_question>", "</ helper_question>").replace("<helper_question>", "< helper_question>")


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> str:
    return _utc().strftime("%Y-%m-%dT%H:%M:%SZ")


def _recent(at) -> bool:
    """Whether a question asked at `at` (`YYYY-MM-DDTHH:MM:SSZ`) was asked within `RECENT` seconds."""
    try:
        then = datetime.strptime(str(at), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    return (_utc() - then).total_seconds() <= RECENT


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
    """The Rights lines in force that are the team's call: `[{"key", "words"}]`, the same lines Talk lists as the
    team's calls (`talk.calls_from`: every line whose `who` is not `ai`, so a line set to `draft` counts too, because
    a person still approves the draft), from the running gatekeeper as `hooks.fetch_rights` asks it, else the starter
    copy."""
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
    calls = talk.calls_from({"lines": lines} if lines else None)
    return [{"key": c["id"], "words": _one_line(c["words"])} for c in sorted(calls, key=lambda c: c["id"])
            if not c["id"].startswith("class:")]


# ---- the model call ---------------------------------------------------------------------------

def schema_for(plan: list[dict], team: list[dict]) -> dict:
    ids = [p["id"] for p in plan]
    keys = [t["key"] for t in team]
    items = {"type": "string", "enum": ids} if ids else {"type": "string"}   # no lines: `validate` refuses any id; the count is limited there
    props = {"plan_lines": {"type": "array", "items": items},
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
        raise talk.TalkError(claudecheck.not_connected_words(talk.NO_KEY))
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


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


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


# ---- the team's questions -----------------------------------------------------------------------

def team_turn_id(copy_name: str, turn_id: str) -> str:
    """The `says` turn's id: `talkturn-<copy>-<16 hex of the question's turn>`, so it is written once."""
    return f"{actions.id_prefix(talkrecords.KIND, copy_name)}{hooks.sha16('team question', turn_id)}"


def team_words(helper: str, rights: str, question: str) -> str:
    """The fixed sentence for the team's conversation, at most `talkrecords.SENTENCE_MAX` characters: the helper's name,
    the Rights line's words and the question are each cut at a word (with "…") to fit, the question last."""
    helper, rights = _cut(_one_line(helper), 40), _cut(_one_line(rights), 80)
    bare = len(TEAM_SAYS.format(helper=helper, rights=rights, question=""))
    return TEAM_SAYS.format(helper=helper, rights=rights, question=_cut(_one_line(question), talkrecords.SENTENCE_MAX - bare))


def draft_question(copy_dir, data, question: str, ask=None) -> dict | None:
    """Talk's own team call for the helper's question, `{"class", "label", "ask": {"title", "options", "under", "idea"}}`,
    or None: no `questions` switch or kinds, no plan, the call failing, or an answer Talk's own checks (`validate_answer`:
    2 to 4 distinct options, a title, a live part or none) do not keep. `ask(question, facts, state, first, offers)`
    is the model's answer (default `talk.ask`). Never raises."""
    try:
        copy = Path(copy_dir)
        if not talk.questions_allowed(research._kinds_in_force(copy), copy):
            return None
        state = talk.state_for(data)
        now = talk._current(data.changes()["changes"])
        if state is None or not now:
            return None
        offers = {"questions": True, "idea": str(now[0].get("idea_id") or "")}
        facts = talk.facts(data, [], None)
        raw = (ask or talk.ask)(question, facts, state, False, offers)
        call = talk.validate_answer(raw, facts, state, question, False, offers, ())["team_call"]
    except Exception:   # a draft that could not be had or was not valid: only the fixed turn is recorded
        return None
    return call if call and call["ask"] and len(call["ask"]["options"]) <= TEAM_OPTIONS_MAX else None


def record_team(copy, name: str, q: dict, rights: str, person: str, call: dict | None, data, log) -> dict:
    """Record the fixed `says` turn for everyone (`DIR` graph, through `talkrecords.record_turn`) and, when `call`
    holds a drafted question and a person is here, this laptop's own copy of the turn that carries it (the person's
    click is the existing button). Returns `{"turn": id, "offered": bool}`; a turn that could not be recorded is logged
    and `{}` is returned: the question waits as it does without the turn."""
    tid = team_turn_id(name, q["id"])
    at = _now()
    text = team_words(q["agent_name"], rights, q["asked"])
    rests = [{"kind": talkrecords.KIND, "item": q["id"], "line": _cut(_one_line(q["asked"]), talkrecords.LINE_MAX)}]   # the sentence rests on the helper's question, as a reply rests on the turn it answers
    turn = {"at": at, "by": "", "asked": q["asked"], "answered": True, "sentences": [{"text": text, "rests": [0]}],
            "rests_on": rests, "drafted": "", "version": ""}
    try:
        if tid not in {t["id"] for t in talkrecords.read_turns(data, 10 ** 6)[0]}:
            talkrecords.record_turn(copy, tid, turn, "", kind="says")
    except talkrecords.TalkRecordError as e:
        log(f"talk box answers: the team's turn for {q['id']} could not be recorded ({e})")   # stand-in words (picks page)
        return {}
    offered = False
    if call is not None and person:
        rec = {"id": tid, "at": at, "by": person, "asked": q["asked"], "status": "ready", "reason": "", "ns": time.time_ns(),
               "everyone": True, "answered": True, "sentences": [{"text": text, "rests": [0]}], "rests_on": rests,
               "drafted": "", "draft": None, "draft_problem": "", "offers_held_back": False, "version": "",
               "shared": True, "shared_reason": "", "team_call": call, "decided": None, "decided_problem": "",
               "kind": "says", "for": []}
        try:
            _write_json(Path(copy) / "talk" / f"{tid}.json", rec)
            offered = True
        except OSError:
            log(f"talk box answers: the drafted question for {q['id']} could not be kept on this laptop")   # stand-in words (picks page)
    return {"turn": tid, "offered": offered}


# ---- recording --------------------------------------------------------------------------------

def message_id(copy_name: str, turn_id: str) -> str:
    """The answer's id: `message-<copy>-<16 hex of the question's turn>`, so it is written once."""
    return f"{actions.id_prefix(talkrecords.MESSAGE, copy_name)}{hooks.sha16('plan answer', turn_id)}"


def _is_ours(turn_id: str, copy_name: str) -> bool:
    """Whether a question's turn id is one this copy makes: `talkturn-<copy>-` and then letters and digits only (the
    rule `actions` holds every id to), so `talkturn-mac-b-…` is not copy `mac`'s."""
    return actions.is_own_id(talkrecords.KIND, copy_name, turn_id)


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
        room = CHOSE_MAX - len(OVER_WORDS.format(question="", turn=ask["id"]))
        over = OVER_WORDS.format(question=_cut(_one_line(ask["asked"]), max(room, 1)), turn=ask["id"])   # the id of the line is worked out from its words: this makes it this question's
        decided.record(copy, decided.talkbox_agent(copy), chose, why, over)
        chose, why, over = decided.clean_texts(chose, why, over)
        did = hooks.decided_item_id(name, f"agent-{name}-talkbox", decided.CHOICE, chose, why, over)
        talkrecords.record_link(copy, "DECIDED_IN", did, ask["id"])
    except Exception as e:   # the answer stands; the choice line is the record of it and may be missing
        log(f"talk box answers: the choice line for {ask['id']} could not be written ({type(e).__name__})")   # stand-in words (picks page)


def run_once(copy_dir, data, ask=None, tries: dict | None = None, log=print, person: str = "", draft=None,
             raws: dict | None = None) -> list[str]:
    """Look at each AI helper's question that this laptop's agent asked, has no answer and was not looked at, once
    (see the top of this file). `ask(question, plan, team)` is the model's answer (default: the assistant). Returns one
    plain line for each question looked at. A call or a write that fails is tried again at the next check (`tries`
    counts them), then the question waits. Never raises for one question's failure. Path "team" also records the team's
    `says` turn (`record_team`); `person` is who is here (the one who can click the drafted question) and `draft` the
    model's answer for Talk's question offer (default `talk.ask`). `raws` keeps the model's answer to a question whose
    write failed, so the next check writes again without asking the model again (one model call for each question)."""
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        return []
    done = looked(copy)
    waiting = [a for a in talkrecords.helper_questions(data) if a["answer"] is None and _is_ours(a["id"], name)
               and a["id"] not in done and _recent(a["at"])]
    if not waiting:
        return []
    if ask is None:
        if not assistant.connected():
            return []
        ask = ask_model
    tries = {} if tries is None else tries
    raws = {} if raws is None else raws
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
                if q["id"] not in raws:
                    raws[q["id"]] = ask(q["asked"], plan, team)
                raw, entry = raws[q["id"]], None
            if entry is None:
                try:
                    path, chosen = decide(validate(raw, plan, team))
                except Refused as e:
                    log(f"talk box answers: the answer for {q['id']} was refused ({e}); the question waits for a person")   # stand-in words (picks page)
                    entry = {"path": "refused"}
                else:
                    entry = {"path": path}
                    if path == "team":
                        entry["team_line"] = chosen
                        words_ = next(t["words"] for t in team if t["key"] == chosen)
                        call = draft_question(copy, data, q["asked"], draft)
                        entry.update(record_team(copy, name, q, words_, person, call, data, log))
                    elif path == "plan":
                        by_id = {p["id"]: p for p in plan}
                        made = words([by_id[i] for i in chosen])
                        if made is None or not _open(data, q["id"]):
                            entry = {"path": "wait"}
                        else:
                            _record_plan(copy, name, q, made[0], made[1], log)
                            entry.update(lines=[u["id"] for u in made[1]], message=message_id(name, q["id"]))
            _keep(copy, q["id"], {**entry, "at": _now()})
            raws.pop(q["id"], None)
            lines.append(f"Looked at {q['id']}: {entry['path']}")
        except Exception as e:   # one question's trouble never stops the others; the message may not be safe to show
            tries[q["id"]] = tries.get(q["id"], 0) + 1
            if tries[q["id"]] >= TRIES:
                log(f"talk box answers: {q['id']} could not be answered ({type(e).__name__}); it waits for a person")   # stand-in words (picks page)
                raws.pop(q["id"], None)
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
        self._raws: dict = {}

    def start(self) -> None:
        if self.person is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="talk-box answers")
        self._thread.start()

    def check(self) -> list[str]:
        if self.person is None or not self.switch_on() or not self._up():
            return []
        from .pagedata import PageData
        try:
            if self._data is None:
                self._data = PageData(self.copy)
            lines = run_once(self.copy, self._data, tries=self._tries, raws=self._raws, log=self.log, person=self.person)
            self._last = ""
            return lines
        except Exception as e:   # the check must never stop; the message may not be safe to show
            self._close()
            self._complain(f"the answers check could not run ({type(e).__name__})")
        return []

    def _complain(self, reason: str) -> None:
        line = f"talk box answers: {reason}"   # stand-in words (picks page)
        if line != self._last:
            self._last = line
            self.log(line)
