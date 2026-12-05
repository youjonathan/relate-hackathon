'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const lib = require('../lib.js');

const DESKTOP = path.join(__dirname, '..');
const MAIN = fs.readFileSync(path.join(DESKTOP, 'main.js'), 'utf8');

test('the self-test waits for a bundled page only in an unpackaged run', () => {
  const env = { RELATE_DESKTOP_SELFTEST: '/x.png', RELATE_DESKTOP_SELFTEST_UNTIL: 'notadmitted.html' };
  assert.equal(lib.selfTestUntil(env, false), 'notadmitted.html');
  assert.equal(lib.selfTestUntil(env, true), null);            // packaged: ignored
  assert.equal(lib.selfTestUntil({ RELATE_DESKTOP_SELFTEST_UNTIL: 'signin.html' }, false), null); // not a self-test
  assert.equal(lib.selfTestUntil({ ...env, RELATE_DESKTOP_SELFTEST_UNTIL: '../x.html' }, false), null);
});

test('main.js: the error handlers are its first statements, before any require, for self-tests and dev runs', () => {
  const firstRequire = MAIN.indexOf('require(');
  const handler = MAIN.indexOf("process.on('uncaughtException'");
  assert.ok(handler > 0 && handler < firstRequire);
  assert.ok(MAIN.indexOf("process.on('unhandledRejection'") < firstRequire);
  const gate = MAIN.slice(0, handler);
  assert.ok(gate.includes('process.env.RELATE_DESKTOP_SELFTEST') && gate.includes('process.defaultApp'));
  assert.ok(MAIN.slice(0, firstRequire).includes('process.kill(live.pid'));   // the page server child is stopped
});

test('main.js: a packaged self-test cannot reach safeStorage, the real Keychain or GitHub', () => {
  assert.match(MAIN, /safeStorage: TEST_STORE \|\| process\.env\.RELATE_DESKTOP_SELFTEST \? null : safeStorage/);
  assert.match(MAIN, /clientId: selfTestPath && app\.isPackaged \? '' : oauth/);  // no client id: no run ever starts
  assert.match(MAIN, /RELATE_DESKTOP_SELFTEST_LIMIT/);                 // the overall time limit
});

// run main.js under plain node with a fake `electron` that throws, in a copy of the app's files
function crashRun(breakFile) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'crash-'));
  for (const f of fs.readdirSync(DESKTOP)) if (/\.(js|json)$/.test(f) && f !== 'package-lock.json') fs.copyFileSync(path.join(DESKTOP, f), path.join(dir, f));
  fs.mkdirSync(path.join(dir, 'node_modules', 'electron'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'node_modules', 'electron', 'index.js'), breakFile === 'electron' ? "throw new Error('boom from electron');" : 'module.exports = {};');
  if (breakFile !== 'electron') fs.writeFileSync(path.join(dir, breakFile), "throw new Error('boom from " + breakFile + "');");
  return spawnSync(process.execPath, [path.join(dir, 'main.js')], { env: { ...process.env, RELATE_DESKTOP_SELFTEST: '/nowhere.png' }, encoding: 'utf8', timeout: 20000 });
}

test('an error while loading is caught: one line on stderr, exit 3, no hang', () => {
  for (const which of ['electron', 'lib.js', 'confirm.js']) {
    const r = crashRun(which);
    assert.equal(r.status, 3, `${which}: ${r.stderr}`);
    assert.match(r.stderr, new RegExp(`error: Error: boom from ${which}`));
  }
});

test('the build copies every file the app loads by require("./...")', () => {
  const build = fs.readFileSync(path.join(DESKTOP, 'build.js'), 'utf8');
  const listed = new Set(/for \(const f of \[([^\]]*)\]/.exec(build)[1].split(',').map((x) => x.trim().replace(/'/g, '')));
  for (const f of ['main.js', 'lib.js', 'github.js', 'keystore.js', 'confirm.js', 'signin.js', 'preload.js']) {
    const text = fs.readFileSync(path.join(DESKTOP, f), 'utf8');
    for (const m of text.matchAll(/require\('\.\/([^']+)'\)/g)) if (m[1] !== 'package.json') assert.ok(listed.has(m[1]), `${f} requires ${m[1]}, which the build does not copy`);
    assert.ok(listed.has(f), `${f} is not copied`);
  }
  assert.ok(listed.has('github-oauth.json'));
});
