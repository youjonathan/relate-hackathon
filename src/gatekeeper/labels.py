"""When a piece of work was built, against one signed version (see docs/labels.md).

The label is never decided when a record arrives. It is worked out when someone asks, from the
records a copy's change log holds (the ones it took in, its own and the others'), by the same
steps on every copy, so every copy that holds the same records gives the same label. Nothing
here talks to Relate or checks a signature.
"""

from dataclasses import dataclass
from pathlib import Path

from . import changes, event
from .records import parse_entry, saw

BEFORE_CHANGE = "built before the change"
BEFORE_HEARD = "built before it heard"
AFTER_HEARD = "built after it heard"
LABELS = (BEFORE_CHANGE, BEFORE_HEARD, AFTER_HEARD)

_TAKEN = ("own", "received")  # log entries whose record was applied


class LabelError(ValueError):
    """A label cannot be worked out; the message says why."""


@dataclass(frozen=True)
class WorkLabel:
    work: str
    agent: str | None  # the agent that took it (the first record to say so), if any
    label: str


@dataclass(frozen=True)
class Labelled:
    """What `labels` found for one version: a label for each piece of work it could label, and
    how many pieces of work sit under the version's idea in all."""
    version: str
    labels: tuple[WorkLabel, ...]
    total: int

    def coverage(self) -> str:
        n = len(self.labels)
        if self.total == 0:
            return "no pieces of work under this version's idea"
        what = "piece" if self.total == 1 else "pieces"
        return (f"all {self.total} {what} of work" if n == self.total
                else f"{n} of {self.total} pieces of work")


def _order(record: dict) -> tuple:
    return record["copy"], record["seq"]


class _Records:
    """What the accepted records say about items and links, read once."""

    def __init__(self, entries: list[dict]):
        self.kind_of: dict[str, str] = {}
        self.added: dict[str, dict] = {}  # item id -> the record that added it
        self.links: list[tuple[str, str, str, dict]] = []  # (link, from, to, record)
        self.signed: dict[str, tuple[dict, changes.Statement]] = {}  # version -> (record, statement)
        self.listed: dict[str, str] = {}  # a listed helper's work -> its agent
        self.ended: list[tuple[str, dict]] = []  # (listed agent, the record that ends its listing)
        for e in entries:
            if e["kind"] not in _TAKEN:
                continue
            rec = e["record"]
            act = rec["action"]
            match act.get("action"):
                case "add_item" | "add_if_absent":
                    if act.get("item_id"):
                        self._item(act["item_id"], act["kind"], rec)
                case "add_link":
                    self.links.append((act["link"], act["from_id"], act["to_id"], rec))
                case "change_of_mind":
                    try:
                        st = changes.parse_statement(act["statement"])
                    except changes.ChangeError:
                        continue
                    self._change(st, rec)
                case "person_statement":
                    try:
                        listing = event.parse(act["statement"])
                    except (event.DemoError, changes.ChangeError, KeyError):
                        continue
                    if isinstance(listing, event.EndingStatement):   # the listing's task has no builder from here on (docs/listed-helpers.md)
                        self.ended.append((listing.agent, rec))
                        continue
                    if not isinstance(listing, event.ListingStatement):
                        continue
                    self.listed[listing.work] = listing.agent
                    # a listed helper's task is a piece of work under the idea: its SERVES link counts it, and as
                    # no record of its own adds it, it is counted and not labelled (docs/labels.md)
                    self.links.append(("SERVES", listing.work, listing.part, rec))

    def _item(self, item_id: str, kind: str, rec: dict) -> None:
        if item_id not in self.added or _order(rec) < _order(self.added[item_id]):
            self.added[item_id] = rec
            self.kind_of[item_id] = kind

    def _change(self, st: changes.Statement, rec: dict) -> None:
        self.signed[st.version] = (rec, st)
        if st.idea_title is not None:
            self._item(st.idea, "Idea", rec)
        self._item(st.version, "Version", rec)
        self.links.append(("OF", st.version, st.idea, rec))
        for c in st.stays:
            self.links.append(("PART_OF", c, st.version, rec))
        for a in st.adds:
            self._item(a.id, "Choice", rec)
            self.links.append(("PART_OF", a.id, a.parent, rec))

    def targets(self, link: str, source: str) -> list[str]:
        return sorted({b for ln, a, b, _ in self.links if ln == link and a == source})

    def sources(self, link: str, target: str) -> list[str]:
        return sorted({a for ln, a, b, _ in self.links if ln == link and b == target})


def _idea_of(rs: _Records, version: str) -> str:
    if version not in rs.signed:
        raise LabelError(f"{version} is not a version signed by a change in this copy's "
                         "change log")
    return rs.signed[version][1].idea


def _choices_under(rs: _Records, idea: str) -> set[str]:
    """Every choice with a PART_OF path to some version of the idea."""
    frontier = [v for v in rs.sources("OF", idea) if rs.kind_of.get(v) == "Version"]
    found: set[str] = set()
    while frontier:
        nxt = []
        for node in frontier:
            for c in rs.sources("PART_OF", node):
                if c not in found:
                    found.add(c)
                    nxt.append(c)
        frontier = nxt
    return found


def _taker(rs: _Records, work: str) -> str | None:
    """The agent of the first TOOK record for the work (lowest copy name, then number)."""
    took = [(ln, a, rec) for ln, a, b, rec in rs.links if ln == "TOOK" and b == work]
    return min(took, key=lambda t: (_order(t[2]), t[1]))[1] if took else None


def _heard_before(rs: _Records, rw: dict, agent: str, version: str) -> bool:
    """Had the copy that wrote `rw` a Heard record for the agent and the version at that moment:
    a Heard item, a HEARD link to it from the agent and an OF link from it to the version, each
    written by a record that `rw` saw?"""
    for h in rs.targets("HEARD", agent):
        item = rs.added.get(h)
        if rs.kind_of.get(h) != "Heard" or item is None or not saw(rw, item):
            continue
        heard = any(saw(rw, rec) for ln, a, b, rec in rs.links
                    if ln == "HEARD" and a == agent and b == h)
        of = any(saw(rw, rec) for ln, a, b, rec in rs.links
                 if ln == "OF" and a == h and b == version)
        if heard and of:
            return True
    return False


def _label(rs: _Records, work: str, version: str) -> WorkLabel:
    _idea_of(rs, version)
    rv = rs.signed[version][0]
    rw = rs.added.get(work)
    if rw is None or rs.kind_of.get(work) != "Work":
        raise LabelError(f"{work} is not a piece of work in this copy's change log")
    agent = _taker(rs, work)
    if saw(rv, rw):
        label = BEFORE_CHANGE
    elif agent is not None and _heard_before(rs, rw, agent, version):
        label = AFTER_HEARD
    else:
        label = BEFORE_HEARD
    return WorkLabel(work, agent, label)


def label_of(entries: list[dict], work_id: str, version_id: str) -> str:
    """The label of one piece of work against one signed version, from the log's entries."""
    return _label(_Records(entries), work_id, version_id).label


def labels_of(entries: list[dict], version_id: str) -> Labelled:
    """A label for every piece of work under the version's idea, sorted by work id."""
    rs = _Records(entries)
    idea = _idea_of(rs, version_id)
    choices = _choices_under(rs, idea)
    # every Work under the idea counts, labelled or not: a work's id says it is a Work (ids
    # begin with the lower-case kind) even when its own record is not in the log
    signed = rs.signed.get(version_id)
    # a listed helper's task whose listing ended before this version was signed is not counted for it
    gone = {w for w, a in rs.listed.items() if signed and any(ag == a and saw(signed[0], r) for ag, r in rs.ended)}
    works = sorted({w for ln, w, c, _ in rs.links
                    if ln == "SERVES" and c in choices and w not in gone
                    and rs.kind_of.get(w, "Work" if w.startswith("work-") else None) == "Work"})
    out = [_label(rs, w, version_id) for w in works if w in rs.added]
    return Labelled(version_id, tuple(out), len(works))


def read_log(changes_path) -> list[dict]:
    """The entries of a copy's change log, read without opening the copy. A last line a running
    gatekeeper has not finished writing is left out."""
    path = Path(changes_path)
    if not path.exists():
        return []
    entries = []
    # split on "\n" only: the log writes U+2028, U+2029 and U+0085 raw, and str.splitlines splits on them
    *lines, last = path.read_text(encoding="utf-8").split("\n")   # last: "" or a line not yet finished
    for line in lines:
        entries.append(parse_entry(line + "\n"))
    return entries
