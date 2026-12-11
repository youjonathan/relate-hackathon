'use strict';
// The owner key in the login Keychain (switch app_setup): ONE item, service `<PRODUCT_NAME>-owner`, account `owner-key`, whose
// value is the key's PKCS8 PEM wrapped in base64url (one line, so `security -i` can read it). It goes to the Keychain
// program only on its stdin, never in an argv, an environment, a log, a file or a page. Interface: available(), has(), make(),
// importFile(path), use(reason, fn). Same program choice and stand-in rules as keep.js (the real /usr/bin/security only for
// a person's run; a test uses desktop/test/standin/security.js). Never touches the services `<PRODUCT_NAME>-github` or
// `<PRODUCT_NAME>-anthropic`.
//
// The item is made with `-T ""`: by default the program that makes an item may read it without a question, and here that
// program is /usr/bin/security, which any program the person runs can call. An empty access list takes that trust away,
// so every read of the key (`security find-generic-password -w`) makes macOS ask. `use` asks Touch ID first when the Mac can.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const keep = require('./keep.js');

const ACCOUNT = 'owner-key';
const FALLBACK_PRODUCT = 'relate-hackathon';
const PROMPT_VAR = 'RELATE_DESKTOP_TEST_PROMPT';
const STANDIN_VARS = ['RELATE_STANDIN_KEYCHAIN', 'RELATE_STANDIN_KEYCHAIN_LOCKED', 'RELATE_STANDIN_KEYCHAIN_ENVLOG'];
const MAX_KEY_FILE = 4096;

// The pieces from outside, replaceable by a test through _inject: electron's app and systemPreferences (null when this
// runs in plain node), the environment and the program runner.
let injected = null;
function context() {
  const x = injected || {};
  let electron = null;
  if (!injected) { try { const e = require('electron'); if (e && typeof e === 'object' && e.app) electron = e; } catch { /* plain node */ } }
  const app = x.app !== undefined ? x.app : (electron && electron.app) || null;
  const systemPreferences = x.systemPreferences !== undefined ? x.systemPreferences : (electron && electron.systemPreferences) || null;
  return { app, systemPreferences, env: x.env || process.env, run: x.run || keep.defaultRun };
}
function _inject(x) { injected = x || null; }

class OwnerKeyError extends Error {
  constructor(message) { super(message); this.name = 'OwnerKeyError'; }
}

function setup() {
  const c = context();
  const isPackaged = Boolean(c.app && c.app.isPackaged);
  const testRun = !isPackaged && (c.env.RELATE_DESKTOP_TEST_STORE === 'plain' || Boolean(c.env.RELATE_DESKTOP_SELFTEST));
  const program = keep.securityProgram(c.env, isPackaged, testRun);
  let product = FALLBACK_PRODUCT;
  try { if (c.app && typeof c.app.getName === 'function' && c.app.getName()) product = c.app.getName(); } catch { /* keep the fallback */ }
  const childEnv = {};
  if (program && program !== keep.REAL_SECURITY) for (const n of STANDIN_VARS) if (c.env[n]) childEnv[n] = c.env[n];
  return { ...c, isPackaged, program, product, childEnv };
}

function item(s) {
  if (typeof s.product !== 'string' || !/^[a-z0-9][a-z0-9-]{0,60}$/.test(s.product)) throw new OwnerKeyError('the product name is not one the Keychain item can be named after');
  return { service: `${s.product}-owner`, account: ACCOUNT };
}

const NO_KEYCHAIN = 'this Mac\'s Keychain is not available to the app';   // stand-in words (picks page)

function need(s) { if (!s.program) throw new OwnerKeyError(NO_KEYCHAIN); }

function available() { return Boolean(setup().program); }

async function exists(s, it) {
  try { return (await s.run(s.program, ['find-generic-password', '-s', it.service, '-a', it.account], '', s.childEnv)).code === 0; } catch { return false; }
}

async function has() {
  const s = setup();
  if (!s.program) return false;
  return exists(s, item(s));
}

const wrap = (pem) => Buffer.from(pem).toString('base64url');

async function removeItem(s, it) {
  for (let i = 0; i < 2; i++) {
    try { const r = await s.run(s.program, ['delete-generic-password', '-s', it.service, '-a', it.account], '', s.childEnv); if (r.code !== 0) break; } catch { break; }
  }
}

// Reads the item's PEM into a Buffer, or null when the Keychain gave nothing (no item, a denied macOS prompt, a locked Keychain).
async function readPem(s, it) {
  let r;
  try { r = await s.run(s.program, ['find-generic-password', '-s', it.service, '-a', it.account, '-w'], '', s.childEnv); } catch { return null; }
  if (!r || r.code !== 0) return null;
  const text = String(r.stdout).replace(/\r?\n$/, '');
  if (!/^[A-Za-z0-9_-]+$/.test(text)) return null;
  return Buffer.from(text, 'base64url');
}

const PEM_RE = /^-----BEGIN PRIVATE KEY-----\r?\n[A-Za-z0-9+/=\r\n]+-----END PRIVATE KEY-----\s*$/;

// {privateKey, publicKeyB64, keyId} for a PEM buffer that is an Ed25519 PKCS8 key, else null.
function describe(pemBuf) {
  try {
    const text = pemBuf.toString('utf8');
    if (!PEM_RE.test(text)) return null;
    const priv = crypto.createPrivateKey({ key: text, format: 'pem', type: 'pkcs8' });
    if (priv.asymmetricKeyType !== 'ed25519') return null;
    const raw = crypto.createPublicKey(priv).export({ format: 'der', type: 'spki' }).subarray(-32);   // the raw 32 bytes, as keys._raw
    return { publicKeyB64: Buffer.from(raw).toString('base64'), keyId: crypto.createHash('sha256').update(raw).digest('hex').slice(0, 16) };
  } catch { return null; }
}

// Stores the PEM (a Buffer) as the item, reads it back, removes it when it differs. Zeroes nothing: the caller owns the buffer.
async function store(s, it, pemBuf) {
  const value = wrap(pemBuf);
  await s.run(s.program, ['-i'], `add-generic-password -T "" -s "${it.service}" -a "${it.account}" -w "${value}"\n`, s.childEnv);
  const back = await readPem(s, it);
  const same = Boolean(back) && back.length === pemBuf.length && crypto.timingSafeEqual(back, pemBuf);
  if (back) back.fill(0);
  if (!same) {
    await removeItem(s, it);
    throw new OwnerKeyError('the Mac\'s Keychain did not keep the owner key (it may be locked); nothing was kept');   // stand-in words (picks page)
  }
}

async function make() {
  const s = setup(); need(s);
  const it = item(s);
  if (await exists(s, it)) throw new OwnerKeyError('an owner key is already kept on this Mac; nothing was changed');   // stand-in words (picks page)
  const { privateKey } = crypto.generateKeyPairSync('ed25519');
  const pem = Buffer.from(privateKey.export({ format: 'pem', type: 'pkcs8' }));
  try {
    await store(s, it, pem);
    return describe(pem);
  } finally { pem.fill(0); }
}

// Only an unencrypted owner key file (PEM PKCS8). An encrypted one (the scrypt JSON of keys.py) answers {encrypted: true}
// and imports nothing. The file is only read, never changed or deleted.
async function importFile(file) {
  const s = setup(); need(s);
  if (typeof file !== 'string' || !path.isAbsolute(file)) throw new OwnerKeyError('the owner key file was not given as a full path');   // stand-in words (picks page)
  let data;
  try {
    if (fs.statSync(file).size > MAX_KEY_FILE) throw new Error('big');
    data = fs.readFileSync(file);
  } catch { throw new OwnerKeyError('the owner key file could not be read'); }   // stand-in words (picks page)
  try {
    if (data.subarray(0, 64).toString('utf8').trimStart().startsWith('{')) return { encrypted: true };
    const info = describe(data);
    if (!info) throw new OwnerKeyError('that file is not an owner key this app can use');   // stand-in words (picks page)
    const it = item(s);
    if (await exists(s, it)) throw new OwnerKeyError('an owner key is already kept on this Mac; nothing was changed');   // stand-in words (picks page)
    await store(s, it, data);
    return { encrypted: false, ...info };
  } finally { data.fill(0); }
}

async function prompt(s, reason) {
  const v = !s.isPackaged ? s.env[PROMPT_VAR] : undefined;
  if (v === 'allow') return;
  if (v === 'deny') throw new OwnerKeyError('the Mac did not accept the check, so the owner key was not used');   // stand-in words (picks page)
  const sp = s.systemPreferences;
  let can = false;
  try { can = Boolean(sp && typeof sp.canPromptTouchID === 'function' && sp.canPromptTouchID()); } catch { can = false; }
  if (!can) return;   // the item's own system prompt is the gate
  try { await sp.promptTouchID(String(reason || 'use the owner key')); } catch { throw new OwnerKeyError('the Mac did not accept the check, so the owner key was not used'); }   // stand-in words (picks page)
}

async function use(reason, fn) {
  if (typeof fn !== 'function') throw new TypeError('use needs a function');
  const s = setup(); need(s);
  const it = item(s);
  await prompt(s, reason);
  const pem = await readPem(s, it);
  if (!pem) throw new OwnerKeyError('the Mac did not give the app the owner key');   // stand-in words (picks page)
  try { return await fn(pem); } finally { pem.fill(0); }
}

// The one owner-key choice the judge path and Start both make before they use the key. `ok` is the ownerkey module (or a
// stand-in with the same names), `file` the CLI's ~/.config/<product>/owner.key, `read(file)` its bytes. Answers 'ready' (the
// Keychain item exists, was imported from an unencrypted file, or was made because no file exists) or 'locked' (the file is
// not an unencrypted PEM, so the Terminal way stays). The file is only read. Throws when the Keychain cannot be used.
async function prepare(ok, file, read = (f) => fs.readFileSync(f)) {
  if (await ok.has()) return 'ready';
  let head = null;
  try { head = String(read(file).subarray(0, 11)); } catch { head = null; }
  if (head === null) { await ok.make(); return 'ready'; }
  if (head === '-----BEGIN ') { await ok.importFile(file); return 'ready'; }
  return 'locked';
}

module.exports = { available, has, make, importFile, use, prepare, _inject };
