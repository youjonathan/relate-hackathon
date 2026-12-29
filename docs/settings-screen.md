# The Settings screen

`src/gatekeeper/app/screen-settings.js` and `screen-settings.css` (class names start with `st-`). One plain page with sections, in the app's look. Its top bar is the crumb "Settings".

## Addresses and the switch

It is the screen named `settings`. With the switch `tabs_seven` on, `#/settings` opens it and so does `#/rights` (as the section `rights`; `ctx.section` is `'rights'`, and Settings scrolls the Rights section into view once on arrival). A gear at the foot of the side bar opens it. With the switch off `#/rights` opens the Rights screen as before and `#/settings` is unknown.

## The sections

1. **What agents may do** ("What AI helpers may do" while `tabs_seven` is off; the section keeps the id `st-rights`), shown while the switch `team_calls` is on. It is the Rights screen's own reading, switches and signing (`docs/app-screens.md`, the Rights screen), hosted here: `screen-rights.js` exposes `App.rightsSection` (`mount`, `html`, `after`, `unmount`, `heading`: the screen's heading words, "What agents may do", or "What AI helpers may do" with `tabs_seven` off) and both screens draw the same lines. It reads `GET /api/rights` every 5 seconds while Settings is shown, and a press writes `POST /api/rights/drafts` and confirms with `App.signDraft`.
2. **Sky behind the app**, the switch `Sky.switchHtml()` draws (sky.js). It is pressed by click or Enter or Space through sky.js's own listener, and is remembered as before.

Tests: `tests/js/settings.test.cjs`; the Rights screen alone is in `tests/test_screen_rights.py`.

## Notes for agents (from CLAUDE.md)

- The Settings Claude check (`tools/settings-claude-check/README.md`): `/opt/miniconda3/bin/modal run tools/settings-claude-check/modal_check.py --out DIR [--size WxH] [--scale N] [--before]` takes stills of `#/settings` in headless Chromium on Modal (the tracked files of HEAD): `settings-claude.png` with Claude Code answering and `settings-none.png` with nothing connected.
