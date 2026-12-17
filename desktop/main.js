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
const { app, BrowserWindow, Menu, shell, session, screen, ipcMain, safeStorage, dialog, clipboard } = require('electron');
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
const { createJoinRunner, permissionJoin } = require('./joinrun.js');
const keep = require('./keep.js');
const keepwin = require('./keepwin.js');
const winproc = require('./winproc.js');
const follow = require('./follow.js');
const { createUpdater } = require('./update.js');

// ---- the command line: refused before anything else -------------------------------------
const refused = lib.refusedArgument(process.argv, process.defaultApp);
if (refused) {
  process.stderr.write(`refused: the argument ${refused} is not allowed here\n`);
  process.exit(2);
}

// build-info.json sits next to the app's code in Resources, outside the asar; the build writes
// {name, displayName, version, repo, commit}: `name` is the code name (data folder, key store), `displayName` what people see.
// An unpackaged dev run (electron <app path>) has no build-info.json: it takes the names from name.py and the repo it sits in.
const namePy = app.isPackaged ? null : fs.readFileSync(path.join(__dirname, '..', 'src', 'gatekeeper', 'name.py'), 'utf8');
const info = app.isPackaged
  ? JSON.parse(fs.readFileSync(path.join(process.resourcesPath, 'build-info.json'), 'utf8'))
  : { name: lib.productNameFrom(namePy), displayName: lib.displayNameFrom(namePy),
      version: require('./package.json').version, repo: path.resolve(__dirname, '..') };
const PRODUCT = info.name;
const DISPLAY = info.displayName;
// Electron's safeStorage keeps its key in the login Keychain in an item named `<app name> Safe Storage`, the app name read
// once after this file has run. The app is shown as DISPLAY, so the name is pinned to the code name here, before the app is
// ready: an already signed-in person's stored sign-in stays readable.
app.setName(PRODUCT);
const REPO = info.repo;

// ---- the data folder: from os.homedir() (follows HOME), never Electron's default ---------
const WIN = process.platform === 'win32';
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
// On Windows the permission is kept by the kit's Python and its key-store command line (keepwin.js), with RELATE_SECRETSTORE as the test stand-in's variable.
const KEEP_REAL = WIN ? lib.kitPython(REPO) : keep.REAL_SECURITY;
const KEEP_PROGRAM = WIN
  ? keepwin.storeProgram({ env: process.env, isPackaged: app.isPackaged, testRun: Boolean(TEST_STORE || process.env.RELATE_DESKTOP_SELFTEST), kitPython: KEEP_REAL })
  : keep.securityProgram(process.env, app.isPackaged, Boolean(TEST_STORE || process.env.RELATE_DESKTOP_SELFTEST));
const KEEP_ENV = {};   // the stand-in's own variables, only when the program is the test override
if (KEEP_PROGRAM && KEEP_PROGRAM !== KEEP_REAL) {
  for (const name of WIN ? [keepwin.SECRETSTORE_VAR, 'RELATE_STANDIN_STORE_DOWN'] : ['RELATE_STANDIN_KEYCHAIN', 'RELATE_STANDIN_KEYCHAIN_LOCKED']) if (process.env[name]) KEEP_ENV[name] = process.env[name];
}
const kept = KEEP_ON && KEEP_PROGRAM
  ? (WIN ? keepwin.createKeptPermission({ program: KEEP_PROGRAM, repo: REPO, env: KEEP_ENV })
    : keep.createKeptPermission({ service: keep.serviceName(PRODUCT), program: KEEP_PROGRAM, env: KEEP_ENV }))
  : null;
let keptHas = false;   // whether the Keychain item is there (read once at start, then set by a sign-in and a sign-out); never the token
const keptRead = kept ? kept.has().then((v) => { keptHas = v; }) : Promise.resolve();
const SERVER_FILE = path.join(DATA, 'server.json');
const CHOICE_FILE = path.join(DATA, 'choice.json');
const LOG_FILE = path.join(DATA, 'pageserver.log');
const RESUME_FILE = path.join(DATA, follow.RESUME_NAME);   // what an update to the team's release carries over its relaunch (no secret in it)
const JOIN_FILE = path.join(DATA, 'join-state.json');   // a join in progress (no secret in it): desktop/README.md, "Joining in the app"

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
let skipped = Boolean(selfTestPath && !selfTestUntil); // "continue without GitHub": a self-test always, a person's choice until they sign in (SKIP_FILE)
// a packaged self-test never signs in: it gets no client id, so no run ever starts
const signIn = createSignIn({ fetch, base: GH.base, api: GH.api, clientId: selfTestPath && app.isPackaged ? '' : oauth, productName: PRODUCT, store,
  keep: kept, existingIdentity: () => store.identity(),
  onSignedIn: async (id) => { identity = id; setSkipped(false); if (kept) keptHas = true; await show(); } });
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
// "Continue without GitHub" is remembered in the data folder (`{"skipped": true}`, no secret) until a sign-in finishes or the person
// chooses Sign in with GitHub (File menu, or a sign-in button). A self-test never reads or writes it.
const SKIP_FILE = path.join(DATA, 'signin-skip.json');
function setSkipped(on, remember = true) {   // remember false: this run only, nothing written
  skipped = on;
  if (selfTestPath) return;
  try { if (on && remember) writeJson(SKIP_FILE, { skipped: true }); else if (!on) fs.rmSync(SKIP_FILE, { force: true }); } catch {}
  if (win) buildMenu();
}
if (!selfTestPath && (readJson(SKIP_FILE) || {}).skipped === true) skipped = true;

function python(args, input, timeout = 60000) {
  return new Promise((resolve, reject) => {
    const child = execFile(lib.kitPython(REPO), args, { cwd: REPO, timeout, ...(WIN ? { windowsHide: true } : {}),
      env: { ...process.env, PYTHONPATH: path.join(REPO, 'src'), DO_NOT_TRACK: '1' } },
    (err, stdout, stderr) => (err ? reject(new Error(stderr || err.message)) : resolve(stdout)));
    if (input !== undefined) child.stdin.end(input);   // only `parse-line` reads its text from stdin
  });
}

function commandOf(pid) {
  if (WIN) return winproc.commandOf(pid);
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
  if (WIN) await winproc.killTree(pid);   // there is no SIGTERM to catch on Windows: the page server and what it started end together
  else try { process.kill(pid, 'SIGTERM'); } catch { return true; }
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
  const child = spawn(lib.kitPython(REPO), args, { cwd: REPO, stdio: ['ignore', log, log], ...(WIN ? { windowsHide: true } : {}),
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
    title: DISPLAY, show: false, ...lib.windowChrome(process.platform),
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, offscreen: Boolean(selfTestPath),
      preload: path.join(__dirname, 'preload.js'), additionalArguments: [`--relate-desktop-version=${info.version}`] },
  });
  // the app's pages are one 1440 x 900 stage scaled to the window (applyZoom): the window keeps that shape, so a resize never
  // leaves a band below the stage (full screen still can, on a screen of another shape)
  if (!selfTestPath) win.setAspectRatio(lib.PAGE_WIDTH / lib.PAGE_HEIGHT);
  if (!selfTestPath) win.once('ready-to-show', () => { if (!win) return; win.show(); app.focus({ steal: true }); });
  win.on('resize', applyZoom);
  win.webContents.on('did-finish-load', applyZoom);
  // no title bar to drag by on the Mac: every page the window shows (the app page and the bundled ones) gets the same top strip
  if (process.platform === 'darwin') win.webContents.on('did-finish-load', () => { if (!win || win.isDestroyed()) return; win.webContents.insertCSS(lib.DRAG_CSS).catch(() => {}); });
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
  if (follower.active() || follower.state().phase === 'failed') return showUpdating();   // an update to the team's release keeps the screen
  if (lib.resumeDecision(joinState) !== 'none') return showJoin();   // an unfinished join keeps the screen: only its own buttons move on
  if (!skipped) {
    identity = store.identity();
    await keptRead;
    // with app_setup on and no team copy yet, setup comes first (its first screen; Start a project asks for the sign-in page)
    if (keep.needsSignIn({ identity, keepOn: Boolean(kept), kept: keptHas }) && (signInWanted || !(await setupComesFirst()))) return showSignIn();
  }
  signInWanted = false;
  try {
    const t0 = Date.now();
    homes = JSON.parse(await python(['-m', 'gatekeeper.desktop', 'homes']));
    if (selfTestPath) process.stderr.write(`selftest timing: homes took ${Date.now() - t0} ms, ${Date.now() - startedAt} ms after start\n`);
  } catch (e) { return fail(e.message); }
  const choice = lib.chooseHome(homes, (readJson(CHOICE_FILE) || {}).copy_dir);
  if (choice.kind === 'none') {
    await stopServer();
    win.setTitle(DISPLAY);
    if ((await switchesNow()).app_setup === true) return showSetup();   // the switch app_setup: setup replaces the no-copy page
    return win.loadFile(path.join(__dirname, 'pages', 'none.html'));
  }
  if (choice.kind === 'pick') {
    await stopServer();
    win.setTitle(DISPLAY);
    return win.loadFile(path.join(__dirname, 'pages', 'pick.html'), { query: { homes: JSON.stringify(homes) } });
  }
  let home = choice.home;
  const wanted = homeWanted;   // showTeamHome's page for this copy (one use)
  homeWanted = null;
  const hash = wanted && wanted.copy === home.copy_dir ? wanted.hash : null;
  appPerson = null;
  if (lib.needsPersonCheck(home, identity, skipped)) {   // a judge's home is a played copy whose person has no slip
    try {
      appPerson = lib.ownPerson(JSON.parse(await python(['-m', 'gatekeeper.desktop', 'people', home.copy_dir])), identity.public_key);
    } catch (e) { return fail(e.message); }
    if (!appPerson) {
      await stopServer();
      win.setTitle(DISPLAY);
      return win.loadFile(path.join(__dirname, 'pages', 'notadmitted.html'));
    }
    home = { ...home, person: appPerson };
  }
  currentHome = typeof home.home === 'string' ? home.home : null;
  if (lib.judgeServerServes(server, home, win.webContents.getURL(), server && server.child.exitCode === null && !server.child.killed)) return;
  try {
    const s = await startServer(home);
    win.setTitle(lib.windowTitle(DISPLAY, home.project));
    growForProject();
    await win.loadURL(lib.homeUrl(s.port, home, hash));
    follower.check();   // once when a team shows; then every 5 minutes
  } catch (e) { fail(e.message); }
}

// A project opens in a larger window (lib.projectSizeFor): it only grows, once per launch, and stays centred; the welcome
// and sign-in pages keep the 1280 x 800 window. A self-test run keeps its own size.
let grewForProject = false;
function growForProject() {
  if (grewForProject || selfTestPath || !win || win.isMaximized() || win.isFullScreen()) return;
  grewForProject = true;
  const want = lib.projectSizeFor(screen.getDisplayMatching(win.getBounds()).workArea);
  const [w, h] = win.getContentSize();
  if (want.width <= w && want.height <= h) return;
  win.setContentSize(want.width, want.height);
  win.center();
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

// Whether setup (switch app_setup) is the first screen: it is on and this Mac has no team copy yet. Setup's sign-in steps ('signin',
// 'signin-now', 'signin-start') then ask for the sign-in page (`showSignInFromSetup`), and the sign-in page hands back to show(), which
// returns to setup's 'choose', or to 'start-folder' when Start a project asked.
async function setupComesFirst() {
  if ((await switchesNow()).app_setup !== true) return false;
  try { return !lib.copyAppeared(JSON.parse(await python(['-m', 'gatekeeper.desktop', 'homes']))); } catch { return false; }
}
let signInWanted = false;   // one of setup's sign-in steps asked for the sign-in page: show it even though setup comes first
let homeWanted = null;      // {copy, hash}: the page showTeamHome asked for on that copy (one of lib.HOME_HASHES), used once by doShow
function showSignInFromSetup() { setSkipped(false); signInWanted = true; return show(); }

// ---- GitHub sign-in (once per Mac) ---------------------------------------------------------------------
async function showSignIn() {
  await stopServer();
  appPerson = null;
  // choosing another copy (or any new show) during sign-in: the running one stops polling and a fresh one starts
  signIn.reset(!oauth ? 'unconfigured' : !store.available() ? 'noencrypt' : 'idle');
  win.setTitle(DISPLAY);
  return win.loadFile(path.join(__dirname, 'pages', 'signin.html'));
}

async function showSignOut() {
  if (!win) return;
  await stopServer();
  win.setTitle(DISPLAY);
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
// opts {remember, stay, forget}: only the sign-in page's presses are remembered (not-admitted's "Open the team page as before" is for this run only);
// stay: the judge's button on the sign-in page runs there; forget: the judge's run failed and the GitHub steps are back.
const fromSignInPage = (e) => fromBundledPage(e) && e.senderFrame.url.startsWith(PAGES_URL + 'signin.html');
ipcMain.handle('relate:setup-skip', (e, opts) => {
  if (!fromBundledPage(e)) return;
  const o = opts && typeof opts === 'object' ? opts : {};
  if (o.forget === true) { if (fromSignInPage(e)) setSkipped(false); return; }
  signIn.cancel(); setSkipped(true, o.remember === true && fromSignInPage(e)); if (o.stay !== true) show();
});
ipcMain.handle('relate:setup-recheck', (e) => { if (fromBundledPage(e)) show(); });
// Sign out of GitHub (only with a kept permission): the page gets {ok, message} and nothing else.
ipcMain.handle('relate:setup-signout', async (e) => {
  if (!fromBundledPage(e) || !kept) return null;
  const result = await signIn.signOut();
  if (result.ok) { identity = null; keptHas = false; setSkipped(false); show(); }
  else keptHas = await kept.has();   // signOut removes the Keychain item first: memory must match it
  return { ok: result.ok === true, message: result.ok ? '' : String(result.message || '') };
});
// The no-copy page asks every few seconds whether `start` or `join` has made a copy yet (it then moves on by itself).
ipcMain.handle('relate:setup-commands', (e) => (fromBundledPage(e) ? lib.noCopyCommands(identity && !skipped ? identity.login : null) : null));
ipcMain.handle('relate:setup-has-copy', async (e) => {
  if (!fromBundledPage(e)) return false;
  try { return lib.copyAppeared(JSON.parse(await python(['-m', 'gatekeeper.desktop', 'homes']))); } catch { return false; }
});

// ---- joining in the app (Way 1: a pasted line; Way 2: an invite found in the shared folder) --------------------------------
// The runner runs `python -m gatekeeper.join` and nothing else; the four other calls below are `gatekeeper.desktop` subcommands
// (switches, parse-line, invites, set-aside). Every relate:join-* handler answers bundled pages only and checks its arguments.
const joinProgram = (() => {
  const python3 = lib.kitPython(REPO);
  const script = lib.testJoinScript(process.env, app.isPackaged);
  if (!process.env.RELATE_DESKTOP_TEST_JOIN) return { program: python3, spawn };
  if (!script) { process.stderr.write('selftest: RELATE_DESKTOP_TEST_JOIN is ignored: it needs an unpackaged run and an absolute path to a .js file\n'); return { program: python3, spawn }; }
  const node = lib.findOnPath('node', process.env.PATH, (f) => { try { return fs.statSync(f).isFile(); } catch { return false; } });
  if (!node) { process.stderr.write('selftest: RELATE_DESKTOP_TEST_JOIN is refused: no node on the PATH\n'); return { program: null, spawn }; }
  return { program: node, spawn: (prog, args, o) => spawn(prog, [script, ...args], o) };
})();
let joinState = lib.normalizeJoinState(readJson(JOIN_FILE));
let joinNotice = null;       // one line shown on the join page after "It does not match"
let lastInvite = null;       // the invite the no-copy page last showed (main's own copy: the page only names its file)
const saveJoin = () => writeJson(JOIN_FILE, joinState);
const runner = createJoinRunner({ spawn: joinProgram.spawn, python: joinProgram.program, repo: REPO, env: process.env, onChange: (s) => {
  if (joinState.way && !joinState.finished && s.home && s.home !== joinState.home) { joinState = { ...joinState, home: s.home }; saveJoin(); }
  if (joinState.way && !joinState.finished) {          // what a rerun wrote stays in join-state.json until the person opens the team page
    const kept = lib.keptWrote(joinState, s.wrote);
    if (kept.length !== joinState.wrote.length) { joinState = { ...joinState, wrote: kept }; saveJoin(); }
  }
  // 'offers': the join page asks them first ("Done" runs the join again with the answers); 'wrote': it tells what the rerun wrote, its button opens the team page
  // the team is on another release: `join` made nothing; the app gets that release, reopens and runs the join again
  if (s.phase === 'release' && s.release && joinState.way && !joinState.finished) startJoinUpdate(s.release);
  if (lib.joinReadyStep(s, joinState) === 'finish') { joinState = lib.endedJoinState(joinState, true); saveJoin(); show(); }
} });
const joinIdle = () => lib.resumeDecision(joinState) === 'none';
// ---- following the team's release (updater: the packaged app's own, or the unpackaged test stand-in; else none) -------------------
const updaterMode = lib.updaterMode(process.env, app.isPackaged);
let currentHome = null;      // the shown team's home folder, for `gatekeeper.desktop release HOME`
function makeUpdater(onLine) {
  if (updaterMode && updaterMode.kind === 'real') return createUpdater({ kitDir: REPO, onLine });
  const node = lib.findOnPath('node', process.env.PATH, (f) => { try { return fs.statSync(f).isFile(); } catch { return false; } });
  return follow.createScriptUpdater({ node, script: updaterMode.script, spawn, onLine });
}
function relaunchApp() {
  if (app.isPackaged && !selfTestPath) app.relaunch();   // an unpackaged or self-test run never relaunches
  else process.stderr.write('update: the app would relaunch here\n');
  app.quit();
}
// The resume file is read only by the instance that holds the single-instance lock: a second instance must leave it, and the join file, alone.
const haveLock = app.requestSingleInstanceLock();
const resumed = haveLock ? follow.takeResume(RESUME_FILE) : null;   // read once, then gone
if (resumed && resumed.kind === 'join') { joinState = resumed.join; saveJoin(); }
const follower = follow.createFollower({
  makeUpdater, relaunch: relaunchApp, saveResume: (data) => follow.saveResume(RESUME_FILE, data), tried: resumed ? [resumed.release] : [],
  readRelease: async () => (updaterMode && server && currentHome ? JSON.parse(await python(['-m', 'gatekeeper.desktop', 'release', currentHome])) : null),
  isBusy: () => !joinIdle() || Boolean(confirmWin),
  onChange: (s) => {
    if (s.phase === 'updating' && win && !onUpdatingPage()) showUpdating();
    else if (s.phase === 'idle' && onUpdatingPage()) show();   // Back, or a stopped wait: the team page returns
    if (win) buildMenu();
  } });
const onUpdatingPage = () => Boolean(win && win.webContents.getURL().endsWith('/pages/updating.html'));
async function showUpdating() {
  if (!win || onUpdatingPage()) return;
  await stopServer();
  win.setTitle(DISPLAY);
  return win.loadFile(path.join(__dirname, 'pages', 'updating.html'));
}
function startJoinUpdate(release) {
  if (!updaterMode || follower.state().phase !== 'idle') return;
  follower.begin(release.team, { kind: 'join', join: joinState });
}
const updateView = () => { const s = follower.state(); return { phase: s.phase, ref: s.ref, lines: s.lines, words: s.words, canBack: follow.canGoBack(s) }; };
ipcMain.handle('relate:update-state', (e) => (fromBundledPage(e) ? updateView() : null));
ipcMain.handle('relate:update-retry', async (e) => { if (fromBundledPage(e)) await follower.retry(); });
ipcMain.handle('relate:update-back', async (e) => {
  if (!fromBundledPage(e)) return;
  follower.cancel();
  await runner.stop();
  if (!joinIdle()) { joinState = lib.endedJoinState(joinState, false); saveJoin(); }
  show();
});
const signedInIdentity = () => (identity && !skipped ? identity : null);
const refuseJoin = (reason) => ({ ok: false, reason: reason || lib.JOIN_WORDS.cannotRun });
async function switchesNow() {
  try { const s = JSON.parse(await python(['-m', 'gatekeeper.desktop', 'switches'])); return s && typeof s === 'object' ? s : {}; } catch { return {}; }
}
async function joinPathsOn() { return (await switchesNow()).join_paths === true; }
// Setup in the app (switch app_setup): `step` is 'choose' (the first screen), 'claude', 'start-folder', or 'join' (which the page hands
// on to the join page); no step opens on the one setupflow.js remembers. setupflow.js (relate:setup-go) moves between the steps, the sign-in and join pages.
async function showSetup(step) {
  if (!win) return;
  await stopServer();
  win.setTitle(DISPLAY);
  return win.loadFile(path.join(__dirname, 'pages', 'setup.html'), step ? { query: { step } } : undefined);
}
function isFolder(p) { try { return fs.statSync(p).isDirectory(); } catch { return false; } }
// Starts the runner for the kept join; a start that cannot happen ends the join.
async function runJoin() {
  if (!joinProgram.program) throw new Error('no program');
  try {
    await runner.stop(); await keptRead;
    const permission = permissionJoin({ env: process.env, isPackaged: app.isPackaged, keepOn: KEEP_ON, program: KEEP_PROGRAM,
      testProgram: Boolean(KEEP_PROGRAM && KEEP_PROGRAM !== KEEP_REAL), has: keptHas, repo: REPO, platform: process.platform });
    await runner.start({ ...lib.joinRunOptions(joinState), appPermission: permission.appPermission, env: permission.env });
  } catch (e) { joinState = lib.endedJoinState(joinState, false); saveJoin(); throw e; }
}
let joinSetupOn = false;   // the switch app_setup, read each time the join page loads; the page's "Waiting for … to confirm" heading is behind it
async function showJoin() {
  if (!win) return;
  if (win.webContents.getURL().endsWith('/pages/join.html')) return;
  if (follower.active()) return showUpdating();
  await stopServer();
  joinSetupOn = (await switchesNow()).app_setup === true;
  win.setTitle(DISPLAY);
  if (runner.state().phase === 'idle') {                // a launch with a join left unfinished: it carries on
    try { await runJoin(); } catch { return doShow(); }
  }
  return win.loadFile(path.join(__dirname, 'pages', 'join.html'));
}
function joinView() {
  const s = runner.state();
  const step = lib.joinReadyStep(s, joinState);
  return { way: joinState.way, confirmed: joinState.confirmed, github: joinState.github, person: joinState.person, owner: joinState.owner, project: joinState.project,
    phase: s.phase, keyId: s.keyId, grouped: s.grouped, shared: s.shared, admitted: s.admitted, lines: s.lines.slice(-5), error: s.error,
    stoppedWaiting: s.stoppedWaiting, offers: step === 'offers' ? s.offers : [], wrote: step === 'wrote' ? lib.keptWrote(joinState, s.wrote) : [], ownFingerprint: identity ? identity.fingerprint : null, notice: joinNotice, release: s.release, appSetup: joinSetupOn };
}

ipcMain.handle('relate:join-switches', async (e) => {
  if (!fromBundledPage(e)) return null;
  const s = await switchesNow();
  return { join_paths: s.join_paths === true, judge_path: s.judge_path === true, app_setup: s.app_setup === true };
});

ipcMain.handle('relate:join-choose-folder', async (e) => {
  if (!fromBundledPage(e) || selfTestPath) return null;      // a self-test never opens the picker
  const r = await dialog.showOpenDialog(win, { properties: ['openDirectory'] });
  return r.canceled || !r.filePaths[0] ? null : r.filePaths[0];
});
ipcMain.handle('relate:join-test-line', (e) => (fromBundledPage(e) && selfTestPath ? lib.selfTestJoinLine(process.env, app.isPackaged) : null));
ipcMain.handle('relate:join-signin', (e) => { if (fromBundledPage(e)) showSignInFromSetup(); });   // the sign-in page itself, also with setup on
ipcMain.handle('relate:join-line', async (e, line, project) => {
  if (!fromBundledPage(e) || !lib.joinCheck.line(line) || !lib.joinCheck.folder(project === undefined ? null : project)) return refuseJoin();
  if (!joinIdle() || !(await joinPathsOn())) return refuseJoin();
  let parsed = null;
  try { parsed = JSON.parse(await python(['-m', 'gatekeeper.desktop', 'parse-line'], line)); } catch { parsed = null; }
  const verdict = lib.joinLineVerdict(parsed, signedInIdentity());
  if (!verdict.ok) return verdict;
  if (project && !isFolder(project)) return refuseJoin(lib.JOIN_WORDS.badFolder);
  joinNotice = null;
  joinState = lib.newJoinState(1, { code: verdict.code, github: verdict.github, person: verdict.person, owner: verdict.owner, project: project || null, copy: verdict.copy }, joinState.refused);
  saveJoin();
  try { await runJoin(); } catch { return refuseJoin(); }
  show();
  return { ok: true };
});
// One look for invites: `target` is [] (the shared folder on this Mac), ['--project', DIR] or ['--repo', ADDRESS]; `folder` is the project folder
// the person looked in (null for the other two). Only the newest look sets `lastInvite`, which keeps that folder for the join.
let inviteLook = 0;
async function lookForInvites(who, target, folder = null) {
  const mine = ++inviteLook;
  const none = { invite: null, shared: null, reason: null };
  let found = null;
  try { found = JSON.parse(await python(['-m', 'gatekeeper.desktop', 'invites', who.login, ...target])); } catch { return none; }
  const invite = lib.pickInvite(found, joinState.refused);
  if (mine === inviteLook) lastInvite = invite ? { ...invite, folder } : null;
  return { invite: invite ? { person: invite.person, owner: typeof invite.owner === 'string' ? invite.owner.slice(0, 200) : null, file: invite.name } : null,
    shared: typeof found.shared === 'string' ? found.shared : null, reason: typeof found.reason === 'string' ? found.reason.slice(0, 400) : null };
}
ipcMain.handle('relate:join-invites', async (e) => {
  const who = signedInIdentity();
  if (!fromBundledPage(e) || !who || !(await joinPathsOn())) return { invite: null, shared: null, reason: null };
  return lookForInvites(who, []);
});
// Way 2 through the team's own repo: the page names a project folder or a repo, never both.
ipcMain.handle('relate:join-look', async (e, project, repo) => {
  if (!fromBundledPage(e) || !lib.joinCheck.folder(project === undefined ? null : project) || !lib.joinCheck.repo(repo === undefined ? null : repo)) return { invite: null, shared: null, reason: lib.JOIN_WORDS.cannotRun };
  const who = signedInIdentity();
  if (!who) return { invite: null, shared: null, reason: lib.JOIN_WORDS.noSignIn };
  if (!(await joinPathsOn())) return { invite: null, shared: null, reason: lib.JOIN_WORDS.cannotRun };
  if (repo) return lookForInvites(who, ['--repo', lib.repoAddress(repo)]);
  if (project && isFolder(project)) return lookForInvites(who, ['--project', project], project);
  return { invite: null, shared: null, reason: project ? lib.JOIN_WORDS.badFolder : lib.JOIN_WORDS.pickWhere };
});
ipcMain.handle('relate:join-found', async (e, file) => {
  const who = signedInIdentity();
  if (!fromBundledPage(e) || !lib.joinCheck.fileName(file) || !joinIdle()) return refuseJoin();
  if (!who) return refuseJoin(lib.JOIN_WORDS.noSignIn);
  if (!lastInvite || lastInvite.name !== file || !(await joinPathsOn())) return refuseJoin(lib.JOIN_WORDS.noInvite);
  joinNotice = null;
  // an invite found through a project folder joins with that folder; one found in the shared folder or a repo address joins with no project
  const project = lastInvite.folder && isFolder(lastInvite.folder) ? lastInvite.folder : null;
  joinState = lib.newJoinState(2, { code: lastInvite.code, github: who.login, person: lastInvite.person, owner: typeof lastInvite.owner === 'string' ? lastInvite.owner : null, project, copy: lastInvite.copy, file: lastInvite.name }, joinState.refused);
  saveJoin();
  try { await runJoin(); } catch { return refuseJoin(); }
  show();
  return { ok: true };
});
ipcMain.handle('relate:join-state', (e) => (fromBundledPage(e) ? joinView() : null));
// "It matches": only after the owner said so. From here the join waits for the owner and installs the owner's slips.
ipcMain.handle('relate:join-match', async (e) => {
  if (!fromBundledPage(e) || joinState.way !== 2 || joinState.confirmed || joinState.finished || runner.state().phase !== 'requested') return refuseJoin();
  joinState = { ...joinState, confirmed: true }; saveJoin();
  try { await runJoin(); } catch { return refuseJoin(); }
  return { ok: true };
});
// "Done" on the offers step: the same join again in wait mode with the answers (added to the ones kept); its `ready` with nothing to ask
// and nothing written opens the team page, and one that wrote something waits for "open" (relate:join-open) so the person reads what was written.
ipcMain.handle('relate:join-answers', async (e, answers) => {
  const a = lib.joinCheck.answers(answers);
  const s = runner.state();
  if (!fromBundledPage(e) || !a || joinState.finished || !lib.offersPending(s.offers, joinState) || s.phase !== 'ready') return refuseJoin();
  joinState = { ...joinState, answers: { ...(joinState.answers || {}), ...a } }; saveJoin();
  try { await runJoin(); } catch { return refuseJoin(); }
  return { ok: true };
});
ipcMain.handle('relate:join-open', (e) => {
  if (!fromBundledPage(e) || lib.joinReadyStep(runner.state(), joinState) !== 'wrote') return refuseJoin();
  joinState = lib.endedJoinState(joinState, true); saveJoin(); show();
  return { ok: true };
});
ipcMain.handle('relate:join-nomatch', async (e) => {
  const home = joinState.home || runner.state().home;
  if (!fromBundledPage(e) || joinState.way !== 2 || joinState.confirmed || joinState.finished || runner.state().phase !== 'requested' || !lib.joinCheck.folder(home) || !home) return refuseJoin();
  let answer = null;
  try { answer = JSON.parse(await python(['-m', 'gatekeeper.desktop', 'set-aside', home])); } catch { answer = null; }
  if (!answer || answer.ok !== true) return refuseJoin(answer && typeof answer.reason === 'string' ? answer.reason.slice(0, 400) : null);
  joinState = lib.setAsideJoinState(joinState); saveJoin();
  joinNotice = lib.JOIN_WORDS.askForLine;
  return { ok: true };
});
ipcMain.handle('relate:join-wait-again', async (e) => {
  const s = runner.state();
  if (!fromBundledPage(e) || joinIdle() || s.phase !== 'failed' || s.stoppedWaiting !== true) return refuseJoin();
  try { await runJoin(); } catch { return refuseJoin(); }
  return { ok: true };
});
ipcMain.handle('relate:join-back', async (e) => {
  if (!fromBundledPage(e)) return;
  await runner.stop();
  if (!joinIdle()) { joinState = lib.endedJoinState(joinState, false); saveJoin(); }
  joinNotice = null;
  show();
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
      minimizable: false, maximizable: false, title: `${DISPLAY} \u2014 Confirm`,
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

// The menu is built again whenever the update state changes: while the team is on another release and the app cannot update by itself
// (a helper is mid-step, or a join or a confirm is open) the File menu carries "Your team is on X: Update".
let setupOn = false;   // the switch app_setup, read when the app starts and again before each menu build
function buildMenu() {
  const behind = follower.state().behind;
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: DISPLAY, submenu: [   // written out: the ready-made appMenu reads the app's name, which is the code name
      { role: 'about', label: `About ${DISPLAY}` }, { type: 'separator' },
      // Windows has no Services or Hide: the same menu without them
      ...(WIN ? [] : [{ role: 'services' }, { type: 'separator' },
        { role: 'hide', label: `Hide ${DISPLAY}` }, { role: 'hideOthers' }, { role: 'unhide' }, { type: 'separator' }]),
      { role: 'quit', label: `Quit ${DISPLAY}` }] },
    { label: 'File', submenu: [
      ...(behind && updaterMode ? [{ label: behind.words, click: () => { follower.press(); } }, { type: 'separator' }] : []),
      { label: 'Choose another team copy…', click: () => { fs.rmSync(CHOICE_FILE, { force: true }); show(); } },
      // stand-in words (picks page)
      ...(setupOn ? [{ label: 'Start a project…', click: () => showSetup('choose') }, { label: 'Join with a code…', click: () => showSetup('join') }] : []),
      ...(kept ? [{ label: 'Sign out of GitHub…', click: () => showSignOutQueued() }] : []),
      // stand-in words (picks page)
      ...(skipped && !selfTestPath ? [{ label: 'Sign in with GitHub…', click: () => showSignInFromSetup() }] : []),
      { role: 'close' }] },
    { role: 'editMenu' }, { role: 'viewMenu' }, { role: 'windowMenu' },
  ]));
}

// ---- setup in the app (switch app_setup, desktop/setupmain.js) and the judge's path (desktop/judgemain.js) --------
require('./setupmain.js').register({
  ipcMain, dialog, app, clipboard, BrowserWindow, shell,
  getWin: () => win, fromBundledPage, fromTeamPage, switchesNow, python,
  pythonPath: path.join(REPO, '.venv', 'bin', 'python'), repoRoot: REPO, dataDir: DATA, product: PRODUCT, DISPLAY, CHOICE_FILE,
  selfTestPath: () => selfTestPath, readJson, writeJson, show, showSetup,
  showTeamHome: (copyDir, hash) => { writeJson(CHOICE_FILE, { copy_dir: copyDir }); homeWanted = { copy: copyDir, hash: lib.homeHash(hash) }; return show(); },
  showSignIn: showSignInFromSetup,
  // making a private team repository (desktop/repocreate.js): the app's own GitHub client id and addresses
  githubClientId: selfTestPath && app.isPackaged ? '' : oauth, githubAddresses: GH, fetch,
  getIdentity: signedInIdentity,
  isSkipped: () => skipped,
});

// ---- start and quit ----------------------------------------------------------------------
if (!haveLock) {
  app.quit();
} else {
  app.on('second-instance', () => { if (win && !selfTestPath) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', (e) => {
    if (quitting) return;
    quitting = true;
    follower.stop();
    if (win && !win.isDestroyed()) win.hide();
    e.preventDefault();
    runner.stop().catch(() => {}).then(stopServer).finally(() => app.quit());   // the join first, then the page server
  });
  app.whenReady().then(async () => {
    session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
    await stopLeftover();
    app.setAboutPanelOptions({ applicationName: DISPLAY });   // the About panel reads the app's name too
    setupOn = (await switchesNow()).app_setup === true;
    buildMenu();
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
    if (updaterMode) follower.start();
    await show();
  });
}
