# Disclosures

## AI tools used so far
- Claude Code (Anthropic). Claude Opus 5.5 plans and reviews; Claude Sonnet and Claude Haiku build (write code and run tests).
- Claude Opus 5.5 (`claude-opus-5-5`, set in `src/gatekeeper/assistant_contract.json`) is called by the app at run time, through Anthropic's API, to suggest a change from what a person pastes into Notes. A person checks, edits and signs every change; the model signs nothing. The pasted text and the product's signed state are sent to Anthropic, directly with the page server's own key or through the relay below. No real call has been made yet. `docs/assistant.md`.
- The relay (`relay/`) is a Cloudflare Worker that holds the owner's Anthropic key so a laptop without a key can still get suggestions. It is not deployed. It passes the pasted text and the state to Anthropic and keeps no copy of its own.
- The real Claude Code check of the hooks ran a Haiku-model helper (`tools/hooks-real-check/`, 2026-11-28).

## Reused code
- One package is copied into the repository: `@relate/relate-wasm` 1.3.0, Neo4j's Relate compiled to WebAssembly, in `web/vendor/relate-wasm/` (11 files, copied as published and unmodified, plus the Apache-2.0 `LICENSE` text from Relate's own repository). The judges' no-install page runs it in the browser. It is licensed Apache-2.0. `web/vendor/relate-wasm/SOURCE.md` names the package, its npm integrity and the sha256 of each file, and says how to fetch it again (`npm pack @relate/relate-wasm@1.3.0 --ignore-scripts`).
- Four typefaces are copied into `src/gatekeeper/app/fonts/`, one folder each with the family's own `OFL.txt` beside its files: Atkinson Hyperlegible Next (Copyright 2020-2024 The Atkinson Hyperlegible Next Project Authors), Fraunces (Copyright 2018 The Fraunces Project Authors), Doto (Copyright 2024 The Doto Project Authors) and Shantell Sans (Copyright 2022 The Shantell Sans Project Authors). Each is under the SIL Open Font License 1.1, which allows shipping it in an app; none declares a Reserved Font Name. The files are the variable fonts of the `google/fonts` repository (`ofl/<family>/`), converted to woff2 (Shantell Sans also cut to Latin letters, figures and punctuation, with all its axes kept).
- Apart from that package and those typefaces, none. All other code here was written on or after 2026-11-26 (the first commit in this repository is dated 2026-11-26).
- The author's earlier June 2026 project, "AI Shared Brain", was checked on 2026-11-26: it was design notes only and has no code. A few of its ideas are used here (record who wrote each fact; replace rather than delete; "what changed since a point in time"; stop notes echoing between copies). Details: `checks/d_ai_shared_brain.md`.

## Libraries and programs used (not reused code)
- Anthropic's API and Cloudflare Workers are services, not code in this repository. The relay has no packages.
- The Python packages pinned in `requirements.txt` are installed from PyPI by `./setup`, and the `relate` 1.3.0 program is downloaded from its GitHub release. Neither is copied into this repository (the one copied package is under "Reused code").
