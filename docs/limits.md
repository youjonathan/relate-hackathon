# What signing stops, and the limits

## What signing stops and does not stop

A person signs a change with a passkey. This is what that does and does not protect against (from [docs/passkeys.md](passkeys.md)).

### What it stops

**Stops:** a helper signing a change on its own (every copy accepts one only with a signature from the person's passkey, checked against the key in their owner-signed slip; the passkey's private key is in no file on the laptop, and each use needs the person's fingerprint, device password or PIN); moving or reusing a signature (it covers the exact change; sending it twice changes nothing); a changed record (one changed character and every copy refuses it); use from other websites (the passkey works only on pages at `localhost`).

### What it does not stop

**Does not stop:** a helper that changes what the person sees or signs, by editing the page or the program that serves it, or by running its own page on any localhost port (the fingerprint prompt does not show the sentence, and the result carries a real signature every copy accepts); a helper on a laptop that holds the owner's key as a plain file (it can admit a made-up person and sign as them, and settle clashes); a helper running while a person is admitted (the slip may hold the helper's key instead of the passkey; nothing in a passkey proves it is in a fingerprint reader); anyone else who can pass the person's device check (someone else enrolled on the device, the device password, or the person's other devices if the passkey syncs); on a laptop where a helper changed the gatekeeper, that laptop's page and helpers can be shown changes nobody signed (other laptops refuse them); a copied passkey (the counter inside each record's authenticator data is never read); the example team's passkeys are software keys made for the example; a helper stopping the copy from working.

## Limits

- **One passkey per person for now.** A person's slip holds one `passkey`, one `credential` and one `origin`. [docs/slips.md](slips.md).
- **GitHub sign-in: one key per person, admission needs GitHub, and the fingerprint comparison must be by voice, video or in person.** A person's slip in the GitHub form holds one key and nothing re-reads GitHub after admission. Every copy must run the code that knows GitHub slips before the first one is signed, and a passkey person is switched only after every copy shows their last passkey change. What it stops and does not stop, and the rules for building and updating the app: [docs/github-signin.md](github-signin.md).
- **The hooks cover Claude Code only.** [docs/hooks.md](hooks.md).
- **Hooks are a guard, not a wall.** A helper determined to get round a hook can run its own tools outside Claude Code, edit files through a path the guard's text checks do not see, or end the hook's process. The gatekeeper's own checks (slips, signatures) are the boundary. [docs/hooks.md](hooks.md).
- **A change is heard at the next step.** A change signed after a helper's last step is heard at its next step; nothing interrupts a step in progress. A helper with several tasks takes the most serious answer, so a later task does not clear an earlier stop. [docs/hooks.md](hooks.md).
- **Changed files made by Bash are recorded on a best-effort basis**, only when Claude Code reports the changed files. [docs/hooks.md](hooks.md).
- **Hooks are installed into the working folders that exist when `install` runs**; a working folder added later has none until `install` is run again. [docs/hooks.md](hooks.md).
- **A helper's said-back line is its own words, and nobody checks it.** It may misread a change; that is what a person reads it for. Lines exist only for Claude Code helpers that run the `say-back` command; Codex and OpenCode helpers have none. In the real check of 2026-12-03, from the hooks' statement alone no real helper recorded a line (0 of 4); with one standing line in the project's `CLAUDE.md`, 4 of 4 did ([evidence.md](evidence.md)). The laptop's one helper identity signs every line, so a record cannot prove which helper on that laptop wrote it (a helper could name another session), only which laptop. An inner helper, and a helper stopped in `stop` mode, are not given the command. The example's two lines are written by its script. [docs/hooks.md](hooks.md).
- **The owner's key.** Settling clashes and signing slips use the owner's private key, kept encrypted with a passphrase. A passphrase stops a helper that only reads files, not one that reads what the owner types. People are admitted while no helper runs. [docs/gatekeeper.md](gatekeeper.md), [docs/slips.md](slips.md).
- **Clashes.** If two copies each settle the same clash while apart, the graphs stay different; a clash is meant to be settled on one copy and swapped. The other known limits are in
- **A person's `needs` and a helper's link of the same pair, made while apart.** If one copy takes a person's change that carries `needs` while another copy takes a helper's `add_link` of the same NEEDS pair, the copies end with different graphs: the copy that took the person's change first refuses the helper's link as already there, so only it holds a Refusal. On a copy made by `start` the laptop's helper slip has no NEEDS line, so a helper cannot add one there; it can happen only where a helper's slip grants NEEDS (the saved example's slips do). Two signed changes that state the same need agree whatever order they arrive in. [docs/changes.md](changes.md).
- **Two helpers adding the same link while apart.** Each copy takes its own helper's link and refuses the other's as already there, so each copy holds a Refusal and the graphs differ.
- **Starting takes as long as the log.** Opening a copy replays its whole change log: about 12 seconds at 2,033 entries and 107 seconds at 11,646, which is why `up` opens the copy once. [docs/always-on.md](always-on.md).
- **Relate's own limits.** A directory store is for one writing process (read-only opens are the exception) and the whole graph must fit in memory. [docs/relate-notes.md](relate-notes.md).
- **Record size.** A record whose line would be over 1,000,000 bytes is refused, because no other copy could read it. [docs/gatekeeper.md](gatekeeper.md).
- **The page servers** (`tools/passkey-check/` and `pageserver`) refuse requests from other websites; they do not stop other programs on the laptop, which can send any header. [docs/page-data.md](page-data.md), [docs/passkeys.md](passkeys.md).
- **Install:** the limits in "Not yet" in [evidence.md](evidence.md), with their detail, are in [install.md](install.md).

The sorting report, the labels and the page's data answers say how much they cover (not every line the product prints does), for example "5 of 5 helpers with work sorted; 5 of 5 have heard version 2" (the DEMO section prints after that line).
