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
  for (const f of ['main.js', 'lib.js', 'github.js', 'keystore.js', 'confirm.js', 'signin.js', 'joinrun.js', 'preload.js']) {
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

// ---- joining in the app (B2-3): what main may run, who may ask, what show() leaves alone ----
const JOIN_BLOCK = MAIN.slice(MAIN.indexOf('// ---- joining in the app'), MAIN.indexOf('// ---- the Confirm window'));
const PRELOAD = fs.readFileSync(path.join(DESKTOP, 'preload.js'), 'utf8');

test('main: every relate:join-* handler answers bundled pages only', () => {
  const handlers = [...JOIN_BLOCK.matchAll(/ipcMain\.handle\('(relate:join-[a-z-]+)'/g)].map((m) => m[1]);
  assert.deepEqual(handlers.sort(), ['relate:join-answers', 'relate:join-back', 'relate:join-choose-folder', 'relate:join-found', 'relate:join-invites', 'relate:join-line', 'relate:join-match',
    'relate:join-nomatch', 'relate:join-open', 'relate:join-signin', 'relate:join-state', 'relate:join-switches', 'relate:join-test-line', 'relate:join-wait-again']);
  for (const h of handlers) {
    const i = JOIN_BLOCK.indexOf(`ipcMain.handle('${h}'`);
    const body = JOIN_BLOCK.slice(i, JOIN_BLOCK.indexOf('\nipcMain.handle', i + 10) > 0 ? JOIN_BLOCK.indexOf('\nipcMain.handle', i + 10) : undefined);
    assert.match(body, /fromBundledPage\(e\)/, h);
  }
  assert.ok(!MAIN.includes("ipcMain.on('relate:join"));
});

test('main: the only programs the join code runs are `gatekeeper.join` (the runner) and the four `gatekeeper.desktop` subcommands', () => {
  const calls = [...JOIN_BLOCK.matchAll(/python\(\[([^\]]*)\]/g)].map((m) => m[1].replace(/\s/g, ''));
  assert.deepEqual([...new Set(calls)].sort(), ["'-m','gatekeeper.desktop','invites',who.login", "'-m','gatekeeper.desktop','parse-line'", "'-m','gatekeeper.desktop','set-aside',home", "'-m','gatekeeper.desktop','switches'"]);
  assert.ok(!/execFile|execSync|spawnSync|shell\./.test(JOIN_BLOCK.replace(/shell\.openExternal/g, '')));
  assert.match(JOIN_BLOCK, /createJoinRunner\(\{ spawn: joinProgram\.spawn, python: joinProgram\.program, repo: REPO/);
  assert.ok(!fs.readFileSync(path.join(DESKTOP, 'joinrun.js'), 'utf8').includes("'gatekeeper.desktop'"));
});

test('main: show() leaves an unfinished join’s page in place; only the join page’s own buttons move on', () => {
  const doShow = MAIN.slice(MAIN.indexOf('async function doShow()'), MAIN.indexOf('async function selfTest()'));
  assert.ok(doShow.indexOf("lib.resumeDecision(joinState) !== 'none'") < doShow.indexOf('store.identity()'));   // before the sign-in and the home choice
  assert.match(doShow, /return showJoin\(\)/);
  assert.match(JOIN_BLOCK, /if \(win\.webContents\.getURL\(\)\.endsWith\('\/pages\/join\.html'\)\) return;/);
  // the buttons that end or advance a join
  assert.match(JOIN_BLOCK, /joinReadyStep\(s, joinState\) === 'finish'\) \{ joinState = lib\.endedJoinState\(joinState, true\); saveJoin\(\); show\(\)/);
});

test('main: a found invite never passes a project; a refused one is kept by file name; Way 2 waits only after "It matches"', () => {
  const found = JOIN_BLOCK.slice(JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-found'"), JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-state'"));
  assert.match(found, /lib\.newJoinState\(2, \{[^}]*project: null,/);
  assert.ok(!/project: (project|joinState)/.test(found));
  assert.match(JOIN_BLOCK, /lib\.pickInvite\(found, joinState\.refused\)/);
  assert.match(JOIN_BLOCK, /lib\.setAsideJoinState\(joinState\)/);
  const match = JOIN_BLOCK.slice(JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-match'"), JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-nomatch'"));
  assert.match(match, /runner\.state\(\)\.phase !== 'requested'/);
  assert.ok(match.indexOf('confirmed: true') < match.indexOf('runJoin()'));
});

test('main: a launch brings an unfinished join back, quitting stops the join before the page server, self-test overrides are unpackaged only', () => {
  assert.match(JOIN_BLOCK, /joinState = lib\.normalizeJoinState\(readJson\(JOIN_FILE\)\)/);
  assert.match(JOIN_BLOCK, /if \(runner\.state\(\)\.phase === 'idle'\) \{[^}]*await runJoin\(\)/);
  assert.match(MAIN, /runner\.stop\(\)\.catch\(\(\) => \{\}\)\.then\(stopServer\)/);
  assert.match(JOIN_BLOCK, /lib\.testJoinScript\(process\.env, app\.isPackaged\)/);
  assert.match(JOIN_BLOCK, /RELATE_DESKTOP_TEST_JOIN is refused: no node on the PATH/);
  assert.match(JOIN_BLOCK, /if \(!fromBundledPage\(e\) \|\| selfTestPath\) return null;      \/\/ a self-test never opens the picker/);
  assert.match(JOIN_BLOCK, /fromBundledPage\(e\) && selfTestPath \? lib\.selfTestJoinLine\(process\.env, app\.isPackaged\)/);
  assert.match(JOIN_BLOCK, /properties: \['openDirectory'\]/);
});

test('preload: the join calls exist only for the app’s own bundled pages (file:), never for the team page', () => {
  const setup = PRELOAD.slice(PRELOAD.indexOf("if (location.protocol === 'file:')"));
  const names = [...setup.matchAll(/^    (join\w+): /gm)].map((m) => m[1]);
  assert.deepEqual(names.sort(), ['joinAnswers', 'joinBack', 'joinChooseFolder', 'joinFound', 'joinInvites', 'joinLine', 'joinMatch', 'joinNoMatch', 'joinOpen', 'joinSignIn', 'joinState', 'joinSwitches', 'joinTestLine', 'joinWaitAgain']);
  assert.ok(!PRELOAD.slice(0, PRELOAD.indexOf("if (location.protocol === 'file:')")).includes('relate:join'));
  for (const n of names) assert.match(setup, new RegExp(`${n}: .*invoke\\('relate:join-`));
});

// ---- Y2: the offers step (the yes for the OpenCode plugin and the standing sentences) ----
test('main: relate:join-answers answers bundled pages only, checks the answers’ shape, and runs the join again only after offers were shown', () => {
  assert.ok(JOIN_BLOCK.includes("ipcMain.handle('relate:join-answers'"));
  const i = JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-answers'");
  const body = JOIN_BLOCK.slice(i, JOIN_BLOCK.indexOf('\nipcMain.handle', i + 10));
  assert.match(body, /fromBundledPage\(e\)/);
  assert.match(body, /lib\.joinCheck\.answers\(answers\)/);
  assert.match(body, /!a \|\|/);                                            // no valid answers: refused
  assert.match(body, /lib\.offersPending\(s\.offers, joinState\)/);          // only while offers wait
  assert.ok(body.indexOf("answers: {") < body.indexOf('saveJoin()') && body.indexOf('saveJoin()') < body.indexOf('runJoin()'));   // kept in join-state.json before the rerun
  assert.match(PRELOAD, /joinAnswers: \(answers\) => ipcRenderer\.invoke\('relate:join-answers', answers\)/);
});

test('main: the end of a join is decided by lib.joinReadyStep (tested in lib.test.js): only `finish` ends it, and the page is shown what the step says', () => {
  const onChange = JOIN_BLOCK.slice(JOIN_BLOCK.indexOf('onChange: (s) =>'), JOIN_BLOCK.indexOf('const joinIdle'));
  assert.match(onChange, /lib\.joinReadyStep\(s, joinState\) === 'finish'\) \{ joinState = lib\.endedJoinState\(joinState, true\)/);
  assert.ok(!/offersPending/.test(onChange));
  assert.match(JOIN_BLOCK, /offers: step === 'offers' \? s\.offers : \[\], wrote: step === 'wrote' \? lib\.keptWrote\(joinState, s\.wrote\) : \[\]/);
  assert.match(onChange, /const kept = lib\.keptWrote\(joinState, s\.wrote\);[^]*joinState = \{ \.\.\.joinState, wrote: kept \}; saveJoin\(\)/);   // kept before the step is read
  assert.ok(onChange.indexOf('keptWrote') < onChange.indexOf('joinReadyStep'));
});

test('main: relate:join-open ends the join only while a rerun’s written lines wait, and relate:join-answers adds to the kept answers', () => {
  const i = JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-open'");
  const body = JOIN_BLOCK.slice(i, JOIN_BLOCK.indexOf('\nipcMain.handle', i + 10));
  assert.match(body, /lib\.joinReadyStep\(runner\.state\(\), joinState\) !== 'wrote'\) return refuseJoin\(\)/);
  assert.match(body, /lib\.endedJoinState\(joinState, true\)/);
  assert.match(JOIN_BLOCK, /answers: \{ \.\.\.\(joinState\.answers \|\| \{\}\), \.\.\.a \}/);
  assert.match(PRELOAD, /joinOpen: \(\) => ipcRenderer\.invoke\('relate:join-open'\)/);
});
