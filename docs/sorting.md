# Sorting a change for each helper

For one signed version, the sorting says what the change means for each Agent (an AI coding helper): stop, warning or carry on, whether it has heard the version, and the path the change travels from the version to it. `src/gatekeeper/sorting.py` holds the queries; `./try` prints the result. The team's kinds and links are in `docs/kinds.md`.

Every query is read-only and starts with `MATCH`, so the page can send it through Relate's read-only server (`read_cypher`) unchanged. Each takes the signed version as the parameter `$v` (a Version's id). `sort_version` needs a current version: a replaced version is refused.

## The questions

Each question below is one named constant in `sorting.py` and one function that runs it on any Relate connection and returns plain dicts.

**Which version is current?** One that no Version replaces. (`CURRENT_VERSIONS`)
```cypher
MATCH (v:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } OPTIONAL MATCH (v)-[:SIGNED_BY]->(s:Person) RETURN v.id AS id, v.sentence AS sentence, v.at AS at, s.name AS signer ORDER BY id
```

**Which choices are live?** A Choice with a PART_OF path (through any parent choices) to a current version, and no current version DROPS it or any choice on that path. (`LIVE_CHOICES`; `top` says the choice is part of the version itself, not of another choice.)
```cypher
MATCH (ch:Choice) WHERE (EXISTS { MATCH (ch)-[:PART_OF*1..]->(cv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(cv) } } AND NOT EXISTS { MATCH (ch)-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(xv) } }) RETURN ch.id AS id, ch.title AS title, EXISTS { MATCH (ch)-[:PART_OF]->(top:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(top) } } AS top ORDER BY id
```

**Which choices are dropped?** The choices the version DROPS, and every choice nested under one by PART_OF. (`DROPPED_CHOICES`)
```cypher
MATCH (:Version {id: $v})-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c:Choice) RETURN DISTINCT c.id AS id, c.title AS title ORDER BY id
```

**Who stops?** An Agent whose Work SERVES a choice that is not live: it has no PART_OF path to a current version, or a current version drops it or a choice on that path. The answer says which version dropped the choice (`dropped_by`), counting back through REPLACES, so a choice dropped by an earlier version still stops its helpers. (`STOPS`)
```cypher
MATCH (a:Agent)-[:TOOK]->(w:Work)-[:SERVES]->(c:Choice) WHERE NOT (EXISTS { MATCH (c)-[:PART_OF*1..]->(cv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(cv) } } AND NOT EXISTS { MATCH (c)-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(xv) } }) OPTIONAL MATCH p = (:Version {id: $v})-[:REPLACES*0..]->(dv:Version)-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c) RETURN a.id AS agent, w.id AS work, c.id AS choice, dv.id AS dropped_by, [n IN nodes(p) | {id: n.id, kind: labels(n)[0], name: coalesce(n.title, n.name, n.path, n.id)}] + [{id: w.id, kind: 'Work', name: w.title}, {id: a.id, kind: 'Agent', name: a.name}] AS items, [r IN relationships(p) | {link: type(r), from: startNode(r).id, to: endNode(r).id}] + [{link: 'SERVES', from: w.id, to: c.id}, {link: 'TOOK', from: a.id, to: w.id}] AS links ORDER BY agent, work, choice, dropped_by
```

**Who is warned, by a shared file?** An Agent whose Work serves a live choice and CHANGED a File that a Work serving a choice that is not live also CHANGED. The answer names the file. (`WARNINGS_SHARED_FILE`)
```cypher
MATCH (dw:Work)-[:SERVES]->(dc:Choice) WHERE NOT (EXISTS { MATCH (dc)-[:PART_OF*1..]->(cv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(cv) } } AND NOT EXISTS { MATCH (dc)-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(xv) } }) MATCH (dw)-[:CHANGED]->(f:File)<-[:CHANGED]-(w:Work)<-[:TOOK]-(a:Agent) MATCH (w)-[:SERVES]->(lc:Choice) WHERE w <> dw AND (EXISTS { MATCH (lc)-[:PART_OF*1..]->(cv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(cv) } } AND NOT EXISTS { MATCH (lc)-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(xv) } }) OPTIONAL MATCH p = (:Version {id: $v})-[:REPLACES*0..]->(dv:Version)-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(dc)<-[:SERVES]-(dw)-[:CHANGED]->(f)<-[:CHANGED]-(w)<-[:TOOK]-(a) RETURN a.id AS agent, w.id AS work, lc.id AS choice, f.path AS file, dw.title AS dropped_work, dc.id AS dropped_choice, dc.title AS dropped_title, dv.id AS dropped_by, [n IN nodes(p) | {id: n.id, kind: labels(n)[0], name: coalesce(n.title, n.name, n.path, n.id)}] AS items, [r IN relationships(p) | {link: type(r), from: startNode(r).id, to: endNode(r).id}] AS links ORDER BY agent, work, file, dropped_choice, dropped_by
```

**Who is warned, by a need?** An Agent whose Work serves a live choice that NEEDS (through any number of NEEDS links) a choice that is not live. The answer names the needed choice. (`WARNINGS_NEEDS`)
```cypher
MATCH (dc:Choice)<-[:NEEDS*1..]-(lc:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) WHERE NOT (EXISTS { MATCH (dc)-[:PART_OF*1..]->(cv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(cv) } } AND NOT EXISTS { MATCH (dc)-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(xv) } }) AND (EXISTS { MATCH (lc)-[:PART_OF*1..]->(cv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(cv) } } AND NOT EXISTS { MATCH (lc)-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(xv) } }) OPTIONAL MATCH p = (:Version {id: $v})-[:REPLACES*0..]->(dv:Version)-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(dc)<-[:NEEDS*1..]-(lc)<-[:SERVES]-(w)<-[:TOOK]-(a) RETURN a.id AS agent, w.id AS work, lc.id AS choice, lc.title AS choice_title, dc.id AS needed, dc.title AS needed_title, dv.id AS dropped_by, [n IN nodes(p) | {id: n.id, kind: labels(n)[0], name: coalesce(n.title, n.name, n.path, n.id)}] AS items, [r IN relationships(p) | {link: type(r), from: startNode(r).id, to: endNode(r).id}] AS links ORDER BY agent, work, needed, dropped_by
```

**Who carries on?** An Agent whose Work serves a live choice. A Work with a warning is a warning, not a carry on. (`CARRY_ON`)
```cypher
MATCH p = (:Version {id: $v})<-[:PART_OF*1..]-(lc:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) WHERE (EXISTS { MATCH (lc)-[:PART_OF*1..]->(cv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(cv) } } AND NOT EXISTS { MATCH (lc)-[:PART_OF*0..]->(:Choice)<-[:DROPS]-(xv:Version) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(xv) } }) RETURN a.id AS agent, w.id AS work, lc.id AS choice, [n IN nodes(p) | {id: n.id, kind: labels(n)[0], name: coalesce(n.title, n.name, n.path, n.id)}] AS items, [r IN relationships(p) | {link: type(r), from: startNode(r).id, to: endNode(r).id}] AS links ORDER BY agent, work, choice
```

**Who has heard it?** An Agent has heard the version when it HEARD a Heard item that is OF the version; the answer gives that item's `at`. With no such item the Agent has not heard. (`HEARD`)
```cypher
MATCH (a:Agent) OPTIONAL MATCH (a)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: $v}) RETURN a.id AS agent, count(h) > 0 AS heard, max(h.at) AS at ORDER BY agent
```

**What is each Agent's work?** Every Agent with each Work it TOOK and the choices that Work SERVES. (`WORKS`)
```cypher
MATCH (a:Agent) OPTIONAL MATCH (a)-[:TOOK]->(w:Work) OPTIONAL MATCH (w)-[:SERVES]->(c:Choice) RETURN a.id AS agent, a.name AS agent_name, a.tool AS tool, w.id AS work, w.title AS work_title, c.id AS choice, c.title AS choice_title ORDER BY agent, work, choice
```

## Putting the answers together

- An Agent with several Works gets the most serious answer (stop, then warning, then carry on), and every Work is listed under it.
- Stop and warning are measured against what is live, not only against what this version drops. The same rule serves the real version and the preview.
- A Work that serves a choice with no Choice at all has no answer. It is counted as not sorted.
- The path of the light is the items and links in order from the version to the Agent, each link with its real direction. Stop paths run from the version back through REPLACES (none, when the version itself drops the choice) to the version that DROPS the choice, then through DROPS and any PART_OF to the Work and the Agent. Warning paths run through the shared File or the NEEDS chain. Carry-on paths run through the kept choice's PART_OF to the version. With several paths the shortest is shown, ties broken by item ids, so the answer is the same every time.

## The example

Maya, Theo and Priya's volunteer shift app (`src/gatekeeper/team_example.py`). Version 2, signed by Maya, "by text message; no app for volunteers", drops "calendar view" and "Google sign-in". "drag-to-swap" is nested under "calendar view", so it goes too.

| Agent | Answer | Why | Heard version 2 |
| --- | --- | --- | --- |
| Priya's first Claude Code helper | stop | its work serves "drag-to-swap", which is dropped | yes, 2026-11-28T11:02:07Z |
| Theo's first Codex helper | stop | its work serves "Google sign-in", which is dropped | no |
| Priya's second Claude Code helper | warning | its work changed `app.py`, which work for the dropped "drag-to-swap" and "Google sign-in" also changed | yes, 2026-11-28T11:02:07Z |
| Maya's OpenCode helper | warning | "reminders" needs "Google sign-in", which is dropped | yes, 2026-11-28T11:02:07Z |
| Theo's second Codex helper | carry on | its work serves "shift matching", which is kept | yes, 2026-11-28T11:02:07Z |

The times in the example are scripted.

## Coverage

Every report says how much it covers: `5 of 5 helpers with work sorted; 4 of 5 have heard version 2`. The first number counts Agents with a Work that got an answer, the second those that HEARD the version. The counts are in `coverage` (`with_work`, `sorted`, `heard`).

## The "what if" preview

`what_if(conn, current_id, sentence, drop_ids)` answers "what would this change do?" without making it. It sets `conn.autocommit = False`, so the changes form one batch. In the batch it adds a draft Version (`draft-version`) with the sentence, a REPLACES link to the current version, a PART_OF link from each choice of the current version that stays, and a DROPS link to each choice that goes. It runs the same sorting for the draft, then rolls the batch back, also after an error, and sets `autocommit` back to true. The graph is the same afterwards: `tests/test_sorting.py` compares every node and link before and after. The draft drops only the choices named. Nobody has heard the draft, so every Agent is not heard.

`./try whatif` asks which choices go and for a sentence; `./try whatif --drop NAME ... --sentence TEXT` takes them as arguments. Both print the report for the draft and say that nothing was saved.

### The example as a preview: drop the dashboard

`./try whatif --drop dashboard --sentence "..."` sorts all five helpers (coverage `5 of 5 helpers with work sorted; 0 of 5 have heard the draft`):

| Agent | Answer | Why |
| --- | --- | --- |
| Priya's first Claude Code helper | stop | "drag-to-swap", dropped by version 2; path `draft -REPLACES-> version 2 -DROPS-> calendar view <-PART_OF- drag-to-swap <-SERVES- work <-TOOK- helper` |
| Theo's first Codex helper | stop | "Google sign-in", dropped by version 2 |
| Priya's second Claude Code helper | stop | "dashboard", dropped by this draft |
| Maya's OpenCode helper | warning | "reminders" needs "Google sign-in", dropped by version 2 |
| Theo's second Codex helper | carry on | "shift matching" is part of the draft, and its work changed only `tables.py`, which no work for a choice that is not live changed |
