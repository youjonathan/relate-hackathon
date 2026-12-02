# Other ways to run the example

Each of these works on the saved example and needs only `./setup` done once. Run them from the repo root.

## What if

```
./try whatif
```

Asks which of the current version's parts would be dropped and for a draft sentence, then shows what that draft would mean for each helper. Nothing is saved: the draft is added in a batch of changes and thrown away. To give the answers on the command line:

```
./try whatif --drop reminders --sentence "no reminders in the first release"
```
## Watch the records arrive

```
./try --pace 20
```

Shows each saved record arriving, 20 times faster than it was first written (the saved records span 8 minutes, so 24 seconds in all), then the same report as `./try`. `--pace` also takes `instant` (the default) and stretches such as `"20x until 11:01:30, 1x"`; see [docs/replay.md](replay.md).

## Open the app on the played example

```
ROOT="${TMPDIR:-/tmp}/relate-app"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.session play demo/sessions/example --into "$ROOT"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/maya" --person maya
```

Opens the app on the played example: the first command plays the saved records into a new folder (`ROOT` must be new or empty), the second serves that copy, and you open http://localhost:8770/ in a browser (add `--port N` if 8770 is busy; on some Macs the system's file sharing holds it). Product, the page for one change, AI helpers, New change, Notes and the Graph are in [docs/app-screens.md](app-screens.md). A played copy holds no private key, so the example can be looked at but not signed on. Stop the server with Ctrl-C.
