// The relay: a Cloudflare Worker that holds the Anthropic key so a laptop without one still gets
// suggestions. Only the page server calls it (never a browser). It builds the prompt, the schema
// and the limits itself from contract.json; the caller sends only the pasted words and the
// product state. Nothing here logs the key, a header or the pasted words.
import { config, contractData as contract } from "./config.js";
import { SuggestionError, strip, validate } from "./validate.js";

const chars = (s) => [...s].length;
const isObject = (x) => x !== null && typeof x === "object" && !Array.isArray(x);

function reply(status, body, extra = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store", ...extra },
  });
}
const fail = (status, reason, extra) => reply(status, { ok: false, reason }, extra);

// ---- the request the page server sends ---------------------------------------------------------

class Refusal extends Error {
  constructor(status, reason) {
    super(reason);
    this.status = status;
  }
}

function str(obj, name, cap, label) {
  const v = obj[name];
  if (typeof v !== "string") throw new Refusal(400, `${label} is missing or is not text.`);
  if (!v.isWellFormed()) throw new Refusal(422, `${label} holds a broken character.`);
  if (chars(v) > cap) throw new Refusal(413, `${label} is too long.`);
  return v;
}

/** The product state in the order the prompt expects, or a Refusal. */
export function cleanState(state) {
  const want = (obj, names, label) => {
    if (!isObject(obj)) throw new Refusal(400, `${label} must be an object.`);
    const have = Object.keys(obj);
    if (have.length !== names.length || !names.every((k) => have.includes(k))) {
      throw new Refusal(400, `${label} has the wrong fields.`);
    }
  };
  want(state, ["version", "idea", "product", "parts"], "The state");
  if (!Array.isArray(state.parts)) throw new Refusal(400, "The state's parts must be a list.");
  if (state.parts.length > config.partsMax) throw new Refusal(413, "The state has too many parts.");
  const clean = {
    version: str(state, "version", config.maxIdChars, "The version"),
    idea: str(state, "idea", config.maxIdeaChars, "The idea"),
    product: str(state, "product", config.maxProductFieldChars, "The product"),
    parts: [],
  };
  const ids = new Set();
  for (const p of state.parts) {
    want(p, ["id", "name", "description", "under"], "A part");
    if (p.under !== null && typeof p.under !== "string") throw new Refusal(400, "A part's under must be text or null.");
    const part = {
      id: str(p, "id", config.maxIdChars, "A part's id"),
      name: str(p, "name", config.maxNameChars, "A part's name"),
      description: str(p, "description", config.maxDescriptionChars, "A part's description"),
      under: p.under,
    };
    if (ids.has(part.id)) throw new Refusal(422, "Two parts have the same id.");
    ids.add(part.id);
    clean.parts.push(part);
  }
  if (clean.parts.some((p) => p.under !== null && !ids.has(p.under))) {
    throw new Refusal(422, "A part sits under a part that is not in the list.");
  }
  if (!clean.parts.some((p) => p.under === null)) throw new Refusal(422, "The product has no main parts.");
  if (chars(stateText(clean)) > config.productMaxChars) throw new Refusal(413, "The product is too long.");
  return clean;
}

function parseBody(raw) {
  let body;
  try {
    body = JSON.parse(raw);
  } catch {
    throw new Refusal(400, "The body is not JSON.");
  }
  if (!isObject(body)) throw new Refusal(400, "The body must be an object.");
  const have = Object.keys(body);
  if (have.length !== 2 || !have.includes("pasted") || !have.includes("state")) {
    throw new Refusal(400, "The body must hold exactly pasted and state.");
  }
  const pasted = str(body, "pasted", config.pastedMaxChars, "The pasted text");
  if (!strip(pasted)) throw new Refusal(422, "The pasted text is empty.");
  return { pasted, state: cleanState(body.state) };
}

// ---- the request to Anthropic: the same as src/gatekeeper/assistant.py -------------------------

const stateText = (state) => JSON.stringify(state, null, 2);

export function userMessage(state, pasted) {
  const values = { state: stateText(state), pasted };
  return contract.user_template.replace(/\{\{(state|pasted)\}\}/g, (_, k) => values[k]);
}

export function schemaFor(state) {
  const mains = state.parts.filter((p) => p.under === null).map((p) => p.id);
  const text = { type: "string" };
  const obj = (props) => ({ type: "object", properties: props, required: Object.keys(props), additionalProperties: false });
  return obj({
    fits: { type: "boolean" },
    why_not: text, sentence: text, reason: text, product: text,
    parts: { type: "array", items: obj({ part: { type: "string", enum: mains }, keep: { type: "boolean" }, drop_reason: text, quote: text }) },
    new_parts: { type: "array", items: obj({ title: text, description: text, quote: text }) },
  });
}

export function anthropicBody(state, pasted) {
  return {
    model: config.model,
    max_tokens: config.maxTokens,
    system: contract.system,
    messages: [{ role: "user", content: userMessage(state, pasted) }],
    output_config: { format: { type: "json_schema", schema: schemaFor(state) } },
  };
}

async function ask(env, state, pasted) {
  let res;
  try {
    res = await fetch(config.anthropicUrl, {
      method: "POST",
      headers: { "x-api-key": env.ANTHROPIC_API_KEY, "anthropic-version": config.anthropicVersion, "content-type": "application/json" },
      body: JSON.stringify(anthropicBody(state, pasted)),
      signal: AbortSignal.timeout(config.anthropicTimeoutMs),
    });
  } catch {
    throw new Refusal(502, "Anthropic could not be reached or did not answer in time. Try again in a minute.");
  }
  if (res.status === 401 || res.status === 403) throw new Refusal(502, "Anthropic did not accept the relay's key. The owner of the relay has to fix it.");
  if (res.status === 429 || res.status === 529) throw new Refusal(502, "Anthropic is busy or the relay's key has used its limit. Try again later.");
  if (res.status !== 200) throw new Refusal(502, `Anthropic could not answer (code ${res.status}). Try again in a minute.`);
  let answer;
  try {
    answer = await res.json();
  } catch {
    throw new Refusal(502, "Anthropic's answer could not be read.");
  }
  if (!isObject(answer)) throw new Refusal(502, "Anthropic's answer could not be read.");
  if (answer.stop_reason === "refusal") throw new Refusal(502, "The assistant declined to write a suggestion for this text.");
  if (answer.stop_reason === "max_tokens") throw new Refusal(502, "The assistant ran out of room before it finished. Try a shorter text.");
  const block = Array.isArray(answer.content) ? answer.content.find((b) => isObject(b) && b.type === "text") : undefined;
  try {
    return JSON.parse(block.text);
  } catch {
    throw new Refusal(502, "The assistant's answer could not be read.");
  }
}

// ---- the limits ---------------------------------------------------------------------------------

async function count(env, address) {
  const stub = env.COUNTERS.get(env.COUNTERS.idFromName(config.counterName));
  const res = await stub.fetch("https://counters/take", { method: "POST", body: JSON.stringify({ address }) });
  return res.json(); // {ok: true} or {ok: false, which: "address"|"day"}
}

/** What is counted as one caller: an IPv4 address whole, an IPv6 address by its first 64 bits
 * (one person owns a whole /64). Anything that is not an address is counted as it is. */
export function addressKey(address) {
  let a = String(address).trim().toLowerCase().replace(/%.*$/, "");
  if (!a.includes(":")) return a;
  const mapped = a.match(/^(.*:)(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (mapped) {
    const [, head, p, q, r, s] = mapped;
    if ([p, q, r, s].some((n) => Number(n) > 255)) return a;
    const hex = (x, y) => ((Number(x) << 8) | Number(y)).toString(16);
    a = `${head}${hex(p, q)}:${hex(r, s)}`;
  }
  const halves = a.split("::");
  if (halves.length > 2) return a;
  const side = (x) => (x === "" ? [] : x.split(":"));
  const head = side(halves[0]);
  const tail = halves.length === 2 ? side(halves[1]) : [];
  const fill = 8 - head.length - tail.length;
  if (halves.length === 1 ? head.length !== 8 : fill < 1) return a;
  const groups = [...head, ...Array(halves.length === 2 ? fill : 0).fill("0"), ...tail];
  if (groups.length !== 8 || groups.some((g) => !/^[0-9a-f]{1,4}$/.test(g))) return a;
  const v4 = groups.slice(0, 5).every((g) => Number.parseInt(g, 16) === 0) && groups[5] === "ffff";
  if (v4) { // an IPv4 address written the IPv6 way is that IPv4 address
    const hi = Number.parseInt(groups[6], 16), lo = Number.parseInt(groups[7], 16);
    return `${hi >> 8}.${hi & 255}.${lo >> 8}.${lo & 255}`;
  }
  return "v6:" + groups.slice(0, 4).map((g) => g.padStart(4, "0")).join(":");
}

/** The Durable Object that holds the counters: one named instance, SQLite-backed. */
export class Counters {
  constructor(ctx) {
    this.storage = ctx.storage;
  }

  async fetch(request) {
    const { address: raw } = await request.json();
    const address = addressKey(raw);
    const now = Date.now();
    const day = new Date(now).toISOString().slice(0, 10);
    // Reads and writes without waiting on anything else run one at a time, so no request slips between.
    const used = (await this.storage.get("day")) ?? { day, n: 0 };
    const today = used.day === day ? used.n : 0;
    const key = `ip:${address}`;
    const recent = ((await this.storage.get(key)) ?? []).filter((t) => now - t < config.hourMs);
    if (recent.length >= config.perAddressPerHour) return Response.json({ ok: false, which: "address" });
    if (today >= config.totalPerDay) return Response.json({ ok: false, which: "day" });
    recent.push(now);
    await this.storage.put(key, recent);
    await this.storage.put("day", { day, n: today + 1 });
    // Forget addresses whose last request is more than an hour old.
    const old = [];
    for (const [k, v] of await this.storage.list({ prefix: "ip:" })) {
      if (!v.length || now - v[v.length - 1] >= config.hourMs) old.push(k);
    }
    if (old.length) await this.storage.delete(old);
    return Response.json({ ok: true });
  }
}

// ---- the Worker ---------------------------------------------------------------------------------

async function handle(request, env) {
  const url = new URL(request.url);
  if (url.pathname !== "/suggest") return fail(404, "There is nothing here.");
  if (request.method !== "POST") return fail(405, "Only POST is accepted.", { allow: "POST" });
  if (request.headers.has("origin")) return fail(403, "Only the page server may call the relay, not a browser.");
  const type = (request.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
  if (type !== "application/json") return fail(400, "The body must be JSON (content-type application/json).");
  const length = request.headers.get("content-length");
  if (length !== null && Number(length) > config.maxBodyBytes) return fail(413, "The request is too large.");
  const raw = await request.text();
  if (new TextEncoder().encode(raw).length > config.maxBodyBytes) return fail(413, "The request is too large.");
  const { pasted, state } = parseBody(raw);

  if (typeof env.ANTHROPIC_API_KEY !== "string" || !env.ANTHROPIC_API_KEY.trim()) {
    return fail(503, "The relay has no key set, so it cannot write suggestions.");
  }
  const address = request.headers.get("cf-connecting-ip") || "unknown";
  const taken = await count(env, address);
  if (!taken.ok) {
    return fail(429, taken.which === "address"
      ? "This address has used its suggestions for this hour. Try again later."
      : "The relay has answered its limit for today. Try again tomorrow.");
  }
  const raw_suggestion = await ask(env, state, pasted);
  try {
    return reply(200, { ok: true, suggestion: validate(raw_suggestion, state, pasted) });
  } catch (e) {
    if (e instanceof SuggestionError) throw new Refusal(502, `The assistant's answer could not be used: ${e.message}`);
    throw e;
  }
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await handle(request, env);
    } catch (e) {
      if (e instanceof Refusal) return fail(e.status, e.message);
      return fail(500, "The relay hit a problem. Try again in a minute."); // nothing logged: it could hold the request
    }
  },
};
