'use strict';
// desktop/startrun.js with a fake spawn, fake dialog and fake owner key. The folder, the README and the git commit are real, in a temporary folder
// (git's own configuration is switched off so nothing of this Mac's is read); no Keychain, no real `start`, no network.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const { execFileSync } = require('node:child_process');
const BIRDS = path.resolve('/Users/x/Projects/birds');   // a rooted path on this machine (drive letter on Windows)
const { createStartRunner, checkOptions, personFromLogin, register, START_STEPS, STEP_TEXT } = require('../startrun.js');

const PEM = '-----BEGIN PRIVATE KEY-----\nSECRETSECRETSECRET\n-----END PRIVATE KEY-----\n';
const IDENTITY = { login: 'Jonathan-GH', fingerprint: 'aaaa bbbb cccc dddd' };
const SW_ON = async () => ({ app_setup: true });
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'startrun-'));

function fakeKey(over = {}) {
  const k = { calls: [], isAvailable: true, item: true, denyUse: false, ...over };
  return Object.assign(k, {
    available: () => k.isAvailable,
    has: async () => { k.calls.push('has'); return k.item; },
    make: async () => { k.calls.push('make'); k.item = true; return { publicKeyB64: 'x', keyId: 'y' }; },
    importFile: async (p) => { k.calls.push(['importFile', p]); k.item = true; return {}; },
    use: async (reason, fn) => { k.calls.push(['use', reason]); if (k.denyUse) throw new Error('denied'); const buf = Buffer.from(PEM); try { return await fn(buf); } finally { buf.fill(0); } },
  });
}

// A fake `start`: `script(child, writtenLine)` says what it prints once the key line arrives.
function fakeSpawn(script) {
  const calls = [];
  const spawn = (program, args, opts) => {
    const child = new EventEmitter();
    child.stdout = new EventEmitter(); child.stdout.setEncoding = () => {};
    child.stdin = new EventEmitter();
    const call = { program, args, opts, line: null };
    calls.push(call);
    child.stdin.end = (line, cb) => {
      call.line = line;
      cb();
      setImmediate(() => script(child, call));
    };
    child.emit2 = (obj) => child.stdout.emit('data', `${JSON.stringify(obj)}\n`);
    return child;
  };
  spawn.calls = calls;
  return spawn;
}

const happy = (home, copy, project) => (child) => {
  for (const key of START_STEPS.slice(0, -1)) child.emit2({ event: 'step', key, text: 'x' });
  child.emit2({ event: 'say', text: 'Ready.' });
  child.emit2({ event: 'step', key: 'done', text: 'x', home, copy, port: 8771, project });
  child.emit('close', 0);
};

function world(over = {}) {
  const root = tmp();
  const home = path.join(root, 'kit-home');
  fs.mkdirSync(path.join(home, 'copy'), { recursive: true });
  fs.mkdirSync(path.join(root, 'fakehome'), { recursive: true });
  const parent = path.join(root, 'work');
  fs.mkdirSync(parent);
  const shown = [];
  const key = over.key || fakeKey();
  const spawn = over.spawn || fakeSpawn((child, call) => happy(home, path.join(home, 'copy'), call.opts.cwd)(child));
  const env = { PATH: process.env.PATH, HOME: path.join(root, 'fakehome'), GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' };
  const runner = createStartRunner({
    spawn, ownerkey: key, python: '/fake/python', repoRoot: '/fake/repo', product: 'relate-hackathon', getIdentity: () => (over.identity === undefined ? IDENTITY : over.identity),
    showTeamHome: async (copy, hash) => { shown.push([copy, hash]); }, homedir: () => path.join(root, 'fakehome'), env, createTeamRepo: over.createTeamRepo || null,
  });
  return { root, home, parent, shown, key, spawn, runner };
}

async function finish(runner) {
  for (let i = 0; i < 400; i++) {
    const s = runner.state();
    if (s.phase === 'done' || s.phase === 'failed') return s;
    await new Promise((r) => setTimeout(r, 10));
  }
  throw new Error(`never finished: ${JSON.stringify(runner.state())}`);
}

const EMPTY = (w, over = {}) => ({ way: 'empty', name: 'Bird Tracker', sentence: 'A  page that\nshows which birds visit.', parent: w.parent, kind: 'website', team: [{ github: 'emma-gh', person: 'Emma' }], makeRepo: false, ...over });

test('the steps the page ticks are the ones start --events sends', () => {
  assert.deepEqual(START_STEPS, ['copy', 'page', 'slips', 'up', 'hooks', 'done']);
  for (const k of START_STEPS) assert.ok(STEP_TEXT[k]);
});

test('the team name is made from the GitHub login the way start.py wants it', () => {
  assert.equal(personFromLogin('Jonathan-GH'), 'jonathan-gh');
  assert.equal(personFromLogin('9lives'), 'p-9lives');
  assert.equal(personFromLogin('owner'), 'owner-1');
  assert.match(personFromLogin('a'.repeat(39)), /^[a-z][a-z0-9-]{0,22}$/);
});

test('every bad argument is refused with a plain line before anything is made', () => {
  const ok = { way: 'empty', name: 'Birds', sentence: 'x', parent: path.resolve('/tmp'), kind: 'cli', team: [], makeRepo: false };
  const bad = [
    null, 'x', [], {}, { way: 'other' },
    { way: 'folder' }, { way: 'folder', folder: 'relative/path' }, { way: 'folder', folder: '/a/../b' }, { way: 'folder', folder: '/a\0b' }, { way: 'folder', folder: 5 },
    { way: 'folder', folder: `/${'a'.repeat(5000)}` },
    { ...ok, name: '../evil' }, { ...ok, name: 'a/b' }, { ...ok, name: '' }, { ...ok, name: '.hidden' }, { ...ok, name: 'a'.repeat(61) }, { ...ok, name: 'x\0y' }, { ...ok, name: 7 },
    { ...ok, sentence: '' }, { ...ok, sentence: 'x'.repeat(301) }, { ...ok, sentence: 'a\0b' }, { ...ok, sentence: 4 },
    { ...ok, parent: 'rel' }, { ...ok, parent: '/a/../b' }, { ...ok, parent: '/a\0' },
    { ...ok, kind: 'tv' }, { ...ok, kind: undefined },
    { ...ok, team: 'emma' }, { ...ok, team: [{ github: 'bad login', person: 'E' }] }, { ...ok, team: [{ github: 'emma', person: '' }] }, { ...ok, team: [{ github: '-emma', person: 'E' }] },
    { ...ok, team: Array.from({ length: 21 }, (_, i) => ({ github: `u${i}`, person: 'P' })) }, { ...ok, team: [{ github: 'emma', person: 'x'.repeat(61) }] },
    { ...ok, makeRepo: 'yes' },
  ];
  for (const b of bad) assert.throws(() => checkOptions(b), Error, JSON.stringify(b));
  const good = checkOptions({ ...ok, sentence: ' one\n two ', team: [{ github: 'emma-gh', person: ' Emma  Lee ' }] });
  assert.equal(good.sentence, 'one two');
  assert.deepEqual(good.team, [{ github: 'emma-gh', person: 'Emma Lee' }]);
});

test('a bad request answers ok:false and starts nothing', async () => {
  const w = world();
  const r = w.runner.startProject({ way: 'empty', name: '../x' });
  assert.equal(r.ok, false);
  assert.equal(typeof r.reason, 'string');
  assert.equal(w.spawn.calls.length, 0);
  assert.equal(w.runner.state().phase, 'idle');
});

test('not signed in: the request is refused', () => {
  const w = world({ identity: null });
  assert.equal(w.runner.startProject({ way: 'folder', folder: w.parent }).ok, false);
  assert.equal(w.spawn.calls.length, 0);
});

test('folder way: start runs in that folder, the key goes only on stdin, the team copy opens on Product', async () => {
  const w = world();
  assert.deepEqual(w.runner.startProject({ way: 'folder', folder: w.parent }), { ok: true });
  const s = await finish(w.runner);
  assert.equal(s.phase, 'done', JSON.stringify(s));
  assert.equal(w.spawn.calls.length, 1);
  const c = w.spawn.calls[0];
  assert.equal(c.program, '/fake/python');
  assert.equal(c.opts.cwd, w.parent);
  assert.deepEqual(c.args.slice(0, 5), ['-u', '-m', 'gatekeeper.start', '--events', '--owner-key-stdin']);
  for (const [flag, value] of [['--github', 'Jonathan-GH'], ['--key-fingerprint', 'aaaa bbbb cccc dddd'], ['--person', 'jonathan-gh']]) assert.equal(c.args[c.args.indexOf(flag) + 1], value);
  assert.ok(c.args.includes('--no-open'));
  assert.deepEqual(JSON.parse(c.line), { owner_key_pem: PEM });
  assert.ok(c.line.endsWith('\n') && c.line.split('\n').length === 2, 'one line');
  const everything = JSON.stringify([c.args, c.opts.env, s]);
  assert.ok(!everything.includes('SECRETSECRET'), 'the key is nowhere but stdin');
  assert.deepEqual(w.shown, [[path.join(w.home, 'copy'), '#/product']]);
  assert.ok(s.steps.every((x) => x.done), JSON.stringify(s.steps));
  assert.deepEqual(s.steps.map((x) => x.key), START_STEPS);
  assert.ok(!fs.existsSync(path.join(w.home, 'setup.json')));
  assert.deepEqual(w.key.calls.map((x) => (Array.isArray(x) ? x[0] : x)), ['has', 'use']);
});

test('empty way: folder, README, first commit under the git name, setup.json after done, opens the first plan', async () => {
  const w = world();
  assert.deepEqual(w.runner.startProject(EMPTY(w)), { ok: true });
  const s = await finish(w.runner);
  assert.equal(s.phase, 'done', JSON.stringify(s));
  const folder = path.join(w.parent, 'Bird Tracker');
  assert.equal(fs.readFileSync(path.join(folder, 'README.md'), 'utf8'), '# Bird Tracker\n\nA page that shows which birds visit.\n');
  const log = execFileSync('git', ['-C', folder, 'log', '--format=%an|%ae|%s'], { encoding: 'utf8', env: { PATH: process.env.PATH, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' } }).trim();
  assert.equal(log, 'Jonathan-GH|Jonathan-GH@users.noreply.github.com|First commit');
  assert.equal(execFileSync('git', ['-C', folder, 'branch', '--show-current'], { encoding: 'utf8' }).trim(), 'main');
  assert.equal(w.spawn.calls[0].opts.cwd, folder);
  const file = path.join(w.home, 'setup.json');
  if (process.platform !== 'win32') assert.equal(fs.statSync(file).mode & 0o777, 0o600);   // Windows has no owner-only file mode
  const j = JSON.parse(fs.readFileSync(file, 'utf8'));
  assert.deepEqual(Object.keys(j), ['v', 'name', 'sentence', 'kind', 'team', 'made_at']);
  assert.equal(j.v, 1); assert.equal(j.name, 'Bird Tracker'); assert.equal(j.kind, 'website');
  assert.deepEqual(j.team, [{ github: 'emma-gh', person: 'Emma' }]);
  assert.ok(!Number.isNaN(Date.parse(j.made_at)));
  assert.deepEqual(w.shown, [[path.join(w.home, 'copy'), '#/first-plan']]);
  assert.deepEqual(s.steps.map((x) => x.key), ['folder', 'git', ...START_STEPS]);
});

test('empty way with the private team repo: the code is shown while GitHub waits, then the first commit is pushed', async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const asked = [];
  const w = world({ createTeamRepo: async (o) => { asked.push({ name: o.name, description: o.description }); o.onCode({ userCode: 'ABCD-1234', address: 'https://github.com/login/device' }); await gate; return { fullName: 'j/Bird-Tracker', cloneUrl: 'file:///nonexistent/never.git' }; } });
  w.runner.startProject(EMPTY(w, { makeRepo: true }));
  for (let i = 0; i < 200 && !w.runner.state().repoCode; i++) await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(w.runner.state().repoCode, { userCode: 'ABCD-1234', address: 'https://github.com/login/device' });
  release();
  const s = await finish(w.runner);
  assert.equal(s.phase, 'done', JSON.stringify(s));
  assert.equal(s.repoCode, null);
  assert.deepEqual(asked, [{ name: 'Bird-Tracker', description: 'A page that shows which birds visit.' }]);
  assert.ok(s.steps.find((x) => x.key === 'repo').done);
  assert.ok(s.lines.some((l) => /could not push to it/.test(l) && /cli\.github\.com/.test(l) && /gh auth login/.test(l) && !/desktop\.github\.com/.test(l)), 'a failed push is one plain line that names git sign-in, not a stop');
});

test('the team repo refused: nothing is started and the new folder is taken away again', async () => {
  const w = world({ createTeamRepo: async () => { throw new Error('You chose Cancel on GitHub, so no repository was made.'); } });
  w.runner.startProject(EMPTY(w, { makeRepo: true }));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /Cancel on GitHub/);
  assert.equal(w.spawn.calls.length, 0);
  assert.ok(!fs.existsSync(path.join(w.parent, 'Bird Tracker')));
});

test('makeRepo with no way to make one: one plain line', async () => {
  const w = world();
  w.runner.startProject(EMPTY(w, { makeRepo: true }));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /not available/);
  assert.ok(!fs.existsSync(path.join(w.parent, 'Bird Tracker')));
});

test('a folder with that name already there is never touched', async () => {
  const w = world();
  fs.mkdirSync(path.join(w.parent, 'Bird Tracker'));
  fs.writeFileSync(path.join(w.parent, 'Bird Tracker', 'mine.txt'), 'keep');
  w.runner.startProject(EMPTY(w));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /already a folder called Bird Tracker/);
  assert.equal(fs.readFileSync(path.join(w.parent, 'Bird Tracker', 'mine.txt'), 'utf8'), 'keep');
  assert.equal(w.spawn.calls.length, 0);
});

test('no Keychain program: one plain Terminal line and nothing made', async () => {
  const w = world({ key: fakeKey({ isAvailable: false }) });
  w.runner.startProject(EMPTY(w));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /Nothing was made\. In Terminal/);
  assert.equal(s.terminalLine, `${path.join('/fake/repo', 'start')} --github Jonathan-GH`);   // the GitHub path, so Terminal does not fall back to the passkey one
  assert.ok(s.error.endsWith(s.terminalLine));
  assert.equal(w.spawn.calls.length, 0);
  assert.deepEqual(fs.readdirSync(w.parent), []);
  assert.deepEqual(w.key.calls, []);
});

test('an existing owner.key with a passphrase: one Terminal line, nothing made, nothing asked', async () => {
  const w = world({ key: fakeKey({ item: false }) });
  const dir = path.join(w.root, 'fakehome', '.config', 'relate-hackathon');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'owner.key'), '{"format":"encrypted","salt":"x"}');
  w.runner.startProject(EMPTY(w));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /owner key with a passphrase/);
  assert.equal(s.terminalLine, `${path.join('/fake/repo', 'start')} --github Jonathan-GH`);
  assert.equal(w.spawn.calls.length, 0);
  assert.deepEqual(fs.readdirSync(w.parent), []);
  assert.ok(!w.key.calls.some((c) => c === 'make' || (Array.isArray(c) && c[0] === 'importFile')));
});

test('an existing owner.key with no passphrase is taken into the Keychain; with no file and no item a new key is made', async () => {
  const a = world({ key: fakeKey({ item: false }) });
  const dir = path.join(a.root, 'fakehome', '.config', 'relate-hackathon');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'owner.key'), PEM);
  a.runner.startProject({ way: 'folder', folder: a.parent });
  assert.equal((await finish(a.runner)).phase, 'done');
  assert.deepEqual(a.key.calls[1], ['importFile', path.join(dir, 'owner.key')]);
  assert.equal(fs.readFileSync(path.join(dir, 'owner.key'), 'utf8'), PEM, 'the file is not changed by the app');
  const b = world({ key: fakeKey({ item: false }) });
  b.runner.startProject({ way: 'folder', folder: b.parent });
  assert.equal((await finish(b.runner)).phase, 'done');
  assert.ok(b.key.calls.includes('make'));
});

test('the judge path then Start, empty Keychain and an unencrypted owner.key: both take the file, neither makes a second key', async () => {
  const w = world({ key: fakeKey({ item: false }) });
  const dir = path.join(w.root, 'fakehome', '.config', 'relate-hackathon');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'owner.key'), PEM);
  const judge = await require('../judgemain.js').runMake({ python: async () => JSON.stringify({ ok: true, copy_dir: '/h/judge/copy', problems: [], notes: [] }), folder: '/h/judge', setup: true, github: null,
    ownerkey: w.key, homedir: path.join(w.root, 'fakehome'), product: 'relate-hackathon' });
  assert.equal(judge.ok, true);
  w.runner.startProject({ way: 'folder', folder: w.parent });
  assert.equal((await finish(w.runner)).phase, 'done');
  assert.ok(!w.key.calls.includes('make'));
  assert.equal(w.key.calls.filter((c) => Array.isArray(c) && c[0] === 'importFile').length, 1);
});

test('the key not unlocked: nothing is started and the new folder goes away again', async () => {
  const w = world({ key: fakeKey({ denyUse: true }) });
  w.runner.startProject(EMPTY(w));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /not unlocked/);
  assert.equal(w.spawn.calls.length, 0);
  assert.ok(!fs.existsSync(path.join(w.parent, 'Bird Tracker')));
});

test('start says error: its own line is shown, the folder stays, nothing opens', async () => {
  const spawn = fakeSpawn((child) => { child.emit2({ event: 'step', key: 'copy', text: 'x' }); child.emit2({ event: 'error', text: 'port 8770 is taken by something else' }); child.emit('close', 1); });
  const w = world({ spawn });
  w.runner.startProject(EMPTY(w));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.equal(s.error, 'port 8770 is taken by something else');
  assert.ok(fs.existsSync(path.join(w.parent, 'Bird Tracker', 'README.md')));
  assert.deepEqual(w.shown, []);
  assert.ok(s.steps.find((x) => x.key === 'copy').done && !s.steps.find((x) => x.key === 'done').done);
});

test('start dies with no error event: one plain line with the exit code; junk lines are ignored', async () => {
  const spawn = fakeSpawn((child) => { child.stdout.emit('data', 'not json\n[1]\n'); child.emit('close', 7); });
  const w = world({ spawn });
  w.runner.startProject({ way: 'folder', folder: w.parent });
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /exit code 7/);
});

test('a second request while one runs is refused', async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const w = world({ spawn: fakeSpawn(async (child, call) => { await gate; happy(w.home, path.join(w.home, 'copy'), call.opts.cwd)(child); }) });
  assert.equal(w.runner.startProject({ way: 'folder', folder: w.parent }).ok, true);
  assert.equal(w.runner.startProject({ way: 'folder', folder: w.parent }).ok, false);
  release();
  assert.equal((await finish(w.runner)).phase, 'done');
  assert.equal(w.runner.startProject({ way: 'folder', folder: w.parent }).ok, true);
  await finish(w.runner);
});

// ---- the three channels ------------------------------------------------------------------------------------------

function fakeIpc() {
  const handlers = {};
  return { handle: (name, fn) => { handlers[name] = fn; }, handlers };
}

test('the three channels refuse a page that is not the app’s own, and the pickers answer folders or cancelled', async () => {
  const ipcMain = fakeIpc();
  const picked = [];
  const dialog = { showOpenDialog: async (win, o) => { picked.push(o); return picked.length === 3 ? { canceled: true, filePaths: [] } : { canceled: false, filePaths: [BIRDS] }; } };
  let bundled = true;
  register({ ipcMain, switchesNow: SW_ON, dialog, fromBundledPage: () => bundled, getWin: () => null, selfTestPath: () => null, getIdentity: () => null, pythonPath: '/p', repoRoot: '/r', product: 'relate-hackathon', showTeamHome() {}, ownerkey: fakeKey() });
  assert.deepEqual(Object.keys(ipcMain.handlers).sort(), ['relate:setup-start-answer', 'relate:setup-start-pick', 'relate:setup-start-project', 'relate:setup-start-state']);
  assert.deepEqual(await ipcMain.handlers['relate:setup-start-pick']({}, 'project'), { folder: BIRDS });
  assert.deepEqual(picked[0].properties, ['openDirectory']);
  assert.deepEqual(await ipcMain.handlers['relate:setup-start-pick']({}, 'parent'), { folder: BIRDS });
  assert.deepEqual(picked[1].properties, ['openDirectory', 'createDirectory']);
  assert.deepEqual(await ipcMain.handlers['relate:setup-start-pick']({}, 'project'), { cancelled: true });
  assert.equal(await ipcMain.handlers['relate:setup-start-pick']({}, 'anything-else'), null);
  assert.equal(await ipcMain.handlers['relate:setup-start-pick']({}, { toString() { return 'project'; } }), null);
  assert.equal((await ipcMain.handlers['relate:setup-start-project']({}, { way: 'folder', folder: '/x' })).ok, false, 'not signed in');
  assert.equal((await ipcMain.handlers['relate:setup-start-state']({})).phase, 'idle');
  bundled = false;
  for (const name of Object.keys(ipcMain.handlers)) assert.equal(await ipcMain.handlers[name]({}, 'project'), null, name);
  assert.equal(picked.length, 3);
});

test('a self-test never opens a picker', async () => {
  const ipcMain = fakeIpc();
  const dialog = { showOpenDialog: async () => { throw new Error('opened'); } };
  register({ ipcMain, switchesNow: SW_ON, dialog, fromBundledPage: () => true, getWin: () => null, selfTestPath: () => '/tmp/pic.png', getIdentity: () => null, pythonPath: '/p', repoRoot: '/r', product: 'x', showTeamHome() {}, ownerkey: fakeKey() });
  assert.deepEqual(await ipcMain.handlers['relate:setup-start-pick']({}, 'project'), { cancelled: true });
});

// ---- the team-repo box through register(): main.js hands in the GitHub client id and addresses, never a ready function ----
test('register wires the team-repo box to repocreate.js from githubClientId, githubAddresses and fetch (stand-in GitHub, no real one)', async () => {
  const net = require('node:net');
  const { spawn: realSpawn } = require('node:child_process');
  const isFree = (port) => new Promise((resolve) => { const sv = net.createServer(); sv.once('error', () => resolve(false)); sv.listen(port, '127.0.0.1', () => sv.close(() => resolve(true))); });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let gh = null; let port = 0; let exited = false;
  for (port = 9200; port < 9300 && !gh; port++) {
    if (!(await isFree(port))) continue;
    const child = realSpawn(process.execPath, [path.join(__dirname, 'standin', 'github.js'), String(port)], { stdio: ['ignore', 'ignore', 'ignore'], env: { PATH: '/usr/bin:/bin', STANDIN_GITHUB_LOGIN: 'jonathan-gh' } });
    child.on('exit', () => { exited = true; });
    let mine = false;
    for (let i = 0; i < 100 && !exited && !mine; i++) { try { mine = (await (await fetch(`http://127.0.0.1:${port}/_pid`)).json()).pid === child.pid; } catch { mine = false; } if (!mine) await sleep(50); }
    if (mine) gh = child; else if (!exited) child.kill();
    if (mine) break;
  }
  assert.ok(gh, 'a stand-in GitHub started');
  const base = `http://127.0.0.1:${port}`;
  const saved = { ...process.env };
  const w = world({});
  // a push must never leave this Mac: the repository's https address is rewritten to a folder that does not exist
  Object.assign(process.env, { GIT_CONFIG_COUNT: '1', GIT_CONFIG_KEY_0: 'url.file:///nonexistent/.insteadOf', GIT_CONFIG_VALUE_0: 'https://github.com/', GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1', HOME: path.join(w.root, 'fakehome') });
  try {
    const ipcMain = fakeIpc();
    const shown = [];
    register({ ipcMain, switchesNow: SW_ON, dialog: {}, fromBundledPage: () => true, getWin: () => null, selfTestPath: () => null, getIdentity: () => IDENTITY, pythonPath: '/fake/python', repoRoot: '/fake/repo',
      product: 'relate-hackathon', showTeamHome: async (copy, hash) => { shown.push([copy, hash]); }, ownerkey: fakeKey(),
      spawn: fakeSpawn((child, call) => happy(w.home, path.join(w.home, 'copy'), call.opts.cwd)(child)),
      githubClientId: 'cid', githubAddresses: { base, api: base }, fetch });
    const answer = await ipcMain.handlers['relate:setup-start-project']({}, EMPTY(w, { makeRepo: true }));
    assert.deepEqual(answer, { ok: true });
    let st = null;
    for (let i = 0; i < 600; i++) { st = await ipcMain.handlers['relate:setup-start-state']({}); if (st.phase === 'done' || st.phase === 'failed') break; await sleep(20); }
    assert.equal(st.phase, 'done', JSON.stringify(st));
    assert.ok(st.steps.find((x) => x.key === 'repo').done);
    assert.deepEqual(shown, [[path.join(w.home, 'copy'), '#/first-plan']]);
    const repos = await (await fetch(`${base}/_repos`)).json();
    assert.deepEqual(repos.map((r) => [r.name, r.private]), [['Bird-Tracker', true]]);
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in saved)) delete process.env[k];
    Object.assign(process.env, saved);
    if (!exited) { gh.kill(); }
  }
});

test('without a client id or a ready function the team-repo box fails in one plain line', async () => {
  const w = world({});
  const ipcMain = fakeIpc();
  register({ ipcMain, switchesNow: SW_ON, dialog: {}, fromBundledPage: () => true, getWin: () => null, selfTestPath: () => null, getIdentity: () => IDENTITY, pythonPath: '/p', repoRoot: '/r',
    product: 'relate-hackathon', showTeamHome() {}, ownerkey: fakeKey(), spawn: fakeSpawn(() => {}) });
  assert.deepEqual(await ipcMain.handlers['relate:setup-start-project']({}, EMPTY(w, { makeRepo: true })), { ok: true });
  let st = null;
  for (let i = 0; i < 300; i++) { st = await ipcMain.handlers['relate:setup-start-state']({}); if (st.phase === 'failed') break; await new Promise((r) => setTimeout(r, 10)); }
  assert.match(st.error, /Making a repository is not available in this build/);
});

test('with the switch app_setup off every channel answers null and runs nothing', async () => {
  const ipcMain = fakeIpc();
  const dialog = { showOpenDialog: async () => { throw new Error('opened'); } };
  const w = world();
  for (const sw of [async () => ({ app_setup: false }), async () => ({}), async () => { throw new Error('python'); }]) {
    register({ ipcMain, switchesNow: sw, dialog, fromBundledPage: () => true, getWin: () => null, selfTestPath: () => null, getIdentity: () => IDENTITY, pythonPath: '/p', repoRoot: '/r',
      product: 'relate-hackathon', showTeamHome() {}, ownerkey: fakeKey(), spawn: fakeSpawn(() => {}) });
    assert.equal(await ipcMain.handlers['relate:setup-start-pick']({}, 'project'), null);
    assert.equal(await ipcMain.handlers['relate:setup-start-project']({}, { way: 'folder', folder: w.parent }), null);
    assert.equal(await ipcMain.handlers['relate:setup-start-state']({}), null);
  }
});

test('a passphrase-locked key with the folder way: cd into the folder, start --github LOGIN, quoted when the path needs it', async () => {
  const w = world({ key: fakeKey({ item: false }) });
  const dir = path.join(w.root, 'fakehome', '.config', 'relate-hackathon');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'owner.key'), '{"format":"encrypted","salt":"x"}');
  const spaced = path.join(w.parent, "My Birds' Site");
  fs.mkdirSync(spaced);
  w.runner.startProject({ way: 'folder', folder: spaced });
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  const q = (v) => (process.platform === 'win32' ? `"${v}"` : `'${v.replace(/'/g, "'\\''")}'`);
  assert.equal(s.terminalLine, `cd ${q(spaced)} && ${path.join('/fake/repo', 'start')} --github Jonathan-GH`);
  assert.ok(s.error.endsWith(s.terminalLine));
  assert.equal(w.spawn.calls.length, 0);
});

// ---- the public-repo question: `start` asks (exit code 3, one ask event), the person answers, Yes reruns with --answer publish=yes ----
const ASK_TEXT = 'This repo is public (or the app cannot tell). Your team plan would be pushed where anyone can read it. Go on?';
const asking = (home, copy) => (child, call) => {
  if (call.args.includes('--answer')) return happy(home, copy, call.opts.cwd)(child);
  child.emit2({ event: 'ask', key: 'publish', text: ASK_TEXT });
  return child.emit('close', 3);
};
async function waitFor(runner, phase) {
  for (let i = 0; i < 400 && runner.state().phase !== phase; i++) await new Promise((r) => setTimeout(r, 10));
  assert.equal(runner.state().phase, phase, JSON.stringify(runner.state()));
}

test('ask publish, answer Yes: nothing runs again until the answer, then the same command runs with --answer publish=yes and finishes', async () => {
  const w0 = world();
  const spawn = fakeSpawn((child, call) => asking(w0.home, path.join(w0.home, 'copy'))(child, call));
  const w2 = world({ spawn });
  assert.deepEqual(w2.runner.startProject({ way: 'folder', folder: w2.parent }), { ok: true });
  await waitFor(w2.runner, 'asking');
  assert.deepEqual(w2.runner.state().ask, { key: 'publish', text: ASK_TEXT });
  assert.equal(spawn.calls.length, 1);
  assert.ok(!spawn.calls[0].args.includes('--answer'));
  assert.deepEqual(w2.runner.answer('publish', 'maybe'), { ok: false });
  assert.deepEqual(w2.runner.answer('other', 'yes'), { ok: false });
  assert.deepEqual(w2.runner.answer('publish', 'yes'), { ok: true });
  assert.deepEqual(w2.runner.answer('publish', 'yes'), { ok: false }, 'one answer only');
  const s = await finish(w2.runner);
  assert.equal(s.phase, 'done', JSON.stringify(s));
  assert.equal(s.ask, null);
  assert.equal(spawn.calls.length, 2);
  const a = spawn.calls[1].args;
  assert.deepEqual(a.slice(a.indexOf('--answer')), ['--answer', 'publish=yes']);
  const first = spawn.calls[0].args;
  assert.deepEqual(a.slice(0, a.indexOf('--answer')), first, 'the same command, only the answer added');
  assert.deepEqual(JSON.parse(spawn.calls[1].line), { owner_key_pem: PEM }, 'the key goes on stdin again, never an argument');
  assert.ok(!JSON.stringify(a).includes('SECRETSECRET'));
  assert.equal(w2.shown.length, 1);
});

test('ask publish, answer No: a plain line that nothing was made, no second run, the new folder taken away', async () => {
  const w0 = world();
  const spawn = fakeSpawn((child, call) => asking(w0.home, path.join(w0.home, 'copy'))(child, call));
  const w = world({ spawn });
  w.runner.startProject(EMPTY(w));
  await waitFor(w.runner, 'asking');
  assert.deepEqual(w.runner.answer('publish', 'no'), { ok: true });
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /You chose No, so nothing was made\./);
  assert.equal(s.ask, null);
  assert.equal(spawn.calls.length, 1);
  assert.ok(!fs.existsSync(path.join(w.parent, 'Bird Tracker')), 'the folder this run made is gone');
  assert.deepEqual(w.shown, []);
});

test('ask with a key the app does not know, or exit 3 with no ask: a plain failure, never a guess', async () => {
  const odd = world({ spawn: fakeSpawn((child) => { child.emit2({ event: 'ask', key: 'other', text: 'x' }); child.emit('close', 3); }) });
  odd.runner.startProject({ way: 'folder', folder: odd.parent });
  const a = await finish(odd.runner);
  assert.equal(a.phase, 'failed');
  assert.match(a.error, /cannot ask yet\. Nothing was made/);
  const none = world({ spawn: fakeSpawn((child) => { child.emit2({ event: 'error', text: 'stopped.' }); child.emit('close', 3); }) });
  none.runner.startProject({ way: 'folder', folder: none.parent });
  const b = await finish(none.runner);
  assert.equal(b.phase, 'failed');
  assert.equal(b.error, 'stopped.');
});

test('the answer channel is the app\'s own pages only, and only while the run asks', async () => {
  const ipcMain = fakeIpc();
  let bundled = true;
  register({ ipcMain, switchesNow: SW_ON, dialog: {}, fromBundledPage: () => bundled, getWin: () => null, selfTestPath: () => null, getIdentity: () => null, pythonPath: '/p', repoRoot: '/r', product: 'x', showTeamHome() {}, ownerkey: fakeKey() });
  assert.deepEqual(await ipcMain.handlers['relate:setup-start-answer']({}, 'publish', 'yes'), { ok: false });
  bundled = false;
  assert.equal(await ipcMain.handlers['relate:setup-start-answer']({}, 'publish', 'yes'), null);
});

// ---- Start again after a failure with the same name reuses what the first press made ----
test('start fails after the folder and the repo were made: pressing Start again with the same name reuses both, makes no second repo', async () => {
  let fail = true;
  const w0 = world();
  const spawn = fakeSpawn((child, call) => {
    if (fail) { child.emit2({ event: 'error', text: 'cannot reach the repo; check your git login' }); child.emit('close', 1); return; }
    happy(w0.home, path.join(w0.home, 'copy'), call.opts.cwd)(child);
  });
  let made = 0;
  const w = world({ spawn, createTeamRepo: async () => { made += 1; return { fullName: 'j/Bird-Tracker', cloneUrl: 'file:///nonexistent/never.git' }; } });
  w.runner.startProject(EMPTY(w, { makeRepo: true }));
  const first = await finish(w.runner);
  assert.equal(first.phase, 'failed');
  assert.equal(made, 1);
  const folder = path.join(w.parent, 'Bird Tracker');
  assert.ok(fs.existsSync(path.join(folder, '.git')), 'the folder is kept after start began');
  fail = false;
  assert.deepEqual(w.runner.startProject(EMPTY(w, { makeRepo: true })), { ok: true });
  const s = await finish(w.runner);
  assert.equal(s.phase, 'done', JSON.stringify(s));
  assert.equal(made, 1, 'the repository this app made is reused');
  assert.ok(s.lines.some((l) => /Using the folder and the private repository this app already made for Bird Tracker/.test(l)));
  assert.equal(execFileSync('git', ['-C', folder, 'remote'], { encoding: 'utf8', env: { PATH: process.env.PATH, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' } }).trim(), 'origin');
});

test('a folder the app did not make is still never reused, and another name makes a new repo', async () => {
  let made = 0;
  const w = world({ createTeamRepo: async () => { made += 1; return { fullName: 'j/x', cloneUrl: 'file:///nonexistent/never.git' }; } });
  fs.mkdirSync(path.join(w.parent, 'Bird Tracker', '.git'), { recursive: true });
  w.runner.startProject(EMPTY(w, { makeRepo: true }));
  const s = await finish(w.runner);
  assert.equal(s.phase, 'failed');
  assert.match(s.error, /already a folder called Bird Tracker/);
  assert.equal(made, 0);
});

test('the repo was made and the question was answered No: the folder stays with the repo, the repo is reused on the next Start', async () => {
  const w0 = world();
  const spawn = fakeSpawn((child, call) => asking(w0.home, path.join(w0.home, 'copy'))(child, call));
  let made = 0;
  const w = world({ spawn, createTeamRepo: async () => { made += 1; return { fullName: 'j/Bird-Tracker', cloneUrl: 'file:///nonexistent/never.git' }; } });
  w.runner.startProject(EMPTY(w, { makeRepo: true }));
  await waitFor(w.runner, 'asking');
  w.runner.answer('publish', 'no');
  assert.equal((await finish(w.runner)).phase, 'failed');
  assert.ok(fs.existsSync(path.join(w.parent, 'Bird Tracker')));
  w.runner.startProject(EMPTY(w, { makeRepo: true }));
  await waitFor(w.runner, 'asking');
  assert.equal(made, 1, 'no second repository');
  w.runner.answer('publish', 'yes');
  assert.equal((await finish(w.runner)).phase, 'done');
});

test('the first push worked, then the key was refused: folder and repo stay together, Start again reuses both and the push still works', async () => {
  const bare = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'relate-bare-')), 'remote.git');
  execFileSync('git', ['init', '-q', '--bare', '-b', 'main', bare], { env: { PATH: process.env.PATH, GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' } });
  const key = fakeKey();
  const w0 = world();
  const spawn = fakeSpawn((child, call) => happy(w0.home, path.join(w0.home, 'copy'), call.opts.cwd)(child));
  let made = 0;
  const w = world({ spawn, key, createTeamRepo: async () => { made += 1; key.denyUse = true; return { fullName: 'j/Bird-Tracker', cloneUrl: bare }; } });
  const saved = { ...process.env };
  Object.assign(process.env, { GIT_CONFIG_GLOBAL: '/dev/null', GIT_CONFIG_NOSYSTEM: '1' });
  try {
    w.runner.startProject(EMPTY(w, { makeRepo: true }));
    const first = await finish(w.runner);
    assert.equal(first.phase, 'failed');
    assert.match(first.error, /not unlocked/);
    assert.equal(made, 1);
    const folder = path.join(w.parent, 'Bird Tracker');
    assert.ok(fs.existsSync(path.join(folder, '.git')), 'the folder stays with its repository');
    assert.match(execFileSync('git', ['--git-dir', bare, 'log', '--oneline'], { encoding: 'utf8' }), /First commit/, 'the first push worked');
    key.denyUse = false;
    assert.deepEqual(w.runner.startProject(EMPTY(w, { makeRepo: true })), { ok: true });
    const s = await finish(w.runner);
    assert.equal(s.phase, 'done', JSON.stringify(s));
    assert.equal(made, 1, 'no second repository');
    assert.ok(s.lines.some((l) => /Using the folder and the private repository/.test(l)));
    assert.ok(!s.lines.some((l) => /could not push/.test(l)), 'no wrong sign-in advice');
    assert.equal(fs.readdirSync(w.parent).filter((n) => n.startsWith('Bird Tracker')).length, 1, 'no second folder');
  } finally {
    for (const k of Object.keys(process.env)) if (!(k in saved)) delete process.env[k];
    Object.assign(process.env, saved);
  }
});

test('the Terminal line quotes for the platform it is for, on any OS', () => {
  const { shq } = require('../startrun');
  assert.equal(shq('/fake/repo/start', 'darwin'), '/fake/repo/start');
  assert.equal(shq("/My Birds' Site", 'darwin'), "'/My Birds'\\'' Site'");
  assert.equal(shq('\\fake\\repo\\start', 'darwin'), "'\\fake\\repo\\start'");
  assert.equal(shq('\\fake\\repo\\start', 'win32'), '\\fake\\repo\\start');
  assert.equal(shq('C:\\Users\\me\\start', 'win32'), 'C:\\Users\\me\\start');
  assert.equal(shq("C:\\Users\\me\\My Birds' Site", 'win32'), `"C:\\Users\\me\\My Birds' Site"`);
});
