"""Who last wrote each field, and which clashes exist (docs/clashes.md).

Pure Python, no database. A copy keeps one `Ledger`, fed with every entry in log order, so
the gatekeeper at arrival time and the replay at start-up (and `rebuild`) make exactly the
same decision about an incoming edit: apply it, call it the same value, move a side of a
waiting clash, drop it as overtaken by a settlement, or start a clash. The decision uses what
the record says its sender had seen (`seen`, signed) and nothing else the sender could vary.
"""

from dataclasses import dataclass

from .records import canonical, saw
from .store import ClashError, ClashItem, clash_id_for


@dataclass
class Setter:
    """One applied record that set a field: an add_item that held it, an edit_field on it, or
    a settlement on it (`kind` is `settle`, and `clash_id` names the clash settled)."""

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
    base: dict
    sides: dict  # copy -> (copy, seq, helper, value), each copy's latest record
    settled: bool = False
    gone: bool = False  # the two sides came to agree; the clash was dropped


@dataclass(frozen=True)
class Decision:
    """What to do with an incoming helper `edit_field`.

    kind: `normal` (apply it), `same` (this copy holds that value already: log stale),
    `update` (move `side` of waiting clash `clash_id`; with `dissolve` the two sides now hold
    the same value, so the clash is dropped), `superseded` (a settlement,
    `clash_id`, overtook it) or `clash` (start `clash_id` from `base`, with `sides`)."""

    kind: str
    clash_id: str | None = None
    base: dict | None = None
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
        self.setters: dict[tuple[str, str], list[Setter]] = {}
        self.clashes: dict[str, ClashState] = {}
        self.known: dict[tuple[str, int], dict] = {}  # (copy, seq) -> record, setters only

    # -- reading --

    def last_setter(self, item_id: str, field: str) -> Setter | None:
        found = self.setters.get((item_id, field))
        return found[-1] if found else None

    def waiting_on(self, item_id: str, field: str) -> ClashState | None:
        """The waiting clash on this field, if any (the freeze looks here)."""
        for c in self.clashes.values():
            if (c.item_id, c.field) == (item_id, field) and not c.settled and not c.gone:
                return c
        return None

    def decide(self, record: dict) -> Decision:
        """The one decision about an incoming helper `edit_field` (never a settlement)."""
        act = record["action"]
        item_id, field = act["item_id"], act["field"]
        setters = self.setters.get((item_id, field))
        if not setters:
            return NORMAL
        last = setters[-1]
        if saw(record, last.record):
            return NORMAL
        settles = [s for s in setters if s.kind == "settle"]
        if settles and not saw(record, settles[-1].record):
            return Decision("superseded", clash_id=settles[-1].clash_id)
        waiting = self.waiting_on(item_id, field)
        if waiting is not None and record["copy"] in waiting.sides:
            others = [v for c, v in waiting.sides.items() if c != record["copy"]]
            same = len(others) == 1 and canonical(others[0][3]) == canonical(act["value"])
            return Decision("update", clash_id=waiting.clash_id, dissolve=same,
                            side=(record["copy"], record["seq"], record["helper"], act["value"]))
        if canonical(last.value) == canonical(act["value"]):
            return Decision("same")
        base = next((s for s in reversed(setters) if saw(record, s.record)), setters[0])
        base_ref = {"copy": base.copy, "seq": base.seq}
        return Decision(
            "clash", clash_id=clash_id_for(item_id, field, base.copy, base.seq), base=base_ref,
            sides=((record["copy"], record["seq"], record["helper"], act["value"]),
                   (last.copy, last.seq, last.helper, last.value)))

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

    def applied(self, record: dict) -> None:
        """An add_item or edit_field was applied (own or received), or a settlement was
        applied with `settled`: it is the latest setter of each field it set."""
        self.note_known(record)
        act = record["action"]
        match act.get("action"):
            case "add_item":
                for field, value in act["fields"].items():
                    self.setters.setdefault((act["item_id"], field), []).append(
                        Setter(record, value))
            case "edit_field":
                self.setters.setdefault((act["item_id"], act["field"]), []).append(
                    Setter(record, act["value"]))

    def clash_made(self, record: dict, d: Decision) -> None:
        self.note_known(record)
        act = record["action"]
        self.clashes[d.clash_id] = ClashState(
            d.clash_id, act["item_id"], act["field"], d.base, {s[0]: s for s in d.sides})

    def clash_updated(self, record: dict, d: Decision) -> None:
        self.note_known(record)
        state = self.clashes[d.clash_id]
        state.sides[d.side[0]] = d.side
        state.gone = d.dissolve

    def settled(self, record: dict, set_field: bool) -> None:
        """A settlement the store applied. It is a setter only if it set the field."""
        act = record["action"]
        state = self.clashes.get(act["clash_id"])
        if state is None:  # made from the settlement itself (Store.apply_settlement)
            state = self.clashes[act["clash_id"]] = ClashState(
                act["clash_id"], act["item_id"], act["field"],
                {"copy": act["base_copy"], "seq": act["base_seq"]}, {})
        state.settled, state.gone = True, False
        for role in ("winner", "loser"):
            copy, seq = act[f"{role}_copy"], act[f"{role}_seq"]
            value = act["value"] if role == "winner" else act["loser_value"]
            known = self.known.get((copy, seq))
            helper = known["helper"] if known else state.sides[copy][2]
            state.sides[copy] = (copy, seq, helper, value)
        if set_field:
            self.setters.setdefault((act["item_id"], act["field"]), []).append(
                Setter(record, act["value"], "settle", act["clash_id"]))
