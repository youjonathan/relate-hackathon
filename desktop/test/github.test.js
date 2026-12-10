'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const github = require('../github.js');

// a stand-in for fetch: `script` is a list of {status, json} answers in order; every request is recorded
function standIn(script) {
  const calls = [];
  const fetch = async (url, opts) => {
    calls.push({ url, ...opts });
    const next = script.shift();
    if (next instanceof Error) throw next;
    return { status: next.status, json: async () => { if (next.json === undefined) throw new Error('no json'); return next.json; } };
  };
  return { fetch, calls };
}
const noSleep = () => { const waits = []; const f = async (ms) => { waits.push(ms); }; f.waits = waits; return f; };
const CODE = { deviceCode: 'DC', userCode: 'ABCD-1234', interval: 5, expiresIn: 900 };

test('the two GitHub addresses are replaced only in an unpackaged run, and only by a local stand-in', () => {
  const env = { RELATE_GITHUB_BASE: 'http://127.0.0.1:8901', RELATE_GITHUB_API: 'http://127.0.0.1:8902' };
  assert.deepEqual(github.addresses(env, false), { base: 'http://127.0.0.1:8901', api: 'http://127.0.0.1:8902' });
  assert.deepEqual(github.addresses(env, true), { base: 'https://github.com', api: 'https://api.github.com' });
  assert.deepEqual(github.addresses({}, false), { base: 'https://github.com', api: 'https://api.github.com' });
  assert.equal(github.addresses({ RELATE_GITHUB_BASE: 'https://evil.example' }, false).base, 'https://github.com');
  assert.equal(github.addresses({ RELATE_GITHUB_API: 'http://example.com:80' }, false).api, 'https://api.github.com');
});

test('the plain test key store only works in an unpackaged run', () => {
  assert.equal(github.testStore({ RELATE_DESKTOP_TEST_STORE: 'plain' }, false), true);
  assert.equal(github.testStore({ RELATE_DESKTOP_TEST_STORE: 'plain' }, true), false);
  assert.equal(github.testStore({ RELATE_DESKTOP_TEST_STORE: 'yes' }, false), false);
  assert.equal(github.testStore({}, false), false);
});

test('the OpenSSH text is ssh-ed25519, one space and the wire blob; the fingerprint is 4 groups of 4', () => {
  const raw = Buffer.from(Array.from({ length: 32 }, (_, i) => i));
  const text = github.openSshPublicKey(raw);
  const [kind, b64, extra] = text.split(' ');
  assert.equal(kind, 'ssh-ed25519');
  assert.equal(extra, undefined);
  const wire = Buffer.from(b64, 'base64');
  assert.equal(wire.length, 4 + 11 + 4 + 32);
  assert.equal(wire.readUInt32BE(0), 11);
  assert.equal(wire.subarray(4, 15).toString(), 'ssh-ed25519');
  assert.equal(wire.readUInt32BE(15), 32);
  assert.ok(wire.subarray(19).equals(raw));
  assert.ok(github.parseOpenSsh(text).equals(raw));
  const h = crypto.createHash('sha256').update(raw).digest('hex').slice(0, 16);
  assert.equal(github.fingerprint(text), `${h.slice(0, 4)} ${h.slice(4, 8)} ${h.slice(8, 12)} ${h.slice(12, 16)}`);
  assert.match(github.fingerprint(text), /^[0-9a-f]{4}( [0-9a-f]{4}){3}$/);
  assert.throws(() => github.openSshPublicKey(Buffer.alloc(31)));
  for (const bad of ['ssh-rsa ' + b64, text + ' comment', text.replace(' ', '  '), 'ssh-ed25519 ' + b64.slice(0, -4), 'ssh-ed25519 !!!!']) {
    assert.throws(() => github.parseOpenSsh(bad), undefined, bad);
  }
});

test('a made key signs relate-statement-v1 + the text, as unpadded base64url, and the public key verifies it', () => {
  const key = github.makeKey();
  assert.equal(github.fingerprint(key.publicKey), key.fingerprint);
  const sig = github.signStatement(key.privateDer, '{"what":"change of mind"}');
  assert.match(sig, /^[A-Za-z0-9_-]{86}$/); // 64 bytes, no padding
  assert.equal(Buffer.from(sig, 'base64url').length, 64);
  const pub = crypto.createPublicKey({ key: Buffer.concat([Buffer.from('302a300506032b6570032100', 'hex'), github.parseOpenSsh(key.publicKey)]), format: 'der', type: 'spki' });
  assert.equal(crypto.verify(null, Buffer.from('relate-statement-v1\n{"what":"change of mind"}'), pub, Buffer.from(sig, 'base64url')), true);
  assert.equal(crypto.verify(null, Buffer.from('{"what":"change of mind"}'), pub, Buffer.from(sig, 'base64url')), false);
  assert.ok(github.signedBytes('é').equals(Buffer.concat([Buffer.from('relate-statement-v1\n'), Buffer.from('é', 'utf8')])));
});

test('the key title is Relate, the product and UTC time, with no host name', () => {
  const title = github.keyTitle('relate-hackathon', new Date('2026-12-05T09:07:59Z'));
  assert.equal(title, 'Relate relate-hackathon 2026-12-05 09:07');
  assert.ok(title.startsWith('Relate '));
});

test('device code request: form body, client id and scope, Accept and User-Agent', async () => {
  const s = standIn([{ status: 200, json: { device_code: 'DC', user_code: 'ABCD-1234', verification_uri: 'https://github.com/login/device', expires_in: 900, interval: 5 } }]);
  const code = await github.requestDeviceCode({ fetch: s.fetch, base: 'https://github.com', clientId: 'CID' });
  assert.deepEqual(code, { deviceCode: 'DC', userCode: 'ABCD-1234', interval: 5, expiresIn: 900 });
  const c = s.calls[0];
  assert.equal(c.url, 'https://github.com/login/device/code');
  assert.equal(c.method, 'POST');
  assert.equal(c.headers.Accept, 'application/json');
  assert.ok(c.headers['User-Agent']);
  assert.equal(c.body, 'client_id=CID&scope=write%3Assh_signing_key');
});

test('device code request: a refusal says plainly what is wrong', async () => {
  for (const [json, code] of [[{ error: 'device_flow_disabled' }, 'setup'], [{ error: 'incorrect_client_credentials' }, 'setup'], [{}, 'github']]) {
    const s = standIn([{ status: 400, json }]);
    await assert.rejects(github.requestDeviceCode({ fetch: s.fetch, base: 'b', clientId: 'x' }), (e) => e.code === code && e.message.length > 20);
  }
  const down = standIn([new TypeError('fetch failed')]);
  await assert.rejects(github.requestDeviceCode({ fetch: down.fetch, base: 'b', clientId: 'x' }), (e) => e.code === 'network');
});

test('polling: pending, then slow_down adds 5 seconds, then success', async () => {
  const s = standIn([{ status: 200, json: { error: 'authorization_pending' } }, { status: 200, json: { error: 'slow_down', interval: 10 } },
    { status: 200, json: { error: 'authorization_pending' } }, { status: 200, json: { access_token: 'TOKEN', token_type: 'bearer' } }]);
  const sleep = noSleep();
  const token = await github.pollForToken({ fetch: s.fetch, base: 'https://github.com', clientId: 'CID', code: CODE, sleep });
  assert.equal(token, 'TOKEN');
  assert.deepEqual(sleep.waits, [5000, 5000, 10000, 10000]);
  const c = s.calls[0];
  assert.equal(c.url, 'https://github.com/login/oauth/access_token');
  assert.equal(c.headers.Accept, 'application/json');
  assert.ok(c.headers['User-Agent']);
  assert.equal(c.body, 'client_id=CID&device_code=DC&grant_type=urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Adevice_code');
});

test('polling: expired_token, access_denied and running out of time each end with their own code', async () => {
  for (const [error, code] of [['expired_token', 'expired'], ['access_denied', 'denied']]) {
    const s = standIn([{ status: 200, json: { error: 'authorization_pending' } }, { status: 200, json: { error } }]);
    await assert.rejects(github.pollForToken({ fetch: s.fetch, base: 'b', clientId: 'x', code: CODE, sleep: noSleep() }), (e) => e.code === code && !/error|exception/i.test(e.message));
  }
  let t = 0;
  const s = standIn([{ status: 200, json: { error: 'authorization_pending' } }]);
  await assert.rejects(github.pollForToken({ fetch: s.fetch, base: 'b', clientId: 'x', code: { ...CODE, expiresIn: 10 }, sleep: async () => { t += 20000; }, now: () => t }), (e) => e.code === 'expired');
  const odd = standIn([{ status: 500, json: { error: 'weird' } }]);
  await assert.rejects(github.pollForToken({ fetch: odd.fetch, base: 'b', clientId: 'x', code: CODE, sleep: noSleep() }), (e) => e.code === 'github');
  const stopped = standIn([]);
  await assert.rejects(github.pollForToken({ fetch: stopped.fetch, base: 'b', clientId: 'x', code: CODE, sleep: noSleep(), isCancelled: () => true }), (e) => e.code === 'cancelled');
  assert.equal(stopped.calls.length, 0);
});

test('finishing: who she is, a key made, registered with the right title, and the token goes nowhere else', async () => {
  const s = standIn([{ status: 200, json: { login: 'Jonathan-GH', id: 4242 } }, { status: 201, json: { id: 1 } }]);
  const saved = {};
  const id = await github.finishSignIn({ fetch: s.fetch, api: 'https://api.github.com', token: 'SECRET-TOKEN', productName: 'relate-hackathon',
    date: new Date('2026-12-05T10:20:00Z'),
    saveKey: (der) => { saved.der = der; }, saveIdentity: (i) => { saved.identity = i; }, forgetKey: () => { saved.forgot = true; } });
  assert.equal(s.calls[0].url, 'https://api.github.com/user');
  assert.equal(s.calls[0].headers.Authorization, 'Bearer SECRET-TOKEN');
  assert.equal(s.calls[1].url, 'https://api.github.com/user/ssh_signing_keys');
  const body = JSON.parse(s.calls[1].body);
  assert.equal(body.title, 'Relate relate-hackathon 2026-12-05 10:20');
  assert.equal(body.key, id.public_key);
  assert.deepEqual(Object.keys(id).sort(), ['fingerprint', 'id', 'login', 'public_key', 'title']);
  assert.equal(id.login, 'Jonathan-GH');
  assert.equal(id.id, '4242');
  assert.equal(github.fingerprint(id.public_key), id.fingerprint);
  assert.equal(saved.forgot, undefined);
  assert.ok(!JSON.stringify(saved.identity).includes('SECRET-TOKEN'));
  assert.ok(Buffer.from(saved.der).length > 30);
});

test('finishing: when GitHub refuses the key, the private key kept for it is forgotten and no identity is saved', async () => {
  const s = standIn([{ status: 200, json: { login: 'jonathan-gh', id: 1 } }, { status: 422, json: { message: 'key is already in use' } }]);
  const saved = {};
  await assert.rejects(github.finishSignIn({ fetch: s.fetch, api: 'a', token: 't', productName: 'p', date: new Date(),
    saveKey: () => { saved.key = true; }, saveIdentity: () => { saved.identity = true; }, forgetKey: () => { saved.forgot = true; } }), /already in use/);
  assert.deepEqual(saved, { key: true, forgot: true });
  const bad = standIn([{ status: 401, json: {} }]);
  await assert.rejects(github.finishSignIn({ fetch: bad.fetch, api: 'a', token: 't', productName: 'p', date: new Date(), saveKey() { throw new Error('not reached'); }, saveIdentity() {}, forgetKey() {} }), (e) => e.code === 'github');
});

// ---- keeping the permission (switch github_keep) ----------------------------------------------

const TOKEN = 'ghu_SECRETSECRETSECRET';
const fakeKeep = (over = {}) => { const k = { saved: [], forgot: 0, order: [] }; return Object.assign(k, { async save(r) { k.order.push('keep.save'); k.saved.push(r); }, async forget() { k.order.push('keep.forget'); k.forgot++; return true; } }, over); };
const fakeStore = (order, over = {}) => ({ saved: 0, forgot: 0, identity: null,
  saveKey() { order.push('saveKey'); this.saved++; }, saveIdentity(i) { order.push('saveIdentity'); this.identity = i; }, forgetKey() { order.push('forgetKey'); this.forgot++; }, ...over });
const GRANT = { accessToken: TOKEN, scope: 'write:ssh_signing_key', refreshToken: null, expiresIn: null, refreshTokenExpiresIn: null };
const DATE = new Date('2026-12-09T10:00:00Z');
const finish = (s, keep, store, extra = {}) => github.finishSignIn({ fetch: s.fetch, api: 'https://api.github.com', token: TOKEN, productName: 'p', date: DATE,
  saveKey: (d) => store.saveKey(d), saveIdentity: (i) => store.saveIdentity(i), forgetKey: () => store.forgetKey(), keep, grant: GRANT, existing: null, ...extra });

test('the device code asks for the signing key only, and no scope for repo is exported', async () => {
  const answer = { status: 200, json: { device_code: 'DC', user_code: 'ABCD-1234', expires_in: 900, interval: 5 } };
  const a = standIn([answer]);
  await github.requestDeviceCode({ fetch: a.fetch, base: 'b', clientId: 'CID' });
  assert.equal(new URLSearchParams(a.calls[0].body).get('scope'), 'write:ssh_signing_key');
  assert.equal(github.SCOPE, 'write:ssh_signing_key');
  assert.equal(github.KEEP_SCOPE, undefined);
});

test('pollForGrant reads a plain token answer and an expiring one', async () => {
  const plain = standIn([{ status: 200, json: { access_token: 'T1', token_type: 'bearer', scope: 'repo,write:ssh_signing_key' } }]);
  assert.deepEqual(await github.pollForGrant({ fetch: plain.fetch, base: 'b', clientId: 'x', code: CODE, sleep: noSleep() }),
    { accessToken: 'T1', scope: 'repo,write:ssh_signing_key', refreshToken: null, expiresIn: null, refreshTokenExpiresIn: null });
  const expiring = standIn([{ status: 200, json: { access_token: 'T2', token_type: 'bearer', scope: 'repo', expires_in: 28800, refresh_token: 'ghr_R', refresh_token_expires_in: 15897600 } }]);
  assert.deepEqual(await github.pollForGrant({ fetch: expiring.fetch, base: 'b', clientId: 'x', code: CODE, sleep: noSleep() }),
    { accessToken: 'T2', scope: 'repo', refreshToken: 'ghr_R', expiresIn: 28800, refreshTokenExpiresIn: 15897600 });
  const odd = standIn([{ status: 200, json: { access_token: 'T3', expires_in: -1, refresh_token: '', refresh_token_expires_in: 'soon' } }]);
  assert.deepEqual(await github.pollForGrant({ fetch: odd.fetch, base: 'b', clientId: 'x', code: CODE, sleep: noSleep() }),
    { accessToken: 'T3', scope: '', refreshToken: null, expiresIn: null, refreshTokenExpiresIn: null });
});

test('grantedScopes reads the comma form GitHub writes and the space form', () => {
  assert.deepEqual([...github.grantedScopes('repo,write:ssh_signing_key')].sort(), ['repo', 'write:ssh_signing_key']);
  assert.deepEqual([...github.grantedScopes('write:ssh_signing_key repo')].sort(), ['repo', 'write:ssh_signing_key']);
  assert.equal(github.grantedScopes('').size, 0);
  assert.equal(github.grantedScopes(undefined).size, 0);
  assert.equal(github.grantedScopes('write:ssh_signing_key').has('repo'), false);
});

test('permissionRecord has exactly the fields keep.js expects, the expiring ones only when GitHub gave them', () => {
  const who = { login: 'emma-gh', id: '77' };
  assert.deepEqual(github.permissionRecord({ who, grant: GRANT, date: DATE }),
    { v: 1, login: 'emma-gh', id: '77', scope: 'write:ssh_signing_key', access_token: TOKEN, made_at: '2026-12-09T10:00:00.000Z' });
  const rec = github.permissionRecord({ who, grant: { ...GRANT, refreshToken: 'ghr_R', expiresIn: 28800, refreshTokenExpiresIn: 15897600 }, date: DATE });
  assert.equal(rec.refresh_token, 'ghr_R');
  assert.equal(rec.expires_at, '2026-12-09T18:00:00.000Z');
  assert.equal(rec.refresh_token_expires_at, new Date(DATE.getTime() + 15897600 * 1000).toISOString());
});

test('finishing with keep, a new person: the permission is saved before the key is made, and the record is complete', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }, { status: 201, json: { id: 1 } }]);
  const keep = fakeKeep(); const store = fakeStore(keep.order);
  const id = await finish(s, keep, store, { grant: { ...GRANT, refreshToken: 'ghr_R', expiresIn: 28800, refreshTokenExpiresIn: 15897600 } });
  assert.deepEqual(keep.order, ['keep.save', 'saveKey', 'saveIdentity']);
  assert.equal(keep.saved.length, 1);
  const r = keep.saved[0];
  assert.deepEqual(Object.keys(r).sort(), ['access_token', 'expires_at', 'id', 'login', 'made_at', 'refresh_token', 'refresh_token_expires_at', 'scope', 'v']);
  assert.equal(r.access_token, TOKEN);
  assert.equal(r.login, 'emma-gh'); assert.equal(r.id, '77'); assert.equal(r.v, 1);
  assert.equal(id.login, 'emma-gh');
  assert.equal(keep.forgot, 0);
  // the token is in the record and nowhere else that comes back
  assert.ok(!JSON.stringify(id).includes(TOKEN));
  assert.ok(!JSON.stringify(store.identity).includes(TOKEN));
});

test('finishing with keep and no expiring fields: the record has none either', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }, { status: 201, json: { id: 1 } }]);
  const keep = fakeKeep();
  await finish(s, keep, fakeStore(keep.order));
  assert.deepEqual(Object.keys(keep.saved[0]).sort(), ['access_token', 'id', 'login', 'made_at', 'scope', 'v']);
});

test('finishing with keep needs no repo permission: the signing-key permission alone is kept', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }, { status: 201, json: { id: 1 } }]);
  const keep = fakeKeep(); const store = fakeStore(keep.order);
  await finish(s, keep, store, { grant: { ...GRANT, scope: 'write:ssh_signing_key' } });
  assert.deepEqual(keep.order, ['keep.save', 'saveKey', 'saveIdentity']);
});

test('finishing with keep when GitHub names a grant without the signing-key permission: an error, nothing kept, no key', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }]);
  const keep = fakeKeep(); const store = fakeStore(keep.order);
  await assert.rejects(finish(s, keep, store, { grant: { ...GRANT, scope: 'read:user' } }), (e) => e.code === 'scope' && /signing key/.test(e.message) && !/repositor/.test(e.message) && !e.message.includes(TOKEN));
  assert.deepEqual(keep.order, []);
  assert.equal(s.calls.length, 1);
});

test('finishing with keep for the person already signed in: permission saved, key and identity unchanged, no registration', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }]);
  const keep = fakeKeep(); const store = fakeStore(keep.order);
  const existing = { login: 'emma-gh', id: '77', public_key: 'ssh-ed25519 AAAA', fingerprint: 'aaaa bbbb cccc dddd', title: 'Relate p 2026-12-01 09:00' };
  const id = await finish(s, keep, store, { existing });
  assert.equal(id, existing);
  assert.deepEqual(keep.order, ['keep.save']);
  assert.equal(s.calls.length, 1);   // only /user: no key registration
});

test('finishing with keep for another person than the one signed in: refused, nothing kept', async () => {
  const s = standIn([{ status: 200, json: { login: 'matthew-gh', id: 88 } }]);
  const keep = fakeKeep(); const store = fakeStore(keep.order);
  const existing = { login: 'emma-gh', id: '77', public_key: 'k', fingerprint: 'f', title: 't' };
  await assert.rejects(finish(s, keep, store, { existing }), (e) => e.code === 'other-account' && e.message.includes('emma-gh') && e.message.includes('matthew-gh') && /File menu/.test(e.message) && !e.message.includes(TOKEN));
  assert.deepEqual(keep.order, []);
});

test('finishing with keep when GitHub refuses the key: the permission and the key are both forgotten', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }, { status: 422, json: { message: 'key is already in use' } }]);
  const keep = fakeKeep(); const store = fakeStore(keep.order);
  await assert.rejects(finish(s, keep, store), /already in use/);
  assert.equal(keep.saved.length, 1);
  assert.equal(keep.forgot, 1);
  assert.ok(store.forgot >= 1);
  assert.equal(store.identity, null);
});

test('finishing with keep when the permission cannot be kept: an error with its plain message, no key made', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }]);
  const keep = fakeKeep({ async save() { throw new Error('the Keychain is locked'); } }); const store = fakeStore(keep.order);
  await assert.rejects(finish(s, keep, store), (e) => e.code === 'keep' && e.message === 'the Keychain is locked');
  assert.equal(store.saved, 0);
  assert.equal(s.calls.length, 1);
});

test('finishing without keep never calls keep, whatever else is passed', async () => {
  const s = standIn([{ status: 200, json: { login: 'emma-gh', id: 77 } }, { status: 201, json: { id: 1 } }]);
  const order = []; const store = fakeStore(order);
  const id = await finish(s, null, store, { grant: GRANT, existing: { login: 'x', id: '1' } });
  assert.deepEqual(order, ['saveKey', 'saveIdentity']);
  assert.equal(id.login, 'emma-gh');
});
