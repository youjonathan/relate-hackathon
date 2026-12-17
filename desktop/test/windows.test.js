'use strict';
// The Windows forms of the small helpers (they run on any system: the platform is passed in).
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const lib = require('../lib.js');
const winproc = require('../winproc.js');
const { permissionJoin } = require('../joinrun.js');

test('kitPython: .venv/bin/python on the Mac, .venv\\Scripts\\python.exe on Windows', () => {
  assert.equal(lib.kitPython('/kit', 'darwin'), path.join('/kit', '.venv', 'bin', 'python'));
  assert.equal(lib.kitPython('/kit', 'linux'), path.join('/kit', '.venv', 'bin', 'python'));
  assert.equal(lib.kitPython('/kit', 'win32'), path.join('/kit', '.venv', 'Scripts', 'python.exe'));
});

test('dataDir: the Mac path is unchanged; Windows uses AppData\\Local', () => {
  assert.equal(lib.dataDir('/h', 'x', 'darwin'), path.join('/h', 'Library', 'Application Support', 'x-desktop'));
  assert.equal(lib.dataDir('/h', 'x', 'win32'), path.join('/h', 'AppData', 'Local', 'x-desktop'));
});

test('winproc.commandOf asks PowerShell for the command line, drops quote marks, answers null when gone or for a bad pid', () => {
  const calls = [];
  const exec = (file, args) => { calls.push([file, args]); return '"C:\\kit\\.venv\\Scripts\\python.exe" -u -m gatekeeper.pageserver "C:\\a b" --port 8770\r\n'; };
  assert.equal(winproc.commandOf(42, exec), 'C:\\kit\\.venv\\Scripts\\python.exe -u -m gatekeeper.pageserver C:\\a b --port 8770');
  assert.equal(calls[0][0], 'powershell.exe');
  assert.ok(calls[0][1].join(' ').includes('ProcessId=42'));
  assert.equal(winproc.commandOf(42, () => ''), null);
  assert.equal(winproc.commandOf(42, () => { throw new Error('x'); }), null);
  assert.equal(winproc.commandOf('1; calc', exec), null);
  assert.equal(calls.length, 1);
});

test('winproc.killTree runs taskkill /T /F on the number only', async () => {
  const calls = [];
  assert.equal(await winproc.killTree(42, (f, a) => { calls.push([f, a]); }), true);
  assert.deepEqual(calls, [['taskkill.exe', ['/PID', '42', '/T', '/F']]]);
  assert.equal(await winproc.killTree(42, () => { throw new Error('none'); }), false);
  assert.equal(await winproc.killTree(-1, () => assert.fail('must not run')), false);
});

test('permissionJoin on Windows: the key store stand-in passes only in an unpackaged test-program run; the Keychain names never', () => {
  const env = { RELATE_SECRETSTORE: 'standin:/x.json', RELATE_STANDIN_KEYCHAIN: '/k', RELATE_GITHUB_GIT: '/g', PATH: 'p' };
  const base = { env, repo: '/r', platform: 'win32' };
  assert.deepEqual(permissionJoin({ ...base, isPackaged: false, program: '/p.js', testProgram: true }),
    { appPermission: false, env: { RELATE_SECRETSTORE: 'standin:/x.json', RELATE_GITHUB_GIT: '/g', PATH: 'p' } });
  assert.deepEqual(permissionJoin({ ...base, isPackaged: true, program: '/p.js', testProgram: true }).env, { PATH: 'p' });
  assert.deepEqual(permissionJoin({ ...base, isPackaged: false, program: 'py', testProgram: false }).env, { PATH: 'p' });
});

test('permissionJoin without a platform behaves as on the Mac', () => {
  const env = { RELATE_SECRETSTORE: 'standin:/x.json', RELATE_STANDIN_KEYCHAIN: '/k', RELATE_GITHUB_GIT: '/g' };
  const r = permissionJoin({ env, isPackaged: false, program: '/p.js', testProgram: true, repo: '/r' });
  assert.equal(r.env.RELATE_TEST_KEYCHAIN_PROGRAM, path.join('/r', 'tests', 'standin_security.py'));
  assert.equal(r.env.RELATE_SECRETSTORE, 'standin:/x.json');
});

test('windowChrome: the Mac window hides its title bar and places the buttons; Windows keeps its normal frame', () => {
  assert.deepEqual(lib.windowChrome('darwin'), { titleBarStyle: 'hidden', trafficLightPosition: { x: 12, y: 6 } });
  assert.deepEqual(lib.windowChrome('win32'), {});
  assert.deepEqual(lib.windowChrome('linux'), {});
  const main = require('node:fs').readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
  assert.match(main, /title: DISPLAY, show: false, \.\.\.lib\.windowChrome\(process\.platform\)/);
  assert.match(main, /process\.platform === 'darwin'\) win\.webContents\.on\('did-finish-load', \(\) => \{ if \(!win \|\| win\.isDestroyed\(\)\) return; win\.webContents\.insertCSS\(lib\.DRAG_CSS\)/);
});

test('DRAG_CSS: a fixed top strip drags the window, and links, buttons, fields and clickable things stay no-drag', () => {
  assert.match(lib.DRAG_CSS, /html::before\{[^}]*position:fixed;top:0;left:0;right:0;height:28px;-webkit-app-region:drag/);
  const noDrag = lib.DRAG_CSS.split('{-webkit-app-region:no-drag}')[0].split('}').pop();
  for (const sel of ['a', 'button', 'input', 'select', 'textarea', '[role="button"]', '[data-go]', '[data-helper]']) assert.ok(noDrag.split(',').includes(`html ${sel}`), sel);
  assert.ok(lib.DRAG_CSS.indexOf('drag;') < lib.DRAG_CSS.indexOf('no-drag'), 'the strip comes first so no-drag wins where they overlap');
});

test('NO_DRAG covers every selector the app CSS gives cursor:pointer, so nothing clickable is swallowed by the drag strip', () => {
  const fs = require('node:fs');
  const dir = path.join(__dirname, '..', '..', 'src', 'gatekeeper', 'app');
  const covered = new Set(lib.NO_DRAG.split(','));
  const missing = new Set();
  for (const f of fs.readdirSync(dir).filter((x) => x.endsWith('.css'))) {
    const css = fs.readFileSync(path.join(dir, f), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      if (!/cursor:\s*pointer/.test(m[2])) continue;
      for (const sel of m[1].split(/,(?![^\[]*\])/)) {
        const last = sel.trim().split(/\s*[\s>+~]\s*(?![^\[]*\])/).pop().replace(/:(hover|focus|active|focus-visible|not\([^)]*\)|first-child|last-child)/g, '').replace(/::?[a-z-]+$/, '');
        if (last && !covered.has(last)) missing.add(`${f}: ${last}`);
      }
    }
  }
  assert.deepEqual([...missing], []);
  assert.ok(covered.has('.dz-back') && covered.has('.dm-x') && covered.has('[style*="cursor"]'));
});
