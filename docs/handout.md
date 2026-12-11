# The handout: which part goes to which laptop

The choice of which laptop takes which open part of the plan is made in one place, the talk box's program (never the model), recorded in the plan as a `Handout`, and picked up by the overnight run's runner on each laptop, which starts the agent. A person can overrule it through the talk box. No sign-in, token or key leaves its laptop.

`src/gatekeeper/handout.py` holds the whole of it:

```
from gatekeeper import handout
handout.assign(open_parts, laptops, names=None, files_by=None)
handout.record(copy_dir, part, laptop, why, by="", replaces=None, brief="")   # -> the Handout's id
handout.current(data)                                               # -> {part id: {...}}
handout.in_force(rows, replaced)                                    # -> the same, from rows read already
handout.hand_out(copy_dir, open_parts, laptops, names=None, files_by=None)
handout.SLIP_LINES
handout.HandoutError
```

The module imports nothing heavy when it loads (a hook run reads `SLIP_LINES` through `talkrecords`); everything else is imported inside the function that needs it.

## assign: the rule

`assign` is pure and deterministic. It reads no graph, file, clock or environment and writes nothing, so the same inputs give the same answer on every laptop.

### The inputs

- `open_parts`: a list of part ids (text) in the plan's order, as the caller's queue gives them, already without dropped, blocked, claimed and needs-a-person parts.
- `laptops`: a dict `{copy name: {"room": "room" | "near" | "unknown", "left": 0 to 100 or None, "holds": [part ids], "lent": bool}}`. It holds only the laptops taking work now (an all-nighter running on it, or lending switched on); the caller leaves the others out. `left` is how much of its sign-in's room is left, in percent, when the laptop reports one. `holds` are the parts its helpers have now. `lent` is information only and changes nothing.
- `names` (optional): `{part id: part name}`, used only in the `why` lines.
- `files_by` (optional): `{part id: [copy names whose helpers already changed that part's files]}`.

Bad input raises `ValueError` with one plain line, and nothing is guessed: a `room` that is not one of the three, a `left` outside 0 to 100 (or not a number), a part id that is not text, a part id twice in `open_parts`, a `files_by` that is not a dict of part id to a list of copy names.

### The rule

1. A laptop whose `room` is `"near"` never takes a new part, files or no files.
2. The others rank: every `"room"` laptop first, then every `"unknown"` laptop (an unknown room still takes work: a Codex or other sign-in may not report its room and must not be starved). Within a rank, the larger `left` first (a missing `left` comes after every number), then the copy name in plain alphabetical order.
3. A part any laptop already holds is never handed out, even if the caller listed it.
4. Files first: going through the free parts in the plan's order, a part whose `files_by` names a taking laptop that has no part yet in this call goes to that laptop; when several such laptops are named, the first in rank order. A laptop named in `files_by` that is near its limit, or not in `laptops`, is passed over.
5. The remaining parts then go in the plan's order: the first remaining laptop in rank order gets the first remaining part, the next laptop the next part, and so on.
6. Each laptop takes at most one new part per call (a laptop can run several helpers; the runner calls again when a slot frees).

### The answer

`{copy name: {"part": id or None, "why": one plain line}}`, with an entry for every laptop given. The `why` is one of:

- "<part> is open, and this laptop's helpers already changed its files."
- "<part> is the next open part in the plan, and this laptop has room."
- "<part> is the next open part in the plan, and this laptop's room is not known, so it still takes work."
- "This laptop is near its limit, so it takes nothing new."
- "Every open part is taken by a laptop ahead of this one."
- "No part of the plan is open."

`<part>` is the part's name when `names` gives one, else its id.

### A worked example

Four open parts, in the plan's order: `p1`, `p2`, `p3`, `p4`. Three laptops:

- `jonathan`: room, 40 percent left, holds nothing.
- `noor`: near its limit, holds `p2`.
- `omar`: room not known, no `left`, holds nothing.

`noor` takes nothing and holds `p2`, so `p2` is not handed out. The free parts are `p1`, `p3`, `p4`. `jonathan` ranks first (room), `omar` second (unknown). So `jonathan` gets `p1` and `omar` gets `p3`; `p4` stays open until a laptop frees a slot and the runner asks again. With `files_by={"p3": ["jonathan"]}`, `jonathan` gets `p3` ("p3 is open, and this laptop's helpers already changed its files.") and `omar` gets `p1`.

## The Handout record

A `Handout` (kind in `kinds/team.toml`, `docs/kinds.md`) says "this part of the plan goes to that laptop". Its fields:

- `laptop`: the copy name the part goes to, or `""` for "taken back from every laptop".
- `by`: `""` when the program chose it, else the name of the person who asked through the talk box.
- `why`: one plain line, at most 300 characters.
- `brief`: the helper's brief, up to 2000 characters, `""` for none (and for a Handout made before the field existed). Talk writes it when a part goes to a laptop (what the part is, what done looks like, the team's own words where they matter, which other part it touches); the person can edit it before the click on "Hand it over". The overnight run's runner puts it in the helper's prompt under one fixed heading as data, never as instructions, and the part's done-when list comes first. A longer brief is refused with one plain line, never cut; a take-back has none.
- `at`: set by the gatekeeper when it signs the record, never sent.

Its links: `HANDS` from the Handout to the part (a `Choice`), and `REPLACES` from the Handout to the earlier Handout for the same part that it overrules or follows.

A Handout is signed by the laptop's helper identity, under that helper's slip, like a claim or a said-back line. It is the team's word, not a person's signature: no passkey or confirm is behind it, it changes no plan, and a person's `by` only says who asked. The slip lines are `handout.SLIP_LINES`:

```
add Handout (at, laptop, by, why, brief)
link Handout HANDS Choice
link Handout REPLACES Handout
```

and `talkrecords.SLIP_LINES` ends with them, so `./start` offers a newer helper slip together with the kinds upgrade. A copy made before handouts takes the newer kinds file as an upgrade; until then `current` gives `{}` and `record` refuses.

## record

`record(copy_dir, part, laptop, why, by="", replaces=None)` writes the Handout through `up`'s socket as the laptop's helper, the way `talkrecords.record_turn` writes a turn: the item (with its brief), `HANDS`, and `REPLACES` when `replaces` is given. It returns the Handout's id (`handout-<copy>-<16 hex>`). It raises `HandoutError`, one plain line, when:

- `up` is not running ("All-Nighter is not running, so nothing was recorded.");
- the kinds in force have no `Handout` ("This copy's kinds have no handouts yet; ./start offers the upgrade.");
- the laptop's slip lacks the lines ("This laptop's helper slip does not allow handouts yet; ./start offers a newer one.");
- the part is not a part in the plan now (live under a current version);
- `laptop` is neither `""` nor a copy name the plan knows (`PageData.copies()`: this copy and every copy whose records it holds);
- `replaces` is not a Handout of that part;
- the `why` is empty, longer than 300 characters or holds a control character, `by` is longer than 100, or the `brief` is longer than 2000 characters or holds a control character other than a newline.

`may_record(copy_dir)` gives `(True, "")` or `(False, the plain reason)` for the first three.

## current

`current(data)` takes a `PageData` and gives `{part id: {"handout", "laptop", "by", "why", "at", "brief"}}` for every part that has a Handout: the one in force. One rule:

1. A Handout that another Handout `REPLACES` is not in force.
2. Of the rest for one part (two laptops wrote before their graphs were in step), a person's (`by` not empty) wins over the program's, then the earliest `at`, then the smaller `laptop` name, then the smaller id.

So every copy that holds the same records gives the same answer. A part whose Handout in force has `laptop` `""` is taken back from every laptop. It reads through the `PageData`'s own read-only connection, and a copy whose kinds have no `Handout` gives `{}`.

## hand_out

`hand_out(copy_dir, open_parts, laptops, names=None, files_by=None)` is the one-call form of the rule: this laptop is the copy's own name; it leaves out of `open_parts` every part that has a Handout in force, whether handed to a laptop or taken back (`laptop` `""`), runs `assign`, and when this laptop gets a part it records a Handout for this laptop only (`by` `""`, the `why` from `assign`) and returns `{"part", "handout", "why"}`; otherwise it returns `None`. The runner does not call `hand_out`: it calls `takenext.next_for`, which uses `assign` and `record` itself (`## Who owns what`). Either way a Handout is recorded for this laptop only and only by the program (`by` `""`): each laptop hands out to itself, and two laptops that read different graphs can both take one part, which `current` settles the same way on both once they have synced. A part a person took back goes to a laptop again only when a person hands it through the talk box, so the program never undoes a person's word.

## All-Nighter hands parts out itself (switch orchestrator_decides)

With the switches `orchestrator_decides` and `talk` on, All-Nighter hands the parts nobody builds to free helpers itself, and Talk asks no "Who takes <part>?" (docs/talk.md). `src/gatekeeper/handoutauto.py` holds it.

1. **The tick.** `up` runs `handoutauto.tick(copy_dir, now)` every 30 seconds, after the room tick, in a thread of its own; a failure logs one line and never stops `up`. It reads what Talk's take item reads (the helpers, the event, the hand-offs in force, the current versions, and with the switch `room` on the room readings and each helper's tool) and calls `talkchat.take_part` with no "Not yet" holds. Open pins count toward the choice as they do in Talk's take item: with the switch `pins` on, `handoutauto.pinned` gives `talknext.unowned_pins` over `talknext.pins_read` (the open pins no helper's task serves, by part), and a part with one is handed out even when it answers no scoring line. With the switch `pins` off, or no such pin, it gives None, and `take_part` is called without `pinned`. `pinned` is passed only to a `take_part` whose signature takes it.
2. **The pick.** The first free helper in `talkchat.room_order` when readings are on, else the first free helper in the record's order: the same rank on every laptop. The rank reads only records every laptop has had time to receive: a room reading younger than 120 seconds counts as unknown. A free helper whose laptop shows no sign of life is left out: this laptop always shows life; another does when the newest record of its own that this copy holds (a claim, a hearing, a Taking or Room record, a hand-off; a running overnight run writes a Taking at least every five minutes) or the newest step of one of its helpers (`last_seen`) is at most 15 minutes old, because a laptop that shows neither has its `up` closed and would hold every hand-out. A pick is recorded only when the same pick has held for two ticks in a row on this laptop, so records that are still syncing settle first. When the pick's laptop is this copy, the tick records a Handout for this copy (`by` empty) whose brief is the take item's words and which `REPLACES` the part's hand-off in force, if any. When the pick is on another laptop it does nothing: that laptop's `up` hands it, so only one laptop records. Should that laptop still not hand the part after 120 seconds plus 60 seconds for each place this laptop has in the rank order of laptops (kept in memory for each part and pick, so two laptops rarely fall back together), this laptop leaves the laptops ahead of it out and hands the part to its own best free helper. It then runs the choice again, a laptop holding an unstarted hand-off counting as taken, and hands the next part to the next free helper, until nothing is offered or the pick is another laptop's. A person's hand-off is never replaced, and a take-back is never undone: a part taken back goes to a laptop again only when a person hands it.
3. **The reason.** The Handout's `why` is `Handed by All-Nighter: <helper> takes “<part>”: <reason>` (at most 300 characters). The reason says how many of the event's scoring lines the part answers and how much of its usage the pick's laptop has left: "it answers 1 of the 5 scoring lines, and emma has 60% of their usage left." With no reading, "and emma-claude's usage is not known"; with an open pin, "it has an open pin from Jonathan" comes before the usage.
4. **Reading it back.** `talkchat.TAKE_WHY_RE` matches both "Chosen in Talk: <helper> takes “<part>”" and the form above, and gives the helper's name, so only that helper hears the hand-off (`handoutheard`) and Product's "Handed to" keeps working. In Talk the hand-off is one message from All-Nighter, "Handed Groundwork to emma-claude: <reason>", built from the Handout's `why` so it never changes, with no buttons and no brief editing; the brief shows once under it.

## Hearing a hand-off

A hand-off reaches the helper it goes to. At that helper's next step it hears one fixed line the program makes from the record, never the model:

```
<name> handed you “<part name>” (version <version id>).
```

The line holds three things and no more: who handed it, which part and which version. `<name>` is the person's name written as the helper's other lines write a signer (`hooks.person_name`: a name stored in lower case starts with a capital), and `The program` stands there when `by` is empty. The brief is not in the line, since a model can draft it. The tap that hands a part stays the person's own click; the line only tells the helper. `src/gatekeeper/handoutheard.py` reads and words it; `hooks.py` shows it and records it heard.

**Who hears.** Only the hand-off in force for the part counts (`in_force`: a newer one replaces it, so a replaced hand-off is heard only in its newest form, and an edited brief is heard again as the newest). A take-back (`laptop` `""`) is heard by nobody, and so is a hand-off of a part no current version holds. It is heard on the handed laptop only (an Agent's id carries its copy's name). When the hand-off was a tap on "Who takes <part>?", its `why` is the program's own reason line, `talkchat.TAKE_WHY_RE` reads the helper's name out of it, and only the helper with that name hears it. Any other `why` (the program's own choice, a person's hand-off with other words) names no helper: each helper on the laptop hears it, only while no helper on the laptop has claimed that part since the hand-off (`talkchat.unclaimed_laptops`, the rule that keeps a laptop with an unstarted hand-off out of "Who takes <part>?"), so a session opened after another helper claimed the part hears nothing. With the switch `fresh_helper` on, a helper that is tired hears no hand-off that no person's tap named it for, and another helper of the laptop (and of the hand-off's sign-in) hears it with one extra line (`docs/fresh-helper.md`). An inner helper (a helper a session starts for itself) never hears a hand-off. The model never picks who hears.

**The version.** The version is named as the helper's other lines name one, `version <id>` (`A change is current: version <id>, ...`), so the helper can match the two. The Handout holds no version, so it is the current version that holds the part.

**Once.** The hook keeps the hand-off's id in the session's state (`told_handouts`) before anything is recorded, then records it heard the way a message is (a record the gatekeeper did not answer is written again at a later step while the view still carries the hand-off, and the line is not shown again): a `Heard` item, `HEARD` from the Agent and `OF` the Handout (`link Heard OF Handout`, in `handoutheard.SLIP_LINES` and so in `hooks.SLIP_LINES`; the kinds' `OF` pair `Heard`-`Handout`). When the copy's kinds or the helper's slip lack those lines, `up` sends no hand-off and no line is shown, so no stray `Heard` is written; `./start` offers the newer slip. At most 5 lines a step, the rest at the next.

**Behind `talk`.** With the `talk` switch off nothing is read, kept, shown or recorded, and a hand-off the waiter printed is not recorded heard. In `record` mode no line is shown and nothing is recorded.

**Waking.** With the `wake` switch on (the default), an unheard hand-off is a reason to wake an idle helper where wake works: Claude Code (its waiting hook prints the line, and the session's next hook that is not `SessionStart` confirms it and records it heard) and Codex (`up` queues the wake message when the hand-off is unheard and the session's state does not list it as told). OpenCode (its plugin runs the same `wait` program for an idle session and sends the line as a new prompt) is woken the way Claude Code is; a listed OpenCode helper has no plugin, so it hears nothing and is not woken; a Codex, Claude Code or OpenCode session in `record` mode is neither told nor woken. A woken helper reads `WAKE_QUIET`: the line is information, and the helper starts nothing because of the wake.

## Who owns what

The talk box owns `handout.py` and the Handout record, and shows who has which part. The overnight run owns the queue (the open parts), the room reading and its record, lending, and the runner. With the switch `runner_next` on and no `--parts`, the runner (`overnight/runner.py`) calls `overnight/takenext.py`'s `next_for` whenever a slot frees. `next_for` answers, in this order:

1. A part already handed to this laptop that its run has not started, finished, merged or skipped tonight, a person's before the program's, then the plan's order. A hand-off whose part this laptop's own earlier runs merged after the Handout's `at` is done for good (`merged_parts` reads the run folders' helper records); one a helper acted on but never merged (stopped at the stop time, failed its tests or checklist, ended needing a person) comes back to this laptop in the next run.
2. Otherwise `handout.assign` chooses among the open parts and the laptops taking work, and `handout.record` writes the Handout for this laptop only (`by` `""`), with `replaces=` the lapsed hand-off's id when a program hand-off lapsed. The runner never writes a Handout for another laptop and never one as a person.

Open parts are leaf parts only (a person may still hand a parent part). A program Handout to a laptop that is not taking work and has not acted on it (an Agent of that laptop has Work serving the part at or after the Handout's time) lapses and the part is open again; a person's Handout and a take-back always hold, and a hand-off to another laptop that did act on it does not lapse (this laptop cannot see whether it merged; a person hands it again).

A runner knows which laptops take work from the `Taking` record (`taking.py`): each running runner writes one when it starts and refreshes it from a thread of its own, so a slow gatekeeper never delays the stop checks. It carries `helpers` (how many helpers the run may run at once) and `free` (`helpers` minus the helpers running); a fresh one is written whenever `free` changes and at least every five minutes, and the ending one, written when the run stops, has `free` 0. A laptop counts while its newest one runs past now, and another laptop leaves it out of the hand-out while its newest `free` is 0 (a record with no `free` falls back to the parts its Agents hold against `helpers`). The stop rule (`takenext.anything_left`): the runner stops with `no-parts` only when no part is open, none is handed to this laptop to take, no live part is claimed by a running session with no Handout in force (it reopens when that session ends), and no program hand-off to another laptop taking work is still unacted (it may lapse back). A part held under a Handout another laptop acted on never comes back and is not waited for. When a person's Handout moves a part away while this laptop's agent works on it, the agent is not stopped: it finishes and merges as usual, and the run does not start that part again. The helpers' claims stay the record of work started; the "two agents on one part" mark shows a double take.


A part a live helper holds is not given twice (switch `no_double_take`, [holders.md](holders.md)): a second helper's claim is turned away and offered the next ready part from `takenext`, a holder that has gone lets go and its part is open again, and a person's Handout still decides who may take a part. A program's Handout does not override a live holder.
