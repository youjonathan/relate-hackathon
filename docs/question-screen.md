# The question page

`#/question/<question id>` shows one open question of the plan and lets a person pick an option; `#/question/new` asks a new one. It is lit under Product in the side bar (`nav` is `product`). The code is `src/gatekeeper/app/screen-question.js` and `screen-question.css` (class prefix `qu-`); it reads `GET /api/questions` (`docs/questions.md`) and writes `POST /api/questions/drafts` and `POST /api/questions/<id>/build`. The page is Product's grid in the night look: the content starts 49 px in from the panel's edge and runs up to 760 px, and a right column 340 px wide with a line on its left holds what supports it. No box sits inside a box; the options are columns with a line above each. Colours and type are the app's own variables (`look.css`); the moon's lit words are handled by `sky.js` like every other screen's text.

## The switch
With the `questions` switch off (`switches.json`, `docs/app-screens.md`), the screen counts as not built: the question's addresses open what an unknown address opens (Product), and the page asks the server for nothing at either address. With it on, the screen is drawn and read. If the switch turns off while the page is open, the reads stop at the next draw.

## One question
The page reads `GET /api/questions` every 5 seconds and finds the id in the route. An id the answer does not hold says "No question with this id here." The top bar is the crumb "Product › Questions › <title, cut short>".

- **Main column:** the title; "Maya asked at 10:30" (the signer's name, the time of day), a link to `#/change/<asked_in>`; "About <part>" when the question is about a part.
- **Picked:** above the options, "Picked: <option>, joined the plan as <part> in the change <signer> made at HH:MM" (a link to that change); "Rested on" the notes, each a link to `#/research/<note id>`, "Rested on notes this laptop does not hold" (the pick rested on evidence and this laptop holds no note it names), or "Best call: nothing clear came back" (only when the pick says it was the best call); "Set aside and kept" the other options; and, when `picks` is more than 1, "This question was picked N times on different laptops; the newest pick counts."
- **Options:** side by side, two to three across and wrapping. Each has its title, its state ("Open", "Picked", "Set aside, kept"), its evidence (the stance word, `supports`, `contradicts` or `is about`, and the note's title, a link to `#/research/<note id>`), its helpers (name, program, laptop; once picked "heard the pick" or "not heard yet" from `heard_pick`) and, when the answer carries them, the option's branch and folder. While the question is open each option has "Pick this".
- **Right column, open question:** "Build each option on its own branch".
  - With `can_build` true, one button posts `POST /api/questions/<id>/build` and shows the answer's `records` (the option's title, found by its id among the question's options, then branch and folder) or the server's plain refusal.
  - With `can_build` false, each open option shows the option's `claim` line from the answer, as plain text, with a Copy button: the exact command a person gives a helper started in its own folder on its own branch. An option with no `claim` shows no line.
- **Pick panel:** pressing "Pick this" opens it in the right column.
  - "Joins the plan as": the option's title, editable (up to 200 characters).
  - "under": the whole product or one of the top-level live parts of the drawn version (`ctx.graph`). Only top-level parts are listed. The question's part is chosen when it is a top-level part still in the plan, else the whole product.
  - "What the pick rests on": every note under any option with a tick box, the picked option's supporting notes ticked first; and the choice "Nothing clear came back: our best call". Exactly one of the two must hold: with notes ticked and the choice made, or neither, Confirm is off and a line says so.
  - The sentence (default "<option title>: picked for <question title>") and the reason (default the first ticked note's title, or "Our best call: nothing clear came back"), both editable; an emptied field turns Confirm off.
  - "Confirm" posts `{"pick": {"question", "option", "as", "under", "rested_on", "best_call"}, "sentence", "reason"}` to `POST /api/questions/drafts` (`under` is `""` for the whole product; `rested_on` is the ticked note ids sorted, and empty for a best call). The page confirms the draft with `App.signDraft(id, statement)` only when the statement's `picks` holds the question and the option shown. While it waits it shows `App.signWords().will`. A refusal, a missing passkey or a refused confirm is shown in one plain line and nothing is confirmed. On success: "Confirmed. Every AI helper hears it at its next step." and the page reads again.

## Asking
`#/question/new` has the title, "About" (the whole product or a live part), two option fields with "Add another option" (up to 12; options past the second can be removed), the sentence (default "Open question: <title>") and the reason in the right column, and "Confirm". Before anything is posted the page refuses, in plain words: an empty title, fewer than two options (blank option fields are skipped), an option written twice (case aside), an empty sentence, and an empty reason when the idea already has a version. The post is `{"ask": {"title", "under", "options": [..]}, "sentence", "reason", "idea"}` (`idea` is the idea of the drawn version, so a copy with two ideas asks on the right one); the statement must carry an `asks` entry, whose first part is the new question's id. After the confirm the page reads again and opens `#/question/<new id>` as soon as the answer holds it.

## The words
"Made a change", "confirm", "pick", "set aside, kept"; never "signed" or "sign", and no pronoun for a person (`tests/test_plain_words.py`). Titles, notes, names and typed text are set as text, never as markup.

Tests: `tests/test_screen_question.py`.
