'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const keep = require('../keep.js');

const STANDIN = path.join(__dirname, 'standin', 'security.js');
const TOKEN = 'gho_testTOKEN1234567890';
const REFRESH = 'ghr_testREFRESH1234567890';
const rec = (over = {}) => ({ v: 1, login: 'emma-gh', id: '4242', scope: 'write:ssh_signing_key', access_token: TOKEN, made_at: '2026-12-09T10:00:00.000Z', ...over });

// A test-wide guard: the real Keychain program is never run by any test in this file.
const guardedRun = (program, args, stdin, env) => {
  assert.notEqual(program, keep.REAL_SECURITY, 'a test tried to run the real /usr/bin/security');
  return keep.defaultRun(program, args, stdin, env);
};

function setup(extraEnv = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'keep-'));
  const items = path.join(dir, 'items.json');
  const env = { RELATE_STANDIN_KEYCHAIN: items, ...extraEnv };
  const kept = keep.createKeptPermission({ service: keep.serviceName('relate-hackathon'), program: STANDIN, env, run: guardedRun });
  const log = () => (fs.existsSync(items + '.log') ? fs.readFileSync(items + '.log', 'utf8').split('\n').filter(Boolean) : []);
  const stored = () => (fs.existsSync(items) ? JSON.parse(fs.readFileSync(items, 'utf8')) : {});
  return { dir, items, kept, log, stored };
}

test('save, has, read, forget round trip; a second save replaces the first; forget with none is false', async () => {
  const { kept, stored } = setup();
  assert.equal(await kept.has(), false);
  assert.equal(await kept.read(), null);
  assert.equal(await kept.forget(), false);
  await kept.save(rec());
  assert.equal(await kept.has(), true);
  assert.deepEqual(await kept.read(), rec());
  await kept.save(rec({ login: 'matthew-gh', id: '77', refresh_token: REFRESH, expires_at: '2026-12-09T18:00:00.000Z' }));
  assert.equal(Object.keys(stored()).length, 1);
  assert.equal((await kept.read()).login, 'matthew-gh');
  assert.equal(await kept.forget(), true);
  assert.equal(await kept.has(), false);
  assert.equal(await kept.read(), null);
  assert.equal(await kept.forget(), false);
});

test('the token is in no argv line and the child held only PATH, HOME, ELECTRON_RUN_AS_NODE and the keychain variables', async () => {
  const { kept, log } = setup({ RELATE_STANDIN_KEYCHAIN_ENVLOG: '1' });
  await kept.save(rec({ refresh_token: REFRESH }));
  await kept.read(); await kept.has(); await kept.forget();
  const lines = log();
  assert.ok(lines.length >= 5);
  for (const l of lines) { assert.ok(!l.includes(TOKEN)); assert.ok(!l.includes(REFRESH)); }
  assert.ok(lines.some((l) => JSON.parse(l).argv[0] === '-i'));
  for (const l of lines) {
    // Windows fills in its own variables for any new process, whatever the parent passed; the Mac adds only the first.
    const osAdds = ['__CF_USER_TEXT_ENCODING', ...(process.platform === 'win32' ? ['HOMEDRIVE', 'HOMEPATH', 'LOGONSERVER', 'SYSTEMDRIVE', 'SYSTEMROOT', 'TEMP', 'TMP', 'USERDOMAIN', 'USERNAME', 'USERPROFILE', 'WINDIR'] : [])];
    const keys = JSON.parse(l).envKeys.filter((k) => !osAdds.includes(k));
    assert.deepEqual(keys, ['ELECTRON_RUN_AS_NODE', 'HOME', 'PATH', 'RELATE_STANDIN_KEYCHAIN', 'RELATE_STANDIN_KEYCHAIN_ENVLOG']);
  }
});

test('a locked Keychain: save throws KeepError, nothing is left, the message holds no token', async () => {
  const { kept, stored } = setup({ RELATE_STANDIN_KEYCHAIN_LOCKED: '1' });
  await assert.rejects(kept.save(rec()), (e) => {
    assert.ok(e instanceof keep.KeepError);
    assert.ok(!e.message.includes(TOKEN) && !String(e.stack).includes(TOKEN));
    return true;
  });
  assert.deepEqual(stored(), {});
  assert.equal(await kept.has(), false);
});

test('a broken item reads as null, and has() asks whether the item exists, then reads it only to check its scope', async () => {
  const { kept, items, log } = setup();
  const svc = 'relate-hackathon-github';
  for (const bad of ['not base64url!!', Buffer.from('{"v":1}').toString('base64url'), Buffer.from('nope').toString('base64url')]) {
    fs.writeFileSync(items, JSON.stringify({ [JSON.stringify([svc, keep.ACCOUNT])]: bad }));
    assert.equal(await kept.read(), null);
    assert.equal(await kept.has(), true);
  }
  const hasCalls = log().map((l) => JSON.parse(l)).filter((a) => a[0] === 'find-generic-password' && !a.includes('-w'));
  assert.equal(hasCalls.length, 3);
});

test('save refuses an invalid record and runs nothing', async () => {
  const { kept, log } = setup();
  await assert.rejects(kept.save(rec({ access_token: 'short' })), keep.KeepError);
  assert.deepEqual(log(), []);
});

test('validRecord: both shapes pass; extra keys, bad logins, ids, tokens, times do not', () => {
  assert.ok(keep.validRecord(rec()));
  assert.ok(keep.validRecord(rec({ refresh_token: REFRESH, expires_at: '2026-12-09T18:00:00.000Z', refresh_token_expires_at: '2027-06-09T18:00:00.000Z' })));
  assert.ok(!keep.validRecord(rec({ extra: 1 })));
  assert.ok(!keep.validRecord(null));
  assert.ok(!keep.validRecord(rec({ v: 2 })));
  for (const login of ['', '-a', 'a-', 'a--b', 'a b', 'x'.repeat(40), 'a_b']) assert.ok(!keep.validRecord(rec({ login })), login);
  assert.ok(keep.validRecord(rec({ login: 'x'.repeat(39) })));
  for (const id of ['', '0', '012', 'abc', 42]) assert.ok(!keep.validRecord(rec({ id })), String(id));
  for (const t of ['', 'short', 'has space1234', 'a'.repeat(2001), 'bad"quote1234']) assert.ok(!keep.validRecord(rec({ access_token: t })), t);
  assert.ok(!keep.validRecord(rec({ refresh_token: 'bad token!!' })));
  assert.ok(!keep.validRecord(rec({ scope: 'x'.repeat(501) })));
  assert.ok(keep.validRecord(rec({ scope: 'x'.repeat(500) })));
  assert.ok(!keep.validRecord(rec({ made_at: '2026-12-09' })));
  assert.ok(!keep.validRecord(rec({ expires_at: 'soon' })));
  const { access_token, ...without } = rec();
  assert.ok(!keep.validRecord(without));
});

test('serviceName, and the source never names the other service', () => {
  assert.equal(keep.serviceName('relate-hackathon'), 'relate-hackathon-github');
  for (const bad of ['', '-x', 'Upper', 'a b', 'a/b', 'x'.repeat(62), null, 5]) assert.throws(() => keep.serviceName(bad), keep.KeepError);
  assert.ok(!fs.readFileSync(path.join(__dirname, '..', 'keep.js'), 'utf8').includes('-anthropic'));
});

test('needsSignIn', () => {
  const id = { login: 'emma-gh' };
  assert.equal(keep.needsSignIn({ identity: null, keepOn: false, kept: true }), true);
  assert.equal(keep.needsSignIn({ identity: null, keepOn: true, kept: true }), true);
  assert.equal(keep.needsSignIn({ identity: id, keepOn: false, kept: false }), false);
  assert.equal(keep.needsSignIn({ identity: id, keepOn: true, kept: false }), true);
  assert.equal(keep.needsSignIn({ identity: id, keepOn: true, kept: true }), false);
});

test('switchOn mirrors switches.py', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sw-'));
  const f = (text) => { const p = path.join(dir, Math.random().toString(36).slice(2) + '.json'); fs.writeFileSync(p, text); return p; };
  const file = f('{"github_keep": true, "off": false, "str": "true"}');
  assert.equal(keep.switchOn('github_keep', { env: {}, file }), true);
  assert.equal(keep.switchOn('off', { env: {}, file }), false);
  assert.equal(keep.switchOn('str', { env: {}, file }), false);
  assert.equal(keep.switchOn('off', { env: { RELATE_SWITCHES_ON: ' a , off ,b' }, file }), true);
  assert.equal(keep.switchOn('off', { env: { RELATE_SWITCHES_ON: 'offer' }, file }), false);
  assert.equal(keep.switchOn('x', { env: {}, file: path.join(dir, 'missing.json') }), false);
  assert.equal(keep.switchOn('x', { env: {}, file: f('not json') }), false);
  assert.equal(keep.switchOn('x', { env: {}, file: f('["x"]') }), false);
  assert.equal(keep.switchOn('x', { env: {}, file: f('null') }), false);
  assert.equal(keep.switchOn('x', { env: { RELATE_SWITCHES_ON: 'x' }, file: undefined }), true);
});

test('switchesFile: the test variable only in an unpackaged run, only when absolute', () => {
  const dflt = path.join('/repo', 'src', 'gatekeeper', 'app', 'switches.json');
  assert.equal(keep.switchesFile('/repo', {}, false), dflt);
  assert.equal(keep.switchesFile('/repo', { RELATE_DESKTOP_TEST_SWITCHES: '/tmp/s.json' }, false), '/tmp/s.json');
  assert.equal(keep.switchesFile('/repo', { RELATE_DESKTOP_TEST_SWITCHES: 'rel.json' }, false), dflt);
  assert.equal(keep.switchesFile('/repo', { RELATE_DESKTOP_TEST_SWITCHES: '/tmp/s.json' }, true), dflt);
});

test('securityProgram: every branch, packaged and unpackaged', () => {
  const v = { RELATE_DESKTOP_TEST_SECURITY: STANDIN };
  assert.equal(keep.securityProgram({}, true, false), keep.REAL_SECURITY);
  assert.equal(keep.securityProgram({}, true, true), null);
  assert.equal(keep.securityProgram(v, true, false), keep.REAL_SECURITY);
  assert.equal(keep.securityProgram(v, true, true), null);
  assert.equal(keep.securityProgram(v, false, false), STANDIN);
  assert.equal(keep.securityProgram(v, false, true), STANDIN);
  assert.equal(keep.securityProgram({ RELATE_DESKTOP_TEST_SECURITY: 'security.js' }, false, false), null);
  assert.equal(keep.securityProgram({ RELATE_DESKTOP_TEST_SECURITY: '/nope/missing.js' }, false, false), null);
  assert.equal(keep.securityProgram({ RELATE_DESKTOP_TEST_SECURITY: __dirname }, false, false), null);
  assert.equal(keep.securityProgram({ RELATE_DESKTOP_TEST_SECURITY: '' }, false, false), keep.REAL_SECURITY);
  assert.equal(keep.securityProgram({}, false, false), keep.REAL_SECURITY);
  assert.equal(keep.securityProgram({}, false, true), null);
  assert.equal(keep.securityProgram({ RELATE_DESKTOP_TEST_SECURITY: '/nope/missing.js' }, false, true), null);
});

test('has() removes an item made under the wider permission (scope includes repo), says so once, and keeps a narrow one', async () => {
  const { kept, stored, log } = setup();
  await kept.save(rec({ scope: 'repo,write:ssh_signing_key' }));
  assert.equal(kept.wideDropped(), false);
  assert.equal(await kept.has(), false);
  assert.deepEqual(stored(), {});
  assert.equal(kept.wideDropped(), true);
  assert.equal(kept.wideDropped(), false);
  assert.ok(log().some((l) => JSON.parse(l)[0] === 'delete-generic-password'));
  await kept.save(rec({ scope: 'write:ssh_signing_key' }));
  assert.equal(await kept.has(), true);
  assert.equal(kept.wideDropped(), false);
  await kept.save(rec({ scope: 'repo' }));
  assert.equal(await kept.has(), false);
  assert.equal(await kept.has(), false);
  assert.equal(kept.wideDropped(), true);
});
