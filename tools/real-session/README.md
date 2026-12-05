# tools/real-session

The written protocol for the before-and-after test with real Claude Code helpers on two machines, the throwaway project they work on, their prompts, and the script that scores a run.

- `PROTOCOL.md`: the design, the exact words that are signed, the timeline, the evidence a run must save, the measures and the lines the report must carry. Read it first.
- `project/`: the Pantry Weekend template (standard library only). The runner copies it into a fresh git repo for each run. It is not part of this repo's code and `pytest` does not collect it (`pyproject.toml` has `testpaths = ["tests"]`).
- `prompts/`: one file per helper and step; the runner fills `{{CLAIM}}`.
- `score.py`: `python tools/real-session/score.py RUN_DIR [RUN_DIR2]` prints the measures for one run, or two side by side with the difference, and writes `score.json` beside each. A rehearsal is scored alone.
- Tests: `tests/test_real_session_score.py` (synthetic evidence; no model, no clock, no network).

This piece makes no model call and runs no `claude`; the runner that carries the protocol out is a separate piece.
