# Look at the graph

The README's "Where the data lives" runs the first query below on the committed store `demo/store/graph`. This page has all five, on that store or on a copy of your own. Run `./setup` first. On the committed store, set `COPY=demo/store` (as `checks/output/look-at-the-graph-store-2026-12-03.txt` did), so the commands written for `"$COPY/graph"` run there.

`./try` keeps nothing, so keep a copy and open its Relate store with the `relate` program that `./setup` put in `.tools/`.

```
KEEP=1 ./try
```

It prints one line, `kept: <folder>`, on the error stream before the report (for example `kept: /var/folders/fp/.../T/try-mglndxut`). The copy is `<folder>/maya` and its Relate store is `<folder>/maya/graph`. Set it, and open it read-only:

```
COPY="<folder>/maya"       # the folder after "kept:", then /maya
export DO_NOT_TRACK=1      # the relate program sends usage metrics otherwise
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (v:Version {id: 'version-maya-2'})-[:DROPS]->(d:Choice) RETURN v.sentence AS sentence, d.title AS dropped ORDER BY dropped"
```

```
+------------------------------------------------------+------------------+
| sentence                                             | dropped          |
+------------------------------------------------------+------------------+
| "Volunteers sign up by text message, not in an app." | "Calendar view"  |
| "Volunteers sign up by text message, not in an app." | "Google sign-in" |
+------------------------------------------------------+------------------+
```

That is one link followed: from Maya's signed version to the parts it drops. (A third dropped part, "Drag-to-swap", sits under "Calendar view" and is dropped through a second link, `PART_OF`.) The next three queries follow the links to the helpers. Each is a simplified form of a query in `src/gatekeeper/sorting.py`; `./try` prints the full ones.

**Who stops:** helpers whose work serves a dropped part or a part under one (`DROPS`, then `PART_OF` any number of steps down, `SERVES`, `TOOK`).

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (:Version {id: 'version-maya-2'})-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) RETURN a.id AS helper, w.title AS work ORDER BY helper"
```

```
+-----------------------+------------------+
| helper                | work             |
+-----------------------+------------------+
| "agent-priya-claude1" | "Drag-to-swap"   |
| "agent-theo-codex1"   | "Google sign-in" |
+-----------------------+------------------+
```

**Who is warned:** helpers whose work serves a part that needs a dropped part (`NEEDS`).

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (:Version {id: 'version-maya-2'})-[:DROPS]->(d:Choice)<-[:NEEDS]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) RETURN a.id AS helper, c.title AS needs, d.title AS dropped ORDER BY helper"
```

```
+-----------------------+-------------+------------------+
| helper                | needs       | dropped          |
+-----------------------+-------------+------------------+
| "agent-maya-opencode" | "Reminders" | "Google sign-in" |
+-----------------------+-------------+------------------+
```

(`./try` also warns a second helper, because its work changed a file that dropped work also changed: that uses the `CHANGED` link and is in the full query.)

**Who has heard, and when:** a helper hears when a `Heard` record points `OF` the version.

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: 'version-maya-2'}) RETURN a.id AS helper, h.at AS heard_at ORDER BY heard_at, helper"
```

```
+-----------------------+------------------------+
| helper                | heard_at               |
+-----------------------+------------------------+
| "agent-maya-opencode" | "2026-11-28T11:02:07Z" |
| "agent-priya-claude1" | "2026-11-28T11:02:07Z" |
| "agent-priya-claude2" | "2026-11-28T11:02:07Z" |
| "agent-theo-codex2"   | "2026-11-28T11:02:07Z" |
| "agent-theo-codex1"   | "2026-11-28T11:08:00Z" |
+-----------------------+------------------------+
```

Maya signed at 11:02:00 (UTC, as all the example's times are), so `agent-theo-codex1` heard six minutes late. (The store's ids are `agent-priya-claude1`; `./try` prints them as `priya-claude`.) **What the helpers said back:** a Claude Code or Codex helper that has heard a version may record one line in its own words, a `SaidBack` item ([hooks.md](hooks.md), "Saying it back").

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(:Version {id: 'version-maya-2'}) RETURN a.id AS helper, s.at AS said_at, s.line AS line ORDER BY said_at"
```

```
+-----------------------+------------------------+----------------------------------------------------------------------------------------------------------------------------------------+
| helper                | said_at                | line                                                                                                                                   |
+-----------------------+------------------------+----------------------------------------------------------------------------------------------------------------------------------------+
| "agent-priya-claude1" | "2026-11-28T11:02:19Z" | "Drag-to-swap went with Calendar view, so my task is gone; I am stopping and leaving its files as they are."                           |
| "agent-priya-claude2" | "2026-11-28T11:02:24Z" | "The dashboard stays, but Google sign-in is gone; I am taking the sign-in check out of app.py and listing volunteers by phone number." |
+-----------------------+------------------------+----------------------------------------------------------------------------------------------------------------------------------------+
```

The two lines are written by the example's script, not by a real helper. When you are done, remove the folder that `KEEP=1` kept: `rm -rf "<folder>"`.

The same queries run on the committed `demo/store/graph` without `KEEP=1` (set `COPY` aside and use `--database demo/store/graph`). The commands as written above, and the first query of "Where the data lives", run on `demo/store/graph` at commit `c737674`, with their output: [checks/output/look-at-the-graph-store-2026-12-03.txt](../checks/output/look-at-the-graph-store-2026-12-03.txt). The five commands run on a `KEEP=1` copy, as run at commit `da05e1a`: [checks/output/look-at-the-graph-2026-12-03.txt](../checks/output/look-at-the-graph-2026-12-03.txt).
