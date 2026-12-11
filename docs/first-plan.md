# The first plan after setup

When a person starts an empty project in the app (the walk asks its name, one sentence, where it lives, what kind of product it is, and who is on the team), the app opens the team page at `#/first-plan`. With the switch `app_setup` off the address opens what an unknown address opens, and `GET /api/first-plan` answers like an address the server does not know. The code is `src/gatekeeper/firstplan.py`, `src/gatekeeper/app/screen-firstplan.js` and `screen-firstplan.css` (class prefix `fp-`). There is no side bar row.

## The route
`GET /api/first-plan` reads `<home>/setup.json` (the copy folder's parent is the home), which the walk wrote: `{"v": 1, "name", "sentence", "kind": "website" | "cli" | "phone", "team": [{"github", "person"}], "made_at"}`. It answers `{"ok": true, "name", "sentence", "kind", "team", "event_lines", "asked", "assistant"}` and nothing else: no key, no `made_at`. A missing file, a wrong version, a kind that is not one of the three or an empty name or sentence answers 404 as an unknown address does. A team entry that is not whole (a GitHub name that is not one, no person) is left out.

- `event_lines` are the event's scoring lines and required items as the Event screen reads them (`GET /api/event`): `{"id", "kind": "line" | "item", "name", "points", "words"}`, at most 30, each one's words cut at 300 characters. `[]` with no event signed.
- `assistant` is true when the model can be asked for Talk (a person's own key or Claude Code, `assistant.connected`).
- `asked` is the words Talk is asked with (below).

## Drafting
There is no second drafter. `asked` starts "We are building <name>. <sentence>", which is how Talk reads words that name what the team is building when there is no plan (`docs/talk.md`, "Drafted changes and first plans"). The screen posts it to `POST /api/talk`; Talk's own path answers, checks the plan (`talk.check_plan`) and saves it as a Notes suggestion of kind `talk` with `first` true. The screen reads the turn (`GET /api/talk/<id>`, every second while it is "writing") and opens the draft at `#/talk/change/plan/<suggestion id>` (`#/new/plan/<suggestion id>` with Talk off), where a person reads it and confirms it as the first version with the existing signing (the app's one-click confirm). Nothing is confirmed here.

After the sentence, `asked` says:
- **The kind.** "It is a website (a web app)." (or "a command-line tool (it runs in the terminal)", "a phone app (a mobile app)") and to begin the product statement with those words. The Product frame is picked by `productsketch.pick_frame` from the version's product statement (phone, then browser, then desktop, then terminal, words alone), so the statement carries words that pick the frame of that kind and no other kind's. `tests/test_firstplan.py` pins each kind's words to its frame. The model is asked to use them; the program does not rewrite what it drafts.
- **With an event:** the scoring lines (numbered, with their points and the contest's words) and the required items (numbered "R1", "R2"), then the instruction to end each part's description with "Answers: " and the names of the scoring lines it answers (or "Answers: none"). The lines are numbered, never started with a dash, because Talk's stand-in and a pasted chat read a dash line as a part.

The screen asks only once for the same words: a ready draft of them made before (found from `GET /api/suggestions`, its first line) or earlier in this page load is opened again. With no assistant, no request is made.

## The screen
- The project's name and sentence, and its kind in words ("A website", "A command-line tool", "A phone app").
- One status block: "Drafting a first plan from your sentence…" then it opens the draft; with no assistant "No assistant is connected, so the plan is not drafted. Write the parts yourself." with a "Write the plan" button that opens an empty change (`#/talk/change`, or `#/new` with Talk off); a refusal, a failed draft or Talk switched off says why in one line with the same button.
- "Your team": each name from `setup.json` with "Invite <person>" when `window.relateDesktop.invite` exists (the desktop app; the button is hidden without it). It calls `invite({github, person})`; a result of `{ok: false, reason}` is shown under the name, anything else reads "Invited <person>.".
- Once a first version exists the address goes to Talk, or to Product when Talk is off.

All words are marked "stand-in words (picks page)" in the code. Every line from the server is set as text.

## Tests
`tests/test_firstplan.py` (the route off and on, the file read and refused, nothing secret, the event's lines, the kind words against the frame picker, drafting through the stand-in for Anthropic, no assistant) and `tests/test_screen_firstplan.py` (node, `tests/js/app_harness.cjs`, runs on the Mac).
