'use strict';
// The app hands its kept GitHub permission to the joins it runs: `--app-permission` (joinArgs) and the child's environment
// (permissionJoin), with the switch `github_keep` on. Nothing here runs Electron, the real Keychain or the real GitHub.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const childProcess = require('node:child_process');
const { joinArgs, permissionJoin, createJoinRunner } = require('../joinrun.js');
const keep = require('../keep.js');

const REPO = path.join(__dirname, '..', '..');
const STANDIN_JOIN = path.join(__dirname, 'standin', 'join.js');
const STANDIN_SECURITY = path.join(__dirname, 'standin', 'security.js');
const TOKEN = 'gho_EmmaKeptPermission0123456789abcdef';
const BASE = ['-u', '-m', 'gatekeeper.join', 'rj2.x', '--events'];
const NAMES = ['RELATE_TEST_KEYCHAIN_PROGRAM', 'RELATE_STANDIN_KEYCHAIN', 'RELATE_GITHUB_GIT'];
const OWN = { PATH: '/usr/bin', HOME: '/h', RELATE_STANDIN_KEYCHAIN: '/k/keychain.json', RELATE_GITHUB_GIT: 'http://127.0.0.1:5555',
  RELATE_TEST_KEYCHAIN_PROGRAM: '/somewhere/else' };

test('joinArgs: --app-permission only when asked, after every other option, and without it the arguments are as before', () => {
  assert.deepEqual(joinArgs({ code: 'rj2.x', project: '/p', appPermission: true }), [...BASE, '--app-permission']);
  assert.deepEqual(joinArgs({ code: 'rj2.x', project: '/p' }), BASE);
  assert.deepEqual(joinArgs({ code: 'rj2.x', project: '/p', appPermission: false }), BASE);
  assert.deepEqual(joinArgs({ code: 'rj2.x', project: '/p', appPermission: 'yes' }), BASE);
  assert.deepEqual(joinArgs({ code: 'rj2.x', project: null, home: '/h', github: 'g', person: 'p', requestOnly: true, waitSeconds: 5,
    answers: { opencode: 'no' }, appPermission: true }),
  [...BASE, '--no-project', '--home', '/h', '--github', 'g', '--person', 'p', '--request-only', '--wait-seconds', '5', '--answer', 'opencode=no', '--app-permission']);
});

const ask = (o) => permissionJoin({ env: OWN, isPackaged: false, keepOn: true, program: keep.REAL_SECURITY, testProgram: false, has: true, repo: REPO, ...o });

test('permissionJoin: only with the switch on, a Keychain program and the item there', () => {
  assert.equal(ask({}).appPermission, true);
  assert.equal(ask({ keepOn: false }).appPermission, false);   // the switch off: as before
  assert.equal(ask({ program: null }).appPermission, false);   // no Keychain program
  assert.equal(ask({ has: false }).appPermission, false);      // no item
  assert.equal(ask({ keepOn: false, program: null, has: false }).appPermission, false);
});

test('permissionJoin: the token is in no argument and no environment value, only the item is asked about', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'joinperm-'));
  const file = path.join(dir, 'keychain.json');
  fs.writeFileSync(file, JSON.stringify({ item: Buffer.from(TOKEN).toString('base64url') }));
  const r = ask({ env: { ...OWN, RELATE_STANDIN_KEYCHAIN: file }, program: STANDIN_SECURITY, testProgram: true });
  const everything = JSON.stringify([joinArgs({ code: 'rj2.x', appPermission: r.appPermission }), r.env]);
  for (const form of [TOKEN, Buffer.from(TOKEN).toString('base64'), Buffer.from(TOKEN).toString('base64url')]) assert.ok(!everything.includes(form));
  assert.ok(!everything.includes(fs.readFileSync(file, 'utf8')));
  assert.equal(r.appPermission, true);
});

test('permissionJoin: an unpackaged run with the test Keychain program passes the three test variables', () => {
  const r = ask({ program: STANDIN_SECURITY, testProgram: true });
  assert.equal(r.env.RELATE_TEST_KEYCHAIN_PROGRAM, path.join(REPO, 'tests', 'standin_security.py'));
  assert.equal(r.env.RELATE_STANDIN_KEYCHAIN, '/k/keychain.json');
  assert.equal(r.env.RELATE_GITHUB_GIT, 'http://127.0.0.1:5555');
  assert.equal(r.env.PATH, '/usr/bin');
  // the app's own variables when it has none of them
  const bare = ask({ program: STANDIN_SECURITY, testProgram: true, env: { PATH: '/usr/bin' } });
  assert.deepEqual(Object.keys(bare.env).filter((k) => NAMES.includes(k)), ['RELATE_TEST_KEYCHAIN_PROGRAM']);
  assert.equal(OWN.RELATE_TEST_KEYCHAIN_PROGRAM, '/somewhere/else');   // the app's own environment is not changed
});

test('permissionJoin: the real Keychain program never gets a test variable', () => {
  const r = ask({});
  for (const name of NAMES) assert.ok(!(name in r.env), name);
  assert.equal(r.env.PATH, '/usr/bin');
});

test('permissionJoin: a packaged app passes none of the three, even when they are in its environment', () => {
  for (const o of [{ program: keep.REAL_SECURITY, testProgram: false }, { program: STANDIN_SECURITY, testProgram: true }, { program: null, keepOn: false }]) {
    const r = ask({ isPackaged: true, ...o });
    for (const name of NAMES) assert.ok(!(name in r.env), name);
    assert.equal(r.env.PATH, '/usr/bin');
    assert.equal(r.env.HOME, '/h');
  }
});

test('permissionJoin: the switch is on in the shipped file, and a file pinning it off gives no --app-permission', () => {
  const shipped = path.join(REPO, 'src', 'gatekeeper', 'app', 'switches.json');
  assert.equal(keep.switchOn('github_keep', { env: {}, file: shipped }), true);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'joinperm-'));
  const off = path.join(dir, 'off.json');
  fs.writeFileSync(off, JSON.stringify({ ...JSON.parse(fs.readFileSync(shipped, 'utf8')), github_keep: false }));
  const keepOn = keep.switchOn('github_keep', { env: {}, file: keep.switchesFile(REPO, { RELATE_DESKTOP_TEST_SWITCHES: off }, false) });
  assert.equal(keepOn, false);
  assert.equal(ask({ keepOn }).appPermission, false);
});

test('the runner starts the child with the given arguments and environment in place of its own', async () => {
  const log = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'joinperm-')), 'log.jsonl');
  const own = { RELATE_STANDIN_JOIN: 'request', RELATE_STANDIN_JOIN_LOG: log, PATH: process.env.PATH, RELATE_GITHUB_GIT: 'http://127.0.0.1:1' };
  const seen = [];
  const spawn = (_py, args, o) => { seen.push({ args, env: o.env }); return childProcess.spawn(process.execPath, [STANDIN_JOIN, ...args], o); };
  const runner = createJoinRunner({ spawn, python: '/r/py', repo: REPO, onChange() {}, env: own });
  const r = permissionJoin({ env: own, isPackaged: true, keepOn: true, program: keep.REAL_SECURITY, testProgram: false, has: true, repo: REPO });
  await runner.start({ code: 'rj2.x', project: os.tmpdir(), requestOnly: true, appPermission: r.appPermission, env: r.env });
  for (let i = 0; i < 300 && runner.state().phase !== 'requested'; i += 1) await new Promise((res) => setTimeout(res, 20));
  assert.ok(seen[0].args.includes('--app-permission'));
  assert.ok(!('RELATE_GITHUB_GIT' in seen[0].env));
  assert.equal(seen[0].env.PYTHONPATH, path.join(REPO, 'src'));
  assert.equal(seen[0].env.DO_NOT_TRACK, '1');
});

test('main.js: runJoin asks permissionJoin with the switch, the program and the item, and hands both results to the runner', () => {
  const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
  assert.match(main, /permissionJoin\(\{ env: process\.env, isPackaged: app\.isPackaged, keepOn: KEEP_ON, program: KEEP_PROGRAM,/);
  assert.match(main, /testProgram: Boolean\(KEEP_PROGRAM && KEEP_PROGRAM !== keep\.REAL_SECURITY\), has: keptHas, repo: REPO \}\)/);
  assert.match(main, /appPermission: permission\.appPermission, env: permission\.env/);
  assert.ok(!/kept\.read\(/.test(main));
});
