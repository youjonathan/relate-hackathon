'use strict';
// The whole way of keeping a teammate's GitHub permission, end to end with no Electron: the real sign-in run
// (signin.js, github.js, keystore.js, keep.js) against the stand-in GitHub (test/standin/github.js, a child process on
// a port from 8900 up, stopped by its process id) and the stand-in Keychain program (test/standin/security.js).
// Everything lives in a temporary folder that is also the children's HOME. Never the real Keychain, never real GitHub.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn, execFileSync } = require('node:child_process');
const { createSignIn } = require('../signin.js');
const { createKeyStore } = require('../keystore.js');
const keepMod = require('../keep.js');

const STANDIN = path.join(__dirname, 'standin');
const SECURITY = path.join(STANDIN, 'security.js');
const PRODUCT = 'relate-hackathon';
const TOKEN = 'gho_keepflowTOKEN000000000';
const SERVICE = keepMod.serviceName(PRODUCT);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// ---- the stand-in GitHub, as a child process ---------------------------------------------------------

const net = require('node:net');
const isFree = (port) => new Promise((resolve) => { const s = net.createServer(); s.once('error', () => resolve(false)); s.listen(port, '127.0.0.1', () => s.close(() => resolve(true))); });

// True only when the server on the port is the child with this process id (not another test file's stand-in that won the port).
async function answers(port, pid) {
  try { const r = await fetch(`http://127.0.0.1:${port}/_pid`); return r.ok && (await r.json()).pid === pid; } catch { return false; }
}

// Starts `node github.js PORT` on the first free port from 8900 up; resolves {port, pid, base, stdout(), stop()}.
async function startGithub(env = {}) {
  for (let port = 8900; port < 9100; port++) {
    if (!(await isFree(port))) continue;
    let out = '';
    const child = spawn(process.execPath, [path.join(STANDIN, 'github.js'), String(port)], { stdio: ['ignore', 'pipe', 'ignore'], env: { PATH: '/usr/bin:/bin', ...env } });
    child.stdout.on('data', (b) => { out += b.toString('utf8'); });
    let exited = false;
    const gone = new Promise((resolve) => child.on('exit', () => { exited = true; resolve(); }));
    for (let i = 0; i < 100 && !exited && !(await answers(port, child.pid)); i++) await sleep(50);
    if (exited || !(await answers(port, child.pid))) { if (!exited) { process.kill(child.pid); await gone; } continue; }   // the port was taken
    const base = `http://127.0.0.1:${port}`;
    const get = async (p) => (await fetch(base + p)).json();
    return {
      port, pid: child.pid, base, stdout: () => out,
      keys: () => get('/_keys'), scopes: () => get('/_scopes'), count: async () => (await get('/_count')).requests,
      async stop() { if (!exited) { process.kill(child.pid); await gone; } },
    };
  }
  throw new Error('no free port from 8900 up');
}

// ---- one "Mac": a temporary folder, a data folder, a stand-in Keychain file ------------------------------

// `fn(mac)` runs with a Mac whose folders are removed and whose stand-in GitHub servers are stopped afterwards.
async function onAMac(fn) {
  const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'keepflow-')));
  const data = path.join(home, 'relate-hackathon-desktop');
  const keychain = path.join(home, 'standin-keychain.json');
  const servers = [];
  const mac = {
    home, data, keychain,
    github: async (env) => { const g = await startGithub({ STANDIN_GITHUB_LOGIN: 'emma-gh', STANDIN_GITHUB_ID: '7001', STANDIN_GITHUB_TOKEN: TOKEN, ...env }); servers.push(g); return g; },
    store: () => createKeyStore({ dir: data, plain: true }),
    kept: (extraEnv = {}) => keepMod.createKeptPermission({ service: SERVICE, program: SECURITY, env: { HOME: home, RELATE_STANDIN_KEYCHAIN: keychain, ...extraEnv } }),
    items: () => { try { return JSON.parse(fs.readFileSync(keychain, 'utf8')); } catch { return {}; } },
    argvLog: () => { try { return fs.readFileSync(keychain + '.log', 'utf8'); } catch { return null; } },
    // a sign-in run as main builds it: `keep` given (the switch on) or null (off); resolves its final state
    async signIn(github, { keep, store = mac.store() } = {}) {
      const run = createSignIn({ fetch, base: github.base, api: github.base, clientId: 'cid', productName: PRODUCT, store, keep, existingIdentity: () => store.identity(), onSignedIn: async () => {} });
      await run.start();
      return { ...run.state, run };
    },
    files: () => walk(home),
  };
  try { await fn(mac); } finally {
    for (const g of servers) await g.stop();
    fs.rmSync(home, { recursive: true, force: true });
  }
}

function walk(dir) {
  const out = [];
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...walk(p)); else out.push(p);
  }
  return out;
}

// The token as it could sit in a file: literally, or inside base64 / base64url text (the Keychain item is the
// record's JSON as base64url), whatever its alignment. The edge groups are dropped so only whole groups remain.
function shapesOf(token) {
  const shapes = [token];
  for (const prefix of ['', 'x', 'xx']) {
    const b64 = Buffer.from(prefix + token).toString('base64');
    const middle = b64.slice(4, -4);
    shapes.push(middle, middle.replace(/\+/g, '-').replace(/\//g, '_'));
  }
  return shapes;
}
const holds = (text, token) => shapesOf(token).some((s) => text.includes(s));
const filesHolding = (files, token) => files.filter((f) => holds(fs.readFileSync(f).toString('latin1'), token));
const read = (f) => fs.readFileSync(f);

// ---- the cases ---------------------------------------------------------------------------------------

test('a sign-in with the switch on keeps the permission in one Keychain item and reports done', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    const r = await mac.signIn(gh, { keep: mac.kept() });
    assert.equal(r.phase, 'done', r.message);
    const items = Object.keys(mac.items());
    assert.deepEqual(items.map((k) => JSON.parse(k)), [[SERVICE, 'repo-permission']]);
    assert.equal(SERVICE, 'relate-hackathon-github');
    const record = await mac.kept().read();
    assert.equal(record.login, 'emma-gh');
    assert.equal(record.id, '7001');
    assert.deepEqual(record.scope.split(/[,\s]+/).filter(Boolean), ['write:ssh_signing_key']);
    assert.deepEqual(await gh.scopes(), ['write:ssh_signing_key']);   // the request asked for the signing key and nothing else
    assert.equal(record.refresh_token, undefined);
    assert.equal((await gh.keys()).length, 1);   // and the signing key was registered once
    assert.equal(mac.store().identity().login, 'emma-gh');
  });
});

test('with expiring tokens the kept record also holds the refresh token and both expiry times', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github({ STANDIN_GITHUB_EXPIRING: '1' });
    const r = await mac.signIn(gh, { keep: mac.kept() });
    assert.equal(r.phase, 'done', r.message);
    const record = await mac.kept().read();
    assert.equal(record.refresh_token, 'ghr_standinrefreshtoken');
    const made = Date.parse(record.made_at);
    assert.equal(Date.parse(record.expires_at) - made, 28800 * 1000);
    assert.equal(Date.parse(record.refresh_token_expires_at) - made, 15897600 * 1000);
  });
});

test('quitting and reopening the app needs no new sign-in and makes no request to GitHub', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    assert.equal((await mac.signIn(gh, { keep: mac.kept() })).phase, 'done');
    const before = await gh.count();
    assert.ok(before > 0);
    // a NEW node process is the quit: fresh key store and fresh keeper over the same folders
    const script = `
      const { createKeyStore } = require(${JSON.stringify(path.join(__dirname, '..', 'keystore.js'))});
      const keep = require(${JSON.stringify(path.join(__dirname, '..', 'keep.js'))});
      (async () => {
        const store = createKeyStore({ dir: process.argv[1], plain: true });
        const kept = keep.createKeptPermission({ service: process.argv[3], program: process.argv[4], env: { HOME: process.env.HOME, RELATE_STANDIN_KEYCHAIN: process.argv[2] } });
        const identity = store.identity();
        process.stdout.write(JSON.stringify({ login: identity && identity.login, needs: keep.needsSignIn({ identity, keepOn: true, kept: await kept.has() }) }));
      })();`;
    const out = JSON.parse(execFileSync(process.execPath, ['-e', script, mac.data, mac.keychain, SERVICE, SECURITY], { env: { PATH: '/usr/bin:/bin', HOME: mac.home }, encoding: 'utf8' }));
    assert.deepEqual(out, { login: 'emma-gh', needs: false });
    assert.equal(await gh.count(), before);
  });
});

test('a person signed in before the switch is asked once, keeps the permission, and keeps her key as it was', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    assert.equal((await mac.signIn(gh, { keep: null })).phase, 'done');   // the switch was off
    const store = mac.store();
    const identity = store.identity();
    const keyFile = path.join(mac.data, 'signing-key.test-plain');
    const idFile = path.join(mac.data, 'github-identity.json');
    const [keyBefore, idBefore] = [read(keyFile), read(idFile)];
    assert.equal(keepMod.needsSignIn({ identity, keepOn: true, kept: await mac.kept().has() }), true);
    assert.equal(keepMod.needsSignIn({ identity, keepOn: false, kept: false }), false);   // with the switch off she is not asked
    assert.equal((await gh.keys()).length, 1);
    const r = await mac.signIn(gh, { keep: mac.kept(), store });
    assert.equal(r.phase, 'done', r.message);
    assert.equal(keepMod.needsSignIn({ identity: mac.store().identity(), keepOn: true, kept: await mac.kept().has() }), false);
    assert.equal((await mac.kept().read()).login, 'emma-gh');
    assert.ok(read(keyFile).equals(keyBefore) && read(idFile).equals(idBefore), 'the key file or the identity changed');
    assert.equal(mac.store().identity().fingerprint, identity.fingerprint);
    assert.equal((await gh.keys()).length, 1, 'a second key was registered');
  });
});

test('another GitHub account on a signed-in Mac is refused, nothing is kept, and the old key stays', async () => {
  await onAMac(async (mac) => {
    const emma = await mac.github();
    assert.equal((await mac.signIn(emma, { keep: mac.kept() })).phase, 'done');
    const files = [path.join(mac.data, 'signing-key.test-plain'), path.join(mac.data, 'github-identity.json')];
    const before = files.map(read);
    const keptBefore = JSON.stringify(mac.items());
    const matthew = await mac.github({ STANDIN_GITHUB_LOGIN: 'matthew-gh', STANDIN_GITHUB_ID: '7002' });
    const r = await mac.signIn(matthew, { keep: mac.kept() });
    assert.equal(r.phase, 'error');
    assert.match(r.message, /emma-gh/);
    assert.match(r.message, /matthew-gh/);
    assert.equal(JSON.stringify(mac.items()), keptBefore);
    assert.equal((await mac.kept().read()).login, 'emma-gh');
    assert.deepEqual(files.map(read).map((b, i) => b.equals(before[i])), [true, true]);
    assert.deepEqual(await matthew.keys(), []);   // no key was registered for the other account
  });
});

test('when GitHub grants something without the signing-key permission the run ends in an error with nothing kept and no key made', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github({ STANDIN_GITHUB_SCOPE: 'read:user' });
    const r = await mac.signIn(gh, { keep: mac.kept() });
    assert.equal(r.phase, 'error');
    assert.match(r.message, /signing key/);
    assert.equal(await mac.kept().has(), false);
    assert.deepEqual(mac.items(), {});
    assert.equal(mac.store().identity(), null);
    assert.equal(fs.existsSync(path.join(mac.data, 'signing-key.test-plain')), false);
    assert.deepEqual(await gh.keys(), []);
  });
});

test('a Keychain that keeps nothing (locked) ends the run in an error with no permission and no key', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    const r = await mac.signIn(gh, { keep: mac.kept({ RELATE_STANDIN_KEYCHAIN_LOCKED: '1' }) });
    assert.equal(r.phase, 'error');
    assert.match(r.message, /nothing was kept/);
    assert.equal(await mac.kept().has(), false);
    assert.equal(mac.store().identity(), null);
    assert.equal(fs.existsSync(path.join(mac.data, 'signing-key.test-plain')), false);
    assert.deepEqual(await gh.keys(), []);
  });
});

test('signing out removes the kept permission, the key and the identity, and the app asks for a sign-in again', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    const keep = mac.kept();
    const r = await mac.signIn(gh, { keep });
    assert.equal(r.phase, 'done', r.message);
    assert.equal(await keep.has(), true);
    const out = await r.run.signOut();
    assert.deepEqual(out, { ok: true });
    assert.equal(await keep.has(), false);
    assert.deepEqual(mac.items(), {});
    assert.equal(mac.store().identity(), null);
    assert.equal(fs.existsSync(path.join(mac.data, 'signing-key.test-plain')), false);
    assert.equal(keepMod.needsSignIn({ identity: mac.store().identity(), keepOn: true, kept: await keep.has() }), true);
  });
});

test('when the permission cannot be removed, signing out says so and keeps the key and the identity', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    const real = mac.kept();
    const r1 = await mac.signIn(gh, { keep: real });
    assert.equal(r1.phase, 'done', r1.message);
    const stuck = { ...real, forget: async () => { throw new keepMod.KeepError('the Keychain is locked'); } };
    const run = createSignIn({ fetch, base: gh.base, api: gh.base, clientId: 'cid', productName: PRODUCT, store: mac.store(), keep: stuck, existingIdentity: () => mac.store().identity(), onSignedIn: async () => {} });
    const out = await run.signOut();
    assert.equal(out.ok, false);
    assert.match(out.message, /still signed in/);
    assert.equal(mac.store().identity().login, 'emma-gh');
    assert.equal(fs.existsSync(path.join(mac.data, 'signing-key.test-plain')), true);
    assert.equal(await real.has(), true);
  });
});

test('the token is written nowhere but the stand-in Keychain item: not in a file, an argv line or the stand-in GitHub\'s log', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    const keep = mac.kept();
    const r = await mac.signIn(gh, { keep });
    assert.equal(r.phase, 'done', r.message);
    // the check can see the token: the Keychain's own data file holds it (as the record's base64url text)
    assert.deepEqual(filesHolding(mac.files(), TOKEN), [mac.keychain]);
    assert.equal((await keep.read()).access_token, TOKEN);
    // reopen: a new keeper reads it, and still nothing else holds it
    assert.equal((await mac.kept().read()).access_token, TOKEN);
    assert.deepEqual(filesHolding(mac.files(), TOKEN), [mac.keychain]);
    // the Keychain program was run with the token on stdin only
    const log = mac.argvLog();
    assert.ok(log.includes('"-i"'), 'the log shows the stdin form was used');
    assert.equal(holds(log, TOKEN), false);
    assert.equal(gh.stdout().includes(TOKEN), false);
    assert.ok(gh.stdout().includes('auth=bearer'), 'the stand-in saw the token used (so its log could have held it)');
    // sign out: now no file holds it at all
    assert.deepEqual(await r.run.signOut(), { ok: true });
    assert.deepEqual(filesHolding(mac.files(), TOKEN), []);
    assert.equal(holds(mac.argvLog(), TOKEN), false);
    assert.equal(gh.stdout().includes(TOKEN), false);
  });
});

test('with the switch off a run keeps nothing, asks GitHub only for the signing-key permission and never runs the Keychain program', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    const r = await mac.signIn(gh, { keep: null });
    assert.equal(r.phase, 'done', r.message);
    const asked = gh.stdout().split('\n').filter((l) => l.startsWith('POST /login/device/code'));
    assert.equal(asked.length, 1);
    assert.match(asked[0], /scope=write%3Assh_signing_key(?!%20repo)(?:\s|$)/);
    assert.equal(asked[0].includes('repo'), false);
    assert.equal(fs.existsSync(mac.keychain), false);
    assert.equal(fs.existsSync(mac.keychain + '.log'), false);   // the stand-in Keychain program never ran
    assert.equal(mac.store().identity().login, 'emma-gh');
    assert.equal(keepMod.needsSignIn({ identity: mac.store().identity(), keepOn: false, kept: false }), false);
  });
});

test('a kept permission from the wider sign-in (repo) is removed at the next look, and the sign-in page says why', async () => {
  await onAMac(async (mac) => {
    const gh = await mac.github();
    const kept = mac.kept();
    await kept.save({ v: 1, login: 'emma-gh', id: '7001', scope: 'repo,write:ssh_signing_key', access_token: TOKEN, made_at: '2026-12-09T10:00:00.000Z' });
    assert.equal(Object.keys(mac.items()).length, 1);
    assert.equal(await kept.has(), false);   // as main.js reads it at start
    assert.deepEqual(mac.items(), {});   // the Keychain item is gone, as after Sign out
    const store = mac.store();
    const run = createSignIn({ fetch, base: gh.base, api: gh.base, clientId: 'cid', productName: PRODUCT, store, keep: kept, existingIdentity: () => store.identity(), onSignedIn: async () => {} });
    const started = run.start();
    assert.equal(run.state.notice, 'All-Nighter asks GitHub for less than before. Sign in once more to keep going.');
    await started;
    assert.equal(run.state.phase, 'done', run.state.message);
    assert.deepEqual((await mac.kept().read()).scope.split(/[,\s]+/).filter(Boolean), ['write:ssh_signing_key']);
    assert.equal(run.state.notice, '');
  });
});
