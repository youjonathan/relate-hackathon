# Saved sessions: save, play, pace and reset

A saved session is the signed records of a real session, kept so they can be played again into a fresh copy: one command for a judge (`./try`), the same screen on every retake of the video, and the rehearsal after every build change. The code is `src/gatekeeper/session.py`; the saved example is `demo/sessions/example/`.

## What a saved session holds
A folder with:
- `records/<copy>.jsonl`: each copy's own records, exactly what that copy writes to the shared folder (`docs/sync.md`), one file per copy;
- `slips/`: the owner-signed slips the copies used, each with its `.sig`;
- `owner.pub`: the owner's public key; `kinds.toml`: the kinds file (`docs/kinds.md`);
- `session.toml`: `name`, `copies` (the copy names, in the order that breaks ties between equal times), an optional `note`, and an optional clock line.

The clock line is a `[clock]` table with `laptop` and `camera`: one time on the laptop's clock and the matching time on the camera's clock (`11:02:00` and `14:31:05`, or both with a date), so the footage lines up with the records. Play shows the camera time beside each record's time.

No private key is ever saved: not the owner's, not a helper's, not a person's carrier key, and no passkey (a passkey's private key is never in a file). Nothing in a saved session can sign. Play reads the records as data and checks each one as on any arrival.

## Save
`python -m gatekeeper.session save COPY_DIR... --to FOLDER [--name NAME] [--clap LAPTOP_TIME=CAMERA_TIME] [--note TEXT]`

Reads each live copy folder and never writes to it, and never opens its gatekeeper. It takes each copy's own records from the change log, every slip file, the owner key and the kinds file. It refuses copies that do not share one owner key and one kinds file, two copies with the same name, a target inside a copy, and any target folder that already holds something (saving never overwrites).

## Play
`python -m gatekeeper.session play FOLDER --into ROOT [--copy NAME] [--pace SPEC]`

Makes a fresh copy at `ROOT/<copy>` (the first copy's name by default; it is a viewer, named `<copy>-replay`, so every saved record, the named copy's own too, arrives from another copy). The fresh copy holds the saved owner key, kinds file and slips, and no private key. Then every saved record from every copy goes through `Gatekeeper.receive`, in the order of the records' own signed times (equal times go by the order of `copies`, then by line), so every signature and slip is checked as on any arrival. A record that has to wait for another one (docs/sync.md, the waiting rule) is shown as `waiting`; after each record that is taken, every waiting record is offered again, round after round until a round takes nothing new, and a record taken that way is shown again as `accepted (after waiting)`. A record that follows a waiting record from the same copy is shown as waiting behind it. It prints one line per record, the time, the copy, what it did and `accepted`, `refused` or `stopped` (with the reason), then a summary with counts, such as `Played 79 of 79 saved records into maya-replay: 79 accepted, 0 refused, 0 stopped.` A record still waiting at the end counts as a problem: it is named in the summary as `still waiting`, and the summary counts it as `waiting`. It exits 1 if any record was refused, stopped or still waiting.

A changed byte in a saved record breaks its signature: that record is `stopped`, nothing of it reaches the graph, the summary names it and says not every record was taken. Later records from the same copy are stopped too (a record is missing), and a record from any copy whose writer had read the changed one is still waiting at the end. A line that is not readable JSON is `stopped` the same way.

`ROOT` must be new, empty, or a folder this program made (it holds a marker file, `.relate-session-root`). A copy that `reset` made and that holds no records yet is filled by the next `play`, so `reset` then `play` repeats as often as wanted; a copy that already holds played records is refused until `reset`. The graph is written by the fresh copy's gatekeeper, which a reader can follow through Relate's read-only server while play runs.

### Times are UTC
Every time in a saved session, in `--pace`, in `--clap` and in the lines play prints is UTC, as the records hold it. A laptop on Pacific time at 11:00 signs 19:00Z, so a pace for that session says `until 19:01:30`, and a `--clap` laptop time is the UTC time, not the laptop's wall clock. A time is `HH:MM:SS` (on the date of the first record) or a full `2026-11-28T11:01:30Z`, which a session that crosses midnight needs. An `until` outside the session's first-to-last record times is refused with a line giving that range in UTC.

### Pace
`--pace` gives the speed, in times faster than real time:
- `instant` (the default): no waiting;
- a number, `20` or `20x`: 20 times faster;
- stretches, `20x until 11:01:30, 1x until 11:03:00, 20x`: each `until` is a time on the session's own clock (`HH:MM`, `HH:MM:SS` or `2026-11-28T11:01:30Z`), the times run forward, and the last stretch has no `until`. A stretch may be `instant`.

Each record is shown at the real time the pace gives it, counted from the first record and kept against the clock, so a slow record never makes the later ones late.

## Reset
`python -m gatekeeper.session reset FOLDER --into ROOT`

Puts `ROOT` back to the session's starting point: the fresh copies (the ones `ROOT` held) with the saved slips and no records. It refuses a `ROOT` that has no marker file this program wrote, one made for another session, a link, and one with a copy in use. The old folder is set aside beside it as `ROOT.before-reset-<time>`; nothing is deleted.

## `./try`
`./try` plays `demo/sessions/example/` into a fresh temporary copy, instantly and silently, and prints the sorting of its current version: who stops, is warned, carries on, has not heard and said back, each with its query, and the coverage line (`docs/sorting.md`). `./try whatif` works on that copy and saves nothing. `./try --pace 20` (or any pace) shows each record as it arrives (the last one is the 11:26:00 `CHANGED` link of the demo story), then the summary, then the same report. The report's last sections are HEARD LATE (one helper heard six minutes after the change, `docs/sorting.md`) and SAID BACK (the lines helpers said back about the version, with the query that found them; a copy whose kinds have no SaidBack prints it with `nobody`), followed by the coverage line. The copy is removed at the end; `KEEP=1` keeps it and prints where. The sorting names a version as `version 2`; the id behind it is `version-maya-2` (a version made on Maya's copy), which the printed queries show.

## The example session
`demo/sessions/example/` is `team_example.py`'s weekend played through three real gatekeepers, one per laptop: Maya's, Theo's and Priya's. Each laptop's helpers write through that laptop's one helper identity (`maya-helper`, `theo-helper`, `priya-helper`), under a slip bound to that copy. Maya signs version 1 at 11:00:00 and version 2 at 11:02:00 with a passkey; four of the five helpers hear version 2 at 11:02:07, and theo-codex-1 hears it at 11:08:00, six minutes after Maya signed it. At 11:02:19 and 11:02:24 the two Claude Code helpers on Priya's laptop (priya-claude and priya-claude-2) each record one line saying back, in their own words, what version 2 means for their task: a `SaidBack` item, a `SAID` link from the helper and an `OF` link to version 2, six records written through Priya's gatekeeper under `priya-helper`, whose slip allows them. The Codex and OpenCode helpers record none, as the say-back command is for Claude Code helpers only. The two lines are written by `demo/sessions/make_example.py`, not by a real helper. The late hearing is three records (the Heard item and its two links) written through Theo's laptop's gatekeeper under `theo-helper`, signed like the others; the helper does no work in between, and the example does not say why it was away. The example is 89 records: the demo story (Maya signs four demo steps at 11:20, runs steps 1 and 2 at 11:22:30 and 11:24:10, then priya-claude-2 takes "Dashboard filters" and touches `filters.py` at 11:26:00) comes after the late hearing, and Maya's signed event (11:27:00) and her list of marks (11:28:00) end it (`docs/example.md`, "The event in the example"). The copies swap records through a temporary shared folder. Only the facts of `team_example.py` are used: its parts, links, helpers, work, files, and the times of version 2 and of the helpers hearing it. Version 1's time (11:00:00), the times of the helpers' work (11:00:05 to 11:00:58), the time of the late hearing (11:08:00) and the times of the demo story and the event (11:20:00 to 11:28:00) are made for the example by the script; they are not from `team_example.py`. The product's name (`Shift Match`, the Idea's title), the parts' names, the helpers' names and version 2's sentence (`Volunteers sign up by text message, not in an app.`) are `team_example.py`'s own. Some texts come from outside it. Version 2's reason (`most of their volunteers are over 60 and will not install an app; they answer text messages`) is the words of the team setup plan. Version 1's sentence (`Volunteers pick food-bank shifts on a calendar, in an app.`), each version's product statement, the description of each part and, for version 2, the reason each dropped part was dropped, with the team's words it came from where the design gives them, are the design's words, word for word, from its Product and Notes screens (`docs/changes.md`). Version 2's reasons for Calendar view and Google sign-in carry the team's words (Priya's "The calendar goes too" and Theo's "we don't need Google sign-in at all"); Drag-to-swap's carries none, as it is dropped with Calendar view. Maya's "Nobody at the food bank is going to install an app." belongs to the change as a whole and is no part's words. Version 1 has no reason: the plan gives none, and an idea's first version may have none. Theo and Priya do not sign anything, so their `WORKS_FOR` links to a person are not in it.

The example's keys and passkeys are software keys made for the example: the owner, helper and carrier keys come from fixed words in `demo/sessions/make_example.py`, and Maya's passkey is a software passkey (`docs/passkeys.md`) with a fixed key and fixed signatures. They protect nothing, and none of their private keys is in the saved folder. `session.toml` says so.

`PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python demo/sessions/make_example.py [--to FOLDER]` makes it again (it refuses a folder that already holds something). With the fixed keys, the fixed clock and fixed ids, two runs give the same files, byte for byte.

## Tests
`tests/test_session.py` checks that the saved example is what the script makes and holds no private key, that two plays give the same graph, the same arrivals step for step and the same report, that a changed byte stops its record, that a pace keeps to its times (on a fake clock and in real time), and save and reset. `tests/test_try.py` checks `./try`.
