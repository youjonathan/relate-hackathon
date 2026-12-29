# Open questions with options

Sometimes the team cannot yet decide between two ways to build a part. An open question holds that undecided thing in the plan: the question, the options the team might take, the research that bears on each, and the agents building each option side by side. A person picks. Until then nothing is settled and every helper hears so; after the pick every helper hears the pick, the option picked joins the plan as a part, and the others are set aside and kept.

An AI never asks and never picks. Asking, offering an option and picking are each a person's confirmed change, the same kind of change as a change of mind (`docs/changes.md`). Everything on this page sits behind the `questions` switch (see "The switch").

## One story

The team's plan has a part "Laptop link". Jonathan cannot decide where people paste from, so he asks a question about that part: "Which paste flow?", with two options, "Keyboard row paste" and "Menu bar paste". He writes the sentence of his change (by default "Open question: Which paste flow?") and his reason, and confirms it. It is a new version of the plan like any other: every part stays, and the version now also holds the question and its two options.

Every agent hears the change at its next step. It is told that the question is not settled and is given the two option ids and the command that records a task on one option. Matthew starts two helpers, each in its own folder on its own branch (`git worktree add`), one for each option, and each records its task with that command, `claim --option`. The helper's task is now a Work that serves the option. The question page shows each helper under its option, with its branch and folder.

Emma interviews a reader, who says "I never open a menu to paste". Emma saves it as a research note and says it supports "Keyboard row paste" (`note --supports <option id>`, `docs/research.md`). The note shows under that option on the question page.

Jonathan opens the question, reads the evidence under each option and presses "Pick this" on "Keyboard row paste". The pick panel fills in the rest: the option joins the plan as a new part called "Keyboard row paste" (he may rename it and choose its place), and the pick rests on the note he ticks. He confirms. The change he makes is a new version that adds the part and holds the pick.

Every helper hears the pick at its next step. The helper building the keyboard row flow is told its option was picked, that it joins the plan as a part, and to carry on. The helper building the menu bar flow is told its option was set aside and that it must leave its files and its branch as they are and stop; in stop mode its tool calls are refused from then on. "Menu bar paste", its branch and its work are kept, never deleted. The question now reads "Picked: Keyboard row paste, joined the plan as Keyboard row paste in the change Jonathan made at 11:02. Rested on: Reader interview: pastes from the keyboard and never opens a menu. Set aside and kept: Menu bar paste."

Had nothing clear come back, Jonathan would have chosen "Nothing clear came back: our best call" instead of a note. The pick would then say it was the team's best call, and so would everything that shows it.

Merging the picked branch into the project is the team's own work; this build does not do it.

## The records

Three kinds and nine links are added to the team's kinds file (`kinds/team.toml`, `docs/kinds.md`); a kinds upgrade carries them to a copy made before them.

| Record | What it is |
| --- | --- |
| `Question` (`title`, `at`) | what the team has not decided yet |
| `Option` (`title`, `at`) | one answer the team might give |
| `Pick` (`at`, `rested`) | a person's pick; `rested` is `evidence` or `best call` |

The links, each written only by a person's confirmed change: `ASKS` (the version that asked, to the question), `ASKED_UNDER` (the question, to the part it is about; none when it is about the whole product), `OPTION_OF` (option to question), `OFFERS_OPTION` (the version that added the option, to the option), `PICKS` (the version that made the pick, to the pick), `PICK_OF` (pick to question), `PICKED` (pick to option), `BECAME` (pick to the part the option joined the plan as) and `RESTED_ON` (pick to a research note). In the code a confirmed change is a signed one, and the kinds file calls these links signed: no slip can grant writing them, so no helper can.

A helper writes only these, granted by its slip like any other helper link: `SERVES` from a Work to an Option (its task on that option) and `SUPPORTS`, `CONTRADICTS` and `CONCERNS` from a research note to an Option (evidence). The slip lines are `link Work SERVES Option` in `hooks.SLIP_LINES` and the three note links in `research.SLIP_LINES`.

There is no link for "set aside". An option is set aside when its question has a pick and it is not the option picked. That is read from the graph whenever it is asked, never written, so two laptops that pick and offer at the same time still end with the same graph.

The ids: `question-<copy>-<8 hex>` and `option-<copy>-<8 hex>`, named in the change; a pick's id is worked out, never chosen: `pick-<copy>-` and the first 16 hex of the sha256 of `"<version id>|<question id>"` (`questions.pick_item_id`).

## The four keys of a change

A question is asked, given options and picked only inside a confirmed change of mind (`docs/changes.md`, "Open questions"). Four optional keys carry them; each is present only when it holds something.

- `asks`: `"<question id>|<part id or nothing>|<title>"`. For "Which paste flow?" under "Laptop link", the entry names the new question, the part "Laptop link" (live under the new version) and the title. Every question asked has at least 2 options in the same change.
- `options`: `"<option id>|<question id>|<title>"`: "Keyboard row paste" and "Menu bar paste" of Jonathan's question. A question gets at most 12 options in one change.
- `picks`: `"<question id>|<option id>|<part id>|<rested>"`. The question and the option are already in the graph; the part is a new part the same change adds, the option joining the plan as it; `rested` is `evidence` or `best call`.
- `rested_on`: `"<question id>|<note id>"`, one for each note an `evidence` pick rests on (1 to 20); a `best call` pick has none.

Titles are 1 to 200 characters. A change without the keys is byte for byte what it was before questions.

Every check on arrival reads only the change and what its `seen` makes wait for, so two laptops that work at the same time agree. Two things are checked only when a change is drafted, never on arrival: offering an option to a question that already has a pick, and picking a question that already has a pick. A copy that receives two picks for one question keeps both; the read shows the newest by time (then id) as the decision and says how many picks the question has. A copy whose kinds have no Question refuses a change that carries the keys with one plain line, before anyone is asked to confirm.

## The commands

Run as `PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.questions <command>`. Each of `ask`, `offer` and `pick` writes an unsigned draft to `DIR/drafts/<version>.json`, prints the exact text and the draft's path, and confirms nothing; a person confirms the draft in the app. Each takes `--person NAME`, `--reason R` (required), `--sentence S` and `--idea ID`.

- `ask DIR --person jonathan --title "Which paste flow?" --option "Keyboard row paste" --option "Menu bar paste" [--under PART_ID] --reason R`: 2 to 12 options. The default sentence is "Open question: <title>".
- `offer DIR --person jonathan --question QUESTION_ID --option "Pop-up paste" --reason R`: one or more options for a question that has no pick.
- `pick DIR --person jonathan --question QUESTION_ID --option OPTION_ID (--rested-on NOTE_ID ... | --best-call) [--as TITLE] [--under PART_ID] --reason R`: exactly one of `--rested-on` and `--best-call`. The new part's title is the option's title unless `--as` says otherwise, and it goes under the question's part when that is a top-level part still in the plan, else at the top of the plan. The default sentence is "<option title>: picked for <question title>".
- `show DIR [--idea ID] [--json] [--show-query]`: read-only, takes no lock and works while `up` runs. It prints each question with its state, options, evidence, helpers and pick (plain lines, or the JSON that `GET /api/questions` answers), and with `--show-query` the Cypher of each read.
- `build` and `branches` are not built yet (see "What is not built yet").

`python -m gatekeeper.hooks claim --copy DIR --option OPTION_ID "task title"` is how a helper records its task on an option (beside `claim --choice`, `docs/hooks.md`); `note --supports|--contradicts|--concerns OPTION_ID` is how a note is linked to one (`docs/research.md`).

Every drafting command and route checks like `POST /api/drafts`, and refuses with one plain line when the switch is off, when the idea has no current version or has forked, and for the two drafting-only checks above.

## The page

With the switch on, the app shows questions in five places (`docs/app-screens.md`, `docs/question-screen.md`):

- **The question page**, `#/question/<id>`: the title, who asked it and when, the part it is about, the options side by side with their state ("Open", "Picked", "Set aside, kept"), their evidence (the stance and the note's title, each note a link to the Research screen), the helpers building each and their branch and folder. While the question is open each option has "Pick this", which opens the pick panel in the right column: the new part's title, where it goes, what the pick rests on (the notes, or "Nothing clear came back: our best call", exactly one of the two), the sentence and the reason, and "Confirm". Once picked the page says what was picked, what it rested on and what was set aside and kept, and for each helper whether it has heard the pick.
- **Asking**, `#/question/new`: the title, the part it is about (optional), two or more options, the sentence and the reason, and "Confirm". After the confirm the page opens the new question.
- **Product** shows a "Questions" list under "In it now" (open questions first, then settled ones) with "Ask a question" at its head, and a part with an open question shows "1 open question" beside its name.
- **A change's page** says in one line under its sentence that the change asked, offered or picked, with a link to the question.
- **The queue** (`GET /api/queue`) holds one item for each open question: "‘Which paste flow?’ waits for a pick: 2 options, 1 note". New evidence on an option asks again.
- **The Graph** draws each question near the part it is about, its options around it, each option's notes beside it, a picked option joined to the part it became and set-aside options dimmed (`docs/bloom.md`). It draws them from `GET /api/questions`, never from `GET /api/graph`: that route leaves out every Question, Option and Pick item and every link that touches one (a helper's task on an option and a note on an option included), whatever the switch says. The new part a pick made is an ordinary part there.

The data is `GET /api/questions` (`docs/page-data.md`); the drafts are `POST /api/questions/drafts` (`docs/app-writes.md`), confirmed by the person's own passkey or one-click confirm like every change. The words people see are "made a change", "confirm", "pick" and "set aside, kept".

## What a helper hears

Said only in `tell` and `stop` modes, only when the `questions` switch is on in the hook's own process, and only about questions that exist (`docs/hooks.md`, "Open questions"; code `src/gatekeeper/questionhooks.py`). Every title is quoted and cut to 40 characters; the only sentence that travels as a sentence is the one a person wrote. In the story:

- The version that asks: `This change asks a question that is not settled: "Which paste flow?" (question-x). Its options: "Keyboard row paste" (option-a), "Menu bar paste" (option-b).` and a line that gives the `claim --option` command with the copy and the session filled in.
- The version that picks: `This change settles the question "Which paste flow?": Jonathan picked "Keyboard row paste", which joins the plan as the part "Keyboard row paste" (choice-x). Set aside and kept: "Menu bar paste". The pick rests on: "Reader interview: pastes from the keyboard and never opens a menu".` For a best call it ends `The pick was the team's best call: nothing clear came back.` For a pick that rested on notes this laptop does not hold it ends `The pick rests on notes this laptop does not hold.` (decided by the pick's `rested` alone).
- The first sentence for the helper whose option was picked: `Your option "Keyboard row paste" was picked by Jonathan at 11:02. It joins the plan as the part "Keyboard row paste" (choice-x). Carry on.`
- The first sentence for the helper whose option was set aside: `Your option "Menu bar paste" was set aside by Jonathan at 11:02, who picked "Keyboard row paste". Leave your files and your branch as they are. Stop.`
- At session start, after the live parts: `Open questions, not settled (1): "Which paste flow?" (question-x) with options "Keyboard row paste" (option-a), "Menu bar paste" (option-b).` and the command line. A session whose current task serves an option is told so: `This session's current task is "Build row paste", serving the option "Keyboard row paste" of the question "Which paste flow?", which is not settled; its work stays on its own branch.`

**Stop mode.** The pre-tool hook refuses every tool call of a helper any of whose tasks serves a set-aside option, whatever task came after it; the reason starts with the set-aside sentence and holds Jonathan's sentence word for word. In `tell` mode the helper is told and never blocked. The helper whose option was picked, and every other helper, passes.

**`claim --option`** refuses, recording nothing, an id that is no option, an option that was set aside ("this option was set aside by Jonathan; no task was recorded") and an option that was picked (it says the part the option joined the plan as and the `claim --choice` command to use instead).

## When a helper says a change clashes

Jonathan picked "Keyboard row paste", and Emma's helper is building it. Later Jonathan makes another change: "Laptop users paste from the menu bar only." At its next step the helper hears the change. After the say-back command it is told one more thing: if the change clashes with its work, the same command with `--clash` and up to three `--option "a way the team could go"` marks it for a person to ask the team.

The helper's work assumes one paste flow for everyone, so it runs:

`python -m gatekeeper.hooks say-back --copy DIR --version V --session S --clash --option "Row for everyone" --option "Menu bar on the laptop, row on the phone" "A menu bar on the laptop means a second paste flow; mine assumes one"`

The line is recorded as every say-back line is, and in the same run the gatekeeper adds one `Raised` record (`options` and `at`), linked to that line (`RAISES`) and to the helper's task (`RAISED_ON`). A raise changes nothing in the plan and asks nobody anything. It needs the `questions` switch (`docs/hooks.md`, "Raising a clash").

Jonathan sees it on the Agents screen. The helper's row marks its line "Raised a clash", lists the two ways under it and has a button, "Ask the team". With the `questions` switch on, `GET /api/queue` holds an item, "<the helper's name> says a change clashes with its work" ("A helper says ..." when the raise has no name).

"Ask the team" opens the form for a new question with the helper's line above it and the two ways already filled in as options. The title is empty: Jonathan writes it ("Who pastes from the menu bar?"), may edit the ways and adds his reason. He confirms like any change. From then on it is an ordinary open question, asked by Jonathan, with the options building and the pick as above. Its page says where it came from: "Asked from Emma's helper's line: ..." with the helper's words. Asking the team is itself a new change, so the Agents screen, which draws the newest change, moves on to it as after any change. The raise's card leaves the queue, `GET /api/questions` shows the raise's `question`, and the question's page says "Asked from Emma's helper's line".

An AI never asks the question and never picks: a raise only marks, and the question is Jonathan's confirmed change. The raise is read from `GET /api/questions` (`raised`, each with `question` set once one was asked from it); the question carries `raised_from`. The link from the question to the raise, `ASKED_FROM`, is written only by the gatekeeper inside a person's change that asks a question, so no slip can grant it. A helper is not told that a question was asked from its line; the asking change is heard like any other.

## The switch

`questions` in `src/gatekeeper/app/switches.json` is `false`, and `RELATE_SWITCHES_ON=questions` turns it on for one run (tests, checks and stills use it and never edit the file). The one reader is `src/gatekeeper/switches.py`, which the page server's `GET /api/switches` and the hooks both use, each given the copy folder, so the names `up` wrote in that copy's `switches-on.json` count in all of them.

With the switch off, nothing a person can see or a helper can hear changes:

- the app draws no question element, makes no request for questions, and the addresses `#/question/<id>` and `#/question/new` open what any unknown address opens;
- `GET /api/queue` holds no question item;
- the hooks say nothing about questions and stop nobody new;
- `POST /api/questions/drafts` answers 409 for an ask, an offer and a pick and saves nothing, and `questions ask`, `offer` and `pick` refuse with one line: "questions are switched off on this laptop: switches.json".

Records still arrive and are checked whatever the switch says, because copies must agree, and the reads (`GET /api/questions`, with `switched_on` false, and `questions show`) still answer: they are data, not something a person sees. `tests/test_questions_switch_off.py` checks all of this on a copy that holds questions.

The one thing the switch cannot hide: `./start` offers the kinds upgrade and a newer helper slip whatever the switch says, because the kinds file and `hooks.SLIP_LINES` carry the new kinds and links (`docs/kinds.md`, `docs/start.md`).

## What is not built yet

- Starting a helper on each option from the page. `POST /api/questions/<id>/build` and the commands `build` and `branches` (`src/gatekeeper/questionbranches.py`) are a stub: the route answers 501 `not built yet`, the commands say so, `GET /api/questions` says `can_build` false, and the question page shows each option's `claim` line, the command a person gives a helper started by hand in its own folder on its own branch, in place of a build button. A later step makes one branch and one folder for each option and starts a helper in each.
- Merging the picked option's branch. The team does that itself (the overnight run and "Combine as you go" combine work).
- A description on a question or an option, and reopening a settled question: a new question is asked instead.
- A question in the saved example, or `./try`: none is in the example.

## Tests

`tests/test_question_statements.py` (the four keys, replay, sync, the kinds), `test_question_reads.py` (`GET /api/questions` and `show`), `test_question_drafts.py` (the drafts and the commands), `test_question_hooks.py` (what a helper hears), `test_question_seam.py` (the switch and the routes), `test_queue_questions.py`, `test_screen_question.py`, `test_screen_questions_plan.py`, `test_screen_questions_graph.py`, `test_helpers_questions.py` (the Agents screen counts an option helper as heard), `test_questions_switch_off.py`, and for the raised clash `test_raised_seam.py`, `test_raised_hooks.py`, `test_raised_reads.py`, `test_raised_asks.py`, `test_raised_fix.py` and `test_screen_raised.py`. `tools/questions-check/` runs the whole flow with stand-in helpers and takes the stills.

## Notes for agents (from CLAUDE.md)

- Open questions with options (`docs/questions.md`, switch `questions`): `src/gatekeeper/questions.py` (the four keys of a change, their checks, a pick's id, what one change writes; `python -m gatekeeper.questions`), `questionstate.py` (the read behind `GET /api/questions` and `questions show`), `questiondraft.py` (the drafts of `ask`, `offer` and `pick` and `POST /api/questions/drafts`), `questionhooks.py` (what a helper hears about questions and the `claim --option` check), `questionbranches.py` (a stub until a later step: the build route answers 501) and `switches.py` (the one reader of `switches.json` and `RELATE_SWITCHES_ON`); the question screen is `src/gatekeeper/app/screen-question.js` and `screen-question.css`, class prefix `qu-` (`docs/question-screen.md`); `tools/questions-check/` (`questions_check.py [--out DIR] [--browser PATH]`) checks the whole flow with stand-in helpers and takes stills. The test files: `tests/test_question_statements.py`, `test_question_reads.py`, `test_question_drafts.py`, `test_question_hooks.py`, `test_question_seam.py`, `test_queue_questions.py`, `test_screen_question.py`, `test_screen_questions_plan.py`, `test_screen_questions_graph.py`, `test_helpers_questions.py`, the raised clash's `test_raised_seam.py`, `test_raised_hooks.py`, `test_raised_reads.py`, `test_raised_asks.py`, `test_raised_fix.py` and `test_screen_raised.py`, and `test_questions_switch_off.py` (a copy that holds questions, the switch off: nothing a person can see changes).
- `python -m gatekeeper.questions ask DIR --person NAME --title T --option T --option T [--under PART] [--sentence S] --reason R`, `offer DIR --person NAME --question Q --option T ...`, `pick DIR --person NAME --question Q --option O [--as TITLE] [--under PART] (--rested-on NOTE ... | --best-call) [--sentence S] --reason R` and `show DIR [--idea ID] [--json] [--show-query]`: open questions (`docs/questions.md`). The first three write an unsigned draft to `DIR/drafts/` and print it (nothing signs at the command line) and refuse with one line while the `questions` switch is off; `show` is read-only, takes no lock and answers whatever the switch says. `python -m gatekeeper.hooks claim --copy DIR --option OPTION_ID "task title"` records a helper's task on an option beside `claim --choice`.

### The questions switch
`questions` in `src/gatekeeper/app/switches.json` is `false`; `RELATE_SWITCHES_ON=questions` turns it on for one run (tests, stills and checks use it and never edit the file). `src/gatekeeper/switches.py` is the one reader of every switch, `questions` and `built` included, each call given the copy folder, so the file, `RELATE_SWITCHES_ON` and the names `up` wrote in that copy's `switches-on.json` agree in the hooks, `up` and the page server. With it off the app draws no question element and asks for none, `GET /api/queue` has no question item, the hooks say nothing about questions, `POST /api/questions/drafts` answers 409 and the drafting commands refuse with one line; records still arrive and `GET /api/questions` (with `switched_on` false) and `questions show` still answer. `./start` offers the kinds upgrade and a newer helper slip that carry the new kinds whatever the switch says (`docs/questions.md`).
