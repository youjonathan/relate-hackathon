# film-stills

Takes the pictures the launch film is recorded over, at the film's sizes, and puts two runs side by side for review.

## Run

From the repo root:

```
/opt/miniconda3/bin/python tools/film-stills/run.py OUT_DIR [--sizes 1440x900@2,1920x1080@1] [--only stills,talk,decided] [--browser PATH]
/opt/miniconda3/bin/python tools/film-stills/compare.py BEFORE_DIR AFTER_DIR OUT_DIR
```

It needs `/opt/miniconda3/bin/python` with Playwright and Pillow, and the repo's `.venv`.

## Why these sizes

The film records the app at 1440 x 900 with device scale 2 (`1440x900@2`: pictures of 2880 x 1800 px) and stages it into 1920 x 1080 frames. `1920x1080@1` is a full-HD screen: the same app laid out in a wider window. A change to a screen has to hold at both. The app draws a fixed 1440 x 900 stage (`look.css`: `html, body` are 1440 px wide), so at `1920x1080@1` the picture holds that stage in its top left corner and the rest is the page's dark background.

## run.py

For each size `WxH@S` it runs, one after another, `tools/screen-stills/stills.py` (`stills`), `tools/talk-check/check.py` (`talk`) and `tools/decided-check/check.py` (`decided`) with `--size WxH --scale S`, into `OUT_DIR/<W>x<H>@<S>/<tool>/` (its output in `OUT_DIR/<W>x<H>@<S>/<tool>.log`). `--only` picks tools. Before each tool it waits until fewer than 2 headless browsers run on this Mac, counted as `.polish/browser-count.sh` counts them (it polls inside the script). It prints one line per run and writes `OUT_DIR/index.json`: the commit, whether the tree was dirty, and for each run its size, tool, exit code, picture names and log path. It exits 0 only if every run exited 0; the pictures of a failed run are kept.

A run takes about 6 minutes for `stills`, 3 for `talk` and 1 for `decided` per size. Each tool starts its own page servers, `up` and a headless browser, stops each by process id and removes its temporary folders; `run.py` starts nothing else.

## compare.py

For every picture path present in both folders it writes `OUT_DIR/<same path>`: before on the left, after on the right, a thin gap between, each half labelled at its top ("before" or "after" and the commit from that side's `index.json`), the whole scaled down to at most 2400 px wide. `OUT_DIR/changed.txt` lists each pair as `changed` or `same` (a pixel compare) and each picture present on one side only.

## Which pictures serve which line of the film's script

| Line | Pictures |
| --- | --- |
| "It all happens here on the All-Nighter interface." | `product`, `product-event` |
| "It can take care of your research" | `research`, `research-card`, `research-open` |
| "read the judging rubric" | `event`, `event-research`, `product-event` |
| "build and test the full stack functionality" and "A end to end testing suite that makes sure your demo is ready to be presented." | `demo`, `talk-demo` |
| "assign tasks across all your team's AI agents" | `talk-waits`, `talk-after`, `helpers` |
| "One shared AI orchestrator that any teammate can talk to, who manages all your agents for you." | `talk-waits`, `talk-you`, `talk-wide`, `talk-draft` |
| the Notes line (line 13 of the script) | `notes-added` (Notes on the played example with the assistant's added lines, Talk hidden; from `tools/screen-stills/stills.py OUT_DIR`), `talk-paste-standin` (the team chat pasted in Talk; from `stills.py OUT_DIR --assistant`), and `notes-research` |
| "A powerful graph that tracks which agent is working on what, and shows you exactly how changes affect each one." | `graph`, `change` |
| "Each AI agent hears about the decision change immediately before its next steps" | `graph`, `helpers`, `change`, `new` |
| "every decision the AI made on its own can be listed, allowing you to overturn any of them" | `decided-feed`, `decided-overturned`, `decided-talk-link` |
| "a one time join code, a quick Github integrated login, or a terminal install command" | `product` (the side bar's closed "Invite a teammate" row, under Laptops); no tool takes a picture of the opened control |
| "You can feel safe knowing that All-Nighter will keep working while you dream." | the Agents screen (`#/agents`, side bar entry behind the switch `overnight`, drawn only with `orchestrator_decides` off; with it on, the helpers screen (Agents with `tabs_seven` on) shows the night): no picture row until the overnight runner's screen exists |
