# change-check

Takes the stills of a change made in Talk (the New change screen merged into Talk) on the saved example, in a real browser, with stand-in tools only.

```
/opt/miniconda3/bin/python tools/change-check/stills.py OUT_DIR [--only bars] [--browser PATH] [--size WxH] [--scale N]
/opt/miniconda3/bin/modal run tools/change-check/modal_check.py --out OUT_DIR [--size WxH] [--scale N] [--only bars]   # no browser on the laptop (commit first: it sends the tracked files of HEAD only)
```

`CHANGE_CHECK_COMMIT=<rev>` makes the cloud run use another commit's source (for example `origin/main` for the before pictures, with `--only bars`); the tool's own folder always comes from HEAD. `--size`, `--scale` and the Python are as in `tools/design-check/README.md`.

The setup is the one of `tools/talk-check/` (the tool imports its helpers): the example played into a temporary copy, a helper that may record, `up`, the stand-in for Anthropic (`tests/talk_standin.py`, which answers "drop <part>" with a drafted change) and the page server with `RELATE_SWITCHES_ON=talk,questions`. No real model, no key.

Pictures (1440x900), as Jonathan:

- `change-product-bar.png` and `change-talk-bar.png`: the top bars, with no New change button (`--only bars` stops here);
- `change-empty.png`: key C on `#/talk` opens the empty block (`#/talk/change`);
- `change-dock.png`: "Drop Pins" asked in the narrow dock on `#/product`, the drafted change block under its message;
- `change-dock-end.png`: the same, scrolled to the block's end (Before the cut, Confirm);
- `change-talk.png` and `change-talk-end.png`: the same block on `#/talk` wide, top and end.

Confirm is not shot: signing needs a passkey made on the page and the owner's three commands (`tools/app-check/sign_check.py` does that). It prints one `PASS` or `FAIL` line per check, writes `stills.log`, stops everything it started by process id, removes its folders and exits 1 on any FAIL or page console error.
