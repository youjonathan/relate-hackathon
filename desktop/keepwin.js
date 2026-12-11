'use strict';
// The Windows form of keep.js: keeps GitHub's access token (the permission to add a signing key) in the system's key store
// (Credential Manager) through the kit's own Python and its command line, `<kit python> -m gatekeeper.secretstore get|put|delete github`
// (src/gatekeeper/secretstore.py), with PYTHONPATH=<repo>/src. Same interface as keep.js's createKeptPermission
// (save, read, exists, has, wideDropped, forget), so main.js, signin.js and github.js use either one.
// The token goes to the command only on its stdin (`put`), never in an argv, an environment, a log or a message.
// Exit codes of the command: 0 ok; 1 `get` with nothing stored; 2 the system store is unavailable (like the Mac's missing program: a
// read answers "none", a save stops with a plain line). The program is passed in: tests use desktop/test/standin/secretstore.js.
// It runs on any system (the tests do not need Windows); main.js picks it only when process.platform is 'win32'.
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const keep = require('./keep.js');

const ITEM = 'github';
const SECRETSTORE_VAR = 'RELATE_SECRETSTORE';
const MAX_OUT = 64 * 1024;
const TIMEOUT_MS = 30000;
// What a Windows program needs to start and find the person's own store; nothing else of the app's environment goes to the child.
const BASE_ENV = ['PATH', 'SystemRoot', 'SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'USERNAME', 'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE', 'HOMEPATH', 'TEMP', 'TMP', 'HOME', 'LOGNAME'];

// stand-in words (picks page)
const NO_ANSWER = 'this computer\'s key store did not answer';
// stand-in words (picks page)
const NO_STORE = 'this computer\'s key store is not available';

// Runs the command: {code, stdout}. Rejects with a KeepError when the program cannot start, does not answer in time, or says
// exit 2 (no system store). The child's environment is the BASE_ENV names that are set, PYTHONPATH, DO_NOT_TRACK and what the caller
// passes (plus ELECTRON_RUN_AS_NODE for a .js program), never process.env as a whole. stderr is dropped unread.
function defaultRun(program, args, stdinText, env) {
  return new Promise((resolve, reject) => {
    const isJs = String(program).endsWith('.js');
    const childEnv = {};
    for (const k of BASE_ENV) if (process.env[k] !== undefined) childEnv[k] = process.env[k];
    Object.assign(childEnv, env || {});
    if (isJs) childEnv.ELECTRON_RUN_AS_NODE = '1';
    let child;
    try {
      child = spawn(isJs ? process.execPath : program, isJs ? [program, ...args] : args, { stdio: ['pipe', 'pipe', 'ignore'], env: childEnv, windowsHide: true });
    } catch { reject(new keep.KeepError(NO_ANSWER)); return; }
    let out = '';
    let done = false;
    const finish = (fn, v) => { if (done) return; done = true; clearTimeout(timer); fn(v); };
    const timer = setTimeout(() => { try { process.kill(child.pid); } catch { /* already gone */ } finish(reject, new keep.KeepError(NO_ANSWER)); }, TIMEOUT_MS);
    child.stdout.on('data', (b) => { if (out.length < MAX_OUT) out += b.toString('utf8').slice(0, MAX_OUT - out.length); });
    child.stdin.on('error', () => {});
    child.on('error', () => finish(reject, new keep.KeepError(NO_ANSWER)));
    child.on('close', (code) => { if (code === 2) finish(reject, new keep.KeepError(NO_STORE)); else finish(resolve, { code, stdout: out }); });
    if (stdinText) child.stdin.write(stdinText);
    child.stdin.end();
  });
}

// The program the app may run for the kept permission on Windows, or null (none at all: the app behaves as with the switch off).
// The same rule as keep.securityProgram: a packaged app runs the kit's Python unless it is a test run; an unpackaged run with the
// test variable (RELATE_DESKTOP_TEST_SECURITY) names an absolute stand-in file or gets none; without it a test run gets none.
function storeProgram({ env, isPackaged, testRun, kitPython }) {
  if (isPackaged) return testRun ? null : kitPython;
  const v = env && env.RELATE_DESKTOP_TEST_SECURITY;
  if (typeof v === 'string' && v !== '') {
    try { if (path.isAbsolute(v) && fs.statSync(v).isFile()) return v; } catch { /* not there */ }
    return null;
  }
  return testRun ? null : kitPython;
}

// `repo`: the kit folder (PYTHONPATH is its src). `env`: the stand-in's own variable (RELATE_SECRETSTORE), only in a test run.
function createKeptPermission({ program, repo, env = {}, run = defaultRun }) {
  const childEnv = { ...env, PYTHONPATH: path.join(repo, 'src'), DO_NOT_TRACK: '1' };
  const cmd = (verb) => ['-m', 'gatekeeper.secretstore', verb, ITEM];
  let wide = false;
  const api = {
    async save(record) {
      // stand-in words (picks page)
      if (!keep.validRecord(record)) throw new keep.KeepError('GitHub\'s permission was not in a form the app can keep');
      const value = Buffer.from(JSON.stringify(record), 'utf8').toString('base64url');
      const put = await run(program, cmd('put'), value, childEnv);
      let back = null;
      if (put && put.code === 0) back = await api.read();
      if (!back || JSON.stringify(back) !== JSON.stringify(record)) {
        await api.forget().catch(() => {});
        // stand-in words (picks page)
        throw new keep.KeepError('this computer\'s key store did not keep GitHub\'s permission; nothing was kept');
      }
    },
    async read() {
      let r;
      try { r = await run(program, cmd('get'), '', childEnv); } catch { return null; }
      if (!r || r.code !== 0) return null;
      const value = String(r.stdout).replace(/\r?\n$/, '');
      if (typeof value !== 'string' || !/^[A-Za-z0-9_-]+$/.test(value)) return null;
      try {
        const rec = JSON.parse(Buffer.from(value, 'base64url').toString('utf8'));
        return keep.validRecord(rec) ? rec : null;
      } catch { return null; }
    },
    async exists() { return (await api.read()) !== null; },
    // Same as keep.js: an item made under the wider permission (scope includes `repo`) is removed and reads as not kept.
    async has() {
      const r = await api.read();
      if (!r) return false;
      if (new Set(r.scope.split(/[,\s]+/).filter(Boolean)).has('repo')) {
        try { await api.forget(); wide = true; return false; } catch { return true; }
      }
      return true;
    },
    wideDropped() { const w = wide; wide = false; return w; },
    async forget() {
      const was = (await api.read()) !== null;
      await run(program, cmd('delete'), '', childEnv);
      if ((await api.read()) !== null) {
        // stand-in words (picks page)
        throw new keep.KeepError('this computer\'s key store did not let the app remove GitHub\'s permission');
      }
      return was;
    },
  };
  return api;
}

module.exports = { ITEM, SECRETSTORE_VAR, defaultRun, storeProgram, createKeptPermission };
