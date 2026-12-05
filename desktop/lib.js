'use strict';
// The pure parts of the app: no Electron, no files. node --test covers them.
const path = require('node:path');

const FIRST_PORT = 8800;
const LAST_PORT = 8999;
const NEVER_PORT = 8770; // the live copy's page server
const PAGE_WIDTH = 1440; // the page (src/gatekeeper/app/look.css) is fixed at 1440 x 900, 16:10
const PAGE_HEIGHT = 900;
const MIN_WIDTH = 720;
const MIN_HEIGHT = 450;
const TITLE_BAR = 32; // room kept for the window's title bar when sizing from a screen's work area

// The first port from 8800 up that `isFree` (async, port -> boolean) accepts; never 8770.
async function firstFreePort(isFree, first = FIRST_PORT, last = LAST_PORT) {
  for (let port = first; port <= last; port++) {
    if (port === NEVER_PORT) continue;
    if (await isFree(port)) return port;
  }
  throw new Error(`no free port from ${first} to ${last}`);
}

// The first argument on the command line that is not allowed, or null. Every argument after the
// program itself is refused (Chromium on macOS reads single-dash switches such as
// -remote-debugging-port=9222 too), except macOS's own `-psn_...`. `defaultApp` is
// process.defaultApp: an unpackaged `electron <app path>` run, whose app path is skipped as well.
function refusedArgument(argv, defaultApp = false) {
  for (const arg of argv.slice(defaultApp ? 2 : 1)) {
    if (!/^-psn_\d+(_\d+)?$/.test(String(arg))) return String(arg);
  }
  return null;
}

// The window's content size for a screen work area {width, height}: the page's 16:10 shape, as big
// as fits (the title bar's room is kept), never below the minimum.
function contentSizeFor(workArea) {
  const availableHeight = workArea.height - TITLE_BAR;
  let width = Math.min(workArea.width, Math.floor(availableHeight * PAGE_WIDTH / PAGE_HEIGHT));
  width = Math.max(width, MIN_WIDTH);
  return { width, height: Math.max(Math.round(width * PAGE_HEIGHT / PAGE_WIDTH), MIN_HEIGHT) };
}

// The zoom that shows the whole 1440 x 900 page in a content area of this size.
function zoomFor(width, height) {
  return Math.min(width / PAGE_WIDTH, height / PAGE_HEIGHT);
}

// The repo's stop rule: the pid of a leftover page server, or null. `record` is what the app
// wrote ({pid, port, copy}); `commandOf(pid)` is `ps -p PID -o command=` (null when gone).
function leftoverPid(record, commandOf) {
  if (!record || !Number.isInteger(record.pid) || record.pid <= 0) return null;
  if (typeof record.copy !== 'string' || !Number.isInteger(record.port)) return null;
  const cmd = commandOf(record.pid);
  if (!cmd) return null;
  return cmd.includes(`gatekeeper.pageserver ${record.copy} --port ${record.port}`) ? record.pid : null;
}

// What to do with an address the window is asked to go to. `port` is the page server's port, or
// null while a bundled page shows. 'allow' stays in the window, 'external' goes to the default
// browser, 'deny' goes nowhere.
function classifyNavigation(url, port) {
  let u;
  try { u = new URL(url); } catch { return 'deny'; }
  if (port != null && u.protocol === 'http:' && u.hostname === 'localhost' && u.port === String(port)) return 'allow';
  if (u.protocol === 'http:' || u.protocol === 'https:') return 'external';
  return 'deny';
}

// Which team copy a pick page link chose: the link is `...pick.html#pick=N`.
function pickFromUrl(url, count) {
  const m = /#pick=(\d+)$/.exec(String(url));
  if (!m) return null;
  const i = Number(m[1]);
  return i >= 0 && i < count ? i : null;
}

// What the window shows first. `homes` is what `gatekeeper.desktop homes` printed, `remembered`
// the copy_dir picked last time (or null).
function chooseHome(homes, remembered) {
  if (!Array.isArray(homes) || homes.length === 0) return { kind: 'none' };
  if (homes.length === 1) return { kind: 'one', home: homes[0] };
  const kept = homes.find((h) => h.copy_dir === remembered);
  return kept ? { kind: 'one', home: kept } : { kind: 'pick' };
}

// Whether `gatekeeper.desktop homes` found any team copy (the no-copy page checks this every few seconds).
function copyAppeared(homes) { return Array.isArray(homes) && homes.length > 0; }

// The two Terminal lines the no-copy page shows: with a GitHub sign-in (login given) the GitHub forms, else the plain ones.
function noCopyCommands(login) {
  if (typeof login === 'string' && login) return { owner: `~/Relate/start --github ${login}`, teammate: `~/Relate/join CODE --github ${login} --person NAME` };
  return { owner: '~/Relate/start', teammate: '~/Relate/join CODE' };
}

function windowTitle(productName, project) {
  const folder = project ? path.basename(project) : '';
  return folder ? `${productName} — ${folder}` : productName;
}

// The app's data folder, from the home folder given (os.homedir(), which follows HOME).
function dataDir(homedir, productName) {
  return path.join(homedir, 'Library', 'Application Support', `${productName}-desktop`);
}

// The product name from the text of src/gatekeeper/name.py.
function productNameFrom(text) {
  const m = /^PRODUCT_NAME\s*=\s*"([^"\\\n]+)"\s*$/m.exec(text);
  if (!m) throw new Error('PRODUCT_NAME not found in name.py');
  return m[1];
}

// The person of a copy whose GitHub key is the app's own: `people` is what `gatekeeper.desktop people`
// printed, `publicKey` the app's `ssh-ed25519 ...` text. The name of that person, or null.
function ownPerson(people, publicKey) {
  if (!Array.isArray(people) || typeof publicKey !== 'string' || !publicKey) return null;
  const mine = people.find((p) => p && p.form === 'github' && p.github_key === publicKey && typeof p.person === 'string' && p.person);
  return mine ? mine.person : null;
}

// The bundled page a self-test waits for before it takes its picture (`RELATE_DESKTOP_SELFTEST_UNTIL`), or null.
// Only an unpackaged self-test signs in: a packaged one never reaches GitHub or safeStorage.
function selfTestUntil(env, isPackaged) {
  return env.RELATE_DESKTOP_SELFTEST && !isPackaged && /^[a-z]+\.html$/.test(env.RELATE_DESKTOP_SELFTEST_UNTIL || '') ? env.RELATE_DESKTOP_SELFTEST_UNTIL : null;
}

module.exports = { selfTestUntil, ownPerson, FIRST_PORT, NEVER_PORT, MIN_WIDTH, MIN_HEIGHT, PAGE_WIDTH, PAGE_HEIGHT, firstFreePort, refusedArgument, contentSizeFor, zoomFor, leftoverPid,
  classifyNavigation, pickFromUrl, chooseHome, copyAppeared, noCopyCommands, windowTitle, dataDir, productNameFrom };
