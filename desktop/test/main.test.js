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
  assert.deepEqual(handlers.sort(), ['relate:join-answers', 'relate:join-back', 'relate:join-choose-folder', 'relate:join-found', 'relate:join-invites', 'relate:join-line', 'relate:join-look', 'relate:join-match',
    'relate:join-nomatch', 'relate:join-open', 'relate:join-signin', 'relate:join-state', 'relate:join-switches', 'relate:join-test-line', 'relate:join-wait-again']);
  for (const h of handlers) {
    const i = JOIN_BLOCK.indexOf(`ipcMain.handle('${h}'`);
    const body = JOIN_BLOCK.slice(i, JOIN_BLOCK.indexOf('\nipcMain.handle', i + 10) > 0 ? JOIN_BLOCK.indexOf('\nipcMain.handle', i + 10) : undefined);
    assert.match(body, /fromBundledPage\(e\)/, h);
  }
  assert.ok(!MAIN.includes("ipcMain.on('relate:join"));
});

test('main: the only programs the join code runs are `gatekeeper.join` (the runner) and the five `gatekeeper.desktop` subcommands', () => {
  const calls = [...JOIN_BLOCK.matchAll(/python\(\[([^\]]*)\]/g)].map((m) => m[1].replace(/\s/g, ''));
  assert.deepEqual([...new Set(calls)].sort(), ["'-m','gatekeeper.desktop','invites',who.login,...target", "'-m','gatekeeper.desktop','parse-line'", "'-m','gatekeeper.desktop','release',currentHome", "'-m','gatekeeper.desktop','set-aside',home", "'-m','gatekeeper.desktop','switches'"]);
  assert.ok(!/execFile|execSync|spawnSync|shell\./.test(JOIN_BLOCK.replace(/shell\.openExternal/g, '')));
  assert.match(JOIN_BLOCK, /createJoinRunner\(\{ spawn: joinProgram\.spawn, python: joinProgram\.program, repo: REPO/);
  assert.ok(!fs.readFileSync(path.join(DESKTOP, 'joinrun.js'), 'utf8').includes("'gatekeeper.desktop'"));
});

test('main: the repo lookup checks its arguments, signs-in first, and passes only --project DIR or --repo ADDRESS', () => {
  const look = JOIN_BLOCK.slice(JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-look'"), JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-found'"));
  assert.match(look, /!fromBundledPage\(e\) \|\| !lib\.joinCheck\.folder\([^)]*\) \|\| !lib\.joinCheck\.repo\(/);
  assert.match(look, /\['--repo', lib\.repoAddress\(repo\)\]/);
  assert.match(look, /\['--project', project\]/);
  assert.ok(look.indexOf('signedInIdentity()') < look.indexOf('lookForInvites'));
});

test('main: show() leaves an unfinished join’s page in place; only the join page’s own buttons move on', () => {
  const doShow = MAIN.slice(MAIN.indexOf('async function doShow()'), MAIN.indexOf('async function selfTest()'));
  assert.ok(doShow.indexOf("lib.resumeDecision(joinState) !== 'none'") < doShow.indexOf('store.identity()'));   // before the sign-in and the home choice
  assert.match(doShow, /return showJoin\(\)/);
  assert.match(JOIN_BLOCK, /if \(win\.webContents\.getURL\(\)\.endsWith\('\/pages\/join\.html'\)\) return;/);
  // the buttons that end or advance a join
  assert.match(JOIN_BLOCK, /joinReadyStep\(s, joinState\) === 'finish'\) \{ joinState = lib\.endedJoinState\(joinState, true\); saveJoin\(\); show\(\)/);
});

test('main: a found invite joins with the folder it was looked for through, else none; a refused one is kept by file name; Way 2 waits only after "It matches"', () => {
  const found = JOIN_BLOCK.slice(JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-found'"), JOIN_BLOCK.indexOf("ipcMain.handle('relate:join-state'"));
  assert.match(found, /const project = lastInvite\.folder && isFolder\(lastInvite\.folder\) \? lastInvite\.folder : null;/);
  assert.match(found, /lib\.newJoinState\(2, \{[^}]*project,/);
  assert.ok(!/project: joinState/.test(found));
  assert.match(JOIN_BLOCK, /lookForInvites\(who, \['--project', project\], project\)/);
  assert.match(JOIN_BLOCK, /lastInvite = invite \? \{ \.\.\.invite, folder \} : null/);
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
  assert.deepEqual(names.sort(), ['joinAnswers', 'joinBack', 'joinChooseFolder', 'joinFound', 'joinInvites', 'joinLine', 'joinLook', 'joinMatch', 'joinNoMatch', 'joinOpen', 'joinSignIn', 'joinState', 'joinSwitches', 'joinTestLine', 'joinWaitAgain']);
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

// ---- the kept GitHub permission (switch github_keep) ----------------------------------------------------
const NAME_PY = fs.readFileSync(path.join(DESKTOP, '..', 'src', 'gatekeeper', 'name.py'), 'utf8');
const DISPLAY_NAME = /^DISPLAY_NAME = "([^"]+)"/m.exec(NAME_PY)[1];
const PAGE = (n) => fs.readFileSync(path.join(DESKTOP, 'pages', n), 'utf8');

test('main.js: the Keychain program is chosen by securityProgram, and a self-test or the plain test store never gets the real one', () => {
  assert.match(MAIN, /keep\.switchOn\('github_keep', \{ env: process\.env, file: keep\.switchesFile\(REPO, process\.env, app\.isPackaged\) \}\)/);
  assert.match(MAIN, /keep\.securityProgram\(process\.env, app\.isPackaged, Boolean\(TEST_STORE \|\| process\.env\.RELATE_DESKTOP_SELFTEST\)\)/);
  assert.match(MAIN, /const kept = KEEP_ON && KEEP_PROGRAM\s*\? \(WIN \? keepwin\.createKeptPermission\(\{ program: KEEP_PROGRAM, repo: REPO, env: KEEP_ENV \}\)\s*: keep\.createKeptPermission\(\{ service: keep\.serviceName\(PRODUCT\), program: KEEP_PROGRAM, env: KEEP_ENV \}\)\)\s*: null/);
  // the stand-in's variables reach the program only when it is not the real one; nothing else is passed
  assert.match(MAIN, /if \(KEEP_PROGRAM && KEEP_PROGRAM !== KEEP_REAL\)/);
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
  assert.match(MAIN, /onSignedIn: async \(id\) => \{ identity = id; setSkipped\(false\); if \(kept\) keptHas = true; await show\(\); \}/);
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
  assert.match(out, /identity = null; keptHas = false; setSkipped\(false\); show\(\)/);
  assert.match(out, /return \{ ok: result\.ok === true, message: result\.ok \? '' : String\(result\.message \|\| ''\) \};/);
  assert.match(out, /else keptHas = await kept\.has\(\);/);
  const preload = fs.readFileSync(path.join(DESKTOP, 'preload.js'), 'utf8');
  assert.match(preload, /signOut: \(\) => ipcRenderer\.invoke\('relate:setup-signout'\),/);
  assert.equal([...preload.matchAll(/^    (\w+): \((?:stay)?\) =>/gm)].map((m) => m[1]).join(), 'state,start,openGitHub,continueWithout,recheck,signOut,commands,hasCopy,joinSwitches,joinChooseFolder,joinSignIn,joinInvites,joinState,joinMatch,joinNoMatch,joinOpen,joinWaitAgain,joinBack,updateState,updateRetry,updateBack,joinTestLine,judgeStart,setupState,claudeCheck,startState');   // the join methods are the join_paths switch's; judgeStart is judge_path's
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

test('the switch is on in switches.json, and the build copies keep.js and the pages folder', () => {
  const switches = JSON.parse(fs.readFileSync(path.join(DESKTOP, '..', 'src', 'gatekeeper', 'app', 'switches.json'), 'utf8'));
  assert.equal(switches.github_keep, true);
  const build = fs.readFileSync(path.join(DESKTOP, 'build.js'), 'utf8');
  assert.match(build, /'keep\.js'/);
  assert.match(build, /fs\.cpSync\(path\.join\(HERE, 'pages'\), path\.join\(stage, 'pages'\)/);   // signout.html goes with the folder
});

test('signin.html: the static line claims nothing about the token; keep on shows the keep text, keep off says the token is not saved', () => {
  const html = PAGE('signin.html');
  assert.ok(html.includes('<p id="why" hidden>This happens once on this Mac. The app makes a signing key, adds it to your GitHub account (you can remove it there any time) and keeps it encrypted here.</p>'));
  assert.ok(!/never keeps/i.test(html));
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
    assert.equal(off, 'This happens once on this Mac. The app makes a signing key, adds it to your GitHub account (you can remove it there any time) and keeps it encrypted here. It does not save GitHub\u2019s access token.');
    assert.equal(none, 'OLD');
    assert.ok(on.includes('add a signing key to your GitHub account') && on.includes('cannot read or change your repositories') && on.includes('Keychain') && on.includes('Sign out of GitHub') && on.includes('Settings, then Applications'));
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

// The judge's path (switch judge_path): its own section of main.js, one handler, one program, the person check skipped
// only for a judge's home, and Product opened for it.
const JUDGE_BLOCK = fs.readFileSync(path.join(DESKTOP, 'judgemain.js'), 'utf8');   // moved out of main.js by the app_setup seam
test('main: the judge path runs only `gatekeeper.judgepath make`, answers only the bundled pages, and only with its switch on', () => {
  assert.ok(JUDGE_BLOCK.length > 100);
  const calls = [...JUDGE_BLOCK.matchAll(/\[('-m', 'gatekeeper\.[^\]]*)\]/g)].map((m) => m[1].replace(/\s/g, ''));
  assert.deepEqual(calls, ["'-m','gatekeeper.judgepath','make',folder"]);   // the one program; its optional flags are makeArgs's
  assert.deepEqual([...JUDGE_BLOCK.matchAll(/ipcMain\.(handle|on)\('([^']+)'/g)].map((m) => m[2]), ['relate:judge-start']);
  assert.match(JUDGE_BLOCK, /if \(!fromBundledPage\(e\) \|\| judgeBusy\) return null;/);
  assert.match(JUDGE_BLOCK, /if \(\(await switchesNow\(\)\)\.judge_path !== true\) return null;/);
  assert.match(JUDGE_BLOCK, /else if \(selfTestPath\) return \{ cancelled: true \};/);   // a self-test never opens the picker
  assert.match(JUDGE_BLOCK, /!app\.isPackaged \? process\.env\.RELATE_DESKTOP_TEST_JUDGE_FOLDER : null/);
  assert.match(JUDGE_BLOCK, /if \(!lib\.judgeFolderOk\(folder\)\) return lib\.judgeVerdict\(null\);/);
  assert.match(JUDGE_BLOCK, /if \(verdict\.ok\) \{ writeJson\(CHOICE_FILE, \{ copy_dir: verdict\.copy_dir \}\); show\(\); \}/);
  assert.ok(!/execFile|execSync|spawn/.test(JUDGE_BLOCK));
  const doShow = MAIN.slice(MAIN.indexOf('async function doShow()'), MAIN.indexOf('async function selfTest()'));
  assert.match(doShow, /if \(lib\.needsPersonCheck\(home, identity, skipped\)\)/);
  assert.match(doShow, /const hash = wanted && wanted\.copy === home\.copy_dir \? wanted\.hash : null;/);   // showTeamHome's page, for that copy only
  assert.match(doShow, /await win\.loadURL\(lib\.homeUrl\(s\.port, home, hash\)\);/);
  assert.match(doShow, /if \(lib\.judgeServerServes\(server, home, win\.webContents\.getURL\(\), .*\)\) return;\n  try \{\n    const s = await startServer\(home\);/);
});

test('lib: a judge copy already on screen is not started again by a second show', () => {
  const server = { copy: '/h/judge-x/copy', port: 8802 };
  const judge = { kind: 'judge', copy_dir: '/h/judge-x/copy' };
  assert.equal(lib.judgeServerServes(server, judge, 'http://localhost:8802/#/product', true), true);
  assert.equal(lib.judgeServerServes(server, judge, 'http://localhost:8802/#/product', false), false);   // the server is gone
  assert.equal(lib.judgeServerServes(server, judge, 'file:///x/pages/none.html', true), false);         // the window is elsewhere
  assert.equal(lib.judgeServerServes(server, { kind: 'start', copy_dir: '/h/judge-x/copy' }, 'http://localhost:8802/', true), false);   // only a judge's home
  assert.equal(lib.judgeServerServes(server, { ...judge, copy_dir: '/h/other/copy' }, 'http://localhost:8802/', true), false);
  assert.equal(lib.judgeServerServes(null, judge, 'http://localhost:8802/', true), false);
});

test('lib: the judge path’s pure parts', () => {
  assert.equal(lib.judgeFolderDefault('/Users/emma', 'All-Nighter'), path.join('/Users/emma', 'All-Nighter Clipboard'));
  assert.equal(lib.judgeFolderOk('/Users/emma/All-Nighter Clipboard'), true);
  for (const bad of ['', 'relative/folder', '/a\nb', '/a\0b', null, 3, '/' + 'x'.repeat(1100)]) assert.equal(lib.judgeFolderOk(bad), false, String(bad));
  assert.equal(lib.needsPersonCheck({ kind: 'judge' }, { login: 'emma' }, false), false);
  assert.equal(lib.needsPersonCheck({ kind: 'start' }, { login: 'emma' }, false), true);
  assert.equal(lib.needsPersonCheck({ kind: 'start' }, { login: 'emma' }, true), false);
  assert.equal(lib.needsPersonCheck({ kind: 'start' }, null, false), false);
  assert.equal(lib.homeUrl(8801, { kind: 'judge' }), 'http://localhost:8801/#/product');
  assert.equal(lib.homeUrl(8801, { kind: 'start' }), 'http://localhost:8801/');
  const ok = lib.judgeVerdict({ ok: true, copy_dir: '/h/judge-x/copy', notes: [{ line: 'L', fix: 'F' }, { line: 1 }], stack: 'x' });
  assert.deepEqual(ok, { ok: true, copy_dir: '/h/judge-x/copy', problems: [], notes: [{ line: 'L', fix: 'F' }] });
  const no = lib.judgeVerdict({ ok: false, problems: [{ line: 'There is already something at /x.', fix: 'Pick a new folder name.' }] });
  assert.deepEqual(no.problems, [{ line: 'There is already something at /x.', fix: 'Pick a new folder name.' }]);
  for (const odd of [null, 'Traceback (most recent call last)', { ok: true }, { ok: false, problems: 'x' }]) {
    const v = lib.judgeVerdict(odd);
    assert.equal(v.ok, false);
    assert.deepEqual(v.problems, [{ line: lib.JUDGE_WORDS.failed, fix: lib.JUDGE_WORDS.failedFix }]);
  }
});

// ---- the integration fixes (row app-onboarding): order of the screens, the page a team copy opens on, what main hands to setup ----
test('main: with app_setup on and no team copy, setup comes before the GitHub sign-in; setup\'s own sign-in step still reaches it', () => {
  const doShow = MAIN.slice(MAIN.indexOf('async function doShow()'), MAIN.indexOf('async function selfTest()'));
  assert.match(doShow, /needsSignIn\(\{ identity, keepOn: Boolean\(kept\), kept: keptHas \}\) && \(signInWanted \|\| !\(await setupComesFirst\(\)\)\)\) return showSignIn\(\);/);
  assert.match(doShow, /\n  signInWanted = false;\n/);   // asked for once: the next show() goes back to the usual order
  const first = MAIN.slice(MAIN.indexOf('async function setupComesFirst()'), MAIN.indexOf('let signInWanted'));
  assert.match(first, /\(await switchesNow\(\)\)\.app_setup !== true\) return false;/);   // switch off: the order is as before
  assert.match(first, /return !lib\.copyAppeared\(JSON\.parse\(await python\(\['-m', 'gatekeeper\.desktop', 'homes'\]\)\)\);/);
  assert.match(first, /\} catch \{ return false; \}/);   // a failed look falls back to the old order
  assert.match(MAIN, /function showSignInFromSetup\(\) \{ setSkipped\(false\); signInWanted = true; return show\(\); \}/);
});

test('main: showTeamHome takes the page to open on; only the two known ones, and only for that copy, once', () => {
  assert.match(MAIN, /showTeamHome: \(copyDir, hash\) => \{ writeJson\(CHOICE_FILE, \{ copy_dir: copyDir \}\); homeWanted = \{ copy: copyDir, hash: lib\.homeHash\(hash\) \}; return show\(\); \},/);
  assert.match(MAIN, /showSignIn: showSignInFromSetup,/);
  const doShow = MAIN.slice(MAIN.indexOf('async function doShow()'), MAIN.indexOf('async function selfTest()'));
  assert.match(doShow, /const wanted = homeWanted;[^\n]*\n  homeWanted = null;\n  const hash = wanted && wanted\.copy === home\.copy_dir \? wanted\.hash : null;/);
  assert.match(MAIN, /githubClientId: selfTestPath && app\.isPackaged \? '' : oauth, githubAddresses: GH, fetch,/);   // what startrun needs for the team-repo box
});

test('main: the join page learns the owner\'s person name from the found invite or the parsed line', () => {
  assert.match(MAIN, /person: joinState\.person, owner: joinState\.owner, project: joinState\.project,/);
  assert.match(MAIN, /person: verdict\.person, owner: verdict\.owner, project:/);
  assert.match(MAIN, /person: lastInvite\.person, owner: typeof lastInvite\.owner === 'string' \? lastInvite\.owner : null, project, copy:/);
});

test('setupmain.js: the header lists every ctx field main hands to setup', () => {
  const head = fs.readFileSync(path.join(DESKTOP, 'setupmain.js'), 'utf8').split('function register')[0];
  const reg = MAIN.slice(MAIN.indexOf("require('./setupmain.js').register({"));
  const wanted = ['ipcMain', 'dialog', 'app', 'clipboard', 'BrowserWindow', 'getWin', 'fromBundledPage', 'fromTeamPage', 'switchesNow', 'python', 'pythonPath', 'repoRoot', 'dataDir',
    'product', 'DISPLAY', 'CHOICE_FILE', 'selfTestPath', 'readJson', 'writeJson', 'show', 'showSetup', 'showTeamHome', 'showSignIn', 'githubClientId', 'githubAddresses', 'fetch', 'getIdentity'];
  for (const f of wanted) { assert.ok(reg.includes(f), `main hands ${f}`); assert.ok(head.includes(f), `the header names ${f}`); }
  assert.ok(head.includes('shell'));
});

test('main: the join page is told the switch app_setup (read when the page loads), and the old heading stays with it off', () => {
  assert.match(MAIN, /joinSetupOn = \(await switchesNow\(\)\)\.app_setup === true;/);
  assert.match(MAIN, /release: s\.release, appSetup: joinSetupOn \};/);
});
