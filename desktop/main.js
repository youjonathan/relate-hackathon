'use strict';
// A hidden run (a self-test, or an unpackaged dev run) never shows Electron's error box: an uncaught error goes to
// stderr, the page server child is stopped and the process exits. These come before every require, so an error
// in loading the app's own files is caught too. A person's packaged run keeps Electron's normal behaviour.
const live = { pid: null };   // the page server child's pid, set by startServer
if (process.env.RELATE_DESKTOP_SELFTEST || process.defaultApp) {
  const crash = (e) => {
    try { process.stderr.write(`error: ${(e && e.stack) || e}\n`); } catch { /* nothing to say it to */ }
    if (live.pid) { try { process.kill(live.pid, 'SIGTERM'); } catch { /* already gone */ } }
    process.exit(3);
  };
  process.on('uncaughtException', crash);
  process.on('unhandledRejection', crash);
}
const { app, BrowserWindow, Menu, shell, session, screen, ipcMain, safeStorage } = require('electron');
const { spawn, execFile } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const lib = require('./lib.js');
const github = require('./github.js');
const { createKeyStore } = require('./keystore.js');
const confirm = require('./confirm.js');
const { createSignIn } = require('./signin.js');
const keep = require('./keep.js');

// ---- the command line: refused before anything else -------------------------------------
const refused = lib.refusedArgument(process.argv, process.defaultApp);
if (refused) {
  process.stderr.write(`refused: the argument ${refused} is not allowed here\n`);
  process.exit(2);
}

// build-info.json sits next to the app's code in Resources, outside the asar; the build writes
// {name, version, repo, commit}.
// An unpackaged dev run (electron <app path>) has no build-info.json: it takes the name from name.py and the repo it sits in.
const info = app.isPackaged
  ? JSON.parse(fs.readFileSync(path.join(process.resourcesPath, 'build-info.json'), 'utf8'))
  : { name: lib.productNameFrom(fs.readFileSync(path.join(__dirname, '..', 'src', 'gatekeeper', 'name.py'), 'utf8')),
      version: require('./package.json').version, repo: path.resolve(__dirname, '..') };
const PRODUCT = info.name;
const REPO = info.repo;

// ---- the data folder: from os.homedir() (follows HOME), never Electron's default ---------
const DATA = lib.dataDir(os.homedir(), PRODUCT);
fs.mkdirSync(DATA, { recursive: true });
for (const name of ['userData', 'sessionData', 'logs', 'crashDumps', 'cache']) {
  app.setPath(name, path.join(DATA, name === 'userData' ? '' : name));
}
// ---- GitHub: the two addresses and the key store (test overrides work only unpackaged) ---------------
const GH = github.addresses(process.env, app.isPackaged);
const TEST_STORE = github.testStore(process.env, app.isPackaged);
// the test store never touches the login Keychain: Chromium's own cookie store gets a mock one too
// (a self-test, packaged or not, never reaches the real Keychain or safeStorage either)
if (TEST_STORE || process.env.RELATE_DESKTOP_SELFTEST) app.commandLine.appendSwitch('use-mock-keychain');
const store = createKeyStore({ dir: DATA, safeStorage: TEST_STORE || process.env.RELATE_DESKTOP_SELFTEST ? null : safeStorage, plain: TEST_STORE });
const oauth = (() => {
  let id = '';
  try { id = String(JSON.parse(fs.readFileSync(path.join(__dirname, 'github-oauth.json'), 'utf8')).client_id || ''); } catch { id = ''; }
  if (!app.isPackaged && process.env.RELATE_GITHUB_CLIENT_ID) id = process.env.RELATE_GITHUB_CLIENT_ID;
  return /^[A-Za-z0-9._-]{1,100}$/.test(id) ? id : '';
})();
// ---- the kept GitHub permission (switch github_keep; off: none of this runs) -----------------------------
// The Keychain program is the real one only for a person's run; a self-test or the plain test store gets the stand-in
// (unpackaged RELATE_DESKTOP_TEST_SECURITY) or none at all, and with none the app behaves as with the switch off.
const KEEP_ON = keep.switchOn('github_keep', { env: process.env, file: keep.switchesFile(REPO, process.env, app.isPackaged) });
const KEEP_PROGRAM = keep.securityProgram(process.env, app.isPackaged, Boolean(TEST_STORE || process.env.RELATE_DESKTOP_SELFTEST));
const KEEP_ENV = {};   // the stand-in's own variables, only when the program is the test override
if (KEEP_PROGRAM && KEEP_PROGRAM !== keep.REAL_SECURITY) {
  for (const name of ['RELATE_STANDIN_KEYCHAIN', 'RELATE_STANDIN_KEYCHAIN_LOCKED']) if (process.env[name]) KEEP_ENV[name] = process.env[name];
}
const kept = KEEP_ON && KEEP_PROGRAM ? keep.createKeptPermission({ service: keep.serviceName(PRODUCT), program: KEEP_PROGRAM, env: KEEP_ENV }) : null;
let keptHas = false;   // whether the Keychain item is there (read once at start, then set by a sign-in and a sign-out); never the token
const keptRead = kept ? kept.has().then((v) => { keptHas = v; }) : Promise.resolve();
const SERVER_FILE = path.join(DATA, 'server.json');
const CHOICE_FILE = path.join(DATA, 'choice.json');
const LOG_FILE = path.join(DATA, 'pageserver.log');

let win = null;
let server = null;        // {child, pid, port, copy}
let homes = [];
let quitting = false;
let selfTestPath = process.env.RELATE_DESKTOP_SELFTEST || null;
// The self-test's picture is taken once this bundled page (a file name in pages/) has loaded; without it, after the
// first page, with the GitHub sign-in skipped (the app as it was before sign-in).
// It works only in an unpackaged run: a packaged self-test never signs in, so it never reaches GitHub or safeStorage.
const selfTestUntil = lib.selfTestUntil(process.env, app.isPackaged);
if (selfTestPath && app.isPackaged && process.env.RELATE_DESKTOP_SELFTEST_UNTIL) process.stderr.write('selftest: RELATE_DESKTOP_SELFTEST_UNTIL is ignored in a packaged run\n');
// A self-test has an overall time limit (RELATE_DESKTOP_SELFTEST_LIMIT seconds, default 120): then it stops its server and quits.
if (selfTestPath) {
  setTimeout(() => { process.stderr.write('selftest: time limit reached\n'); stopServer().finally(() => process.exit(4)); },
    (Number(process.env.RELATE_DESKTOP_SELFTEST_LIMIT) || 120) * 1000);
}
let identity = store.identity();   // who the app is signed in as, or null
let appPerson = null;              // the team person whose GitHub key is the app's own, once admitted
let skipped = Boolean(selfTestPath && !selfTestUntil); // "continue without GitHub", for this run only
// a packaged self-test never signs in: it gets no client id, so no run ever starts
const signIn = createSignIn({ fetch, base: GH.base, api: GH.api, clientId: selfTestPath && app.isPackaged ? '' : oauth, productName: PRODUCT, store,
  keep: kept, existingIdentity: () => store.identity(),
  onSignedIn: async (id) => { identity = id; if (kept) keptHas = true; await show(); } });
const setup = signIn.state;
// The self-test is hidden: no dock icon, no visible window, nothing takes focus from the person at the screen.
// Info.plist says LSUIElement, so macOS starts the app without a Dock icon; a person's launch turns it on here.
if (selfTestPath) {
  app.setActivationPolicy('accessory');
  if (app.dock) app.dock.hide();
} else {
  app.setActivationPolicy('regular');
}
const startedAt = Date.now();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const readJson = (file) => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; } };
const writeJson = (file, data) => { fs.writeFileSync(file + '.tmp', JSON.stringify(data) + '\n'); fs.renameSync(file + '.tmp', file); };

function python(args) {
  return new Promise((resolve, reject) => {
    execFile(path.join(REPO, '.venv', 'bin', 'python'), args, { cwd: REPO, timeout: 60000,
      env: { ...process.env, PYTHONPATH: path.join(REPO, 'src'), DO_NOT_TRACK: '1' } },
    (err, stdout, stderr) => (err ? reject(new Error(stderr || err.message)) : resolve(stdout)));
  });
}

function commandOf(pid) {
  try {
    const out = require('node:child_process').execFileSync('ps', ['-p', String(pid), '-o', 'command='], { encoding: 'utf8' }).trim();
    return out || null;
  } catch { return null; }
}

function alive(pid) {
  try { process.kill(pid, 0); } catch (e) { return e.code === 'EPERM'; }
  return commandOf(pid) !== null;
}

async function stopPid(pid) {
  try { process.kill(pid, 'SIGTERM'); } catch { return true; }
  for (let i = 0; i < 50; i++) {
    if (!alive(pid)) return true;
    await sleep(100);
  }
  return !alive(pid);
}

async function stopLeftover() {
  const pid = lib.leftoverPid(readJson(SERVER_FILE), commandOf);
  if (pid) await stopPid(pid);
  fs.rmSync(SERVER_FILE, { force: true });
}

function portIsFree(port) {
  return new Promise((resolve) => {
    const s = net.createServer();
    s.once('error', () => resolve(false));
    s.listen(port, '127.0.0.1', () => s.close(() => resolve(true)));
  });
}

function answers(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port, path: '/api/copies', headers: { host: `localhost:${port}` }, timeout: 3000 },
      (res) => { res.resume(); resolve(res.statusCode === 200); });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
  });
}

async function stopServer() {
  if (!server) return;
  const { pid } = server;
  server = null;
  if (await stopPid(pid)) { fs.rmSync(SERVER_FILE, { force: true }); live.pid = null; }
}

async function startServer(home) {
  await stopServer();
  const port = await lib.firstFreePort(portIsFree);
  const log = fs.openSync(LOG_FILE, 'a');
  const args = ['-u', '-m', 'gatekeeper.pageserver', home.copy_dir, '--port', String(port), '--claude-code'];
  if (home.person) args.push('--person', home.person);
  if (home.project) args.push('--project', home.project);
  const child = spawn(path.join(REPO, '.venv', 'bin', 'python'), args, { cwd: REPO, stdio: ['ignore', log, log],
    env: { ...process.env, PYTHONPATH: path.join(REPO, 'src'), DO_NOT_TRACK: '1' } });
  fs.closeSync(log);
  server = { child, pid: child.pid, port, copy: home.copy_dir };
  live.pid = child.pid;
  writeJson(SERVER_FILE, { pid: child.pid, port, copy: home.copy_dir });
  let exited = false;
  child.on('exit', () => { exited = true; });
  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    if (exited) throw new Error(`the page server stopped at start (log: ${LOG_FILE})`);
    if (await answers(port)) return server;
    await sleep(250);
  }
  throw new Error(`the page server did not answer in time (log: ${LOG_FILE})`);
}

// ---- the window --------------------------------------------------------------------------
// The whole 1440 x 900 page is always visible: the zoom follows the content area.
function applyZoom() {
  if (!win) return;
  const onPage = server && win.webContents.getURL().startsWith(`http://localhost:${server.port}/`);
  if (!onPage) return win.webContents.setZoomFactor(1);
  const [width, height] = win.getContentSize();
  win.webContents.setZoomFactor(lib.zoomFor(width, height));
}

function makeWindow() {
  let size = lib.contentSizeFor(screen.getPrimaryDisplay().workArea);
  const forced = /^(\d+)x(\d+)$/.exec(process.env.RELATE_DESKTOP_SELFTEST_SIZE || '');
  if (selfTestPath && forced) size = { width: Number(forced[1]), height: Number(forced[2]) };
  win = new BrowserWindow({
    width: size.width, height: size.height, useContentSize: true, minWidth: lib.MIN_WIDTH, minHeight: lib.MIN_HEIGHT,
    title: PRODUCT, show: false,
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, offscreen: Boolean(selfTestPath),
      preload: path.join(__dirname, 'preload.js'), additionalArguments: [`--relate-desktop-version=${info.version}`] },
  });
  if (!selfTestPath) win.once('ready-to-show', () => { if (!win) return; win.show(); app.focus({ steal: true }); });
  win.on('resize', applyZoom);
  win.webContents.on('did-finish-load', applyZoom);
  win.on('page-title-updated', (e) => e.preventDefault());
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (lib.classifyNavigation(url, null) === 'external') shell.openExternal(url);
    return { action: 'deny' };
  });
  const guard = (e, url) => {
    const port = server ? server.port : null;
    const verdict = lib.classifyNavigation(url, port);
    if (verdict === 'allow') return;
    e.preventDefault();
    if (verdict === 'external') shell.openExternal(url);
  };
  win.webContents.on('will-navigate', guard);
  win.webContents.on('will-redirect', guard);
  win.webContents.on('did-navigate-in-page', (_e, url) => {
    const i = lib.pickFromUrl(url, homes.length);
    if (i !== null) { writeJson(CHOICE_FILE, { copy_dir: homes[i].copy_dir }); show(); }
  });
  win.on('closed', () => { win = null; });
}

function fail(message) {
  const page = `<meta charset=utf-8><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><body style="font:16px system-ui;margin:3em"><h1>Could not open the page</h1><pre style="white-space:pre-wrap"></pre><p>The log is at ${LOG_FILE.replace(/[<&]/g, '')}</p>`;
  win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(page)).then(() => {
    win.webContents.executeJavaScript(`document.querySelector('pre').textContent = ${JSON.stringify(String(message))}`);
  });
}

// show() calls run one after another, so a "check again" never overlaps the run before it
let showChain = Promise.resolve();
function show() { showChain = showChain.then(doShow, doShow); return showChain; }

// the File menu's sign-out page goes through the same queue, so a doShow already running cannot replace it
function showSignOutQueued() { showChain = showChain.then(showSignOut, showSignOut); return showChain; }

async function doShow() {
  if (!win) return;
  if (!skipped) {
    identity = store.identity();
    await keptRead;
    if (keep.needsSignIn({ identity, keepOn: Boolean(kept), kept: keptHas })) return showSignIn();
  }
  try {
    const t0 = Date.now();
    homes = JSON.parse(await python(['-m', 'gatekeeper.desktop', 'homes']));
    if (selfTestPath) process.stderr.write(`selftest timing: homes took ${Date.now() - t0} ms, ${Date.now() - startedAt} ms after start\n`);
  } catch (e) { return fail(e.message); }
  const choice = lib.chooseHome(homes, (readJson(CHOICE_FILE) || {}).copy_dir);
  if (choice.kind === 'none') {
    await stopServer();
    win.setTitle(PRODUCT);
    return win.loadFile(path.join(__dirname, 'pages', 'none.html'));
  }
  if (choice.kind === 'pick') {
    await stopServer();
    win.setTitle(PRODUCT);
    return win.loadFile(path.join(__dirname, 'pages', 'pick.html'), { query: { homes: JSON.stringify(homes) } });
  }
  let home = choice.home;
  appPerson = null;
  if (identity && !skipped) {
    try {
      appPerson = lib.ownPerson(JSON.parse(await python(['-m', 'gatekeeper.desktop', 'people', home.copy_dir])), identity.public_key);
    } catch (e) { return fail(e.message); }
    if (!appPerson) {
      await stopServer();
      win.setTitle(PRODUCT);
      return win.loadFile(path.join(__dirname, 'pages', 'notadmitted.html'));
    }
    home = { ...home, person: appPerson };
  }
  try {
    const s = await startServer(home);
    win.setTitle(lib.windowTitle(PRODUCT, home.project));
    await win.loadURL(`http://localhost:${s.port}/`);
  } catch (e) { fail(e.message); }
}

async function selfTest() {
  await sleep(selfTestUntil ? 1500 : 2000);
  const image = await win.webContents.capturePage();
  fs.writeFileSync(selfTestPath, image.toPNG());
  const [cw, ch] = win.getContentSize();
  process.stderr.write(`selftest first load done ${Date.now() - startedAt} ms after start\nselftest window isVisible() = ${win.isVisible()}, content ${cw}x${ch}, zoom ${win.webContents.getZoomFactor().toFixed(4)}, picture ${image.getSize().width}x${image.getSize().height}\n`);
  process.stdout.write(`selftest port=${server ? server.port : 'none'} pid=${server ? server.pid : 'none'}\n`);
  app.quit();
}

// ---- GitHub sign-in (once per Mac) ---------------------------------------------------------------------
async function showSignIn() {
  await stopServer();
  appPerson = null;
  // choosing another copy (or any new show) during sign-in: the running one stops polling and a fresh one starts
  signIn.reset(!oauth ? 'unconfigured' : !store.available() ? 'noencrypt' : 'idle');
  win.setTitle(PRODUCT);
  return win.loadFile(path.join(__dirname, 'pages', 'signin.html'));
}

async function showSignOut() {
  if (!win) return;
  await stopServer();
  win.setTitle(PRODUCT);
  return win.loadFile(path.join(__dirname, 'pages', 'signout.html'));
}

// ---- what the pages may ask of main --------------------------------------------------------------------
const PAGES_URL = pathToFileURL(path.join(__dirname, 'pages')).href + '/';
// the sign-in and not-admitted pages (never the Confirm window) in the main window
const fromBundledPage = (e) => Boolean(win && e.sender === win.webContents && e.senderFrame && e.senderFrame.url.startsWith(PAGES_URL));
const fromTeamPage = (e) => Boolean(server && e.senderFrame && e.senderFrame.url.startsWith(`http://localhost:${server.port}/`));

ipcMain.on('relate:state', (e) => {
  const ok = (fromTeamPage(e) || fromBundledPage(e)) && identity;
  e.returnValue = ok ? { signedIn: Boolean(appPerson), login: identity.login, fingerprint: identity.fingerprint } : { signedIn: false };
});
ipcMain.handle('relate:setup-state', (e) => {
  if (!fromBundledPage(e)) return null;
  return { phase: setup.phase, code: setup.code, notice: setup.notice, message: setup.message,
    identity: identity ? { login: identity.login, fingerprint: identity.fingerprint } : null, keep: Boolean(kept) };
});
ipcMain.handle('relate:setup-start', (e) => { if (fromBundledPage(e)) signIn.start(); });
ipcMain.handle('relate:setup-open', (e) => {
  if (!fromBundledPage(e) || setup.phase !== 'code' || setup.verification !== `${GH.base}/login/device`) return;
  if (selfTestPath) process.stderr.write(`selftest: would open ${setup.verification}\n`);
  else shell.openExternal(setup.verification);
});
ipcMain.handle('relate:setup-skip', (e) => { if (!fromBundledPage(e)) return; signIn.cancel(); skipped = true; show(); });
ipcMain.handle('relate:setup-recheck', (e) => { if (fromBundledPage(e)) show(); });
// Sign out of GitHub (only with a kept permission): the page gets {ok, message} and nothing else.
ipcMain.handle('relate:setup-signout', async (e) => {
  if (!fromBundledPage(e) || !kept) return null;
  const result = await signIn.signOut();
  if (result.ok) { identity = null; keptHas = false; skipped = false; show(); }
  else keptHas = await kept.has();   // signOut removes the Keychain item first: memory must match it
  return { ok: result.ok === true, message: result.ok ? '' : String(result.message || '') };
});
// The no-copy page asks every few seconds whether `start` or `join` has made a copy yet (it then moves on by itself).
ipcMain.handle('relate:setup-commands', (e) => (fromBundledPage(e) ? lib.noCopyCommands(identity && !skipped ? identity.login : null) : null));
ipcMain.handle('relate:setup-has-copy', async (e) => {
  if (!fromBundledPage(e)) return false;
  try { return lib.copyAppeared(JSON.parse(await python(['-m', 'gatekeeper.desktop', 'homes']))); } catch { return false; }
});

// ---- the Confirm window: app-owned, a modal child of the main window, a bundled page (never the page server) -----------
let confirmWin = null;
let confirmView = null;
let confirmFinish = null;
let confirmShownAt = null;   // when the Confirm window was really shown and focused (Date.now()), or null
const fromConfirmWindow = (e) => Boolean(confirmWin && e.sender === confirmWin.webContents && e.senderFrame
  && e.senderFrame.url.startsWith(PAGES_URL + 'confirm.html'));
ipcMain.handle('relate:confirm-view', (e) => (fromConfirmWindow(e) ? { ...confirmView, shown: confirmShownAt !== null } : null));
ipcMain.handle('relate:confirm-answer', (e, confirmed) => {
  if (!fromConfirmWindow(e)) return;
  confirmFinish(confirmed === true ? 1 : 0, Date.now());
  confirmWin.close();
});

// Resolves 1 (Confirm) or 0 (Cancel; Escape and closing the window mean Cancel too).
function showConfirmWindow(view) {
  return new Promise((resolve) => {
    let done = false;
    // resolves the answer with the times the window was shown and focused and answered, so the one-second wait counts from the first
    const finish = (answer, at = Date.now()) => { if (done) return; done = true; resolve({ answer, shownAt: confirmShownAt === null ? Infinity : confirmShownAt, answeredAt: at }); };
    const w = new BrowserWindow({ parent: win, modal: true, show: false, width: 780, height: 640, useContentSize: true, minWidth: 520, minHeight: 360,
      minimizable: false, maximizable: false, title: `${PRODUCT} \u2014 Confirm`,
      webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, offscreen: Boolean(selfTestPath), preload: path.join(__dirname, 'preload-confirm.js') } });
    confirmWin = w; confirmView = view; confirmFinish = finish; confirmShownAt = null;
    // the clocks start when the window is actually shown and focused (a hidden self-test window never is: it starts at load)
    const markShown = (force) => {
      if (confirmShownAt !== null || confirmWin !== w || (!force && !(w.isVisible() && w.isFocused()))) return;
      confirmShownAt = Date.now();
      w.webContents.send('relate:confirm-shown');
    };
    w.on('show', () => markShown(false));
    w.on('focus', () => markShown(false));
    if (selfTestPath) w.webContents.once('did-finish-load', () => markShown(true));
    const noGo = (e) => e.preventDefault();       // it cannot be navigated anywhere
    w.webContents.on('will-navigate', noGo);
    w.webContents.on('will-redirect', noGo);
    w.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    w.webContents.on('before-input-event', (e, input) => { if (input.type === 'keyDown' && input.key === 'Escape') { e.preventDefault(); finish(0); w.close(); } });
    w.on('closed', () => { if (confirmWin === w) { confirmWin = null; confirmView = null; confirmFinish = null; confirmShownAt = null; } finish(0); });
    if (!selfTestPath) w.once('ready-to-show', () => { w.show(); w.focus(); });
    w.loadFile(path.join(__dirname, 'pages', 'confirm.html'));
  });
}

// One confirmer for the app: the shared 5-second guard after a Cancel, one confirmation at a time.
const confirmer = confirm.createConfirmer({
  state: () => ({ request: confirm.makePageClient(server.port), identity, person: appPerson }),
  showConfirm: showConfirmWindow,
  sign: (text) => store.signStatement(text) });
ipcMain.handle('relate:confirm', async (e, draftId, shownText) => {
  if (!fromTeamPage(e)) return { ok: false, reason: 'Not signed: the request did not come from the team\u2019s page.' };
  return confirmer.run(draftId, shownText);
});

// The hidden Confirm-window self-test (unpackaged only): RELATE_DESKTOP_SELFTEST_CONFIRM_PORT is a stand-in page server
// (desktop/test/standin/pageserver.js) and RELATE_DESKTOP_SELFTEST_CONFIRM_STATEMENT the statement file it serves. It runs the
// confirmer's whole path against it with a fixed identity (jonathan-gh, aaaa bbbb cccc dddd), opens the hidden offscreen
// Confirm window, takes a picture of it at the top (RELATE_DESKTOP_SELFTEST, as .png) and at the end (-end.png), reads
// whether Confirm is enabled at each point, and answers Cancel by clicking the page's Cancel button.
async function selfTestConfirm() {
  const port = Number(process.env.RELATE_DESKTOP_SELFTEST_CONFIRM_PORT);
  const shownText = fs.readFileSync(process.env.RELATE_DESKTOP_SELFTEST_CONFIRM_STATEMENT, 'utf8').trim();
  const say = (m) => process.stdout.write(`confirm selftest: ${m}\n`);
  const ask = (code) => confirmWin.webContents.executeJavaScript(code);
  const shot = async (file) => { fs.writeFileSync(file, (await confirmWin.webContents.capturePage()).toPNG()); };
  const end = selfTestPath.replace(/\.png$/, '') + '-end.png';
  const c = confirm.createConfirmer({
    state: () => ({ request: confirm.makePageClient(port), identity: { login: 'jonathan-gh', fingerprint: 'aaaa bbbb cccc dddd' }, person: 'jonathan' }),
    sign: () => { throw new Error('the self-test never signs'); },
    showConfirm: async (view) => {
      const answered = showConfirmWindow(view);
      await sleep(2500);
      say(`window isVisible() = ${confirmWin.isVisible()}, ${view.lines.length} lines, ${view.detail.length} characters of exact text`);
      say(`Confirm disabled at the top, after 2.5 s: ${await ask("document.getElementById('confirm').disabled")}`);
      say(`page scrolls: ${await ask("(() => { const s = document.getElementById('scroll'); return s.scrollHeight > s.clientHeight; })()")}`);
      await shot(selfTestPath);
      await ask("(() => { const s = document.getElementById('scroll'); s.scrollTop = s.scrollHeight; })()");
      await sleep(400);
      say(`Confirm disabled at the end: ${await ask("document.getElementById('confirm').disabled")}`);
      await shot(end);
      await ask("document.getElementById('cancel').click()");
      return answered;
    } });
  const answer = await c.run('d1', shownText);
  say(`answer ${JSON.stringify(answer)}`);
  const again = await c.run('d1', shownText);
  say(`a second confirm right after: ${JSON.stringify(again)}`);
  await sleep(500);
  say(`the Confirm window is closed: ${confirmWin === null}`);
  app.quit();
}

// ---- start and quit ----------------------------------------------------------------------
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => { if (win && !selfTestPath) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', (e) => {
    if (quitting) return;
    quitting = true;
    if (win && !win.isDestroyed()) win.hide();
    e.preventDefault();
    stopServer().finally(() => app.quit());
  });
  app.whenReady().then(async () => {
    session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
    await stopLeftover();
    Menu.setApplicationMenu(Menu.buildFromTemplate([
      { role: 'appMenu' },
      { label: 'File', submenu: [
        { label: 'Choose another team copy…', click: () => { fs.rmSync(CHOICE_FILE, { force: true }); show(); } },
        // stand-in words (picks page)
        ...(kept ? [{ label: 'Sign out of GitHub…', click: () => showSignOutQueued() }] : []),
        { role: 'close' }] },
      { role: 'editMenu' }, { role: 'viewMenu' }, { role: 'windowMenu' },
    ]));
    makeWindow();
    if (selfTestPath && !app.isPackaged && process.env.RELATE_DESKTOP_SELFTEST_CONFIRM_PORT) {
      win.loadFile(path.join(__dirname, 'pages', 'starting.html'));
      return selfTestConfirm().catch((e) => { process.stderr.write(`selftest error: ${e && e.stack || e}\n`); app.quit(); });
    }
    // a person sees the window at once; the team page replaces this when the page server answers
    if (!selfTestPath) win.loadFile(path.join(__dirname, 'pages', 'starting.html'));
    if (selfTestPath) {
      const go = () => selfTest().catch((e) => { process.stderr.write(String(e) + '\n'); app.quit(); });
      if (!selfTestUntil) win.webContents.once('did-finish-load', go);
      else {
        const watch = () => { if (win && win.webContents.getURL().endsWith('/pages/' + selfTestUntil)) { win.webContents.off('did-finish-load', watch); go(); } };
        win.webContents.on('did-finish-load', watch);
      }
    }
    await show();
  });
}
