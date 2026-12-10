# The relay

**Switched off: the relay is not deployed, no address is set in the app (`RELAY_URL` in `src/gatekeeper/assistant.py` is empty), and the app never uses it. A judge uses their own Anthropic key (`ANTHROPIC_API_KEY`, see the main README).** The rest of this page describes the program and how it could be deployed.

A small program that runs on Cloudflare (a company that runs programs on the internet for you). It holds your Anthropic key so a laptop that has no key of its own can still get a suggestion in Notes. The app's page server sends it the pasted words and the product as it is written; the relay builds the question for Claude itself, checks the answer with the same rules as the app, and sends back only the suggestion. It is not deployed yet. Nothing in this folder has touched Cloudflare or Anthropic.

What it accepts: only `POST /suggest`, only from the page server (a request that carries an `Origin` header, which is what a browser adds, is refused), only a JSON body of exactly `pasted` and `state`. The caller can never choose the model, the length of the answer or the instructions.

## What you do, in order

Run all of this from the `relay/` folder of the repo.

1. **Get wrangler** (Cloudflare's command-line tool). It needs Node.js installed on your Mac (check with `node --version`; get it from nodejs.org if it is missing). The easy way is to put `npx` in front of every `wrangler` command below (`npx wrangler login`, and so on): the first time, it asks once whether to download wrangler; say yes. `npm install -g wrangler` also works.
2. **Log in to your own Cloudflare account.** Make a free account at cloudflare.com if you have none. Then run `wrangler whoami`. The login on this Mac may belong to a teammate, for another project: if the account or email it prints is not yours, run `wrangler logout`, then `wrangler login` and sign in as yourself. Check `wrangler whoami` again before going on. A new Cloudflare account may first be asked to choose its workers.dev subdomain (the second half of the address your relay gets): wrangler asks, or in the dashboard go to Workers, then Your subdomain.
3. **Make a separate Anthropic key for the relay, with a spending limit.** In the Anthropic Console (platform.claude.com):
   - Settings, then Workspaces, then Create workspace. Make one just for the relay.
   - Settings, then API keys: create a key and choose that workspace for it. Do not reuse a key you use for anything else.
   - Set the monthly cap at Settings, then Spend limits (platform.claude.com/settings/spend-limits). Under "Workspace limits" pick the relay's workspace, press "Set limit" beside "Monthly spend limit", and type the most you are happy to lose in a month. An email notification when it is close is optional. This limit is your real protection: the relay's own limits (below) are a second fence.
4. **Deploy.** `wrangler deploy`. It prints the address, which looks like `https://relate-relay.<your-subdomain>.workers.dev`. Until the key is set in the next step, the relay answers every request with a 503 line, which is harmless.
5. **Put the key in as a secret.** Run `wrangler secret put ANTHROPIC_API_KEY` and paste the key at the prompt. Never write it in a file, a chat or a command line.
6. **Test it with one curl.** This sends a made-up product and a made-up chat and costs a few cents:
   ```
   curl -s https://relate-relay.<your-subdomain>.workers.dev/suggest \
     -H 'content-type: application/json' \
     -d '{"pasted":"Jonathan: lets drop the pins. Matthew: agreed, do it.","state":{"version":"v1","idea":"Clipboard","product":"You paste earlier copies from the keyboard.","parts":[{"id":"pins","name":"Pins","description":"","under":null}]}}'
   ```
   You should get back `{"ok":true,"suggestion":{...}}`. Before the key is set you get a 503 line, which is also the relay working as it should.
7. **The one setting in the app.** In `src/gatekeeper/assistant.py` set `RELAY_URL = "https://relate-relay.<your-subdomain>.workers.dev"` (the base address, without `/suggest`) and commit it. To try it before committing, start the page server with the environment variable `RELATE_RELAY_URL` set to the same address instead.

## The limits and how to change them

The request limits are in `relay/src/config.js`: 10 requests per address per hour, and 100 requests in total per UTC day. An IPv4 address counts as itself; an IPv6 address counts by its first 64 bits, because one person's connection owns a whole block of IPv6 addresses (the address is what Cloudflare reports as `CF-Connecting-IP`). The text lengths (the pasted text, the product and each of its fields, at most 100 parts, the largest request body), the whitespace definition and the model come from `relay/src/contract.json`, which must stay a byte-identical copy of `src/gatekeeper/assistant_contract.json` (a test in the repo checks that). After editing `config.js`, run `wrangler deploy` again. The counters live in a Cloudflare "Durable Object" that wrangler makes on the first deploy; you do nothing for it.

## Take it down

`wrangler delete` removes the program from Cloudflare. Then, in the Anthropic Console, delete the relay's key (or its workspace). Set `RELAY_URL` back to `""` in the app.

## What it costs

Cloudflare: the free plan covers this (100 calls a day is far below its free allowance). The Durable Object for the counters is also on the free plan, which allows the SQLite kind.

Anthropic charges per call, and the relay's calls use the model named in the contract (`claude-opus-5-5`). At the time of writing Opus 5.5 is listed at 4 dollars per million tokens in and 20 dollars per million tokens out; check Anthropic's current pricing page, because prices change. A normal call (a short chat and a small product) costs a few cents. The worst case is a very long text in a language that takes many tokens a character (non-English): about 56 cents a call (the most it can send plus the contract's 8000 tokens of output). At 100 calls a day that is up to about 56 dollars a day. That is why the spending limit in step 3 matters: set it to what you are happy to lose, and lower `totalPerDay` in `config.js` if you want a tighter fence.

## Tests

From the repo root: `node --test relay/test/*.test.mjs` (Node 22 or newer; no packages to install). They call the Worker directly with a fake Cloudflare environment, a made-up key and a stand-in for Anthropic, so they cost nothing and send nothing. Run `wrangler dev` only if you want to try it locally with a real key in a file named `.dev.vars` (never commit it; it and any `.env` file are ignored).
