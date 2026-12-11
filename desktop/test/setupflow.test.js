'use strict';
// The setup screens' main-process side (desktop/setupflow.js, switch app_setup): plain functions and the registered
// handlers, run in node against fakes (no Electron, no real python, no real clipboard).
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const flow = require('../setupflow.js');

function makeCtx({ bundled = true, switches = { app_setup: true }, identity = null, python = async () => '', win = true } = {}) {
  const handlers = {};
  const log = { python: [], loaded: [], showSetup: [], show: 0, signIn: 0, clip: [] };
  const w = { loadFile: async (file, opts) => { log.loaded.push([path.basename(file), opts || null]); } };
  const ctx = {
    ipcMain: { handle: (name, fn) => { handlers[name] = fn; } },
    fromBundledPage: () => bundled,
    switchesNow: async () => switches,
    python: async (...a) => { log.python.push(a); return python(...a); },
    clipboard: { writeText: (t) => log.clip.push(t) },
    getWin: () => (win ? w : null),
    getIdentity: () => identity,
    show: async () => { log.show += 1; },
    showSignIn: async () => { log.signIn += 1; },
    showSetup: async (step) => { log.showSetup.push(step); },
  };
  return { ctx, handlers, log };
}
const CHANNELS = ['relate:setup-flow-state', 'relate:setup-claude-check', 'relate:setup-copy', 'relate:setup-go'];

test('register answers the four channels, with the names the preload calls', () => {
  const { ctx, handlers } = makeCtx();
  flow.register(ctx);
  assert.deepEqual(Object.keys(handlers).sort(), [...CHANNELS].sort());
});

test('every handler refuses a call that is not from a bundled page, and refuses while app_setup is off, and does nothing', async () => {
  for (const [opts, why] of [[{ bundled: false }, 'not a bundled page'], [{ switches: { app_setup: false } }, 'switch off'], [{ switches: {} }, 'switch unread']]) {
    const { ctx, handlers, log } = makeCtx(opts);
    flow.register(ctx);
    for (const name of CHANNELS) {
      assert.equal(await handlers[name]({}, name === 'relate:setup-copy' ? flow.INSTALL_LINE : 'join'), null, `${name}: ${why}`);
    }
    assert.deepEqual([log.python, log.loaded, log.showSetup, log.clip, log.show], [[], [], [], [], 0], why);
  }
});

test('the check runs claudecheck with the kit python and a time limit, and answers only the known fields', async () => {
  const raw = JSON.stringify({ installed: true, path: '/x/claude', signed_in: false, step: 'signin', line: 'words', token: 'sk-secret', extra: { a: 1 } });
  const { ctx, handlers, log } = makeCtx({ python: async () => raw + '\n' });
  flow.register(ctx);
  const r = await handlers['relate:setup-claude-check']({});
  assert.deepEqual(r, { installed: true, path: '/x/claude', signed_in: false, step: 'signin', line: 'words' });
  assert.deepEqual(log.python[0][0], ['-m', 'gatekeeper.claudecheck']);
  assert.ok(Number.isFinite(log.python[0][2]) && log.python[0][2] > 0 && log.python[0][2] <= 30000, 'a time limit');
});

test('a check that cannot be read, or that python refuses, is "could not check", never a pass', () => {
  for (const raw of ['', 'nope', '[]', '{"installed":"yes"}', '{"installed":true,"signed_in":true,"step":"fine"}', null]) {
    const r = flow.parseCheck(raw);
    assert.equal(r.step, 'unknown');
    assert.equal(r.signed_in, false);
    assert.equal(r.line, flow.CHECK_FAILED);
  }
});

test('a python that fails answers "could not check"', async () => {
  const { ctx } = makeCtx({ python: async () => { throw new Error('timed out'); } });
  assert.equal((await flow.claudeCheck(ctx)).step, 'unknown');
});

test('long fields are cut', () => {
  const r = flow.parseCheck(JSON.stringify({ installed: true, path: 'p'.repeat(5000), signed_in: true, step: 'ready', line: 'l'.repeat(5000) }));
  assert.equal(r.path.length, 500);
  assert.equal(r.line.length, 300);
});

test('the clipboard takes the fixed install line and nothing else', async () => {
  const { ctx, handlers, log } = makeCtx();
  flow.register(ctx);
  assert.deepEqual(await handlers['relate:setup-copy']({}, 'rm -rf ~'), { ok: false });
  assert.deepEqual(await handlers['relate:setup-copy']({}, flow.INSTALL_LINE + ' '), { ok: false });
  assert.deepEqual(log.clip, []);
  assert.deepEqual(await handlers['relate:setup-copy']({}, flow.INSTALL_LINE), { ok: true });
  assert.deepEqual(log.clip, ['curl -fsSL https://claude.ai/install.sh | bash']);
});

test('setupState says where the person is and who is signed in, and never the key', async () => {
  const { ctx, handlers } = makeCtx({ identity: { login: 'emma-gh', fingerprint: 'aa bb', public_key: 'PUB' } });
  flow.register(ctx);
  flow.flow.step = 'claude';
  const s = await handlers['relate:setup-flow-state']({});
  assert.deepEqual(s, { step: 'claude', signedIn: true, login: 'emma-gh', install: flow.INSTALL_LINE });
});

test('go: an unknown step does nothing', async () => {
  const { ctx, log } = makeCtx();
  for (const step of ['', 'nope', '../x', undefined]) assert.deepEqual(await flow.go(ctx, step), { ok: false });
  assert.deepEqual([log.loaded, log.showSetup, log.show], [[], [], 0]);
});

test('go: no window is no move', async () => {
  const { ctx, log } = makeCtx({ win: false });
  assert.deepEqual(await flow.go(ctx, 'choose'), { ok: false });
  assert.deepEqual(log.showSetup, []);
});

test('go: claude, choose and start-folder show the setup page at that step', async () => {
  const { ctx, log } = makeCtx();
  for (const step of ['claude', 'choose', 'start-folder']) assert.deepEqual(await flow.go(ctx, step), { ok: true, step });
  assert.deepEqual(log.showSetup, ['claude', 'choose', 'start-folder']);
});

test('go: join loads none.html in its join-only mode; start-empty loads start-empty.html', async () => {
  const { ctx, log } = makeCtx();
  assert.deepEqual(await flow.go(ctx, 'join'), { ok: true, step: 'join' });
  assert.deepEqual(await flow.go(ctx, 'start-empty'), { ok: true, step: 'start-empty' });
  assert.deepEqual(log.loaded, [['none.html', { query: { mode: 'join' } }], ['start-empty.html', null]]);
});

test('go: signin with a person already signed in goes to choose; without one it hands to the sign-in page and will come back to choose', async () => {
  const signed = makeCtx({ identity: { login: 'emma-gh' } });
  assert.deepEqual(await flow.go(signed.ctx, 'signin'), { ok: true, step: 'choose' });
  assert.deepEqual([signed.log.showSetup, signed.log.show, signed.log.signIn], [['choose'], 0, 0]);
  const unsigned = makeCtx({ identity: null });
  flow.flow.step = 'claude';
  assert.deepEqual(await flow.go(unsigned.ctx, 'signin'), { ok: true, step: 'signin' });
  assert.deepEqual([unsigned.log.showSetup, unsigned.log.show, unsigned.log.signIn], [[], 0, 1]);   // the sign-in page itself: show() alone would show setup first
  assert.equal(flow.flow.step, 'choose');   // the page that loads after sign-in starts on choose
  assert.equal((await flow.flowState(unsigned.ctx)).step, 'choose');
});

test('go: a remembered "Continue without GitHub" holds: the claude step\'s signin goes to choose, never to the sign-in page', async () => {
  const skipped = makeCtx({ identity: null });
  skipped.ctx.isSkipped = () => true;
  assert.deepEqual(await flow.go(skipped.ctx, 'signin'), { ok: true, step: 'choose' });
  assert.deepEqual([skipped.log.showSetup, skipped.log.show, skipped.log.signIn], [['choose'], 0, 0]);
  const notSkipped = makeCtx({ identity: null });
  notSkipped.ctx.isSkipped = () => false;
  assert.deepEqual(await flow.go(notSkipped.ctx, 'signin'), { ok: true, step: 'signin' });
  assert.equal(notSkipped.log.signIn, 1);
});

test('go: signin-now is the person\'s own press and always shows the sign-in page, even after a remembered skip', async () => {
  const c = makeCtx({ identity: null });
  c.ctx.isSkipped = () => true;
  flow.flow.step = 'claude';
  assert.deepEqual(await flow.go(c.ctx, 'signin-now'), { ok: true, step: 'signin' });
  assert.deepEqual([c.log.showSetup, c.log.signIn], [[], 1]);
  assert.equal(flow.flow.step, 'choose');   // done or "Continue without GitHub" comes back to Start or join
  const signed = makeCtx({ identity: { login: 'emma-gh' } });
  assert.deepEqual(await flow.go(signed.ctx, 'signin-now'), { ok: true, step: 'choose' });
  assert.equal(signed.log.signIn, 0);
  assert.ok(flow.STEPS.includes('signin-now'));
});

test('setup opens on the first screen, choose; claude is a side step that comes back to it', async () => {
  delete require.cache[require.resolve('../setupflow.js')];
  const fresh = require('../setupflow.js');
  assert.equal(fresh.flow.step, 'choose');
  const { ctx, log } = makeCtx();
  assert.deepEqual(await fresh.go(ctx, 'claude'), { ok: true, step: 'claude' });
  assert.deepEqual(log.showSetup, ['claude']);
  assert.equal(fresh.flow.step, 'choose');
});

test('go: signin-start is Start a project pressed while nobody is signed in: the sign-in page, then back to Start a project', async () => {
  const c = makeCtx({ identity: null });
  c.ctx.isSkipped = () => true;   // the person's own press: a remembered skip does not hold
  flow.flow.step = 'choose';
  assert.deepEqual(await flow.go(c.ctx, 'signin-start'), { ok: true, step: 'signin' });
  assert.deepEqual([c.log.showSetup, c.log.signIn], [[], 1]);
  assert.equal(flow.flow.step, 'start-folder');
  assert.equal((await flow.flowState(c.ctx)).step, 'start-folder');
  const signed = makeCtx({ identity: { login: 'emma-gh' } });
  assert.deepEqual(await flow.go(signed.ctx, 'signin-start'), { ok: true, step: 'start-folder' });
  assert.deepEqual([signed.log.showSetup, signed.log.signIn], [['start-folder'], 0]);
  assert.ok(flow.STEPS.includes('signin-start'));
});

test('go: choose after the way to Start a project resets the remembered step, so a later sign-in or reload is no longer on that way', async () => {
  const c = makeCtx({ identity: null });
  await flow.go(c.ctx, 'signin-start');
  assert.equal(flow.flow.step, 'start-folder');
  assert.deepEqual(await flow.go(c.ctx, 'choose'), { ok: true, step: 'choose' });
  assert.equal(flow.flow.step, 'choose');
  assert.equal((await flow.flowState(c.ctx)).step, 'choose');
});
