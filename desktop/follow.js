'use strict';
// Keeps the app on its team's release (desktop/README.md, "Updating to the team's release").
//   const f = createFollower({ makeUpdater(onLine) -> { updateWhenOnline(ref, { everyMs, signal, later }), reachable(ref) (optional) }, saveResume(data), relaunch(),
//                              readRelease() -> Promise of `gatekeeper.desktop release HOME`'s answer (or null), isBusy() -> boolean,
//                              onChange(state), tried = [refs], everyMs, setTimer, clearTimer })
//   f.begin(ref, resume)  starts the update to `ref` now (a join met a team on another release): `resume` is what the app saves
//                         before it relaunches ({kind: 'join', join} or {kind: 'team'}); returns false when one is already running
//                         a team update (`kept.kind === 'team'`) first asks `reachable(ref)`: offline, the app stays where it is (the Update line
//                         in the File menu says it cannot reach GitHub) and the next check tries again; only then does it leave the team page
//   f.check()             asks `readRelease()` once: `behind` is kept for the Update button; behind and quiet and not busy updates by itself
//                         (an owner's laptop is never behind; a release that failed or was stopped is not started by itself again in this launch)
//   f.press()             the Update button; f.retry() "Try again" after a failure; f.cancel() stops an update that is waiting
//   f.start() / f.stop()  check now and every 5 minutes / stop checking
//   canGoBack(state)      true while the updating page can go back: failed, waiting offline, or no install step has started yet
//   f.state() -> { phase: 'idle'|'updating'|'offline'|'failed'|'relaunching', ref, lines (the last 5), words, behind: {team, words} | null }
// The resume file (mode 0600, nothing secret): {v: 1, release, kind: 'join'|'team', join?}. takeResume reads it once and always removes it;
// a file that does not check out (damaged, an unknown kind, a join line that is not a join line, a release that is not a release name) is nothing.
const fs = require('node:fs');
const lib = require('./lib.js');
const { offlineWords } = require('./update.js');

const RESUME_NAME = 'resume-after-update.json';
const EVERY_MS = 5 * 60 * 1000;
const LINES_KEPT = 5;
const WORDS = {
  // stand-in words (picks page)
  reopening: 'Reopening All-Nighter…',
  // stand-in words (picks page)
  stillBehind: (ref) => `All-Nighter still is not on ${ref} after getting it. Try again, or ask the owner.`,
  // stand-in words (picks page)
  update: (ref) => `Your team is on ${ref}: Update`,
};

function saveResume(file, data) {
  fs.writeFileSync(file + '.tmp', JSON.stringify(data) + '\n', { mode: 0o600 });
  fs.chmodSync(file + '.tmp', 0o600);
  fs.renameSync(file + '.tmp', file);
}

function takeResume(file) {
  let raw = null;
  try { raw = JSON.parse(fs.readFileSync(file, 'utf8')); } catch { raw = null; }
  fs.rmSync(file, { force: true });
  if (!raw || typeof raw !== 'object' || Array.isArray(raw) || raw.v !== 1 || !lib.isRelease(raw.release)) return null;
  if (raw.kind === 'team') return { kind: 'team', release: raw.release };
  if (raw.kind !== 'join') return null;
  const join = lib.normalizeJoinState(raw.join);
  if (join.finished || !join.way || !lib.joinCheck.line(join.code) || !lib.joinCheck.folder(join.project)) return null;
  return { kind: 'join', release: raw.release, join };
}

// `gatekeeper.desktop release HOME`'s answer, checked: null when it is not one.
function checkedRelease(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  if (raw.team !== null && !lib.isRelease(raw.team)) return null;
  if (typeof raw.have !== 'string' || raw.have.length === 0 || raw.have.length > 100) return null;
  return { team: raw.team, have: raw.have, behind: raw.behind === true && raw.team !== null && raw.owner !== true, quiet: raw.quiet === true,
    owner: raw.owner === true, words: typeof raw.words === 'string' ? raw.words.slice(0, 300) : '' };
}

function createFollower(deps) {
  const everyMs = deps.everyMs || EVERY_MS;
  const setTimer = deps.setTimer || ((fn, ms) => { const t = setInterval(fn, ms); if (t.unref) t.unref(); return t; });
  const clearTimer = deps.clearTimer || clearInterval;
  const gaveUp = new Set();   // releases that failed or were stopped in this launch: only the person starts them again (Update, Try again)
  const tried = new Set(deps.tried || []);   // releases an earlier run of the app already updated to: never again in a loop
  let st = { phase: 'idle', ref: null, lines: [], words: '', behind: null };
  let resume = null;
  let ac = null;
  let checking = false;
  let reaching = false;   // a team update is asking whether GitHub can be reached, before it leaves the team page
  let timer = null;

  const changed = () => { if (deps.onChange) deps.onChange(state()); };
  function state() { return { ...st, lines: [...st.lines], behind: st.behind ? { ...st.behind } : null }; }
  const working = () => st.phase === 'updating' || st.phase === 'offline' || st.phase === 'relaunching';

  async function begin(ref, kept) {
    if (!lib.isRelease(ref) || working() || reaching) return false;
    resume = kept;
    if (tried.has(ref)) { st = { ...st, phase: 'failed', ref, lines: [], words: WORDS.stillBehind(ref) }; changed(); return false; }
    const later = Boolean(kept && kept.kind === 'team');
    const updater = deps.makeUpdater((line) => {
      const offline = line.startsWith("Can't reach GitHub");
      st.lines = [...st.lines, String(line).slice(0, 500)].slice(-LINES_KEPT);
      st.phase = offline ? 'offline' : 'updating';
      st.words = offline ? String(line).slice(0, 500) : '';
      changed();
    });
    if (later && updater.reachable) {
      // a later update leaves the team page only once GitHub answers; offline it changes nothing and the File menu line says so
      reaching = true;
      let reached = false;
      try { reached = await updater.reachable(ref); } catch { reached = false; } finally { reaching = false; }
      if (!reached) {
        if (st.behind) st = { ...st, behind: { ...st.behind, words: offlineWords(ref, true) } };
        changed();
        return false;
      }
    }
    ac = new AbortController();
    st = { ...st, phase: 'updating', ref, lines: [], words: '' };
    changed();
    let result;
    try { result = await updater.updateWhenOnline(ref, { signal: ac.signal, later }); } catch (e) { result = { ok: false, words: `Could not get All-Nighter ${ref}.` }; }
    if (result.aborted) { gaveUp.add(ref); st = { ...st, phase: 'idle', words: '' }; changed(); return false; }
    if (!(result.ok && result.relaunch)) { gaveUp.add(ref); st = { ...st, phase: 'failed', words: String(result.words || '').slice(0, 500) }; changed(); return false; }
    // saved before the app goes: a join carries on where it left off, a team just reopens
    try { deps.saveResume({ v: 1, release: ref, ...(resume.kind === 'join' ? { kind: 'join', join: resume.join } : { kind: 'team' }) }); } catch { /* a join's own file still holds it */ }
    st = { ...st, phase: 'relaunching', words: WORDS.reopening, behind: null };
    changed();
    deps.relaunch();
    return true;
  }

  async function check() {
    if (checking || working() || reaching) return null;
    checking = true;
    let answer = null;
    try { answer = checkedRelease(await deps.readRelease()); } catch { answer = null; } finally { checking = false; }
    if (!answer || !answer.behind) { if (st.behind) { st = { ...st, behind: null }; changed(); } return answer; }
    if (working()) return answer;
    st = { ...st, behind: { team: answer.team, words: answer.words || WORDS.update(answer.team) } };
    changed();
    if (answer.quiet && !deps.isBusy() && !tried.has(answer.team) && !gaveUp.has(answer.team)) await begin(answer.team, { kind: 'team' });
    return answer;
  }

  async function press() {
    if (!st.behind || working() || reaching || deps.isBusy()) return false;
    tried.delete(st.behind.team); gaveUp.delete(st.behind.team);
    return begin(st.behind.team, { kind: 'team' });
  }
  async function retry() {
    if (st.phase !== 'failed' || !st.ref || !resume) return false;
    tried.delete(st.ref); gaveUp.delete(st.ref);
    return begin(st.ref, resume);
  }
  function cancel() { if (ac) ac.abort(); if (st.phase === 'failed') { st = { ...st, phase: 'idle', words: '' }; changed(); } }
  function start() { check(); if (!timer) timer = setTimer(() => { check(); }, everyMs); }
  function stop() { if (timer) clearTimer(timer); timer = null; cancel(); }

  return { begin, check, press, retry, cancel, start, stop, state, active: working };
}

// The updating page's Back: after a failure, while waiting offline, and while nothing has been installed yet (only the "Getting ..." line so far).
function canGoBack(s) {
  if (s.phase === 'failed' || s.phase === 'offline') return true;
  return s.phase === 'updating' && !(s.lines || []).some((l) => !String(l).startsWith('Getting All-Nighter'));
}

// The unpackaged stand-in (`RELATE_DESKTOP_TEST_UPDATER=/abs/script.js`): runs `node script REF`; each stdout line is a progress line,
// exit 0 is "updated", exit 75 is "cannot reach GitHub" (retried), any other exit is a failure with the script's last stderr line.
function createScriptUpdater({ node, script, spawn, onLine, sleep }) {
  const nap = sleep || ((ms, signal) => new Promise((resolve) => {
    const t = setTimeout(done, ms);
    function done() { clearTimeout(t); if (signal) signal.removeEventListener('abort', done); resolve(); }
    if (signal) signal.addEventListener('abort', done, { once: true });
  }));
  const once = (ref) => new Promise((resolve) => {
    let err = ''; let pending = '';
    let child;
    try { child = spawn(node, [script, ref], { stdio: ['ignore', 'pipe', 'pipe'] }); } catch (e) { resolve({ code: 127, err: String(e.message) }); return; }
    child.stdout.setEncoding('utf8'); child.stderr.setEncoding('utf8');
    child.stdout.on('data', (d) => { pending += d; let i; while ((i = pending.indexOf('\n')) >= 0) { const l = pending.slice(0, i); pending = pending.slice(i + 1); if (l) onLine(l); } });
    child.stderr.on('data', (d) => { err += d; });
    child.on('error', (e) => resolve({ code: 127, err: String(e.message) }));
    child.on('close', (code) => { if (pending) onLine(pending); resolve({ code: code === null ? 1 : code, err }); });
  });
  async function updateWhenOnline(ref, opts = {}) {
    if (!lib.isRelease(ref)) return { ok: false, words: 'That version name is not one All-Nighter can get.' };
    onLine(`Getting All-Nighter ${ref}, the version your team uses`);
    let told = false;
    for (;;) {
      if (opts.signal && opts.signal.aborted) return { ok: false, aborted: true, words: 'Stopped waiting to get the new version.' };
      const r = await once(ref);
      if (r.code === 0) return { ok: true, relaunch: true };
      if (r.code !== 75) return { ok: false, words: `Could not get All-Nighter ${ref}. ${r.err.trim().split('\n').pop() || ''}`.trim() };
      if (!told) { told = true; onLine(offlineWords(ref, Boolean(opts.later))); }
      await nap(opts.everyMs || 30000, opts.signal);
    }
  }
  return { updateWhenOnline };   // no `reachable`: the stand-in cannot be asked first, so a later update waits offline on the updating page
}

module.exports = { canGoBack, RESUME_NAME, EVERY_MS, WORDS, saveResume, takeResume, checkedRelease, createFollower, createScriptUpdater };
