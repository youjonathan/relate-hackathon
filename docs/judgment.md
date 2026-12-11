# A person's signed judgment

Some scoring lines are matters of taste. The person who owns the entry says whether it is creative or useful, and the AI does not. Jonathan's words (12/5, 07:11): "the AI should bring the rubric back to the user. Because the user is more able to decide like. Is this actually creative? Is this actually useful? AI is quite bad at that". So a helper's work on such a line ends in a question (a `Card`), and the answer is a record only a person's passkey can write (a `Judgment`). A helper may check what can be checked (a `Check`: the demo runs, the required items are in) and must show its proof; it never gives a taste line a number.

The code is in `src/gatekeeper/event.py` (the statement, its parse and its graph checks, beside the event's and the answers list's), `demo.py` (`parse_statement` reads it by `what`), `store.py` (`event_facts`, `apply_person_statement`), `cypher.py` (`statements_for_judgment`) and `appwrites.py` (the draft route, `docs/app-writes.md`). This page covers the record-keeping only; the cards on the screens and the crew's writing of Checks and Cards are other pieces (`docs/crew.md`).

## The records
- **`Check`** (a helper's record, signed by no one): `at`, `found` (what it found, one or two short plain sentences, at most 300 characters), `proof` (what a reader can test: a file and lines, a command and the sha256 of its output, an address; at most 500) and `given` (whole points given, as text). Links `CHECKS` (to the ScoringLine) and `CHECKED_IN` (to the ResearchRun).
- **`Card`** (a helper's record): `at` and `question`, one plain question. No field can hold a number. Links `ASKS_ABOUT` (to the ScoringLine) and `CARD_IN` (to the ResearchRun).
- **`Judgment`** (a person's signed record): `at`, `answer` (`yes`, `no` or `unsure`) and `words`. Links `JUDGES` (the ScoringLine), `WEIGHED` (each ResearchNote the person weighed), `ANSWERS` (the Card, when it answers one), `SUPERSEDES` (the Judgment it replaces) and `RECORDED_BY` (the Person). `Judgment` and every link from it are in `[signed]`; `Check` and `Card` and their links are not, and their slip lines are in `research.CREW_SLIP_LINES` (so `hooks.SLIP_LINES` and the newer helper slip `./start` writes carry them).

A copy whose kinds lack them refuses a judgment in one plain line before any passkey ("this copy's kinds have no Judgment, so it cannot take a judgment; make the copy again with the team's current kinds file"), and takes it after `kinds-upgrade`: the newer `kinds/team.toml` only adds to the one before it (new kinds, new links, new pairs under `SUPERSEDES` and `RECORDED_BY`). A judgment that answers a card also needs `Card` and `ANSWERS` and is refused naming `Card` on a copy that has the rest but not those.

## The statement
Canonical text as for an event (`docs/event.md`), carried by the `person_statement` action. `event.build_judgment` makes it, `demo.parse_statement` (or `event.parse_judgment`) reads it back and raises `DemoError` for anything else.

Keys, exactly: `what` (`judgment`), `person`, `copy`, `judgment`, `line`, `answer`, `words`, `evidence`, `replaces`, and optionally `card`.

- `judgment`: `judgment-<copy>-` and then letters and digits, free in the graph.
- `line`: a ScoringLine that is listed in some Event, of any version (the reads show a judgment only for the lines of the current event).
- `answer`: `yes`, `no` or `unsure`.
- `words`: the person's own words, one line, 1 to 2,000 characters, not blank, no control character or line break.
- `evidence`: 0 to 20 ResearchNote ids, sorted, each once, each a note in the graph.
- `replaces`: `""`, or a Judgment of the same line.
- `card` (optional; the key is left out when there is none): a Card that asks about the same line.
- No id is used twice in the statement.

```
{"answer":"yes","copy":"laptop","evidence":["researchnote-laptop-n1"],"judgment":"judgment-laptop-j1","line":"line-laptop-l1","person":"jonathan","replaces":"","what":"judgment","words":"It is original: nobody else pastes from the keyboard."}
```

## Every check
Exactly the event and answers statements' checks, in the same order and with the same outcomes (`docs/event.md`, "Every check"): the carrier key and slip; the action's shape, the copy's kinds, the parse and the statement's `copy`; a signer whose newest slip holds a passkey or GitHub key (a helper can never write one: "a helper cannot sign a judgment"); the statement's `person` is the signer; the credential is the slip's; the signature verifies over the exact statement; and the statement fits this copy's graph (step `invalid`): the id is free and carries the copy's name, the line is a ScoringLine listed in some Event, every evidence id is a ResearchNote, `replaces` is a Judgment that judges the same line, and a `card` is a Card that asks about the same line. A helper's refused record never holds a judgment: one that names a note in `evidence`, or a `card`, that this copy does not hold but refused when it arrived (a Refusal whose `target_id` is that id) is taken, with `WEIGHED` written only to the notes present and `ANSWERS` only when the Card is present; replay at start and `rebuild` agree with arrival. An id neither held nor refused here still waits or is refused. A record whose writer had read records this copy has not waits by its signed `seen`, so a judgment that arrives before its event or its notes waits and is taken in after them. `Gatekeeper.check_person_statement` runs the kinds check, the parse, the graph step and the size check on a draft and saves nothing.

What one statement writes, in one transaction with `created_by` on the Judgment: the Judgment (`at` from the record's own time), `JUDGES` the line, `WEIGHED` each note, `ANSWERS` the card, `SUPERSEDES` the replaced judgment, the Person (added if absent) and `RECORDED_BY`. Every copy that holds the same records ends with the same graph (`compare`) whatever order they arrived in; replay at start and `rebuild` repeat the checks against the log.

The line is checked against every Event the copy holds, not only the current one, so a copy decides the same whichever newer event it has also taken in.

## The sibling record
An overturn of a helper's logged line is a statement beside the judgment with the same checks (`docs/decided.md`, "Overturn").

## The draft
`POST /api/judgments/drafts` (`docs/app-writes.md`) saves an unsigned draft with the id `judgment-...`. It is challenged and signed through `/api/drafts/<id>/challenge` and `/sign` exactly as an answers draft is, so the desktop app's one-click Confirm and a passkey person's prompt both sign it. A "no" is only an answer: New change is a separate, signed step the person takes.

## Where a person answers

Scoring answers are not on Research. A judgment or mixed line is one waiting thing in the queue (`queuestate._judgment_items`) for each person who has no answer of their own newer than the line's evidence (with no person, or a scorecard that lists no `answers`, the line's own `waiting`), so a line one person answered still waits for the others. The item's `opens` is `#/talk/ask/<line id>`, and it carries `line`: the contest's words, the crew's `check` (found, proof, given points) or the `facts` it listed, the evidence, this person's own current `judgment` (the one a new answer replaces) and every person's `answers`. Talk's chat shows it as the waiting thing (`talkchat.judge_item`, in the order `queue_item` comes in; the message carries the line as `judge`) and `talk-chat.js` draws it with `App.judgeCards`: the crew's check with its proof behind "Show proof" when there is one, Yes / No / Unsure and the person's own words, then Confirm, which posts `/api/judgments/drafts` and signs the draft by the person's own path, so the Judgment is the one described above. `GET /api/research`'s `scorecard.lines[].answers` is each person's newest Judgment that no newer one replaces, oldest first (nothing on a checkable line). The Event screen shows the crew's check and every person's answer beside each line (`docs/app-screens.md`, "Event"). Tests: `tests/test_scores_in_talk.py` and `tests/test_scores_in_talk_screens.py`.

## What it stops
**Stops:** a helper writing a judgment (every copy accepts one only with the person's signature); a statement for another person; moving a signature to another statement; a changed statement; a judgment on a line that is listed in no event; evidence that is not a research note; a replacement of another line's judgment; a card of another line; a copy without the kinds taking one (it refuses in one plain line). A helper's Card holds no number and a Check holds a whole number the helper must back with a proof, but the kinds stop neither a wrong number nor a false proof: see below.

## What it does not stop
**Does not stop:** everything `docs/passkeys.md` lists for a passkey (a helper that changes what the person sees or signs, a helper on a laptop that holds the owner's key as a plain file). A person may sign any words and any answer: nothing here judges whether the answer is right, and `WEIGHED` records only what the person said they weighed. A helper may write a Check with a wrong `given` or a proof that does not hold; the proof is there for a reader to test, and the crew's runner drops a Check for a line the event did not tag `checkable` or a `given` outside the line's points before it writes anything (`docs/crew.md`), but a copy's gatekeeper holds a helper to its slip, not to the proof. The tags themselves (`line_kinds` on the event, `docs/event.md`) are the person's, signed with the event.

## Tests
`tests/test_judgment_statements.py` (software passkeys): build and parse round trips and every refusal of the parser, each graph check, the writes in one batch, replacing, a line that left the current event still taken and one in no event refused, a helper and another person refused, a bad or moved assertion, a copy without the kinds refusing in one line and taking the upgrade (and replay and rebuild across it), a copy without `Card` or without `Judgment` listed as signed, replay and rebuild, the cloud copy, two copies that each judge while apart, a hand-edited record, waiting by `seen`, the kinds file only adding to the one before (`tests/fixtures/team-before-judgment.toml`) and no slip granting a judgment or the tags. `tests/test_research_fix2core.py`: a judgment citing a refused note or Card is taken (replay and rebuild agree, an unknown id still refused), the tags carried into a new event draft, an unreadable Check, an answered line staying answered after a new Card, and the names in the scorecard lines. `tests/test_event_line_kinds.py`: the event's tags (byte for byte without them, the parser, the writes, two copies). `tests/test_judgment_routes.py`: the draft route and the event draft's tags through a real `up` and page server.
