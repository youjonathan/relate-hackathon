"""Finding a line word for word in a pasted page, and reading a deadline. Pure: no files, no network.

A team pastes its hackathon's page. Every line the record keeps (a scoring line, a required item, the
deadline's words) must be a span of that paste, checked here and never retyped. Whitespace is the one
thing folded: a run of it, a no-break space included, counts as one space.
"""

import hashlib
import re
import unicodedata
from datetime import datetime, timedelta

PASTE_MAX = 60000    # characters in a pasted page
LINES_MAX = 30       # scoring lines
ITEMS_MAX = 30       # required submission items
WORDS_MAX = 2000     # characters in one line's words
NAME_MAX = 200       # characters in a name

BOX = "☐"  # the checklist box
_NUMBER = re.compile(r"(?<![\d.])\d+(?!\d|\.\d)")
_ZONES = {"PST": -8, "PDT": -7, "MST": -7, "MDT": -6, "CST": -6, "CDT": -5,
          "EST": -5, "EDT": -4, "UTC": 0, "GMT": 0}
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DEADLINE = re.compile(
    r"(?P<month>[A-Za-z]{3,9})\.? (?P<day>\d{1,2}), (?P<year>\d{4}) (?:@|at) "
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))? ?(?P<ampm>[AaPp][Mm]) (?P<zone>[A-Za-z]{3})")


def normal(text: str) -> str:
    """Every run of white space (U+00A0 included) becomes one space; the ends are dropped."""
    return " ".join(text.split())


def clean_item(words: str) -> str:
    """The words without a leading checklist box and the white space after it."""
    words = words.lstrip()
    if words.startswith(BOX):
        words = words[len(BOX):]
    return words.strip()


def found(paste: str, words: str) -> bool:
    """True when the words, once normal, are not empty and occur in the normal paste."""
    wanted = normal(words)
    return bool(wanted) and wanted in normal(paste)


def points_in(words: str) -> list[int]:
    """The whole numbers in the words, in order (a number inside a decimal such as 2.5 is not one)."""
    return [int(n) for n in _NUMBER.findall(words)]


def deadline_utc(words: str) -> str | None:
    """`2026-12-12T02:00:00Z` for words like `Dec 11, 2026 @ 6:00pm PST`; None when anything is not certain
    (no year, no zone, a zone not in the list, an impossible date or time). Never a guess."""
    m = _DEADLINE.fullmatch(normal(words))
    if not m:
        return None
    month = _MONTHS.get(m["month"][:3].lower())
    zone = _ZONES.get(m["zone"].upper())
    if month is None or zone is None:
        return None
    full = m["month"].lower()
    names = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
             "october", "november", "december"]
    if not (len(full) == 3 or full == names[month - 1]):  # "Dec" or "December", not "Decem"
        return None
    hour, minute = int(m["hour"]), int(m["minute"] or 0)
    if not 1 <= hour <= 12 or minute > 59:
        return None
    hour = hour % 12 + (12 if m["ampm"].lower() == "pm" else 0)
    try:
        local = datetime(int(m["year"]), month, int(m["day"]), hour, minute)
    except ValueError:
        return None
    return (local - timedelta(hours=zone)).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(paste: str) -> str:
    return hashlib.sha256(paste.encode("utf-8")).hexdigest()


def name_ok(name) -> bool:
    """A name: text, not empty, at most NAME_MAX characters, one line, no `|`, and no control or format
    character (Unicode categories Cc and Cf: a tab, a zero-width space, a bidi mark)."""
    if not isinstance(name, str) or not name.strip() or len(name) > NAME_MAX or "|" in name:
        return False
    if any(unicodedata.category(c) in ("Cc", "Cf") or c in "\u2028\u2029" for c in name):
        return False
    return len(name.splitlines()) == 1
