'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const github = require('../github.js');
const { createKeyStore, KEY_FILE, IDENTITY_FILE } = require('../keystore.js');

// a stand-in safeStorage that "encrypts" by reversing and marking, so the file is visibly not the key
const fakeSafe = (available = true) => ({
  isEncryptionAvailable: () => available,
  encryptString: (s) => Buffer.from('ENC:' + [...s].reverse().join('')),
  decryptString: (b) => { const t = b.toString(); assert.ok(t.startsWith('ENC:')); return [...t.slice(4)].reverse().join(''); },
});
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'ks-'));

test('the key is saved encrypted, the identity beside it, and a statement signed from it verifies', () => {
  const dir = tmp();
  const store = createKeyStore({ dir, safeStorage: fakeSafe() });
  assert.equal(store.identity(), null);
  const key = github.makeKey();
  store.saveKey(key.privateDer);
  assert.equal(store.identity(), null); // the identity is written only after GitHub took the key
  const identity = { login: 'jonathan-gh', id: '4242', public_key: key.publicKey, fingerprint: key.fingerprint, title: 't' };
  store.saveIdentity(identity);
  assert.deepEqual(store.identity(), identity);
  const onDisk = fs.readFileSync(path.join(dir, KEY_FILE));
  assert.ok(onDisk.toString().startsWith('ENC:'));
  assert.ok(!onDisk.toString().includes(key.privateDer.toString('base64')));
  assert.ok(!fs.readFileSync(path.join(dir, IDENTITY_FILE), 'utf8').includes('PRIVATE'));
  const sig = store.signStatement('{"x":1}');
  assert.equal(sig, github.signStatement(key.privateDer, '{"x":1}'));
  store.forgetKey();
  assert.equal(store.identity(), null);
});

test('without safeStorage it refuses to keep a key (never in memory only) and writes nothing', () => {
  const dir = tmp();
  const store = createKeyStore({ dir, safeStorage: fakeSafe(false) });
  assert.equal(store.available(), false);
  assert.throws(() => store.saveKey(github.makeKey().privateDer), /cannot keep/);
  assert.throws(() => store.signStatement('x'));
  assert.deepEqual(fs.readdirSync(dir), []);
  assert.equal(createKeyStore({ dir, safeStorage: null }).available(), false);
  assert.equal(createKeyStore({ dir, safeStorage: { isEncryptionAvailable() { throw new Error('boom'); } } }).available(), false);
});

test('an identity whose fingerprint does not match its key, or with no key file, is not a sign-in', () => {
  const dir = tmp();
  const store = createKeyStore({ dir, safeStorage: fakeSafe() });
  const key = github.makeKey();
  store.saveKey(key.privateDer);
  store.saveIdentity({ login: 'a', id: '1', public_key: key.publicKey, fingerprint: '0000 0000 0000 0000' });
  assert.equal(store.identity(), null);
  store.saveIdentity({ login: 'a', id: '1', public_key: key.publicKey, fingerprint: key.fingerprint });
  assert.ok(store.identity());
  fs.rmSync(path.join(dir, KEY_FILE));
  assert.equal(store.identity(), null);
});

test('the plain test store works without safeStorage and never calls it', () => {
  const dir = tmp();
  const boom = new Proxy({}, { get() { throw new Error('safeStorage touched'); } });
  const store = createKeyStore({ dir, safeStorage: boom, plain: true });
  const key = github.makeKey();
  assert.equal(store.available(), true);
  store.saveKey(key.privateDer);
  store.saveIdentity({ login: 'a', id: '1', public_key: key.publicKey, fingerprint: key.fingerprint });
  assert.ok(store.identity());
  assert.equal(store.signStatement('s'), github.signStatement(key.privateDer, 's'));
});
