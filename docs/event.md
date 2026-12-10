# A person's signed event and answers statements

The team's hackathon event is a record a person signs with their passkey (`event`): its deadline, its scoring lines with their points and its required submission items, each in the page's own words. Later the same person signs a list of marks (`answers`) saying which part of an idea answers which scoring line and which demo step shows which required item. No helper can write any of it. Both work like the demo's two statements (`docs/demo.md`): one exact text, a passkey's signature over it, and every copy re-checks both when the record arrives. The code is in `src/gatekeeper/event.py` (the statements, their parse and their graph checks), `demo.py` (`parse_statement` reads all four statements by `what`), `actions.py` (`PersonStatement`), `store.py` (`event_facts`, `apply_person_statement`), `cypher.py` and `gatekeeper.py`.

This page covers the record-keeping only. Reading the paste back, the draft, the screens and the saved example are other pieces. Whether each line's words are really on the pasted page is checked when the draft is made, against the paste the laptop saved (`eventtext.found`); the statement keeps the sha256 of that paste, so anyone holding the page can check it.

It works only on a copy whose kinds file has the event's kinds and links and lists them as signed (`docs/kinds.md`): `Event`, `ScoringLine`, `RequiredItem`, `Answers` and `Mark`, and the links `SUPERSEDES`, `RECORDED_BY`, `LISTED_IN`, `ANSWERS_IDEA`, `ANSWERS_EVENT`, `MARK_IN`, `MARK_THING` and `MARK_TARGET`. No slip line grants any of them. A copy made before they existed refuses both statements with one plain line, before anyone is asked for a passkey ("this copy's kinds have no Event, so it cannot take an event; make the copy again with the team's current kinds file"), and takes them by a kinds upgrade (`docs/kinds.md`, "Taking a newer kinds file"): the newer `kinds/team.toml` only adds to the one before it.

## The two statements
Canonical text as for a change (`passkeys.canonical_statement`: keys sorted, no spaces, strings and lists of strings only), carried by the `person_statement` action. `event.build_event` and `event.build_answers` make it, `demo.parse_statement` (or `event.parse`) reads it back and raises `DemoError` for anything else.

### `event`
Keys, exactly: `what` (`event`), `person`, `copy`, `event`, `replaces`, `name`, `deadline`, `deadline_words`, `sources`, `lines`, `items`, and optionally `line_kinds`.

- `event`: `event-<copy>-` and then letters and digits. `replaces`: `""`, or any Event in the graph.
- `name`: the event's name; one line, 1 to 200 characters, no `|`.
- `deadline`: a UTC time like `2026-12-12T02:00:00Z`, or `""`. `deadline_words`: one line of at most 200 characters, or `""`. Both empty or both set.
- `sources`: 1 to 5 entries `"<key>|<date read YYYY-MM-DD>|<sha256 of the pasted page, 64 hex>|<address>"`. The key is 1 to 20 lowercase letters or digits, each key once; the address is what follows the third bar, one line, at most 500 characters (it may be empty).
- `lines` (scoring lines, in the order shown): 0 to 30 entries `"<line id>|<source key>|<points>|<name>|<words>"`. `words` is what follows the fourth bar: the whole sentence as on the page, one line, not blank, at most 2,000 characters. `name` is 1 to 200 characters with no `|`, and once white space is folded (`eventtext.normal`) it occurs in the words. `points` is a whole number from 1 to 1000 in plain digits (no leading zero) that is one of the whole numbers in the words (`eventtext.points_in`). The source key is one of this statement's keys.
- `items` (required submission items, in the order shown): 0 to 30 entries `"<item id>|<source key>|<words>"`, the words as above.
- `line_kinds` (optional, how the person tagged the scoring lines): 1 to 30 entries `"<line id>|<tag>"`, the tag one of `checkable` (facts a helper can verify with proof), `judgment` (taste, the person decides) or `mixed` (a helper lists facts, the person judges). Each id is one of this statement's `lines`, each line at most once, the entries sorted by line id. A line with no entry counts as `judgment`: a helper never scores what nobody said it may. A statement without the key is byte for byte what it was before the key existed, and none is written for an empty set. The tags are kept as JSON text of `[[line id, tag], ...]` in the `line_kinds` field of a `LineKinds` item, one per Event that carries tags, with the id `linekinds-` and the first 32 hex characters of the sha256 of the Event's id and a `TAGS` link to the Event (a kinds upgrade cannot add a field to the existing Event kind, so the tags have a kind of their own; both are in `[signed]`). The tags together are at most 2,000 characters as saved. A copy whose kinds have no `LineKinds` refuses an event that carries tags in one plain line before any passkey, and still takes one that carries none.
- A line or item id is **new** (`line-<copy>-` or `item-<copy>-` and then letters and digits, free in the graph) or **reused** (an existing ScoringLine or RequiredItem of some Event, listed unchanged: the same source key, points, name and words). No id is used twice in the statement.
- The sources as saved (one JSON text), and the line ids and item ids as saved, are each at most 2,000 characters, the most one field holds; a statement that would not fit is refused when it is built ("too long to keep"). With 5 sources that carry long addresses this is the limit that bites first.

One example, signed by Jonathan:
```
{"copy":"laptop","deadline":"2026-12-12T02:00:00Z","deadline_words":"Dec 11, 2026 @ 6:00pm PST","event":"event-laptop-e1","items":["item-laptop-i1|devpost|Submit a two minute demo video"],"lines":["line-laptop-l1|devpost|25|Creativity|Creativity (25 points)"],"name":"Relate Hackathon","person":"jonathan","replaces":"","sources":["devpost|2026-12-03|b206e2dc010a088ac8b36f051540ac5036b7adf7de9cfab5250c0c8ef74905bf|https://example.org/rules"],"what":"event"}
```

### `answers`
Keys, exactly: `what` (`answers`), `person`, `copy`, `answers`, `idea`, `event`, `replaces`, `marks`.

- `answers`: `answers-<copy>-` and then letters and digits. `idea`: an Idea in the graph. `event`: an Event in the graph. `replaces`: `""`, or any Answers list of the same idea.
- `marks`: 0 to 100 entries `"<thing id>|<target id>"`, no pair twice. Either the thing is a Choice live under some version of the idea (current or not, exactly as a demo step's part is checked) and the target is a ScoringLine of the named event; or the thing is a DemoStep of a Demo of the idea and the target is a RequiredItem of the named event.

```
{"answers":"answers-laptop-a1","copy":"laptop","event":"event-laptop-e1","idea":"idea-laptop-i1","marks":["choice-laptop-backgroundsaver|line-laptop-l1","demostep-laptop-s1|item-laptop-i1"],"person":"jonathan","replaces":"","what":"answers"}
```

A third statement, `judgment`, is carried by the same action and checked the same way; it has its own page (`docs/judgment.md`).

## Every check
Exactly the demo statements' checks, in the same order and with the same outcomes (`docs/demo.md`, "Every check"; `Gatekeeper._change_problem` is the one function, and `_decide_person_record` locally and `_arrive_person_record` on arrival share their steps). On the laptop (`Gatekeeper.submit_person_statement`) and on arrival:
1. The carrier key signs the record and the slip binds it to the record's copy. On arrival a record that fails this is `stopped`.
2. The action's shape, the copy's kinds (the line above), the statement parse, and the statement's `copy` being the record's copy. Failure: `invalid`.
3. The signer's newest slip holds a passkey. Otherwise refused, step `slip`: "a helper cannot sign an event or answers list".
4. The statement's `person` is the signer ("the statement names another person").
5. `credential` is the slip's.
6. `passkeys.verify_assertion` over the exact statement and the slip's origin passes ("the passkey signature does not match this event or answers", step `slip`).
7. The statement fits this copy's graph (step `invalid`). For an event: `event` is free and carries the copy's name; `replaces` is `""` or an Event; each new line's and item's id is free and carries the copy's name (`line-<copy>-`, `item-<copy>-`); each reused one exists, is listed in some Event, and has exactly the same source key, points, name and words (or source key and words). For answers: `answers` is free; the idea is an Idea; the event is an Event; `replaces` is `""` or an Answers of the same idea; each mark's thing is a live part under some version of the idea with a ScoringLine as its target, or a DemoStep of a Demo of the idea with a RequiredItem as its target; and every target is listed in the named event.

A record whose writer had read records this copy has not waits by its signed `seen` before step 2 (`docs/sync.md`, the waiting rule): an answers list whose event or idea has not arrived waits, and is taken in after it. The record-size limit applies (`demo.size_problem`: a statement whose record would be longer than one sync line is refused before it is signed or logged). `Gatekeeper.check_person_statement(statement)` runs the kinds check, the parse, step 7 and the size check on a draft and saves nothing: it returns `{"what", "item"}` or raises `DemoError` with the plain reason. Replay at start and `rebuild` repeat steps 2 to 7 against the log, with steps 3, 5 and 6 checked against any owner-signed person slip this copy holds for the signer whose credential matches, as for a demo statement.

An event can be signed before any idea or version exists: nothing in it names one.

## The current event and the current answers
Every check gives the same answer on every copy whatever order the records arrived in, so events fork, as demos and versions do. `event.current_event(conn)`: the Event that no Event replaces; when several are left (a fork) the one with the newest `at`, a tie going to the larger id (compared as text; `demo.pick_current`, the rule `demo.current_demo` uses). `event.current_answers(conn, idea)`: the same rule over an idea's Answers lists. No Event, or no Answers list for the idea, gives None.

## What one statement writes
In one transaction, all or nothing, with `created_by` on every item:
- **event**: the Event (`at` from the record's own time, `name`, `deadline`, `deadline_words`, `sources`: a text holding a JSON list of the source entries, `line_order` and `item_order`: texts holding JSON lists of ids in the order shown), a ScoringLine (`name`, `points` as text, `words`, `source`) and a RequiredItem (`words`, `source`) for each new one, a `LISTED_IN` link from every listed line and item (new and reused) to the new Event, `SUPERSEDES` the replaced Event, and `RECORDED_BY` the Person (one item per name, added if absent).
- **answers**: the Answers (`at`), `ANSWERS_IDEA` the Idea, `ANSWERS_EVENT` the Event, `SUPERSEDES` the replaced list, `RECORDED_BY` the Person, and one Mark (`at`) per mark, linked `MARK_IN` the list, `MARK_THING` its part or step and `MARK_TARGET` its line or item. A mark's id is `mark-` and the first 32 hex characters of the sha256 of the list's id, the thing and the target (`event.mark_id`), so every copy derives the same one.

A line or item stays one item across versions of the event. The old Event keeps its `LISTED_IN` links, so a line that left the list is still the old event's. Every copy that holds the same records ends with the same graph (`compare`), whatever order they arrived in. The same record arriving twice changes nothing.

## What it stops
**Stops:** a helper writing an event or an answers list (every copy accepts one only with the person's passkey signature); a statement for another person; moving a signature to another statement; a changed statement; a reused line or item whose words, points, name or source were changed (one already made is listed unchanged or given a new id); an event that replaces something that is not an Event; a mark whose part is not live under the idea or is not a part, whose step is not a step of a demo of the idea, whose target is of the wrong kind or not in the named event; an answers list that replaces another idea's; a copy without the kinds taking either (it refuses in one plain line).

## What it does not stop
**Does not stop:** everything `docs/passkeys.md` lists for a passkey (a helper that changes what the person sees or signs, a helper on a laptop that holds the owner's key as a plain file, another person who can pass the device check). A person can sign words that are not on the event's page: this statement checks the words are one line of the right size and that a line's name and points are in its own words, and keeps the page's sha256; whether the words are on the page is checked at the draft against the saved paste, not by another copy. A mark says what its signer thinks answers a line; nothing here judges whether it does.

## Tests
`tests/test_event_statements.py` (software passkeys): build and parse round trips and every refusal of each statement, each graph check, reused lines and items (unchanged passes; a changed source, points, name or words is refused), an event signed before any idea exists, two copies that each sign an event or an answers list while apart and end with one graph and agree on `current_event` and `current_answers`, a helper, another person, a bad or moved assertion, a copy without the event's kinds refusing in one line before any passkey, the second copy and a hand-edited record there, replay and rebuild, waiting by `seen`, the `up` operations, the page server's `event-` and `answers-` drafts (challenged and signed as person statements, never counted in New change's "N of M"), every link touching the new kinds being signed with no slip line able to grant any, the newer `kinds/team.toml` only adding to the one at `b7cd6ca`, and a copy made with that older file taking `kinds-upgrade` and then signing an event and an answers list with the same passkey.
