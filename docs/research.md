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
Each link from a note says a stance, and goes from the note to a scoring line, a part (Choice), a signed change (Version) or an idea:

- `SUPPORTS`: the note backs it.
- `CONTRADICTS`: the note argues against it.
- `CONCERNS`: the note is about it, for or against nothing.

`NOTED` goes from the Agent (or Person) who added the note to it. `REPLACES` from a note to a note says a newer reading of the same source replaces the older one. The links are a helper's claim, only added, never edited or removed.

## The gatekeeper's rule for notes
This is the build's choice, and Jonathan's to change. Helpers add notes and their `NOTED`, `SUPPORTS`, `CONTRADICTS`, `CONCERNS` and `REPLACES` links under their slips, with no person signing: a note is research, not a change of plan. A note never changes the plan. It becomes part of what the plan rests on only when a person's signed change cites it (next section). No slip line can grant `BASED_ON`, and notes are add-only, so no edit or remove lines are given.

The slip lines are `research.SLIP_LINES`, in this order: `add ResearchNote (title, summary, address, sha256, read, at)`, `link Agent NOTED ResearchNote`, `link Person NOTED ResearchNote`, then `link ResearchNote SUPPORTS`, `CONTRADICTS` and `CONCERNS` to each of `ScoringLine`, `Choice`, `Version` and `Idea`, and `link ResearchNote REPLACES ResearchNote`. `may_note(kinds, slip)` says whether a copy's kinds and a helper's slip allow the command (`kinds_allow_notes`, `slip_allows_notes`).

## The command
```
python -m gatekeeper.hooks note --copy DIR --title "..." --summary "..." [--address ADDR] [--text-file FILE] [--read YYYY-MM-DD] [--supports ID ...] [--contradicts ID ...] [--concerns ID ...] [--replaces NOTE_ID] [--session S | --person NAME] [--folder F]
python -m gatekeeper.hooks note-link --copy DIR --note NOTE_ID [--supports ID ...] [--contradicts ID ...] [--concerns ID ...] [--session S | --person NAME] [--folder F]
```
`python -m gatekeeper.research` takes the same two sub-commands. Each of the three link flags may be repeated or given several ids; together at most 20; an id is a ScoringLine, a Choice, a Version or an Idea, and an id given under two stances is refused. `note-link` needs at least one id. At least one of `--address` and `--text-file` is needed; the text file is UTF-8 and at most 60,000 characters, the size the event takes for a pasted page.

- Who added the note is the session's own Agent, found as `say-back` finds it (the working folder must hold exactly one session unless `--session` or the session variable says which), or `--person NAME`, a Person already in the graph (else one line: that person has signed nothing on this team yet). Inner helpers (sub-agents) are told the command too; their notes are recorded under the session's own Agent.
- The gatekeeper must be running; nothing is noted for a later start. Every step goes through it as the laptop's helper identity, like `claim` and `say-back`. The graph is read through Relate's read-only server and never opened for writing.
- It prints `Recorded note <id>: "<title>" (N of N steps accepted)` and, for each link, its stance, the kind and the name of what it points to. `note-link` prints `Linked note <id>: "<title>" (N of N steps accepted)` and the same lines.
- Refused, each in one plain line on stderr starting `error: `, with exit code 1 and nothing recorded: an id that is not in the graph or is the wrong kind, `--replaces` that is not a note, neither an address nor a text file, an empty or too long title or summary, a bad date, more than 20 links, the gatekeeper not running, a session whose helper is not in the graph yet, and a helper slip without the note lines (the gatekeeper's own reason).
- Running it again finishes a half-recorded note: the item that is there stays as it was and the missing links are made. A note whose links are all there says it is already recorded and changes nothing (exit 1, like `say-back`).

`research.note_command` and `research.note_link_command` give the text a helper is told, with `"title"`, `"one-line summary"`, `ADDRESS` and `ID` as placeholders.

## A signed change cites notes
A person's signed change may carry `based_on`, a sorted list of 1 to 20 ResearchNote ids (`docs/changes.md`). The gatekeeper checks every id is a ResearchNote in this copy's graph and writes one `BASED_ON` link from the new version to each, in the same transaction. `BASED_ON` is in the `[signed]` table: only a person's signed change writes it, and the person's passkey covers the list. A copy whose kinds have no ResearchNote refuses a change carrying `based_on` in one line before any passkey is asked.

## Flags
Two flags are read from the graph, never written:

- **Part dropped**: the note SUPPORTS a part that is no longer live under the current version of its idea. Only `SUPPORTS` links raise it; a note that contradicts or is about a dropped part raises nothing. Words like: `Google sign-in, which this note supports, was dropped by Maya at 11:02.`
- **Source replaced**: a newer note REPLACES it. Words like: `Read again on 2026-12-05: replaced by "<newer title>".`

The reads themselves (the notes, who added them, what they back, which signed changes cite them, the flags) are made by the page server, `./try` and `python -m gatekeeper research`.

## What it stops and does not stop
It stops a note from changing the plan on its own: only a person's signed change cites a note, and that citation carries the person's passkey. It stops a helper from writing `BASED_ON`, from editing or removing a note, and from linking a note to anything but the four kinds above.

It does not prove who added a note. The laptop's one helper identity signs every note, so the record proves the laptop, not the session or the person named: who added a note is the laptop's word, as for a say-back line. A note's text is not signed, and the saved page is on one laptop only.

## Tests
`tests/test_research_notes.py`: the kinds file only adds to the one before (checked against commit `1f7e2bf`), no slip line grants `BASED_ON`, `based_on` in the statement, a change that cites notes, two and three copies (a change waits for a note its writer had read), replay and rebuild, and a copy made with the earlier kinds that refuses and then takes `based_on` after `kinds-upgrade`. `tests/test_research_command.py`: the command against a running `up`. Passkeys are software passkeys, so the tests show the checks work, not that a real passkey protects anyone.
