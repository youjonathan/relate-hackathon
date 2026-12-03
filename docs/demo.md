# A person's signed demo statements

A team's demo is a short ordered list of steps. A person signs the list with their passkey (`demo steps`), and later signs "I ran this step and it worked" for one step (`demo run`). Both work like a signed change of mind (`docs/changes.md`, `docs/passkeys.md`): one exact text, a passkey's signature over it, and every copy re-checks both when the record arrives. The code is in `src/gatekeeper/demo.py` (the statements and their checks), `actions.py` (`PersonStatement`), `store.py` (`demo_facts`, `apply_person_statement`), `cypher.py` and `gatekeeper.py`.

This page covers the record-keeping only. Reading it back (which step needs running again, which a cut breaks), the command and the app screen come later and are in their own pages: **reads come later**.

It works only on a copy whose kinds file has the demo's kinds and links and lists them as signed (`docs/kinds.md`): `Demo` (`at`, `deadline`, `order`), `DemoStep` (`title`) and `Run` (`at`), and the links `OF` (Demo to Idea, Run to DemoStep), `REPLACES` (Demo to Demo), `STEP_OF` (DemoStep to Demo), `SHOWS` (DemoStep to Choice) and `SIGNED_BY` (Demo to Person, Run to Person). No slip line grants any of them. A copy made before these kinds existed refuses both statements with one plain line, before anyone is asked for a passkey, and must be made again to take them.

## The two statements
Canonical text as for a change (`passkeys.canonical_statement`: keys sorted, no spaces, strings and lists of strings only). `demo.build_steps` and `demo.build_run` make it, `demo.parse_statement` reads either back and raises `DemoError` for anything else.

### `demo steps`
Keys, exactly: `what` (`demo steps`), `person`, `copy`, `demo`, `idea`, `replaces`, `deadline`, `steps`.

- `person`: the signer's name; `copy`: the laptop's name.
- `demo`: the new Demo's id, `demo-<copy>-` and then letters and digits only.
- `idea`: the Idea's id (an Idea that is in the graph).
- `replaces`: the Demo this one replaces, or `""` for the idea's first demo.
- `deadline`: a UTC time as text, like `2026-12-05T17:00:00Z`, or `""`.
- `steps`: 1 to 30 entries, in the order shown (not sorted), each `"<step id>|<part ids joined by ,>|<what a person does>"`. The words may hold `|` (they are what follows the second bar). They are not blank, are one line (no control character), and are at most 2,000 characters. 1 to 10 part ids, each a valid id, none twice. No id is used for two things.

A step id is one of two kinds:
- **new**: `demostep-<copy>-` and then letters and digits only, free in the graph. Each part is a Choice that is live under a current version of the idea (`docs/kinds.md`, "live").
- **reused**: the id of a DemoStep that already exists, listed unchanged: the same words as its `title` and exactly the same parts as its `SHOWS` links (the order of the parts does not matter). A reused step may name parts that are no longer live: that is how a step stays in the list after a cut. It must be a step of a Demo of the same idea.

One example, signed by Maya:
```
{"copy":"laptop","deadline":"","demo":"demo-laptop-d1","idea":"idea-laptop-i1","person":"maya","replaces":"","steps":["demostep-laptop-s1|choice-laptop-calendar|Open the calendar and sign up for a shift","demostep-laptop-s2|choice-laptop-matching,choice-laptop-signin|Sign in with Google"],"what":"demo steps"}
```

### `demo run`
Keys, exactly: `what` (`demo run`), `person`, `copy`, `run`, `step`, `result`.

- `run`: the new Run's id, `run-<copy>-` and then letters and digits only.
- `step`: a DemoStep that is `STEP_OF` a Demo that no Demo replaces (a step of the current demo).
- `result`: exactly `"worked"`.

```
{"copy":"laptop","person":"maya","result":"worked","run":"run-laptop-r1","step":"demostep-laptop-s1","what":"demo run"}
```

## The action
`{"action": "person_statement", "statement": <text>, "assertion": {"authenticator_data", "client_data_json", "signature"}, "credential": <base64url>}` inside an ordinary record, signed with the person's carrier key. It is a separate action from `change_of_mind`, so nothing that reads changes sees a demo record by mistake.

## Every check
The same checks as a change of mind (`docs/changes.md`), in the same order, with the same outcomes (`Gatekeeper._change_problem` is the one function for both; `_decide_person_record` locally and `_arrive_person_record` on arrival share their steps). On the laptop (`Gatekeeper.submit_person_statement(person, statement, assertion, credential)`; the channel names the person) and on arrival:
1. The carrier key signs the record and the slip binds it to the record's copy. On arrival a record that fails this is `stopped`.
2. The action's shape, the copy's kinds (the line above, when they lack the demo's kinds), the statement parse, and the statement's `copy` being the record's copy. Failure: `invalid` (on arrival refused, step `invalid`, headline "the change is not valid here").
3. The signer's newest slip holds a passkey. Otherwise refused, step `slip`: "a helper cannot sign a demo step or run".
4. The statement's `person` is the signer ("the statement names another person", step `invalid`).
5. `credential` is the slip's ("the passkey is not the one in the slip", step `slip`).
6. `passkeys.verify_assertion` over the exact statement and the slip's origin passes ("the passkey signature does not match this demo step or run", step `slip`).
7. The statement fits this copy's graph (step `invalid`). For steps: `demo` is free; the Idea exists; `replaces` is a Demo of the same idea that no Demo replaces yet, or is `""` and the idea has no Demo; each new step's id is free and carries the copy's name; each of its parts is a Choice live under a current version of the idea; each reused step exists, with the same words and exactly the same parts, and is a step of a Demo of the same idea. For a run: `run` is free; the step is a DemoStep; the step is `STEP_OF` a Demo that no Demo replaces.

A record whose writer had read records this copy has not waits by its signed `seen` before step 2, as any record does (`docs/sync.md`, the waiting rule): a run whose step has not arrived waits, and is taken in after it. The record-size limit applies (a statement whose record would be longer than one sync line is refused before it is signed or logged). `Gatekeeper.check_person_statement(statement)` runs the kinds check, the parse, step 7 and the size check on a draft and saves nothing: it returns `{"what", "item"}` or raises `DemoError` with the plain reason. The app calls it before asking for a passkey; the statement is checked again when it is signed.

Replay at start and `rebuild` repeat steps 2 to 7 against the log, except that steps 3, 5 and 6 are checked against any owner-signed person slip this copy holds for the signer whose credential matches and whose passkey and origin verify the assertion, not only the newest (as for a change).

## What one statement writes
In one transaction, all or nothing:
- **steps**: the Demo (`at` from the record's own time, `deadline`, `order`: a text holding a JSON list of step ids in the order shown, since the format has no list type), `OF` the Idea, `REPLACES` the replaced Demo, `SIGNED_BY` the Person (one item per name, added if absent), each new DemoStep (`title`: the words) with a `SHOWS` link to each of its parts, and a `STEP_OF` link from every listed step, new and reused, to the new Demo. Items carry `created_by`.
- **run**: the Run (`at` from the record), `OF` the step, `SIGNED_BY` the Person.

A step stays one item across versions of the demo, so its runs stay with it. The old Demo keeps its `STEP_OF` links, so a step that left the list is still the old demo's. Every copy ends with the same graph (`compare`). The same record arriving twice changes nothing.

## What it stops
**Stops:** a helper writing a demo step or a run (every copy accepts one only with the person's passkey signature, as for a change); a run or steps for another person; moving a signature to another statement; a changed statement; a reused step whose words or parts were changed (a step already made is listed unchanged or given a new id); a run of a step that is not in the current demo; a demo that replaces one already replaced, or that replaces nothing when the idea has one; a step that shows a part that is not live or not a part; steps for another idea's demo; a copy without the kinds taking them (it refuses in one plain line).

## What it does not stop
**Does not stop:** everything `docs/passkeys.md` lists for a passkey (a helper that changes what the person sees or signs, a helper on a laptop that holds the owner's key as a plain file, another person who can pass the device check). A person can sign "it worked" without having run it: nothing here sees what was run. Two copies that sign steps replacing the same Demo while apart both write their own, and each copy then refuses the other's on arrival (the one-newest-demo rule), so the two copies stay different until a person signs again from one of them; the same holds for an idea's first demo signed on two copies at once. A run names a step, not the version of the code under it: whether the work under a step changed afterwards is for the reads.

## Tests
`tests/test_demo_statements.py` (software passkeys): build and parse round trips and every refusal of each statement, each graph check, a helper, another person, a bad or moved assertion, a copy with older kinds, the second copy and a hand-edited record there, replay and rebuild, waiting by `seen`, `needs` on a change, and the `up` operations (`docs/always-on.md`).
