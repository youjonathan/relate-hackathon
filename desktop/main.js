'use strict';
const { app, BrowserWindow, Menu, shell, session, screen } = require('electron');
const { spawn, execFile } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const lib = require('./lib.js');

// ---- the command line: refused before anything else -------------------------------------
const refused = lib.refusedArgument(process.argv, process.defaultApp);
if (refused) {
  process.stderr.write(`refused: the argument ${refused} is not allowed here\n`);
  process.exit(2);
}

// build-info.json sits next to the app's code in Resources, outside the asar; the build writes
// {name, version, repo, commit}.
const info = JSON.parse(fs.readFileSync(path.join(process.resourcesPath, 'build-info.json'), 'utf8'));
const PRODUCT = info.name;
const REPO = info.repo;

// ---- the data folder: from os.homedir() (follows HOME), never Electron's default ---------
const DATA = lib.dataDir(os.homedir(), PRODUCT);
fs.mkdirSync(DATA, { recursive: true });
for (const name of ['userData', 'sessionData', 'logs', 'crashDumps', 'cache']) {
  app.setPath(name, path.join(DATA, name === 'userData' ? '' : name));
}
const SERVER_FILE = path.join(DATA, 'server.json');
const CHOICE_FILE = path.join(DATA, 'choice.json');
const LOG_FILE = path.join(DATA, 'pageserver.log');

let win = null;
let server = null;        // {child, pid, port, copy}
let homes = [];
let quitting = false;
let selfTestPath = process.env.RELATE_DESKTOP_SELFTEST || null;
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
  if (await stopPid(pid)) fs.rmSync(SERVER_FILE, { force: true });
}

async function startServer(home) {
  await stopServer();
  const port = await lib.firstFreePort(portIsFree);
  const log = fs.openSync(LOG_FILE, 'a');
  const args = ['-u', '-m', 'gatekeeper.pageserver', home.copy_dir, '--port', String(port)];
  if (home.person) args.push('--person', home.person);
  if (home.project) args.push('--project', home.project);
  const child = spawn(path.join(REPO, '.venv', 'bin', 'python'), args, { cwd: REPO, stdio: ['ignore', log, log],
    env: { ...process.env, PYTHONPATH: path.join(REPO, 'src'), DO_NOT_TRACK: '1' } });
  fs.closeSync(log);
  server = { child, pid: child.pid, port, copy: home.copy_dir };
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
  if (!selfTestPath) win.once('ready-to-show', () => win && win.show());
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

async function show() {
  if (!win) return;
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
  try {
    const s = await startServer(choice.home);
    win.setTitle(lib.windowTitle(PRODUCT, choice.home.project));
    await win.loadURL(`http://localhost:${s.port}/`);
  } catch (e) { fail(e.message); }
}

async function selfTest() {
  await sleep(2000);
  const image = await win.webContents.capturePage();
  fs.writeFileSync(selfTestPath, image.toPNG());
  const [cw, ch] = win.getContentSize();
  process.stderr.write(`selftest first load done ${Date.now() - startedAt} ms after start\nselftest window isVisible() = ${win.isVisible()}, content ${cw}x${ch}, zoom ${win.webContents.getZoomFactor().toFixed(4)}, picture ${image.getSize().width}x${image.getSize().height}\n`);
  process.stdout.write(`selftest port=${server ? server.port : 'none'} pid=${server ? server.pid : 'none'}\n`);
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
        { role: 'close' }] },
      { role: 'editMenu' }, { role: 'viewMenu' }, { role: 'windowMenu' },
    ]));
    makeWindow();
    // a person sees the window at once; the team page replaces this when the page server answers
    if (!selfTestPath) win.loadFile(path.join(__dirname, 'pages', 'starting.html'));
    if (selfTestPath) win.webContents.once('did-finish-load', () => selfTest().catch((e) => { process.stderr.write(String(e) + '\n'); app.quit(); }));
    await show();
  });
}
