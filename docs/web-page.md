# The page judges open in a browser

A web page, `web/index.html`, that shows the saved example (and any other saved session listed for it) with nothing to install. Relate runs inside the page: Relate 1.3.0's WebAssembly build, the same version as the pinned `relate` program, vendored in `web/vendor/relate-wasm/` (`SOURCE.md` there names the package, its npm integrity and the sha256 of each file). The app's own screens (Product, the page for one change, AI helpers, the Graph) read their answers from that database, and a time control moves through the session.

## Why it replays statements

The browser build opens only an in-memory store or one kept by the browser. It cannot open `demo/store/graph`, a `.rl` file or a web address, and the `relate` program cannot write a store out as statements. So `src/gatekeeper/webreplay.py` plays a saved session the way `demo/store/make_store.py` does and records every write the gatekeeper commits to one copy's store, as Cypher statements, in order. The page runs those statements, in that order, into an empty in-memory database. Nothing is fetched from anywhere but the page's own folder; the typefaces load from the app's own font files (`src/gatekeeper/app/fonts/`).

## How it works, with the example

1. A judge opens the page. It loads Relate's WebAssembly build and `web/sessions/example/replay.json`: the example's steps (each signed record as the `maya` copy took it in, with the statements the gatekeeper ran for it, the copy's log line, and the time).
2. The page stands a few seconds before the newest signed change, Maya's version 2, with the database filled by every step up to there.
3. It then plays through the change by itself. The Graph's light runs out from Maya's change; each helper's line lights as that helper hears; `theo-codex-1` turns amber after 30 seconds and lights when it hears six minutes later (played fast, as quiet stretches run about 40 times faster than real time, and the stretch from 30 seconds before to 60 seconds after a signed change runs at real time). The opening play starts once the tab is visible, so a tab opened in the background does not play to the end unseen. The page stops at the end.
4. Each screen the judge visits asks the same routes the app asks (`/api/changes`, `/api/helpers`, `/api/graph` and the rest). `web/shim.js` answers them in the page instead of a server, from `web/answers/`, which are ports of `pagedata.py`, `sorting.py`, `labels.py` and `eventstate.py` that read the in-browser database. The graph leaves out the crew's and the talk box's Agents (`sorting.NON_HELPER_TOOLS`) and the event carries its lines' tags, as the Python does. The change page sorts the helpers into Stopped, Warned and Carried on, and says "built before it heard" where the records say so. The shim reads the app's `src/gatekeeper/app/switches.json` once at load and gives every answer's context `switches: {demo_tests: <its value>}` (off if the file cannot be read); only `demo_tests` is read, and `/api/switches` stays unanswered.
5. The page's `<title>`, its header and its `display-name` meta tag carry `DISPLAY_NAME` from `src/gatekeeper/name.py` (All-Nighter; `tests/test_display_name.py` keeps them equal). The control bar shows the session's title, a session switch, a time slider with step back, step forward and Play. The step line reads "Step 68 of 230." and then what the step did in plain words with the person's display name and no id ("Maya changes the plan: \"Volunteers sign up by text message, not in an app.\"", "Maya confirms the event \"Relate by Neo4j Hackathon\"", "Maya answers a scoring line: Technical depth (yes)", "Maya marks what answers each scoring line (10 marks)", "Maya confirms the demo steps (4 steps)"); the same words are in `./try --pace` and `python -m gatekeeper.session play`. The session's note about its fixed example keys and Maya's software passkey is behind a small "About this example" click, closed until it is opened. Moving the slider forward runs the steps between; moving it back resets the database and runs the steps from the start. After a jump the slider shows a veil for up to about 2 seconds while the app's screens catch up with the new state.
6. The Queries drawer runs the six queries of [look-at-the-graph.md](look-at-the-graph.md), on the shown session's newest change, with one click each, and any Cypher typed in its box, with the results as a table. Reset replays the session from the start, which undoes anything a judge wrote there.

`web/queries.json` holds the Cypher texts the answers run, exported from the Python modules (`pagedata`, `sorting`, `eventstate` and `researchstate`), so Python and the page share one source. The page for one change carries the research notes it cites (`based_on`) and the notes helpers linked to it, read from the same database by a port of `researchstate.py`.

## The look

The page has the app's night-sky look, loaded from the app's own files (`look.css`, `sky.css`, `sky.js`; nothing is copied). The typefaces are the app's, through `--font-heading` and `--font-text`, and the control bar and the query drawer read the same variables. The sky, the frosted glass, the moon and the words lit by it are as in [app-screens.md](app-screens.md) ("The night sky"), with two differences. The moon's place along its arch follows the page's own clock, the replay's time against the event's deadline, not the wall clock (`Sky.setNow`), so it moves as the slider moves; the example's deadline is about 13.6 days after the replay's last step, so there the moon stays at the start of its arch for the whole replay. And because the page scales and moves the app's frame, the moon is placed in the frame instead of in the browser window: `sky.js` tells each glass panel where it sits (`--sb-ox`, `--main-ox` and the like) and `page.css` offsets the moon by that. "Sky behind the app" is in the side bar's foot as in the app; off gives solid navy. The page answers `/api/demo` with no demo (`{demo: null}`): the step states that `answers/event.js` works out for the Event screen (`demoSteps`) are not connected to that answer, and carry no parts, so the sky shows no stars for finished demo steps, although the example has four demo steps. The control bar stays solid navy.

## What it does not do

It shows a saved session. Signing and writing are not in it: New change, Notes, Demo, Event and Research are not shown (the page answers neither `/api/switches` nor `/api/research`, so the app treats Research as switched off), and a write the page is asked for answers that the app on your laptop is needed (`./try`, `./start`). Nothing the page does reaches a store on disk or another copy. In the saved example the helpers are scripted records, as everywhere else ([evidence.md](evidence.md)).

## Open it

Once the repo is public and GitHub Pages is switched on (Pages serves the repo's top folder from `main`; `.nojekyll` makes it serve every file as it is): `https://youjonathan.github.io/relate-hackathon/web/`.

On your own machine, from the repo's top folder:

```
python3 -m http.server 8000
```

then open `http://localhost:8000/web/`. Any free port works. Browsers refuse WebAssembly from a `file://` page, so the folder has to be served. Stop the server with Ctrl-C.

## Add or remake a session

The page lists the sessions in `web/sessions/index.json` and opens its `default` (or the one in the address, `?session=<name>`). To add a saved session, for example the real one in `demo/sessions/real/`:

```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.webreplay add --session demo/sessions/real --copy <the Mac's copy name> --title "<title>" --default
```

`--name` sets the page's name for it (the session folder's name otherwise), `--default` makes it the one the page opens. Then commit `web/sessions/`.

- `make` remakes every listed session and `web/queries.json`.
- `check` writes nothing and says which of those files are stale.

Whenever `demo/sessions/example/` (or another listed session) changes, run `make` and commit `web/sessions/`, as for the committed store; `tests/test_webreplay.py` fails until you do. Running the exporter twice gives byte-identical files. No private key appears in a replay.

## How it is checked

- The page shares the app's screens and their words: it says "confirm" and "made", never "sign", and no sentence shows a version's id; its answers (`web/answers/`) word each sentence as the Python reads do, and the code keeps its names. `tests/test_plain_words.py`.
- The replay rebuilds exactly the played copy's graph (`demo/store/make_store.py`'s dump), with the Python client and with the vendored WebAssembly build in `node`; for the example, also the committed `demo/store/graph`. `tests/test_webreplay.py`.
- The page's answers equal the Python page server's, at the end of the session and at a point between the signing of version 2 and the last helper hearing it: `tests/test_web_answers.py` (the screens' answers) and `tests/test_web_event.py` (the event). These run in `node` and skip where there is none, as on Modal, so run them on the Mac. A change to `pagedata.py`, `sorting.py`, `labels.py`, `eventstate.py` or `demostate.py` has to be mirrored in `web/answers/`.
- The page itself, in a headless browser: `/opt/miniconda3/bin/python tools/web-check/check.py OUT_DIR` loads it from a static server, visits each screen, moves the slider, runs each query, switches sessions, checks the shim's answers and counts any console error as a failure (`tools/web-check/README.md`).
