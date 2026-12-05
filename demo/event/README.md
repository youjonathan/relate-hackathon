# The saved example's event pages

The source text of the saved example's event, "Relate by Neo4j Hackathon" on Devpost. Both files were read on 2026-11-27 and saved as plain text, byte for byte as read (no edit). They are what a team would paste into the page that records the event (`docs/assistant.md`, "The event suggestion"), and the text the tests and the stand-in answer from.

| File | What it is | Page address | sha256 |
|---|---|---|---|
| `relate-rules-2026-11-27.txt` | the contest's Official Rules page (22,658 characters, 22,662 bytes): the deadline, the five scoring lines in section 5, the required submission items in section 4 | https://relate.devpost.com/rules | `9d940c337f0a1eda5b18b553bfa25b08812347ebab6bb6d1dfee6a961dbbff13` |
| `relate-overview-2026-11-27.txt` | the contest's overview page (9,184 characters, 9,227 bytes): the judging criteria and the submission checklist | https://relate.devpost.com/ | `f27040b406cc6acea0bd58c11bbe373cc4cdfb2cea482db463bd34ee358cd45c` |

The addresses are the `canonical` links of the saved HTML of each page (the rules page's `og:url` says `https://relate.devpost.com/`; its canonical link says `/rules`, which is the page itself).

Check a file with `shasum -a 256 demo/event/<file>`.
