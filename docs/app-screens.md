# The app's screens

The app is one page, served by the page server (`docs/page-data.md`). `src/gatekeeper/app/` holds it:

- `index.html` loads Inter the way the design does, every `screen-*.css`, then `bloom.js`, `app.js` and every `screen-*.js`.
- `look.css` holds every colour and the typeface: the design's whole style block plus a few lines for a live page. Screens do not edit it.
- `app.js` is the frame (the side bar, the top bar, the routes, the polling) and `window.App`; a classic script, no outside library.
- `bloom.js` is the graph's drawing inside the drawing area.
- `screen-graph.js` is the Graph screen (it has no `.css`). `screen-product.js`, `screen-change.js`, `screen-helpers.js`, `screen-new.js`, `screen-notes.js`, `screen-demo.js`, `screen-event.js` and `screen-research.js` are the other eight screens, each with a `.css` beside it (a screen's own lines, only class names that start with its prefix: `pr-`, `ch-`, `hp-`, `nw-`, `nt-`, `dm-`, `ev-`, `rs-`, or the design's own classes).
- Demo (`#/demo`): the demo steps in order with their state, the hours left, and signing a run or the steps; `docs/demo-check.md`. Its deadline line is `deadline.line` from `GET /api/demo`'s top-level `deadline`, which the server sends in every state (also with no demo and with no idea), exactly as the server words it (the same words as Product's top part: the event's deadline when an event is signed, else the demo's own, else "No deadline is set."). When `deadline.source` is `"event"`, the step editor draws no deadline field, says "The deadline is the event's, so it is not asked here." with a link to `#/event`, and sends `""` as the deadline; with no event the field is as it was. The empty Demo screen (no steps yet) shows the same deadline line above "No demo steps yet", and its first editor asks no deadline when `deadline.source` is `"event"`.
- Event (`#/event`, first in the side bar, `screen-event.js` / `.css`): the signed event, its scoring lines and required items, and setting, correcting and marking it; its own page is `docs/event-screen.md`.
- Research (`#/research`, `screen-research.js` / `.css`, prefix `rs-`): the team's shared research notes; see "Research" below.

The page is drawn at 1440 by 900. All nine screens (Graph, Product, change, AI helpers, New change, Notes, Demo, Event and Research) are built: each registers with `built: true`.

## Opening it

```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver DIR [--port N] [--person NAME]
```

Then open http://localhost:8770/ (or the port given) in a browser. `DIR` is a copy folder. To look at the saved example, play it into a new folder (`python -m gatekeeper.session play demo/sessions/example --into ROOT`) and give the server `ROOT/maya`. A played copy holds no private key, so the example can be looked at but not signed on; writing and signing need a team copy with `up` running (`docs/app-writes.md`).

## The frame

The side bar shows the current version's idea name in the workspace row (one line, cut with an ellipsis); Event, Product, Demo, Notes, Research, AI helpers (with the number of helpers, and an amber dot when any helper is late on the drawn version) and Graph; the laptops (this copy, marked "this laptop", then each other copy it has read, named as stored; a played session's copy, which `/api/copies` marks with `replay_of`, is a viewer: it is left out and the laptop it replays is listed in its place, marked "this laptop", once and counted once; every other copy is listed, including a real laptop that has read its teammates' records and written none yet); the person's row; and the foot rows ("Synced across N laptops", N the number of laptops listed). With a configured person (the page server's `--person`, in `/api/copies` as `person`) the row shows their avatar letter, their name by `personName` and "you" on the right, above "Synced across"; without one there is no row. The lit row is the shown screen's `nav`. A screen the person has not looked at yet is switched off in the side bar: `src/gatekeeper/app/switches.json` holds one line for it (`{"research": false}`), the app reads it from `GET /api/switches` (`docs/page-data.md`) and draws the screen's row only when its line is `true`. Research starts off. To switch a screen on, change its line in `switches.json` to `true`; for one run, name it in the environment variable `RELATE_SWITCHES_ON` (comma-separated, for example `research`), which tests, stills and checks use without editing the file. A screen that is switched off still opens by its address (`#/research`), and when the switch request fails every screen is treated as off. Research is the one switch today: with it off, New change has no "Based on" picker and its draft request carries no `based_on`; a signed change's "Based on" and "Linked by helpers" on the change page show whenever the change has them.

The top bar is the shown screen's `topbar(ctx)`; the screen's container is made by the frame under it, and the screen owns everything inside the container.

### Routes

The screen comes from the hash, written with `encodeURIComponent` for each id:

| Hash | Screen | Lit row |
|---|---|---|
| `#/product`, `#/product/<part id>` | `product` | Product |
| `#/change/<version id>` | `change` | none |
| `#/helpers`, `#/helpers/<helper id>` | `helpers` | AI helpers |
| `#/new` | `new` | Notes |
| `#/new/suggested/<suggestion id>` | `new`, in suggested mode | Notes |
| `#/notes` | `notes` | Notes |
| `#/research`, `#/research/<note id>` | `research` | Research |
| `#/graph` | `graph` | Graph |

`ctx.route` is the screen's name and `ctx.params` the decoded pieces after it (`#/helpers/` and `#/helpers` both give `params: []`, never `['']`).

The frame runs a screen's `mount` once, when the screen is entered, and not when only its params change (`#/change/a` to `#/change/b`): `draw` runs again with the new `ctx.params`. A screen whose watches depend on its params restarts them itself in `draw` when the params change (stop the old `App.watch` and start a new one). An empty or unknown hash (or one that does not decode, or one whose screen is not loaded) opens Product (Graph when Product is not registered as built). Every link inside a screen is an element with `data-go="#/..."`; one click handler on the page follows it (`App.go`). The top bar's "New change" button goes to `#/new` on every screen but New change itself (its top bar holds only the crumb and, on step 1, Discard); the search box and the braces button, drawn on the same screens, do nothing.

A screen registered with `built: false` shows the frame, its top bar and one line, "This screen is not built yet." None of the six is registered that way.

### `window.App`

`app.js` makes `window.App`; each `screen-*.js` calls `App.screen` as it loads.

- `App.screen(name, def)` registers a screen: `def = { built, nav, topbar(ctx), mount(el, ctx), draw(el, ctx), unmount(el) }`. `nav` is the lit side bar row (`product`, `notes`, `helpers`, `graph`, or `''`). `mount` runs on entering the screen, `draw` on every redraw (at least once a second and after every answer), `unmount` on leaving. A screen with `built: false` gets none of the three.
- `ctx`, handed to every call: `route`, `params`, `ver` (the drawn version, or null), `versions` (the `/api/changes` list), `graph` (the `/api/graph?version=<ver.id>` answer, or null), `work` (the per-helper rows for `ver`, or null: `{rows, views, elapsed, lateAfterS}`, each row `{helper, path, kind, wait, line}` with `kind` one of stop, warned, go, soon, late), `now` (the session clock in ms), `lateCount`, `longestLate`, `copies` and `helpers` (the last answers), `person` (the configured person, or null) and `thisLaptop` (`replay_of`, else `copy`).
- `App.watch(path, everyMs, onAnswer)` fetches `path` now and every `everyMs` while the screen is shown, keeps the last good answer, calls `onAnswer(json)` and redraws. It returns `{stop(), last()}`. The frame stops every watch a screen started when the screen is left. A failed fetch keeps the last good answer.
- `App.screenDef(name)` returns the definition object registered for `name` (`null` for a name no screen has registered), the same object the frame calls. A screen hangs its plain functions on its own definition (`def.parse = function ...`) so a test reaches them through the harness's `eval` step (`tests/js/app_harness.cjs`).
- `App.get(path)` is a promise of the JSON; `App.post(path, obj)` is a promise of `{status, body}` (a JSON body, `Content-Type: application/json`, same origin); `App.go(hash)` navigates; `App.redraw()` draws again now.
- `App.util` holds what every screen shares: `esc`, `ico`, `ICON`, `setHtml` (sets only when the HTML changed), `clockTime`, `dur`, `plural`, `cutShort`, `first` (a name's capital first letter), `personName`, `programName`, `isMine(helper)`, `ownerOf(helper)`, `helperLetter(helper)`, `avatar(letter)`, `pill(kind, text)`, `versionNumber(versions, id)` and `topRight(searchLabel)`.

### Display rules

- A person's name: written all in lower case it is shown with a capital first letter (`maya` is `Maya`); any other name as stored. The Graph shows the signer so ("Maya at 11:02").
- A program: `claude-code` is `Claude Code`, `codex` is `Codex`, `opencode` is `OpenCode`; any other as stored. The Graph shows it so ("Codex, on theo").
- A laptop: its copy name as stored.
- A helper's owner: the helper's `person`, else none. `ownerOf` gives it as stored.
- `isMine(helper)` is true when the helper's `person` is the configured person, or, when the helper has no person, its `laptop` is this laptop.
- `helperLetter(helper)` is the capital first letter of the helper's `person`, else its `name`.
- A version's number is its place in its idea's line of versions, counted along `replaces` (1 for a first version); `versionNumber` gives null for a version not in the list.
- Times of day (`HH:MM`) are in the browser's own time zone; durations come from `dur`.

### What the frame reads
On every screen the frame asks, and asks again, whatever the screen:

- `GET /api/changes` every second. The drawn version is the newest version with `current: true`. No such version: `ctx.ver` is null.
- `GET /api/graph?version=<id>` after each changes answer: the items, links, paths and `parts` of the drawn version (`ctx.graph`, once it is for the drawn version).
- `GET /api/helpers` and `GET /api/copies` every 2 seconds.

A fetch that fails keeps the last good answer and shows nothing new. A screen that needs another address starts its own `App.watch` (named below under each screen).

### The session clock

All "for 48 s", "waiting 48 s" and "after 7 s" values use one clock. Its now is the largest of: each other copy's `newest_record_at` plus (`served_at` minus that copy's `last_received_at`), and, when this copy has records of its own, `served_at`; plus the browser's time since the `/api/copies` answer arrived. In a live copy this is the laptop's own clock; in a played session it is the played session's clock, which starts at the time of the newest record read and runs on from there. Times of day (`11:02`) are shown in the browser's own time zone. In a paced replay the wait counter runs at normal speed between records, so during a sped-up stretch it lags the replay's clock and jumps when the next record arrives (the page cannot know the replay's speed). The page draws again every second with the last answers, and every redraw reads the clock once and uses that reading for the top bar, the panel and `Bloom.render`, so the top bar's pill and the late helper's label show the same seconds.

### The 30-second rule

A helper that has not heard the drawn version is "soon" ("Not heard yet") until 30 seconds after the version was signed on the session clock (`LATE_AFTER_S` at the top of `app.js`, handed to screens as `ctx.work.lateAfterS`), and "late" from 30 seconds on ("Not heard for 48 s"; under a minute in seconds, then whole minutes, from 60 minutes hours and minutes: "1 h 40 min"; from 100 hours ">99 h", so the longest text is "99 h 59 min" and Bloom sizes the second line for "Carried on after 99 h 59 min"). A helper that has heard is "stop", "warned" or "go" from its answer ("Stopped after 7 s", "Warned after 7 s", "Carried on after 7 s": seconds from signing to its `heard_at`).

## The screens

Each screen below says what it reads (the frame's answers above, and the addresses it watches itself) and what it shows in each state.

### Product

`screen-product.js`, `#/product` and `#/product/<part id>`. The top bar is the crumb "Product". It reads the frame's answers and starts three watches: `/api/changes` every 5 seconds (it tells "no version yet" from "not loaded yet"), `/api/changes/<drawn version id>` every 2 seconds (the sorting, for each part's pill) and `/api/graph?version=<id>` for each older version of the same idea, every 10 seconds.

At the top of the left column sits the event (`docs/event-check.md`), from a fifth watch, `GET /api/event` every 5 seconds: the one deadline line as the server words it (`clock.line`: hours left, "passed" once it has, "No deadline is set." with none), then the event's name and each scoring line with its points and the parts that answer it (their titles, or "nothing answers it"; a mark on a cut part is shown as "<part> does not count: <why>"), then a link "See the event" to `#/event`. With no event signed it is the deadline line, "No event is signed yet." and a link "Set the event" to `#/event`. If the event cannot be read, it is one quiet line, "The event could not be read just now.", and nothing else about the event. It is left out until the first answer. It is asked for the idea of the version Product shows (`/api/event?idea=<idea id>`, because a copy with two ideas refuses a question that names none), and with no version yet it is asked with no idea. A cut's time in a mark's reason is shown as the page shows times (HH:MM, the browser's time zone), not as UTC text. With no version yet the same block sits above the "No changes yet" box. Product's own content below it is unchanged.

It shows, below that, on the left, the idea's name, its product statement (the version's `product`, left out when empty), "As of the change <signer> signed at HH:MM" (for the first version, "As of the first version, which <signer> signed at HH:MM"; a link to the change's page, with a `v<n>` tag), a link to Notes, and two lists of parts: "In it now" and, for a version that replaces another, "Dropped". Each row has the part's name, its description (the version's part note, or for a dropped part its drop reason, cut at 46 characters at a word), the helpers whose work serves the part ("yours" beside the ones that are the configured person's) and, for a version that replaces another, each helper's pill (Stopped, Warned, Carried on, or "Not heard yet": dashed grey for the first 30 seconds, amber after). A part nobody builds says "No one is building this yet"; a new part with no helper says "new". Nested parts sit under their parent; new parts come first, then by when the team first started building the part. Pressing a row goes to `#/product/<part id>` and lights the row; pressing it again goes back to `#/product`. It draws no pictures. On the right, "Right now" says how many AI helpers have heard the last change ("Every AI helper has heard" when all have; for each late helper, which dropped parts it has not heard about and a line for its owner) and "How it got here" lists every version of the idea: signer, time, `v<n>`, the sentence, a line of what changed (for a first version, "The first version: N parts."), the reason and a link "Open this change".

States:
- No version: the event block (as above, from its first answer) over a "No changes yet" box with "New change" (nothing before `/api/changes` has answered).
- First version: "In it now" with its parts, no pills and no "last change" column, no "Dropped" list, and no "See how it came to this version".
- After a change: both lists, a pill for each helper on each part, and "See how it came to this version" (drawn, does nothing).
- A helper late (30 seconds or more after the signing, not heard): its pill is amber "Not heard yet", and "Right now" names it and the dropped parts it has not heard about.

### The page for one change

`screen-change.js`, `#/change/<version id>`; no side bar row is lit. The top bar is the crumb "Product › How it got here › v<n>". It reads `/api/changes/<id>` and `/api/graph?version=<id>` (each asked once, then watched every 2 seconds) and the frame's version list, helpers and clock. An id the server does not know ("answered 404") shows "No change with this id here." until the version list holds the id.

It shows the version's `v<n>` tag, its sentence, "<signer> signed this at HH:MM, <time> ago" (with the version it replaces, as a link), the signer's reason, the line of dropped, new and kept parts (for a version that replaces another), "What <idea> became" (the product statement, with the one it had before) and a table of the helpers: those that have not heard (each with a "waiting" counter and, under it, what to do), then those that have heard (what each did and how long after the signing). A row of a helper that has heard goes to `#/helpers/<id>`. The right column lists the laptops that have the change (the signing laptop "signed here", the others by how long after) with how many helpers on each have not heard, the version it replaces and the one that replaced it, and "See it in the Graph" (`#/graph`).

Research: when `/api/changes/<id>` carries `based_on` (the notes the signed change cites), the page shows a "Based on" section under the product statement: each note's title, summary, the host of its address and the date read, and its flags in the amber warning look (each flag's time as the time of day, as on the Research screen); pressing a note goes to `#/research/<note id>`. When it carries `linked_by_helpers` (notes helpers linked to this version: `id`, `title`, `added_by`, `stance`), a smaller "Linked by helpers" section at the foot lists each note with who added it and its stance word (supports, contradicts, is about). A section whose list is empty or missing is left out, so the page reads the same from a server that sends neither key.

Said back: a helper that has recorded its line for this version shows `Said back: “<line>”` under its row in the heard group, as one muted line cut with an ellipsis. A helper with no line shows its row only, with no empty box and no placeholder. The line is the helper's own words about what the change means for its task; it is shown to people only, and no helper reads it. There is no confirm button: a person who sees a wrong line corrects it by signing a change.

States: a current version shows the tabs and the helpers table; a version that a later one replaced shows no tabs and no table (its sorting is not made), and its right column says "Replaced by" the later one. A first version has no "Replaces" and no dropped or new line, only "All N parts" (drawn, does nothing); its right column says "Replaced by Nothing yet" until a later version replaces it. A helper late (30 seconds or more after the signing): the head has an amber pill "N not heard for <time>" and each row not heard has an amber "Not heard yet".

### AI helpers

`screen-helpers.js`, `#/helpers` and `#/helpers/<helper id>`. The top bar is the crumb "AI helpers" and three chips: Mine, All laptops, Not heard. It reads the frame's helpers and the drawn version's rows, and watches `/api/changes/<drawn version id>` every 2 seconds for each helper's "built before it heard" count.

It shows a table of every helper, grouped by laptop (this laptop first): name ("yours" when it is the configured person's), program, task, the pill for the drawn version, how long it took to hear (or "waiting <time>") and how many pieces of work it built before it heard. Pressing a row opens a panel for that helper: program and laptop, task, its pill, for a helper not heard the lines about what to do, "Open the change", and a timeline (last reported step, the signing, the hearing, then `Said back: “<line>”` when the helper recorded one). With no helper in the hash, the panel opens by itself for the first helper the frame calls late; the X (`#/helpers`) closes it until a row is pressed.

States: no version: the table lists the helpers with "—" for the pill, the wait and the count (the panel's "Open the change" is left out); a version signed: the pill, the wait and the count of each helper for the drawn version; a helper not heard: "Not heard yet", "waiting <time>" and, in its panel, what to do with "Copy a message for <owner>" (drawn, does nothing), amber once the frame calls it late. No helper in the copy or under the chip: "No AI helpers here."

Said back: a helper's line for the drawn version shows beside its hearing: in the table as one muted line under its row, cut with an ellipsis by the style (the full line is its `title`), and in the panel's timeline after "It heard." as `Said back: “<line>”` with the time it was recorded. A helper that heard and wrote nothing shows as heard only. The line is the helper's own words, shown to people only; it is never an answer the page checks, and there is no confirm button. A person who sees a wrong line corrects it by signing a change. The line is untrusted text: it goes into the page only as text, never as markup, in every place it appears.

### New change: writing and signing

`screen-new.js`, `#/new`; Notes is lit. The top bar is the crumb "Notes › New change" and, on step 1, "Discard" (Esc). It watches `/api/changes` every 2 seconds, and writes through the page server's routes (`docs/app-writes.md`): `POST /api/drafts`, `/api/drafts/<id>/preview`, `/api/drafts/<id>/challenge`, `/api/drafts/<id>/sign` and `/api/admission`. In suggested mode (below) it also reads `GET /api/suggestions/<id>` every second while the suggestion is being written. The screen itself calls no language model; what writes a suggestion is in `docs/assistant.md`.

Step 1, "New change" (a Draft tag): for a first version, a Name; for every version a sentence, "Why" (required for a version that replaces another), "What <idea> is / becomes" (the product statement, started from the current version's), "What should change" (each top-level part of the current version with Keep and Drop; a dropped part has a "Why it goes" line; parts nested under a dropped part go with it), and "Add a part" (a name and a description). "Review and sign" (⌘↵) sends the fields to `POST /api/drafts` and, for a version that replaces another, then `POST /api/drafts/<id>/preview`; a refusal shows at the foot, and a first version has no preview.

Which part needs which: each kept part (including one nested under a kept part) and each new part that has a name has a quiet "Needs" button on its row (with a count once it needs something). It opens a row under the part with a small button for every other part of the draft, kept or new, and pressing one says "this part needs that one" (pressing it again takes it back). A dropped part, a part nested under one, and the part itself are never offered, and neither is a need the graph already holds between two kept parts (the page reads the `NEEDS` links in `/api/graph`). When the row is closed the chosen names stay in one quiet line under the part. "Review and sign" sends them as `needs`, a list of `[part, part it needs]`: a kept part by its id, a new part by its title as typed (`docs/changes.md`); a need whose part was dropped or removed since is left out, and no `needs` key is sent when none is chosen. The suggested form (below) has the same buttons.

The passkey panel on step 1: with a configured person, the screen also reads `GET /api/passkey` every 2 seconds while it is open (and stops when it is left). It does not ask at all while the page does not know the person (the server answers 503 then); it starts as soon as `/api/copies` names one. Until the person's passkey is admitted (`state` is `none` or `waiting`), step 1 opens with a panel, above the form. With `none` it says why (changes on this laptop are signed with your passkey, unlocked with your fingerprint, device password or PIN) and has "Make a passkey" (the same action as step 2's, `POST /api/admission`); if the person has a passkey admitted for another page address, it says so and that a new one is made here. With `waiting` the panel shows a fingerprint only if this page made a passkey in this visit, and then only the one it worked out itself, in the browser, from the public key it just made (SHA-256 of the SubjectPublicKeyInfo, first 16 hex characters in four groups of four, as `passkeys.key_fingerprint`), large, with "Waiting to be admitted" when the newest request on the server has the same fingerprint. The first things it says are that fingerprint and that a terminal started with the start command asks to compare it (with several requests it asks for the first four characters of this one); the sentence about why a passkey is needed comes after them. Last comes one line, "On a team, the owner admits you with three commands.", a closed disclosure (`<details>`, kept closed or open by the screen's own state across the page's re-drawing) that holds the three commands and what each is for; the commands are drawn without breaking inside a word (they scroll sideways and never break inside a command). If the server's newest request is another key, the panel keeps its own fingerprint and says, in a warning line, that another request for this name arrived, with its fingerprint, and not to answer yes to it on the terminal. The server's fingerprint is never labelled as the person's: if the page made no passkey in this visit (after a reload, for example) it says it cannot show which key is theirs and offers "Make a passkey" again. The form below stays usable. When the state turns to `admitted` while the screen is open, the panel gives way to one line, "Your passkey is admitted", and the screen is ready to write and sign; a person already admitted when the screen opens sees nothing about the passkey on step 1. Step 2 is unchanged. The fingerprint, the person's name and the other address are drawn as text.

Step 2, "You are about to sign": the page parses the exact statement text the server returned (the saved draft) and draws everything from it, not from the form: the sentence, the name and reason, the dropped, new and kept parts, "<idea> becomes: ...", the preview ("On signing": Will stop, Will be warned, Will carry on, each with its helpers), the part notes that differ from the replaced version's (and "<part>: no description" for a kept part that had a note there and has none now), each drop reason, and each need as a "Needs" row ("<part> needs <part>"). Under the preview, when the preview's answer carries `breaks` (the read of what the cut does to the demo steps, `docs/demo-check.md`; the server sends it next to `preview`, and the page reads it from inside `preview` too), the page says what the cut does to the steps: "This cut breaks" lists each step it breaks (number, text) and, under it, why, one line for each reason: the step's part is dropped, a part nested under it is dropped ("dropped with <part>" when it goes with a parent), or the part needs a part that is dropped, "through" the parts between. Separately and quieter, "It sends back to run it again" lists the steps that are not broken but have a part under them dropped, with which part and how it sits under the step; and "Already broken" lists the steps that were broken before this change. When no step is broken it says "No demo step is broken by this change." When `breaks` is null (the idea has no demo steps yet) or missing, nothing about steps shows. None of it stops the signing: it informs the person, who decides. Every name and text in it comes from the graph and is drawn as text. "Back" (Esc) returns to step 1 with the fields kept. "Sign as <person>" (⌘⇧↵) asks `POST /api/drafts/<id>/challenge`, checks that the statement it returns is the one shown and that its challenge is the SHA-256 of that text, which the page works out itself, then asks the browser's passkey (`navigator.credentials.get`, `rpId` localhost, user verification required) to sign that hash and sends the assertion to `POST /api/drafts/<id>/sign`. On "accepted" the page goes to `#/graph`; any refusal shows at the foot.

The passkey panel: with a configured person (`--person`), step 2 has "Make a passkey for this laptop"; the panel also opens by itself when the challenge is refused with a reason that names the person's slip. "Make a passkey" asks the browser to make one (`navigator.credentials.create`) and sends its public key, credential id and origin to `POST /api/admission`; the panel then shows the passkey's fingerprint (worked out in the browser from the key it made) and the three commands the owner runs (`docs/app-writes.md`), and says the owner runs the first command once on this laptop, the second once where the owner key is, and the third on every laptop, then restarts the gatekeeper on each, before the person can sign.

States: no version yet: step 1 asks for a name and the sentence, and there are no parts to keep or drop; one or more versions: the form is for a change of the drawn version (while its graph has not arrived the page is blank). "See what it reaches" on step 2 is drawn and does nothing.

### New change, written from a suggestion

`#/new/suggested/<suggestion id>`, the same screen (`screen-new.js`) and the same signing path. Notes' Send makes the suggestion (`POST /api/suggestions`) and goes here; the screen reads `GET /api/suggestions/<id>` every second until it is no longer `writing`, and when it is `ready` fills the form once from the suggestion. Every field stays the person's to edit, and "Review and sign" is step 1's button: it makes the draft, shows the exact text and asks for the passkey exactly as above. Nothing the assistant wrote is signed or sent to `up` before that.

Step 1 has two columns. On the left, "What you gave it": the paste, line by line as pasted, each line with its number. The words a suggested row quotes are highlighted and carry the row's number, the numbers running in the order of the rows (suggested parts, then suggested new parts); a quote not found in the paste gets no number. On the right, a "Suggested change" head with a Draft tag and, when ready, "Written from what you pasted. It can be wrong: check each line." with "Edit what I pasted", then the form of step 1: the sentence, "Why", "What <idea> becomes" (the suggested statement), "What should change" with a count of the suggested rows and "Accept all", a row for each top-level part with the suggestion's choice shown as suggested, a row for each suggested new part, and "Add a part". The foot says "N of M accepted. Signing accepts the rest." and holds "Review and sign".

A suggested part's switches read Keep and Drop, shown as suggested until the person presses one of them or "Accept all" (an "Accepted" mark then shows and the switch looks as a person's choice). A suggested new part has "Accept" and "Remove". Accepting marks a row only; it changes no text, and a row the person never touches counts as accepted when they sign. The counts N and M are the suggested rows accepted and all suggested rows. A part that is not suggested (a part the person adds by hand) is not counted.

Based on: when the Research switch is on and `GET /api/research` (asked every 5 seconds while the screen is open) answers with `kinds` not false and at least one note, step 1 ends with a "Based on" picker: each note's title and summary with a tick box, and a count beside the heading. "Review and sign" sends the ticked ids as `based_on`, sorted, and no `based_on` key at all when none is ticked. A note that is no longer listed is not sent. With the switch off, no notes, `kinds: false` or a failed request there is no picker and nothing else changes. Step 2 lists the titles of the notes the statement's `based_on` names under "Based on" (the id when the title is not known). The form written from a suggestion has no picker.

States:
- Writing: "Reading what the team said…" with grey shapes where the form will be, the paste already shown, and "Review and sign" off.
- Ready: as above.
- Failed (the call or the answer failed, with `reason`): "No suggestion could be written. <reason> What you pasted is kept." with Try again (a new suggestion from the same paste against the current version), "Write the sentence myself" (to `#/new`) and "Edit what I pasted" (to Notes with the paste in the box).
- The assistant answered that the paste does not decide a change (`fits` false): the same box, "No suggestion could be written. <why_not> What you pasted is kept.", with Try again, "Write the sentence myself" and "Edit what I pasted".
- Out of date (a newer version was signed since the suggestion was written): the suggestion cannot be sent to review; the box says it was written for an earlier version, and offers Try again (against the current version), "Edit what I pasted" and "Write the sentence myself".
- No such suggestion on this laptop: "No suggestion was found." with "Write the sentence myself".

Drawn but without data here: the "Confirm" row and "N to confirm", the "If you sign this" preview on this step (the preview shows on the review step, as always), and speakers' names in "What you gave it": the paste is free text, so its lines are shown as pasted.

### Research

`screen-research.js`, `#/research`; Research is lit. The top bar is the crumb "Research". It watches `GET /api/research` every 3 seconds and writes nothing. Every text from the server is set as text, never as markup.

Above the notes is an empty container, `rs-crew`, kept for a later panel. Each note is a card, in the order the server sends (newest first): its title and summary; its source (the address, a link that opens in a new tab with `rel="noopener noreferrer"` only when it is an `http:` or `https:` address and plain text otherwise; the date read; the first 12 characters of the fingerprint; and, when there is a fingerprint, "page saved on this laptop" or "page not on this laptop"); who added it (a helper's name with "<Person>'s helper" when the helper has a person, or the person's name); what it is linked to, as chips labelled scoring line, part, change or idea, grouped under "Supports", "Contradicts" (in the amber warning look) and "About", only the groups that have links, a dropped part drawn struck through and dashed with "dropped"; the signed changes that cite it, each a link to `#/change/<version id>` with the signer and the time of day; and its flags in the amber warning look (the time a flag refers to, its `at`, is shown as the browser's time of day, as `HH:MM`, and a UTC time inside the words the same way). `#/research/<note id>` scrolls to the note and lights its card.

States: before the first answer the screen is blank. With no notes it says "No research notes yet", what a note is and the `command` the server sent. With `kinds: false` it says in one plain line that this copy's kinds have no research notes yet and that `./start` offers the newer kinds file. At the bottom a fold, "How this is read", lists each of the server's `queries` by name with its Cypher in monospace; the fold stays as the person left it.

### Notes

`screen-notes.js`, `#/notes`. It reads the frame's answers and watches `/api/changes` every 5 seconds. It shows the signed words of the drawn version as a document: the idea's name, "What it is" (the product statement), "What is in it" (each part note, in Product's order), "What was dropped, and why" (each drop reason, with the team's words when given), and "Where this came from" (a link to every version of the idea). A line at the top says "Notes shows what has been signed. The assistant suggests changes; it writes nothing here." when an assistant is connected, and "Notes shows what has been signed. Nothing else writes here yet." when none is, with the time of the version. The screen asks `GET /api/assistant` once when it is entered (`docs/assistant.md`).

The panel on the right ("Assistant"), with no assistant connected (the source is `none`, or the answer has not come), says "The assistant is not connected yet. Nothing here reads what you paste or writes Notes for you." and "To change the product, write the change yourself." and has a "New change" button. With one connected (the source is `key` or `relay`) and a signed version, it says before anything is sent: "What you paste is sent to Anthropic's Claude" (", through Jonathan's relay," when the source is the relay) "to write a suggestion." and "A suggestion can be wrong: you check every line before you sign.", and holds a paste box ("Paste or say anything: a transcript, a chat, rough notes") and "Send" (⌘↵; off while the box is empty or a send is under way). Send posts the paste and the drawn version to `POST /api/suggestions` and goes to `#/new/suggested/<id>`; a refusal shows in the panel in the server's words ("notice words": for example no assistant is connected, the paste is too long, three suggestions are already being written). The paste is kept in the box while the person moves between screens, and "Edit what I pasted" on New change puts it back. With no signed version the panel says "A first version is written by hand, with the New change button." and has no box.

States: no version: a "No changes yet" box and the panel (blank before `/api/changes` has answered); a first version: the document of that version, with no dropped section unless it carries drop reasons; after a change: the document of the newest version, with every version listed under "Where this came from". A part without a note or reason is not listed.

### The Graph

`screen-graph.js`, `#/graph`. It reads the frame's answers only, and draws the drawing area through `bloom.js` (`Bloom.render`) on every redraw. While the newest version's graph has not arrived the drawing is left as it is. Leaving the Graph keeps its elements, so coming back draws into the same drawing area and the opening light does not play again. With no version the drawing area is empty and the panel says "No change signed yet."

The panel has two states, below. Its connected controls: "Open change" goes to `#/change/<version id>`, "Open helper" to `#/helpers/<helper id>`, and the top bar's amber pill (when a helper is late) to the change's page.

States: no version; first version and after a change (the same panel, about the drawn version, with the toast for the first 30 seconds while not every helper has heard); a helper late (below).

### Two states of the side panel

- No helper late: the change card is selected and the panel is about the change: the sentence, who signed it and when, how many helpers and laptops it reaches, "Heard x of y" with one bar segment per helper (stop, warned, go; grey for those not heard) and the counts in words. For the first 30 seconds after signing, while not every helper has heard, a toast says how many have.
- One or more helpers late: the top bar shows an amber pill with the count and the longest wait; the panel is about the first late helper in path order: its name, the wait, its program (and laptop when known), its tasks, why the change reaches it (the path from the version to the helper, with "dropped" in red on dropped parts), and, from its last step, what to do.

Pressing the change card or a helper's mark in the drawing switches the panel to that view; pressing anything else on the canvas, a part included (a part selects nothing), goes back to the automatic part; a press on the filter chips, the zoom box, the legend or the toast is ignored. The drawing marks a helper with a `data-helper` attribute holding the helper's id.

## Drawn but does nothing yet

Each of these looks as drawn, does not change on hover and does nothing when pressed:

- On every screen: the side bar's search and pencil buttons, "Show me around" and "Command menu"; the top bar's search box and braces button (every screen but New change, whose top bar has neither).
- Product: "See how it came to this version", "Copy a message for <owner>" (for a late helper), and the empty state's "Show me around".
- The page for one change: the three-dot button in its head, "All N parts", the "Parts" tab, and "Copy a message for <owner>" under each helper not heard.
- AI helpers: "Copy a message for <owner>" in the panel of a helper not heard.
- New change: "See what it reaches" on step 2; in suggested mode, the "Confirm" row and "N to confirm", the "If you sign this" preview (it shows on the review step) and speakers' names in "What you gave it" (the paste is free text, its lines are shown as pasted).
- Notes: the empty state's "Show me around".
- The Graph: the filter chips (Parts, Tasks, Files, AI helpers, Finished tasks, Laptop), the zoom box, and "Copy a message for <owner>".
- The keyboard labels beside buttons: "C" on every "New change" button, "↵" on "Open <helper>" (Product and the change page) and on the Graph's "Open change" and "Open helper", and "G G" on "See it in the Graph". The New change screen's own keys work (Esc, ⌘↵, ⌘⇧↵); no other key does anything.

Not built in this cut: Notes' own unsigned sections ("Who it is for", "Not decided yet"), edits shown as added lines like a code editor, the assistant's chat and "Add a picture".

The four side bar rows change the screen, and the top bar's "New change" goes to `#/new`.
