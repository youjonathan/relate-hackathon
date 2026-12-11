'use strict';
// Starting a project in the app (switch app_setup, docs/start.md "Starting in the app"). `register(ctx)` is called by setupmain.js;
// `ctx` is documented at the top of setupmain.js. Piece P2 owns this file.
//
// Channels (every call is refused unless it comes from one of the app's own pages, `ctx.fromBundledPage(e)`):
//   relate:setup-start-pick     (kind)  'project' -> the folder picker on the folder the person's AI helpers work in; 'parent' -> a folder
//                                       in which a new project folder is made.
//   relate:setup-start-project  (opts)  opts is { way: 'folder', folder } or
//                                       { way: 'empty', name, sentence, parent, kind: 'website'|'cli'|'phone', team: [{github, person}], makeRepo }.
//                                       Checks every argument, then runs in the background.
//   relate:setup-start-state    ()      the run so far.
//
// The answers (ONE shape each; setup.html and start-empty.html read exactly these and nothing else):
//   startPick(kind)     { folder: '/absolute/path' }  |  { cancelled: true }  (the picker was closed; a self-test never opens it)
//                       null for another kind or a call from outside the app's own pages.
//   startProject(opts)  { ok: true }  (the run goes on in the background: its progress and its end are in startState())
//                       |  { ok: false, reason: 'one plain line' }  (nothing was made).  null from outside the app's own pages.
//   startState()        { phase: 'idle'|'preparing'|'working'|'done'|'failed', way: 'folder'|'empty'|null,
//                         steps: [{ key, text, done }], lines: [at most 30 lines of text, oldest first],
//                         error: 'one plain line' | null (set when phase is 'failed'), repoCode: { userCode, address } | null
//                         (the code to type on GitHub while the team repository is made), terminalLine: 'a Terminal line' | null }
//                       A run that ended 'done' has already asked the app to open the team page. null from outside the app's own pages.
//
// What a run does: checks the owner key (Keychain through desktop/ownerkey.js; an existing owner.key file is used only when it has no
// passphrase, an encrypted one gets one Terminal line and nothing is made), makes the folder for the empty way (git init, a first commit,
// optionally a private team repository), runs `python -m gatekeeper.start --events --owner-key-stdin --github LOGIN --key-fingerprint FP
// --person NAME --no-open` in the project folder with the owner key as ONE line of JSON on its stdin (given inside ownerkey.use), reads
// its events, and when it says done: writes `<home>/setup.json` (empty way only) and opens the team copy (`#/first-plan` for the empty way,
// `#/product` for a folder; `ctx.showTeamHome(copy, hash)`). The key never reaches a page, file, argument, environment or log.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const childProcess = require('node:child_process');
const { prepare: ownerKeyPrepare } = require('./ownerkey.js');

const KINDS = ['website', 'cli', 'phone'];
const NAME_RE = /^[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,58}[A-Za-z0-9._-])?$/;
const LOGIN_RE = /^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$/;
const SENTENCE_MAX = 300;
const PERSON_MAX = 60;       // a team member's name as the person types it
const TEAM_MAX = 20;
const PATH_MAX = 4096;
const MAX_LINES = 30;
const MAX_LINE_CHARS = 500;
const TEAM_PERSON_MAX = 23;  // the team name start.py takes: 30 less "-laptop"
const GIT_TIMEOUT_MS = 60000;

// The ticking lines. The keys after 'folder', 'git' and 'repo' are the `step` events of `start --events` (tests pin them to start.py).
// stand-in words (picks page)
const STEP_TEXT = {
  folder: 'Made your project folder.',
  git: 'Set it up as a git project with a first commit.',
  repo: 'Made your private team repository on GitHub.',
  copy: 'Your team copy is ready.',
  page: 'The team page is running.',
  slips: 'Your permission slips are in place.',
  up: 'Your AI helper’s listener is running.',
  hooks: 'Your AI helpers are wired in.',
  done: 'Everything is running.',
};
const START_STEPS = ['copy', 'page', 'slips', 'up', 'hooks', 'done'];

const WORDS = {
  // stand-in words (picks page)
  notSignedIn: 'Sign in with GitHub first; then you can start a project.',
  // stand-in words (picks page)
  busy: 'A project is already being started.',
  // stand-in words (picks page)
  noKeychain: 'This app cannot keep your owner key on this Mac, so it cannot start a project for you. Nothing was made. In Terminal, in your project folder, run: {line}',
  // stand-in words (picks page)
  encryptedKey: 'You already have an owner key with a passphrase, and this app never asks for a passphrase. Nothing was made. In Terminal, in your project folder, run: {line}',
  // stand-in words (picks page)
  keyFailed: 'The owner key could not be made or opened, so nothing was started.',
  // stand-in words (picks page)
  keyDenied: 'The owner key was not unlocked, so nothing was started.',
  // stand-in words (picks page)
  noFingerprint: 'The app does not know its own GitHub key yet. Sign in with GitHub again, then start the project.',
  // stand-in words (picks page)
  badArgs: 'The app could not understand that request. Nothing was made.',
  // stand-in words (picks page)
  badFolder: 'Pick a folder on this Mac that already exists.',
  // stand-in words (picks page)
  badName: 'The name can use letters, numbers, spaces, dots, dashes and underscores, and must start with a letter or a number (up to 60 characters).',
  // stand-in words (picks page)
  badSentence: 'Say in one sentence, up to 300 characters, what it is.',
  // stand-in words (picks page)
  badParent: 'Pick the folder the new project folder goes in.',
  // stand-in words (picks page)
  badKind: 'Pick what kind of product it is.',
  // stand-in words (picks page)
  badTeam: 'Each teammate needs a GitHub login and a name (at most 20 people).',
  // stand-in words (picks page)
  folderTaken: 'There is already a folder called {name} there. Pick another name or another place.',
  // stand-in words (picks page)
  makeFailed: 'The project folder could not be made ({why}). Nothing was started.',
  // stand-in words (picks page)
  pushFailed: 'The private team repository was made, but the first commit could not be pushed to it yet; push it yourself later.',
  // stand-in words (picks page)
  repoUnavailable: 'Making a repository is not available in this build. Untick that box, or make the repository on GitHub yourself.',
  // stand-in words (picks page)
  repoFailed: 'The team repository was not made ({why}). Nothing was started.',
  // stand-in words (picks page)
  startFailed: 'The project did not start ({why}).',
  // stand-in words (picks page)
  startStopped: 'The project stopped before it was running (exit code {code}).',
  // stand-in words (picks page)
  unlockReason: 'start your project with your owner key',
  // stand-in words (picks page)
  pickProject: 'Choose the folder your AI helpers work in',
  // stand-in words (picks page)
  pickParent: 'Choose where the new project folder goes',
  // stand-in words (picks page)
  pickButton: 'Choose',
  // stand-in words (picks page)
  setupFailed: 'The project is running, but the app could not save what you told it about the project ({why}).',
};

const isStr = (v) => typeof v === 'string';
const plainPath = (v) => isStr(v) && v.length > 0 && v.length <= PATH_MAX && !v.includes('\0') && path.isAbsolute(v) && path.normalize(v) === v.replace(/(.)\/+$/, '$1');

// The checked form of what the page sent, or an Error with the plain line to show (nothing is made before this passes).
function checkOptions(o) {
  if (!o || typeof o !== 'object' || Array.isArray(o)) throw new Error(WORDS.badArgs);
  if (o.way === 'folder') {
    if (!plainPath(o.folder)) throw new Error(WORDS.badFolder);
    return { way: 'folder', folder: o.folder.length > 1 ? o.folder.replace(/\/+$/, '') : o.folder };
  }
  if (o.way !== 'empty') throw new Error(WORDS.badArgs);
  if (!isStr(o.name) || !NAME_RE.test(o.name)) throw new Error(WORDS.badName);
  const sentence = isStr(o.sentence) ? o.sentence.replace(/\s+/g, ' ').trim() : '';
  if (!sentence || sentence.length > SENTENCE_MAX || sentence.includes('\0')) throw new Error(WORDS.badSentence);
  if (!plainPath(o.parent)) throw new Error(WORDS.badParent);
  if (!KINDS.includes(o.kind)) throw new Error(WORDS.badKind);
  if (o.team !== undefined && o.team !== null && !Array.isArray(o.team)) throw new Error(WORDS.badTeam);
  const team = [];
  for (const t of o.team || []) {
    const person = t && isStr(t.person) ? t.person.replace(/\s+/g, ' ').trim() : '';
    if (!t || !isStr(t.github) || !LOGIN_RE.test(t.github) || !person || person.length > PERSON_MAX || person.includes('\0')) throw new Error(WORDS.badTeam);
    team.push({ github: t.github, person });
  }
  if (team.length > TEAM_MAX) throw new Error(WORDS.badTeam);
  if (o.makeRepo !== undefined && typeof o.makeRepo !== 'boolean') throw new Error(WORDS.badArgs);
  return { way: 'empty', name: o.name, sentence, parent: o.parent.length > 1 ? o.parent.replace(/\/+$/, '') : o.parent, kind: o.kind, team, makeRepo: o.makeRepo === true };
}

// The name the team knows the person by (start.py: lowercase letters, digits and hyphens, a letter first, at most 23, not "owner").
function personFromLogin(login) {
  let p = String(login).toLowerCase().replace(/[^a-z0-9-]/g, '-').replace(/-+/g, '-');
  if (!/^[a-z]/.test(p)) p = `p-${p}`;
  p = p.slice(0, TEAM_PERSON_MAX).replace(/-+$/, '');
  return p === 'owner' || p === '' ? 'owner-1' : p;
}

// The first commit's README: the name and the sentence the person gave.
function readmeText(name, sentence) { return `# ${name}\n\n${sentence}\n`; }

// What setup.json holds (contract addendum): nothing secret.
function setupJson(o, now) {
  return { v: 1, name: o.name, sentence: o.sentence, kind: o.kind, team: o.team.map((t) => ({ github: t.github, person: t.person })), made_at: new Date(now).toISOString() };
}

function freshState() {
  return { phase: 'idle', way: null, steps: [], lines: [], error: null, repoCode: null, terminalLine: null };
}

function stepsFor(opts) {
  const keys = opts.way === 'empty' ? ['folder', 'git', ...(opts.makeRepo ? ['repo'] : []), ...START_STEPS] : START_STEPS;
  return keys.map((key) => ({ key, text: STEP_TEXT[key], done: false }));
}

function createStartRunner(deps) {
  const { spawn, ownerkey, python, repoRoot, product, getIdentity, showTeamHome } = deps;
  const homedir = deps.homedir || os.homedir;
  const fsx = deps.fs || fs;
  const execFile = deps.execFile || childProcess.execFile;
  const now = deps.now || Date.now;
  const env = deps.env || process.env;
  const createTeamRepo = deps.createTeamRepo || null;
  let st = freshState();
  let busy = false;

  const state = () => ({ ...st, steps: st.steps.map((s) => ({ ...s })), lines: [...st.lines], repoCode: st.repoCode ? { ...st.repoCode } : null });
  const say = (line) => { st.lines.push(String(line).slice(0, MAX_LINE_CHARS)); if (st.lines.length > MAX_LINES) st.lines.splice(0, st.lines.length - MAX_LINES); };
  const tick = (key) => { const s = st.steps.find((x) => x.key === key); if (s) s.done = true; };
  const fail = (text, extra = {}) => { st.phase = 'failed'; st.error = text; Object.assign(st, extra); };
  const startLine = () => `${path.join(repoRoot, 'start')}`;

  function git(args, cwd, extraEnv = {}) {
    return new Promise((resolve, reject) => {
      execFile('git', args, { cwd, timeout: GIT_TIMEOUT_MS, env: { ...env, GIT_TERMINAL_PROMPT: '0', ...extraEnv } },
        (err, stdout) => (err ? reject(err) : resolve(String(stdout).trim())));
    });
  }

  // The owner key is ready, or the plain line why not. Returns null when ready.
  async function prepareOwnerKey() {
    if (!ownerkey.available()) return { text: WORDS.noKeychain.replace('{line}', startLine()), terminal: true };
    const file = path.join(homedir(), '.config', product, 'owner.key');
    try {
      if ((await ownerKeyPrepare(ownerkey, file, (f) => fsx.readFileSync(f))) === 'locked') return { text: WORDS.encryptedKey.replace('{line}', startLine()), terminal: true };
    } catch { return { text: WORDS.keyFailed }; }
    return null;
  }

  // Runs `start` with the key on its stdin (given inside ownerkey.use). Resolves { code, done } when it exits; rejects with the
  // plain line when the key could not be given (the child was never started).
  async function runStart(folder, login, fingerprint, person) {
    const args = ['-u', '-m', 'gatekeeper.start', '--events', '--owner-key-stdin', '--github', login, '--key-fingerprint', fingerprint, '--person', person, '--no-open'];
    const childEnv = { ...env, PYTHONPATH: path.join(repoRoot, 'src'), DO_NOT_TRACK: '1' };
    let child = null;
    let exited = null;
    let done = null;
    let buffer = '';
    const handle = (line) => {
      if (!line.trim()) return;
      let ev = null;
      try { ev = JSON.parse(line); } catch { ev = null; }
      if (!ev || typeof ev !== 'object' || Array.isArray(ev)) return;
      if (ev.event === 'say') say(ev.text === undefined || ev.text === null ? '' : ev.text);
      else if (ev.event === 'step') {
        if (isStr(ev.key)) tick(ev.key);
        if (ev.key === 'done') done = { home: ev.home, copy: ev.copy, port: ev.port, project: ev.project };
      } else if (ev.event === 'error') st.error = isStr(ev.text) ? ev.text : WORDS.startFailed.replace('{why}', 'no reason given');
    };
    try {
      await ownerkey.use(WORDS.unlockReason, async (pem) => {
        const line = `${JSON.stringify({ owner_key_pem: Buffer.from(pem).toString('utf8') })}\n`;
        child = spawn(python, args, { cwd: folder, env: childEnv, stdio: ['pipe', 'pipe', 'ignore'] });
        exited = new Promise((resolve) => {
          let finished = false;
          const finish = (code) => { if (finished) return; finished = true; if (buffer) { handle(buffer); buffer = ''; } resolve(code); };
          if (child.stdout) {
            child.stdout.setEncoding('utf8');
            child.stdout.on('data', (chunk) => {
              buffer += chunk;
              let i;
              while ((i = buffer.indexOf('\n')) >= 0) { const l = buffer.slice(0, i); buffer = buffer.slice(i + 1); handle(l); }
            });
          }
          child.on('error', (e) => { st.error = WORDS.startFailed.replace('{why}', e.message); finish(null); });
          child.on('close', (code) => finish(code));
        });
        await new Promise((resolve, reject) => { child.stdin.on('error', () => {}); child.stdin.end(line, (e) => (e ? reject(e) : resolve())); });
      });
    } catch (e) {
      if (!child) throw new Error(WORDS.keyDenied);
    }
    const code = await exited;
    return { code, done };
  }

  async function run(opts) {
    const identity = getIdentity();
    const created = [];   // what this run made and may remove if the start never began
    let folder;
    if (opts.way === 'folder') folder = opts.folder;
    else folder = path.join(opts.parent, opts.name);
    try {
      if (!identity || !identity.login) return fail(WORDS.notSignedIn);
      if (!identity.fingerprint) return fail(WORDS.noFingerprint);
      const blocked = await prepareOwnerKey();
      if (blocked) return fail(blocked.text, blocked.terminal ? { terminalLine: startLine() } : {});
      if (opts.way === 'folder') {
        let isDir = false;
        try { isDir = fsx.statSync(folder).isDirectory(); } catch { isDir = false; }
        if (!isDir) return fail(WORDS.badFolder);
      } else {
        let parentOk = false;
        try { parentOk = fsx.statSync(opts.parent).isDirectory(); } catch { parentOk = false; }
        if (!parentOk) return fail(WORDS.badParent);
        if (fsx.existsSync(folder)) return fail(WORDS.folderTaken.replace('{name}', opts.name));
        try { fsx.mkdirSync(folder); created.push(folder); } catch (e) { return fail(WORDS.makeFailed.replace('{why}', e.code || e.message)); }
        tick('folder');
        try {
          fsx.writeFileSync(path.join(folder, 'README.md'), readmeText(opts.name, opts.sentence), { flag: 'wx' });
          await git(['init', '-b', 'main'], folder);
          let gitName = ''; let gitEmail = '';
          try { gitName = await git(['config', '--get', 'user.name'], folder); } catch { gitName = ''; }
          try { gitEmail = await git(['config', '--get', 'user.email'], folder); } catch { gitEmail = ''; }
          const who = ['-c', `user.name=${gitName || identity.login}`, '-c', `user.email=${gitEmail || `${identity.login}@users.noreply.github.com`}`];
          await git(['add', 'README.md'], folder);
          await git([...who, 'commit', '-q', '-m', 'First commit'], folder);
        } catch (e) { return fail(WORDS.makeFailed.replace('{why}', (e && (e.code || e.message)) || 'git')); }
        tick('git');
        if (opts.makeRepo) {
          if (!createTeamRepo) return fail(WORDS.repoUnavailable);
          let repo;
          try {
            repo = await createTeamRepo({ name: opts.name.replace(/ +/g, '-'), description: opts.sentence, onCode: ({ userCode, address }) => { st.repoCode = { userCode: String(userCode), address: String(address) }; } });
          } catch (e) { return fail(WORDS.repoFailed.replace('{why}', (e && e.message) || 'no reason given')); }
          st.repoCode = null;
          tick('repo');
          try {
            await git(['remote', 'add', 'origin', repo.cloneUrl], folder);
            await git(['push', '-u', 'origin', 'main'], folder);
          } catch { say(WORDS.pushFailed); }
        }
      }
      st.phase = 'working';
      let result;
      try { result = await runStart(folder, identity.login, identity.fingerprint, personFromLogin(identity.login)); } catch (e) { return fail(e.message); }
      created.length = 0;   // the start began: what it left is kept, whatever happens next
      if (result.code !== 0 || !result.done) {
        return fail(st.error || WORDS.startStopped.replace('{code}', String(result.code)));
      }
      const { home, copy } = result.done;
      if (!plainPath(home) || !plainPath(copy)) return fail(WORDS.startFailed.replace('{why}', 'it did not say where it kept the project'));
      if (opts.way === 'empty') {
        try {
          const file = path.join(home, 'setup.json');
          fsx.writeFileSync(file, `${JSON.stringify(setupJson(opts, now()))}\n`, { mode: 0o600 });
          fsx.chmodSync(file, 0o600);
        } catch (e) { say(WORDS.setupFailed.replace('{why}', e.code || e.message)); }
      }
      st.phase = 'done';
      await showTeamHome(copy, opts.way === 'empty' ? '#/first-plan' : '#/product');
    } catch (e) {
      fail(WORDS.startFailed.replace('{why}', (e && e.message) || 'unknown'));
    } finally {
      if (st.phase === 'failed') {   // a folder made here and never started is taken away again (only the folder this run made)
        for (const f of created) { try { fsx.rmSync(f, { recursive: true, force: true }); } catch { /* left; the person can delete it */ } }
      }
      busy = false;
    }
    return undefined;
  }

  // Answers { ok: true } (running in the background) or { ok: false, reason }.
  function startProject(raw) {
    let opts;
    try { opts = checkOptions(raw); } catch (e) { return { ok: false, reason: e.message }; }
    if (busy) return { ok: false, reason: WORDS.busy };
    if (!getIdentity()) return { ok: false, reason: WORDS.notSignedIn };
    busy = true;
    st = freshState();
    st.way = opts.way;
    st.steps = stepsFor(opts);
    st.phase = 'preparing';
    run(opts);
    return { ok: true };
  }

  return { startProject, state, checkOptions };
}

function register(ctx) {
  const { ipcMain, dialog, fromBundledPage } = ctx;
  // Making a repository needs the app's GitHub client id and addresses; main.js hands them in as `githubClientId` and
  // `githubAddresses` ({ base, api }), or a ready `createTeamRepo` function. Without them the box fails in one plain line.
  let createTeamRepo = ctx.createTeamRepo || null;
  if (!createTeamRepo && ctx.githubClientId) {
    const repocreate = require('./repocreate.js');
    const addr = ctx.githubAddresses || {};
    createTeamRepo = (o) => repocreate.createTeamRepo({ ...o, fetch: ctx.fetch || globalThis.fetch, clientId: ctx.githubClientId, ...(addr.base ? { base: addr.base } : {}), ...(addr.api ? { api: addr.api } : {}) });
  }
  const runner = createStartRunner({
    spawn: ctx.spawn || childProcess.spawn, ownerkey: ctx.ownerkey || require('./ownerkey.js'), python: ctx.pythonPath, repoRoot: ctx.repoRoot,
    product: ctx.product, getIdentity: ctx.getIdentity, showTeamHome: ctx.showTeamHome, createTeamRepo, env: process.env,
  });
  // every call: from one of the app's own pages, and only while the switch app_setup is on (as setupflow.js)
  const allowed = async (e) => { try { return fromBundledPage(e) && (await ctx.switchesNow()).app_setup === true; } catch { return false; } };
  ipcMain.handle('relate:setup-start-pick', async (e, kind) => {
    if (!(await allowed(e))) return null;
    if (kind !== 'project' && kind !== 'parent') return null;
    if (ctx.selfTestPath()) return { cancelled: true };   // a self-test never opens a picker
    const r = await dialog.showOpenDialog(ctx.getWin(), kind === 'project'
      ? { title: WORDS.pickProject, buttonLabel: WORDS.pickButton, properties: ['openDirectory'] }
      : { title: WORDS.pickParent, buttonLabel: WORDS.pickButton, properties: ['openDirectory', 'createDirectory'] });
    if (r.canceled || !Array.isArray(r.filePaths) || !r.filePaths[0] || !plainPath(r.filePaths[0])) return { cancelled: true };
    return { folder: r.filePaths[0] };
  });
  ipcMain.handle('relate:setup-start-project', async (e, opts) => ((await allowed(e)) ? runner.startProject(opts) : null));
  ipcMain.handle('relate:setup-start-state', async (e) => ((await allowed(e)) ? runner.state() : null));
}

module.exports = { register, createStartRunner, checkOptions, personFromLogin, readmeText, setupJson, START_STEPS, STEP_TEXT };
