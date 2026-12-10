# The demo video (switch `video`)

All-Nighter makes the team's demo video, and checks a video against a list of rules that started as Jonathan's own feedback on his film. This page says what exists now (piece 1: the rule list and the check's measuring core); later pieces add their sections (helpers, the maker, templates and filming, page routes, screens, the Modal proof).

## The switch
`video` is the last line of `src/gatekeeper/app/switches.json` and is `false`. It is read only through `switches.is_on("video", <copy folder>)`; `RELATE_SWITCHES_ON=video` turns it on for one run (tests use it and never edit the file). With it off the `video` command refuses in one plain line (exit 1), and nothing else changes: the Demo screen and Talk look and answer as before.

## Where the files live
- **The team's own files** are in the project's checkout, in `demo-video/`, so the team shares them through git like `demo-tests/tests.toml`: `rules.toml` (the rule list), later `script.toml`, `moments.toml`, `notes.toml`, `film.toml`. All TOML, read with `tomllib` and written by the package's own small writer (`rules.dumps`).
- **Big files** (frames, clips, renders, helper folders) stay on this laptop in `crew.home_of(copy)/video/`, beside the crew's folders: `checks/<check id>/` now, `makes/<make id>/` later. Never inside the copy or the project.

## The rule list
A rule has `id` (`R1`..`R32` from the starter, `T1`.. for the team's own; a dropped number is never reused, `team_next` in the file keeps count), `words` (the rule in one line), `why` (one plain line), `check`, `on`, `scope` (`any team` or `taste`), `source` (`starter`, `team`, or `team note <id>`) and `quotes`, a list of `{text, said_by, at}` shown with every note the rule raises. The file's top table also holds `names_to_flag`, the placeholder names rules 6 and 13 check against.

`check` is one of `code:<name>` (a program measures it: `length`, `cuts`, `repeat`, `voice`, `script`, `hook`), `frames`, `transcript` or `timing` (a helper judges it, piece 2) or `eye` (listed "for a person to look at", never judged).

`video rules DIR --init` copies the starter to `demo-video/rules.toml` (refuses if it exists); then `--list`, `--add WORDS --why W --check C`, `--edit ID`, `--on ID`, `--off ID`, `--drop ID`. A bad file is refused in one line naming the file and the rule id (unknown check, missing words, duplicate id, a quote without text, and so on).

## The starter list
`src/gatekeeper/video/starter_rules.toml` holds the 32 rules mined from Jonathan's feedback (vault: `Projects/Relate Hackathon/Relate Video Feedback Mined 2026-12-09.md`, data in `Evidence/Video feedback mined 2026-12-09/`). It is made by `tools/video/make_starter.py RULES_JSON MINED_MD OUT_TOML`: `id` is `R<rule number>`, `words` the rule's title, `why` a line kept in the tool, `scope` `any team` when the mined scope starts with "any team" (then `on`), else `taste` (off), `check` from the page's section "How a program could check the rules", `quotes` up to three of his words. A quote holding one of four example names is dropped. Rules 8, 12, 16, 19, 20 and 22 are checked in code (voice, length, cuts, repeat, script, hook); rule 12 is the length check, its other parts are for a person.

## A check
`video check DIR (--file PATH | --url URL) [--project F] [--transcript F] [--limit-seconds N] [--product NAME] [--no-helpers]` makes `video/checks/<id>/` (the id is the UTC time and 4 hex digits) holding `input.<ext>`, `frames/` and `report.json`:

- The input is a file (hard-linked, else copied) or the address of a video file (downloaded with `urllib`, at most 500 MB); a page address (YouTube, Vimeo, or an HTML page) is taken only when `yt-dlp` is on the PATH, else refused plainly.
- Frames are sampled every second and at each cut (`ffmpeg` scene detection above 0.3), 960 wide, named `t=0012.50.jpg`.
- The length limit comes from the signed event's required items: the first whose words mention a video and give a length (`1-2 minutes`, `under 3 minutes`, `90 seconds`, `2 min`); `--limit-seconds` overrides. With neither, the length check is skipped and the report says why.
- The product name for the hook check is `--product`, else the copy's only idea's title.
- The transcript is an `.srt`, `.vtt` or plain text file.
- `report.json`: `id`, `at`, `input` (name, sha256, seconds), `limit_seconds`, `limit_low_seconds`, `notes` (sorted by time), `for_a_person` (the `eye` rules that are on), `skipped` (`{rule id: reason}` for a code check that could not run), `helpers` (`{"state": "not run"}` until piece 2), `dropped`. A note is `{at, rule, says, frame, by}`.
- `video show DIR [--check ID]` prints each note as `0:41  R14  says  ("first quote")`.

## The code checks and their thresholds (`codechecks.py`)
- `length` (R12): the video against the limit; a note at the limit when over, at 0 when under the lower bound.
- `cuts` (R16): at each cut, a brightness jump above 60 of 255 between the frames just before and after, or a picture that stays the same (8x8 average hash, distance 0) for more than 0.3 s just before the cut.
- `repeat` (R19): one frame per shot (shots shorter than 0.3 s and flat pictures are left out); two shots that are not next to each other with hash distance 4 or less are the same screen shown again.
- `voice` (R8): no audio track, or more than 80% of the seconds below -45 dB RMS.
- `script` (R20), on the transcript: hedges ("I think", "honestly", "basically", "just", "kind of", "sort of"), and three or more sentences in a row of six words or fewer.
- `hook` (R22), on a timed transcript: the first time the product's name is spoken, after 30 s or never.
Each threshold is a named constant with a one-line reason at the top of `codechecks.py`.

## Tools needed
`ffmpeg` and `ffprobe` on the PATH (refused in one line when missing; `checks/modal_tests.py` installs `ffmpeg` in the Modal image). No new Python packages: the picture work is done by `ffmpeg` scaling to 8x8 gray and Python computing the hash and the mean.

## Tests
`tests/test_video_rules.py` (the starter, the writer, every rules sub-command and refusal, the switch) and `tests/test_video_check.py` (tiny videos made with `ffmpeg -f lavfi`: clean, silent, quiet, a white flash, a repeated screen; each code check; the limit parser; the transcript files; the report; the link download from a local server; the command). The second file skips with a plain reason when `ffmpeg` is missing. No test starts a real `claude`, `codex` or `opencode`.
