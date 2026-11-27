"""Who wrote each field, and which clashes exist (docs/clashes.md).

Pure Python, no database. A copy keeps one `Ledger`, fed with every entry in log order, so
the gatekeeper at arrival time and the replay at start-up (and `rebuild`) make exactly the
same decision about an incoming edit: apply it, call it the same value, move a side of a
waiting clash, leave it out because a clash is waiting, drop it as overtaken by a settlement,
or start a clash. The decision uses what the record says its sender had seen (`seen`, signed)
and nothing else the sender could vary.

A copy's list of **writes** of a field holds every record in its log that wrote the field,
whatever became of it (applied, the same value, a clash side, overtaken); a refused record is
not in it. Changes of the field (what the graph holds) are tracked separately in `current`.
"""

from dataclasses import dataclass

from .records import canonical, saw
from .store import ClashError, ClashItem, clash_id_for


@dataclass
class Write:
    """One record in the log that wrote a field: an add_item that held it, an edit_field on
    it, or a settlement on it (`kind` is `settle`, and `clash_id` names the clash settled)."""

    record: dict
    value: object
    kind: str = "set"
    clash_id: str | None = None

    @property
    def copy(self) -> str:
        return self.record["copy"]

    @property
    def seq(self) -> int:
        return self.record["seq"]

    @property
    def helper(self) -> str:
        return self.record["helper"]


@dataclass
class ClashState:
    clash_id: str
    item_id: str
    field: str
    base: list  # the base vector: sorted [copy, seq] pairs
    sides: dict  # copy -> (copy, seq, helper, value), each copy's latest record
    settled: bool = False
    gone: bool = False  # the two sides came to agree; the clash was dropped


@dataclass(frozen=True)
class Decision:
    """What to do with an incoming helper `edit_field`.

    kind: `normal` (apply it), `same` (this copy holds that value already: log stale),
    `update` (move `side` of waiting clash `clash_id`; with `dissolve` the two sides now hold
    the same value, so the clash is dropped), `frozen` (a clash is waiting on the field
    between two other copies: log stale, change nothing), `superseded` (a settlement,
    `clash_id`, overtook it) or `clash` (start `clash_id` from `base`, with `sides`)."""

    kind: str
    clash_id: str | None = None
    base: list | None = None
    side: tuple | None = None
    sides: tuple | None = None
    dissolve: bool = False


NORMAL = Decision("normal")


def value_written(record: dict, item_id: str, field: str):
    """`(True, value)` if `record` set `field` of `item_id` (an add_item holding it, or an
    edit_field), else `(False, None)`."""
    act = record["action"]
    if act.get("action") == "add_item" and act["item_id"] == item_id and field in act["fields"]:
        return True, act["fields"][field]
    if act.get("action") == "edit_field" and (act["item_id"], act["field"]) == (item_id, field):
        return True, act["value"]
    return False, None


class Ledger:
    def __init__(self):
        self.writes: dict[tuple[str, str], list[Write]] = {}
        self.current: dict[tuple[str, str], object] = {}  # the value the graph holds
        self.clashes: dict[str, ClashState] = {}
        self.known: dict[tuple[str, int], dict] = {}  # (copy, seq) -> record, writers only
        self.added: dict[str, dict] = {}  # item id -> the record that added it (the latest)

    # -- reading --

    def waiting_on(self, item_id: str, field: str) -> ClashState | None:
        """The waiting clash on this field, if any (the freeze looks here)."""
        for c in self.clashes.values():
            if (c.item_id, c.field) == (item_id, field) and not c.settled and not c.gone:
                return c
        return None

    def base_of(self, record: dict, last: Write, writes: list[Write]) -> list:
        """The base vector of a clash between `record` (copy X) and this copy's side of it
        (copy Y, whose latest unseen write is `last`): for X and for Y, the newest write of
        the field just before the two chains of writes diverge. A chain diverges at its first
        write that is concurrent with a write of the other (neither saw the other), counting
        only the writes since the last settlement or adding of the item. The
        records of both copies are in both lists, and a later record cannot move that first
        write, so both copies work out the same vector, whichever of a copy's several
        concurrent writes was the one that arrived."""
        x, y = record["copy"], last.copy
        # a settlement, or the adding of the item, starts a new round: only writes it did not
        # see take part, so a later disagreement never gets the id of an earlier one
        start = next((w for w in reversed(writes)
                      if w.kind in ("settle", "add") and saw(record, w.record)), None)

        def after(w):
            # only writes made after it, by a writer that had read it; a write concurrent with
            # a settlement was overruled by it and takes no part
            return start is None or (w is not start and saw(w.record, start.record))

        xs = [w.record for w in writes if w.copy == x and after(w)] + [record]
        ys = [w.record for w in writes if w.copy == y and after(w)]

        def conc(a, b):
            return not saw(a, b) and not saw(b, a)

        first_x = next((a for a in xs if any(conc(a, b) for b in ys)), record)
        first_y = next((b for b in ys if any(conc(a, b) for a in xs)), last.record)
        out = []
        for copy, first in ((x, first_x), (y, first_y)):
            before = [w.seq for w in writes if w.copy == copy and w.seq < first["seq"]]
            # the adding of the item counts as written before any field of it, even one the
            # add left out, so a re-added item's first clash never shares an earlier one's id
            add = self.added.get(record["action"]["item_id"])
            if add and add["copy"] == copy and add["seq"] < first["seq"]:
                before.append(add["seq"])
            if before:
                out.append([copy, max(before)])
        return sorted(out)

    def decide(self, record: dict) -> Decision:
        """The one decision about an incoming helper `edit_field` (never a settlement)."""
        act = record["action"]
        item_id, field = act["item_id"], act["field"]
        key = (item_id, field)
        writes = self.writes.get(key)
        if not writes:
            return NORMAL
        current = self.current.get(key)
        waiting = self.waiting_on(item_id, field)
        if waiting is not None:  # a waiting clash is never bypassed, whatever `seen` says
            if record["copy"] not in waiting.sides:
                return Decision("frozen")
            others = [v for c, v in waiting.sides.items() if c != record["copy"]]
            same = len(others) == 1 and canonical(others[0][3]) == canonical(act["value"])
            return Decision("update", clash_id=waiting.clash_id, dissolve=same,
                            side=(record["copy"], record["seq"], record["helper"], act["value"]))
        # R is concurrent with every write of this copy that it did not see (the last write
        # alone is not enough: a same-value write of R's own copy can come after it)
        # ...except one that a settlement R saw has overruled: a settlement overrules every
        # write of the field that was concurrent with it (the other copy logged those as
        # `superseded`), so R, which came after the settlement, does not clash with them
        settled = [w.record for w in writes if w.kind == "settle" and saw(record, w.record)]
        unseen = [w for w in writes if not saw(record, w.record)
                  and not any(not saw(s, w.record) and not saw(w.record, s) for s in settled)]
        if not unseen:
            return NORMAL
        last = unseen[-1]
        settles = [w for w in unseen if w.kind == "settle"]
        if settles:
            return Decision("superseded", clash_id=settles[-1].clash_id)
        if canonical(current) == canonical(act["value"]):
            return Decision("same")
        mine = next((w for w in reversed(writes)
                     if w.copy != record["copy"] and canonical(w.value) == canonical(current)),
                    None)
        if mine is None:  # nothing this copy wrote holds the value: nothing to clash with
            return Decision("same")
        base = self.base_of(record, last, writes)
        return Decision(
            "clash", clash_id=clash_id_for(item_id, field, base), base=base,
            sides=((record["copy"], record["seq"], record["helper"], act["value"]),
                   (mine.copy, mine.seq, mine.helper, mine.value)))

    def clash_item(self, record: dict, d: Decision) -> ClashItem:
        act = record["action"]
        return ClashItem(d.clash_id, act["item_id"], act["field"], d.sides)

    def settlement_helpers(self, act: dict) -> dict:
        """`{(copy, seq): helper}` for the two sides a settlement names, from the records
        this copy has read. A record read here that did not write the settled value is an
        error; one not read here is left out (the store accepts it only if the clash's side
        already holds that seq)."""
        out = {}
        for role in ("winner", "loser"):
            key = (act[f"{role}_copy"], act[f"{role}_seq"])
            record = self.known.get(key)
            if record is None:
                continue
            value = act["value"] if role == "winner" else act["loser_value"]
            ok, wrote = value_written(record, act["item_id"], act["field"])
            if not ok or canonical(wrote) != canonical(value):
                raise ClashError(f"record {key[1]} from {key[0]} did not write that value "
                                 f"for {act['field']} on {act['item_id']}")
            out[key] = record["helper"]
        return out

    # -- feeding (after the store accepted the change) --

    def note_known(self, record: dict) -> None:
        """Remember a record that can set a field, whatever became of it."""
        if record["action"].get("action") in ("add_item", "edit_field"):
            self.known[(record["copy"], record["seq"])] = record

    def _write(self, record: dict, item_id: str, field: str, value, kind="set",
               clash_id=None, holds=True) -> None:
        key = (item_id, field)
        self.writes.setdefault(key, []).append(Write(record, value, kind, clash_id))
        if holds:
            self.current[key] = value

    def applied(self, record: dict) -> None:
        """An add_item or edit_field was applied (own or received): it is the newest write of
        each field it set, and the graph holds its value."""
        self.note_known(record)
        act = record["action"]
        match act.get("action"):
            case "add_item":
                self.added[act["item_id"]] = record
                for field, value in act["fields"].items():
                    self._write(record, act["item_id"], field, value, "add")
            case "edit_field":
                self._write(record, act["item_id"], act["field"], act["value"])

    def unapplied(self, record: dict) -> None:
        """An edit_field that was logged without changing the graph (stale, the same value,
        a clash side, overtaken): still a write of the field."""
        self.note_known(record)
        act = record["action"]
        if act.get("action") == "edit_field":
            self._write(record, act["item_id"], act["field"], act["value"], holds=False)

    def removed(self, item_id: str) -> None:
        """The item was removed: its waiting clashes are closed (settled, no winner), and every
        field of it starts a new round: the writes made so far never count again for
        concurrency or a base (a re-add of the item cannot meet an earlier clash's id). The
        removal travels, so both copies forget the same writes at the same point of their logs."""
        self.added.pop(item_id, None)
        for key in [k for k in self.writes if k[0] == item_id]:
            del self.writes[key]
            self.current.pop(key, None)
        for c in self.clashes.values():
            if c.item_id == item_id and not c.settled and not c.gone:
                c.settled = True

    def clash_made(self, record: dict, d: Decision) -> None:
        self.unapplied(record)
        act = record["action"]
        self.clashes[d.clash_id] = ClashState(
            d.clash_id, act["item_id"], act["field"], d.base, {s[0]: s for s in d.sides})

    def clash_updated(self, record: dict, d: Decision) -> None:
        self.unapplied(record)
        state = self.clashes[d.clash_id]
        state.sides[d.side[0]] = d.side
        state.gone = d.dissolve

    def settled(self, record: dict, set_field: bool) -> None:
        """A settlement the store applied: a write of the field, and the graph holds its
        value if the store set it."""
        act = record["action"]
        state = self.clashes.get(act["clash_id"])
        if state is None:  # made from the settlement itself (Store.apply_settlement)
            state = self.clashes[act["clash_id"]] = ClashState(
                act["clash_id"], act["item_id"], act["field"], act["base"], {})
        state.settled, state.gone = True, False
        for role in ("winner", "loser"):
            copy, seq = act[f"{role}_copy"], act[f"{role}_seq"]
            value = act["value"] if role == "winner" else act["loser_value"]
            known = self.known.get((copy, seq))
            helper = known["helper"] if known else state.sides[copy][2]
            state.sides[copy] = (copy, seq, helper, value)
        self._write(record, act["item_id"], act["field"], act["value"], "settle",
                    act["clash_id"], holds=set_field)
