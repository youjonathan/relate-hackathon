# What the example shows

All times here are UTC (Maya signs at 11:02). The app shows times in the browser's own time zone, so 11:02 UTC shows as 03:02 in California.

The saved example that `./try` plays, and what it prints. The README has the short version; this is the walk-through.

## What happens in the example

Maya first signed "Volunteers pick food-bank shifts on a calendar, in an app." Then she signs version 2: "Volunteers sign up by text message, not in an app." It drops Calendar view, "Drag-to-swap" (which sits under Calendar view) and Google sign-in. `./try` sorts the five helpers (maya-opencode is an OpenCode helper that Maya lists herself, at 11:00, because OpenCode has no hooks: it cannot hear, so it is warned but never "not heard"; `docs/listed-helpers.md`):

- **Stop (2 of 5):** priya-claude, working on "Drag-to-swap", and theo-codex-1, working on "Google sign-in" (its work: "Google sign-in" and "Google sign-in button"). Their tasks no longer exist in version 2.
- **Warned (2 of 5):** maya-opencode, because "Reminders" needs "Google sign-in", which is dropped; and priya-claude-2, because its "Dashboard" work changed `app.py`, a file that the dropped "Drag-to-swap" and "Google sign-in" work also changed.
- **Carries on (1 of 5):** theo-codex-2, working on "Shift tables", which version 2 keeps.
- **Has not heard (0 of 5):** every helper that can hear has heard version 2 by the end of the example.
- **Cannot hear (1 of 5):** maya-opencode. Its program has no hooks, so `./try` prints it in its own CANNOT HEAR section ("maya-opencode: All-Nighter has no hooks for OpenCode, so it cannot hear.") and the NOT HEARD section leaves it out; the coverage line reads "4 of 5 have heard version 2; 1 cannot hear". It has no session, no step and no Heard: Maya signs one listing for it (Agent, its task "Reminders" under the part Reminders, and the link `LISTED_BY` to Maya). The screens show it as "Listed by Maya" and "Cannot hear". At 11:05 the AI helpers lead reads "3 of 5 AI helpers have heard it. 1 has not heard yet. 1 cannot hear: All-Nighter has no hooks for OpenCode."; after theo-codex-1 hears at 11:08 it reads "4 of 5 AI helpers have heard it. 1 cannot hear: All-Nighter has no hooks for OpenCode."
- **Heard late (1 of 5):** theo-codex-1 heard version 2 at 11:08:00, six minutes after Maya signed it at 11:02:00; the other three that can hear heard seven seconds after. A hearing 30 seconds or more after the signing counts as late.
- **Built before it heard (1 piece of work):** at 11:04:00, after Maya signed version 2 and four minutes before theo-codex-1 hears it, theo-codex-1 takes a second piece of work, "Google sign-in button" (work-theo-googlesigninbutton), and changes `signin.py`, a Google sign-in file. `python -m gatekeeper labels` on a played copy labels it "built before it heard": its copy had read version 2 but had no Heard record for that helper yet. The other pieces keep their labels (`docs/labels.md`). The piece of work is written by the example's script, like the helper.

- **Said back (2 of 5):** two of the helpers that heard version 2 each record one line in their own words saying what it means for their task. priya-claude (11:02:19): "Drag-to-swap went with Calendar view, so my task is gone; I am stopping and leaving its files as they are." priya-claude-2 (11:02:24): "The dashboard stays, but Google sign-in is gone; I am taking the sign-in check out of app.py and listing volunteers by phone number." The two Claude Code helpers on Priya's laptop say back; the example gives the Codex and OpenCode helpers no line. A Codex helper can say back too, as its hook runs the command; an OpenCode helper cannot (`docs/limits.md`). A helper that heard and said nothing is not listed.

The two lines are written by the example's script (`demo/sessions/make_example.py`), not by a real helper. They are recorded through Priya's gatekeeper like every other record in the example.

For each answer the report prints the path the change travels, from the version to the helper, and the Cypher query that found it. Stop, warned, carry on, not heard, heard late and said back overlap (one helper can be in two of them), so the counts add to more than 5; each count is "of 5 helpers".

The example's records are saved and scripted: they are real signed records played through the real gatekeeper, but the helpers are not live AI sessions, and Maya's passkey is a software key made for the example. The times in it are scripted.

## The demo check in the example

After version 2 the example goes on, and every earlier record stays as it was. All times are UTC.

- **11:20:00** Maya signs four demo steps for Shift Match, with the deadline 2026-11-28T17:00:00Z, using her software passkey (the same way she signs a version): 1. "A volunteer replies YES to a text and gets the shift." (Texts, Shift tables); 2. "The coordinator opens the dashboard and sees the filled shifts." (Dashboard); 3. "A volunteer gets a reminder the day before their shift." (Reminders); 4. "Start the app on a fresh laptop with the setup steps." (Groundwork).
- **11:22:30** and **11:24:10** she runs steps 1 and 2 and signs "it worked" for each.
- **11:26:00** priya-claude-2 takes a new task, "Dashboard filters", under Dashboard and touches `filters.py` for the first time, through Priya's helper slip (no new kind of record, so no slip line was added).

`./try` reads the demo at the example's own clock, 11:30:00 (so the deadline line is the same on every run), and prints it after SAID BACK and the coverage line, as the DEMO section. Its deadline line is the event's (see "The event in the example" below): `Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left.` The demo's own deadline, 2026-11-28T17:00:00Z, is read only when no event is signed. The four steps come out in the four states: step 3 is **broken by a cut** (Reminders needs Google sign-in, which Maya's version 2 cut at 11:02:00); step 1 **worked** (nothing under it changed since the run); step 2 **broken (test failed)** (new work and a file touched for the first time since its run are listed as changes since the run, and Priya's 11:27 test of it failed); step 4 **never run** (Maya never signed it, though its test passed). The section also prints the queries that read the steps and the runs, and says how many other graph reads were made. `./try whatif` has no DEMO section.

The example also holds five test results, the demo tests' `TestRun` records (`docs/demo-tests.md`), each OF a step and written through the helper identity of the laptop that ran it: at **11:21:00 to 11:21:40** Maya's laptop runs all four tests on one made-up commit (clean checkout): step 1 passed (3 s), step 2 passed (2 s), step 3 **failed** (exit 1: the reminders still import the Google sign-in that version 2 cut, `ImportError: cannot import name 'google_user' from 'signin'`, which is why step 3 is broken by the cut) and step 4 passed (40 s). At **11:27:00**, after the filters work, Priya's laptop runs step 2 again on a second made-up commit and it **failed** (exit 1, `KeyError: 'shift_date' (filters.py, line 18)`), though Maya signed at 11:24:10 that step 2 worked: the demo is not ready. The switch `demo_tests` ships on, so `./try`'s DEMO section reads them: under each step it prints the newest result as a line ("Test failed at 11:27 on commit 42b42d0 on priya's laptop (exit 1).", "Test passed at 11:21 on commit 5294ecc on maya's laptop."), then "4 of 4 steps have a test result: 2 passed, 2 failed, 0 timed out." and what a test cannot see, and the header counts "1 broken (test failed)". With the switch off it prints none of that. With `--pace` the saved example's ten TestRun records (an add and a link for each of the five) are played and counted among the records played, ahead of the same report. They are made up, like the rest of the example: no test ran, and the example's team tests file, `demo/example-tests/demo-tests/tests.toml`, is for show.

The steps, the runs and the new task are written by the example's script (`demo/sessions/make_example.py`), not by a person or by a hook; Maya's passkey is a software key made for the example, so nobody really ran a step. One consequence for the sections above: priya-claude-2 now has two pieces of work, so its WARNING line reads `(work: "Dashboard", "Dashboard filters")`.

`tools/screen-stills/stills.py` takes two more stills from a play of every record: `demo.png` (the Demo screen at the end of the example) and `newchange-breaks.png` (New change's review of a drafted cut of Dashboard, showing "This cut breaks"; nothing is signed).

## The event in the example

Maya signs the event first, before version 1, and her marks come after the parts exist. All times are UTC.

- **10:58:00** Maya signs the event with her software passkey: "Relate by Neo4j Hackathon", deadline words `Dec 11, 2026 @ 6:00pm PST` (2026-12-12T02:00:00Z). Its two sources are the contest's rules page (https://relate.devpost.com/rules) and overview page (https://relate.devpost.com/), saved in `demo/event/` as read on 2026-11-27, with their sha256. Its five scoring lines are the rules page's section 5, each as the whole sentence on the page: Relate and connected context (30), Functionality and completeness (25), Usefulness (20), Documentation and reproducibility (15), Creativity (10). Its eleven required items are the rules page's list under "A complete submission includes:" (5) and the overview page's submission checklist (6). The script takes each string from its page and checks it with `eventtext.found`; nothing is retyped.
- **11:28:00** Maya signs her marks: Texts and Dashboard answer Functionality and completeness; Groundwork answers Documentation and reproducibility; Shift tables (where shifts and sign-ups are kept) answers Relate and connected context; Texts answers Usefulness, beside Google sign-in, which version 2 cut at 11:02 and which is shown as not counting; Texts answers Creativity. Every scoring line has a live part under it. Step 1 ("A volunteer replies YES to a text and gets the shift", worked) shows the demo item of each page; step 4 (never run) shows the setup-instructions item; the other eight items show nothing.

Maya's signed event also carries the tags of its five scoring lines (`line_kinds`, `docs/judgment.md`): Functionality and completeness and Documentation and reproducibility are `checkable` (facts a helper can verify with proof), Usefulness and Creativity are `judgment` (taste: the person decides), and Relate and connected context is `mixed` (a helper lists the facts, the person judges). The tags are part of what she signs at 10:58:00, so they are as old as the event; the rest of the event is as it was.

`./try` prints the EVENT section right after DEMO: the event's name and where its rules came from, each scoring line with what answers it, each required item with the steps that show it, and the two queries that read them (`docs/event-check.md`). `./try whatif` has none. The marks are written by the example's script, not judged by anything: they say what Maya thinks. (The made-up team's shift app does not really use Relate; the mark on Relate and connected context is Maya's.)

## The research notes in the example

Between the event and 11:30 the example's helpers, Maya and a crew run save 28 research notes (`docs/research.md`): five made up, six real about the contest, twelve real about this repository's own entry and five made up by the crew run below. Each is recorded the way the `note` command records one: a `ResearchNote` item, the `NOTED` link from the helper (or from Maya, a Person), and a link for each scoring line, part or signed change it supports, contradicts or is about. The times are scripted, and the example's script writes every note; no real helper or crew did, and the helpers' slips carry the note lines (`research.SLIP_LINES`). `./try` prints them in its RESEARCH section after EVENT (`./try whatif` has none).

**Five made-up notes** go with the made-up team, in the same way as its parts and helpers. Their pages are short text files written for the example in `demo/research/` (its README says so), at addresses on `https://example.org/`, and each note's fingerprint is that file's:

- 11:01:10, theo-codex-2: "One thing working end to end beat many half-done parts" supports the part Shift tables. Version 2's signed statement cites it (`based_on`), so version 2's change page shows "Based on".
- 11:01:20, theo-codex-1: "Google sign-in cut forgotten passwords at one food bank" supports Google sign-in. Version 2 drops that part, so the note carries the "part dropped" flag.
- 11:01:30, priya-claude-2: a rival entry, "SwapShift", read once, linked to Calendar view as something it concerns. At 11:15:00 priya-claude-2 reads the same address again, the text has changed, and a second note replaces the first, so the first carries the "source replaced" flag.
- 11:12:00, theo-codex-2: a reviewer's argument against the Dashboard; its own text is the source and it has no address. It contradicts the part Dashboard.

**Six real notes** are research about the contest itself, with the real sources, each a summary in the notes' own words of what its source says. They are saved between 11:09:00 and 11:10:40. Their `read` dates are the real dates the sources were read, which are not the example's own day (28 November). Each links only to the example event's scoring lines it is about, and none to a Shift Match part, version or idea.

| Note | Source | Read | Linked to |
|---|---|---|---|
| Gallery check, 4 Dec: 194 entries, 42 new since 2 Dec | the contest's project gallery, https://relate.devpost.com/project-gallery | 2026-12-04 | concerns Creativity |
| The organizers' idea list: about 200 ideas in 17 groups | https://github.com/jexp/relate-ideas | 2026-11-16 | concerns Creativity |
| Which organizer ideas the gallery left untaken: 112 of 196 on 4 Dec | the contest's project gallery (the same page, read against the idea list) | 2026-12-04 | concerns Creativity |
| The eight judges all work at Neo4j: their public work | the launch post, https://neo4j.com/blog/news/meet-relate-by-neo4j-an-embedded-database-for-ai-agents/ (one of the public pages the research read) | 2026-11-16 | concerns all five scoring lines |
| Rules: setup instructions, and where a judge enters an API key | the rules page, https://relate.devpost.com/rules, with the same sha256 as the event's source (Maya adds it, as a Person) | 2026-11-27 | concerns Relate and connected context and Documentation and reproducibility |
| README template: say which Relate mode you chose, and why | the overview page, https://relate.devpost.com/, with the same sha256 as the event's source (Maya adds it, as a Person) | 2026-11-27 | concerns Relate and connected context and Documentation and reproducibility |

The first four summaries come from the entry author's own research files (the gallery check of 4 December, the organizers' idea list, the comparison of the gallery with the idea lists, and the judges' file); the last two from the two saved pages in `demo/event/`. No note names an individual: the judges' note says what the panel's public work covers, without names, because a note that names people stays on the laptop unless a person shares it (`docs/research.md`). The links say "concerns": the notes are about those lines and say nothing for or against them. A note's `saved` is true only on a laptop that holds the page at `sources/<sha256>.txt`: the saved example has none of the pages there, so a played copy shows "page not on this laptop" for each; copying a file from `demo/event/` or `demo/research/` to `<copy>/sources/<its sha256>.txt` makes it true for that note.

**Twelve real notes are research about this repository's own entry.** They are about the entry, not about the made-up team's idea Shift Match, and each says so: its title starts "This entry:" and its summary begins "About this repo's entry, not the example team." Each is linked to nothing: no scoring line, part, version or idea, so none of them is evidence for the made-up team, and none appears in its judgment cards, its crew run or the crew report. The Research screen lists them in their own group, "Not linked to the plan", after the linked notes. They are saved from 11:16:00, a few seconds apart, by theo-codex-2 and priya-claude-2. The summaries are in the notes' own words of what four kinds of file say, each read whole on 5 December: the stand-in AI judging round of 3 December (its report and its rerun), the count of the problem in the author's own records, and two hostile reviews of the entry's plan (27 November). Those files are in the author's private notes and not in this repo, so each note's address is a plain label such as `this entry's own notes: AI judging round 2026-12-03, REPORT (not in this repo)`, with the file's sha256 so a reader who has the file can match it. On a judgment line (Usefulness, Creativity) a note gives the judges' reasons and holds no number, because an AI does not score taste; a figure appears only on a note about a checkable line (Functionality and completeness, Documentation and reproducibility). The example shows them beside the made-up team's own notes because a team using the kit would hold research about its own entry in the same place.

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

At 11:17:00 Maya's laptop writes one research crew run (`docs/crew.md`), after version 2 and before 11:30. It is **scripted**: the example's script writes every record of it in the shapes `crew.py` writes, through Maya's helper slip, and no `claude` session ran. The run belongs to the idea and to version 2 and was started by Maya. Its six jobs (rules, field, problem, review-1, review-2, judge) each have an Agent named `crew <job>` with the tool `crew`, working for Maya; the run's jobs and stop rules come from `crew.py`'s own functions, so the checklists are the runner's.

- **Five made-up notes** found in the run (each `FOUND_IN` it): a coordinator's post that older volunteers answer texts and ignore app updates (supports Usefulness and Texts), a rival entry TextRota (the field job's note, about Usefulness and Creativity), a reviewer's argument that a text path needs a way to hand a shift back (contradicts Usefulness), another about reminders sent to a passed-on phone number, and a facts note on the mixed line: which Relate features the team's project uses, with no number. Their pages are in `demo/research/`, like the made-up notes above.
- **Two checks** on the two checkable lines, about the team's own made-up project: Functionality and completeness (18 of 25: three reply tests pass, the reminder text has no test, demo step 3 is broken by the cut) and Documentation and reproducibility (11 of 15: the README has the contest's four template headings, its setup steps were never run). Each check's proof is a file and its lines, with the file's sha256: `demo/research/shiftmatch-reply-test.txt` and `demo/research/shiftmatch-readme.txt`. (`demo/project/` is the Corner Shop the demo scenes use, not the example team's project, so the team's project is two short made-up pages instead.) The points are made up; a score appears only on a checkable line.
- **Three cards**, one plain question each and no number: one on Usefulness, one on Creativity, one on the mixed line (Relate and connected context).
- **A report** that says what was checked and what waits for the team, with two suggested changes and one drafted mark. The runner's own `build_report` checks every id in it, and none was dropped. It stopped because its checklists were done. It gives no score on a judgment line.

At 11:29:00 **Maya answers one card**: a signed judgment on Usefulness, answering its card, "yes", in her own made-up words, citing three of the run's notes (the post, the reviewer's hand-back argument and the rival entry). The Creativity card and the Relate card stay waiting, so the Research screen shows one answered card and two waiting. Her answer is signed with her software passkey, like her versions.

## What is scripted, made up and real

- **Scripted** (written by the example's script, not by a person, a hook or a crew): every record, its time, the helpers, Maya's signatures, the crew run and its Agents, checks, cards and report, and the judgment. Maya's passkey is a software key made for the example.
- **Made up** (the team, its project and its pages): Shift Match, its parts, the five notes of the first group, the five notes found in the crew run, the two project pages the checks rest on, and Maya's words and answer.
- **Real research about the contest**: the six notes saved between 11:09:00 and 11:10:40, from the contest's pages and the author's research files.
- **Real research about this entry**: the twelve notes saved from 11:16:00. They are real findings about the repository the example sits in, put here so the video can open on the Research screen with real evidence and so a judge sees how a team's own entry looks in the kit. They are about this entry and say so, and none is linked to the made-up team's parts.

## The start and end of `./try`'s output

The full report also lists the queries for warnings, carry on, not heard, heard late and said back, and a CANNOT HEAR section for maya-opencode, the helper Maya listed because OpenCode has no hooks (`docs/listed-helpers.md`).

```
Version 2 (the current version of Shift Match), made by Maya: "Volunteers sign up by text message, not in an app."
It drops: Calendar view, Drag-to-swap, Google sign-in.

STOP: 2 of 5 helpers
  priya-claude (work: "Drag-to-swap"): its work serves "Drag-to-swap", dropped by version 2
    version 2 -DROPS-> part "Calendar view" <-PART_OF- part "Drag-to-swap" <-SERVES- work "Drag-to-swap" <-TOOK- priya-claude
  theo-codex-1 (work: "Google sign-in"): its work serves "Google sign-in", dropped by version 2
    version 2 -DROPS-> part "Google sign-in" <-SERVES- work "Google sign-in" <-TOOK- theo-codex-1
  The query (with $v = 'version-maya-2', $frontier = the parts just found):
    MATCH (c:Choice)-[:PART_OF]->(p)
    ...
```

and its lines from HEARD LATE to the coverage line (the SAID BACK section sits between them). After the coverage line `./try` prints three more sections, in this order: DEMO, EVENT and RESEARCH. RESEARCH opens with the scorecard, "How would we score right now?" (each scoring line with its tag: a checkable line shows what the AI found and its proof, a judgment or mixed line shows the team's answer or `waiting for a person's answer` with the question, never a score), then each note with its links, then the queries of the reads, and ends with one line saying a note is a claim until a signed change cites it:

```
HEARD LATE version 2: 1 of 5 helpers
  theo-codex-1: heard at 11:08:00, 6 min after the change
  The query (with $v = 'version-maya-2'):
    ...

SAID BACK version 2: 2 of 5 helpers
  priya-claude: said at 11:02:19: "Drag-to-swap went with Calendar view, so my task is gone; I am stopping and leaving its files as they are."
  priya-claude-2: said at 11:02:24: "The dashboard stays, but Google sign-in is gone; I am taking the sign-in check out of app.py and listing volunteers by phone number."
  The query (with $v = 'version-maya-2'):
    ...

5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear
```
