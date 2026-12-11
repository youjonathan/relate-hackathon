# The research shelf

The Research screen shows research as a shelf of reports (left, can be folded away), the open report as prose (middle) and the Talk chat beside it. This page is the contract the four pieces of the build share: the records, the read the screen gets, the browser events between Research and Talk, and the Talk hand-off. Mock: the final Research design page of 2026-12-10.

## The records

New kinds in `kinds/team.toml` (docs/kinds.md lists them). Every one is a helper's record, written through the gatekeeper by the laptop's helper identity; none is signed, none changes a plan. Their slip lines are `research.SHELF_SLIP_LINES`, part of `research.SLIP_LINES`, so `hooks.SLIP_LINES` holds them. They are kept apart from `research.CREW_SLIP_LINES`, so a slip made before the shelf still runs the crew; only the prose, quotes and readings need the newer slip.

- `ReportWriting` (`at`, `title`, `short`): the prose head of a report. `WRITES_UP` the `ResearchReport`. One per report.
- `ReportSection` (`at`, `order`, `heading`, `text`): one section; `order` is digits as text from 1; `text` is at most 2000 characters. A footnote mark in `text` is `[^<ResearchNote id>]`. `PART_OF` its `ReportWriting`; `CITES` each `ResearchNote` it marks.
- `Quote` (`at`, `by`, `text`, `start`, `end`, `words`): a passage a person quoted. `start` and `end` are character offsets in the section's `text` (digits as text). `words` is their reaction and may be empty. `QUOTES` the `ReportSection`; `QUOTED_IN` the `TalkTurn` that carries it.
- `Reading` (`at`, `by`, `until`): a person has a report open. `until` is the UTC time the reading holds to. `READS` the `ResearchReport`. Nothing else is recorded: no selection and no cursor. The newest reading of each person that is later than now counts, as a `Taking` does.

New links: `FOLLOWS_UP` ResearchReport to ResearchReport (the new report follows up the older one); `COMPARES` ResearchReport to ResearchReport (one link per compared report); `WRITES_UP`, `CITES`, `QUOTES`, `QUOTED_IN`, `READS` as above. Existing links gain pairs: `PART_OF` ReportSection to ReportWriting; `ASKED_IN` ResearchReport to TalkTurn and ResearchRun to TalkTurn (the turn that held the question; a report asked in Talk is also asked in it, and its run); `RESTS_ON` TalkTurn to ResearchReport (`talkrecords.TARGETS` gains `ResearchReport`).

No name clashed with an existing link of another meaning. `READS` is new and unrelated to `READ_ROOM`.

## What `GET /api/research` adds: `shelf`

`researchstate.read_shelf` gives the new key `shelf`:

```
{"reports": [{"id", "title", "at", "asked_by", "asked_words",
              "follows_up": {"id", "title", "quote", "words"} | null,
              "compares": [report ids],
              "short",
              "sections": [{"id", "heading", "text", "order"}],
              "sources": [{"n", "note_id", "title", "address"}],
              "quotes": [{"id", "by", "section", "start", "end", "text", "words", "at", "turn"}],
              "readers": [{"by", "open", "at"}]}],
 "people": [{"name", "colour"}],
 "notes_uncited": [note ids]}
```

- `reports` are newest first. `asked_by` and `asked_words` come from the Talk turn the report was `ASKED_IN` (empty when it was asked from the crew button).
- `follows_up` is the report this one `FOLLOWS_UP`: its `id` and `title`, and `quote` and `words` of the `Quote` the question came from (empty when none).
- `sources` number the notes the prose cites, in the order of their first footnote mark across the short version and then the sections in reading order: `n` is the footnote's number, `note_id` the `ResearchNote`. The screen draws every mark, in the short version too, as that number.
- `notes_uncited` are the ids of the notes no report's prose cites; `#/research/<note id>` for one of them shows the note itself (the `notes` list of `GET /api/research` has its title, summary, address, read and links).
- `quotes` are every `Quote` on the report's sections; `section` is a `ReportSection` id and `turn` the `TalkTurn` id.
- `readers`: one per person who has read this report (their newest `Reading`). `open` is true while that reading's `until` is later than now; `at` is when it was written. A person whose reading has run out stays in the list with `open` false, so the avatars can show who has read it as well as who has it open.
- `people` lists everyone who asked, quoted or read, with `colour` the index 0 to 7 from `App.personColour(name)` (`people.js`); the server and the browser agree because the index is worked out from the name alone.

Old reports have no `ReportWriting`. They still show: the report's own `text` is the short version, `sections`, `sources` and `quotes` are empty, and the title is made from its date as `Research of 9 December` (day and month name of `at`, UTC). A copy whose kinds have no `ReportWriting` answers `{"reports": [], "people": []}`.

## Writes

- A quote's `start` and `end` are offsets in the section's raw text; the server compares the quote's `text` with that slice with its footnote marks (`[^...]`) taken out, so a passage that crosses a mark is kept. A quote has no route of its own: Talk records the `Quote` with `research.record_quote` inside `POST /api/talk`, once the turn exists, as the page server's person.
- `POST /api/research/reading` `{report, until}` calls `research.record_reading`.
- The reading route answers `{"ok": true, "reading": id}`; 400 for input that is not usable, 422 when the page server has no `--person` or the record cannot be made, and 429 when the same person's reading of the same report was recorded less than 2 seconds ago. `until` is UTC text with or without fractional seconds (`2026-12-10T17:00:00Z` or `2026-12-10T17:00:00.123Z`, as the browser gives) and is stored without them; it is at most 7 minutes ahead (a time already passed is accepted: it closes the reading). The screen writes a reading when a report opens, renews it every 5 minutes with `until` 6 minutes ahead, and writes a closing one with `until` now when the report is closed or the page hidden.
- The prose is written by `research.write_report_prose(home, report_id, title, short, sections)` after a run's report is recorded.

## Browser events (on `window`)

- `relate:talk-quote`, detail `{report, section, start, end, text}`: Research sends it when a person has selected a passage and chosen to quote it. Talk listens, puts the passage into the chat as a quote and, with the person's reaction, records it inside `POST /api/talk` (`research.record_quote`) once the turn exists.
- `relate:talk-pick`, detail `{reports: [ids]}`: Research sends it when a person has chosen two or more reports to compare. Talk listens and starts the question in the chat.

## The Talk hand-off

People ask for research in Talk. Talk calls `CrewWrites.start_from_talk(person, question, turn_id, quote_id=None, follows_up=None)`: a research pass whose new report is `ASKED_IN` the turn holding the question, and `FOLLOWS_UP` the older report when `follows_up` names one. Comparing is asked in Talk too: `CrewWrites.compare_writeup(person, report_ids, turn_id)` may write a report that `COMPARES` each of `report_ids`. `start_from_talk` answers `{"started": bool, "why": text or null, "pid": n or null}`: it checks the question, the ids, the person, the kinds and helper slip, the turn, the report and the quote, a run already going and the claude command before it starts, and says `started` false with one plain line in `why` (it raises nothing for a refusal). Talk shows `why` as "Research didn't start: ...". A runner that refuses after it started leaves its last line as `crew.last_error` in `GET /api/research`; `crew.why_not` there says why a run cannot start before anyone asks. Both are built (`docs/crew.md`, "Asked in Talk" and "Comparing"): each answers 202 as the crew start does, and the report appears on the shelf when the run ends. Neither takes settings. Each job of a run in `GET /api/research` carries `topic`, what that researcher looks into in plain words (never the job's internal name), for Talk's researcher lines.

## The honest limit

A teammate's quote and reaction arrive when laptops swap records, every few seconds, not letter by letter. A teammate's selection in progress is not shared at all, and nothing on the screen suggests live cursors. A reading that is not renewed fades at its `until`, so who has the report open can lag by a few seconds. Nothing here is a live shared document.

## People's colours

`src/gatekeeper/app/people.js` gives `App.personColour(name)` (a stable index 0 to 7 from the name) and `App.personSwatch(name)` (the CSS colour `var(--person-N)`). `people.css` defines `--person-0` to `--person-7` and a soft tint `--person-0-tint` to `--person-7-tint` for the light and the dark look, picked from the Okabe-Ito set so they stay apart for colour-blind readers. The side bar's Laptops dots use them.
