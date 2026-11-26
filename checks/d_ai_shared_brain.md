# Check (d): the author's parked June project, "AI Shared Brain"

Read on 2026-11-26 by the build session: the author's vault notes `Projects/AI Shared Brain/AI Shared Brain.md`, `AI Shared Brain Design.md` and `AI Shared Brain Log.md` (written 2026-06-02 to 2026-06-17).

**Verdict: no code to reuse.** The June project never got past design notes; it was parked before any code was written and has no repository. Nothing from it is copied into this repo. The ideas below come from those notes and are disclosed in `DISCLOSURES.md` for openness.

## Ideas worth carrying over

1. **Record who wrote each fact.** The June design typed every stored fact by where it came from (the person said it, or an agent guessed it), so an agent's guess could not quietly become accepted fact for every agent. Here the change note already names the helper, and every item keeps `created_by`; the viewer can show who wrote what.
2. **Replace, don't delete.** The June design kept old values linked to the new ones ("nothing deleted, so rollback is free"). Here the change log is the truth and the graph can be rebuilt from it; decisions carry a `status` (`active` or `replaced`) and a `REPLACES` link, so a helper normally replaces a decision rather than removing it.
3. **"What changed since T".** The June design's read-on-start query is the same idea as sync here: each copy remembers how far it has read from every other copy and replays only newer notes.
4. **No echoes.** The June notes flagged loops once agents write back. For sync (build plan, Sat-Sun): replaying a received note must not create a new note in the receiving copy's own name, or notes would bounce between copies forever.
5. **A framing line for the video** (a suggestion for the author only): an agent's guess "launders itself into fact" across every agent that shares the memory.
