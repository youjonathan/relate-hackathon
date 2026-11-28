# Kinds files

A kinds file lists the kinds of item a project has, the fields of each kind and the links allowed between kinds. It is a TOML file, read with Python's `tomllib` by `kinds.load`. The two in `kinds/` are checked by `tests/test_kinds_files.py`; `tests/test_kinds.py` checks that `kinds.load` refuses each file that breaks a rule.

## Format
Top-level keys, and only these:

- `name`: the file's name, lowercase (`"shop"`, `"team"`).
- `add_only`: true or false. True means records of these kinds are only ever added, never edited or removed.
- `[kinds.<Kind>]` tables, each with `fields` (a list of field names) and, optionally, `named_by` (one of that kind's fields: one item per value of that field).
- `[links]`: each key is a link name, each value a list of `[from kind, to kind]` pairs.

Rules the test checks:

- Every kind, field and link name matches `schema.IDENTIFIER`.
- No field is a reserved field (`schema.RESERVED_FIELDS`) and no field repeats within a kind.
- `named_by` is one of its kind's fields.
- No kind name is one of the gatekeeper's own kinds (`schema.SYSTEM_KINDS`) and no link name is one of its own links (`schema.SYSTEM_LINKS`). The permission queries tell system links apart by name, so a kinds file never reuses those names.
- Every link pair is two kinds defined in the same file, and no pair repeats under one link.

## How a copy gets its kinds
A copy checks everything by its own kinds file, not by the repo's.

- `copy-init DIR --name NAME --owner-pub PATH [--kinds PATH]` checks the kinds file (default `kinds/shop.toml`), copies it into the copy folder as `kinds.toml` and writes its sha256 in `copy.toml` as `kinds_sha256`. A file that breaks a rule above makes no copy; the error names the file and the problem.
- Every start of a copy (`serve`, `sync`, `rebuild`, `slip-install`) and every read-only command (`status`, `why`, `may`, `who-may`, `clashes`, `clash`, `compare`) loads `kinds.toml` first. If its sha256 is not the one in `copy.toml`, the command stops with one line saying the kinds file changed after the copy was made.
- A copy folder made before kinds files has no `kinds.toml` and no `kinds_sha256`, and uses the shop's kinds.
- `demo-setup` makes both copies with the shop's kinds.
- `slip-sign` reads slips against `--kinds PATH` (default `kinds/shop.toml`), so a slip for a copy on the team's kinds is signed with `--kinds kinds/team.toml`.
- Two copies that sync can hold different kinds files. Each checks every arriving record by its own file.

`kinds.load(path)` reads a file into an immutable `kinds.Kinds` (name, `add_only`, the fields of each kind, `named_by`, the links and their pairs, and the file's sha256). `schema.KINDS` and `schema.LINKS` are the shop's, loaded from `kinds/shop.toml`; functions that check names take a `kinds` argument that defaults to the shop's.

## The two files
- `kinds/shop.toml` is the made-up shop in the existing demo: Decision, Rule, Task, Note and CodeArea, the kinds `schema.KINDS` and `schema.LINKS` hold. `add_only` is false.
- `kinds/team.toml` is the team's: ideas, their versions, the choices in each version and the work helpers do under a choice. `add_only` is true.

## The team's kinds
`at` fields hold a UTC time as text, for example `2026-11-28T17:00:00Z` (the same form the change log uses).

| Kind | Fields | What it is |
| --- | --- | --- |
| Idea | title, text | what the team is building |
| Version | sentence, reason, at | one version of an idea: a person's signed sentence and the reason; may replace an earlier version |
| Choice | title, text | a design choice: part of a version, or part of another choice |
| Work | title, at | a task a helper took, under a choice |
| File | path | a file a piece of work changed, recorded the first time; one item per path (`named_by = "path"`) |
| Heard | at | a helper heard a version |
| Person | name | a teammate who can sign |
| Agent | name, tool | an AI coding helper at work (the gatekeeper's own Helper kind is the signer on a laptop) |

## The team's links
| Link | From | To | What it means |
| --- | --- | --- | --- |
| OF | Version | Idea | the version belongs to the idea |
| OF | Heard | Version | the version that was heard |
| REPLACES | Version | Version | the new version replaces an earlier one |
| PART_OF | Choice | Version | the choice is part of the version |
| PART_OF | Choice | Choice | the choice is nested under another choice |
| DROPS | Version | Choice | the version drops the choice |
| NEEDS | Choice | Choice | the choice needs another choice |
| SERVES | Work | Choice | the work is done for the choice |
| TOOK | Agent | Work | the agent took the work |
| CHANGED | Work | File | the work changed the file |
| HEARD | Agent | Heard | the agent heard a version |
| SIGNED_BY | Version | Person | the person who signed the version |
| WORKS_FOR | Agent | Person | the person the agent works for |

Work hangs under a choice by `SERVES`, not `UNDER`, because `UNDER` is one of the gatekeeper's own links.

## A change of mind
A change of mind adds a new Version. It has a REPLACES link to the version it replaces, a PART_OF link from each choice that stays, and a DROPS link to each choice that goes.

- A version is current when no version replaces it.
- A choice is live when it has a PART_OF path (through any parent choices) to a current version and no current version DROPS it or any choice on that path. A choice nested under a dropped choice goes with it.

## How a helper's work shows
An Agent TOOK a Work, and the Work SERVES a Choice. The Work CHANGED each File the first time it touched it. When the Agent hears a version, a Heard item is added: the Agent HEARD it, it is OF that version, and it carries the time.

## Example
On the volunteer shift app, Maya signs version 2, "by text message; no app for volunteers". It drops the choices "calendar view" and "Google sign-in".

- "drag-to-swap" is a choice nested under "calendar view", so it goes too.
- "dashboard", "shift matching" and "reminders" stay, each with a PART_OF link to version 2.
- "reminders" NEEDS "Google sign-in".

In the graph, version 2 has a REPLACES link to version 1 and a SIGNED_BY link to Maya, and two DROPS links: to "calendar view" and to "Google sign-in". Version 1 is no longer current. "Calendar view" and "Google sign-in" are not live, and "drag-to-swap" is not live because its parent is dropped.
