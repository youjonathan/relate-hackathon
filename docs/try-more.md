# Other ways to run the example

Each of these works on the saved example and needs only `./setup` done once. Run them from the repo root.

## What if

```
./try whatif
```

Asks which of the current version's parts would be dropped and for a draft sentence, then shows what that draft would mean for each helper. Nothing is saved: the draft is added in a batch of changes and thrown away. To give the answers on the command line:

```
./try whatif --drop pins --sentence "no pins in the first release"
```
## Watch the records arrive

```
./try --pace 20
```

Shows each saved record arriving, 20 times faster than it was first written (the saved records span about 31 minutes, 10:58 to 11:29, so it takes about a minute and a half in all), then the same report as `./try`. `--pace` also takes `instant` (the default) and stretches such as `"20x until 11:01:30, 1x"`; see [docs/replay.md](replay.md).

## Open the app on the played example

```
ROOT="${TMPDIR:-/tmp}/relate-app"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.session play demo/sessions/example --into "$ROOT"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/jonathan" --person jonathan
```

Opens the app on the played example: the first command plays the saved records into a new folder (`ROOT` must be new or empty), the second serves that copy, and you open http://localhost:8770/ in a browser (add `--port N` if 8770 is busy; on some Macs the system's file sharing holds it). Product, the page for one change, the Agents screen, New change, Notes, Demo ("Can we demo right now?") and the Graph are in [docs/app-screens.md](app-screens.md). A played copy holds no private key, so the example can be looked at but not signed on. Stop the server with Ctrl-C.

**Talk, drafting a change, the news lines and the event suggestion use your own Claude Code.** Install Claude Code, open Terminal, run `claude` once and sign in; `./start` and the desktop app then let the page use it, on your plan or the key you signed in with (the model is `claude-opus-5-5`, named in `src/gatekeeper/assistant_contract.json`). Without it everything else works and the screens say the assistant is not connected. A judge without Claude Code can instead run this before starting the page server. In the Mac's Terminal: `read -rs "ANTHROPIC_API_KEY?Paste your Anthropic key, then press Return: "; export ANTHROPIC_API_KEY`, then start the page server in that same window; that key wins when both are there. The key is read only by the page server, never sent to the browser, never saved and never handed to a program the page server starts. Details: [assistant.md](assistant.md).

The times in the example are recorded in UTC; the app shows them in the browser's own time zone (11:02 UTC shows as 03:02 in California).
