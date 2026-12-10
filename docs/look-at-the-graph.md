# Look at the graph

The README's "Where the data lives" runs the first query below on the committed store `demo/store/graph`. This page has all five, then a sixth about the research notes, on that store or on a copy of your own. Run `./setup` first. On the committed store, set `COPY=demo/store` (as `checks/output/look-at-the-graph-store-2026-12-03.txt` did), so the commands written for `"$COPY/graph"` run there.

`./try` keeps nothing, so keep a copy and open its Relate store with the `relate` program that `./setup` put in `.tools/`.

```
KEEP=1 ./try
```

It prints one line, `kept: <folder>`, on the error stream before the report (for example `kept: /var/folders/fp/.../T/try-mglndxut`). The copy is `<folder>/jonathan` and its Relate store is `<folder>/jonathan/graph`. Set it, and open it read-only:

```
COPY="<folder>/jonathan"       # the folder after "kept:", then /jonathan
export DO_NOT_TRACK=1      # the relate program sends usage metrics otherwise
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (v:Version {id: 'version-jonathan-2'})-[:DROPS]->(d:Choice) RETURN v.sentence AS sentence, d.title AS dropped ORDER BY dropped"
```

```
+----------------------------------------------------------------+--------------------+
| sentence                                                       | dropped            |
+----------------------------------------------------------------+--------------------+
| "You paste earlier copies from the keyboard, not from an app." | "Account sign-in"  |
| "You paste earlier copies from the keyboard, not from an app." | "Background saver" |
+----------------------------------------------------------------+--------------------+
```

That is one link followed: from Jonathan's signed version to the parts it drops. (A third dropped part, "Copy alerts", sits under "Background saver" and is dropped through a second link, `PART_OF`.) The next three queries follow the links to the helpers. Each is a simplified form of a query in `src/gatekeeper/sorting.py`; `./try` prints the full ones.

**Who stops:** helpers whose work serves a dropped part or a part under one (`DROPS`, then `PART_OF` any number of steps down, `SERVES`, `TOOK`).

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (:Version {id: 'version-jonathan-2'})-[:DROPS]->(:Choice)<-[:PART_OF*0..]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) RETURN a.id AS helper, w.title AS work ORDER BY helper"
```

```
+------------------------+-------------------+
| helper                 | work              |
+------------------------+-------------------+
| "agent-emma-claude1"   | "Copy alerts"     |
| "agent-matthew-codex1" | "Sign-in button"  |
| "agent-matthew-codex1" | "Account sign-in" |
+------------------------+-------------------+
```

**Who is warned:** helpers whose work serves a part that needs a dropped part (`NEEDS`).

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (:Version {id: 'version-jonathan-2'})-[:DROPS]->(d:Choice)<-[:NEEDS]-(c:Choice)<-[:SERVES]-(w:Work)<-[:TOOK]-(a:Agent) RETURN a.id AS helper, c.title AS needs, d.title AS dropped ORDER BY helper"
```

```
+---------------------------------+---------------+-------------------+
| helper                          | needs         | dropped           |
+---------------------------------+---------------+-------------------+
| "agent-jonathan-listedopencode" | "Laptop link" | "Account sign-in" |
+---------------------------------+---------------+-------------------+
```

(`agent-jonathan-listedopencode` is the helper Jonathan listed because OpenCode has no hooks, `docs/listed-helpers.md`. `./try` also warns a second helper, because its work changed a file that dropped work also changed: that uses the `CHANGED` link and is in the full query.)

**Who has heard, and when:** a helper hears when a `Heard` record points `OF` the version.

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (a:Agent)-[:HEARD]->(h:Heard)-[:OF]->(:Version {id: 'version-jonathan-2'}) RETURN a.id AS helper, h.at AS heard_at ORDER BY heard_at, helper"
```

```
+------------------------+------------------------+
| helper                 | heard_at               |
+------------------------+------------------------+
| "agent-emma-claude1"   | "2026-11-28T11:02:07Z" |
| "agent-emma-claude2"   | "2026-11-28T11:02:07Z" |
| "agent-matthew-codex2" | "2026-11-28T11:02:07Z" |
| "agent-matthew-codex1" | "2026-11-28T11:08:00Z" |
+------------------------+------------------------+
```

Jonathan signed at 11:02:00 (UTC, as all the example's times are), so `agent-matthew-codex1` heard six minutes late. Four helpers heard; the fifth, the listed one, has no Heard row because it cannot hear. (The store's ids are `agent-emma-claude1`; `./try` prints them as `emma-claude`.) **What the helpers said back:** a Claude Code or Codex helper that has heard a version may record one line in its own words, a `SaidBack` item ([hooks.md](hooks.md), "Saying it back").

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (a:Agent)-[:SAID]->(s:SaidBack)-[:OF]->(:Version {id: 'version-jonathan-2'}) RETURN a.id AS helper, s.at AS said_at, s.line AS line ORDER BY said_at"
```

```
+----------------------+------------------------+-----------------------------------------------------------------------------------------------------------------------------+
| helper               | said_at                | line                                                                                                                        |
+----------------------+------------------------+-----------------------------------------------------------------------------------------------------------------------------+
| "agent-emma-claude1" | "2026-11-28T11:02:19Z" | "Copy alerts went with Background saver, so my task is gone; I am stopping and leaving its files as they are."              |
| "agent-emma-claude2" | "2026-11-28T11:02:24Z" | "Pins stay, but Account sign-in is gone; I am taking the account check out of clipboard.py and keeping pins on the laptop." |
+----------------------+------------------------+-----------------------------------------------------------------------------------------------------------------------------+
```

The two lines are written by the example's script, not by a real helper.

**Which signed changes rest on which research notes, and which notes back a part that was dropped:** a person's signed change cites a note with `BASED_ON`; a helper links a note to a part with `SUPPORTS` ([research.md](research.md)). The query lists every note that a signed version cites or that supports a part some version drops, with the version and the part.

```
.tools/relate --database "$COPY/graph" --read-only --mode table "MATCH (n:ResearchNote) OPTIONAL MATCH (v:Version)-[:BASED_ON]->(n) OPTIONAL MATCH (n)-[:SUPPORTS]->(c:Choice)<-[:DROPS]-(d:Version) WITH n, v, c, d WHERE v IS NOT NULL OR c IS NOT NULL RETURN n.title AS note, v.id AS cited_by, c.title AS backs_dropped_part, d.id AS dropped_by ORDER BY note"
```

```
+----------------------------------------------------------+----------------------+--------------------+------------+
| note                                                     | cited_by             | backs_dropped_part | dropped_by |
+----------------------------------------------------------+----------------------+--------------------+------------+
| "iPhone apps can't read the clipboard in the background" | "version-jonathan-2" | <null>             | <null>     |
+----------------------------------------------------------+----------------------+--------------------+------------+
```

The one note listed is cited by Jonathan's version 2 (the note about iPhone apps not reading the clipboard in the background). No note backs a part version 2 drops: the note about Background saver argues against it (`CONTRADICTS`), so the query's `SUPPORTS` column stays empty. (The example holds 28 notes in all: this entry's own research, the contest's, and the made-up team's. The other 27 are neither cited by a signed change nor linked by `SUPPORTS` to a dropped part, so they are not listed here; `./try` prints all 28.) When you are done, remove the folder that `KEEP=1` kept: `rm -rf "<folder>"`.

The same queries run on the committed `demo/store/graph` without `KEEP=1` (set `COPY` aside and use `--database demo/store/graph`). The commands as written above, and the first query of "Where the data lives", run on `demo/store/graph` at commit `c737674`, with their output: [checks/output/look-at-the-graph-store-2026-12-03.txt](../checks/output/look-at-the-graph-store-2026-12-03.txt). The research query on the committed store, with its output: [checks/output/look-at-the-graph-research-2026-12-05.txt](../checks/output/look-at-the-graph-research-2026-12-05.txt). The five commands run on a `KEEP=1` copy, as run at commit `da05e1a`: [checks/output/look-at-the-graph-2026-12-03.txt](../checks/output/look-at-the-graph-2026-12-03.txt).
