'use strict';
// Making a team repository (repocreate.js) against the stand-in GitHub (test/standin/github.js, a child process on a port
// from 8900 up, stopped by its process id). Never real GitHub.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const net = require('node:net');
const { spawn } = require('node:child_process');
const { createTeamRepo } = require('../repocreate.js');
const { SignInError } = require('../github.js');
const { createSignIn } = require('../signin.js');

const TOKEN = 'gho_repocreateTOKEN00000000';
const isFree = (port) => new Promise((resolve) => { const s = net.createServer(); s.once('error', () => resolve(false)); s.listen(port, '127.0.0.1', () => s.close(() => resolve(true))); });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
// True only when the server on the port is the child with this process id (not another test file's stand-in that won the port).
async function answers(port, pid) { try { const r = await fetch(`http://127.0.0.1:${port}/_pid`); return r.ok && (await r.json()).pid === pid; } catch { return false; } }

async function startGithub() {
  for (let port = 8900; port < 9100; port++) {
    if (!(await isFree(port))) continue;
    const child = spawn(process.execPath, [path.join(__dirname, 'standin', 'github.js'), String(port)], { stdio: ['ignore', 'ignore', 'ignore'], env: { PATH: '/usr/bin:/bin', STANDIN_GITHUB_LOGIN: 'jonathan-gh', STANDIN_GITHUB_TOKEN: TOKEN } });
    let exited = false;
    const gone = new Promise((resolve) => child.on('exit', () => { exited = true; resolve(); }));
    for (let i = 0; i < 100 && !exited && !(await answers(port, child.pid)); i++) await sleep(50);
    if (exited || !(await answers(port, child.pid))) { if (!exited) { process.kill(child.pid); await gone; } continue; }
    const base = `http://127.0.0.1:${port}`;
    const get = async (p) => (await fetch(base + p)).json();
    return { base, scopes: () => get('/_scopes'), repos: () => get('/_repos'), async stop() { if (!exited) { process.kill(child.pid); await gone; } } };
  }
  throw new Error('no free port from 8900 up');
}

async function withGithub(fn) {
  const gh = await startGithub();
  try { await fn(gh); } finally { await gh.stop(); }
}

const args = (gh, extra = {}) => ({ name: 'team-repo', description: 'our project', clientId: 'cid', fetch, base: gh.base, api: gh.base, sleep: async () => {}, ...extra });
const failure = async (p) => { try { await p; } catch (e) { return e; } assert.fail('expected a rejection'); };
const answer = (url, endsWith, make, init) => (String(url).endsWith(endsWith) ? Promise.resolve(make()) : fetch(url, init));

test('a private repository is made and the result names it four ways', async () => {
  await withGithub(async (gh) => {
    let shown = null;
    const repo = await createTeamRepo(args(gh, { onCode: (c) => { shown = c; } }));
    assert.deepEqual(repo, { fullName: 'jonathan-gh/team-repo', cloneUrl: 'https://github.com/jonathan-gh/team-repo.git', sshUrl: 'git@github.com:jonathan-gh/team-repo.git', htmlUrl: 'https://github.com/jonathan-gh/team-repo' });
    assert.equal(shown.userCode, 'ABCD-1234');
    assert.equal(shown.address, `${gh.base}/login/device`);
    const made = await gh.repos();
    assert.equal(made.length, 1);
    assert.equal(made[0].private, true);
    assert.equal(made[0].name, 'team-repo');
  });
});

test('repo creation asks for exactly repo; the ordinary sign-in asks for exactly write:ssh_signing_key and never repo', async () => {
  await withGithub(async (gh) => {
    await createTeamRepo(args(gh));
    const store = { available: () => true, saveKey: async () => {}, saveIdentity: async () => {}, forgetKey: async () => {}, identity: () => null };
    const run = createSignIn({ fetch, base: gh.base, api: gh.base, clientId: 'cid', productName: 'relate-hackathon', store, onSignedIn: async () => {} });
    await run.start();
    const scopes = await gh.scopes();
    assert.equal(scopes[0], 'repo');
    assert.equal(scopes[1], 'write:ssh_signing_key');
    assert.deepEqual(scopes.slice(1).filter((s) => /\brepo\b/.test(s)), []);
  });
});

test('a name used twice gives taken', async () => {
  await withGithub(async (gh) => {
    await createTeamRepo(args(gh));
    const e = await failure(createTeamRepo(args(gh)));
    assert.ok(e instanceof SignInError);
    assert.equal(e.code, 'taken');
    assert.ok(!e.message.includes(TOKEN));
  });
});

test('a bad name gives name and asks GitHub for nothing', async () => {
  await withGithub(async (gh) => {
    for (const bad of ['', 'two words', 'a/b', 'x'.repeat(101), 42]) {
      const e = await failure(createTeamRepo(args(gh, { name: bad })));
      assert.equal(e.code, 'name');
    }
    assert.deepEqual(await gh.scopes(), []);
  });
});

test('declined on GitHub gives denied, with its own words', async () => {
  await withGithub(async (gh) => {
    const f = (url, init) => answer(url, '/login/oauth/access_token', () => new Response(JSON.stringify({ error: 'access_denied' }), { status: 200 }), init);
    const e = await failure(createTeamRepo(args(gh, { fetch: f })));
    assert.equal(e.code, 'denied');
    assert.equal(e.message, 'You chose Cancel on GitHub, so no repository was made.');
    assert.deepEqual(await gh.repos(), []);
  });
});

test('an expired code gives expired and does not promise a new code', async () => {
  await withGithub(async (gh) => {
    const f = (url, init) => answer(url, '/login/oauth/access_token', () => new Response(JSON.stringify({ error: 'expired_token' }), { status: 200 }), init);
    const e = await failure(createTeamRepo(args(gh, { fetch: f })));
    assert.equal(e.code, 'expired');
    assert.equal(e.message, 'The code ran out of time, so no repository was made. Try again.');
    assert.ok(!/new one/.test(e.message));
    assert.deepEqual(await gh.repos(), []);
  });
});

test('no connection gives network', async () => {
  const down = () => Promise.reject(new TypeError('fetch failed'));
  const e = await failure(createTeamRepo({ name: 'team-repo', clientId: 'cid', fetch: down, base: 'http://127.0.0.1:9', api: 'http://127.0.0.1:9', sleep: async () => {} }));
  assert.equal(e.code, 'network');
});

test('the token is in no error message', async () => {
  await withGithub(async (gh) => {
    const messages = [];
    const note = async (p) => { messages.push((await failure(p)).message); };
    await createTeamRepo(args(gh));
    await note(createTeamRepo(args(gh)));   // taken
    await note(createTeamRepo(args(gh, { name: 'a b' })));   // name
    const f403 = (url, init) => answer(url, '/user/repos', () => new Response(JSON.stringify({ message: `bad ${TOKEN}` }), { status: 403 }), init);
    await note(createTeamRepo(args(gh, { name: 'other-repo', fetch: f403 })));
    const f500 = (url, init) => answer(url, '/user/repos', () => new Response('{}', { status: 500 }), init);
    await note(createTeamRepo(args(gh, { name: 'third-repo', fetch: f500 })));
    assert.equal(messages.length, 4);
    for (const m of messages) assert.ok(!m.includes(TOKEN) && !m.includes('gho_'), m);
  });
});
