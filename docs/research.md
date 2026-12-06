# Research notes

A research note is something the team read and wants its AI helpers and people to find again: a pasted thread, a reel, a judge's talk, a rival's entry. It has a short title and summary, where it was read, and links to what it is about: scoring lines, parts, signed changes and ideas. Example: Theo's AI saves "one thing working perfectly beat a pile of features" from a thread and links it to the part "Calendar view" as something that supports it; when the team cuts a part, the signed change says it is based on that note; Maya's AI reads the same note while writing the pitch. The code is in `src/gatekeeper/research.py` (the write side and the command), `changes.py`, `cypher.py` and `store.py` (a change that cites notes).

## What a note is
A `ResearchNote` (`docs/kinds.md`) has these fields:

- `title`: 1 to 100 characters, one line. `summary`: 1 to 300 characters, one line. Both are cleaned like a say-back line (`saidback.clean`): control and direction characters become spaces, runs of white space collapse, the ends are cut. A title or summary that is empty or too long after cleaning is refused, never shortened.
- `address`: where it was read, one line, at most 500 characters, or empty. `sha256`: the fingerprint of the pasted text (`eventtext.sha256_text`, 64 hex characters), or empty. At least one of the two is set.
- `read`: the date it was read, `YYYY-MM-DD`; today's date on the laptop when the command is not told one. `at`: the record's time, set by the gatekeeper.

The pasted text itself is saved at `DIR/sources/<sha256>.txt`, the folder where the event keeps its pasted pages. It is not signed and never synced, so it is on the laptop that saved it only; a note's `sha256` tells another laptop which text the note was made from.

The note's id is `researchnote-<copy>-` and 16 hex characters worked out from who added it, its source (the fingerprint, else the address) and its title. The same helper saving the same source with the same title finds the same note again.

## How a note links to what it is about
Each link from a note says a stance, and goes from the note to a scoring line, a part (Choice), a signed change (Version), an idea or an option (Option, one answer the team might give to an open question, `docs/questions.md`):

- `SUPPORTS`: the note backs it.
- `CONTRADICTS`: the note argues against it.
- `CONCERNS`: the note is about it, for or against nothing.

`NOTED` goes from the Agent (or Person) who added the note to it. `REPLACES` from a note to a note says a newer reading of the same source replaces the older one. The links are a helper's claim, only added, never edited or removed. An option is a target only while the `questions` switch is on; with it off, a note naming an option's id is refused as an id no item has ("no item has the id ..., so nothing was recorded"), and the refusal for any other kind ("... is a Question, not a scoring line, a part, a signed change or an idea") keeps its words; with it on, that refusal ends "a signed change, an idea or an option".

## The gatekeeper's rule for notes
This is the build's choice, and Jonathan's to change. Helpers add notes and their `NOTED`, `SUPPORTS`, `CONTRADICTS`, `CONCERNS` and `REPLACES` links under their slips, with no person signing: a note is research, not a change of plan. A note never changes the plan. It becomes part of what the plan rests on only when a person's signed change cites it (next section). No slip line can grant `BASED_ON`, and notes are add-only, so no edit or remove lines are given.

The slip lines are `research.SLIP_LINES`, in this order: `add ResearchNote (title, summary, address, sha256, read, at)`, `link Agent NOTED ResearchNote`, `link Person NOTED ResearchNote`, then `link ResearchNote SUPPORTS`, `CONTRADICTS` and `CONCERNS` to each of `ScoringLine`, `Choice`, `Version`, `Idea` and `Option`, and `link ResearchNote REPLACES ResearchNote`. `may_note(kinds, slip)` says whether a copy's kinds and a helper's slip allow the command (`kinds_allow_notes`, `slip_allows_notes`).

## The command
```
python -m gatekeeper.hooks note --copy DIR --title "..." --summary "..." [--address ADDR] [--text-file FILE] [--read YYYY-MM-DD] [--supports ID ...] [--contradicts ID ...] [--concerns ID ...] [--replaces NOTE_ID] [--run RUN_ID] [--about-people] [--session S | --person NAME] [--folder F]
python -m gatekeeper.hooks note-link --copy DIR --note NOTE_ID [--supports ID ...] [--contradicts ID ...] [--concerns ID ...] [--session S | --person NAME] [--folder F]
```
`python -m gatekeeper.research` takes the same two sub-commands. Each of the three link flags may be repeated or given several ids; together at most 20; an id is a ScoringLine, a Choice, a Version or an Idea, and an id given under two stances is refused. `note-link` needs at least one id. At least one of `--address` and `--text-file` is needed; the text file is UTF-8 and at most 60,000 characters, the size the event takes for a pasted page. An `--address` is a web address (`http://` or `https://`), a `crew:` label or a short plain label; an address that is the id of an item in the graph, or has the shape of one (`<kind>-<copy>-<letters and digits>`), is refused. Text a helper was given by pasting goes into a file it saves itself and is passed with `--text-file`. The statement a helper is shown at session start (`research.note_command`, with the words in `hooks.NOTE_STATEMENT`) gives the `--text-file FILE` form and says that a web page's address goes in `--address URL` instead.

- Who added the note is the session's own Agent, found as `say-back` finds it (the working folder must hold exactly one session unless `--session` or the session variable says which), or `--person NAME`, a Person already in the graph (else one line: that person has confirmed nothing on this team yet). Inner helpers (sub-agents) are told the command too; their notes are recorded under the session's own Agent.
- The gatekeeper must be running; nothing is noted for a later start. Every step goes through it as the laptop's helper identity, like `claim` and `say-back`. The graph is read through Relate's read-only server and never opened for writing.
- It prints `Recorded note <id>: "<title>" (N of N steps accepted)` and, for each link, its stance, the kind and the name of what it points to. `note-link` prints `Linked note <id>: "<title>" (N of N steps accepted)` and the same lines.
- Refused, each in one plain line on stderr starting `error: `, with exit code 1 and nothing recorded: an id that is not in the graph or is the wrong kind, an `--address` that is an item's id or has the shape of one, `--replaces` that is not a note, neither an address nor a text file, an empty or too long title or summary, a text file that is not a regular file (a pipe or a device) or is longer than a pasted page may be (the file's type and size are checked before it is read, and no more than a page's largest size in UTF-8 is ever read), a bad date, more than 20 links, the gatekeeper not running, a session whose helper is not in the graph yet, and a helper slip without the note lines (the gatekeeper's own reason).
- Running it again finishes a half-recorded note: the item that is there stays as it was and the missing links are made. A note whose links are all there says it is already recorded and changes nothing (exit 1, like `say-back`).

`--run RUN_ID` says the note was found in a research run (`docs/crew.md`): the note is linked `FOUND_IN` that `ResearchRun`, and an id that is not a research run in this copy is refused in one line (`... is not a research run here, so nothing was recorded`). The crew's jobs give it through their `./note` wrapper; a person or a helper outside a run leaves it out.

`research.note_command` and `research.note_link_command` give the text a helper is told, with `"title"`, `"one-line summary"`, `ADDRESS` and `ID` as placeholders.

## The research crew
A small crew of AI helpers can research and challenge the idea on its own, saving what it finds as notes with `--run`, and stop at a set point with a short report and suggested changes. The crew has its own page, `docs/crew.md`: what it is, each job, the stop rules and their defaults, what it costs and whose login it uses, where its files live and what it writes. Its kinds (`ResearchRun`, `ResearchReport` and four links) and the helper slip lines for them (`research.CREW_SLIP_LINES`, which follow the note lines in `research.SLIP_LINES`) are in `docs/kinds.md`.

## Notes about named people
A note that names a person (a judge, a rival entry's makers, anyone) stays on this laptop unless a person chooses to share it. Signed records cannot be left out of a sync, so it is done where the note is made: `note ... --about-people` saves the note only at `DIR/local-notes/<id>.json` (the id is the one the note would have), never as a record, so it is never synced and no teammate's copy or helper sees it. The same checks run on its links (an id that is not in the graph or is the wrong kind is refused and nothing is kept); its pasted text goes to `sources/` as for any note; its intended links, `replaces` and `run` are kept in the file. The command says so in its first line: `Kept on this laptop only: note <id>: "<title>". It is about named people, so it was not recorded and the team does not see it.`

- `GET /api/research` lists the kept notes among `notes` with `"local": true`, `saved` as for any note, `added_by` and the links the note is meant to have (`links`, each with `dropped` false: none is in the graph), with `cited_by` and `flags` empty and `replaces` and `replaced_by` null. They are no evidence on the scorecard.
- `POST /api/research/share {"note": id}` (`docs/app-writes.md`) records the note and its links through the running gatekeeper, NOTED by the page server's person, and then removes the local file. The recorded note gets the id its adder would give it (the person's, so it differs from the kept one). A note shared twice, or one that is not kept here, is refused in one line and nothing is written. The Research screen's "Share with the team" is one confirm click that sends it.
- The crew's `rules` and `field` prompts (`docs/crew.md`) and the judge's say that a note that names a person uses `--about-people`.

The limit: the flag is the helper's to give. A helper that does not mark a note publishes it to every copy, and nothing here can tell that a note names a person. The note's own text in `sources/` stays on the laptop either way (`sources/` is never synced), but the title, summary and links of a recorded note are in the log. The same limit holds for the crew's judge: its facts and its questions are recorded for the whole team and its prompt says never to name a person in them, but the runner cannot tell whether one does, so a judge that ignores the prompt publishes the name. `python -m gatekeeper research` prints a kept note's title and that it is kept on this laptop only.

## The scorecard
`GET /api/research` carries `scorecard`: for each scoring line of the current event, what the AI may say and what only a person may. His words (12/5, 07:11): "the AI should bring the rubric back to the user. Because the user is more able to decide like. Is this actually creative? Is this actually useful? AI is quite bad at that". The reads are in `researchstate.read_scorecard`, over the tags, Checks, Cards and Judgments of `docs/judgment.md`, and the same facts are printed by `python -m gatekeeper research` and `./try`.

```
"scorecard": {"event": id | null, "total": {"given", "points"} | null,
  "lines": [{"id", "name", "points", "words", "kind": "checkable" | "judgment" | "mixed", "tagged": true | false,
             "check": {"id", "given", "unreadable", "found", "proof", "by", "at"} | null,   // checkable lines only: the newest Check
             "facts": {"note", "title", "summary", "by", "at"} | null,        // mixed lines only: the newest note of the crew's judge on the line
             "card": {"id", "question", "at"} | null,                         // judgment and mixed lines: the newest Card
             "judgment": {"id", "answer", "words", "by", "at", "evidence": [{"id", "title"}]} | null,   // judgment and mixed lines: the current one
             "waiting": true | false, "question": "...",
             "evidence": {"for": [...], "against": [...], "about": [...], "rivals": [...]}}]}   // each {"id", "title", "summary"}
```
- `kind` comes from the current Event's `LineKinds` item through `TAGS`; a line with no tag counts as `judgment` (`tagged` false), because the AI never gives a number to a line nobody said it may. `GET /api/event` carries the same tags as `line_kinds`, `{line id: tag}` (left out when there are none), for the Event editor.
- `check` is the newest Check of a checkable line (ties by `at`, then id): `given` a whole number from 0 to the line's points, `found`, the `proof` a reader can test, `by` the person whose crew run made it, `at`. A helper wrote the Check, so no number is trusted: a `given` that is not a whole number from 0 to the line's points ("99" on a 20-point line, "abc", "3.5") gives `given` null and `unreadable` true, and the line reads "a check that could not be read": a flag, never a score, and the line is left out of `total`. A checkable line with no Check has `check` null and reads "not checked".
- `judgment` is the current Judgment of the line: the one no Judgment supersedes, the newest `at` then the larger id when two are current. A judgment line and a mixed line never carry a `check` or a score anywhere in the answer; `points` is the line's weight in the contest, not a score.
- `waiting` is true for a judgment or mixed line that has no Judgment newer than the newest note on the line (any stance, rival entries and listed facts included), and false for a checkable line. A newer Card alone does not reopen an answered line, so a new crew run that only asks again leaves it answered; an answered line with a newer note keeps its old `judgment`, marked waiting. `question` is the newest Card's, else "Is this actually <the line's name, in lower case>?".
- `evidence` groups the notes in the graph that link to the line: `for` (SUPPORTS), `against` (CONTRADICTS), `about` (CONCERNS), and `rivals`, the notes on the line that the crew's `field` job added (they are listed there only, whatever their stance). Newest note first.
- `total` is `{"given", "points"}` only when every line is checkable and checked: a sum of an AI's checks and a person's answers would mean nothing.
- A copy whose kinds lack the tags, Checks, Cards or Judgments answers with those parts empty and every line a judgment line, with no error; a copy with no event answers `{"event": null, "lines": [], "total": null}`.

`python -m gatekeeper research DIR` and `./try`'s RESEARCH section print each line with its tag: a checkable line `<given> of <points>, found: ... (proof: ...)`, `not checked` or `a check that could not be read`; a judgment or mixed line the person's answer and words ("Maya answered yes: ..."; a name stored in lower case starts with a capital), or `waiting for a person's answer` with the question (a mixed line first lists the facts the AI listed). Never a score for a judgment line.

## A signed change cites notes
A person's signed change may carry `based_on`, a sorted list of 1 to 20 ResearchNote ids (`docs/changes.md`). The gatekeeper checks every id is a ResearchNote in this copy's graph and writes one `BASED_ON` link from the new version to each, in the same transaction. `BASED_ON` is in the `[signed]` table: only a person's signed change writes it, and the person's passkey covers the list. A copy whose kinds have no ResearchNote refuses a change carrying `based_on` in one line before any passkey is asked.

A helper's refused note never holds a person's change. A change that arrives from another copy and names a note this copy does not hold, but refused when it arrived (a Refusal item whose `target_id` is that id: the helper's slip here did not yet allow notes, say), is taken: `BASED_ON` is written only to the notes this copy holds, so that copy has no link to the refused one. An id that is neither held nor refused here waits by the signed `seen` or is refused, as above. A person's judgment is treated the same way (`docs/judgment.md`). Arrival, replay at start and `rebuild` all work this out from the same records, so two copies that hold the same refusals hold the same graph. The refusal stays in the log: a later slip does not reopen it. The shared-folder bridge copies `slips/` before the copies' `.jsonl` files in every round (`docs/sync.md`), so a newer slip normally arrives before the records written under it.

## Flags
Two flags are read from the graph, never written:

- **Part dropped**: the note SUPPORTS a part that is no longer live under the current version of its idea. Only `SUPPORTS` links raise it; a note that contradicts or is about a dropped part raises nothing. Words like: `Google sign-in, which this note supports, was dropped by Maya at 11:02.`
- **Source replaced**: a newer note REPLACES it. Words like: `Read again on 2026-12-05: replaced by "<newer title>".`

The reads themselves are described in the next section.

## Reading the notes
The code is `src/gatekeeper/researchstate.py`, read-only like `eventstate.py`: it asks the graph through a `Reader` (any Relate connection, an embedded read-only one or the page server's), keeps the Cypher of each read in `QUERIES` (the crew's runs, the notes each found and its reports are three of them, read by `read_runs`), and runs nothing on a copy whose kinds have no `ResearchNote`, `NOTED`, the three stances, `REPLACES` between notes and `BASED_ON` (such a copy answers `kinds: false` and an empty list, with no error). The page, the command and `./try` print the same facts from the same reads.

- **The page server**: `GET /api/research` answers `{"kinds", "command", "notes", "queries", "crew", "runs", "scorecard"}` (`crew` and `runs` are the crew's, `docs/page-data.md`; `scorecard` is below). `command` is the note command for this copy with placeholders (`research.note_command`). `notes` is newest `at` first (ties by id). Each note has `id`, `title`, `summary`, `address`, `sha256`, `read`, `at`, `saved` (true only when `sources/<sha256>.txt` on this laptop is the page that fingerprint names, as for the event's sources), `added_by` (`{"kind": "helper" or "person", "id", "name", "tool", "person"}`: a helper's tool and the person it works for, or just the person's name), `links` (`{"id", "kind", "name", "stance", "dropped"}` for each scoring line, part, signed change and idea it supports, contradicts or is about, supports first, then scoring lines, parts, changes, ideas), `cited_by` (`{"version", "signer", "at", "sentence"}` for each signed change that cites it), `replaces` (the older note's id or null), `replaced_by` (`{"id", "title", "read"}` of its newest replacer or null) and `flags`. `GET /api/changes/<id>` also carries `based_on` (the notes the signed change cites: `id`, `title`, `summary`, `address`, `read`, `flags`) and `linked_by_helpers` (the notes a helper linked to that version: `id`, `title`, `added_by` as the adder's name, `stance`); both are empty lists when there are none. The two screens that read them are `docs/app-screens.md`'s.
- **The command**: `python -m gatekeeper research DIR [--show-query]` opens the graph read-only and takes no lock, so it works while `up` runs. It prints each note (title and id, summary, source with the date read, the fingerprint's first 12 characters and whether the page is saved on this laptop, who added it, each link with its stance and `[dropped]` when the part is not live, the changes citing it, what it replaces or is replaced by, the flags); with `--show-query` it then prints the name and Cypher of each read. A copy whose kinds have no research notes says so in one line.
- **`./try`**: a RESEARCH section after EVENT with the same note lines and the queries; `RESEARCH: none (no research notes)` when the saved example holds none. `./try whatif` has none.
- **`change-draft ... --based-on NOTE_ID`** (repeatable) writes a draft that cites the notes; the page server's draft route takes `"based_on": [note ids]` (`docs/app-writes.md`).

What each query reads, in words, in the order they are printed:

1. The notes, with who added each: every `ResearchNote`, the item with a `NOTED` link to it, and the person that item `WORKS_FOR`.
2. What each note supports, contradicts or is about: every link from a note of the three stances to a scoring line, part, signed change or idea, with the target's name (its name, title or sentence).
3. The signed changes that cite a note: every `BASED_ON` link, with the signer and the change's time and sentence.
4. Which note replaces which: every `REPLACES` link between notes.
5. Who dropped a part a note links to: for each part that is not live, the nearest version that drops it or a part it is nested under, and who signed that version.
6. The current versions of every idea, and 7. the parts live under a version, one link at a time: the sorting's own questions (`docs/sorting.md`). A part is dropped when it is not live under any current version.

A part is "dropped" only by that rule. The flags are worded from the data: `<part>, which this note supports, was dropped by <signer> at <time>.` (the signer is written as every other screen and `./try` write a person: a name stored in lower case starts with a capital) (a flag is `{kind, words, at}`: `words` carry no time and `at` is the version's own UTC time, or null; the screens show it as the person's local time, and the command and `./try` print it in UTC, as `at <time>` before the full stop; a part dropped because the part it is nested under was cut says `was dropped with <that part> by ...`) and `Read again on <date>: replaced by "<newer title>".`

It does not read the notes' text, and it does not say whether a note is right: `saved` says only that the page is on this laptop.

## What it stops and does not stop
It stops a note from changing the plan on its own: only a person's signed change cites a note, and that citation carries the person's passkey. It stops a helper from writing `BASED_ON`, from editing or removing a note, and from linking a note to anything but the four kinds above.

It does not prove who added a note. The laptop's one helper identity signs every note, so the record proves the laptop, not the session or the person named: who added a note is the laptop's word, as for a say-back line. A note's text is not signed, and the saved page is on one laptop only.

## Tests
`tests/test_research_notes.py`: the kinds file only adds to the one before (checked against `tests/fixtures/team-before-research-notes.toml`), no slip line grants `BASED_ON`, `based_on` in the statement, a change that cites notes, two and three copies (a change waits for a note its writer had read), replay and rebuild, and a copy made with the earlier kinds that refuses and then takes `based_on` after `kinds-upgrade`. `tests/test_research_refused_note.py`: a change citing a note this copy refused is taken, with replay and rebuild agreeing. `tests/test_crew_agents_not_helpers.py`: six crew Agents change no "N of M have heard" count and appear in no helper answer. `tests/test_research_command.py`: the command against a running `up`. `tests/test_scorecard_reads.py`: the scorecard on real copies (tags, checks, the current judgment, waiting, questions, evidence and rivals, facts, the total, a copy with older kinds), what the command and `./try` print, the Graph without the crew's Agents, and the real JSON drawn by the Research and Event screens. `tests/test_local_notes.py`: `--about-people` against a running `up`, the listing, sharing through the page server and every refusal. `tests/test_research_reads.py`: the reads (the API's shape for every case above, a change's `based_on` and `linked_by_helpers`, a copy with the earlier kinds), the draft route's `based_on`, `python -m gatekeeper research`, `change-draft --based-on`, `./try`, and the Research screen drawing a real copy's answer. Passkeys are software passkeys, so the tests show the checks work, not that a real passkey protects anyone.

The Research screen and New change's "Based on" picker are switched off in the side bar until they have been looked at; the switch is one line in `src/gatekeeper/app/switches.json` (`docs/app-screens.md`). A signed change's "Based on" on its page always shows.
