# What the example shows

All times here are UTC (Jonathan signs at 11:02). The app shows times in the browser's own time zone, so 11:02 UTC shows as 03:02 in California.

The saved example that `./try` plays, and what it prints. The README has the short version; this is the walk-through.

## What happens in the example

Jonathan first signed "An app saves everything you copy, so you can paste it again later." Then he signs version 2: "You paste earlier copies from the keyboard, not from an app." The team changed plan because iOS doesn't let an app read the clipboard in the background, so the app missed most copies; people paste from the keyboard. Jonathan's line for the change as a whole is "Nobody opens a clipboard app in the middle of typing." Version 2 drops Background saver, Copy alerts (which sits under Background saver) and Account sign-in, and adds Keyboard row. The product is "Clipboard". Version 1's product statement is "A phone app for iPhone users who miss clipboard history. It saves everything you copy so you can find it again on any of your devices." and version 2's is "A phone app for iPhone users who miss clipboard history. What you copied today is one tap away while you type, on your phone and your laptop." `./try` sorts the five helpers (jonathan-opencode is an OpenCode helper that Jonathan lists himself, at 11:00, because OpenCode has no hooks: it cannot hear, so it is warned but never "not heard"; `docs/listed-helpers.md`):

- **Stop (2 of 5):** emma-claude, working on "Copy alerts", and matthew-codex-1, working on "Account sign-in" (its work: "Account sign-in" and "Sign-in button"). Their tasks no longer exist in version 2.
- **Warned (2 of 5):** jonathan-opencode, because "Laptop link" needs "Account sign-in", which is dropped; and emma-claude-2, because its "Pins" work changed `clipboard.py`, a file that the dropped "Copy alerts" and "Account sign-in" work also changed.
- **Carries on (1 of 5):** matthew-codex-2, working on "History", which version 2 keeps.
- **Has not heard (0 of 5):** every helper that can hear has heard version 2 by the end of the example.
- **Cannot hear (1 of 5):** jonathan-opencode. Its program has no hooks, so `./try` prints it in its own CANNOT HEAR section ("jonathan-opencode: All-Nighter has no hooks for OpenCode, so it cannot hear.") and the NOT HEARD section leaves it out; the coverage line reads "4 of 5 have heard version 2; 1 cannot hear". It has no session, no step and no Heard: Jonathan signs one listing for it (Agent, its task "Laptop link" under the part Laptop link, and the link `LISTED_BY` to Jonathan). The screens show it as "Listed by Jonathan" and "Cannot hear". At 11:05 the agents lead reads "3 of 5 agents have heard it. 1 has not heard yet. 1 cannot hear: All-Nighter has no hooks for OpenCode."; after matthew-codex-1 hears at 11:08 it reads "4 of 5 agents have heard it. 1 cannot hear: All-Nighter has no hooks for OpenCode."
- **Heard late (1 of 5):** matthew-codex-1 heard version 2 at 11:08:00, six minutes after Jonathan signed it at 11:02:00; the other three that can hear heard seven seconds after. A hearing 30 seconds or more after the signing counts as late.
- **Built before it heard (1 piece of work):** at 11:04:00, after Jonathan signed version 2 and four minutes before matthew-codex-1 hears it, matthew-codex-1 takes a second piece of work, "Sign-in button" (work-matthew-signinbutton), and changes `account.py`, an Account sign-in file. `python -m gatekeeper labels` on a played copy labels it "built before it heard": its copy had read version 2 but had no Heard record for that helper yet. The other pieces keep their labels (`docs/labels.md`). The piece of work is written by the example's script, like the helper.

- **Said back (2 of 5):** two of the helpers that heard version 2 each record one line in their own words saying what it means for their task. emma-claude (11:02:19): "Copy alerts went with Background saver, so my task is gone; I am stopping and leaving its files as they are." emma-claude-2 (11:02:24): "Pins stay, but Account sign-in is gone; I am taking the account check out of clipboard.py and keeping pins on the laptop." The two Claude Code helpers on Emma's laptop say back; the example gives the Codex and OpenCode helpers no line. A Codex helper can say back too, as its hook runs the command; an OpenCode helper cannot (`docs/limits.md`). A helper that heard and said nothing is not listed.

The two lines are written by the example's script (`demo/sessions/make_example.py`), not by a real helper. They are recorded through Emma's gatekeeper like every other record in the example.

The example also logs four AI decisions, the lines of the "AI decided" feed (`docs/decided.md`). Each is written through its helper's laptop as a `Decided` item, the `DECIDED` link from the helper and an `ABOUT` link to the helper's current task, by the example's script, not by a real helper; none is jonathan-opencode's, because a listed helper has no hooks. Each shows what the helper chose, why, and what it chose over:

- **11:05:00** matthew-codex-2, on History, chose "Copies clear after 8 hours unless pinned", because "The Mac's own clipboard history kept copies for up to 8 hours", over "Keeping every copy forever".
- **11:10:00** emma-claude-2, on Pins, chose "Pinned copies never clear", because "A pin means the person wants it kept", over "Clearing pins after 8 hours with the rest".
- **11:11:00** emma-claude-2, on Pins, left out "Images; only text and links are saved", because "Images made the keyboard row slow to open", over "Saving every kind of copy".
- **11:12:00** matthew-codex-2, on History, chose "One-time codes are never saved", because "A code is useless after a minute and risky to keep", over "Saving codes like any other copy".

For each answer the report prints the path the change travels, from the version to the helper, and the Cypher query that found it. Stop, warned, carry on, not heard, heard late and said back overlap (one helper can be in two of them), so the counts add to more than 5; each count is "of 5 helpers".

The example's records are saved and scripted: they are real signed records played through the real gatekeeper, but the helpers are not live AI sessions, and Jonathan's passkey is a software key made for the example. The times in it are scripted.

## The demo check in the example

After version 2 the example goes on, and every earlier record stays as it was. All times are UTC.

- **11:20:00** Jonathan signs four demo steps for Clipboard, with the deadline 2026-11-28T17:00:00Z, using his software passkey (the same way he signs a version): 1. "Someone copies a link and pastes it into a message from the row above the keyboard." (Keyboard row, History); 2. "Someone pins an address and finds it at the top of the list the next morning." (Pins); 3. "Something copied on the laptop shows up on the phone within five seconds." (Laptop link); 4. "Build and start the app on a fresh laptop with the setup steps." (Groundwork).
- **11:22:30** and **11:24:10** he runs steps 1 and 2 and signs "it worked" for each.
- **11:26:00** emma-claude-2 takes a new task, "Pin search", under Pins and touches `search.py` for the first time, through Emma's helper slip (no new kind of record, so no slip line was added).

`./try` reads the demo at the example's own clock, 11:30:00 (so the deadline line is the same on every run), and prints it after SAID BACK and the coverage line, as the DEMO section. Its deadline line is the event's (see "The event in the example" below): `Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left.` The demo's own deadline, 2026-11-28T17:00:00Z, is read only when no event is signed. The four steps come out in the four states: step 3 is **broken by a cut** (Laptop link needs Account sign-in, which Jonathan's version 2 cut at 11:02:00); step 1 **worked** (nothing under it changed since the run); step 2 **broken (test failed)** (new work and a file touched for the first time since its run are listed as changes since the run, and Emma's 11:27 test of it failed); step 4 **never run** (Jonathan never signed it, though its test passed). The section also prints the queries that read the steps and the runs, and says how many other graph reads were made. `./try whatif` has no DEMO section.

The example also holds five test results, the demo tests' `TestRun` records (`docs/demo-tests.md`), each OF a step and written through the helper identity of the laptop that ran it: at **11:21:00 to 11:21:40** Jonathan's laptop runs all four tests on one made-up commit (clean checkout): step 1 passed (3 s), step 2 passed (2 s), step 3 **failed** (exit 1: the laptop link still imports the Account sign-in that version 2 cut, `ImportError: cannot import name 'current_account' from 'account'`, which is why step 3 is broken by the cut) and step 4 passed (40 s). At **11:27:00**, after the pin search work, Emma's laptop runs step 2 again on a second made-up commit and it **failed** (exit 1, `KeyError: 'copied_at' (search.py, line 18)`), though Jonathan signed at 11:24:10 that step 2 worked: the demo is not ready. The switch `demo_tests` ships on, so `./try`'s DEMO section reads them: under each step it prints the newest result as a line ("Test failed at 11:27 on commit 42b42d0 on emma's laptop (exit 1).", "Test passed at 11:21 on commit 5294ecc on jonathan's laptop."), then "4 of 4 steps have a test result: 2 passed, 2 failed, 0 timed out." and what a test cannot see, and the header counts "1 broken (test failed)". With the switch off it prints none of that. With `--pace` the saved example's ten TestRun records (an add and a link for each of the five) are played and counted among the records played, ahead of the same report. They are scripted, like the rest of the story: no test ran for them. The project's code is real and is in this repo at `templates/clipboard/`, where all four demo tests pass; the story's tests file, `demo/example-tests/demo-tests/tests.toml`, is its copy of that project's `demo-tests/tests.toml`.

The steps, the runs and the new task are written by the example's script (`demo/sessions/make_example.py`), not by a person or by a hook; Jonathan's passkey is a software key made for the example, so nobody really ran a step. One consequence for the sections above: emma-claude-2 now has two pieces of work, so its WARNING line reads `(work: "Pins", "Pin search")`.

`tools/screen-stills/stills.py` takes two more stills from a play of every record: `demo.png` (the Demo section of Event at the end of the example) and `newchange-breaks.png` (New change's review of a drafted cut of Pins, showing "This cut breaks"; nothing is signed).

## The event in the example

Jonathan signs the event first, before version 1, and his marks come after the parts exist. All times are UTC.

- **10:58:00** Jonathan signs the event with his software passkey: "Relate by Neo4j Hackathon", deadline words `Dec 11, 2026 @ 6:00pm PST` (2026-12-12T02:00:00Z). Its two sources are the contest's rules page (https://relate.devpost.com/rules) and overview page (https://relate.devpost.com/), saved in `demo/event/` as read on 2026-11-27, with their sha256. Its five scoring lines are the rules page's section 5, each as the whole sentence on the page: Relate and connected context (30), Functionality and completeness (25), Usefulness (20), Documentation and reproducibility (15), Creativity (10). Its eleven required items are the rules page's list under "A complete submission includes:" (5) and the overview page's submission checklist (6). The script takes each string from its page and checks it with `eventtext.found`; nothing is retyped.
- **11:28:00** Jonathan signs his marks: Keyboard row and Pins answer Functionality and completeness; Groundwork answers Documentation and reproducibility; History (where copies, devices and pins are kept as linked items) answers Relate and connected context; Keyboard row answers Usefulness, beside Account sign-in, which version 2 cut at 11:02 and which is shown as not counting; Keyboard row answers Creativity. Every scoring line has a live part under it. Step 1 ("Someone copies a link and pastes it into a message from the row above the keyboard", worked) shows the demo item of each page; step 4 (never run) shows the setup-instructions item; the other eight items show nothing.

Jonathan's signed event also carries the tags of its five scoring lines (`line_kinds`, `docs/judgment.md`): Functionality and completeness and Documentation and reproducibility are `checkable` (facts a helper can verify with proof), Usefulness and Creativity are `judgment` (taste: the person decides), and Relate and connected context is `mixed` (a helper lists the facts, the person judges). The tags are part of what he signs at 10:58:00, so they are as old as the event; the rest of the event is as it was.

`./try` prints the EVENT section right after DEMO: the event's name and where its rules came from, each scoring line with what answers it, each required item with the steps that show it, and the two queries that read them (`docs/event-check.md`). `./try whatif` has none. The marks are written by the example's script, not judged by anything: they say what Jonathan thinks. (The made-up team's clipboard app does not really use Relate; the mark on Relate and connected context is Jonathan's.)

## The Notes edits in the example

Two `NotesEdit` records (`docs/notes.md`) are on Jonathan's laptop, written by the example's script as the talk box would write them: through Jonathan's helper, with the talk box's Agent (`agent-jonathan-talkbox`, added at 10:58:20), the link `WROTE_NOTES` and no `NOTES_FROM`, since the example has no talk turn. Both are `by` jonathan.

- **10:58:30**, from "a pasted chat, 6 lines": who it is for, "People who copy several things on an iPhone and paste them later, in another app."; not decided yet, "Whether images are saved at all."; the assistant's line, "Started Notes from Jonathan's paste: who it is for and one open question."
- **11:03:00**, from "a pasted chat, 9 lines": who it is for, the first line and "People who type fast and will not stop to open an app to find a copy."; not decided yet, "How long a copy is kept without a pin: the helpers chose 8 hours; the team has not.", "Whether images are saved at all." and "Whether one-time codes are kept out on purpose, or only by the helper's choice."; the line, "Added who it is for from the team's chat, and two open questions about what is kept."

The open questions are the made-up team's own: the 8 hours, the images and the one-time codes are the choices the helpers log at 11:05 to 11:12 (see "AI decided" above). Each edit holds the whole of both sections after it. A viewer with no seen mark sees the 11:03 edit's new lines (the second who-line and the first and third open questions) as added, with a plus and a tint; the line "Whether images are saved at all." is from the first edit and is not marked. The words are the made-up team's content, written by the script, not by a model. The judges' page answers `GET /api/notes` from the same two records (`docs/web-page.md`).

## The research notes in the example

Between the event and 11:30 the example's helpers, Jonathan and a crew run save 30 research notes before 11:30 (two of them, at 11:19:30 and 11:19:40, for the follow-up report below) (`docs/research.md`): five from real sources the made-up team read, six real about the contest, twelve real about this repository's own entry and five found by the crew run below (two from real sources, three made up). Each is recorded the way the `note` command records one: a `ResearchNote` item, the `NOTED` link from the helper (or from Jonathan, a Person), and a link for each scoring line, part or signed change it supports, contradicts or is about. The times are scripted, and the example's script writes every note; no real helper or crew did, and the helpers' slips carry the note lines (`research.SLIP_LINES`). `./try` prints them in its RESEARCH section after EVENT (`./try whatif` has none).

**Five notes from real sources** go with the made-up team, in the same way as its parts and helpers. Each has the real source's own address, checked on 9 December 2026, and its page in `demo/research/` holds the example team's own short summary of that source, never a copy of the page (its README says so). Each note's fingerprint is that file's:

- 11:01:10, matthew-codex-2: "iPhone apps can't read the clipboard in the background" (Paste's guide, https://pasteapp.io/blog/iphone-clipboard-history) contradicts the part Background saver. Version 2's signed statement cites it (`based_on`), so version 2's change page shows "Based on".
- 11:01:20, matthew-codex-1: "The Mac already keeps a clipboard history" (MacRumors, 4 Nov 2025, https://www.macrumors.com/2025/11/04/more-spotlight-clipboard-settings-macos-26-1/) supports the part History.
- 11:01:30, emma-claude-2: "iOS 27 beta: a paste button above the keyboard" (iPhone in Canada, 9 Jun 2026), read once. Keyboard row does not exist before 11:02:00, so the note concerns the Creativity scoring line. At 11:15:00 emma-claude-2 reads again: "iOS 27 shipped the paste shortcut: still one copy, no history" (9to5Mac, 22 Sep 2026, with Paste's note that the button holds one item) concerns the part Keyboard row and replaces the first note, so the first carries the "source replaced" flag.
- 11:12:00, matthew-codex-2: "Apple's keyboard guide: Full Access means keystrokes reach the developer" (Apple's developer page, read 9 Dec 2026) contradicts the part Keyboard row.

**Six real notes** are research about the contest itself, with the real sources, each a summary in the notes' own words of what its source says. They are saved between 11:09:00 and 11:10:40. Their `read` dates are the real dates the sources were read, which are not the example's own day (28 November). Each links only to the example event's scoring lines it is about, and none to a Clipboard part, version or idea.

| Note | Source | Read | Linked to |
|---|---|---|---|
| Gallery check, 4 Dec: 194 entries, 42 new since 2 Dec | the contest's project gallery, https://relate.devpost.com/project-gallery | 2026-12-04 | concerns Creativity |
| The organizers' idea list: about 200 ideas in 17 groups | https://github.com/jexp/relate-ideas | 2026-11-16 | concerns Creativity |
| Which organizer ideas the gallery left untaken: 112 of 196 on 4 Dec | the contest's project gallery (the same page, read against the idea list) | 2026-12-04 | concerns Creativity |
| The eight judges all work at Neo4j: their public work | the launch post, https://neo4j.com/blog/news/meet-relate-by-neo4j-an-embedded-database-for-ai-agents/ (one of the public pages the research read) | 2026-11-16 | concerns all five scoring lines |
| Rules: setup instructions, and where a judge enters an API key | the rules page, https://relate.devpost.com/rules, with the same sha256 as the event's source (Jonathan adds it, as a Person) | 2026-11-27 | concerns Relate and connected context and Documentation and reproducibility |
| README template: say which Relate mode you chose, and why | the overview page, https://relate.devpost.com/, with the same sha256 as the event's source (Jonathan adds it, as a Person) | 2026-11-27 | concerns Relate and connected context and Documentation and reproducibility |

The first four summaries come from the entry author's own research files (the gallery check of 4 December, the organizers' idea list, the comparison of the gallery with the idea lists, and the judges' file); the last two from the two saved pages in `demo/event/`. No note names an individual: the judges' note says what the panel's public work covers, without names, because a note that names people stays on the laptop unless a person shares it (`docs/research.md`). The links say "concerns": the notes are about those lines and say nothing for or against them. A note's `saved` is true only on a laptop that holds the page at `sources/<sha256>.txt`: the saved example has none of the pages there, so a played copy shows "page not on this laptop" for each; copying a file from `demo/event/` or `demo/research/` to `<copy>/sources/<its sha256>.txt` makes it true for that note.

**Twelve real notes are research about this repository's own entry.** They are about the entry, not about the made-up team's idea Clipboard, and each says so: its title starts "This entry:" and its summary begins "About this repo's entry, not the example team." Each is linked to nothing: no scoring line, part, version or idea, so none of them is evidence for the made-up team, and none appears in its judgment cards, its crew run or the crew report. The Research screen lists them in their own group, "Not linked to the plan", after the linked notes. They are saved from 11:16:00, a few seconds apart, by matthew-codex-2 and emma-claude-2. The summaries are in the notes' own words of what four kinds of file say, each read whole on 5 December: the stand-in AI judging round of 3 December (its report and its rerun), the count of the problem in the author's own records, and two hostile reviews of the entry's plan (27 November). Those files are in the author's private notes and not in this repo, so each note's address is a plain label such as `this entry's own notes: AI judging round 2026-12-03, REPORT (not in this repo)`, with the file's sha256 so a reader who has the file can match it. On a judgment line (Usefulness, Creativity) a note gives the judges' reasons and holds no number, because an AI does not score taste; a figure appears only on a note about a checkable line (Functionality and completeness, Documentation and reproducibility). The example shows them beside the made-up team's own notes because a team using the kit would hold research about its own entry in the same place.

| Note (each title starts "This entry:") | Source | What it says it is about |
|---|---|---|
| stand-in judges said the real user and problem were not shown | the judging round's report | about Usefulness |
| stand-in judges called its graph part ordinary reachability | the judging round's report | about Creativity |
| stand-in judges' figures on functionality and documentation, 12/3 | the judging round's report | about Functionality and completeness, Documentation and reproducibility |
| a stand-in judge installed and ran it from the README | the judging round's report | about Documentation and reproducibility, Functionality and completeness |
| after the file fixes judges no longer called the store or template missing | the rerun's report | about Relate and connected context, Documentation and reproducibility |
| judges moved their deductions; who-it-is-for was called unclear | the rerun's report | about Usefulness |
| its own records show the situation often and the damage rarely | the own-records count of 5 December | about Usefulness |
| a hostile review said its problem was not shown for a real user | the first hostile review | about Usefulness |
| a hostile review said the example is a script a judge only replays | the first hostile review | about Functionality and completeness |
| a second hostile review said Relate sits beside the decisions | the second hostile review | about Relate and connected context |
| the same review said its idea has the gallery's most common shape | the second hostile review | about Creativity |
| the same review said there were too many pieces for the days left | the second hostile review | about Functionality and completeness |

## The crew run in the example

At 11:17:00 Jonathan's laptop writes one research crew run (`docs/crew.md`), after version 2 and before 11:30. It is **scripted**: the example's script writes every record of it in the shapes `crew.py` writes, through Jonathan's helper slip, and no `claude` session ran. The run belongs to the idea and to version 2 and was started by Jonathan. Its six jobs (rules, field, problem, review-1, review-2, judge) each have an agent named `crew <job>` with the tool `crew`, working for Jonathan; the run's jobs and stop rules come from `crew.py`'s own functions, so the checklists are the runner's.

- **Five notes** found in the run (each `FOUND_IN` it), two from real sources and three made up: "People who switch to iPhone miss clipboard history" (a Hacker News comment, the problem job's note, supports Usefulness and Keyboard row), "PastePal: a clipboard app for Mac, iPhone and iPad, with a keyboard" (its App Store page, the field job's note, about Usefulness and Creativity), a reviewer's argument that a copied password stays in the history (contradicts Usefulness, concerns History), another that pasting means switching keyboards (concerns Keyboard row), and a facts note on the mixed line: which Relate features Clipboard uses ("Clipboard keeps copies and devices in a Relate store on the laptop, with links for where each copy came from and which are pinned. It doesn't use search by meaning, the MCP server or the browser build."), with no number. Their pages are in `demo/research/`, like the first group's: the two real ones hold the team's own short summary, the three made-up ones are marked as made up.
- **Two checks** on the two checkable lines, about the team's own made-up project: Functionality and completeness (18 of 25: "Three keyboard tests pass. The laptop link has no passing test yet, and demo step 3 broke when Account sign-in was cut.") and Documentation and reproducibility (11 of 15: "The README has all four headings the contest asks for. No one has tried its setup steps on a fresh laptop yet."). Each check's proof is a file and its lines, with the file's sha256: `demo/research/clipboard-keyboard-test.txt` and `demo/research/clipboard-readme.txt`. (`demo/project/` is the Corner Shop the demo scenes use, not the example team's project, so the team's project is two short made-up pages instead.) The points are made up; a score appears only on a checkable line.
- **Three cards**, one plain question each and no number: one on Usefulness, one on Creativity, one on the mixed line (Relate and connected context).
- **A report** that says what was checked and what waits for the team, with two suggested changes and one drafted mark. The runner's own `build_report` checks every id in it, and none was dropped. It stopped because its checklists were done. It gives no score on a judgment line.

At 11:29:00 **Jonathan answers one card**: a signed judgment on Usefulness, answering its card, "yes", in his own made-up words, citing three of the run's notes (the Hacker News comment on switching to iPhone, the reviewer's argument about copied passwords and the PastePal entry). The Creativity card and the Relate card stay waiting, so the Research screen shows one answered card and two waiting. His answer is signed with his software passkey, like his versions.

### The research shelf in the example

The crew's report shows on the Research screen's shelf as writing (`docs/research-shelf.md`). The example's script writes the shelf's records the way `research.write_report_prose`, `record_quote` and `record_reading` write them (the script cannot call them: they go through a running gatekeeper), each through the helper of the laptop whose person did it. The report's facts are from the crew's notes; the words of the report, the Talk turns and the follow-up are the Research design mock's, and anything the mock does not have is a stand-in, marked `# stand-in words (picks page)` in `demo/sessions/make_example.py`.

- **11:17:00** Jonathan's Talk turn asks for the research ("Can you send researchers out on Clipboard? ..."); the crew run and its report are `ASKED_IN` it. **11:18:55** the report's prose: "Clipboard: what the research found", the short version and two sections ("What we found", "What it means for the product") with four footnotes citing the problem, PastePal, password and switching notes.
- **11:19:00 and 11:19:05** Jonathan and Emma each have the report open (a `Reading`). **11:19:10** Emma's turn quotes "PastePal already has a keyboard that reaches your saved copies." with "The keyboard row feels overhyped next to PastePal." **11:19:15** Jonathan's turn quotes "no account, and what you copy on your laptop showing up on your phone" (his words, "Keeping this one for the pitch.", are a stand-in).
- **11:19:20** Jonathan's turn quotes "every paste means switching keyboards and back" and asks "Switching sounds like it could kill it. How much does it really cost people?". A second crew run of two jobs (review-2 and field) saves two notes, "Apple's keyboard guide" (11:19:30) and "App Store reviews, clipboard keyboards" (11:19:40), both **made up** pages in `demo/research/`, and at **11:19:45** the follow-up report "Switching keyboards: what it really costs" is written, `FOLLOWS_UP` the first, `ASKED_IN` his turn. **11:19:53** Emma quotes "For one quick paste, the iPhone's own paste button wins." ("Agreed. One paste is quicker with the normal paste button.") and at **11:19:56** Jonathan answers "Good. So we pitch it for pasting a lot at once." The Research design mock dates the follow-up 11:52; the example keeps every record before 11:29:00 so the later steps (the 11:29:00 judgment, and the ending and version 3 the tests add at 11:30 and 11:32) still follow in time, so the follow-up's time is a stand-in.
- **11:19:58** Jonathan picks the two reports on the shelf and asks Talk "Research the difference between these two reports. What changed?". Comparing needs no new research, so there is no run and no report: the graph holds one answered Talk turn of his, `RESTS_ON` each of the two reports, with four sentences of answer (all of them stand-ins from the mock's two paragraphs). The pick, the quiet line "Read both reports; no new research needed" and the offer "Write this up as a report on the shelf" are kept in Talk's own folder, not in the graph, so the example does not show them.
- **Two older reports**, "Gallery check" (asked by Matthew, 11:15:20) and "The organizers' idea list" (asked by Emma, 11:15:40), each asked in a Talk turn and citing the real note of the same name. The mock dates them Dec 4 and Dec 2; the example's own day is 28 November, so they carry times on that day instead. Their short versions are stand-ins taken from those two notes.
- The example holds one `Person` item (Jonathan's), so only his Talk turns are `ASKED` by a Person; Emma's and Matthew's carry their name in `by`, which is where the shelf's "asked by" reads. The helpers' slips carry `add TalkTurn` and `link Person ASKED TalkTurn` besides the shelf's lines.

## What is scripted, made up and real

- **Scripted** (written by the example's script, not by a person, a hook or a crew): every record (the two Notes edits included), its time, the helpers, Jonathan's signatures, the crew run and its Agents, checks, cards and report, and the judgment. Jonathan's passkey is a software key made for the example.
- **Made up** (the team, its project and its pages): Clipboard, its parts, the two reviewers' arguments and the facts note of the crew run, the two project pages the checks rest on, and Jonathan's words and answer (the lines of the two Notes edits too).
- **Real research about the team's product**: the five notes of the first group and the two real notes of the crew run, each from a real source checked on 9 December 2026 and kept as the example team's own short summary.
- **Real research about the contest**: the six notes saved between 11:09:00 and 11:10:40, from the contest's pages and the author's research files.
- **Real research about this entry**: the twelve notes saved from 11:16:00. They are real findings about the repository the example sits in, put here so the video can open on the Research screen with real evidence and so a judge sees how a team's own entry looks in the kit. They are about this entry and say so, and none is linked to the made-up team's parts.

## The start and end of `./try`'s output

The full report also lists the queries for warnings, carry on, not heard, heard late and said back, and a CANNOT HEAR section for jonathan-opencode, the helper Jonathan listed because OpenCode has no hooks (`docs/listed-helpers.md`).

```
Version 2 (the current version of Clipboard), made by Jonathan: "You paste earlier copies from the keyboard, not from an app."
It drops: Account sign-in, Background saver, Copy alerts.

STOP: 2 of 5 helpers
  emma-claude (work: "Copy alerts"): its work serves "Copy alerts", dropped by version 2
    version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude
  matthew-codex-1 (work: "Account sign-in", "Sign-in button"): its work serves "Account sign-in", dropped by version 2
    version 2 -DROPS-> part "Account sign-in" <-SERVES- work "Account sign-in" <-TOOK- matthew-codex-1
  The query (with $v = 'version-jonathan-2', $frontier = the parts just found):
    MATCH (c:Choice)-[:PART_OF]->(p)
    ...
```

and its lines from HEARD LATE to the coverage line (the SAID BACK section sits between them). After the coverage line `./try` prints three more sections, in this order: DEMO, EVENT and RESEARCH. RESEARCH opens with the scorecard, "How would we score right now?" (each scoring line with its tag: a checkable line shows what the AI found and its proof, a judgment or mixed line shows the team's answer or `waiting for a person's answer` with the question, never a score), then each note with its links, then the queries of the reads, and ends with one line saying a note is a claim until a signed change cites it:

```
HEARD LATE version 2: 1 of 5 helpers
  matthew-codex-1: heard at 11:08:00, 6 min after the change
  The query (with $v = 'version-jonathan-2'):
    ...

SAID BACK version 2: 2 of 5 helpers
  emma-claude: said at 11:02:19: "Copy alerts went with Background saver, so my task is gone; I am stopping and leaving its files as they are."
  emma-claude-2: said at 11:02:24: "Pins stay, but Account sign-in is gone; I am taking the account check out of clipboard.py and keeping pins on the laptop."
  The query (with $v = 'version-jonathan-2'):
    ...

5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear
```
