# How All-Nighter uses Relate, in detail

## What the graph holds

The problem: when someone changes their mind, an agent keeps building the old thing, and nobody can see who has heard. The story used throughout is a small team: Jonathan, Matthew and Emma are building Clipboard, an app that keeps everything you copy on your iPhone so you can paste it again later. Their agents (Claude Code, Codex, OpenCode) each work on one task. Jonathan changes his mind, and the question is who needs to know, and what it means for each of them.

The relationships that carry the answer: a signed version (one statement of the plan) drops parts; a part (one piece of the product) sits under or needs another part; an agent's work serves a part; an agent took that work; and an agent heard the version (or has not).

## Why a graph, and the mode

Why a graph: each answer is a path through the graph, such as `version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude`, found by a read-only Cypher query that `./try` prints beside each answer. A part dropped deep in the tree still reaches the right agent, because the query follows `PART_OF`.

Every laptop keeps its own plan in a Relate graph store, a directory on disk, and one program, the gatekeeper, is the only thing that writes to it. The gatekeeper checks each request from an agent, writes it and keeps a signed record. The app's page reads the same store while the gatekeeper holds it.

- Mode: directory
- Why this mode:
  - The gatekeeper is the only writer (`src/gatekeeper/store.py`). The app's page reads the same store live through Relate's read-only server (`relate serve --mcp stdio --read-only=live`, `src/gatekeeper/pagedata.py`) while the gatekeeper holds it.
  - A reader can open a directory store while its writer holds it. A single-file `.rl` store refuses a reader while a writer holds it: [relate-notes.md](relate-notes.md), "Opening a directory store" (the directory half is checked in [checks/output/a_writer_and_readers.txt](../checks/output/a_writer_and_readers.txt)), and Relate's page [choose a store layout](https://relatedb.ai/docs/guides/storage/choose-a-store-layout), which says "a `--read-only` open of a directory works beside its writer, and a `.rl` file refuses it".
  - Each laptop keeps its own store, so there is nothing to host.
- What the graph models: the links on that path (`DROPS`, `PART_OF`, `SERVES`, `TOOK`), plus `NEEDS` (a part needs another), `REPLACES` (a version replaces an earlier one), `SIGNED_BY`, `CHANGED` (a file the work changed), `HEARD` (an agent heard a version), `SAID` (what it said back), and `BASED_ON` and `SUPPORTS` (research notes). The rest (103 links, 62 kinds) are in `kinds/team.toml`, the file that says what kinds of item exist and which links are allowed.

## Where the data lives, and the queries

The README's query, which follows `PART_OF` from each dropped part down to the agents whose work serves it:

```
.tools/relate --database demo/store/graph --read-only --mode table "MATCH (v:Version {id: 'version-jonathan-2'})-[:DROPS]->(d:Choice)<-[:PART_OF*0..]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) RETURN d.title AS dropped, c.title AS part, w.title AS work, a.name AS agent ORDER BY agent, work"
```

`demo/store/graph` is the played example's Relate store, committed in this repo. `demo/store/make_store.py` makes it again, and a test keeps it in step with the saved example. After `./setup`, this runs on it (more queries, and a copy of your own: [look-at-the-graph.md](look-at-the-graph.md)):

```
export DO_NOT_TRACK=1
.tools/relate --database demo/store/graph --read-only --mode table "MATCH (v:Version {id: 'version-jonathan-2'})-[:DROPS]->(d:Choice) RETURN v.sentence AS sentence, d.title AS dropped ORDER BY dropped"
```

```
+----------------------------------------------------------------+--------------------+
| sentence                                                       | dropped            |
+----------------------------------------------------------------+--------------------+
| "You paste earlier copies from the keyboard, not from an app." | "Account sign-in"  |
| "You paste earlier copies from the keyboard, not from an app." | "Background saver" |
+----------------------------------------------------------------+--------------------+
```

That is one link followed, from Jonathan's signed version to the parts it drops (a third dropped part, "Copy alerts", sits under "Background saver" and is dropped through `PART_OF`).

The research notes are in the same store. This query lists the notes a signed change cites and the notes that back a part some version dropped (in the saved example the table has one row: the note that version 2 cites. No note backs a dropped part):

```
.tools/relate --database demo/store/graph --read-only --mode table "MATCH (n:ResearchNote) OPTIONAL MATCH (v:Version)-[:BASED_ON]->(n) OPTIONAL MATCH (n)-[:SUPPORTS]->(c:Choice)<-[:DROPS]-(d:Version) WITH n, v, c, d WHERE v IS NOT NULL OR c IS NOT NULL RETURN n.title AS note, v.id AS cited_by, c.title AS backs_dropped_part, d.id AS dropped_by ORDER BY note"
```

```
+----------------------------------------------------------+----------------------+--------------------+------------+
| note                                                     | cited_by             | backs_dropped_part | dropped_by |
+----------------------------------------------------------+----------------------+--------------------+------------+
| "iPhone apps can't read the clipboard in the background" | "version-jonathan-2" | <null>             | <null>     |
+----------------------------------------------------------+----------------------+--------------------+------------+
```

The same store holds one scripted research crew run (agents that read sources and save notes) with its checks and questions, Jonathan's signed answer to one question, and twelve notes about this repository's own entry, each titled "This entry:" and kept apart from the made-up team (what is scripted, made up and real is in [example.md](example.md)). On a real laptop each copy's store (a copy is one laptop's folder with its graph, change log and keys) is `<copy folder>/graph` ([gatekeeper.md](gatekeeper.md)).
