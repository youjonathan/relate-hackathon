'use strict';
// Runs the repo's `join` for the app and keeps its state (desktop/README.md, "Joining in the app").
// joinArgs(opts) -> string[]: the arguments after the python program, starting ['-u', '-m', 'gatekeeper.join', code, '--events'],
//   then '--no-project' when opts.project is null, '--home', opts.home when given, '--github', g when opts.github, '--person', p when opts.person,
//   '--request-only' when opts.requestOnly, '--wait-seconds', String(n) when opts.waitSeconds,
//   then '--answer', 'opencode=yes|no', '--answer', 'sentences=yes|no' and '--answer', 'sentences_agents=yes|no' for each answer given (in that order).
//   opts: { code, github = null, person = null, project = null (absolute folder), home = null (absolute), requestOnly = false, waitSeconds = null,
//           answers = null ({ opencode?, sentences?, sentences_agents?: 'yes'|'no' }), env = null (the child's
//           environment in place of the runner's) }
//   Never '--app-permission': the join pushes and fetches with the person's own git access, not with GitHub's permission to All-Nighter.
// permissionJoin({ env, isPackaged, keepOn, program, testProgram, has, repo }) -> { appPermission, env }: `appPermission` is always false
//   (the join never gets `--app-permission`; the field stays for main.js) and `env` is the child's
//   environment: the app's own without RELATE_TEST_KEYCHAIN_PROGRAM, RELATE_STANDIN_KEYCHAIN and RELATE_GITHUB_GIT, which come back only in
//   an unpackaged run whose Keychain program is the test override (`testProgram`): the repo's tests/standin_security.py, the app's own
//   RELATE_STANDIN_KEYCHAIN and RELATE_GITHUB_GIT when it has them. With `platform: 'win32'` the test variables are RELATE_SECRETSTORE and RELATE_GITHUB_GIT instead.
// createJoinRunner({ spawn, python, repo, env, onChange }) -> { start(opts) -> Promise<void>, stop() -> Promise<void>, state() }
//   state(): { phase: 'idle'|'starting'|'waiting'|'requested'|'ready'|'failed'|'stopped'|'release', keyId, grouped, copy, home, shared,
//              admitted (true once the owner's slips are installed; `up` may still be starting), copyDir, upPid,
//              lines (the last 50 "say" texts), error, stoppedWaiting, pid,
//              offers (up to 4 `offer` events, each {key, kind, text, why | file + sentences}: what `join` did not ask for lack of a terminal),
//              release ({team, have, words} once `join` said the team is on another release and made nothing (event `release`, exit 3), else null;
//                a `release` event whose `team` is not a release name is shown as a line instead),
//              wrote (the `text` of up to 10 `wrote` events, each cut to 500 characters: what the rerun with answers wrote where) }
// The child's stdout is one JSON object per line (`join --events`); every value is kept as text and nothing is evaluated.
const os = require('node:os');
const path = require('node:path');
const { isRelease } = require('./lib.js');

const MAX_LINES = 50;
const MAX_LINE_CHARS = 500;
const KILL_AFTER_MS = 5000;
const MAX_OFFERS = 4;
const MAX_OFFER_CHARS = 2000;
const MAX_OFFER_SENTENCES = 20;
const MAX_WROTE = 10;
const ANSWER_KINDS = ['opencode', 'sentences', 'sentences_agents'];

function joinArgs(opts) {
  const o = opts || {};
  const args = ['-u', '-m', 'gatekeeper.join', o.code, '--events'];
  if (o.project === null || o.project === undefined) args.push('--no-project');
  if (o.home) args.push('--home', o.home);
  if (o.github) args.push('--github', o.github);
  if (o.person) args.push('--person', o.person);
  if (o.requestOnly) args.push('--request-only');
  if (o.waitSeconds !== null && o.waitSeconds !== undefined) args.push('--wait-seconds', String(o.waitSeconds));
  for (const k of ANSWER_KINDS) {
    const v = o.answers ? o.answers[k] : null;
    if (v === 'yes' || v === 'no') args.push('--answer', `${k}=${v}`);
  }
  return args;
}

const TEST_ENV_NAMES = ['RELATE_TEST_KEYCHAIN_PROGRAM', 'RELATE_STANDIN_KEYCHAIN', 'RELATE_GITHUB_GIT'];
const WIN_TEST_ENV_NAMES = ['RELATE_SECRETSTORE', 'RELATE_GITHUB_GIT'];   // Windows: the key store's stand-in (keepwin.js) replaces the Keychain stand-in
function permissionJoin(o) {
  const env = { ...(o.env || {}) };
  for (const name of TEST_ENV_NAMES) delete env[name];
  if (o.platform === 'win32') {
    delete env.RELATE_SECRETSTORE;
    if (!o.isPackaged && o.program && o.testProgram) for (const name of WIN_TEST_ENV_NAMES) if (o.env && o.env[name]) env[name] = o.env[name];
    return { appPermission: false, env };
  }
  if (!o.isPackaged && o.program && o.testProgram) {
    env.RELATE_TEST_KEYCHAIN_PROGRAM = path.join(o.repo, 'tests', 'standin_security.py');
    for (const name of ['RELATE_STANDIN_KEYCHAIN', 'RELATE_GITHUB_GIT']) if (o.env && o.env[name]) env[name] = o.env[name];
  }
  return { appPermission: false, env };
}

function text(v) { return v === null || v === undefined ? null : String(v); }

const cut = (v) => (v === null || v === undefined ? null : String(v).slice(0, MAX_OFFER_CHARS));
function offerFrom(ev) {
  const o = { key: cut(ev.key) ?? '', kind: cut(ev.kind) ?? '', text: cut(ev.text) ?? '' };
  if (ev.why !== undefined && ev.why !== null) o.why = cut(ev.why);
  if (ev.file !== undefined && ev.file !== null) o.file = cut(ev.file);
  if (Array.isArray(ev.sentences)) o.sentences = ev.sentences.slice(0, MAX_OFFER_SENTENCES).map((x) => cut(x) ?? '');
  return o;
}

function freshState() {
  return { phase: 'idle', keyId: null, grouped: null, copy: null, home: null, shared: null, admitted: false,
    copyDir: null, upPid: null, lines: [], error: null, stoppedWaiting: false, pid: null, offers: [], wrote: [], release: null };
}

function createJoinRunner(deps) {
  const { spawn, python, repo, env, onChange } = deps;
  // Windows has no signal to a child: process.kill ends only that one process, hard, and not what it started. There the whole tree is ended.
  const kill = deps.kill || (process.platform === 'win32' ? (pid) => { require('./winproc.js').killTree(pid); } : process.kill.bind(process));
  const killAfterMs = deps.killAfterMs === undefined ? KILL_AFTER_MS : deps.killAfterMs;
  let st = freshState();
  let child = null;
  let exited = null;       // a promise that settles when the child has exited
  let stopping = false;

  function changed() { if (onChange) onChange(state()); }
  function say(line) {
    st.lines.push(String(line).slice(0, MAX_LINE_CHARS));
    if (st.lines.length > MAX_LINES) st.lines.splice(0, st.lines.length - MAX_LINES);
  }

  function handle(line) {
    if (!line.trim()) return;
    let ev = null;
    try { ev = JSON.parse(line); } catch { ev = null; }
    if (!ev || typeof ev !== 'object' || Array.isArray(ev)) { say(line); return changed(); }
    switch (ev.event) {
      case 'say': say(text(ev.text) ?? ''); break;
      case 'key_id':
        st.keyId = text(ev.key_id); st.grouped = text(ev.grouped); st.copy = text(ev.copy);
        st.home = text(ev.home); st.shared = text(ev.shared); st.phase = 'waiting';
        break;
      case 'offer': if (st.offers.length < MAX_OFFERS) st.offers.push(offerFrom(ev)); break;
      case 'wrote': if (st.wrote.length < MAX_WROTE && text(ev.text)) st.wrote.push(text(ev.text).slice(0, MAX_LINE_CHARS)); break;
      case 'release': {
        const team = text(ev.team);
        if (!isRelease(team)) { say(line); break; }
        st.release = { team, have: (text(ev.have) || '').slice(0, 100) || null, words: (text(ev.words) || '').slice(0, 300) };
        st.phase = 'release';
        break;
      }
      case 'waiting': st.phase = 'waiting'; break;
      case 'requested': st.phase = 'requested'; break;
      case 'admitted': st.admitted = true; break;
      case 'ready': st.phase = 'ready'; st.copyDir = text(ev.copy_dir); st.upPid = ev.up_pid === null || ev.up_pid === undefined ? null : Number(ev.up_pid); break;
      case 'error':
        st.phase = 'failed'; st.error = text(ev.text) ?? ''; st.stoppedWaiting = ev.stopped_waiting === true;
        break;
      default: say(line);
    }
    changed();
  }

  function start(opts) {
    if (child) return Promise.reject(new Error('A join is already running.'));
    let args;
    try {
      args = joinArgs(opts);
      if (typeof opts.code !== 'string' || !opts.code) throw new Error('No join code.');
    } catch (e) { return Promise.reject(e); }
    st = freshState();
    st.phase = 'starting';
    stopping = false;
    const cwd = opts.project || os.homedir();
    const childEnv = { ...(opts.env || env || {}), PYTHONPATH: path.join(repo, 'src'), DO_NOT_TRACK: '1' };
    let c;
    try {
      c = spawn(python, args, { cwd, env: childEnv, stdio: ['ignore', 'pipe', 'ignore'], ...(process.platform === 'win32' ? { windowsHide: true } : {}) });
    } catch (e) {
      st.phase = 'failed'; st.error = `The join could not start (${e.message}).`; changed();
      return Promise.reject(e);
    }
    child = c;
    st.pid = c.pid === undefined ? null : c.pid;
    let buffer = '';
    let done;
    exited = new Promise((r) => { done = r; });
    let finished = false;
    const finish = (code, signal) => {
      if (finished) return;
      finished = true;
      if (buffer) { handle(buffer); buffer = ''; }
      if (stopping && !['ready', 'requested', 'failed', 'release'].includes(st.phase)) st.phase = 'stopped';
      else if (!['ready', 'requested', 'failed', 'release', 'stopped'].includes(st.phase)) {
        st.phase = 'failed';
        // stand-in words (picks page)
        st.error = `The join stopped before it finished (${signal ? `signal ${signal}` : `exit code ${code}`}).`;
      }
      child = null;
      changed();
      done();
    };
    if (c.stdout) {
      c.stdout.setEncoding('utf8');
      c.stdout.on('data', (chunk) => {
        buffer += chunk;
        let i;
        while ((i = buffer.indexOf('\n')) >= 0) { const line = buffer.slice(0, i); buffer = buffer.slice(i + 1); handle(line); }
      });
    }
    c.on('error', (e) => {
      if (['ready', 'requested', 'failed', 'release'].includes(st.phase)) return;
      st.phase = 'failed';
      // stand-in words (picks page)
      st.error = `The join could not start (${e.message}).`;
      finish(null, null);
    });
    c.on('close', finish);
    changed();
    return Promise.resolve();
  }

  function stop() {
    if (!child) return Promise.resolve();
    const c = child;
    const pid = c.pid;
    const wait = exited;
    stopping = true;
    const timer = setTimeout(() => { try { kill(pid, 'SIGTERM'); } catch { /* already gone */ } }, killAfterMs);
    if (timer.unref) timer.unref();
    try { kill(pid, 'SIGINT'); } catch { /* already gone */ }
    return wait.then(() => clearTimeout(timer));
  }

  function state() { return { ...st, release: st.release ? { ...st.release } : null, lines: [...st.lines], wrote: [...st.wrote], offers: st.offers.map((o) => ({ ...o, ...(o.sentences ? { sentences: [...o.sentences] } : {}) })) }; }

  return { start, stop, state };
}

module.exports = { joinArgs, permissionJoin, createJoinRunner };
