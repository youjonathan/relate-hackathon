# Questions check

A browser check of open questions with options (the `questions` switch) on a fresh team copy: the real `up`, the real page server, the real question page, Product, the queue, the Graph, the change page and the AI helpers screen in headless Chromium, and two stand-in helpers building one option each on their own git branch. A person's passkey (Chromium's virtual authenticator) confirms every change, all through the page.

## Run
From the repo root:

```
/opt/miniconda3/bin/python tools/questions-check/questions_check.py [--out DIR] [--browser PATH]
```

`--out` is where the pictures, `checks.txt` and the two `heard-*.txt` files go (default `scratch/questions-check`, which the repo ignores; made if missing). `--browser` is a Chromium headless shell to launch instead of the newest one in `~/Library/Caches/ms-playwright/`. `--no-extra` leaves out the second change after the pick (the plain case); `--until N` stops after step N. It never opens a visible browser: only headless Chromium, `RELATE_NO_BROWSER=1` and `RELATE_SWITCHES_ON=questions,queue` in every process it starts. It uses ports 8870 to 8899, never 8770, and never reads or writes the owner's own folders: `HOME` is a temporary folder, and the copy, the owner key, the project and its worktrees are made under it. The Anthropic key is never read.

It needs `/opt/miniconda3/bin/python` with Playwright, `git`, and the repo's `.venv` and `src/`. A run takes about two minutes.

## What it does
1. makes a fresh team copy, an owner key with no passphrase and a small git project; starts `up` and the page server (`--person maya --project`); makes the passkey through New change and confirms a first version with the parts "Sign-up" and "Calendar view";
2. asks "Which sign-up flow?" under "Sign-up" on `#/question/new`, with "Text message sign-up" and "Email link sign-up"; `GET /api/questions` shows it open with two options, `GET /api/queue` has its item, Product's Questions list shows it and marks the part "1 open question";
3. makes two git worktrees of the project, each on its own branch `option/<question slug>/<option slug>`, installs the hooks (`--mode tell`) in each and starts one stand-in helper in each (`tools/real-session/standin_claude.py`, no model), told to record its task with the option's `claim` line from `GET /api/questions`; each option shows its helper's work;
4. saves a research note that supports "Text message sign-up" (`hooks note --supports <option id>`, saved by Maya, since Priya has confirmed nothing on this team and a note needs a person who has); the question page shows it as that option's evidence only;
5. on the question page Maya picks "Text message sign-up", resting on the note, and confirms; checks the plan (`/api/graph` holds the picked option as a new part and not the other), the question's read (picked, set aside with its work still listed, rested on the note), the question page, Product, the change page of the pick and the Graph screen (question, options, note, the set-aside option dimmed, a line to the new part);
6. hearing: reads what each stand-in helper heard (the hook words in its stream, saved as `heard-text-message.txt` and `heard-email-link.txt`): the picked helper hears "Your option ... was picked by Maya at ..." and carries on; the set-aside helper hears "... was set aside by Maya at ..., who picked ... Leave your files and your branch as they are. Stop." and its stand-in stops with its files unchanged and its branch kept. Before either helper steps, one more small change is confirmed after the pick (the case where a later change follows the pick), and each helper must still hear its own sentence. A stop-mode hook run for the set-aside helper's next tool call is refused and the picked helper's is not. `heard_pick` is true on both options' work, and the question page and the AI helpers screen show it.

It prints one line per check (`ok: ...` or `FAIL: ...`); a failed check is counted, a picture is saved as `fail-NN.png`, and the run goes on. At the end it prints the total and exits 0 only when every check passes and the page console has no errors.

## What it saves
`question-new.png`, `question-open.png`, `product-question.png`, `queue-question.png`, `graph-question.png`, `question-picked.png`, `change-picked.png`, `helpers-heard.png` (1440 x 900, with the night sky the app always draws), also `product-picked.png` and `graph-question-picked.png`, `checks.txt` (the run's output) and the two `heard-*.txt` files.

## What it starts and stops
`up` (twice), the page server, the two stand-in helpers and the headless browser. It prints each process id as it starts it, stops each by its id (SIGTERM, then a kill after a wait), also on Ctrl-C or SIGTERM, prints the ids it stopped, and deletes its temporary folder. The browser is closed by Playwright.

## What it does not prove
- The helpers are the stand-in: they make no model call, and the check proves what the hooks tell a helper and what the stand-in does with it, not what a real model does.
- The virtual authenticator is not a real fingerprint reader (`tools/passkey-check/`).
- It confirms with a no-passphrase owner key made for the run.
- One laptop on one team copy; the build button (`can_build`) is not drawn in this step of the build, so the claim line stands in for it.
- The hook words show the time of day in the machine's own time zone; the page shows the time in the browser's (UTC here).
