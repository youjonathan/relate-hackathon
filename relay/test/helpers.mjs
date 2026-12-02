// A fake Cloudflare environment: a Durable Object namespace made of the real Counters class on an
// in-memory store, a made-up key, and a stand-in for Anthropic that replaces globalThis.fetch.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import worker, { Counters } from "../src/index.js";

const fix = (name) => fileURLToPath(new URL(`../../tests/fixtures/assistant/${name}`, import.meta.url));
export const state = JSON.parse(readFileSync(fix("state.json"), "utf8"));
export const pasted = readFileSync(fix("pasted.txt"), "utf8");
export const cases = JSON.parse(readFileSync(fix("cases.json"), "utf8"));
export const stateCases = JSON.parse(readFileSync(fix("state_cases.json"), "utf8"));
export const FAKE_KEY = "sk-ant-made-up-for-the-tests-0000";

export function fakeNamespace() {
  const storage = new Map();
  const api = {
    async get(k) { return storage.get(k); },
    async put(k, v) { storage.set(k, structuredClone(v)); },
    async delete(ks) { for (const k of [].concat(ks)) storage.delete(k); },
    async list({ prefix }) { return new Map([...storage].filter(([k]) => k.startsWith(prefix)).map(([k, v]) => [k, structuredClone(v)])); },
  };
  const object = new Counters({ storage: api });
  return {
    storage,
    idFromName: (n) => n,
    get: () => ({ fetch: (url, init) => object.fetch(new Request(url, init)) }),
  };
}

export function makeEnv(extra = {}) {
  return { ANTHROPIC_API_KEY: FAKE_KEY, COUNTERS: fakeNamespace(), ...extra };
}

/** Replace globalThis.fetch with a stand-in for Anthropic; `answer(call)` returns a Response.
 * Returns {calls, restore}. */
export function standIn(answer) {
  const real = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    const call = { url, headers: init.headers, body: JSON.parse(init.body) };
    calls.push(call);
    return answer(call);
  };
  return { calls, restore: () => { globalThis.fetch = real; } };
}

export const anthropicText = (obj, stop = "end_turn") =>
  Response.json({ type: "message", stop_reason: stop, content: [{ type: "thinking", thinking: "x" }, { type: "text", text: typeof obj === "string" ? obj : JSON.stringify(obj) }] });

export function post(body, { headers = {}, ip = "203.0.113.7", raw = false, path = "/suggest", method = "POST" } = {}) {
  const h = { "content-type": "application/json", "cf-connecting-ip": ip, ...headers };
  return new Request(`https://relay.example${path}`, { method, headers: h, body: method === "GET" || method === "HEAD" ? undefined : (raw ? body : JSON.stringify(body)) });
}

export const good = () => ({ pasted, state });
export const call = (req, env, ctx = {}) => worker.fetch(req, env, ctx);

/** Capture console output while `fn` runs. */
export async function captureConsole(fn) {
  const out = [];
  const saved = {};
  for (const m of ["log", "info", "warn", "error", "debug"]) {
    saved[m] = console[m];
    console[m] = (...a) => out.push(a.map((x) => (typeof x === "string" ? x : JSON.stringify(x))).join(" "));
  }
  try { await fn(); } finally { Object.assign(console, saved); }
  return out;
}
