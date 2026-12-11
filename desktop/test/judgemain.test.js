'use strict';
// The judge path's make command and owner key (switch app_setup, docs/judge-path.md): runMake with a fake python, a fake
// owner key and a fake key file; nothing here touches the Keychain, a Terminal or a real program.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const lib = require('../lib.js');
const jm = require('../judgemain.js');

const OK = JSON.stringify({ ok: true, copy_dir: '/h/judge-x/copy', problems: [], notes: [] });
const PEM = '-----BEGIN PRIVATE KEY-----\nSECRETSECRET\n-----END PRIVATE KEY-----\n';

function fakes({ available = true, has = true, locked = false, plain = false, pythonAnswer = OK, denyUse = false, pythonFails = false } = {}) {
  const log = { python: [], ownerkey: [] };
  const ownerkey = {
    available: () => { log.ownerkey.push('available'); return available; },
    has: async () => { log.ownerkey.push('has'); return has; },
    make: async () => { log.ownerkey.push('make'); has = true; return { publicKeyB64: 'x', keyId: 'k' }; },
    importFile: async (file) => { log.ownerkey.push(['importFile', file]); has = true; return { encrypted: false }; },
    use: async (reason, fn) => { log.ownerkey.push('use:' + reason); if (denyUse) throw new Error('denied'); const b = Buffer.from(PEM); try { await fn(b); } finally { b.fill(0); } },
  };
  const python = async (args, input, timeout) => { log.python.push({ args, input, timeout }); if (pythonFails) throw new Error('boom ' + PEM); return pythonAnswer; };
  const read = () => { if (locked) return Buffer.from('{"format":"x"}'); if (plain) return Buffer.from(PEM); throw new Error('ENOENT'); };   // no file unless asked
  return { log, deps: { python, ownerkey, read, folder: '/Users/emma/All-Nighter Clipboard', homedir: '/Users/emma', product: 'relate-hackathon', setup: true, github: null } };
}

test('judgemain: makeArgs adds the owner key flag and the login only when asked', () => {
  const base = ['-m', 'gatekeeper.judgepath', 'make', '/f'];
  assert.deepEqual(jm.makeArgs('/f', {}), base);
  assert.deepEqual(jm.makeArgs('/f', { ownerKey: true }), [...base, '--owner-key-stdin']);
  assert.deepEqual(jm.makeArgs('/f', { ownerKey: true, github: 'emma-gh' }), [...base, '--owner-key-stdin', '--github', 'emma-gh']);
  assert.deepEqual(jm.makeArgs('/f', { ownerKey: true, github: 'bad login; rm' }), [...base, '--owner-key-stdin']);   // never an odd login
  assert.deepEqual(jm.makeArgs('/f', { github: 'emma-gh' }), base);   // no owner key flag, no login
});

test('judgemain: the app\'s own key fingerprint goes with the login, never without it, never an odd one', () => {
  const base = ['-m', 'gatekeeper.judgepath', 'make', '/f', '--owner-key-stdin'];
  const fp = '0123 4567 89ab cdef';
  assert.deepEqual(jm.makeArgs('/f', { ownerKey: true, github: 'emma-gh', fingerprint: fp }), [...base, '--github', 'emma-gh', '--key-fingerprint', fp]);
  assert.deepEqual(jm.makeArgs('/f', { ownerKey: true, fingerprint: fp }), base);                          // judgepath refuses a fingerprint with no login
  assert.deepEqual(jm.makeArgs('/f', { ownerKey: true, github: 'emma-gh' }), [...base, '--github', 'emma-gh']);
  for (const bad of ['', 'x', '0123456789abcdef', '0123 4567 89ab cdef; rm', 'ZZZZ 4567 89ab cdef', null, 5]) {
    assert.deepEqual(jm.makeArgs('/f', { ownerKey: true, github: 'emma-gh', fingerprint: bad }), [...base, '--github', 'emma-gh'], String(bad));
  }
  assert.deepEqual(jm.makeArgs('/f', { github: 'emma-gh', fingerprint: fp }), ['-m', 'gatekeeper.judgepath', 'make', '/f']);   // no owner key: no flags
});

test('judgemain: runMake passes the signed-in app\'s fingerprint to make', async () => {
  const f = fakes({ has: true }); f.deps.github = 'emma-gh'; f.deps.fingerprint = '0123 4567 89ab cdef';
  assert.equal((await jm.runMake(f.deps)).ok, true);
  assert.deepEqual(f.log.python[0].args, ['-m', 'gatekeeper.judgepath', 'make', f.deps.folder, '--owner-key-stdin', '--github', 'emma-gh', '--key-fingerprint', '0123 4567 89ab cdef']);
  assert.ok(!JSON.stringify(f.log.python[0].args).includes('SECRET'));
});

test('judgemain: with app_setup off the old command runs, with no key and no stdin', async () => {
  const f = fakes(); f.deps.setup = false;
  const v = await jm.runMake(f.deps);
  assert.equal(v.ok, true);
  assert.deepEqual(f.log.python, [{ args: ['-m', 'gatekeeper.judgepath', 'make', f.deps.folder], input: undefined, timeout: 300000 }]);
  assert.deepEqual(f.log.ownerkey, []);
});

test('judgemain: an owner key already in the Keychain is unlocked and sent as one JSON line on stdin, never an argument', async () => {
  const f = fakes({ has: true }); f.deps.github = 'emma-gh';
  const v = await jm.runMake(f.deps);
  assert.deepEqual(v, { ok: true, copy_dir: '/h/judge-x/copy', problems: [], notes: [] });
  assert.deepEqual(f.log.ownerkey, ['available', 'has', 'use:' + lib.JUDGE_WORDS.unlockReason]);
  const [call] = f.log.python;
  assert.deepEqual(call.args, ['-m', 'gatekeeper.judgepath', 'make', f.deps.folder, '--owner-key-stdin', '--github', 'emma-gh']);
  assert.equal(call.timeout, 300000);
  assert.ok(call.input.endsWith('\n') && call.input.indexOf('\n') === call.input.length - 1);   // exactly one line
  assert.deepEqual(JSON.parse(call.input), { owner_key_pem: PEM });
  assert.ok(!call.args.join(' ').includes('SECRET'));
});

test('judgemain: no Keychain item yet makes the key first, then unlocks it', async () => {
  const f = fakes({ has: false });
  assert.equal((await jm.runMake(f.deps)).ok, true);
  assert.deepEqual(f.log.ownerkey, ['available', 'has', 'make', 'use:' + lib.JUDGE_WORDS.unlockReason]);
  assert.ok(!f.log.python[0].args.includes('--github'));   // not signed in: no login
});

test('judgemain: no Keychain program says the plain Terminal line and makes nothing', async () => {
  const f = fakes({ available: false });
  const v = await jm.runMake(f.deps);
  assert.equal(v.ok, false);
  assert.deepEqual(v.problems, [{ line: lib.JUDGE_WORDS.noKeychain, fix: 'Open Terminal and run: ~/All-Nighter/start' }]);
  assert.deepEqual(f.log.python, []);
  assert.deepEqual(f.log.ownerkey, ['available']);
  const g = fakes({ available: false }); g.deps.github = 'emma-gh';
  assert.equal((await jm.runMake(g.deps)).problems[0].fix, 'Open Terminal and run: ~/All-Nighter/start --github emma-gh');
});

test('judgemain: an existing passphrase-locked owner.key keeps the Terminal way and nothing is made', async () => {
  const f = fakes({ has: false, locked: true });
  const v = await jm.runMake(f.deps);
  assert.deepEqual(v.problems, [{ line: lib.JUDGE_WORDS.lockedKey, fix: 'Open Terminal and run: ~/All-Nighter/start' }]);
  assert.deepEqual(f.log.python, []);
  assert.ok(!f.log.ownerkey.includes('make'));
  const g = fakes({ has: true, locked: true });   // a Keychain item wins over the file
  assert.equal((await jm.runMake(g.deps)).ok, true);
});

test('judgemain: an existing unencrypted owner.key is imported, not replaced by a new key', async () => {
  const f = fakes({ has: false, plain: true });
  assert.equal((await jm.runMake(f.deps)).ok, true);
  assert.deepEqual(f.log.ownerkey, ['available', 'has', ['importFile', path.join('/Users/emma', '.config', 'relate-hackathon', 'owner.key')], 'use:' + lib.JUDGE_WORDS.unlockReason]);
});

test('judgemain: a refused Mac prompt makes nothing and says so; a failed make is the plain failure with no key in it', async () => {
  const d = fakes({ denyUse: true });
  const v = await jm.runMake(d.deps);
  assert.deepEqual(v.problems, [{ line: lib.JUDGE_WORDS.notUnlocked, fix: lib.JUDGE_WORDS.notUnlockedFix }]);
  assert.deepEqual(d.log.python, []);
  const f = fakes({ pythonFails: true });
  const w = await jm.runMake(f.deps);
  assert.deepEqual(w, lib.judgeVerdict(null));
  assert.ok(!JSON.stringify(w).includes('SECRET'));
});

test('judgemain: the verdict is cut as before (problems and notes only, no stack)', async () => {
  const answer = JSON.stringify({ ok: false, problems: [{ line: 'There is already something at /x.', fix: 'Pick a new folder name.' }], notes: [{ line: 'N', fix: 'F' }], stack: 'at x' });
  const v = await jm.runMake(fakes({ pythonAnswer: answer }).deps);
  assert.deepEqual(v, { ok: false, problems: [{ line: 'There is already something at /x.', fix: 'Pick a new folder name.' }], notes: [{ line: 'N', fix: 'F' }] });
  assert.deepEqual(await jm.runMake(fakes({ pythonAnswer: 'not json' }).deps), lib.judgeVerdict(null));
});

test('judgemain: the Keychain failing on the way says the plain failure', async () => {
  const f = fakes(); f.deps.ownerkey.has = async () => { throw new Error('keychain'); };
  assert.deepEqual(await jm.runMake(f.deps), lib.judgeVerdict(null));
  assert.deepEqual(f.log.python, []);
});
