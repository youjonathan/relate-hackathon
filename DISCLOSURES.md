# Disclosures

## AI tools used so far
- Claude Code (Anthropic). Claude Opus 5.5 plans and reviews; Claude Sonnet and Claude Haiku build (write code and run tests).
- The real Claude Code check of the hooks ran a Haiku-model helper (`tools/hooks-real-check/`, 2026-11-28).

## Reused code
- None. All code here was written on or after 2026-11-26 (the first commit in this repository is dated 2026-11-26).
- The author's earlier June 2026 project, "AI Shared Brain", was checked on 2026-11-26: it was design notes only and has no code. A few of its ideas are used here (record who wrote each fact; replace rather than delete; "what changed since a point in time"; stop notes echoing between copies). Details: `checks/d_ai_shared_brain.md`.

## Libraries and programs used (not reused code)
- The Python packages pinned in `requirements.txt` are installed from PyPI by `./setup`, and the `relate` 1.3.0 program is downloaded from its GitHub release. Neither is copied into this repository.
