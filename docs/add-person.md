# `add-person`: a teammate who never opens a terminal joins on the owner's laptop

`add-person` lets a teammate who does not code (Maya, in the example) join the kit the owner (Theo) already runs with `start`, and sign changes from the browser with her own passkey. She sits at Theo's laptop. The code is `src/gatekeeper/addperson.py`; `add-person` at the repo root is a small script that runs it with the repo's own `.venv` and `src/`, as `start` does.

## Run it
Theo stands in the project's folder, on the laptop where `start` has run, and types the path to wherever this repo is, with Maya's name:

```
~/Projects/relate-hackathon/add-person maya
```

| Option | What it does |
| --- | --- |
| `NAME` | the new person's name, by the rules `start` holds a person's name to (lowercase letters, digits and hyphens, at most 23 characters, not `owner`); not the owner's own person name; not a name the copy already holds a helper's slip for |
| `--home DIR` | the kit's home, as for `start` (default: the one `start` works out from the project's folder) |
| `--key PATH` | the owner key, as for `start`; it only has to be the one the kit uses |
| `--port N` | the port of NAME's page (default: the first free one after the owner's page's port); kept for good |
| `--no-open` | do not open the browser; only print the address. `RELATE_NO_BROWSER=1` does the same; tests, checks and any run by a helper set it |
| `--github LOGIN` | admit NAME by their GitHub login (below): no page server and no passkey wait |
| `--wait-seconds N` | how long to wait for NAME's passkey (default 1200); a number above 0 |
| `--stop NAME` | stop NAME's page server, and nothing else |

## What it does, step by step
1. **Checks first, makes nothing.** The kit has been started (`start.json` is in the home), the owner's own passkey slip is signed and installed in the copy (run `start` first otherwise), NAME fits the name rules, is not the owner, and does not belong to a slip that is not a person's. A port from `--port` that the owner's page or another person's page already holds is refused.
2. **The stop-the-helpers paragraph.** The same paragraph and read-only check `start` prints before a passkey (`docs/start.md`, step 5): stop every AI coding helper working in this project; the best-effort look for running ones (`lsof` and `ps`, never a signal); and, if it finds any, a question that only a typed `yes` answers.
3. **NAME's page server.** `--person NAME`, the project, and a port of its own, started so that it keeps running after the command ends. The port is kept for good in `people/NAME.json` in the home, with the process id (written as soon as the server starts, so Ctrl-C leaves nothing running untracked). The port is kept because NAME's slip records the page's address.
4. **The address.** It prints "NAME: open this address on this laptop and make your passkey: http://localhost:PORT/#/new". It opens the browser there only on a person's own run (not with `--no-open` or `RELATE_NO_BROWSER=1`).
5. **NAME's request.** It waits for the request the page writes to the copy's `admission/` folder, with exactly `start`'s rules: the folder is read again before each decision; one request goes to a yes/no, several go to "type the first four characters of the one NAME's page shows", then the folder is read again, only a group that matches exactly one request goes on, and that request's whole fingerprint gets a last yes/no; two matching requests admit nothing; a request made on another page's address is not used; a file that cannot be used is named. The question is "Is NAME beside you, and does NAME's page show this fingerprint? (yes/no)": the fingerprint on NAME's page is worked out in the browser from the key it just made, and NAME has to be there to read it. Anything but yes admits nothing.
6. **The slip.** On yes: NAME's slip is made as `person-slip` makes one (a carrier key kept in the copy, NAME's passkey lines, the address of NAME's page), the owner key's passphrase is asked (read with `getpass`, never kept), the slip is signed and installed in the copy.
7. **Ready.** NAME's address, that NAME can now sign in New change, and how to stop NAME's page (`add-person --stop NAME`). A running `up` takes the new slip in by itself within one sync round (5 seconds by default; `docs/sync.md`, "Slips"), so there is no restart and NAME can sign as soon as the page says admitted.

Running it again for a NAME already admitted makes no new slip, asks nothing, and starts NAME's page server again if it is down (on the same port).

## Admitting by GitHub login (`--github LOGIN`)
`add-person maya --github maya-gh` starts no page server and waits for no passkey. It checks the name and the kit, reads `maya-gh`'s `Relate ` signing keys from GitHub (`docs/github-signin.md`; Maya made one when she signed in with GitHub in the desktop app on her Mac), shows the newest one's title and fingerprint (made in the last 30 minutes) and asks: "Read this fingerprint to maya by voice, video or in person and check it matches the one in maya's app (never from a chat or email message). Same? (yes/no)". Only `yes` or `y` goes on. When `gh` is logged in it warns if GitHub says `maya-gh` cannot reach the project's repo. Then it asks the owner key's passphrase, signs the GitHub-form slip and installs it; the running `up` takes it in and shares it, with no restart. The owner may be a passkey person or a GitHub person. Run again with the same login: "already admitted", nothing changes; with another login or on a name that has a passkey slip: one plain line (switching a passkey person is `person-slip --github` or `start --github`). `add-person --stop NAME` still works for people admitted with a passkey.

## Stopping
`add-person --stop NAME` stops only NAME's page server: it reads the process id from `people/NAME.json`, stops it only if the file says it is up and `ps -p PID -o command=` shows the page server on this copy with NAME's port and name, then `kill PID`. If a check fails it stops nothing and says so. `start --stop` stops the owner's page and `up`, and leaves NAME's page alone.

## Why it is the owner's laptop only
- A passkey is made only for the site name `localhost` (`docs/passkeys.md`), and a slip's origin must be `http://localhost:PORT` (`docs/slips.md`); the page server listens only on 127.0.0.1. So NAME's page can be opened only on the laptop that runs it.
- One page server signs for one person (`--person`), so NAME gets a page server and port of their own, and NAME's slip names that port.
- The owner key is locked with a passphrase typed at a terminal; it never goes through a page. So the owner confirms at the terminal, with NAME beside them.

## What it never does
It never makes or uses a passkey, never signs a change, never keeps the owner key's passphrase, and stops no program by name or pattern.

## Not built: "from another device on the same network"
A teammate on their own phone or laptop on the same network would need all of these, and none is built:
- **A host name.** Browsers refuse an IP address as a passkey's site, so the page needs a name.
- **HTTPS with a certificate that device trusts.** Passkeys work only on a secure page (`localhost` is the one exception).
- **The page server listening beyond 127.0.0.1, with a login of its own.** Today anyone who reaches it could read the whole record and post drafts, admission requests and assistant calls; it relies on being reachable only from this laptop.
- **The passkey site and origin rules changed on every copy** (`passkeys.py` and `slips.py` accept only `localhost`).

The safe default stays localhost.

## One shared Mac and Touch ID
On one shared Mac, Touch ID cannot tell two people apart: anyone whose fingerprint is enrolled on that Mac can use any passkey kept on it. A security key would tell them apart (each person's key is theirs), and so would a phone through the browser's QR prompt; the phone route has never been tried with a localhost page.
