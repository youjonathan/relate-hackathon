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

A slip may also carry the helper's public key and the copy that helper signs for, as top-level lines before the `allow` list:

```toml
key = "<base64 of the helper's raw 32-byte Ed25519 public key>"
copy = "laptop"
```

`copy` is a copy name (lowercase letters, digits and hyphens, starting with a letter, at most 64 characters). A slip with a `key` line must also carry a `copy` line, otherwise the slip is rejected (fail closed). This binds the helper to one copy through the owner's signature: a copy accepts a record only if the newest slip for its helper names the record's `copy`, and signs for a helper locally only if the slip names this copy. So a copy that holds only its own helper's key cannot pass records off as another copy's. A slip with `copy` and no `key` is allowed (it binds nothing yet). A loaded slip exposes `copy` (`None` when absent). A helper's key and copy are meant to stay fixed: a newer slip that changes them stops older records verifying or matching.

The `key` text is what `keys.save_public_key` writes, without the newline. The owner's signature covers the exact bytes, so the key and copy lines are signed too: edit them after signing and the slip is refused. A loaded slip exposes `key` (the public key) and `key_id` (its short fingerprint), both `None` when the slip has no key line. A key that is not base64 or not 32 bytes rejects the whole slip.

Only twelve keys are allowed: `helper` (lowercase name, letters, digits, hyphens), `version` (whole number, 1 or more), `allow` (list of strings) and, optionally, `key`, `copy`, the three passkey lines (next section) and the three GitHub lines and `github_from` (the section after). Any other key, a missing required key or a wrong type rejects the whole slip. No slip line can name the gatekeeper's own kinds and links (Helper, Slip, SlipLine, Refusal; see `docs/refusals.md`): they are not in the kinds the grammar checks against.

## A person's slip
A slip for a person carries three more top-level lines, all together or none:

```toml
passkey = "<base64url of the passkey's public key in SubjectPublicKeyInfo DER>"
credential = "<the passkey's credential id, base64url>"
origin = "http://localhost:8765"
```

- `passkey` is what a browser's `getPublicKey()` returns, in unpadded base64url. It must be a P-256 key (`passkeys.is_p256_key`); any other key is refused.
- `credential` is the passkey's credential id in unpadded base64url, 1 to 1,023 bytes.
- `origin` is the exact page origin the person signs from: `http` or `https`, host `localhost`, an optional port (1 to 65535, no leading zero, and never `:80` on `http` or `:443` on `https`, which browsers leave out of an origin), no path and no trailing slash.
- A slip with `passkey` must also carry `key` and `copy`: the carrier key (the person's gatekeeper-side signing key, as for a helper) and the laptop the person signs on. Without them the slip is refused.
- A missing line, a wrong type or a malformed value rejects the whole slip with a plain reason.

A loaded slip exposes `passkey`, `credential`, `origin`, `passkey_fingerprint` (`passkeys.key_fingerprint`, four groups of four hex characters) and `is_person` (true when the slip carries a passkey or, below, a GitHub key); all are `None` or false on a helper's slip. A newer slip that changes `key` stops older records verifying (the signature check uses the newest slip's key). A newer slip that changes `passkey`, `credential` or `origin` does not stop a person's earlier changes replaying: on replay each is checked against any owner-signed slip of the person this copy holds whose passkey, credential and origin match it. A new change arriving from another copy is checked against the person's newest slip.

## A person's slip, GitHub form
A person who signs with a key registered on their GitHub account (`docs/github-signin.md`) has three lines in place of the passkey's, all together or none:

```toml
github = "jonathan-gh"
github_id = "4242"
github_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI..."
```

- `github` is a GitHub login: 1 to 39 letters, digits and single hyphens, not starting or ending with a hyphen. Logins compare without regard to case (`Slip.is_login`).
- `github_id` is the account's number: digits, no leading zero, at most 20.
- `github_key` is `ssh-ed25519`, one space and the base64 of SSH's wire form of a 32-byte Ed25519 key, with no comment. Any other text rejects the slip.
- Always with `key` and `copy` (the carrier key and the laptop the person signs on), and never with `passkey`, `credential` or `origin`.
- Optionally `github_from` (digits, from 1; only with the GitHub lines): written by the switch of a passkey person, the first record number on the slip's `copy` that must be GitHub-signed. On arrival, a record of the person from that copy numbered below it is checked against the latest passkey slip of the history with the same `key` and `copy`, and one at or above it needs the GitHub signature; replay and `rebuild` try every slip of the person by its own form (`docs/github-signin.md`). A slip for a new person has none.
- A loaded slip exposes `github`, `github_id`, `github_key`, `github_from`, `github_fingerprint` (the first 16 hex characters of the SHA-256 of the raw 32-byte key, four groups of four), `form` (`"passkey"` or `"github"`; `None` for a helper's slip) and `is_person` (true for both forms).
- `person-slip DIR NAME --github LOGIN [--key-fingerprint FP] [--repo OWNER/REPO] OUT` writes one, and the next version of an existing person's slip with the same `key` and `copy` when NAME already has a carrier key in the copy (the switch of a passkey person, which also writes `github_from` = this copy's last own record number plus one; run it on NAME's own copy, and sign nothing between writing the slip and installing it). It reads GitHub and asks the owner to compare the key's fingerprint by voice, video or in person. `slips.github_slip_text` writes the text, which allows the space in the key. `slip-sign` prints the login and the key's fingerprint for such a slip.

### Admitting a person
`person-slip DIR NAME --passkey=B64URL --credential=B64URL --origin ORIGIN OUT` (or `--from FILE`, a JSON file holding exactly `passkey`, `credential` and `origin` as text, instead of the three options; write the two ids with `=` because base64url can start with `-`) checks the lines, makes a carrier key for NAME in copy DIR's `keys/` (as for a helper) and writes the unsigned slip to OUT: `helper = NAME`, `version = 1`, the `key`, `copy`, `passkey`, `credential` and `origin` lines and an `allow` list of only what a person adds beside a signed change: `add Choice (text, title)` and `link Choice NEEDS Choice`. It prints the passkey's fingerprint and the next two steps: `slip-sign` (with the copy's kinds file), then `slip-install` on every copy. `person-slip` runs once, on the person's own laptop's copy. It refuses a name that is not a lowercase name, a bad passkey line, a slip the copy's kinds cannot hold (the shop's kinds have no Choice), an OUT that exists and a NAME that already has a key; a refusal leaves no key behind.

`slip-sign` prints one line per person slip with the passkey's fingerprint. The owner compares it with the fingerprint the person's page shows. The page works it out in the browser from the key it has just made (SHA-256 of the SubjectPublicKeyInfo, as `passkeys.key_fingerprint`), never from what the server reports, and shows it only for a key made in that visit; the command works it out from the request file. Both of those would agree on a request any program on the laptop posted, so the comparison means something only because the page's fingerprint comes from the person's own key: a difference means the slip holds a different key than the person made. `start` with more than one request file for the person lists them all and asks for the first four characters of the one the page shows; it then reads the folder again, admits only a group that matches exactly one request, and shows that request's whole fingerprint for a last yes/no.

A gatekeeper that is running (`up`) takes in a new slip within one sync round: each round it publishes the copy's slips to `SHARED/slips/`, installs the ones other copies published (through `install_slip`'s checks), and reads the copy's `slips/` folder again on its writer thread if it holds a slip it has not read, remaking the permission layer in the graph (`docs/sync.md`, "Slips"; `Gatekeeper.reload_slips()`). Nothing needs a restart. `person-slip` runs once, on the person's own laptop's copy, and `slip-sign` once; `slip-install` runs on the copy where the owner works, and the signed slip reaches every other copy through the shared folder (or run `slip-install` on each). A record from another laptop signed with a person's key, stopped earlier because this copy had no slip for them, is read again from where it stopped and taken in once the slip arrives. `slip-install` says so when a gatekeeper holds the copy. Admit people while no helper runs: that rule is about a helper swapping a key before the slip is signed, and a faster slip does not change it.

Admit people while no helper runs. A helper that runs on the laptop can read the passkey and `key` the owner is about to sign from any file they sit in, and could swap its own key into the slip before it is signed. Nothing in a passkey proves it lives in a fingerprint reader, so the owner's check at admission, with the person present, is the step that binds a person to a key.

## Grammar

One grant per string:

- `add <Kind> (<field>, ...)`
- `edit [own] <Kind> (<field>, ...)`
- `remove [own] <Kind>`
- `link <FromKind> <LINK> <ToKind>`
- `unlink <FromKind> <LINK> <ToKind>`

On a copy whose kinds file marks kinds and links as signed (`[signed]`, `docs/kinds.md`), no line can grant adding a signed kind (`add Idea (title)`) or linking a signed pair (`link Version REPLACES Version`): the grammar refuses it, naming the line and saying only a person's signed change may write it. This holds for a helper's slip and a person's slip alike. A request for one of these is refused at the check with the same reason and no line to paste, because no slip line could grant it.

On a copy whose kinds file is add-only (`docs/kinds.md`), `edit`, `remove` and `unlink` lines are refused by the grammar, naming the line, because records there are only ever added. Adding an item of a kind with `named_by` (`add File (path)`) is what grants `add_if_absent` for that kind.

Every name is checked against the copy's kinds file (`docs/kinds.md`): the kind exists, fields belong to the kind and are not reserved (`id`, `created_by`), the link type exists and allows that pair. No wildcards. One bad line rejects the whole slip, and the error names the line. `own` limits a grant to items the helper itself created.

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

The owner signs a slip (`sign_slip`; the owner's key may be protected by a passphrase, `docs/gatekeeper.md`), which first parses it (a slip that does not parse is never signed, so no `.sig` is written) and then writes the `.sig` file. A copy loads a slip only if the signature verifies against the owner's public key. Edit one byte after signing and the slip is refused. A slip book keeps the newest valid version per helper; an older version arriving later is ignored. Two different signed slips with the same helper and version make that helper unusable (everything refused) until a higher version arrives. The refusal says so (two different signed slips claim that version), not that the helper has no slip.

## A refused example

The cloud helper tries to remove the decision "decision-email-login", which is linked to a code area:

- Headline: `cloud-helper may not remove Decision`
- Reason: `cloud-helper's slip (version 1) has no lines "remove Decision", "unlink Decision APPLIES_TO CodeArea".`
- Missing lines: `remove Decision` and `unlink Decision APPLIES_TO CodeArea`

## Notes for agents (from CLAUDE.md)

- The slip format is in `docs/slips.md`. A slip with a `key` line must also carry a `copy` line (the copy that helper signs for); demo setup writes both. A person's slip adds `passkey`, `credential` and `origin` (all three, with `key` and `copy`), or in the GitHub form `github`, `github_id` and `github_key` (all three, with `key` and `copy`, never beside the passkey lines; `docs/github-signin.md`); `person-slip` writes either. No slip line can grant adding a signed kind or linking a signed pair (the `[signed]` table in the kinds file, `docs/kinds.md`).
- The demo slips in `demo/slips/` are unsigned text; sign each with an owner key (`sign_slip`) before use.
- `hooks.SLIP_LINES` is the hook lines followed by `research.SLIP_LINES`, which carries the note lines and the crew's (`research.CREW_SLIP_LINES`), so `./start` offers a newer helper slip together with the kinds upgrade. No slip line grants `BASED_ON` or `Judgment`: only a person's statement writes them.
- Signed (a person's passkey or one-click confirm): `BASED_ON` (a signed change's citation of notes, `based_on` in its statement), `Judgment` and its links, and `LineKinds` (the tags of the event's scoring lines, `line_kinds` in the event statement). Helper records, signed by no person: `ResearchNote`, `ResearchRun`, `ResearchReport`, `Check` (whole points a helper gave a checkable line, with proof) and `Card` (one plain question to the person). A judgment line never holds a number: a `Card` has no field that can, a `Judgment` is `yes`, `no` or `unsure` with the person's words, and the reads show no score for it.
