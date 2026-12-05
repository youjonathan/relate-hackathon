# The saved example's made-up research pages

Five short pages written for the saved example (`demo/sessions/make_example.py`). They are made up, like the rest of the example's team, parts and helpers: no real thread, post, entry or reviewer wrote them, and the addresses on `https://example.org/` lead nowhere. Each is the text a helper "read" for one of the example's made-up research notes (`docs/example.md`, "The research notes in the example").

| File | Address | What the made-up note says |
|---|---|---|
| `thread-one-thing-working.txt` | https://example.org/threads/one-thing-working-end-to-end | one thing working end to end beats many half-done parts (supports Shift tables; version 2 cites it) |
| `post-google-sign-in.txt` | https://example.org/posts/google-sign-in-for-volunteers | Google sign-in suits volunteers (supports Google sign-in, which version 2 drops) |
| `rival-swapshift-first-read.txt` | https://example.org/entries/swapshift | a rival entry as first read |
| `rival-swapshift-second-read.txt` | https://example.org/entries/swapshift | the same entry read again with different text; the newer note replaces the older |
| `reviewer-dashboard-argument.txt` | none (the text is the source) | a reviewer's argument against the Dashboard |

The script takes each page's fingerprint with `eventtext.sha256_text`, so the notes in the saved example name the exact text. The real notes in the example (about the contest itself) have no page here: their sources are the contest's own pages and the team's research files, said in `docs/example.md`.
