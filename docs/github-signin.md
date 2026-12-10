# Signing in with GitHub

A person can sign their changes with a key registered on their GitHub account instead of a passkey. The desktop app makes the key once, when the person signs in with GitHub, and from then on each change is one click on Confirm. GitHub is read only when a person is admitted: by `person-slip --github`, by `start --github` (the owner's own person) and by `join invite` for a GitHub request (a person on their own Mac). After that the key sits in the owner-signed slip and every copy checks every signature offline, exactly as it checks a passkey's. The code is in `src/gatekeeper/githubkeys.py` (reading GitHub, the key text, the signature check), `slips.py` (the slip), `actions.py` (the record), `gatekeeper.py` (the check) `githubadmit.py` (the one path that writes the slip), `cli.py` (`person-slip --github`), `start.py` (`start --github`) and `join.py` (`join invite`). The app's side is `desktop/` (`desktop/README.md`); this page says what the gatekeeper side does.

## What the person does
1. Maya opens the app. Once on this Mac it asks her to sign in with GitHub, makes her a signing key, registers it on her GitHub account as an SSH signing key titled `Relate ...`, keeps the private half encrypted on her Mac and shows "Signed in as @maya-gh" and the key's fingerprint, four groups of four (for example `1a2b 3c4d 5e6f 7a8b`).
2. The team's owner admits her by her GitHub login. She signs on her own Mac, so she joins from it: the owner runs `join invite` and sends her the line it prints, which she runs in the team's project folder as `~/Relate/join CODE --github maya-gh --person maya`; the owner's own person is admitted by `start --github LOGIN`; the low-level way is `person-slip DIR maya --github maya-gh OUT`, then `slip-sign` and `slip-install`, run on the copy that holds her carrier key. The owner's tool reads her `Relate ` keys from GitHub, shows the newest one's fingerprint, and the owner reads it to her **by voice, video or in person** and checks it matches the one in her app. It never goes by a chat or email message: a helper with her messaging tools could send its own. The owner types `yes` or `y`.
3. From then on each change she signs is one click on Confirm in the app's own dialog, which shows the change.

**Way 2: GitHub sign-in alone.** With the switch `join_paths` on, a teammate who signed in to the app needs no code and no `join` command. When the owner made the invite with her login (`join invite --github emma-gh --person emma`, or "Invite a teammate" with a login), the owner's machine also wrote the invite (the same code, nothing secret) into its shared folder under `invites/`; the bridge or a synced folder carries it to her Mac, where her app, signed in as `emma-gh`, finds it and shows "An invite for you". "Join" only makes the join request (`join --request-only --no-project`) and shows the key id; the owner's `join invite --name NAME` then does exactly the admission above (the key id yes, her key's fingerprint by voice, video or in person, the passphrase). She presses "It matches" only after the owner has said the same key id, and only then does her app wait for the owner's slips and install them; the id covers the owner key and the invite, so an invite planted in the shared folder with another owner key shows an id the owner's machine never computes (`docs/join.md`, "Three ways to start"). If she signed in to the app more than 30 minutes before the owner's tool reads her keys, the owner adds `--key-fingerprint FP` with the fingerprint her app shows (below).

## The slip
A person's slip in the GitHub form has these lines (`docs/slips.md`):

```toml
github = "maya-gh"
github_id = "4242"
github_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI..."
```

- `github` is a GitHub login: 1 to 39 letters, digits and single hyphens, not starting or ending with a hyphen. Logins compare without regard to case.
- `github_id` is the account's number, digits only (no leading zero). Logins can be renamed and reclaimed; the number is what stays. `person-slip` and `slip-sign` print it beside the login, the slip keeps it, and nothing checks it after admission.
- `github_key` is `ssh-ed25519`, one space and the key's base64, with no comment. The base64 holds SSH's wire form of a 32-byte Ed25519 key, and only that.
- `github_from` (digits, from 1) is written only by a switch (below): the first record number on the person's own copy (the slip's `copy`) that must be GitHub-signed: that copy's last own record number plus one, read from its change log when the switch slip is written. A GitHub slip for a new person has none, and every record of theirs is GitHub-signed.
- With `key` and `copy` (the carrier key and the laptop the person signs on), as for a passkey person. Never together with `passkey`, `credential` or `origin`.

`Slip.form` is `"passkey"` or `"github"` for a person's slip, `is_person` is true for both, and `Slip.github_fingerprint` is the key's fingerprint: the first 16 hex characters of the SHA-256 of the raw 32-byte key, in four groups of four. The app works out the same.

### Switching a person who has a passkey
`person-slip DIR NAME --github LOGIN OUT` on a NAME that already has a carrier key in the copy writes the next version of the slip (the newest version the copy holds, plus one), with the same `key` and `copy` and the passkey lines swapped for the GitHub ones. Nothing else about the person changes: their earlier changes still replay, each by the slip whose key signed it.

The switch slip also carries `github_from`, the cut-off: the first record number on the person's own copy (the slip's `copy`) that must be GitHub-signed: that copy's last own record number plus one, read from its change log when the switch slip is written. Run `person-slip` on the person's own copy (the one holding their carrier key); on another copy it refuses with one line. A record of the person from that copy numbered below `github_from` is a passkey change; **on arrival** it is checked against the latest passkey slip in the history with the same `key` and `copy` as the newest slip (a copy that holds no such slip refuses it, "no passkey slip backs a record before the switch"), and a record numbered `github_from` or above needs the GitHub signature. **Replay at start and `rebuild`** do not use the cut-off: they try every slip of the person in the copy's history, each by its own form, as for any person. So a passkey change still travelling at the switch is taken in, and a copy made after the switch takes both the earlier passkey changes and the later GitHub ones. A later slip for the same person that only changes the GitHub key carries the same `github_from`.

Sign nothing between writing the switch slip and installing it. A passkey change signed inside that window is numbered `github_from` or above. It stays on the copies that took it, because those copies replay and rebuild it by the passkey slip they still hold (only the person can make a passkey assertion, and replay guards against hand-edited logs). A copy made later refuses it on arrival: that is the cost. The tool says so when it writes the slip.

## The record
`change_of_mind` and `person_statement` (`docs/changes.md`, `docs/demo.md`) carry `statement` and exactly one of:
- `assertion` and `credential` (the passkey, as before), or
- `github_sig`: the Ed25519 signature, 64 bytes, as unpadded base64url. One spelling only: padding, the standard alphabet, a different length or spare bits that are not zero are all refused when the record is read.

The key signs `b"relate-statement-v1\n"` followed by the statement's UTF-8 text. The prefix keeps the key from signing anything else a copy would accept as a change.

## The check
Every copy, offline, in `_change_problem` (on the laptop and on arrival) and `_replay_change` (at start and on `rebuild`). The slip's form decides, never the record's:
- A GitHub slip needs a `github_sig` that verifies over the signed bytes with the slip's `github_key`. A record with a passkey assertion is refused: "this person signs with GitHub".
- A passkey slip needs the passkey assertion as before. A record with a `github_sig` is refused: "this person signs with a passkey".
- Everything else is as for a passkey (`docs/changes.md`): the signer must be a person, the statement names the signer and the record's copy, and it fits the graph.

A bad `github_sig` on arrival is refused and logged, with a Refusal item in the graph, and the read position moves on, as for a bad passkey signature. A record that carries both forms, or neither, or a `github_sig` that is not one spelling of 64 bytes, is not a record at all and is `stopped`, as a malformed assertion is. Replay and `rebuild` take any slip of the person in the copy's history, each by its own form. The tampered gatekeeper (`docs/limits.md`) still skips the person check, and the other copies still refuse what it signs.

No network is used anywhere in this: not by the gatekeeper, `up`, sync, replay, `rebuild` or a saved session.

## Admission reads GitHub
Only the admission commands call GitHub, through `githubkeys.py` (no other module does): `person-slip --github`, `start --github` and `join invite` when the joining side's request is a GitHub one. A person who signs with GitHub signs on their own Mac, so they join from it (`join invite`). The offline parts (the key text, the fingerprint and the signature check) are in `sshkeys.py`, which has no network code; the gatekeeper and `slips.py` import only that, so nothing they reach can call GitHub, and `githubkeys.py` re-exports the same names:
- Requests to GitHub use the computer's own trusted certificates (through `truststore`, already in `requirements.txt`), so they work with a Python that ships without its own certificate list.
- `GET /users/LOGIN` for the login as GitHub spells it and the numeric id; `GET /users/LOGIN/ssh_signing_keys?per_page=100`, following pages.
- Only keys whose title starts with `Relate ` count. The tool lists each one's title, time and fingerprint and proposes the newest made in the last 30 minutes, or the one whose fingerprint is given with `--key-fingerprint`. With neither it stops with one plain line and exit 1. The fingerprint comparison is what stops a key that a helper registered with a phished sign-in code: it is not the one on Maya's screen.
- It asks: "Read this fingerprint to NAME by voice, video or in person and check it matches the one in NAME's app (never from a chat or email message). Same? (yes/no)". Only `yes` or `y` goes on.
- When `gh` is installed and logged in, the requests to `https://api.github.com` carry its token (`gh auth token`), which only lifts the 60-an-hour limit; the lists are public. The token goes only to that address: with `RELATE_GITHUB_API` set it is never sent. It is never printed, logged or kept. Without `gh` the requests carry none. `start --github` and `join invite` take OWNER/REPO from the project folder's `origin` (when it is on github.com), and `person-slip --github` from `--repo OWNER/REPO`; only then is `gh api repos/OWNER/REPO/collaborators/LOGIN` run, to check that the login can reach the project's repo: 204 yes, 404 no, anything else unknown. A "no" is a warning, never a refusal.
- Every request has a 10-second limit. A network error, a 403, a 429 or a 5xx is one plain error, "GitHub could not be read: ...", and no slip is written. A redirect is not followed.
- `RELATE_GITHUB_API` replaces `https://api.github.com`. It is for tests only: they point it at a stand-in on 127.0.0.1, so no test calls GitHub.

Admission needs GitHub reachable. Signing does not.

## One admission path
`githubadmit.py` is the code that writes a GitHub-form slip for a person whose carrier key lives in the copy it runs on, so every such admission command gets the cut-off and the wrong-copy refusal alike. `join invite` is the one other writer: the person's carrier key lives on her own Mac, so it makes her new-person slip (version 1, no cut-off, her key from the request, her copy the new one) with `slips.github_slip_text` directly and reads GitHub through `githubkeys` and `githubadmit.choose_relate_key` as the others do. `choose_relate_key(login, found, fingerprint=None)` picks the `Relate ` key; `FINGERPRINT_QUESTION` is the question text; `carrier_rule(copy, name)` gives the carrier key, version and cut-off (and refuses a person whose carrier key is not in that copy); `plan_github_slip(copy, name, login, github_id, github_key)` returns the slip text and what to keep; `write_github_slip(copy, name, plan, out)` keeps a new carrier key and writes the file; `admit_github_slip(...)` does both; `switch_notice(name, plan)` is the sentence to print after a switch. `keep_new_carrier(copy, name, plan)` is for a command that signs the slip in memory (`start`): it keeps the new carrier key before signing. A carrier key kept by an admission that was stopped before its slip was installed (a Ctrl-C at the passphrase, three wrong passphrases) is reused as version 1 by the next run: nothing signed with it was ever accepted. Errors are `AdmitError`; `plan_github_slip` can also raise `GatekeeperError` (a change log that cannot be read), `SlipError`, `CopyError` and `OSError`, which `start --github` turns into one plain line.

## Rules for running it
- **Every copy runs the new code before the first GitHub slip is signed.** A copy on old code refuses a GitHub slip ("slip keys wrong") and cannot read a `github_sig` record.
- **Build and update the app while no helper runs**, from a commit a person checked. An app rebuilt or changed by a helper can reach the key it keeps (see below).
- **Admit people while no helper runs**, as for a passkey (`docs/slips.md`).
- **Sign nothing between writing a switch slip and installing it** (see the cut-off above).

## What it stops
A helper signing a change as the person on its own: every copy accepts a change only with a signature that verifies against the key in the person's owner-signed slip, and the private key is kept by the app, encrypted, not in a file a helper can read. Moving or reusing a signature: it covers the exact statement. A changed record: one changed character and every copy refuses it. A key a helper registers on the person's account with a phished sign-in code, or any other key on the account: only keys titled `Relate ` are shown, and the owner admits one by comparing its fingerprint with the person's own app, by voice, video or in person. A later key added to the account: the slip holds one key, and nothing re-reads GitHub.

## What it does not stop
- A GitHub person whose key changes on the same copy (the app's data wiped and the person signed in again, so a new `Relate ` key is admitted as a newer slip): a copy made after the new slip refuses the changes signed with the old key on arrival, because the newest slip decides on arrival. Copies that took them earlier keep them. This is the rule passkeys have today.
- A helper with accessibility control of the Mac (it can click the app's Confirm).
- A helper that edits or rebuilds the app, if the person then types the Mac password at the Keychain prompt that follows. The key is kept with Electron's `safeStorage`; an app rebuilt or changed by a helper may be able to read it, possibly with no prompt.
- A helper that edits the page or the Python code can change what the page shows (the titles beside ids, for one), and on its own laptop can do what it can today (`docs/limits.md`).
- A phished sign-in code matters only at admission, and the fingerprint comparison is what catches it. If the owner compares a fingerprint read from a chat or email message instead, it does not.
- Admission needs GitHub reachable.
- A key stolen from the person's Mac with the Mac's password.
