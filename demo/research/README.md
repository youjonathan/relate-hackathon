# The saved example's made-up research pages

Thirteen short pages written for the saved example (`demo/sessions/make_example.py`). They are made up, like the rest of the example's team, parts and helpers: no real thread, post, entry or reviewer wrote them, and the addresses on `https://example.org/` lead nowhere. Each starts with the line "Made up for the saved example; not a real page." and is the text a helper "read" for one of the example's made-up research notes (`docs/example.md`, "The research notes in the example").

| File | Address | What the made-up note says |
|---|---|---|
| `thread-one-thing-working.txt` | https://example.org/threads/one-thing-working-end-to-end | one thing working end to end beats many half-done parts (supports Shift tables; version 2 cites it) |
| `post-google-sign-in.txt` | https://example.org/posts/google-sign-in-for-volunteers | Google sign-in suits volunteers (supports Google sign-in, which version 2 drops) |
| `rival-swapshift-first-read.txt` | https://example.org/entries/swapshift | a rival entry as first read |
| `rival-swapshift-second-read.txt` | https://example.org/entries/swapshift | the same entry read again with different text; the newer note replaces the older |
| `reviewer-dashboard-argument.txt` | none (the text is the source) | a reviewer's argument against the Dashboard |
| `problem-volunteers-text.txt` | https://example.org/posts/volunteers-answer-texts | a coordinator's post: older volunteers answer texts and ignore app updates |
| `rival-textrota.txt` | https://example.org/entries/textrota | a rival entry that texts a weekly rota, with no swaps and no organizer screen |
| `reviewer-text-cancel.txt` | none (the text is the source) | a reviewer's argument that a text path needs a way to hand a shift back |
| `reviewer-phone-numbers.txt` | none (the text is the source) | a reviewer's argument that a reminder to a passed-on phone number reaches a stranger |
| `shiftmatch-relate-use.txt` | none (the text is the source) | the example team's notes on how Shift Match uses Relate |
| `shiftmatch-reply-test.txt` | none (the text is the source) | made-up output of a test run of Shift Match's reply handler |
| `shiftmatch-readme.txt` | none (the text is the source) | a made-up README of the example team's project |

The script takes each page's fingerprint with `eventtext.sha256_text`, so the notes in the saved example name the exact text. The real notes in the example (about the contest itself) have no page here: their sources are the contest's own pages, said in `docs/example.md`.
