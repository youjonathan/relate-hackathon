"""The rule list for the demo video (docs/video.md): read and checked with `tomllib`, written back by the small
writer here (no outside TOML writer), and the commands that change it (`video rules`).

A rule is `{id, words, why, check, on, scope, source, quotes}`. The starter list ships as `starter_rules.toml`;
`init` copies it to `<project>/demo-video/rules.toml`, where the team can add, edit, turn off or drop rules.
Team rules are numbered `T1`, `T2`, ... from `team_next` in the file's top table, so a dropped number is never reused.
"""

import os
import re
import shutil
import tomllib
from pathlib import Path

FOLDER = "demo-video"
FILE = "rules.toml"
STARTER = Path(__file__).resolve().parent / "starter_rules.toml"
SCOPES = ("any team", "taste")
CHECKS = ("frames", "transcript", "timing", "eye")
CODE_NAMES = ("length", "cuts", "repeat", "voice", "script", "hook")   # codechecks.py has one function for each
HEADER = "# stand-in words (picks page): the rule words, the reasons and the names to flag in this file are stand-ins"
_RULE_KEYS = {"id", "words", "why", "check", "on", "scope", "source", "quotes", "pieces"}
_QUOTE_KEYS = {"text", "said_by", "at"}
_ID = re.compile(r"[RT][0-9]+")


class RulesError(Exception):
    """One plain line saying what is wrong."""


def rules_path(project) -> Path:
    return Path(project) / FOLDER / FILE


def check_ok(check) -> bool:
    if not isinstance(check, str):
        return False
    if check.startswith("code:"):
        return check[5:] in CODE_NAMES
    return check in CHECKS


def validate(data: dict, shown: str) -> dict:
    """The parsed file as `{"names_to_flag": [...], "team_next": N, "rules": [...]}`, or `RulesError`."""
    if not isinstance(data, dict):
        # stand-in words (picks page)
        raise RulesError(f"{shown} is not a rules file")
    names = data.get("names_to_flag", [])
    if not isinstance(names, list) or not all(isinstance(n, str) and n.strip() for n in names):
        # stand-in words (picks page)
        raise RulesError(f"{shown}: names_to_flag must be a list of names")
    team_next = data.get("team_next", 1)
    if isinstance(team_next, bool) or not isinstance(team_next, int) or team_next < 1:
        # stand-in words (picks page)
        raise RulesError(f"{shown}: team_next must be a whole number from 1")
    rules = data.get("rule", data.get("rules", []))
    if not isinstance(rules, list):
        # stand-in words (picks page)
        raise RulesError(f"{shown}: the rules must be a list")
    seen = set()
    for i, r in enumerate(rules, 1):
        rid = r.get("id") if isinstance(r, dict) else None
        where = f"{shown}: rule {rid}" if isinstance(rid, str) and rid else f"{shown}: rule number {i}"
        if not isinstance(r, dict):
            # stand-in words (picks page)
            raise RulesError(f"{where} is not a table")
        if not isinstance(rid, str) or not _ID.fullmatch(rid):
            # stand-in words (picks page)
            raise RulesError(f"{where} has no id like R1 or T1")
        if rid in seen:
            # stand-in words (picks page)
            raise RulesError(f"{where} appears twice")
        seen.add(rid)
        extra = sorted(set(r) - _RULE_KEYS)
        if extra:
            # stand-in words (picks page)
            raise RulesError(f"{where} has an unknown key {extra[0]}")
        for key in ("words", "why", "source"):
            if not isinstance(r.get(key), str) or not r[key].strip():
                # stand-in words (picks page)
                raise RulesError(f"{where} has no {key}")
        if not check_ok(r.get("check")):
            # stand-in words (picks page)
            raise RulesError(f"{where} has an unknown check {r.get('check')!r}")
        if not isinstance(r.get("on"), bool):
            # stand-in words (picks page)
            raise RulesError(f"{where}: on must be true or false")
        if r.get("scope") not in SCOPES:
            # stand-in words (picks page)
            raise RulesError(f"{where} has an unknown scope {r.get('scope')!r}")
        pieces = r.get("pieces", 0)
        if isinstance(pieces, bool) or not isinstance(pieces, int) or pieces < 0:
            # stand-in words (picks page)
            raise RulesError(f"{where}: pieces must be a whole number from 0")
        quotes = r.get("quotes", [])
        if not isinstance(quotes, list):
            # stand-in words (picks page)
            raise RulesError(f"{where}: quotes must be a list")
        for q in quotes:
            if not isinstance(q, dict) or not isinstance(q.get("text"), str) or not q["text"].strip():
                # stand-in words (picks page)
                raise RulesError(f"{where} has a quote without text")
            if set(q) - _QUOTE_KEYS:
                # stand-in words (picks page)
                raise RulesError(f"{where} has a quote with an unknown key {sorted(set(q) - _QUOTE_KEYS)[0]}")
            for key in ("said_by", "at"):
                if not isinstance(q.get(key, ""), str):
                    # stand-in words (picks page)
                    raise RulesError(f"{where}: a quote's {key} must be text")
        r["pieces"] = pieces
        r["quotes"] = [{"text": q["text"], "said_by": q.get("said_by", ""), "at": q.get("at", "")} for q in quotes]
    return {"names_to_flag": list(names), "team_next": team_next, "rules": rules}


def loads(text: str, shown: str = FILE) -> dict:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        # stand-in words (picks page)
        raise RulesError(f"{shown} is not valid TOML: {e}") from None
    return validate(data, shown)


def load(path) -> dict:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        # stand-in words (picks page)
        raise RulesError(f"there is no rules file at {path} (make one with video rules DIR --init)") from None
    except (OSError, UnicodeDecodeError) as e:
        # stand-in words (picks page)
        raise RulesError(f"cannot read {path}: {getattr(e, 'strerror', None) or type(e).__name__}") from None
    return loads(text, path.name)


def _s(text: str) -> str:
    """A TOML basic string: JSON's escapes are TOML's, bar the delete character."""
    import json
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def dumps(data: dict, header: str = HEADER) -> str:
    """The file's text for `{"names_to_flag", "team_next", "rules"}`; `loads(dumps(x)) == x`."""
    out = [header, ""]
    out.append("names_to_flag = [" + ", ".join(_s(n) for n in data.get("names_to_flag", [])) + "]")
    out.append(f"team_next = {int(data.get('team_next', 1))}")
    for r in data["rules"]:
        out += ["", "[[rule]]", f"id = {_s(r['id'])}", f"words = {_s(r['words'])}", f"why = {_s(r['why'])}",
                f"check = {_s(r['check'])}", f"on = {'true' if r['on'] else 'false'}", f"scope = {_s(r['scope'])}",
                f"source = {_s(r['source'])}"]
        if r.get("pieces"):
            out.append(f"pieces = {int(r['pieces'])}")
        for q in r.get("quotes", []):
            out += ["", "[[rule.quotes]]", f"text = {_s(q['text'])}", f"said_by = {_s(q.get('said_by', ''))}",
                    f"at = {_s(q.get('at', ''))}"]
    return "\n".join(out) + "\n"


def save(path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def starter() -> dict:
    return load(STARTER)


def load_or_starter(project) -> dict:
    """The project's own `demo-video/rules.toml`, or the built-in starter list when there is none (or no project);
    a file that is there but bad is still refused."""
    if project is not None and rules_path(project).exists():
        return load(rules_path(project))
    return starter()


def init(project) -> Path:
    target = rules_path(project)
    if target.exists():
        # stand-in words (picks page)
        raise RulesError(f"{FOLDER}/{FILE} already exists in {project}: not overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(STARTER, target)
    return target


def find(data: dict, rule_id: str) -> dict:
    for r in data["rules"]:
        if r["id"] == rule_id:
            return r
    # stand-in words (picks page)
    raise RulesError(f"there is no rule {rule_id} in {FOLDER}/{FILE}")


def _clean(value, what: str) -> str:
    text = " ".join(str(value).split())
    if not text:
        # stand-in words (picks page)
        raise RulesError(f"the rule's {what} is empty")
    return text


def _quote(q) -> dict:
    """A quote given as text (said by the team) or as `{text, said_by, at}`."""
    if isinstance(q, dict):
        return {"text": _clean(q.get("text", ""), "quote"), "said_by": str(q.get("said_by", "")), "at": str(q.get("at", ""))}
    return {"text": _clean(q, "quote"), "said_by": "team", "at": ""}


def add(project, words, why, check, scope="any team", source="team", quotes=None) -> str:
    """A new team rule, on; returns its id (`T<n>`, a number is never used twice)."""
    path = rules_path(project)
    data = load(path)
    if not check_ok(check):
        # stand-in words (picks page)
        raise RulesError(f"unknown check {check!r}: use one of {', '.join(CHECKS)} or code:<{'|'.join(CODE_NAMES)}>")
    if scope not in SCOPES:
        # stand-in words (picks page)
        raise RulesError(f"unknown scope {scope!r}: use one of {', '.join(SCOPES)}")
    rid = f"T{data['team_next']}"
    data["team_next"] += 1
    data["rules"].append({"id": rid, "words": _clean(words, "words"), "why": _clean(why, "why"), "check": check,
                          "on": True, "scope": scope, "source": _clean(source, "source"),
                          "quotes": [_quote(q) for q in quotes or []]})
    save(path, data)
    return rid


def edit(project, rule_id, words=None, why=None, check=None, scope=None) -> None:
    path = rules_path(project)
    data = load(path)
    r = find(data, rule_id)
    if words is None and why is None and check is None and scope is None:
        # stand-in words (picks page)
        raise RulesError(f"nothing to change in {rule_id}: give --words, --why, --check or --scope")
    if words is not None:
        r["words"] = _clean(words, "words")
    if why is not None:
        r["why"] = _clean(why, "why")
    if check is not None:
        if not check_ok(check):
            # stand-in words (picks page)
            raise RulesError(f"unknown check {check!r}: use one of {', '.join(CHECKS)} or code:<{'|'.join(CODE_NAMES)}>")
        r["check"] = check
    if scope is not None:
        if scope not in SCOPES:
            # stand-in words (picks page)
            raise RulesError(f"unknown scope {scope!r}: use one of {', '.join(SCOPES)}")
        r["scope"] = scope
    save(path, data)


def set_on(project, rule_id, value: bool) -> None:
    path = rules_path(project)
    data = load(path)
    find(data, rule_id)["on"] = value
    save(path, data)


def drop(project, rule_id) -> None:
    path = rules_path(project)
    data = load(path)
    r = find(data, rule_id)
    data["rules"].remove(r)
    save(path, data)
