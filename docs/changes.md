# A person's signed change of mind

A change of mind is one statement a person signs with their passkey (`docs/passkeys.md`): who, on which laptop, the new version's id, the idea, the sentence, the reason, the version it replaces, and for each choice of that version whether it stays or goes, plus any new choices. The code is in `src/gatekeeper/changes.py` (the statement), `actions.py` (`ChangeOfMind`), `store.py` (`apply_change`) and `gatekeeper.py`.

It works only on a copy whose kinds file has the `[signed]` table (`docs/kinds.md`) and the team's kinds Idea, Version, Choice and Person with the links OF, REPLACES, PART_OF, DROPS and SIGNED_BY. No slip line grants a change of mind or any of the signed kinds and links.

## The statement
`changes.build_statement(person, copy, version, idea, sentence, reason, replaces, stays, goes, adds, idea_title, product, part_notes, drop_reasons)` returns the canonical text (`passkeys.canonical_statement`: keys sorted, no spaces, strings and lists of strings only). `changes.parse_statement(text)` reads it back and raises `ChangeError` for anything else. The keys are exactly:

- `what`: `change of mind`
- `person`: the signer's name; `copy`: the laptop's name
- `version`: the new Version's id, `version-<copy>-` and then letters and digits only
- `idea`: the Idea's id; `idea_title`: present only for an idea's first version, which adds the Idea (its id is `idea-<copy>-...`)
- `sentence` and `reason`: text; the sentence is never empty, and the reason is never empty except for an idea's first version, which may have none (every later version says why)
- `replaces`: the replaced version's id, or `""` for an idea's first version
- `stays` and `goes`: lists of choice ids, written sorted
- `adds`: a list of `"<new choice id>|<parent id>|<title>"`; a new id is `choice-<copy>-...`, the parent is the new version, a choice in `stays` or an earlier new choice (a title may hold `|`)
- `product`, `part_notes` and `drop_reasons`: each present only when it holds something (see below)

### What the product is, what each part is, why a part was dropped
Three optional parts say what the product is as of this version. Every version carries all three whole, not only what changed, so the Product screen reads only the current version. A statement without them parses, verifies and replays, and its text is the same as that of any statement without them.

- `product`: one text, what the product is as of this change. Not blank; at most 2,000 characters.
- `part_notes`: a list of `"<part id>|<description>"`, one description for each part of this version that has one. A part named is live under this version: a part kept from the replaced version (a nested one too) or a part added here. A dropped part is refused ("takes a reason, not a description"). One note for each part.
- `drop_reasons`: a list of `"<part id>|<reason>|<the team's words>"`, one for each part this change drops that has one. A part named is dropped by this change: one the change lists in `goes` or one nested under it, and not kept some other way. The words are the team's words the reason came from, or nothing (`"<part id>|<reason>|"`). The reason holds no `|`; the words may. One reason for each part.

Each list is written sorted by part id and is 1 to 200 entries when present; a key that is present and empty is not a statement. Each part id is a valid item id (a `|` in one is refused when the statement is built, for part notes and drop reasons alike). The texts follow the rules of the sentence and add a stricter one: no control characters (no line break, no tab). Each text is at most 2,000 characters. Each list as the Version keeps it (below) is also at most 2,000 characters, so a statement whose notes together run longer is refused when it is built. `size_problem` checks the whole record against the one-line limit.

The record number and `seen` are not part of the statement, so a sync that arrives while the person waits for the fingerprint breaks nothing. At most 200 entries in each of `stays`, `goes` and `adds`; no id is used for two things.

## The action
`{"action": "change_of_mind", "statement": <text>, "assertion": {"authenticator_data", "client_data_json", "signature"}, "credential": <base64url>}` inside an ordinary record, signed with the person's carrier key (the `key` in their slip, kept in the laptop's `keys/`).

## Every check
On the laptop (`Gatekeeper.submit_change(person, statement, assertion, credential)`; the channel names the person), on arrival, and in the order given:
1. The carrier key signs the record and the slip binds it to the record's copy. On arrival a record that fails this is `stopped`, as for any record. Locally the copy must hold the person's key, or the request is refused ("cannot sign on this copy").
2. The action's shape, the copy's kinds, the statement parse, and the statement's `copy` being the record's copy. Failure: `invalid` (on arrival refused, step `invalid`, headline "the change is not valid here"; the reason names the two copies).
3. The signer's newest slip holds a passkey. Otherwise refused, step `slip`: "a helper cannot sign a change of mind".
4. The statement's `person` is the signer ("the statement names another person", step `invalid`).
5. `credential` is the slip's ("the passkey is not the one in the slip", step `slip`).
6. `passkeys.verify_assertion(statement, assertion, slip passkey, {slip origin})` passes ("the passkey signature does not match this change", step `slip`; the reason says which check failed).
7. The statement fits this copy's graph (step `invalid`): `version` is free; for a first version the Idea is free (`idea_title`), or the idea exists and has no Version; otherwise `replaces` is a Version of the idea; every top-level choice of the replaced version (PART_OF it) is in `stays` or `goes` exactly once and nothing else is; every id in them is a Choice; every new id is free and carries the copy's name; every parent is the new version, a choice in `stays` or an earlier new choice; every part in `part_notes` is kept (in `stays` or nested under one) or added here; every part in `drop_reasons` is in `goes` or nested under one (`Store.change_facts` works out which parts are kept and which are dropped, only when the statement has notes or reasons).

Before any of this, a local request is refused as `invalid` ("the record is too big to share") if the record's line, as `sync` writes it, would be longer than the 1,000,000 bytes a copy reads in a line. This holds for every record a copy signs, a helper's or a person's, and is checked before anything is applied, signed or logged. Quote marks, control characters and non-ASCII text take more bytes written out than typed, so a long statement can pass the count of characters and still fail here. `change-draft` and `preview_change` give the same refusal (allowing for the assertion, which is not yet made), so a person never signs a change that no copy could take.

Replay at start and `rebuild` repeat steps 2 to 7 against the log, except that steps 3, 5 and 6 are checked against any owner-signed person slip this copy holds for the signer whose credential matches the record and whose passkey and origin verify its assertion, not only the newest. So a newer slip that changes only the origin (or the passkey or credential) leaves earlier changes replaying; a hand-edited statement or assertion still fails and stops the copy starting, with a message that does not advise rebuilding (a rebuild would refuse the same record). A new record arriving from another copy is still checked against the signer's newest slip.

## A replaced version that has not arrived
A change whose replaced version (or idea, or a choice it keeps) is not in this copy's graph yet waits. The change's signed `seen` names the records its copy had read, and the replaced version is one of them whenever the signer's copy held it, so a copy takes the change in only after it has read the same records (`docs/sync.md`, the waiting rule). A waiting change is not logged, the read position does not move, and nothing is refused: it is read again at the next pull and accepted once the version has arrived. With three or more copies this happens when a change signed on one copy that had already received a version from a second copy reaches the third copy before that version does. A change that still does not fit once everything it had read is here (a replaced version that does not exist, a choice listed twice) is refused as before, step `invalid`.

## What one change writes
In one transaction, all or nothing: the Version (`sentence`, `reason`, and `at` from the record's own time; and `product`, `part_notes` and `drop_reasons` when the statement has them), the Idea first when `idea_title` is given, `OF` the Idea, `REPLACES` the replaced version, `PART_OF` from each choice in `stays` to the new version, `DROPS` to each choice in `goes`, each new Choice with its `PART_OF` to its parent, the Person (one item per name; added if absent) and `SIGNED_BY`. The kinds file has no list type, so the Version keeps `part_notes` as a text holding a JSON list of `[part id, description]` pairs and `drop_reasons` as a text holding a JSON list of `[part id, reason, words]` triples, each sorted by part id (`changes.stored_part_notes`, `stored_drop_reasons`); `product` is plain text. A version signed without them has no such field. Every copy ends with the same graph (`compare`). The same record arriving twice changes nothing.

## Refusals
A change refused locally is an `invalid` or `refused` outcome (and a line in `refusals.jsonl`). A change refused on arrival is a `refused` log entry and a Refusal item whose headline says why (`python -m gatekeeper why DIR`); the Refusal touches the version the change meant to replace. A helper's change, a bad assertion, a wrong credential, a statement naming another person or copy and a statement that does not fit are all refused. A record whose carrier-key signature is bad is `stopped`: nothing is logged.

## Drafting and the preview
`python -m gatekeeper change-draft DIR --person NAME ...` writes an unsigned statement to `DIR/drafts/<version>.json` (`{"statement": <text>}`) and prints its exact text and the preview. `--product TEXT`, `--part-note PART TEXT` and `--drop-reason PART REASON` (each of the last two as many times as there are parts) write the three parts above; `--words TEXT` right after a `--drop-reason` gives the team's words for it. PART is a choice id, or the title of a part added in the same draft with `--add` or `--add-under` (`changes.name_parts`; a title two added parts share is refused). The printed text is the text a person signs. Every top-level choice of the replaced version stays unless `--goes` names it. Nothing signs at the command line: a person signs the text with their passkey in the app, which gives it to a running gatekeeper.

`Gatekeeper.preview_change(statement)` runs `sorting.what_if` (`docs/sorting.md`) for the statement's replaced version, sentence and `goes` on this copy's graph and saves nothing. New choices, the product statement, the descriptions and the reasons are not part of the preview, which is the sorting only; the draft's printed text, which the page shows before signing, holds them. It raises `ChangeError` for a text that is not a change of mind that fits the graph, and for a first version (nothing to compare). The command-line preview runs on a scratch copy of the graph folder, so the real graph is never opened for writing.

## Tests
`tests/test_changes.py` and `tests/test_product_fields.py` use software passkeys, which give none of the protection a real passkey gives. The second file holds the three parts: parsing and every check, the old statements byte for byte, drafting at the command line and through the page server, signing, the graph, replay, rebuild, a second copy and `pagedata`, with the Product screen's own words.
