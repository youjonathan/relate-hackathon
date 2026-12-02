import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { cases, state, pasted, makeEnv, standIn, anthropicText, post, good, call, captureConsole, FAKE_KEY } from "./helpers.mjs";
import { config } from "../src/config.js";
import { anthropicBody, schemaFor, userMessage } from "../src/index.js";

const validAnswer = () => cases[0].suggestion;

async function run(req, env, answer) {
  const s = standIn(answer ?? (() => anthropicText(validAnswer())));
  try { const res = await call(req, env); return { res, body: await res.json(), calls: s.calls }; }
  finally { s.restore(); }
}

// ---- every fixture case -------------------------------------------------------------------------
for (const c of cases) {
  test(`fixture: ${c.name}`, async () => {
    const { res, body, calls } = await run(post(good()), makeEnv(), () => anthropicText(c.suggestion));
    assert.equal(calls.length, 1);
    if (c.valid) {
      assert.equal(res.status, 200);
      assert.equal(body.ok, true);
      assert.deepEqual(Object.keys(body), ["ok", "suggestion"]);
      for (const [path, want] of Object.entries(c.cleaned ?? {})) {
        const got = path.split(".").reduce((node, k) => node[k], body.suggestion);
        assert.equal(got, want, path);
      }
    } else {
      assert.equal(res.status, 502);
      assert.equal(body.ok, false);
      assert.equal(typeof body.reason, "string");
      assert.deepEqual(Object.keys(body), ["ok", "reason"]);
    }
  });
}

// ---- what is sent to Anthropic ------------------------------------------------------------------
test("the request to Anthropic is built from the contract and the caller's text only", async () => {
  const { calls } = await run(post(good()), makeEnv());
  const [c] = calls;
  const contract = JSON.parse(readFileSync(fileURLToPath(new URL("../src/contract.json", import.meta.url)), "utf8"));
  assert.equal(c.url, "https://api.anthropic.com/v1/messages");
  assert.deepEqual(c.headers, { "x-api-key": FAKE_KEY, "anthropic-version": contract.anthropic_version, "content-type": "application/json" });
  assert.equal(c.body.model, contract.model);
  assert.equal(c.body.max_tokens, contract.max_tokens);
  assert.equal(c.body.system, contract.system);
  assert.deepEqual(c.body, anthropicBody(state, pasted));
  assert.equal(c.body.messages.length, 1);
  assert.ok(c.body.messages[0].content.includes(JSON.stringify(state, null, 2)));
  assert.ok(c.body.messages[0].content.includes(`<pasted>\n${pasted}\n</pasted>`));
  const schema = c.body.output_config.format.schema;
  assert.deepEqual(schema.properties.parts.items.properties.part.enum, ["calendar-view", "dashboard", "google-sign-in", "reminders", "shift-matching"]);
  assert.equal(schema.additionalProperties, false);
  assert.deepEqual(Object.keys(c.body).sort(), ["max_tokens", "messages", "model", "output_config", "system"]);
});

test("pasted words that look like a placeholder are left alone", () => {
  assert.ok(userMessage(state, "{{state}} {{pasted}}").includes("<pasted>\n{{state}} {{pasted}}\n</pasted>"));
  assert.ok(schemaFor(state));
});

test("the state is sent in the canonical key order whatever order the caller used", async () => {
  const shuffled = { parts: state.parts.map((p) => ({ under: p.under, description: p.description, name: p.name, id: p.id })), product: state.product, idea: state.idea, version: state.version };
  const { calls } = await run(post({ state: shuffled, pasted }), makeEnv());
  assert.equal(calls[0].body.messages[0].content, userMessage(state, pasted));
});

test("a model, max_tokens or system from the caller is refused, never used", async () => {
  for (const extra of [{ model: "x" }, { max_tokens: 1 }, { system: "x" }, { schema: {} }]) {
    const { res, calls } = await run(post({ ...good(), ...extra }), makeEnv());
    assert.equal(res.status, 400);
    assert.equal(calls.length, 0);
  }
});

// ---- refusals of the request --------------------------------------------------------------------
const refused = async (req, status, env = makeEnv()) => {
  const { res, body, calls } = await run(req, env);
  assert.equal(res.status, status);
  assert.equal(body.ok, false);
  assert.equal(typeof body.reason, "string");
  assert.equal(calls.length, 0, "Anthropic must not be called");
};

test("other paths and methods", async () => {
  await refused(post(good(), { path: "/" }), 404);
  await refused(post(good(), { path: "/suggest/x" }), 404);
  await refused(post(good(), { path: "/other" }), 404);
  for (const method of ["GET", "PUT", "DELETE", "HEAD"]) await refused(post(good(), { method }), 405);
});

test("an Origin header is refused and no CORS header is ever sent", async () => {
  const { res, calls } = await run(post(good(), { headers: { origin: "https://evil.example" } }), makeEnv());
  assert.equal(res.status, 403);
  assert.equal(calls.length, 0);
  for (const [k] of res.headers) assert.ok(!k.startsWith("access-control-"), k);
  const ok = await run(post(good()), makeEnv());
  for (const [k] of ok.res.headers) assert.ok(!k.startsWith("access-control-"), k);
  const pre = await run(post(good(), { method: "OPTIONS" }), makeEnv());
  assert.equal(pre.res.status, 405);
});

test("content type, bad JSON, wrong shapes", async () => {
  await refused(post("x", { headers: { "content-type": "text/plain" }, raw: true }), 400);
  await refused(post(good(), { headers: { "content-type": "" } }), 400);
  await refused(post("{nope", { raw: true }), 400);
  await refused(post("[]", { raw: true }), 400);
  await refused(post("null", { raw: true }), 400);
  await refused(post({ pasted }), 400);
  await refused(post({ state }), 400);
  await refused(post({ ...good(), extra: 1 }), 400);
  await refused(post({ pasted: 5, state }), 400);
  await refused(post({ pasted, state: "x" }), 400);
  await refused(post({ pasted, state: [] }), 400);
  await refused(post({ pasted, state: null }), 400);
});

test("a content type with a charset is fine", async () => {
  const { res } = await run(post(good(), { headers: { "content-type": "application/json; charset=utf-8" } }), makeEnv());
  assert.equal(res.status, 200);
});

test("state with missing, extra or wrongly typed fields", async () => {
  const bad = (f) => { const s = structuredClone(state); f(s); return post({ pasted, state: s }); };
  await refused(bad((s) => delete s.idea), 400);
  await refused(bad((s) => { s.extra = 1; }), 400);
  await refused(bad((s) => { s.version = 3; }), 400);
  await refused(bad((s) => { s.product = null; }), 400);
  await refused(bad((s) => { s.parts = {}; }), 400);
  await refused(bad((s) => { s.parts[0].extra = 1; }), 400);
  await refused(bad((s) => delete s.parts[0].name), 400);
  await refused(bad((s) => { s.parts[0].under = 4; }), 400);
  await refused(bad((s) => { s.parts[0] = "x"; }), 400);
  await refused(bad((s) => { s.parts[1].id = s.parts[0].id; }), 422);
  await refused(bad((s) => { s.parts[5].under = "nowhere"; }), 422);
  await refused(bad((s) => { s.parts = s.parts.filter((p) => p.under !== null).slice(0, 0); }), 422);
  await refused(bad((s) => { for (const p of s.parts) p.under = "calendar-view"; }), 422);
});

test("too long or too many", async () => {
  await refused(post({ pasted: "a".repeat(config.pastedMaxChars + 1), state }), 413);
  await refused(post({ pasted: "a".repeat(config.pastedMaxChars), state: { ...state, product: "b".repeat(config.productMaxChars + 1) } }), 413);
  const many = structuredClone(state);
  many.parts = Array.from({ length: config.partsMax + 1 }, (_, i) => ({ id: `p${i}`, name: `P${i}`, description: "", under: null }));
  await refused(post({ pasted, state: many }), 413);
  await refused(post("x".repeat(config.maxBodyBytes + 1), { raw: true }), 413);
  const wide = structuredClone(state);
  wide.parts = Array.from({ length: 100 }, (_, i) => ({ id: `p${i}`, name: "n", description: "d".repeat(1000), under: null }));
  await refused(post({ pasted, state: wide }), 413); // the whole state is over product_max_chars
});

test("exactly the largest pasted text is accepted; an empty one is refused", async () => {
  const ok = await run(post({ pasted: "a".repeat(config.pastedMaxChars), state }), makeEnv());
  assert.equal(ok.res.status, 200);
  await refused(post({ pasted: "  \n ", state }), 422);
  await refused(post({ pasted: "", state }), 422);
});

// ---- the key ------------------------------------------------------------------------------------
test("a missing or empty secret is a 503 before anything is counted or called", async () => {
  for (const env of [makeEnv({ ANTHROPIC_API_KEY: undefined }), makeEnv({ ANTHROPIC_API_KEY: "  " })]) {
    await refused(post(good()), 503, env);
    assert.equal(env.COUNTERS.storage.size, 0);
  }
});

// ---- the limits ---------------------------------------------------------------------------------
test("the per-address limit: the next request is a 429 that never reaches Anthropic", async () => {
  const env = makeEnv();
  const s = standIn(() => anthropicText(validAnswer()));
  try {
    for (let i = 0; i < config.perAddressPerHour; i++) assert.equal((await call(post(good(), { ip: "198.51.100.1" }), env)).status, 200);
    assert.equal(s.calls.length, config.perAddressPerHour);
    const res = await call(post(good(), { ip: "198.51.100.1" }), env);
    assert.equal(res.status, 429);
    const body = await res.json();
    assert.equal(body.ok, false);
    assert.match(body.reason, /hour/);
    assert.equal(s.calls.length, config.perAddressPerHour);
    assert.equal((await call(post(good(), { ip: "198.51.100.2" }), env)).status, 200); // another address is fine
    assert.equal(s.calls.length, config.perAddressPerHour + 1);
  } finally { s.restore(); }
});

test("the per-address window slides: an hour later the address may ask again", async () => {
  const env = makeEnv();
  const s = standIn(() => anthropicText(validAnswer()));
  const realNow = Date.now;
  let t = realNow();
  Date.now = () => t;
  try {
    for (let i = 0; i < config.perAddressPerHour; i++) await call(post(good()), env);
    assert.equal((await call(post(good()), env)).status, 429);
    t += config.hourMs + 1;
    assert.equal((await call(post(good()), env)).status, 200);
  } finally { Date.now = realNow; s.restore(); }
});

test("the daily total: once spent, every address gets a 429 and Anthropic is not called; a new UTC day resets it", async () => {
  const env = makeEnv();
  const s = standIn(() => anthropicText(validAnswer()));
  const realNow = Date.now;
  let t = Date.UTC(2026, 11, 2, 10, 0, 0);
  Date.now = () => t;
  try {
    for (let i = 0; i < config.totalPerDay; i++) {
      assert.equal((await call(post(good(), { ip: `10.0.${i >> 8}.${i & 255}` }), env)).status, 200);
    }
    assert.equal(s.calls.length, config.totalPerDay);
    const res = await call(post(good(), { ip: "192.0.2.99" }), env);
    assert.equal(res.status, 429);
    assert.match((await res.json()).reason, /today/);
    assert.equal(s.calls.length, config.totalPerDay);
    t = Date.UTC(2026, 11, 3, 0, 0, 1);
    assert.equal((await call(post(good(), { ip: "192.0.2.99" }), env)).status, 200);
  } finally { Date.now = realNow; s.restore(); }
});

test("a request refused for its shape is not counted", async () => {
  const env = makeEnv();
  await run(post({ pasted }), env);
  assert.equal(env.COUNTERS.storage.size, 0);
});

test("a refused-by-hour request does not use up the day's total", async () => {
  const env = makeEnv();
  const s = standIn(() => anthropicText(validAnswer()));
  try {
    for (let i = 0; i < config.perAddressPerHour + 3; i++) await call(post(good()), env);
    assert.equal(env.COUNTERS.storage.get("day").n, config.perAddressPerHour);
  } finally { s.restore(); }
});

// ---- trouble from Anthropic ---------------------------------------------------------------------
const trouble = async (answer, status = 502) => {
  const { res, body } = await run(post(good()), makeEnv(), answer);
  assert.equal(res.status, status);
  assert.equal(body.ok, false);
  assert.ok(body.reason.length > 0);
  return body.reason;
};

test("refusal and max_tokens are plain failures and never parsed", async () => {
  assert.match(await trouble(() => anthropicText(validAnswer(), "refusal")), /declined/);
  assert.match(await trouble(() => anthropicText(validAnswer(), "max_tokens")), /room/);
});

test("Anthropic errors, garbage and network failure are 502", async () => {
  await trouble(() => new Response("oops", { status: 500 }));
  await trouble(() => new Response(JSON.stringify({ error: { message: FAKE_KEY } }), { status: 401 }));
  await trouble(() => new Response("{}", { status: 429 }));
  await trouble(() => new Response("{}", { status: 529 }));
  await trouble(() => new Response("not json", { status: 200 }));
  await trouble(() => Response.json([1, 2]));
  await trouble(() => Response.json({ stop_reason: "end_turn", content: [] }));
  await trouble(() => Response.json({ stop_reason: "end_turn", content: [{ type: "tool_use" }] }));
  await trouble(() => anthropicText("this is not json"));
  await trouble(() => anthropicText("[1]"));
  await trouble(() => { throw new TypeError("network " + FAKE_KEY); });
});

// ---- the key never leaks ------------------------------------------------------------------------
test("the made-up key is in no response body, no response header and no console output", async () => {
  const seen = [];
  const out = await captureConsole(async () => {
    const answers = [
      () => anthropicText(validAnswer()),
      () => anthropicText(validAnswer(), "refusal"),
      () => new Response(JSON.stringify({ error: { message: FAKE_KEY } }), { status: 401 }),
      () => new Response(`echo ${FAKE_KEY}`, { status: 500 }),
      () => anthropicText(`garbage ${FAKE_KEY}`),
      () => { throw new Error(FAKE_KEY); },
    ];
    for (const a of answers) {
      const s = standIn(a);
      try {
        const res = await call(post(good()), makeEnv());
        seen.push(await res.text(), JSON.stringify([...res.headers]));
      } finally { s.restore(); }
    }
    for (const req of [post({ x: 1 }), post(good(), { headers: { origin: "http://a" } }), post(good(), { path: "/x" })]) {
      const res = await call(req, makeEnv());
      seen.push(await res.text());
    }
    const res = await call(post(good()), makeEnv({ ANTHROPIC_API_KEY: "" }));
    seen.push(await res.text());
  });
  assert.equal(seen.length, 6 * 2 + 4);
  for (const s of seen) assert.ok(!s.includes(FAKE_KEY));
  for (const line of out) assert.ok(!line.includes(FAKE_KEY));
  assert.deepEqual(out, [], "the relay logs nothing");
});

test("the source holds no key, no console call and no CORS", () => {
  for (const f of ["index.js", "validate.js", "config.js"]) {
    const src = readFileSync(fileURLToPath(new URL(`../src/${f}`, import.meta.url)), "utf8");
    assert.ok(!/console\./.test(src), f);
    assert.ok(!/sk-ant/.test(src), f);
    assert.ok(!/access-control/i.test(src), f);
  }
});

test("the contract copy is byte-identical", () => {
  const a = readFileSync(fileURLToPath(new URL("../src/contract.json", import.meta.url)));
  const b = readFileSync(fileURLToPath(new URL("../../src/gatekeeper/assistant_contract.json", import.meta.url)));
  assert.ok(a.equals(b));
});
