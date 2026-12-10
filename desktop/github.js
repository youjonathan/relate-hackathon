'use strict';
// GitHub sign-in: the device flow, the signing key and its registration. No Electron and no files:
// `fetch` and the clock are passed in, so node --test drives every branch with a stand-in. Nothing here
// keeps the access token anywhere (only with the switch `github_keep` on, the record handed to `keep` holds it);
// otherwise it lives in the local variables of `signIn` and is dropped when it returns.
const crypto = require('node:crypto');

const GITHUB = 'https://github.com';
const API = 'https://api.github.com';
const SCOPE = 'write:ssh_signing_key';
// With the switch `github_keep` on, the sign-in also asks for `repo` and the person's permission is kept (keep.js).
const KEEP_SCOPE = 'write:ssh_signing_key repo';
const GRANT = 'urn:ietf:params:oauth:grant-type:device_code';
const USER_AGENT = 'relate-desktop';
const SIGNED_PREFIX = Buffer.from('relate-statement-v1\n', 'utf8');

// The addresses of GitHub's two hosts. A test may point them at a stand-in on this Mac
// (RELATE_GITHUB_BASE for github.com, RELATE_GITHUB_API for api.github.com), but only in an
// unpackaged dev run: a packaged app ignores both.
function addresses(env, isPackaged) {
  const clean = (v, d) => (!isPackaged && typeof v === 'string' && /^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(v) ? v : d);
  return { base: clean(env.RELATE_GITHUB_BASE, GITHUB), api: clean(env.RELATE_GITHUB_API, API) };
}

// The test-only key store: unencrypted, so a test never touches the login Keychain. Unpackaged only.
function testStore(env, isPackaged) {
  return !isPackaged && env.RELATE_DESKTOP_TEST_STORE === 'plain';
}

class SignInError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

// ---- the key ---------------------------------------------------------------------------

function u32(n) { const b = Buffer.alloc(4); b.writeUInt32BE(n); return b; }

// `ssh-ed25519 <base64 of the SSH wire blob>` for a raw 32-byte public key (no comment).
function openSshPublicKey(raw) {
  if (!Buffer.isBuffer(raw) || raw.length !== 32) throw new Error('an Ed25519 public key is 32 bytes');
  const type = Buffer.from('ssh-ed25519');
  return 'ssh-ed25519 ' + Buffer.concat([u32(type.length), type, u32(32), raw]).toString('base64');
}

// The raw 32 bytes of `ssh-ed25519 <base64>`; strict like the Python side (githubkeys.parse_openssh_ed25519).
function parseOpenSsh(text) {
  const m = /^ssh-ed25519 ([A-Za-z0-9+/]+={0,2})$/.exec(String(text));
  const bad = new Error('not an SSH Ed25519 public key');
  if (!m) throw bad;
  const wire = Buffer.from(m[1], 'base64');
  if (wire.toString('base64') !== m[1]) throw bad;
  const type = Buffer.from('ssh-ed25519');
  const prefix = Buffer.concat([u32(type.length), type, u32(32)]);
  if (wire.length !== prefix.length + 32 || !wire.subarray(0, prefix.length).equals(prefix)) throw bad;
  return wire.subarray(prefix.length);
}

// First 16 hex characters of SHA-256 of the raw key, in four groups of four (githubkeys.key_fingerprint).
function fingerprintOfRaw(raw) {
  const h = crypto.createHash('sha256').update(raw).digest('hex').slice(0, 16);
  return h.match(/.{4}/g).join(' ');
}
function fingerprint(publicKeyText) { return fingerprintOfRaw(parseOpenSsh(publicKeyText)); }

// A new Ed25519 key: {privateDer (PKCS#8 bytes), publicKey (`ssh-ed25519 ...`), fingerprint}.
function makeKey() {
  const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
  const raw = Buffer.from(publicKey.export({ format: 'jwk' }).x, 'base64url');
  const text = openSshPublicKey(raw);
  return { privateDer: privateKey.export({ format: 'der', type: 'pkcs8' }), publicKey: text, fingerprint: fingerprintOfRaw(raw) };
}

// The bytes the key signs for a statement, and its signature as unpadded base64url.
function signedBytes(statement) { return Buffer.concat([SIGNED_PREFIX, Buffer.from(statement, 'utf8')]); }
function signStatement(privateDer, statement) {
  const key = crypto.createPrivateKey({ key: privateDer, format: 'der', type: 'pkcs8' });
  return crypto.sign(null, signedBytes(statement), key).toString('base64url');
}

// ---- the title and the host name -----------------------------------------------------------

// `Relate <PRODUCT_NAME> <UTC yyyy-mm-dd HH:MM>`: the owner's tool reads only keys titled `Relate `. The Mac's
// host name is not in it (the title is on the person's public GitHub account).
function keyTitle(productName, date) {
  const iso = date.toISOString();
  return `Relate ${productName} ${iso.slice(0, 10)} ${iso.slice(11, 16)}`;
}

// ---- GitHub calls ----------------------------------------------------------------------------

async function call(fetchFn, url, { method = 'GET', form, json, token } = {}) {
  const headers = { Accept: 'application/json', 'User-Agent': USER_AGENT };
  let body;
  if (form) { headers['Content-Type'] = 'application/x-www-form-urlencoded'; body = new URLSearchParams(form).toString(); }
  if (json) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
  if (token) { headers.Authorization = `Bearer ${token}`; headers['X-GitHub-Api-Version'] = '2022-11-28'; }
  let res;
  try {
    res = await fetchFn(url, { method, headers, body, redirect: 'error', signal: AbortSignal.timeout(20000) });
  } catch (e) {
    throw new SignInError('network', 'Could not reach GitHub. Check the internet connection and try again.');
  }
  let data = null;
  try { data = await res.json(); } catch { data = null; }
  return { status: res.status, data };
}

// Step 1: ask for a code. Returns {deviceCode, userCode, interval, expiresIn}.
async function requestDeviceCode({ fetch, base, clientId, scope = SCOPE }) {
  const { status, data } = await call(fetch, `${base}/login/device/code`, { method: 'POST', form: { client_id: clientId, scope } });
  if (status !== 200 || !data || !data.device_code || !data.user_code) {
    if (data && data.error === 'device_flow_disabled') throw new SignInError('setup', 'GitHub sign-in is switched off for this app on GitHub. The team’s owner needs to turn on "Enable Device Flow" in the OAuth app’s settings.');
    if (data && (data.error === 'incorrect_client_credentials' || data.error === 'unauthorized_client')) throw new SignInError('setup', 'GitHub does not know this app’s client id. The team’s owner needs to register it again (docs/desktop.md).');
    throw new SignInError('github', `GitHub did not give a sign-in code (HTTP ${status}). Try again in a minute.`);
  }
  const interval = Number.isFinite(data.interval) && data.interval > 0 ? data.interval : 5;
  const expiresIn = Number.isFinite(data.expires_in) && data.expires_in > 0 ? data.expires_in : 900;
  return { deviceCode: String(data.device_code), userCode: String(data.user_code), interval, expiresIn };
}

// Step 2: wait until she has typed the code. `sleep(ms)` and `now()` are the clock. Resolves what GitHub granted:
// {accessToken, scope, refreshToken, expiresIn, refreshTokenExpiresIn} (`scope` the text GitHub wrote, or ''; the
// rest null when GitHub gave none: only an OAuth app with expiring tokens gets the last three). Rejects
// SignInError('expired' | 'denied' | 'network' | 'github' | 'cancelled'). 'slow_down' adds 5 seconds.
async function pollForGrant({ fetch, base, clientId, code, sleep, now = Date.now, isCancelled = () => false }) {
  let interval = code.interval;
  const deadline = now() + code.expiresIn * 1000;
  for (;;) {
    await sleep(interval * 1000);
    if (isCancelled()) throw new SignInError('cancelled', 'Sign-in was stopped.');
    if (now() > deadline) throw new SignInError('expired', 'The code ran out of time before it was used. Here is a new one.');
    const { status, data } = await call(fetch, `${base}/login/oauth/access_token`, { method: 'POST', form: { client_id: clientId, device_code: code.deviceCode, grant_type: GRANT } });
    if (data && typeof data.access_token === 'string' && data.access_token) {
      const seconds = (n) => (typeof n === 'number' && Number.isFinite(n) && n > 0 ? n : null);
      return { accessToken: data.access_token, scope: typeof data.scope === 'string' ? data.scope : '',
        refreshToken: typeof data.refresh_token === 'string' && data.refresh_token ? data.refresh_token : null,
        expiresIn: seconds(data.expires_in), refreshTokenExpiresIn: seconds(data.refresh_token_expires_in) };
    }
    const err = data && data.error;
    if (err === 'authorization_pending') continue;
    if (err === 'slow_down') { interval += 5; continue; }
    if (err === 'expired_token') throw new SignInError('expired', 'The code ran out of time before it was used. Here is a new one.');
    if (err === 'access_denied') throw new SignInError('denied', 'You chose Cancel on GitHub, so that code no longer works. Here is a new one.');
    throw new SignInError('github', `GitHub answered with something unexpected (HTTP ${status}${err ? ', ' + err : ''}). Try again in a minute.`);
  }
}

// The same wait, for a caller that wants only the access token.
async function pollForToken(args) { return (await pollForGrant(args)).accessToken; }

// The permissions GitHub wrote, as a Set (comma- or space-separated).
function grantedScopes(text) { return new Set(String(text || '').split(/[,\s]+/).filter(Boolean)); }

// What is kept in the Keychain for a person who gave the `repo` permission (keep.js writes it as one item).
function permissionRecord({ who, grant, date }) {
  const record = { v: 1, login: who.login, id: who.id, scope: grant.scope, access_token: grant.accessToken, made_at: date.toISOString() };
  if (grant.refreshToken) record.refresh_token = grant.refreshToken;
  if (grant.expiresIn) record.expires_at = new Date(date.getTime() + grant.expiresIn * 1000).toISOString();
  if (grant.refreshTokenExpiresIn) record.refresh_token_expires_at = new Date(date.getTime() + grant.refreshTokenExpiresIn * 1000).toISOString();
  return record;
}

// Step 3: who she is, and register the key. Returns {login, id}.
async function readUser({ fetch, api, token }) {
  const { status, data } = await call(fetch, `${api}/user`, { token });
  if (status !== 200 || !data || typeof data.login !== 'string' || !Number.isInteger(data.id) || data.id < 1) {
    throw new SignInError('github', `GitHub would not say who signed in (HTTP ${status}). Try again.`);
  }
  return { login: data.login, id: String(data.id) };
}

async function registerKey({ fetch, api, token, title, publicKey }) {
  const { status, data } = await call(fetch, `${api}/user/ssh_signing_keys`, { method: 'POST', token, json: { title, key: publicKey } });
  if (status === 201) return;
  const said = data && typeof data.message === 'string' ? ` GitHub said: ${data.message.slice(0, 200)}` : '';
  if (status === 401 || status === 403) throw new SignInError('github', `GitHub did not allow adding the signing key to your account (HTTP ${status}).${said}`);
  throw new SignInError('github', `GitHub would not add the signing key to your account (HTTP ${status}).${said}`);
}

// The whole sign-in after the code is typed: token -> who -> key made -> `saveKey` (encrypt and keep the
// private half) -> registered on GitHub -> `saveIdentity`. The token is a local variable of this function.
// Returns the identity {login, id, public_key, fingerprint, title}. `forgetKey()` undoes `saveKey` if the
// registration fails.
// With `keep` (the kept-permission store) the person's permission is kept too: `grant` is what the poll
// resolved and `existing` the identity already kept on this Mac (or null). The same person again keeps her key;
// another person is refused; a new person gets the permission, then the key, all or nothing.
async function finishSignIn({ fetch, api, token, productName, date, saveKey, saveIdentity, forgetKey, keep = null, grant = null, existing = null }) {
  const who = await readUser({ fetch, api, token });
  if (keep) {
    // stand-in words (picks page)
    if (!grantedScopes(grant && grant.scope).has('repo')) throw new SignInError('scope', 'You did not give All-Nighter the repository permission on GitHub, so nothing was kept. Sign in again and allow it.');
    // stand-in words (picks page)
    if (existing && existing.id !== who.id) throw new SignInError('other-account', `This Mac is signed in as ${existing.login}, and you signed in to GitHub as ${who.login}. Sign out of ${existing.login} first (File menu), then sign in again.`);
    try {
      await keep.save(permissionRecord({ who, grant: { ...grant, accessToken: grant.accessToken || token }, date }));
    } catch (e) {
      // stand-in words (picks page)
      throw new SignInError('keep', e && typeof e.message === 'string' && e.message ? e.message : 'The permission could not be kept on this Mac.');
    }
    if (existing) return existing;
  }
  try {
    const key = makeKey();
    const title = keyTitle(productName, date);
    await saveKey(key.privateDer);
    try {
      await registerKey({ fetch, api, token, title, publicKey: key.publicKey });
    } catch (e) {
      await forgetKey();
      throw e;
    }
    const identity = { login: who.login, id: who.id, public_key: key.publicKey, fingerprint: key.fingerprint, title };
    await saveIdentity(identity);
    return identity;
  } catch (e) {
    if (keep) {
      // all or nothing: the permission and the key go together (an error here must not hide the first one)
      try { await keep.forget(); } catch { /* the first error is the one to report */ }
      try { await forgetKey(); } catch { /* same */ }
    }
    throw e;
  }
}

module.exports = { GITHUB, API, SCOPE, KEEP_SCOPE, USER_AGENT, SignInError, addresses, testStore, openSshPublicKey, parseOpenSsh, fingerprint, fingerprintOfRaw,
  makeKey, signedBytes, signStatement, keyTitle, requestDeviceCode, pollForToken, pollForGrant, grantedScopes, permissionRecord, readUser, registerKey, finishSignIn };
