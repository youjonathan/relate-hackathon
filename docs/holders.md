# No part taken twice

Switch `no_double_take` in `src/gatekeeper/app/switches.json` (on). A test of its off case uses the `no_double_take_off` fixture in `tests/conftest.py`; `RELATE_SWITCHES_ON=no_double_take` turns it on for one run. With it off a claim is recorded as it always was, `up` starts no new thread and nothing a person sees changes.

## Who holds a part

A helper holds a part from its claim (`python -m gatekeeper.hooks claim`: a Work it TOOK that SERVES the part) until one of these:

- it takes another task (its newest Work is what it holds);
- its session ends: the `SessionEnd` hook records `Ended` (any laptop's copy sees it after a sync);
- a person ends its listing (`ENDED_BY`, for a listed helper);
- its program's process is gone, on the laptop where it claimed.

Only an Agent with a session record (the hooks registered it) or a person's listing is a holder. An inner helper shares its session's Work and is never a holder of its own. The read is `holders.py` (`holders`, `read`), one walk over the graph through Relate's read-only server; `python -m gatekeeper.holders DIR [--json]` prints the parts held now.

**Never silence.** A helper's busy mark is renewed only at the start and end of a tool call, so a helper inside one long call (a test run, which the All-Nighter allows 20 minutes by default and up to 60) says nothing for that long. No silence limit is used at all: neither the busy mark (`BUSY_STALE`), nor the time since the claim, nor any heartbeat frees a part.

**The process check.** The session-start hook keeps the session's program process (id and start time) in `<copy>/holders/<agent key>.json` on this laptop (never synced): from the hook's parent process up, the first that is not a shell or the launcher (`sh`, `bash`, `zsh`, `sandbox-exec`, `env`...), which is Claude Code's or Codex's own process, since the program runs that hook itself. A claim fills it in only when nothing is kept, and then only with a known helper program (`claude`, `node`, `codex`, `opencode`, `bun`, `deno`), never a wrapper the helper ran the claim through (`make`, `uv run`), which exits at once. The claim also keeps the branch its folder was on. The holder is gone only when that process is certainly not running (no such process, or a zombie), or its id now belongs to a process that started later (`ps` is read with `TZ=UTC`, so two time zones never differ). A process that cannot be looked at is not gone. A holder with no kept process (another laptop's, or a sandbox that kept the hook from writing the file) is gone only when the record says so. An All-Nighter helper whose run says it is not running, or whose process group is gone (`runner.stale_sessions`), counts as gone too.

## A claim turned away

Before `claim` records a task on a part, `claimcheck.check` reads the part's holders. It asks the running `up` (the socket op `holders`, on `up`'s own connection), so a claim starts no Relate read-only server of its own: an All-Nighter run claims its parts one after another, and that start would delay every helper after the first. With `up` down (or too old to know the op) it reads through the read-only server instead. When another live helper holds it, the claim is turned away: nothing is recorded as work, the command exits 1, and the helper reads one statement:

```
error: "History" is already taken: emma-claude 1a2b3c4d on laptop laptop has held it since 10:02, so your task was not recorded. The next part ready is "Account sign-in" (choice-laptop-accountsignin). To take it, run: ... claim --copy ... --choice choice-laptop-accountsignin "task title"
```

or, with no part ready, `No other part is ready now; ask your person before you take one.` The next part is the one runner-next would give this laptop (`overnight/takenext.py`, read only, no Handout written): a part handed to this laptop first, then the first open leaf part in the plan's order, one whose needs are all merged.

The turn-away is one line in the plan's record: a `Decided` by the turned-away helper, `Left "<part>" to <holder>` because `held since 10:02; the claim was turned away`, shown in the "AI decided" feed. It is written only when the copy's kinds and this laptop's slip allow choices, and never noted while `up` is down (the statement is still shown: the graph can be read without `up`).

A claim whose check cannot read the graph goes on as before: the check never blocks work on an error.

## A holder that has gone lets go

Two places free a gone holder and give its part back:

- **At a claim.** The check frees each holder of this laptop whose process is gone (it writes the `Ended` the holder's own `SessionEnd` would have written, same ids), then the claim goes on.
- **`up`, every 60 seconds** (`holders.EVERY_SECONDS`; thread `gatekeeper-letgo`, only with the switch on): the same for every holder of this laptop, and also for holders whose session the record says ended (since an hour before this `up` started, so turning the switch on writes no notes for old sessions).

With the `Ended` in the record every copy agrees the part is free: the plan's `taken_by` (`overnight/plan.py`) no longer names it, runner-next can give it out, and the next claim takes it.

**The state note** (`holdernote.py`). Once per holder and part, the program writes what the record knows as `.given-back/<part id>.md`, committed on the branch the holder's working folder was on when it claimed the part (never the branch checked out there now): the part, who held it and since when, why it let go, the branch, its last commit, the last test result (the All-Nighter's result for that helper, else a demo test recorded on that commit, else "none recorded") and the files the task changed. The commit is made with git's plumbing on top of the branch's tip; no file is checked out and no repository hook runs. When the branch is checked out in a worktree, that worktree gets the same file and index entry, so it shows nothing changed. It never writes on `main`, `master`, the remote's default branch, an All-Nighter run's `overnight/...` branch (the run commits, checks and sums up its own) or a detached head, nor when no branch was kept: the note is then kept in `<copy>/holders/notes/` on this laptop. The done list is `<copy>/holders/given-back.json` (trimmed by time); one give-back runs at a time (`given-back.lock`). A copy whose kinds or slip cannot record an `Ended` is asked once and not every minute after.

`holdernote.py` knows nothing of claims, so another give-back (a person taking a part back, a queue step) can use `note_text` and `write_on_branch` as they are.

## A person's hand-out still decides

A part a person handed to a laptop (a Handout in force whose `by` is a person) may be taken by a helper of that laptop whoever holds it on another laptop; a helper of any other laptop is turned away from it, with `Jonathan handed "History" to laptop cloud, so your task was not recorded.` The old holder is not stopped mid-step: it finishes its step, as before, and any new claim it makes on the part is turned away. A program's Handout (runner-next's) does not override a live holder.

## What it cannot stop

- **Two copies apart.** Each copy sees only its own claim until they swap records, so both are recorded.
- **Helpers without hooks.** A listed helper's Work is written by a person's statement, not by a claim, and an OpenCode helper on a laptop with no plugin runs no check. A listed helper holds its part until the person ends the listing, so a forgotten listing turns other claims away; end it from the Agents screen.
- **Two claims at one moment** on one laptop: both read before either is written.

Then the part is held by two. `python -m gatekeeper.holders DIR` shows it, and the Agents screen's "2 agents on this part" mark gets one line under it (`working_why` in `GET /api/agents`, only with the switch on), from `holders.why_two`:

- two laptops: `emma-claude (laptop) and matthew-codex-1 (cloud) took it on two laptops whose copies had not swapped records yet, so neither claim could be turned away.`
- a listed helper: `jonathan-opencode (laptop) was listed by a person and runs no claim check, so nothing turned the second take away.`
- else: `Both took it before either claim was checked (the check was off, or both claimed at the same moment).`

## Tests

`tests/test_no_double_take.py`: the reads, the one line, the process check, the note on a branch, and end to end with real `up`, hooks and claims: a second claim turned away and offered the next part, the switch off, an ended session's part given back with its note, a holder whose program is gone, a holder inside a 25-minute stand-in test call that is not freed, `up` letting go by itself (`RELATE_HOLDERS_EVERY`, tests only), two copies apart shown as held by two, and a person's hand-out.

## Notes for agents (from CLAUDE.md)

- No part taken twice (`docs/holders.md`, switch `no_double_take`): `src/gatekeeper/holders.py` (who holds each part, the process check, `why_two`, `python -m gatekeeper.holders`), `claimcheck.py` (the claim check `hooks.claim` runs, the statement, the turn-away's `Decided` line) and `holdernote.py` (the `Ended` for a gone holder and the state note on its branch; small and claim-free, for any other give-back to reuse); tests `tests/test_no_double_take.py`.

### The no-double-take switch
`no_double_take` in `src/gatekeeper/app/switches.json` is `true`; a test of its off case uses the `no_double_take_off` fixture in `tests/conftest.py`, and `RELATE_SWITCHES_ON=no_double_take` turns it on for one run (`docs/holders.md`). With it on, `hooks.claim` asks `claimcheck.check` first: a claim on a part another live helper holds is turned away (exit 1, nothing recorded as work; the helper hears who holds it and since when and the next ready part from `overnight/takenext.py`; one `Decided` line by the turned-away helper is the record), a person's Handout in force decides who may take a part, and a holder of this laptop whose program's process is gone (kept per claim in `<copy>/holders/`, never synced) is freed with an `Ended`. `up`'s `gatekeeper-letgo` thread looks every 60 seconds (`RELATE_HOLDERS_EVERY`, tests only) and gives each gone holder's part back with a state note committed on its branch as `.given-back/<part id>.md` (`giveback.py`, never on main, master or the remote's default). Silence never frees a part. `python -m gatekeeper.holders DIR [--json]` lists the parts held now and, for a part held by two, the one line that says why (`holders.why_two`; also `working_why` on the Agents screen). Tests: `tests/test_no_double_take.py`. With it off nothing changes.
