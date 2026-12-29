# The judge's path

A judge who installs the desktop app with the one-line Mac install has no team yet and no GitHub sign-in. The judge's path turns the app's first pages (the sign-in page and "No team copy on this Mac yet") into a start: one button makes a real Clipboard project on the Mac, plays the saved example's story into a team copy of its own, and opens the app on Product with a short tour. Nothing leaves the Mac and no Terminal is needed.

It is behind the switch `judge_path` in `src/gatekeeper/app/switches.json`, which is on (`true`). A test of its off case uses the `judge_path_off` fixture in `tests/conftest.py`; `RELATE_SWITCHES_ON=judge_path` turns it on for one run. With it off, nothing a person sees changes: the no-copy page is as it was, `python -m gatekeeper.judgepath make` refuses with one line, and `/api/judge` and `/api/judge/tour-seen` answer as addresses the page server does not know.

## What a judge sees

1. The app opens on "Sign in with GitHub". At the top of that page is the button "Try this out if you're a Relate judge", with one line under it saying a judge needs no GitHub sign-in. Pressing it counts as "Continue without GitHub" (the app remembers that, see below), and the judge's path runs on that page with the same folder picker and messages. The same button is above the start and join guidance on "No team copy on this Mac yet", the page a person reaches by pressing "Continue without GitHub".
2. Pressing it opens the Mac's folder picker (a save panel), with `~/All-Nighter Clipboard` filled in. The judge can keep it or pick another name and place.
3. While "Making your Clipboard project…" shows, the app runs `python -m gatekeeper.judgepath make FOLDER` (about ten seconds for a look-only copy; a copy of your own, made while signed in, also re-signs the story and starts `up`, and can take a minute or two). It:
   - copies `templates/clipboard/` (the Expo app with its ready web build in `dist/`, the Python laptop side and its tests) into the new folder, leaving out `node_modules` and caches;
   - makes the folder a git repo with one commit, under the person's own git name, or `All-Nighter` / `all-nighter@localhost` only when git has none;
   - plays the saved example (`demo/sessions/example/`, the session `./try` plays, through `session.play`) into a team copy in a home of its own, `~/.local/share/relate-hackathon/judge-<folder>-<8 hex>/`, next to the homes `start` makes. Its name differs from `start.default_home`'s, so a later `./start` in the same folder makes its own home and never meets this one;
   - writes that home's `start.json` (with `"judge": true`, the person `judge` and no port) and `judge.json` (whether the tour was seen, and the notes).
4. The app opens that copy on Product (`#/product`). It starts the page server with `--person judge`, so Talk answers for a person of the judge's own (shown as "Judge", on a laptop named `judge`); with no Claude Code it says Talk's plain line about that. The judge has no slip and no key in the copy, so nothing can be confirmed or signed in it, and the app asks for no GitHub match.
5. A bar at the bottom of every screen says "From the example's story" and "Everything here was played from the saved Clipboard example; what you do from now on is your own.", with a "Tour" link.
6. The tour opens by itself the first time. It has one card per main screen, each one sentence long: Product, Graph, Notes, Research (when `research` is on), the Agents screen and Demo. Each card has Next, Back and Skip, opens its screen and rings that screen's row in the side bar (`.tour`, `.tourcard` and `.tt` in `look.css`). The last card, "Ask Talk", opens Talk (Product when `talk` is off); with `app_setup` on it is "Now build on it" (below). Skip or the last card records the tour as seen (`POST /api/judge/tour-seen`), so later launches show only the bar; the "Tour" link opens it again.

### With `app_setup` on

The switch `app_setup` (`src/gatekeeper/app/switches.json`, on as shipped) changes three things; with it off everything above stands exactly as written.

- **The copy is the judge's own.** Pressing the button runs `python -m gatekeeper.judgepath make FOLDER --owner-key-stdin`, with `--github LOGIN` when the app is signed in to GitHub. The owner key comes from the login Keychain (`desktop/ownerkey.js`): if there is no item the app makes one, then it asks the Mac to unlock it (Touch ID, or the Keychain's own prompt) and hands it to the command as one JSON line on its standard input, `{"owner_key_pem": ...}`; it is never an argument, a file or a log line. The 300-second limit, the folder checks and the verdict cutting are unchanged. When the owner key cannot be used (this Mac has no Keychain program, Windows, `~/.config/relate-hackathon/owner.key` is locked with a passphrase, the Keychain fails, or the Mac prompt is refused) the judge gets the viewer copy the button makes with `app_setup` off, the same command with no key, and the app says one note in a box before it opens: "This copy is for looking around." The button never tells a judge to run `start` in Terminal. When the key works the copy stays the judge's own and there is no note.
- **The tour walks the seven side bar rows**, one or two sentences each on Clipboard's own content, in the bar's order: Talk, Event, Product, Design, Research, Agents, Graph. Each card opens its row's screen and rings that row, with Next, Back and Skip. Each card uses the first of its routes the side bar has: with `tabs_seven` on `#/talk #/event #/product #/design #/research #/agents #/graph`; with it off Design is `#/pins` and Agents is `#/helpers` ("AI helpers"). A card whose row is absent (Research off, say) is left out.
- **"Now build on it"** is the last card. It opens Talk (Product when the bar has no Talk row) and suggests a first thing to ask, "add a dark mode", which Talk hands to the person's own Claude Code helper. On a laptop without Claude Code (`GET /api/assistant` does not say `claude`) it says plainly that building needs the person's own Claude Code, with the one step: run `curl -fsSL https://claude.ai/install.sh | bash`, then `claude` once to sign in.

The bar's "From the example's story" mark and the "Tour" link stay as they are.

## When something is missing

`judgepath check` (run first by `make`) says each problem in plain words, with the one step that fixes it, and the page lists them under "The Clipboard project was not made:". The page never shows a stack trace or an empty screen:

| What | The step that fixes it |
|---|---|
| no git (the Mac's `git` is only a stub until the Command Line Tools are in) | Open Terminal, run `xcode-select --install`, let it finish, press the button again. |
| the folder exists | Pick a new folder name, or move that one away. |
| the place picked is in a folder that is not there | Pick a place inside a folder that exists. |
| the template or the example is missing from the kit | Run the one-line install again. |
| a judge's copy for that folder is already on the Mac | Pick another folder name. |

Claude Code missing does not stop anything. It becomes a note that the bar shows, with its step: "Open Terminal, run `curl -fsSL https://claude.ai/install.sh | bash`, then run `claude` once and sign in". `judgepath` only looks for Claude Code (on the PATH, `~/.local/bin/claude`, `~/.claude/local/claude`, `/opt/homebrew/bin/claude`, `/usr/local/bin/claude`) and never starts it. A `make` that fails part way removes only what it made.

## What the copy is, and its limit

The judge's copy is a played session's copy, a viewer: it holds the example's records and no private key, so no `up` runs for it. Every screen has the example's content, and Talk reads it. A judge's own agents in the folder are heard only after `./start` is run there. That makes the judge's own team home and copy, which the app's "Choose another team copy…" then offers beside this one.

## The pieces

- `src/gatekeeper/judgepath.py`: `check`, `make`, `page_state`, `tour_seen` and the command line (`default`, `check PROJECT`, `make PROJECT`, one JSON answer each, exit 0). Every line and fix is in `WORDS`, marked as stand-in words.
- `src/gatekeeper/desktop.py`: `homes` lists such a home with kind `judge`.
- `src/gatekeeper/pageserver.py`: `GET /api/judge` and `POST /api/judge/tour-seen` (`docs/page-data.md`), and `tour.js` among the app's files.
- `src/gatekeeper/app/tour.js`: the bar and the tour (`window.JudgeTour`).
- `desktop/judgemain.js`: the handler `relate:judge-start`, and (with `app_setup` on) `makeArgs` and `runMake`, plain functions that take the Python runner, the owner key and the key file reader as arguments so `desktop/test/judgemain.test.js` can run them with fakes.
- `desktop/pages/none.html` (the `#judge` block), `desktop/main.js` (`lib.needsPersonCheck` and `lib.homeUrl`), `desktop/preload.js` (`judgeStart`) and `desktop/lib.js` (`JUDGE_WORDS`, `judgeFolderDefault`, `judgeFolderOk`, `judgeVerdict`). An unpackaged run takes the folder from `RELATE_DESKTOP_TEST_JUDGE_FOLDER` in place of the picker. A self-test never opens the picker.
- Tests: `tests/test_judgepath.py` (a temporary HOME; the whole `make`, the problems, the routes on and off), `tests/test_screen_tour.py` (the tour in `node` through `tests/js/app_harness.cjs`), `desktop/test/judgepage.test.js` (the button on the no-copy page), `desktop/test/judgemain.test.js` (the owner key paths and the command) and the judge cases in `desktop/test/main.test.js`.

## Notes for agents (from CLAUDE.md)

### The judge path switch

`judge_path` in `src/gatekeeper/app/switches.json` is `true`; a test of its off case uses the `judge_path_off` fixture in `tests/conftest.py`, and `RELATE_SWITCHES_ON=judge_path` turns it on for one run. It gates the judge's path (`docs/judge-path.md`): the desktop app's no-copy page shows "Try this out if you're a Relate judge" above the start and join guidance; pressing it opens the Mac's folder picker (default `~/All-Nighter Clipboard`) and runs `python -m gatekeeper.judgepath make FOLDER` (`src/gatekeeper/judgepath.py`: copies `templates/clipboard/`, makes it a git repo with one commit, plays `demo/sessions/example/` into the copy of a home of its own, `judge-<folder>-<8 hex>` beside `start`'s homes, whose `start.json` says `"judge": true`); `gatekeeper.desktop homes` lists that home with kind `judge`, and the app opens it on Product with no person and no sign-in match (with `app_setup` on the judge owns the copy: `## The app_setup switch`). The page server answers `GET /api/judge` and `POST /api/judge/tour-seen`, and `src/gatekeeper/app/tour.js` draws the "From the example's story" bar with its "Tour" link and the tour (one card per main screen, Next, Back and Skip, shown by itself once, the last card "Ask Talk" opening Talk). A missing git, an existing folder or a missing kit file stops it with one plain line and its one fix; Claude Code missing is a note, never a stop, and `judgepath` never starts `claude`. With it off nothing a person sees changes. Tests: `tests/test_judgepath.py`, `tests/test_screen_tour.py`, `desktop/test/judgepage.test.js` and the judge cases in `desktop/test/main.test.js`.
