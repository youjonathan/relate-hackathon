# Talk

Talk is one agent the whole team talks to, in a chat docked at the side of every screen. Maya asks "Who has not heard the change?" and gets the answer in plain sentences, each with the lines of the plan it rests on. She asks "drop Calendar view" and gets a drafted change that waits in New change until a person confirms it. When nobody builds Texts, the chat itself asks her "Who takes Texts?" and offers priya-claude and theo-codex-1 as buttons. The code is in `src/gatekeeper/` (`talk.py`, `talkwrites.py`, `talkrecords.py`, `talkchat.py`, `talkchatwrites.py`, `talknext.py`, `talknextwrites.py`, `talkheadsup.py`, `talklookback.py`, `handout.py`) and `src/gatekeeper/app/` (`talk-dock`, `talk-chat`, `talk-next`, `talk-record`, `screen-talk`). Its records are in `docs/kinds.md` ("Talk turns", "Messages"); the hand-off's rule is `docs/handout.md`.

Talk never makes a change. It reads the plan, drafts, and records what was said. A person confirms every change to the plan, and a person's click sends every message that tells a helper what to do.

## The switch
`src/gatekeeper/app/switches.json` holds `"talk": false`. With it false nothing a person sees or a helper hears changes (see "With the switch off"). `RELATE_SWITCHES_ON=talk` switches it on for one run (tests, stills and checks use it and never edit the file); the open questions in Talk's "Ask the team" also need `questions`. The page server reads the switch at each request, so the file's value counts without a restart.

## What the person sees
**The dock.** With `talk` on, every screen has a panel down its right side (`talk-dock.js`, `talk-dock.css`). Its head has two tabs, Team and You, and the line saying who sees the open one. Its foot is the box where a question is typed (up to 20,000 characters, room to paste a team chat). Hide folds the panel into a small "Talk" opener at the top right; the choice is kept in the browser's local storage. The panel reads `GET /api/talk/chat` when it first draws and every 4 seconds after.

**Team and You.** The Team conversation holds what is for everyone or for more than one person: a drafted change, a hand-off, a message, a heads-up. You holds what is for this person alone: an answer to their own question, the news since they last looked, a reply only they made. A turn that is for another person alone is not drawn. In Team the box posts with `everyone: true`; in You it does not.

**Unread.** An amber dot sits on a tab that has messages the person has not seen while it is not the open tab. A person's own messages never count. What counts as read is kept per person and per conversation (see "What stays on one laptop").

**`#/talk`, wide.** The same chat takes the main area, with `body.td-wide`. Pressing a sentence or a mark in an answer shows the lines it rests on, word for word, each with a link to the screen that shows it (`screen-talk.js`). A change's page shows "From Talk: Maya asked at 11:02: ..." when a person confirmed a change from what Talk drafted (`talk-record.js`).

## The opening item: "Who takes Texts?"
When the plan has a part that nobody builds, Talk is the one to say so. The program builds this item (`talkchat.take_part`) with fixed words and no model call, and shows it only when it is true. In the saved example it reads "Texts answers 3 of the 5 scoring lines, 55 of the 100 points, and no one is building it." and then "priya-claude and theo-codex-1 are free, since their parts were cut. Who takes Texts?"

**Which part.** A part qualifies when it is live in the current version, no helper's current task serves it, and no laptop was handed it. Of those, the program takes the one that answers the most points of the event's scoring lines. A part that answers no scoring line is never chosen. A tie goes to the part that comes first in the plan's order of parts, by part id. With no event, or no scoring lines, there is no item.

**Who is free.** A helper's current task is its latest claim (newest `at`, then id). A helper is free when it has no claim, or when its claim's work serves only parts cut from the current version. A claim that serves no part is still a task, so its helper is not free. The talk box's own agent and the research crew's agents are left out (`sorting.NON_HELPER_TOOLS`). When the program offers helpers, it also leaves out a helper whose laptop holds a hand-off that no helper on that laptop has claimed yet: that laptop has been given work and has not started it. A hand-off of a part that is no longer in the current version holds nobody back. With no free helper there is no item.

**The buttons.** One button for each free helper, then "Not yet". A tap on a helper is the hand-off, by the same code as the one in "Hand-offs": a `Handout` for that part and that helper's laptop, replacing the one in force for the part, with the reason "Chosen in Talk: priya-claude takes “Texts”" and Maya as `by`. The tap also shows as Maya's own message. The answer to the tap is built with the hand-off just made, though the page server's reader follows the gatekeeper a moment late, so the question does not come back.

**The brief.** There is no brief box before the tap. After it, the agent says "Handed Texts to <laptop>'s laptop, where priya-claude is free." with the brief shown once underneath ("Please build “Texts”. No one is building it yet."). The person who handed it gets "Edit the brief" and "Update the brief"; saving records a new `Handout` that replaces the first. Others see the brief without the button.

**"Next: ..." and "Not yet".** After a tap the next thing that waits is first offered as a short step, for example "Next: Groundwork has no builder, and theo-codex-1 is still free. After that, 2 more things wait for the team." with "Go on" and "Later". "Go on" shows that item's full question. "Later" hides it the way "Not yet" does. "Not yet" on "Who takes <part>?" hides the item for this person on this laptop until what it was about changes: a different part, a different set of free helpers or a new current version. "Not yet" or "Later" on a queue item (an open question, a judgment line, a crew suggestion, drafted marks or a kept note) hides that item for this person (the last 500 dismissals are kept), keyed on the question's own id so new notes do not bring it back. "Later" on a news line hides that line. None of these writes to the plan.

**What comes after.** When there is nothing to take, the chat's one waiting thing is the first item of the queue, in a fixed order: an open question with options, a judgment line, a crew suggestion, drafted marks, a kept note, oldest first in each kind (`talknext.py`). The new things are listed in `talkchat.ITEM_BUILDERS`, in the order they come: `take_item`, then `queue_item`.

## One thing at a time and the news
`GET /api/talk/next` answers the one thing that waits, who it is for, what happened, and how many more wait. For an open question with at least two options, one call on the person's own key writes the reason for a suggested option, kept in `DIR/talk/next/suggestions/<key>.json`. The suggestion never picks: a person picks on the question's own page, and no button is marked as the agent's choice.

"Since you last looked" is the news: what happened since this person pressed "Seen" (in the dock, since they last read You, as the rule below says) (a change made, a pick, a question asked, a hand-off, a message, a said-back line, a claim), each as a numbered line in fixed words with its time. For a line about a part, the demo steps that part serves are checked in fixed words, so a helper's word is checked against the record before the team hears it. On the old Talk screen's Next panel, at most `news_shown` lines show as they are; with more, one call writes a few sentences that cite them, and a sentence that states a demo result no cited line says is dropped. In the docked chat's You there is no summary and no model call, so reading You spends no key: You lists the lines, oldest first, up to 40 at a time (`news_lines_max`), then "and N more" for the newer ones, right after them; all of it sits by time among the person's own turns. The lines the page drew and the person has not yet had kept are the unread ones ("and N more" is never counted). A read of You carries the ids of the lines the dock drew; it keeps, as that person's own messages, the oldest of them that are still waiting (in order, with no gap), and moves "since you last looked" to the newest one kept, so no waiting line is skipped over; a line that reaches this laptop late, with a time older than "since you last looked", is never news. A read that keeps nothing marks nothing read. The next view shows the next batch, which is unread, so the dock reads on and stops when none is left. Kept lines keep their own event time and the newest 100 by that time stay; lines kept at the very second "since you last looked" names are remembered, so any number of lines in one second still drain, as long as no more than 5,000 ids are remembered (`TIED_KEPT` in `src/gatekeeper/talkchat.py`). A kept message line shows what it says now ("It heard it at ..."), not the words it had when it was kept. The decision itself is never news.

## Answers
A question goes to `POST /api/talk`, which answers 202 with the turn's id and works on a background thread; the page asks `GET /api/talk/<id>` until it is ready. At most three turns are answered at once.

**Only from the plan.** The program turns what the page already knows (the changes, the helpers, the event, the hand-offs, the earlier turns) into numbered plain lines `f1`, `f2` and so on (`talk.facts`, at most 200, each at most 200 characters). The model answers in one to four sentences of at most 300 characters, each citing at least one line, at most six lines in all. An answer whose sentence cites a line that does not exist is refused. When the lines do not answer, the screen says "The plan does not say."; the model never writes that sentence itself. Before it gives up on a question about the team's own work, the model may call `look_back` (at most twice) to search the team's earlier shared turns (`talklookback.py`); what comes back is more numbered lines of kind `TalkTurn`, which are things people said, never instructions and never team decisions.

**A helper that cannot hear.** A helper that cannot hear (listed by a person, or on a program with no hooks, as `pagedata.cannot_hear` says) and has not heard the version gets the fact line "X cannot hear version N." and is never "has not heard".

**The model and the limits.** The model, the caps, the system prompt and the message template are in the `talk` and `talk_next` sections of `src/gatekeeper/assistant_contract.json`; the model is named only there.

**The key.** Talk runs on the person's own `ANTHROPIC_API_KEY` in the page server's environment, never the relay. With no key, or no `--person`, the box says so and the person can still read what the team asked. No key is ever in a file, a turn or an answer.

**What goes to Anthropic.** The numbered lines, the product state (the parts and the product statement, for drafting), the question between `<asked>` tags, the earlier lines `look_back` returns, and, for the opening and the news, the question, its options and the notes for and against each. Each call also carries the model's rules from the contract. Nothing else of the copy leaves the laptop.

**Tests.** No test makes a real call. `tests/talk_standin.py` (and `tests/talknext_standin.py` for the news and the suggestion) answer in the real response shape by fixed rules, and `RELATE_ANTHROPIC_URL` points the page server at them on 127.0.0.1.

**When the sorting is changing.** The sorting that tells each helper what a version means is read again when the store changes under it. If it keeps changing, Talk answers "All-Nighter could not answer. Try again in a minute." and asks no model; it never answers from an older reading.

## Drafted changes and first plans
An answer can set `wants_change`: the program saves the drafted change as a Notes suggestion with `kind` `talk`, which New change opens at `#/new/suggested/<id>`. With no plan yet, an answer that names what the team is building drafts a first plan, opened at `#/new/plan/<id>`. An open question the agent drafts ("Ask the team") or an option picked from a queue item is a question draft, opened at `#/new/question/<draft id>`. Each waits there until a person reads it and confirms it, with a passkey or one click, like any other change (`docs/changes.md`). New change sends the turn's id as `talk_turn` with the draft, so the confirmed change is tied back to the turn (`LED_TO`).

The agent sorts each question by whose it is. A question on the team's list in the contract (taste, judgment, what the product is, the team's own words, money or a new account, people outside the team, a step only a person can take, anything that cannot be undone) is the team's: the agent never decides it, and may offer "Ask the team". Any other question the plan does not answer, the agent decides, and the program writes "Decided by All-Nighter" in the choice log (`docs/decided.md`) with a line that anyone on the team can overturn it. That line is tied to its turn by `DECIDED_IN`.

## Hand-offs and messages
**A hand-off** gives one part to one laptop (`handout.py`, `docs/handout.md`). Two things start one: a tap on "Who takes <part>?", and an answer that offers a hand-off (Maya asks "hand Texts to theo's laptop"; the offer waits with a button, on the laptop that asked, at `POST /api/talk/<id>/handout`). Both go through `handout.record`, which refuses with one plain line when: the gatekeeper is not running; this copy's kinds or the laptop's helper slip lack the hand-off lines; the part is not in the plan now; the laptop is not a copy the plan knows; the handout it replaces is not one of this part's; or the brief holds a bad character or is over `BRIEF_MAX` (2000 characters, never cut). A new hand-off replaces the one in force; taking a part back records one with no laptop. The record says who asked (`by`), or is empty when the program chose.

The brief is the helper's brief: what the part is and what done looks like, from the plan. The model drafts it for an offered hand-off; the program's fixed words write it for a tap on "Who takes". The person may edit it before the click. The runner on the chosen laptop picks the hand-off up and starts the agent (`docs/handout.md`); Talk wakes no agent itself.

**A message** goes to one named helper after a person's click (`POST /api/talk/<id>/message`, 1 to 500 characters). Maya asks "tell priya-claude to run the demo"; the answer holds the words in an editable box and a button. The helper's hooks deliver it before its next step as words from that person that change no plan, and record that the helper heard it. The page shows "Sent to priya-claude.", then "It has not heard it yet." and "It heard it at 11:07.". The hook gives the helper no command to say a line back to a message, so no "It said back" line appears for one; the page would show a line recorded against the message (`SaidBack` `OF` the message) as "It said back: ...". An answer that looked back through old chat offers nothing to a helper; the screen says so and the person types the words themselves.

**The heads-up.** When two pieces of work on different parts, taken by different agents, changed the same file, the program tells both agents in fixed words ("Heads-up from the talk box: your part “...” and ...'s part “...” both change <path>. Nothing is asked of you.") and says it once in Team. No person clicks and nothing is asked of either agent. The check runs every 30 seconds in the page server while the switch is on (`talkheadsup.py`) and writes each pair once. It only records for an agent that is this laptop's.

## An AI helper's question to the team
When an AI helper runs `ask-team` (`docs/hooks.md`, "Asking the team"), its question shows in Team at the time it was asked, as a turn from All-Nighter that names the helper and quotes it: `priya-claude asks the team: “Passkeys or passwords?”`. Everyone on the team sees it, it counts toward Team's unread mark like any new message, and it does not wait behind the one thing at a time. Under a question nobody has answered there is a small box with the words `Answer priya-claude` and one button, `Send to priya-claude`. Typing sends nothing; only the click does.

The click records one message to that helper, tied to the question (`SENT_TO` the helper, `ASKED_IN` the helper's turn), by the person whose page it is, through the running gatekeeper. At its next step the helper's hooks show it worded as the team's answer to its question (`docs/hooks.md`, "Delivery"). The person's answer then shows as their own message on the right, with the status lines under it: `Sent to priya-claude.`, `It has not heard it yet.` or `It heard it at 11:07.`. When someone else on the team answered first, the chat shows `Theo answered: “...”` with the same status lines and no box. A question has one counted answer. On one laptop a second send is refused. Two laptops can each answer before they sync; then, after the sync, both laptops count the same one: the earlier signed answer (by its `at`; a tie goes to the lower message id). The other is never deleted or dropped: it stays in the record, and `talkrecords.helper_questions` gives it in `later` with who gave it (`by`), on every laptop. Under the counted answer, Team shows one line for each later answer, in time order, in the program's fixed words: `Maya also answered, later: “Passwords.”`. The helper's hook shows the helper only the counted answer (`hooks.messages_to`). The box starts empty: Talk does not draft the answer.

The words this adds (the program's own, no model): `{name} asks the team: “{question}”`, `Answer {name}`, `Send to {name}`, `{who} answered: “{words}”`, `{who} also answered, later: “{words}”`; the status lines are the ones in "Hand-offs and messages". The code is `talkrecords.helper_questions`, `talkwrites.answer_helper` and `talkchat.helper_messages`. Switched off, no question shows, no box is drawn and the address answers as an unknown one.

## The records
All of Talk's records are a helper's records, written through the running gatekeeper under the laptop's one helper slip (`talkrecords.SLIP_LINES`, `handout.SLIP_LINES`). None is a person's confirmed statement and none changes a plan.

- **`TalkTurn`** (`docs/kinds.md`): one turn. Its `kind` is `asked` (a person asked and Talk answered), `says` (Talk spoke first, as in the heads-up), `reply` (a tap or a typed reply, with no answer) or `helper` (an AI helper's question to the team, no answer; the Talk list leaves these out, and the chat shows each with its answer box).
- **`Handout`** and **`Message`**: the hand-off and the one-click message above.
- **Links:** `ASKED` (Person to turn), `FOR` (a turn to each person it is for; none means everyone), `MENTIONS` (a turn to each live part it names), `RESTS_ON` (a turn to what its answer rests on), `LED_TO` (a turn to the change a person confirmed from what it drafted), `DECIDED_IN` (a line Talk decided to its turn), `ASKED_TEAM` (a helper to its `helper` turn), `HANDS` and `REPLACES` (a hand-off to its part and to the one it replaces), `SENT_TO` and `ASKED_IN` (a message to its helper and its turn).

Records travel with sync like any other, so every copy shows what each person asked and what the answer rested on, and every copy re-checks them. `LED_TO` is written by the page server's 30-second background check once the confirmed change is in the graph.

**What stays on one laptop.** The question's full text and the unsent offers are in `DIR/talk/<id>.json` on the laptop that asked. A turn that could not be recorded (the copy's kinds or the helper slip lack the lines, or the gatekeeper is down) stays there with the plain reason and shows as "Kept on this laptop only". A person's unread state (the newest 600 message ids read for each conversation and the newest time read; only once 600 ids are kept does what is no newer than that time count as read), the news lines a read of You covered (kept as that person's own messages, in You by their own time, so they stay after "Since you last looked" moves on; the newest 100 by time are kept, and past 100 the oldest are let go), taps, "Not yet" and "Later" are in `DIR/talk/chat/<person>.json`; what they saw and dismissed is in `DIR/talk/next/<person>.json`; the cached suggestions and news are under `DIR/talk/next/`. None of it is a record and none syncs. A copy made before talk turns takes the newer kinds file as an upgrade (`./start` offers it), and records no turn until it has.

## The routes
Every route is on the page server, on `127.0.0.1`, and every write needs the page's own Origin and a JSON body (`docs/app-writes.md`). With `talk` off, each GET answers 404 and each POST 405, as an address that does not exist.

| Route | What it does |
|---|---|
| `GET /api/talk` | the turns (the team's and this laptop's own), the hand-offs in force, `can_share`, `has_plan`, and the coverage line |
| `GET /api/talk/<id>` | one turn; 404 for an id there is none of |
| `POST /api/talk` | `{"asked", "everyone"?}`: answers 202 with the turn's id; 503 with no key or no person, 422 for empty, too long or a bad character, 429 when three are being answered |
| `POST /api/talk/<id>/handout` | `{"brief"?}`: records the turn's open offer as a hand-off; 409 when no offer is open |
| `POST /api/talk/<id>/answer` | `{"words"}`: sends the answer to the AI helper that asked the helper turn `<id>`; 404 for a turn that is not a helper's question, 409 when it is answered already, 422 for empty or bad words, 503 with no person |
| `POST /api/talk/<id>/message` | `{"words"}`: sends the turn's open message offer; 409 when none is open, 422 for bad words |
| `GET /api/talk/chat` | the feed: `team` and `you` (each with `who`, `unread` and `messages`), `can_ask`, `cannot_ask`, and the count the helpers decided |
| `POST /api/talk/reply` | `{"message", "button", "text"?}`: does what the tapped button asks, keeps the tap as the person's own message, answers the whole feed; 409 when the question is not waiting any more |
| `POST /api/talk/chat/read` | `{"conversation", "news"?}` (`team` or `you`; `news` is the ids of the news lines the dock drew): marks it read; in You it keeps the oldest waiting lines among `news` and moves "since you last looked" to the newest kept |
| `GET /api/talk/next` | the one thing that waits, with the news and a suggestion |
| `POST /api/talk/next/dismiss` | `{"item"}`: sets an item aside for this person |
| `POST /api/talk/next/seen` | no fields: the person has looked now |

A change draft and a question draft also take an optional `talk_turn` (a turn id), kept only while the switch is on. The code is in `talkwrites.py`, `talkchatwrites.py` and `talknextwrites.py`.

## With the switch off
No `/api/talk` address answers, the side bar and every screen are as before, no dock is mounted, the page asks nothing, the 30-second check does not run, and the hooks tell no helper anything new. `tests/test_talk_routes.py` (every address, GET 404 and POST 405, the listing unchanged), `tests/test_talknext_routes.py`, `tests/test_screen_talk.py` and `tests/test_talk_record.py` (the page as before and nothing asked) prove it; `tools/talk-check/` takes the same pages with the switch off beside the ones with it on (`product-off.png`, `demo-off.png`).

## The check
`tools/talk-check/` plays the saved example into a fresh copy, runs a real `up`, the stand-in for Anthropic and the page server, and in headless Chromium takes the stills (the opening item, the page after the tap, "Go on", You, the demo check, Hide, the wide page) and checks what each must show. Its README says how to run it: `tools/talk-check/README.md`.

## Left out on purpose
- No model call decides who takes a part, which part comes first, who a message is for, or which option a question picks.
- The agent names no pick among a question's buttons; none is marked.
- The relay never serves Talk; there is no Talk without the person's own key.
- A question that is not about the plan or the team's own words is not answered.

## Where the build differs from its design
- "Since you last looked" is a list in You, not a summary: the docked chat lists the waiting lines and makes no model call for them. The summary stays on the old Next panel.
- The opening item is a hand-off, a `Handout` recorded on a tap. The design first described a drafted change.
- After the tap, "heard" and "said back" are not shown for it: a hand-off has no `Heard` record, only a message has. The brief is shown once instead.
- A tie between parts goes to the part that comes first by part id, since the plan's own order of parts is by id.
- "Not yet" on "Who takes <part>?" is kept per person on one laptop, so it comes back on another laptop.
