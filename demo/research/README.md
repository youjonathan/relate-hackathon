# The saved example's research pages

Fourteen short pages written for the saved example (`demo/sessions/make_example.py`). The team (Jonathan, Matthew and Emma), its helpers and its product, Clipboard, are made up. Two kinds of page sit here.

- **Real sources, summarised.** Seven pages hold the example team's own short summary of a real page, never a copy of the page. Six were checked against the page on 9 Dec 2026; `rival-pastepal.txt` was made from search results of its listing, not a full read. Each starts with the line "The example team's own short summary of a real page, written for the saved example; not a copy of the page.", then "Checked against the page on 9 Dec 2026." (in `rival-pastepal.txt`: "Made on 9 Dec 2026 from search results of its listing; the page itself was not read in full."), then a title, the source's address with its own date, and the summary. Their addresses are the real ones.
- **Made up.** Seven pages (the two reviewers' arguments, the two pages the follow-up report's notes read (Apple's keyboard guide and App Store reviews of clipboard keyboards), the team's notes on how Clipboard uses Relate, the keyboard test output and the README) are made up: no real reviewer or project wrote them, and each starts with the line "Made up for the saved example; not a real page." Each is the text a helper "read" for one of the example's research notes (`docs/example.md`, "The research notes in the example").

| File | Address | What the note says |
|---|---|---|
| `paste-iphone-clipboard-guide.txt` | https://pasteapp.io/blog/iphone-clipboard-history | real source: iPhone apps can't read the clipboard in the background (contradicts Background saver; version 2 cites it) |
| `macrumors-clipboard-history.txt` | https://www.macrumors.com/2025/11/04/more-spotlight-clipboard-settings-macos-26-1/ | real source: the Mac already keeps a clipboard history, up to eight hours (supports History) |
| `ios27-beta-paste-button.txt` | https://www.iphoneincanada.ca/2026/06/09/this-ios-27-keyboard-feature-is-a-game-changer/ | real source: the iOS 27 beta's paste button above the keyboard, as first read (concerns the Creativity line) |
| `apple-keyboard-full-access.txt` | https://developer.apple.com/documentation/uikit/configuring-open-access-for-a-custom-keyboard | real source: Full Access means keystrokes reach the keyboard's developer (contradicts Keyboard row) |
| `ios27-paste-shortcut.txt` | https://9to5mac.com/2026/09/22/ios-27-adds-convenient-new-iphone-feature-youll-use-all-the-time/ and https://pasteapp.io/blog/ios-27-keyboard-paste-button | real sources: the released iOS 27 paste shortcut holds one copy, no history; the newer note replaces the older (concerns Keyboard row) |
| `problem-switchers-miss-history.txt` | https://news.ycombinator.com/item?id=47004860 | real source: people who switch to iPhone miss clipboard history (supports Usefulness and Keyboard row) |
| `rival-pastepal.txt` | https://apps.apple.com/app/id1503446680 | real source: PastePal, a clipboard app for Mac, iPhone and iPad with a keyboard (concerns Usefulness and Creativity) |
| `reviewer-copied-passwords.txt` | none (the text is the source) | made up: a reviewer's argument that a copied password stays in the history |
| `reviewer-switching-keyboards.txt` | none (the text is the source) | made up: a reviewer's argument that pasting means switching keyboards |
| `clipboard-relate-use.txt` | none (the text is the source) | made up: the example team's notes on how Clipboard uses Relate |
| `clipboard-keyboard-test.txt` | none (the text is the source) | made up: output of a test run of Clipboard's keyboard row |
| `keyboard-switching-guide.txt` | none (the text is the source) | made up: what pasting through a custom keyboard costs in taps (the follow-up report's note) |
| `clipboard-keyboard-reviews.txt` | none (the text is the source) | made up: what App Store reviews of clipboard keyboards complain about (the follow-up report's note) |
| `clipboard-readme.txt` | none (the text is the source) | made up: a README of the example team's project |

The script takes each page's fingerprint with `eventtext.sha256_text`, so the notes in the saved example name the exact text. The real notes in the example (about the contest itself) have no page here: their sources are the contest's own pages, said in `docs/example.md`.
