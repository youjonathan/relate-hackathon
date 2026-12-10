'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const vm = require('node:vm');
const lib = require('../lib.js');
const keep = require('../keep.js');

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

test('main.js: the page server is started with --claude-code, so Talk and Notes can use the person\'s own Claude Code', () => {
  assert.match(MAIN, /const args = \['-u', '-m', 'gatekeeper\.pageserver', home\.copy_dir, '--port', String\(port\), '--claude-code'\]/);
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

test('the Confirm window: app-owned modal child, sandboxed, not navigable, answers only from itself, no native dialog', () => {
  assert.ok(!MAIN.includes('showMessageBox'));
  const win = MAIN.slice(MAIN.indexOf('function showConfirmWindow'), MAIN.indexOf('// One confirmer for the app'));
  for (const needle of ['parent: win', 'modal: true', 'contextIsolation: true', 'sandbox: true', 'nodeIntegration: false', "'will-navigate'", "'will-redirect'", 'setWindowOpenHandler', "input.key === 'Escape'", "w.on('closed'", 'preload-confirm.js', "'confirm.html'"]) {
    assert.ok(win.includes(needle) || MAIN.includes(needle), needle);
  }
  assert.match(MAIN, /ipcMain\.handle\('relate:confirm-answer', \(e, confirmed\) => \{\n  if \(!fromConfirmWindow\(e\)\) return;/);
  assert.match(MAIN, /e\.sender === confirmWin\.webContents/);
  const preload = fs.readFileSync(path.join(DESKTOP, 'preload-confirm.js'), 'utf8');
  assert.deepEqual([...preload.matchAll(/^  (\w+): /gm)].map((m) => m[1]), ['onShown', 'view', 'answer']);
  const page = fs.readFileSync(path.join(DESKTOP, 'pages', 'confirm.html'), 'utf8');
  assert.match(page, /Content-Security-Policy/);
  assert.match(page, /id="confirm" disabled/);                  // Confirm starts disabled
  assert.match(page, /waited && atEnd\(\)/);                    // on only after the wait and the scroll to the end
  assert.match(page, /setTimeout\(\(\) => \{ waited = true; update\(\); \}, 1000\)/);
  assert.match(page, /e\.key === 'Escape'/);
  assert.match(page, /id="cancel" autofocus/);
});

test('the shared guard lives in the one confirmer main builds, and main answers through it', () => {
  assert.match(MAIN, /const confirmer = confirm\.createConfirmer\(/);
  assert.match(MAIN, /return confirmer\.run\(draftId, shownText\)/);
});

// ---- the kept GitHub permission (switch github_keep) ----------------------------------------------------
const NAME_PY = fs.readFileSync(path.join(DESKTOP, '..', 'src', 'gatekeeper', 'name.py'), 'utf8');
const DISPLAY_NAME = /^DISPLAY_NAME = "([^"]+)"/m.exec(NAME_PY)[1];
const PAGE = (n) => fs.readFileSync(path.join(DESKTOP, 'pages', n), 'utf8');

test('main.js: the Keychain program is chosen by securityProgram, and a self-test or the plain test store never gets the real one', () => {
  assert.match(MAIN, /keep\.switchOn\('github_keep', \{ env: process\.env, file: keep\.switchesFile\(REPO, process\.env, app\.isPackaged\) \}\)/);
  assert.match(MAIN, /keep\.securityProgram\(process\.env, app\.isPackaged, Boolean\(TEST_STORE \|\| process\.env\.RELATE_DESKTOP_SELFTEST\)\)/);
  assert.match(MAIN, /const kept = KEEP_ON && KEEP_PROGRAM \? keep\.createKeptPermission\(\{ service: keep\.serviceName\(PRODUCT\), program: KEEP_PROGRAM, env: KEEP_ENV \}\) : null/);
  // the stand-in's variables reach the program only when it is not the real one; nothing else is passed
  assert.match(MAIN, /if \(KEEP_PROGRAM && KEEP_PROGRAM !== keep\.REAL_SECURITY\)/);
  assert.match(MAIN, /\['RELATE_STANDIN_KEYCHAIN', 'RELATE_STANDIN_KEYCHAIN_LOCKED'\]/);
  assert.match(MAIN, /keep: kept, existingIdentity: \(\) => store\.identity\(\)/);
  // the same rule, run: never the real program in a test run, and a packaged app ignores the test override
  const real = keep.REAL_SECURITY;
  assert.equal(keep.securityProgram({}, false, true), null);
  assert.equal(keep.securityProgram({}, true, true), null);
  assert.equal(keep.securityProgram({}, false, false), real);
  assert.equal(keep.securityProgram({ RELATE_DESKTOP_TEST_SECURITY: path.join(DESKTOP, 'test', 'standin', 'security.js') }, true, false), real);
});

test('main.js: doShow asks needsSignIn with the Keychain item, and the item is read once and never the token', () => {
  assert.match(MAIN, /keep\.needsSignIn\(\{ identity, keepOn: Boolean\(kept\), kept: keptHas \}\)/);
  assert.match(MAIN, /const keptRead = kept \? kept\.has\(\)\.then\(\(v\) => \{ keptHas = v; \}\) : Promise\.resolve\(\)/);
  assert.ok(!/kept\.read\(/.test(MAIN), 'main never reads the token');
  assert.match(MAIN, /onSignedIn: async \(id\) => \{ identity = id; if \(kept\) keptHas = true; await show\(\); \}/);
  assert.ok(!MAIN.includes('showMessageBox'));
});

test('main.js: the File menu sign-out page goes through the showChain queue', () => {
  assert.match(MAIN, /function showSignOutQueued\(\) \{ showChain = showChain\.then\(showSignOut, showSignOut\); return showChain; \}/);
  assert.match(MAIN, /click: \(\) => showSignOutQueued\(\) \}/);
  assert.doesNotMatch(MAIN, /click: \(\) => showSignOut\(\)/);
});

test('main.js: relate:setup-state adds only keep; the sign-out handler answers only the bundled pages and only {ok, message}', () => {
  const state = /ipcMain\.handle\('relate:setup-state'[\s\S]*?\n\}\);/.exec(MAIN)[0];
  assert.match(state, /identity: identity \? \{ login: identity\.login, fingerprint: identity\.fingerprint \} : null, keep: Boolean\(kept\) \}/);
  assert.deepEqual([...state.matchAll(/(\w+): /g)].map((m) => m[1]).filter((k) => ['phase', 'code', 'notice', 'message', 'identity', 'keep', 'login', 'fingerprint'].includes(k)),
    ['phase', 'code', 'notice', 'message', 'identity', 'login', 'fingerprint', 'keep']);
  const out = /ipcMain\.handle\('relate:setup-signout'[\s\S]*?\n\}\);/.exec(MAIN)[0];
  assert.match(out, /if \(!fromBundledPage\(e\) \|\| !kept\) return null;/);
  assert.match(out, /await signIn\.signOut\(\)/);
  assert.match(out, /identity = null; keptHas = false; skipped = false; show\(\)/);
  assert.match(out, /return \{ ok: result\.ok === true, message: result\.ok \? '' : String\(result\.message \|\| ''\) \};/);
  assert.match(out, /else keptHas = await kept\.has\(\);/);
  const preload = fs.readFileSync(path.join(DESKTOP, 'preload.js'), 'utf8');
  assert.match(preload, /signOut: \(\) => ipcRenderer\.invoke\('relate:setup-signout'\),/);
  assert.equal([...preload.matchAll(/^    (\w+): \(\) =>/gm)].map((m) => m[1]).join(), 'state,start,openGitHub,continueWithout,recheck,signOut,commands,hasCopy');
});

test('main.js: the Sign out menu entry exists only when the permission is kept, and the token goes nowhere', () => {
  assert.match(MAIN, /\.\.\.\(kept \? \[\{ label: 'Sign out of GitHub…', click: \(\) => showSignOutQueued\(\) \}\] : \[\]\)/);
  assert.equal(MAIN.match(/label: 'Sign out of GitHub/g).length, 1);
  assert.match(MAIN, /win\.loadFile\(path\.join\(__dirname, 'pages', 'signout\.html'\)\)/);
  // no log line, stderr line, title or answer names the record or the program's output
  for (const m of MAIN.matchAll(/process\.(stderr|stdout)\.write\(([^\n]*)\)/g)) assert.ok(!/kept|keep\.|token/i.test(m[2]), m[0]);
  assert.ok(!/console\.log/.test(MAIN));
  // the page server child's environment is unchanged
  assert.equal(MAIN.match(/env: \{ \.\.\.process\.env, PYTHONPATH: path\.join\(REPO, 'src'\), DO_NOT_TRACK: '1' \}/g).length, 2);
});

test('the switch is off in switches.json, and the build copies keep.js and the pages folder', () => {
  const switches = JSON.parse(fs.readFileSync(path.join(DESKTOP, '..', 'src', 'gatekeeper', 'app', 'switches.json'), 'utf8'));
  assert.equal(switches.github_keep, false);
  const build = fs.readFileSync(path.join(DESKTOP, 'build.js'), 'utf8');
  assert.match(build, /'keep\.js'/);
  assert.match(build, /fs\.cpSync\(path\.join\(HERE, 'pages'\), path\.join\(stage, 'pages'\)/);   // signout.html goes with the folder
});

test('signin.html: the old line stays byte for byte, and the new line shows only with keep', () => {
  const html = PAGE('signin.html');
  assert.ok(html.includes('<p id="why" hidden>This happens once on this Mac. The app makes a signing key, adds it to your GitHub account (you can remove it there any time) and keeps it encrypted here. It never keeps GitHub&rsquo;s access token.</p>'));
  assert.match(html, /if \(s\.keep === true\) \$\('why'\)\.textContent = /);
  const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
  const run = (keepValue) => {
    const els = {};
    const el = (id) => (els[id] ||= { hidden: true, textContent: id === 'why' ? 'OLD' : '' });
    const ctx = vm.createContext({ document: { getElementById: el }, window: { relateSetup: { start() {}, openGitHub() {}, continueWithout() {}, state: async () => ({ phase: 'code', code: 'ABCD-1234', notice: '', message: '', keep: keepValue }) } }, setTimeout: () => 0 });
    vm.runInContext(script, ctx);
    return new Promise((r) => setImmediate(() => r(els.why.textContent)));
  };
  return Promise.all([run(false), run(true), run(undefined)]).then(([off, on, none]) => {
    assert.equal(off, 'OLD');
    assert.equal(none, 'OLD');
    assert.ok(on.includes('read and change every repository, public and private') && on.includes('Keychain') && on.includes('Sign out of GitHub') && on.includes('Settings, then Applications'));
  });
});

test('signout.html: Sign out asks main once, shows a failure message, and Cancel only re-checks', async () => {
  const script = /<script>([\s\S]*)<\/script>/.exec(PAGE('signout.html'))[1];
  const make = (answer) => {
    const els = { out: { disabled: false }, cancel: { disabled: false }, message: { hidden: true, textContent: '' } };
    const calls = [];
    const api = { signOut: async () => { calls.push('signOut'); return answer; }, recheck: () => calls.push('recheck') };
    vm.runInContext(script, vm.createContext({ document: { getElementById: (id) => els[id] }, window: { relateSetup: api } }));
    return { els, calls };
  };
  const bad = make({ ok: false, message: 'Signing out did not finish on this Mac, so you are still signed in. Try again.' });
  await bad.els.out.onclick();
  assert.deepEqual(bad.calls, ['signOut']);
  assert.equal(bad.els.message.hidden, false);
  assert.match(bad.els.message.textContent, /still signed in/);
  assert.equal(bad.els.out.disabled, false);
  const good = make({ ok: true, message: '' });
  await good.els.out.onclick();
  assert.equal(good.els.message.hidden, true);
  const cancel = make(null);
  cancel.els.cancel.onclick();
  assert.deepEqual(cancel.calls, ['recheck']);
  const html = PAGE('signout.html');
  assert.match(html, /default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'/);
  assert.ok(!/(src|href)="https?:/.test(html));
});

test('the app is called by its display name in every new line, never Relate', () => {
  assert.equal(DISPLAY_NAME, 'All-Nighter');
  const lines = {
    'signin.html': PAGE('signin.html').split('\n').filter((l) => l.includes('s.keep === true')).join('\n'),
    'signout.html': PAGE('signout.html').replace(/<style>[\s\S]*?<\/style>/, ''),
    'github.js scope line': fs.readFileSync(path.join(DESKTOP, 'github.js'), 'utf8').split('\n').filter((l) => l.includes("SignInError('scope'")).join('\n'),
  };
  for (const [where, text] of Object.entries(lines)) {
    assert.ok(text.includes(DISPLAY_NAME), `${where} names the app`);
    assert.ok(!/\bRelate\b/.test(text), `${where} must not say Relate`);
  }
  assert.ok(!/\bRelate\b/.test(MAIN.split('\n').filter((l) => l.includes("label: 'Sign out of GitHub")).join('\n')));
});
