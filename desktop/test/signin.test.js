'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { createSignIn } = require('../signin.js');

// a stand-in GitHub as a fetch: device codes always work; the token request answers from `tokens`
function gh(tokens, interval = 0.01) {
  const calls = [];
  const fetch = async (url, opts) => {
    calls.push(url);
    const json = async () => {
      if (url.endsWith('/login/device/code')) return { device_code: 'D' + calls.length, user_code: 'CODE-' + calls.length, interval, expires_in: 900 };
      if (url.endsWith('/login/oauth/access_token')) return tokens.length ? tokens.shift() : { error: 'authorization_pending' };
      if (url.endsWith('/user')) return { login: 'jonathan-gh', id: 7 };
      return { id: 1 };
    };
    return { status: url.endsWith('/ssh_signing_keys') ? 201 : 200, json };
  };
  return { fetch, calls };
}
const memoryStore = () => { const s = { saved: 0, forgot: 0 }; return Object.assign(s, { available: () => true, saveKey() { s.saved++; }, saveIdentity(i) { s.identity = i; }, forgetKey() { s.forgot++; } }); };
const make = (g, store, onSignedIn = async () => {}) => createSignIn({ fetch: g.fetch, base: 'http://b', api: 'http://a', clientId: 'cid', productName: 'p', store, onSignedIn });
const until = async (f) => { for (let i = 0; i < 400 && !f(); i++) await new Promise((r) => setTimeout(r, 5)); assert.ok(f(), 'timed out'); };

test('a sign-in run shows a code, waits, registers the key and reports the identity once', async () => {
  const g = gh([{ error: 'authorization_pending' }, { access_token: 'T' }]);
  const store = memoryStore();
  let got = null;
  const s = make(g, store, async (id) => { got = id; });
  await s.start();
  assert.equal(got.login, 'jonathan-gh');
  assert.equal(s.state.phase, 'done');
  assert.equal(s.running(), false);
  assert.equal(store.saved, 1);
  assert.equal(store.identity.login, 'jonathan-gh');
});

test('cancelling stops the polling at once, even in a long wait, and a fresh run starts with a new code', async () => {
  const g = gh([], 60); // a wait of 60 seconds between polls
  const s = make(g, memoryStore());
  const first = s.start();
  await until(() => s.state.phase === 'code');
  assert.equal(s.state.code, 'CODE-1');
  const polled = g.calls.filter((u) => u.endsWith('access_token')).length;
  s.reset('idle');                      // choosing another copy during sign-in
  await first;                          // the old run ends at once, not after 60 seconds
  assert.equal(s.running(), false);
  assert.deepEqual([s.state.phase, s.state.code], ['idle', '']);
  const second = s.start();
  await until(() => s.state.phase === 'code');
  assert.equal(s.state.code, 'CODE-2');  // a fresh device code
  assert.equal(g.calls.filter((u) => u.endsWith('access_token')).length, polled); // the old run polled no more
  s.cancel();
  await second;
});

test('a token that arrives after a cancel is dropped: no user lookup, no key', async () => {
  const g = gh([{ access_token: 'LATE' }], 0.01);
  const store = memoryStore();
  const slow = g.fetch;
  let release;
  g.fetch = async (url, o) => { if (url.endsWith('access_token')) await new Promise((r) => { release = r; }); return slow(url, o); };
  const s2 = createSignIn({ fetch: (u, o) => g.fetch(u, o), base: 'http://b', api: 'http://a', clientId: 'cid', productName: 'p', store, onSignedIn: async () => { throw new Error('must not sign in'); } });
  const run = s2.start();
  await until(() => typeof release === 'function');
  s2.cancel();
  release();
  await run;
  assert.equal(store.saved, 0);
  assert.ok(!g.calls.some((u) => u.endsWith('/user')));
});

test('no client id or no encryption means nothing starts', async () => {
  const g = gh([]);
  const none = createSignIn({ fetch: g.fetch, base: 'b', api: 'a', clientId: '', productName: 'p', store: memoryStore(), onSignedIn: async () => {} });
  await none.start();
  assert.equal(g.calls.length, 0);
  const noenc = createSignIn({ fetch: g.fetch, base: 'b', api: 'a', clientId: 'x', productName: 'p', store: { ...memoryStore(), available: () => false }, onSignedIn: async () => {} });
  await noenc.start();
  assert.equal(g.calls.length, 0);
});

test('a denied code starts over with a plain line; a network failure ends in an error the page can retry', async () => {
  const g = gh([{ error: 'access_denied' }, { access_token: 'T' }]);
  let notices = [];
  const s = make(g, memoryStore());
  const watch = setInterval(() => { if (s.state.notice) notices.push(s.state.notice); }, 2);
  await s.start();
  clearInterval(watch);
  assert.ok(notices.some((n) => /Cancel/.test(n)));
  assert.equal(s.state.phase, 'done');
  const down = createSignIn({ fetch: async () => { throw new Error('offline'); }, base: 'b', api: 'a', clientId: 'x', productName: 'p', store: memoryStore(), onSignedIn: async () => {} });
  await down.start();
  assert.equal(down.state.phase, 'error');
  assert.match(down.state.message, /Could not reach GitHub/);
  assert.equal(down.running(), false);
});

// ---- keeping the permission (switch github_keep) ----------------------------------------------

const KEPT_TOKEN = 'ghu_KEPTSECRETKEPTSECRET';
function ghKeep(tokens, { login = 'emma-gh', id = 77, interval = 0.01 } = {}) {
  const calls = []; const forms = [];
  const fetch = async (url, opts) => {
    calls.push(url);
    if (opts && opts.body) forms.push({ url, body: opts.body });
    const json = async () => {
      if (url.endsWith('/login/device/code')) return { device_code: 'D' + calls.length, user_code: 'CODE-' + calls.length, interval, expires_in: 900 };
      if (url.endsWith('/login/oauth/access_token')) return tokens.length ? tokens.shift() : { error: 'authorization_pending' };
      if (url.endsWith('/user')) return { login, id };
      return { id: 1 };
    };
    return { status: url.endsWith('/ssh_signing_keys') ? 201 : 200, json };
  };
  return { fetch, calls, forms };
}
const keepStore = (over = {}) => { const k = { saved: [], forgot: 0, order: [] }; return Object.assign(k, { async save(r) { k.order.push('keep.save'); k.saved.push(r); }, async forget() { k.order.push('keep.forget'); k.forgot++; return true; } }, over); };
const makeKeep = (g, store, keep, extra = {}) => createSignIn({ fetch: g.fetch, base: 'http://b', api: 'http://a', clientId: 'cid', productName: 'p', store, onSignedIn: async () => {}, keep, ...extra });
const GRANTED = { access_token: KEPT_TOKEN, scope: 'write:ssh_signing_key' };

test('a run with keep asks for the signing key only, keeps one record, and the token is never in the state', async () => {
  const g = ghKeep([{ error: 'authorization_pending' }, GRANTED]);
  const keep = keepStore(); const store = memoryStore();
  const s = makeKeep(g, store, keep);
  const seen = [];
  const watch = setInterval(() => seen.push(JSON.stringify(s.state)), 1);
  await s.start();
  clearInterval(watch);
  seen.push(JSON.stringify(s.state));
  assert.equal(new URLSearchParams(g.forms.find((f) => f.url.endsWith('/device/code')).body).get('scope'), 'write:ssh_signing_key');
  assert.equal(keep.saved.length, 1);
  assert.equal(keep.saved[0].access_token, KEPT_TOKEN);
  assert.equal(keep.saved[0].login, 'emma-gh');
  assert.equal(store.saved, 1);
  assert.equal(s.state.phase, 'done');
  assert.ok(seen.length > 1);
  assert.ok(seen.every((t) => !t.includes(KEPT_TOKEN) && !t.includes('access_token')));
});

test('a run with keep ends in a plain error, with the token nowhere in the state, when GitHub granted something without the signing-key permission', async () => {
  const g = ghKeep([{ access_token: KEPT_TOKEN, scope: 'read:user' }]);
  const keep = keepStore(); const store = memoryStore();
  const s = makeKeep(g, store, keep);
  await s.start();
  assert.equal(s.state.phase, 'error');
  assert.ok(s.state.message.length > 20);
  assert.ok(!JSON.stringify(s.state).includes(KEPT_TOKEN));
  assert.deepEqual(keep.order, []);
  assert.equal(store.saved, 0);
});

test('a run with keep for the person already signed in keeps the permission and her key', async () => {
  const g = ghKeep([GRANTED]);
  const keep = keepStore(); const store = memoryStore();
  const existing = { login: 'emma-gh', id: '77', public_key: 'k', fingerprint: 'f', title: 't' };
  let got = null;
  const s = makeKeep(g, store, keep, { existingIdentity: () => existing, onSignedIn: async (i) => { got = i; } });
  await s.start();
  assert.equal(got, existing);
  assert.equal(store.saved, 0);
  assert.equal(keep.saved.length, 1);
  assert.ok(!g.calls.some((u) => u.endsWith('/ssh_signing_keys')));
});

test('signOut forgets the permission and then the key, and the state is idle with nothing left', async () => {
  const g = ghKeep([GRANTED]);
  const keep = keepStore(); const store = memoryStore();
  const s = makeKeep(g, store, keep);
  await s.start();
  const order = [];
  keep.forget = async () => { order.push('keep'); return true; };
  store.forgetKey = () => { order.push('key'); };
  assert.deepEqual(await s.signOut(), { ok: true });
  assert.deepEqual(order, ['keep', 'key']);
  assert.deepEqual(s.state, { phase: 'idle', code: '', notice: '', message: '', verification: '' });
  assert.equal(s.running(), false);
});

test('signOut when the permission cannot be removed keeps the key and says so', async () => {
  const g = ghKeep([]);
  const keep = keepStore({ async forget() { throw new Error('locked'); } }); const store = memoryStore();
  const s = makeKeep(g, store, keep);
  const r = await s.signOut();
  assert.equal(r.ok, false);
  assert.ok(r.message.length > 10);
  assert.equal(store.forgot, 0);
  assert.equal(s.state.phase, 'idle');
});

test('signOut during a run waiting for its code cancels the run, then forgets', async () => {
  const g = ghKeep([], { interval: 60 });
  const keep = keepStore(); const store = memoryStore();
  const s = makeKeep(g, store, keep);
  const run = s.start();
  await until(() => s.state.phase === 'code');
  assert.deepEqual(await s.signOut(), { ok: true });
  await run;                                   // the old run ends at once, not after 60 seconds
  assert.equal(s.running(), false);
  assert.equal(keep.forgot, 1);
  assert.equal(store.forgot, 1);
  assert.deepEqual([s.state.phase, s.state.code], ['idle', '']);
});

test('without keep a run is today\'s: the key scope only, no keep call, and signOut forgets only the key', async () => {
  const g = ghKeep([GRANTED]);
  const store = memoryStore();
  const s = makeKeep(g, store, null);
  await s.start();
  assert.equal(new URLSearchParams(g.forms.find((f) => f.url.endsWith('/device/code')).body).get('scope'), 'write:ssh_signing_key');
  assert.equal(store.saved, 1);
  assert.deepEqual(await s.signOut(), { ok: true });
  assert.equal(store.forgot, 1);
});
