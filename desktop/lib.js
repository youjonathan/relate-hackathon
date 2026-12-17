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

// The window opens at DEFAULT_WIDTH (1280 x 800), centred by BrowserWindow.
const DEFAULT_WIDTH = 1280;

// The window's content size for a screen work area {width, height}: the page's 16:10 shape at
// DEFAULT_WIDTH, smaller when the screen is (the title bar's room is kept), never below the minimum.
function contentSizeFor(workArea) {
  const availableHeight = workArea.height - TITLE_BAR;
  let width = Math.min(DEFAULT_WIDTH, workArea.width, Math.floor(availableHeight * PAGE_WIDTH / PAGE_HEIGHT));
  width = Math.max(width, MIN_WIDTH);
  return { width, height: Math.max(Math.round(width * PAGE_HEIGHT / PAGE_WIDTH), MIN_HEIGHT) };
}

// A project's window: PROJECT_WIDTH (1600 x 1000), the 16:10 page, smaller when the screen is, never below the minimum.
const PROJECT_WIDTH = 1600;
function projectSizeFor(workArea) {
  const availableHeight = workArea.height - TITLE_BAR;
  let width = Math.min(PROJECT_WIDTH, workArea.width, Math.floor(availableHeight * PAGE_WIDTH / PAGE_HEIGHT));
  width = Math.max(width, MIN_WIDTH);
  return { width, height: Math.max(Math.round(width * PAGE_HEIGHT / PAGE_WIDTH), MIN_HEIGHT) };
}

// The zoom that shows the whole 1440 x 900 page in a content area of this size.
function zoomFor(width, height) {
  return Math.min(width / PAGE_WIDTH, height / PAGE_HEIGHT);
}

// Where the buttons sit (points from the window's top left): high and tight, so they clear the app page's logo, which starts 20 points down.
const TRAFFIC_LIGHTS = { x: 12, y: 6 };
// The Mac window has no title bar of its own: the traffic-light buttons sit inset on the page's night sky. Windows keeps its normal frame.
function windowChrome(platform) {
  return platform === 'darwin' ? { titleBarStyle: 'hidden', trafficLightPosition: TRAFFIC_LIGHTS } : {};
}

// The top strip of a page that drags the window (the title bar's job now), and the things in it that must keep working.
// The strip is the first thing in the page (::before), so every no-drag rule after it wins where they overlap.
const DRAG_STRIP_HEIGHT = 28;
// Everything the app's own CSS gives cursor:pointer (the rightmost part of each such selector; test/windows.test.js scans src/gatekeeper/app/*.css and fails when one is missing), so a back or close button in the top strip stays clickable.
const POINTER_SELECTORS = [".btn[data-go]",".btn[data-hp-confirm]",".btn[data-hp-drop]",".cb-bn",".cb-link",".cb-opt",".cb-part",".ch-lk",".ch-note",".ch-ql",".chip[data-ag]",".chip[data-hp-filter]",".cm-back",".cv-item[role=\"button\"]",".dm-fh",".dm-link",".dm-row",".dm-sel",".dm-x",".dz-back",".dz-x",".ev-link",".ev-sel",".gcard",".gear",".hp-hname",".hp-row",".hp-tgo",".ib[data-go]",".iv-close",".iv-copy",".iv-go",".iv-toggle",".jc-ev",".jc-pick",".nw-based",".nw-link",".pd-box",".pd-lk",".pd-npi",".pd-pr",".pd-req",".pd-ur",".pf-btn",".pk-region",".pl-p",".pl2-mark",".pn-back",".pn-opt",".pn-pic",".pn-thumb",".pr-q",".pr-qask",".pr-row",".pr-tag",".qu-chk",".qu-go",".rs-back",".rs-ck",".rs-fn",".rs-fold",".rs-lk",".rs-quote",".rs-sit",".rt-b",".rv-back",".rv-open",".rv-up[data-go]",".sky-switch",".tc-goto",".tc-link",".tc-step",".tc-sum",".td-ask",".td-hide",".td-opener",".td-tab",".td-x",".tr-go",".vd-c",".vd-crumb",".vd-fh",".vd-link","[data-ag]","[data-ch-tab]","[data-dm]","[data-ev]","[data-go]","[data-helper]","[data-nw]","[data-qu]","[data-rv]","button.btn","summary"];
const NO_DRAG = ['a', 'button', 'input', 'select', 'textarea', 'label', 'summary', '[role="button"]', '[tabindex]', '[onclick]', '[style*="cursor"]', ...POINTER_SELECTORS].join(',');
const DRAG_CSS = `html::before{content:"";position:fixed;top:0;left:0;right:0;height:${DRAG_STRIP_HEIGHT}px;-webkit-app-region:drag}`
  + `${NO_DRAG.split(',').map((s) => `html ${s}`).join(',')}{-webkit-app-region:no-drag}`;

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
  if (typeof login === 'string' && login) return { owner: `~/All-Nighter/start --github ${login}`, teammate: `~/All-Nighter/join CODE --github ${login} --person NAME` };
  return { owner: '~/All-Nighter/start', teammate: '~/All-Nighter/join CODE' };
}

function windowTitle(productName, project) {
  const folder = project ? path.basename(project) : '';
  return folder ? `${productName} — ${folder}` : productName;
}

// The app's data folder, from the home folder given (os.homedir(), which follows HOME).
function dataDir(homedir, productName, platform = process.platform) {
  if (platform === 'win32') return path.join(homedir, 'AppData', 'Local', `${productName}-desktop`);
  return path.join(homedir, 'Library', 'Application Support', `${productName}-desktop`);
}
// The kit's own Python: `.venv/bin/python` on the Mac, `.venv\\Scripts\\python.exe` on Windows.
function kitPython(repo, platform = process.platform) {
  return platform === 'win32' ? path.join(repo, '.venv', 'Scripts', 'python.exe') : path.join(repo, '.venv', 'bin', 'python');
}

// The product name from the text of src/gatekeeper/name.py.
function productNameFrom(text) {
  const m = /^PRODUCT_NAME\s*=\s*"([^"\\\n]+)"\s*$/m.exec(text);
  if (!m) throw new Error('PRODUCT_NAME not found in name.py');
  return m[1];
}

// The display name (what people see: the .app's name, the window title) from the text of src/gatekeeper/name.py.
function displayNameFrom(text) {
  const m = /^DISPLAY_NAME\s*=\s*"([^"\\\n]+)"\s*$/m.exec(text);
  if (!m) throw new Error('DISPLAY_NAME not found in name.py');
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

// ---- joining in the app (docs: desktop/README.md, "Joining in the app") -------------------------------------
// The lines main itself answers a page with. stand-in words (picks page): each entry, until the owner picks the wording.
const JOIN_WORDS = {
  // stand-in words (picks page)
  needGithub: 'This line has no GitHub login in it. Ask the owner for an invite made with your GitHub login, or run the line in Terminal.',
  // stand-in words (picks page)
  notSignedIn: (login) => `This line is for the GitHub login ${login}. Sign in to GitHub in this app as ${login} first.`,
  // stand-in words (picks page)
  otherLogin: (line, mine) => `This line is for the GitHub login ${line}, but this app is signed in as ${mine}. The owner only lets in the login named in the line.`,
  // stand-in words (picks page)
  noInvite: 'That invite is not there any more. Look again.',
  // stand-in words (picks page)
  noSignIn: 'Sign in to GitHub in this app first.',
  // stand-in words (picks page)
  askForLine: 'Ask the owner for the join line and paste it on the first page instead.',
  // stand-in words (picks page)
  badFolder: 'That project folder is not a folder on this Mac.',
  // stand-in words (picks page)
  cannotRun: 'The app could not run that step. Try again.',
  // stand-in words (picks page)
  pickWhere: 'Pick your project folder or type your team\u2019s repo (OWNER/NAME) first.',
};

const JOIN_LINE_MAX = 4096;
const JOIN_WAIT_SECONDS = 1200;
const JOIN_STATE_KEYS = ['way', 'code', 'github', 'person', 'owner', 'project', 'home', 'copy', 'file', 'confirmed', 'finished', 'answers', 'wrote', 'refused'];
const REFUSED_MAX = 200;
const WROTE_MAX = 10;        // the `wrote` lines kept for one join, each at most WROTE_CHARS characters (as joinrun.js keeps them)
const WROTE_CHARS = 500;

// The yes/no answers to what `join` offered in a project (`join --answer`): only these three keys, only "yes" or "no", at least one; else null.
// `sentences` is the standing sentences in CLAUDE.md, `sentences_agents` the ones in AGENTS.md.
const ANSWER_KEYS = ['opencode', 'sentences', 'sentences_agents'];
function checkedAnswers(v) {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
  const keys = Object.keys(v);
  if (!keys.length || !keys.every((k) => ANSWER_KEYS.includes(k) && (v[k] === 'yes' || v[k] === 'no'))) return null;
  return Object.fromEntries(ANSWER_KEYS.filter((k) => k in v).map((k) => [k, v[k]]));
}

const str = (v, max) => (typeof v === 'string' && v.length > 0 && v.length <= max ? v : null);

// The shape of join-state.json (no secret is ever in it): a missing or damaged file is the empty state.
function emptyJoinState(refused = []) {
  return { way: null, code: null, github: null, person: null, owner: null, project: null, home: null, copy: null, file: null, confirmed: false, finished: true, answers: null, wrote: [], refused };
}
function normalizeJoinState(raw) {
  const out = emptyJoinState();
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  if (Array.isArray(raw.refused)) out.refused = [...new Set(raw.refused.filter((f) => str(f, 300) !== null))].slice(-REFUSED_MAX);
  if (raw.way !== 1 && raw.way !== 2) return out;
  if (Array.isArray(raw.wrote)) out.wrote = raw.wrote.filter((l) => typeof l === 'string' && l.length > 0).map((l) => l.slice(0, WROTE_CHARS)).slice(0, WROTE_MAX);
  const code = str(raw.code, JOIN_LINE_MAX);
  if (!code) return out;
  out.way = raw.way; out.code = code;
  for (const k of ['github', 'person', 'owner', 'copy']) out[k] = str(raw[k], 200);
  for (const k of ['project', 'home', 'file']) out[k] = str(raw[k], 4096);
  out.confirmed = raw.confirmed === true;
  out.finished = raw.finished === true;
  out.answers = checkedAnswers(raw.answers);
  return out;
}
// What launch does with a kept join: 'none' (nothing to bring back), 'wait' (Way 1, or Way 2 once confirmed: run it again in
// wait mode) or 'request' (Way 2 not yet confirmed: --request-only again, then the key id and the two buttons).
function resumeDecision(js) {
  if (!js || js.finished || !js.way || !js.code) return 'none';
  if (js.way === 2 && !js.confirmed) return 'request';
  return 'wait';
}
// The runner's options for a kept join. Way 2 is request-only until the person has pressed "It matches".
function joinRunOptions(js) {
  return { code: js.code, github: js.github, person: js.person, project: js.way === 2 ? null : js.project || null, home: null,
    requestOnly: js.way === 2 && !js.confirmed, waitSeconds: JOIN_WAIT_SECONDS, ...(js.answers ? { answers: js.answers } : {}) };
}
// True while the latest `offer` events (from `join --events`) include one, with a key `join --answer` takes, that the kept answers do not cover
// (so an offer that first appears on a rerun is asked too): the join page stays and shows them.
function offersPending(offers, js) {
  if (!Array.isArray(offers) || !js) return false;
  const given = js.answers || {};
  return offers.some((o) => o && typeof o === 'object' && ANSWER_KEYS.includes(o.key) && !(given[o.key] === 'yes' || given[o.key] === 'no'));
}
// What main does when the runner's state changes and the join is at Ready (the one place the join ends):
// 'none' (not at Ready, or no unfinished join), 'offers' (offers wait for an answer: the join page asks them), 'wrote' (the rerun wrote
// something: the join page tells what and where, and its one button opens the team page) or 'finish' (open the team page now).
function joinReadyStep(s, js) {
  if (!s || s.phase !== 'ready' || !js || !js.way || js.finished) return 'none';
  if (offersPending(s.offers, js)) return 'offers';
  if (keptWrote(js, s.wrote).length > 0) return 'wrote';
  return 'finish';
}
// The lines of what the join wrote, over every rerun of it: the ones kept in join-state.json, then the ones in the runner's latest `wrote`
// not kept yet (at most 10, each cut to 500 characters). A rerun that writes nothing (or a relaunch) still tells what an earlier one wrote.
function keptWrote(js, latest) {
  const out = Array.isArray(js && js.wrote) ? js.wrote.filter((l) => typeof l === 'string' && l.length > 0).map((l) => l.slice(0, WROTE_CHARS)).slice(0, WROTE_MAX) : [];
  for (const l of Array.isArray(latest) ? latest : []) {
    const line = typeof l === 'string' ? l.slice(0, WROTE_CHARS) : '';
    if (line && !out.includes(line) && out.length < WROTE_MAX) out.push(line);
  }
  return out;
}
// A new join's state (a Way 1 line, or a Way 2 invite file's basename in `file`).
function newJoinState(way, fields, refused) {
  return normalizeJoinState({ way, ...fields, confirmed: false, finished: false, refused });
}
// A set-aside join: its fields are cleared and the invite file's name joins `refused`.
function setAsideJoinState(js) {
  const refused = js.file ? [...js.refused.filter((f) => f !== js.file), js.file].slice(-REFUSED_MAX) : js.refused;
  return emptyJoinState(refused);
}
// A finished or left join keeps only `refused`.
function endedJoinState(js, ready) { return ready ? { ...js, finished: true, wrote: [] } : emptyJoinState(js.refused); }

// What a pasted line may do in the app. `parsed` is `gatekeeper.desktop parse-line`'s answer, `identity` {login} or null.
// A line must carry --github and --person, and the app must be signed in as that login (case does not matter).
function joinLineVerdict(parsed, identity) {
  if (!parsed || typeof parsed !== 'object') return { ok: false, reason: JOIN_WORDS.cannotRun };
  if (parsed.ok !== true) return { ok: false, reason: str(parsed.reason, 400) || JOIN_WORDS.cannotRun };
  const code = str(parsed.code, JOIN_LINE_MAX); const github = str(parsed.github, 100); const person = str(parsed.person, 100);
  if (!code || !github || !person) return { ok: false, reason: JOIN_WORDS.needGithub };
  if (!identity || typeof identity.login !== 'string' || !identity.login) return { ok: false, signIn: true, reason: JOIN_WORDS.notSignedIn(github) };
  if (identity.login.toLowerCase() !== github.toLowerCase()) return { ok: false, reason: JOIN_WORDS.otherLogin(github, identity.login) };
  return { ok: true, code, github: identity.login, person, copy: str(parsed.copy, 200), owner: str(parsed.owner, 200) };
}

// The invite the page shows: the newest one whose file the person has not answered "It does not match" for.
// `found` is `gatekeeper.desktop invites LOGIN`'s answer; `refused` the file names kept in join-state.json.
function pickInvite(found, refused) {
  if (!found || typeof found !== 'object' || !Array.isArray(found.invites)) return null;
  const skip = new Set(refused || []);
  const list = found.invites
    .filter((i) => i && typeof i === 'object' && str(i.code, JOIN_LINE_MAX) && str(i.file, 4096) && str(i.person, 100))
    .map((i) => ({ ...i, name: path.basename(i.file) }))
    .filter((i) => !skip.has(i.name));
  list.sort((a, b) => String(b.made_at || '').localeCompare(String(a.made_at || '')));   // stable: ties keep the python order
  return list[0] || null;
}

// The checks on what a page sends through a `relate:join-*` call.
const joinCheck = {
  line: (v) => typeof v === 'string' && v.length > 0 && v.length <= JOIN_LINE_MAX && !v.includes('\0'),
  folder: (v) => v === null || (typeof v === 'string' && v.length > 0 && v.length <= 4096 && path.isAbsolute(v) && !v.includes('\0')),
  repo: (v) => v === null || (typeof v === 'string' && v.length > 0 && v.length <= 300 && !v.startsWith('-') && !/[\s\x00-\x1f\x7f]/.test(v)),
  answers: (v) => checkedAnswers(v),
  fileName: (v) => typeof v === 'string' && /^[A-Za-z0-9._-]{1,300}$/.test(v) && v !== '.' && v !== '..',
};

// The address the lookup gets for a checked repo text: OWNER/NAME becomes its GitHub address, anything else stays as typed.
const repoAddress = (text) => (/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(text) ? `https://github.com/${text}` : text);

// `RELATE_DESKTOP_TEST_JOIN=/abs/script.js` (unpackaged only): the runner's program becomes `node` running that script.
// Answers {script} or null (not set, packaged, or not an absolute .js path).
function testJoinScript(env, isPackaged) {
  const v = env.RELATE_DESKTOP_TEST_JOIN;
  return !isPackaged && typeof v === 'string' && path.isAbsolute(v) && v.endsWith('.js') && !v.includes('\0') ? v : null;
}
// The first `name` on a PATH string that `isFile` accepts, or null.
function findOnPath(name, pathVar, isFile) {
  for (const dir of String(pathVar || '').split(path.delimiter)) if (dir && path.isAbsolute(dir) && isFile(path.join(dir, name))) return path.join(dir, name);
  return null;
}
// `RELATE_DESKTOP_SELFTEST_JOIN_LINE=<text>`: the line a hidden self-test submits on the no-copy page by itself.
function selfTestJoinLine(env, isPackaged) {
  return env.RELATE_DESKTOP_SELFTEST && !isPackaged && joinCheck.line(env.RELATE_DESKTOP_SELFTEST_JOIN_LINE || '') ? env.RELATE_DESKTOP_SELFTEST_JOIN_LINE : null;
}

// A release name: a tag `vMAJOR.MINOR.PATCH` or a 40-character commit id; the app passes nothing else to the updater.
const isRelease = (v) => typeof v === 'string' && /^(v\d{1,6}\.\d{1,6}\.\d{1,6}|[0-9a-f]{40})$/.test(v);

// Whether this run may update itself, and with what: a packaged app that is not a self-test updates for real ({kind: 'real'});
// an unpackaged run only with `RELATE_DESKTOP_TEST_UPDATER=/abs/script.js` ({kind: 'test', script}); anything else never (null).
function updaterMode(env, isPackaged) {
  if (isPackaged) return env.RELATE_DESKTOP_SELFTEST ? null : { kind: 'real' };
  const v = env.RELATE_DESKTOP_TEST_UPDATER;
  return typeof v === 'string' && path.isAbsolute(v) && v.endsWith('.js') && !v.includes('\0') ? { kind: 'test', script: v } : null;
}


// ---- the judge's path (switch judge_path, docs/judge-path.md) ----
// stand-in words (picks page): each entry, until the owner picks the wording
const JUDGE_WORDS = {
  // stand-in words (picks page)
  failed: 'The app could not make the Clipboard project.',
  // stand-in words (picks page)
  failedFix: 'Press the button again. If it says the same, quit the app, run the one-line install again, and open the app.',
  // stand-in words (picks page)
  pickTitle: 'Where should the Clipboard project go?',
  // stand-in words (picks page)
  pickButton: 'Make it here',
  // stand-in words (picks page): with app_setup on, the owner key that makes the copy the judge's own
  noKeychain: 'This Mac has no Keychain the app can use, so it cannot keep the key that makes the copy yours.',
  // stand-in words (picks page)
  lockedKey: 'This Mac already has an owner key locked with a passphrase, and the app never asks for a passphrase.',
  // stand-in words (picks page)
  terminalFix: 'Open Terminal and run: ',
  // stand-in words (picks page): the one note on the viewer copy a judge gets when the owner key cannot be used
  viewerNote: { line: 'This copy is for looking around.', fix: 'The app could not use an owner key on this Mac, so agents cannot run in this copy. Everything in the example is here to open and read.' },
  // stand-in words (picks page)
  viewerOk: 'Look around',
  // stand-in words (picks page)
  notUnlocked: 'The Mac did not unlock the owner key, so nothing was made.',
  // stand-in words (picks page)
  notUnlockedFix: 'Press the button again and accept the Mac’s prompt.',
  // stand-in words (picks page)
  unlockReason: 'make your Clipboard project yours',
};
const JUDGE_FOLDER_WORD = 'Clipboard';   // the default folder is "<display name> Clipboard" in the home folder

function judgeFolderDefault(homedir, display) {
  return path.join(String(homedir), `${String(display || 'All-Nighter')} ${JUDGE_FOLDER_WORD}`);
}

// What the app says in place of making anything: {ok: false, problems: [{line, fix}], notes: []}, the fix being the one Terminal line.
function judgeTerminalVerdict(line, terminalLine) {
  return { ok: false, problems: [{ line, fix: JUDGE_WORDS.terminalFix + terminalLine }], notes: [] };
}

// A GitHub login the command line may carry (`--github LOGIN`): letters, digits and hyphens only.
function judgeLoginOk(login) { return typeof login === 'string' && /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/.test(login); }

// A folder the page or the picker hands over: a full path of plain text, nothing else.
function judgeFolderOk(p) {
  return typeof p === 'string' && p.length > 1 && p.length < 1024 && path.isAbsolute(p) && !/[\0\r\n]/.test(p);
}

// What `python -m gatekeeper.judgepath make` answered, cut to what the page shows: {ok, problems, notes}, every
// problem and note {line, fix} of plain text. Anything else is the one plain failure, never a trace.
function judgeVerdict(answer) {
  const items = (list) => (Array.isArray(list) ? list : [])
    .filter((n) => n && typeof n.line === 'string' && typeof n.fix === 'string')
    .slice(0, 6).map((n) => ({ line: n.line.slice(0, 400), fix: n.fix.slice(0, 400) }));
  if (!answer || typeof answer !== 'object') return { ok: false, problems: [{ line: JUDGE_WORDS.failed, fix: JUDGE_WORDS.failedFix }], notes: [] };
  if (answer.ok === true && typeof answer.copy_dir === 'string' && answer.copy_dir) {
    return { ok: true, copy_dir: answer.copy_dir, problems: [], notes: items(answer.notes) };
  }
  const problems = items(answer.problems);
  return { ok: false, problems: problems.length ? problems : [{ line: JUDGE_WORDS.failed, fix: JUDGE_WORDS.failedFix }], notes: items(answer.notes) };
}

// A judge's home (kind "judge") that is only viewed is a played copy whose person (`judge`) has no slip: the app asks for no
// sign-in match for it. An OWNED judge home (`owned: true`, switch app_setup) holds the judge's own GitHub person slip
// (`person`, reported by `gatekeeper.desktop homes`), so it gets the usual check, like any team copy.
function ownedJudgeWithPerson(home) {
  return Boolean(home && home.kind === 'judge' && home.owned === true && typeof home.person === 'string' && home.person);
}
function needsPersonCheck(home, identity, skipped) {
  return Boolean(identity && !skipped && (!(home && home.kind === 'judge') || ownedJudgeWithPerson(home)));
}

// The only addresses the team page is opened on besides its first page (`showTeamHome(copyDir, hash)`): the first plan after an
// empty-project walk, and Product.
const HOME_HASHES = ['#/first-plan', '#/product'];
const homeHash = (hash) => (HOME_HASHES.includes(hash) ? hash : null);

// Where the app opens a home: a judge's home opens on Product; `hash` (one of HOME_HASHES, else ignored) names the page to open.
function homeUrl(port, home, hash) {
  return `http://localhost:${port}/` + (homeHash(hash) || (home && home.kind === 'judge' ? '#/product' : ''));
}

// A judge's home that its page server already serves, with the window on that page: a second show() (the no-copy page's
// own look every 4 seconds, beside the judge button's) must not stop that server and load the page again half way.
function judgeServerServes(server, home, windowUrl, alive) {
  return Boolean(server && alive && home && home.kind === 'judge' && server.copy === home.copy_dir
    && String(windowUrl).startsWith(`http://localhost:${server.port}/`));
}

module.exports = { TRAFFIC_LIGHTS, windowChrome, DRAG_CSS, DRAG_STRIP_HEIGHT, NO_DRAG, isRelease, updaterMode, judgeServerServes, JUDGE_WORDS, judgeTerminalVerdict, judgeLoginOk, judgeFolderDefault, judgeFolderOk, judgeVerdict, needsPersonCheck, ownedJudgeWithPerson, HOME_HASHES, homeHash, homeUrl, JOIN_WORDS, JOIN_STATE_KEYS, JOIN_WAIT_SECONDS, emptyJoinState, normalizeJoinState, resumeDecision, joinRunOptions, offersPending, joinReadyStep, keptWrote, newJoinState, setAsideJoinState, endedJoinState, joinLineVerdict, pickInvite, repoAddress, joinCheck, testJoinScript, findOnPath, selfTestJoinLine, selfTestUntil, ownPerson, FIRST_PORT, NEVER_PORT, MIN_WIDTH, MIN_HEIGHT, PAGE_WIDTH, PAGE_HEIGHT, firstFreePort, refusedArgument, DEFAULT_WIDTH, contentSizeFor, PROJECT_WIDTH, projectSizeFor, zoomFor, leftoverPid,
  classifyNavigation, pickFromUrl, chooseHome, copyAppeared, noCopyCommands, windowTitle, dataDir, kitPython, productNameFrom, displayNameFrom };
