'use strict';
// Gets the app onto its team's release (desktop/README.md, "Updating to the team's release").
// Later code (the join, the app's windows) calls:
//   const u = createUpdater({ kitDir, platform, run, fetch, onLine, sleep, repo });
//   await u.update('v1.2.0')              -> { ok: true, relaunch: true, app }   (the caller relaunches the app)
//                                          | { ok: false, offline: true, words }  (nothing changed; words are for the screen)
//                                          | { ok: false, words }                 (a plain line why; the kit is back on the version it had)
//   await u.reachable(ref)                -> boolean: can GitHub be reached (changes nothing; a later update asks before it leaves the team page)
//   await u.updateWhenOnline(ref, { everyMs = 30000, signal, later })  -> the first result that is not offline, or { ok: false, aborted: true, words }
//                                          (retries by itself while offline; `signal` is an AbortSignal and also stops an update that has changed nothing yet;
//                                           `later` is a later update of an open team, which has its own offline words)
//   onLine(text): called with plain lines while it works ("Getting All-Nighter v1.2.0, the version your team uses", then one per install step, and the offline words once when updateWhenOnline first cannot reach GitHub).
// Seams: run(file, args, { cwd, env, onLine }) -> Promise<{ code, out, err }> (onLine gets each stdout line; default spawns the program),
//   fetch (default global fetch; used on Windows only), sleep(ms, signal) -> Promise (default a timer that ends early on abort).
// Mac: kitDir is the person's own kit folder (a git clone). The updater fetches the tag, refuses when the kit has local changes (it never
//   stashes, resets or discards), checks the version out, runs `bash <kit>/install.sh --update` with RELATE_DIR=<kit> (which prints
//   `Step N of M: words` lines and ends with one `UPDATE DONE <ref> <app path>` line), and on any failure puts the kit back where it was and, when the install got as far as the packages (step 2 on),
//   runs the kit's `./setup` again so `.venv` and `.tools/relate` match the old checkout too; when that fails the words say the folder needs the install line again.
// Windows: downloads the release's installer and runs it quietly for this user only. Never Terminal, never sudo or an administrator prompt.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const childProcess = require('node:child_process');

// The Windows planner (branches build/windows-*) sets these two to match its installer's file name on the release page and its silent flags.
const WINDOWS_ASSET = 'All-Nighter-Setup.exe';
const WINDOWS_FLAGS = ['/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER'];

const DEFAULT_REPO = 'youjonathan/relate-hackathon';
const REF_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._/-]*$/;
const STEP_PATTERN = /^Step (\d+) of (\d+)(?: \([^)]*\))?: (.+)$/;
const DONE_PATTERN = /^UPDATE DONE (\S+) (.+)$/;
const GIT_ENV = { GIT_TERMINAL_PROMPT: '0' };
// What install.sh gives ./setup: uv lives in ~/.local/bin, which a Finder-launched app's PATH lacks
const setupEnv = (kitDir) => ({ ...process.env, RELATE_DIR: kitDir, PATH: `${path.join(os.homedir(), '.local', 'bin')}${path.delimiter}${process.env.PATH || ''}`, UV_CACHE_DIR: path.join(kitDir, '.tools', 'uv-cache') });
const DEFAULT_EVERY_MS = 30000;

// `later`: a later update of a team already open (not a join), whose words never say "Joining"
function offlineWords(ref, later = false) {
  return later ? `Can't reach GitHub to get ${ref}. All-Nighter tries again when you're online.`
    : `Can't reach GitHub to get ${ref}. Joining waits and tries again when you're online.`;
}

function defaultRun(file, args, opts = {}) {
  return new Promise((resolve) => {
    let child;
    try {
      child = childProcess.spawn(file, args, { cwd: opts.cwd, env: opts.env || process.env, stdio: ['ignore', 'pipe', 'pipe'] });
    } catch (e) { resolve({ code: 127, out: '', err: String(e.message) }); return; }
    let out = ''; let err = ''; let pending = '';
    child.stdout.on('data', (d) => {
      out += d; pending += d;
      let i;
      while ((i = pending.indexOf('\n')) >= 0) { const line = pending.slice(0, i).replace(/\r$/, ''); pending = pending.slice(i + 1); if (opts.onLine) opts.onLine(line); }
    });
    child.stderr.on('data', (d) => { err += d; });
    child.on('error', (e) => resolve({ code: 127, out, err: err + String(e.message) }));
    child.on('close', (code) => {
      if (pending && opts.onLine) opts.onLine(pending.replace(/\r$/, ''));
      resolve({ code: code === null ? 1 : code, out, err });
    });
  });
}

function defaultSleep(ms, signal) {
  return new Promise((resolve) => {
    if (signal && signal.aborted) { resolve(); return; }
    const t = setTimeout(done, ms);
    function done() { clearTimeout(t); if (signal) signal.removeEventListener('abort', done); resolve(); }
    if (signal) signal.addEventListener('abort', done, { once: true });
  });
}

const lastLine = (s) => String(s || '').split('\n').map((l) => l.trim()).filter(Boolean).pop() || '';

function createUpdater(deps) {
  const { kitDir, platform = process.platform, repo = DEFAULT_REPO } = deps;
  const run = deps.run || defaultRun;
  const doFetch = deps.fetch || (typeof fetch === 'function' ? fetch : null);
  const sleep = deps.sleep || defaultSleep;
  const say = (t) => { if (deps.onLine) deps.onLine(t); };
  let busy = false;

  const git = (args, opts = {}) => run('git', ['-C', kitDir, ...args], { env: { ...process.env, ...GIT_ENV }, ...opts });

  const fetchTags = () => git(['-c', 'http.lowSpeedLimit=1', '-c', 'http.lowSpeedTime=20', 'fetch', '--quiet', '--tags', 'origin']);
  const stopped = { ok: false, aborted: true, words: 'Stopped waiting to get the new version.' };

  // Can GitHub be reached? Changes nothing but the fetched tags; the caller asks before it leaves a page for the update.
  async function reachable(ref) {
    if (platform === 'win32') {
      if (!doFetch) return false;
      try { await doFetch(`https://github.com/${repo}/releases/download/${ref}/${WINDOWS_ASSET}`, { method: 'HEAD' }); return true; } catch { return false; }
    }
    return (await fetchTags()).code === 0;
  }

  async function updateMac(ref, later, signal) {
    // fetch: no answer from GitHub is "offline", not a failure
    const fetched = await fetchTags();
    if (fetched.code !== 0) return { ok: false, offline: true, words: offlineWords(ref, later) };
    const target = await git(['rev-parse', '-q', '--verify', `${ref}^{commit}`]);
    if (target.code !== 0) return { ok: false, words: `Your team's version ${ref} is not on GitHub, so All-Nighter was not changed.` };
    const dirty = await git(['status', '--porcelain', '--untracked-files=no']);
    if (dirty.code !== 0) return { ok: false, words: `All-Nighter's own folder could not be read, so it was not changed.` };
    if (dirty.out.trim()) return { ok: false, words: `The All-Nighter folder (${kitDir}) has changes of your own, so it was not changed to ${ref}. Save or undo them, then try again.` };

    // where the kit is now, to put it back on any failure
    const branch = lastLine((await git(['symbolic-ref', '-q', '--short', 'HEAD'])).out);
    const before = lastLine((await git(['rev-parse', 'HEAD'])).out);
    const restore = async () => {
      if (branch) await git(['checkout', '--quiet', branch]);
      else if (before) await git(['checkout', '--quiet', '--detach', before]);
    };

    if (signal && signal.aborted) return stopped;   // the person went back before anything changed
    const checkedOut = await git(['checkout', '--quiet', '--detach', target.out.trim()]);
    if (checkedOut.code !== 0) { await restore(); return { ok: false, words: `Could not switch All-Nighter to ${ref}. ${lastLine(checkedOut.err)}`.trim() }; }

    // the person may have gone back while the kit moved: the old checkout is put back and nothing else runs; after this line Back is no longer offered (follow.js canGoBack)
    if (signal && signal.aborted) { await restore(); return stopped; }
    say('Putting the new version in place');

    let done = null;
    let step = 0;   // the furthest install step announced: from 2 on, ./setup may have put the new packages in .venv and .tools
    const installed = await run('bash', [path.join(kitDir, 'install.sh'), '--update'], {
      cwd: kitDir, env: { ...process.env, RELATE_DIR: kitDir },
      onLine: (line) => {
        const m = STEP_PATTERN.exec(line);
        if (m) step = Math.max(step, Number(m[1]));
        if (m) say(`Step ${m[1]} of ${m[2]}: ${m[3]}`);
        const d = DONE_PATTERN.exec(line);
        if (d) done = { ref: d[1], app: d[2].trim() };
      },
    });
    if (installed.code !== 0 || !done) {
      const why = lastLine(installed.err) || lastLine(installed.out.split('\n').filter((l) => !STEP_PATTERN.test(l)).join('\n'));
      await restore();
      const head = `Could not get All-Nighter ${ref}${why ? `: ${why}` : '.'}`;
      // the old checkout is back; its own packages are put back too (the kit's ./setup only installs the pinned packages, it never rebuilds the app)
      if (step >= 2) {
        const again = await run(path.join(kitDir, 'setup'), [], { cwd: kitDir, env: setupEnv(kitDir) });
        if (again.code !== 0) return { ok: false, words: `${head} The All-Nighter folder (${kitDir}) is half changed: paste the install line again to put it right.` };
      }
      return { ok: false, words: `${head} Your earlier version is still in place.` };
    }
    return { ok: true, relaunch: true, app: done.app };
  }

  async function updateWindows(ref, later, signal) {
    if (!doFetch) return { ok: false, words: `Could not get All-Nighter ${ref}: this computer cannot download it.` };
    const url = `https://github.com/${repo}/releases/download/${ref}/${WINDOWS_ASSET}`;
    let res;
    try { res = await doFetch(url); } catch { return { ok: false, offline: true, words: offlineWords(ref, later) }; }
    if (!res.ok) return { ok: false, words: `Your team's version ${ref} has no Windows download on GitHub, so All-Nighter was not changed.` };
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'all-nighter-update-'));
    const file = path.join(dir, WINDOWS_ASSET);
    try {
      try { fs.writeFileSync(file, Buffer.from(await res.arrayBuffer())); } catch { return { ok: false, offline: true, words: offlineWords(ref, later) }; }
      if (signal && signal.aborted) return stopped;
      say('Installing it for you (this takes a minute)');
      const ran = await run(file, WINDOWS_FLAGS, { cwd: dir, env: process.env });
      if (ran.code !== 0) return { ok: false, words: `Could not install All-Nighter ${ref}. Your earlier version is still in place.` };
      return { ok: true, relaunch: true };
    } finally { fs.rmSync(dir, { recursive: true, force: true }); }
  }

  async function attempt(ref, announce, later, signal) {
    if (typeof ref !== 'string' || !REF_PATTERN.test(ref)) return { ok: false, words: 'That version name is not one All-Nighter can get.' };
    if (busy) return { ok: false, words: 'All-Nighter is already getting a new version.' };
    busy = true;
    try {
      if (announce) say(`Getting All-Nighter ${ref}, the version your team uses`);
      return platform === 'win32' ? await updateWindows(ref, later, signal) : await updateMac(ref, later, signal);
    } catch (e) {
      return { ok: false, words: `Could not get All-Nighter ${ref}: ${String(e && e.message || e).split('\n')[0]}` };
    } finally { busy = false; }
  }

  const update = (ref, opts = {}) => attempt(ref, true, Boolean(opts.later), opts.signal);

  async function updateWhenOnline(ref, opts = {}) {
    const everyMs = opts.everyMs || DEFAULT_EVERY_MS;
    const signal = opts.signal;
    const later = Boolean(opts.later);
    let first = true;
    let told = false;
    for (;;) {
      if (signal && signal.aborted) return { ok: false, aborted: true, words: 'Stopped waiting to get the new version.' };
      const result = await attempt(ref, first, later, signal);
      first = false;
      if (!result.offline) return result;
      if (!told) { told = true; say(result.words); }   // the offline words, once, for the screen
      await sleep(everyMs, signal);
    }
  }

  return { update, updateWhenOnline, reachable };
}

module.exports = { createUpdater, offlineWords, WINDOWS_ASSET, WINDOWS_FLAGS };
