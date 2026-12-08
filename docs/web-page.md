# The page judges open in a browser

A web page, `web/index.html`, that shows the saved example (and any other saved session listed for it) with nothing to install. Relate runs inside the page: Relate 1.3.0's WebAssembly build, the same version as the pinned `relate` program, vendored in `web/vendor/relate-wasm/` (`SOURCE.md` there names the package, its npm integrity and the sha256 of each file). The app's own screens (Product, the page for one change, AI helpers, the Graph) read their answers from that database, and a time control moves through the session.

## Why it replays statements

The browser build opens only an in-memory store or one kept by the browser. It cannot open `demo/store/graph`, a `.rl` file or a web address, and the `relate` program cannot write a store out as statements. So `src/gatekeeper/webreplay.py` plays a saved session the way `demo/store/make_store.py` does and records every write the gatekeeper commits to one copy's store, as Cypher statements, in order. The page runs those statements, in that order, into an empty in-memory database. Nothing is fetched from anywhere but the page's own folder; the typefaces load from the app's own font files (`src/gatekeeper/app/fonts/`).

## How it works, with the example

1. A judge opens the page. It loads Relate's WebAssembly build and `web/sessions/example/replay.json`: the example's steps (each signed record as the `maya` copy took it in, with the statements the gatekeeper ran for it, the copy's log line, and the time).
2. The page stands a few seconds before the newest signed change, Maya's version 2, with the database filled by every step up to there.
3. It then plays through the change by itself. The Graph's light runs out from Maya's change; each helper's line lights as that helper hears; `theo-codex-1` turns amber after 30 seconds and lights when it hears six minutes later (played fast, as quiet stretches run about 40 times faster than real time, and the stretch from 30 seconds before to 60 seconds after a signed change runs at real time). The opening play starts once the tab is visible, so a tab opened in the background does not play to the end unseen. The page stops at the end.
4. Each screen the judge visits asks the same routes the app asks (`/api/changes`, `/api/helpers`, `/api/graph` and the rest). `web/shim.js` answers them in the page instead of a server, from `web/answers/`, which are ports of `pagedata.py`, `sorting.py`, `labels.py` and `eventstate.py` that read the in-browser database. The graph leaves out the crew's and the talk box's Agents (`sorting.NON_HELPER_TOOLS`) and the event carries its lines' tags, as the Python does. The change page sorts the helpers into Stopped, Warned and Carried on, and says "built before it heard" where the records say so.
5. The page's `<title>`, its header and its `display-name` meta tag carry `DISPLAY_NAME` from `src/gatekeeper/name.py` (All-Nighter; `tests/test_display_name.py` keeps them equal). The control bar shows the session's title, a session switch, a time slider with step back, step forward and Play. The step line reads "Step 68 of 230." and then what the step did in plain words with the person's display name and no id ("Maya changes the plan: \"Volunteers sign up by text message, not in an app.\"", "Maya confirms the event \"Relate by Neo4j Hackathon\"", "Maya answers a scoring line: Technical depth (yes)", "Maya marks what answers each scoring line (10 marks)", "Maya confirms the demo steps (4 steps)"); the same words are in `./try --pace` and `python -m gatekeeper.session play`. The session's note about its fixed example keys and Maya's software passkey is behind a small "About this example" click, closed until it is opened. Moving the slider forward runs the steps between; moving it back resets the database and runs the steps from the start. After a jump the slider shows a veil for up to about 2 seconds while the app's screens catch up with the new state.
6. The Queries drawer runs the six queries of [look-at-the-graph.md](look-at-the-graph.md), on the shown session's newest change, with one click each, and any Cypher typed in its box, with the results as a table. Reset replays the session from the start, which undoes anything a judge wrote there.

`web/queries.json` holds the Cypher texts the answers run, exported from the Python modules (`pagedata`, `sorting`, `eventstate` and `researchstate`), so Python and the page share one source. The page for one change carries the research notes it cites (`based_on`) and the notes helpers linked to it, read from the same database by a port of `researchstate.py`.

## Try it yourself

The visitor plays Maya. In `http://localhost:8000/web/?try` (the `?try` in the page's address opens this mode; the saved session is at the same address without it) she does the path below with a few clicks, and the page shows what each click does to the graph.

1. She tells the shared agent, the talk box (All-Nighter), the decision "Volunteers sign up by text message, not in an app." She types it or picks it from the one offered.
2. The agent drafts the change and shows what it does. She confirms it.
3. The helpers hear it, and their lines on the Graph light.
4. The agent asks "Who takes Texts?" with one button for each free helper. Her tap hands the part to that helper's laptop.
5. That helper hears the hand-off at its next step, and the Graph shows it.
6. She can open the Queries drawer and read the hand-off and who heard it.

What is scripted. There is no key, no model call and nothing leaves the page. Every reply of the agent is a recording of one story, made once in Python with the real gatekeeper and a stand-in for the model (`tests/talk_standin.py`). The page tags each message the story says "Scripted reply" (the tag sits above the bubble, added after the dock has drawn it) and never presents it as a live model; the status line says so in plain words. What she types or picks only chooses which beat of the story comes next; the rest is the recording. Words that hold every word of one of the ask's `accepts` lists are the decision; any other words write nothing and get one line that this page plays one scripted story and what to ask. The Try panel (it takes the control bar's second row) lists the five steps, with a "Pick it" button that fills the dock's box with the decision and sends it, "Skip to the end" while the helpers hear, Reset, and, from the first row, "About this story" (the story's `note`) and "Back to the saved session".

How it runs. The page opens the story's steps as a replay seeked to `start`, keeps its clock at that step's time and answers the app's routes from that store as the saved session does, so Graph, Product, the change page and AI helpers show the story's store. `GET /api/switches` answers the story's `switches`, which is what mounts the Talk dock (the saved session does not answer it, so the dock stays unmounted there). The dock's reads (`GET /api/talk/chat`, `GET /api/talk`, `GET /api/talk/<turn id>`) are answered from the recorded `answers` in force: the story's own before the first beat, then each finished beat's. The decision's `POST /api/talk` runs the ask beat; the tap's `POST /api/talk/reply` runs the chosen helper's choice (its steps are added after the trunk); `POST /api/talk/chat/read` answers ok and changes nothing; every other write is refused as in the saved session.

The stand-in key. The draft's "Open in New change" link (the page has no New change screen) opens a confirm card: the beat's `shows` lines, the exact `statement` her click confirms and one button, "Confirm as Maya". Confirming uses a stand-in key the page makes itself when the story starts (WebCrypto, ECDSA P-256, not extractable). The click signs the `statement` with it, checks the signature, and shows the first six bytes of the SHA-256 of its public key as a fingerprint, beside the words that it is a stand-in key made in this page that protects nothing and that on a laptop a real passkey confirms. Then the confirm beat runs: its `run` step at once, then the steps up to `play` at the saved session's pace (real time around a signed change, faster outside), sped up so the whole play ends within about 30 seconds; she can skip to its end. The Graph's light runs out from the change and each helper's line lights as it hears. When the play ends the recorded answers of the beat come in and the agent asks "Who takes Texts?".

Where writes go. They go only to the page's in-memory store, the same database the replay fills. Reset (the Try panel's and the Queries drawer's) opens the story again at `start`: a new store, the first beat waiting, the start answers in the dock, the panel at its first step and a new stand-in key.

After the tap. The chosen helper's steps play to the choice's `play`. Once its `heard.step` is reached, the Try panel says that helper heard the hand-off and at what time, read from the store (a `Heard` that is `OF` the `Handout`). In Try mode the Queries drawer offers the story's `queries` (with the box for any Cypher, run against the story's store).

Held words. Words the talk box shows that are still stand-ins waiting for the owner's own wording (the constants marked `# stand-in` in `src/gatekeeper/talkchat.py`, and the dock's box placeholder `HINT` in `src/gatekeeper/app/talk-dock.js`) are left out of the page until he picks. The story file lists them under `held`. Every recorded answer is cleaned before the dock sees it: a string that holds a held line is emptied, and a message, button or "rests on" line left with no words is dropped, so nothing else stands in its place. A query's table cell is emptied the same way, and after each draw the page empties any text, `placeholder`, `title` or `aria-label` that still holds one; the dock's box has no placeholder or label in this mode. `HINT` is kept in `try.js` (`tests/test_web_try.py` checks it equals the dock's).

How the story is made and kept fresh. `PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/stories/make_try.py` plays the story with the real gatekeeper and `tests/talk_standin.py` and writes `web/sessions/try/story.json`; `--check` writes nothing and says whether the committed file is stale. The file is not listed in `web/sessions/index.json`, so the session switch does not show it. Whenever `demo/sessions/example/` or the talk box's code changes, run it and commit `web/sessions/try/`; `tests/test_web_story.py` fails until you do. The file holds no private key.

Who plays it. `web/try.js` plays the story, beside `page.js`. `page.js` loads the story and Relate, then calls `startTry` in `try.js` with the database and clock it keeps (`host`: seek, play to a step, skip, Reset, the drawer's queries); with no `?try` it does none of this. `shim.js` holds the app's first reads in Try mode until `try.js` has set its route, so the first `GET /api/switches` is answered by the story. `tests/test_web_try.py` checks the logic in node against `tests/fixtures/web_story_sample.json`, a made-up story in the contract's format.

### The story file

`web/sessions/try/story.json` is one JSON object with these fields.

- `format`: 1. `kind`: "story". `name`: "try". `title`: "Try it yourself". `note`: plain words on what is scripted and why, shown behind a small "About this story" click.
- `copy`: the copy whose store the steps fill ("maya"), as in a replay. `person`: `{"id": <the Person item's id>, "name": "maya", "display": "Maya"}`.
- `kinds`, `first_at`, `last_at`, `steps`: exactly as in `web/sessions/<name>/replay.json` (each step is `{n, at, origin, outcome, what, entry, statements}`), so `openReplay` in `web/replay.js` runs them unchanged. `steps` is the trunk: the start state and every beat up to the tap.
- `start`: the step number the store stands at when the visitor starts, and after Reset.
- `switches`: the switches the page answers `GET /api/switches` with in this mode: `{"talk": true}`. Every switch not named is off.
- `answers`: the page server's answers at the start, keyed by `"METHOD path"` (for example `"GET /api/talk/chat"`, `"GET /api/talk"`). Each is `{"status": <int>, "body": <the JSON body exactly as the real page server answered>}`.
- `beats`: in order, one object for each thing the visitor does.
  - Common fields: `id`; `does` (`"ask"`, `"confirm"` or `"tap"`); `run` (the step number run at once when the visitor does it; equal to the previous beat's `play`, or to `start`, when it writes nothing); `play` (the step number the page then plays up to at its own pace, as Play does in a replay; equal to `run` when nothing plays); `answers` (as above: the recorded answers in force once the beat is done, for example `"POST /api/talk"`, `"GET /api/talk/<turn id>"`, `"GET /api/talk/chat"`, `"GET /api/talk"`); `says` (the ids of the messages in that beat's `GET /api/talk/chat` feed that the shared agent says; each gets the "Scripted reply" tag).
  - `"ask"`: `pick` (the decision, word for word, offered to the visitor to pick), `accepts` (a list of word lists: typed words count as the decision when they hold every word of any one list, compared lower-case), `asked` (the exact words the recording asked).
  - `"confirm"`: `draft` (the id of the drafted change in the ask's answer), `statement` (the exact text a person confirms, which the page signs with its stand-in key), `shows` (plain lines of what the change does, for the confirm card).
  - `"tap"`: `message` (the id of the "Who takes <part>?" message), `choices`: one object for each of its buttons, with `button` (the button's id), `label`, `steps` (the steps this choice adds after the trunk, same shape as `steps`, numbered on from the trunk's last step; empty for "Not yet"), `run`, `play` (step numbers within the trunk plus these steps), `answers`, `says`, and, for a helper, `heard` (`{"helper": <name>, "step": <n>, "at": <time>}`: the step at which that helper hears the hand-off).
  - Order rule: `start` <= ask `run` <= ask `play` <= confirm `run` <= confirm `play` <= the trunk's last step; each choice's numbers are above the trunk's last step, or equal to it when the choice adds nothing.
- `queries`: `[{"label", "text"}]`: the Cypher the Queries drawer offers at the story's end (for example the hand-off and who heard it).
- `held`: `[{"text", "source", "where"}]`: each stand-in line the recorded answers contain, word for word as it appears, with its source (for example `src/gatekeeper/talkchat.py TAKE_BRIEF`) and where it would show. The page leaves each out until the owner picks his own words.

## The look

The page has the app's night-sky look, loaded from the app's own files (`look.css`, `sky.css`, `sky.js`; nothing is copied). The typefaces are the app's, through `--font-heading` and `--font-text`, and the control bar and the query drawer read the same variables. The sky, the frosted glass, the moon and the words lit by it are as in [app-screens.md](app-screens.md) ("The night sky"), with two differences. The moon's place along its arch follows the page's own clock, the replay's time against the event's deadline, not the wall clock (`Sky.setNow`), so it moves as the slider moves; the example's deadline is about 13.6 days after the replay's last step, so there the moon stays at the start of its arch for the whole replay. And because the page scales and moves the app's frame, the moon is placed in the frame instead of in the browser window: `sky.js` tells each glass panel where it sits (`--sb-ox`, `--main-ox` and the like) and `page.css` offsets the moon by that. "Sky behind the app" is in the side bar's foot as in the app; off gives solid navy. The page answers `/api/demo` with no demo (`{demo: null}`): the step states that `answers/event.js` works out for the Event screen (`demoSteps`) are not connected to that answer, and carry no parts, so the sky shows no stars for finished demo steps, although the example has four demo steps. The control bar stays solid navy.

## What it does not do

It shows a saved session. In the saved session nothing is written: New change, Notes, Demo, Event and Research are not shown (the page answers neither `/api/switches` nor `/api/research`, so the app treats Research as switched off), and a write the page is asked for answers that the app on your laptop is needed (`./try`, `./start`). Try it yourself (`?try`) is the one place a visitor writes, and only to the page's in-memory store, with a stand-in key that protects nothing. Nothing the page does reaches a store on disk or another copy. In the saved example the helpers are scripted records, as everywhere else ([evidence.md](evidence.md)).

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
