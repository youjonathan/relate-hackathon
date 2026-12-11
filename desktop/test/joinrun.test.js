'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const childProcess = require('node:child_process');
const { joinArgs, createJoinRunner } = require('../joinrun.js');

const STANDIN = path.join(__dirname, 'standin', 'join.js');
const REPO = '/r/repo';

// B1-1: every option, and the order of the arguments
test('joinArgs: the code and --events always, then each option in a fixed order', () => {
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team' }), ['-u', '-m', 'gatekeeper.join', 'rj1.x', '--events']);
  assert.deepEqual(joinArgs({ code: 'rj1.x' }), ['-u', '-m', 'gatekeeper.join', 'rj1.x', '--events', '--no-project']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: null, home: '/h/no-project' }),
    ['-u', '-m', 'gatekeeper.join', 'rj1.x', '--events', '--no-project', '--home', '/h/no-project']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', github: 'emma-g', person: 'emma-claude' }),
    ['-u', '-m', 'gatekeeper.join', 'rj1.x', '--events', '--github', 'emma-g', '--person', 'emma-claude']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', requestOnly: true, waitSeconds: 90 }),
    ['-u', '-m', 'gatekeeper.join', 'rj1.x', '--events', '--request-only', '--wait-seconds', '90']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: null, home: '/h', github: 'g', person: 'p', requestOnly: true, waitSeconds: 0 }),
    ['-u', '-m', 'gatekeeper.join', 'rj1.x', '--events', '--no-project', '--home', '/h', '--github', 'g', '--person', 'p',
      '--request-only', '--wait-seconds', '0']);
  // falsy options add nothing
  assert.deepEqual(joinArgs({ code: 'c', project: '/p', github: null, person: null, home: null, requestOnly: false, waitSeconds: null }),
    ['-u', '-m', 'gatekeeper.join', 'c', '--events']);
});

function harness(mode, extra = {}) {
  const log = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'joinrun-')), 'log.jsonl');
  const changes = [];
  let closed = Promise.resolve();
  const spawn = (_py, args, o) => {
    const c = childProcess.spawn(process.execPath, [STANDIN, ...args], o);
    closed = new Promise((r) => c.once('close', () => setImmediate(r)));   // after the runner's own 'close' listener
    return c;
  };
  const runner = createJoinRunner({ spawn, python: '/r/py', repo: REPO, env: { RELATE_STANDIN_JOIN: mode, RELATE_STANDIN_JOIN_LOG: log, PATH: process.env.PATH },
    onChange: (s) => changes.push(s.phase), ...extra });
  const settled = async (phases) => {
    for (let i = 0; i < 300 && !phases.includes(runner.state().phase); i += 1) await new Promise((r) => setTimeout(r, 20));
    return runner.state();
  };
  const exited = async () => {
    let timer;
    await Promise.race([closed, new Promise((r) => { timer = setTimeout(r, 6000); })]);   // the runner has seen 'close' before we go on
    clearTimeout(timer);
    for (let i = 0; i < 300 && runner.state().pid !== null && isAlive(runner.state().pid); i += 1) await new Promise((r) => setTimeout(r, 20));
  };
  return { runner, log, changes, settled, exited };
}
function isAlive(pid) { try { process.kill(pid, 0); return true; } catch { return false; } }
const logged = (h) => fs.readFileSync(h.log, 'utf8').trim().split('\n').map((l) => JSON.parse(l));

// B1-2
test('runner: ready sequence ends in phase ready with the key id and the copy folder', async () => {
  const h = harness('ready');
  await h.runner.start({ code: 'rj1.x', project: null });
  const s = await h.settled(['ready']);
  await h.exited();
  assert.equal(s.phase, 'ready');
  assert.equal(s.keyId, 'abcd1234efgh5678');
  assert.equal(s.grouped, 'abcd 1234 efgh 5678');
  assert.equal(s.copy, 'jonathan-opencode');
  assert.equal(s.shared, '/h/no-project/shared');
  assert.equal(s.copyDir, '/h/no-project/copy');
  assert.equal(s.upPid, 4242);
  assert.equal(s.admitted, true);
  assert.deepEqual(s.lines, ['Made the copy.']);
  assert.ok(h.changes.includes('waiting') && h.changes.at(-1) === 'ready');
  assert.equal(h.runner.state().phase, 'ready');   // the exit after ready does not change it
});

test('runner: request ends in requested, not admitted', async () => {
  const h = harness('request');
  await h.runner.start({ code: 'rj1.x', project: null, requestOnly: true });
  const s = await h.settled(['requested']);
  await h.exited();
  assert.equal(s.phase, 'requested');
  assert.equal(s.keyId, 'abcd1234efgh5678');
  assert.equal(s.admitted, false);
  assert.equal(h.runner.state().phase, 'requested');
});

test('runner: fail ends in failed with the error text and stoppedWaiting', async () => {
  const h = harness('fail');
  await h.runner.start({ code: 'rj1.x' });
  const s = await h.settled(['failed']);
  await h.exited();
  assert.equal(h.runner.state().phase, 'failed');
  assert.equal(s.error, 'The owner did not answer in time.');
  assert.equal(s.stoppedWaiting, true);
});

test('runner: garbage lines stay as text, unknown events too, and nothing throws', async () => {
  const h = harness('garbage');
  await h.runner.start({ code: 'rj1.x' });
  const s = await h.settled(['requested']);
  await h.exited();
  assert.equal(h.runner.state().phase, 'requested');
  assert.deepEqual(s.lines, ['Traceback (most recent call last):', '{"event": "mystery", "x": 1}', '[1, 2]', '{not json', 'still here']);
});

test('runner: stdout pieces are joined into lines', async () => {
  const h = harness('split');
  await h.runner.start({ code: 'rj1.x' });
  const s = await h.settled(['requested']);
  assert.deepEqual(s.lines, ['in two pieces', 'second']);
  assert.equal(s.phase, 'requested');
});

test('runner: start while running rejects, and a new start works after the exit', async () => {
  const h = harness('slow');
  await h.runner.start({ code: 'rj1.x' });
  await assert.rejects(h.runner.start({ code: 'rj1.y' }), /already running/);
  await h.settled(['waiting']);
  await h.runner.stop();
  assert.equal(h.runner.state().phase, 'stopped');
  await h.runner.start({ code: 'rj1.z' });      // not running any more
  await h.settled(['waiting']);
  await h.runner.stop();
  assert.equal(logged(h).length, 2);
});

test('runner: stop sends SIGINT to the child pid and the phase is stopped', async () => {
  const signals = [];
  const kill = (pid, sig) => { signals.push(sig); return process.kill(pid, sig); };
  const h = harness('slow', { kill });
  await h.runner.start({ code: 'rj1.x' });
  const s = await h.settled(['waiting']);
  assert.ok(Number.isInteger(s.pid) && s.pid > 0);
  await h.runner.stop();
  assert.deepEqual(signals, ['SIGINT']);
  const after = h.runner.state();
  assert.equal(after.phase, 'stopped');
  if (process.platform !== 'win32') assert.ok(after.lines.includes('stopped by Ctrl-C'));   // Windows ends the child hard: it cannot say it
  assert.equal(isAlive(s.pid), false);
  await h.runner.stop();                         // nothing running: resolves
});

test('runner: a child that ignores SIGINT gets SIGTERM after the wait', { skip: process.platform === 'win32' && 'Windows ends the child at once: there is no signal to ignore' }, async () => {
  const signals = [];
  const kill = (pid, sig) => { signals.push(sig); return process.kill(pid, sig); };
  const h = harness('stubborn', { kill, killAfterMs: 150 });
  await h.runner.start({ code: 'rj1.x' });
  await h.settled(['waiting']);
  await h.runner.stop();
  assert.deepEqual(signals, ['SIGINT', 'SIGTERM']);
  assert.equal(h.runner.state().phase, 'stopped');
});

test('runner: the arguments, the working folder and the environment reach the child', async () => {
  const project = fs.mkdtempSync(path.join(os.tmpdir(), 'joinproj-'));
  const h = harness('request');
  await h.runner.start({ code: 'rj1.x', project, github: 'emma-g', person: 'emma-claude', requestOnly: true });
  await h.settled(['requested']);
  await h.exited();
  const [one] = logged(h);
  assert.deepEqual(one.argv, joinArgs({ code: 'rj1.x', project, github: 'emma-g', person: 'emma-claude', requestOnly: true }));
  assert.equal(fs.realpathSync(one.cwd), fs.realpathSync(project));
  assert.equal(one.env.PYTHONPATH, path.join(REPO, 'src'));
  assert.equal(one.env.DO_NOT_TRACK, '1');
  const h2 = harness('request');
  await h2.runner.start({ code: 'rj1.x' });          // no project: the home folder
  await h2.settled(['requested']);
  await h2.exited();
  assert.equal(fs.realpathSync(logged(h2)[0].cwd), fs.realpathSync(os.homedir()));
  assert.ok(logged(h2)[0].argv.includes('--no-project'));
});

test('runner: an exit with no ready, requested or error event is a failure that names the exit code', async () => {
  const spawn = (_py, _args, o) => childProcess.spawn(process.execPath, ['-e', 'process.stdout.write("hello\\n"); process.exit(3)'], o);
  const runner = createJoinRunner({ spawn, python: '/r/py', repo: REPO, env: {} });
  await runner.start({ code: 'rj1.x' });
  for (let i = 0; i < 200 && runner.state().phase !== 'failed'; i += 1) await new Promise((r) => setTimeout(r, 20));
  assert.equal(runner.state().phase, 'failed');
  assert.match(runner.state().error, /exit code 3/);
  assert.deepEqual(runner.state().lines, ['hello']);
});

test('runner: say lines are cut to 500 characters and the last 50 kept; state() is a copy', async () => {
  const script = 'for (let i = 0; i < 60; i += 1) console.log(JSON.stringify({event:"say",text:(i===59?"x".repeat(900):"n"+i)}));';
  const spawn = (_py, _args, o) => childProcess.spawn(process.execPath, ['-e', script], o);
  const runner = createJoinRunner({ spawn, python: '/r/py', repo: REPO, env: {} });
  await runner.start({ code: 'rj1.x' });
  for (let i = 0; i < 200 && runner.state().phase !== 'failed'; i += 1) await new Promise((r) => setTimeout(r, 20));
  const s = runner.state();
  assert.equal(s.lines.length, 50);
  assert.equal(s.lines[0], 'n10');
  assert.equal(s.lines.at(-1).length, 500);
  s.lines.push('mine'); s.phase = 'ready';
  assert.notEqual(runner.state().phase, 'ready');
  assert.equal(runner.state().lines.length, 50);
});

test('runner: a spawn that throws rejects and leaves phase failed', async () => {
  const runner = createJoinRunner({ spawn: () => { throw new Error('no python'); }, python: '/r/py', repo: REPO, env: {} });
  await assert.rejects(runner.start({ code: 'rj1.x' }), /no python/);
  assert.equal(runner.state().phase, 'failed');
  await assert.rejects(runner.start({}), /No join code/);
});

// Y2-1: the answers `join --answer` takes, and the offers the runner keeps
test('joinArgs: answers come last, opencode then sentences then sentences_agents, only yes or no', () => {
  const base = ['-u', '-m', 'gatekeeper.join', 'rj1.x', '--events'];
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', answers: { sentences: 'no', opencode: 'yes' } }), [...base, '--answer', 'opencode=yes', '--answer', 'sentences=no']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', answers: { sentences: 'yes' } }), [...base, '--answer', 'sentences=yes']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', answers: { sentences_agents: 'no', sentences: 'yes', opencode: 'yes' } }),
    [...base, '--answer', 'opencode=yes', '--answer', 'sentences=yes', '--answer', 'sentences_agents=no']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', github: 'emma-g', person: 'emma-claude', waitSeconds: 1200, answers: { opencode: 'no' } }),
    [...base, '--github', 'emma-g', '--person', 'emma-claude', '--wait-seconds', '1200', '--answer', 'opencode=no']);
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', answers: { opencode: 'maybe', sentences: '--x', other: 'yes' } }), base);   // nothing but yes or no, nothing but the three keys
  assert.deepEqual(joinArgs({ code: 'rj1.x', project: '/p/team', answers: null }), base);
});

test('runner: offers from `offer` events are kept as text, before ready, and the rerun with answers has none', async () => {
  const h = harness('offer');
  const project = fs.mkdtempSync(path.join(os.tmpdir(), 'joinrun-project-'));
  await h.runner.start({ code: 'rj1.x', project });
  const s = await h.settled(['ready']);
  await h.exited();
  assert.equal(s.phase, 'ready');
  assert.equal(s.offers.length, 3);
  assert.deepEqual(s.offers.map((o) => o.key), ['opencode', 'sentences', 'sentences_agents']);
  assert.equal(s.offers[0].kind, 'opencode');
  assert.equal(s.offers[0].why, 'OpenCode was found on this laptop.');
  assert.equal(s.offers[0].file, '/p/clipboard/.opencode/plugins/relate.ts');
  assert.match(s.offers[0].text, /\.opencode\/plugins\/relate\.ts/);
  assert.equal(s.offers[1].kind, 'sentences');
  assert.equal(s.offers[1].file, '/p/clipboard/CLAUDE.md');
  assert.deepEqual(s.offers[1].sentences, ['Ask the person before you change a shared file.', 'Say what you did in one line.']);
  assert.equal(s.offers[2].file, '/p/clipboard/AGENTS.md');
  assert.deepEqual(s.wrote, []);
  s.offers[0].text = 'changed';                                            // a copy: the runner's own list is not touched
  assert.notEqual(h.runner.state().offers[0].text, 'changed');
  await h.runner.start({ code: 'rj1.x', project, answers: { opencode: 'yes', sentences: 'yes', sentences_agents: 'no' } });
  const again = await h.settled(['ready']);
  await h.exited();
  assert.equal(again.phase, 'ready');
  assert.deepEqual(again.offers, []);
  assert.deepEqual(again.wrote, ['Wrote the OpenCode plugin to /p/clipboard/.opencode/plugins/relate.ts. Commit that file.', 'Added the sentences to /p/clipboard/CLAUDE.md. Commit that file.']);
  assert.deepEqual(logged(h).at(-1).argv.slice(-6), ['--answer', 'opencode=yes', '--answer', 'sentences=yes', '--answer', 'sentences_agents=no']);
});

test('runner: `wrote` events are kept as text only, at most 10, each cut to 500 characters; one with no text is ignored', () => {
  const stream = new (require('node:stream').PassThrough)();
  const r = createJoinRunner({ spawn: () => ({ pid: 1, stdout: stream, on() {} }), python: '/r/py', repo: REPO, env: {}, onChange() {} });
  r.start({ code: 'rj1.x' });
  const events = [{ event: 'wrote', text: '<img src=x onerror=alert(1)>', files: ['/p/a'] }, { event: 'wrote', files: ['/p/b'] }, { event: 'wrote', text: 'y'.repeat(900) }];
  for (let i = 0; i < 12; i += 1) events.push({ event: 'wrote', text: `line ${i}` });
  stream.write(events.map((e) => JSON.stringify(e)).join('\n') + '\n');
  const w = r.state().wrote;
  assert.equal(w.length, 10);
  assert.equal(w[0], '<img src=x onerror=alert(1)>');
  assert.equal(w[1].length, 500);
  assert.equal(w[2], 'line 0');
  w.push('x');                                                              // a copy
  assert.equal(r.state().wrote.length, 10);
});

test('runner: at most 4 offers, strings cut to 2000 characters, values kept as text', () => {
  const lines = [];
  const events = [];
  for (let i = 0; i < 6; i += 1) events.push({ event: 'offer', kind: `k${i}`, text: 'x'.repeat(5000), why: { not: 'text' }, sentences: ['<img src=x onerror=alert(1)>', 7, 'y'.repeat(5000)] });
  const stream = new (require('node:stream').PassThrough)();
  const fake = { pid: 1, stdout: stream, on() {} };
  const r = createJoinRunner({ spawn: () => fake, python: '/r/py', repo: REPO, env: {}, onChange() {} });
  r.start({ code: 'rj1.x' });
  for (const e of events) lines.push(JSON.stringify(e));
  stream.write(lines.join('\n') + '\n');
  const o = r.state().offers;
  assert.equal(o.length, 4);
  assert.equal(o[0].text.length, 2000);
  assert.equal(o[0].why, '[object Object]');
  assert.deepEqual(o[0].sentences.slice(0, 2), ['<img src=x onerror=alert(1)>', '7']);
  assert.equal(o[0].sentences[2].length, 2000);
});
