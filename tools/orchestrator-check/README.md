# orchestrator-check

Pictures of the "orchestrator decides" build (switch `orchestrator_decides`), taken in a real browser on a throwaway team copy, each checked in the page's DOM.

```
/opt/miniconda3/bin/python tools/orchestrator-check/stills.py OUT_DIR [--browser PATH] [--size WxH] [--scale N]
```

`--size WxH` (default `1440x900`) and `--scale N` (default 1) are as in `tools/screen-stills/README.md`. Run it from the repo root; it needs Playwright (the Python at `/opt/miniconda3`) and the repo's `.venv`.

What it does, all in temporary folders:

- plays `demo/sessions/example/` whole into a fresh copy, and gives that copy a helper that may record, a small git project and the copy's All-Nighter kit (`world.py prepare`: the example's keys are made from fixed words and protect nothing), so the page server's `--project` and Talk's "Pull an all-nighter" have what they need;
- starts `up` (with only `talk` on, so it does not hand parts out by itself), the stand-in for Anthropic (`tests/talk_standin.py`, no key, no real call) on a port from 8970 up, and the page server on the next free port (never 8770 or 8765) with `RELATE_SWITCHES_ON=orchestrator_decides,talk,overnight,runner_next` (`switches.json` is never edited), `RELATE_ASSISTANT_CLAUDE=/usr/bin/false` and `RELATE_CREW_CLAUDE` pointed at `tests/crew_standin.py`, and `RELATE_AGENTS_CLAUDE_CMD` pointed at `tools/real-session/standin_claude.py` (with a token service that does not exist), so the night the words start runs the stand-in Claude; every program has `TZ=UTC` and the page server's clock and the browser's are fixed at the minute the tool starts, so a record the gatekeeper signs later is stamped after everything the page draws from that clock; no real `claude` or `codex` is ever started;
- opens the app as Jonathan in headless Chromium and takes, in this order, seven pictures; each prints its checks and one `PASS` or `FAIL` line, and the tool exits 1 on any FAIL;
- stops everything it started by process id (the runner of the night the last picture starts too: its id is read from the run's own `run.json` and it gets SIGTERM) and removes its folders; it writes `orchestrator-check.log` into OUT_DIR.

## The pictures

1. `talk-pull.png`: Team in the dock, ending with the standing message from All-Nighter ("All-Nighter can work through the plan's next ready parts tonight, choosing the stop time, spending, tests and helpers itself.") and its one button "Pull an all-nighter", with no "Not yet". Taken before anything is handed out. Checks: the message is the last in Team, there is no "Who takes ...?" question.
2. `talk-handed.png`: the same Team after All-Nighter handed a part out itself. The hand-out is made by running the real round (`handoutauto.tick`, through `world.py tick`) against the copy, as the laptop `emma` (a played copy is named `jonathan-replay`, so the round is told which laptop it runs on; emma-claude is the free helper there). Team shows "Handed <part> to emma-claude: it answers N of the M scoring lines, and emma-claude's usage is not known" as a done thing: no question, no button on it, no tap of a person's. The part is whatever the rule picks (the one answering the most points: Keyboard row in the saved example).
3. `talk-overruled.png`: the same Team after a person types "give <that part> to matthew-codex-1" in the real Talk box. It shows the person's line, the program's answer "Done: <part> goes to matthew-codex-1." and the hand-out now in force, which is the person's ("Handed <part> to matthew-codex-1 on matthew's laptop." with "Edit the brief"): a hand-off replaces the one in force for its part, so All-Nighter's own line is no longer shown. No button on the line or the answer, no model call.
4. `helpers-no-agents.png`: the side bar with no Agents row (`#/agents` opens the helpers screen) and the helpers screen (called Agents with `tabs_seven` on, "AI helpers" with it off) with no settings, no Start and no "Pull an all-nighter". "Tonight's run" shows only once a run exists; this world starts none (starting one would run a helper), so the section is not in the picture and the tool says so.
5. `side-bar.png`: the side bar alone, cut from the screen: its rows, with no Agents row. Checks: the bar is at the left edge, it has at least five rows, none is Agents.
6. `research-no-form.png`: the Research screen's crew panel with one button and the line under it saying what the run is given ("It stops at whichever comes first: ..."); no Minutes, Usage cap or Rounds field and no settings form.
7. `talk-words.png`: Team after a person types "pull an all-nighter" in the real Talk box. It shows the person's line and, under it, All-Nighter's one line of what it chose (the stop time, who builds which part, the helpers, the test command). The start is the real one (`TalkChatWrites.start_night`, the function the button also calls, through `agentroutes.decided_start`), run by the stand-in Claude; the standing button is gone because a run is going. Checks: the line shows once as the person's, the answer follows it, a run exists.

Page console errors are checked at the end; the lines Chromium writes for an answer of 400 or more ("Failed to load resource") are not counted, since the helpers screen asks for the run and a copy with no run answers 404 or 409 by design.

`world.py` is the part that runs under the repo's `.venv` (`prepare` and `tick`); `stills.py` reuses `tools/screen-stills/stills.py` (the play, the page server clock, the waits, the browser choice and the stop).
