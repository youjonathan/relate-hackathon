# The review of a part

The review of a part is where a person sees what one All-Nighter agent promised for its part of the plan, whether each promise is checked and passing, what it changed, and, when they want it, the code. It has two levels: a closed summary anyone can read, and an opened view with the promises' test names beside the files and their lines. The agent is one of the All-Nighter engine's helpers (`docs/overnight.md`); the Agents screen (`docs/agents-screen.md`) starts, watches and merges them.

The code is `src/gatekeeper/app/screen-review.js` and `screen-review.css` (every class starts `rv-`) and, on the server, `_diff` in `src/gatekeeper/agentroutes.py`, which builds the `review` data below. The screen writes only through `POST /api/agents/<run>/<n>/merge`. Every text from the server goes into the page as text, never as markup.

## Routes
- `#/review/<run>/<n>`: the closed view. `<run>` is the run's id and `<n>` the agent's number (the agent's key is `<run>/<n>`). The Agents card's "Review changes" goes here (`App.reviewHref(run, n)` returns this address, for any screen that lists agents; the Agents screen's definition carries it as `reviewPath(a)`).
- `#/review/<run>/<n>/code`: the opened view. "See the code changes" opens it and "Back to the summary" goes back to the closed one; both are ordinary steps, so the browser's Back does the same.
- `#/agents/<run>/<n>`, the old address, is replaced by `#/review/<run>/<n>` (replaced, not pushed).
- Behind the switch `overnight`, exactly like Agents: with it off, both addresses open what any unknown address opens and the screen never asks `/api/agents`.

The screen reads `GET /api/agents` every 2 seconds (the agent with key `<run>/<n>` gives its program, state, `can_merge` and merge state) and `GET /api/agents/<run>/<n>/diff` once on entering and again when that agent's state or its merge changes (the merge's `state`, `merged`, `tests_passed`, `reason` or `at`: the merge decides whether the tests passed, and it does not change `state`). Going from the closed view to the opened one (or back) does not ask again.

## The top bar and the side bar
The crumbs are "<root> / <agent name> / <part title>". The root is "Agents" (`#/helpers`) always when the switch `orchestrator_decides` is on, and by default (also what a page opened straight at the address gets); it is "Agents" (`#/agents`) only when the person came from the Agents screen and that switch is off. Nothing on the screen links to `#/agents` while the switch is on. The root's side bar row is lit. The agent name is `review.name`, else the agent's program name ("Claude Code"). The Talk opener is the frame's own. In the opened view the Merge button sits in the top bar (28 px high); in the closed view it is top right of the head.

## The closed view
- The part's title, large, then one sentence with the agent's name and what happened in bold, then the promise sentence (below), then the agent: its letter in a round mark and "<name>, <Program> on <laptop>’s laptop" (no laptop: "<name>, <Program>"; no session name, `review.name` null: only "<Program> on <laptop>’s laptop", or "<Program>", never the program twice).
- The Merge button, top right of the head, where `can_merge`. Its label is "Merge into main" when the diff's `against` is `main`, else "Merge into tonight’s work" (the All-Nighter merges into the run's branch, never main). It is off with the reason beside it, "Merging…" while it runs, the pill "Merged" when done, and a refusal's reason (with the button on again); all as on the Agents card, and the same reasons (`docs/agents-screen.md`, "Merge"). In the closed view a refusal's reason is shown without paths: it is cut at "(see …)" or at the first path-like token (a slash, a backtick, or a file name with an extension) and its trailing punctuation is tidied ("The tests failed (see /…/tests.txt)" reads "The tests failed."); the opened view's bar shows the reason whole.
- One row per promise: the promise as written, and a pill on the right (below). No proof text, no test name and no file path.
- "What it changed" and the `review.changed` sentences, when there are any. Not while the helper is working and the diff has no files (nothing true to say yet), and not when `review.merged_elsewhere` is true.
- The foot: the button "See the code changes ›" (in the accent colour, with a hover fill and a keyboard focus ring; it keeps its dark words when the sky marks it as near the moon) and "N files, nothing else touched." (N is the number of files the diff names; "1 file, ..."; "No file was changed." when none, "No file has changed yet." while the agent is working; when `review.merged_elsewhere` is true, "It was merged already, so its changes are not shown here." in place of the count).
- The closed view never shows "Tested by", "Hide code", a test name, a file path, a branch name or any git header text. Before the diff arrives it shows the part and agent lines and "Reading the changes…"; when the diff cannot be read, "The changes could not be read just now." (or "No agent with this number here." when the agents answer has no such agent either).

### The head sentence
From the promises' states only; number words one to twelve (digits beyond). The states present are listed in this order: checked and passing; reported done but not tested yet; failing the tests; not done; not reported; not checked yet.
- Finished: "<name> finished <part>." then
  - all passing: "It promised three things, and all three are checked and passing." ("one thing, and it is ..."; two: "both are")
  - any other single state: "It promised three things: all three are not done." (one: "It promised one thing: it is not done.")
  - mixed: "It promised three things: two are checked and passing, one is not done."
- Working (the helper has not ended): "<name> is working on <part>." then "It promised three things; they are checked when it ends." (one: "it is checked when it ends").
- Ended but not finished: "<name> stopped on <part>: <the agent's state text, first letter lower>." then the promise sentence.
- No promises: "Its part had no promises written down, so nothing was checked against them." (while working: "... has no promises written down, so nothing is checked against them.").
- `<name>` is `review.name`, else the agent's program name.

### The pills
| state | pill |
| --- | --- |
| `passing` | green dot, "Checked and passing" |
| `reported` | amber dot, "Reported done, not tested yet" |
| `tests-failed` | red dot, "Failing the tests" |
| `not-done` | red dot, "Not done" |
| `not-reported` | amber dot, "Not reported" |
| `not-checked` | grey ring, "Not checked yet" |

"Checked and passing" is shown only for the state `passing`; an unknown state reads as `not-checked`.

## The opened view
- Left: "‹ Back to the summary", the part's title, a label ("Promised, all checked and passing" when every promise passes, else "Promised: two of three checked and passing", "none of two" when none do; for one promise that does not pass, "Promised: one thing"), then each promise: its text and, under it, its `test` in a monospace face, or, when it has none, its state in words (the pill's words) in that place. Then "Built by", the agent's mark, "<name>" and "<Program> on <laptop>’s laptop".
- Right: a files bar ("3 files +45 −1", then "<branch> against <against>" in monospace), then one block per file: the directory dimmed and the file name, a "new" tag for a new file, +/− counts, and the code lines with one line number (the old number for a removed line, the new one for the others) and quiet tints for added and removed lines. A hunk shows as a quiet gap row (`⋯` and the function context after the second `@@`, when there is one). `diff --git`, `index`, `---`, `+++`, mode, similarity and rename lines are never shown. A file name git quotes (`diff --git "a/caf\303\251.js" "b/caf\303\251.js"`, `rename to "…"`) is read with its escapes undone (octal bytes as UTF-8), so it matches the name in `files`; a renamed file shows under its new name. Blocks follow the order of the diff answer's `files`; a file it names but the (cut) text lacks shows its header alone.
- A helper merged by something else (`review.merged_elsewhere`): in place of the files, "It was merged already, so its changes are not shown here."
- "The diff is cut here." when the diff answer says `cut` (over 200,000 bytes).
- While the agent is working and the diff has no files: "Its changes show here once it ends: the run saves its work when the agent stops."; ended with no files: "No file has changed yet."; before the diff: "Reading the changes…"; when it cannot be read: "The changes could not be read just now.".

## The data: `review` in `GET /api/agents/<run>/<n>/diff`
The route keeps every key it had (`ok`, `key`, `branch`, `against`, `part`, `files`, `diff`, `cut`) and gains `review`, built by the server (read-only git, `--no-optional-locks`; every text passes through the same hiding as the rest of the route: a token becomes "[token]", private key text "[key]"):
```
"review": {
  "name": "emma-claude-2" | null,      // the agent's session name as the Agents screen shows it; null when not found
  "laptop": "emma" | null,
  "ended": true|false,                  // the helper's record has ended_at / an end_reason
  "finished": true|false,               // end_reason == "finished"
  "promises_from": "accepted" | null,   // "accepted" when there is a promise list; null when the part had none
  "promises": [ {"k": 1, "text": "<the done-when item as written>",
                 "state": "passing" | "reported" | "tests-failed" | "not-done" | "not-reported" | "not-checked",
                 "test": "test_pinnedCopyStaysAtTop" | null,
                 "proof": "<the helper's proof or what is missing, as written; may be empty>"} ],
  "tests": {"ran": true|false, "passed": true|false|null},   // a merge line refused because the test command changed git's state is not trusted: ran false, passed null
  "merged_elsewhere": true|false,       // the merge line says "It is already merged" and holds no commit: the diff is empty and says nothing of it; then `changed` is []
  "files_new": 2, "files_changed": 1,
  "changed": ["Pinned copies are kept when old ones are cleared.", ...]   // up to 5 plain sentences
}
```
- `files` (kept as it was) is read from `git diff --numstat -z`, so a path is never quoted or written as `dir/{old => new}.js`; a renamed file's `path` is its new path.
- The list: the helper record's `done_when.items` verdict, else `given_done_when`, else the plan part's accepted done-when list. A draft list is never promises (`promises: []`, `promises_from: null`).
- State: helper not ended gives `not-checked`; verdict passed false `not-done`; passed null (or ended with no verdict) `not-reported`; passed true with `tests.passed` true `passing`, with false `tests-failed`, with tests not run `reported`. Never a "passing" without a real passing check.
- `test`: the first identifier in the proof matching `\b[Tt]est(?:_\w+|[A-Z]\w*)` (`test_name`, `testName`, `TestName`; not "tests" or "testing") of at least 5 letters that also appears on an added line of this helper's diff text; otherwise null.
- `changed`: the subject lines of commits on the helper's branch that are not in the run's branch, oldest first, without the run's own commits and without any subject holding a path-like or code-like token; each with a capital first letter and a final period; then a count sentence ("Made 2 new files and changed 1 other.", "Changed 3 files.", "Made 1 new file."); then, when every promise has a `test`, "Added three checks, one for each promise." (number words one to twelve, digits beyond; one promise: "Added a check for the promise."). A helper still working with no files yet, or merged by something else, has none (`[]`).
- The screen reads only these fields; it never makes a state of its own. Without a `review` (an older server) the closed view shows the agent's name and part, no promise sentence, no promise rows and no "What it changed", and the foot.

## Tests and words
`tests/test_screen_review.py` runs the screen in node (`tests/js/app_harness.cjs`) against made-up answers full of paths, test names and git text, and checks the closed view shows none of them. The screen's words are stand-ins (marked in the code with `// stand-in words (review of a part)`), as are the server's count and check sentences.

## Notes for agents (from CLAUDE.md)

- `/opt/miniconda3/bin/python tools/review-check/check.py`: the review of a part check (`tools/review-check/`, `docs/review-screen.md`; headless, never port 8770).
