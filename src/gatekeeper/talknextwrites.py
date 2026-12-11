"""The talk box's "one thing at a time" on the page (docs/talk.md): `GET /api/talk/next` and
`POST /api/talk/next/dismiss`, served only while the switch `talk` is on (pageserver.py answers them like an unknown
address otherwise).

A read answers from `talknext.next_thing` and, for an open question with at least two options, from its suggestion.
The suggestion is one call to Claude through this laptop's own Claude Code or `ANTHROPIC_API_KEY`, started in the background by the read
that needs it (the facts are read in the request, so the thread never touches the page's read-only connection), and
only one runs at a time. A ready suggestion is kept in `DIR/talk/next/suggestions/<key>.json`, one for each question,
its options and the notes it saw, so the same evidence never asks twice. A failed call is remembered here for a minute
and then asked again. The person's shown and dismissed items are in `DIR/talk/next/<person>.json`. Nothing here
picks, confirms or records anything in the graph.

The news ("Since you last looked") is read in the request (`talknext.news`). With at most `news_shown` lines they show
as they are; with more, one background call on the same key writes a few sentences that cite them, kept in
`DIR/talk/next/news/<key>.json` for each person and set of lines, and until it is ready, or with no key, the newest
lines show with the count of the rest. "Seen" sets the person's `looked_at` to now. The docked chat's You does not use the
summary: `chat_news` lists the oldest waiting lines (up to `news_lines_max`) and the count of the rest, and makes no call.
"""

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import assistant, talknext
from .appwrites import WriteError
from .pagedata import PageDataError

RETRY_AFTER = 60.0        # seconds a failed call is left alone before a read asks again
KEY_RE = re.compile(r"[0-9a-f]{32}")
FAILED = "All-Nighter could not answer. Try again in a minute."
NO_REPORT = "There is no such report."   # stand-in words (picks page)


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TalkNextWrites:
    def __init__(self, copy_dir, person: str | None, data, project=None):
        self.root = Path(copy_dir)
        self.person = person
        self.data = data
        self.project = project                 # the project's main working folder, for the demo check's file times
        self._lock = threading.Lock()
        self._running: str | None = None   # the cache key of the one call being made in this process
        self._failed: dict[str, tuple[float, str]] = {}   # cache key -> (when, the plain reason)
        self._news_running: str | None = None  # the cache key of the one news call being made
        self._news_failed: dict[str, tuple[float, str]] = {}

    # ---- the kept suggestions -----------------------------------------------------------------

    def _cache_path(self, key: str) -> Path:
        return self.root.joinpath(*talknext.STATE_DIR, talknext.CACHE_DIR, f"{key}.json")

    def _cached(self, key: str):
        try:
            found = json.loads(self._cache_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return found if isinstance(found, dict) and found.get("key") == key else None

    def _keep(self, key: str, saved: dict) -> None:
        folder = self._cache_path(key).parent
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".{key}.{secrets.token_hex(4)}.tmp"
        try:
            tmp.write_text(json.dumps({**saved, "key": key}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self._cache_path(key))
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    # ---- the suggestion's state ---------------------------------------------------------------

    def suggestion(self, question: dict | None) -> dict:
        """`{"state": "none"|"working"|"ready"|"failed", ...}` for the open question shown, starting the one
        background call when it is needed and nothing is running."""
        if not talknext.suggestible(question) or not assistant.connected():
            return {"state": "none"}
        facts = talknext.suggestion_facts(question)
        option_ids = [o["id"] for o in question["options"]]
        key = talknext.cache_key(question)
        kept = self._cached(key)
        if kept is not None:
            try:
                return talknext.shown_suggestion(talknext.validate(
                    {"option": kept.get("option"), "because": kept.get("because")}, facts, option_ids), question, facts)
            except talknext.TalkNextError:
                pass   # a kept file that no longer passes the checks is asked for again
        with self._lock:
            if self._running == key:
                return {"state": "working"}
            failed = self._failed.get(key)
            if failed and time.monotonic() - failed[0] < RETRY_AFTER:
                return {"state": "failed", "reason": failed[1]}
            if self._running is not None:
                return {"state": "working"}   # one call at a time: this one starts when that one is done
            self._running = key
            self._failed.pop(key, None)
        threading.Thread(target=self._call, args=(key, facts, option_ids), daemon=True).start()
        return {"state": "working"}

    def _call(self, key: str, facts: list, option_ids: list) -> None:
        """The background work: ask, check, keep."""
        try:
            try:
                checked = talknext.validate(talknext.ask(facts, option_ids), facts, option_ids)
                secret = assistant._key()
                if secret and secret in json.dumps(checked):
                    raise talknext.TalkNextError(FAILED)
                self._keep(key, checked)
            except talknext.TalkNextError as e:
                with self._lock:
                    self._failed[key] = (time.monotonic(), str(e))
            except Exception as e:  # never leave the call "working"; the message may not be safe
                print(f"talk next suggestion failed: {type(e).__name__}", flush=True)
                with self._lock:
                    self._failed[key] = (time.monotonic(), FAILED)
        finally:
            with self._lock:
                self._running = None

    # ---- the news's summary -------------------------------------------------------------------

    def _news_path(self, key: str) -> Path:
        return self.root.joinpath(*talknext.STATE_DIR, "news", f"{key}.json")

    def _news_cached(self, key: str):
        try:
            found = json.loads(self._news_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return found if isinstance(found, dict) and found.get("key") == key else None

    def _news_keep(self, key: str, saved: dict) -> None:
        path = self._news_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f".{key}.{secrets.token_hex(4)}.tmp"
        try:
            tmp.write_text(json.dumps({**saved, "key": key}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    def summary(self, lines: list) -> dict:
        """`{"state": "none"|"working"|"ready"|"failed", ...}` for the lines of the news: nothing with `news_shown`
        lines or fewer or with no key; else the kept sentences, or the one background call started when none runs."""
        if len(lines) <= talknext.SECTION["news_shown"] or not assistant.connected():
            return {"state": "none"}
        facts = talknext.news_facts(lines)
        key = talknext.news_cache_key(self.person or "", lines)
        kept = self._news_cached(key)
        if kept is not None:
            try:
                return talknext.shown_news(talknext.validate_news({"sentences": kept.get("sentences")}, facts, lines, kept=True), lines)
            except talknext.TalkNextError:
                pass   # a kept file that no longer passes the checks is asked for again
        with self._lock:
            if self._news_running == key:
                return {"state": "working"}
            failed = self._news_failed.get(key)
            if failed and time.monotonic() - failed[0] < RETRY_AFTER:
                return {"state": "failed", "reason": failed[1]}
            if self._news_running is not None:
                return {"state": "working"}   # one news call at a time
            self._news_running = key
            self._news_failed.pop(key, None)
        threading.Thread(target=self._news_call, args=(key, facts, lines), daemon=True).start()
        return {"state": "working"}

    def _news_call(self, key: str, facts: list, lines: list) -> None:
        try:
            try:
                checked = talknext.validate_news(talknext.ask_news(facts), facts, lines)
                secret = assistant._key()
                if secret and secret in json.dumps(checked):
                    raise talknext.TalkNextError(FAILED)
                self._news_keep(key, checked)
            except talknext.TalkNextError as e:
                with self._lock:
                    self._news_failed[key] = (time.monotonic(), str(e))
            except Exception as e:  # never leave the call "working"; the message may not be safe
                print(f"talk next news failed: {type(e).__name__}", flush=True)
                with self._lock:
                    self._news_failed[key] = (time.monotonic(), FAILED)
        finally:
            with self._lock:
                self._news_running = None

    def news(self, looked_at: str, data=None) -> dict:
        """`{"lines": [{"id", "line", "at", "check"}], "summary": {...} | null, "more": n, "looked_at"}`: the newest
        `news_shown` lines (all of them when there are no more), the summary when there are more, how many more."""
        found = talknext.news(data or self.data, self.person, looked_at, self.project)
        lines, shown = found["lines"], talknext.SECTION["news_shown"]
        reports = [l for l in lines if l.get("report")]   # the part reports come first and are never part of the summary or "and N more"
        lines = [l for l in lines if not l.get("report")]
        more = max(found["total"] - shown, 0)
        out = {"lines": [{k: l[k] for k in ("id", "line", "at", "check", *(("report",) if l.get("report") else ()))} for l in reports + lines[-shown:]],
               "summary": self.summary(lines) if more else None, "more": more, "looked_at": looked_at}
        if "reports_more" in found:
            out["reports_more"] = found["reports_more"]
        return out

    def chat_news(self, looked_at: str, data, skip) -> dict:
        """The news for the docked chat's You, a list and never a summary (no model call, no key spent): `{"lines", "more",
        "more_at", "kept_lines", "looked_at"}` (each line also says `shown`: whether a demo step shows a part it names, for "Open the demo"): the OLDEST `news_lines_max` lines after `looked_at` that are not in `skip`
        (an event at exactly `looked_at` still counts), how many newer ones wait, the time of the newest line shown
        (where "and N more" goes), and each skipped event's line as it reads now."""
        found = talknext.news(data, self.person, looked_at, self.project, skip)
        lines = found["lines"]
        others = [l for l in lines if not l.get("report")]   # "and N more" and its time are about the other lines only
        out = {"lines": [{**{k: l[k] for k in ("id", "line", "at", "check")}, "shown": bool(l.get("shown")), **({"report": l["report"]} if l.get("report") else {})} for l in lines],
               "more": max(found["total"] - len(others), 0),
               "more_at": others[-1]["at"] if others and found["total"] > len(others) else "", "kept_lines": found.get("again", {}),
               "looked_at": looked_at}
        if "reports_more" in found:
            out["reports_more"] = found["reports_more"]
        return out

    def report(self, report_id: str) -> tuple[int, dict]:
        """`GET /api/reports/<id>` (switch `part_reports`): one part report in full, `{"ok", "id", "at", "end", "by", "title",
        "part", "branch", "commit", "tests", "text", "note", "helper", "line"}`; 404 with one plain line when there is none."""
        from . import partreport
        try:
            found = partreport.get(self.data, report_id)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        if found is None:
            raise WriteError(404, NO_REPORT)
        return 200, {"ok": True, **{k: found[k] for k in ("id", "at", "end", "by", "title", "part", "branch", "commit", "tests", "text", "note")},
                     "helper": found.get("helper") or "", "line": partreport.line(found)}

    # ---- the routes ---------------------------------------------------------------------------

    def get(self) -> tuple[int, dict]:
        """`GET /api/talk/next`: `{"ok", "item", "more", "happened", "for", "suggestion", "news"}`."""
        state = talknext.read_state(self.root, self.person)
        try:
            found = talknext.next_thing(self.data, self.person, state)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        item, question = found["item"], found["question"]
        if self.person is not None and item is not None and item["key"] not in state["shown"]:
            state["shown"][item["key"]] = _now()
            try:
                talknext.write_state(self.root, self.person, state)
            except OSError:
                pass   # what was shown is only a note for later; the read still answers
        return 200, {"ok": True, "item": item, "more": found["more"], "happened": found["happened"],
                     "for": found["for"], "suggestion": self.suggestion(question), "news": self.news(state["looked_at"])}

    def seen(self, body: dict) -> tuple[int, dict]:
        """`POST /api/talk/next/seen {}`: this person has looked: `looked_at` is now, so the news starts again from
        here. Answers 200 with the same answer as the read."""
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it marks nothing as seen for nobody")
        if body:
            raise WriteError(400, f"unknown field {sorted(body)[0]!r}; this takes no fields")
        state = talknext.read_state(self.root, self.person)
        state["looked_at"] = _now()
        try:
            talknext.write_state(self.root, self.person, state)
        except OSError as e:
            raise WriteError(500, f"what you saw could not be kept ({e.strerror or e})") from None
        return self.get()

    def dismiss(self, body: dict) -> tuple[int, dict]:
        """`POST /api/talk/next/dismiss {"item": id}`: this person is not shown that item again (a question stays
        dismissed when new notes land). Answers 200 with the same answer as the read."""
        if self.person is None:
            raise WriteError(503, "this page server was started without --person, so it dismisses for nobody")
        unknown = sorted(set(body) - {"item"})
        if unknown:
            raise WriteError(400, f"unknown field {unknown[0]!r}; the field is item")
        item = body.get("item")
        if not isinstance(item, str) or not item or len(item) > talknext.KEY_MAX:
            raise WriteError(400, "give item, as an item's id")
        state = talknext.read_state(self.root, self.person)
        try:
            found = talknext.next_thing(self.data, self.person, state)
        except PageDataError as e:
            raise WriteError(503, f"the read-only server could not answer: {e}") from None
        key = next((i["key"] for i in found["items"] if i["id"] == item), None)
        if key is None:
            raise WriteError(404, "that item is not waiting (it was answered or left already)")
        state["dismissed"][key] = _now()
        try:
            talknext.write_state(self.root, self.person, state)
        except OSError as e:
            raise WriteError(500, f"the dismissal could not be kept ({e.strerror or e})") from None
        return self.get()
