# Labels: when a piece of work was built

When a person signs a change, some work was already done for the parts it drops. A label says how that work stands against the signed version: was it made before the change, before the agent heard of the change, or after? A label is never decided when a record arrives, so nothing is ever refused for being late. It is worked out when someone asks, from the records alone, by the same steps on every copy. The code is `src/gatekeeper/labels.py`.

## The three labels
For a piece of work W (a Work item), the agent A that took it (the agent of the first `TOOK` link record written for W, lowest copy name then record number) and a signed version V (the version a person's change added):

1. **built before the change**: the record that signed V had already seen W's record. That record's signed `seen` covers W's copy and number (or W's record is an earlier record of the same copy; `records.saw`, `docs/clashes.md`).
2. otherwise **built before it heard**: when W's record was written on its copy, that copy had no Heard record for A and V. A Heard record for A and V is three records: the Heard item, the `OF` link from it to V and the `HEARD` link from A to it. The copy had them when W's record saw all three, by the same meaning of "saw". A piece of work no agent took is here too (no agent can have heard).
3. otherwise **built after it heard**.

The labels are checked in this order, so each piece of work has exactly one.

## What they are worked out from
The records in the copy's change log that were applied, its own and the received ones. A refused record, a stale edit and a clash side say nothing about who built what and are left out. Because the labels read the change log, they need the copy folder, not only the graph: the graph holds no record numbers and no `seen`. Two copies that hold the same records give the same labels, whatever order the records arrived in (`tests/test_three_copies.py` checks this on three copies in 24 orders, and `tests/test_labels.py` one case for each label).

"Every piece of work under the version's idea" means every Work that `SERVES` a part with a `PART_OF` path to any version of the same idea, including the parts the version drops. A piece of work counts here when a `SERVES` link names it and its id is a Work's (`work-<copy>-...`), whether or not its own record is in the log. One whose own record is not in the log cannot be labelled, so it is counted and not listed, and the coverage line says how many could be labelled (`1 of 2 pieces of work`). A listed helper's task (`docs/listed-helpers.md`) is one: the person's listing statement writes its `SERVES` link and no record of its own adds the Work, so it is counted and never labelled. When the person ends that listing (`docs/listed-helpers.md`, "Ending a listing"), the task still counts for every change signed before the ending, and for no change signed after it: a change signed after the ending (its signing record saw the ending's record, in log order and never by clock) does not count the task, so the coverage line has one piece of work fewer there.

## Asking
- `Gatekeeper.label(work_id, version_id)`: the label (text, one of the three above). Raises `labels.LabelError` if the version is not signed by a change in the log or the work is not a Work in it.
- `Gatekeeper.labels(version_id)`: a `labels.Labelled`: `labels` (a `WorkLabel` of work, agent and label for each piece of work, sorted by work id), `total` (how many pieces of work sit under the idea) and `coverage()` (`all 6 pieces of work`, or `3 of 6 pieces of work`).
- `python -m gatekeeper labels DIR VERSION`: read-only; reads the copy's change log (no graph, no lock, so it works while `up` runs), prints one line per piece of work with its agent and label, then a coverage line. Exit 1 with one plain line if the version is not signed there.

## Example
The saved example (`demo/sessions/example/`) played into a fresh copy, labelled against Jonathan's version 2 ("You paste earlier copies from the keyboard, not from an app."):

```
work-emma-copyalerts (agent-emma-claude1): built before the change
work-emma-pins (agent-emma-claude2): built before the change
work-emma-pinsearch (agent-emma-claude2): built after it heard
work-matthew-accountsignin (agent-matthew-codex1): built before the change
work-matthew-history (agent-matthew-codex2): built before the change
work-matthew-signinbutton (agent-matthew-codex1): built before it heard
labels for version-jonathan-2 from jonathan-replay's change log: 6 of 7 pieces of work
```

The listed task "Laptop link" (work-jonathan-listedlaptoplink, jonathan-opencode) is a piece of work under the idea, so it is in the total of 7 but has no label, and the run says so (`6 of 7 pieces of work`). Four were recorded before Jonathan signed version 2, and his copy had read each work record, so each is "built before the change", including Matthew's work for Account sign-in, which version 2 drops. "Sign-in button" was taken by matthew-codex-1 at 11:04:00, two minutes after Jonathan signed and four before that helper hears (11:08:00). Matthew's copy had read version 2 but held no Heard record for that helper and version 2 yet, so it is "built before it heard". "Pin search" was taken by emma-claude-2 at 11:26, after that helper heard version 2 (11:02:07), so it is "built after it heard". It is the demo story's last step (`docs/demo-check.md`).

The saved example shows all three labels. Work written after a copy has read the helper's whole Heard record (the Heard item, its `OF` link to the version and its `HEARD` link) is "built after it heard". Work written before that stays "built before it heard", and so does work written after a Heard record the copy had read only in part (the item and its `OF` link, but not the `HEARD` link). `tests/test_labels.py` has each case.

## Notes for agents (from CLAUDE.md)

- `labels DIR VERSION`: for each piece of work under the version's idea, whether it was built before the change, before it heard, or after it heard, and how many pieces it covers (`docs/labels.md`). Read-only: it reads the copy's change log, so it needs the copy folder; it takes no lock.
