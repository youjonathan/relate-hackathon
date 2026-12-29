# Decided: one line for each choice a helper makes

An AI coding helper makes many small choices while it works: which library, which shape, what to leave out. A `Decided` record is the helper's own one-line account of one choice: what it chose, why, and what it chose over. A person sees one line and can overturn it. This page is the record's shape, for the screens build that draws the feed; the command that writes it is in `docs/hooks.md` ("Logging a choice"), the read is below.

**Its class is "logged".** A helper writes it and it stands; a person sees it and may overturn it. It never counts as a person's statement and moves nothing: no sorting, no stop, no demo check and no event check reads a Decided item. (The four classes are from the person-judgment review, 4.1: person, draft, logged, checked. Said-back lines and claims are logged too.)

**The switch.** `decided` is `true` in `src/gatekeeper/app/switches.json`. With it on, Product draws the "AI decided" feed with an Overturn on each line, the change page and agents draw an Overturn on a said-back line, the Talk chat's line "Agents decided N things without a person." links "See the choice log" to `#/product`, and a helper that can say an overturn back is told the line about it (`SWITCH_DECIDED` in `hooks.py`). With it off none of these is drawn or told, and the Talk line has no link. A test of the off case uses the `decided_off` fixture in `tests/conftest.py` (with `off`, `talk` is off too) and does not rely on the file. The feed reads the record through `GET /api/decided` (`docs/page-data.md`). Until the kinds change is in force on a copy, that copy has no Decided items and the read says so ("no_kinds", below).

**A source of lines: a carried-over answer.** With the `carry_over` switch on, the ask flow writes a line when a team `always` lets a call pass instead of asking a person: `over` is `asking the team again` and `why` names the answer it rests on (`docs/rights.md`, "A team's answer carries over"). Overturning it makes the next matching call ask again.

## The kind

`kinds/team.toml` gains one kind and two links (added only; a copy made earlier takes them with the kinds upgrade `start` offers, `docs/kinds.md`).

| Kind | Fields | What it holds |
| --- | --- | --- |
| `Decided` | `chose`, `why`, `over`, `type`, `at` | one choice |

- `chose`: what was chosen. At most 120 characters, not empty.
- `why`: the reason. At most 120 characters, not empty.
- `over`: what it was chosen over. At most 120 characters; **may be empty** (a choice with no named alternative).
- `type`: `choice` or `left out`.
- `at`: the time, set by the gatekeeper as `Heard`'s and `SaidBack`'s are (UTC, `2026-12-05T18:04:09Z`), never by the helper.

Each text goes through the one cleaner, `saidback.clean` (control characters, line and paragraph separators and direction marks become spaces, runs of white space collapse, the ends are cut), and is then counted: the limit is on the cleaned text. The limits are checked by the command, not by the kinds file.

**Left out** is its own type of Decided line, for anything a helper made smaller than what was asked: a feature it skipped, a case it did not handle, a check it did not run. In a left-out line `chose` says what was left out, `why` says why, and `over` may say what was asked. Left-out lines sort first, because they are the ones a person most wants to reverse.

## The links

| Link | From | To | Meaning |
| --- | --- | --- | --- |
| `DECIDED` | Agent | Decided | the helper whose choice it is; the session's main Agent, or the talk box's own Agent (`agent-<copy>-talkbox`) |
| `ABOUT` | Decided | Work | the task the helper was on; made only when the helper has a task (its latest `claim`) |

A Decided item with no `ABOUT` link is a choice made before any task was taken; the feed shows it with no task. A line written again under a later task is the same item (see the id, below) and gains a second `ABOUT` link; the read shows the latest task.

## Who writes it

Only a helper, through the hook command `python -m gatekeeper.hooks decide` (`docs/hooks.md`, "Logging a choice"), or the talk box, through `decided.record` ("Writing from code", below). The laptop's one helper identity signs it, as it signs claims and said-back lines, so a record can show which laptop wrote it and not which helper on that laptop. **A person never writes one**: no screen, statement or signed change makes a Decided item, and the kinds file does not list it under `[signed]` (that table is what no slip can grant; a helper's slip grants this). The helper's slip must hold `add Decided (chose, why, over, type, at)`, `link Agent DECIDED Decided` and `link Decided ABOUT Work`; without them, or without the kinds, the command refuses with one plain line and the hooks do not mention it.

The id is `decided-<copy name>-<16 hex>`, worked out from the helper's Agent and the type and the cleaned texts, so the same line written twice by the same helper is one line (the second run prints that it is already recorded, exits 0 and adds nothing). `decide` refuses, with one plain line and nothing written, when the session it finds has no Agent in the record yet (the running gatekeeper is asked first). The command:

```
python -m gatekeeper.hooks decide --copy DIR --chose "..." --why "..." [--over "..."] [--left-out] [--session S] [--folder F]
```

**Code cannot make a helper log a choice.** The hooks only state that the command exists; `start`'s standing sentence for the team's instruction file asks for it. A Work that changed files and has no Decided item shows as "no choices logged" in the read, which is itself worth a look.

## Writing from code

```python
decided.record(copy_dir, agent_id, chose, why, over="", left_out=False, work_id=None) -> str
```

For code that logs its own choices, such as the talk box. It goes through the running `up` as the laptop's helper identity, with exactly the rules of `hooks decide`: the one cleaner, the 120-character limits after cleaning, empty `chose` or `why` refused, the same id (`decided-<copy>-<16 hex>` from the Agent, the type and the cleaned texts), and the same answers. It returns the line the command prints (`Recorded the choice: ... (2 of 2 steps accepted)`, or the "already recorded" and "now also linked" lines) and raises `decided.DecidedError` with one plain line, writing nothing, when `up` is not running, when the Agent is not in the graph, when the copy's kinds or the slip `up` holds lack the Decided lines, or when `work_id` is given and that Work is not in the graph. It writes `DECIDED` from the Agent, and `ABOUT` to `work_id` only when one is given. The Agent needs no `Session` record; it only has to exist, and it has to be this copy's own: before anything is written `record` refuses an `agent_id` that is empty, not text, or is not `agent-<this copy>-` followed by letters and digits only (the rule every id made on a copy follows). So an Agent another laptop made, such as its `agent-<other>-talkbox`, that arrived by sync is refused too, and so is one from a copy whose name starts with this copy's (on copy `mac`, `agent-mac-b-talkbox` from copy `mac-b`). It checks that the Agent exists even when the running `up` is too old to say, by reading the record, and writes nothing when it is missing. Its refusals use the command's own words, except three that the command has no equivalent for. The talk box has no session, so where the command says the helper "is not in the team's record yet (no hook has run for session ...)", `record` says "The Agent <id> is not in the team's record, so no choice was recorded."; it also has the line for an Agent that is not this copy's ("The Agent <id> is not one of this copy's Agents (its id is agent-<copy>- and then letters and digits only), so no choice was recorded.") and "<folder> is not a copy folder", and the command has neither. Where `up` is not running, both the command and `decided.record` say "All-Nighter is not running, so the choice was not recorded."

The talk box's case: its Agent has the id `agent-<copy>-talkbox` and `tool` "talk box" and the talk box makes it once with `decided.talkbox_agent`, then writes its own lines:

```python
decided.talkbox_agent(copy_dir) -> str   # "agent-<copy>-talkbox"; adds the Agent (name "talk box", tool "talk box") through the running `up`
agent = decided.talkbox_agent(copy_dir)
decided.record(copy_dir, agent, "Answered in the box, not a new page", "The question was one line")
```

`talkbox_agent` finds the copy and talks to `up` as `record` does. The Agent already being there counts as success, so it can be called at every start, and two calls at once both return the id with one Agent in the graph. It raises `decided.DecidedError` with one plain line when `<folder> is not a copy folder`, when `up` is not running ("All-Nighter is not running, so the talk box's Agent was not added."), when the gatekeeper does not answer in time, or when it refuses ("All-Nighter did not take the talk box's Agent: <headline>: <reason>", for example a helper slip without `add Agent (name, tool)`).

The talk box's Agent is no helper: every read that lists helpers or counts who has heard a version (the sorting, the helpers table, the "N of M have heard" counts, the Graph) leaves out Agents whose tool is "talk box", as it does the crew's (`sorting.NON_HELPER_TOOLS`).

The read shows the talk box's lines with this copy as the laptop (`helper.laptop`), as it does for any id that is this copy's Agent prefix and then letters and digits only; an Agent id that is neither `agent-<copy>-<16 hex>`, `agent-<copy>-talkbox` nor this copy's shows `unknown`. `hooks decide` and `record` do the same steps and produce the same ids and lines (a test holds them to it).

## The order

Left out first, then the rest; inside each group the newest first (`at` descending, then the id). The read returns them in this order, so the feed need not sort.

## The read the feed uses

```
python -m gatekeeper.decided DIR [--since ISO] [--json] [--show-query]
```

In code: `gatekeeper.decided.show(copy_dir, since=None) -> dict` (raises `decided.DecidedError` with a plain message). It is read-only, takes no copy lock, works while `up` runs and reads the graph through Relate's read-only server (`pagedata.ReadOnlyConnection`), the way `python -m gatekeeper.sessions` does. `--since` is a UTC time such as `2026-12-05T18:00:00Z` and keeps the Decided items, and the "no choices logged" works, whose time is that or later. Without `--json` it prints one line per item, then one line per work with no choice logged. Exit 0, or 1 with one plain line (`error: ...`, no usage text) on a bad or unknown argument or a copy that cannot be read.

The JSON (`--json`, and what `show` returns):

```json
{
  "copy": "laptop",
  "since": null,
  "count": 2,
  "left_out": 1,
  "decided": [
    {"id": "decided-laptop-0123456789abcdef",
     "type": "left out",
     "chose": "Left out the phone badge",
     "why": "Copies sync by pairing only",
     "over": "Copies sync by pairing and phone badge",
     "at": "2026-12-05T18:04:09Z",
     "helper": {"agent": "agent-laptop-89abcdef01234567", "name": "project 1a2b3c4d",
                "program": "claude-code", "laptop": "laptop"},
     "task": {"work": "work-laptop-1a2b3c4d", "title": "laptop link pairing"}}
  ],
  "no_choices_logged": [
    {"work": "work-laptop-5e6f7a8b", "title": "pins", "at": "2026-12-05T17:40:00Z", "files": 3,
     "helper": {"agent": "agent-laptop-89abcdef01234567", "name": "project 1a2b3c4d",
                "program": "claude-code", "laptop": "laptop"}}
  ],
  "note": "..."
}
```

- `decided` is in the order above. `task` is `null` when there is no `ABOUT` link. `over` is `""` when empty. `helper.laptop` is the copy that made the Agent (its id is `agent-<copy>-<16 hex>`), `helper.program` the Agent's tool (`claude-code` or `codex`).
- `no_choices_logged`: each Work that has at least one `CHANGED` file and no Decided item `ABOUT` it, newest first, with the number of files and a helper that took it (`helper` is `null` when no Agent took the work, so such a work is still listed).
- `count` is the length of `decided`, `left_out` how many of them are left out.
- **How Product draws it.** A left-out line carries the tag "Left out" and its `chose` as written (no "Left out:" in the words). A line's helper reads as a name: the Agent's name, else the helpers list's name for that Agent, else the program (`Claude Code`, `Codex`), else "an agent"; a bare id such as "helper 450acfb1" is never shown. With no task the line leaves "no task" out. The works in `no_choices_logged` are one quiet list under "Work with no choice logged", one row each in four columns (part, helper, files, time). Overturn is a button (`.btn sm`), as are its Confirm and Cancel.
- With `--show-query` the object also has `queries` (the Cypher of each read, by name).
- A copy whose kinds in force have no `Decided` gives `"no_kinds": true`, empty lists and `count` 0 (exit 0); the feed shows nothing for it rather than an error.

## Overturn

**Overturn** is a person's click on a line a helper wrote (a `Decided` choice or a `SaidBack` line), with the words of what the person wants instead. The helper hears it at its next step.

**Its class is "person".** Only a person's signed statement writes one; a helper never does, and no slip line grants it.

**The kind and links** (`kinds/team.toml`, added only): the kind `Overturn` (`at`, `words`), the link `OVERTURNS` from Overturn to the line it overturns, and `RECORDED_BY` gains Overturn to Person. `Overturn` and its two links are in `[signed]`. `OVERTURNS` holds the pairs Overturn to SaidBack and Overturn to Decided (the second is also a signed link).

**The statement** (`person_statement`, beside `event`, `answers` and `judgment`; `event.build_overturn` makes it): keys exactly `what` (`overturn`), `person`, `copy`, `overturn` (`overturn-<copy>-` and then letters and digits, free in the graph), `target` (the id of a Decided item or a SaidBack item: it starts with `decided-` or `saidback-`) and `words` (what the person wants instead: 1 to 300 characters, one line, no control character). It writes the Overturn (`at` from the record), `OVERTURNS` the target, the Person (added if absent) and `RECORDED_BY`, in one transaction. A person may overturn a line again: the read shows the newest overturn.

**Every check** is the judgment's (`docs/judgment.md`, "Every check"), in the same order: the carrier key and slip; the copy's kinds; the parse and the statement's `copy`; a signer whose newest slip holds a passkey or GitHub key ("a helper cannot sign an overturn"); the statement's `person` is the signer; the credential and the signature; and the graph step: the id is free and carries the copy's name, and the target is present, of the kind its id says. A target this copy does not hold but refused when it arrived (a Refusal whose `target_id` is that id) is not a reason to hold a person's overturn: it is taken, with no `OVERTURNS` link; replay at start and `rebuild` agree. An id neither held nor refused here is refused, and a record whose writer had read records this copy has not waits by its signed `seen`. A refused overturn is not pointed at its target, so it never makes the target look refused.

**A copy without the `Decided` kind** (one made before it) takes an Overturn of a SaidBack and refuses one of a Decided in one plain line before any passkey ("this copy has no Decided kind (the helpers' choice log arrives with the listeners build), so it cannot take an overturn of a Decided line"). A copy whose kinds lack `Overturn` refuses either in the usual one line and takes it after `kinds-upgrade`.

**The draft** is `POST /api/overturns/drafts` (`docs/app-writes.md`), signed through `/api/drafts/<id>/challenge` and `/sign` like a judgment draft.

**The reads.** `GET /api/decided` gives each Decided item an `overturned` (`{"id", "words", "by", "at"}` of its newest Overturn, or `null`; with `"said_back"`, the helper's one line about it ("It said back: ..."), only when the helper recorded one with `say-back --overturn`, `docs/hooks.md`, "An overturn"); `GET /api/helpers` and `GET /api/changes/<id>` give each said-back line `said_id` and `said_overturned` (`docs/page-data.md`).

**The helper hears it** at its next step (the listeners build; `docs/hooks.md`, "An overturn"). Each line the helper has not been told an overturn of is told once, as facts, for its newest untold overturn only (with "This replaces Jonathan's earlier overturn at HH:MM." when it was told an earlier one): who overturned it and when (local time, HH:MM), the helper's own line quoted and cut short, and the person's words word for word on their own marked line. It goes in the same added context as unheard versions (newest first, the same size limits), in every mode except `record`. It is kept in the session's state, so it is told once; **no graph record is written for it** (a helper's Heard record is for versions only). The running `up` answers it in the `start` and `unheard` reads (`docs/always-on.md`); a copy whose kinds lack `Overturn` or its `OVERTURNS` pairs tells nothing. The talk box's own answer to a helper's question (the `Decided` line `talk_answers` writes, `DECIDED_IN` the question's turn; `docs/talk.md`, "Talk answers") is told the same way, to the helper that asked and to no other.

## Where it comes from

`Relate Person Judgment Review (Fable) 2026-12-05`, section 4.5 ("One line for everything an AI decides") and builder brief B: the decided line with its left-out type and the hook command (this build), and Product's "AI decided" feed with Overturn (the screens build, which reads this page).

## Notes for agents (from CLAUDE.md)

- `python -m gatekeeper.decided DIR [--since ISO] [--json] [--show-query]`: the choices helpers logged, left out first then newest, and each piece of work that changed files with no choice logged; read-only through Relate's read-only server, no lock, works while `up` runs; `--json` is what the app's feed reads (`docs/decided.md`).
