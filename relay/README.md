# The relay

A small program that runs on Cloudflare (a company that runs programs on the internet for you). It holds your Anthropic key so a laptop that has no key of its own can still get a suggestion in Notes. The app's page server sends it the pasted words and the product as it is written; the relay builds the question for Claude itself, checks the answer with the same rules as the app, and sends back only the suggestion. It is not deployed yet. Nothing in this folder has touched Cloudflare or Anthropic.

What it accepts: only `POST /suggest`, only from the page server (a request that carries an `Origin` header, which is what a browser adds, is refused), only a JSON body of exactly `pasted` and `state`. The caller can never choose the model, the length of the answer or the instructions.

## What you do, in order

Run all of this from the `relay/` folder of the repo.

1. **Install wrangler** (Cloudflare's command-line tool). Either `npm install -g wrangler`, or put `npx` in front of every `wrangler` command below (`npx wrangler login`, and so on).
2. **Log in to your own Cloudflare account.** Make a free account at cloudflare.com if you have none. Then run `wrangler whoami`. The login on this Mac may belong to a teammate, for another project: if the account or email it prints is not yours, run `wrangler logout`, then `wrangler login` and sign in as yourself. Check `wrangler whoami` again before going on.
3. **Make a separate Anthropic key for the relay, with a spending limit.** In the Anthropic Console (console.anthropic.com), make a new workspace just for the relay, then a new API key inside it (Settings, then API keys). Then set a monthly spending limit on that workspace: Settings, then Limits. The wording in the Console changes, so if you do not see it, look for the Limits page. The limit is your real protection: the relay's own limits (below) are a second fence. Do not reuse a key you use for anything else.
4. **Put the key in as a secret.** Run `wrangler secret put ANTHROPIC_API_KEY` and paste the key at the prompt. Never write it in a file, a chat or a command line. (If wrangler says the worker does not exist yet, answer yes to creating it, or do step 5 first and then this step.)
5. **Deploy.** `wrangler deploy`. It prints the address, which looks like `https://relate-relay.<your-subdomain>.workers.dev`.
6. **Test it with one curl.** This sends a made-up product and a made-up chat and costs a few cents:
   ```
   curl -s https://relate-relay.<your-subdomain>.workers.dev/suggest \
     -H 'content-type: application/json' \
     -d '{"pasted":"Maya: lets drop the dashboard. Theo: agreed, do it.","state":{"version":"v1","idea":"Shifts","product":"Volunteers sign up for shifts.","parts":[{"id":"dashboard","name":"Dashboard","description":"","under":null}]}}'
   ```
   You should get back `{"ok":true,"suggestion":{...}}`. Without a key set you get a 503 line, which is also the relay working as it should.
7. **The one setting in the app.** In `src/gatekeeper/assistant.py` set `RELAY_URL = "https://relate-relay.<your-subdomain>.workers.dev"` (the base address, without `/suggest`) and commit it. To try it before committing, start the page server with the environment variable `RELATE_RELAY_URL` set to the same address instead.

## The limits and how to change them

They are all in `relay/src/config.js`: 10 requests per address per hour (the address is what Cloudflare reports as `CF-Connecting-IP`), 200 requests in total per UTC day, and the largest sizes of the request. The text lengths and the model come from `relay/src/contract.json`, which must stay a byte-identical copy of `src/gatekeeper/assistant_contract.json` (a test in the repo checks that). After editing `config.js`, run `wrangler deploy` again. The counters live in a Cloudflare "Durable Object" that wrangler makes on the first deploy; you do nothing for it.

## Take it down

`wrangler delete` removes the program from Cloudflare. Then, in the Anthropic Console, delete the relay's key (or its workspace). Set `RELAY_URL` back to `""` in the app.

## What it costs

Cloudflare: the free plan covers this (200 calls a day is far below its free allowance). The Durable Object for the counters is also on the free plan, which allows the SQLite kind.

Anthropic charges per call, and the relay's calls use the model named in the contract (`claude-opus-5-5`). A rough upper bound: one call can send at most about 15,000 tokens in and receive at most 8,000 tokens out (the contract's `max_tokens`, and the model's thinking counts toward it). I assumed a price of 15 dollars per million tokens in and 75 dollars per million tokens out, which is the price I know for earlier Opus models and may not be this model's price: check Anthropic's current pricing page. At that price the worst call is about 0.23 + 0.60, so under 1 dollar. A normal call (a short chat and a small product) is much less, likely a few cents. At the default limit of 200 calls a day the worst case is therefore on the order of 100 to 150 dollars a day, and a real day is a small fraction of that. That is why the spending limit in step 3 matters: set it to what you are happy to lose, and lower `totalPerDay` in `config.js` if you want a tighter fence.

## Tests

From the repo root: `node --test relay/test/*.test.mjs` (Node 22 or newer; no packages to install). They call the Worker directly with a fake Cloudflare environment, a made-up key and a stand-in for Anthropic, so they cost nothing and send nothing. Run `wrangler dev` only if you want to try it locally with a real key in a file named `.dev.vars` (never commit it; it is ignored).
