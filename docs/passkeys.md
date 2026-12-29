# Passkeys

A person can sign with a key registered on their GitHub account instead of a passkey; that form is in [docs/github-signin.md](github-signin.md), and a team can hold both, person by person.

A passkey is a signing key that the browser or device keeps and uses only after the person proves they are there (Touch ID, Windows Hello, a device password or a PIN); no program can read its private key. The code is in `src/gatekeeper/passkeys.py`.

## The statement
A statement is the one exact text a person signs. It is a JSON object (or list or string) holding only strings, lists of strings, and dicts of those. No numbers, no true or false, no null. Its canonical form is UTF-8 with keys sorted and no spaces:

`json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`

`canonical_statement(obj)` returns those bytes and raises `PasskeyError` for anything else. `is_canonical(text)` is true when the text parses and re-encodes to exactly the same bytes. The browser and Python hash the same bytes only when the page hashes exactly the text it was given. The passkey's challenge is `challenge_for(statement)`: the SHA-256 of the statement.

## What `verify_assertion` checks
`verify_assertion(statement, assertion, public_key_spki_der, origins)` returns nothing on success and raises `PasskeyError` with a plain reason on the first failure. The assertion is a dict of unpadded base64url strings: `authenticator_data`, `client_data_json`, `signature`. In this order:

1. The statement is canonical.
2. The key is a P-256 key in SubjectPublicKeyInfo DER form (what `getPublicKey()` returns in a browser).
3. The three assertion parts are valid base64url, and the client data is UTF-8 JSON holding an object.
4. `type` is `webauthn.get`.
5. `challenge` is the base64url of `challenge_for(statement)`.
6. `origin` is one of `origins` (the port counts).
7. `crossOrigin` is not true and there is no `topOrigin`.
8. The authenticator data is at least 37 bytes.
9. Its first 32 bytes are the SHA-256 of `localhost`.
10. The user-present and user-verified flags are both set; the backed-up flag is not set unless the backup-eligible flag is.
11. The ECDSA P-256 SHA-256 signature is valid over the authenticator data followed by the SHA-256 of the client data.

`signature_counter(assertion)` reads the signature counter from the authenticator data. Nothing stores it or checks it. It travels only inside the authenticator data of each change's assertion, which every record carries, and nothing ever reads it.

`key_fingerprint(public_key_spki_der)` is the first 16 hex characters of the SHA-256 of the key, in four groups of four (for example `1a2b 3c4d 5e6f 7a8b`), so two people can compare a key by eye.

ECDSA has a second valid form of every signature (`s` replaced by the curve order minus `s`). Both forms verify, so a record is never named by a hash that includes its signature. `tests/test_passkeys.py` records this.

## The software passkey
`SoftwarePasskey` makes a P-256 key in memory, gives its public key (`public_key_spki_der`) and a `credential_id`, and makes assertions over a statement for a given origin, with user-present and user-verified set and a counter that rises by one each time. It is for tests and the scripted example only. Its private key is an ordinary object any program can read, and nothing asks a person for a fingerprint or PIN, so it gives none of the protection a real passkey gives.

## The device check
`tools/passkey-check/` is a bare page to check a real browser and fingerprint reader. From the repo root:

```
PYTHONPATH=src .venv/bin/python tools/passkey-check/serve.py
```

It listens on `localhost` only, on port 8765 (`--port` changes it), prints one line per event, keeps the public key in memory and writes nothing to disk. It refuses any request whose `Host` is not `localhost:<its port>` or whose `Origin` is not `http://localhost:<its port>`. This stops other websites only, not programs on the laptop, which can send any header. Open `http://localhost:8765/` in a browser. The page has three buttons:

1. Make a passkey (relying party `localhost`, user verification required, ES256). It shows the credential id and the key fingerprint, computed in the page and by the server.
2. Sign the test statement. The page shows the exact text, hashes it in the browser, asks the passkey to sign that hash, and the server shows "verified" or the reason it refused.
3. Sign the statement with one letter changed. The server refuses it.

## How the gatekeeper uses it
A person's change or demo statement (`docs/changes.md`, `docs/demo.md`) carries the exact statement text, the passkey's assertion and the credential id inside an ordinary record signed with the person's carrier key. On arrival, on replay at start and on `rebuild`, every copy calls `verify_assertion(statement, assertion, passkey, {origin})` with the `passkey` and `origin` lines of an owner-signed slip of the signer, after checking that the credential is the slip's: the newest slip on arrival, any slip the copy holds on replay and `rebuild` (`docs/changes.md`). A copy refuses a change or demo statement whose assertion fails. The signature counter is inside the authenticator data of each record's assertion and is never read.

## What it stops
**Stops:** a helper signing a change on its own (every copy accepts one only with a signature from the person's passkey, checked against the key in their owner-signed slip; the passkey's private key is in no file on the laptop, and each use needs the person's fingerprint, device password or PIN); moving or reusing a signature (it covers the exact change; sending it twice changes nothing); a changed record (one changed character and every copy refuses it); use from other websites (the passkey works only on pages at `localhost`).

## What it does not stop
**Does not stop:** a helper that changes what the person sees or signs, by editing the page or the program that serves it, or by running its own page on any localhost port (the fingerprint prompt does not show the sentence, and the result carries a real signature every copy accepts); a helper on a laptop that holds the owner's key as a plain file (it can admit a made-up person and sign as them, and settle clashes); a helper running while a person is admitted (the slip may hold the helper's key instead of the passkey; nothing in a passkey proves it is in a fingerprint reader); anyone else who can pass the person's device check (someone else enrolled on the device, the device password, or the person's other devices if the passkey syncs); on a laptop where a helper changed the gatekeeper, that laptop's page and helpers can be shown changes nobody signed (other laptops refuse them); a copied passkey (the counter inside each record's authenticator data is never read); the example team's passkeys are software keys made for the example; a helper stopping the copy from working.

## Notes for agents (from CLAUDE.md)

- `PYTHONPATH=src .venv/bin/python tools/passkey-check/serve.py [--port N]`: the passkey device check (localhost only; `docs/passkeys.md`).
