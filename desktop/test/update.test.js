'use strict';
// Tests for update.js against temporary git repos: a local bare "origin" with two tags and a stub install.sh that follows the contract
// (`Step N of M: words` lines, one `UPDATE DONE <ref> <app path>` line, a plain failing line and a non-zero exit). No network, no real install.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { createUpdater, offlineWords, WINDOWS_ASSET, WINDOWS_FLAGS } = require('../update.js');

// The stub installers are shell scripts run by bash, which a Windows runner has only as a different thing (WSL's); the Mac flow is not run there.
const NEEDS_BASH = { skip: process.platform === 'win32' && 'the Mac flow runs a shell installer' };
const G = ['-c', 'user.name=Jonathan', '-c', 'user.email=j@example.com', '-c', 'commit.gpgsign=false', '-c', 'protocol.file.allow=always'];
const git = (cwd, ...a) => execFileSync('git', [...G, ...a], { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();

// The stub installer: its mode is the text in <kit>/.git/stub-mode ('ok' or 'fail'); it records the commit it ran at in <kit>/.git/ran.
const STUB = `#!/bin/bash
set -u
[ "\${1:-}" = "--update" ] || { echo "stub: needs --update"; exit 2; }
mode=$(cat "$RELATE_DIR/.git/stub-mode" 2>/dev/null || echo ok)
echo "Step 1 of 2 (3 s so far): Getting the pinned packages"
git -C "$RELATE_DIR" rev-parse HEAD > "$RELATE_DIR/.git/ran"
if [ "$mode" = fail ]; then echo "the packages could not be installed" >&2; exit 1; fi
echo "Step 2 of 3: Running ./setup"
if [ "$mode" = fail-late ]; then echo "Step 3 of 3: Building the app"; echo "the build stopped" >&2; exit 1; fi
echo "Step 3 of 3: Building the app"
echo "UPDATE DONE $(git -C "$RELATE_DIR" describe --tags --always) $RELATE_DIR/out/All-Nighter.app"
`;

// The stub ./setup: records the commit it ran at in <kit>/.git/setup-ran; fails when <kit>/.git/setup-mode says 'fail'.
const STUB_SETUP = `#!/bin/sh
git -C "$RELATE_DIR" rev-parse HEAD >> "$RELATE_DIR/.git/setup-ran"
printf '%s\n%s\n' "$PATH" "$UV_CACHE_DIR" > "$RELATE_DIR/.git/setup-env"
[ "$(cat "$RELATE_DIR/.git/setup-mode" 2>/dev/null)" = fail ] && { echo "setup stopped: no network" >&2; exit 1; }
exit 0
`;

function makeKit() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'update-'));
  const seed = path.join(root, 'seed');
  const origin = path.join(root, 'origin.git');
  const kit = path.join(root, 'kit');
  fs.mkdirSync(seed);
  git(seed, 'init', '-q', '-b', 'main');
  fs.writeFileSync(path.join(seed, 'install.sh'), STUB, { mode: 0o755 });
  fs.writeFileSync(path.join(seed, 'setup'), STUB_SETUP, { mode: 0o755 });
  fs.writeFileSync(path.join(seed, 'version.txt'), 'one\n');
  git(seed, 'add', '.'); git(seed, 'commit', '-q', '-m', 'one'); git(seed, 'tag', 'v1.0.0');
  fs.writeFileSync(path.join(seed, 'version.txt'), 'two\n');
  git(seed, 'commit', '-q', '-am', 'two'); git(seed, 'tag', 'v2.0.0');
  git(root, 'clone', '-q', '--bare', seed, origin);
  git(root, 'clone', '-q', origin, kit);
  const at = (ref) => git(kit, 'rev-parse', `${ref}^{commit}`);
  const head = () => git(kit, 'rev-parse', 'HEAD');
  const mode = (m) => fs.writeFileSync(path.join(kit, '.git', 'stub-mode'), m);
  const setupMode = (m) => fs.writeFileSync(path.join(kit, '.git', 'setup-mode'), m);
  const setupRuns = () => { try { return fs.readFileSync(path.join(kit, '.git', 'setup-ran'), 'utf8').trim().split('\n'); } catch { return []; } };
  return { root, kit, origin, at, head, mode, setupMode, setupRuns, lines: [] };
}
// These tests are the Mac flow (git, bash install.sh), whatever machine runs them; the Windows flow has its own tests below.
const updaterFor = (k, extra = {}) => createUpdater({ kitDir: k.kit, platform: 'darwin', onLine: (l) => k.lines.push(l), ...extra });

test('update to the newer release: says what it does, passes the steps on, relaunches', NEEDS_BASH, async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v1.0.0');
  const r = await updaterFor(k).update('v2.0.0');
  assert.equal(r.ok, true); assert.equal(r.relaunch, true);
  assert.match(r.app, /All-Nighter\.app$/);
  assert.equal(k.head(), k.at('v2.0.0'));
  assert.deepEqual(k.lines, ['Getting All-Nighter v2.0.0, the version your team uses', 'Putting the new version in place', 'Step 1 of 2: Getting the pinned packages', 'Step 2 of 3: Running ./setup', 'Step 3 of 3: Building the app']);
});

test('update to an older release works the same', NEEDS_BASH, async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v2.0.0');
  const r = await updaterFor(k).update('v1.0.0');
  assert.deepEqual([r.ok, r.relaunch], [true, true]);
  assert.equal(k.head(), k.at('v1.0.0'));
});

test('a version GitHub does not have: a plain line, the kit is untouched', async () => {
  const k = makeKit(); const before = k.head();
  const r = await updaterFor(k).update('v9.9.9');
  assert.equal(r.ok, false); assert.equal(r.offline, undefined);
  assert.match(r.words, /v9\.9\.9 is not on GitHub/);
  assert.equal(k.head(), before);
  assert.equal(fs.existsSync(path.join(k.kit, '.git', 'ran')), false);
});

test('a name that could pass for an option is refused before git sees it', async () => {
  const k = makeKit();
  const r = await updaterFor(k).update('--force');
  assert.equal(r.ok, false); assert.match(r.words, /not one All-Nighter can get/);
});

test('local changes: refused in one line, the changes and the checkout are left as they were', async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v1.0.0');
  fs.writeFileSync(path.join(k.kit, 'version.txt'), 'my own edit\n');
  const before = k.head();
  const r = await updaterFor(k).update('v2.0.0');
  assert.equal(r.ok, false); assert.match(r.words, /has changes of your own/);
  assert.equal(k.head(), before);
  assert.equal(fs.readFileSync(path.join(k.kit, 'version.txt'), 'utf8'), 'my own edit\n');
  assert.equal(git(k.kit, 'stash', 'list'), '');
  assert.equal(fs.existsSync(path.join(k.kit, '.git', 'ran')), false);
});

test('install failure: one plain line, the kit is back on the version it had (a branch stays a branch)', NEEDS_BASH, async () => {
  const k = makeKit(); k.mode('fail');
  git(k.kit, 'checkout', '-q', 'main'); const before = k.head();
  const r = await updaterFor(k).update('v1.0.0');
  assert.equal(r.ok, false); assert.equal(r.relaunch, undefined);
  assert.match(r.words, /the packages could not be installed/);
  assert.equal(git(k.kit, 'symbolic-ref', '--short', 'HEAD'), 'main');
  assert.equal(k.head(), before);
  assert.equal(fs.readFileSync(path.join(k.kit, '.git', 'ran'), 'utf8').trim(), k.at('v1.0.0')); // it did run at the new version
});

test('install failure before the packages step: no second ./setup', NEEDS_BASH, async () => {
  const k = makeKit(); k.mode('fail'); git(k.kit, 'checkout', '-q', '--detach', 'v2.0.0');
  const r = await updaterFor(k).update('v1.0.0');
  assert.equal(r.ok, false); assert.match(r.words, /Your earlier version is still in place/);
  assert.deepEqual(k.setupRuns(), []);
});

test('failure after ./setup: the old checkout is back and ./setup runs again on it, then "still in place" is said', NEEDS_BASH, async () => {
  const k = makeKit(); k.mode('fail-late'); git(k.kit, 'checkout', '-q', '--detach', 'v2.0.0');
  const r = await updaterFor(k).update('v1.0.0');
  assert.equal(r.ok, false); assert.equal(r.relaunch, undefined);
  assert.match(r.words, /the build stopped/); assert.match(r.words, /Your earlier version is still in place\.$/);
  assert.equal(k.head(), k.at('v2.0.0'));
  assert.deepEqual(k.setupRuns(), [k.at('v2.0.0')]);   // ./setup ran once, on the restored old checkout (the stub installer does not run it itself)
});

test('failure after ./setup, and ./setup fails again: it does not say the earlier version is in place; it says to use the install line', NEEDS_BASH, async () => {
  const k = makeKit(); k.mode('fail-late'); k.setupMode('fail'); git(k.kit, 'checkout', '-q', '--detach', 'v2.0.0');
  const r = await updaterFor(k).update('v1.0.0');
  assert.equal(r.ok, false);
  assert.doesNotMatch(r.words, /still in place/);
  assert.match(r.words, /paste the install line again/);
  assert.equal(k.head(), k.at('v2.0.0'));   // the checkout itself is back
});

test('an installer that ends without UPDATE DONE is a failure too', NEEDS_BASH, async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v1.0.0');
  const run = async (file, args, o) => (file === 'bash' ? { code: 0, out: 'Step 1 of 1: x\n', err: '' } : realRun(file, args, o));
  const realRun = (file, args, o) => new Promise((res) => {
    try { res({ code: 0, out: execFileSync(file, args, { cwd: o && o.cwd, encoding: 'utf8', env: o && o.env }), err: '' }); } catch (e) { res({ code: e.status || 1, out: String(e.stdout || ''), err: String(e.stderr || '') }); }
  });
  const r = await updaterFor(k, { run }).update('v2.0.0');
  assert.equal(r.ok, false);
  assert.equal(k.head(), k.at('v1.0.0'));
});

test('offline: the words, nothing changed; updateWhenOnline retries until GitHub answers', async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v1.0.0');
  const gone = k.origin + '.away';
  fs.renameSync(k.origin, gone);
  const u = updaterFor(k);
  const first = await u.update('v2.0.0');
  assert.deepEqual(first, { ok: false, offline: true, words: "Can't reach GitHub to get v2.0.0. Joining waits and tries again when you're online." });
  assert.equal(first.words, offlineWords('v2.0.0'));
  assert.equal(k.head(), k.at('v1.0.0'));

  k.lines.length = 0;
  let sleeps = 0;
  const sleep = async () => { sleeps += 1; if (sleeps === 2) fs.renameSync(gone, k.origin); };
  const r = await updaterFor(k, { sleep }).updateWhenOnline('v2.0.0', { everyMs: 1 });
  assert.deepEqual([r.ok, r.relaunch], [true, true]);
  assert.equal(sleeps, 2);
  assert.equal(k.lines.filter((l) => l.startsWith('Getting All-Nighter')).length, 1); // announced once, not on every retry
  assert.equal(k.head(), k.at('v2.0.0'));
});

test('a later update has its own offline words, never "Joining"; reachable says whether GitHub answers; a stopped person changes nothing', async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v1.0.0');
  assert.equal(await updaterFor(k).reachable('v2.0.0'), true);
  const gone = k.origin + '.away'; fs.renameSync(k.origin, gone);
  assert.equal(await updaterFor(k).reachable('v2.0.0'), false);
  const r = await updaterFor(k).update('v2.0.0', { later: true });
  assert.equal(r.offline, true);
  assert.equal(r.words, "Can't reach GitHub to get v2.0.0. All-Nighter tries again when you're online.");
  assert.doesNotMatch(r.words, /Joining/);
  fs.renameSync(gone, k.origin);
  const ac = new AbortController(); ac.abort();
  const stopped = await updaterFor(k).update('v2.0.0', { signal: ac.signal });
  assert.deepEqual([stopped.ok, stopped.aborted], [false, true]);
  assert.equal(k.head(), k.at('v1.0.0'));
});

test('updateWhenOnline stops when aborted', async () => {
  const k = makeKit(); fs.renameSync(k.origin, k.origin + '.away');
  const ac = new AbortController();
  const sleep = async () => ac.abort();
  const r = await updaterFor(k, { sleep }).updateWhenOnline('v2.0.0', { everyMs: 1, signal: ac.signal });
  assert.equal(r.ok, false); assert.equal(r.aborted, true);
});

test('updateWhenOnline gives a non-offline failure straight back', async () => {
  const k = makeKit();
  const r = await updaterFor(k, { sleep: async () => assert.fail('must not wait') }).updateWhenOnline('v9.9.9', { everyMs: 1 });
  assert.equal(r.ok, false); assert.match(r.words, /not on GitHub/);
});

test('a second update while one runs is turned away', async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v1.0.0');
  const u = updaterFor(k);
  const [a, b] = await Promise.all([u.update('v2.0.0'), u.update('v2.0.0')]);
  assert.equal([a, b].filter((x) => x.ok).length, 1);
  assert.match([a, b].find((x) => !x.ok).words, /already getting/);
});

test('Windows: downloads the release asset, runs it with the silent flags, relaunches, cleans up', async () => {
  const urls = []; const runs = []; let sawFile = null; let runDir = null;
  const fetch = async (url) => { urls.push(url); return { ok: true, arrayBuffer: async () => new TextEncoder().encode('MZ-installer').buffer }; };
  const run = async (file, args, o) => { runs.push([path.basename(file), args]); sawFile = fs.readFileSync(file, 'utf8'); runDir = path.dirname(file); return { code: 0, out: '', err: '' }; };
  const lines = [];
  const r = await createUpdater({ kitDir: 'C:\\kit', platform: 'win32', fetch, run, onLine: (l) => lines.push(l) }).update('v2.0.0');
  assert.deepEqual(r, { ok: true, relaunch: true });
  assert.deepEqual(urls, [`https://github.com/youjonathan/relate-hackathon/releases/download/v2.0.0/${WINDOWS_ASSET}`]);
  assert.deepEqual(runs, [[WINDOWS_ASSET, WINDOWS_FLAGS]]);
  assert.equal(sawFile, 'MZ-installer');
  assert.equal(fs.existsSync(runDir), false);
  assert.equal(lines[0], 'Getting All-Nighter v2.0.0, the version your team uses');
  assert.ok(!WINDOWS_FLAGS.some((f) => /runas|admin/i.test(f)));
});

test('Windows: no answer is offline, a missing asset or a failing installer is a plain line', async () => {
  const mk = (fetch, run) => createUpdater({ kitDir: 'x', platform: 'win32', fetch, run: run || (async () => ({ code: 0, out: '', err: '' })), onLine() {} });
  const off = await mk(async () => { throw new TypeError('fetch failed'); }).update('v2.0.0');
  assert.deepEqual([off.ok, off.offline, off.words], [false, true, offlineWords('v2.0.0')]);
  const missing = await mk(async () => ({ ok: false, status: 404 })).update('v2.0.0');
  assert.equal(missing.ok, false); assert.equal(missing.offline, undefined); assert.match(missing.words, /no Windows download/);
  const bad = await mk(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(2) }), async () => ({ code: 5, out: '', err: '' })).update('v2.0.0');
  assert.equal(bad.ok, false); assert.match(bad.words, /earlier version is still in place/);
});

test('the packages are put back with the PATH and uv cache that install.sh gives ./setup', NEEDS_BASH, async () => {
  const k = makeKit(); k.mode('fail-late'); git(k.kit, 'checkout', '-q', '--detach', 'v2.0.0');
  const oldPath = process.env.PATH; process.env.PATH = '/usr/bin:/bin:/usr/sbin:/sbin';
  try { await updaterFor(k).update('v1.0.0'); } finally { process.env.PATH = oldPath; }
  const [seenPath, seenCache] = fs.readFileSync(path.join(k.kit, '.git', 'setup-env'), 'utf8').trim().split('\n');
  assert.equal(seenPath, `${path.join(os.homedir(), '.local', 'bin')}:/usr/bin:/bin:/usr/sbin:/sbin`);
  assert.equal(seenCache, path.join(k.kit, '.tools', 'uv-cache'));
});

test('Back pressed while the kit moved: the old checkout is put back, the installer never runs', NEEDS_BASH, async () => {
  const k = makeKit(); git(k.kit, 'checkout', '-q', '--detach', 'v1.0.0');
  const ac = new AbortController();
  const { spawnSync } = require('node:child_process');
  const run = (file, args, opts = {}) => new Promise((resolve) => {
    const r = spawnSync(file, args, { cwd: opts.cwd, env: opts.env || process.env, encoding: 'utf8' });
    if (file === 'git' && args.includes('checkout') && args.includes('--detach') && args.includes(k.at('v2.0.0'))) ac.abort();
    resolve({ code: r.status === null ? 1 : r.status, out: r.stdout, err: r.stderr });
  });
  const r = await updaterFor(k, { run }).update('v2.0.0', { signal: ac.signal });
  assert.deepEqual([r.ok, r.aborted], [false, true]);
  assert.equal(k.head(), k.at('v1.0.0'));
  assert.equal(fs.existsSync(path.join(k.kit, '.git', 'ran')), false);
  assert.ok(!k.lines.includes('Putting the new version in place'));
});
