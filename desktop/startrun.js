'use strict';
// Starting a project in the app (switch app_setup, docs/start.md "Starting in the app"). `register(ctx)` is called by setupmain.js;
// `ctx` is documented at the top of setupmain.js. Piece P2 owns this file.
//
// Channels (every call is refused unless it comes from one of the app's own pages, `ctx.fromBundledPage(e)`):
//   relate:setup-start-pick     (kind)  'project' -> the folder picker on the folder the person's agents work in; 'parent' -> a folder
//                                       in which a new project folder is made.
//   relate:setup-start-project  (opts)  opts is { way: 'folder', folder } or
//                                       { way: 'empty', name, sentence, parent, kind: 'website'|'cli'|'phone', team: [{github, person}], makeRepo }.
//                                       Checks every argument, then runs in the background.
//   relate:setup-start-state    ()      the run so far.
//   relate:setup-start-answer   (key, value)  the person's answer to a question the run asked (startState().ask): ('publish', 'yes'|'no').
//
// The answers (ONE shape each; setup.html and start-empty.html read exactly these and nothing else):
//   startPick(kind)     { folder: '/absolute/path' }  |  { cancelled: true }  (the picker was closed; a self-test never opens it)
//                       null for another kind or a call from outside the app's own pages.
//   startProject(opts)  { ok: true }  (the run goes on in the background: its progress and its end are in startState())
//                       |  { ok: false, reason: 'one plain line' }  (nothing was made).  null from outside the app's own pages.
//   startAnswer(key, value)  { ok: true } | { ok: false }; null from outside the app's own pages.
//   startState()        { phase: 'idle'|'preparing'|'working'|'asking'|'done'|'failed', way: 'folder'|'empty'|null,
//                         ask: { key: 'publish', text } | null (phase 'asking': the run waits for startAnswer; Yes reruns `start` with --answer publish=yes),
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
  up: 'Your agent’s listener is running.',
  hooks: 'Your agents are wired in.',
  done: 'Everything is running.',
};
const START_STEPS = ['copy', 'page', 'slips', 'up', 'hooks', 'done'];

const WORDS = {
  // stand-in words (picks page)
  notSignedIn: 'Sign in with GitHub first; then you can start a project.',
  // stand-in words (picks page)
  busy: 'A project is already being started.',
  // stand-in words (picks page)
  noKeychain: 'This app cannot keep your owner key on this Mac, so it cannot start a project for you. Nothing was made. In Terminal, run: {line}',
  // stand-in words (picks page)
  encryptedKey: 'You already have an owner key with a passphrase, and this app never asks for a passphrase. Nothing was made. In Terminal, run: {line}',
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
  pushFailed: 'The private team repository was made, but this Mac\u2019s git could not push to it. Sign git in to GitHub once with GitHub\u2019s gh tool (https://cli.github.com, then gh auth login), then press Start again.',
  // stand-in words (picks page)
  repoReused: 'Using the folder and the private repository this app already made for {name}.',
  folderReused: 'Using the folder this app already made for {name}.',
  // stand-in words (picks page)
  publishNo: 'You chose No, so nothing was made.',
  // stand-in words (picks page)
  askUnknown: 'The project needs an answer this app cannot ask yet. Nothing was made.',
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
  pickProject: 'Choose the folder your agents work in',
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
  return { phase: 'idle', way: null, steps: [], lines: [], error: null, repoCode: null, terminalLine: null, ask: null };
}

// A word for the shell. POSIX: plain text stays bare, anything else goes in single quotes. Windows: backslashes and drive letters are
// ordinary path characters, so those stay bare too; a word with a space or other odd character goes in double quotes (no quote can be in a Windows path).
const shq = (v, platform = process.platform) => {
  const s = String(v);
  if (platform === 'win32') return /^[A-Za-z0-9_@%+=:,.\\/~()-]+$/.test(s) ? s : `"${s.replace(/"/g, '')}"`;
  return /^[A-Za-z0-9_@%+=:,./-]+$/.test(s) ? s : `'${s.replace(/'/g, "'\\''")}'`;
};
const ASK_ANSWERS = ['yes', 'no'];
const ASK_TIMEOUT_MS = 10 * 60 * 1000;   // a question nobody answers is "No" after this long, so the run does not stay busy for ever
const ASK_TEXT_MAX = 600;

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
  const platform = deps.platform || process.platform;
  const createTeamRepo = deps.createTeamRepo || null;
  let st = freshState();
  let busy = false;

  let pending = null;   // { key, resolve }: the question the run waits on
  let kept = null;      // { folder, name, repo }: what the last empty-way run made, kept so Start again with the same name reuses it
  const state = () => ({ ...st, steps: st.steps.map((s) => ({ ...s })), lines: [...st.lines], repoCode: st.repoCode ? { ...st.repoCode } : null, ask: st.ask ? { ...st.ask } : null });
  const say = (line) => { st.lines.push(String(line).slice(0, MAX_LINE_CHARS)); if (st.lines.length > MAX_LINES) st.lines.splice(0, st.lines.length - MAX_LINES); };
  const tick = (key) => { const s = st.steps.find((x) => x.key === key); if (s) s.done = true; };
  const fail = (text, extra = {}) => { st.phase = 'failed'; st.error = text; Object.assign(st, extra); };
  // The one Terminal line when the app cannot run `start` for the person: cd into the project folder (the folder way; the empty way has
  // made no folder yet) and `start --github LOGIN`, the GitHub path, so Terminal does not fall back to the old passkey one.
  const startLine = (folder, login) => `${folder ? `cd ${shq(folder, platform)} && ` : ''}${shq(path.join(repoRoot, 'start'), platform)}${login && LOGIN_RE.test(login) ? ` --github ${login}` : ''}`;

  function git(args, cwd, extraEnv = {}) {
    return new Promise((resolve, reject) => {
      execFile('git', args, { cwd, timeout: GIT_TIMEOUT_MS, env: { ...env, GIT_TERMINAL_PROMPT: '0', ...extraEnv } },
        (err, stdout) => (err ? reject(err) : resolve(String(stdout).trim())));
    });
  }

  // The owner key is ready, or the plain line why not. Returns null when ready.
  async function prepareOwnerKey(folder, login) {
    const line = startLine(folder, login);
    if (!ownerkey.available()) return { text: WORDS.noKeychain.replace('{line}', line), terminal: line };
    const file = path.join(homedir(), '.config', product, 'owner.key');
    try {
      if ((await ownerKeyPrepare(ownerkey, file, (f) => fsx.readFileSync(f))) === 'locked') return { text: WORDS.encryptedKey.replace('{line}', line), terminal: line };
    } catch { return { text: WORDS.keyFailed }; }
    return null;
  }

  // Runs `start` with the key on its stdin (given inside ownerkey.use). Resolves { code, done } when it exits; rejects with the
  // plain line when the key could not be given (the child was never started).
  async function runStart(folder, login, fingerprint, person, extra = []) {
    const args = ['-u', '-m', 'gatekeeper.start', '--events', '--owner-key-stdin', '--github', login, '--key-fingerprint', fingerprint, '--person', person, '--no-open', ...extra];
    const childEnv = { ...env, PYTHONPATH: path.join(repoRoot, 'src'), DO_NOT_TRACK: '1' };
    let child = null;
    let exited = null;
    let done = null;
    let ask = null;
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
      } else if (ev.event === 'ask') {
        if (isStr(ev.key)) ask = { key: ev.key, text: isStr(ev.text) ? ev.text.slice(0, ASK_TEXT_MAX) : '' };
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
    return { code, done, ask };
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
      const blocked = await prepareOwnerKey(opts.way === 'folder' ? folder : null, identity.login);
      if (blocked) return fail(blocked.text, blocked.terminal ? { terminalLine: blocked.terminal } : {});
      if (opts.way === 'folder') {
        let isDir = false;
        try { isDir = fsx.statSync(folder).isDirectory(); } catch { isDir = false; }
        if (!isDir) return fail(WORDS.badFolder);
      } else {
        let parentOk = false;
        try { parentOk = fsx.statSync(opts.parent).isDirectory(); } catch { parentOk = false; }
        if (!parentOk) return fail(WORDS.badParent);
        // Start again after a failure with the same name: the folder and the repository this app made last time are reused, not made twice.
        const again = kept && kept.name === opts.name && kept.folder === folder;
        const sameFolder = again && fsx.existsSync(path.join(folder, '.git'));
        if (fsx.existsSync(folder) && !sameFolder) return fail(WORDS.folderTaken.replace('{name}', opts.name));
        if (sameFolder) { tick('folder'); tick('git'); say((opts.makeRepo && kept.repo ? WORDS.repoReused : WORDS.folderReused).replace('{name}', opts.name)); }
        else {
          try { fsx.mkdirSync(folder); created.push(folder); } catch (e) { return fail(WORDS.makeFailed.replace('{why}', e.code || e.message)); }
          kept = { folder, name: opts.name, repo: null };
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
        }
        if (opts.makeRepo) {
          if (!createTeamRepo) return fail(WORDS.repoUnavailable);
          let repo = kept.repo;
          if (!repo) {
            try {
              repo = await createTeamRepo({ name: opts.name.replace(/ +/g, '-'), description: opts.sentence, onCode: ({ userCode, address }) => { st.repoCode = { userCode: String(userCode), address: String(address) }; } });
            } catch (e) { return fail(WORDS.repoFailed.replace('{why}', (e && e.message) || 'no reason given')); }
            kept.repo = repo;
          }
          st.repoCode = null;
          tick('repo');
          try {
            let hasRemote = true;
            try { await git(['remote', 'get-url', 'origin'], folder); } catch { hasRemote = false; }
            if (!hasRemote) await git(['remote', 'add', 'origin', repo.cloneUrl], folder);
            await git(['push', '-u', 'origin', 'main'], folder);
          } catch { say(WORDS.pushFailed); }
        }
      }
      st.phase = 'working';
      const login = identity.login;
      const person = personFromLogin(login);
      let result;
      try { result = await runStart(folder, login, identity.fingerprint, person); } catch (e) { return fail(e.message); }
      // `start` asks before it makes anything when the repo is public or unknown (exit code 3, one `ask` event): the person answers on
      // the page, and Yes runs the same command again with --answer publish=yes.
      if (result.code === 3 && result.ask && !result.done) {
        if (result.ask.key !== 'publish') return fail(WORDS.askUnknown);
        if (!(await askPerson(result.ask))) return fail(WORDS.publishNo);
        st.phase = 'working'; st.error = null;
        try { result = await runStart(folder, login, identity.fingerprint, person, ['--answer', 'publish=yes']); } catch (e) { return fail(e.message); }
      }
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
      kept = null;
      await showTeamHome(copy, opts.way === 'empty' ? '#/first-plan' : '#/product');
    } catch (e) {
      fail(WORDS.startFailed.replace('{why}', (e && e.message) || 'unknown'));
    } finally {
      if (st.phase === 'failed') {   // a folder made here and never started is taken away again (only the folder this run made), unless its private repository was made and
        // pushed: folder and repository stay together so Start again reuses both
        for (const f of created) {
          if (kept && kept.repo && kept.folder === f) continue;
          try { fsx.rmSync(f, { recursive: true, force: true }); if (kept && kept.folder === f) kept.folder = null; } catch { /* left; the person can delete it */ }
        }
      }
      busy = false;
    }
    return undefined;
  }

  // Shows the question on the page (phase 'asking') and waits for startAnswer; true on Yes. No answer for ASK_TIMEOUT_MS is No.
  function askPerson(ask) {
    return new Promise((resolve) => {
      const timer = setTimeout(() => answer(ask.key, 'no'), ASK_TIMEOUT_MS);
      if (timer.unref) timer.unref();
      pending = { key: ask.key, resolve: (yes) => { clearTimeout(timer); resolve(yes); } };
      st.ask = ask;
      st.phase = 'asking';
    });
  }

  // The page's answer. { ok: true } when the run was waiting on that question.
  function answer(key, value) {
    if (!pending || pending.key !== key || !ASK_ANSWERS.includes(value)) return { ok: false };
    const { resolve } = pending;
    pending = null;
    st.ask = null;
    st.phase = 'working';
    resolve(value === 'yes');
    return { ok: true };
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

  return { startProject, state, answer, checkOptions };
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
  ipcMain.handle('relate:setup-start-answer', async (e, key, value) => ((await allowed(e)) ? runner.answer(String(key), String(value)) : null));
}

module.exports = { shq, register, createStartRunner, checkOptions, personFromLogin, readmeText, setupJson, START_STEPS, STEP_TEXT };
