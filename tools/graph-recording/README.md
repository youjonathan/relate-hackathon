# Graph screen recording

Makes two files from the app's Graph screen on the saved example (`demo/sessions/example/`), with nothing drawn by hand:

- `relate-graph-<YYYY-MM-DD>.mp4`: a 60-second screen recording, 1440 x 900, 30 frames a second, H.264, `yuv420p`;
- `relate-graph-still-<YYYY-MM-DD>.png`: one still, 1440 x 900, taken at the first moment a helper is drawn late: the light, four lit helper lines and one dark one.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/graph-recording/record.py OUT_DIR [--seconds 60] [--port N] [--check-only] [--browser PATH]
```

`OUT_DIR` is made if missing. `--seconds` is the length of the video. `--port` is the page server's port (a free one by default). `--browser` is a Chromium headless shell to launch instead of the one found in Playwright's cache. `--check-only` runs the example to the still and the checks and saves no video.

What it does, one line printed for each step:

1. plays the example (`python -m gatekeeper.session play`, at the pace set by `PACE` at the top of `record.py`) into a new folder under `$TMPDIR`;
2. starts the page server (`docs/page-data.md`) on the played copy `jonathan`, its output going to `pageserver.log` in the play folder (the path is printed), and waits for `/api/changes`;
3. opens headless Chromium at 1440 x 900 on `#/graph` (one line says which browser it launched and why) and captures it with the browser's own screencast (Chrome DevTools `Page.startScreencast`, JPEG quality 90), keeping each frame's own time;
4. takes the still, and checks that the page's lit and dark helper lines equal `/api/graph`'s for the drawn version (it counts the drawn last-step lines by their `data-helper` and `data-role` marks: `heard` is lit, `waiting` and `late` are dark) and that no label touches another label, a mark (part, task or helper), the centre card, a "shares a file" tag or "needs" text, or a line (every SVG path in the drawing area, sampled along its length, leaving out the 16 px where a line meets the label's own mark), and that none crosses the drawing area's edge, printing the count of each kind;
5. keeps recording until the last hearing has been drawn and a few seconds more, then cuts the video with `ffmpeg` from those frames, each held until the next one's time, and deletes the frame folder;
6. prints the page's console errors (there must be none) and the two file paths, stops the browser, the page server and the play by their process handles, checks they have exited, and leaves the played folder (its path is printed).

The exit code is 1 on any failed wait, console error, unequal check, label overlap, or when the events do not fit in `--seconds`; every failure is one plain line.

## What it needs
- `/opt/miniconda3/bin/python` with Playwright (the repo's `.venv` does not have it, and nothing is added to `requirements.txt`);
- a Chromium headless shell: Playwright's own when it is in `~/Library/Caches/ms-playwright/`, else the newest `chromium_headless_shell-*` there, or the one given with `--browser PATH`; with none, the tool says what to install and stops;
- `ffmpeg` and `ffprobe` in `/opt/homebrew/bin`, which also assemble the video: Playwright's own browser and video helper can be moved by the Mac's monthly tidy-up, so the tool does not depend on either;
- the repo's `.venv` and `src/`, used only through the commands it runs (`record.py` imports nothing from `src/`).

## Notes
- It is the saved example, and the failure in it is made on purpose in the example: one helper hears the change late.
- The browser's time zone is set to UTC. The example's times are stored as 11:02 UTC, so the screen reads 11:02 as the example says (the app shows times in the browser's own zone, `docs/app-screens.md`).
- The same recording every time: the video opens a fixed 7 seconds before the signing record is written by the play (taken from the play's own output, not from the page). The events the records decide land at the same second on every run: the signing at 7.0 s, the hearings at 14.0 s and 55.0 s. The events the page draws (the amber line 30 seconds after the signing, a line lighting) land within about two seconds of each other from run to run, because the page asks for new data once a second and counts its 30 seconds on its own clock. The video opens on the graph as it stands before the change, so the page has to be drawn before then; if it is not, the tool says so and exits 1.
