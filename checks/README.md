# Checks of the Relate database

Run each with `.venv/bin/python checks/<script> 2>&1 | tee checks/output/<name>.txt`. Verified against relate-db 1.3.0 and the relate 1.3.0 command-line program.

| Check | Script | Output | Verdict |
|---|---|---|---|
| (a) one writer, readers beside it | `a_writer_and_readers.py` | `output/a_writer_and_readers.txt` | PASS: read-only open works beside the writer, sees earlier commits, two readers at once work; a Python read-only connection is a frozen view (not live), reopening sees new data |
| (b) write conflict is catchable | `b_write_conflict.py` | `output/b_write_conflict.txt` | PASS (with a caveat): a second writer gets `relate.exceptions.OperationalError: storage locked: ...` and a retry loop works; a true "write-write conflict" cannot happen in embedded Python (only one writing connection exists), it only shows up through `relate serve` HTTP transactions |
| (c) MCP server follows a live store | `c_mcp_follows_writer.py` | `output/c_mcp_follows_writer.txt` | PASS: `relate serve --mcp stdio --read-only=live` showed a new item on the second query (about 0.25 s after the write) with no restart; it lists only `read_cypher` and `get_schema` |
| (d) the author's parked June project | `d_ai_shared_brain.md` (a reading, not a script) | same file | PASS: design notes only, no code to reuse; four ideas carried over and disclosed in `DISCLOSURES.md` |
| (e) Cypher shapes for write actions | `e_cypher_shapes.py` | `output/e_cypher_shapes.txt` | PASS: all seven shapes work with `$name` parameters; explicit transactions commit and roll back |
| (f) a fresh clone runs `./setup` then `./try` | `fresh_clone.sh` | `output/fresh-clone-mac.txt`, `output/fresh-clone-linux.txt` | PASS: from a fresh `git clone`, `./setup` then `./try` ran on macOS arm64 and in `python:3.12-slim` containers (linux/amd64 and linux/arm64) with the same `./try` output as the main checkout; a second `./setup` changed nothing; details in `docs/install.md` |
| (g) a real Claude Code helper hears a signed change | `tools/hooks-real-check/desktop_check.py` (the check ran in the desktop app, Haiku, hooks in `tell` setting) | `output/hooks-real-check-2026-11-28/` | PASS on 2026-11-28 for 1 helper: it took a task, wrote `one.txt`, and a Heard record for version 2 was made about 5 seconds after signing; the hooks took 13.2 s at session start and 4.5 s after a tool call; not the `stop` setting, not two helpers |
