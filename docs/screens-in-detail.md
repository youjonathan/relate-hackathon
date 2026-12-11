# The app's screens

Seven tabs down the left side. The typeface ships in the repo (`src/gatekeeper/app/fonts/`), so the app needs no network to draw itself. The app's name and mark sit in the top-left corner.

- **Talk:** one conversation with Claude, with one box at the bottom. You make a change here, and the change goes out from the same place. Talk drafts a change from what the team says or pastes into it. <!-- waits on landing: Talk as plain chat, with New change inside it -->
- **Event:** the contest or demo you are building for: its deadline, its scoring lines, its required items, and "Can we demo right now?". "Suggest from this page" fills the scoring lines and required items from a pasted rules page, on the person's own key or Claude Code ([event-screen.md](event-screen.md)).
- **Product:** what the team is building, as parts in plain words.
- **Design:** point at a spot in the product, and the agent that owns that part makes three or four versions side by side, with its pick outlined; a click opens one up close. <!-- waits on landing: the Design close-up -->
- **Research:** the notes the research crew found, and which change cites them.
- **Agents:** who heard a change and how fast, and each agent's work. <!-- waits on landing: the Agents panels -->
- **Graph:** the change in the middle, a line of light to each agent that has heard it, and a dark line to each that has not. The glow marks the lines of agents that have heard.

The long list, screen by screen: [app-screens.md](app-screens.md).

## Earlier pictures

![The page for one change](screens/change.png)

![Agents: each agent, whether it heard, and when](screens/helpers.png)

![Graph: the change and a line of light to each agent that has heard](screens/graph.png)

The app's own screens on the saved example, 48 seconds after Jonathan signed, with `matthew-codex-1` not yet heard. All the pictures and how each was made: [screens/README.md](screens/README.md).
