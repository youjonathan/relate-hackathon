# The page's data

The app's screens read a data layer that has no look in it: `src/gatekeeper/pagedata.py` answers questions about one copy folder, and `src/gatekeeper/pageserver.py` hands the answers out as JSON on the laptop. The page server also serves the app's page (`docs/app-screens.md`) and has write routes: drafts, preview, signing and admitting a passkey (`docs/app-writes.md`).

## How it reads

The data layer starts Relate's live read-only server (`relate serve --mcp stdio --database DIR/graph --read-only=live`, with `DO_NOT_TRACK=1`) as a child process and sends every query through it. The server runs with `--read-only=live`, so it opens the store read-only and refuses anything but `MATCH`: the store is never opened for writing. The data layer writes no file. The connection (`ReadOnlyConnection`) has `execute(statement, params)`, so the functions in `sorting.py` run over it unchanged. The server follows the gatekeeper's writes live and lags by a fraction of a second, so a change shows on a read made a moment later. The child process ends when the data layer closes (`close()`, or leaving a `with` block). If the child has died, or the gatekeeper's `rebuild` has put a new `graph/` folder in place of the old one (the folder's inode changed), the next request starts a new read-only server on the folder as it is now; if that fails, the request gets a plain error (503 from the server).

The change log is read only. `changes.jsonl` is split on newline and each line is read with the gatekeeper's own `records.parse_entry`; a line the gatekeeper calls malformed is counted and skipped. A last line without its newline is ignored here, while the gatekeeper itself refuses to start on one.

Every answer has a `coverage` line saying how much it covers.

## The data layer (`PageData(copy_dir)`)

- `copies()`: this copy's name (from `copy.toml`), its kinds file's name, `replay_of` (the copy's name without `-replay` when its name ends in `-replay` and the folder above it holds the `.relate-session-root` file that `gatekeeper.session play` writes, else `null`), its own newest record time, and for each other copy it has read records from: the copy's name, the highest record number read, the time of the newest record received from it (`newest_record_at`, the record's own time) and when it was last received (`last_received_at`); and `served_at`, the server's own clock in UTC, in the same format as the other times (`2026-11-28T11:02:07Z`). Covers all log entries.
- `changes()`: every version, newest first: id, sentence, reason, signer (or none), time, the versions it replaces, whether it is current, its idea, and whether that idea has more than one current version (a fork), and the three things a signed change may carry (`docs/changes.md`): `product` (the product statement as of that version, or `null`), `part_notes` (a list of `part`, `name`, `text`: the part's id, its title and the description) and `drop_reasons` (a list of `part`, `name`, `reason`, `words`; `words` is `""` when the team's words are not given). The two lists are empty for a version signed without them. They are the whole of that version, so the Product screen reads the current version's only. `name` is `null` for a part the graph does not hold. Covers all versions. A version with no time sorts after the ones that have one. A version with no idea is never counted in a fork.
- `change(version_id)`: the sorting of `docs/sorting.md` for that version as plain data: for each helper its answer (stop, warning, carry on), why (structured, and as one plain line in `why_text`), its works, heard or not with the time, its path (items and links in order), plus the coverage counts. An unknown id raises `NotFound`. A version that is replaced is not sorted; the answer says so and lists no helpers. Both answers carry `product`, `part_notes` and `drop_reasons` as `changes()` gives them, a replaced version's included.
- `helpers()`: each helper with its name, tool, person, its works with the choices each serves, heard or not heard for each current version with the time, `laptop` (the name of the copy whose change-log record added the helper's Agent item, from the first such record in the log; `null` when no record is found) and last seen. Last seen is the newest time on the helper's Work and Heard items, so it covers only work taken and changes heard; the hooks that record each step come later. Covers every helper in the graph.
- `graph(version_id=None)`: every item of the copy's kinds (id, kind, a short display name: title, sentence, name or path, else the id, cut short) and every link between them. With a version it also gives each helper's path and whether its line is lit (the helper has heard the version) or dark. With a version it also gives `parts`: for every Choice that is live under the version or under the version it replaces, `kept` (live under both), `new` (live under this version only; every live part of a first version is new) or `dropped` (live under the replaced version only); choices that are none of these are left out (`sorting.live_under` and `sorting.dropped_under`). `parts` is given for a replaced version too, though that version has no paths. It gives no layout and no positions. Covers all items and links of the copy's kinds; the gatekeeper's own items are not listed.

## The server

Run from the repo root:

```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver DIR [--port N]
```

`DIR` is the copy folder; the port defaults to 8770. It listens on `127.0.0.1` only and prints one line per request. Ctrl-C (or a stop signal) shuts down the Relate server it started.

- `GET /`: the app's page, `src/gatekeeper/app/index.html` (`text/html`). `GET /app/<name>` answers only `index.html`, `look.css`, `app.js` and `bloom.js` (a fixed table of names and content types; no path is ever built from the request); any other name, `/app/` and any path with `..` or an encoded one are 404, and a name in the table whose file is missing is 404. These addresses follow the Host, Origin and method rules below, carry `Cache-Control: no-store` and a `Content-Security-Policy` that allows the page's own files, `https://fonts.googleapis.com` (style) and `https://fonts.gstatic.com` (font), and nothing else.
- `GET /api/copies`: `copies()`.
- `GET /api/changes`: `changes()`.
- `GET /api/changes/<id>`: `change(id)`; 404 when the id is unknown.
- `GET /api/helpers`: `helpers()`.
- `GET /api/graph` and `GET /api/graph?version=<id>`: `graph()`; 404 when the version is unknown.

The POST addresses of `docs/app-writes.md` take JSON writes. Every other method (HEAD, TRACE, CONNECT and any made-up one included), and a POST to any address above, gets 405 after the Host check. A request that fails inside the server gets a JSON 500 and a printed line. A request whose `Host` is not `localhost:<port>` or `127.0.0.1:<port>`, or that carries an `Origin` other than `http://localhost:<port>`, gets 403. This stops other websites from reading the answers through the browser; it does not stop other programs on the laptop, which can send any header they like (what the write routes add, and what they stop, is in `docs/app-writes.md`).

Tests: `tests/test_pagedata.py` and `tests/test_pageserver.py` write the team example into a temporary store and check every answer through the real read-only server.
