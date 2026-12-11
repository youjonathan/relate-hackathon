'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const keep = require('../keep.js');
const keepwin = require('../keepwin.js');
const lib = require('../lib.js');

const STANDIN = path.join(__dirname, 'standin', 'secretstore.js');
const TOKEN = 'gho_testTOKEN1234567890';
const REFRESH = 'ghr_testREFRESH1234567890';
const rec = (over = {}) => ({ v: 1, login: 'emma-gh', id: '4242', scope: 'write:ssh_signing_key', access_token: TOKEN, made_at: '2026-12-09T10:00:00.000Z', ...over });

function setup(extraEnv = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'keepwin-'));
  const items = path.join(dir, 'items.json');
  const env = { RELATE_SECRETSTORE: `standin:${items}`, ...extraEnv };
  const kept = keepwin.createKeptPermission({ program: STANDIN, repo: dir, env });
  const log = () => (fs.existsSync(items + '.log') ? fs.readFileSync(items + '.log', 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)) : []);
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
  assert.deepEqual(Object.keys(stored()), ['github']);
  assert.equal((await kept.read()).login, 'matthew-gh');
  assert.equal(await kept.forget(), true);
  assert.equal(await kept.has(), false);
  assert.equal(await kept.read(), null);
  assert.equal(await kept.forget(), false);
});

test('the token is in no argv and no environment value of the child; the child gets only the named variables and PYTHONPATH of the kit', async () => {
  const { kept, log, dir } = setup();
  await kept.save(rec({ refresh_token: REFRESH }));
  await kept.read(); await kept.has(); await kept.forget();
  const lines = log();
  assert.ok(lines.length >= 5);
  const encoded = Buffer.from(JSON.stringify(rec({ refresh_token: REFRESH })), 'utf8').toString('base64url');
  for (const l of lines) {
    for (const secret of [TOKEN, REFRESH, encoded]) { assert.ok(!JSON.stringify(l.argv).includes(secret)); assert.ok(!l.envValues.includes(secret)); }
    assert.deepEqual(l.argv.slice(0, 2), ['-m', 'gatekeeper.secretstore']);
    assert.ok(['get', 'put', 'delete'].includes(l.argv[2]) && l.argv[3] === 'github' && l.argv.length === 4);
    const extra = l.envKeys.filter((k) => !['PATH', 'HOME', 'LOGNAME', 'USERNAME', 'USERPROFILE', 'SystemRoot', 'SYSTEMROOT', 'WINDIR', 'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE', 'HOMEPATH', 'TEMP', 'TMP', 'LOGONSERVER', 'SYSTEMDRIVE', 'USERDOMAIN', '__CF_USER_TEXT_ENCODING'].includes(k));
    assert.deepEqual(extra, ['DO_NOT_TRACK', 'ELECTRON_RUN_AS_NODE', 'PYTHONPATH', 'RELATE_SECRETSTORE']);
    assert.ok(l.envValues.includes(path.join(dir, 'src')));
  }
  assert.ok(lines.some((l) => l.argv[2] === 'put'));
  assert.ok(lines.every((l) => !l.envKeys.includes('RELATE_DESKTOP_TEST_SECURITY')));
});

test('exit 2 (no system store) reads as none, and a save stops with a plain line and keeps nothing', async () => {
  const { kept, stored } = setup({ RELATE_STANDIN_STORE_DOWN: '1' });
  assert.equal(await kept.has(), false);
  assert.equal(await kept.read(), null);
  assert.equal(await kept.exists(), false);
  await assert.rejects(() => kept.save(rec()), (e) => e instanceof keep.KeepError && /key store/.test(e.message) && !e.message.includes(TOKEN));
  assert.deepEqual(stored(), {});
});

test('a program that cannot start answers like exit 2 does', async () => {
  const kept = keepwin.createKeptPermission({ program: path.join(os.tmpdir(), 'no-such-program-here'), repo: os.tmpdir() });
  assert.equal(await kept.read(), null);
  await assert.rejects(() => kept.save(rec()), keep.KeepError);
});

test('a stored value that is not a record reads as none; a wider item is removed and wideDropped says so once', async () => {
  const { kept, items } = setup();
  fs.writeFileSync(items, JSON.stringify({ github: 'not-a-record!' }));
  assert.equal(await kept.read(), null);
  await kept.save(rec({ scope: 'repo,write:ssh_signing_key' }));
  assert.equal(await kept.has(), false);
  assert.equal(kept.wideDropped(), true);
  assert.equal(kept.wideDropped(), false);
  assert.equal(await kept.read(), null);
});

test('save refuses a record that is not a permission record', async () => {
  const { kept } = setup();
  await assert.rejects(() => kept.save({ access_token: TOKEN }), keep.KeepError);
});

test('storeProgram: a test run gets none unless an absolute stand-in file is named; a person\'s run gets the kit Python', () => {
  const py = lib.kitPython('/kit', 'win32');
  assert.equal(py, path.join('/kit', '.venv', 'Scripts', 'python.exe'));
  assert.equal(keepwin.storeProgram({ env: {}, isPackaged: false, testRun: false, kitPython: py }), py);
  assert.equal(keepwin.storeProgram({ env: {}, isPackaged: false, testRun: true, kitPython: py }), null);
  assert.equal(keepwin.storeProgram({ env: { RELATE_DESKTOP_TEST_SECURITY: STANDIN }, isPackaged: false, testRun: true, kitPython: py }), STANDIN);
  assert.equal(keepwin.storeProgram({ env: { RELATE_DESKTOP_TEST_SECURITY: 'relative.js' }, isPackaged: false, testRun: false, kitPython: py }), null);
  assert.equal(keepwin.storeProgram({ env: { RELATE_DESKTOP_TEST_SECURITY: '/no/such/file.js' }, isPackaged: false, testRun: false, kitPython: py }), null);
  assert.equal(keepwin.storeProgram({ env: { RELATE_DESKTOP_TEST_SECURITY: STANDIN }, isPackaged: true, testRun: false, kitPython: py }), py);
  assert.equal(keepwin.storeProgram({ env: {}, isPackaged: true, testRun: true, kitPython: py }), null);
});
