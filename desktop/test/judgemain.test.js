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

test('judgemain: an existing unencrypted owner.key is imported, not replaced by a new key', async () => {
  const f = fakes({ has: false, plain: true });
  assert.equal((await jm.runMake(f.deps)).ok, true);
  assert.deepEqual(f.log.ownerkey, ['available', 'has', ['importFile', path.join('/Users/emma', '.config', 'relate-hackathon', 'owner.key')], 'use:' + lib.JUDGE_WORDS.unlockReason]);
});

test('judgemain: a failed make is the plain failure with no key in it', async () => {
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

// ---- with app_setup on and no usable owner key, the judge gets the viewer copy (setup off's command) and one note ----
const VIEWER_ARGS = ['-m', 'gatekeeper.judgepath', 'make', '/Users/emma/All-Nighter Clipboard'];
function assertViewer(f, v) {
  assert.equal(v.ok, true);
  assert.equal(v.viewer, true);
  assert.deepEqual(f.log.python, [{ args: VIEWER_ARGS, input: undefined, timeout: 300000 }]);   // no key flag, nothing on stdin
  assert.equal(v.notes[0].line, 'This copy is for looking around.');
  assert.equal(v.notes[0], lib.JUDGE_WORDS.viewerNote);
  assert.ok(!JSON.stringify(v).includes('Terminal'), 'never sends a judge to Terminal');
  assert.ok(!JSON.stringify(v.problems).includes('start'));
}

test('judgemain: no Keychain program (or Windows) makes the viewer copy with one note, never a Terminal line', async () => {
  const f = fakes({ available: false });
  assertViewer(f, await jm.runMake(f.deps));
  assert.deepEqual(f.log.ownerkey, ['available']);
});

test('judgemain: a passphrase-locked owner.key makes the viewer copy with one note', async () => {
  const f = fakes({ has: false, locked: true });
  f.deps.github = 'emma-gh';
  assertViewer(f, await jm.runMake(f.deps));
  assert.ok(!f.log.ownerkey.includes('make'));
});

test('judgemain: the Mac not unlocking the key, or the Keychain failing, makes the viewer copy with one note', async () => {
  const d = fakes({ denyUse: true });
  assertViewer(d, await jm.runMake(d.deps));
  const k = fakes(); k.deps.ownerkey.has = async () => { throw new Error('keychain'); };
  assertViewer(k, await jm.runMake(k.deps));
});

test('judgemain: the viewer copy failing is the plain failure; the owned copy keeps no note and no viewer mark when the key works', async () => {
  const f = fakes({ available: false, pythonAnswer: 'not json' });
  assert.deepEqual(await jm.runMake(f.deps), lib.judgeVerdict(null));
  const ok = await jm.runMake(fakes({ has: true }).deps);
  assert.equal(ok.viewer, undefined);
  assert.deepEqual(ok.notes, []);
});

test('judgemain: the viewer note is said in a box before the copy opens; a self-test or no box says nothing', async () => {
  const shown = [];
  await jm.viewerNote('WIN', lib.JUDGE_WORDS.viewerNote, { showMessageBox: async (w, o) => { shown.push([w, o]); } });
  assert.equal(shown.length, 1);
  assert.equal(shown[0][0], 'WIN');
  assert.equal(shown[0][1].message, 'This copy is for looking around.');
  assert.equal(shown[0][1].detail, lib.JUDGE_WORDS.viewerNote.fix);
  await jm.viewerNote('WIN', lib.JUDGE_WORDS.viewerNote, null);
  await jm.viewerNote('WIN', lib.JUDGE_WORDS.viewerNote, { showMessageBox: async () => { throw new Error('closed'); } });
});
