# Evidence and checks

What was measured, what was checked, and what is not done yet. Every claim and its evidence, item by item: [evidence.md](evidence.md).

## The count and the speed

Iterating has a catch: agents keep working on the old plan. When I counted my own last month, [21 of my 71](evidence.md#the-authors-own-count-the-readmes-21-of-my-71) changes of plan landed while an agent was already working on that exact thing.

A signed change (one a person approved with their own key) reached a teammate in a median of about 5.6 seconds, and the slowest of 20 took 12.7 seconds; this was measured with both laptops' copies running on one Mac, sending through a private GitHub repo ([Speed in sync.md](sync.md#speed)).

## What it shows

In the example, Jonathan signs a change of mind, and `./try` reports what it means for each of five agents.

1. **Who has heard, and who heard late.** `./try` has a HEARD LATE section: an agent that heard 30 seconds or more after the signing. In the example `matthew-codex-1` heard six minutes late; the other three agents that can hear heard seven seconds after. jonathan-opencode cannot hear, so it is listed as "Cannot hear" ([example.md](example.md)).
2. **Which work was built before its agent heard.** Each piece of work is labelled built before the change, built before the agent heard, or built after it heard, worked out from the signed log ([labels.md](labels.md)). In the example "Sign-in button" (taken by matthew-codex-1 after Jonathan signed and before it heard) reads "built before it heard".
3. **Each agent's own reading of the change.** A Claude Code, Codex or OpenCode agent that has heard a version can record one line saying what it means for its task, and the app shows it as `Said back` ([hooks.md](hooks.md)). The example's lines are written by its script (`demo/sessions/make_example.py`). In the real check, real agents wrote one only when the project's `CLAUDE.md` asked: 0 of 4 without, 4 of 4 with.
4. **An agent that misses a change shows as unheard.** One agent can be made to miss a change on purpose: its line stays dark while it is down and lights when it comes back and hears ([darkline.md](darkline.md)).
5. **Can we demo right now?** `./try` prints each of the example's demo steps as worked or to run again, and each step as broken by a cut, run it again, or never run, with the reason and the queries ([demo-check.md](demo-check.md)). In the app the Event screen has the same section, where a person signs "I ran it and it worked". In the example those runs are written by the example's script, not by a person.
6. **The contest this entry is for.** `./try` ends with an EVENT section for the saved example's own event, "Relate by Neo4j Hackathon": its deadline, each of its five scoring lines with the parts that answer it, and each of its eleven required items with the demo step that shows it or "nothing in the record shows it yet". `python -m gatekeeper event DIR` reads the same from any copy ([event-check.md](event-check.md)).

In the saved example the agents are scripted records played through the real gatekeeper, not live AI sessions. One real Claude Code agent was checked for hearing a change, four for saying it back, and one real Codex agent for hearing a change ([evidence.md](evidence.md)).

## What was checked

- **Tests:** the full set ran on Modal at commit 83eda22d on 11 December: 10,774 passed, 96 skipped, 1 failed. The one failure was a test that read the clock (it expected "hours left" before the deadline); it was fixed to hold on either side of the deadline and passed on re-run. The changes after that commit (Talk's answers, the film link, pictures and docs) were each tested on their own files. Run it again with `modal run checks/modal_tests.py`.
- **A fresh clone** was checked on 12/3 at commit `edfabf0`, on the earlier example story, on macOS arm64 and in Linux containers (amd64 and arm64), with `./try` identical to the main checkout's (`checks/fresh_clone.sh`, `checks/output/fresh-clone-mac.txt`, `checks/output/fresh-clone-linux.txt`).
- **Real agents:** one real Claude Code agent heard a signed change in about 5 seconds; four real agents said it back; one real Codex agent heard a change at its next step and stopped its task; real OpenCode ran the plugin's six cases with a stand-in model. Every claim and its evidence: [evidence.md](evidence.md).
- **Relate itself:** what was checked about it is in [relate-notes.md](relate-notes.md) and [checks/README.md](../checks/README.md). The page's read-only server is checked in [checks/output/f_readonly_server_writes-mac.txt](../checks/output/f_readonly_server_writes-mac.txt).

## Not yet

The full table, with where each item is stated: [evidence.md](evidence.md).

- Two real laptops have never been run together; the tests run several copies on one Mac.
- No person has clicked through Windows. An Intel Mac and Linux on real hardware were not run.
- Signing with a real fingerprint reader: only software passkeys and Chromium's virtual authenticator are tested.
- OpenCode's plugin has limits of its own ([limits.md](limits.md)). The switch `wake` (an on/off setting in `src/gatekeeper/app/switches.json`, on by default) wakes an idle Claude Code or Codex agent; the Codex wake was tested only with a stand-in model ([always-on.md](always-on.md)).
- The Mac app's icon (the All-Nighter mark, `desktop/build/icon.icns`) has not been checked inside a packaged build by a person.
- The relay (a Cloudflare Worker that could hold a key for you) is not deployed, and the app does not use it.
