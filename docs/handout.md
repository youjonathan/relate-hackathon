# The handout: which part goes to which laptop

One function decides it, so no laptop picks a part for itself:

```
from gatekeeper.handout import assign
assign(open_parts, laptops, names=None)
```

It is pure and deterministic. It reads no graph, file, clock or environment and writes nothing, so the same inputs give the same answer on every laptop. It imports nothing of the gatekeeper.

## The inputs

- `open_parts`: a list of part ids (text) in the plan's order, as the caller's queue gives them, already without dropped, blocked, claimed and needs-a-person parts.
- `laptops`: a dict `{copy name: {"room": "room" | "near" | "unknown", "left": 0 to 100 or None, "holds": [part ids], "lent": bool}}`. It holds only the laptops taking work now (an all-nighter running on it, or lending switched on); the caller leaves the others out. `left` is how much of its sign-in's room is left, in percent, when the laptop reports one. `holds` are the parts its helpers have now. `lent` is information only and changes nothing.
- `names` (optional): `{part id: part name}`, used only in the `why` lines.

Bad input raises `ValueError` with one plain line, and nothing is guessed: a `room` that is not one of the three, a `left` outside 0 to 100 (or not a number), a part id that is not text, a part id twice in `open_parts`.

## The rule

1. A laptop whose `room` is `"near"` never takes a new part.
2. The others take parts in rank order: every `"room"` laptop first, then every `"unknown"` laptop (an unknown room still takes work: a Codex or other sign-in may not report its room and must not be starved).
3. Within a rank, the larger `left` first (a missing `left` comes after every number), then the copy name in plain alphabetical order.
4. Each laptop takes at most one new part per call (a laptop can run several helpers; the runner calls again when a slot frees).
5. Parts go out in the plan's order: the first laptop in rank order gets the first open part, the next laptop the next part, and so on.
6. A part any laptop already holds is never handed out, even if the caller listed it.

## The answer

`{copy name: {"part": id or None, "why": one plain line}}`, with an entry for every laptop given. The `why` is one of:

- "<part> is the next open part in the plan, and this laptop has room."
- "<part> is the next open part in the plan, and this laptop's room is not known, so it still takes work."
- "This laptop is near its limit, so it takes nothing new."
- "Every open part is taken by a laptop ahead of this one."
- "No part of the plan is open."

`<part>` is the part's name when `names` gives one, else its id.

## A worked example

Four open parts, in the plan's order: `p1`, `p2`, `p3`, `p4`. Three laptops:

- `maya`: room, 40 percent left, holds nothing.
- `noor`: near its limit, holds `p2`.
- `omar`: room not known, no `left`, holds nothing.

`noor` takes nothing and holds `p2`, so `p2` is not handed out. The free parts are `p1`, `p3`, `p4`. `maya` ranks first (room), `omar` second (unknown). So:

- `maya` gets `p1`: "p1 is the next open part in the plan, and this laptop has room."
- `noor` gets nothing: "This laptop is near its limit, so it takes nothing new."
- `omar` gets `p3`: "p3 is the next open part in the plan, and this laptop's room is not known, so it still takes work."

`p4` stays open until a laptop frees a slot and the runner asks again.

## Who owns what

The talk box owns this file and the function. The overnight run owns the queue (the open parts), the room reading and its record, lending, and the runner. The runner calls `assign` before starting a helper and takes only its own laptop's part. The record of who has which part stays the helpers' claims. When two laptops' graphs were not yet in step, both can take the same part; the "two agents on one part" mark shows that double take.
