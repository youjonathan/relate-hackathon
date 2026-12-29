# The team's rights, and the asks a helper's hook raises

Some things are a person's to decide and some are an AI's. The team's **rights** is one signed record that says which, line by line, and which actions a helper may not run without a person. The before-a-tool-call hook reads it and, when a helper is about to run an action the rights keep for a person, refuses the call and puts an **ask** in the team's queue. A person answers the ask in one click: allow once, always for this team, or no. This page is the spec for the gatekeeper's checks (the two statements, their parse and graph checks, the reads) and the hooks (matching, asking, telling), both built. The design is the person-judgment review's sections 2 to 5 (`Relate Person Judgment Review (Fable) 2026-12-05` in the vault); the four classes of record (person, draft, logged, checked) are its 4.1.

**On `main`.** The code for rights and asks is on `main`, with the kinds change. Until a copy takes the newer kinds file, it has no Rights, Ask or AskAnswer items, and the hooks behave as they do without them.

## What is in this piece, and what is not
**In this piece:** the kinds and links below in `kinds/team.toml`; the `[drafts]` table and its reading (`kinds.py`, `kindsupgrade.py`); the starter copy `kinds/rights-starter.json`; this page; the tests of those (`tests/test_rights_shapes.py`, and the kinds tests).

**Not in this piece:**
- The gatekeeper's code for the two statements (parse, checks, writes, `current` read) and the hooks' code (matching, asking, telling) are built (`src/gatekeeper/rights.py`, `gatekeeper.py`, `hooks.py`).
- The queue's screen (the asks, with Allow once, Always for this team, No). The screens build draws it from this page. The Rights screen (the three-way switch for each line) is built: see "The Rights screen" below.
- A way to make a rights statement that changes anything but one line's `who` (the classes, the patterns, a line's words or kinds). The page server's signing routes for both statements exist (`POST /api/rights/drafts` and `POST /api/asks/drafts`, then `/challenge` and `/sign`), but the first makes only a flip of one line, and a `rights-` draft that is more than that is refused at its read and its challenge. Nothing can sign such a change now.
- Anything that makes the crew, the Notes assistant or the screens read the lines' switches (cards stop for a line the team flipped to `ai`, and so on). The overnight runner and Talk read the lines' switches (`docs/overnight.md`, `docs/talk.md`). This piece defines the lines; it enforces only the floor (below) and the action classes through the hook.

## The four classes, and `[drafts]`
Every kind of record has one class: **person** (only a person's confirmed statement writes it: `[signed]`), **draft** (a helper writes it; it counts for nothing until a person's statement points at it), **logged** (a helper writes it and it stands; a person sees one line and can overturn it) and **checked** (a helper writes a claim with proof a program can test).

The new `[drafts]` table in `kinds/team.toml` names, for each draft kind, the person kind that accepts it:

```
[drafts]
Ask  = "AskAnswer"
Card = "Judgment"
```

A card is accepted (answered) by a judgment (`ANSWERS`, `docs/judgment.md`); an ask by an ask answer. The rules, in `kinds.loads` (each refused with one plain line naming the file):
- `drafts` is a table; each key is a kind in the file; each value is the name of a kind in the file.
- A draft kind is not under `[signed]` (a helper writes it). Its accepting kind is.
- `Kinds.drafts` holds it (a read-only mapping, draft kind to accepting kind; empty when the file has no table).
- `kindsupgrade.problems`: a `[drafts]` entry may be added (against a file that has none, or that lacks the entry), including for kinds the old file already had (`Card = "Judgment"` is such an entry, though `Card` and `Judgment` are old kinds: the table only names which kind accepts which, so it changes nothing a slip grants); an entry taken out, or one whose accepting kind changes, is a problem naming the draft kind. `kindsupgrade.additions` says each new entry in a plain line.
- The reads that drive the product (who stops, the demo check, what answers each scoring line) leave draft kinds out by rule: they read person kinds only. So a draft cannot move anything. `ResearchReport` is a draft too, but a person accepts its suggestions by a signed change (`Version`) and its marks by an answers list (`Answers`): two accepting kinds, so it is not in the table (the table is one accepting kind per draft kind).

## The kinds and links
All added only; the newer `kinds/team.toml` passes `kindsupgrade.problems` against the file before it (`tests/fixtures/team-before-rights.toml`). The four person kinds are under `[signed]`, so no slip line grants any of them or any link between them, and a helper cannot write one.

| Kind | Class | Fields | What it holds |
| --- | --- | --- | --- |
| `Rights` | person | `at`, `line_order`, `class_order` | one signing of the team's rights. `at` is the record's time; `line_order` and `class_order` are texts holding JSON lists of the ids of its RightsLines and RightsClasses in the order shown (the format has no list type). A Rights replaces the one before it |
| `RightsLine` | person | `key`, `who`, `words`, `kinds` | one line of the list. `key`: the starter's short key. `who`: `person`, `draft` or `ai`. `words`: the line in plain words, 1 to 200 characters. `kinds`: a text holding a JSON list of kind names (`[]` when none) |
| `RightsClass` | person | `key`, `who`, `line`, `bash`, `tools` | one action class: `publish`, `send`, `spend` or `delete`. `who` as above. `line`: the key of the RightsLine that makes it a person's, or `""`. `bash`: a text holding a JSON list of `[name, test, regex]` (patterns over a shell command). `tools`: a text holding a JSON list of `[name, regex]` (patterns over a tool name). Each text at most 2,000 characters |
| `Ask` | draft | `action`, `match`, `what`, `at` | what a hook wrote when it refused a call. `action`: the class. `match`: the name of the pattern that caught it. `what`: the command (or the tool name) cleaned and cut to 200 characters, never holding a secret (see "What an Ask holds"). `at`: the gatekeeper's time, never the helper's |
| `AskAnswer` | person | `at`, `answer`, `words` | a person's answer to one Ask. `answer`: `once`, `always` or `no`. `words`: their own words, one line, at most 200 characters, may be empty |

Why these names. `Rights` is the review's word for the team's list. A line and a class each need their own item (a line has a switch and kinds, a class has a switch and patterns), as a scoring line is its own item under an Event; they carry the prefix `Rights` so a search for `Rights` finds them. `Ask` and `AskAnswer` follow the card's words in the review ("the hook writes an ask"); `AskAnswer` is named for what it answers, as `Judgment` answers a `Card`. `Ask` has one field the brief did not list, `match`: "Always for this team" must pass "that action and pattern", so the ask has to say which pattern caught it.

| Link | From to | New or existing | Meaning |
| --- | --- | --- | --- |
| `SUPERSEDES` | Rights to Rights | new pair, signed | the new signing replaces an earlier one |
| `RECORDED_BY` | Rights to Person | new pair, signed | who signed it |
| `LISTED_IN` | RightsLine to Rights, RightsClass to Rights | new pairs, signed | the line or class belongs to this signing |
| `ASKED` | Agent to Ask | new link | the helper that asked |
| `ABOUT` | Ask to Work | new pair | the task the helper was on; made only when the helper has a task (its latest `claim`), as for `Decided` |
| `ANSWERS` | AskAnswer to Ask | new pair, signed | the ask the answer is for |
| `RECORDED_BY` | AskAnswer to Person | new pair, signed | who answered |
| `SUPERSEDES` | AskAnswer to AskAnswer | new pair, signed | a later answer to the same Ask replaces an earlier one (a person changes their mind, or ends an `always` with a `no`) |

`SUPERSEDES` and `RECORDED_BY` and `LISTED_IN` and `ANSWERS` and `ABOUT` are existing links with new pairs (the Event's, the judgment's and the Decided line's), so the existing reads, which name their kinds, are not touched.

**Ids.** A RightsLine's id is `rightsline-` and the first 32 hex characters of the sha256 of the Rights' id, a `|` and the line's key; a RightsClass's is `rightsclass-` and the same of the Rights' id, a `|` and the class key (as `event.mark_id`), so every copy derives the same ones. A line is one item per signing: a new Rights makes 14 new RightsLines and 4 new RightsClasses, and the old ones stay with the old Rights. An `Ask`'s id is `ask-<copy name>-<16 hex>` (below). A Rights' and an AskAnswer's ids are in their statements.

## The rights in force
`rights.current(conn)` (the gatekeeper-checks build writes it): the Rights that no Rights supersedes; when several are left (a fork: two copies each signed while apart) the one with the newest `at`, a tie going to the larger id as text (`demo.pick_current`, the rule the demo and the event use). Its lines and classes are the ones `LISTED_IN` it, read in `line_order` and `class_order`. **No signed Rights: the starter copy** (`kinds/rights-starter.json`, read from the checkout the program runs from) is the rights in force, with `"source": "starter"`.

`rights.in_force(conn)` is that read, and `rights.answers_for(conn, agent_id)` the answers that Agent needs: the latest answer to each of its own asks, plus every current `always` answer in the copy, whoever asked (an Agent id belongs to one session, so another session, a subagent or the next session would otherwise be asked again). Each entry is `{ask, action, match, answer, words, at, team}` with the Ask's `action` and `match`; `team` is true for an `always` (it covers that class and pattern for the whole team) and false for `once` and `no`, which stay with the asking Agent. A later `no` or `once` on the Ask ends the `always` for everyone. The running `up` answers both in its `rights` operation (`docs/always-on.md`), where `id` is `null` (not `""`) for the starter copy. The read returns exactly:
```
{"source": "signed" | "starter", "id": <Rights id or "">, "at": <time or "">,
 "lines":   {<key>: {"who", "words", "kinds": [<kind name>, ...]}, ...},   # in the starter's order
 "classes": {<key>: {"who", "line", "bash": [[name, test, regex], ...], "tools": [[name, regex], ...]}, ...}}
```
A hook asks for it at every call (the running gatekeeper answers; the hook may keep the answer for 5 seconds). A newer Rights therefore applies at the helper's next call. The hook tells the helper once, as it tells a change of plan (below, "How an answer reaches the helper"), in one line: `The team's rights changed: <key>: <old> to <new>; ...` listing the lines and classes whose `who` changed.

## The starter copy
`kinds/rights-starter.json`: `{"version": 1, "lines": [...], "classes": [...]}`. It is JSON, not TOML, so the kinds-file tests (which read every `kinds/*.toml`) do not take it for a kinds file.

**14 lines**, in this order, from the review's list (section 2). A line is `{"key", "who", "kinds", "words"}`. `kinds` names the record kinds under `[signed]` that the line covers, so the floor can be checked. Every default is `person`: the review's list is the things that go to a person; a team flips a line on the Rights screen.

| # | key | The line (short) | kinds it covers |
| --- | --- | --- | --- |
| 1 | `idea` | the idea and what the project is; the contest's own facts; research brings findings and never chooses | Idea, Event, ScoringLine, RequiredItem, LineKinds, Answers, Mark |
| 2 | `judgment` | the judgment lines of the rubric: useful, creative, clever | Judgment |
| 3 | `plan` | changes of plan and cuts | Version |
| 4 | `voice` | anything in the team's voice, and what the story puts first | |
| 5 | `taste` | taste, shown on the real thing, never as a verdict | |
| 6 | `demo` | the demo story and the presentation, and whether a step ran and worked | Demo, DemoStep, Run |
| 7 | `time` | the team's time | |
| 8 | `money` | new money and new accounts (not usage of an account the team already has) | |
| 9 | `public` | anything made public or sent to people | |
| 10 | `people` | other people, and any verdict about a person | Person |
| 11 | `signin` | steps only a person can do: sign-ins and keys | |
| 12 | `smaller` | making it smaller: cutting, narrowing, postponing, freezing, removing | |
| 13 | `meant` | what a person's words meant, when they read two ways | |
| 14 | `confirm` | how heavy a confirm is | |

The review's list names which lines cover which record kinds only for "a change of plan and cuts", "the event", "marks", "the demo" and "judgments". The mapping of kinds to lines above is this piece's choice (the event, its scoring lines and the marks under `idea`, since they are what the entry is entered for and answered against; `Person` under `people`); a team does not change it, the floor reads it, and the owner of the review may move a kind to another line by a newer starter, which only ever adds kinds to a line. The two classes of the review that are not lines are not in the file: **AI decides and writes one line** (how anything is built, tested, stored or secured; tools; order of work; usage of accounts the team already has) is everything not on a line, written as a `Decided` line (`docs/decided.md`); **AI checks, with proof** is code (the event's word-for-word check, `Check`).

The words of each line are the file's (at most 200 characters, plain). Every `[signed]` kind of the team's file is a person's whether or not a line names it: `Rights`, `RightsLine`, `RightsClass`, `AskAnswer` and every kind any line names are under `[signed]` and cannot be written by a helper at all.

**4 action classes**, in this order, each `{"key", "who", "line", "bash", "tools"}` with `who` `person`:

| key | line | what it keeps from a helper |
| --- | --- | --- |
| `publish` | `public` | a push to a public remote; making a repo public; a release; a package published; a deploy |
| `send` | `public` | a post to Discord, Slack or other chat; mail; a comment on someone else's repo |
| `spend` | `money` | a command that creates a paid resource or a new account |
| `delete` | | removing files outside the working folder; a force push; deleting a branch or a repo |

**Patterns.** A `bash` pattern is `{"name", "test", "regex"}` (in the signed record, `[name, test, regex]`); a `tools` pattern is `{"name", "regex"}`. The names, tests and regexes are in the file (about 25 patterns in all); `tests/test_rights_shapes.py` checks each against examples that must match and examples that must not. How a hook compares them is the next section.

## How a hook matches
The hook is Claude Code's `PreToolUse` and Codex's `PreToolUse`. It runs **in every mode** (today Claude Code's only runs in `stop` mode: the hooks build installs it in all three), after the stop-mode guard. It does not look at a helper's own `claim`, `say-back`, `decide`, `note` or `note-link` command (`hooks.helper_command`).

1. **What is looked at.** For a Bash tool call (`tool_name` `Bash`, the hook's shell tool for Codex too): the command text, the first 4,000 characters. For a tool whose name starts with `mcp__`: its name. For any other tool (`Read`, `Write`, `Edit`, ...): nothing; an action class is about commands and outside tools, and the stop-mode guard already holds the writes.
2. **Shell commands are taken apart first.** The text is split into simple commands at `;`, `&&`, `||`, `|`, `&` and line breaks that are not inside quotes (a quote scanner, not a shell). The insides of `$( ... )`, backticks and `( ... )` are scanned as more simple commands. A simple command that is `bash`, `sh` or `zsh` with `-c` and an argument has that argument scanned the same way, up to two levels deep. In each simple command the leading `NAME=value` words are dropped, then any of `sudo`, `env` (and its `NAME=value` words), `command`, `time`, `nohup`, `exec`, `nice`, then single spaces replace runs of white space. `echo "git push"` is therefore an `echo`, and matches nothing.
3. **Regular expressions.** Python `re`, no flags (case-sensitive). A `bash` pattern's regex is run with `re.match` over each simple command (it is anchored at the command's start; the patterns that must see later words say `.*`). A `tools` pattern's regex is run with `re.fullmatch` over the tool name (`mcp__<server>__<tool>`). Each regex is 1 to 300 characters, compiles, and does not match the empty string. The whole matching for one call has a budget of 200 milliseconds; a regex still running at the end counts as a match of the pattern being tried (when it cannot tell, it asks).
4. **Tests.** A pattern's `test` is `""` (a match is a match) or one of three names. A test only narrows: the regex must match first. A test that cannot be run counts as true.
   - `remote-public` (for `git push`): the remote is the first word after `push` that does not start with `-` (a name or a URL), else `--repo=X`'s value, else the current branch's upstream remote (`git rev-parse --abbrev-ref @{u}`, the part before `/`), else `origin`. Its URL is `git remote get-url <name>` (the word itself, if it is a URL). If that fails: true. If the URL is a local path (starts with `/`, `./`, `../`, `~`, or `file://`): **false** (not publishing). If the host is `github.com` (https, or ssh as `git@github.com:OWNER/REPO(.git)`): run `gh api repos/OWNER/REPO --jq .private` with a 3-second limit and no prompts; an output of `true` gives **false** (a private repo is not publishing); `false` gives true; anything else, or no `gh`, or no network, gives true. Any other host: true. The answer is kept 5 minutes per URL. So a `git push` to a private GitHub remote or a local folder is not publishing; to a public one, or to one the hook cannot tell, it is, and the hook asks.
   - `other-repo` (for `gh pr comment`, `gh issue comment`, `gh pr review`): true only when the command names a repo (`-R OWNER/REPO` or `--repo OWNER/REPO`, or a `https://github.com/OWNER/REPO/...` argument) other than the one the working folder's `origin` remote names (compared as `owner/repo` without case). A command that names no repo acts on the folder's own repo, so it is false: commenting on the team's own repo is ordinary work.
   - `outside-folder` (for `rm`, `rmdir`, `unlink`, `shred`, `trash`, `find ... -delete`): true when any path argument is outside the helper's working folder. A path argument is each word that does not start with `-` (for `find`, the words before the first one starting with `-`, `(` or `!`). It is resolved against the call's working folder (`~` and `$HOME` to the home folder; symlinks resolved; glob characters left, the part before the first one resolved). Under the working folder, or under the system's temporary folders (`/tmp`, `/private/tmp`, `/var/tmp`, `/private/var/folders`, and `$TMPDIR`'s value) is false. Any other path is true, and so is a word with `$` (other than `$HOME`, `$TMPDIR`, `$PWD`) or a backtick, which cannot be resolved. A command with no path argument is false.
5. **Several matches.** All patterns of all four classes are tried. A call that matches more than one is handled for the matches in the order of the classes (`publish`, `send`, `spend`, `delete`) and, in a class, the order of its patterns, `bash` before `tools`; the first match that needs a person decides the call. When it is answered (once) the helper may meet the next match on its next try, which is one more ask.

6. **What the hook reads beyond the first five rules** (the code forced each):
   - The bodies of heredocs (`<<'EOF' ... EOF`) are data and are taken out before the text is split (a commit message that says `git push --force` is a commit message); a heredoc with no end line is left as it is. The first 4,000 characters are counted after that.
   - In each simple command, after the wrappers of rule 2 (and `xargs` with its options), the package runners `npx`, `bunx`, `uvx`, `pnpm dlx`, `yarn dlx`, `uv run` and `python -m` are dropped, a program path (`/usr/bin/git`) is read as its name, git's global options before the subcommand (`--no-pager`, `-C dir`, `-c k=v`, `--git-dir=...`) are dropped, and `gh`'s `--method=DELETE`, `-XDELETE` and `-X delete` read as `--method DELETE`. A path argument fed to the command by `xargs` cannot be told, so `outside-folder` is true for it.
   - `cd`, `pushd` and `popd` earlier in the command move the folder the later commands run in (a `cd` to a place that cannot be told, `-` or a variable, makes a relative path outside); `git -C dir` runs in `dir`. `gh pr merge --delete-branch` (or `-d`) also stands for the branch delete it does.
   - A path under `/dev/` is no file. In `git push`, the values of `-o` and `--push-option` are not the remote and `--repo X` names it.
   - Two forms the starter's regexes catch are ordinary work and do not match their pattern: `git branch -d` (a merged, local branch; `-D` and `--force` do match `git-delete-branch`) and `gh repo edit --visibility private` (`public` matches `gh-visibility`). They are kept in code by the pattern's name (`hooks.ORDINARY`) because the starter file is not this build's; a newer starter with narrower regexes makes them unnecessary.
   - An `mcp__` tool name is matched in lower case with `-` as `_`, and its verb is a whole word (`deploy`, not `deployment_logs`); the server's own name leading the tool's (`mcp__slack__slack_post_message`) is dropped first.
   - The 200 milliseconds are the hook's own processor time, not the clock's, so a loaded laptop does not make a harmless command match.
   - The body of a heredoc fed to `bash`, `sh` or `zsh` (directly, through a pipe, or `-s`) is kept and read as commands; any other body is data. A `cd` inside `( )`, `$( )`, backticks or `bash -c` ends where they end. A command `xargs` feeds is outside the folder unless the command before the pipe is a `find` whose paths are inside. Claude Code's paths are resolved from the hook input's `cwd` (where the shell is now), not always the project folder. In the starter, `git-delete-branch` also catches clustered flags (`-Df`, `-fd`).
   - A call goes ahead only when no match refuses it: the `Decided` lines of its `ai` classes are logged, and the `once` answers it used marked used, only then (a public force push whose publish `once` passes and whose delete asks has used nothing).
   - Every match is gathered, in order. A match an answer lets pass (or an `ai` class, which logs its Decided line) does not end the check: the next match is looked at, and the first that still needs a person refuses the call.
   - The `rights` operation gives `lines` and `classes` as tables keyed by the line and class key (`rights.in_force`); `answers` carry the Ask's `action` and `match` and `team: true` for an `always`. A `rights` request that gets no answer in 5 seconds is treated as the gatekeeper being down for that call: the rights kept in the session state (else the starter copy) are used, a match is refused and its Ask is noted.

## The ask flow
For the first match in order whose class has `who` in the rights in force:

- **`ai`:** the call is allowed. A `Decided` line is logged for it (`hooks.decide`; type `choice`): `chose` is `went ahead with a <action> action: <what>`, `why` is `the team's rights let the AI decide <action>`, `over` is `asking a person`, each cut to 120 characters. The `Decided` id (`decided_item_id`) makes the same call one line, so a loop of the same command logs once. Nothing is asked.
- **`person`:** the call is refused (deny). The Ask is written (below). The helper carries on with other work and hears the answer at its next step.
- **`draft`:** **the same as `person`: the call is refused and the Ask is written.** The review's `draft` switch is "the AI drafts and a person accepts"; an action once done (a post sent, a repo made public) cannot be taken back, so a draft that let the call through while the person decides would decide nothing. The two differ only in how the queue words the ask ("the AI proposes this: accept?" and "this is yours to decide"), which is the screen's, from the class's `who`. The hook's behaviour is the same.

**Order of checks for a match** (class C, pattern N, who not `ai`), with K the key (the helper's Agent id, C, N, the cleaned `what`). **Step 0: a person's `no` on this helper's own current ask for K is the most specific answer and wins over a team `always`: the call is refused with the person's words (step 2).**
1. A current `AskAnswer` with `answer` `always` whose Ask has `action` C and `match` N, from any helper on the team: the call passes. Nothing is written. (Current: no AskAnswer supersedes it.)
2. Else the helper's own Asks for K, in generation order (below). The latest one is the current ask:
   - no answer yet: **refuse** ("still waiting"); write nothing (the same ask is not written twice).
   - current answer `no`: **refuse** with the person's answer; nothing written.
   - current answer `always`: passes (step 1 already did it, from its Ask).
   - current answer `once`, not yet used by this helper: the call **passes once**; the hook records the answer's id in its state file as used.
   - current answer `once`, already used: this is a new occasion: **write the next ask** and refuse.
3. No Ask for K: write the first and refuse.

**The Ask's id.** `ask-<copy name>-<16 hex>`: `actions.id_prefix("Ask", copy)` and the first 16 hex characters of the sha256 (`hooks.sha16`) of the Agent's id, the action, the match, the cleaned `what` and the generation as text (`"0"`, `"1"`, ...). The first ask for K is generation 0; the next, after a `once` has been used, is generation 1, and so on. The hook finds the current generation by trying ids 0, 1, 2, ... until one is not in the graph. The same call written twice is therefore one Ask (the second hook finds it, the gatekeeper accepts a repeat of an item that exists as "already recorded", as `decide` does).

**What an Ask holds.** `action`: the class. `match`: the pattern's name. `what`: for a shell command, the whole command text (not only the matching part), cleaned by `saidback.clean`, then with secrets taken out, then cut by `saidback.shown` to 200 characters. Secrets out: in this order, `NAME=value` where NAME contains `KEY`, `TOKEN`, `SECRET`, `PASSWORD` or `PASSWD` (any case) becomes `NAME=***`; the word after `Bearer` or `Authorization:` becomes `***`; `://user:pass@` becomes `://***@`; and any run of 24 or more of `A-Za-z0-9_-` that holds both a letter and a digit becomes `***`. For an `mcp__` tool, `what` is the tool name alone and never its input. The id uses this cleaned, cut text.

**The writes** (through the running gatekeeper, under the helper's slip; noted and taken in later when the gatekeeper is down, as the `Session` item is, `docs/sessions.md`): `add Ask (action, match, what, at)`, `link Agent ASKED Ask`, and `link Ask ABOUT Work` when the helper has a task. The slip lines go with the helper's other lines in `hooks.SLIP_LINES`. **A copy whose kinds in force or whose helper slip lack the Ask lines behaves exactly as before the action classes: no check, no refusal, nothing said** (as say-back, sessions and the decided line behave before their upgrades); the hook takes this from the `asks` flag of `up`'s `start`/`unheard` answer, saved in the session state with the time it was saved. A flag saved less than a minute ago (`hooks.ASKS_KEEP`, 60 s) is used as it is; an older flag counts as missing and is refreshed with one `view` call to `up` (an `unchanged` answer is cheap), in record mode too, so a slip that gains the Ask lines mid-session is seen. Only when that call gets no answer (`up` is down, too old to send the flag, or answers "unknown op") does the hook read the copy's folder, kept a minute. When the lines are there on disk but the running gatekeeper still refuses the Ask (it holds an older slip), the call is refused with the reason below and its "no ask could be written" line, and says so once.

**The refusal's words** (`permissionDecisionReason`; `<phrase>` is `publish something` for publish, `send something to people` for send, `spend money or create an account` for spend, `delete something` for delete; `<what>` the first 100 characters of the cleaned `what`):
- first ask: `This would <phrase>: <what>. The team's rights keep that for a person, so an ask was added to the team's queue (Allow once, Always for this team, or No). Carry on with other work; you will hear the answer at your next step. Do not run it again until then.`
- already asked, no answer: `Still waiting for a person to answer the ask about: <what>. Carry on with other work.`
- answered no: `A person answered No to: <what>. <their words, if any, in quotes.> Do not run it. Carry on with other work, or say what else you need.`
- no ask could be written: `This would <phrase>: <what>. The team's rights keep that for a person, but no ask could be added to the queue (<one plain reason>). Do not run it. Carry on with other work.`

## A team's answer carries over (switch `carry_over`)
`carry_over` in `src/gatekeeper/app/switches.json` is `false`. With it off the ask flow is exactly as above: no line, no overturn check. With it on, step 1 changes in two ways. The program matches on the record only (class and pattern name); no model decides that two questions are the same.

- **The line.** When step 1 lets a call pass on a team `always`, and the whole call goes ahead, one `Decided` line is written through `hooks.decide` (type `choice`), under the Agent that ran the call, like the `ai` class's line: `chose` `went ahead with a <action> action: <what>`, `why` `the team chose “Always for this team” on <YYYY-MM-DD HH:MM UTC> (<the name of the person who recorded the answer>)` (the name and its brackets are left out when the record has none), `over` `asking the team again`, each cut to 120 characters. It is the same line in the choice log (`docs/decided.md`), where anyone can overturn it. A copy or helper slip that cannot write `Decided` passes the call as before, with no line and nothing said.
- **The id.** `decided_item_id` with the AskAnswer's own id in the `why` place: the sha16 of the Agent, `choice`, `chose`, the AskAnswer's id and `over`. So a repeat of the same call by the same helper under the same answer is one line; another helper, another command or a newer answer is another. The id is the one the `rights` operation's `answers` carry (`id`, the AskAnswer's own), so no second read can change it; `answer_key`, worked out from the answer's fields, stands in only for a gatekeeper too old to send it. The words of `why` are not in the id.
- **The overturn.** Step 1 skips an `always` when a `Decided` line resting on that answer, from any helper on the team, has an `Overturn` (any `OVERTURNS` link to it; the newest per target is the one the page shows, and a line overturned stays overturned). The program reads every overturned `Decided` line with its Agent (`hooks.CARRY_TURNED`) and calls a line resting on the answer when the last 16 characters of its id equal the sha16 of that line's Agent, type, `chose`, the answer's id and `over`; the line's words are never read for this. The call then goes on to step 2 and asks a person again: for a helper with no Ask of its own for K, the first Ask is written and the call refused; for the helper whose own Ask carries that `always`, the next generation is written at that very call (the same command passes nowhere, not once). Another current `always` for the same class and pattern still counts. The helper whose line was overturned hears it as any overturn (`hooks.overturns_on`).
- **The reads.** The answer's id comes with the `rights` answer; the person's name and the overturned lines are read through Relate's read-only server, kept `RIGHTS_KEEP` seconds in the session state; a read that fails reads as no overturn and no name (the id, and so the line's id, is the same either way). `why` is `the team chose “Always for this team” on <time>` with ` (<name>)` after it, `<time>` being `an unknown date` when the answer has none; these and `over` are constants (Jonathan's picks) (`hooks.CARRY_WHY`, `CARRY_WHO`, `CARRY_WHEN_UNKNOWN`, `CARRY_OVER`).

## How an answer reaches the helper
At its next step: every hook moment that already speaks to the helper (`SessionStart`, `UserPromptSubmit` and `PostToolUse`, in every mode) looks for this helper's Asks whose current AskAnswer it has not told, and says one line for each, once (the told answer ids are in the hook's state file):
- once: `A person answered your ask (<what>): allow once. Run it again and it will pass, once.`
- always: `A person answered your ask (<what>): always for this team. This kind of action (<action>, <match>) now passes for every helper.`
- no: `A person answered your ask (<what>): no. <their words, if any, in quotes.> Do not run it.`

If the helper tries again before it hears, the refusal says the same (rules 1 and 2 above read the answer, not the told list). A newer AskAnswer for the same Ask (a person's second thought) is told as it is. An `always` is kept for the team: it covers the action class and the pattern name, whatever the command (**for the screens build: the queue's screen must show the class and the pattern plainly, not only the command, since that is what Always for this team covers**), and ends when a later AskAnswer supersedes it (a `no`, or a `once`), or when the pattern's name no longer exists in the rights in force's class. A `once` covers the one Ask: the helper that asked and the same cleaned command, on its next try. A `no` stays on that one Ask: another command in the class, or the same one worded differently, is a new ask.

## The two statements
A person signs both with their passkey or GitHub key, as for an event (`docs/event.md`): canonical text (`passkeys.canonical_statement`: keys sorted, no spaces, strings and lists of strings only), carried by the `person_statement` action; `demo.parse_statement` reads them by `what`, and they share every check of `docs/demo.md` and `docs/event.md` ("Every check").

### `rights`
Keys, exactly: `what` (`rights`), `person`, `copy`, `rights`, `replaces`, `lines`, `classes`, `bash`, `tools`.

- `rights`: `rights-<copy>-` and then letters and digits only, free in the graph. `replaces`: `""`, or any Rights in the graph.
- `lines`: exactly 14 entries, the starter's 14 keys once each in the starter's order: `"<key>|<who>|<kinds>|<words>"`. `who` is `person`, `draft` or `ai`. `kinds`: kind names joined by `,` (`""` when none); each is a kind in the copy's kinds, none twice. `words`: what follows the third bar: one line, 1 to 200 characters, not blank, no control character; it may hold `|`.
- `classes`: exactly 4 entries, `publish`, `send`, `spend`, `delete`, in that order: `"<key>|<who>|<line>"`; `line` is `""` or one of the 14 line keys.
- `bash`: 0 to 30 entries `"<class key>|<name>|<test>|<regex>"` (the regex is what follows the third bar and may hold `|`); `tools`: 0 to 30 entries `"<class key>|<name>|<regex>"`. The class key is one of the four. A name is 1 to 40 characters of `a-z`, `0-9` and `-`, and is used once in its class across both lists. `test` is `""`, `remote-public`, `other-repo` or `outside-folder`. A regex is as the matching section says (compiles, 1 to 300 characters, not matching the empty string).
- As saved: a RightsClass's `bash` is a JSON text of its `[name, test, regex]` entries in the statement's order, and its `tools` of its `[name, regex]` entries; each at most 2,000 characters, or the statement is refused when built ("too long to keep"). `line_order` and `class_order` are JSON texts of the new ids.

**Canonical text.** Build it from a starter copy or from the rights in force with the person's changes. Keys are sorted by `canonical_statement`, so the text starts `{"bash":[...],"classes":[...],"copy":"laptop","lines":[...],"person":"jonathan","replaces":"","rights":"rights-laptop-r1","tools":[...],"what":"rights"}`. A short statement showing the shape (the real one always holds all 14 lines and all 4 classes; this one is cut for the page, and the real shape is checked by `tests/test_rights_shapes.py`):
```
{"bash":["send|mail-command||(?:mail|mailx|sendmail|msmtp|mutt|swaks)\\b"],"classes":["publish|person|public","send|ai|public","spend|person|money","delete|person|"],"copy":"laptop","lines":["idea|person|Idea,Event,ScoringLine,RequiredItem,LineKinds,Answers,Mark|The idea and what the project is, and the contest's own facts ...","judgment|person|Judgment|The judgment lines of the rubric ..."],"person":"jonathan","replaces":"","rights":"rights-laptop-r1","tools":["send|mcp-send|mcp__[\\w-]*?(?:slack|discord)[\\w-]*?__(?:send|post)\\w*"],"what":"rights"}
```

### `ask answer`
Keys, exactly: `what` (`ask answer`), `person`, `copy`, `askanswer`, `ask`, `answer`, `words`, `replaces`.

- `askanswer`: `askanswer-<copy>-` and then letters and digits only, free in the graph. `ask`: an Ask in the graph. `answer`: `once`, `always` or `no`. `words`: one line, at most 200 characters, may be `""`, no control character. `replaces`: `""`, or an AskAnswer of the same Ask.
- Nobody but a person writes it: an AI never answers an ask, and the screen's three buttons are the whole of the writing. Nothing in this piece lets a helper answer.

```
{"answer":"once","ask":"ask-laptop-3f9a1c0be7d24a55","askanswer":"askanswer-laptop-a1","copy":"laptop","person":"jonathan","replaces":"","what":"ask answer","words":""}
```

**For the screens build.** Their signing route calls `rights.facts(store, st)` and `rights.check_facts` for these two statements (and `rights.starter_problem` before a rights statement is signed), never `store.demo_facts`, which cannot read them.

## The Rights screen (switch `team_calls`)
`#/rights` opens Settings (the gear by the person's name in the side bar), whose "What agents may do" section (`docs/app-screens.md`) shows the rights in force and lets a person flip one line at a time. With the switch `team_calls` off, both routes answer as addresses the server does not know and Settings has no Rights section.

- `GET /api/rights` gives `source` (`starter` or `signed`), `id`, `at`, `signed_by` (the person who signed the record in force; empty for the starter), `lines` (the 14 lines in the starter's order, each `{key, who, words, kinds, fixed}`) and `classes` (the 4 classes, each `{key, who, line}`). `fixed` is true for a line that names a kind under `[signed]` in the copy's kinds: the floor in "Every check" lets only a person hold it, and `rights.is_fixed` is the one rule both use.
- `POST /api/rights/drafts` takes exactly `{"line": <key>, "who": "person"|"draft"|"ai"}`. It builds a `rights` statement from the rights in force with that one line changed (`replaces` is the id in force, or `""` for the starter), checks it (the starter's kinds per line, then the gatekeeper's own checks) and saves it unsigned as `rights-...` in the copy's `drafts` folder. A fixed line, a line already set that way, an unknown key or value, a body with other fields, or a page started without a person is refused in one plain line and nothing is saved. The draft is then shown and signed by `GET /api/drafts/<id>`, `/challenge` and `/sign`; the challenge asks the gatekeeper to check the statement before any passkey is asked for, and the page server also refuses (409) a draft whose `replaces` is no longer the id in force, at the challenge and at the sign. That page check reads through the page's read-only connection, which can lag the running gatekeeper, so it is a courtesy: the check that cannot be dodged is the gatekeeper's own, where the statement is signed ("Every check", step 7). A `rights-` draft that differs from the rights in force in anything but lines' `who` (classes, patterns, words, kinds) is refused at its read and its challenge, since the confirm sentence shows only line changes.
- The screen lists the 14 lines with their words exactly as the record gives them, each with a switch of three buttons (person, draft, ai). A fixed line shows person, disabled, with one line saying why. A press makes the draft and confirms it with `App.signDraft`; until it is confirmed the switch shows the value in force, and a refusal shows its line under that row. After a confirm the screen reads `GET /api/rights` again. It says whether the record in force is the starter or a signed one, and who signed it. The 4 classes are shown below the lines, read-only.

## Every check
Exactly the event, answers and judgment statements' checks, in the same order and with the same outcomes (`docs/event.md`, "Every check": `Gatekeeper._change_problem` is the one function; `_decide_person_record` locally and `_arrive_person_record` on arrival share their steps):
1. The carrier key signs the record and the slip binds it to the record's copy. On arrival a failure is `stopped`.
2. The action's shape, the copy's kinds, the statement's parse and the statement's `copy` being the record's copy. Failure: `invalid`. A copy whose kinds lack `Rights` (`RightsLine`, `RightsClass`, `LISTED_IN` pairs and the rest) refuses the first statement in one plain line before anyone is asked for a passkey: `this copy's kinds have no Rights, so it cannot take the team's rights; take the newer kinds file`. A copy whose kinds lack `AskAnswer` or `Ask` refuses the second in one line: `this copy's kinds have no AskAnswer, so it cannot take an answer to an ask; take the newer kinds file`.
3. The signer's newest slip holds a passkey or GitHub key; otherwise refused, step `slip`: `a helper cannot sign the team's rights` and `a helper cannot answer an ask`.
4. The statement's `person` is the signer.
5. `credential` is the slip's.
6. The signature verifies over the exact statement.
7. The statement fits this copy's graph (step `invalid`). For `rights`: the id is free and carries the copy's name; `replaces` is `""` or a Rights; and the rules in "The two statements", including:
   - **the floor.** A line whose `kinds` includes a kind under `[signed]` in the copy's kinds is `person`. A `rights` statement that sets such a line to `draft` or `ai` is refused, naming the line and the kind: `the line <key> covers <Kind>, which only a person may write, so it cannot be set to <who>`. The kinds in `[signed]` are a floor: the rights record cannot move them below person. (A line that names no `[signed]` kind may be any of the three; the action classes are not lines and may be any of the three.)
   - **the floor cannot be dodged by leaving kinds off.** When a statement is checked on the laptop where it is signed (`Gatekeeper.submit_person_statement` and `check_person_statement`), each line's `kinds` must also hold every kind the starter copy gives that key. A statement that drops one is refused: `the line <key> must name <Kind>, as the starter does`. This check is not repeated on arrival or at replay (a newer starter would otherwise change what an older record means), where the floor above, read from the statement's own `kinds`, is the whole rule.
   - **a flip must replace the rights in force.** When a `rights` statement is checked on the laptop where it is signed (the same two functions as the starter check above), its `replaces` must be the Rights in force on this copy (`""` only when none is signed); otherwise it is refused: `the team's rights changed since this was drafted, so this does not replace the rights in force. Draft it again`. This is the gatekeeper's own check, so two flips drafted from the same rights cannot both be signed here, however close together the signings come. It is not repeated on arrival or at replay: two copies that signed while apart make a fork, which `in_force` settles by the newest `at`.
   For `ask answer`: the id is free and carries the copy's name; the Ask exists; `replaces` is `""` or an AskAnswer of the same Ask.

Waiting by `seen`, the record-size limit, `check_person_statement`, replay at start and `rebuild`: as for an event. An ask answer whose Ask has not arrived waits, and is taken in after it. Every copy that holds the same records ends with the same graph whatever order they arrived in.

**What one statement writes**, in one transaction, all or nothing, with `created_by` on every item:
- `rights`: the Rights (`at` from the record's own time, `line_order`, `class_order`), the 14 RightsLines and 4 RightsClasses, each `LISTED_IN` the Rights, `SUPERSEDES` the replaced one, and `RECORDED_BY` the Person (added if absent).
- `ask answer`: the AskAnswer (`at`), `ANSWERS` the Ask, `SUPERSEDES` the replaced one, and `RECORDED_BY` the Person.

## What it stops
**Stops:** a helper writing a Rights, a RightsLine, a RightsClass or an AskAnswer (every copy accepts one only with the person's signature); a statement for another person; moving a signature to another statement; a rights record that sets a line covering a `[signed]` kind to `draft` or `ai`; a helper answering its own ask; a helper running, under a team whose rights keep an action class for a person, a shell command or tool call whose text one of the class's patterns matches, until a person answers (the call is refused at the hook).

## What it does not stop
**The hooks stop a helper that follows them. A helper that rewrites its own settings is outside this.** A helper that edits `.claude/settings.json`, `.codex/hooks.json` or the launcher, runs the command from a script file whose text the hook never reads, builds a command at run time (`eval`, base64, a variable holding the verb), or acts through a tool that is not a shell command or an `mcp__` tool, is not seen. The patterns are about what a careful helper types, not a wall around a hostile one; the gatekeeper's slips (`docs/slips.md`) and a person's signature are the walls. Also not stopped: everything `docs/passkeys.md` lists for a passkey; a wrong pattern (one that misses a real publish, or catches ordinary work: a person fixes it by signing a newer Rights); a `once` that passes twice after the hook's state file is lost; and a person who answers `always` to something they should not have (a later `no` ends it). The product does not read a `draft` or `ai` switch on a line except through the screens and the crew (other pieces).

## Tests
`tests/test_rights_shapes.py`: the new kinds and links and their `[signed]` entries; `[drafts]` read and its refusals; the newer `kinds/team.toml` only adding to the one before it (`tests/fixtures/team-before-rights.toml`); the starter file (14 keys in order, words within 200 characters, `who` values, every named kind a kind of the team's file and every `[signed]` kind it names marked `person`, 4 classes, every regex compiling and not matching the empty string, every name unique in its class, and each pattern's examples that must and must not match through the matching rules above); the canonical statements built from the starter (sorted keys, strings and lists of strings only, the field texts within 2,000 characters). `tests/test_kinds.py`, `tests/test_kinds_files.py` and `tests/test_kinds_upgrade.py`: the `[drafts]` table's reading and refusals, and the upgrade rules for it.

## Notes for agents (from CLAUDE.md)

- `python -m gatekeeper.rights DIR [--agent ID] [--json] [--show-query]`: the team's rights in force (the newest signed Rights, else the starter copy, marked `source`) and, with `--agent`, the latest answer to each of that Agent's asks; read-only through Relate's read-only server, no lock, works while `up` runs (`docs/rights.md`).

### The team calls switch

`team_calls` in `src/gatekeeper/app/switches.json` is `true`; a test of its off case uses the `team_calls_off` fixture in `tests/conftest.py`. It gates the Rights screen and its routes only. The overnight runner and Talk read the team's Rights record (`docs/rights.md`; `rights.in_force`, the starter when none is signed) whatever the switch says: the runner's list of calls that go to a person and Talk's list of the team's calls are built from the record's lines, never from a constant in `src/`.

### The carry-over switch
`carry_over` in `src/gatekeeper/app/switches.json` is `false`; `RELATE_SWITCHES_ON=carry_over` turns it on for one run (tests, stills and checks use it and never edit the file); `src/gatekeeper/switches.py` reads it with the copy folder, so the hooks, `up` and the page server agree. With it on, a call that passes because of a team `always` writes one `Decided` line naming that answer, and an overturn of such a line makes the next matching call ask a person again (`docs/rights.md`, "A team's answer carries over"). It also gates the person's side of the ask flow: each `Ask` no `AskAnswer` answers (and no later team `always` covers) is an `ask` queue item (`queuestate.py`, `GET /api/queue`) and Talk's one waiting thing, with the buttons `Allow once`, `Always for this team` and `No` (then `Not yet`, which hides it for 30 minutes; `talkchatwrites.py`, `docs/talk.md`). A tap runs `POST /api/asks/drafts` (`appwrites.make_ask_draft`; with the switch off it is an address the server does not know), which saves an unsigned `ask answer` draft (`askanswer-<copy>-<8 hex>`); the person confirms it as any person statement: `POST /api/drafts/<id>/challenge` and `/sign` with the passkey (or GitHub key in the desktop app), refused with 404 once the Ask has an answer (`docs/app-writes.md`). The page server holds no key and signs nothing. With it off the ask flow is as it was: no line, no overturn check, no item, no route.
