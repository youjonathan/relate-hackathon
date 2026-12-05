# What the example shows

All times here are UTC (Maya signs at 11:02). The app shows times in the browser's own time zone, so 11:02 UTC shows as 03:02 in California.

The saved example that `./try` plays, and what it prints. The README has the short version; this is the walk-through.

## What happens in the example

Maya first signed "Volunteers pick food-bank shifts on a calendar, in an app." Then she signs version 2: "Volunteers sign up by text message, not in an app." It drops Calendar view, "Drag-to-swap" (which sits under Calendar view) and Google sign-in. `./try` sorts the five helpers:

- **Stop (2 of 5):** priya-claude, working on "Drag-to-swap", and theo-codex-1, working on "Google sign-in" (its work: "Google sign-in" and "Google sign-in button"). Their tasks no longer exist in version 2.
- **Warned (2 of 5):** maya-opencode, because "Reminders" needs "Google sign-in", which is dropped; and priya-claude-2, because its "Dashboard" work changed `app.py`, a file that the dropped "Drag-to-swap" and "Google sign-in" work also changed.
- **Carries on (1 of 5):** theo-codex-2, working on "Shift tables", which version 2 keeps.
- **Has not heard (0 of 5):** all five have heard version 2 by the end of the example.
- **Heard late (1 of 5):** theo-codex-1 heard version 2 at 11:08:00, six minutes after Maya signed it at 11:02:00; the other four heard seven seconds after. A hearing 30 seconds or more after the signing counts as late. The example ends with that one helper hearing six minutes late.
- **Built before it heard (1 piece of work):** at 11:04:00, after Maya signed version 2 and four minutes before theo-codex-1 hears it, theo-codex-1 takes a second piece of work, "Google sign-in button" (work-theo-googlesigninbutton), and changes `signin.py`, a Google sign-in file. `python -m gatekeeper labels` on a played copy labels it "built before it heard": its copy had read version 2 but had no Heard record for that helper yet. The other pieces keep their labels (`docs/labels.md`). The piece of work is written by the example's script, like the helper.

- **Said back (2 of 5):** two of the helpers that heard version 2 each record one line in their own words saying what it means for their task. priya-claude (11:02:19): "Drag-to-swap went with Calendar view, so my task is gone; I am stopping and leaving its files as they are." priya-claude-2 (11:02:24): "The dashboard stays, but Google sign-in is gone; I am taking the sign-in check out of app.py and listing volunteers by phone number." The two Claude Code helpers on Priya's laptop say back; the Codex and OpenCode helpers say nothing, as the say-back command exists for Claude Code helpers only. A helper that heard and said nothing is not listed.

The two lines are written by the example's script (`demo/sessions/make_example.py`), not by a real helper. They are recorded through Priya's gatekeeper like every other record in the example.

For each answer the report prints the path the change travels, from the version to the helper, and the Cypher query that found it. Stop, warned, carry on, not heard, heard late and said back overlap (one helper can be in two of them), so the counts add to more than 5; each count is "of 5 helpers".

The example's records are saved and scripted: they are real signed records played through the real gatekeeper, but the helpers are not live AI sessions, and Maya's passkey is a software key made for the example. The times in it are scripted.

## The demo check in the example

After version 2 the example goes on, and every earlier record stays as it was. All times are UTC.

- **11:20:00** Maya signs four demo steps for Shift Match, with the deadline 2026-11-28T17:00:00Z, using her software passkey (the same way she signs a version): 1. "A volunteer replies YES to a text and gets the shift." (Texts, Shift tables); 2. "The coordinator opens the dashboard and sees the filled shifts." (Dashboard); 3. "A volunteer gets a reminder the day before their shift." (Reminders); 4. "Start the app on a fresh laptop with the setup steps." (Groundwork).
- **11:22:30** and **11:24:10** she runs steps 1 and 2 and signs "it worked" for each.
- **11:26:00** priya-claude-2 takes a new task, "Dashboard filters", under Dashboard and touches `filters.py` for the first time, through Priya's helper slip (no new kind of record, so no slip line was added).

`./try` reads the demo at the example's own clock, 11:30:00 (so the deadline line is the same on every run), and prints it after SAID BACK and the coverage line, as the DEMO section. Its deadline line is the event's (see "The event in the example" below): `Deadline Dec 11, 2026 @ 6:00pm PST (2026-12-12T02:00:00Z): 326.5 hours left.` The demo's own deadline, 2026-11-28T17:00:00Z, is read only when no event is signed. The four steps come out in the four states: step 3 is **broken by a cut** (Reminders needs Google sign-in, which Maya's version 2 cut at 11:02:00); step 1 **worked** (nothing under it changed since the run); step 2 **run it again** (new work and a file touched for the first time since its run); step 4 **never run**. The section also prints the queries that read the steps and the runs, and says how many other graph reads were made. `./try whatif` has no DEMO section.

The steps, the runs and the new task are written by the example's script (`demo/sessions/make_example.py`), not by a person or by a hook; Maya's passkey is a software key made for the example, so nobody really ran a step. One consequence for the sections above: priya-claude-2 now has two pieces of work, so its WARNING line reads `(work: "Dashboard", "Dashboard filters")`.

`tools/screen-stills/stills.py` takes two more stills from a play of every record: `demo.png` (the Demo screen at the end of the example) and `newchange-breaks.png` (New change's review of a drafted cut of Dashboard, showing "This cut breaks"; nothing is signed).

## The event in the example

Maya signs the event first, before version 1, and her marks come after the parts exist. All times are UTC.

- **10:58:00** Maya signs the event with her software passkey: "Relate by Neo4j Hackathon", deadline words `Dec 11, 2026 @ 6:00pm PST` (2026-12-12T02:00:00Z). Its two sources are the contest's rules page (https://relate.devpost.com/rules) and overview page (https://relate.devpost.com/), saved in `demo/event/` as read on 2026-11-27, with their sha256. Its five scoring lines are the rules page's section 5, each as the whole sentence on the page: Relate and connected context (30), Functionality and completeness (25), Usefulness (20), Documentation and reproducibility (15), Creativity (10). Its eleven required items are the rules page's list under "A complete submission includes:" (5) and the overview page's submission checklist (6). The script takes each string from its page and checks it with `eventtext.found`; nothing is retyped.
- **11:28:00** Maya signs her marks: Texts and Dashboard answer Functionality and completeness; Groundwork answers Documentation and reproducibility; Shift tables (where shifts and sign-ups are kept) answers Relate and connected context; Texts answers Usefulness, beside Google sign-in, which version 2 cut at 11:02 and which is shown as not counting; Texts answers Creativity. Every scoring line has a live part under it. Step 1 ("A volunteer replies YES to a text and gets the shift", worked) shows the demo item of each page; step 4 (never run) shows the setup-instructions item; the other eight items show nothing.

`./try` prints the EVENT section right after DEMO: the event's name and where its rules came from, each scoring line with what answers it, each required item with the steps that show it, and the two queries that read them (`docs/event-check.md`). `./try whatif` has none. The marks are written by the example's script, not judged by anything: they say what Maya thinks. (The made-up team's shift app does not really use Relate; the mark on Relate and connected context is Maya's.)

## The research notes in the example

Between the event and 11:30 the example's helpers, and Maya, save eleven research notes (`docs/research.md`). Each is recorded the way the `note` command records one: a `ResearchNote` item, the `NOTED` link from the helper (or from Maya, a Person), and a link for each scoring line, part or signed change it supports, contradicts or is about. The times are scripted, and the example's script writes every note; no real helper did, and the helpers' slips carry the note lines (`research.SLIP_LINES`). `./try` prints them in its RESEARCH section after EVENT (`./try whatif` has none).

**Five made-up notes** go with the made-up team, in the same way as its parts and helpers. Their pages are short text files written for the example in `demo/research/` (its README says so), at addresses on `https://example.org/`, and each note's fingerprint is that file's:

- 11:01:10, theo-codex-2: "One thing working end to end beat many half-done parts" supports the part Shift tables. Version 2's signed statement cites it (`based_on`), so version 2's change page shows "Based on".
- 11:01:20, theo-codex-1: "Google sign-in cut forgotten passwords at one food bank" supports Google sign-in. Version 2 drops that part, so the note carries the "part dropped" flag.
- 11:01:30, priya-claude-2: a rival entry, "SwapShift", read once, linked to Calendar view as something it concerns. At 11:15:00 priya-claude-2 reads the same address again, the text has changed, and a second note replaces the first, so the first carries the "source replaced" flag.
- 11:12:00, maya-opencode: a reviewer's argument against the Dashboard; its own text is the source and it has no address. It contradicts the part Dashboard.

**Six real notes** are research about the contest itself, with the real sources, each a summary in the notes' own words of what its source says. They are saved between 11:09:00 and 11:10:40. Their `read` dates are the real dates the sources were read, which are not the example's own day (28 November). Each links only to the example event's scoring lines it is about, and none to a Shift Match part, version or idea.

| Note | Source | Read | Linked to |
|---|---|---|---|
| Gallery check, 4 Dec: 194 entries, 42 new since 2 Dec | the contest's project gallery, https://relate.devpost.com/project-gallery | 2026-12-04 | concerns Creativity |
| The organizers' idea list: about 200 ideas in 17 groups | https://github.com/jexp/relate-ideas | 2026-11-16 | concerns Creativity |
| Which organizer ideas the gallery left untaken: 112 of 196 on 4 Dec | the contest's project gallery (the same page, read against the idea list) | 2026-12-04 | concerns Creativity |
| The eight judges all work at Neo4j: their public work | the launch post, https://neo4j.com/blog/news/meet-relate-by-neo4j-an-embedded-database-for-ai-agents/ (one of the public pages the research read) | 2026-11-16 | concerns all five scoring lines |
| Rules: setup instructions, and where a judge enters an API key | the rules page, https://relate.devpost.com/rules, with the same sha256 as the event's source (Maya adds it, as a Person) | 2026-11-27 | concerns Relate and connected context and Documentation and reproducibility |
| README template: say which Relate mode you chose, and why | the overview page, https://relate.devpost.com/, with the same sha256 as the event's source (Maya adds it, as a Person) | 2026-11-27 | concerns Relate and connected context and Documentation and reproducibility |

The first four summaries come from the entry author's own research files (the gallery check of 4 December, the organizers' idea list, the comparison of the gallery with the idea lists, and the judges' file); the last two from the two saved pages in `demo/event/`. The links say "concerns": the notes are about those lines and say nothing for or against them. A note's `saved` is true only on a laptop that holds the page at `sources/<sha256>.txt`: the saved example has none of the pages there, so a played copy shows "page not on this laptop" for each; copying a file from `demo/event/` or `demo/research/` to `<copy>/sources/<its sha256>.txt` makes it true for that note.

**Research about this entry itself is not in the example.** The own-records count, the adversarial reviews of the plan and the stand-in judge scores of this repository are about the entry, not about the made-up team's idea Shift Match, so loading them would put another project's findings under Maya's parts. A team using the kit saves notes like those for its own idea.

## The start and end of `./try`'s output

The full report also lists the queries for warnings, carry on, not heard, heard late and said back.

```
Version 2 (the current version of Shift Match), signed by Maya: "Volunteers sign up by text message, not in an app."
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

and its lines from HEARD LATE to the coverage line (the SAID BACK section sits between them; the DEMO section and then the EVENT section follow the coverage line):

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

5 of 5 helpers with work sorted; 5 of 5 have heard version 2
```
