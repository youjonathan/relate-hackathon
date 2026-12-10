'use strict';
// Keeps GitHub's access token (the permission to add a signing key) in ONE item of the Mac's login Keychain, so reopening
// the app or joining a second project needs no new sign-in; signing out removes the item. The token goes to the
// Keychain program only on its stdin (`security -i`), never in an argv, an environment, a log or a message.
// The Keychain program is passed in: tests use the stand-in desktop/test/standin/security.js, never the real one.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const ACCOUNT = 'repo-permission';
const REAL_SECURITY = '/usr/bin/security';
const SWITCH_FILE_VAR = 'RELATE_DESKTOP_TEST_SWITCHES';
const SECURITY_VAR = 'RELATE_DESKTOP_TEST_SECURITY';

class KeepError extends Error {
  constructor(message) { super(message); this.name = 'KeepError'; }
}

function serviceName(productName) {
  if (typeof productName !== 'string' || !/^[a-z0-9][a-z0-9-]{0,60}$/.test(productName)) throw new KeepError('the product name is not one the Keychain item can be named after');
  return `${productName}-github`;
}

const LOGIN = /^(?=.{1,39}$)[A-Za-z0-9]+(-[A-Za-z0-9]+)*$/;
const TOKEN = /^[A-Za-z0-9_.-]{8,2000}$/;
const isTime = (t) => { if (typeof t !== 'string') return false; const d = new Date(t); return !Number.isNaN(d.getTime()) && d.toISOString() === t; };

// true only for {v:1, login, id, scope, access_token, made_at} plus optional refresh_token, expires_at,
// refresh_token_expires_at, and no other keys.
function validRecord(r) {
  if (!r || typeof r !== 'object' || Array.isArray(r)) return false;
  const required = ['v', 'login', 'id', 'scope', 'access_token', 'made_at'];
  const optional = ['refresh_token', 'expires_at', 'refresh_token_expires_at'];
  const keys = Object.keys(r);
  if (!required.every((k) => keys.includes(k))) return false;
  if (!keys.every((k) => required.includes(k) || optional.includes(k))) return false;
  if (r.v !== 1) return false;
  if (typeof r.login !== 'string' || !LOGIN.test(r.login)) return false;
  if (typeof r.id !== 'string' || !/^[1-9][0-9]*$/.test(r.id)) return false;
  if (typeof r.scope !== 'string' || r.scope.length > 500) return false;
  if (typeof r.access_token !== 'string' || !TOKEN.test(r.access_token)) return false;
  if (r.refresh_token !== undefined && (typeof r.refresh_token !== 'string' || !TOKEN.test(r.refresh_token))) return false;
  if (!isTime(r.made_at)) return false;
  for (const k of ['expires_at', 'refresh_token_expires_at']) if (r[k] !== undefined && !isTime(r[k])) return false;
  return true;
}

const MAX_OUT = 64 * 1024;
const TIMEOUT_MS = 30000;

// Runs the Keychain program: {code, stdout}. The child's environment is exactly PATH, HOME and what the caller
// passes (plus ELECTRON_RUN_AS_NODE for a .js program), never process.env. stderr is dropped unread.
function defaultRun(program, args, stdinText, env) {
  return new Promise((resolve, reject) => {
    const isJs = String(program).endsWith('.js');
    const childEnv = { PATH: '/usr/bin:/bin', HOME: process.env.HOME || os.homedir(), ...(env || {}) };
    if (isJs) childEnv.ELECTRON_RUN_AS_NODE = '1';
    let child;
    try {
      child = spawn(isJs ? process.execPath : program, isJs ? [program, ...args] : args, { stdio: ['pipe', 'pipe', 'ignore'], env: childEnv });
    // stand-in words (picks page)
    } catch { reject(new KeepError('the Mac\'s Keychain did not answer')); return; }
    let out = '';
    let done = false;
    const finish = (fn, v) => { if (done) return; done = true; clearTimeout(timer); fn(v); };
    // stand-in words (picks page)
    const timer = setTimeout(() => { try { process.kill(child.pid); } catch { /* already gone */ } finish(reject, new KeepError('the Mac\'s Keychain did not answer')); }, TIMEOUT_MS);
    child.stdout.on('data', (b) => { if (out.length < MAX_OUT) out += b.toString('utf8').slice(0, MAX_OUT - out.length); });
    child.stdin.on('error', () => {});
    // stand-in words (picks page)
    child.on('error', () => finish(reject, new KeepError('the Mac\'s Keychain did not answer')));
    child.on('close', (code) => finish(resolve, { code, stdout: out }));
    if (stdinText) child.stdin.write(stdinText);
    child.stdin.end();
  });
}

const encode = (record) => Buffer.from(JSON.stringify(record), 'utf8').toString('base64url');
function decode(value) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9_-]+$/.test(value)) return null;
  try {
    const r = JSON.parse(Buffer.from(value, 'base64url').toString('utf8'));
    return validRecord(r) ? r : null;
  } catch { return null; }
}

function createKeptPermission({ service, account = ACCOUNT, program = REAL_SECURITY, env = {}, run = defaultRun }) {
  const where = ['-s', service, '-a', account];
  let wide = false;
  const api = {
    async save(record) {
      // stand-in words (picks page)
      if (!validRecord(record)) throw new KeepError('GitHub\'s permission was not in a form the app can keep');
      const value = encode(record);
      await run(program, ['-i'], `add-generic-password -U -s "${service}" -a "${account}" -w "${value}"\n`, env);
      const back = await api.read();
      if (!back || JSON.stringify(back) !== JSON.stringify(record)) {
        await api.forget().catch(() => {});
        // stand-in words (picks page)
        throw new KeepError('the Mac\'s Keychain did not keep GitHub\'s permission (it may be locked); nothing was kept');
      }
    },
    async read() {
      let r;
      try { r = await run(program, ['find-generic-password', ...where, '-w'], '', env); } catch { return null; }
      if (!r || r.code !== 0) return null;
      return decode(String(r.stdout).replace(/\r?\n$/, ''));
    },
    async exists() {
      try { return (await run(program, ['find-generic-password', ...where], '', env)).code === 0; } catch { return false; }
    },
    // Whether a usable item is kept. An item whose granted scope includes `repo` (made under the wider permission) is
    // removed here like Sign out removes it, and reads as not kept; wideDropped() then says so once.
    async has() {
      if (!(await api.exists())) return false;
      const r = await api.read();
      if (r && new Set(r.scope.split(/[,\s]+/).filter(Boolean)).has('repo')) {
        try { await api.forget(); wide = true; return false; } catch { return true; }
      }
      return true;
    },
    // true once after has() removed a wider item, so the sign-in page can say why it shows
    wideDropped() { const w = wide; wide = false; return w; },
    async forget() {
      let removed = false;
      for (let i = 0; i < 5; i++) {
        const r = await run(program, ['delete-generic-password', ...where], '', env);
        if (r.code !== 0) break;
        removed = true;
      }
      if (await api.exists()) {
        // stand-in words (picks page)
        throw new KeepError('the Mac\'s Keychain did not let the app remove GitHub\'s permission');
      }
      return removed;
    },
  };
  return api;
}

// The app's one decision at each show: sign in when there is no identity, or when the switch is on and the
// Keychain item is missing. With the switch off it depends on the identity alone.
function needsSignIn({ identity, keepOn, kept }) {
  if (!identity) return true;
  return Boolean(keepOn) && !kept;
}

// Mirrors src/gatekeeper/switches.py: RELATE_SWITCHES_ON names it, else the file's object has name: true.
function switchOn(name, { env = process.env, file } = {}) {
  const names = String((env && env.RELATE_SWITCHES_ON) || '').split(',').map((s) => s.trim()).filter(Boolean);
  if (names.includes(name)) return true;
  try {
    const found = JSON.parse(fs.readFileSync(file, 'utf8'));
    return Boolean(found) && typeof found === 'object' && !Array.isArray(found) && found[name] === true;
  } catch { return false; }
}

function switchesFile(repo, env, isPackaged) {
  const v = env && env[SWITCH_FILE_VAR];
  if (!isPackaged && typeof v === 'string' && path.isAbsolute(v)) return v;
  return path.join(repo, 'src', 'gatekeeper', 'app', 'switches.json');
}

// Which Keychain program the app may run, or null (no Keychain at all). A test run (the plain test key store
// or a self-test) never reaches the real Keychain; a packaged app ignores the test variable; an unpackaged run whose
// test variable is set but unusable gets no Keychain either.
function securityProgram(env, isPackaged, testRun) {
  if (isPackaged) return testRun ? null : REAL_SECURITY;
  const v = env && env[SECURITY_VAR];
  if (typeof v === 'string' && v !== '') {
    // set but unusable (missing, relative, not a file): no Keychain at all, so a mistyped stand-in never reaches the real one
    try { if (path.isAbsolute(v) && fs.statSync(v).isFile()) return v; } catch { /* not there */ }
    return null;
  }
  return testRun ? null : REAL_SECURITY;
}

module.exports = { ACCOUNT, REAL_SECURITY, serviceName, KeepError, validRecord, createKeptPermission, defaultRun, needsSignIn, switchOn, switchesFile, securityProgram };
