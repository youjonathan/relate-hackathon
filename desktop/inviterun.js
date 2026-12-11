'use strict';
// Invite a teammate in the app and confirm them there (switch app_setup, row app-onboarding). The team page's Invite panel
// calls `relate:invite-make`, `relate:invite-state` and `relate:invite-cancel`; main runs the repo's
// `python -m gatekeeper.join invite ... --events --owner-key-stdin` in the current team's home and keeps its state here.
// The owner's two trust checks stay: the key id and, for a GitHub teammate, the fingerprint of the teammate's key are
// shown together on the admit sheet (desktop/pages/admit.html, its own window) and one "They match" means both matched.
// Only then is the owner key read (desktop/ownerkey.js: macOS's own prompt first) and handed to the child on stdin.
// The page never sees the key, the sheet never sees it, and nothing here logs or stores it.
//
// The child's events (one JSON object per line on stdout), in the order they come:
//   invite   {code, join_line, install_line|null, copy, github, person}      the invite is made
//   waiting  {copy}
//   request  {copy, key_id (grouped), owner_key_file ('encrypted'|'plain'|'none'), and for a GitHub invite
//             github, person, fingerprint, key_title}
//   admitted {copy, person, github, already}   |  refused {copy, text}   |  error {text, stopped_waiting}
// and what main writes to its stdin: one line {"answer":"yes"|"no"} for both checks, then on a yes one line
// {"owner_key_pem": "..."}.
//
// State for the page: { phase: 'idle'|'starting'|'invite'|'waiting'|'asking'|'signing'|'joined'|'refused'|'failed'|'needs-terminal'|'cancelled',
//   code, line, installLine, copy, github, person, reason, terminalLine }.
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const confirm = require('./confirm.js');

const MAX_TEXT = 2000;
const KILL_AFTER_MS = 5000;
// Only the check's own warning is shown; the child's other `say` lines are Terminal words ("finish in Terminal") that would give a second instruction.
const SHOWN_SAY = /^Could not check\b/;
const MAX_SAYS = 3;                // `say` lines kept from before the request (shown on the sheet)
const MIN_SHEET_MS = 1000;       // "They match" sooner than this after the sheet was shown and focused counts as "They don't match"
const PERSON_MAX = 23;           // invitecodes.PERSON_MAX: COPY_NAME_MAX 30 less "-laptop"
const FINAL = new Set(['joined', 'refused', 'failed', 'needs-terminal', 'cancelled']);

// stand-in words (picks page)
const WORDS = {
  busy: 'An invite is already open. Cancel it first.',
  noTeam: 'No team is open in this app, so there is nothing to invite to.',
  needPerson: 'Give their name: lowercase letters, digits and hyphens, starting with a letter, at most 23 characters, not "owner".',
  needLogin: 'Give their GitHub login: 1 to 39 letters, digits and single hyphens.',
  notStarted: 'The invite could not be started.',
  stopped: 'The invite stopped before it finished.',
  notOpened: 'Your Mac did not open the owner key, so nothing was signed. The invite is still good; start it again.',
  reason: (person) => `Admit ${person} to the team`,
  notUsable: 'Nothing was admitted: the confirmation did not come back.',
};

const text = (v) => (v === null || v === undefined ? null : String(v).slice(0, MAX_TEXT));
const LOGIN = /^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$/;
const PERSON = /^[a-z][a-z0-9-]{0,63}$/;

function validLogin(v) { return typeof v === 'string' && v.length >= 1 && v.length <= 39 && LOGIN.test(v); }
function validPerson(v) { return typeof v === 'string' && v.length <= PERSON_MAX && PERSON.test(v) && v !== 'owner'; }

// The arguments after the python program (the child's `invite` command with `--events --owner-key-stdin`).
function inviteArgs({ home, github, person }) {
  return ['-u', '-m', 'gatekeeper.join', 'invite', '--home', home, '--github', github, '--person', person, '--events', '--owner-key-stdin'];
}

// The one Terminal line that finishes an invite by hand.
function terminalLine(copy) { return `~/All-Nighter/join invite --name ${copy}`; }

function fresh() {
  return { phase: 'idle', code: null, line: null, installLine: null, copy: null, github: null, person: null, reason: null, terminalLine: null, notOpened: false };
}

// What the admit sheet shows. Every value that came from the child or from GitHub goes through oneLine (control and invisible
// characters become visible marks) and is set as text by the page.
function admitView(ev, terminal, notes) {
  const one = (v) => confirm.oneLine(text(v) ?? '');
  const view = { person: one(ev.person), github: one(ev.github), copy: one(ev.copy), keyId: one(ev.key_id),
    fingerprint: ev.fingerprint ? one(ev.fingerprint) : null, keyTitle: ev.key_title ? one(ev.key_title) : null,
    terminalLine: null, terminalEncrypted: false, notes: (Array.isArray(notes) ? notes : []).slice(0, MAX_SAYS).map(one).filter(Boolean) };
  if (!view.person) view.person = view.copy;
  if (terminal) { view.terminalLine = terminalLine(text(ev.copy) ?? ''); view.terminalEncrypted = ev.owner_key_file === 'encrypted'; }
  return view;
}

// deps: { spawn, python, repo, env, homeNow() -> Promise<{home, project}|null>, ownerkey, showAdmit(view) -> Promise<answer>,
//         closeAdmit(), now, kill, killAfterMs }
// `showAdmit` resolves true or false, or {answer, shownAt, answeredAt}: the times the sheet was really shown and focused and answered.
function createInviteRunner(deps) {
  const { spawn, python, repo, ownerkey } = deps;
  const now = deps.now || Date.now;
  const kill = deps.kill || process.kill.bind(process);
  const killAfterMs = deps.killAfterMs === undefined ? KILL_AFTER_MS : deps.killAfterMs;
  let st = fresh();
  let child = null;
  let exited = null;
  let stopping = false;
  let firstEvent = null;   // resolves make() when the invite is made, or when the child fails first
  let asking = false;
  let says = [];           // the `say` lines that came before the request: the sheet shows them (e.g. the collaborator check could not be made)

  const state = () => ({ ...st });
  const setFinal = (phase, reason) => { if (FINAL.has(st.phase)) return; st.phase = phase; if (reason !== undefined) st.reason = reason; };

  function send(obj) {
    const c = child;
    if (!c || !c.stdin || c.stdin.destroyed) return false;
    try { c.stdin.write(JSON.stringify(obj) + '\n'); return true; } catch { return false; }
  }

  async function onRequest(ev) {
    if (asking) return;
    asking = true;
    try {
      st.phase = 'asking'; st.copy = text(ev.copy) ?? st.copy;
      let canSign = false;
      try { canSign = Boolean(ownerkey.available()) && (await ownerkey.has()) === true; } catch { canSign = false; }
      const view = admitView(ev, !canSign, says);
      const got = await deps.showAdmit(view);
      if (!child) return;   // the invite ended while the sheet was open
      if (!canSign) {       // nothing is signed in the app: the one Terminal line finishes it, and the child stops
        st.terminalLine = view.terminalLine;
        setFinal('needs-terminal', null);
        stopChild();
        return;
      }
      const answer = typeof got === 'object' && got !== null ? got.answer === true || got.answer === 1 : got === true;
      const shownAt = typeof got === 'object' && got !== null && Number.isFinite(got.shownAt) ? got.shownAt : null;
      const answeredAt = typeof got === 'object' && got !== null && Number.isFinite(got.answeredAt) ? got.answeredAt : now();
      const tooSoon = answer && shownAt !== null && !(answeredAt - shownAt >= MIN_SHEET_MS);
      if (!answer || tooSoon) { send({ answer: 'no' }); return; }   // the child answers with `refused`
      st.phase = 'signing';
      try {
        await ownerkey.use(WORDS.reason(view.person), async (pem) => {
          if (!send({ answer: 'yes' })) throw new Error('the invite is not running');
          const line = Buffer.from(JSON.stringify({ owner_key_pem: Buffer.from(pem).toString('utf8') }) + '\n');
          try { if (!child || !child.stdin || child.stdin.destroyed) throw new Error('the invite is not running'); child.stdin.write(line); } finally { line.fill(0); }
        });
      } catch {
        st.notOpened = true;
        send({ answer: 'no' });
      }
    } finally { asking = false; }
  }

  function handle(line) {
    if (!line.trim()) return;
    let ev = null;
    try { ev = JSON.parse(line); } catch { ev = null; }
    if (!ev || typeof ev !== 'object' || Array.isArray(ev)) return;
    switch (ev.event) {
      case 'invite':
        st.phase = 'invite'; st.code = text(ev.code); st.line = text(ev.join_line); st.installLine = text(ev.install_line);
        st.copy = text(ev.copy); st.github = text(ev.github) ?? st.github; st.person = text(ev.person) ?? st.person;
        if (firstEvent) { firstEvent({ ok: true, state: state() }); firstEvent = null; }
        break;
      case 'waiting': if (!FINAL.has(st.phase) && st.phase !== 'asking' && st.phase !== 'signing') st.phase = 'waiting'; break;
      case 'request': onRequest(ev); break;
      case 'admitted': st.phase = 'joined'; break;
      case 'refused': setFinal('refused', st.notOpened ? WORDS.notOpened : (text(ev.text) ?? WORDS.notUsable)); break;
      case 'error': setFinal('failed', text(ev.text) ?? WORDS.stopped); break;
      case 'say': if (st.phase !== 'asking' && st.phase !== 'signing' && !FINAL.has(st.phase) && says.length < MAX_SAYS && SHOWN_SAY.test(text(ev.text) || '')) says.push(text(ev.text).slice(0, 300)); break;   // before the request: shown on the sheet
      default: break;
    }
  }

  function stopChild() {
    if (!child) return Promise.resolve();
    const c = child;
    const wait = exited;
    stopping = true;
    const timer = setTimeout(() => { try { kill(c.pid, 'SIGTERM'); } catch { /* already gone */ } }, killAfterMs);
    if (timer.unref) timer.unref();
    try { if (c.stdin && !c.stdin.destroyed) c.stdin.end(); } catch { /* closed */ }
    try { kill(c.pid, 'SIGINT'); } catch { /* already gone */ }
    return wait.then(() => clearTimeout(timer));
  }

  async function make(opts) {
    const o = opts && typeof opts === 'object' ? opts : {};
    const github = typeof o.github === 'string' ? o.github.trim().replace(/^@/, '') : '';
    const person = typeof o.person === 'string' ? o.person.trim() : '';
    if (!validPerson(person)) return { ok: false, reason: WORDS.needPerson };
    if (!validLogin(github)) return { ok: false, reason: WORDS.needLogin };
    if (child) return { ok: false, reason: WORDS.busy, state: state() };
    let target = null;
    try { target = await deps.homeNow(); } catch { target = null; }
    if (!target || typeof target.home !== 'string' || !target.home) return { ok: false, reason: WORDS.noTeam };
    if (child) return { ok: false, reason: WORDS.busy, state: state() };
    says = [];
    st = fresh(); st.phase = 'starting'; st.github = github; st.person = person;
    stopping = false; asking = false;
    const childEnv = { ...(deps.env || process.env), PYTHONPATH: path.join(repo, 'src'), DO_NOT_TRACK: '1' };
    const cwd = typeof target.project === 'string' && target.project ? target.project : require('node:os').homedir();
    let c;
    try {
      c = spawn(python, inviteArgs({ home: target.home, github, person }), { cwd, env: childEnv, stdio: ['pipe', 'pipe', 'ignore'] });
    } catch (e) {
      st.phase = 'failed'; st.reason = WORDS.notStarted;
      return { ok: false, reason: WORDS.notStarted };
    }
    child = c;
    let done;
    exited = new Promise((r) => { done = r; });
    const made = new Promise((r) => { firstEvent = r; });
    let buffer = '';
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      if (buffer) { handle(buffer); buffer = ''; }
      if (!FINAL.has(st.phase)) { if (stopping) setFinal('cancelled', null); else setFinal('failed', WORDS.stopped); }
      child = null;
      try { deps.closeAdmit(); } catch { /* no sheet */ }
      if (firstEvent) { firstEvent({ ok: false, reason: st.reason || WORDS.notStarted }); firstEvent = null; }
      done();
    };
    if (c.stdin && c.stdin.on) c.stdin.on('error', () => {});
    if (c.stdout) {
      c.stdout.setEncoding('utf8');
      c.stdout.on('data', (chunk) => {
        buffer += chunk;
        let i;
        while ((i = buffer.indexOf('\n')) >= 0) { const l = buffer.slice(0, i); buffer = buffer.slice(i + 1); handle(l); }
      });
    }
    c.on('error', () => { setFinal('failed', WORDS.notStarted); finish(); });
    c.on('close', finish);
    return made;
  }

  function cancel() {
    try { deps.closeAdmit(); } catch { /* no sheet */ }
    if (!child) { if (!FINAL.has(st.phase) && st.phase !== 'idle') st.phase = 'cancelled'; return Promise.resolve(state()); }
    return stopChild().then(state);
  }

  return { make, state, cancel, stop: cancel };
}

// ---- the admit sheet: app-owned, a modal child of the main window, a bundled page (never the page server) ----------
// Guards as the Confirm window's: sandboxed, no navigation, "They match" off for a second after the sheet was shown and
// focused, "They don't match" focused, Escape and closing the sheet mean "They don't match".
// deps: { ipcMain, BrowserWindow, getWin(), pagesDir, preload, offscreen }
function createAdmitSheet(deps) {
  const { ipcMain, BrowserWindow } = deps;
  const pagesUrl = pathToFileURL(deps.pagesDir).href + '/';
  let w = null;
  let view = null;
  let finishFn = null;
  let shownAt = null;
  const fromSheet = (e) => Boolean(w && e.sender === w.webContents && e.senderFrame && e.senderFrame.url.startsWith(pagesUrl + 'admit.html'));

  ipcMain.handle('relate:admit-view', (e) => (fromSheet(e) ? { ...view, shown: shownAt !== null } : null));
  ipcMain.handle('relate:admit-answer', (e, matches) => {
    if (!fromSheet(e)) return;
    finishFn(matches === true, Date.now());
    w.close();
  });

  function show(v) {
    return new Promise((resolve) => {
      if (w) { resolve({ answer: false, shownAt: Infinity, answeredAt: Date.now() }); return; }
      let done = false;
      const finish = (answer, at = Date.now()) => { if (done) return; done = true; resolve({ answer, shownAt: shownAt === null ? Infinity : shownAt, answeredAt: at }); };
      const win = deps.getWin ? deps.getWin() : null;
      const sheet = new BrowserWindow({ parent: win || undefined, modal: true, show: false, width: 640, height: 420, useContentSize: true, minWidth: 460, minHeight: 300,
        minimizable: false, maximizable: false, title: 'Admit',
        webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, offscreen: Boolean(deps.offscreen), preload: deps.preload } });
      w = sheet; view = v; finishFn = finish; shownAt = null;
      const markShown = (force) => {
        if (shownAt !== null || w !== sheet || (!force && !(sheet.isVisible() && sheet.isFocused()))) return;
        shownAt = Date.now();
        sheet.webContents.send('relate:admit-shown');
      };
      sheet.on('show', () => markShown(false));
      sheet.on('focus', () => markShown(false));
      if (deps.offscreen) sheet.webContents.once('did-finish-load', () => markShown(true));
      const noGo = (e) => e.preventDefault();       // it cannot be navigated anywhere
      sheet.webContents.on('will-navigate', noGo);
      sheet.webContents.on('will-redirect', noGo);
      sheet.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
      sheet.webContents.on('before-input-event', (e, input) => { if (input.type === 'keyDown' && input.key === 'Escape') { e.preventDefault(); finish(false); sheet.close(); } });
      sheet.on('closed', () => { if (w === sheet) { w = null; view = null; finishFn = null; shownAt = null; } finish(false); });
      if (!deps.offscreen) sheet.once('ready-to-show', () => { sheet.show(); sheet.focus(); });
      sheet.loadFile(path.join(deps.pagesDir, 'admit.html'));
    });
  }

  function close() { if (w) { const s = w; finishFn(false); s.close(); } }

  return { show, close, isOpen: () => w !== null };
}

// The IPC handlers. `fromOwnTeamPage`: the call comes from the app's own main window, at the page server's own address.
// `switchesNow()` answers the switches; with app_setup off every channel answers null and runs nothing.
function registerChannels({ ipcMain, runner, fromOwnTeamPage, switchesNow }) {
  const refuse = { ok: false, reason: 'The request did not come from the team’s page.' };
  const on = async () => { try { return (await switchesNow()).app_setup === true; } catch { return false; } };
  ipcMain.handle('relate:invite-make', async (e, opts) => (!(await on()) ? null : fromOwnTeamPage(e) ? runner.make(opts) : refuse));
  ipcMain.handle('relate:invite-state', async (e) => (!(await on()) ? null : fromOwnTeamPage(e) ? runner.state() : fresh()));
  ipcMain.handle('relate:invite-cancel', async (e) => (!(await on()) ? null : fromOwnTeamPage(e) ? runner.cancel() : fresh()));
}

function register(ctx) {
  const { spawn } = require('node:child_process');
  const lib = require('./lib.js');
  const ownerkey = require('./ownerkey.js');
  const sheet = createAdmitSheet({ ipcMain: ctx.ipcMain, BrowserWindow: ctx.BrowserWindow, getWin: ctx.getWin, pagesDir: path.join(__dirname, 'pages'),
    preload: path.join(__dirname, 'preload-admit.js'), offscreen: Boolean(ctx.selfTestPath && ctx.selfTestPath()) });
  const runner = createInviteRunner({
    spawn, python: ctx.pythonPath, repo: ctx.repoRoot, env: process.env, ownerkey,
    homeNow: async () => {
      const homes = JSON.parse(await ctx.python(['-m', 'gatekeeper.desktop', 'homes']));
      const choice = lib.chooseHome(homes, (ctx.readJson(ctx.CHOICE_FILE) || {}).copy_dir);
      return choice.kind === 'one' ? { home: choice.home.home, project: choice.home.project || null } : null;
    },
    showAdmit: (v) => sheet.show(v), closeAdmit: () => sheet.close() });
  registerChannels({ ipcMain: ctx.ipcMain, runner, switchesNow: ctx.switchesNow,
    fromOwnTeamPage: (e) => { const win = ctx.getWin(); return Boolean(win && e.sender === win.webContents && ctx.fromTeamPage(e)); } });
  if (ctx.app && ctx.app.on) ctx.app.on('before-quit', () => { runner.stop().catch(() => {}); });
}

module.exports = { register, createInviteRunner, createAdmitSheet, registerChannels, inviteArgs, validLogin, validPerson, terminalLine, admitView, WORDS };
