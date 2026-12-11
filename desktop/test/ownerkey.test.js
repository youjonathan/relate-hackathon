'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const keep = require('../keep.js');
const ownerkey = require('../ownerkey.js');

const STANDIN = path.join(__dirname, 'standin', 'security.js');
const SERVICE = 'relate-hackathon-owner';
// Computed once with src/gatekeeper/keys.py (the key made from the bytes 0..31): the PEM it saves, public_key_b64 and key_id.
const PY_PEM = '-----BEGIN PRIVATE KEY-----\nMC4CAQAwBQYDK2VwBCIEIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f\n-----END PRIVATE KEY-----\n';
const PY_PUB = 'A6EHv/POEL4dcN0Y50vAmWfk1jCbpQ1fHdyGZBJVMbg=';
const PY_ID = '56475aa75463474c';

const guardedRun = (program, args, stdin, env) => {
  assert.notEqual(program, keep.REAL_SECURITY, 'a test tried to run the real /usr/bin/security');
  return keep.defaultRun(program, args, stdin, env);
};

function setup({ env = {}, app = { isPackaged: false, getName: () => 'relate-hackathon' }, systemPreferences = null, withStandin = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ownerkey-'));
  const items = path.join(dir, 'items.json');
  const full = { ...(withStandin ? { RELATE_DESKTOP_TEST_SECURITY: STANDIN, RELATE_STANDIN_KEYCHAIN: items } : {}), ...env };
  ownerkey._inject({ app, systemPreferences, env: full, run: guardedRun });
  const log = () => (fs.existsSync(items + '.log') ? fs.readFileSync(items + '.log', 'utf8') : '');
  const stored = () => (fs.existsSync(items) ? JSON.parse(fs.readFileSync(items, 'utf8')) : {});
  const valueOf = () => { const e = Object.entries(stored()).find(([k]) => k.startsWith(JSON.stringify([SERVICE]).slice(0, -1))); return e && e[1]; };
  return { dir, items, log, stored, valueOf };
}
test.afterEach(() => ownerkey._inject(null));

test('the key id and public key match keys.py byte for byte (values pinned from Python)', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ownerkey-'));
  const f = path.join(dir, 'owner.key');
  fs.writeFileSync(f, PY_PEM, { mode: 0o600 });
  setup();
  const r = await ownerkey.importFile(f);
  assert.deepEqual(r, { encrypted: false, publicKeyB64: PY_PUB, keyId: PY_ID });
  assert.equal(fs.readFileSync(f, 'utf8'), PY_PEM, 'the file is untouched');
});

test('make, has, use round trip; the item is named service-owner / owner-key and made with an empty access list', async () => {
  const t = setup();
  assert.equal(ownerkey.available(), true);
  assert.equal(await ownerkey.has(), false);
  const r = await ownerkey.make();
  assert.deepEqual(Object.keys(r).sort(), ['keyId', 'publicKeyB64']);
  assert.equal(Buffer.from(r.publicKeyB64, 'base64').length, 32);
  assert.match(r.keyId, /^[0-9a-f]{16}$/);
  assert.equal(r.keyId, crypto.createHash('sha256').update(Buffer.from(r.publicKeyB64, 'base64')).digest('hex').slice(0, 16));
  assert.equal(await ownerkey.has(), true);
  const stored = t.stored();
  assert.ok(stored[JSON.stringify([SERVICE, 'owner-key'])], 'the item is in the owner service and account');
  assert.deepEqual(stored[JSON.stringify(['-T', `${SERVICE}\nowner-key`])], [''], 'made with -T ""');
  assert.equal(Object.keys(stored).filter((k) => k.includes('github') || k.includes('anthropic')).length, 0);
  let seen;
  const out = await ownerkey.use('sign a thing', async (pem) => {
    seen = pem;
    const priv = crypto.createPrivateKey(pem.toString('utf8'));
    assert.equal(crypto.createPublicKey(priv).export({ format: 'der', type: 'spki' }).subarray(-32).toString('base64'), r.publicKeyB64);
    return 'done';
  });
  assert.equal(out, 'done');
  assert.ok(seen.every((b) => b === 0) && seen.length > 0, 'the buffer is zeroed after fn resolves');
});

test('make refuses when an item exists and changes nothing', async () => {
  const t = setup();
  await ownerkey.make();
  const before = t.valueOf();
  await assert.rejects(ownerkey.make(), /already kept/);
  assert.equal(t.valueOf(), before);
});

test('the buffer is zeroed when fn rejects, and the error is fn\'s', async () => {
  setup();
  await ownerkey.make();
  let seen;
  await assert.rejects(ownerkey.use('x', async (pem) => { seen = pem; throw new Error('boom'); }), /boom/);
  assert.ok(seen.every((b) => b === 0));
});

test('the argv log never holds the PEM, its wrap or its body; the child environment holds no key', async () => {
  const t = setup({ env: { RELATE_STANDIN_KEYCHAIN_ENVLOG: '1' } });
  await ownerkey.make();
  let pemText;
  await ownerkey.use('x', async (pem) => { pemText = pem.toString('utf8'); });
  const log = t.log();
  const body = pemText.split('\n')[1];
  assert.ok(body.length > 20);
  for (const needle of [body, 'BEGIN PRIVATE', Buffer.from(pemText).toString('base64url'), Buffer.from(pemText).toString('base64url').slice(0, 30)]) assert.ok(!log.includes(needle));
  assert.ok(log.split('\n').filter(Boolean).every((l) => !JSON.parse(l).argv.includes('-w') || JSON.parse(l).argv[0] === 'find-generic-password'));
  assert.ok(!log.includes('add-generic-password'), 'the value goes on stdin of -i, so no argument names the add');
});

test('a read-back that differs removes the item and says nothing was kept', async () => {
  const t = setup();
  const bad = (program, args, stdin, env) => {
    if (args[0] === '-i') return guardedRun(program, args, stdin.replace(/-w "[^"]+"/, '-w "AAAA"'), env);
    return guardedRun(program, args, stdin, env);
  };
  ownerkey._inject({ app: { isPackaged: false, getName: () => 'relate-hackathon' }, systemPreferences: null, env: { RELATE_DESKTOP_TEST_SECURITY: STANDIN, RELATE_STANDIN_KEYCHAIN: t.items }, run: bad });
  await assert.rejects(ownerkey.make(), /did not keep the owner key/);
  assert.equal(await ownerkey.has(), false);
});

test('a locked Keychain keeps nothing and make fails plainly', async () => {
  setup({ env: { RELATE_STANDIN_KEYCHAIN_LOCKED: '1' } });
  await assert.rejects(ownerkey.make(), /did not keep the owner key/);
  assert.equal(await ownerkey.has(), false);
});

test('the prompt: deny rejects with a plain error and fn is never called; allow lets it through', async () => {
  const t = setup({ env: { RELATE_DESKTOP_TEST_PROMPT: 'allow' } });
  await ownerkey.make();
  let got;
  await ownerkey.use('x', async (pem) => { got = pem.length; });
  assert.ok(got > 0, 'allow lets fn run');
  ownerkey._inject({ app: { isPackaged: false, getName: () => 'relate-hackathon' }, systemPreferences: null, env: { RELATE_DESKTOP_TEST_SECURITY: STANDIN, RELATE_STANDIN_KEYCHAIN: t.items, RELATE_DESKTOP_TEST_PROMPT: 'deny' }, run: guardedRun });
  let called = false;
  await assert.rejects(ownerkey.use('x', async () => { called = true; }), /did not accept the check/);
  assert.equal(called, false);
});

test('Touch ID: asked first with the reason; a refusal stops before the Keychain is read', async () => {
  const calls = [];
  const sp = { canPromptTouchID: () => true, promptTouchID: async (r) => { calls.push(r); } };
  const t = setup({ systemPreferences: sp });
  await ownerkey.make();
  const readsBefore = t.log().split('\n').filter((l) => l.includes('"-w"')).length;
  await ownerkey.use('add Emma', async () => {});
  assert.deepEqual(calls, ['add Emma']);
  sp.promptTouchID = async () => { throw new Error('canceled'); };
  const reads = () => t.log().split('\n').filter((l) => l.includes('"-w"')).length;
  const n = reads();
  let called = false;
  await assert.rejects(ownerkey.use('x', async () => { called = true; }), /did not accept the check/);
  assert.equal(called, false);
  assert.equal(reads(), n, 'no read after a refused prompt');
  assert.ok(readsBefore >= 1);
  // Touch ID not possible: the item's own prompt is the gate, so no prompt call is made
  sp.canPromptTouchID = () => false; calls.length = 0; sp.promptTouchID = async (r) => { calls.push(r); };
  await ownerkey.use('y', async () => {});
  assert.deepEqual(calls, []);
});

test('importFile: an unencrypted PEM imports, an encrypted file answers {encrypted: true}, junk is refused, an existing item is not replaced', async () => {
  const t = setup();
  const dir = t.dir;
  const enc = path.join(dir, 'enc.key');
  const encText = JSON.stringify({ format: 'relate-encrypted-key-v1', kdf: 'scrypt', n: 32768, r: 8, p: 1, salt: 'AA==', nonce: 'AA==', ciphertext: 'AA==' }, null, 1) + '\n';
  fs.writeFileSync(enc, encText);
  assert.deepEqual(await ownerkey.importFile(enc), { encrypted: true });
  assert.equal(await ownerkey.has(), false);
  assert.equal(fs.readFileSync(enc, 'utf8'), encText);
  const junk = path.join(dir, 'junk.key');
  fs.writeFileSync(junk, 'hello');
  await assert.rejects(ownerkey.importFile(junk), /not an owner key/);
  await assert.rejects(ownerkey.importFile('relative.key'), /full path/);
  await assert.rejects(ownerkey.importFile(path.join(dir, 'missing.key')), /could not be read/);
  const rsa = path.join(dir, 'rsa.key');
  fs.writeFileSync(rsa, crypto.generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey.export({ format: 'pem', type: 'pkcs8' }));
  await assert.rejects(ownerkey.importFile(rsa), /not an owner key/);
  const good = path.join(dir, 'owner.key');
  fs.writeFileSync(good, PY_PEM);
  assert.equal((await ownerkey.importFile(good)).keyId, PY_ID);
  assert.equal(await ownerkey.has(), true);
  await assert.rejects(ownerkey.importFile(good), /already kept/);
  assert.ok(fs.existsSync(good));
});

test('an imported key comes back out byte for byte', async () => {
  const t = setup();
  const good = path.join(t.dir, 'owner.key');
  fs.writeFileSync(good, PY_PEM);
  await ownerkey.importFile(good);
  let got;
  await ownerkey.use('x', async (pem) => { got = pem.toString('utf8'); });
  assert.equal(got, PY_PEM);
});

test('a packaged app ignores the test overrides: no stand-in, no prompt override', async () => {
  setup({ app: { isPackaged: true, getName: () => 'relate-hackathon' }, env: { RELATE_DESKTOP_TEST_PROMPT: 'allow' } });
  // the packaged choice is the real program; only the program choice is checked, nothing is run
  assert.equal(keep.securityProgram({ RELATE_DESKTOP_TEST_SECURITY: STANDIN }, true, false), keep.REAL_SECURITY);
  let ran = null;
  ownerkey._inject({ app: { isPackaged: true, getName: () => 'relate-hackathon' }, systemPreferences: { canPromptTouchID: () => true, promptTouchID: async () => { throw new Error('no'); } },
    env: { RELATE_DESKTOP_TEST_PROMPT: 'allow', RELATE_DESKTOP_TEST_SECURITY: STANDIN, RELATE_STANDIN_KEYCHAIN: path.join(os.tmpdir(), 'nope.json') },
    run: async (program, args) => { ran = { program, args }; return { code: 0, stdout: Buffer.from(PY_PEM).toString('base64url') + '\n' }; } });
  assert.equal(ownerkey.available(), true);
  let called = false;
  await assert.rejects(ownerkey.use('x', async () => { called = true; }), /did not accept the check/, 'allow is ignored: Touch ID still decides');
  assert.equal(called, false);
  assert.equal(ran, null, 'nothing was read before the prompt');
  ownerkey._inject({ app: { isPackaged: true, getName: () => 'relate-hackathon' }, systemPreferences: null, env: { RELATE_DESKTOP_TEST_SECURITY: STANDIN },
    run: async (program, args) => { ran = { program, args }; return { code: 44, stdout: '' }; } });
  await ownerkey.has();
  assert.equal(ran.program, keep.REAL_SECURITY, 'the stand-in is ignored');   // the fake runner stopped it reaching the real one
});

test('no Keychain program: available() is false, has() false, the others refuse', async () => {
  setup({ withStandin: false, env: { RELATE_DESKTOP_TEST_SECURITY: '/nonexistent/security.js' } });
  assert.equal(ownerkey.available(), false);
  assert.equal(await ownerkey.has(), false);
  await assert.rejects(ownerkey.make(), /not available/);
  await assert.rejects(ownerkey.use('x', async () => {}), /not available/);
  setup({ withStandin: false, env: { RELATE_DESKTOP_TEST_STORE: 'plain' } });
  assert.equal(ownerkey.available(), false, 'the plain test key store never reaches the Keychain');
});

// the one choice the judge path and Start share
test('prepare: an item is used; an unencrypted file is imported; no file makes a key; anything else is locked', async () => {
  const mk = (item) => { const calls = []; return { calls, has: async () => item, make: async () => { calls.push('make'); }, importFile: async (f) => { calls.push(['importFile', f]); } }; };
  const file = '/h/.config/p/owner.key';
  const a = mk(true); assert.equal(await ownerkey.prepare(a, file, () => { throw new Error('unread'); }), 'ready'); assert.deepEqual(a.calls, []);
  const b = mk(false); assert.equal(await ownerkey.prepare(b, file, () => Buffer.from('-----BEGIN PRIVATE KEY-----\nx')), 'ready'); assert.deepEqual(b.calls, [['importFile', file]]);
  const c = mk(false); assert.equal(await ownerkey.prepare(c, file, () => { throw new Error('ENOENT'); }), 'ready'); assert.deepEqual(c.calls, ['make']);
  const d = mk(false); assert.equal(await ownerkey.prepare(d, file, () => Buffer.from('  {"format":"x"}')), 'locked'); assert.deepEqual(d.calls, []);
});
