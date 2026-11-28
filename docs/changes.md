# A person's signed change of mind

A change of mind is one statement a person signs with their passkey (`docs/passkeys.md`): who, on which laptop, the new version's id, the idea, the sentence, the reason, the version it replaces, and for each choice of that version whether it stays or goes, plus any new choices. The code is in `src/gatekeeper/changes.py` (the statement), `actions.py` (`ChangeOfMind`), `store.py` (`apply_change`) and `gatekeeper.py`.

It works only on a copy whose kinds file has the `[signed]` table (`docs/kinds.md`) and the team's kinds Idea, Version, Choice and Person with the links OF, REPLACES, PART_OF, DROPS and SIGNED_BY. No slip line grants a change of mind or any of the signed kinds and links.

## The statement
`changes.build_statement(person, copy, version, idea, sentence, reason, replaces, stays, goes, adds, idea_title)` returns the canonical text (`passkeys.canonical_statement`: keys sorted, no spaces, strings and lists of strings only). `changes.parse_statement(text)` reads it back and raises `ChangeError` for anything else. The keys are exactly:

- `what`: `change of mind`
- `person`: the signer's name; `copy`: the laptop's name
- `version`: the new Version's id, `version-<copy>-` and then letters and digits only
- `idea`: the Idea's id; `idea_title`: present only for an idea's first version, which adds the Idea (its id is `idea-<copy>-...`)
- `sentence` and `reason`: text, neither empty
- `replaces`: the replaced version's id, or `""` for an idea's first version
- `stays` and `goes`: lists of choice ids, written sorted
- `adds`: a list of `"<new choice id>|<parent id>|<title>"`; a new id is `choice-<copy>-...`, the parent is the new version, a choice in `stays` or an earlier new choice (a title may hold `|`)

The record number and `seen` are not part of the statement, so a sync that arrives while the person waits for the fingerprint breaks nothing. At most 200 entries in each of `stays`, `goes` and `adds`; no id is used for two things.

## The action
`{"action": "change_of_mind", "statement": <text>, "assertion": {"authenticator_data", "client_data_json", "signature"}, "credential": <base64url>}` inside an ordinary record, signed with the person's carrier key (the `key` in their slip, kept in the laptop's `keys/`).

## Every check
On the laptop (`Gatekeeper.submit_change(person, statement, assertion, credential)`; the channel names the person), on arrival, and in the order given:
1. The carrier key signs the record and the slip binds it to the record's copy. On arrival a record that fails this is `stopped`, as for any record. Locally the copy must hold the person's key, or the request is refused ("cannot sign on this copy").
2. The action's shape, the copy's kinds, and the statement parse. Failure: `invalid` (refused, step `invalid`, on arrival).
3. The signer's newest slip holds a passkey. Otherwise refused, step `slip`: "a helper cannot sign a change of mind".
4. The statement's `person` is the signer and its `copy` is the record's copy ("the statement names another person" or "another copy", step `invalid`).
5. `credential` is the slip's ("the passkey is not the one in the slip", step `slip`).
6. `passkeys.verify_assertion(statement, assertion, slip passkey, {slip origin})` passes ("the passkey signature does not match this change", step `slip`; the reason says which check failed).
7. The statement fits this copy's graph (step `invalid`): `version` is free; for a first version the Idea is free (`idea_title`), or the idea exists and has no Version; otherwise `replaces` is a Version of the idea; every top-level choice of the replaced version (PART_OF it) is in `stays` or `goes` exactly once and nothing else is; every id in them is a Choice; every new id is free and carries the copy's name; every parent is the new version, a choice in `stays` or an earlier new choice.

Replay at start and `rebuild` repeat steps 2, 4 to 7 against the log, using the signer's current slip; a log that fails stops the copy starting.

## What one change writes
In one transaction, all or nothing: the Version (`sentence`, `reason`, and `at` from the record's own time), the Idea first when `idea_title` is given, `OF` the Idea, `REPLACES` the replaced version, `PART_OF` from each choice in `stays` to the new version, `DROPS` to each choice in `goes`, each new Choice with its `PART_OF` to its parent, the Person (one item per name; added if absent) and `SIGNED_BY`. Every copy ends with the same graph (`compare`). The same record arriving twice changes nothing.

## Refusals
A change refused locally is an `invalid` or `refused` outcome (and a line in `refusals.jsonl`). A change refused on arrival is a `refused` log entry and a Refusal item whose headline says why (`python -m gatekeeper why DIR`); the Refusal touches the version the change meant to replace. A helper's change, a bad assertion, a wrong credential, a statement naming another person or copy and a statement that does not fit are all refused. A record whose carrier-key signature is bad is `stopped`: nothing is logged.

## Drafting and the preview
`python -m gatekeeper change-draft DIR --person NAME ...` writes an unsigned statement to `DIR/drafts/<version>.json` (`{"statement": <text>}`) and prints its exact text and the preview. Every top-level choice of the replaced version stays unless `--goes` names it. Nothing signs at the command line: a person signs the text with their passkey in the app, which gives it to a running gatekeeper.

`Gatekeeper.preview_change(statement)` runs `sorting.what_if` (`docs/sorting.md`) for the statement's replaced version, sentence and `goes` on this copy's graph and saves nothing. New choices are not part of the preview. It raises `ChangeError` for a text that is not a change of mind that fits the graph, and for a first version (nothing to compare). The command-line preview runs on a scratch copy of the graph folder, so the real graph is never opened for writing.

## Tests
`tests/test_changes.py` uses software passkeys, which give none of the protection a real passkey gives.
