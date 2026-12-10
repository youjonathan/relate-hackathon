# Sorting a change for each helper

For one signed version, the sorting says what the change means for each Agent (an AI coding helper): stop, warning or carry on, whether it has heard the version, and the path the change travels from the version to it. `src/gatekeeper/sorting.py` holds the queries; `./try` prints the result. The team's kinds and links are in `docs/kinds.md`.

Every query is read-only and starts with `MATCH`, so the page can send it through Relate's read-only server (`read_cypher`) unchanged. The queries that look at one signed version take its id as `$v`; the others take the ids they work on (`$live`, `$frontier`) from an earlier answer. `sort_version` needs a current version: a replaced version is refused.

## The rules

- A version is **current** when no Version replaces it. An idea can have several current versions (a fork).
- A part is **live** under a current version when a PART_OF path reaches that version and the version drops neither the part nor any part on that path. A part may be nested under several parent parts. It is live when it is live under at least one current version. Every other part is **not live**.
- **Stop:** an Agent whose Work serves a part that is not live.
- **Warning (a):** an Agent whose Work serves a live part and CHANGED a File that a Work serving a part that is not live also CHANGED. The answer names the file.
- **Warning (b):** an Agent whose Work serves a live part that NEEDS, through any number of NEEDS links, a part that is not live. The answer names the needed part.
- **Carry on:** an Agent whose Work serves a live part with no warning.
- An Agent with several Works gets the most serious answer (stop, then warning, then carry on), and every Work is listed under it. A Work that several Agents TOOK is listed under each of them, and each is sorted.
- A Work that serves no part has no answer; an Agent with only such Works is the one kind of Agent that is not sorted.

## The questions

Each question below is one named constant in `sorting.py` and one function that runs it on any Relate connection and returns plain dicts. Nothing lists paths over PART_OF, REPLACES or NEEDS. Each of those is followed one link at a time: a one-link query is run, then run again on the items just found, until nothing new turns up. Every item found keeps the item it was first found through (nearest first, ties broken by ids), and the shortest path is rebuilt from those parents. The report says how many times the live-parts and needs queries ran.

**Which version is current?** (`CURRENT_VERSIONS`)
```cypher
MATCH (v:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) RETURN v.id AS id, v.sentence AS sentence, v.at AS at, s.name AS signer ORDER BY id
```

**Which parts are live, and under which current version?** Start from the version and run `LIVE_STEP` on the parts just found: a part found is PART_OF one of them and is not dropped by the version. A part nested under several parents is found once, through the nearest. `top` says the part is part of the version itself. (`LIVE_STEP`, run by `live_under` for each current version)
```cypher
MATCH (c:Choice)-[:PART_OF]->(p) WHERE p.id IN $frontier AND NOT EXISTS { MATCH (:Version {id: $v})-[:DROPS]->(c) } RETURN DISTINCT c.id AS id, c.title AS title, p.id AS parent ORDER BY id, parent
```

**Which parts are not live?** Every part whose id is not in `$live`. (`NON_LIVE_CHOICES`)
```cypher
MATCH (c:Choice) WHERE NOT c.id IN $live RETURN c.id AS id, c.title AS title ORDER BY id
```

**Which parts does the version drop?** The parts it DROPS (`DROPS_OF`) and, one link at a time, every part nested under one (`DROPPED_STEP`). The report's "It drops" line lists only those that are not live after the version: a part still part of a kept part is not listed. (`dropped_choices`)
```cypher
MATCH (u:Version {id: $v})-[:DROPS]->(d:Choice) RETURN d.id AS id, d.title AS title, u.id AS parent ORDER BY id
```

```cypher
MATCH (c:Choice)-[:PART_OF]->(p:Choice) WHERE p.id IN $frontier RETURN DISTINCT c.id AS id, c.title AS title, p.id AS parent ORDER BY id, parent
```

**What does each Agent work on?** Every Agent with each Work it TOOK and the parts that Work SERVES. (`WORKS`)
```cypher
MATCH (a:Agent) WHERE (a.tool IS NULL OR (a.tool <> 'crew' AND a.tool <> 'talk box')) OPTIONAL MATCH (a)-[:TOOK]->(w:Work) OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) RETURN a.id AS agent, a.name AS agent_name, a.tool AS tool, w.id AS work, w.title AS work_title, c.id AS choice, c.title AS choice_title ORDER BY agent, work, choice
```

**Who stops?** (`STOPS`)
```cypher
MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) WHERE NOT c.id IN $live AND (a.tool IS NULL OR (a.tool <> 'crew' AND a.tool <> 'talk box')) RETURN a.id AS agent, w.id AS work, c.id AS choice ORDER BY agent, work, choice
```

**Who carries on?** (`CARRY_ON`)
```cypher
MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) WHERE c.id IN $live AND (a.tool IS NULL OR (a.tool <> 'crew' AND a.tool <> 'talk box')) RETURN a.id AS agent, w.id AS work, c.id AS choice ORDER BY agent, work, choice
```

**Who is warned, by a shared file?** Two reads and no path search. The first gives each file that work for a part that is not live changed, with those parts and Works; the second gives one row per Agent, Work and file for each Work serving a live part. A row of the second whose file is in the first is a warning, and it names the file. (`FILES_OF_NON_LIVE`, `FILES_OF_LIVE`)
```cypher
MATCH (dw:Work)-[:SERVES]->(dc:Choice) WHERE NOT dc.id IN $live MATCH (dw)-[:CHANGED]->(f:File) WITH f, dc, dw ORDER BY f.id, dc.id, dw.id RETURN f.id AS file_id, collect(DISTINCT [dc.id, dw.id, dw.title]) AS dropped ORDER BY file_id
```

```cypher
MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(lc:Choice) WHERE lc.id IN $live AND (a.tool IS NULL OR (a.tool <> 'crew' AND a.tool <> 'talk box')) MATCH (w)-[:CHANGED]->(f:File) RETURN a.id AS agent, w.id AS work, lc.id AS choice, f.id AS file_id, f.path AS file ORDER BY agent, work, file_id
```

**Who is warned, by a need?** `NEEDS_STEP` is run on the parts that are not live, then on the parts it finds, and so on. A live part found this way is a warning, and the part it needs first leads back along the shortest chain. (`NEEDS_STEP`)
```cypher
MATCH (x:Choice)-[:NEEDS]->(y:Choice) WHERE y.id IN $frontier RETURN DISTINCT x.id AS id, x.title AS title, y.id AS parent ORDER BY id, parent
```

**Who has heard it?** An Agent has heard the version when it HEARD a Heard item that is OF the version; the answer gives that item's `at`. With no such item the Agent has not heard. (`HEARD`)
```cypher
MATCH (a:Agent) WHERE (a.tool IS NULL OR (a.tool <> 'crew' AND a.tool <> 'talk box')) OPTIONAL MATCH (a)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: $v}) RETURN a.id AS agent, count(h) > 0 AS heard, max(h.at) AS at ORDER BY agent
```

## How a part went out, and the paths

The path of the light is the items and links in order from the version to the Agent, each link with its real direction. With several paths the shortest is shown, ties broken by item ids, so the answer is the same every time. Every stopped or warned Agent has a path; if one really cannot be found the report prints "(no path found)".

- `REPLACES_STEP` walks the versions back from each current version, one REPLACES link at a time. A version that replaces two versions (how a person settles a fork) is followed along both.
```cypher
MATCH (n:Version)-[:REPLACES]->(o:Version) WHERE n.id IN $frontier RETURN DISTINCT o.id AS id, o.id AS title, n.id AS parent ORDER BY id, parent
```

- Walking back from the current version, each version u is asked two things in order. Was the part live under u (`LIVE_STEP` for u)? If so and u is not the current version, the part was **left out** of the version that replaced u. If not, did u drop it or a part above it (`DROPS_OF`, `DROPPED_STEP` for u)? If so, u dropped it. A drop by a version under which the part was still live is never the reason, and neither is a drop that a later version undid. The line says "dropped by version 2" (or "dropped by this draft") or "left out of version N".
- A left-out part is not live, its Agent stops, and its path runs from the version back through REPLACES to the last version the part was live under, then down to the part.
- A stop path runs through DROPS (after any REPLACES) and any PART_OF to the Work and the Agent. A shared-file path runs through the dropped part's Work, the File, and the live Work. A needs path runs through the NEEDS chain. A carry-on path runs from the current version through the kept part's PART_OF to the Work and the Agent. The paths are built once per Agent from the parents the spreads kept.

## A fork

When more than one version is current, no version replaces them and a person must pick one. The report starts with the current versions and their signers and says so. A helper stops only if its part is live under no current version. The sorting is for the version asked about; a carry-on path starts at the current version under which the part is live.

## The example

Jonathan, Matthew and Emma's Clipboard (`src/gatekeeper/team_example.py`). Version 2, signed by Jonathan, "You paste earlier copies from the keyboard, not from an app.", drops "Background saver" and "Account sign-in". "Copy alerts" is nested under "Background saver", so it is dropped with it.

| Agent | Answer | Why | Heard version 2 |
| --- | --- | --- | --- |
| emma-claude | stop | its work serves "Copy alerts", dropped by version 2 | yes, 2026-11-28T11:02:07Z |
| matthew-codex-1 | stop | its work serves "Account sign-in", dropped by version 2 | yes, 2026-11-28T11:08:00Z (late) |
| emma-claude-2 | warning | its work changed `clipboard.py`, which work for the dropped "Copy alerts" and "Account sign-in" also changed | yes, 2026-11-28T11:02:07Z |
| jonathan-opencode | warning | "Laptop link" needs "Account sign-in", dropped by version 2 | cannot hear: All-Nighter has no hooks for OpenCode |
| matthew-codex-2 | carry on | its work serves "History", which is kept | yes, 2026-11-28T11:02:07Z |

The times in the example are scripted. Version 2 is signed at 11:02:00; three helpers hear it at 11:02:07 and matthew-codex-1 at 11:08:00; jonathan-opencode cannot hear (its program has no hooks, `docs/listed-helpers.md`), so it never hears it.

`./try` also prints a HEARD LATE section after NOT HEARD: the helpers that heard the version 30 seconds or more after it was signed (the same 30 seconds the app's Graph screen uses to turn a line amber), each with the time it heard and how long after the change, and the `HEARD` query behind it. In the example it reads `HEARD LATE version 2: 1 of 5 helpers`, then `matthew-codex-1: heard at 11:08:00, 6 min after the change`. Times are UTC, as in every report. With no late helper the section says `nobody`, as NOT HEARD does.

## Coverage

Every report says how much it covers: `5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear`. The first number counts Agents with a Work that got an answer, the second those that HEARD the version, the last those that cannot hear (listed, or a program with no hooks; they are never counted as not heard). The counts are in `coverage` (`with_work`, `sorted`, `heard`). An Agent whose `tool` is `crew` (a research crew job, `docs/crew.md`) or `talk box` (the talk box's own Agent, `docs/decided.md`) is not a helper (`sorting.NON_HELPER_TOOLS`): every question above and every count skips it, so neither is ever one that "has not heard".

## Reading while the store changes

`sort_version` asks many questions one after the other. Through the page server's live read-only connection each question sees every commit `up` has made by then, so two questions can be answered from different moments (Relate gives one consistent read across several queries only over its HTTP surface, `docs/relate-notes.md`). A Work taken between the question that lists the Works and the one that lists the stops would otherwise be an id the first question never read.

`sort_version` therefore checks its answer before it returns it. Every Work, Agent and Choice it names must have been read by the question that lists it, the version asked about must still be current, and the current versions read at the end must be the ones it sorted against. When one check fails it reads everything again, at most 3 times in all; then it raises `SortingChanged` (never a `KeyError`). On a store nothing is writing to, the check passes the first time and the answer is the same as before; the only cost is one more read of the current versions. `up` reads on its own connection between writes, so for it the check never fails. The check only confirms that every item the answer names was read, so a link written between two reads, between items already read, would not be caught. Today's write paths do not write such a link: a claim writes the Work, then SERVES, then TOOK, and received records apply in each sender's order.

The page's own sorting (`web/answers/sorting.js`) runs in one thread on an in-memory store that nothing writes to while it reads, so it cannot see this and has no check.

## The "what if" preview

`what_if(conn, current_id, sentence, drop_ids)` answers "what would this change do?" without making it. It sets `conn.autocommit = False`, so the changes form one batch. In the batch it adds a draft Version (`draft-version`) with the sentence, a REPLACES link to the current version, a PART_OF link from each part of the current version that is kept, a DROPS link to every part the current version already drops (so a draft that drops nothing new answers exactly as the version does, and those stop lines still name the version that dropped them), and a DROPS link to each part that is dropped. The draft takes only the parts of that version itself (those with a PART_OF path to it), never another current version's, and refuses to drop a part that is not that version's. It runs the same sorting for the draft, then rolls the batch back, also after an error, and sets `autocommit` back to true. The graph is the same afterwards: `tests/test_sorting.py` compares every node and link before and after.

The report's "It drops" line for the draft lists only the parts named. Parts that went out with an earlier version are still not live, so their Agents still stop (the line says which version dropped them). Nobody has heard the draft, so every Agent is not heard.

`./try whatif` asks which parts are dropped and for a sentence; `./try whatif --drop NAME ... --sentence TEXT` takes them as arguments. Both print the report for the draft and say that nothing was saved.

### The example as a preview: drop Pins

`./try whatif --drop pins --sentence "..."` sorts all five helpers (coverage `5 of 5 helpers with work sorted; 0 of 5 have heard the draft; 1 cannot hear`):

| Agent | Answer | Why |
| --- | --- | --- |
| emma-claude | stop | "Copy alerts", dropped by version 2; path `draft -REPLACES-> version 2 -DROPS-> Background saver <-PART_OF- Copy alerts <-SERVES- work <-TOOK- helper` |
| matthew-codex-1 | stop | "Account sign-in", dropped by version 2 |
| emma-claude-2 | stop | "Pins", dropped by this draft |
| jonathan-opencode | warning | "Laptop link" needs "Account sign-in", dropped by version 2 |
| matthew-codex-2 | carry on | "History" is part of the draft, and its work changed only `store.py`, which no work for a part that is not live changed |
