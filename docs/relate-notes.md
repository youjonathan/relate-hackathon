# Relate notes (verified)

Installed: `relate-db==1.3.0` (Python, imported as `relate`), the `relate` command-line program v1.3.0 in `.tools/relate`, `mcp==2.3.0` (Python MCP library, note: version 2 uses snake_case such as `tool.input_schema`, `result.is_error`). Python 3.12 (the newest listed on PyPI for relate-db). Docs: https://relatedb.ai/docs/get-started/install (index of all pages: https://relatedb.ai/docs/llms.txt). The docs say the Python page is "relate-db 1.1.0 / relate 1.3.0" in its title; the installed package reports 1.3.0 from PyPI.

## Install
- The Python package bundles the database engine but NOT the command-line program. The official installer (`curl -sSfL https://relatedb.ai/install.sh | bash`) only writes to `~/.local/bin`. The repo-local route used here: download `relate-darwin-arm64` from https://github.com/relatedb/relate/releases/tag/v1.3.0 into `.tools/relate`, check its sha256 against the release's `SHA256SUMS` (`b1d2d2f5...30bc6`), `chmod +x`. (Signature check of `SHA256SUMS.sig` was not done.)
- The command-line program collects anonymous usage metrics by default and its first run writes `~/.config/relate/state.json`. Set `DO_NOT_TRACK=1` in its environment (https://relatedb.ai/docs/reference/cli/environment-variables). Our scripts do.

## Opening a directory store (checks a, b, c)
- Writer: `relate.connect(path)` where `path` is a folder (created if missing). Use it as a context manager or call `close()`. Keep `read_only=False`.
- Reader: `relate.connect(path, read_only=True)`. Path must already exist. Works while a writer holds the store, but only for a DIRECTORY store (a `.rl` single-file store refuses a reader while a writer holds it). Ref: https://relatedb.ai/docs/guides/operate/two-processes-one-store
- A Python read-only connection is a FROZEN view as of the moment it opened (check a: counts 5 and 5 two seconds apart while the writer kept adding). Reopen to see newer commits (9 then 12). Python has no live-follow option.
- Live following exists only in the command-line program: `--read-only=live` (the `=` is required; `--read-only live` is a usage error).
- Writer lock file: `<store>/.cypherlite.writer`. Killing the writer with SIGTERM without `close()` is survivable here (readers kept working), but the store is only checkpointed on `close()`.

## Transactions (check e)
- `conn.autocommit` defaults to True (each statement commits alone). Set `conn.autocommit = False`, run several `execute` calls, then `conn.commit()` (returns a bookmark like `relate:13`) or `conn.rollback()`. Verified: a 2-statement rollback leaves no trace; inside the transaction its own writes are visible.
- A failed statement inside a transaction poisons it: the next statement raises `OperationalError: semantic error: transaction failed; rollback required`. Always roll back after an error.
- A connection belongs to the thread that opened it (`ProgrammingError`, kind `WrongThread` otherwise).

## Parameters and result shapes
- `conn.execute(statement, {"name": value})` with `$name` in the statement. A missing parameter raises `ProgrammingError: ... ParameterMissing`. Maps, lists, strings and numbers as parameters work (`SET n += $props`).
- `cur.fetchall()` returns `Record`s (dict subclass). `row.to_dict()` keeps full node info (`id`, `element_id` like `4:rl-id:n0`, `labels`, `properties`); `row.data()` gives plain dicts. `cur.stats` gives the 11 counters (`nodes_created`, `relationships_created`, ...).
- MCP `read_cypher` returns JSON text: `{"columns":[...],"columnTypes":[...],"rows":[{...}],"stats":{...},...}`.

## Cypher shapes that work (check e, output in `checks/output/e_cypher_shapes.txt`)
- `CREATE (n:Task {id: $id}) SET n += $props` OK.
- Compare-and-set `MATCH (n:Task {id: $id}) WHERE n.status = $expected SET n.status = $value RETURN count(n) AS c`: returns 1 and changes when it matches, 0 and changes nothing when not. (Alias the count: unaliased the column name is not guaranteed.)
- `MATCH (a {id: $a}), (b {id: $b}) CREATE (a)-[:TOUCHES]->(b)`: creates 1 relationship; if either end is missing it silently creates nothing (no error), so check `cur.stats["relationships_created"]`.
- `MATCH (a {id: $a})-[r:TOUCHES]->(b {id: $b}) DELETE r` OK (`relationships_deleted: 1`).
- `MATCH (n {id: $id}) DETACH DELETE n` OK. Plain `DELETE` of a connected node raises `relate.exceptions.IntegrityError: ConstraintVerificationFailed: DeleteConnectedNode`.
- Labels and neighbours: `MATCH (n {id: $id}) OPTIONAL MATCH (n)-[r]-(m) RETURN labels(n), type(r), CASE WHEN startNode(r) = n THEN 'out' ELSE 'in' END AS direction, m.id, labels(m)` works from both ends.
- A value like `x'}) DETACH DELETE n //` passed as a parameter is stored and read back literally.

## Conflicts (check b)
- Second writer, same process OR another process: `relate.exceptions.OperationalError: storage locked: <store>/.cypherlite.writer`, `kind=StorageError`, `retryable=False`, gql `42000`. Because `retryable` is False, a retry loop must match on the message text ("storage locked") and the class `relate.OperationalError`. Retry loop shown in `checks/b_write_conflict.py` (opened on attempt 9 after the holder exited).
- Embedded Python cannot start two overlapping write transactions on one store: only one writing connection exists, and `:memory:` connections each get their own separate graph. The documented write-write conflict (`write-write conflict`, retryable true, exit code 5) therefore only appears through `relate serve` (HTTP/Bolt/MCP clients sharing one engine). Reproduced with two HTTP transactions on `relate serve --http`: second commit returned 400 `{"code": "42000", "message": "write-write conflict"}`. Ref: https://relatedb.ai/docs/concepts/transactions-and-concurrency, https://relatedb.ai/docs/reference/errors
- For the gatekeeper: being the single writer process already serialises all writes; no write-write conflict will occur inside it.

## MCP server (check c)
- Command: `relate serve --mcp stdio --database <dir> --read-only=live`. Also `--mcp <port>` for HTTP (needs a token file `<store>.auth-token`). Ref: https://relatedb.ai/docs/guides/serve/mcp
- Tools listed when read-only: `read_cypher` (`statement`, optional `parameters`) and `get_schema` (`sample_size`). `write_cypher` exists only on a writable server; on a read-only one calling it gives `unknown tool 'write_cypher'`. A write sent to `read_cypher` is refused (`Only MATCH queries are allowed for read-query`). Refusals are tool results with `is_error=True`.
- With `--read-only=live` a new item written by another process appeared on the second query after the write (the first query right after the write did not yet see it): visibility lags by a fraction of a second. Poll briefly rather than assuming instant.
- Server writes status lines to stderr (`serve: opened the store read-only and following the WAL`); stdout is protocol only. It exits when stdin closes.
- Python client: `mcp.client.stdio.stdio_client(StdioServerParameters(command=..., args=[...], env=...))` then `ClientSession(read, write)`, `await session.initialize()`, `list_tools()`, `call_tool(name, args)`.
- The read-only server writes nothing to the store (`checks/f_readonly_server_writes.py`, outputs `checks/output/f_readonly_server_writes-mac.txt` and `-linux.txt`). It opens `graph/.cypherlite.lock`, `graph/wal/.cypherlite.lock` and the current `graph/wal/NNNNNNNN.log` read only and takes a shared lock on the two lock files (Relate 1.3.0 source: `Wal::open_readonly` opens the log with `VfsOpen::read_only()` and does not trim a torn tail; `lock_existing_shared_readonly` opens a lock file with `read(true)` only; a read-only open runs no checkpoint on shutdown, ADR-0136 and ADR-0306). On the Mac `lsof` says "read only" for all three. On Linux the kernel's open flags (`/proc/PID/fdinfo`) say `O_RDONLY` for all three, but `lsof` run inside Modal's sandbox (gVisor) says "read and write" for them, and for any file opened read only, so the page server's test lets those files by name show as writable and compares the store's bytes instead: the sha256 of every file under `graph/` and the folder listing are the same before and after the reads and after the server's shutdown, by a normal close and by SIGKILL.

## One consistent read across several queries (read-only live)
- The MCP server has no way to read several queries from one moment. Its tools are `read_cypher` (`statement`, `parameters`), `get_schema` and, on a writable store only, `write_cypher`; each takes one statement, and the transport is stateless ("there is no `Mcp-Session-Id`"), so nothing carries from one call to the next. Ref: https://relatedb.ai/docs/guides/serve/mcp. With `--read-only=live` each statement reads the graph as of the last commit before it started ("a running statement keeps the view it pinned", only that one). Ref: https://relatedb.ai/docs/concepts/transactions-and-concurrency.
- The HTTP Query API has managed transactions: `POST /db/<name>/query/v2/tx` begins (201, `transaction.id`), `POST .../tx/<id>` runs one statement, `DELETE .../tx/<id>` rolls back; one statement per request, idle ones expire after 60 seconds. Ref: https://relatedb.ai/docs/reference/server/http/. Checked by hand on 2026-12-06 on a store another process was writing, with `relate serve --http PORT --read-only=live --auth u:p`: inside one transaction a count stayed at 2 while the writer added a node, and a statement outside the transaction read 3. So a read transaction on the HTTP surface is a snapshot, also with `--read-only=live`. No script was saved for this check; it was done by hand.
- Why the page's `ReadOnlyConnection` does not use it: it speaks MCP over stdio, and the snapshot exists only over HTTP. Moving to HTTP means a port and a login for each page server (`relate serve` also takes `--auth none`, which has no login and writes no `<store>.auth-token` file; without `--auth` the server writes `<store>.auth-token` beside the store, which the read-only check says nothing may do). `relate serve` also has a Bolt surface, with its own transactions. So `sorting.sort_version` checks that its answer holds together and reads again instead (`docs/sorting.md`, "Reading while the store changes").

## Other facts and gotchas
- Docs (https://relatedb.ai/docs/reference/limitations) say a directory store is for one process; read-only opens are the sanctioned exception. The whole graph must fit in RAM.
- CLI `relate query --database <dir> --read-only[=live] --mode json "<cypher>"` works one-shot; both flavours saw the writer's latest commit in check a.
- An embedded read-only `relate.connect` makes a reader see data only as of its open: a viewer page that uses Python must reopen per refresh, or go through `relate serve --read-only=live`.

## Write-action shapes (the `properties_set` and `relationships_created` counts are asserted in tests/test_store.py)
- `MATCH (a:`K` {id: $a}), (b:`K2` {id: $b}) MERGE (a)-[r:`T`]->(b)` works: first run `relationships_created: 1`, second run `0` and still one relationship. (A missing end creates nothing and no error.)
- `CREATE (n:`K` {id: $id, created_by: $c}) SET n += $fields` works with an empty `$fields` map.
- `WHERE n.`f` IS NULL SET n.`f` = $value RETURN count(n) AS c` works for an absent property (count 1, `properties_set: 1`). Setting a field to the value it already has still counts as a write (`properties_set: 1`).
- `properties(n)` returns the whole property map as a dict; `labels(n)` a list.
- `conn.rollback()` then `conn.autocommit = True` leaves the connection usable after a failed statement.
