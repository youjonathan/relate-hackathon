# Talk who check

Pictures of the Talk dock's foot, in a real browser, with Claude Code connected ("claude": page server started with `--claude-code`, `claude` answered by `tests/claude_standin.py`) and with nothing connected ("none"). Each state is taken as the docked panel on `#/product` and wide on `#/talk`: `claude-panel.png`, `claude-wide.png`, `none-panel.png`, `none-wide.png`, each with a `-foot.png` crop, plus `stills.json` and `stills.log`.

- `/opt/miniconda3/bin/modal run tools/talk-who-check/modal_check.py --out DIR [--expect answer|none-yet]`: runs it on Modal on the tracked files of HEAD, or of `TALK_WHO_COMMIT=<rev>` (for the picture before, `TALK_WHO_COMMIT=origin/main ... --expect none-yet`). No browser runs on the laptop.
- `python tools/talk-who-check/stills.py OUT_DIR [--expect ...] [--browser PATH]`: runs it where it stands (a Python with Playwright and a `.venv` from `./setup`).

`--expect answer` passes when the claude state says "Answering: your Claude Code" and the none state shows the feed's own cannot_ask line with no second none line (Talk cannot ask there); `--expect none-yet` passes when neither line is there. Exit 1 on a FAIL, a page console error or any failure.
