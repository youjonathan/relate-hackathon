# Kinds files

A kinds file lists the kinds of item a project has, the fields of each kind and the links allowed between kinds. It is a TOML file, read with Python's `tomllib` by `kinds.load`. The two in `kinds/` are checked by `tests/test_kinds_files.py`; `tests/test_kinds.py` checks that `kinds.load` refuses each file that breaks a rule.

## Format
Top-level keys, and only these:

- `name`: the file's name, lowercase (`"shop"`, `"team"`).
- `add_only`: true or false. True means items of these kinds are only ever added, never edited or removed.
- `[kinds.<Kind>]` tables, each with `fields` (a list of field names) and, optionally, `named_by` (one of that kind's fields: one item per value of that field).
- `[links]`: each key is a link name, each value a list of `[from kind, to kind]` pairs.
- `[signed]` (optional): what only a person's signed change may write. `kinds` is a list of kind names; `links` is a list of `[link, from kind, to kind]` triples.
- `[drafts]` (optional): for each draft kind (one a helper writes, that counts for nothing until a person's statement points at it), the person kind that accepts it: `Ask = "AskAnswer"`. `kinds.load` puts it in `Kinds.drafts`. It follows `[signed]` in the team's file (`docs/rights.md`).

Rules the test checks:

- Every kind, field and link name matches `schema.IDENTIFIER`.
- No field is a reserved field (`schema.RESERVED_FIELDS`) and no field repeats within a kind.
- `named_by` is one of its kind's fields.
- No kind name is one of the gatekeeper's own kinds (`schema.SYSTEM_KINDS`) and no link name is one of its own links (`schema.SYSTEM_LINKS`). The permission queries tell system links apart by name, so a kinds file never reuses those names.
- Every link pair is two kind names (text) defined in the same file, and no pair repeats under one link.
- A kind name is letters and digits only (no underscore, so the kind part of an id has no hyphen) and at most 20 characters. A copy name is at most 30 characters (`copy-init` refuses a longer one), so an id always fits the 64 characters of an id.
- A kind name does not match one of the gatekeeper's own kinds once capitals are ignored (`HELPER`), and its lowercase name followed by a hyphen does not start a reserved id prefix (`schema.SYSTEM_ID_PREFIXES`).
- A kind with `named_by` has that field and no other.
- In `[signed]`, every kind name is a kind in the file, every link triple is a pair the file allows under that link, and nothing is listed twice; no other key is allowed.
- In `[drafts]`, every key is a kind in the file that is not under `[signed]`, and every value is a kind in the file that is under `[signed]`; a file that breaks this is refused with a plain reason naming the kind.
- No two kinds have names that match when capitals are ignored, no two fields of a kind do, and every kind has at least one field.

## Only added, named, timed
These rules apply on a copy whose kinds file has `add_only = true` (the team's); the shop's kinds behave as they always did.

- **Records are only ever added.** `edit_field`, `remove_item` and `remove_link` are invalid, with one plain reason ("team records are only ever added"). The slip grammar refuses `edit`, `remove` and `unlink` lines, naming the line. A record from another copy that tries one is refused on arrival (step `invalid`) and shows as a Refusal item.
- **Ids carry the laptop's name.** On every copy, a new id the gatekeeper makes is `<lowercase kind>-<copy name>-<8 random hex>`. Only the check below is team-only: on an add-only copy, an `add_item` (a request, or a record arriving) is invalid unless its id starts with that prefix for the record's copy and ends in letters and digits only (no hyphen), so two laptops never pick the same name and no copy's ids can fall inside another's. A request may give its own `item_id` if it passes. The shop's copies accept any valid id, as before.
- **A kind with `named_by` is named by that field.** `add_item` is invalid for it. `{"action": "add_if_absent", "kind": ..., "fields": {...}}` takes no `item_id`: the id is the lowercase kind, a hyphen and the first 16 hex characters of the sha256 of the named field's text (for File, `file-` and 16 hex characters of the path's hash), the same on every copy. If no item has that id the item is added; if one does, nothing changes and the action is still accepted (the outcome says it was already there). It is valid only for a kind with `named_by`, and is granted by the line that grants adding the kind (`add File (path)`). It is signed and logged like any action. Items of such a kind carry no `created_by`, so two copies that each add the same path and then sync hold identical graphs whichever record arrived first.
- **Times come from the record.** A field named `at` is set by the gatekeeper to the record's own `at` (the signed time); a request that sets it is invalid, as with `created_by`. Every copy therefore holds the same time for the same item.



The team's file marks `Idea`, `Version`, `Person`, `Demo`, `DemoStep`, `Run`, `Event`, `ScoringLine`, `RequiredItem`, `Answers` and `Mark` as signed kinds and these links as signed pairs: `OF` from Version to Idea, `REPLACES` from Version to Version, `PART_OF` from Choice to Version and from Choice to Choice, `DROPS` from Version to Choice, `SIGNED_BY` from Version to Person, and the demo's: `OF` from Demo to Idea and from Run to DemoStep, `REPLACES` from Demo to Demo, `STEP_OF` from DemoStep to Demo, `SHOWS` from DemoStep to Choice, and `SIGNED_BY` from Demo to Person and from Run to Person (written only by a person's signed demo steps or demo run, `docs/demo.md`), and the event's: `SUPERSEDES` from Event to Event and from Answers to Answers, `RECORDED_BY` from Event and from Answers to Person, `LISTED_IN` from ScoringLine and from RequiredItem to Event, `ANSWERS_IDEA` from Answers to Idea, `ANSWERS_EVENT` from Answers to Event, `MARK_IN` from Mark to Answers, `MARK_THING` from Mark to Choice and to DemoStep, and `MARK_TARGET` from Mark to ScoringLine and to RequiredItem (written only by a person's signed event or answers list, `docs/event.md`), and the judgment's: `Judgment` and `LineKinds` as signed kinds, with `SUPERSEDES` from Judgment to Judgment, `RECORDED_BY` from Judgment to Person, `JUDGES` from Judgment to ScoringLine, `WEIGHED` from Judgment to ResearchNote, `ANSWERS` from Judgment to Card and `TAGS` from LineKinds to Event (written only by a person's signed judgment or event, `docs/judgment.md`, `docs/event.md`), and the rights': `Rights`, `RightsLine`, `RightsClass` and `AskAnswer` as signed kinds, with `SUPERSEDES` from Rights to Rights and from AskAnswer to AskAnswer, `RECORDED_BY` from Rights and from AskAnswer to Person, `LISTED_IN` from RightsLine and from RightsClass to Rights and `ANSWERS` from AskAnswer to Ask (written only by a person's signed rights or ask answer, `docs/rights.md`), the overturn's: `Overturn` as a signed kind, with `RECORDED_BY` from Overturn to Person and `OVERTURNS` from Overturn to Decided and to SaidBack (written only by a person's signed overturn, `docs/decided.md`, "Overturn"), the listing's: `LISTED_BY` from Agent to Person as a signed pair (written only by a person's signed listing of a helper that has no hooks, `docs/listed-helpers.md`; the Agent and its Work are not signed kinds, the Person is), `ENDED_BY` from Agent to Person as a signed pair (written only by the signed ending of that listing, `docs/listed-helpers.md`, "Ending a listing"), and `BASED_ON` from Version to ResearchNote (written only by a person's signed change that cites research notes, `docs/research.md`), and the questions': `Question`, `Option` and `Pick` as signed kinds, with `ASKS` from Version to Question, `ASKED_UNDER` from Question to Choice, `OPTION_OF` from Option to Question, `OFFERS_OPTION` from Version to Option, `PICKS` from Version to Pick, `PICK_OF` from Pick to Question, `PICKED` from Pick to Option, `BECAME` from Pick to Choice and `RESTED_ON` from Pick to ResearchNote (written only by a person's signed change that asks, offers or picks, `docs/changes.md`, "Open questions"). `Ask` and its links `ASKED` and `ABOUT` (Ask to Work) are not signed: a helper's slip grants them. `SERVES` from Work to Option and the notes' `SUPPORTS`, `CONTRADICTS` and `CONCERNS` to an Option are not signed: a helper's slip grants them. (`OFFERS` is one of the gatekeeper's own links, so the change's link to an option is `OFFERS_OPTION`.) The `[drafts]` table names `Ask = "AskAnswer"` and `Card = "Judgment"`. `ResearchNote` is not a signed kind and `NOTED`, `SUPPORTS`, `CONTRADICTS`, `CONCERNS` and `REPLACES` between notes are not signed pairs: a helper's slip grants them. `NEEDS` is not signed: a slip may grant it, and a person's signed change may also write it (`docs/changes.md`). No slip line may grant adding a signed kind or linking a signed pair: the slip grammar refuses the line, naming it, for a helper's slip and a person's slip alike (`docs/slips.md`), and a request for one is refused with no line to paste. So no ordinary record can write them. `Person` is named by `name`, so a person is added with `add_if_absent`. The shop's file has no `[signed]` table.
## How a copy gets its kinds
A copy checks everything by its own kinds file, not by the repo's.

- `copy-init DIR --name NAME --owner-pub PATH [--kinds PATH]` checks the kinds file (default `kinds/shop.toml`), copies it into the copy folder as `kinds.toml` and writes its sha256 in `copy.toml` as `kinds_sha256`. A file that breaks a rule above makes no copy; the error names the file and the problem.
- Every start of a copy (`serve`, `sync`, `rebuild`, `slip-install`) and every read-only command (`status`, `why`, `may`, `who-may`, `clashes`, `clash`, `compare`) loads `kinds.toml` first. If its sha256 is not the one in `copy.toml`, the command stops with one line saying the kinds file changed after the copy was made.
- The kinds a copy checks by are its kinds in force: `kinds.toml` as made plus each owner-signed upgrade in its change log (next section). `kinds.toml` and `kinds_sha256` are never changed by an upgrade, so editing the file in place still stops the copy starting.
- A copy folder made before kinds files has no `kinds.toml` and no `kinds_sha256`, and uses the shop's kinds.
- `demo-setup` makes both copies with the shop's kinds.
- `slip-sign` reads slips against `--kinds PATH` (default `kinds/shop.toml`), so a slip for a copy on the team's kinds is signed with `--kinds kinds/team.toml`.
- Two copies that sync can hold different kinds. Each checks every arriving record by its own kinds in force.

`kinds.load(path)` reads a file into an immutable `kinds.Kinds` (name, `add_only`, the fields of each kind, `named_by`, the links and their pairs, and the file's sha256). `schema.KINDS` and `schema.LINKS` are the shop's, loaded from `kinds/shop.toml`; functions that check names take a `kinds` argument that defaults to the shop's.

## Taking a newer kinds file
Every build can add kinds, so a copy made earlier must be able to take a newer file without losing its signed history. The owner puts a newer file in force with a signed record in the change log; nothing in the copy folder is edited.

**What counts as only adding.** A newer file is taken when, against the kinds in force, it has: new kinds (with any fields, `named_by` included), new links, new pairs under an existing link, and `[signed]` entries for new kinds and new links only. It is refused, with the plain reason naming the kind, link or field, when it removes or renames a kind or a link, takes a pair from a link, adds a field to an existing kind or takes one from it (a new field needs a new kind), changes a kind's `named_by`, changes the file's `name` or `add_only`, takes anything out of `[signed]`, takes a `[drafts]` entry out or changes its accepting kind, or puts an existing kind or an existing link pair into `[signed]` (which would change what a slip grants). A new `[drafts]` entry is only adding. `kindsupgrade.problems` is the one rule; `kindsupgrade.additions` says what a file adds, in plain lines.

**The record.** `python -m gatekeeper kinds-upgrade DIR --kinds PATH [--key PATH]` prints what the file adds, takes the copy lock as `settle` does (one plain line if `up` or `serve` holds the copy), asks the owner key's passphrase on the terminal (never in an argument, file or log), and logs an `upgrade_kinds` record signed as `owner` with the copy's next own seq. It carries the whole newer file's text, its sha256 and the sha256 of the kinds in force it upgrades from (for the reader; the rule below does not go by it). Only the owner key signs it; it is not reachable from `submit`, `serve`, `up`'s requests or any slip. `sync` carries it like any record.

**Kinds in force.** They are the born kinds plus each upgrade record in the log, in log order (an `own` or `received` entry; a refused one never counts). Every place that loads a copy's kinds (`Copy.open`, so every command, the page data, the app's writes) uses them; a replay at start and `rebuild` start from the born kinds and switch at the upgrade's entry, so a record refused before the upgrade for lacking a kind stays refused. A copy opened by `Copy.open` reads its log for upgrade records, checking each one's owner signature and chain, and stops with one line if one fails.

**On arrival** a copy re-checks the record: the owner's signature against its own `owner.pub`; that its text matches its sha256; and then one rule against the kinds in force here, whatever the record says it upgrades from. A file that only adds to the kinds in force here is taken. A file the kinds in force here already hold everything of (one already in force or once in force, or an older and smaller one, as when a copy that took a bigger file receives a smaller one) is logged as received and changes nothing. A file each side has something the other lacks is refused on arrival with a Refusal item and the plain reason. So two copies whose owners took different files while apart (the laptop took file 1, the cloud took file 2, which is file 1 plus a kind) end with the bigger file in force on both once each has the other's record, and their graphs agree (`compare`). That holds only when one file contains the other. When each file has something the other lacks, each copy refuses the other's upgrade, and the writer's later records that use kinds the receiver lacks are refused for good, even after the owner later signs one file that holds both. The replay at start and `rebuild` follow the same rule in log order. Then the newer kinds are in force from that record on, in the running gatekeeper too (its store gets the new indexes and the permission layer gets the new Kind and Field items; the slips are the same and grant the same). A record that uses the new kinds follows the upgrade in the upgrading copy's own order, or names it in its signed `seen`, so the waiting rule (`docs/sync.md`) holds it until the upgrade has arrived; a record that uses kinds not in force and whose `seen` covers no upgrade is refused as any record with an unknown kind is.

**What it never changes.** No existing slip grants anything different (no slip grammar has a wildcard, and no existing kind, link pair or signed entry changes); no slip line can grant adding a new signed kind or linking a new signed pair; people's passkey slips, signed changes and every earlier record stay valid and nobody makes a new passkey. A slip that names a new kind can be installed only once the upgrade is in force on that copy (`slip-install` reads slips against the kinds in force).

**What stays refused.** A record that uses a kind this copy does not have, from a writer whose signed `seen` does not cover any upgrade that adds it, is refused for good: it was refused when it arrived and a later upgrade does not take it back. That is what happens to the records of a copy that was made with a newer kinds file than its teammates' copies, since it never logged an upgrade for the others to read. Teammates' copies should be made with, or upgraded to, the same kinds. A file whose changes are not only additions is never taken: a copy that needs one is made again.

**Limits.** The hooks and the slip-sign hints that `appwrites.py` and `person-slip` print read the born `kinds.toml`, not the kinds in force, so a hint never names a kind only an upgrade added (the hooks themselves are not changed by an upgrade; they write the `Session` and `Ended` records only when the copy's kinds in force and the helper's slip have them, `docs/sessions.md`, and every other kind they write is one every copy has). A page server or other program that already had the copy open reads the newer kinds when it is started again (`start` restarts them). The offer in `start` is in `docs/start.md`.

## The two files
- `kinds/shop.toml` is the made-up shop in the existing demo: Decision, Rule, Task, Note and CodeArea, the kinds `schema.KINDS` and `schema.LINKS` hold. `add_only` is false.
- `kinds/team.toml` is the team's: ideas, their versions, the parts in each version and the work agents do under a part. `add_only` is true.

## The team's kinds
`at` fields hold a UTC time as text, for example `2026-11-28T17:00:00Z` (the same form the change log uses).

| Kind | Fields | What it is |
| --- | --- | --- |
| Idea | title, text | what the team is building |
| Version | sentence, reason, at, product, part_notes, drop_reasons | one version of an idea: a person's signed sentence and the reason; may replace an earlier version. `product`, `part_notes` and `drop_reasons` are there only when the signed change carries them (`docs/changes.md`) |
| Choice | title, text | a part of the product: part of a version, or nested under another part |
| Work | title, at | a task an agent took, under a part |
| File | path | a file a piece of work changed, recorded the first time; one item per path (`named_by = "path"`) |
| Heard | at | an agent heard a version |
| SaidBack | line, at | a helper's own words, one line, on what a version it heard means for its task; written with `say-back` (`docs/hooks.md`), shown to people in the app and never passed to another helper |
| Decided | chose, why, over, type, at | a helper's own one-line account of one choice: what it chose, why, what over (each at most 120 characters, `over` may be empty); `type` is `choice` or `left out` (anything made smaller than asked); written with `decide` (`docs/hooks.md`, "Logging a choice"), class "logged": it stands and a person may overturn it (not built); the record's shape and its read are in `docs/decided.md` |
| Person | name | a teammate who can sign; one item per name (`named_by = "name"`) |
| Agent | name, tool | an AI coding helper at work; not the gatekeeper's own Helper kind |
| Demo | at, deadline, order | the team's demo for an idea: a person's signed list of steps; a Demo replaces the one before it, and the newest is the demo. `at` is the record's time, `deadline` a UTC time as text or empty, `order` a text holding a JSON list of step ids in the order shown (the format has no list type) |
| DemoStep | title | one step of a demo: what a person does; it shows parts (`SHOWS`) and stays one item across versions of the demo, so its runs stay with it |
| Event | at, name, deadline, deadline_words, sources, line_order, item_order | the team's hackathon event as its page words it: a person's signed record; an Event replaces the one before it, and the newest is the event. `at` is the record's time, `deadline` a UTC time as text or empty, `deadline_words` the page's own words for it; `sources`, `line_order` and `item_order` are texts holding JSON lists (the pages read, and the ids of the scoring lines and required items in the order shown) |
| ScoringLine | name, points, words, source | one scoring line of an event: its name, its points as text, the whole sentence as on the page and the key of the source it was read from; it stays one item across versions of the event |
| RequiredItem | words, source | one thing the event requires in a submission, in the page's words; it stays one item across versions of the event |
| Answers | at | a person's list of marks for one idea against one event; an Answers list replaces the one before it |
| Mark | at | one mark of an Answers list: a part or demo step and the scoring line or required item it is for; its id is made from the list, the thing and the target, so every copy derives the same one |
| ResearchNote | title, summary, address, sha256, read, at | something the team read, saved by a helper (or a person) with a short summary; `address` is where it was read, `sha256` the fingerprint of the pasted text (the text is kept at `sources/<sha256>.txt` on one laptop and never synced), `read` the date read as `YYYY-MM-DD`; at least one of `address` and `sha256` is set (`docs/research.md`) |
| ResearchRun | at, rules, jobs | one run of the research crew (`docs/crew.md`): `rules` is the stop rules in force and `jobs` each job's name and checklist, both texts holding JSON, at most 2,000 characters each; written by the laptop's helper, signed by no one |
| ResearchReport | at, stopped_by, text, suggestions, marks | what a crew run ended with: which stop rule ended it, a short report, the suggested changes (JSON) and the marks the stand-in judge drafted (JSON), each at most 2,000 characters; a draft, which counts only when a person signs a change or an answers list from it |
| LineKinds | at, line_kinds | how a person tagged an Event's scoring lines (`checkable`, `judgment` or `mixed`): `line_kinds` is a text holding a JSON list of `[line id, tag]` pairs sorted by line id; written only with a signed event that carries `line_kinds` (`docs/event.md`), and signed |
| Check | at, found, proof, given | what a helper checked on one `checkable` scoring line: what it found (one line, at most 300 characters), the proof a reader can test (at most 500) and the whole points it gave, as text; a helper's record, signed by no one (`docs/judgment.md`) |
| Card | at, question | one plain question a helper put to the person about a scoring line (one line, at most 300 characters); no field holds a number; a helper's record |
| Judgment | at, answer, words | a person's own signed answer (`yes`, `no` or `unsure`) and words on one scoring line (`docs/judgment.md`) |
| Rights | at, line_order, class_order | the team's rights: a person's signed record of which decisions are a person's, which an AI drafts for a person to accept and which an AI makes and logs; a Rights replaces the one before it (`docs/rights.md`) |
| RightsLine | key, who, words, kinds | one of the 14 lines of a Rights: its short key, its switch (`person`, `draft` or `ai`), its words and the `[signed]` kinds it covers (signed) |
| RightsClass | key, who, line, bash, tools | one action class of a Rights (`publish`, `send`, `spend`, `delete`): its switch and the patterns a hook compares against a shell command and a tool name (signed) |
| Ask | action, match, what, at | what a helper's hook wrote when it refused an action its team's rights keep for a person; a draft, accepted by an AskAnswer; a helper's record, signed by no one |
| AskAnswer | at, answer, words | a person's signed answer to one Ask: `once`, `always` or `no` |
| Overturn | at, words | a person's own signed words on one line a helper wrote (a Decided choice or a SaidBack line): what they want instead, one line, at most 300 characters (`docs/decided.md`, "Overturn") |
| Dependency | name | a library or package a piece of work added, written `<manager>:<name>` (`pypi:sqlalchemy`, `npm:pg`); one item per name (`named_by = "name"`); a helper's record, not signed (`docs/already-built.md`) |
| Run | at | a person ran a step and signed "I ran it and it worked"; `at` is the record's time |
| TestRun | at, result, commit, dirty, seconds, exit_code, output | one run of a demo step's test by a laptop's runner: `result` is `passed`, `failed` or `timed out`, `commit` the commit of the checkout tested, `dirty` `yes` or `no`, `seconds` how long it ran, `exit_code` as text (empty when it timed out), `output` the last lines of its output (at most 2,000 characters); a helper's record written by the laptop's runner, never a person's word, and it never holds the test's command (`docs/demo-tests.md`) |
| TalkTurn | at, by, asked, answered, answer, rests_on, drafted, version, kind | one turn of the team's talk with the one agent: when it was asked (UTC), who asked, their words (at most 1000 characters), `answered` (`yes` or `no`: the plan does not say), `answer` (a JSON list of at most 4 `[sentence, [index into rests_on, ...]]` pairs, each sentence at most 300 characters), `rests_on` (a JSON list of at most 6 `[kind, item id, line]` triples, each line as it read when asked, at most 200 characters), `drafted` (the sentence of a change it drafted, or empty) `version` (the version current when asked, or empty) and `kind` (`asked`: a person asked and the talk box answered; `says`: the talk box spoke first, `asked` and `by` empty; `reply`: a person's reply to a turn, `asked` holds their words and there is no answer; `helper`: an AI helper's question to the team, `asked` holds its words, `by` its name and there is no answer; a missing `kind` reads as `asked`); a helper's record, not signed |
| NotesEdit | at, by, who, undecided, said, from, seq | one write of the Notes page by the assistant: when (UTC, set by the gatekeeper), the person whose words it was written from (or empty), the whole "Who it is for" section after the write and the whole "Not decided yet" section (each a text holding a JSON list of at most 8 lines of 1 to 200 characters), the assistant's one or two sentences about the change (at most 300 characters) and what it was written from (built by the program, not the model) and its place in the line of edits (a whole number, one more than the highest the writer read); the newest edit is the state of Notes |
| Handout | at, laptop, by, why, brief | one part of the plan handed to one laptop: when (UTC), `laptop` (the copy name it goes to, or empty for "taken back from every laptop"), `by` (the person who asked for it through the talk box, or empty when the program chose it), `why` (one plain line, at most 300 characters) and `brief` (the helper's brief, at most 2000 characters, empty when none); a helper's record, signed by the laptop's helper identity: the team's word, not a person's signature |
| Room | tool, reading, left, at | how much room one laptop's own sign-in to one tool has left, a coarse reading (`docs/room.md`): `tool` (`claude` or `codex`), `reading` (`room`, `near` or `unknown`), `left` (0 to 100 in steps of 10, or empty when not known) and `at` (UTC, set by the gatekeeper when it is written, so the time of the reading); it never holds a sign-in, token, key, path or file content; a helper's record, signed by the laptop's helper identity: the team's word, not a person's signature |
| Taking | at, until, helpers, free | one laptop saying it is taking work until a time (`until`, UTC; `at` is set by the gatekeeper when it is written) with how many helpers its run may run at once (`helpers`, digits as text) and how many of those slots are free now (`free`, digits as text). A laptop is taking work while its newest one's `until` is later than now. A helper's record: the team's word, not a signature; never a sign-in, token, key or path |
| SignIn | tool, label, at | one sign-in to one tool on one laptop (switch `work_list`): `tool` (`claude`, `codex` or `opencode`), the `label` the person gave it (at most 40 characters) and `at` (UTC, set by the gatekeeper); never a token, key or path; a helper's record, written through the gatekeeper by the laptop's helper identity |
| GiveBack | at, reason, why, note, branch, commit, tests, by | a part given back to the open list by a helper that could not finish it (switch `work_list`): why (`near`, `ended` or `cap`), one plain line, the state note's path, the branch and its last commit, the last test results line, and who wrote the note (`helper` or `program`); a helper's record |
| ReportWriting | at, title, short | the prose head of a research report (`docs/research-shelf.md`): when (UTC), its `title` and `short` (the short version); one per report; a helper's record, signed by the laptop's helper identity: the team's word, not a person's signature |
| ReportSection | at, order, heading, text | one section of a report's prose: `order` (digits as text, from 1), `heading` and `text` (at most 2000 characters; a footnote mark in it is `[^<ResearchNote id>]`); a helper's record, not signed |
| Quote | at, by, text, start, end, words | a passage a person quoted from a report's section into the talk: who (`by`), the passage (`text`), `start` and `end` (character offsets in the section's text, digits as text) and `words` (their reaction, may be empty); a helper's record, written after the person's click: the team's word, not a person's signature |
| Reading | at, by, until | a person having a report open until a time (`until`, UTC); the newest one per person wins, as a `Taking` does; no selection is recorded; a helper's record, not signed |
| RunChange | at, setting, value, laptop, by, why | a person's change to one setting of tonight's run, said in Talk: `at` (UTC, set by the gatekeeper when it is written), `setting` (`until`, `keep`, `helpers`, `codex` or `test`), `value` (text; `until` a UTC stamp like `2026-12-11T14:00:00Z`, `keep` a whole percent 0 to 90, `helpers` 1 to 4, `codex` `on` or `off`, `test` a command of at most 500 characters or empty for none), `laptop` (a copy name, or empty for every laptop), `by` (the person who asked, at most 100 characters) and `why` (one plain line, at most 300 characters). A helper's record, signed by the laptop's helper identity: the team's word, not a person's signature; never a sign-in, token, key or path  |
| Picture | at, by, hash, ext, width, height, source, seconds, address | one image the team can pin on: `hash` (the sha256 hex of the file, also its name in the copy's `pictures` folder), `ext` (`png` or `jpg`), `width` and `height` (pixels, digits as text), `source` (`demo-step`, `pasted`, `video-frame` or `capture`), `seconds` (a video frame's time, else empty) and `address` (a capture's page address, else empty); a helper's record, not signed (`docs/pins.md`) |
| Pin | at, by, n, x, y, w, h, words, drawn | a person's note pinned on a picture: `n` (the number they saw on it), `x`, `y`, `w`, `h` (fractions 0 to 1 of the picture as decimal text; `w` and `h` are 0 for a point), `words` (1 to 500 characters) and `drawn` (the hash of the picture drawn with every pin's mark, or empty); a helper's record, not signed |
| PinReply | at, by, words | a reply to a pin (1 to 500 characters); a helper's reply is also linked `REPLIED` from its Agent; a helper's record, not signed |
| PinState | at, by, state | a pin's state, `open`, `done` or `wont`; the newest is in force; a helper's record, not signed  |
| DesignRound | at, by, count | a pin asked for options: `by` (the person who pinned), `count` (`3` or `4`, the versions asked); its state is read, never written; a helper's record, not signed |
| DesignVersion | at, by, n, title, branch, base, commit, files | one version a helper made for a round: `n` (1 up), `title` (1 to 120 characters), the scratch `branch`, `base` and `commit` (40-hex git ids) and `files` (the changed paths as JSON text of a list, at most 50, each at most 300 characters); a helper's record, not signed |
| DesignAdvice | at, by, n, why | the maker's own pick `n` for a round and one line of why (1 to 300 characters); a helper's record, not signed |
| DesignPick | at, by, n, words, message | a person's pick in a round: `n` (the version, or empty for a mix in words), `words` (1 to 500 characters, or empty for a plain pick) and `message` (the id of the Talk message that carried the brief, or empty); the newest is in force; a helper's record, not signed |
| Message | at, by, words | a person's message to one named agent: when (UTC), `by` (the person who clicked to send it) and `words` (1 to 500 characters); a helper's record, signed by the laptop's helper identity after the person's click: the team's word, not a person's signature |
| Question | title, at | what the team has not decided yet, asked by a person's signed change (`asks`, `docs/changes.md`); open until a Pick names it; `at` is the record's time |
| Option | title, at | one answer the team might give to a question; helpers may build several side by side until a person picks; `at` is the record's time |
| Raised | options, at | a helper's mark that a signed change clashes with its work, recorded with its `say-back` line: `options` is a JSON list of up to three titles of ways the team could go (`[]` when none), `at` the record's time; one per helper per version, its id worked out from both (`questions.raised_item_id`); it changes nothing in the plan, and a person may ask a question from it (a helper's record, not signed) |
| Pick | at, rested | a person's pick on a question, made by a signed change: `rested` is `evidence` (it names the research notes) or `best call`; its id is worked out from the change and the question |

`part_notes` and `drop_reasons` are texts: the format has no list type, so each holds a JSON list (`[part id, description]` pairs, `[part id, reason, words]` triples) sorted by part id, at most 2,000 characters. A copy takes a change that carries any of the three only if its own kinds file lists each of them on Version; drafting, preview and storing all refuse such a change on a copy without them, with the same line ("this copy's kinds have no product on a Version, so it takes no change that carries one"), before anyone is asked for a passkey. A copy made with the earlier team file (`kinds/team.toml` with the three fields taken off Version) starts, replays and takes every change that carries none of them. A copy needs the team kinds file with the three fields (`kinds/team.toml`, `copy-init --kinds`) to take a change that carries them; editing a copy's `kinds.toml` in place stops it starting.

## The team's links
| Link | From | To | What it means |
| --- | --- | --- | --- |
| OF | Version | Idea | the version belongs to the idea |
| OF | Heard | Version | the version that was heard |
| OF | SaidBack | Version | the version the line is about |
| OF | Heard | Message | the message that was heard |
| OF | Heard | Handout | the hand-off of a part to the helper's laptop that the helper heard |
| OF | SaidBack | Message | the message the line is about |
| OF | SaidBack | Overturn | the overturn the line is about (a helper's one line about a person's overturn of its own line; only adds, not a signed pair; the helper's slip grants `link SaidBack OF Overturn`) |
| REPLACES | Version | Version | the new version replaces an earlier one |
| PART_OF | Choice | Version | the part is part of the version |
| PART_OF | Choice | Choice | the part is nested under another part |
| PART_OF | ReportSection | ReportWriting | the section is part of that report's prose |
| DROPS | Version | Choice | the version drops the part |
| NEEDS | Choice | Choice | the part needs another part |
| SERVES | Work | Choice or Option | the work is done for the part, or for the option |
| TOOK | Agent | Work | the agent took the work |
| CHANGED | Work | File | the work changed the file |
| HEARD | Agent | Heard | the agent heard a version |
| SAID | Agent | SaidBack | the helper whose words the line holds |
| DECIDED | Agent | Decided | the helper whose choice it is |
| ABOUT | Decided | Work | the task the helper was on when it logged the choice |
| OF | Demo | Idea | the demo is the idea's |
| OF | Run | DemoStep | the step that was run |
| OF | TestRun | DemoStep | the step a test result is for |
| REPLACES | Demo | Demo | the new demo replaces an earlier one |
| STEP_OF | DemoStep | Demo | the step is in the demo's list |
| SHOWS | DemoStep | Choice | the part the step shows |
| SIGNED_BY | Version | Person | the person who signed the version |
| SIGNED_BY | Demo | Person | the person who signed the demo's steps |
| SIGNED_BY | Run | Person | the person who ran the step |
| SUPERSEDES | Event | Event | the new event replaces an earlier one |
| SUPERSEDES | Answers | Answers | the new list replaces an earlier one of the same idea |
| RECORDED_BY | Event | Person | the person who signed the event |
| RECORDED_BY | Answers | Person | the person who signed the list |
| LISTED_IN | ScoringLine | Event | the line is in the event's list (new and reused lines alike) |
| LISTED_IN | RequiredItem | Event | the item is in the event's list |
| ANSWERS_IDEA | Answers | Idea | the idea the list is for |
| ANSWERS_EVENT | Answers | Event | the event the list is for |
| MARK_IN | Mark | Answers | the list the mark is in |
| MARK_THING | Mark | Choice | the part the mark is about (live under some version of the idea) |
| MARK_THING | Mark | DemoStep | the demo step the mark is about (a step of a demo of the idea) |
| MARK_TARGET | Mark | ScoringLine | the scoring line a part answers |
| MARK_TARGET | Mark | RequiredItem | the required item a demo step shows |
| WORKS_FOR | Agent | Person | the person the agent works for |
| ADDED | Work | Dependency | the piece of work added the library (`docs/already-built.md`) |
| CREATED | Work | File | the piece of work made the file; the File item and its `CHANGED` link are made as for any changed file |
| NOTED | Agent | ResearchNote | the helper that saved the note |
| NOTED | Person | ResearchNote | the person who saved the note |
| SUPPORTS | ResearchNote | ScoringLine, Choice, Version, Idea or Option | the note backs it |
| CONTRADICTS | ResearchNote | ScoringLine, Choice, Version, Idea or Option | the note argues against it |
| CONCERNS | ResearchNote | ScoringLine, Choice, Version, Idea or Option | the note is about it, for or against nothing |
| REPLACES | ResearchNote | ResearchNote | the newer reading of a source replaces the older note |
| BASED_ON | Version | ResearchNote | the signed change cites the note (only a person's signed change writes it) |
| RUN_OF | ResearchRun | Idea or Version | the idea a crew run researched and the version of it that was current |
| STARTED_BY | ResearchRun | Person | the person whose Claude Code login the run used |
| FOUND_IN | ResearchNote | ResearchRun | the note was saved by a job of that run |
| REPORTS_ON | ResearchReport | ResearchRun | the report ends that run |
| TAGS | LineKinds | Event | the tags are the Event's (signed) |
| CHECKS | Check | ScoringLine | the line the check is about |
| CHECKED_IN | Check | ResearchRun | the run that made the check |
| ASKS_ABOUT | Card | ScoringLine | the line the question is about |
| CARD_IN | Card | ResearchRun | the run that asked it |
| JUDGES | Judgment | ScoringLine | the line the person judged (signed) |
| WEIGHED | Judgment | ResearchNote | a note the person weighed (signed) |
| ANSWERS | Judgment | Card | the card the judgment answers, when it does (signed) |
| ANSWERS | AskAnswer | Ask | the ask the answer is for (signed) |
| SUPERSEDES | Rights | Rights | the new signing replaces an earlier one (signed) |
| SUPERSEDES | AskAnswer | AskAnswer | a later answer to the same ask replaces an earlier one (signed) |
| RECORDED_BY | Rights | Person | who signed the rights (signed) |
| RECORDED_BY | AskAnswer | Person | who answered (signed) |
| LISTED_IN | RightsLine | Rights | the line belongs to this signing (signed) |
| LISTED_IN | RightsClass | Rights | the class belongs to this signing (signed) |
| ASKED | Agent | Ask | the helper that asked |
| ABOUT | Ask | Work | the task the helper was on, when it had one |
| SUPERSEDES | Judgment | Judgment | the new judgment replaces an earlier one of the same line (signed) |
| RECORDED_BY | Judgment | Person | the person who signed the judgment (signed) |
| RECORDED_BY | Overturn | Person | the person who signed the overturn (signed) |
| OVERTURNS | Overturn | Decided, SaidBack | the decided or said-back line the person overturns (signed) |
| ASKED | Person | TalkTurn | the person who asked (made only when that person is in the graph) |
| RESTS_ON | TalkTurn | Version, Choice, Agent, Work, ScoringLine, RequiredItem, TalkTurn or ResearchReport | a line of the plan the answer rests on |
| SENT_TO | Message | Agent | the agent the message is for (not `TO`: that name is the permission layer's) |
| ASKED_IN | Message, ResearchReport or ResearchRun | TalkTurn | the talk turn the message was offered in, or the question a research pass answers was asked in (made only when that turn is in the graph) |
| WRITES_UP | ReportWriting | ResearchReport | the prose is this report's |
| CITES | ReportSection | ResearchNote | the section marks this note as a footnote |
| FOLLOWS_UP | ResearchReport | ResearchReport | the new report follows up the older one |
| COMPARES | ResearchReport | ResearchReport | the report compares this report (one link per compared report) |
| QUOTES | Quote | ReportSection | the passage is in this section |
| QUOTED_IN | Quote | TalkTurn | the talk turn that carries the quote |
| READS | Reading | ResearchReport | the person has this report open |
| FOR | TalkTurn | Person | a person the turn is for; a turn with no `FOR` link is for everyone |
| MENTIONS | TalkTurn | Choice | a live part of the plan the turn's question or answer names |
| LED_TO | TalkTurn | Version | the change a person confirmed from what the turn drafted (a helper's link, written by the laptop that recorded the turn) |
| DECIDED_IN | Decided | TalkTurn | the turn whose answer the talk box wrote a "Decided by All-Nighter" line for |
| ASKED_TEAM | Agent | TalkTurn | the AI helper that asked the team (a `helper` turn) |
| WROTE_NOTES | Agent | NotesEdit | the talk box's Agent that wrote the edit |
| NOTES_FROM | NotesEdit | TalkTurn | the Talk turn an edit was written from (made only when that turn is in the graph) |
| HANDS | Handout | Choice | the part the handout gives to a laptop |
| REPLACES | Handout | Handout | the newer handout of a part replaces the earlier one it overrules or follows |
| READ_ROOM | Agent | Room | the laptop's own helper wrote this reading of its laptop's room |
| TAKES | Agent | Taking | the laptop's own helper said this laptop is taking work |
| RUNS_UNDER | Agent | SignIn | the agent runs under this sign-in |
| TO_SIGNIN | Handout | SignIn | the hand-off is for this sign-in |
| GIVES_BACK | GiveBack | Choice | the part given back |
| RETURNS | GiveBack | Handout | the hand-off it returns |
| GAVE_BACK | Agent | GiveBack | the agent that gave the part back |
| CARRIES | Handout | GiveBack | the hand-off carries this given-back note |
| CHANGES_RUN | Agent | RunChange | the laptop's own helper recorded this change to the run  |
| PINNED_ON | Pin | Picture | the picture the pin is on (not `ON`: that name is the permission layer's) |
| REPLIED | Agent | PinReply | the helper that wrote the reply |
| ROUND_ON | DesignRound | Pin | the pin that started the round |
| ROUND_FOR | DesignRound | Agent | the helper that owns the round (none when no helper owns the part) |
| ROUND_AFTER | DesignRound | DesignVersion | the version this round's pin was pinned on (a further round) |
| VERSION_OF | DesignVersion | DesignRound | the round the version is for |
| SHOWN_AS | DesignVersion | Picture | the version's picture (none when it could not be taken) |
| MADE_VERSION | Agent | DesignVersion | the helper that made the version |
| ADVICE_OF | DesignAdvice | DesignRound | the round the advice is for |
| ADVISED | Agent | DesignAdvice | the helper that gave the advice |
| PICK_IN | DesignPick | DesignRound | the round the pick is in |
| OF | Picture | DemoStep | the demo step the picture shows |
| OF | PinReply | Pin | the pin the reply is to |
| OF | PinState | Pin | the pin the state is for |
| OF | Heard | Pin | the pin the helper heard |
| ABOUT | Pin | Choice | a part the pin is about |
| ABOUT | Picture | Choice | a part the picture is about |
| SENT_TO | Pin | Agent | a helper the pin was sent to  |
| ASKS | Version | Question | the change that asked the question (signed) |
| ASKED_UNDER | Question | Choice | the part the question is about; none when it is about the whole product (signed) |
| OPTION_OF | Option | Question | the question the option answers (signed) |
| OFFERS_OPTION | Version | Option | the change that added the option (signed) |
| PICKS | Version | Pick | the change that made the pick (signed) |
| PICK_OF | Pick | Question | the question the pick settles (signed) |
| PICKED | Pick | Option | the option picked (signed) |
| BECAME | Pick | Choice | the part the picked option joined the plan as (signed) |
| RESTED_ON | Pick | ResearchNote | a note the pick rests on (signed) |
| RAISES | Raised | SaidBack | the said-back line the raise came with |
| RAISED_ON | Raised | Work | the helper's task the raise is about; none when the helper had no task |
| ASKED_FROM | Question | Raised | the raise the question was asked from (signed; written by the gatekeeper inside a person's change that carries `asked_from`, and taken once the raise has arrived, as `RESTED_ON` is taken once its note has) |

Work hangs under a part by `SERVES`, not `UNDER`, because `UNDER` is one of the gatekeeper's own links.

## Talk turns
A TalkTurn, its `ASKED` link, its `FOR` links (one for each person it is for; a name that is not a person in the graph is refused with one plain line), its `MENTIONS` links (one for each live part it names; an id that is not a live part is left out) and its `RESTS_ON` links are written by the laptop's helper under its slip (`talkrecords.SLIP_LINES`), so every copy shows what each person asked and what the answer rested on; none is signed and none changes a plan. A copy made with the team's file before talk turns takes the newer file as an upgrade and records no turn until it has, with one plain line ("This copy's kinds have no talk turns yet; ./start offers the upgrade."); a helper slip without the lines is refused with one too ("This laptop's helper slip does not allow talk turns yet; ./start offers a newer one.").

**What a turn led to.** `LED_TO` (TalkTurn to Version) ties a turn to the change a person confirmed from what the turn drafted, and `DECIDED_IN` (Decided to TalkTurn) ties a line the talk box decided to its turn, so "why did we drop X?" finds who said what in Talk and when. Both are a helper's links under the slip lines `link TalkTurn LED_TO Version` and `link Decided DECIDED_IN TalkTurn`, written by the program (never the model) from the laptop that recorded the turn. The page server keeps the draft's version id in the turn's file on that laptop (New change sends `talk_turn` with the draft); the 30-second background check writes `LED_TO` once that version is in the graph. `DECIDED_IN` is written right after the turn is recorded; the line's id is worked out as `decided.record` works it out. Talk's facts then carry one line for the version: "<person> asked in Talk at HH:MM UTC: “<question>”". With the `talk` switch on, a change's page shows "From Talk: ..." (`talk-record.js`).

**An AI helper's question to the team.** `ASKED_TEAM` (Agent to TalkTurn) ties a turn of kind `helper` (`asked` holds the helper's words, `by` its name, no answer) to the helper that asked (`talkrecords.record_helper_question`); it is a link of its own, not `ASKED`. The person's Talk list leaves `helper` turns out for now (`read_turns(..., helpers=True)` gives them). A copy whose kinds lack the link, or whose helper slip lacks the line `link Agent ASKED_TEAM TalkTurn`, refuses with one plain line and writes nothing.

## Notes edits
A NotesEdit, its `WROTE_NOTES` link from the laptop's talk box Agent and its `NOTES_FROM` link to the Talk turn it came from are written by the laptop's helper under its slip (`notesrecords.SLIP_LINES`) after a Team turn a person asked on that laptop, so every copy shows the same Notes page; none is signed and none changes a plan (`docs/notes.md`). `who` and `undecided` each hold the whole section after the edit, so the state of Notes is the newest edit: the highest `seq` (one more than the highest the writer read, because `at` holds whole seconds and two edits can share one), then `at`, then id. A copy made with a team file before Notes edits takes the newer file as an upgrade and records no edit until it has, with one plain line ("This copy's kinds have no Notes edits yet; ./start offers the upgrade."); a helper slip without the lines is refused with one too ("This laptop's helper slip does not allow Notes edits yet; ./start offers a newer one.").

## Handouts
A Handout, its `HANDS` link and its `REPLACES` link are written by the laptop's helper under its slip (`handout.SLIP_LINES`), so every copy shows which laptop has which part; none is signed and none changes a plan (`docs/handout.md`). A copy made with a team file before handouts takes the newer file as an upgrade and records no handout until it has, with one plain line ("This copy's kinds have no handouts yet; ./start offers the upgrade."); a helper slip without the lines is refused with one too ("This laptop's helper slip does not allow handouts yet; ./start offers a newer one."). The helper a part is handed to hears it: a `Heard` item `OF` the Handout, `HEARD` from the Agent, written under the slip line `link Heard OF Handout` (`handoutheard.SLIP_LINES`); without that line, or the kinds' `OF` pair, the helper is told nothing (`docs/handout.md`, "Hearing a hand-off").

## Room readings
A Room and its `READ_ROOM` link from the laptop's own helper are written by the laptop's `up` under the helper's slip (`room.SLIP_LINES`), only with the `room` switch on, so every copy shows how much room each laptop's own sign-ins have left; none is signed and none changes a plan. A copy made with a team file before room readings takes the newer file as an upgrade and records no reading until it has; a helper slip without the lines is refused with one plain line ("This laptop's helper slip does not allow room readings yet; ./start offers a newer one.").

## Taking work
A Taking and its `TAKES` link from the laptop's own helper are written under the helper's slip (`taking.SLIP_LINES`) by a running runner: one when it starts, a fresh one every `taking.EVERY_SECONDS` (each saying `until` now plus `taking.FOR_SECONDS`), and one whose `until` is now when it stops. A laptop counts as taking work while its newest Taking's `until` is later than now (`taking.live`); a crashed runner stops counting once its last `until` passes. Records only add, so the newest per laptop (by `at`; of two in one second the earlier `until` wins, as an ending record's `until` is its writing time; then the larger item id) is the one that counts (`taking.newest`). The runner also writes a fresh one whenever `free` changes (a helper starts or ends); the ending one has `free` 0. Another laptop leaves a laptop out of the hand-out while its newest `free` is 0; a record with no `free` falls back to the parts its Agents hold against its `helpers` (none saying means 1). Behind the `runner_next` switch (on in the shipped file); none is signed and none changes a plan. A copy made with a team file before this takes the newer file as an upgrade and records nothing until it has; a helper slip without the lines is refused with one plain line ("This laptop's helper slip does not allow taking work yet; ./start offers a newer one.").

## Run changes
A RunChange and its `CHANGES_RUN` link from the laptop's own helper are written under the helper's slip (`runchange.SLIP_LINES`) when a person asks in Talk for a different setting of tonight's run (behind the `orchestrator_decides` switch, on in the shipped file). A change counts for `runchange.LIFETIME_HOURS` (24) after its `at`; per setting and laptop the newest `at` wins (`runchange.in_force`), and for one laptop a change for every laptop and one for that laptop compete the same way, the newer winning (`runchange.for_laptop`). A change dated more than `runchange.CLOCK_SLACK_MINUTES` (5) ahead of the reader's clock does not count yet. A `test` change is code that runs on one laptop, so it counts only when that laptop wrote it for itself (`runchange.written_by`): its `laptop` is that copy, its own item id is one that copy made (an add-only copy checks a new item's id against the copy it came from when the record arrives, so another copy cannot make an id that looks like this one's) and the Agent whose `CHANGES_RUN` link carries it is that copy's own (a link's writer is not checked on arrival, so the Agent alone proves nothing); a `test` change for every laptop, or one a teammate wrote, is ignored and never hides this laptop's own. A copy made with the team file before run changes takes the newer file as an upgrade and records none until it has; a helper slip without the lines is refused with one plain line.

## Research notes
A ResearchNote, its `NOTED` link and its links to what it is about are written by helpers under their slips (`docs/research.md`); a person's signed change cites notes with `BASED_ON`. A copy made with the team's file before research notes takes the newer file as an upgrade (above) and refuses a change that carries `based_on` until then, with one plain line ("this copy's kinds have no ResearchNote, so it takes no change based on research notes; take the newer kinds file").

The crew's `ResearchRun` and `ResearchReport` and their four links are written by the laptop's helper under its slip (`research.CREW_SLIP_LINES`, `docs/crew.md`); none is signed. A copy made with the team's file before the crew takes the newer file as an upgrade, and the `crew` command refuses on such a copy with one plain line ("this copy's kinds have no research runs, so the crew cannot run; take the newer kinds file").

`Check` and `Card` and their links `CHECKS`, `CHECKED_IN`, `ASKS_ABOUT` and `CARD_IN` are written by the laptop's helper under its slip (`research.CREW_SLIP_LINES`, `docs/crew.md`); none is signed. A copy made with the team's file before them takes the newer file as an upgrade and refuses a judgment or a tagged event in one plain line until then (`docs/judgment.md`).

## Open questions
A Question, its Options and the Pick that settles it are written only by a person's signed change (four optional keys on the statement, `docs/changes.md`, "Open questions"). A Question is open until a Pick names it; an Option is set aside when its question has a Pick and the option is not the one picked. That is read, never written: no link says it, so two laptops that offer and pick at the same time still end with the same graph. A helper's Work may `SERVES` an Option and a note may `SUPPORTS`, `CONTRADICTS` or `CONCERNS` one, under a slip (`link Work SERVES Option`, `link ResearchNote SUPPORTS Option`). A copy made with the team's file before the questions refuses a change that carries any of the four keys in one plain line ("this copy's kinds have no Question, so it takes no change that asks one; take the newer kinds file") and takes it after the upgrade.

## The demo
A Demo, its DemoSteps and their Runs are written only by a person's signed `demo steps` and `demo run` (`docs/demo.md`), carried by the record action `person_statement`. A Demo is current when no Demo replaces it; demos fork as versions do, and when several are current the one with the newest `at` is the demo, a tie going to the larger id (`docs/demo.md`, "The current demo of an idea"). The saved example (`demo/sessions/example/kinds.toml`) holds the same kinds file as `kinds/team.toml`, so it is made again with `demo/sessions/make_example.py` whenever the file changes (`docs/example.md`).

An Event, its ScoringLines and RequiredItems, an Answers list and its Marks are written only by a person's signed `event` and `answers` (`docs/event.md`), on the same `person_statement` action. The event's kinds and links only add to the team's file before them, so a copy made with that file takes the newer one as an upgrade (above) and then signs both.

**Copies made earlier.** A copy folder holds its own `kinds.toml` and cannot be edited in place (above), so a copy made before the Demo, DemoStep and Run kinds existed has none of them. It refuses both demo statements with one plain line ("this copy's kinds have no Demo, so it cannot take demo steps; make the copy again with the team's current kinds file"), before anyone is asked for a passkey, and refuses a demo record that arrives from another copy on arrival, like any record its kinds do not allow. Such a copy takes the newer team file as an upgrade when it only adds (above); `start` offers it. A change of mind carrying `needs` needs only `NEEDS` from Choice to Choice, which the team's file has always had.

## A change
A change adds a new Version. It has a REPLACES link to the version it replaces, a PART_OF link from each part that is kept, and a DROPS link to each part that is dropped. Only a person's signed change writes them (`docs/changes.md`).

- A version is current when no version replaces it.
- When an idea has more than one current version (a fork), a part is live if it is live under at least one current version: it has a PART_OF path (through any parent parts) to that version, and that same version drops neither it nor any part on the path. A part nested under a dropped part is dropped with it.

## Libraries and created files
A Dependency, its `ADDED` link from a Work and a `CREATED` link from a Work to a File are written by helpers under their slips (`alreadybuilt.SLIP_LINES`: `add Dependency (name)`, `link Work ADDED Dependency`, `link Work CREATED File`), with no person signing, and only when the `built` switch is on (`docs/already-built.md`). A copy made with the team's file before them takes the newer file as an upgrade (above) and records nothing of the kind until it does.

## How an agent's work shows
An Agent TOOK a Work, and the Work SERVES a Choice. The Work CHANGED each File the first time it touched it. When the Agent hears a version, a Heard item is added: the Agent HEARD it, it is OF that version, and it carries the time. A helper that heard a version may add one SaidBack for it: the Agent SAID it, it is OF that version, and it carries the line and the time. A helper may add a Decided item for a choice it made: the Agent DECIDED it, it is ABOUT the Work the Agent was then on, and it carries the texts, the type and the time (`docs/decided.md`).

## Example
On Clipboard, Jonathan signs version 2, "You paste earlier copies from the keyboard, not from an app." It drops the parts "Background saver" and "Account sign-in".

- "Copy alerts" is a part nested under "Background saver", so it is dropped with it.
- "Pins", "History" and "Laptop link" are kept, each with a PART_OF link to version 2.
- "Laptop link" NEEDS "Account sign-in".

In the graph, version 2 has a REPLACES link to version 1 and a SIGNED_BY link to Jonathan, and two DROPS links: to "Background saver" and to "Account sign-in". Version 1 is no longer current. "Background saver" and "Account sign-in" are not live, and "Copy alerts" is not live because its parent is dropped.

## Messages
A Message, its `SENT_TO` link (to the one agent it is for) and its `ASKED_IN` link (to the talk turn it was offered in, when that turn is in the graph) are written by the laptop's helper under its slip (`talkrecords.SLIP_LINES`, `talkrecords.MESSAGE_LINES`), after a person's click in the talk box. A Message is signed by the laptop's helper identity: it is the team's word, not a person's signature, and it changes no plan. An agent has heard a message when it has a `HEARD` link to a `Heard` item that is `OF` the message; its one line back is a `SaidBack` that is `OF` the message (`talkrecords.messages_for` reads the unheard ones, `talkrecords.messages_sent` every one with when it was heard and what was said back). A copy made with the team file before messages takes the newer file as an upgrade and records no message until it has, with one plain line ("This copy's kinds have no messages yet; ./start offers the upgrade."); a helper slip without the lines is refused with one too ("This laptop's helper slip does not allow messages yet; ./start offers a newer one.").

## Pins
A Picture, a Pin, a PinReply and a PinState, with their links (`PINNED_ON`, `REPLIED` and the added pairs of `OF`, `ABOUT` and `SENT_TO`), are written by the laptop's helper under its slip (`pins.SLIP_LINES`) after a person's click, so a pin syncs to every laptop; none is signed and none changes a plan. Every value is text (numbers as digits, fractions as decimal text). Behind the `pins` switch (on by default); the full contract is `docs/pins.md`. A copy made with a team file before pins takes the newer file as an upgrade and records no pin until it has; a helper slip without the lines is refused with one plain line ("This laptop's helper slip does not allow pins yet; ./start offers a newer one.").

A DesignRound, a DesignVersion, a DesignAdvice and a DesignPick, with their nine links (`ROUND_ON` to `PICK_IN`), are written the same way under the slip's `design.SLIP_LINES`, none signed and none changing a plan; every value is text. Behind the `pins_options` switch (off by default, and only with `pins` on); a copy with a team file before them takes the newer file as an upgrade and records no round until it has, and a helper slip without the lines is refused with one plain line ("This laptop's helper slip does not allow design options yet; ./start offers a newer one.").
