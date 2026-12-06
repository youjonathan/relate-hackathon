# A listed helper

The kit hears an AI helper through hooks, and only Claude Code and Codex have them (`hooks.PROGRAMS`, `docs/hooks.md`). A helper of any other program, OpenCode for one, cannot hear a change and cannot write a record: it has no key, so nothing in the graph can honestly say it heard, said back, noted a thing or took a task. A **listing** is how it still shows up: a person lists it, in one signed record, with its one task. The screens show it as "Cannot hear", and the read says who listed it.

## The statement

`what` is `list-helper`; the keys are exactly `person`, `copy`, `agent`, `name`, `program`, `work`, `title` and `part`. It is signed by a person with the passkey or GitHub key in their slip, as the overturn and the judgment are (`docs/judgment.md`, "Every check"), and carried by the record action `person_statement`.

- `agent` is the new Agent's id: `agent-<copy>-listed<letters and digits>`.
- `name` is the Agent's name: one word of 1 to 40 lowercase letters, digits and hyphens (`maya-opencode`).
- `program` is the Agent's `tool`, in the property the hooks write: lowercase letters and digits with single hyphens (`opencode`).
- `work` is the new Work's id (`work-<copy>-...`) and `title` its title, one line of at most 200 characters.
- `part` is the Choice the Work serves.

It writes, in one transaction: the Agent (`name`, `tool`), its Work (`title`, `at`), `TOOK` from the Agent to the Work, `SERVES` from the Work to the part, the Person (added if absent) and the signed link `LISTED_BY` from the Agent to that Person. The kinds are the existing ones, and `LISTED_BY` is the new pair ([kinds.md](kinds.md)).

## The command

```
python -m gatekeeper list-helper DIR --person Maya --name maya-opencode --program opencode --task "Reminders" --part choice-laptop-reminders
```

It makes the statement, runs every check below against the copy's graph and saves the unsigned text to `DIR/drafts/<agent id>.json`, printing the exact text. Nothing signs at the command line: the person confirms the draft as any person's draft is confirmed (`POST /api/drafts/<agent id>/challenge`, then `/sign`; `docs/app-writes.md`). The AI helpers screen shows each draft as a row (below). No screen starts a listing: the command writes the draft.

## Confirming a listing in the app

`GET /api/listings` gives each pending listing: the draft files `DIR/drafts/agent-*.json`, checked against the copy's graph with the same checks as the command, one row each with `id`, `name`, `program`, `task`, `part`, `part_title`, `laptop`, `person`, the exact `statement` and `problem` (why it cannot be confirmed now, in plain words, else `null`). A draft whose helper is already listed is not shown. The AI helpers screen shows a row for each: "Listing of maya-opencode waiting for Maya", what confirming records, a "Confirm" button and a "Drop" button (`docs/app-screens.md`). The screens never say "sign".

- **A draft on disk does nothing.** Nothing is recorded, no helper appears and the change log does not move until the named person confirms it with their passkey, through the existing draft route (`/api/drafts/<id>/challenge`, then `/sign`, the same `App.signDraft` the Event and Demo screens use).
- **A draft that no longer fits cannot be confirmed.** The part has left the current version ("part “Reminders” is not in the current version, so a task cannot be listed under it"), the name is taken by then ("a helper named maya-opencode is already here, so that name cannot be listed: choose another name"), or the draft names another person than the one confirming on this laptop ("This listing is for Theo, but Maya is the person confirming on this laptop, so only Theo can confirm it here."): the row says so, shows no working Confirm, and the challenge route refuses with the same words (409).
- **Drop** is `POST /api/drafts/<agent id>/drop`: it deletes that draft file and nothing else (a listing draft only; any other id answers 404). It records nothing.

## The rules

Each is checked before anything is written, and a refused listing writes nothing.

- **Only a program without hooks is listed.** "Which programs have hooks" is `hooks.PROGRAMS` in `hooks.py`; the screens' `HOOKED_PROGRAMS` in `app.js` is its mirror and a test keeps them equal. A Claude Code or Codex listing is refused: "Claude Code has hooks, so a person cannot list a Claude Code helper: set up hooks for it instead (./start and ./join install them) and it hears for itself." A program named `crew` is refused too (those Agents belong to the research crew).
- **A listed name is one no Agent holds.** "a helper named maya-opencode is already here, so that name cannot be listed: choose another name".
- **The part is in the current version.** A Choice live under a current version (`sorting.live_under`); otherwise "there is no part ... here" or "part ... is not in the current version, so a task cannot be listed under it".
- **The signer is a person** whose slip holds a passkey or GitHub key, and the statement names the signer and the copy: "a helper cannot sign a listing".

## A hook session never writes to a listed Agent

Two things hold by form, and two by refusal.

1. **The id.** A hook session's Agent id is `agent-<copy>-` and 16 hexadecimal digits. A listed Agent's id has a suffix beginning `listed`, which is not hexadecimal, so no hook session id can equal one. The gatekeeper refuses any helper's `add_item` of an Agent whose id has that form ("an id that begins agent-<copy>-listed is a listed helper's: only a person's signed listing makes one, so no helper can add it").
2. **The name.** A hook session's Agent name always holds a space (`hooks.agent_name`: "<folder> <session>", and a name that would be one word gets "session " in front), and a listed name never does. So a hook session's name is never a listed helper's name, and no numbering of names is needed.
3. **The links.** A `HEARD`, `SAID`, `NOTED` or `TOOK` link from a listed Agent is refused by the store, for a local request and for a record arriving from another copy: "<agent> is a helper a person listed: it has no hooks and cannot hear, so nothing is recorded as coming from it (HEARD is refused)". So no Heard, SaidBack, note or Work can be added for it. The Work its listing wrote is the only one it has.
4. **The key.** A listed helper has no key in `keys/`, no slip and no record of its own.

## Counts

A listed helper's `tool` is its program, which is never in `hooks.PROGRAMS`, so the screens treat it as any helper whose program has no hooks: "Cannot hear", never "Not heard yet" or late, and out of "waiting" in the lead line, the Product count and the top-bar count (`docs/app-screens.md`). Nothing is ever sent to it. The Python counts agree: `./try` prints it in its own CANNOT HEAR section ("maya-opencode: All-Nighter has no hooks for OpenCode, so it cannot hear.") and its NOT HEARD section leaves it out, and the coverage words say "4 of 5 have heard version 2; 1 cannot hear" (`pagedata.cannot_hear`, mirrored in `web/answers/pagedata.js`; a listed helper's program is never in `hooks.PROGRAMS`, so the program alone decides it).

## The read

`GET /api/helpers` (`PageData.helpers`, and `web/answers/pagedata.js`) gives each helper `listed_by`: the name of the Person who listed it, or `null`. A copy whose kinds lack `LISTED_BY` gives `null` for every helper.

## A copy without `LISTED_BY`

A copy whose kinds file lacks `LISTED_BY` takes a listing record as it takes any record that needs a link its kinds do not allow: it is refused ("the change is not valid here": "this copy's kinds allow no LISTED_BY from Agent to Person, so it cannot take a listed helper; make the copy again with the team's current kinds file (docs/kinds.md)."), a Refusal is logged in the graph, the read position moves on and nothing of the listing (no Agent, no Work, no link) is shown. The copy does not crash and takes every other record. The newer kinds are an added-only upgrade (`kinds-upgrade`). The page's helpers read shows `listed_by` as `null` for every helper on such a copy.

## Ending a listing

Ending a listing that is already confirmed is not built. An overturn is a person overruling a line a helper wrote, so it does not fit. Dropping a pending listing (above) is the only removal: it deletes an unsigned draft and the graph never held anything of it.
