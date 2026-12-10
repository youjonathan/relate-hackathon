"""History: where copies are kept, with when and where each was copied.

A Relate directory store on the laptop (default folder `~/.clipboard-store`). Items: Copy (id, text, copied_at) and
Device (id and name: phone or laptop). Links: COPIED_ON (a copy to the device it came from) and PINNED (a pinned copy
to the laptop, where pins are kept; `at` is when it was pinned). Two saved queries, TODAY and FROM_LAPTOP.
Every statement is parameterized.

Only text and links are saved: empty text, text that is not text, and one-time codes are skipped. Copies clear after
8 hours unless pinned. A Relate connection belongs to the thread that opened it, and the laptop companion is
threaded, so every statement runs on one worker thread owned by the History.
"""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import uuid4

import relate

import pins

DEFAULT_DIR = os.path.join("~", ".clipboard-store")
KEEP = timedelta(hours=8)
DEVICES = ("phone", "laptop")
MAX_TEXT = 100_000

# the two saved queries (parameters: $start for today's start, as an ISO time)
TODAY = ("MATCH (c:Copy)-[:COPIED_ON]->(d:Device) WHERE c.copied_at >= $start "
         "RETURN c.id AS id ORDER BY c.copied_at DESC, c.seq DESC")
FROM_LAPTOP = ("MATCH (c:Copy)-[:COPIED_ON]->(d:Device {id: 'laptop'}) "
               "RETURN c.id AS id ORDER BY c.copied_at DESC, c.seq DESC")

_COPY = ("MATCH (c:Copy)-[:COPIED_ON]->(d:Device) "
         "OPTIONAL MATCH (c)-[p:PINNED]->(:Device) "
         "RETURN c.id AS id, c.text AS text, c.copied_at AS copied_at, c.seq AS seq, "
         "d.id AS device, p.at AS pinned_at")

# One rule, the same in src/copies.ts: a lone 4 to 8 digit string, or a short text (120 characters at most) that has one of
# the words code, otp, passcode, pin, verification and a 4 to 8 digit number, in any order ("G-482913 is your Google
# verification code"). A zip, postal, area or country code is not a one-time code.
_LONE_CODE = re.compile(r"\d{4,8}", re.ASCII)
_PLACE_CODE = re.compile(r"\b(zip|postal|area|country)\s+code\b", re.ASCII | re.IGNORECASE)
_CODE_WORD = re.compile(r"\b(code|otp|passcode|pin|verification)\b", re.ASCII | re.IGNORECASE)
_CODE_NUMBER = re.compile(r"\b\d{4,8}\b", re.ASCII)
MAX_CODE_TEXT = 120


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def is_one_time_code(text: str) -> bool:
    t = text.strip()
    if _LONE_CODE.fullmatch(t):
        return True
    if len(t) > MAX_CODE_TEXT:
        return False
    words = _PLACE_CODE.sub(" ", t)
    return bool(_CODE_WORD.search(words) and _CODE_NUMBER.search(words))


def skip_reason(text) -> str | None:
    """Why this text is not saved, or None when it is: "not text", "empty" or "one-time code"."""
    if not isinstance(text, str) or "\x00" in text or len(text) > MAX_TEXT:
        return "not text"
    if not text.strip():
        return "empty"
    if is_one_time_code(text):
        return "one-time code"
    return None


class History:
    def __init__(self, path: str | os.PathLike | None = None, now=utc_now):
        """`now` gives the current time as an aware datetime; tests pass their own clock."""
        self.path = os.path.expanduser(str(path or DEFAULT_DIR))
        self.now = now
        os.makedirs(self.path, exist_ok=True)
        self._lock = Lock()
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history")
        self._conn = self._worker.submit(relate.connect, self.path).result()
        self._seq = self._call(self._setup)

    def _call(self, fn, *args):
        return self._worker.submit(fn, *args).result()

    def _run(self, query: str, params: dict | None = None) -> list:
        return self._conn.execute(query, params or {}).fetchall()

    def _setup(self) -> int:
        for kind in ("Copy", "Device"):
            self._run(f"CREATE INDEX item_id_{kind} IF NOT EXISTS FOR (n:{kind}) ON (n.id)")
        for name in DEVICES:
            if not self._run("MATCH (d:Device {id: $id}) RETURN d.id AS id", {"id": name}):
                self._run("CREATE (d:Device {id: $id, name: $id})", {"id": name})
        return max([int(r["seq"] or 0) for r in self._run(_COPY)], default=0)

    def close(self) -> None:
        try:
            self._call(self._conn.close)
        finally:
            self._worker.shutdown()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- writing --------------------------------------------------------

    def add(self, text, device: str = "laptop") -> dict:
        """Save a copy (trimmed). Gives `{"copy": record}`, or `{"skipped": reason}`. Text that is already kept moves
        up as the newest copy, with its pin, instead of making a second one."""
        if device not in DEVICES:
            raise ValueError(f"device must be one of {DEVICES}")
        reason = skip_reason(text)
        if reason:
            return {"skipped": reason}
        text = text.strip()
        self.clear_old()
        with self._lock:
            self._seq += 1
            seq = self._seq
        stamp = iso(self.now())
        copy_id = self._call(self._add, "c-" + uuid4().hex[:10], text, stamp, seq, device)
        return {"copy": self.get(copy_id)}

    def _add(self, copy_id, text, stamp, seq, device) -> str:
        for r in self._run(_COPY):
            if r["text"] == text:  # the same text again: it moves up, its pin stays
                copy_id = r["id"]
                self._run("MATCH (c:Copy {id: $id}) SET c.copied_at = $at, c.seq = $seq",
                          {"id": copy_id, "at": stamp, "seq": seq})
                self._run("MATCH (c:Copy {id: $id})-[l:COPIED_ON]->(:Device) DELETE l", {"id": copy_id})
                break
        else:
            self._run("CREATE (c:Copy {id: $id, text: $text, copied_at: $at, seq: $seq})",
                      {"id": copy_id, "text": text, "at": stamp, "seq": seq})
        self._run("MATCH (c:Copy {id: $id}), (d:Device {id: $d}) CREATE (c)-[:COPIED_ON]->(d)",
                  {"id": copy_id, "d": device})
        return copy_id

    def set_pinned(self, copy_id: str, pinned: bool) -> dict:
        """Pin or unpin a copy (use `pins.pin` and `pins.unpin`). Raises KeyError for a copy that is not there."""
        self.clear_old()
        stamp = iso(self.now())
        self._call(self._set_pinned, copy_id, pinned, stamp)
        record = self.get(copy_id)
        if record is None:  # cleared between the pin and now
            raise KeyError(copy_id)
        return record

    def _set_pinned(self, copy_id, pinned, stamp) -> None:
        """The exist-check and the pin are one step on the worker thread, so nothing clears the copy between them."""
        if not self._run("MATCH (c:Copy {id: $id}) RETURN c.id AS id", {"id": copy_id}):
            raise KeyError(copy_id)
        self._run("MATCH (c:Copy {id: $id})-[p:PINNED]->(:Device) DELETE p", {"id": copy_id})
        if pinned:
            self._run("MATCH (c:Copy {id: $id}), (d:Device {id: 'laptop'}) CREATE (c)-[:PINNED {at: $at}]->(d)",
                      {"id": copy_id, "at": stamp})

    def clear_old(self) -> int:
        """Clear the unpinned copies that are 8 hours old or more. Gives how many went."""
        cutoff = iso(self.now() - KEEP)
        return self._call(self._clear_old, cutoff)

    def _clear_old(self, cutoff) -> int:
        ids = [r["id"] for r in self._run(_COPY)
               if r["pinned_at"] is None and (r["copied_at"] or "") <= cutoff]
        for copy_id in ids:
            self._run("MATCH (c:Copy {id: $id})-[l]->() DELETE l", {"id": copy_id})
            self._run("MATCH (c:Copy {id: $id}) DELETE c", {"id": copy_id})
        return len(ids)

    # ---- reading --------------------------------------------------------

    def _records(self, ids: list[str] | None = None) -> list[dict]:
        rows = self._call(self._run, _COPY)
        out = []
        for r in rows:
            if ids is not None and r["id"] not in ids:
                continue
            rec = dict(r)
            rec["pinned"] = rec["pinned_at"] is not None
            out.append(rec)
        return out

    def get(self, copy_id: str) -> dict | None:
        for rec in self._records([copy_id]):
            return pins.public(rec)
        return None

    def copies(self) -> list[dict]:
        """Every kept copy, pinned first (newest pin first), then newest first, as public records."""
        self.clear_old()
        return [pins.public(r) for r in pins.order(self._records())]

    def full_copies(self) -> list[dict]:
        """Like `copies` but with `pinned_at` and `seq` still on."""
        self.clear_old()
        return pins.order(self._records())

    def _ids(self, query: str, params: dict | None = None) -> list[str]:
        return [r["id"] for r in self._call(self._run, query, params)]

    def today(self) -> list[dict]:
        """The saved query for today's copies (today is the UTC day), newest first."""
        self.clear_old()
        now = self.now().astimezone(timezone.utc)
        start = iso(now.replace(hour=0, minute=0, second=0, microsecond=0))
        return self._by_ids(self._ids(TODAY, {"start": start}))

    def from_laptop(self) -> list[dict]:
        """The saved query for copies from the laptop, newest first."""
        self.clear_old()
        return self._by_ids(self._ids(FROM_LAPTOP))

    def _by_ids(self, ids: list[str]) -> list[dict]:
        by_id = {r["id"]: pins.public(r) for r in self._records(ids)}
        return [by_id[i] for i in ids if i in by_id]
