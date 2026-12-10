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
