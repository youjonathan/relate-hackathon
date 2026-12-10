'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const lib = require('../lib.js');

test('port choice starts at 8800 and skips 8770', async () => {
  assert.equal(await lib.firstFreePort(async () => true), 8800);
  assert.equal(await lib.firstFreePort(async (p) => p >= 8803), 8803);
  const asked = [];
  await lib.firstFreePort(async (p) => { asked.push(p); return p === 8770; }, 8768, 8772).catch(() => {});
  assert.ok(!asked.includes(8770));
  await assert.rejects(lib.firstFreePort(async () => false, 8800, 8802));
});

test('stop rule needs the pid, the copy and the port in the command', () => {
  const rec = { pid: 123, port: 8801, copy: '/h/copy' };
  const cmd = '/r/.venv/bin/python -u -m gatekeeper.pageserver /h/copy --port 8801 --person jonathan';
  assert.equal(lib.leftoverPid(rec, () => cmd), 123);
  assert.equal(lib.leftoverPid(rec, () => null), null);
  assert.equal(lib.leftoverPid(rec, () => '/usr/bin/vim'), null);
  assert.equal(lib.leftoverPid(rec, () => cmd.replace('8801', '8802')), null);
  assert.equal(lib.leftoverPid(rec, () => cmd.replace('/h/copy', '/h/other')), null);
  assert.equal(lib.leftoverPid({ ...rec, pid: 0 }, () => cmd), null);
  assert.equal(lib.leftoverPid({ ...rec, pid: '123' }, () => cmd), null);
  assert.equal(lib.leftoverPid(null, () => cmd), null);
});

test('every argument after the program is refused, except -psn_', () => {
  const run = (...rest) => lib.refusedArgument(['/x/app/Contents/MacOS/app', ...rest]);
  assert.equal(run(), null);
  assert.equal(run('-psn_0_12345'), null);
  assert.equal(run('-psn_0_12345', '--inspect'), '--inspect');
  for (const s of ['--remote-debugging-port=9222', '-remote-debugging-port=9222', '-remote-debugging-pipe',
    '--inspect=9229', '--no-sandbox', '--user-data-dir=/x', 'file.txt', '-psn_x', '-psn_']) {
    assert.equal(run(s), s);
  }
  // an unpackaged run skips Electron's own leading arguments: the program and the app path
  assert.equal(lib.refusedArgument(['electron', '/r/desktop'], true), null);
  assert.equal(lib.refusedArgument(['electron', '.', '-remote-debugging-port=1'], true), '-remote-debugging-port=1');
  assert.equal(lib.refusedArgument(['electron', '.', '--inspect'], false), '.');
  assert.equal(lib.refusedArgument([], true), null);
});

test('window content size keeps the page shape and the zoom shows the whole page', () => {
  assert.deepEqual(lib.contentSizeFor({ width: 1512, height: 944 }), { width: 1459, height: 912 });
  assert.deepEqual(lib.contentSizeFor({ width: 1280, height: 1000 }), { width: 1280, height: 800 });
  assert.deepEqual(lib.contentSizeFor({ width: 300, height: 300 }), { width: lib.MIN_WIDTH, height: lib.MIN_HEIGHT });
  assert.equal(lib.zoomFor(1440, 900), 1);
  assert.equal(lib.zoomFor(720, 450), 0.5);
  assert.equal(lib.zoomFor(1440, 450), 0.5);   // the smaller side decides
  assert.equal(lib.zoomFor(720, 900), 0.5);
});

test('navigation rule', () => {
  assert.equal(lib.classifyNavigation('http://localhost:8801/', 8801), 'allow');
  assert.equal(lib.classifyNavigation('http://localhost:8801/#/new', 8801), 'allow');
  assert.equal(lib.classifyNavigation('http://localhost:8802/', 8801), 'external');
  assert.equal(lib.classifyNavigation('http://127.0.0.1:8801/', 8801), 'external');
  assert.equal(lib.classifyNavigation('http://localhost:8801.evil.com/', 8801), 'deny');
  assert.equal(lib.classifyNavigation('https://example.com/x', 8801), 'external');
  assert.equal(lib.classifyNavigation('http://localhost:8801/', null), 'external');
  for (const u of ['file:///etc/passwd', 'javascript:alert(1)', 'ftp://x/', 'not a url', 'data:text/html,hi']) {
    assert.equal(lib.classifyNavigation(u, 8801), 'deny', u);
  }
});

test('pick links', () => {
  assert.equal(lib.pickFromUrl('file:///a/pick.html?x=1#pick=1', 2), 1);
  assert.equal(lib.pickFromUrl('file:///a/pick.html#pick=2', 2), null);
  assert.equal(lib.pickFromUrl('file:///a/pick.html', 2), null);
});

test('home choice', () => {
  const a = { copy_dir: '/a/copy' }; const b = { copy_dir: '/b/copy' };
  assert.deepEqual(lib.chooseHome([], null), { kind: 'none' });
  assert.deepEqual(lib.chooseHome(null, null), { kind: 'none' });
  assert.deepEqual(lib.chooseHome([a], '/zzz'), { kind: 'one', home: a });
  assert.deepEqual(lib.chooseHome([a, b], null), { kind: 'pick' });
  assert.deepEqual(lib.chooseHome([a, b], '/gone/copy'), { kind: 'pick' });
  assert.deepEqual(lib.chooseHome([a, b], '/b/copy'), { kind: 'one', home: b });
});

test('a copy appeared', () => {
  assert.equal(lib.copyAppeared([]), false);
  assert.equal(lib.copyAppeared(null), false);
  assert.equal(lib.copyAppeared({}), false);
  assert.equal(lib.copyAppeared([{ copy_dir: '/a/copy' }]), true);
});

test('the no-copy page’s lines: GitHub forms only when signed in', () => {
  assert.deepEqual(lib.noCopyCommands('jonathan-gh'), { owner: '~/Relate/start --github jonathan-gh', teammate: '~/Relate/join CODE --github jonathan-gh --person NAME' });
  for (const none of [null, undefined, '']) assert.deepEqual(lib.noCopyCommands(none), { owner: '~/Relate/start', teammate: '~/Relate/join CODE' });
});

test('title, data folder, product name', () => {
  assert.equal(lib.windowTitle('x', '/p/my-team'), 'x — my-team');
  assert.equal(lib.windowTitle('x', null), 'x');
  assert.equal(lib.dataDir('/tmp/h', 'x'), '/tmp/h/Library/Application Support/x-desktop');
  assert.equal(lib.productNameFrom('# c\nPRODUCT_NAME = "abc-d"\n'), 'abc-d');
  assert.throws(() => lib.productNameFrom('nothing'));
});
