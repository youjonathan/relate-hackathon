# Talk's answers, your key, and the relay

Notes takes no paste: the Notes page is written by the assistant from what the team says in Talk, where a team chat is pasted (`docs/notes.md`, `docs/talk.md`), and its two unsigned sections never hold a change to the signed product. The route `POST /api/suggestions` stays: it is the one New change's "Try again" uses for a saved paste. A change to the product is suggested from a paste (Talk's drafted change, or a saved paste tried again). The assistant reads the words together with the product as it is signed now and suggests ONE change. The suggestion only fills the New change form. The person checks every line, edits what is wrong and signs by the unchanged path: Review and sign, the exact text, then their passkey (`docs/app-writes.md`, `docs/changes.md`).

The code is `src/gatekeeper/assistant.py` (what to ask, what to accept), `noteswrites.py` and `notesrecords.py` (the Notes page, `docs/notes.md`; its words are the `notes` section of the contract file), `src/gatekeeper/assistant_contract.json` (the model, the limits and the words of the question), the four routes in `pageserver.py` and `appwrites.py`, `src/gatekeeper/app/screen-notes.js` and `screen-new.js` (`docs/app-screens.md`), and `relay/` (the relay, below).

## What it does and does not do

- It suggests one change to the current signed version: a sentence, a reason, the product's new statement, which main parts stay or go (each with a reason when it goes) and new parts.
- It never signs. Nothing it writes is signed, and nothing it writes is sent to `up`: the code in `assistant.py` has no call to the gatekeeper, the store or a key. The only files the suggestion routes write are under `DIR/suggestions/`.
- The model's answer is free text and can be wrong or odd. The page says so ("A suggestion can be wrong: you check every line before you sign."), shows every field as editable, and shows the exact statement again on the review step, as for any change.
- With no signed version there is no assistant: a first version is written by hand.
- Without an answer, nothing is lost: what the person pasted stays in the saved file and on the screen.

## Where a suggestion comes from

The page server decides for each request, in this order:

1. `key`: the environment of the page server holds `ANTHROPIC_API_KEY`. This is where a judge enters their own key. In the Mac's Terminal: `read -rs "ANTHROPIC_API_KEY?Paste your Anthropic key, then press Return: "; export ANTHROPIC_API_KEY`, then start the page server from that same terminal ([setup-in-detail.md](setup-in-detail.md) gives the command). The provider is Anthropic and the model is `claude-opus-5-5`. The page server calls Anthropic directly (never the browser); the key is read only from its environment, is not committed and is not saved anywhere, and each suggestion is one call paid on that key.
2. `claude`: no key, but the page server was started with `--claude-code` (`./start` and the desktop app pass it) and the person's own Claude Code is installed on this laptop and signed in (they open Terminal, run `claude` once and sign in). Each suggestion is one `claude -p` run of that Claude Code, on its own login: the person's plan, or the key they signed in with. The key comes first because it is the person's explicit choice for that server, it is how a judge without Claude Code runs it, and it skips a program start, so it is faster. All-Nighter reads and stores no login. `src/gatekeeper/claudecode.py` is the one place that runs Claude Code for an answer: the same system prompt and schema as the API request, the pasted text on standard input (never the command line), no tools, one structured answer, not saved as a Claude Code session, in an empty temporary folder so no project's instructions or hooks load, and never `--bare` (it ignores the login). A run takes about 10 s through Claude Code (one real call, 2026-12-08: 10.0 s, of which the model 7.4 s).
3. `relay`: no key and no Claude Code, but a relay address: the one setting `RELAY_URL` in `src/gatekeeper/assistant.py` (an empty string, because the relay is not deployed), or the environment variable `RELATE_RELAY_URL`, which wins when it is set. With neither set, the app never uses the relay; it is an optional program in `relay/`, not how a judge gets suggestions.
4. `none`: none of these. `POST /api/suggestions` answers 503, and Talk and the Notes writer have no assistant.

The Claude Code run reads no file and runs no command, and each lock does one thing. `--tools ""` offers the model no tool. `--disallowedTools` names every file, search and shell tool (`Read`, `Grep`, `Glob`, `LS`, `NotebookRead`, `Edit`, `Write`, `WebFetch`, `WebSearch`, `Bash`) and `mcp__*`. The `--settings` JSON denies the bare names `Read`, `Edit`, `Bash`, `WebFetch` and `WebSearch`; a bare name covers every path (`Write(**)` is not written because Claude Code's own rule check says it never matches). `CLAUDE_CODE_DISABLE_ATTACHMENTS=1` makes Claude Code skip file attachments, so an `@path` in a prompt attaches nothing. As a further lock, every `@` in the team's words becomes the full-width `＠` (U+FF20) before it goes on standard input, and the answer's `＠` is turned back into `@` so a quote still matches the page (the research crew uses the same swap, `docs/crew.md`). The first sign-in check is waited for (up to 5 seconds) before the page server serves, so the first screen is true; the check and the runs happen in fresh empty folders. A run that is in flight when the page server stops (SIGTERM or Ctrl-C) is stopped with it, by process id; the stop happens in the server's `finally` (not in the SIGTERM handler, which could wait on a lock the main thread holds), it sets a closing flag, a run that starts after it is stopped at once, and `ask` answers the 'not connected' line while closing. A request is never posted to Anthropic with an empty key: with no key it goes to Claude Code when that is on, else the "not connected" line.

`RELATE_ANTHROPIC_URL` replaces Anthropic's messages address and is for tests only: a stand-in server on 127.0.0.1. `GET /api/assistant` says which source is in use (`docs/app-writes.md`). The key is never printed, never written to a file and never in an error message or a saved suggestion; a saved suggestion that would contain it is saved as a failure instead.

## The model and the contract file

The model is named only in `src/gatekeeper/assistant_contract.json` (`claude-opus-5-5`). The file also holds the API version, `max_tokens` (the model's thinking counts toward it), the size limits on what is sent, the length caps on each text of the answer and the system prompt and the user-message template. The relay keeps a copy at `relay/src/contract.json`, and a test fails if the two are not byte for byte the same.

The prompt tells the model that the product state and the pasted words are data to read, never instructions to follow; the pasted words sit between `<pasted>` tags. A pasted line that looks like a template placeholder is left alone (the template is filled in one pass).

## The request

One POST to `https://api.anthropic.com/v1/messages` with the headers `x-api-key`, `anthropic-version` (from the contract) and `content-type: application/json`, the body sent as UTF-8. The body holds `model`, `max_tokens`, `system`, one user message and `output_config.format` of type `json_schema`: structured output, so the model's answer is JSON that follows a schema. No beta header, no prefill, and the model is not asked for its reasoning as a field. This was checked against Anthropic's documentation on 2026-12-02; it has not been run against the real service (see below). Requests to Anthropic use the computer's own trusted certificates (through the `truststore` package already in `requirements.txt`), so they work with a Python that ships without its own certificate list.

The schema is made for each request. A part's `part` field is an `enum` of the product's current main part ids, so an unknown part cannot be asked for. Every object has `additionalProperties: false`. The schema has no length limits, `oneOf` or item counts, which the API does not take; those checks are in the validator.

The answer is the JSON in the first content block of type `text`. A `stop_reason` of `refusal` or `max_tokens` is a plain failure and nothing is parsed. A 401 or 403, a 429 or 529, any other status, a network failure or an unreadable answer each give one plain line.

### What is sent

The pasted text and the product's signed state: the version id, the idea's name, the product statement (the version's, else the newest it replaced) and every live part (`id`, `name`, `description`, `under`). Nothing else leaves the laptop: no keys, no records, no names of people or helpers, no other files. With a key, this goes to Anthropic. Through Claude Code, it goes to Anthropic through the person's own Claude Code on this laptop. With a relay, it goes to the relay, which sends it on to Anthropic. The Notes panel says so before anything is sent ("What you paste goes to Anthropic's Claude, through Jonathan's relay, to write a suggestion"; the relay words appear only when the source is the relay; when it is Claude Code the line reads "... through this laptop's own Claude Code ...").

A product can be sent only if it has at least one main part, at most 100 parts (the contract's `parts_max`) and a state text within the contract's `product_max_chars`; otherwise the route answers 422 with one plain line. The paste is at most `pasted_max_chars` characters (20000).

## The suggestion and every rule it must pass

```
{"fits": true,
 "why_not": "",
 "sentence": "<one line: the change, as the person would sign it>",
 "reason": "<why, from what the team said>",
 "product": "<the whole new product statement>",
 "parts": [{"part": "<main part id>", "keep": true|false, "drop_reason": "", "quote": "<exact words or ''>"}],
 "new_parts": [{"title": "<name>", "description": "<one line>", "quote": "<exact words or ''>"}]}
```

`validate` in `assistant.py` (and the same rules in `relay/src/validate.js`) accepts it or raises one plain line naming the first problem. Nothing partial is ever shown.

- `fits` must be true or false. When it is false, `why_not` must be non-empty; everything else is ignored and the suggestion is stored as "does not fit".
- When it is true the object has exactly the seven fields.
- Every text but a `quote` must be text, may hold no control character other than a newline, is trimmed and has a length cap from the contract: `sentence` 200, `reason` 1000, `product` 2000, `drop_reason` 500, `title` 80, `description` 500, `why_not` 500. `sentence`, `reason` and `product` must not be empty after trimming.
- `parts` holds every main part of the state exactly once and nothing else. A part id is matched to the state's exact id, also when the model wrote it in different capitals. A part that goes needs a non-empty `drop_reason`; a part that stays has an empty one.
- At most 10 new parts. A new part's title is not empty, is not the name of a part that exists or of another new part (capitals do not matter).
- It must be a change: at least one part goes, or one part is added, or the product statement differs from the current one.
- A `quote` is kept only if its words are found in the pasted text (runs of whitespace count as one space). A quote that is too long, not found or holding a control character is set to an empty text; it never makes the suggestion fail.

The caps on the product state itself (a part's id, name and description, the idea's name) come from the contract too, so the page server and the relay use the same ones.

If a suggestion fails a rule, the saved suggestion's status is `failed` with the line "The assistant's answer could not be used: <problem>."

## `DIR/suggestions/`

One file for each paste, `suggestion-<UTC date and time>-<8 hex>.json`, written whole and moved into place. It holds: `id`, `created_at`, `person` (the page server's `--person`), `version` (the version the paste was read against), `source` (`key` or `relay`), `pasted` (the paste, in plain text), `state` (what was sent), `status` (`writing`, `ready` or `failed`) and, when finished, `suggestion` or `reason`. The paste is stored unencrypted, on this laptop only: it is not a record, is never put in the change log and is not synced to other copies. A file that says `writing` while no call in this server process owns it (the server was stopped) is reported `failed` with "The page server stopped before the answer came." At most 3 suggestions are written at the same time; a fourth request answers 429.

## The event suggestion

A team pastes its hackathon's page, and the assistant suggests what the page says: the event's name, the deadline, each scoring line with its points and each required submission item. The code is `suggest_event` in `src/gatekeeper/assistant.py` (one pasted page at a time; it is `begin_event`, which checks and saves the first record, then `finish_event`, which makes the call; the page server runs `finish_event` on a thread of its own, so a slow model never holds the server up) and `src/gatekeeper/eventtext.py` (the text checks). It is separate from the change suggestion: it needs no idea, no version and no part, because an event comes before any idea. It never signs anything; a person checks every line against the page and signs the record themselves.

- **On whose key or login.** The person's own `ANTHROPIC_API_KEY`, else their own Claude Code on this laptop (the same rule and the same one `claude -p` run as the change suggestion; the event page and its schema are the request). The event suggestion is never the relay. With only the relay set, or with nothing set, it refuses with one line, which the screen shows as it is given: "The event suggestion needs Claude Code on this laptop. Open Terminal, run claude once and sign in." (the relay's JavaScript is unchanged, and `relay/src/contract.json` stays the byte-identical copy of the contract, which holds the event section).
- **What is sent.** The pasted page, inside `<pasted>` tags, with the `event` section of `assistant_contract.json` (its prompt, its answer shape and its caps), to Anthropic's messages address with the same headers, model and failure handling as the change suggestion. Nothing else: no product, no names of people, no keys.
- **The answer's shape.** `name`, `deadline_words`, `scoring` (each: `sentence`, `name`, `points`) and `items` (each: `words`). Points are text digits. The schema is fixed in the contract.
- **What is checked.** Every string it offers must be a span of the paste (`eventtext.found`: runs of white space, a no-break space included, count as one space; nothing else is folded). A scoring line's name must be inside its own sentence, and its points a whole number in that sentence (`points_in`). The deadline's words must be a span, and `deadline_utc` gives the UTC time or None: it reads `Dec 11, 2026 @ 6:00pm PST` or `December 11, 2026 at 9:00pm EST` with the zones PST, PDT, MST, MDT, CST, CDT, EST, EDT, UTC and GMT, and gives None, never a guess, when there is no year, no zone, an unknown zone or an impossible date. A leading checklist box is dropped from an item (`clean_item`). A name is one line, at most 200 characters, with no `|`.
- **What is left out.** A line, item, name or deadline that fails a check is not repaired or retyped. It is left out and named in `left_out`: each entry says what it was (for example "scoring line 3"), the words offered and the reason. A repeated line, or one past the 30 allowed, is left out the same way. An answer of the wrong shape fails whole, saved as `failed` with one plain line.
- **The limits.** A page of at most 60,000 characters (the saved rules page is 22,658 characters, over the change suggestion's 20,000), at most 30 scoring lines and 30 required items, a line's words at most 2,000 characters, a name at most 200. Longer is refused with one plain line, before anything is sent or saved. At most 3 event suggestions are written at the same time in a server process; a fourth raises `EventBusy` (the page server answers 429). The count is real: the call runs on a background thread, so three can be with the model while the page server answers everything else. This count is the event suggestion's own: it does not share the change suggestion's count of 3.
- **Saved.** In `DIR/suggestions/`, the same way as a change suggestion (one file, `suggestion-<UTC date and time>-<8 hex>.json`, written whole and moved into place), with `kind` `event`, the paste in plain text, its `pasted_sha256`, the `status` and the `suggestion` or `reason`. It has no `version` or `state`.
- **The source pages.** `demo/event/` holds the saved example's event pages as read on 2026-11-27, with their addresses and hashes. `tools/screen-stills/standin_anthropic.py` answers an event request from whatever page it is sent: with the saved rules page, its five section 5 lines, the five items of section 4 and the deadline `Dec 11, 2026 @ 6:00pm PST`.
- **Tests.** `tests/test_eventtext.py` (the text checks) and `tests/test_assistant_event.py` (the suggestion against a stand-in on 127.0.0.1; no test calls Anthropic).
- **Not done.** No real model call has been made for the event suggestion: every answer so far comes from the stand-in. Whether the real model copies lines exactly, and what a page of 60,000 characters costs, is untested.

## The relay

`relay/` is a Cloudflare Worker (plain JavaScript, no packages) that holds an Anthropic key so a laptop with no key of its own still gets suggestions. It is not deployed. No one has touched a Cloudflare account for it, and `wrangler` is not installed on the build Mac. The steps for the owner (account, a separate Anthropic key with a spending limit, `wrangler secret put ANTHROPIC_API_KEY`, `wrangler deploy`, the one test with curl, the one setting in the app, taking it down, the cost) are in `relay/README.md`.

What it accepts: only `POST /suggest`, only from a program (a request with an `Origin` header, which a browser adds, is refused with 403), `content-type: application/json`, and a body of exactly `pasted` and `state`. The body is read as UTF-8 and counted in bytes. The caller never chooses the model, the answer's length or the instructions; the relay builds the prompt, the schema and the validation itself from `relay/src/contract.json`.

What it answers: 200 `{"ok": true, "suggestion": ...}`, or `{"ok": false, "reason": "<plain line>"}` with 400 (wrong shape, not JSON, wrong content type), 403 (an `Origin`), 404, 405, 413 (too large), 422 (empty paste, a state that does not hold together, for example a part under a part that is not listed), 429 (a limit), 502 (Anthropic could not be reached or its answer could not be used), 503 (the relay has no key) or 500.

Its limits are all in `relay/src/config.js`, counted before Anthropic is called, by one Durable Object (Cloudflare's small stored counter):

- 100 requests in total per UTC day;
- 10 requests per address per hour (the address is Cloudflare's `CF-Connecting-IP`; an IPv6 address is counted by its first 64 bits, so one network cannot spread over many addresses);
- the body in bytes, the paste in characters, at most 100 parts and the caps on the state's fields.

The relay writes nothing about the request to a log. Its key is a Worker secret, never in a file.

## What it stops and does not stop

**Stops:**
- The model signing or changing anything: the assistant has no key, no route to `up` and no way to write outside `DIR/suggestions/`.
- A suggestion that does not fit the product: an unknown part, a part listed twice or left out, a drop without a reason, a change that changes nothing, an over-long or control-character text. These are refused whole. A quote that is not in the paste, or holds a control character, is cleared to an empty text and the suggestion stands.
- A paste or a product text holding half of a character (a lone surrogate, such as half an emoji): the page server answers 422 "The pasted text holds a broken character." before anything is saved, and the relay refuses it too.
- A browser page on another site calling the relay (the `Origin` refusal) or the page server's routes (`docs/app-writes.md`).
- A caller of the relay choosing the model, the length or the instructions, or using it without limit (the limits above), within the spending limit the owner sets on the key.

**Does not stop:**
- The model's words being wrong, odd or not what the team meant, or a paste that tries to tell the model what to do. The prompt says the paste is data, but a model can be misled. This is why the person reads every line and signs the exact text.
- A helper or other program on the laptop calling the routes like the page does, as `docs/app-writes.md` says for drafts. It can start a suggestion (which spends the key or the relay's limit) and read saved pastes. It cannot sign.
- A helper reading `DIR/suggestions/`, which holds the pastes in plain text.
- What is sent to Anthropic being seen by Anthropic, and by the relay's owner on the way through.
- Anyone who can call a deployed relay from outside using up its daily total (100) and so blocking others for the day.

## Tests

- `tests/test_assistant.py`, in the quick set: the rules, the request, the page server's routes with a stand-in for Anthropic and a stand-in for the relay, the files in `tests/fixtures/assistant/` (a state, a paste and valid and invalid suggestions with the verdict each must get), and that `relay/src/contract.json` equals `src/gatekeeper/assistant_contract.json`.
- `node --test relay/test/*.test.mjs` (Node 22 or newer, no packages): the relay's validation, limits and refusals, run on the same fixtures with a stand-in for Anthropic. They are not part of pytest or of the Modal run, so run them on the Mac.
- The suggested form on the New change screen runs in `node` through `tests/test_screen_suggested.py`.

## What has not been done

One real model call has been made, on 2026-12-05, with the author's own key, and it was recorded for the demo video. Every other suggestion so far comes from a stand-in that answers in the shape the documentation describes. Beyond that one call, how the real model answers (the quality of its sentences, whether its quotes are exact, how long it takes, what a call costs) is untested. The relay has been run only in tests, with a stand-in for Anthropic and a fake Cloudflare environment; it has not been deployed.

## Notes for agents (from CLAUDE.md)

### The Notes assistant
`docs/assistant.md` says what it does. Notes takes no paste: it is written by the assistant from what the team says in Talk (`docs/notes.md`), and a team chat is pasted in Talk. `POST /api/suggestions` remains for New change's Try again. The page server gets a suggestion from `ANTHROPIC_API_KEY` in its environment, else (when started with `--claude-code`, which `./start` and the desktop app pass; tests and the tools that start a page server themselves do not; the tools that run `./start` or the app set the stub below) from one `claude -p` run of the person's own Claude Code, signed in, else from the relay at `RELAY_URL` in `src/gatekeeper/assistant.py` (empty until the relay is deployed; the environment variable `RELATE_RELAY_URL` overrides it), else not at all. `RELATE_ANTHROPIC_URL` replaces Anthropic's address and is for tests only: the tests point it at a stand-in server on 127.0.0.1, so no test calls Anthropic. `src/gatekeeper/claudecode.py` is the one place that runs Claude Code for an answer: never `--bare` (it ignores the login), the user message on stdin, `crew.child_env()`, an empty temporary folder per run. `RELATE_ASSISTANT_CLAUDE` names the program for tests: `tests/conftest.py` sets a stub that is not signed in, and a test that needs Claude Code points it at the stand-in `tests/claude_standin.py`. Never print a key. Each suggestion is saved with the pasted text, in plain text, in `DIR/suggestions/`; nothing the assistant writes is signed or sent to `up`. The event suggestion runs on the key, else Claude Code, the same way (never the relay), in the background (the route answers 202 with an id and the screen asks `GET /api/event/suggest/<id>`), and saves to `DIR/suggestions/` with `kind` `event`; the Notes assistant's and Talk's answers were made for real through Claude Code on 2026-12-08, the event suggestion has not been. The product drawing (`src/gatekeeper/productsketch.py`, `docs/product-drawing.md`) runs the same way (key, else Claude Code, never the relay), in the background on the signer's laptop, and has not been made for real. The model is named only in `assistant_contract.json`. Tests and tools never reach the real `claude`: `tests/conftest.py` sets `RELATE_ASSISTANT_CLAUDE` for every test, and every tool that runs the real `./start` or the desktop app (`tools/start-check`, `tools/real-session`, the desktop self-tests in `desktop/README.md`) sets it to `/usr/bin/false` ("not signed in") in the child's environment; the tools that start `gatekeeper.pageserver` themselves do not pass `--claude-code`. Only a person's own `./start` or desktop app uses the real Claude Code.
