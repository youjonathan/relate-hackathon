# A fresh helper for the next part

Switch `fresh_helper` in `src/gatekeeper/app/switches.json` (`true`); a test of its off case uses the `fresh_helper_off` fixture in `tests/conftest.py`. With it off nothing in this page happens.

One Agent is one helper session. A helper that has carried too many parts, or whose conversation is too full, gets no new part: the next part goes to a fresh helper under the same sign-in, which starts from the last part's note. Files first still picks the sign-in (`overnight/takenext.py`, `handout.assign`); this switch decides which helper of the sign-in takes the part, at the moment the hand-off is heard.

## When a helper is tired

`freshhelper.tired` answers for one Agent. It is tired when it has Work on at least `parts` distinct parts (default 3: the fourth goes to a fresh helper), or when its conversation is fuller than `percent` (default 60: 61 is tired, 60 is not). When both hold, the answer is "parts". A helper with no fullness reading is decided by the count alone, and the answer says so (`count_only`).

The two settings are in `<kit home>/fresh-helper.json` (the folder `signins.json` lives in; never synced, never committed):

```
python -m gatekeeper.freshhelper set --home DIR [--parts 1..20] [--percent 10..95]
python -m gatekeeper.freshhelper show --home DIR
```

A value out of range is refused in one plain line and nothing is written; a missing or bad file gives the defaults.

## Where fullness comes from

Only Claude Code's status line says how full a conversation is. It writes `{"at", "used_percent"}` to `<copy>/context/<agent id>.json` (folder mode 700, file mode 600, never synced). The status line is installed only with the switch `room` on (`docs/hooks.md`, "The status line"), so with `room` off every helper is count-only. Codex and OpenCode have no such reading and are always count-only. A reading older than 12 hours, or one that is not a number from 0 to 100, is not used. Both helper-owned files (this one and `fresh-helper.json`) are read as `codexwake.read_json_file` reads a state file: only a regular file (never a named pipe or a link), at most its size cap, so a pipe in place of a file gives no reading and never hangs `up`. With `fresh_helper` on the status line also writes this file, made without importing `hooks` (`freshhelper.agent_id_of` is the id `hooks.agent_item_id` gives), and the line it prints and `claude-room.json` are the same as with the switch off.

## What changes

- **Hearing.** A tired helper hears no hand-off, except one a person's tap named it for ("Who takes <part>?": a person's choice stands). Another helper of the same laptop, and of the same sign-in when the hand-off names one, hears it; so does a new session at its first step.
- **The fresh helper's line.** The usual hand-off line, then one fixed sentence naming the tired helper it was passed over for and the note's path and branch (made from the record only, never the note's text). A hand-off that carries a give-back keeps its own line (`giveback.carry_line`). With no note, the usual line only. Only a tired helper that is still live (no `Ended` record, no ended listing, and its program not known to be gone: `holders.gone_reason`, the rule a held part is freed by) and is a helper of its own (a session record or a person's listing; an inner helper never hears a hand-off, so it is passed over for nobody) and would otherwise have heard the hand-off counts as passed over: same laptop, under the hand-off's sign-in (or under none), not yet heard it, not excluded by a tap. When several were passed over, the one with the newest Work is named. A read that fails (a copy whose kinds lack `SignIn`, say) gives an empty set and never silences hearing; the sign-in read is made only where the kinds hold `SignIn`. One query counts the parts of every helper of the laptop (`freshhelper.tired_all`), and the hook passes the helper's own answer to the hearing so it is made once.
- **The tired helper's line.** One line, once per session, at its next step: how many parts it has carried, counted as distinct parts of the session (or how full its conversation is) and that new parts go to a fresh helper under the same sign-in; with `count_only` it adds that fullness could not be read. "Once" is kept by `<copy>/context/<agent id>.told` (mode 600, never synced). An inner helper never sees it.
- **A turned-away claim.** `claimcheck.next_part` names no next ready part for a tired helper, and the turn-away line says so in its own words: new parts go to a fresh helper under the same sign-in (`freshhelper.TURNED_AWAY`). Whether the helper is tired comes from the parts count the claim's own read already holds (`claimcheck.facts` adds `carried` with the switch on), so no second read-only server is started with `up` running.

## The overnight run

The runner already starts a new session for every part, so it needs no change.

## The per-part report

`freshhelper.last_report` gives the note a fresh helper starts from. Today it is the newest give-back note the Agent gave; the per-part report record of the sibling build `part-reports` feeds it there later.

## What stays off

No helper is stopped or ended, and a part a helper already holds stays with it. Nothing is read or written with the switch off. The status line is not installed by this switch.

## Notes for agents (from CLAUDE.md)

- A fresh helper for the next part (`docs/fresh-helper.md`, switch `fresh_helper`): `src/gatekeeper/freshhelper.py` (the two settings and `python -m gatekeeper.freshhelper set|show --home`, the count of parts an Agent carries, the fullness reading the status line writes, `tired`, `last_report`, the line templates and the `.told` mark); it is read by `handoutheard.handouts_to` (who hears a hand-off), `hooks.py` (`Run.tired_news`, the tired helper's one line) and `claimcheck.next_part`; tests `tests/test_fresh_helper.py` and `tests/test_fresh_helper_hearing.py`.

### The fresh_helper switch
`fresh_helper` in `src/gatekeeper/app/switches.json` is `true`; tests never edit the file; a test of its off case uses the `fresh_helper_off` fixture in `tests/conftest.py` (`docs/fresh-helper.md`). With it on, a helper that has carried `parts` parts (default 3) or whose conversation is past `percent` full (default 60, from the Claude Code status line, which is installed only with the `room` switch on; with `room` off, and for Codex and OpenCode, the count alone decides) hears no hand-off, unless a person's tap named it; another helper of the laptop and sign-in hears it, with one sentence naming the tired helper's last note (`freshhelper.fresh_line`). The tired helper sees one line once per session (`<copy>/context/<agent id>.told`; an inner helper never) and `claimcheck.next_part` names no next part for it. The settings are in `<kit home>/fresh-helper.json` (`python -m gatekeeper.freshhelper set|show --home`). The overnight runner already starts a new session per part. Tests: `tests/test_fresh_helper.py`, `tests/test_fresh_helper_hearing.py`. With it off nothing changes.
