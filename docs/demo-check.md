# Can we demo right now?

For an idea's current demo (`docs/demo.md`) the reads say, step by step, whether the step works, needs running again or is broken by a cut, what changed under it since it was last run and where that was learned, and what a draft cut would break. The code is `src/gatekeeper/demostate.py`; the command is `python -m gatekeeper demo`. Everything here is read-only. The answers are plain dicts, so the command and the app's page use the same functions: `demostate.demo_state(conn, changes_path, idea=None, now=None, project=None)` and `demostate.cut_breaks(conn, idea=None, cut=(), adds=(), needs=())`, over any Relate connection (an embedded read-only one, or the page server's read-only server) and the copy's `changes.jsonl`.

## The steps now
The steps are those of `demo.current_demo(conn, idea)` (the demo no demo replaces; on a fork the newest `at`, then the larger id; `demo.pick_current` is the one rule). With one idea in the copy that is the idea; otherwise the `idea` argument is needed. An idea with no demo is an error that says so. Each step answers with its number, id, text, parts (id and title), state, the newest run (who, when), what changed since, and what is under it. The demo's deadline is shown with the hours left from a clock the caller gives (`now`; negative hours mean it has passed); with no deadline it says so.

## The four states and how they rank
1. **broken by a cut**, ranked above the others and shown first. One of the step's parts is not live under the idea's current version or versions (dropped, or nested under a dropped part), or one of its parts needs, through any number of NEEDS links, a part that is not live. The answer names the step's part, the needed part if any (and the parts between), the part that was cut (for a part nested under a cut part, that part: "nested under"), and the signed version that cut it with its signer and time. A step is broken whether or not it was ever run.
2. **run it again**: the step is not broken, it has a run, and something under it changed since (below). Each change is listed with its source.
3. **never run**: not broken, and no Run is `OF` the step.
4. **worked**: not broken, it has a run (the newest by `at`, then the larger id; the answer names who signed it and when), and nothing under the step changed since.

The broken steps come first, each in the demo's order, then the others in the demo's order (the rank is 0 for broken, 1 for the rest). A run counts for a step whichever list it was signed for, since a step stays one item across versions of the demo.

## What is under a step
Exactly this, one link at a time as `sorting.py` does: the step's parts; every part nested under them (PART_OF pointing in from other choices, any depth); every part those parts, or the parts nested under them, need (NEEDS outward, any depth); and the parts nested under those. It never follows PART_OF up to a version, or every step would always change. The broken mark uses the step's own parts only and what they need.

## Changed since the run
Read from the change log (`changes.jsonl`, the records this copy applied, its own and received), in causal order: an item counts as new when the run's own record had not seen it (`records.saw`, exactly as `docs/labels.md` decides "seen"). The run's record is the one that wrote the Run. So every laptop that holds the same records gives the same answer, whatever order they arrived in; a record another laptop wrote before the run but the run's record had not read counts as new.

- **new work**: a Work that SERVES a part under the step (the link's record is new). Names the agent that took it and the time.
- **new file**: a File touched for the first time by a task: a CHANGED link from a Work under the step to a File (`docs/hooks.md`, "Each file once"). Names the file's path, the work, the agent and the time.
- **part dropped, part added, need added**: a signed change (a Version) that drops a part under the step, adds a part nested under a part under the step, or adds a NEEDS link from a part under the step. Names the signer, the version and the time.

And only when the command or the page server is given the project folder (the repo's main working folder):

- **file changed on this laptop**: a File already recorded under the step (and not already named as a new file) whose modification time in the project folder is later than the run's time. Its source is said as "on this laptop, by the file's modification time". A recorded file that is not in the folder is said (`files_missing`), and does not change the step's state.

Nothing else counts. If the run's own record is not in this copy's change log, the step is "run it again" and says that it cannot tell what changed.

## What it cannot see
Every answer carries this list, and the command and the page show it:

- Edits to recorded files made on other laptops.
- Files no task recorded: no `claim`, Codex or OpenCode helpers, and Bash edits that Claude Code did not report.
- Code a part depends on that is not recorded under it.
- Whether the demo really still works.
- A file's time can move for a checkout or a rebase, which errs towards "run it again".

A NEEDS link a helper added by a slip (not in a signed change) is not a change here, nor is a need of a part nested under the step's part a reason to call the step broken.

## What a cut would break
`cut_breaks` takes part ids or titles a draft would drop (an id first, else the one live part with that title, ignoring case; a name that is no live part, or a title that fits several, is an error), optionally ids of parts it adds and `(part, needed part)` pairs of needs it adds. The parts live after the draft are read as the sorting finds them (`sorting.live_under`, the live spread one link at a time) with the cut parts left out, plus the added parts; the draft applies to every current version of the idea. `sorting.what_if` is not used: it writes a draft into the store and rolls it back, which a read-only connection cannot do. A current step is broken by the cut when one of its parts is not live after it (dropped or nested under a dropped part), or needs, any depth and counting the needs the draft adds, a part that is not live. A step that is already broken now is listed as already broken, never as broken by this cut. Each break names the step's part, the needed part, the cut part (nested or not), as above, with no signer: nobody has signed a draft.

## The command
`python -m gatekeeper demo DIR [--idea ID] [--cut PART ...] [--project FOLDER] [--show-query]`

Prints, in order: the demo's title line, the deadline line, each step (number, text, parts, `[state]`; for "broken" the reason; for the others the last run; for "run it again" each change with its source in brackets), the "cannot see" lines, then with `--cut` (ids or titles) the steps that cut would break and why, and with `--show-query` the Cypher of each graph read it ran (name, how many times, the statement; the one-link reads run again on what they just found) and one line naming the other sources: the change log, in causal order, and, with `--project`, file modification times. Exit 0, or 1 with one plain line on stderr: the idea has no demo, an unknown part, no such idea, more than one idea without `--idea`, a project folder that is not a folder, or a copy that is not a team copy.

It takes no lock and works while `up` runs. It reads the graph as `why`, `may` and `who-may` do: an embedded read-only connection (`relate.connect(graph, read_only=True)`), which Relate allows while a writer holds a directory store and which sees the graph as of the moment it opens (`docs/relate-notes.md`); it reads the change log as `labels` does, from the copy folder (a last line `up` has not finished writing is left out). The graph is read first and the log after, so a record that arrives between the two reads can show in one and not the other, for one run of the command.

## Tests
`tests/test_demo_state.py` (copies built with the core's signed statements and software passkeys, the gatekeeper's clock replaced): every state; each change source and the file time with a temporary project folder; changes that are not under the step; nesting and needs two deep; the broken mark through needs; a fork of demos; two copies that hold the same records in different orders; the cut read (direct, nested, through needs, already broken, by title, with added parts and needs); the command's output, `--cut`, `--show-query`, its refusals and a run while `up` runs.
