# The Event screen

`#/event`, the first row of the side bar (above Product: the event is the top of the record). It shows the hackathon's event and lets a person set or correct it, and mark what answers what, signing each with their passkey. The code is `src/gatekeeper/app/screen-event.js` and `screen-event.css` (class prefix `ev-`); it reads `GET /api/event` (`docs/event-check.md`) and `GET /api/assistant`, writes through `POST /api/event/suggest`, `/api/event/drafts` and `/api/answers/drafts` (`docs/app-writes.md`), and signs with `App.signDraft`, as the Demo screen does. Every line it shows from the page or the graph is set as text, never as markup.

## Read view
- The event's name, the deadline line from the server (`clock.line`, with the hours left), the page's own deadline words and the same moment in the person's own time zone, who signed it and when.
- Where the rules came from: each source's key, address and the date it was read.
- The scoring lines in the event's order, each with its points, its words and what answers it: the parts that answer it, or "Nothing answers it." A mark that does not count is listed with the server's reason.
- The required submission items in order, each with the demo steps that show it and each step's state, or "Nothing in the record shows it yet."
- "What this cannot see" (the server's `cannot_see` lines).
- With no event signed: one paragraph saying what the event is for and a "Set the event" button.
- The top bar has "Mark what answers what" and "Correct the event" when an event exists.

## The event editor ("Set the event" or "Correct the event")
- **The page:** a box to paste one page, its address and the date it was read (today by default, editable). "Paste another page" adds up to five pages (keys a to e); each row then names its page. A page can be removed only while no row uses it. A correction opens with the event's saved pages as "saved on this laptop"; "Paste this page again" replaces one. A saved page's rows are checked by the server only.
- **"Suggest from this page"** is shown only when `GET /api/assistant` says `source` is `key` (the person's own `ANTHROPIC_API_KEY`); otherwise the person fills rows from the page by hand and the help text says so. It posts the page, fills the name (if empty), the deadline (if empty), the scoring lines and the required items, skips a line already there, and lists what the check left out and why. A refusal is shown in one plain line and no row changes.
- **Rows:** a scoring line has its words (the whole line, copied from the page), its name (a part of the words) and its points (a number in the words); a required item has its words (a leading box is dropped). Each row is checked against its page as the person types: "Not in the page.", "The name is not inside the line's words.", "The points are not a number in the line's words." The server's check is the one that counts. Rows can be added, removed and moved up or down. A row kept from the current event shows "Unchanged: keeps its marks." and is sent with its id; one changed shows "Changed: becomes a new line." (or item) and is sent without one.
- **The deadline:** the page's words, and the UTC time (like `2026-12-12T02:00:00Z`) with the same moment in the person's time zone beside it. Left empty, the server reads the words (`eventtext.deadline_utc`); if it cannot, the screen shows the server's "type the deadline as a UTC time".
- **"Review and sign"** first checks on the screen for a missing name, an empty row, a bad date or UTC time and says so before anything is sent; then posts the draft and shows the exact statement text (also read back as the name, deadline, pages with the start of each sha256, lines and items), then "Sign as NAME" through `App.signDraft`. "Back" (or Escape) returns to the editor; "Cancel" (or Escape) to the read view. A server refusal is shown on the editor as the server's own line. With no admitted passkey the screen says so and links to New change.

## The marks editor ("Mark what answers what")
For each scoring line, the live parts (`parts`) to tick; for each required item, the current demo's steps (`steps`) to tick. It opens with the current answers list ticked; a mark whose part, step, line or item is no longer there is left out and counted. With no live parts or no demo steps it says so and links to New change or Demo. "Review and sign" posts the ticked pairs, shows each pair in words and the exact statement, and signs as above. An answers list holds at most 100 marks.

## What it cannot do
- It does not read the page for the person: only the assistant's suggestion does, and only with their own key. Without one, rows are typed by copying from the page.
- Its row check is a copy of the server's word check (white space folded, nothing else); a saved page is not checked on the screen.
- It cannot judge whether a mark is true; a mark says what the signer thinks.
- It does not write the deadline's UTC time for the person (the server does when the words are readable).
- It cannot sign without the person's passkey; every control either works or is not shown.

## Tests
`tests/test_screen_event.py` (node, `tests/js/app_harness.cjs`): the route and side bar row, the read view with and without an event, the plain "nothing" lines, the editor's row check and the deadline in both times, the suggest button only with a key and its fill, the correction's ids, a second source, the review's exact statement and signing, and the marks editor's pre-fill, ticks, review and empty cases. `tests/test_event_routes.py` tests the routes (`docs/app-writes.md`).
