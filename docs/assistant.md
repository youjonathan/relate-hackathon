# The Notes assistant and the relay

A person pastes what the team said (a transcript, a chat, rough notes) into Notes. The assistant reads it together with the product as it is signed now and suggests ONE change. The suggestion only fills the New change form. The person checks every line, edits what is wrong and signs by the unchanged path: Review and sign, the exact text, then their passkey (`docs/app-writes.md`, `docs/changes.md`).

The code is `src/gatekeeper/assistant.py` (what to ask, what to accept), `src/gatekeeper/assistant_contract.json` (the model, the limits and the words of the question), the four routes in `pageserver.py` and `appwrites.py`, `src/gatekeeper/app/screen-notes.js` and `screen-new.js` (`docs/app-screens.md`), and `relay/` (the relay, below).

## What it does and does not do

- It suggests one change to the current signed version: a sentence, a reason, the product's new statement, which main parts stay or go (each with a reason when it goes) and new parts.
- It never signs. Nothing it writes is signed, and nothing it writes is sent to `up`: the code in `assistant.py` has no call to the gatekeeper, the store or a key. The only files the suggestion routes write are under `DIR/suggestions/`.
- The model's answer is free text and can be wrong or odd. The page says so ("A suggestion can be wrong: you check every line before you sign."), shows every field as editable, and shows the exact statement again on the review step, as for any change.
- With no signed version there is no assistant: a first version is written by hand.
- Without an answer, nothing is lost: what the person pasted stays in the saved file and on the screen.

## Where a suggestion comes from

The page server decides for each request, in this order:

1. `key`: the environment of the page server holds `ANTHROPIC_API_KEY`. This is where a judge enters their own key: `export ANTHROPIC_API_KEY="sk-ant-...your key..."` in the terminal, then start the page server from that same terminal (the README gives the command). The provider is Anthropic and the model is `claude-opus-5-5`. The page server calls Anthropic directly (never the browser); the key is read only from its environment, is not committed and is not saved anywhere, and each suggestion is one call paid on that key.
2. `relay`: no key, but a relay address: the one setting `RELAY_URL` in `src/gatekeeper/assistant.py` (an empty string, because the relay is not deployed), or the environment variable `RELATE_RELAY_URL`, which wins when it is set. With neither set, the app never uses the relay; it is an optional program in `relay/`, not how a judge gets suggestions.
3. `none`: neither. Notes shows its "not connected" panel and `POST /api/suggestions` answers 503.

`RELATE_ANTHROPIC_URL` replaces Anthropic's messages address and is for tests only: a stand-in server on 127.0.0.1. `GET /api/assistant` says which source is in use (`docs/app-writes.md`). The key is never printed, never written to a file and never in an error message or a saved suggestion; a saved suggestion that would contain it is saved as a failure instead.

## The model and the contract file

The model is named only in `src/gatekeeper/assistant_contract.json` (`claude-opus-5-5`). The file also holds the API version, `max_tokens` (the model's thinking counts toward it), the size limits on what is sent, the length caps on each text of the answer and the system prompt and the user-message template. The relay keeps a copy at `relay/src/contract.json`, and a test fails if the two are not byte for byte the same.

The prompt tells the model that the product state and the pasted words are data to read, never instructions to follow; the pasted words sit between `<pasted>` tags. A pasted line that looks like a template placeholder is left alone (the template is filled in one pass).

## The request

One POST to `https://api.anthropic.com/v1/messages` with the headers `x-api-key`, `anthropic-version` (from the contract) and `content-type: application/json`, the body sent as UTF-8. The body holds `model`, `max_tokens`, `system`, one user message and `output_config.format` of type `json_schema`: structured output, so the model's answer is JSON that follows a schema. No beta header, no prefill, and the model is not asked for its reasoning as a field. This was checked against Anthropic's documentation on 2026-12-02; it has not been run against the real service (see below).

The schema is made for each request. A part's `part` field is an `enum` of the product's current main part ids, so an unknown part cannot be asked for. Every object has `additionalProperties: false`. The schema has no length limits, `oneOf` or item counts, which the API does not take; those checks are in the validator.

The answer is the JSON in the first content block of type `text`. A `stop_reason` of `refusal` or `max_tokens` is a plain failure and nothing is parsed. A 401 or 403, a 429 or 529, any other status, a network failure or an unreadable answer each give one plain line.

### What is sent

The pasted text and the product's signed state: the version id, the idea's name, the product statement (the version's, else the newest it replaced) and every live part (`id`, `name`, `description`, `under`). Nothing else leaves the laptop: no keys, no records, no names of people or helpers, no other files. With a key, this goes to Anthropic. With a relay, it goes to the relay, which sends it on to Anthropic. The Notes panel says so before anything is sent ("What you paste is sent to Anthropic's Claude, through Jonathan's relay, to write a suggestion"; the relay words appear only when the source is the relay).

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

No real model call has been made: there is no Anthropic key on the build Mac. Every suggestion so far comes from a stand-in that answers in the shape the documentation describes. How the real model answers (the quality of its sentences, whether its quotes are exact, how long it takes, what a call costs) is untested, and the request itself has been checked only against the documentation. The relay has been run only in tests, with a stand-in for Anthropic and a fake Cloudflare environment; it has not been deployed.
