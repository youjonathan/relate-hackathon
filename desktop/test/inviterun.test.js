'use strict';
// The invite runner (desktop/inviterun.js) against a stand-in `join invite` child, a stand-in owner key and a stand-in admit
// sheet. No Electron, no python, no Keychain: the child is an event emitter whose stdout the test writes events to and whose
// stdin the test reads.
const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');
const path = require('node:path');
const run = require('../inviterun.js');

const PEM = '-----BEGIN PRIVATE KEY-----\nTEST-ONLY-NOT-A-KEY\n-----END PRIVATE KEY-----\n';
const flush = () => new Promise((r) => setImmediate(r));

function fakeChild() {
  const c = new EventEmitter();
  c.pid = 4242; c.stdout = new PassThrough(); c.stdin = new PassThrough(); c.stdin.destroyed = false;
  c.written = [];
  c.stdin.on('data', (d) => c.written.push(String(d)));
  c.event = async (obj) => { c.stdout.write(JSON.stringify(obj) + '\n'); await flush(); };
  c.lines = () => c.written.join('').split('\n').filter(Boolean).map((l) => JSON.parse(l));
  return c;
}

function setup(over = {}) {
  const child = fakeChild();
  const calls = { spawn: [], kill: [], showAdmit: [], use: [], closeAdmit: 0 };
  const ownerkey = { available: () => true, has: async () => true, use: async (reason, fn) => { calls.use.push(reason); await fn(Buffer.from(PEM)); }, ...(over.ownerkey || {}) };
  const deps = {
    spawn: (python, args, opts) => { calls.spawn.push({ python, args, opts }); return child; },
    python: '/py', repo: '/repo', env: { PATH: '/bin', HOME: '/h' },
    homeNow: async () => ({ home: '/homes/team', project: '/proj' }),
    ownerkey,
    showAdmit: async (view) => { calls.showAdmit.push(view); return over.answer === undefined ? { answer: true, shownAt: 0, answeredAt: 5000 } : over.answer; },
    closeAdmit: () => { calls.closeAdmit += 1; },
    kill: (pid, sig) => { calls.kill.push([pid, sig]); if (sig === 'SIGINT') setImmediate(() => child.emit('close', 1, null)); },
    killAfterMs: 60000, ...(over.deps || {}),
  };
  return { runner: run.createInviteRunner(deps), child, calls };
}

const INVITE = { event: 'invite', code: 'rj1.abc', join_line: '~/All-Nighter/join rj1.abc --github emma-gh --person emma', install_line: 'curl x | bash', copy: 'jonathan-m2', github: 'emma-gh', person: 'emma' };
const REQUEST = { event: 'request', copy: 'jonathan-m2', key_id: 'aaaa bbbb cccc dddd', owner_key_file: 'encrypted', github: 'emma-gh', person: 'emma', fingerprint: 'SHA256:xyz', key_title: 'Relate emma' };

async function started(over) {
  const s = setup(over);
  const made = s.runner.make({ github: 'emma-gh', person: 'emma' });
  await flush();
  await s.child.event(INVITE);
  s.made = await made;
  return s;
}

test('the checks on the login and the person are the ones join makes', () => {
  for (const v of ['a', 'emma-gh', 'A1-b2', 'x'.repeat(39)]) assert.equal(run.validLogin(v), true, v);
  for (const v of ['', '-a', 'a-', 'a--b', 'a b', 'x'.repeat(40), 'a_b', 5, null, 'a\nb']) assert.equal(run.validLogin(v), false, String(v));
  for (const v of ['emma', 'emma-2', 'a'.repeat(23)]) assert.equal(run.validPerson(v), true, v);
  for (const v of ['', 'Emma', '2emma', 'owner', 'a'.repeat(24), 'em ma', '-x', 5, 'emma\n']) assert.equal(run.validPerson(v), false, String(v));
});

test('the child is run with the kit python in the team home, the answers on stdin, and nothing in the arguments but names', async () => {
  const s = await started();
  const { python, args, opts } = s.calls.spawn[0];
  assert.equal(python, '/py');
  assert.deepEqual(args, ['-u', '-m', 'gatekeeper.join', 'invite', '--home', '/homes/team', '--github', 'emma-gh', '--person', 'emma', '--events', '--owner-key-stdin']);
  assert.equal(opts.cwd, '/proj');
  assert.deepEqual(opts.stdio, ['pipe', 'pipe', 'ignore']);
  assert.equal(opts.env.PYTHONPATH, path.join('/repo', 'src'));
  assert.equal(s.made.ok, true);
  assert.equal(s.made.state.line, INVITE.join_line);
  assert.equal(s.made.state.installLine, 'curl x | bash');
  assert.equal(s.made.state.code, 'rj1.abc');
  assert.equal(s.made.state.copy, 'jonathan-m2');
});

test('a bad name or login, a second invite and no team are refused before anything runs', async () => {
  const s = setup();
  assert.match((await s.runner.make({ github: 'emma-gh', person: 'Emma' })).reason, /name/i);
  assert.match((await s.runner.make({ github: 'a--b', person: 'emma' })).reason, /GitHub login/);
  assert.match((await s.runner.make(null)).reason, /name/i);
  assert.equal(s.calls.spawn.length, 0);
  const none = setup({ deps: { homeNow: async () => null } });
  assert.match((await none.runner.make({ github: 'emma-gh', person: 'emma' })).reason, /No team/);
  const two = await started();
  const again = await two.runner.make({ github: 'emma-gh', person: 'emma' });
  assert.equal(again.ok, false);
  assert.match(again.reason, /already open/);
  assert.equal(two.calls.spawn.length, 1);
});

test('waiting, then the sheet, one yes, the owner key on stdin after it, then joined', async () => {
  const s = await started();
  await s.child.event({ event: 'waiting', copy: 'jonathan-m2' });
  assert.equal(s.runner.state().phase, 'waiting');
  await s.child.event(REQUEST);
  await flush();
  assert.equal(s.calls.showAdmit.length, 1);
  const view = s.calls.showAdmit[0];
  assert.equal(view.keyId, 'aaaa bbbb cccc dddd'); assert.equal(view.fingerprint, 'SHA256:xyz'); assert.equal(view.person, 'emma'); assert.equal(view.terminalLine, null);
  assert.deepEqual(s.calls.use, ['Admit emma to the team']);
  const lines = s.child.lines();
  assert.deepEqual(lines[0], { answer: 'yes' });
  assert.deepEqual(lines[1], { owner_key_pem: PEM });
  assert.equal(lines.length, 2);
  await s.child.event({ event: 'admitted', copy: 'jonathan-m2', person: 'emma', github: 'emma-gh', already: false });
  assert.equal(s.runner.state().phase, 'joined');
  assert.ok(!/BEGIN|TEST-ONLY/.test(JSON.stringify(s.runner.state())), 'the key is never in the state');
});

test('a no, or a Confirm pressed within a second, sends no and never opens the owner key', async () => {
  for (const answer of [false, { answer: false, shownAt: 0, answeredAt: 9000 }, { answer: true, shownAt: 1000, answeredAt: 1500 }]) {
    const s = await started({ answer });
    await s.child.event(REQUEST);
    await flush();
    assert.deepEqual(s.child.lines(), [{ answer: 'no' }], JSON.stringify(answer));
    assert.equal(s.calls.use.length, 0);
    await s.child.event({ event: 'refused', copy: 'jonathan-m2', text: 'Not confirmed. Nothing was admitted. jonathan-m2 is not admitted.' });
    assert.equal(s.runner.state().phase, 'refused');
    assert.match(s.runner.state().reason, /Nothing was admitted/);
  }
});

test('when macOS does not open the key, a no goes to the child and the reason says nothing was signed', async () => {
  const s = await started({ ownerkey: { use: async () => { throw new Error('denied'); } } });
  await s.child.event(REQUEST);
  await flush();
  assert.deepEqual(s.child.lines(), [{ answer: 'no' }]);
  await s.child.event({ event: 'refused', copy: 'jonathan-m2', text: 'Not confirmed.' });
  assert.match(s.runner.state().reason, /did not open the owner key, so nothing was signed/);
});

test('no owner key in the Keychain: the sheet says the one Terminal line, nothing is sent and the child stops', async () => {
  for (const [has, file, encrypted] of [[async () => false, 'encrypted', true], [async () => { throw new Error('not built yet'); }, 'none', false]]) {
    const s = await started({ ownerkey: { has }, answer: false });
    await s.child.event({ ...REQUEST, owner_key_file: file });
    await flush(); await flush();
    const view = s.calls.showAdmit[0];
    assert.equal(view.terminalLine, '~/All-Nighter/join invite --name jonathan-m2');
    assert.equal(view.terminalEncrypted, encrypted);
    assert.deepEqual(s.child.lines(), []);
    assert.equal(s.calls.use.length, 0);
    assert.ok(s.calls.kill.some(([, sig]) => sig === 'SIGINT'));
    const st = s.runner.state();
    assert.equal(st.phase, 'needs-terminal'); assert.equal(st.terminalLine, view.terminalLine);
  }
});

test('cancel stops the child, closes the sheet and ends as cancelled', async () => {
  const s = await started();
  await s.child.event({ event: 'waiting', copy: 'jonathan-m2' });
  const st = await s.runner.cancel();
  assert.equal(st.phase, 'cancelled');
  assert.deepEqual(s.calls.kill[0], [4242, 'SIGINT']);
  assert.ok(s.calls.closeAdmit >= 1);
  s.runner.make({ github: '@emma-gh', person: 'emma' });   // a new invite can start after it (the @ is dropped)
  await flush();
  assert.equal(s.calls.spawn.length, 2);
  assert.ok(s.calls.spawn[1].args.includes('emma-gh'));
});

test('an error from the child is the reason; a child that dies first is a plain failure; text is cut and never markup-evaluated', async () => {
  const s = await started();
  await s.child.event({ event: 'error', text: '<img src=x onerror=alert(1)>' + 'x'.repeat(5000), stopped_waiting: false });
  const st = s.runner.state();
  assert.equal(st.phase, 'failed');
  assert.ok(st.reason.startsWith('<img') && st.reason.length <= 2000);
  const early = setup();
  const made = early.runner.make({ github: 'emma-gh', person: 'emma' });
  await flush();
  early.child.emit('close', 1, null);
  const r = await made;
  assert.equal(r.ok, false);
  assert.equal(early.runner.state().phase, 'failed');
});

test('what the child supplies is shown with control and invisible characters turned into marks', () => {
  const v = run.admitView({ person: 'em\u202Ema', github: 'g\nh', copy: 'c', key_id: 'aaaa', fingerprint: 'SHA256:a\u200Bb', key_title: 't' }, false);
  assert.ok(!v.person.includes('\u202E') && !v.github.includes('\n') && !v.fingerprint.includes('\u200B'));
  assert.equal(v.person, 'em\u00A4ma');   // the mark confirm.js uses for any other control or invisible character
});

test('the three channels answer the app\'s own team page only', async () => {
  const handlers = {};
  const ipcMain = { handle: (ch, fn) => { handlers[ch] = fn; } };
  const made = [];
  const runner = { make: async (o) => { made.push(o); return { ok: true, state: {} }; }, state: () => ({ phase: 'waiting' }), cancel: async () => ({ phase: 'cancelled' }) };
  run.registerChannels({ ipcMain, runner, fromOwnTeamPage: (e) => e.good === true, switchesNow: async () => ({ app_setup: true }) });
  assert.deepEqual(Object.keys(handlers).sort(), ['relate:invite-cancel', 'relate:invite-make', 'relate:invite-state']);
  assert.equal((await handlers['relate:invite-make']({ good: false }, { github: 'a', person: 'b' })).ok, false);
  assert.equal(made.length, 0);
  assert.equal((await handlers['relate:invite-make']({ good: true }, { github: 'a', person: 'b' })).ok, true);
  assert.equal(made.length, 1);
  assert.equal((await handlers['relate:invite-state']({ good: false })).phase, 'idle');
  assert.equal((await handlers['relate:invite-state']({ good: true })).phase, 'waiting');
  assert.equal((await handlers['relate:invite-cancel']({ good: false })).phase, 'idle');
  assert.equal((await handlers['relate:invite-cancel']({ good: true })).phase, 'cancelled');
});

test('an owner key store whose has() rejects never signs: it is the same as no key', async () => {
  const s = await started({ ownerkey: { available: () => true, has: () => Promise.reject(new Error('no')), use: () => Promise.reject(new Error('never')) }, answer: false });
  await s.child.event(REQUEST);
  await flush(); await flush();
  assert.equal(s.runner.state().phase, 'needs-terminal');
});

test('with the switch app_setup off the three channels answer null and run nothing, even from the team page', async () => {
  const handlers = {};
  const ipcMain = { handle: (ch, fn) => { handlers[ch] = fn; } };
  const made = [];
  const runner = { make: async (o) => { made.push(o); return { ok: true }; }, state: () => ({ phase: 'waiting' }), cancel: async () => { made.push('cancel'); return {}; } };
  for (const sw of [async () => ({ app_setup: false }), async () => ({}), async () => { throw new Error('python'); }]) {
    run.registerChannels({ ipcMain, runner, fromOwnTeamPage: () => true, switchesNow: sw });
    assert.equal(await handlers['relate:invite-make']({}, { github: 'a', person: 'b' }), null);
    assert.equal(await handlers['relate:invite-state']({}), null);
    assert.equal(await handlers['relate:invite-cancel']({}), null);
  }
  assert.equal(made.length, 0);
});

test('a `say` line that the collaborator check could not be made, received before the request, is on the sheet; other say lines are not', async () => {
  const s = await started();
  await s.child.event({ event: 'say', text: 'Could not check that emma-gh is on jonathan/birds (gh is not signed in). Carrying on.' });
  await s.child.event({ event: 'say', text: 'If it matches, finish in Terminal: ~/All-Nighter/join invite --name x' });
  await s.child.event({ event: 'waiting', copy: 'jonathan-m2' });
  await s.child.event(REQUEST);
  await flush();
  assert.deepEqual(s.calls.showAdmit[0].notes, ['Could not check that emma-gh is on jonathan/birds (gh is not signed in). Carrying on.']);
});

test('no `say` line before the request is no note, and a say line after the request is not added', async () => {
  const s = await started();
  await s.child.event(REQUEST);
  await flush();
  assert.deepEqual(s.calls.showAdmit[0].notes, []);
  await s.child.event({ event: 'say', text: 'Could not check that late line' });
  const cut = run.admitView({ person: 'e' }, false, ['a\u202Eb', '', 'x', 'y', 'z']).notes;
  assert.equal(cut.length, 2, 'the first three lines at most, an empty one dropped');
  assert.ok(!cut[0].includes('\u202E'), 'a control character is shown as a mark, never passed on');
});
