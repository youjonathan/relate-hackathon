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

test('the key title is Relate, the product, a short host and UTC time', () => {
  const t = github.keyTitle('relate-hackathon', "Maya's-MacBook.local", new Date('2026-12-05T09:07:59Z'));
  assert.equal(t, 'Relate relate-hackathon Maya-s-MacBook 2026-12-05 09:07');
  assert.ok(github.keyTitle('x', '', new Date(0)).startsWith('Relate x mac '));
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
  const s = standIn([{ status: 200, json: { login: 'Maya-GH', id: 4242 } }, { status: 201, json: { id: 1 } }]);
  const saved = {};
  const id = await github.finishSignIn({ fetch: s.fetch, api: 'https://api.github.com', token: 'SECRET-TOKEN', productName: 'relate-hackathon', hostname: 'mayas-mac.local',
    date: new Date('2026-12-05T10:20:00Z'),
    saveKey: (der) => { saved.der = der; }, saveIdentity: (i) => { saved.identity = i; }, forgetKey: () => { saved.forgot = true; } });
  assert.equal(s.calls[0].url, 'https://api.github.com/user');
  assert.equal(s.calls[0].headers.Authorization, 'Bearer SECRET-TOKEN');
  assert.equal(s.calls[1].url, 'https://api.github.com/user/ssh_signing_keys');
  const body = JSON.parse(s.calls[1].body);
  assert.equal(body.title, 'Relate relate-hackathon mayas-mac 2026-12-05 10:20');
  assert.equal(body.key, id.public_key);
  assert.deepEqual(Object.keys(id).sort(), ['fingerprint', 'id', 'login', 'public_key', 'title']);
  assert.equal(id.login, 'Maya-GH');
  assert.equal(id.id, '4242');
  assert.equal(github.fingerprint(id.public_key), id.fingerprint);
  assert.equal(saved.forgot, undefined);
  assert.ok(!JSON.stringify(saved.identity).includes('SECRET-TOKEN'));
  assert.ok(Buffer.from(saved.der).length > 30);
});

test('finishing: when GitHub refuses the key, the private key kept for it is forgotten and no identity is saved', async () => {
  const s = standIn([{ status: 200, json: { login: 'maya-gh', id: 1 } }, { status: 422, json: { message: 'key is already in use' } }]);
  const saved = {};
  await assert.rejects(github.finishSignIn({ fetch: s.fetch, api: 'a', token: 't', productName: 'p', hostname: 'h', date: new Date(),
    saveKey: () => { saved.key = true; }, saveIdentity: () => { saved.identity = true; }, forgetKey: () => { saved.forgot = true; } }), /already in use/);
  assert.deepEqual(saved, { key: true, forgot: true });
  const bad = standIn([{ status: 401, json: {} }]);
  await assert.rejects(github.finishSignIn({ fetch: bad.fetch, api: 'a', token: 't', productName: 'p', hostname: 'h', date: new Date(), saveKey() { throw new Error('not reached'); }, saveIdentity() {}, forgetKey() {} }), (e) => e.code === 'github');
});
