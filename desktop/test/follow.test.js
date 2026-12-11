'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const lib = require('../lib.js');
const follow = require('../follow.js');
const { createJoinRunner } = require('../joinrun.js');

const STANDIN = path.join(__dirname, 'standin');
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'follow-test-'));
const tick = () => new Promise((r) => setImmediate(r));
const OFFLINE = (ref) => `Can't reach GitHub to get ${ref}. Joining waits and tries again when you're online.`;
const joinState = (extra = {}) => lib.newJoinState(1, { code: 'rj1.abc', github: 'jonathan-gh', person: 'jonathan', project: '/p/clipboard', copy: null, ...extra }, []);
// the stand-in join, run by the real runner
const standinJoin = (mode, team) => ({ spawn: (p, a, o) => spawn(p, [path.join(STANDIN, 'join.js'), ...a], o), python: process.execPath, repo: '/x',
  env: { ...process.env, RELATE_STANDIN_JOIN: mode, RELATE_STANDIN_RELEASE_TEAM: team || 'v1.2.0' } });
const until = (fn) => new Promise((res) => { const t = setInterval(() => { if (fn()) { clearInterval(t); res(); } }, 20); });

// an updater stand-in: answers in order with each result (a value or a function), saying its lines through onLine
function updaterOf(results, calls = []) {
  return (onLine) => ({ async updateWhenOnline(ref, opts) {
    calls.push(ref);
    onLine(`Getting All-Nighter ${ref}, the version your team uses`);
    const r = results.shift();
    return typeof r === 'function' ? r(onLine, opts) : r;
  } });
}
function follower(extra = {}) {
  const log = [];
  const f = follow.createFollower({
    makeUpdater: updaterOf([{ ok: true, relaunch: true }], extra.calls),
    saveResume: (d) => log.push(['save', d]), relaunch: () => log.push(['relaunch']),
    readRelease: async () => null, isBusy: () => false, ...extra });
  return { f, log };
}
const answer = (extra = {}) => ({ team: 'v1.2.0', have: 'v1.0.0', behind: true, quiet: true, words: 'Your team is on v1.2.0: Update', ...extra });

test('the runner turns a release event into phase release (exit 3), keeping the words', async () => {
  const r = createJoinRunner(standinJoin('release', 'v1.2.0'));
  await r.start({ code: 'rj1.abc', project: null });
  await until(() => r.state().pid !== null && r.state().phase === 'release');
  await new Promise((res) => setTimeout(res, 200));   // the exit comes after the event
  const s = r.state();
  assert.equal(s.phase, 'release');
  assert.deepEqual(s.release, { team: 'v1.2.0', have: 'v1.0.0', words: 'Your team is on v1.2.0: Update' });
  assert.equal(s.error, null);
});

test('a release event whose team is not a release name is only a line', async () => {
  const r = createJoinRunner(standinJoin('release', 'main; rm -rf'));
  await r.start({ code: 'rj1.abc', project: null });
  await until(() => r.state().phase === 'failed');
  assert.equal(r.state().release, null);
});

test('begin: updates, saves what is needed to carry on, then relaunches (in that order)', async () => {
  const calls = [];
  const { f, log } = follower({ calls });
  assert.equal(await f.begin('v1.2.0', { kind: 'join', join: joinState({ answers: { opencode: 'yes' } }) }), true);
  assert.deepEqual(calls, ['v1.2.0']);
  assert.deepEqual(log.map((l) => l[0]), ['save', 'relaunch']);
  assert.equal(log[0][1].kind, 'join'); assert.equal(log[0][1].release, 'v1.2.0'); assert.equal(log[0][1].join.code, 'rj1.abc');
  assert.equal(f.state().phase, 'relaunching');
  assert.equal(f.state().lines[0], 'Getting All-Nighter v1.2.0, the version your team uses');
});

test('begin refuses anything that is not a release name and never runs the updater', async () => {
  const calls = [];
  const { f } = follower({ calls });
  for (const bad of ['main', '--upload-pack=x', 'v1.2', 'v1.2.0; ls', '', null, 'a'.repeat(39), 'g'.repeat(40)]) assert.equal(await f.begin(bad, { kind: 'team' }), false);
  assert.deepEqual(calls, []);
  assert.equal(await f.begin('a'.repeat(40), { kind: 'team' }), true);   // a 40-character commit id is fine
});

test('a failed update shows its words, saves nothing, does not relaunch; Try again runs it again', async () => {
  const { f, log } = follower({ makeUpdater: updaterOf([{ ok: false, words: 'The build stopped.' }, { ok: true, relaunch: true }]) });
  assert.equal(await f.begin('v1.2.0', { kind: 'team' }), false);
  assert.deepEqual([f.state().phase, f.state().words], ['failed', 'The build stopped.']);
  assert.deepEqual(log, []);
  assert.equal(await f.retry(), true);
  assert.deepEqual(log.map((l) => l[0]), ['save', 'relaunch']);
});

test('resume file: written 0600, read once, removed; the join comes back checked', () => {
  const file = path.join(tmp(), follow.RESUME_NAME);
  follow.saveResume(file, { v: 1, release: 'v1.2.0', kind: 'join', join: joinState({ answers: { sentences: 'no' } }) });
  if (process.platform !== 'win32') assert.equal(fs.statSync(file).mode & 0o777, 0o600);   // Windows has no POSIX modes: the file sits in the person's own profile
  const got = follow.takeResume(file);
  assert.equal(got.kind, 'join'); assert.equal(got.release, 'v1.2.0');
  assert.equal(got.join.code, 'rj1.abc'); assert.deepEqual(got.join.answers, { sentences: 'no' }); assert.equal(got.join.project, '/p/clipboard');
  assert.equal(fs.existsSync(file), false);
  assert.equal(follow.takeResume(file), null);   // once
  follow.saveResume(file, { v: 1, release: 'v1.2.0', kind: 'team' });
  assert.deepEqual(follow.takeResume(file), { kind: 'team', release: 'v1.2.0' });
});

test('resume file: bad content is ignored and still removed', () => {
  const file = path.join(tmp(), follow.RESUME_NAME);
  const good = { v: 1, release: 'v1.2.0', kind: 'join', join: joinState() };
  const cases = [
    'not json', '[]', '{}', JSON.stringify({ ...good, v: 2 }), JSON.stringify({ ...good, release: 'main' }), JSON.stringify({ ...good, kind: 'other' }),
    JSON.stringify({ ...good, join: { ...good.join, finished: true } }), JSON.stringify({ ...good, join: { ...good.join, code: '' } }),
    JSON.stringify({ ...good, join: { ...good.join, way: 3 } }), JSON.stringify({ ...good, join: { ...good.join, project: 'relative/folder' } }),
    JSON.stringify({ ...good, join: null }),
  ];
  for (const c of cases) { fs.writeFileSync(file, c); assert.equal(follow.takeResume(file), null, c); assert.equal(fs.existsSync(file), false); }
  assert.equal(follow.takeResume(file), null);   // no file at all
});

test('a join, offline then online: the offline words show, it retries by itself, then updates and relaunches', async () => {
  const dir = tmp();
  const env = { RELATE_STANDIN_UPDATER: 'offline-once', RELATE_STANDIN_UPDATER_MARK: path.join(dir, 'mark'), RELATE_STANDIN_UPDATER_LOG: path.join(dir, 'log') };
  const seen = []; const log = [];
  let slept = 0;
  const f = follow.createFollower({
    makeUpdater: (onLine) => follow.createScriptUpdater({ node: process.execPath, script: path.join(STANDIN, 'updater.js'), onLine,
      spawn: (n, a, o) => spawn(n, a, { ...o, env: { ...process.env, ...env } }), sleep: async () => { slept += 1; } }),
    saveResume: () => log.push('save'), relaunch: () => log.push('relaunch'), readRelease: async () => null, isBusy: () => false,
    onChange: (s) => seen.push([s.phase, s.words]) });
  assert.equal(await f.begin('v1.2.0', { kind: 'join', join: joinState() }), true);
  assert.ok(seen.some(([p, w]) => p === 'offline' && w === OFFLINE('v1.2.0')));
  assert.equal(slept, 1);
  assert.deepEqual(log, ['save', 'relaunch']);
  assert.deepEqual(fs.readFileSync(env.RELATE_STANDIN_UPDATER_LOG, 'utf8').trim().split('\n'), ['v1.2.0', 'v1.2.0']);
  assert.equal(f.state().lines.filter((l) => l.startsWith('Getting')).length, 1);
});

test('the person can leave while it waits offline: cancel ends the wait with nothing saved', async () => {
  const log = [];
  const f = follow.createFollower({
    makeUpdater: (onLine) => ({ updateWhenOnline: (ref, { signal }) => new Promise((res) => { onLine(OFFLINE(ref)); signal.addEventListener('abort', () => res({ ok: false, aborted: true, words: 'Stopped' })); }) }),
    saveResume: () => log.push('save'), relaunch: () => log.push('relaunch'), readRelease: async () => null, isBusy: () => false });
  const running = f.begin('v1.2.0', { kind: 'team' });
  await tick();
  assert.equal(f.state().phase, 'offline');
  f.cancel();
  assert.equal(await running, false);
  assert.deepEqual([f.state().phase, log], ['idle', []]);
});

test('later updates: behind and quiet updates by itself and saves only "reopen the team"', async () => {
  const { f, log } = follower({ readRelease: async () => answer() });
  await f.check();
  assert.deepEqual(log, [['save', { v: 1, release: 'v1.2.0', kind: 'team' }], ['relaunch']]);
});

test('later updates: behind but not quiet only shows the button; pressing it updates', async () => {
  const calls = [];
  const { f, log } = follower({ readRelease: async () => answer({ quiet: false }), calls });
  await f.check();
  assert.deepEqual([calls, log], [[], []]);
  assert.deepEqual(f.state().behind, { team: 'v1.2.0', words: 'Your team is on v1.2.0: Update' });
  assert.equal(await f.press(), true);
  assert.deepEqual(log.map((l) => l[0]), ['save', 'relaunch']);
});

test('later updates: behind and quiet but the app is busy (a join or a confirm) only shows the button, and the button waits too', async () => {
  let busy = true;
  const calls = [];
  const { f, log } = follower({ readRelease: async () => answer(), isBusy: () => busy, calls });
  await f.check();
  assert.ok(f.state().behind);
  assert.equal(await f.press(), false);
  assert.deepEqual([calls, log], [[], []]);
  busy = false;
  await f.check();
  assert.deepEqual(log.map((l) => l[0]), ['save', 'relaunch']);
});

test('later updates: not behind, no team, a bad answer or a failing read never updates and clears the button', async () => {
  const calls = [];
  let next = answer({ quiet: false });
  const { f } = follower({ readRelease: async () => { if (next === 'throw') throw new Error('x'); return next; }, calls });
  for (const a of [answer({ behind: false }), answer({ team: null }), { team: 'main', have: 'v1', behind: true, quiet: true }, 'throw', null]) {
    next = answer({ quiet: false }); await f.check(); assert.ok(f.state().behind);
    next = a; await f.check();
    assert.equal(f.state().behind, null);
  }
  assert.deepEqual(calls, []);
});

test('start checks at once and then every five minutes; stop ends it', async () => {
  const timers = []; let reads = 0;
  const { f } = follower({ readRelease: async () => { reads += 1; return null; }, setTimer: (fn, ms) => { timers.push({ fn, ms }); return 7; }, clearTimer: (t) => timers.push({ cleared: t }) });
  f.start();
  await tick();
  assert.equal(reads, 1); assert.equal(timers[0].ms, 5 * 60 * 1000);
  timers[0].fn(); await tick();
  assert.equal(reads, 2);
  f.stop();
  assert.deepEqual(timers[1], { cleared: 7 });
});

test('a release already updated to in this launch is not updated to again (no relaunch loop)', async () => {
  const calls = [];
  const { f, log } = follower({ tried: ['v1.2.0'], calls, readRelease: async () => answer() });
  await f.check();
  assert.deepEqual([calls, log], [[], []]);
  assert.equal(await f.begin('v1.2.0', { kind: 'join', join: joinState() }), false);
  assert.equal(f.state().phase, 'failed'); assert.match(f.state().words, /still is not on v1\.2\.0/);
  assert.equal(await f.retry(), true);   // the person asked again
});

test('nothing runs while an update is running: a second begin and a check are refused', async () => {
  let release; const gate = new Promise((r) => { release = r; });
  const calls = [];
  const { f } = follower({ makeUpdater: updaterOf([() => gate.then(() => ({ ok: true, relaunch: true }))], calls), readRelease: async () => { calls.push('read'); return answer(); } });
  const first = f.begin('v1.2.0', { kind: 'team' });
  assert.equal(await f.begin('v1.3.0', { kind: 'team' }), false);
  assert.equal(await f.check(), null);
  release(); await first;
  assert.deepEqual(calls, ['v1.2.0']);
});

test('updaterMode: real only in a packaged non-self-test run, the stand-in only unpackaged with an absolute .js', () => {
  assert.deepEqual(lib.updaterMode({}, true), { kind: 'real' });
  assert.equal(lib.updaterMode({ RELATE_DESKTOP_SELFTEST: '/x.png' }, true), null);
  assert.equal(lib.updaterMode({ RELATE_DESKTOP_TEST_UPDATER: '/a/u.js' }, true).kind, 'real');   // the override is ignored when packaged
  assert.equal(lib.updaterMode({}, false), null);                                   // a plain unpackaged run never updates
  assert.equal(lib.updaterMode({ RELATE_DESKTOP_SELFTEST: '/x.png' }, false), null);
  assert.deepEqual(lib.updaterMode({ RELATE_DESKTOP_TEST_UPDATER: '/a/u.js' }, false), { kind: 'test', script: '/a/u.js' });
  for (const bad of ['u.js', '/a/u.sh', '/a/u.js\0']) assert.equal(lib.updaterMode({ RELATE_DESKTOP_TEST_UPDATER: bad }, false), null);
});

test('release names', () => {
  for (const ok of ['v1.2.0', 'v10.0.123', 'a'.repeat(40)]) assert.equal(lib.isRelease(ok), true, ok);
  for (const bad of ['1.2.0', 'v1.2', 'main', 'v1.2.0-rc1', 'A'.repeat(40), 'a'.repeat(41), '-v1.2.0', '', null, 5]) assert.equal(lib.isRelease(bad), false, String(bad));
});

test('the whole path: a join that meets another release updates through the stand-in updater and saves the join to resume', async () => {
  const resumeFile = path.join(tmp(), follow.RESUME_NAME);
  const log = [];
  const state = joinState();
  const f = follow.createFollower({
    makeUpdater: (onLine) => follow.createScriptUpdater({ node: process.execPath, script: path.join(STANDIN, 'updater.js'), onLine, spawn }),
    saveResume: (d) => follow.saveResume(resumeFile, d), relaunch: () => log.push('relaunch'), readRelease: async () => null, isBusy: () => false });
  const runner = createJoinRunner({ ...standinJoin('release', 'v1.2.0'),
    onChange: (s) => { if (s.phase === 'release' && f.state().phase === 'idle') f.begin(s.release.team, { kind: 'join', join: state }); } });
  await runner.start({ code: state.code, project: null });
  await until(() => log.length > 0);
  assert.deepEqual(log, ['relaunch']);
  const back = follow.takeResume(resumeFile);
  assert.equal(back.join.code, 'rj1.abc'); assert.equal(back.release, 'v1.2.0');
  assert.equal(fs.existsSync(resumeFile), false);
});

test('main.js: the real relaunch only in a packaged, non-self-test run; the updater only when updaterMode says so', () => {
  const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
  assert.match(main, /if \(app\.isPackaged && !selfTestPath\) app\.relaunch\(\)/);
  assert.equal((main.match(/app\.relaunch\(/g) || []).length, 1);
  assert.match(main, /readRelease: async \(\) => \(updaterMode && server/);
  assert.match(main, /if \(updaterMode\) follower\.start\(\)/);
  assert.match(main, /function startJoinUpdate\(release\) \{\n  if \(!updaterMode/);
});

// ---- review fixes: offline later updates, no retry loop, the owner, the resume file's order ----

const reachOf = (reached, calls = []) => (onLine) => ({ reachable: async (ref) => { calls.push(['reach', ref]); return reached(); },
  async updateWhenOnline(ref, opts) { calls.push(['update', ref, opts.later]); return { ok: true, relaunch: true }; } });

test('a later update offline stays where it is: nothing switches to the updating page, the menu line says so, the next check tries again', async () => {
  let up = false; const calls = []; const seen = [];
  const { f, log } = follower({ makeUpdater: reachOf(() => up, calls), readRelease: async () => answer(), onChange: (s) => seen.push(s.phase) });
  await f.check();
  assert.deepEqual(calls, [['reach', 'v1.2.0']]);
  assert.equal(f.state().phase, 'idle');
  assert.ok(!seen.includes('updating'));
  assert.equal(f.state().behind.words, "Can't reach GitHub to get v1.2.0. All-Nighter tries again when you're online.");
  assert.doesNotMatch(f.state().behind.words, /Joining/);
  assert.deepEqual(log, []);
  up = true;
  await f.check();   // quietly again, now it can
  assert.deepEqual(calls.map((c) => c[0]), ['reach', 'reach', 'update']);
  assert.equal(calls[2][2], true);   // told it is a later update
  assert.deepEqual(log.map((l) => l[0]), ['save', 'relaunch']);
});

test('pressing Update offline changes nothing but the menu line; pressing it online updates', async () => {
  let up = false; const calls = [];
  const { f, log } = follower({ makeUpdater: reachOf(() => up, calls), readRelease: async () => answer({ quiet: false }) });
  await f.check();
  assert.equal(await f.press(), false);
  assert.match(f.state().behind.words, /^Can't reach GitHub/);
  assert.equal(f.state().phase, 'idle');
  up = true;
  assert.equal(await f.press(), true);
  assert.deepEqual(log.map((l) => l[0]), ['save', 'relaunch']);
});

test('a join update never waits for the first question: it runs on the updating page', async () => {
  const calls = [];
  const { f } = follower({ makeUpdater: reachOf(() => false, calls) });
  assert.equal(await f.begin('v1.2.0', { kind: 'join', join: joinState() }), true);
  assert.deepEqual(calls.map((c) => c[0]), ['update']);
});

test('after a failure the update is not started again by itself; Update starts it, a new launch forgets it', async () => {
  const calls = [];
  const results = [{ ok: false, words: 'The build stopped.' }, { ok: true, relaunch: true }];
  const { f, log } = follower({ makeUpdater: updaterOf(results, calls), readRelease: async () => answer() });
  await f.check();
  assert.equal(f.state().phase, 'failed');
  await f.check(); await f.check();   // the 5-minute checks
  assert.deepEqual(calls, ['v1.2.0']);
  assert.equal(f.state().phase, 'failed');
  assert.equal(await f.press(), true);   // the person picks Update
  assert.deepEqual(calls, ['v1.2.0', 'v1.2.0']);
  assert.deepEqual(log.map((l) => l[0]), ['save', 'relaunch']);
});

test('going back from an update is not undone by the next check', async () => {
  const calls = [];
  const { f } = follower({ readRelease: async () => answer(), makeUpdater: (onLine) => ({ updateWhenOnline: (ref, { signal }) => new Promise((res) => { calls.push(ref); onLine(OFFLINE(ref)); signal.addEventListener('abort', () => res({ ok: false, aborted: true, words: 'x' })); }) }) });
  const running = f.check();
  await tick(); await tick();
  assert.equal(f.state().phase, 'offline');
  f.cancel(); await running;
  await f.check();
  assert.deepEqual(calls, ['v1.2.0']);
});

test('an owner laptop is never behind: no menu line, no update', async () => {
  const calls = [];
  const { f } = follower({ calls, readRelease: async () => answer({ owner: true }) });
  await f.check();
  assert.equal(f.state().behind, null);
  assert.equal(await f.press(), false);
  assert.deepEqual(calls, []);
  assert.equal(follow.checkedRelease(answer({ owner: true })).behind, false);
  assert.equal(follow.checkedRelease(answer({ owner: false })).behind, true);
  assert.equal(follow.checkedRelease(answer()).behind, true);   // no owner field: as before
});

test('Back is there whenever nothing has changed yet', () => {
  const g = (phase, lines = []) => follow.canGoBack({ phase, lines });
  assert.equal(g('failed'), true);
  assert.equal(g('offline', ["Can't reach GitHub to get v1.2.0. All-Nighter tries again when you're online."]), true);
  assert.equal(g('updating', ['Getting All-Nighter v1.2.0, the version your team uses']), true);
  assert.equal(g('updating', ['Getting All-Nighter v1.2.0, the version your team uses', 'Step 1 of 5: Getting uv']), false);
  assert.equal(g('relaunching'), false);
  assert.equal(g('idle'), false);
});

test('main.js: the resume file is read only after the single-instance lock is held; Back shows the team page again', () => {
  const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
  const lock = main.indexOf('const haveLock = app.requestSingleInstanceLock()');
  assert.ok(lock > 0);
  assert.equal((main.match(/requestSingleInstanceLock\(/g) || []).length, 1);
  assert.match(main, /const resumed = haveLock \? follow\.takeResume\(RESUME_FILE\) : null/);
  assert.ok(lock < main.indexOf('follow.takeResume(RESUME_FILE)'));
  assert.match(main, /if \(!haveLock\) \{\n  app\.quit\(\);/);
  assert.match(main, /canBack: follow\.canGoBack\(s\)/);
  assert.match(main, /s\.phase === 'idle' && onUpdatingPage\(\)\) show\(\)/);
});
