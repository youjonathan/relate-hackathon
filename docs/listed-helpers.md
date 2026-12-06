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
python -m gatekeeper list-helper DIR --person maya --name maya-opencode --program opencode --task "Reminders" --part choice-laptop-reminders
```

It makes the statement, runs every check below against the copy's graph and saves the unsigned text to `DIR/drafts/<agent id>.json`, printing the exact text. Nothing signs at the command line: the person confirms the draft as any person's draft is confirmed (`POST /api/drafts/<agent id>/challenge`, then `/sign`; `docs/app-writes.md`). The AI helpers screen shows each draft as a row (below). The person's name is lower case as the person item holds it (`maya`); the screens show it as "Maya". No screen starts a listing: the command writes the draft.

## Confirming a listing in the app

`GET /api/listings` gives each pending listing: the draft files `DIR/drafts/agent-*.json`, checked against the copy's graph with the same checks as the command, one row each with `id`, `name`, `program`, `task`, `part`, `part_title`, `laptop`, `person`, the exact `statement` and `problem` (why it cannot be confirmed now, in plain words, else `null`). A draft whose helper is already listed is not shown. The AI helpers screen shows a row for each: "Listing of maya-opencode waiting for Maya", what confirming records, a "Confirm" button and a "Drop" button (`docs/app-screens.md`). The screens never say "sign".

- **A draft on disk does nothing.** Nothing is recorded, no helper appears and the change log does not move until the named person confirms it with their passkey, through the existing draft route (`/api/drafts/<id>/challenge`, then `/sign`, the same `App.signDraft` the Event and Demo screens use).
- **A draft that no longer fits cannot be confirmed.** The part has left the current version ("part “Reminders” is not in the current version, so a task cannot be listed under it"), the name is taken by then ("a helper named maya-opencode is already here, so that name cannot be listed: choose another name"), or the draft names another person than the one confirming on this laptop ("This listing is for Theo, but Maya is the person confirming on this laptop, so only Theo can confirm it here."): the row says so, shows no working Confirm, and the challenge route refuses with the same words: "This cannot be confirmed now: <reason>." (409), as the row does. The row shows the laptop with the label the rest of the screen uses ("maya", and for a played session the laptop it replays), not the raw copy name.
- **Drop** is `POST /api/drafts/<agent id>/drop`: it deletes that draft file and nothing else (a listing draft only; any other id answers 404). It records nothing. Only the person the draft names can drop it, as only that person confirms it (409 for another person), and a page server started without `--person` refuses it (503) as it refuses every other draft route.

## The rules

Each is checked before anything is written, and a refused listing writes nothing.

- **Only a program without hooks is listed.** "Which programs have hooks" is `hooks.PROGRAMS` in `hooks.py`; the screens' `HOOKED_PROGRAMS` in `app.js` is its mirror and a test keeps them equal. A Claude Code or Codex listing is refused: "Claude Code has hooks, so a person cannot list a Claude Code helper: set up hooks for it instead (./start and ./join install them) and it hears for itself." A program named `crew` is refused too (those Agents belong to the research crew).
- **A new listing cannot take a name an Agent already holds, and a new ordinary Agent cannot take a listed helper's name** (two ordinary Agents may share a name, as two hook sessions of one folder do: they are told apart by id), on the copy where it is asked for: "a helper named maya-opencode is already here, so that name cannot be listed: choose another name". A record that arrives from another copy, or is replayed, is never refused for a name: two copies that each listed one name while apart both keep their helper, so the copies agree. The AI helpers screen then shows the laptop beside the name ("on maya") where two helpers share one; no other screen does.
- **The part is in the current version.** A Choice live under a current version (`sorting.live_under`); otherwise "there is no part ... here" or "part ... is not in the current version, so a task cannot be listed under it".
- **The signer is a person** whose slip holds a passkey or GitHub key, and the statement names the signer and the copy: "a helper cannot sign a listing".

## A hook session never writes to a listed Agent

Two things hold by form, and two by refusal.

1. **The id.** A hook session's Agent id is `agent-<copy>-` and 16 hexadecimal digits. A listed Agent's id has a suffix beginning `listed`, which is not hexadecimal, so no hook session id can equal one. The gatekeeper refuses any helper's `add_item` of an Agent whose id has that form ("an id that begins agent-<copy>-listed is a listed helper's: only a person's signed listing makes one, so no helper can add it").
2. **The name.** A hook session's Agent name always holds a space (`hooks.agent_name`: "<folder> <session>", and a name that would be one word gets "session " in front), and a listed name never does. So a hook session's name is never a listed helper's name, and no numbering of names is needed.
3. **The links.** Every link a helper writes that starts at a listed Agent or at its listed Work (`HEARD`, `SAID`, `NOTED`, `TOOK`, `WORKS_FOR`, `CHANGED`, `SERVES` and any other) is refused by the store, for a local request and for a record arriving from another copy: "<id> belongs to a helper a person listed: it has no hooks and cannot hear, so only the person's listing writes links from it (HEARD is refused)". So no Heard, SaidBack, note, Work, owner, file or part can be added for it. Only the person's `list-helper` statement writes those links; the Agent, its Work and their links are the only ones it has.
4. **The key.** A listed helper has no key in `keys/`, no slip and no record of its own.

## Counts

A helper cannot hear when it is listed or when its program has no hooks (`pagedata.cannot_hear`, mirrored in `web/answers/pagedata.js`, `trycmd.py` and `app.js`; `HOOK_PROGRAMS` and `HOOKED_PROGRAMS` are pinned to `hooks.PROGRAMS` by a test), so a listed helper whose program later gets hooks still cannot hear. The screens show a listed helper as one that cannot hear: "Cannot hear", never "Not heard yet" or late, and out of "waiting" in the lead line, the Product count and the top-bar count (`docs/app-screens.md`). Nothing is ever sent to it. The Python counts agree: `./try` prints it in its own CANNOT HEAR section ("maya-opencode: All-Nighter has no hooks for OpenCode, so it cannot hear.") and its NOT HEARD section leaves it out, and the coverage words say "4 of 5 have heard version 2; 1 cannot hear" (`pagedata.cannot_hear`, mirrored in `web/answers/pagedata.js`; a listed helper is counted by being listed, not by its program). The Graph's change card says "1 cannot hear", its toast counts only the helpers that can hear ("2 of 4 so far; 1 cannot hear"), and the change page lists it in its own "Cannot hear" group. One count everywhere: "cannot hear" is a helper that is listed or has no hooks AND has not heard. A helper with a Heard record for the version has heard, whatever its program or listing (only raw helper writes can make one for a program with no hooks): the page, the judges' page and `./try` all say heard and none says "cannot hear" for it. A listed helper whose program has hooks (OpenCode once it gets them) is told apart by its words: "It is listed, so All-Nighter cannot tell it about changes.", never "has no hooks for Claude Code" (`app.js` `noHooksLine`, `trycmd.py`). The Graph's shooting star fires when every helper that can hear has heard, so helpers that cannot hear are left out, and with no helper that can hear it does not fire (`sky.js` `allHeard`). The AI helpers "Not heard" chip lists it with its reason, "cannot hear", and it is never counted as not heard.

## The read

`GET /api/helpers` (`PageData.helpers`, and `web/answers/pagedata.js`) gives each helper `listed_by`: the name of the Person who listed it, or `null`. A listed helper's `laptop` is the copy its listing names and its `person` is the person who listed it, so it sits under that laptop, its panel says ", on maya" and it is in "Mine" on that person's laptop. A copy whose kinds lack `LISTED_BY` gives `null` for every helper.

## A copy without `LISTED_BY`

A copy whose kinds file lacks `LISTED_BY` takes a listing record as it takes any record that needs a link its kinds do not allow: it is refused ("the change is not valid here": "this copy's kinds allow no LISTED_BY from Agent to Person, so it cannot take a listed helper; make the copy again with the team's current kinds file (docs/kinds.md)."), a Refusal is logged in the graph, the read position moves on and nothing of the listing (no Agent, no Work, no link) is shown. The copy does not crash and takes every other record. The newer kinds are an added-only upgrade (`kinds-upgrade`). The page's helpers read shows `listed_by` as `null` for every helper on such a copy.

## Ending a listing

Ending a listing that is already confirmed is not built. An overturn is a person overruling a line a helper wrote, so it does not fit. Dropping a pending listing (above) is the only removal: it deletes an unsigned draft and the graph never held anything of it.
