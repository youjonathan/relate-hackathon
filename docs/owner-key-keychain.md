# The owner key in the Keychain

With the switch `app_setup` on, the desktop app can keep the team's owner key in the Mac's login Keychain instead of a file, so the person never handles a key file or a passphrase. The code is `desktop/ownerkey.js`.

## Where the key lives
- One login Keychain item: service `relate-hackathon-owner` (the product name and `-owner`), account `owner-key`. One per Mac user.
- Its value is the key's PEM (PKCS8, unencrypted, the same text `keys.py` writes to an `owner.key` file), wrapped in base64url so it is one line.
- The app makes it (`make()`: a new Ed25519 key, refused when an item exists) or takes an existing unencrypted `owner.key` (`importFile(path)`). Either way the item is read back and removed if it differs. The file is only read; it is never changed or deleted.
- The value goes to `/usr/bin/security -i` on its standard input, never in an argument. It is in no file, log, environment or page. Only the public key and its id leave the module.

## The prompt
- The item is made with an empty access list (`-T ""`). By default the program that makes an item may read it without a question, and here that program is `security`, which any program the person runs can call; the empty list takes that trust away, so every read makes macOS ask. (`make()` reads the item once to check it, so macOS asks once then too.)
- `use(reason, fn)` asks first for Touch ID (`systemPreferences.canPromptTouchID()`, then `promptTouchID(reason)`). When the Mac cannot, the Keychain's own prompt is the check. A refusal rejects with a plain error and `fn` is not called.
- `fn` gets the PEM as a Buffer, which is zeroed after `fn` finishes or throws.

## The Terminal way
The judge path and Start share one choice (`ownerkey.prepare`): an item that exists is used; with none, an unencrypted `owner.key` is imported and the file stays as it is; with no file a new key is made. Both leave the item in place for the other, so a judge copy made first never blocks a later Start.

An owner key file made with a passphrase (the scrypt JSON `keys.py` writes) is not imported: `importFile` answers `{encrypted: true}` and the app shows the one Terminal line. The app never asks for a passphrase.

## Test overrides (an unpackaged run only; a packaged app ignores them)
- `RELATE_DESKTOP_TEST_SECURITY` with `RELATE_STANDIN_KEYCHAIN` (and `_LOCKED`, `_ENVLOG`): the stand-in `desktop/test/standin/security.js` in place of `/usr/bin/security`, as for the kept GitHub permission (`desktop/keep.js`). A test never runs the real one.
- `RELATE_DESKTOP_TEST_PROMPT=allow|deny`: replaces the Touch ID prompt.
- Tests: `desktop/test/ownerkey.test.js` (`cd desktop && node --test test/ownerkey.test.js`).
