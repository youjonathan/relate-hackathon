# Permission slips

A slip says what one helper may write to the shared memory. The gatekeeper checks every write action against the helper's slip before applying it.

## File format

A slip is a TOML file plus a signature file next to it, `<name>.toml.sig`: the base64 Ed25519 signature of the exact bytes of the `.toml` file, made with the owner's private key.

```toml
helper = "cloud-helper"
version = 1
allow = [
  "add Task (title, status)",
  "edit own Task (status)",
  "add Note (text)",
  "link Note ABOUT Task",
  "link Task TOUCHES CodeArea",
]
```

A slip may also carry the helper's public key, as a top-level line before the `allow` list:

```toml
key = "<base64 of the helper's raw 32-byte Ed25519 public key>"
```

This is the text `keys.save_public_key` writes, without the newline. The owner's signature covers the exact bytes, so the key line is signed too: edit it after signing and the slip is refused. A loaded slip exposes `key` (the public key) and `key_id` (its short fingerprint), both `None` when the slip has no key line. A key that is not base64 or not 32 bytes rejects the whole slip.

Only four keys are allowed: `helper` (lowercase name, letters, digits, hyphens), `version` (whole number, 1 or more), `allow` (list of strings) and, optionally, `key`. Any other key, a missing required key or a wrong type rejects the whole slip. No slip line can name the gatekeeper's own kinds and links (Helper, Slip, SlipLine, Refusal; see `docs/refusals.md`): they are not in the schema the grammar checks against.

## Grammar

One grant per string:

- `add <Kind> (<field>, ...)`
- `edit [own] <Kind> (<field>, ...)`
- `remove [own] <Kind>`
- `link <FromKind> <LINK> <ToKind>`
- `unlink <FromKind> <LINK> <ToKind>`

Every name is checked against the schema: the kind exists, fields belong to the kind and are not reserved (`id`, `created_by`), the link type exists and allows that pair. No wildcards. One bad line rejects the whole slip, and the error names the line. `own` limits a grant to items the helper itself created.

A link action the schema does not allow (for example `unlink Task APPLIES_TO CodeArea`) is refused with no missing line, because no slip line could grant it.

Removing an item that has an attached link the schema forbids (only possible if something wrote to the store outside the gatekeeper) is refused with the normal remove headline (`<helper> may not remove <Kind>`). The reason names the forbidden link and says no slip line can grant it, and the missing lines list only grants the slip grammar accepts.

A conflict between two signed slips refuses everything, even if a slip is passed to the check alongside it.

Refusals print the missing grant in its canonical form (fields sorted, single spaces), so the line shown is one the owner can paste into the slip.

## The seven rules

1. Default is deny: anything a slip does not grant is refused.
2. Only the owner changes slips; every slip is signed with the owner's key. A slip whose signature does not verify is never used.
3. Removing an item is allowed only if the helper may also remove (unlink) every link attached to it.
4. A copy checks against the newest slip version it knows for that helper.
5. Slips work on kinds of item and their fields, not on single items. The one extra: a grant may be limited to items the helper itself created (`own`).
6. Any helper may read everything: slips govern writes only.
7. The gatekeeper holds signing keys, never the helper.

## How signing works

The owner signs a slip (`sign_slip`), which first parses it (a slip that does not parse is never signed, so no `.sig` is written) and then writes the `.sig` file. A copy loads a slip only if the signature verifies against the owner's public key. Edit one byte after signing and the slip is refused. A slip book keeps the newest valid version per helper; an older version arriving later is ignored. Two different signed slips with the same helper and version make that helper unusable (everything refused) until a higher version arrives. The refusal says so (two different signed slips claim that version), not that the helper has no slip.

## A refused example

The cloud helper tries to remove the decision "decision-email-login", which is linked to a code area:

- Headline: `cloud-helper may not remove Decision`
- Reason: `cloud-helper's slip (version 1) has no lines "remove Decision", "unlink Decision APPLIES_TO CodeArea".`
- Missing lines: `remove Decision` and `unlink Decision APPLIES_TO CodeArea`
