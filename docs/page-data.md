# The page's data

The app's screens read a data layer that has no look in it: `src/gatekeeper/pagedata.py` answers questions about one copy folder, and `src/gatekeeper/pageserver.py` hands the answers out as JSON on the laptop. No screen is built yet.

## How it reads

The data layer starts Relate's live read-only server (`relate serve --mcp stdio --database DIR/graph --read-only=live`, with `DO_NOT_TRACK=1`) as a child process and sends every query through it. The server refuses anything but `MATCH`, so the store is never opened for writing and no file is written. The connection (`ReadOnlyConnection`) has `execute(statement, params)`, so the functions in `sorting.py` run over it unchanged. The server follows the gatekeeper's writes live and lags by a fraction of a second, so a change shows on a read made a moment later. The child process ends when the data layer closes (`close()`, or leaving a `with` block).

The change log is read only: `changes.jsonl` is split on newline, a last line without its newline is ignored (as the gatekeeper's reader does), and a line that is not a log entry is counted and skipped.

Every answer has a `coverage` line saying how much it covers.

## The data layer (`PageData(copy_dir)`)

- `copies()`: this copy's name (from `copy.toml`), its kinds file's name, its own newest record time, and for each other copy it has read records from: the copy's name, the highest record number read, the time of the newest record received from it (`newest_record_at`, the record's own time) and when it was last received (`last_received_at`). Covers all log entries.
- `changes()`: every version, newest first: id, sentence, reason, signer (or none), time, the versions it replaces, whether it is current, its idea, and whether that idea has more than one current version (a fork). Covers all versions. A version with no time sorts after the ones that have one.
- `change(version_id)`: the sorting of `docs/sorting.md` for that version as plain data: for each helper its answer (stop, warning, carry on), why (structured, and as one plain line in `why_text`), its works, heard or not with the time, its path (items and links in order), plus the coverage counts. An unknown id raises `NotFound`. A version that is replaced is not sorted; the answer says so and lists no helpers.
- `helpers()`: each helper with its name, tool, person, its works with the choices each serves, heard or not heard for each current version with the time, and last seen. Last seen is the newest time on the helper's Work and Heard items, so it covers only work taken and changes heard; the hooks that record each step come later. Covers every helper in the graph.
- `graph(version_id=None)`: every item of the copy's kinds (id, kind, a short display name: title, sentence, name or path, else the id, cut short) and every link between them. With a version it also gives each helper's path and whether its line is lit (the helper has heard the version) or dark. It gives no layout and no positions. Covers all items and links of the copy's kinds; the gatekeeper's own items are not listed.

## The server

Run from the repo root:

```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver DIR [--port N]
```

`DIR` is the copy folder; the port defaults to 8770. It listens on `127.0.0.1` only and prints one line per request. Ctrl-C (or a stop signal) shuts down the Relate server it started.

- `GET /`: one plain-text line saying the app's screens are not built yet and listing the five addresses.
- `GET /api/copies`: `copies()`.
- `GET /api/changes`: `changes()`.
- `GET /api/changes/<id>`: `change(id)`; 404 when the id is unknown.
- `GET /api/helpers`: `helpers()`.
- `GET /api/graph` and `GET /api/graph?version=<id>`: `graph()`; 404 when the version is unknown.

Every other method gets 405. A request whose `Host` is not `localhost:<port>` or `127.0.0.1:<port>`, or that carries an `Origin` other than `http://localhost:<port>`, gets 403. This stops other websites from reading the answers through the browser; it does not stop other programs on the laptop, which can send any header they like.

Tests: `tests/test_pagedata.py` and `tests/test_pageserver.py` write the team example into a temporary store and check every answer through the real read-only server.
