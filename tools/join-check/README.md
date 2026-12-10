# join-check: the app's join pages, seen without a person

`check.py` takes two pictures of the desktop app (an unpackaged Electron, hidden: never shown, never focused) with the switch `join_paths` on:

- `none.png`: the page for a Mac with no team copy, with its two ways to join (a pasted line or code, and a found invite) beside the Terminal lines. The app signs in with GitHub first.
- `join.png`: the join page after a line was submitted, showing the key id to read to the owner.

Everything is a stand-in: the GitHub of `desktop/test/standin/github.js` (signing in as `emma-gh`, through `RELATE_STANDIN_GITHUB_LOGIN`, on a free port from 8900 up), the join program of `desktop/test/standin/join.js` (its `request` sequence) and a temporary `HOME` per run. It never reaches github.com, never runs the real `join` and never uses the real home.

```
.venv/bin/python tools/join-check/check.py OUT_DIR --electron PATH/TO/Electron.app [--size 1000x640]
```

`--electron` is an unpackaged `Electron.app` (for example an unzipped `electron-v<version>-darwin-arm64.zip` from the Electron cache; the script never downloads one). It is copied into a temporary folder, given `LSUIElement` and re-signed there, as `desktop/README.md` ("The hidden sign-in self-test") says. The first pictures were made with Electron 45.3.2, not the pinned 45.6.1.

`OUT_DIR` gets `none.png`, `join.png` and `check.json` (the line the app was given, each run's exit code and last output lines, and each process id the script started with whether it is gone). Exit 0 only when both pictures exist and every process it started is gone. Run it with the Mac's other browsers in mind: at most two test browsers at a time (`~/Projects/relate-hackathon-wt/.polish/browser-count.sh`).
