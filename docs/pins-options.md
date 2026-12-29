# Pins options: design rounds and the side-by-side view

A pin that asks for options starts a design round: the helper that owns the pinned part makes three or four clearly different
versions as real changes to the team's own code, each version gets a picture, and the team sees them side by side with the
helper's pick. A person picks one, or mixes them in words, and the brief goes to the helper. This builds on pins
(`docs/pins.md`) and is on only with `pins` also on.

Emma looks at the Clipboard example's paste step picture and thinks it is ugly. She pins the keyboard row and types "ugly, show
me options"; the pin card has ticked "Show me options" for her (the words hold "ugly"; she can untick it). The pin goes to
emma-claude, the helper whose current task serves the Keyboard row part (`pins.owners_of`), as any pin does, and because the pin
asks for options a design round is recorded with emma-claude as its owner. At its next step emma-claude hears the pin note and
the design job: make 4 clearly different versions, real changes to the code, not mock-ups. It runs `design-start`, which makes
one scratch branch and one folder (a git worktree) for each version in its own project checkout; it changes each folder and
commits there; then it runs `design-done` with a title for each version, its pick and one line of why. `design-done` takes each
version's picture with the demo check (the step's own demo test, run in that version's folder) and records the versions and the
advice. Talk's Team conversation then reads "emma-claude made 4 versions of the Paste step. All-Nighter's pick: 2, “…”." with
the pictures side by side and a small "Now" beside them. Emma presses "Pick this" on one, or types a mix ("left side of 1, right
side of 3") and sends it, or presses "Pin a note" on a version (that opens `#/pins/<version picture id>`; a pin there starts the
next round on its own). A pick is Emma's; the brief goes to emma-claude as a Talk message from her, which the hooks already
deliver, and emma-claude builds it on its real branch. The other versions' branches are kept, never deleted.

## The switch

`"pins_options": true` is the fifth key from the end of `src/gatekeeper/app/switches.json` (`product_live`, `signin_lines`, `app_setup` and `tabs_seven` follow it). It ships on, and it works only with `pins` also on.
Tests and tools name it in `RELATE_SWITCHES_ON=pins,pins_options` (the environment can only turn a switch on); the off case is set by
a file of the test's own with only this switch false (the `options_off` fixture in `tests/conftest.py`), never by editing the shipped file. With it
off nothing a person sees or a helper hears changes: no "Show me options" on the pin card, no design lines in Talk, no compare
strip on the Pins screen, `#/compare/...` is an unknown address, every `/api/design` route answers what an unknown address
answers (GET 404, POST 405), `#/design` is an unknown address, `POST /api/pins` ignores `options` and starts no round, the hook note has no design job, and
`design-start` and `design-done` refuse with one line: "design options are switched off on this laptop: switches.json". Records
still arrive and are checked whatever the switch says, so copies agree.

## Records and links

All in `kinds/team.toml`, only added; none is signed; every value is text (`docs/kinds.md` has the fields).

| Kind | Fields | Written by |
| --- | --- | --- |
| DesignRound | at, by, count | a person, through the laptop's helper identity, as a Pin is; `count` is the versions asked (`4`, or `3`) |
| DesignVersion | at, by, n, title, branch, base, commit, files | the owner helper, through `design-done` |
| DesignAdvice | at, by, n, why | the owner helper, through `design-done`: its pick and one line of why |
| DesignPick | at, by, n, words, message | a person: the version picked (or empty for a mix), the words (empty for a plain pick) and the id of the Talk message that carried the brief |

Links: `ROUND_ON` (round to pin), `ROUND_FOR` (round to the owner Agent; none when no helper owns the part), `ROUND_AFTER` (round
to the version its pin was pinned on), `VERSION_OF`, `SHOWN_AS` (version to its Picture; none when no picture could be taken),
`MADE_VERSION` (Agent to version), `ADVICE_OF`, `ADVISED`, `PICK_IN`. The ids are `designround-<copy>-<16 hex>`,
`designversion-…`, `designadvice-…`, `designpick-…`. A version's picture is a Picture of the source `design-version`, `ABOUT`
the round's first part. The graph never draws the four kinds or their links (`pagedata.PIN_KINDS`).

A round's state is read, never written: `waiting` (no advice yet; `unowned` is `waiting` with no owner), `ready` (advice and
versions in, no pick) and `picked` (the newest DesignPick by time, then id, is in force).

## `src/gatekeeper/design.py`

The names, the limits, the slip lines (`design.SLIP_LINES`, which `hooks.SLIP_LINES` ends with), `OPTION_WORDS` and
`LOOK_WORDS` (the phrases that ask for options and the words that pre-tick the card), the writes (`start_round`,
`record_version`, `record_advice`, `record_pick`; one plain `DesignError` line, nothing recorded) and the reads (`read`,
`read_round`). `on_pin` is called by `pinwrites.make_pin` after the pin is recorded: with the switch on and options asked (the
`options` field, or `OPTION_WORDS` in the words) or the pin on a version picture, it records the round, owned by the previous
round's helper for a version picture or else the pin's first helper; a failure is only `round_error` in the answer, the pin
always stands.

## What the helper runs

Both commands are exact forms the guard lets through (`hooks.DESIGN_START_FORM`, `hooks.DESIGN_DONE_FORM`; `docs/hooks.md`).

```
python -m gatekeeper.hooks design-start --copy DIR --round R --session S [--repo PATH]
python -m gatekeeper.hooks design-done  --copy DIR --round R --session S --pick N --why "…" --title 1 "…" --title 2 "…" [--repo PATH]
```

`design-start` makes the branches `design/<first 8 hex of the round's random part>-v<n>` from HEAD and the folders
`<checkout parent>/<checkout name>-design/<8 hex>/v<n>`, one for each version, and prints each folder and branch; run again it
reuses what is there. `design-done` needs at least one commit beyond the base on every branch, records each DesignVersion (its
`files` from `git diff --name-only base..branch`) and then the DesignAdvice, and prints one line for each version and the pick;
a round takes it once. Each version's picture is taken by `designshot.shoot`: the step is the pinned picture's step, else the
first demo step that shows one of the round's parts; its test is read from the version folder's own `demo-tests/tests.toml`
and run with `demotests.run_test`, which saves `DEMO_TEST_STILL` (a step with no table of its own gets the file's `[steps."*"]` test, and the Clipboard template's one takes the picture of any step); the PNG is stored and recorded as a Picture of source
`design-version`. No step, no test, a test that saved no still, or any trouble gives no picture and the version shows its
changed files only. Both commands refuse with one line, exit 1 and nothing recorded: the switch is off, there is no such round,
the session's helper is not the round's owner, the folder is not a git checkout with a commit.

## Routes (`designroutes.py`)

| Route | Answer |
| --- | --- |
| `GET /api/design` | `design.read`: `{"switched_on", "can_record", "why", "rounds": [ROUND…], "owners"}`; `owners` is `{part id: [{id, name}]}`, from `pins.owners_of` (`docs/page-data.md`) |
| `GET /api/design/<round id>` | `{"round": ROUND, "compare": COMPARE}`; 404 "there is no such round" |
| `POST /api/design/<round id>/pick` `{"n"?, "words"?}` | `{"pick": id, "message": id or ""}`; 409 when the round has no versions yet; 422 for a version that is not in the round or neither `n` nor `words`; 503 without `--person` |

Every POST needs the page's own Origin. A pick records the brief as a Talk message to the owner first
(`talkrecords.record_message`, by the person), then the DesignPick with that message's id. The brief is at most 500
characters (the versions' titles are cut first): for a plain pick it names the version, its title and its branch; for a mix it
gives the person's words and the named versions' titles and branches; both say to build it on the helper's own branch and that
the other versions' branches stay as they are.

## Talk

`designtalk.messages(rounds)` puts three kinds of line in Team, among the others by time: started ("Emma asked emma-claude for
options on the Paste step's picture: “…”."), ready ("emma-claude made 4 versions of the Paste step. All-Nighter's pick: 2,
“…”.", carrying the COMPARE and a button "Open side by side" to `#/compare/<id>`) and picked ("Emma picked 2 for the Paste
step; sent to emma-claude as its brief." or "Emma mixed: “…”; sent to emma-claude as its brief."). The picked line carries an act, so it
sits under a folded grey line (`acts:design:<round id>:picked`) until that line is opened; the check in `tools/pins-options-check`
opens it. Both the dock and `#/talk` draw the COMPARE through `App.compare`.

## The view

`#/design` is the Design screen (`screen-design.js`, `screen-design.css`, prefix `dz-`), known only while `pins` and `pins_options`
are both on. It is the product's picture, big, and a click on a spot opens a card with the part there, the agent that owns it and
the two buttons "Change it" (a pin with `options: false`) and "Show me options" (`options: true`). While a round is making its
versions a numbered marker stays on the spot, and the line above the picture says the round is being made (for round 2, the picture is the version it was pinned on). When the round's versions are ready the picture is replaced by the versions side
by side (the compare view with its `stage` option, below), the agent's pick outlined: "Use this" posts the pick, and a box under
the row starts round 2 as a new options pin on the version's picture. "Back to the product" shows the product again. The screen
lists no comments. Its full description is `docs/app-screens.md`, "Design".

A click on a version's tile (anywhere but its buttons, links and folds), or Enter or Space on a focused tile, opens that version
large (`design-zoom.js`, `design-zoom.css`, prefix `dz-zoom`; `S.zoom` in the screen's state is the version's number). The large
view lies over the screen's own area on a near-solid backdrop, so the stage under it does not show through and the Talk dock stays as it
is. The drawn iPhone (the same as the product's, at least as tall) and a solid side panel stand together in the middle. `designtalk.compare` sends `"try": null` for every design version today, so a design version opens as its large picture. The live
page shows only for an item that carries a `try` that is a safe address (starting with `/` or `http`), in a sandboxed frame with the
sandbox of `product-live.js`; an item with no `try` shows its picture, or says that no picture was taken. The view shows the number and title, the helper's pick mark, "Picked" or "Kept", the stage's own "Use this" button, Previous
and Next with a line such as "2 of 4" (they wrap round the ends), and "Back to all versions". Escape, that button and a click on
the backdrop (anywhere but the phone, the side panel and that button, the gap between them too) close it, and focus goes back to the tile. The arrow keys step, except in a text field or the live page, and Tab stays
inside the view. The view's root takes focus (`tabindex="-1"`) when a click on its picture or text leaves focus off the buttons, and
while the view is open the keys are also heard on the document, so Escape and the arrows work from the page's body too. After a pick the view closes and the stage shows the pick outlined.

## The compare view

`compare-view.js` and `compare-view.css` (prefix `cv-`) define `App.compare = { html(spec, opts), attach(rootEl) }`. `html`
draws a COMPARE: a heading, the small "Now" tile, then the items side by side at equal widths with each picture at its own
aspect ratio. Each item has its number, title, "Pick this" (while `can_pick` and no pick), "Pin a note" (a link to
`#/pins/<picture id>` when the item has a picture) and its changed files folded under "Files"; the advised item carries
"All-Nighter's pick" and the why shows under the row. Under the row a box "Mix them in words" and a Send button. After a pick
the picked item is marked and the others dimmed "Kept on <branch>"; after a mix every item is kept and the words are shown.
`opts.compact` draws the same layout smaller for Talk's dock. `attach` puts one delegated click listener on the root, which posts
`{"n"}` or `{"words"}` to `pick_url`, shows the server's plain reason on failure and redraws on success. `App.compare.keepPics(root, redraw)` runs a redraw that rewrites `root`'s markup and puts the pictures already drawn (by address) back in
place of the fresh ones, so Talk's dock never blanks the versions' pictures; Talk's list redraws through it. Every server text is
set as text.

`opts.stage` draws the stage of the Design screen: no heading, the versions in one row as large as fits, the advised version outlined
with its why above the row (`opts.who`, the helper's name, makes that line "emma-claude's pick: 2 — …"), "Use this" on each tile
in place of "Pick this", and no "Pin a note", no changed files and no mix box. The "Now" tile still shows when the COMPARE has one.

The view's input is the COMPARE shape, made by `designtalk.compare(round, can_pick)`; a later build-options view reuses the view
by giving the same shape (items with a `try` of their own):

```
{"kind": "design", "id": round id, "title": "the Paste step" | "a picture",
 "now": {"label", "url", "width", "height"} | null,
 "items": [{"n", "label", "title", "url" | "", "width", "height", "picture": id | "", "files": [...], "branch",
            "state": "open" | "picked" | "kept", "try": null}],
 "advice": {"n", "why", "by"} | null,
 "pick": {"n" | null, "words", "by", "at"} | null,
 "can_pick": bool, "pick_url": "/api/design/<id>/pick", "open": "#/compare/<id>"}
```

`#/compare/<round id>` (`screen-compare.js`) reads `GET /api/design/<id>` and draws the view wide. The Pins screen has the
"Show me options" check box on the pin card (pre-ticked while the words hold a look word or an options phrase and the person has
not touched the box; ticked and fixed on a version picture) and, on `#/pins/<picture id>`, the compare strip of a round that
pin started.

## Tests

`tests/test_design_records.py`, `tests/test_design_seam.py`, `tests/test_design_pin_start.py`, `tests/test_design_hooks.py`,
`tests/test_design_guard.py`, `tests/test_design_shot.py`, `tests/test_design_routes.py`, `tests/test_design_talk.py`,
`tests/test_design_round_e2e.py` (a stand-in owner session makes four versions in a real temporary git project and the round
reads `ready`), and the screens through node: `tests/test_compare_view.py`, `tests/test_screen_compare.py`,
`tests/test_screen_pins_options.py`, `tests/test_screen_talk_compare.py`, `tests/test_screen_redesign.py` and
`tests/test_screen_design.py` (the Design screen and the compare view's stage).

## The stills tool

`tools/pins-options-check/stills.py` (`tools/pins-options-check/README.md`) runs the whole story in a real browser with stand-in
tools only and takes the pictures of it: the pin card, Talk's dock and `#/talk` with the four versions, `#/compare/<id>`, the
Pins screen's strip, a mix sent as the brief and the built mix.

`tools/design-check/stills.py` (`tools/design-check/README.md`) takes the Design screen's pictures in the same way: the product
picture with a click on the Keyboard row, the card, the marker, the stage with the four versions and the pick used
(`design-point.png`, `design-card.png`, `design-working.png`, `design-options.png`, `design-used.png`). It writes `stills.json`
and `stills.log`, prints one PASS or FAIL line per step and exits 1 on any FAIL. `tools/design-check/modal_check.py` runs the same
flow as a cloud job on Modal.

## Notes for agents (from CLAUDE.md)

- Pins options (switch `pins_options`, `docs/pins-options.md`): `src/gatekeeper/design.py` (the four design kinds' names, limits, slip lines, the writes and reads), `designhooks.py` (the job a helper hears and the `design-start` and `design-done` commands), `designshot.py` (a version's picture by the demo check), `designroutes.py` (`/api/design`) and `designtalk.py` (Talk's lines and the COMPARE shape); the screens `src/gatekeeper/app/compare-view.js` and `.css` (`App.compare`, class prefix `cv-`), `design-zoom.js` and `.css` (`App.designZoom`, the large view of one version, prefix `dz-zoom`) and `screen-compare.js` (`#/compare/<round id>`, prefix `cm-`), with the options box and strip in `screen-pins.js`; the Design screen `screen-design.js` and `screen-design.css` (`#/design`, prefix `dz-`); `tools/pins-options-check/stills.py` (the pictures, run with a Python that has Playwright); `tools/design-check/stills.py` (the Design screen's pictures, the same setup) and `tools/design-check/modal_check.py` (the cloud runner of that flow); tests `tests/test_design_*.py`, `tests/test_compare_view.py`, `tests/test_screen_*compare.py`, `tests/test_screen_pins_options.py`, `tests/test_screen_redesign.py` and `tests/test_screen_design.py` (node, the screens).

### The pins options switch
`pins_options` in `src/gatekeeper/app/switches.json` is `true`; it works only with `pins` also on. Tests, stills and checks name it in `RELATE_SWITCHES_ON=pins,pins_options` (the environment can only turn a switch on); a test of its off case sets only this switch false in its own file or fixture (`options_off` in `tests/conftest.py`) and never edits the shipped file. With it off nothing a person sees or a helper hears changes: no "Show me options" on the pin card, no design lines in Talk, no compare strip on the Pins screen, `#/compare/<id>` is an unknown address, every `/api/design` route answers what an unknown address answers (GET 404, POST 405), `POST /api/pins` ignores `options` and starts no round, the hook note has no design job, and `design-start` and `design-done` refuse with one line ("design options are switched off on this laptop: switches.json"). Records still arrive and are checked whatever the switch says. Tests: `tests/test_design_*.py`, `tests/test_compare_view.py`, `tests/test_screen_compare.py`, `tests/test_screen_pins_options.py`, `tests/test_screen_talk_compare.py`, `tests/test_screen_redesign.py`, `tests/test_screen_design.py`. The stills tool plays the whole story with stand-in tools and takes its pictures: `/opt/miniconda3/bin/python tools/pins-options-check/stills.py OUT_DIR` (`tools/pins-options-check/README.md`, `docs/pins-options.md`); the Design screen's own pictures are `/opt/miniconda3/bin/python tools/design-check/stills.py OUT_DIR` (`tools/design-check/README.md`).
