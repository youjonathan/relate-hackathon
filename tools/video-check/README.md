# tools/video-check: the demo video feature with real helpers, real drawing and real filming, on Modal

`modal_real.py` runs the feature's check and its whole make inside one Modal container (never on the laptop). The container is
Debian with Python 3.12, Node 22, `ffmpeg` (with `drawtext`) and DejaVu fonts, Playwright with Chromium in its own Python
(`/opt/pw`, found by the package through `RELATE_VIDEO_PYTHON`), the repo's tracked files with `./setup`, and Claude Code from
Anthropic's installer. This folder is added last, so a change here does not rebuild the layers below. Commit the repo's changes
first: the image holds the tracked files.

```
/opt/miniconda3/bin/modal run --detach tools/video-check/modal_real.py --case check --video PATH.mp4 [--transcript FILE] [--limit-seconds N] --out EVIDENCE_DIR [--stand-in]
/opt/miniconda3/bin/modal run --detach tools/video-check/modal_real.py --case make --out EVIDENCE_DIR [--stand-in]
```
Start each as one background call and wait for it once. The last lines are `check PASS {...}` or `make PASS {...}` (notes, helper calls,
cost, cut length) or `<case> FAIL <reason>`; the run ends with exit code 1 on a FAIL.

## The token and the cost
Without `--stand-in` the helpers are real `claude -p` sessions on the helpers' Claude token, so a run **spends that login's Claude
Code usage** (the check at most 3 dollars of Claude Code's own cost figure; the make at most 2.5 for the script and 2.5 for the check,
5 together). `claude` never runs on the laptop. The Mac's entrypoint reads the token with `tools/real-session/claude_token.py`'s
`read_token()` (no prompt; none stored: one plain line, exit 1) and hands it to the remote function as one argument. In the container it
is written to `/home/tester/.relate-claude-token` (mode 600) and a `claude` wrapper (the pattern of
`tools/real-session/modal_machine.py`'s `WRAPPER`) reads it; it is in no argument list, log or image. Only its length is printed, and
the evidence is searched for the token and cleaned before it comes back (a hit fails the run).
`--stand-in` uses `tests/video_standin.py` as `--claude` and no token: it proves the tool and the drawing at no usage cost.

## `--case check`
Uploads the video (and transcript), plays the saved example into a team copy (it holds the signed event's length limit, "Demo video,
1-2 minutes"; `--limit-seconds` overrides) and runs `video check` with the helpers (`--cap-usd 3 --minutes 10`). Evidence:
`report.json`, `notes.md` (`0:41  R14  words  (frame)`), `frames/` and `sheets/` (the ones the notes point at), `helpers/` (prompts and
transcripts), `check-output.txt`, `run-log.txt`, `result.txt`.

## `--case make`
Plays the example (as `./try` does), serves the copy with the page server inside the container (port 8791, the example's clock),
makes a project folder, and runs: `video make` (the helper drafts the script), `video script --approve` (**a stand-in approval** by the
example's person, made by the tool), `moments`, `film --address-base http://127.0.0.1:8791/` (Chromium films the app's own screens; the
demo steps carry no page of their own, so every screen is that address), `picks`, `render --first-options` (**picks taken by
`--first-options`**, not by a person; **no voice**, so the cut carries rule 8's note) and the check on the cut with the helpers.
It also draws every template (`screen`, `screen-tilt`, `split`, `words`, `ending`, `plain`) on a real filmed clip and proves:
`draw_page.py` ran on each with the right frame count, `film_page.py` ran against the running page, Chromium read the file pictures of
the clip (the `screen` still with the clip is larger than the one with none), and `drawtext` drew with the DejaVu Serif file
(the `plain` still with words is larger than the blank one). The result is `parts/parts.json`; `evidence-notes.txt` says which ran and
which were stand-ins.
Evidence: the cut (`cut-<n>.mp4`, `.json`), `script.toml`, `moments.toml`, `film.toml`, `make/` (clips and their stills,
helpers' transcripts, `state.json`), `picks.html`, `parts/`, the check's `report.json` and `notes.md`, `step-*.txt`, `run-log.txt`.
