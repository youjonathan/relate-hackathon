"""Saved sessions: save live copies, play them back into a fresh copy, reset a play folder
(see docs/replay.md).

    python -m gatekeeper.session save COPY_DIR... --to FOLDER [--name NAME] [--clap LAPTOP=CAMERA]
    python -m gatekeeper.session play FOLDER --into ROOT [--copy NAME] [--pace SPEC]
    python -m gatekeeper.session reset FOLDER --into ROOT

A saved session holds records, signed slips, the owner's public key, the kinds file and
`session.toml`. It never holds a private key: nothing in it can sign. Play hands every saved
record to `Gatekeeper.receive`, so every signature and slip is checked as on any arrival.
"""

import argparse
import json
import math
import os
import re
import shutil
import sys
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from . import keys, pictures, productdrawing, records as records_mod
from . import oscompat
from .records import is_upgrade
from .copy import COPY_NAME, Copy, CopyError, init_copy, install_slip
from .gatekeeper import ArrivalOutcome, Gatekeeper, GatekeeperError
from .slips import SlipError

SESSION_FILE = "session.toml"
MARKER = ".relate-session-root"
_AT = "%Y-%m-%dT%H:%M:%SZ"
_SESSION_KEYS = {"name", "copies", "note", "clock"}
_MAX_NAME = 80
_MAX_LINE = records_mod.MAX_RECORD_LINE
_REPLAY_SUFFIX = "-replay"


class SessionError(Exception):
    """A saved session or play folder that cannot be used; the message says why."""


# ---- times and pace --------------------------------------------------------------

def _record_time(at: str) -> datetime:
    return datetime.strptime(at, _AT)


def _clock_time(text: str) -> tuple[datetime | None, str]:
    """A time given by hand: `YYYY-MM-DDTHH:MM:SS` (a trailing Z is allowed) gives a date and
    a time; `HH:MM` or `HH:MM:SS` gives a time of day. Returns (datetime or None, form)."""
    text = text.strip()
    for form, pattern in (("date", r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ?"), ("day", r"\d\d:\d\d(:\d\d)?")):
        if re.fullmatch(pattern, text):
            try:
                if form == "date":
                    return datetime.strptime(text.rstrip("Z"), "%Y-%m-%dT%H:%M:%S"), form
                parts = [int(p) for p in text.split(":")] + [0]
                return datetime(2000, 1, 1, parts[0], parts[1], parts[2]), form
            except ValueError:
                break
    raise SessionError(f"{text!r} is not a time: use HH:MM:SS or 2026-11-28T11:02:00Z")


@dataclass(frozen=True)
class Pace:
    """Stretches of speed: `((until, speed), ...)`; `until` is a datetime, a time of day
    (read on the date it is used against) or None for the last stretch. A speed of
    `math.inf` is instant."""
    stretches: tuple

    def _bounds(self, day: datetime) -> list[tuple[datetime | None, float]]:
        out = []
        for until, speed in self.stretches:
            if until is not None and until.year == 2000:
                until = datetime.combine(day.date(), until.time())
            out.append((until, speed))
        return out

    def check(self, first: datetime, last: datetime) -> None:
        """Refuse an `until` outside the session's first-to-last record times (all UTC)."""
        for until, _ in self._bounds(first):
            if until is not None and not first <= until <= last:
                raise SessionError(
                    f"the pace has an `until` at {until.strftime('%Y-%m-%d %H:%M:%S')}Z, outside "
                    f"the session, which runs from {first.strftime('%Y-%m-%d %H:%M:%S')}Z to "
                    f"{last.strftime('%Y-%m-%d %H:%M:%S')}Z (every time is UTC, as play prints "
                    "them; a full date and time like 2026-11-28T11:01:30Z also works)")

    def wall(self, a: datetime, b: datetime) -> float:
        """Seconds of real time the session time from `a` to `b` takes at this pace."""
        if b <= a:
            return 0.0
        total, low = 0.0, a
        for until, speed in self._bounds(a):
            high = b if until is None else min(until, b)
            if high > low:
                total += 0.0 if speed == math.inf else (high - low).total_seconds() / speed
                low = high
            if low >= b:
                break
        return total


INSTANT = Pace(((None, math.inf),))


def _speed(text: str) -> float:
    text = text.strip().lower()
    if text == "instant":
        return math.inf
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*x?", text)
    if not m or not 0 < float(m.group(1)) <= 1_000_000:
        raise SessionError(f"{text!r} is not a speed: use instant, 20 or 20x")
    return float(m.group(1))


def parse_pace(spec: str) -> Pace:
    """`instant`, a number (`20` or `20x`) or stretches like
    `20x until 11:01:30, 1x until 11:03:00, 20x`; the last stretch has no `until`."""
    if not isinstance(spec, str) or not spec.strip():
        raise SessionError("a pace is instant, a number like 20, or stretches like "
                           "\"20x until 11:01:30, 1x\"")
    parts = [p.strip() for p in spec.split(",")]
    stretches = []
    previous = None
    for i, part in enumerate(parts):
        m = re.fullmatch(r"(\S+)\s+until\s+(\S+)", part, re.IGNORECASE)
        if m:
            until = _clock_time(m.group(2))[0]
            if previous is not None and _comparable(previous, until) and until <= previous:
                raise SessionError("the times in a pace must run forward")
            stretches.append((until, _speed(m.group(1))))
            previous = until
        elif i == len(parts) - 1:
            stretches.append((None, _speed(part)))
        else:
            raise SessionError(f"{part!r} needs `until TIME`; only the last stretch has none")
    if stretches[-1][0] is not None:
        raise SessionError("the last stretch of a pace has no `until` (for example \"20x until "
                           "11:01:30, 1x\")")
    return Pace(tuple(stretches))


def _comparable(a: datetime, b: datetime) -> bool:
    return (a.year == 2000) == (b.year == 2000)


# ---- the saved session -------------------------------------------------------------

@dataclass(frozen=True)
class Session:
    root: Path
    name: str
    copies: tuple[str, ...]
    note: str | None = None
    clap: tuple[str, str] | None = None  # (laptop time, camera time), as written

    @property
    def records_dir(self) -> Path:
        return self.root / "records"

    @property
    def slips_dir(self) -> Path:
        return self.root / "slips"

    @property
    def owner_pub(self) -> Path:
        return self.root / "owner.pub"

    @property
    def kinds_path(self) -> Path:
        return self.root / "kinds.toml"

    def camera_offset(self) -> timedelta | None:
        """Camera time minus laptop time, from the clock line; None if there is none."""
        if self.clap is None:
            return None
        (laptop, _), (camera, _) = _clock_time(self.clap[0]), _clock_time(self.clap[1])
        return camera - laptop


def _toml_str(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _check_name(name) -> str:
    if (not isinstance(name, str) or not name.strip() or len(name) > _MAX_NAME
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise SessionError(f"a session name is some text of at most {_MAX_NAME} characters on "
                           "one line")
    return name


def _check_clap(clap) -> tuple[str, str] | None:
    if clap is None:
        return None
    if isinstance(clap, str):
        if "=" not in clap:
            raise SessionError("--clap is LAPTOP_TIME=CAMERA_TIME, for example "
                               "11:02:00=14:31:05")
        clap = tuple(clap.split("=", 1))
    try:
        laptop, camera = (str(x).strip() for x in clap)
    except ValueError:
        raise SessionError("the clock line is a laptop time and a camera time") from None
    (_, f1), (_, f2) = _clock_time(laptop), _clock_time(camera)
    if f1 != f2:
        raise SessionError("write both times the same way: both HH:MM:SS, or both with a date")
    return laptop, camera


def load_session(folder) -> Session:
    root = Path(folder)
    try:
        data = tomllib.loads((root / SESSION_FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise SessionError(f"{root} is not a saved session (no readable {SESSION_FILE})") from None
    if not data.keys() <= _SESSION_KEYS or not {"name", "copies"} <= data.keys():
        raise SessionError(f"{root}/{SESSION_FILE} must hold name, copies and, if wanted, note "
                           "and a [clock] table")
    name = _check_name(data["name"])
    copies = data["copies"]
    if (not isinstance(copies, list) or not copies or len(set(copies)) != len(copies)
            or not all(isinstance(c, str) and COPY_NAME.fullmatch(c) for c in copies)):
        raise SessionError(f"{root}/{SESSION_FILE}: copies is a list of different copy names")
    note = data.get("note")
    if note is not None and not isinstance(note, str):
        raise SessionError(f"{root}/{SESSION_FILE}: note is text")
    clap = None
    if "clock" in data:
        clock = data["clock"]
        if not isinstance(clock, dict) or clock.keys() != {"laptop", "camera"}:
            raise SessionError(f"{root}/{SESSION_FILE}: [clock] holds laptop and camera")
        clap = _check_clap((clock["laptop"], clock["camera"]))
    session = Session(root, name, tuple(copies), note, clap)
    needed = [session.owner_pub, session.kinds_path, session.slips_dir, session.records_dir]
    needed += [session.records_dir / f"{c}.jsonl" for c in copies]
    for path in needed:
        if not path.exists():
            raise SessionError(f"{root} is missing {path.relative_to(root)}")
    return session


# ---- save ---------------------------------------------------------------------------

def _own_records(copy: Copy) -> list[dict]:
    """A copy's own records, read from its change log without opening a gatekeeper."""
    found = []
    try:
        lines = copy.changes_path.read_bytes().split(b"\n")   # "\n" only, as every log reader does
    except OSError:
        raise SessionError(f"cannot read {copy.changes_path}") from None
    if lines and not lines[-1]:
        lines.pop()   # the log ends with a newline
    for number, line in enumerate(lines, 1):
        try:
            entry = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise SessionError(f"line {number} of {copy.changes_path} is not readable") from None
        if isinstance(entry, dict) and entry.get("kind") == "own":
            try:
                found.append(records_mod.parse_record(entry.get("record")))
            except records_mod.RecordError as e:
                raise SessionError(f"line {number} of {copy.changes_path}: {e}") from None
    return found


def save(copy_dirs, to, *, name: str | None = None, clap=None, note: str | None = None) -> Path:
    """Save a session from live copy folders (read only: nothing is written to a copy).
    Refuses if the target folder holds anything."""
    dirs = [Path(d) for d in copy_dirs]
    if not dirs:
        raise SessionError("name at least one copy folder")
    target = Path(to)
    name = _check_name(name if name is not None else target.name)
    clap = _check_clap(clap)
    if note is not None and (not isinstance(note, str) or "\n" in note):
        raise SessionError("a note is some text on one line")
    try:
        opened = [Copy.open(d) for d in dirs]
    except CopyError as e:
        raise SessionError(str(e)) from None
    names = [c.name for c in opened]
    if len(set(names)) != len(names):
        raise SessionError("two of the copy folders have the same copy name")
    owner = {c.root / "owner.pub": (c.root / "owner.pub").read_bytes() for c in opened}
    if len(set(owner.values())) != 1:
        raise SessionError("the copies do not share one owner key")
    kinds = set()
    for c in opened:
        if not c.kinds_path.exists():
            raise SessionError(f"{c.root} has no kinds.toml")
        kinds.add(c.kinds_path.read_bytes())
    if len(kinds) != 1:
        raise SessionError("the copies do not share one kinds file")
    for c in opened:
        if target.resolve() == c.root.resolve() or c.root.resolve() in target.resolve().parents:
            raise SessionError("the saved session cannot go inside a copy folder")
    slip_files: dict[str, bytes] = {}
    for c in opened:
        if not c.slips_dir.is_dir():
            continue
        for path in sorted(c.slips_dir.iterdir()):
            if path.is_file() and (path.name.endswith(".toml") or path.name.endswith(".toml.sig")):
                data = path.read_bytes()
                if slip_files.setdefault(path.name, data) != data:
                    raise SessionError(f"two copies hold different slips named {path.name}")
    drawing_files: dict[str, bytes] = {}   # a drawn tree's file is named by its hash, so copies never disagree
    for c in opened:
        folder = productdrawing.drawings_dir(c.root)
        for file_name in (sorted(p.name for p in folder.iterdir()) if folder.is_dir() and not folder.is_symlink() else ()):
            got = productdrawing.read_file(c.root, file_name)
            if got is not None:
                drawing_files[file_name] = got[0]
    per_copy = {c.name: _own_records(c) for c in opened}
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise SessionError(f"{target} already exists and holds something; saving never "
                           "overwrites")
    (target / "records").mkdir(parents=True, exist_ok=True)
    (target / "slips").mkdir(exist_ok=True)
    for copy_name, recs in per_copy.items():
        text = "".join(records_mod.canonical(r).decode("utf-8") + "\n" for r in recs)
        (target / "records" / f"{copy_name}.jsonl").write_text(text, encoding="utf-8", newline="")
    for fname, data in slip_files.items():
        (target / "slips" / fname).write_bytes(data)
    if drawing_files:
        (target / productdrawing.DIR_NAME).mkdir()
        for fname, data in drawing_files.items():
            (target / productdrawing.DIR_NAME / fname).write_bytes(data)
    (target / "owner.pub").write_bytes(next(iter(owner.values())))
    (target / "kinds.toml").write_bytes(next(iter(kinds)))
    lines = [f"name = {_toml_str(name)}",
             "copies = [" + ", ".join(_toml_str(n) for n in names) + "]"]
    if note is not None:
        lines.append(f"note = {_toml_str(note)}")
    if clap is not None:
        lines += ["", "[clock]", f"laptop = {_toml_str(clap[0])}", f"camera = {_toml_str(clap[1])}"]
    (target / SESSION_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return target


# ---- a fresh copy and the play folder -----------------------------------------------

def replay_name(copy: str) -> str:
    return copy + _REPLAY_SUFFIX


def _make_copy(session: Session, dest: Path, copy: str) -> Path:
    """A fresh copy folder named `<copy>-replay`: the session's owner key, kinds and slips,
    no records and no keys. A slip that names a kind only a later kinds upgrade adds cannot be
    installed yet; `play` installs it once the upgrade record has arrived (`_install_late_slips`)."""
    try:
        init_copy(dest, replay_name(copy), session.owner_pub, session.kinds_path)
        fresh = Copy.open(dest)
        paths = sorted(p for p in session.slips_dir.iterdir() if p.name.endswith(".toml"))
        for path in paths:
            sig = path.with_name(path.name + ".sig")
            if not sig.is_file():
                raise SessionError(f"slip {path.name} has no signature file")
            data, sig_text = path.read_bytes(), sig.read_text(encoding="utf-8")
            if not keys.verify(fresh.owner_public_key, data, sig_text.strip()):
                raise SlipError("slip signature does not verify against the owner's key")
            try:
                install_slip(fresh, data, sig_text)
            except SlipError:
                # signed, but it names a kind or link that only a later kinds upgrade adds:
                # `play` tries it again after each upgrade, and says if none helps
                continue
        saved = session.root / productdrawing.DIR_NAME   # drawn trees saved with the session, each checked as on arrival
        for path in sorted(saved.iterdir()) if saved.is_dir() else ():
            got = productdrawing.read_file(session.root, path.name)
            if got is not None:
                productdrawing.drawings_dir(dest).mkdir(exist_ok=True)
                pictures.write_new(productdrawing.drawings_dir(dest) / path.name, got[0])
    except (CopyError, SlipError) as e:
        raise SessionError(f"cannot make the fresh copy {copy}: {e}") from None
    return dest


def _late_slips(session: Session, dest: Path) -> list[Path]:
    """The session's slips that the copy at `dest` does not hold yet (made against kinds that a
    kinds upgrade in the records puts in force)."""
    return sorted(p for p in session.slips_dir.iterdir()
                  if p.name.endswith(".toml") and not (dest / "slips" / p.name).exists())


def _install_late_slips(late: list[Path], dest: Path, gk) -> None:
    """After a kinds upgrade arrived: install each late slip that parses against the kinds now in
    force (the rest stay late) and let the gatekeeper read the slips again."""
    fresh = Copy.open(dest)
    for path in list(late):
        try:
            install_slip(fresh, path.read_bytes(),
                         path.with_name(path.name + ".sig").read_text(encoding="utf-8"))
        except (SlipError, OSError):
            continue
        late.remove(path)
    gk.reload_slips()


def _write_marker(root: Path, session: Session, copies: list[str]) -> None:
    (root / MARKER).write_text(json.dumps(
        {"made_by": "gatekeeper.session", "session": session.name, "copies": copies},
        sort_keys=True) + "\n", encoding="utf-8")


def _read_marker(root: Path) -> dict | None:
    try:
        data = json.loads((root / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    ok = (isinstance(data, dict) and data.get("made_by") == "gatekeeper.session"
          and isinstance(data.get("session"), str) and isinstance(data.get("copies"), list)
          and all(isinstance(c, str) for c in data["copies"]))
    return data if ok else None


def _prepare_root(root: Path, session: Session, copy: str) -> list[str]:
    """Make or check the play folder; the list of copies it will hold, this one included."""
    if root.is_symlink():
        raise SessionError(f"{root} is a link; use the folder itself")
    if root.exists():
        if not root.is_dir():
            raise SessionError(f"{root} is not a folder")
        marker = _read_marker(root)
        if marker is None and any(root.iterdir()):
            raise SessionError(f"{root} holds something this program did not make; use an "
                               "empty or new folder")
        if marker is not None and marker["session"] != session.name:
            raise SessionError(f"{root} was made for the session {marker['session']!r}")
        held = marker["copies"] if marker else []
    else:
        root.mkdir(parents=True)
        held = []
    dest = root / copy
    if copy in held and _is_fresh(dest, copy):
        return held  # made by `reset` and still without records: play fills it
    if copy in held or dest.exists():
        raise SessionError(f"{dest} already holds a played copy; `reset` puts the folder "
                           "back to its starting point")
    return held + [copy]


def _is_fresh(dest: Path, copy: str) -> bool:
    """A copy folder this program made that holds no records, refusals or graph yet."""
    try:
        return (Copy.open(dest).name == replay_name(copy)
                and (dest / "changes.jsonl").stat().st_size == 0
                and (dest / "refusals.jsonl").stat().st_size == 0
                and not any((dest / "graph").iterdir()))
    except (CopyError, OSError):
        return False


# ---- play ---------------------------------------------------------------------------

@dataclass
class Summary:
    total: int = 0
    counts: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)  # (when, copy, what, headline) for refused or stopped
    path: Path | None = None
    copy_name: str = ""

    def count(self, word: str) -> int:
        return self.counts.get(word, 0)

    @property
    def ok(self) -> bool:
        return (not self.count("refused") and not self.count("stopped")
                and not self.count("waiting"))

    def lines(self) -> list[str]:
        accepted, refused, stopped = self.count("received"), self.count("refused"), self.count("stopped")
        other = {k: v for k, v in self.counts.items() if k not in ("received", "refused", "stopped")}
        head = (f"Played {self.total} of {self.total} saved records into {self.copy_name}: "
                f"{accepted} accepted, {refused} refused, {stopped} stopped")
        if other:
            head += ", " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(other.items()))
        out = [head + "."]
        for when, copy, what, why in self.problems[:5]:
            out.append(f"  {when} {copy}: {what} was not taken: {why}")
        if len(self.problems) > 5:
            out.append(f"  and {len(self.problems) - 5} more that were not taken")
        if not self.ok:
            out.append("Not every record was taken: the records named above were refused or "
                       "stopped, as on any arrival.")
        return out


def _short(text, n: int = 40) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


_LINE_NAMES: dict[str, str] = {}  # scoring line id -> its name, from the events described so far


def describe(record) -> str:
    """What a record does, as one short plain phrase: a person's display name and their words,
    never an id."""
    from .hooks import person_name
    if not isinstance(record, dict) or not isinstance(record.get("action"), dict):
        return "a record"
    act = record["action"]
    kind = act.get("action")
    if kind == "change_of_mind":
        from . import changes
        try:
            st = changes.parse_statement(act.get("statement"))
            return f'{person_name(st.person)} changes the plan: "{_short(st.sentence, 60)}"'
        except Exception:
            return "a change"
    if kind == "person_statement":
        from . import demo
        try:
            st = demo.parse_statement(act.get("statement"))
        except Exception:
            return "a person's statement"
        who = person_name(st.person)
        if isinstance(st, demo.DemoRun):
            return f"{who} ran a demo step: it worked"
        if st.what in ("rights", "ask answer"):
            from . import rights
            return rights.describe(st)
        if st.what == "event":
            for entry in st.lines:
                _LINE_NAMES[entry.id] = entry.name
            return (f'{who} confirms the event "{_short(st.name, 60)}" '
                    f"({len(st.lines)} scoring lines, {len(st.items)} required items)")
        if st.what == "judgment":
            line = _LINE_NAMES.get(st.line)
            return (f"{who} answers a scoring line: {_short(line, 60)} ({st.answer})" if line
                    else f"{who} answers a scoring line ({st.answer})")
        if st.what == "overturn":
            return f'{who} overturns an earlier decision: "{_short(st.words, 60)}"'
        if st.what == "end-listing":
            return f"{who} ends the listing of a helper with no hooks"
        if st.what == "list-helper":
            return f'{who} lists {st.name}, a helper with no hooks: "{_short(st.title, 60)}"'
        if st.what == "answers":
            return f"{who} marks what answers each scoring line ({len(st.marks)} marks)"
        return f"{who} confirms the demo steps ({len(st.steps)} steps)"
    if kind == "upgrade_kinds":
        return "the owner puts newer kinds in force"
    if kind in ("add_item", "add_if_absent"):
        fields = act.get("fields") if isinstance(act.get("fields"), dict) else {}
        name = next((fields[k] for k in ("name", "title", "path") if isinstance(fields.get(k), str)), None)
        return f'add {act.get("kind")}' + (f' "{_short(name)}"' if name else "")
    if kind == "add_link":
        return f'link {act.get("link")}'
    return str(kind or "a record").replace("_", " ")


def _read_copy_file(path: Path, origin: str):
    """Yield (parsed record, or None, unreadable-reason) for each line of a saved file."""
    try:
        data = path.read_bytes()
    except OSError:
        yield None, "the file could not be read"
        return
    pieces = data.split(b"\n")
    if pieces and pieces[-1] == b"":
        pieces.pop()
    for number, raw in enumerate(pieces, 1):
        if len(raw) > _MAX_LINE:
            yield None, f"line {number} is longer than 1 MB"
            continue
        try:
            yield json.loads(raw.decode("utf-8")), None
        except (ValueError, UnicodeDecodeError, RecursionError):
            yield None, f"line {number} is not readable JSON"


def _ordered(session: Session) -> list[tuple[datetime, int, int, object, str]]:
    """Every saved line from every copy as (time, copy position, line position, item, copy),
    in the order of the records' own signed times. A line that cannot be read keeps the time
    of the line before it."""
    items = []
    for ci, copy in enumerate(session.copies):
        last = datetime.min
        for li, (rec, bad) in enumerate(_read_copy_file(session.records_dir / f"{copy}.jsonl", copy)):
            if rec is not None and isinstance(rec, dict) and isinstance(rec.get("at"), str):
                try:
                    last = _record_time(rec["at"])
                except ValueError:
                    pass
            items.append((last, ci, li, rec if bad is None else bad, copy))
    items.sort(key=lambda t: t[:3])
    return items


def _verdict(outcome: str) -> str:
    return "accepted" if outcome == "received" else outcome.replace("_", " ")


def play(folder, root, *, copy: str | None = None, pace="instant", out=None,
         sleep=time.sleep, clock=time.monotonic) -> Summary:
    """Make a fresh copy at `root/<copy>` and feed it every saved record in the order of the
    records' own times, at `pace`. Prints one line per record through `out` (if given)."""
    session = load_session(folder)
    copy = copy if copy is not None else session.copies[0]
    if copy not in session.copies:
        raise SessionError(f"{copy!r} is not a copy of this session ({', '.join(session.copies)})")
    pace = pace if isinstance(pace, Pace) else parse_pace(pace)
    root = Path(root)
    items = _ordered(session)
    if items:
        pace.check(items[0][0], items[-1][0])
    held = _prepare_root(root, session, copy)
    dest = root / copy
    if not (dest / "copy.toml").exists():
        _make_copy(session, dest, copy)
    _write_marker(root, session, held)
    summary = Summary(path=dest, copy_name=replay_name(copy))
    offset = session.camera_offset()
    width = max(len(c) for c in session.copies)
    try:
        gk = Gatekeeper.open(dest)
    except GatekeeperError as e:
        raise SessionError(str(e)) from None
    late = _late_slips(session, dest)  # slips for kinds a later upgrade record adds
    started, first = clock(), items[0][0] if items else None
    pending: list = []  # (stamp, origin, what, item) for records still waiting, in play order

    def stamp_of(when):
        stamp = when.strftime("%H:%M:%S") if when != datetime.min else "--:--:--"
        if offset is not None and when != datetime.min:
            stamp += f" (camera {(when + offset).strftime('%H:%M:%S')})"
        return stamp

    def settle(stamp, origin, what, res, note=""):
        """A record's final answer (anything but waiting): counted, shown, and a refusal or
        stop is a problem."""
        word = _verdict(res.outcome)
        summary.total += 1
        summary.counts[res.outcome] = summary.count(res.outcome) + 1
        line = f"{stamp}  {origin:<{width}}  {what}  {word}{note}"
        if res.outcome in ("refused", "stopped"):
            line += f": {res.headline}"
            summary.problems.append((stamp, origin, what, res.headline))
        if out is not None:
            out(line)

    def go_round_again():
        """Offer every waiting record again, until a round takes nothing new. A record behind
        a waiting one from the same copy is not offered: it waits behind it."""
        again = True
        while again and pending:
            again, blocked, still = False, set(), []
            for entry in pending:
                stamp, origin, what, item = entry
                if origin in blocked:
                    still.append(entry)
                    continue
                res = gk.receive(item)
                if res.outcome == "waiting":
                    blocked.add(origin)
                    still.append(entry)
                    continue
                again = again or res.outcome not in ("stopped", "skipped")
                if late and res.outcome == "received" and is_upgrade(item):
                    _install_late_slips(late, dest, gk)
                settle(stamp, origin, what, res, " (after waiting)")
            pending[:] = still

    try:
        for when, _, _, item, origin in items:
            wait = pace.wall(first, when) - (clock() - started)
            if wait > 0:
                sleep(wait)
            stamp = stamp_of(when)
            if isinstance(item, dict):
                what = describe(item)
                if item.get("copy") != origin:
                    res = ArrivalOutcome("stopped", origin, None, None, f"wrong copy in {origin}.jsonl",
                                         f"A line in {origin}.jsonl claims to be from another copy.")
                elif any(o == origin for _, o, _, _ in pending):
                    res = ArrivalOutcome("waiting", origin, item.get("seq"), None, "waits behind "
                                         "an earlier record", "A record before it from this copy is waiting.")
                else:
                    res = gk.receive(item)
            else:
                what = "an unreadable line"
                res = ArrivalOutcome("stopped", origin, None, None, "unreadable line",
                                     f"A line in {origin}.jsonl {item}.")
            if res.outcome == "waiting":
                pending.append((stamp, origin, what, item))
                if out is not None:
                    out(f"{stamp}  {origin:<{width}}  {what}  waiting")
                continue
            settle(stamp, origin, what, res)
            if res.outcome not in ("stopped", "skipped"):
                if late and res.outcome == "received" and is_upgrade(item):
                    _install_late_slips(late, dest, gk)
                go_round_again()
        go_round_again()
        if late:
            raise SessionError("the slip " + ", ".join(p.name for p in late) + " cannot be installed: "
                               "it names kinds that no kinds upgrade in the saved records puts in force")
        for stamp, origin, what, _ in pending:  # still waiting at the end: a problem
            summary.total += 1
            summary.counts["waiting"] = summary.count("waiting") + 1
            summary.problems.append((stamp, origin, what, "still waiting for a record that never came"))
            if out is not None:
                out(f"{stamp}  {origin:<{width}}  {what}  still waiting")
    finally:
        gk.close()
    return summary


# ---- reset ---------------------------------------------------------------------------

def _in_use(root: Path) -> str | None:
    """The name of a copy under `root` whose copy lock is held, else None."""
    for lock in sorted(root.glob("*/.gatekeeper.lock")):
        try:
            fd = os.open(lock, os.O_RDONLY)
        except OSError:
            continue
        try:
            oscompat.flock(fd, oscompat.LOCK_EX | oscompat.LOCK_NB)
        except OSError:
            return lock.parent.name
        finally:
            os.close(fd)
    return None


def reset(folder, root) -> Path:
    """Put the play folder back to the session's starting point: fresh copies with the slips
    and no records. Refuses a folder without this program's marker. The old folder is set
    aside next to it (renamed), never deleted; returns where it went."""
    session = load_session(folder)
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise SessionError(f"{root} is not a play folder this program made")
    marker = _read_marker(root)
    if marker is None:
        raise SessionError(f"{root} does not look like a play folder this program made (no "
                           f"{MARKER} file); not touching it")
    if marker["session"] != session.name:
        raise SessionError(f"{root} was made for the session {marker['session']!r}, not "
                           f"{session.name!r}; not touching it")
    copies = marker["copies"] or [session.copies[0]]
    if not set(copies) <= set(session.copies):
        raise SessionError(f"{root} holds copies this session does not have; not touching it")
    busy = _in_use(root)
    if busy:
        raise SessionError(f"the copy {busy} in {root} is in use; stop it first")
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    aside, n = root.with_name(f"{root.name}.before-reset-{stamp}"), 1
    while aside.exists():
        n += 1
        aside = root.with_name(f"{root.name}.before-reset-{stamp}-{n}")
    os.rename(root, aside)
    try:
        root.mkdir()
        for c in copies:
            _make_copy(session, root / c, c)
        _write_marker(root, session, copies)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)  # only the half-made new folder; the old one is safe
        os.rename(aside, root)
        raise
    return aside


# ---- the command ----------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m gatekeeper.session", description=__doc__.split("\n")[0],
        epilog="Every time (in --pace, --clap and the lines play prints) is UTC, as the records "
               "hold it: a laptop on Pacific time 11:00 holds 19:00. A time may be HH:MM:SS or a "
               "full 2026-11-28T11:01:30Z.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("save", help="save a session from live copy folders (read only)")
    s.add_argument("copies", nargs="+", metavar="COPY_DIR")
    s.add_argument("--to", required=True, metavar="FOLDER")
    s.add_argument("--name")
    s.add_argument("--clap", metavar="LAPTOP_TIME=CAMERA_TIME",
                   help="one laptop time (UTC, as the records hold it) and the matching camera time")
    s.add_argument("--note")
    q = sub.add_parser("play", help="play a saved session into a fresh copy")
    q.add_argument("folder")
    q.add_argument("--into", required=True, metavar="ROOT")
    q.add_argument("--copy", help="which copy name to make (default: the first)")
    q.add_argument("--pace", default="instant", metavar="SPEC",
                   help="instant, a number, or stretches like \"20x until 11:01:30, 1x\"; times are UTC")
    r = sub.add_parser("reset", help="put a play folder back to its starting point")
    r.add_argument("folder")
    r.add_argument("--into", required=True, metavar="ROOT")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.cmd == "save":
            target = save(args.copies, args.to, name=args.name, clap=args.clap, note=args.note)
            session = load_session(target)
            total = sum(len(_own_records_of(target, c)) for c in session.copies)
            print(f"Saved session {session.name!r}: {total} records from {len(session.copies)} of "
                  f"{len(session.copies)} copies ({', '.join(session.copies)}) to {target}")
            return 0
        if args.cmd == "play":
            summary = play(args.folder, args.into, copy=args.copy, pace=args.pace,
                           out=lambda line: print(line, flush=True))
            print("\n".join(summary.lines()))
            print(f"The fresh copy is {summary.path}")
            return 0 if summary.ok else 1
        aside = reset(args.folder, args.into)
        print(f"Put {args.into} back to the starting point. The old folder is set aside at {aside}")
        return 0
    except SessionError as e:
        print(str(e), file=sys.stderr)
        return 1


def _own_records_of(folder: Path, copy: str) -> list:
    return [r for r, bad in _read_copy_file(Path(folder) / "records" / f"{copy}.jsonl", copy) if bad is None]


if __name__ == "__main__":
    sys.exit(main())
